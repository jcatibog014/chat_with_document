"""Try Demo: every page a demo visitor can open shows example content, all labelled Sample."""
import pytest

from footnote import db
from footnote.models import Document

from .conftest import text, words


def demo_documents(app, user_id):
    with app.app_context():
        return {d.title: d for d in db.session().query(Document).filter_by(user_id=user_id)}


def test_the_demo_library_has_the_four_samples(app, demo):
    client, user_id = demo
    found = demo_documents(app, user_id)
    assert set(found) == {"Sinag Solar Staff Handbook", "SB-5 Home Battery User Manual",
                          "Sinag Solar Customer FAQ", "Q3 2026 Planning Meeting Notes"}
    assert all(d.sample for d in found.values())
    assert {d.title: d.kind for d in found.values()}["Sinag Solar Staff Handbook"] == "pdf"
    page = text(client.get("/library"))
    assert page.count("pill-sample") == 4
    # The newest first.
    assert page.index("Q3 2026 Planning Meeting Notes") < page.index("Sinag Solar Staff Handbook")


def test_the_welcome_toast_says_who_you_are(app):
    from .conftest import browser, post
    client = browser(app)
    response = post(client, "/demo", follow_redirects=True)
    assert "You are Lia Reyes, new at Sinag Solar" in text(response)


@pytest.mark.parametrize("url", ["/home", "/library", "/library/index", "/documents/new", "/search",
                                 "/settings/account", "/settings/usage"])
def test_every_demo_page_shows_an_example(demo, url):
    client, _ = demo
    response = client.get(url)
    assert response.status_code == 200
    page = text(response)
    assert "No Documents Yet" not in page
    if url in ("/home", "/library"):
        assert "Sinag Solar Staff Handbook" in page and "Sample" in page


def test_each_sample_document_opens_with_its_original(app, demo):
    client, user_id = demo
    for document in demo_documents(app, user_id).values():
        page = text(client.get(f"/documents/{document.id}"))
        assert "Sample" in page and document.title in page
        original = client.get(f"/documents/{document.id}/original")
        assert original.status_code == 200 and len(original.data) == document.file_bytes > 0


def test_the_handbook_sample_cites_by_page(app, demo):
    client, user_id = demo
    handbook = demo_documents(app, user_id)["Sinag Solar Staff Handbook"]
    page = text(client.get(f"/documents/{handbook.id}"))
    assert handbook.page_count == 4 and 'id="page-4"' in page
    assert "Carried-over days must be used by 31 March or they are lost." in page


def test_the_demo_library_comes_indexed(app, demo):
    from footnote.models import Chunk, ChunkSet
    client, user_id = demo
    with app.app_context():
        s = db.session()
        index = s.query(ChunkSet).filter_by(user_id=user_id, is_main=True).one()
        chunks = s.query(Chunk).filter_by(chunk_set_id=index.id).all()
        assert index.sample and index.status == "ready" and index.embed_model == "practice-256"
        assert len(chunks) > 30 and all(chunk.embedding is not None for chunk in chunks)
    page = text(client.get("/library/index"))
    assert "Sample" in page and "Ready:" in page


def test_every_demo_document_has_passages_to_see(app, demo):
    client, user_id = demo
    for document in demo_documents(app, user_id).values():
        page = text(client.get(f"/documents/{document.id}/passages"))
        assert "No. 1" in page and "Vector" in page and "No Passages Yet" not in page


def test_find_passages_opens_with_an_example_search(app, demo):
    client, _ = demo
    page = words(client.get("/search"))
    assert "Example" in page and "How many vacation days do I get?" in page
    assert "Vacation Leave" in page and "Sinag Solar Staff Handbook" in page
    assert "free" in page


@pytest.mark.parametrize("question, heading", [
    ("What does a red light on the battery mean?", "The Status Light"),
    ("When is the Cebu warehouse opening?", "Action Items"),
    ("Can I sell extra power back to the grid?", "Can I sell extra power back to the grid?"),
])
def test_every_example_search_finds_its_answer_first(app, demo, question, heading):
    client, _ = demo
    response = client.get("/search", query_string={"q": question})
    page = text(response)
    first = page.index('class="result-rank"')
    assert heading in page[first:first + 1500] and "Example" not in page
    assert "No passage is a close match" not in page
