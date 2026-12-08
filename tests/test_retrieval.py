"""Retrieval (retrieval.py, reranking.py): BM25, vector search and fusion on toy libraries
worked out by hand, then searches through the real index, with the practice embedder and a
fake Voyage."""
import math
from types import SimpleNamespace

import numpy as np
import pytest

from page_turner import budget, db, embeddings, indexing, reranking, retrieval
from page_turner.dates import utcnow
from page_turner.models import Chunk, ChunkSet, UsageEntry, User

from .conftest import make_app, make_user, post
from .test_embeddings import FakeVoyage

LEAVE = ("# Leave Policy\n\n## Vacation Leave\n\nRegular employees earn fifteen vacation days a year. "
         "You may carry over up to five unused days.\n\n## Sick Leave\n\n"
         "Every employee has ten days of paid sick leave a year. Tell your team lead before nine in the morning.")
BATTERY = ("# Battery Guide\n\n## The Status Light\n\nA red light means a fault: the battery has stopped. "
           "A green light means it is ready.\n\n## Brownouts\n\nDuring a brownout the battery powers the backup "
           "circuits in under 20 milliseconds.")


def toy(*texts, vectors=None, dims=2):
    """A little index from plain texts (no titles or headings), with these vectors if given."""
    rows = []
    for n, words in enumerate(texts):
        vector = None if vectors is None or vectors[n] is None else embeddings.to_blob(vectors[n])
        rows.append(SimpleNamespace(id=n + 1, document_id=1, title="", heading="", text=words, embedding=vector))
    return retrieval.make_index(rows, dims)


# ---------- Words ----------

def test_terms_skip_common_and_question_words():
    assert retrieval.terms("How many vacation days do I get?") == ["vacation", "day"]
    assert retrieval.terms("The leaves are leaving") == ["leav", "leav"]
    assert "w:how" not in embeddings.features("How many days")  # the practice embedder skips them too


def test_bm25_worked_out_by_hand():
    data = toy("solar panel solar", "battery", "solar battery warranty")
    scores = retrieval.bm25_scores(data, ["solar"])
    # "solar" is in 2 of 3 passages; the passages are 3, 1 and 3 words long (2.33 on average).
    idf = math.log(1 + (3 - 2 + 0.5) / (2 + 0.5))
    norm = 1 - 0.75 + 0.75 * 3 / (7 / 3)
    assert scores[0] == pytest.approx(idf * 2 * 2.2 / (2 + 1.2 * norm), rel=1e-5)
    assert scores[2] == pytest.approx(idf * 1 * 2.2 / (1 + 1.2 * norm), rel=1e-5)
    assert scores[1] == 0
    assert retrieval.ranked(scores, scores > 0, 10) == [0, 2]


def test_bm25_rare_words_and_short_passages_count_more():
    data = toy("battery battery battery solar", "brownout battery", "solar warranty info here for you")
    # "brownout" is in one passage, "battery" in two: the rare word wins.
    assert retrieval.ranked(retrieval.bm25_scores(data, ["brownout", "battery"]), np.ones(3, bool), 3)[0] == 1
    # The same word once: the shorter passage scores higher.
    short_long = toy("solar", "solar panel roof mount wire")
    scores = retrieval.bm25_scores(short_long, ["solar"])
    assert scores[0] > scores[1] > 0


def test_rrf_worked_out_by_hand():
    fused = retrieval.rrf([10, 20, 30], [30, 10])
    assert fused[10] == pytest.approx(1 / 61 + 1 / 62)
    assert fused[30] == pytest.approx(1 / 63 + 1 / 61)
    assert fused[20] == pytest.approx(1 / 62)
    assert sorted(fused, key=lambda row: -fused[row]) == [10, 30, 20]


