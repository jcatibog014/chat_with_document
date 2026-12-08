"""The Evaluation Suite (evals.py, views/evals.py, views/admin.py): gold quotes, the scores,
retrieval and answer runs, writing questions, comparing runs, limits, and the Admin overview."""
import json
import math
import random
from datetime import timedelta
from types import SimpleNamespace

import pytest

from page_turner import budget, db, evals
from page_turner.dates import utcnow
from page_turner.models import ChunkSet, Collection, Document, EvalRun, Message, TestCase, TestSet, UsageEntry, User

from .conftest import browser, make_user, post, text, words
from .test_chats import claude, library, start  # noqa: F401 (fixtures)

VACATION = "Regular employees earn fifteen vacation days a year."
RED_LIGHT = "A red light means a fault: the battery has stopped."


# ---------- Gold places ----------

def test_a_quote_is_found_whatever_its_spaces_and_capitals():
    body = "Leave\n\nRegular employees earn fifteen\nvacation days a year. More."
    assert evals.locate(body, "regular employees earn   FIFTEEN vacation days") == (7, 51)
    assert evals.locate(body, "vacation days a year.") is not None
    assert evals.locate(body, "More") is not None and evals.locate(body, "Fewer") is None
    assert evals.locate(body, "Leave.") == (0, 5)     # a full stop the text doesn't have
    assert evals.locate(body, "   ") is None


# ---------- Scores, worked by hand ----------

def gold(start, end, document_id=1):
    return document_id, start, end


def test_one_gold_found_second():
    first, recall, rr, ndcg, per_hit = evals.score([gold(500, 600), gold(0, 100)], [gold(10, 40)], 5)
    assert (first, recall, rr) == (2, 1.0, 0.5)
    assert ndcg == pytest.approx(1 / math.log2(3))          # 0.631: the gain lost one rank
    assert per_hit == [[], [0]]


def test_two_golds_found_second_and_third():
    places = [gold(500, 600), gold(0, 100), gold(200, 300)]
    first, recall, rr, ndcg, _ = evals.score(places, [gold(10, 40), gold(210, 240)], 5)
    assert (first, recall, rr) == (2, 1.0, 0.5)
    assert ndcg == pytest.approx((1 / math.log2(3) + 1 / math.log2(4)) / (1 + 1 / math.log2(3)))   # 0.693


def test_one_passage_holding_both_golds_first_is_perfect():
    first, recall, rr, ndcg, per_hit = evals.score([gold(0, 300)], [gold(10, 40), gold(210, 240)], 5)
    assert (first, recall, rr, ndcg) == (1, 1.0, 1.0, 1.0)
    assert per_hit == [[0, 1]]


def test_half_the_golds_found():
    first, recall, rr, ndcg, _ = evals.score([gold(0, 100)], [gold(10, 40), gold(900, 950)], 5)
    assert (first, recall, rr) == (1, 0.5, 1.0)
    assert ndcg == pytest.approx(1 / (1 + 1 / math.log2(3)))   # 0.613


def test_a_gold_below_the_top_k_or_in_another_document_is_not_found():
    places = [gold(500, 600), gold(600, 700), gold(700, 800), gold(0, 100)]
    assert evals.score(places, [gold(10, 40)], 3)[:4] == (None, 0.0, 0.0, 0.0)
    assert evals.score([gold(0, 100, document_id=2)], [gold(10, 40)], 5)[:4] == (None, 0.0, 0.0, 0.0)


def test_an_unanswerable_question_has_no_search_scores():
    assert evals.score([gold(0, 100)], [], 5)[:4] == (None, None, None, None)


def test_a_runs_scores_average_answerable_and_unanswerable_questions_apart():
    results = [SimpleNamespace(unanswerable=False, first_rank=1, recall=1.0, rr=1.0, ndcg=1.0, weak=False),
               SimpleNamespace(unanswerable=False, first_rank=None, recall=0.0, rr=0.0, ndcg=0.0, weak=True),
               SimpleNamespace(unanswerable=True, first_rank=None, recall=None, rr=None, ndcg=None, weak=True)]
    assert evals.summary("retrieval", results) == {"hit": 0.5, "recall": 0.5, "mrr": 0.5, "ndcg": 0.5, "weak": 1.0}
    assert evals.show("recall", 0.5) == "50%" and evals.show("mrr", 0.5) == "0.50" and evals.show("hit", None) == "–"
    assert evals.change_words("recall", 0.25) == "+25 points" and evals.change_words("mrr", -0.1) == "-0.10"


