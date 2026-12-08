"""The Evaluation Suite: measuring search and answers against questions with known answers.

A TEST SET is a list of questions. Each answerable one has a GOLD: the words in a
document that answer it (quotes), kept as places in the document's full text. The
full text never changes, so a gold still holds when the index is cut another way.
Some questions are UNANSWERABLE on purpose: the right result is "the documents
don't say".

A RUN puts every kept question of a set through one way of searching (an index, a
mode, top k, reranking) and scores it:

    retrieval run   only the search (free with the practice embedder)
                    hit@k      a passage that holds a gold is in the top k
                    recall@k   the share of the gold quotes found in the top k
                    MRR        1 / the rank of the first right passage, averaged
                    nDCG@k     like recall, but a gold found higher counts more
                    weak       for unanswerable questions: search found nothing close

    answer run      the whole chain: the search, Claude answering with citations, and
                    a JUDGE (Claude at low effort, structured output) reading each claim
                    cited       a citation of the answer covers a gold quote
                    grounded    the share of the answer's claims its citations support
                    abstain     unanswerable questions answered "the documents don't say"
                    correct     the judge's grade against what a right answer says (0-2)

A passage COVERS a gold when they are in the same document and overlap by at
least half of the shorter (lab.same_place): the same rule the Lab uses.

Runs go in the background like indexing (indexing.launch), but with their own
guard: a crash marks the RUN failed. Practice mode (no Claude key) answers with the
practice answer and judges by shared words, so the whole suite can be tried free.
"""
import json
import logging
import math
import random
import re
import time
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from flask import abort
from pydantic import BaseModel
from sqlalchemy import func, select

from . import answers, budget, collections, db, embeddings, indexing, lab, limits, llm, pricing, retrieval
from .dates import utcnow
from .models import ChunkSet, Chunk, Document, EvalResult, EvalRun, TestCase, TestSet, User

log = logging.getLogger(__name__)
PROMPTS = Path(__file__).resolve().parent / "prompts"

NAME_MAX = 80
QUOTE_MAX = 600
QUOTES_MOST = 5
EXPECTED_MAX = 600
SETS_MOST, DEMO_SETS_MOST = 10, 3
CASES_MOST = 40
RUNS_KEPT = 40                     # per account; the oldest finished ones go first
ANSWER_RUNS_PER_DAY = 3            # with the real Claude, per account (the admin isn't held)
RETRIEVAL_RUNS_PER_DAY = 30
GENERATE_PER_DAY, PRACTICE_GENERATE_PER_DAY = 5, 30
GENERATE_COUNT = 3                 # questions written per click
JUDGE_EFFORT = "low"
STALE_AFTER = timedelta(minutes=10)
KINDS = {"retrieval": "Search only", "answer": "Search and answer"}

# What each score means, for the pages: (key, name, what it measures, for which kinds).
METRICS = [
    ("hit", "Hit@k", "Questions with a right passage in the top k", ("retrieval", "answer")),
    ("recall", "Recall@k", "Gold quotes found in the top k", ("retrieval", "answer")),
    ("mrr", "MRR", "1 for a right passage first, 0.5 for second, and so on", ("retrieval", "answer")),
    ("ndcg", "nDCG@k", "Like recall, but finding a gold higher counts more", ("retrieval", "answer")),
    ("weak", "Nothing close", "Unanswerable questions where search found nothing close", ("retrieval", "answer")),
    ("cited", "Right citations", "Answers that cite a gold quote", ("answer",)),
    ("grounded", "Grounded", "Claims that their citations support", ("answer",)),
    ("abstain", "Right to abstain", "Unanswerable questions answered “the documents don't say”", ("answer",)),
    ("correct", "Correct", "The judge's grade against the right answer (2 points each)", ("answer",)),
]
METRIC_NAMES = {key: name for key, name, _, _ in METRICS}
AS_SCORE = {"mrr", "ndcg"}         # shown as 0.00 to 1.00; the others as percentages


class EvalProblem(Exception):
    """Something the person must change before this works. The message says what."""


class Claim(BaseModel):
    n: int
    supported: bool


class Verdict(BaseModel):
    """The judge's answer (structured output)."""
    claims: list[Claim]
    correct: int
    note: str


class GeneratedCase(BaseModel):
    """A written test question (structured output)."""
    question: str
    quote: str
    answer_notes: str


@lru_cache(maxsize=4)
def prompt(name):
    return (PROMPTS / f"{name}.md").read_text(encoding="utf-8").strip()