def test_vector_scores_are_cosines():
    data = toy("a", "b", "c", "d", vectors=[[1, 0], [0.6, 0.8], [0, 1], None])
    scores = retrieval.vector_scores(data, [1, 0])
    assert list(np.round(scores, 3)) == [1.0, 0.6, 0.0, 0.0]
    # A passage with no vector yet is left out, not ranked last.
    assert retrieval.ranked(scores, data.embedded, 10) == [0, 1, 2]


def test_word_coverage():
    data = toy("vacation leave rules", "sick days")
    assert retrieval.word_coverage(data, 0, ["vacation", "day"]) == 0.5
    assert retrieval.word_coverage(data, 1, ["vacation", "day"]) == 0.5
    assert retrieval.word_coverage(data, 1, []) == 0.0


def test_highlight_marks_the_question_words_and_escapes_the_rest():
    marked = retrieval.highlight("Vacation leave is <b>15 days</b>; the days add up.", retrieval.terms("vacation days"))
    assert str(marked) == ("<mark>Vacation</mark> leave is &lt;b&gt;15 <mark>days</mark>&lt;/b&gt;; "
                           "the <mark>days</mark> add up.")
    assert str(retrieval.highlight("a < b", [])) == "a &lt; b"


def test_the_practice_reranker_prefers_more_of_the_question():
    scores = reranking.PracticeReranker().rerank("carry over unused days", [
        "Ten sick days a year.",
        "You may carry over up to five unused days.",
        "Unused days over the limit are lost; you can't carry them.",
    ]).scores
    # Every word, and 2 of the 3 word pairs ("up" sits between "over" and "unused"): 0.7 + 0.3 x 2/3.
    assert scores[1] == pytest.approx(0.9)
    assert scores[1] > scores[2] > scores[0] > 0  # every word but fewer pairs, then just "days"


# ---------- Searching the real index ----------

def library(app, *texts, username="maria"):
    """A user with these documents, indexed with the practice embedder. Returns the user's id."""
    user_id = make_user(app, username)
    with app.app_context():
        s = db.session()
        me = s.get(User, user_id)
        from page_turner import documents, parsing
        for body in texts:
            document = documents.save(s, me, parsing.parse_text(body))
            indexing.add_document(s, app, me, document)
        main = indexing.main_set(s, app, me)
        s.commit()
        indexing.start(app, s, main, utcnow())
    return user_id


def find(app, user_id, query, **options):
    with app.app_context():
        s = db.session()
        me = s.get(User, user_id)
        result = retrieval.search(s, app, me, indexing.main_set(s, app, me), query, **options)
        s.commit()
        for hit in result.hits:
            s.expunge(hit.chunk)
        return result


@pytest.mark.parametrize("mode", ["hybrid", "vector", "keyword"])
def test_each_mode_finds_the_passage_that_answers(app, mode):
    user_id = library(app, LEAVE, BATTERY)
    result = find(app, user_id, "What does a red light on the battery mean?", mode=mode, k=3)
    assert result.hits[0].chunk.heading == "The Status Light"
    assert not result.weak and result.cost_micros == 0
    first = result.hits[0]
    assert (first.vector is not None) == (mode != "keyword")
    assert (first.keyword is not None) == (mode != "vector")
    assert (first.fused is not None) == (mode == "hybrid")
    assert [hit.rank for hit in result.hits] == list(range(1, len(result.hits) + 1))
    assert result.timings["total"] >= 0


def test_hybrid_keeps_every_score(app):
    user_id = library(app, LEAVE, BATTERY)
    result = find(app, user_id, "Can I carry over unused vacation days?", k=5)
    top = result.hits[0]
    assert top.chunk.heading == "Vacation Leave"
    assert top.vector_rank == 1 and top.keyword_rank == 1
    assert top.fused == pytest.approx(round(2 / 61, 5))
    assert result.query_terms == ["carry", "over", "unus", "vacation", "day"]


