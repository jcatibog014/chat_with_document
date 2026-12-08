"""Collections (collections.py, views/collections.py) and the source viewer (sources.py): groups of
documents that chats and searches can be limited to, and a citation opened at its words."""
import re

import pytest

from page_turner import db, sources
from page_turner.models import Chat, Collection, CollectionDocument, Document, Message

from .conftest import browser, make_user, post, text, words
from .test_chats import answers_of, library, only_chat, paste, start  # noqa: F401 (fixtures)
from .test_retrieval import BATTERY, LEAVE  # noqa: F401


def document_ids(app, user_id):
    with app.app_context():
        return {d.title: d.id for d in db.session().query(Document).filter_by(user_id=user_id)}


def make_collection(client, name, ids, note=""):
    response = post(client, "/library/collections/new",
                    {"name": name, "note": note, "documents": [str(i) for i in ids]})
    if response.status_code == 302:
        client.get("/home")  # shows (and so clears) the waiting messages ("Added Battery Guide.")
    return response


def collection_id(app, name):
    with app.app_context():
        return db.session().query(Collection).filter_by(name=name).one().id


# ---------- Collections ----------

def test_a_collection_holds_the_documents_ticked(app, library):
    client, user_id = library
    ids = document_ids(app, user_id)
    response = make_collection(client, "Policies", [ids["Leave Policy"]], note="For staff")
    assert response.status_code == 302
    found = collection_id(app, "Policies")
    page = words(client.get(f"/library/collections/{found}"))
    assert "Leave Policy" in page and "Battery Guide" not in page and "1 document" in page and "For staff" in page
    listing = words(client.get("/library/collections"))
    assert "Policies" in listing and "1 document" in listing
    assert "Policies" in words(client.get(f"/documents/{ids['Leave Policy']}"))


def test_a_document_can_be_in_many_collections(app, library):
    client, user_id = library
    ids = document_ids(app, user_id)
    make_collection(client, "One", [ids["Leave Policy"]])
    make_collection(client, "Two", list(ids.values()))
    with app.app_context():
        assert db.session().query(CollectionDocument).filter_by(document_id=ids["Leave Policy"]).count() == 2


def test_editing_changes_the_name_and_the_documents(app, library):
    client, user_id = library
    ids = document_ids(app, user_id)
    make_collection(client, "Policies", [ids["Leave Policy"]])
    found = collection_id(app, "Policies")
    post(client, f"/library/collections/{found}/edit", {"name": "Everything", "documents": [str(i) for i in ids.values()]})
    page = words(client.get(f"/library/collections/{found}"))
    assert "Everything" in page and "Leave Policy" in page and "Battery Guide" in page


@pytest.mark.parametrize("name, problem", [("", "A collection needs a name."),
                                           ("policies", "You already have a collection with that name.")])
def test_the_collection_form_says_what_is_wrong(app, library, name, problem):
    client, user_id = library
    make_collection(client, "Policies", [])
    response = make_collection(client, name, [])
    assert response.status_code == 400 and problem in text(response)


def test_deleting_a_collection_keeps_its_documents(app, library):
    client, user_id = library
    ids = document_ids(app, user_id)
    make_collection(client, "Policies", list(ids.values()))
    found = collection_id(app, "Policies")
    post(client, f"/library/collections/{found}/delete")
    with app.app_context():
        s = db.session()
        assert s.query(Collection).count() == 0 and s.query(Document).count() == 2


def test_a_collection_only_takes_your_own_documents_and_is_private(app, library):
    client, user_id = library
    other = browser(app, make_user(app, "other", "Other Person"))
    paste(other, BATTERY, "Secret")
    with app.app_context():
        secret = db.session().query(Document).filter_by(title="Secret").one().id
    make_collection(client, "Mine", [secret])
    found = collection_id(app, "Mine")
    with app.app_context():
        assert db.session().query(CollectionDocument).filter_by(collection_id=found).count() == 0
    assert other.get(f"/library/collections/{found}").status_code == 404
    assert post(other, f"/library/collections/{found}/delete").status_code == 404


def test_a_chat_about_a_collection_searches_only_its_documents(app, library):
    client, user_id = library
    ids = document_ids(app, user_id)
    make_collection(client, "Hardware", [ids["Battery Guide"]])
    found = collection_id(app, "Hardware")
    start(client, "How many vacation days do employees earn?", scope="collection", collection=str(found))
    chat_id = only_chat(app)
    answer, = answers_of(app, chat_id)
    assert {hit.document_id for hit in answer.hits} <= {ids["Battery Guide"]}
    assert "fifteen" not in answer.text
    page = words(client.get(f"/chats/{chat_id}"))
    assert "Searches the collection Hardware" in page
    # A document added to the collection is searched from the next question on.
    post(client, f"/library/collections/{found}/edit", {"name": "Hardware", "documents": [str(i) for i in ids.values()]})
    post(client, f"/chats/{chat_id}/ask", {"question": "How many vacation days do employees earn?"})
    later = answers_of(app, chat_id)[-1]
    assert "fifteen vacation days" in later.text