def clean(text, most=None):
    words = " ".join((text or "").split())
    return words[:most] if most else words


def show(key, value):
    """A score as the pages show it."""
    if value is None:
        return "–"
    return f"{value:.2f}" if key in AS_SCORE else f"{round(value * 100)}%"


# ---------- Gold places ----------

def locate(text, quote):
    """Where a quote is in a document's text, as (start, end), or None. Spaces and line breaks
    don't have to match, nor capital letters: "15 days\\nof vacation" finds "15 days of vacation"."""
    words = quote.split()
    if not words:
        return None
    found = re.search(r"\s+".join(re.escape(word) for word in words), text, re.IGNORECASE)
    if found is None and words[-1][-1:] in ".,;:":
        return locate(text, " ".join(words[:-1] + [words[-1][:-1]]))  # a full stop that the text doesn't have
    return (found.start(), found.end()) if found else None


def quotes_of(case):
    return [line for line in case.quotes.splitlines() if line.strip()]


def golds_of(case):
    """The case's gold places: [(document_id, start, end)]."""
    if case.unanswerable or case.document_id is None:
        return []
    return [(case.document_id, start, end) for start, end in json.loads(case.spans or "[]")]


def find_quotes(documents, quotes):
    """The document that holds every quote, and their places in it. Raises EvalProblem."""
    for document in documents:
        spans = [locate(document.text, quote) for quote in quotes]
        if all(spans):
            return document, [list(span) for span in spans]
    if len(documents) == 1:
        missing = next(quote for quote in quotes if not locate(documents[0].text, quote))
        raise EvalProblem(f"“{clean(missing, 80)}” isn't in {documents[0].title}. Copy the words exactly as they are.")
    raise EvalProblem("These words aren't in any one document. Copy them exactly, from one document.")


# ---------- Scores ----------

def score(places, golds, k):
    """Score one search against its golds. `places` are the passages found, best first, as
    (document_id, start, end). Returns (first rank, recall, reciprocal rank, nDCG, golds per hit).

    nDCG here: a passage's gain is the number of golds it covers that no passage above it
    covered; each gain is divided by log2(rank + 1). The ideal is one new gold at each of the
    first ranks, and the score is at most 1 (one passage that covers two golds is perfect too)."""
    covered, first, dcg, per_hit = set(), None, 0.0, []
    for rank, place in enumerate(places[:k], start=1):
        found = {g for g, gold in enumerate(golds) if lab.same_place(place, gold)}
        per_hit.append(sorted(found))
        if found and first is None:
            first = rank
        dcg += len(found - covered) / math.log2(rank + 1)
        covered |= found
    if not golds:
        return None, None, None, None, per_hit
    ideal = sum(1 / math.log2(i + 1) for i in range(1, min(len(golds), k) + 1))
    return first, len(covered) / len(golds), (1 / first if first else 0.0), min(1.0, dcg / ideal), per_hit


def mean(values):
    values = [float(value) for value in values if value is not None]
    return sum(values) / len(values) if values else None


def summary(kind, results):
    """The run's scores: {"hit": 0.8, ...}. A score with no question to measure it is None."""
    answerable = [r for r in results if not r.unanswerable]
    unanswerable = [r for r in results if r.unanswerable]
    out = {"hit": mean(r.first_rank is not None for r in answerable),
           "recall": mean(r.recall for r in answerable), "mrr": mean(r.rr for r in answerable),
           "ndcg": mean(r.ndcg for r in answerable), "weak": mean(r.weak for r in unanswerable)}
    if kind == "answer":
        out.update({"cited": mean(r.cited_right for r in answerable), "grounded": mean(r.grounded for r in results),
                    "abstain": mean(r.abstain_right for r in unanswerable),
                    "correct": mean(r.correct / 2 for r in results if r.correct is not None)})
    return out


def metrics_of(run):
    return json.loads(run.metrics or "{}")


def metric_rows(kind):
    return [(key, name, note) for key, name, note, kinds in METRICS if kind in kinds]


# ---------- Test sets and cases ----------

def load_set(s, user, set_id):
    found = s.get(TestSet, set_id)
    if found is None or found.user_id != user.id:
        abort(404)
    return found


def load_run(s, user, run_id):
    found = s.get(EvalRun, run_id)
    if found is None or found.user_id != user.id:
        abort(404)
    return found


def sets_of(s, user):
    return s.scalars(select(TestSet).where(TestSet.user_id == user.id)
                     .order_by(TestSet.created_at.desc(), TestSet.id.desc())).all()


