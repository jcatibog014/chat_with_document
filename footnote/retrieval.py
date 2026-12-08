"""Retrieval: finding the passages that answer a question.

Three ways to rank passages, and a fourth step that can reorder the best of them:

1. **Meaning (vector search).** The question is embedded with the same model as the
   index (as a "query"), and every passage gets the COSINE of its vector and the
   question's: 1 = the same direction, 0 = unrelated. All the vectors sit in one numpy
   matrix, so this is a single matrix-times-vector: about a millisecond for 5,000
   passages. (A big site would use a vector index such as pgvector; this one is small.)

2. **Words (BM25).** The classic keyword score, written out by hand below. A passage
   scores for each question word it contains, more when:
   - the word is RARE in the library (IDF: "brownout" tells more than "battery"),
   - it is said more often in the passage, with diminishing returns (k1 = 1.2),
   - the passage is SHORT (b = 0.75: a word in 40 words means more than in 400).
   Words are lowercased and given a rough root ("leaves" -> "leav"); common words
   ("the", "how", "do") are skipped.

3. **Hybrid (Reciprocal Rank Fusion).** Cosines and BM25 scores aren't on the same
   scale, so RRF ignores the scores and adds up RANKS: each list gives a passage
   1 / (60 + its rank). A passage near the top of BOTH lists wins; one that only one
   list found can still make it. 60 is the usual constant: it keeps the first place
   from counting much more than the fifth.

4. **Reranking (optional, reranking.py).** The best 20 are read again together with
   the question, and reordered.

Every hit keeps all its numbers (cosine and rank, BM25 and rank, fused score,
rerank score), so the page can show WHY a passage came up.

When even the best passage is far from the question (its cosine is under a FLOOR
for that model), the result is marked WEAK: later, the chat says "the documents
don't say" instead of answering from a passage that doesn't fit.

What is searched is loaded once and kept in memory (`IndexData`), until the index
changes.
"""
import math
import re
import threading
import time
from collections import Counter, OrderedDict, defaultdict
from dataclasses import dataclass, field

import numpy as np
from markupsafe import Markup, escape
from sqlalchemy import func, select

from . import budget, embeddings, indexing, limits, pricing, reranking
from .models import Chunk, Document

MODES = {"hybrid": "Hybrid", "vector": "Meaning", "keyword": "Words"}
MODE_NOTES = {
    "hybrid": "Both lists, fused by rank",
    "vector": "Embeddings: close in meaning",
    "keyword": "BM25: the question's words",
}
TOP_KS = (3, 5, 10, 20)
DEFAULT_K = 5
POOL = 50                 # how far down each list RRF looks
RRF_K = 60
K1, B = 1.2, 0.75
CACHE_SIZE = 4            # indexes kept in memory
SEARCHES_PER_DAY = 200    # paid searches (Voyage embeds the question or reranks), per account
DEMO_SEARCHES_PER_DAY = 100
# The cosine under which even the best passage is a weak match. Practice vectors share
# fewer features, so their cosines run lower than Voyage's.
FLOORS = {embeddings.PRACTICE_MODEL: 0.18}
VOYAGE_FLOOR = 0.35
COVERAGE_FLOOR = 0.5       # words search: the best passage holds at least half the question's words
SKIP = embeddings.STOP_WORDS   # common words and question words
WORD = re.compile(r"[a-z0-9]+")


class SearchProblem(Exception):
    """The search couldn't run. The message is for the page."""


def terms(text):
    """The words BM25, the practice reranker and highlighting look at: lowercase roots,
    without the common words."""
    return [embeddings.stem(word) for word in WORD.findall(text.lower()) if word not in SKIP]


def floor_of(model):
    return FLOORS.get(model, VOYAGE_FLOOR)


# ---------- What is searched, in memory ----------