def test_an_unrelated_question_is_a_weak_match(app):
    user_id = library(app, LEAVE, BATTERY)
    for mode in ("hybrid", "vector", "keyword"):
        result = find(app, user_id, "What is the capital of France?", mode=mode)
        assert result.weak, mode
    assert find(app, user_id, "What is the capital of France?", mode="keyword").hits == []


def test_reranking_reorders_the_best_and_remembers_where_they_were(app):
    user_id = library(app, LEAVE, BATTERY)
    result = find(app, user_id, "Can I carry over unused vacation days?", rerank=True, k=3)
    assert result.reranker == reranking.PRACTICE_RERANK
    assert result.hits[0].chunk.heading == "Vacation Leave" and result.hits[0].before_rerank == 1
    assert [hit.rerank for hit in result.hits] == sorted((hit.rerank for hit in result.hits), reverse=True)


def test_a_search_can_keep_to_one_document(app):
    user_id = library(app, LEAVE, BATTERY)
    with app.app_context():
        battery_id = db.session().query(Chunk).filter(Chunk.heading == "Brownouts").one().document_id
    result = find(app, user_id, "days a year", mode="keyword", document_ids=[battery_id])
    assert all(hit.chunk.document_id == battery_id for hit in result.hits)
    assert result.searched == 2


def test_passages_not_embedded_yet_are_found_by_words_only(app):
    user_id = library(app, LEAVE, BATTERY)
    with app.app_context():
        s = db.session()
        s.query(Chunk).filter(Chunk.heading == "The Status Light").update({"embedding": None})
        s.commit()
    by_meaning = find(app, user_id, "red light fault", mode="vector")
    assert by_meaning.waiting == 1 and "The Status Light" not in [hit.chunk.heading for hit in by_meaning.hits]
    by_words = find(app, user_id, "red light fault", mode="keyword")
    assert by_words.hits[0].chunk.heading == "The Status Light"
    # Hybrid still has it, from the words list alone (RRF puts passages on both lists first).
    by_both = {hit.chunk.heading: hit for hit in find(app, user_id, "red light fault").hits}
    assert by_both["The Status Light"].vector is None and by_both["The Status Light"].keyword_rank == 1


def test_the_index_is_loaded_again_when_it_changes(app):
    user_id = library(app, LEAVE)
    assert find(app, user_id, "brownout", mode="keyword").hits == []
    with app.app_context():
        s = db.session()
        me = s.get(User, user_id)
        from page_turner import documents, parsing
        indexing.add_document(s, app, me, documents.save(s, me, parsing.parse_text(BATTERY)))
        s.commit()
    assert find(app, user_id, "brownout", mode="keyword").hits[0].chunk.heading == "Brownouts"


def test_settings_out_of_range_are_made_safe(app):
    user_id = library(app, LEAVE)
    result = find(app, user_id, "  sick   leave  ", mode="bogus", k=7)
    assert (result.query, result.mode, result.k) == ("sick leave", "hybrid", retrieval.DEFAULT_K)


# ---------- With Voyage (a fake one) ----------

@pytest.fixture
def fake_voyage(monkeypatch):
    fake = FakeVoyage()
    monkeypatch.setattr(embeddings, "voyage_client", lambda api_key: fake)
    return fake


@pytest.fixture
def voyage_app(tmp_path, fake_voyage):
    return make_app(tmp_path, VOYAGE_API_KEY="test-key")


def test_a_voyage_search_embeds_the_question_as_a_query_and_pays_for_it(voyage_app, fake_voyage):
    user_id = library(voyage_app, LEAVE, BATTERY)
    fake_voyage.calls.clear()
    result = find(voyage_app, user_id, "red light on the battery", rerank=True, k=3)
    embed, rerank = fake_voyage.calls
    assert embed["input_type"] == "query" and embed["model"] == "voyage-4"
    assert rerank["model"] == "rerank-2.5" and rerank["query"] == "red light on the battery"
    assert result.hits[0].chunk.heading == "The Status Light"
    assert result.tokens > 0 and result.cost_micros > 0 and result.reranker == "rerank-2.5"
    with voyage_app.app_context():
        entries = db.session().query(UsageEntry).filter_by(what="search").all()
        assert [entry.cost_micros for entry in entries] == [result.cost_micros]