def sets_most(user):
    return DEMO_SETS_MOST if user.is_demo else SETS_MOST


def kept(test_set):
    return [case for case in test_set.cases if case.status == "kept"]


def document_ids(s, test_set):
    """The documents a set's questions search (None: all of them)."""
    if test_set.collection_id is None:
        return None
    return collections.document_ids(s, test_set.collection)


def documents_for(s, user, test_set):
    ids = document_ids(s, test_set)
    query = select(Document).where(Document.user_id == user.id).order_by(Document.title)
    if ids is not None:
        query = query.where(Document.id.in_(ids or [-1]))
    return s.scalars(query).all()


def new_set(s, user, name, collection_id):
    name = clean(name, NAME_MAX)
    if not name:
        raise EvalProblem("Give the test set a name, like “Policy questions”.")
    if len(sets_of(s, user)) >= sets_most(user):
        raise EvalProblem(f"You can keep {sets_most(user)} test sets. Delete one first.")
    collection = collections.load(s, user, collection_id) if collection_id else None
    found = TestSet(user_id=user.id, name=name, collection_id=collection.id if collection else None)
    s.add(found)
    s.flush()
    return found


def add_case(s, user, test_set, question, quotes, expected, unanswerable, document_id=None,
             source="written", status="kept"):
    """Check and save one case. Raises EvalProblem with what to fix."""
    question = clean(question, answers.MAX_QUESTION)
    if not question:
        raise EvalProblem("Write the question.")
    if len(test_set.cases) >= CASES_MOST:
        raise EvalProblem(f"A test set can have {CASES_MOST} questions. Delete one first.")
    quotes = [clean(line, QUOTE_MAX) for line in (quotes or "").splitlines() if line.strip()]
    expected = clean(expected, EXPECTED_MAX)
    case = TestCase(question=question, expected=expected, unanswerable=bool(unanswerable), source=source,
                    status=status)
    if unanswerable:
        case.quotes, case.spans = "", "[]"
    else:
        if not quotes:
            raise EvalProblem("Paste the words in a document that answer it (or tick “The documents can't answer it”).")
        if len(quotes) > QUOTES_MOST:
            raise EvalProblem(f"Up to {QUOTES_MOST} quotes, one a line.")
        pool = documents_for(s, user, test_set)
        if document_id:
            pool = [document for document in pool if document.id == document_id]
            if not pool:
                raise EvalProblem("Choose one of the documents this test set searches.")
        if not pool:
            raise EvalProblem("This test set has no documents to search.")
        document, spans = find_quotes(pool, quotes)
        case.document_id, case.quotes, case.spans = document.id, "\n".join(quotes), json.dumps(spans)
    test_set.cases.append(case)
    s.flush()
    return case


# ---------- Writing questions (generation) ----------

def generate_allowed(s, app, user, moment):
    practice = llm.is_practice(app)
    if not practice and user.is_demo:
        return False, "The demo can't write questions with Claude. Write one yourself, or use the sample set."
    if user.is_admin:
        return True, None
    per_day = PRACTICE_GENERATE_PER_DAY if practice else GENERATE_PER_DAY
    if not limits.hit(s, f"eval-generate:{user.id}", per_day, 86400, moment):
        return False, f"You can write questions {per_day} times a day. Please try again tomorrow."
    return True, None


def generate(s, app, user, test_set, client=None, rng=None, moment=None):
    """Write up to GENERATE_COUNT questions from passages picked at random, as drafts to review.
    Returns how many were added. Raises EvalProblem."""
    moment = moment or utcnow()
    client = client or llm.client_for(app)
    rng = rng or random.Random()
    room = CASES_MOST - len(test_set.cases)
    if room <= 0:
        raise EvalProblem(f"A test set can have {CASES_MOST} questions. Delete one first.")
    main = indexing.main_set(s, app, user)
    ids = [document.id for document in documents_for(s, user, test_set)]
    chunks = s.scalars(select(Chunk).where(Chunk.chunk_set_id == main.id, Chunk.document_id.in_(ids or [-1]),
                                           Chunk.tokens >= 25)).all()
    if not chunks:
        raise EvalProblem("There are no passages to write questions from. Add a document first.")
    if not client.practice:
        budget.check_cap(s, app, moment, GENERATE_COUNT * pricing.cost_micros(llm.current_model(s), 1500, 400))
    picked = rng.sample(chunks, min(GENERATE_COUNT, room, len(chunks)))
    documents = {d.id: d for d in s.scalars(select(Document).where(Document.id.in_({c.document_id for c in picked})))}
    added = 0
    for chunk in picked:
        document = documents[chunk.document_id]
        written = practice_case(chunk, rng) if client.practice else claude_case(s, client, user, document, chunk, moment)
        if written is None:
            continue
        span = locate(chunk.text, written.quote)
        if span is None:
            continue  # Claude didn't copy the words exactly: drop it rather than keep a wrong gold
        quote = chunk.text[span[0]:span[1]]
        try:
            add_case(s, user, test_set, written.question, quote, written.answer_notes, False, document.id,
                     source="generated", status="draft")
        except EvalProblem:
            continue
        added += 1
    return added