@dataclass
class IndexData:
    ids: np.ndarray          # chunk ids, one per row
    doc_ids: np.ndarray
    matrix: np.ndarray       # one vector per row (zeros where not embedded yet)
    embedded: np.ndarray     # True where the row has a vector
    postings: dict           # term -> [(row, times in the passage)]
    lengths: np.ndarray      # terms in each passage
    texts: list              # what the reranker reads

    @property
    def size(self):
        return len(self.ids)

    @property
    def average_length(self):
        return float(self.lengths.mean()) if self.size else 0.0


def load_index(s, chunk_set):
    rows = s.execute(select(Chunk.id, Chunk.document_id, Chunk.heading, Chunk.text, Chunk.embedding, Document.title)
                     .join(Document, Document.id == Chunk.document_id)
                     .where(Chunk.chunk_set_id == chunk_set.id).order_by(Chunk.id)).all()
    return make_index(rows, chunk_set.dims)


def make_index(rows, dims):
    """IndexData from rows with id, document_id, title, heading, text and embedding (bytes or None).
    Each passage's words for BM25 are its document's title, its headings and its text."""
    matrix = np.zeros((len(rows), dims), np.float32)
    embedded = np.zeros(len(rows), bool)
    postings, lengths, texts = defaultdict(list), np.zeros(len(rows), np.float32), []
    for at, row in enumerate(rows):
        if row.embedding is not None:
            vector = embeddings.from_blob(row.embedding)
            if len(vector) == dims:
                matrix[at], embedded[at] = vector, True
        words = Counter(terms(f"{row.title} {row.heading} {row.text}"))
        for term, times in words.items():
            postings[term].append((at, times))
        lengths[at] = sum(words.values())
        texts.append(indexing.embed_text(row.title, row.heading, row.text))
    return IndexData(np.array([row.id for row in rows], np.int64), np.array([row.document_id for row in rows], np.int64),
                     matrix, embedded, dict(postings), lengths, texts)


def index_data(s, app, chunk_set):
    """The index in memory, loaded again only when something in it changed."""
    count, done, last = s.execute(select(func.count(Chunk.id), func.count(Chunk.embedding), func.max(Chunk.id))
                                  .where(Chunk.chunk_set_id == chunk_set.id)).one()
    renamed = s.scalar(select(func.max(Document.updated_at)).where(Document.user_id == chunk_set.user_id))
    key = (chunk_set.id, count, done, last, chunk_set.updated_at, renamed, chunk_set.dims)
    cache = app.extensions.setdefault("search_cache", {"lock": threading.Lock(), "items": OrderedDict()})
    with cache["lock"]:
        items = cache["items"]
        found = items.get(chunk_set.id)
        if found is not None and found[0] == key:
            items.move_to_end(chunk_set.id)
            return found[1]
    data = load_index(s, chunk_set)
    with cache["lock"]:
        items[chunk_set.id] = (key, data)
        items.move_to_end(chunk_set.id)
        while len(items) > CACHE_SIZE:
            items.popitem(last=False)
    return data


# ---------- The three rankings ----------

def ranked(scores, allowed, most):
    """Rows in order of score (best first), only allowed rows, at most `most`."""
    rows = np.flatnonzero(allowed)
    if not len(rows):
        return []
    top = rows[np.argsort(-scores[rows], kind="stable")][:most]
    return [int(row) for row in top]


def vector_scores(data, query_vector):
    """The cosine of every passage with the question (both have length 1: a dot product)."""
    return data.matrix @ np.asarray(query_vector, np.float32)


def bm25_scores(data, query_terms):
    """BM25 for every passage: the sum, over the question's words, of
    idf x times x (k1 + 1) / (times + k1 x (1 - b + b x length / average length))."""
    scores = np.zeros(data.size, np.float32)
    n, average = data.size, data.average_length or 1.0
    for term in set(query_terms):
        found = data.postings.get(term)
        if not found:
            continue
        idf = math.log(1 + (n - len(found) + 0.5) / (len(found) + 0.5))
        for row, times in found:
            scores[row] += idf * times * (K1 + 1) / (times + K1 * (1 - B + B * data.lengths[row] / average))
    return scores


