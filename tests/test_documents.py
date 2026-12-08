"""The Library: adding documents (upload or paste), reading, renaming, downloading, deleting, the limits."""
import io
from pathlib import Path

from page_turner import db, documents
from page_turner.models import DocPage, Document, DocumentFile

from .conftest import browser, make_user, post, text, words

SAMPLES = Path(__file__).resolve().parent.parent / "page_turner" / "samples"
NOTE = ("# Leave Policy\n\nRegular employees earn fifteen days of vacation leave a year. File leave in the app two weeks "
        "before the first day you will be away, and your team lead answers within three working days.\n")


def upload(client, *files):
    """files: (name, bytes) pairs."""
    return post(client, "/documents/new", {"action": "upload", "files": [(io.BytesIO(data), name) for name, data in files]},
                content_type="multipart/form-data")


def paste(client, body=NOTE, title=""):
    return post(client, "/documents/new", {"action": "paste", "title": title, "text": body})


def only_document(app, user_id):
    with app.app_context():
        found = db.session().query(Document).filter_by(user_id=user_id).all()
        assert len(found) == 1
        return found[0].id


def test_an_empty_library_says_what_to_do(user):
    client, _ = user
    page = text(client.get("/library"))
    assert "No Documents Yet" in page and "Add a document" in page


def test_pasting_text_adds_a_document(app, user):
    client, user_id = user
    response = paste(client)
    document_id = only_document(app, user_id)
    assert response.status_code == 302 and response.location.endswith(f"/documents/{document_id}")
    page = text(client.get(response.location))
    assert "<h1" in page and "Leave Policy" in page and "Pasted text" in page
    assert "Regular employees earn fifteen days of vacation leave a year." in page
    with app.app_context():
        document = db.session().get(Document, document_id)
        assert (document.kind, document.title, document.page_count, document.file_bytes) == ("paste", "Leave Policy", 1, 0)
        assert document.text == NOTE.strip()


def test_a_pasted_title_wins_over_the_heading(app, user):
    client, user_id = user
    paste(client, title="  My   leave notes ")
    with app.app_context():
        assert db.session().get(Document, only_document(app, user_id)).title == "My leave notes"


def test_too_little_pasted_text_is_explained(app, user):
    client, user_id = user
    response = paste(client, body="Just a few words.")
    assert response.status_code == 400 and "too little text" in text(response)
    assert "Just a few words." in text(response)  # what was typed stays in the box
    with app.app_context():
        assert db.session().query(Document).count() == 0


def test_uploading_a_pdf_keeps_its_pages_and_the_file(app, user):
    client, user_id = user
    data = (SAMPLES / "sinag-staff-handbook.pdf").read_bytes()
    response = upload(client, ("Sinag Handbook.pdf", data))
    document_id = only_document(app, user_id)
    assert response.location.endswith(f"/documents/{document_id}")
    page = text(client.get(response.location))
    for n in (1, 2, 3, 4):
        assert f'id="page-{n}"' in page and f"Page {n}</p>" in page
    assert "Open the PDF" in page and "Sinag Handbook.pdf" in page
    with app.app_context():
        s = db.session()
        document = s.get(Document, document_id)
        assert (document.kind, document.page_count, document.file_bytes) == ("pdf", 4, len(data))
        assert [p.n for p in document.pages] == [1, 2, 3, 4]
        assert all(document.text[p.start_char:p.start_char + len(p.text)] == p.text for p in document.pages)
    original = client.get(f"/documents/{document_id}/original")
    assert original.data == data and original.mimetype == "application/pdf"
    assert "inline" in original.headers["Content-Disposition"]


def test_a_word_file_downloads_as_an_attachment_with_its_own_name(app, user):
    client, user_id = user
    data = (SAMPLES / "sb5-home-battery-manual.docx").read_bytes()
    upload(client, ("Manwal ng Baterya - Pañgalan.docx", data))
    document_id = only_document(app, user_id)
    assert "Download the original" in text(client.get(f"/documents/{document_id}"))
    original = client.get(f"/documents/{document_id}/original")
    assert original.data == data
    disposition = original.headers["Content-Disposition"]
    assert disposition.startswith("attachment") and "filename*=UTF-8''Manwal" in disposition