def practice_case(chunk, rng):
    """Without Claude: a question about the words of one of the passage's longer sentences."""
    from . import sentences
    long_ones = [text for text in sentences.split(chunk.text) if len(text.split()) >= 8 and "|" not in text]
    if not long_ones:
        return None
    sentence = rng.choice(long_ones).strip()
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z-]+", sentence) if w.lower() not in embeddings.STOP_WORDS]
    topic = " ".join(sorted(set(words), key=lambda w: (-len(w), w))[:3]).lower()
    return GeneratedCase(question=f"What do the documents say about {topic}?", quote=sentence, answer_notes=sentence)


def claude_case(s, client, user, document, chunk, moment):
    content = f"<document>{document.title}</document>\n<passage>\n{chunk.text}\n</passage>"
    try:
        reply = client.ask(llm.current_model(s), prompt("generate"), [{"role": "user", "content": content}],
                           GeneratedCase, effort=JUDGE_EFFORT)
    except llm.LLMError as problem:
        if problem.reply is not None:
            budget.record(s, user, "claude", "generate", problem.reply.cost_micros(), moment)
        raise EvalProblem(problem.message) from problem
    budget.record(s, user, "claude", "generate", reply.cost_micros(), moment)
    try:
        return GeneratedCase.model_validate_json(reply.text)
    except ValueError:
        return None


# ---------- Starting a run ----------

def estimate(s, app, test_set, kind, chunk_set, k, rerank):
    """What a run should cost, in micro-dollars (0 with practice services)."""
    cases = len(kept(test_set))
    cost = 0
    if chunk_set.embed_model != embeddings.PRACTICE_MODEL:
        cost += pricing.voyage_cost_micros(chunk_set.embed_model, 40 * cases)
    if kind == "answer" and not llm.is_practice(app):
        sizes = indexing.sizes(s, chunk_set)
        passage = sizes[1] if sizes else chunk_set.size
        model = llm.current_model(s)
        cost += cases * (pricing.cost_micros(model, 900 + k * (passage + 40), 600)    # the answer
                         + pricing.cost_micros(model, 1400, 400))                    # the judge
    return cost


def running(s, user, moment):
    return s.scalar(select(EvalRun).where(EvalRun.user_id == user.id, EvalRun.status == "running",
                                          EvalRun.updated_at >= moment - STALE_AFTER))


def expire_stale(s, user, moment):
    """Runs whose thread stopped answering (the server restarted) are marked failed."""
    for found in s.scalars(select(EvalRun).where(EvalRun.user_id == user.id, EvalRun.status == "running",
                                                 EvalRun.updated_at < moment - STALE_AFTER)):
        found.status, found.error = "failed", "The run stopped (the server restarted). Start it again."


def check_start(s, app, user, test_set, kind, chunk_set, k, rerank, moment):
    """Raise EvalProblem if this run can't start now; else count it against today's runs."""
    if not kept(test_set):
        raise EvalProblem("This test set has no kept questions yet.")
    if running(s, user, moment) is not None:
        raise EvalProblem("A run is still going. Wait for it to finish first.")
    if chunk_set.status == "indexing":
        raise EvalProblem("This index is still being built. Run the test when it is ready.")
    practice = llm.is_practice(app)
    cost = estimate(s, app, test_set, kind, chunk_set, k, rerank)
    if cost:
        try:
            budget.check_cap(s, app, moment, cost)
        except budget.OverBudget as stop:
            raise EvalProblem(str(stop)) from stop
    if kind == "answer" and not practice:
        if user.is_demo:
            raise EvalProblem("The demo can't run answer tests with Claude. The sample run shows what one looks like.")
        if not user.is_admin and not limits.hit(s, f"eval-answer:{user.id}", ANSWER_RUNS_PER_DAY, 86400, moment):
            raise EvalProblem(f"You can run {ANSWER_RUNS_PER_DAY} answer tests a day. Please try again tomorrow.")
    elif not user.is_admin and not limits.hit(s, f"eval-retrieval:{user.id}", RETRIEVAL_RUNS_PER_DAY, 86400, moment):
        raise EvalProblem(f"You can run {RETRIEVAL_RUNS_PER_DAY} search tests a day. Please try again tomorrow.")
    return cost