def word_coverage(data, row, query_terms):
    """The share of the question's (different) words that this passage holds."""
    wanted = set(query_terms)
    if not wanted:
        return 0.0
    held = sum(1 for term in wanted if any(at == row for at, _ in data.postings.get(term, ())))
    return held / len(wanted)


def rrf(*lists, k=RRF_K):
    """Reciprocal Rank Fusion: {row: sum of 1 / (k + rank)} over the lists (ranks from 1)."""
    fused = defaultdict(float)
    for rows in lists:
        for rank, row in enumerate(rows, start=1):
            fused[row] += 1 / (k + rank)
    return dict(fused)


# ---------- A search ----------

@dataclass
class Hit:
    chunk_id: int
    rank: int
    vector: float | None = None       # cosine with the question
    vector_rank: int | None = None
    keyword: float | None = None      # BM25
    keyword_rank: int | None = None
    fused: float | None = None        # RRF
    rerank: float | None = None
    before_rerank: int | None = None  # its place before reranking
    chunk: Chunk | None = None


@dataclass
class SearchResult:
    query: str
    mode: str
    k: int
    hits: list
    searched: int                 # passages searched
    waiting: int                  # passages not embedded yet (meaning search can't see them)
    weak: bool
    floor: float
    best: float | None            # the best cosine
    timings: dict                 # step -> milliseconds
    cost_micros: int = 0
    tokens: int = 0
    reranker: str | None = None
    embed_model: str = ""
    query_terms: list = field(default_factory=list)


def searches_allowed(user):
    return DEMO_SEARCHES_PER_DAY if user.is_demo else SEARCHES_PER_DAY