def test_a_chat_whose_collection_was_deleted_says_so(app, library):
    client, user_id = library
    ids = document_ids(app, user_id)
    make_collection(client, "Hardware", [ids["Battery Guide"]])
    found = collection_id(app, "Hardware")
    start(client, "What does a red light mean?", scope="collection", collection=str(found))
    chat_id = only_chat(app)
    post(client, f"/library/collections/{found}/delete")
    post(client, f"/chats/{chat_id}/ask", {"question": "And a green light?"})
    last = answers_of(app, chat_id)[-1]
    assert last.status == "failed" and "was deleted" in last.error
    assert "Searched a collection that was deleted" in words(client.get(f"/chats/{chat_id}"))


def test_the_new_chat_form_needs_a_collection_for_that_scope(app, library):
    client, user_id = library
    ids = document_ids(app, user_id)
    make_collection(client, "Hardware", [ids["Battery Guide"]])
    response = start(client, scope="collection", collection="999")
    assert response.status_code == 400 and "Choose a collection" in text(response)
    found = collection_id(app, "Hardware")
    page = text(client.get(f"/chats/new?collection={found}"))
    assert re.search(r'value="collection" checked', page)


def test_find_passages_can_search_one_collection(app, library):
    client, user_id = library
    ids = document_ids(app, user_id)
    make_collection(client, "Hardware", [ids["Battery Guide"]])
    found = collection_id(app, "Hardware")
    page = text(client.get("/search", query_string={"q": "vacation days red light", "doc": f"c{found}", "mode": "keyword"}))
    assert "Battery Guide" in page.split("passages results")[1] and "Leave Policy" not in page.split("passages results")[1]
    assert f'value="c{found}" selected' in page


# ---------- The source viewer ----------

def test_marked_puts_the_cited_words_in_a_mark():
    html, hit = sources.marked("One two <three> four", 100, [(104, 107), (108, 115)])
    assert hit
    assert str(html) == 'One <mark class="cited">two</mark> <mark class="cited">&lt;three&gt;</mark> four'
    assert sources.marked("Nothing here", 0, [(50, 60)]) == ("Nothing here", False)


def test_overlapping_ranges_become_one_mark():
    html, _ = sources.marked("abcdefgh", 0, [(1, 4), (3, 6)])
    assert str(html) == 'a<mark class="cited">bcdef</mark>gh'


def test_a_citation_tag_opens_the_document_at_the_cited_words(app, library):
    client, _ = library
    start(client)
    chat_id = only_chat(app)
    answer, = answers_of(app, chat_id)
    citation = answer.citations[0]
    page = client.get(f"/chats/{chat_id}")
    assert f'href="/chats/{chat_id}/answers/{answer.id}/sources/1#cited"' in text(page)
    viewer = client.get(f"/chats/{chat_id}/answers/{answer.id}/sources/1")
    assert viewer.status_code == 200
    html = text(viewer)
    marked_words = " ".join(re.findall(r'<mark class="cited">(.*?)</mark>', html))
    assert " ".join(citation.cited_text.split()) in " ".join(marked_words.split())
    assert 'id="cited"' in html and "Why This Passage" in html and "Cosine" in html
    assert "Source 1 of the answer to" in words(viewer)


def test_each_passage_found_opens_in_the_viewer(app, library):
    client, _ = library
    start(client)
    chat_id = only_chat(app)
    answer, = answers_of(app, chat_id)
    page = text(client.get(f"/chats/{chat_id}"))
    assert f"/chats/{chat_id}/answers/{answer.id}/passages/1#cited" in page
    viewer = words(client.get(f"/chats/{chat_id}/answers/{answer.id}/passages/1"))
    assert "Passage No. 1 found for" in viewer and "Why This Passage" in viewer
    assert client.get(f"/chats/{chat_id}/answers/{answer.id}/passages/99").status_code == 404
    assert client.get(f"/chats/{chat_id}/answers/{answer.id}/sources/99").status_code == 404


def test_the_viewer_is_private(app, library):
    client, _ = library
    start(client)
    chat_id = only_chat(app)
    answer, = answers_of(app, chat_id)
    other = browser(app, make_user(app, "other", "Other Person"))
    assert other.get(f"/chats/{chat_id}/answers/{answer.id}/sources/1").status_code == 404


def test_the_words_are_found_after_the_index_is_built_again(app, library):
    """A citation keeps its place in the document, not just its passage."""
    client, _ = library
    start(client)
    chat_id = only_chat(app)
    answer, = answers_of(app, chat_id)
    post(client, "/library/index", {"strategy": "fixed", "size": "100", "overlap": "25", "model": "practice-256"})
    with app.app_context():
        assert db.session().get(Message, answer.id).citations[0].chunk_id is None
    html = text(client.get(f"/chats/{chat_id}/answers/{answer.id}/sources/1"))
    marked_words = " ".join(re.findall(r'<mark class="cited">(.*?)</mark>', html))
    assert " ".join(answer.citations[0].cited_text.split()) in " ".join(marked_words.split())
    assert "Cosine" in html  # the saved search still knows the passage by its place