def new_run(s, app, user, test_set, kind, chunk_set, mode, k, rerank, cost=0, sample=False, moment=None):
    moment = moment or utcnow()
    practice = kind == "answer" and llm.is_practice(app)
    found = EvalRun(user_id=user.id, test_set_id=test_set.id, kind=kind, chunk_set_id=chunk_set.id,
                    index_name=chunk_set.name, index_how=f"{indexing.describe(chunk_set)} · {embeddings.label(chunk_set.embed_model)}",
                    mode=mode, k=k, rerank=rerank, practice=practice or (kind == "retrieval"
                                                                         and chunk_set.embed_model == embeddings.PRACTICE_MODEL),
                    model="" if kind == "retrieval" or practice else llm.current_model(s),
                    total=len(kept(test_set)), estimate_micros=cost, sample=sample, created_at=moment, updated_at=moment)
    s.add(found)
    s.flush()
    prune(s, user)
    return found


def prune(s, user):
    """Keep the newest RUNS_KEPT runs (a running one always stays)."""
    old = s.scalars(select(EvalRun).where(EvalRun.user_id == user.id, EvalRun.status != "running")
                    .order_by(EvalRun.created_at.desc(), EvalRun.id.desc()).offset(RUNS_KEPT)).all()
    for found in old:
        s.delete(found)


def launch(app, run_id):
    """Run it in the background (straight away in tests, and when nothing is paid for)."""
    s = db.new_session(app)
    try:
        found = s.get(EvalRun, run_id)
        quick = found.kind == "retrieval" and found.practice or found.kind == "answer" and found.practice
    finally:
        s.close()
    indexing.launch(app, guarded, run_id, inline=quick)


def guarded(app, run_id):
    """The background job, with its own guard: a crash marks the run failed (never an index)."""
    s = db.new_session(app)
    try:
        execute(s, app, run_id)
    except Exception:
        log.exception("Eval run %s crashed", run_id)
        s.rollback()
        found = s.get(EvalRun, run_id)
        if found is not None and found.status == "running":
            fail(found, "Something went wrong during the run. Please try again.")
            s.commit()
    finally:
        s.close()


def fail(found, words):
    found.status, found.error, found.finished_at = "failed", words, utcnow()


# ---------- Running ----------

def execute(s, app, run_id, client=None, commit=True):
    """Put every kept question through the run's settings, saving after each one."""
    found = s.get(EvalRun, run_id)
    if found is None or found.status != "running":
        return
    user = s.get(User, found.user_id)
    chunk_set = s.get(ChunkSet, found.chunk_set_id) if found.chunk_set_id else None
    test_set = found.test_set
    if chunk_set is None:
        fail(found, "The index this run uses was deleted.")
        answers.save(s, commit)
        return
    client = client or llm.client_for(app)
    searched = document_ids(s, test_set)
    for n, case in enumerate(kept(test_set), start=1):
        moment = utcnow()
        try:
            if found.kind == "answer":
                result = answer_case(s, app, user, found, chunk_set, case, searched, client, moment)
            else:
                result = retrieval_case(s, app, user, found, chunk_set, case, searched, moment)
        except EvalProblem as problem:
            fail(found, f"Question {n}: {problem}")
            found.metrics = json.dumps(summary(found.kind, found.results))
            answers.save(s, commit)
            return
        result.n = n
        found.results.append(result)
        found.done, found.updated_at = n, utcnow()
        found.cost_micros += result.cost_micros
        answers.save(s, commit)
    found.metrics = json.dumps(summary(found.kind, found.results))
    found.status, found.finished_at, found.updated_at = "done", utcnow(), utcnow()
    answers.save(s, commit)