def search(s, app, user, chunk_set, query, mode="hybrid", k=DEFAULT_K, rerank=False, document_ids=None, moment=None):
    """Find the k passages that best answer `query`, in this index. The caller commits
    (the ledger and the daily count are written to the session)."""
    from .dates import utcnow
    moment = moment or utcnow()
    query = " ".join(query.split())[:500]
    mode = mode if mode in MODES else "hybrid"
    k = k if k in TOP_KS else DEFAULT_K
    timings, clock = {}, time.perf_counter()

    def lap(step):
        nonlocal clock
        now = time.perf_counter()
        timings[step] = round((now - clock) * 1000, 1)
        clock = now

    data = index_data(s, app, chunk_set)
    # None: every document. An empty list: none (a chat whose documents were all deleted).
    allowed = np.ones(data.size, bool) if document_ids is None else np.isin(data.doc_ids, list(document_ids))
    lap("load")

    embedder = None
    if mode != "keyword":
        try:
            embedder = embeddings.embedder_for(app, chunk_set.embed_model, chunk_set.dims)
        except embeddings.EmbedError as problem:
            raise SearchProblem(problem.message) from problem
    ranker = reranking.reranker_for(app, user) if rerank else None
    paid = (embedder is not None and not embedder.practice) or (ranker is not None and not ranker.practice)
    if paid:
        estimate = (pricing.voyage_cost_micros(chunk_set.embed_model, 100)
                    + (pricing.voyage_cost_micros(ranker.model, 20 * 400) if ranker else 0))
        try:
            budget.check_cap(s, app, moment, estimate)
        except budget.OverBudget as stop:
            raise SearchProblem(str(stop)) from stop
        if not user.is_admin and not limits.hit(s, f"search:{user.id}", searches_allowed(user), 86400, moment):
            raise SearchProblem(f"You can run {searches_allowed(user)} searches a day with Voyage, and you've "
                                f"used them. Words search is still free.")

    query_terms = terms(query)
    cost = tokens = 0
    vector_rows, keyword_rows, cosines, bm25 = [], [], None, None
    if mode != "keyword":
        try:
            embedded = embedder.embed([query], "query")
        except embeddings.EmbedError as problem:
            raise SearchProblem(problem.message) from problem
        if not embedder.practice:
            tokens += embedded.tokens
            cost += pricing.voyage_cost_micros(chunk_set.embed_model, embedded.tokens)
        lap("embed")
        cosines = vector_scores(data, embedded.vectors[0])
        vector_rows = ranked(cosines, allowed & data.embedded, POOL)
        lap("vector")
    if mode != "vector":
        bm25 = bm25_scores(data, query_terms)
        keyword_rows = ranked(bm25, allowed & (bm25 > 0), POOL)
        lap("keyword")

    if mode == "vector":
        order = vector_rows
        fused = {}
    elif mode == "keyword":
        order = keyword_rows
        fused = {}
    else:
        fused = rrf(vector_rows, keyword_rows)
        order = sorted(fused, key=lambda row: (-fused[row], row))
        lap("fuse")

    vector_place = {row: rank for rank, row in enumerate(vector_rows, start=1)}
    keyword_place = {row: rank for rank, row in enumerate(keyword_rows, start=1)}

    def hit(row, rank):
        return Hit(int(data.ids[row]), rank,
                   vector=None if cosines is None or not data.embedded[row] else round(float(cosines[row]), 4),
                   vector_rank=vector_place.get(row),
                   keyword=None if bm25 is None or row not in keyword_place else round(float(bm25[row]), 3),
                   keyword_rank=keyword_place.get(row),
                   fused=round(fused[row], 5) if row in fused else None)

    if ranker is not None and order:
        pool = order[:reranking.CANDIDATES]
        try:
            judged = ranker.rerank(query, [data.texts[row] for row in pool])
        except embeddings.EmbedError as problem:
            raise SearchProblem(problem.message) from problem
        if not ranker.practice:
            tokens += judged.tokens
            cost += pricing.voyage_cost_micros(ranker.model, judged.tokens)
        places = sorted(range(len(pool)), key=lambda i: (-judged.scores[i], i))
        hits = []
        for rank, i in enumerate(places[:k], start=1):
            found = hit(pool[i], rank)
            found.rerank, found.before_rerank = round(judged.scores[i], 4), i + 1
            hits.append(found)
        lap("rerank")
    else:
        hits = [hit(row, rank) for rank, row in enumerate(order[:k], start=1)]

    chunks = {chunk.id: chunk for chunk in s.scalars(select(Chunk).where(Chunk.id.in_([h.chunk_id for h in hits])))}
    for found in hits:
        found.chunk = chunks.get(found.chunk_id)
    hits = [found for found in hits if found.chunk is not None]

    best = float(cosines[vector_rows[0]]) if vector_rows else None
    floor = floor_of(chunk_set.embed_model)
    coverage = word_coverage(data, keyword_rows[0], query_terms) if keyword_rows else 0.0
    # Weak: nothing found, or the closest passage in meaning is still far. Words search has
    # no cosine to judge by, so there the best passage must hold at least half the question's
    # words (with no vectors yet, hybrid goes by its words too).
    if not hits:
        weak = True
    elif best is not None:
        weak = best < floor
    else:
        weak = mode == "vector" or coverage < COVERAGE_FLOOR
    if cost:
        budget.record(s, user, "voyage", "search", cost, moment)
    timings["total"] = round(sum(timings.values()), 1)
    return SearchResult(query, mode, k, hits, searched=int(allowed.sum()), waiting=int((allowed & ~data.embedded).sum()),
                        weak=weak, floor=floor, best=round(best, 4) if best is not None else None, timings=timings,
                        cost_micros=cost, tokens=tokens, reranker=ranker.model if ranker else None,
                        embed_model=chunk_set.embed_model, query_terms=query_terms)


# ---------- Showing it ----------

def highlight(text, query_terms):
    """The text, safe for HTML, with the question's words in <mark>."""
    wanted = set(query_terms)
    if not wanted:
        return escape(text)
    out, at = [], 0
    for found in re.finditer(r"[A-Za-z0-9]+", text):
        word = found.group().lower()
        if word in SKIP or embeddings.stem(word) not in wanted:
            continue
        out.append(escape(text[at:found.start()]))
        out.append(Markup("<mark>") + escape(found.group()) + Markup("</mark>"))
        at = found.end()
    out.append(escape(text[at:]))
    return Markup("").join(out)