# ---------- Test sets and their questions ----------

def make_set(client, name="Policy questions", **form):
    response = post(client, "/lab/sets", {"name": name, **form})
    assert response.status_code == 302
    return int(response.headers["Location"].rstrip("/").rsplit("/", 1)[1])


def add(client, set_id, question, quotes="", **form):
    response = post(client, f"/lab/sets/{set_id}/cases", {"question": question, "quotes": quotes, **form})
    client.get("/home")  # read the toast, so later pages don't show it
    return response


def cases_of(app, set_id):
    with app.app_context():
        return db.session().query(TestCase).filter_by(test_set_id=set_id).order_by(TestCase.id).all()


def test_a_question_keeps_where_its_quote_is(app, library):
    client, _ = library
    set_id = make_set(client)
    add(client, set_id, "How many vacation days?", "regular employees earn fifteen\nvacation days a year",
        expected="Fifteen days.")
    with app.app_context():
        s = db.session()
        case = s.query(TestCase).filter_by(test_set_id=set_id).one()
        document = s.get(Document, case.document_id)
        assert document.title == "Leave Policy" and case.status == "kept" and case.source == "written"
        spans = json.loads(case.spans)
        assert [document.text[a:b] for a, b in spans] == ["Regular employees earn fifteen", "vacation days a year"]


def test_a_quote_that_isnt_in_the_document_is_refused(app, library):
    client, _ = library
    set_id = make_set(client)
    response = post(client, f"/lab/sets/{set_id}/cases", {"question": "How many vacation days?",
                                                          "quotes": "twenty vacation days"})
    assert response.status_code == 302 and response.headers["Location"].endswith("#add")
    assert "aren't in any one document" in text(client.get(f"/lab/sets/{set_id}"))
    with app.app_context():
        battery = db.session().query(Document).filter_by(title="Battery Guide").one().id
    post(client, f"/lab/sets/{set_id}/cases", {"question": "How many vacation days?", "quotes": "fifteen vacation days",
                                               "document": battery})
    assert "isn't in Battery Guide" in text(client.get(f"/lab/sets/{set_id}"))
    assert cases_of(app, set_id) == []


def test_an_unanswerable_question_needs_no_quote(app, library):
    client, _ = library
    set_id = make_set(client)
    add(client, set_id, "Where do I park?", unanswerable="1")
    [case] = cases_of(app, set_id)
    assert case.unanswerable and case.document_id is None and case.spans == "[]"
    add(client, set_id, "And this one?")
    assert len(cases_of(app, set_id)) == 1     # an answerable one needs its quote


def test_a_set_about_a_collection_finds_quotes_in_its_documents_only(app, library):
    client, _ = library
    post(client, "/library/collections/new", {"name": "Batteries", "documents": [_doc_id(app, "Battery Guide")]})
    with app.app_context():
        collection_id = db.session().query(Collection).one().id
    set_id = make_set(client, collection=collection_id)
    add(client, set_id, "How many vacation days?", "fifteen vacation days")
    assert cases_of(app, set_id) == []
    add(client, set_id, "What does red mean?", "a red light means a fault")
    assert len(cases_of(app, set_id)) == 1


def _doc_id(app, title):
    with app.app_context():
        return db.session().query(Document).filter_by(title=title).one().id


def test_someone_elses_test_set_and_runs_are_not_found(app, library):
    client, _ = library
    set_id = make_set(client)
    add(client, set_id, "How many vacation days?", VACATION)
    post(client, f"/lab/sets/{set_id}/runs", {"kind": "retrieval"})
    other = browser(app, make_user(app, "juan", "Juan Cruz"))
    run_id = only_run(app).id
    for url in (f"/lab/sets/{set_id}", f"/lab/runs/{run_id}", f"/lab/runs/{run_id}/cases/1"):
        assert other.get(url).status_code == 404
    assert post(other, f"/lab/sets/{set_id}/delete").status_code == 404


# ---------- Runs ----------