def search_case(s, app, user, run, chunk_set, case, searched, moment):
    """The search part of a case: an EvalResult with its retrieval scores, and the hits."""
    started = time.perf_counter()
    try:
        found = retrieval.search(s, app, user, chunk_set, case.question, run.mode, run.k, run.rerank, searched, moment)
    except retrieval.SearchProblem as problem:
        raise EvalProblem(str(problem)) from problem
    golds = golds_of(case)
    places = [lab.place_of(hit) for hit in found.hits]
    first, recall, rr, ndcg, per_hit = score(places, golds, run.k)
    shown = {d.id: d for d in s.scalars(select(Document).where(
        Document.id.in_({hit.chunk.document_id for hit in found.hits} or {-1})))}
    hits = [{"document_id": hit.chunk.document_id, "title": shown[hit.chunk.document_id].title,
             "page": hit.chunk.page if shown[hit.chunk.document_id].has_pages else None,
             "heading": hit.chunk.heading, "start": hit.chunk.start_char,
             "end": hit.chunk.end_char, "golds": golds_found, "text": hit.chunk.text[:700]}
            for hit, golds_found in zip(found.hits, per_hit)]
    result = EvalResult(case_id=case.id, question=case.question, unanswerable=case.unanswerable, golds=len(golds),
                        weak=found.weak, hits=json.dumps(hits), first_rank=first, recall=recall, rr=rr, ndcg=ndcg,
                        cost_micros=found.cost_micros)
    result.took_ms = int((time.perf_counter() - started) * 1000)
    return result, found, golds


def retrieval_case(s, app, user, run, chunk_set, case, searched, moment):
    return search_case(s, app, user, run, chunk_set, case, searched, moment)[0]


def answer_case(s, app, user, run, chunk_set, case, searched, client, moment):
    """The whole chain for one case: search, answer with citations, then the judge."""
    started = time.perf_counter()
    result, found, golds = search_case(s, app, user, run, chunk_set, case, searched, moment)
    if found.weak:
        result.answer = f"{answers.ABSTAIN} Nothing found comes close to the question."
        written, places, documents = None, [], {}
    else:
        if not client.practice:
            try:
                budget.check_cap(s, app, moment)
            except budget.OverBudget as stop:
                raise EvalProblem(str(stop)) from stop
        documents = {d.id: d for d in s.scalars(select(Document).where(
            Document.id.in_({hit.chunk.document_id for hit in found.hits})))}
        blocks, places = answers.search_results(found.hits, documents)
        messages = [{"role": "user", "content": blocks + [{"type": "text", "text": case.question}]}]
        written = None
        try:
            for kind, value in client.stream_answer(run.model or llm.current_model(s), answers.prompt("answer"),
                                                    messages, effort=answers.chat_effort(s)):
                if kind == "answer":
                    written = value
        except llm.LLMError as problem:
            if problem.reply is not None:
                budget.record(s, user, "claude", "eval", problem.reply.cost_micros(), moment)
            raise EvalProblem(problem.message) from problem
        cost = 0 if client.practice else written.cost_micros()
        budget.record(s, user, "claude", "eval", cost, moment)
        result.cost_micros += cost
        result.answer = written.text.strip() or answers.ABSTAIN

    citations, claims = [], []
    if written is not None:
        cited_by_block = {}
        for b, _, _, i, start, end in answers.cited_places(written, places):
            document = documents[found.hits[i].chunk.document_id]
            place = (document.id, start, end)
            right = any(lab.same_place(place, gold) for gold in golds)
            citations.append({"n": i + 1, "document_id": document.id, "title": document.title, "start": start,
                              "end": end, "text": document.text[start:end][:600], "right": right})
            cited_by_block.setdefault(b, []).append(document.text[start:end])
        for b, block in enumerate(written.blocks):
            if len(re.findall(r"[A-Za-z0-9]+", block["text"])) >= 4:
                claims.append({"n": len(claims) + 1, "text": clean(block["text"]), "cited": cited_by_block.get(b, [])})
    result.abstained = result.answer.startswith(answers.ABSTAIN) and not citations
    result.citations = json.dumps(citations)
    result.abstain_right = result.abstained == case.unanswerable
    if not case.unanswerable:
        result.cited_right = any(c["right"] for c in citations)

    if result.abstained:
        result.correct = 2 if case.unanswerable else 0
        result.note = ("Right: the documents can't answer it." if case.unanswerable
                       else "It said the documents don't say, but they do.")
    else:
        verdict, cost = judge(s, app, user, client, case, claims, moment)
        result.cost_micros += cost
        supported = {claim.n for claim in verdict.claims if claim.supported}
        result.grounded = len(supported & {c["n"] for c in claims}) / len(claims) if claims else None
        result.correct = max(0, min(2, verdict.correct))
        result.note = clean(verdict.note, 400)
        for claim in claims:
            claim["supported"] = claim["n"] in supported
        result.citations = json.dumps(citations)
    result.hits = json.dumps({"hits": json.loads(result.hits), "claims": claims})
    result.took_ms = int((time.perf_counter() - started) * 1000)
    return result


