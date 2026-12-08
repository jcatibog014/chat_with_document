"""Sharing and exporting a chat (tokens.py, sharing.py, views/sharing.py): the read-only link,
stopping it, Markdown, Word and the print page. A shared chat shows only the cited words."""
import io
from urllib.parse import urlsplit

from docx import Document as WordDocument

from page_turner import db, sharing, tokens
from page_turner.models import Chat

from .conftest import browser, make_user, post, text, words
from .test_chats import library, only_chat, start  # noqa: F401 (fixtures)

QUESTION = "How many vacation days do employees earn?"


def test_a_token_is_only_good_unchanged_and_for_its_purpose(app):
    with app.test_request_context():
        token = tokens.make("share", 41, "abc")
        assert tokens.read("share", token, count=2) == ["41", "abc"]
        assert tokens.read("share", token.replace("41.", "42.", 1)) is None
        assert tokens.read("other", token) is None
        assert tokens.read("share", token, count=3) is None
        assert tokens.read("share", "") is None and tokens.read("share", "x" * 400) is None


def shared_chat(app, client):
    start(client, QUESTION)
    chat_id = only_chat(app)
    post(client, f"/chats/{chat_id}/share")
    with app.test_request_context():
        return chat_id, sharing.link(db.session().get(Chat, chat_id))


def test_a_shared_chat_can_be_read_by_anyone_with_the_link(app, library):
    client, _ = library
    chat_id, link = shared_chat(app, client)
    assert link.startswith(app.config["BASE_URL"] + "/s/")
    page = text(client.get(f"/chats/{chat_id}"))
    assert link in page and "Stop sharing" in page
    stranger = app.test_client()
    response = stranger.get(urlsplit(link).path)
    assert response.status_code == 200
    assert response.headers["X-Robots-Tag"] == "noindex, nofollow"
    shown = words(response)
    assert QUESTION in shown and "Sources" in shown and "fifteen vacation days" in shown
    assert "A chat shared with you. Read only." in shown
    assert 'name="robots" content="noindex' in text(response)
    # Only the cited words: not the rest of the library, nor the passages searched.
    assert "brownout" not in shown and "passages found" not in shown.lower()
    assert 'class="sidebar"' not in text(response) and "/documents/" not in text(response)


def test_stopping_sharing_breaks_the_link_and_a_new_link_is_new(app, library):
    client, _ = library
    chat_id, link = shared_chat(app, client)
    path = urlsplit(link).path
    post(client, f"/chats/{chat_id}/unshare")
    assert app.test_client().get(path).status_code == 404
    assert "Make a share link" in text(client.get(f"/chats/{chat_id}"))
    post(client, f"/chats/{chat_id}/share")
    assert app.test_client().get(path).status_code == 404      # the stopped link stays stopped
    with app.app_context():
        assert db.session().get(Chat, chat_id).share_nonce


def test_a_changed_or_made_up_link_is_not_found(app, library):
    client, _ = library
    _, link = shared_chat(app, client)
    path = urlsplit(link).path
    body, _, signature = path.rpartition(".")
    assert app.test_client().get(body + "." + signature[::-1]).status_code == 404
    assert app.test_client().get("/s/1.abc.def").status_code == 404


def test_someone_else_cant_share_or_export_my_chat(app, library):
    client, _ = library
    start(client, QUESTION)
    chat_id = only_chat(app)
    other = browser(app, make_user(app, "juan", "Juan Cruz"))
    assert post(other, f"/chats/{chat_id}/share").status_code == 404
    for url in (f"/chats/{chat_id}/export.md", f"/chats/{chat_id}/export.docx", f"/chats/{chat_id}/print"):
        assert other.get(url).status_code == 404


def test_markdown_has_the_answers_their_tags_and_the_cited_words(app, library):
    client, _ = library
    start(client, QUESTION)
    chat_id = only_chat(app)
    response = client.get(f"/chats/{chat_id}/export.md")
    assert response.headers["Content-Disposition"] == 'attachment; filename="How-many-vacation-days-do-employees-earn.md"'
    body = response.get_data(as_text=True)
    assert body.startswith(f"# {QUESTION}\n") and f"\n## {QUESTION}\n" in body
    assert "[1]" in body and "**Sources**" in body and "1. Leave Policy" in body and "\n   > " in body


def test_word_has_the_same_transcript(app, library):
    client, _ = library
    start(client, QUESTION)
    chat_id = only_chat(app)
    response = client.get(f"/chats/{chat_id}/export.docx")
    assert response.headers["Content-Disposition"].endswith('.docx"')
    paragraphs = [p.text for p in WordDocument(io.BytesIO(response.data)).paragraphs]
    assert paragraphs[0] == QUESTION and "Sources" in paragraphs
    assert any(p.startswith("[1] Leave Policy") for p in paragraphs)
    assert any("[1]" in p and "fifteen" in p for p in paragraphs)


def test_the_print_page_has_a_print_button_and_a_way_back(app, library):
    client, _ = library
    start(client, QUESTION)
    chat_id = only_chat(app)
    page = text(client.get(f"/chats/{chat_id}/print"))
    assert "data-print" in page and "Print or save as PDF" in page and "Back to the chat" in page
    assert 'class="sidebar"' not in page and "<script>" not in page