def only_run(app, **filters):
    with app.app_context():
        s = db.session()
        found = s.query(EvalRun).filter_by(**filters).order_by(EvalRun.id.desc()).first()
        s.expunge_all()
        return found


def ready_set(client):
    set_id = make_set(client)
    add(client, set_id, "How many vacation days do employees earn?", VACATION, expected="Fifteen days a year.")
    add(client, set_id, "What does a red light on the battery mean?", RED_LIGHT, expected="A fault: the battery stopped.")
    add(client, set_id, "What is the dress code for the Christmas party?", unanswerable="1")
    return set_id


def test_a_retrieval_run_scores_every_question(app, library):
    client, _ = library
    set_id = ready_set(client)
    response = post(client, f"/lab/sets/{set_id}/runs", {"kind": "retrieval", "mode": "hybrid", "k": "3"})
    run = only_run(app)
    assert response.headers["Location"].endswith(f"/lab/runs/{run.id}")
    assert (run.status, run.total, run.done, run.k, run.index_name) == ("done", 3, 3, 3, "Main index")
    metrics = evals.metrics_of(run)
    assert metrics["hit"] == 1.0 and metrics["recall"] == 1.0 and metrics["mrr"] == 1.0
    page = words(client.get(f"/lab/runs/{run.id}"))
    assert "Hit@3" in page and "Recall@3" in page and "Rank 1" in page and "Unanswerable" in page
    case = words(client.get(f"/lab/runs/{run.id}/cases/1"))
    assert "The Gold Quotes" in case and "Holds the gold" in case and "Question 2" in case


def test_a_practice_answer_run_answers_and_judges_for_free(app, library):
    client, _ = library
    set_id = ready_set(client)
    post(client, f"/lab/sets/{set_id}/runs", {"kind": "answer"})
    run = only_run(app)
    assert run.status == "done" and run.practice and run.cost_micros == 0
    metrics = evals.metrics_of(run)
    assert metrics["cited"] == 1.0 and metrics["grounded"] == 1.0
    page = words(client.get(f"/lab/runs/{run.id}"))
    assert "Right citations" in page and "Grounded" in page and "Free" in page
    case = words(client.get(f"/lab/runs/{run.id}/cases/1"))
    assert "What the Judge Checked" in case and "Supported" in case and "Practice judge" in case


def verdict(supported=(True,), correct=2, note="It says fifteen days, as the handbook does."):
    return {"claims": [{"n": n, "supported": ok} for n, ok in enumerate(supported, start=1)],
            "correct": correct, "note": note}


def test_an_answer_run_with_claude_shows_the_cost_first_then_judges(app, library, claude):
    client, user_id = library
    set_id = make_set(client)
    add(client, set_id, "How many vacation days do employees earn?", VACATION, expected="Fifteen days a year.")
    response = post(client, f"/lab/sets/{set_id}/runs", {"kind": "answer", "mode": "hybrid", "k": "5"})
    assert "/confirm?" in response.headers["Location"] and only_run(app) is None
    confirm = words(client.get(response.headers["Location"]))
    assert "Search and answer: About" in confirm or "Search and answer: Under 1 cent" in confirm
    claude.answers = [[("Employees earn fifteen vacation days a year.", "fifteen vacation days"),
                       ("They also get a free lunch.", None)]]
    claude.script = [verdict(supported=(True, False), correct=1, note="The lunch isn't in the documents.")]
    post(client, f"/lab/sets/{set_id}/runs", {"kind": "answer", "mode": "hybrid", "k": "5", "confirmed": "1"})
    run = only_run(app)
    assert run.status == "done" and not run.practice and run.cost_micros > 0 and run.estimate_micros > 0
    judged = [call for call in claude.calls if call.get("shape") is evals.Verdict]
    assert len(judged) == 1 and judged[0]["effort"] == "low"
    sent = judged[0]["messages"][0]["content"]
    assert "<right_answer>Fifteen days a year.</right_answer>" in sent and "Cited words: " in sent
    assert "2. They also get a free lunch.\n   Cited words: no citation" in sent
    with app.app_context():
        s = db.session()
        result = s.get(EvalRun, run.id).results[0]
        assert (result.cited_right, result.grounded, result.correct) == (True, 0.5, 1)
        kinds = {what for (what,) in s.query(UsageEntry.what).filter_by(user_id=user_id)}
        assert {"eval", "judge"} <= kinds
    case = words(client.get(f"/lab/runs/{run.id}/cases/1"))
    assert "Not supported" in case and "The lunch isn't in the documents." in case


