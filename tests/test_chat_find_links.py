"""Chat and Find Passages link to each other: a search can become a chat ("Ask Claude about this",
filled in, nothing asked until Ask), and an answer opens its search in Find Passages ("See all
passages") with the chat's documents and the answer's settings."""
import re
from html import unescape
from urllib.parse import parse_qs, urlsplit

from page_turner import collections, db
from page_turner.models import Chat

from .conftest import text, words
from .test_chats import answers_of, library, only_chat, paste, start  # noqa: F401 (fixtures)
from .test_collections import collection_id, document_ids, make_collection


def link_after(page, label):
    """The address of the link whose words end with `label`."""
    found = re.search(r'<a[^>]*href="([^"]+)"[^>]*>(?:(?!</a>).)*' + re.escape(label) + r"(?:</span>)?</a>", page, re.S)
    assert found, f"no link: {label}"
    return unescape(found.group(1))


def args_of(url):
    return {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()}


CAFETERIA = """# Cafeteria

The staff cafeteria on the second floor opens at seven in the morning on working days.
Breakfast is served until half past nine. Lunch is served from noon until two in the afternoon.
Coffee and tea are free for all employees. Please return trays to the rack by the door."""


def _user_id_of(app):
    with app.app_context():
        return db.session().query(Chat).one().user_id


def chat_count(app):
    with app.app_context():
        return db.session().query(Chat).count()


# ---------- The scope parser ----------

def test_a_list_of_documents_is_read_only_when_asked_for():
    assert collections.parse_scope("4,7", {4, 7, 9}, set(), many=True) == ("documents", [4, 7])
    assert collections.parse_scope("4,7", {4, 7, 9}, set()) == ("all", None)
    assert collections.parse_scope("4,99", {4, 7}, set(), many=True) == ("document", 4)  # not mine: dropped
    assert collections.parse_scope("98,99", {4, 7}, set(), many=True) == ("all", None)


# ---------- Find Passages -> New Chat ----------

def test_a_search_offers_to_ask_claude_with_the_same_settings(app, library):
    client, user_id = library
    battery = document_ids(app, user_id)["Battery Guide"]
    page = text(client.get(f"/search?q=red+light&mode=keyword&k=3&rerank=1&doc={battery}"))
    url = link_after(page, "Ask Claude about this")
    assert urlsplit(url).path == "/chats/new"
    assert args_of(url) == {"q": "red light", "doc": str(battery), "mode": "keyword", "k": "3", "rerank": "1"}


def test_a_search_that_finds_nothing_offers_no_chat(app, library):
    client, _ = library
    page = text(client.get("/search?q=zzzqqq&mode=keyword"))
    assert "Ask Claude about this" not in page


def test_new_chat_starts_filled_in_from_a_search_and_asks_nothing(app, library):
    client, user_id = library
    battery = document_ids(app, user_id)["Battery Guide"]
    page = text(client.get(f"/chats/new?q=red+light&doc={battery}&mode=keyword&k=3&rerank=1"))
    assert re.search(r'<textarea[^>]*name="question"[^>]*>\s*red light\s*</textarea>', page)
    assert re.search(r'value="chosen" checked', page)
    assert re.search(rf'name="documents" value="{battery}" checked', page)
    assert re.search(r'value="keyword" checked', page)
    assert re.search(r'<option value="3" selected', page)
    assert re.search(r'name="rerank" value="1" checked', page)
    assert chat_count(app) == 0


def test_new_chat_from_a_search_in_a_collection_picks_the_collection(app, library):
    client, user_id = library
    make_collection(client, "Hardware", [document_ids(app, user_id)["Battery Guide"]])
    found = collection_id(app, "Hardware")
    page = text(client.get(f"/chats/new?q=red+light&doc=c{found}"))
    assert re.search(r'value="collection" checked', page)
    assert re.search(rf'<option value="{found}" selected', page)


def test_new_chat_ignores_documents_that_are_not_mine(app, library):
    client, _ = library
    page = text(client.get("/chats/new?q=hello&doc=9999&mode=nonsense&k=7"))
    assert re.search(r'value="all" checked', page)
    assert re.search(r'value="hybrid" checked', page)
    assert re.search(r'<option value="5" selected', page)


# ---------- Chat answer -> Find Passages ----------

def test_an_answer_opens_its_search_in_find_passages(app, library):
    client, _ = library
    start(client, "How many vacation days do employees earn?", mode="keyword", k="3", rerank="1")
    chat_id = only_chat(app)
    url = link_after(text(client.get(f"/chats/{chat_id}")), "See all passages")
    assert urlsplit(url).path == "/search"
    assert args_of(url) == {"q": "How many vacation days do employees earn?", "mode": "keyword", "k": "3", "rerank": "1"}
    answer, = answers_of(app, chat_id)
    titles = {i: title for title, i in document_ids(app, _user_id_of(app)).items()}
    found = words(client.get(url))
    assert answer.hits and all(titles[hit.document_id] in found for hit in answer.hits)


def test_find_passages_from_a_chat_searches_only_its_chosen_documents(app, library):
    client, user_id = library
    response = paste(client, CAFETERIA, "Cafeteria")
    assert response.status_code == 302, text(response)
    ids = document_ids(app, user_id)
    chosen = sorted([ids["Leave Policy"], ids["Cafeteria"]])
    start(client, "When is lunch served?", scope="chosen", documents=[str(i) for i in chosen])
    page = text(client.get(f"/chats/{only_chat(app)}"))
    url = link_after(page, "See all passages")
    assert args_of(url)["doc"] == ",".join(map(str, chosen))
    found = text(client.get(url))
    assert re.search(r'selected title="[^"]*">2 chosen documents</option>', found)
    assert "Battery Guide</a>" not in found and "Cafeteria</a>" in found


def test_find_passages_from_a_collection_chat_searches_the_collection(app, library):
    client, user_id = library
    make_collection(client, "Hardware", [document_ids(app, user_id)["Battery Guide"]])
    found = collection_id(app, "Hardware")
    start(client, "What does a red light mean?", scope="collection", collection=str(found))
    url = link_after(text(client.get(f"/chats/{only_chat(app)}")), "See all passages")
    assert args_of(url)["doc"] == f"c{found}"
