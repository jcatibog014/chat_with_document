"""Try Demo: every page a demo visitor can open shows example content, all labelled Sample."""
import pytest

from page_turner import answers, db, demo_samples
from page_turner.models import Chat, Document, EvalRun, TestSet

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


@pytest.mark.parametrize("url", ["/home", "/library", "/library/index", "/library/collections",
                                 "/library/collections/new", "/documents/new", "/search", "/chats",
                                 "/chats/new", "/lab/compare", "/lab/indexes", "/lab/sets", "/lab/runs",
                                 "/lab/runs/compare", "/settings/account", "/settings/usage"])
def test_every_demo_page_shows_an_example(demo, url):
    client, _ = demo
    response = client.get(url)
    assert response.status_code == 200
    page = text(response)
    assert "No Documents Yet" not in page
    if url in ("/home", "/library"):
        assert "Sinag Solar Staff Handbook" in page and "Sample" in page
    if url in ("/home", "/chats"):
        assert "How many vacation days do I get?" in page and "No Chats Yet" not in page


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
    from page_turner.models import Chunk, ChunkSet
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


def test_the_demo_has_sample_chats_with_every_sentence_cited(app, demo):
    """Each written answer names the words it cites: the real search must find every one."""
    client, user_id = demo
    with app.app_context():
        chats = db.session().query(Chat).filter_by(user_id=user_id).order_by(Chat.id).all()
        assert [chat.title for chat in chats] == [turns[0][0] for _, _, turns in demo_samples.CHATS]
        for chat, (_, _, turns) in zip(chats, demo_samples.CHATS):
            assert chat.sample
            for (question, answer), (asked, plan, _) in zip(answers.turns(chat), turns):
                assert question.text == asked and answer.status == "done"
                wanted = sum(1 for _, cited in plan if cited)
                if answer.abstained:
                    assert wanted == 0
                else:
                    assert len(answer.citations) == wanted, question.text
    page = words(client.get(f"/chats/{chats[0].id}"))
    assert "Sample answer, written for the demo" in page and "[1] Sinag Solar Staff Handbook" in page
    assert "Searched for: Can I carry the unused ones over?" in page
    assert "The documents don't say" in words(client.get(f"/chats/{chats[2].id}"))



def test_the_demo_has_sample_collections_and_a_chat_about_one(app, demo):
    from page_turner.models import Collection
    client, user_id = demo
    with app.app_context():
        s = db.session()
        found = {c.name: c for c in s.query(Collection).filter_by(user_id=user_id)}
        assert set(found) == {name for name, _, _, _ in demo_samples.COLLECTIONS}
        assert all(c.sample for c in found.values())
        support = found["Customer Support"]
        assert {d.title for d in support.documents} == {"SB-5 Home Battery User Manual", "Sinag Solar Customer FAQ"}
        chat = s.query(Chat).filter_by(user_id=user_id, collection_id=support.id).one()
        support_id, chat_id = support.id, chat.id
    page = words(client.get("/library/collections"))
    assert "Customer Support" in page and "HR and Policies" in page and "Sample" in page
    assert "What does a red light on the battery mean?" in words(client.get(f"/library/collections/{support_id}"))
    assert "Searches the collection Customer Support" in words(client.get(f"/chats/{chat_id}"))


def test_a_sample_citation_opens_at_its_words(app, demo):
    client, user_id = demo
    with app.app_context():
        chat = db.session().query(Chat).filter_by(user_id=user_id).order_by(Chat.id).first()
        answer = answers.turns(chat)[0][1]
        chat_id, answer_id, cited = chat.id, answer.id, answer.citations[0].cited_text
    html = text(client.get(f"/chats/{chat_id}/answers/{answer_id}/sources/1"))
    assert '<mark class="cited">' in html and " ".join(cited.split())[:40] in " ".join(html.split())
    assert "Open the PDF at page" in html


def test_the_lab_opens_with_an_example_comparison(app, demo):
    client, _ = demo
    page = words(client.get("/lab/compare"))
    assert "Example" in page and demo_samples.LAB_QUESTION in page
    assert "Small windows" in page and "A and B share" in page and "A and C share" in page
    assert "Sinag Solar Customer FAQ" in page
    indexes = words(client.get("/lab/indexes"))
    assert "Small windows" in indexes and "Sample" in indexes and "Main" in indexes


def test_the_demo_has_a_sample_test_set_with_runs_to_compare(app, demo):
    client, user_id = demo
    with app.app_context():
        s = db.session()
        test_set = s.query(TestSet).filter_by(user_id=user_id).one()
        runs = s.query(EvalRun).filter_by(user_id=user_id).order_by(EvalRun.created_at).all()
        assert test_set.sample and test_set.name == demo_samples.TEST_SET
        kept = [case for case in test_set.cases if case.status == "kept"]
        assert len(kept) == len(demo_samples.TEST_CASES)
        assert all(case.spans != "[]" for case in kept if not case.unanswerable)   # every gold quote was found
        assert [(run.kind, run.mode, run.status, run.sample) for run in runs] == [
            ("answer", "hybrid", "done", True), ("retrieval", "keyword", "done", True),
            ("retrieval", "hybrid", "done", True)]
        ids = [run.id for run in runs]
    page = words(client.get(f"/lab/sets/{test_set.id}"))
    assert "Check These Questions" in page and "How should I clean my solar panels" in page
    assert "Unanswerable" in page and "Sample" in page
    run = words(client.get(f"/lab/runs/{ids[0]}"))
    assert "Right citations" in run and "Practice answers and judge" in run
    assert "What the Judge Checked" in words(client.get(f"/lab/runs/{ids[0]}/cases/1"))
    compare = words(client.get("/lab/runs/compare"))
    assert "Words · top 5" in compare and "Hybrid · top 5" in compare and "Better" in compare


def test_the_demo_has_a_shared_sample_chat_and_exports(app, demo):
    from urllib.parse import urlsplit

    from page_turner import sharing
    client, user_id = demo
    with app.app_context():
        shared = db.session().query(Chat).filter(Chat.user_id == user_id, Chat.share_nonce.isnot(None)).all()
        assert [chat.title for chat in shared] == ["How many vacation days do I get?"]
        with app.test_request_context():
            link = sharing.link(shared[0])
        chat_id = shared[0].id
    assert "Shared" in words(client.get("/chats"))
    page = words(client.get(f"/chats/{chat_id}"))
    assert "Read-only link" in page and "Stop sharing" in page
    public = words(app.test_client().get(urlsplit(link).path))
    assert "How many vacation days do I get?" in public and "Sample" in public and "Sources" in public
    assert client.get(f"/chats/{chat_id}/export.docx").status_code == 200
    assert "Print or save as PDF" in text(client.get(f"/chats/{chat_id}/print"))