def test_answer_runs_with_claude_are_limited_a_day(app, library, claude, monkeypatch):
    client, _ = library
    monkeypatch.setattr(evals, "ANSWER_RUNS_PER_DAY", 1)
    set_id = make_set(client)
    add(client, set_id, "How many vacation days do employees earn?", VACATION)
    claude.script = [verdict()]
    form = {"kind": "answer", "confirmed": "1"}
    post(client, f"/lab/sets/{set_id}/runs", form)
    post(client, f"/lab/sets/{set_id}/runs", form)
    with app.app_context():
        assert db.session().query(EvalRun).count() == 1
    assert "1 answer tests a day" in text(client.get(f"/lab/sets/{set_id}"))


def test_the_demo_cant_run_claude_answer_tests(app, demo, claude):
    client, user_id = demo
    with app.app_context():
        set_id = db.session().query(TestSet).filter_by(user_id=user_id).one().id
    before = db_count(app, EvalRun)
    post(client, f"/lab/sets/{set_id}/runs", {"kind": "answer", "confirmed": "1"})
    assert db_count(app, EvalRun) == before
    assert "The demo can't run answer tests with Claude" in text(client.get(f"/lab/sets/{set_id}"))


def db_count(app, model):
    with app.app_context():
        return db.session().query(model).count()


def test_a_crash_marks_the_run_failed_and_not_the_index(app, library, monkeypatch):
    client, _ = library
    set_id = ready_set(client)

    def broken(*args, **kwargs):
        raise RuntimeError("a bug")
    monkeypatch.setattr(evals, "retrieval_case", broken)
    post(client, f"/lab/sets/{set_id}/runs", {"kind": "retrieval"})
    run = only_run(app)
    assert run.status == "failed" and "went wrong" in run.error
    with app.app_context():
        assert all(c.status == "ready" for c in db.session().query(ChunkSet))
    assert "Something went wrong during the run" in text(client.get(f"/lab/runs/{run.id}"))


def test_a_run_left_running_too_long_is_failed(app, library):
    client, user_id = library
    set_id = ready_set(client)
    with app.app_context():
        s = db.session()
        test_set = s.get(TestSet, set_id)
        main = s.query(ChunkSet).filter_by(user_id=user_id, is_main=True).one()
        old = utcnow() - timedelta(minutes=30)
        s.add(EvalRun(user_id=user_id, test_set_id=test_set.id, kind="retrieval", chunk_set_id=main.id,
                      status="running", total=3, created_at=old, updated_at=old))
        s.commit()
    assert "Failed" in text(client.get("/lab/runs"))
    stopped = only_run(app)
    assert stopped.status == "failed" and "server restarted" in text(client.get(f"/lab/runs/{stopped.id}"))
    assert post(client, f"/lab/sets/{set_id}/runs", {"kind": "retrieval"}).headers["Location"].startswith("/lab/runs/")


def test_the_running_page_follows_the_run(app, library):
    client, _ = library
    set_id = ready_set(client)
    post(client, f"/lab/sets/{set_id}/runs", {"kind": "retrieval"})
    run = only_run(app)
    state = client.get(f"/lab/runs/{run.id}/status").get_json()
    assert state == {"finished": True, "words": "Finished", "total": 3, "done": 3, "status": "done"}


# ---------- Writing questions ----------

def test_the_practice_writer_writes_drafts_to_check(app, library):
    client, _ = library
    set_id = make_set(client)
    response = post(client, f"/lab/sets/{set_id}/generate")
    assert response.headers["Location"].endswith("#drafts")
    drafts = cases_of(app, set_id)
    assert drafts and all(case.status == "draft" and case.source == "generated" for case in drafts)
    with app.app_context():
        s = db.session()
        for case in drafts:
            text_of = s.get(Document, case.document_id).text
            assert [text_of[a:b] for a, b in json.loads(case.spans)] == [case.quotes]
    page = words(client.get(f"/lab/sets/{set_id}"))
    assert "Check These Questions" in page and "Keep at least one question first." in page
    post(client, f"/lab/sets/{set_id}/cases/{drafts[0].id}/keep")
    assert cases_of(app, set_id)[0].status == "kept"
    post(client, f"/lab/sets/{set_id}/cases/{drafts[0].id}/delete")
    assert drafts[0].id not in [case.id for case in cases_of(app, set_id)]