def test_several_files_at_once_and_the_bad_ones_are_named(app, user):
    client, user_id = user
    response = upload(client, ("faq.md", (SAMPLES / "customer-faq.md").read_bytes()),
                      ("notes.md", (SAMPLES / "q3-planning-notes.md").read_bytes()),
                      ("photo.png", b"\x89PNG"))
    assert response.status_code == 302 and response.location.endswith("/library")
    page = text(client.get("/library"))
    assert "Added 2 documents." in page and "photo.png: Page Turner reads PDF" in page
    assert "Sinag Solar Customer FAQ" in page and "Q3 2026 Planning Meeting Notes" in page
    assert "2 documents of 40" in words(client.get("/library"))


def test_no_file_chosen_is_explained(user):
    client, _ = user
    response = upload(client)
    assert response.status_code == 400 and "Choose at least one file." in text(response)


def test_when_no_file_could_be_added(app, user):
    client, _ = user
    response = upload(client, ("old.doc", b"anything"))
    assert response.status_code == 400 and "None of those files could be added" in text(response)


def test_renaming_changes_only_the_title(app, user):
    client, user_id = user
    paste(client)
    document_id = only_document(app, user_id)
    post(client, f"/documents/{document_id}/rename", {"title": "Leave rules"})
    with app.app_context():
        document = db.session().get(Document, document_id)
        assert document.title == "Leave rules" and document.text == NOTE.strip()
    response = post(client, f"/documents/{document_id}/rename", {"title": "   "}, follow_redirects=True)
    assert "A document needs a title." in text(response)


def test_deleting_takes_the_pages_and_file_with_it(app, user):
    client, user_id = user
    upload(client, ("handbook.pdf", (SAMPLES / "sinag-staff-handbook.pdf").read_bytes()))
    document_id = only_document(app, user_id)
    response = post(client, f"/documents/{document_id}/delete", follow_redirects=True)
    assert "Deleted Sinag Solar Staff Handbook." in text(response)
    with app.app_context():
        s = db.session()
        assert s.get(Document, document_id) is None
        assert s.query(DocPage).count() == 0 and s.query(DocumentFile).count() == 0


def test_nobody_else_can_see_or_change_a_document(app, user):
    client, user_id = user
    paste(client)
    document_id = only_document(app, user_id)
    other = browser(app, make_user(app, "jose", "Jose Cruz"))
    for url in (f"/documents/{document_id}", f"/documents/{document_id}/original"):
        assert other.get(url).status_code == 404
    for url in (f"/documents/{document_id}/rename", f"/documents/{document_id}/delete"):
        assert post(other, url, {"title": "Mine now"}).status_code == 404
    assert "Leave Policy" not in text(other.get("/library"))
    assert only_document(app, user_id) == document_id


def test_logged_out_visitors_go_to_the_login_page(client):
    for url in ("/library", "/documents/new", "/documents/1"):
        assert "/login" in client.get(url).location


def test_the_library_has_room_limits(app, user, monkeypatch):
    client, _ = user
    monkeypatch.setattr(documents, "ROOM", documents.Room(documents=1, words=10_000, file_bytes=10_000_000))
    paste(client)
    response = paste(client)
    assert response.status_code == 400 and "at most 1 documents" in text(response)
    monkeypatch.setattr(documents, "ROOM", documents.Room(documents=10, words=60, file_bytes=10_000_000))
    response = paste(client)
    assert response.status_code == 400 and "would go over" in text(response)


def test_the_home_page_shows_recent_documents(app, user):
    client, _ = user
    paste(client)
    page = text(client.get("/home"))
    assert "Your Library" in page and "Leave Policy" in page


def test_a_long_paste_is_not_refused_for_its_size(app, user):
    """A paste of 280,000 characters in Japanese is about 700 KB: more than Werkzeug's usual 500 KB."""
    client, user_id = user
    body = "日本語 " * 70_000
    assert len(body.encode()) > 500_000
    response = paste(client, body=body, title="Long notes")
    assert response.status_code == 302
    with app.app_context():
        assert db.session().get(Document, only_document(app, user_id)).char_count == len(body.strip())