def expected_of(case):
    if case.unanswerable:
        return "The documents can't answer this question. A right answer says they don't say."
    return case.expected or " / ".join(quotes_of(case))


def judge(s, app, user, client, case, claims, moment):
    """The judge's Verdict on an answer's claims, and its cost. Practice mode judges by shared words."""
    if client.practice:
        return practice_verdict(case, claims), 0
    lines = []
    for claim in claims:
        cited = " / ".join(clean(text, 500) for text in claim["cited"]) or "no citation"
        lines.append(f"{claim['n']}. {claim['text']}\n   Cited words: {cited}")
    content = (f"<question>{case.question}</question>\n<right_answer>{expected_of(case)}</right_answer>\n"
               f"<claims>\n" + "\n".join(lines) + "\n</claims>")
    try:
        reply = client.ask(llm.current_model(s), prompt("judge"), [{"role": "user", "content": content}], Verdict,
                           effort=JUDGE_EFFORT)
    except llm.LLMError as problem:
        if problem.reply is not None:
            budget.record(s, user, "claude", "judge", problem.reply.cost_micros(), moment)
        raise EvalProblem(f"The judge: {problem.message}") from problem
    cost = reply.cost_micros()
    budget.record(s, user, "claude", "judge", cost, moment)
    try:
        return Verdict.model_validate_json(reply.text), cost
    except ValueError as problem:
        raise EvalProblem("The judge's answer couldn't be read.") from problem


def share(words, of):
    """The share of `of`'s words that are in `words` (their roots, without common words)."""
    wanted = set(retrieval.terms(of))
    return len(wanted & set(retrieval.terms(words))) / len(wanted) if wanted else 0.0


def practice_verdict(case, claims):
    """Without Claude: a claim is supported when most of its words are in what it cites, and the
    answer is graded by how many of the right answer's words it has. It only counts words."""
    graded = [Claim(n=claim["n"], supported=bool(claim["cited"]) and share(" ".join(claim["cited"]), claim["text"]) >= 0.6)
              for claim in claims]
    if case.unanswerable:
        return Verdict(claims=graded, correct=0, note="It answered, but the documents can't answer this question.")
    said = " ".join(claim["text"] for claim in claims)
    overlap = share(said, expected_of(case))
    correct = 2 if overlap >= 0.6 else 1 if overlap >= 0.3 else 0
    note = f"Practice judge: the answer has {round(overlap * 100)}% of the right answer's words."
    return Verdict(claims=graded, correct=correct, note=note)


# ---------- Showing runs ----------

def result_parts(result):
    """(hits, claims) of a result: answer runs keep their claims beside the hits."""
    data = json.loads(result.hits or "[]")
    if isinstance(data, dict):
        return data.get("hits", []), data.get("claims", [])
    return data, []


HEADING_MARK = re.compile(r"(?m)^#{1,4} ")


def passage_html(hit, golds):
    """A found passage for the drill-down: its words with the gold quotes marked, its lines kept,
    and Markdown heading marks taken off. `golds` are (document_id, start, end)."""
    from markupsafe import Markup
    from .sources import marked
    ranges = [(start, end) for document_id, start, end in golds if document_id == hit["document_id"]]
    html, _ = marked(hit["text"], hit["start"], ranges)
    return Markup(HEADING_MARK.sub("", str(html)))


def progress(found, moment=None):
    """For the progress bar: {finished, words, total, done}."""
    words = {"running": f"Question {min(found.done + 1, found.total)} of {found.total}",
             "done": "Finished", "failed": found.error or "It failed."}[found.status]
    return {"finished": found.status != "running", "words": words, "total": found.total, "done": found.done,
            "status": found.status}


def runs_of(s, user, test_set=None):
    query = select(EvalRun).where(EvalRun.user_id == user.id)
    if test_set is not None:
        query = query.where(EvalRun.test_set_id == test_set.id)
    return s.scalars(query.order_by(EvalRun.created_at.desc(), EvalRun.id.desc())).all()


def label(found):
    """A run's settings in a few words: "Hybrid · top 5 · Main index"."""
    bits = [retrieval.MODES.get(found.mode, found.mode), f"top {found.k}"]
    if found.rerank:
        bits.append("reranked")
    bits.append(found.index_name or "deleted index")
    return " · ".join(bits)


