"""Indexing (indexing.py, views/search_index.py): new documents are cut and embedded, the main
index on Settings > Indexes, building it again, the spending limit, failures and the background thread."""
import time
from datetime import timedelta

import pytest

from page_turner import db, embeddings, indexing
from page_turner.dates import utcnow
from page_turner.models import Chunk, ChunkSet, Document, UsageEntry

from .conftest import browser, log_in_as, make_app, make_user, post, text, words
from .test_embeddings import FakeVoyage

NOTE = ("# Leave Policy\n\n## Vacation Leave\n\nRegular employees earn fifteen days of vacation leave a year. "
        "File leave in the app two weeks before the first day you will be away.\n\n## Sick Leave\n\n"
        "Every employee has ten days of paid sick leave a year. Tell your team lead before nine in the morning.")


def paste(client, body=NOTE, title=""):
    return post(client, "/documents/new", {"action": "paste", "title": title, "text": body})


def main_index(app, user_id):
    with app.app_context():
        s = db.session()
        found = s.query(ChunkSet).filter_by(user_id=user_id, is_main=True).one()
        s.expunge(found)
        return found


def chunks_of(app, user_id):
    with app.app_context():
        return db.session().query(Chunk).join(ChunkSet).filter(ChunkSet.user_id == user_id).order_by(Chunk.id).all()


@pytest.fixture
def fake_voyage(monkeypatch):
    fake = FakeVoyage()
    monkeypatch.setattr(embeddings, "voyage_client", lambda api_key: fake)
    return fake


@pytest.fixture
def voyage_app(tmp_path, fake_voyage):
    return make_app(tmp_path, VOYAGE_API_KEY="test-key")


def voyage_user(app):
    user_id = make_user(app)
    return browser(app, user_id), user_id


# ---------- With the practice embedder ----------

def test_a_new_document_is_cut_and_embedded(app, user):
    client, user_id = user
    paste(client)
    index = main_index(app, user_id)
    assert (index.strategy, index.size, index.embed_model, index.dims, index.status) == \
        ("paragraph", 300, "practice-256", 256, "ready")
    chunks = chunks_of(app, user_id)
    assert [c.heading for c in chunks] == ["Vacation Leave", "Sick Leave"]
    assert all(c.embedding is not None and len(c.embedding) == 256 * 4 for c in chunks)
    with app.app_context():
        full = db.session().query(Document).one().text
    assert all(full[c.start_char:c.end_char] == c.text for c in chunks)
    assert "2 passages" in words(client.get("/library"))


def test_the_passages_tab_shows_each_passage_and_its_vector(app, user):
    client, user_id = user
    paste(client)
    document_id = chunks_of(app, user_id)[0].document_id
    page = text(client.get(f"/documents/{document_id}/passages"))
    assert "Passages (2)" in page and "No. 1" in page and "No. 2" in page
    assert "Vacation Leave" in page and "Regular employees earn fifteen days" in page
    assert "Vector" in page and "256 numbers" in page and "Practice embedder" in page


def test_the_main_index_is_on_the_indexes_page(app, user):
    """Settings > Lab > Indexes shows the main index (it was Library > Search Index), how to change it,
    and the Lab's other indexes."""
    client, user_id = user
    paste(client)
    page = words(client.get("/lab/indexes"))
    assert "Main Index" in page and "Ready: 2 passages" in page
    assert "Paragraphs, along the headings" in page and "Practice embedder" in page and "256 numbers" in page
    assert "Change it" in page and "Build it again" in page and "Free" in page
    assert "Voyage models show here when the site has a VOYAGE_API_KEY" in page
    assert "Lab Indexes" in page and "Build Another Index" in page
    # The old address goes there; the Library has no Search Index tab any more.
    old = client.get("/library/index")
    assert old.status_code == 302 and old.headers["Location"].endswith("/lab/indexes#main-index")
    assert "Search Index" not in words(client.get("/library"))


def test_an_empty_library_has_an_empty_index(user):
    client, _ = user
    page = words(client.get("/lab/indexes"))
    assert "Ready: 0 passages" in page


def test_deleting_a_document_deletes_its_passages(app, user):
    client, user_id = user
    paste(client)
    document_id = chunks_of(app, user_id)[0].document_id
    post(client, f"/documents/{document_id}/delete")
    assert chunks_of(app, user_id) == []


def test_building_the_index_again_with_other_settings(app, user):
    client, user_id = user
    paste(client)
    paste(client, body=NOTE.replace("Leave Policy", "Second Policy"))
    response = post(client, "/library/index", {"strategy": "fixed", "size": "100", "overlap": "25",
                                               "model": embeddings.PRACTICE_MODEL}, follow_redirects=True)
    assert "The documents are cut again." in text(response)
    index = main_index(app, user_id)
    assert (index.strategy, index.size, index.overlap) == ("fixed", 100, 25)
    chunks = chunks_of(app, user_id)
    assert len({c.document_id for c in chunks}) == 2
    assert all(c.embedding is not None and c.tokens <= 100 for c in chunks)
    assert "Fixed windows of tokens" in words(client.get("/lab/indexes"))


def test_a_voyage_model_cant_be_chosen_without_a_key(app, user):
    client, user_id = user
    paste(client)
    post(client, "/library/index", {"strategy": "paragraph", "size": "300", "model": "voyage-4"})
    assert main_index(app, user_id).embed_model == embeddings.PRACTICE_MODEL


def test_building_again_has_a_daily_limit(app, user, monkeypatch):
    client, _ = user
    monkeypatch.setattr(indexing, "PRACTICE_REINDEX_PER_DAY", 1)
    form = {"strategy": "paragraph", "size": "300", "model": embeddings.PRACTICE_MODEL}
    post(client, "/library/index", form)
    response = post(client, "/library/index", form, follow_redirects=True)
    assert "1 times a day" in text(response)