def test_words_search_never_calls_voyage(voyage_app, fake_voyage):
    user_id = library(voyage_app, LEAVE)
    fake_voyage.calls.clear()
    assert find(voyage_app, user_id, "sick leave", mode="keyword").cost_micros == 0
    assert fake_voyage.calls == []


def test_voyage_searches_are_limited_per_day(voyage_app, monkeypatch):
    monkeypatch.setattr(retrieval, "SEARCHES_PER_DAY", 2)
    user_id = library(voyage_app, LEAVE)
    find(voyage_app, user_id, "sick leave")
    find(voyage_app, user_id, "sick leave")
    with pytest.raises(retrieval.SearchProblem, match="2 searches a day"):
        find(voyage_app, user_id, "sick leave")
    assert find(voyage_app, user_id, "sick leave", mode="keyword").hits  # words stay free


def test_a_voyage_search_stops_at_the_daily_cap(voyage_app):
    user_id = library(voyage_app, LEAVE)
    with voyage_app.app_context():
        s = db.session()
        budget.record(s, None, "claude", "chat", budget.cap_micros(voyage_app), utcnow())
        s.commit()
    with pytest.raises(retrieval.SearchProblem, match="spending limit"):
        find(voyage_app, user_id, "sick leave")


def test_a_voyage_failure_is_a_plain_problem(voyage_app, fake_voyage):
    from voyageai import error as voyage_errors
    user_id = library(voyage_app, LEAVE)
    fake_voyage.fail = voyage_errors.RateLimitError("slow down")
    with pytest.raises(retrieval.SearchProblem, match="busy"):
        find(voyage_app, user_id, "sick leave")


# ---------- The Find Passages page ----------

def test_find_passages_needs_documents_first(app, user):
    client, _ = user
    page = client.get("/search").get_data(as_text=True)
    assert "Nothing to Search Yet" in page and 'href="/documents/new"' in page


def test_find_passages_shows_ranked_passages_with_their_scores(app, user):
    client, _ = user
    post(client, "/documents/new", {"action": "paste", "title": "Leave Policy", "text": LEAVE})
    page = client.get("/search?q=How+many+sick+days&mode=hybrid&k=3").get_data(as_text=True)
    assert "<mark>sick</mark>" in page and "<mark>days</mark>" in page
    assert "Why this passage" in page and "Cosine" in page and "BM25" in page and "RRF" in page
    assert 'class="result-rank"' in page and "Leave Policy" in page
    assert "free" in page and "Example" not in page


def test_find_passages_survives_odd_input(app, user):
    client, _ = user
    post(client, "/documents/new", {"action": "paste", "title": "", "text": LEAVE})
    for url in ("/search?q=leave&mode=x&k=abc&doc=999999", "/search?q=%3Cscript%3E", "/search?q=+++", "/search?q=" + "a" * 3000):
        response = client.get(url)
        assert response.status_code == 200, url
        assert "<script>" not in response.get_data(as_text=True)


def test_someone_elses_document_cant_be_searched(app, user):
    client, _ = user
    other = library(app, BATTERY, username="ben")
    with app.app_context():
        theirs = db.session().query(ChunkSet).filter_by(user_id=other).one()
        their_doc = db.session().query(Chunk).filter_by(chunk_set_id=theirs.id).first().document_id
    post(client, "/documents/new", {"action": "paste", "title": "", "text": LEAVE})
    page = client.get(f"/search?q=battery+red+light&doc={their_doc}&mode=keyword").get_data(as_text=True)
    assert "Status Light" not in page and "Brownouts" not in page


def test_find_passages_needs_a_login(client):
    assert client.get("/search").status_code == 302