def compare_rows(a, b):
    """[(key, name, note, a value, b value, difference)] for the scores both runs have."""
    ma, mb = metrics_of(a), metrics_of(b)
    rows = []
    for key, name, note, kinds in METRICS:
        if a.kind not in kinds or b.kind not in kinds:
            continue
        va, vb = ma.get(key), mb.get(key)
        if va is None and vb is None:
            continue
        if a.k == b.k:
            name, note = name.replace("@k", f"@{a.k}"), note.replace("top k", f"top {a.k}")
        rows.append((key, name, note, va, vb,
                     None if va is None or vb is None else vb - va))
    return rows


def change_words(key, difference):
    """B minus A, in words: "+12 points" for a percentage, "+0.08" for a score."""
    if difference is None:
        return "–"
    if key in AS_SCORE:
        return "same" if abs(difference) < 0.005 else f"{difference:+.2f}"
    points = round(difference * 100)
    return "same" if points == 0 else f"{points:+d} point{'s' if abs(points) != 1 else ''}"


def case_outcome(found, result):
    """One case in one run, in a few words, and a number to compare it by (higher is better)."""
    if found.kind == "answer":
        points = result.correct if result.correct is not None else -1
        return f"{points} of 2" if points >= 0 else "–", points
    if result.unanswerable:
        return ("Nothing close" if result.weak else "Found something"), (1 if result.weak else 0)
    if result.first_rank is None:
        return "Not found", 0
    return f"Rank {result.first_rank}", 1 / result.first_rank


def case_differences(a, b):
    """[(question, a words, b words, change)] for the questions both runs have: change is
    "better", "worse" or "same" (B against A)."""
    by_case = {result.case_id: result for result in b.results if result.case_id is not None}
    out = []
    for result in a.results:
        other = by_case.get(result.case_id)
        if other is None:
            continue
        words_a, value_a = case_outcome(a, result)
        words_b, value_b = case_outcome(b, other)
        change = "same" if abs(value_a - value_b) < 1e-9 else "better" if value_b > value_a else "worse"
        out.append((result, words_a, words_b, change))
    return out


def chart_bars(rows):
    """The comparison chart's bars: for each row, (name, [(letter, value, rounded width %, square
    width %, words)]). The square part keeps the bar's start square: only its end is rounded."""
    out = []
    for key, name, _, va, vb, _ in rows:
        bars = []
        for letter, value in (("A", va), ("B", vb)):
            width = round(max(0.0, min(1.0, value or 0.0)) * 100, 2)
            bars.append((letter, value, width, round(width / 2, 2), show(key, value)))
        out.append((name, bars))
    return out


def admin_numbers(s, moment):
    """The Admin overview: today's spending, answers this week, and recent failures (no question text)."""
    from .models import Message, UsageEntry
    today = moment.date()
    spend = s.execute(select(UsageEntry.service, UsageEntry.what, func.count(), func.sum(UsageEntry.cost_micros))
                      .where(UsageEntry.day == today).group_by(UsageEntry.service, UsageEntry.what)
                      .order_by(func.sum(UsageEntry.cost_micros).desc())).all()
    week = moment - timedelta(days=7)
    answered = s.execute(select(Message.status, Message.abstained, Message.practice, func.count(),
                                func.avg(Message.took_ms))
                         .where(Message.role == "assistant", Message.created_at >= week, Message.sample.is_(False))
                         .group_by(Message.status, Message.abstained, Message.practice)).all()
    failures = s.execute(select(Message.created_at, Message.error)
                         .where(Message.role == "assistant", Message.status == "failed", Message.sample.is_(False))
                         .order_by(Message.created_at.desc()).limit(10)).all()
    days = s.execute(select(UsageEntry.day, func.sum(UsageEntry.cost_micros)).where(UsageEntry.day > today - timedelta(days=7))
                     .group_by(UsageEntry.day).order_by(UsageEntry.day.desc())).all()
    runs = s.scalars(select(EvalRun).where(EvalRun.sample.is_(False)).order_by(EvalRun.created_at.desc()).limit(8)).all()
    users = s.execute(select(User.is_demo, func.count()).group_by(User.is_demo)).all()
    return {"spend": spend, "answered": answered, "failures": failures, "days": days, "runs": runs,
            "people": sum(n for demo, n in users if not demo), "demos": sum(n for demo, n in users if demo)}