def test_the_status_address(app, user):
    client, _ = user
    paste(client)
    state = client.get("/library/index/status").get_json()
    assert state == {"status": "ready", "total": 2, "done": 2, "percent": 100, "finished": True,
                     "words": "Ready: 2 passages", "waiting": 0}


def test_what_a_passage_is_embedded_as():
    assert indexing.embed_text("Handbook", "Leave > Vacation Leave", "15 days a year.") == \
        "Handbook / Leave > Vacation Leave\n\n15 days a year."
    assert indexing.embed_text("Notes", "", "Hello.") == "Notes\n\nHello."


def test_nobody_else_sees_the_passages(app, user):
    client, user_id = user
    paste(client)
    document_id = chunks_of(app, user_id)[0].document_id
    other = browser(app, make_user(app, "jose", "Jose Cruz"))
    assert other.get(f"/documents/{document_id}/passages").status_code == 404
    assert "Ready: 0 passages" in words(other.get("/lab/indexes"))


def test_a_stopped_job_can_be_started_again(app, user):
    client, user_id = user
    paste(client)
    with app.app_context():
        s = db.session()
        index = s.query(ChunkSet).filter_by(user_id=user_id).one()
        s.query(Chunk).update({Chunk.embedding: None})
        index.status, index.updated_at = "indexing", utcnow() - timedelta(minutes=30)
        s.commit()
    page = words(client.get("/library"))
    assert "Indexing stopped before the end." in page and "Index the rest" in page
    post(client, "/library/index/start", {"back": "/library"})
    assert main_index(app, user_id).status == "ready"
    assert all(c.embedding is not None for c in chunks_of(app, user_id))


# ---------- With Voyage (a fake one) ----------

def test_voyage_indexing_is_paid_for_and_counted(voyage_app, fake_voyage):
    client, user_id = voyage_user(voyage_app)
    paste(client)
    index = main_index(voyage_app, user_id)
    assert (index.embed_model, index.dims, index.status) == ("voyage-4", 1024, "ready")
    assert fake_voyage.calls and fake_voyage.calls[0]["input_type"] == "document"
    assert index.tokens_embedded > 0 and index.cost_micros > 0
    with voyage_app.app_context():
        rows = db.session().query(UsageEntry).all()
    assert [(r.service, r.what, r.user_id) for r in rows] == [("voyage", "embed", user_id)]
    assert rows[0].cost_micros == index.cost_micros
    assert all(len(c.embedding) == 1024 * 4 for c in chunks_of(voyage_app, user_id))
    page = words(client.get("/lab/indexes"))
    assert "Voyage 4" in page and "1,024 numbers" in page


def test_the_daily_limit_pauses_voyage_indexing(voyage_app):
    client, user_id = voyage_user(voyage_app)
    voyage_app.config["DAILY_CAP_CENTS"] = 0
    paste(client)
    index = main_index(voyage_app, user_id)
    assert index.status == "paused" and "spending limit" in index.error
    page = words(client.get("/library"))
    assert "spending limit" in page and "Index the rest" in page
    voyage_app.config["DAILY_CAP_CENTS"] = 100
    post(client, "/library/index/start")
    assert main_index(voyage_app, user_id).status == "ready"


def test_a_voyage_failure_is_shown_and_can_be_retried(voyage_app, fake_voyage):
    from voyageai import error as voyage_errors
    client, user_id = voyage_user(voyage_app)
    fake_voyage.fail = voyage_errors.RateLimitError("slow down")
    paste(client)
    index = main_index(voyage_app, user_id)
    assert index.status == "failed" and "busy" in index.error
    assert "busy" in words(client.get("/lab/indexes"))
    fake_voyage.fail = None
    post(client, "/library/index/start")
    assert main_index(voyage_app, user_id).status == "ready"


def test_voyage_indexing_runs_in_a_background_thread(tmp_path, fake_voyage):
    app = make_app(tmp_path, VOYAGE_API_KEY="test-key", RUN_IN_THREAD=True)
    client, user_id = voyage_user(app)
    paste(client)
    for _ in range(100):
        if main_index(app, user_id).status != "indexing":
            break
        time.sleep(0.05)
    assert main_index(app, user_id).status == "ready"
    assert all(c.embedding is not None for c in chunks_of(app, user_id))


def test_the_demo_indexes_with_the_practice_embedder_even_with_a_key(voyage_app, fake_voyage):
    client = browser(voyage_app)
    post(client, "/demo")
    with client.session_transaction() as session:
        user_id = session["user_id"]
    assert main_index(voyage_app, user_id).embed_model == embeddings.PRACTICE_MODEL
    assert fake_voyage.calls == []
    assert "Voyage 4" not in words(client.get("/lab/indexes"))


# ---------- try-voyage ----------

def test_try_voyage_without_a_key_says_how(app):
    result = app.test_cli_runner().invoke(args=["try-voyage"])
    assert result.exit_code != 0 and "VOYAGE_API_KEY" in result.output


def test_try_voyage_shows_how_close_the_question_is(voyage_app, fake_voyage):
    result = voyage_app.test_cli_runner().invoke(args=["try-voyage", "--model", "voyage-4-lite"])
    assert result.exit_code == 0, result.output
    assert "Model: voyage-4-lite. Each vector has 1024 numbers." in result.output
    assert result.output.count("  0.") + result.output.count(" -0.") >= 3
    assert [call["input_type"] for call in fake_voyage.calls] == ["document", "query"]
    with voyage_app.app_context():
        assert db.session().query(UsageEntry).one().what == "try"