def test_claude_writes_questions_and_a_quote_it_didnt_copy_is_dropped(app, library, claude):
    client, user_id = library

    def write(messages, shape):
        passage = messages[0]["content"].split("<passage>\n", 1)[1].rsplit("\n</passage>", 1)[0]
        if "Battery" in messages[0]["content"]:
            return {"question": "What is the battery?", "quote": "words that are nowhere", "answer_notes": "-"}
        return {"question": "How long is vacation?", "quote": " ".join(passage.split()[-6:]), "answer_notes": "15 days"}
    claude.script = [write]
    with app.app_context():
        s = db.session()
        user = s.get(User, user_id)
        test_set = evals.new_set(s, user, "Written", None)
        added = evals.generate(s, app, user, test_set, client=claude, rng=random.Random(1))
        s.commit()
        drafts = s.query(TestCase).filter_by(test_set_id=test_set.id).all()
        assert added == len(drafts) >= 1
        assert all(case.question == "How long is vacation?" for case in drafts)
        assert all(call["effort"] == "low" and call["shape"] is evals.GeneratedCase for call in claude.calls)
        assert s.query(UsageEntry).filter_by(what="generate").count() == len(claude.calls)


# ---------- Comparing runs ----------

def test_two_runs_compare_with_a_chart_a_table_and_each_question(app, library):
    client, _ = library
    set_id = ready_set(client)
    post(client, f"/lab/sets/{set_id}/runs", {"kind": "retrieval", "mode": "keyword"})
    post(client, f"/lab/sets/{set_id}/runs", {"kind": "retrieval", "mode": "vector"})
    with app.app_context():
        older, newer = [run.id for run in db.session().query(EvalRun).order_by(EvalRun.id)]
    page = text(client.get("/lab/runs/compare"))     # the two newest, the older as A
    cards = page.split('class="compare-runs"')[1]
    assert f'href="/lab/runs/{older}"' in cards.split("Run B")[0] and f'href="/lab/runs/{newer}"' in cards
    assert '<rect class="bar bar-a"' in page and '<rect class="bar bar-b"' in page
    assert "<title>Run A, Recall@5: 100%</title>" in page
    assert "The Scores as a Table" in page and "Change" in page and "Each Question" in page
    assert "Choose two different" in text(client.get("/lab/runs/compare", query_string={"a": older, "b": older}))
    assert "Compare Two Runs" in text(client.get("/lab/runs"))


def test_compare_needs_two_finished_runs(app, library):
    client, _ = library
    assert "Nothing to Compare Yet" in text(client.get("/lab/runs/compare"))
    assert "No Runs Yet" in text(client.get("/lab/runs"))
    assert "No Test Sets Yet" in text(client.get("/lab/sets"))


def test_deleting_a_set_deletes_its_runs(app, library):
    client, _ = library
    set_id = ready_set(client)
    post(client, f"/lab/sets/{set_id}/runs", {"kind": "retrieval"})
    post(client, f"/lab/sets/{set_id}/delete")
    assert db_count(app, TestSet) == 0 and db_count(app, EvalRun) == 0 and db_count(app, TestCase) == 0


# ---------- The Admin overview ----------

def test_the_admin_overview_shows_money_and_failures_but_no_questions(app, library, admin):
    client, user_id = library
    boss, _ = admin
    with app.app_context():
        s = db.session()
        budget.record(s, None, "claude", "chat", 120_000, utcnow())
        s.commit()
    start(client, "A secret question about my salary")
    with app.app_context():
        s = db.session()
        answer = s.query(Message).filter_by(role="assistant").one()
        answer.status, answer.error = "failed", "Claude is very busy right now."
        s.commit()
    page = words(boss.get("/admin"))
    assert "Spent today" in page and "$0.12" in page and "Chat answers" in page
    assert "Claude is very busy right now." in page and "secret question" not in page
    assert client.get("/admin").status_code == 404
    assert 'href="/admin"' in text(boss.get("/home")) and 'href="/admin"' not in text(client.get("/home"))
