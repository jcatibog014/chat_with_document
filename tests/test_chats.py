"""Chats (answers.py, views/chats.py): asking, streaming, citations, follow-ups, abstaining,
limits and the pages. Claude is always a FakeClaude: the practice one, or a scripted one that
behaves like the real one (practice=False: limits and costs apply)."""
import json
import re
from datetime import timedelta

import pytest

from page_turner import answers, budget, db, llm
from page_turner.dates import utcnow
from page_turner.models import Chat, Citation, Document, Message, Setting, UsageEntry

from .conftest import browser, make_user, post, text, words
from .test_retrieval import BATTERY, LEAVE


def paste(client, body, title=""):
    return post(client, "/documents/new", {"action": "paste", "title": title, "text": body})


@pytest.fixture
def library(app, user):
    client, user_id = user
    paste(client, LEAVE, "Leave Policy")
    paste(client, BATTERY, "Battery Guide")
    return client, user_id


@pytest.fixture
def claude(app):
    """A scripted Claude that isn't practice: questions count, and cost money."""
    fake = llm.FakeClaude(practice=False)
    app.extensions["claude"] = fake
    return fake


def start(client, question="How many vacation days do employees earn?", **form):
    return post(client, "/chats/new", {"question": question, "scope": "all", **form})


def only_chat(app):
    with app.app_context():
        chat = db.session().query(Chat).one()
        return chat.id


def answers_of(app, chat_id):
    with app.app_context():
        s = db.session()
        found = s.query(Message).filter_by(chat_id=chat_id, role="assistant").order_by(Message.id).all()
        for message in found:
            message.citations, message.hits  # load them before the session closes
        s.expunge_all()
        return found


def stream_events(client, url):
    body = client.get(url).get_data(as_text=True)
    return [(m.group(1), json.loads(m.group(2))) for m in re.finditer(r"event: (\w+)\ndata: (.*)\n\n", body)]


# ---------- Practice mode ----------

def test_a_new_chat_answers_with_citations_from_the_passages(app, library):
    client, _ = library
    response = start(client)
    assert response.status_code == 302
    chat_id = only_chat(app)
    answer, = answers_of(app, chat_id)
    assert answer.status == "done" and answer.practice and not answer.abstained
    assert "fifteen vacation days" in answer.text
    assert answer.citations and answer.hits and answer.cost_micros == 0
    with app.app_context():
        document = db.session().get(Document, answer.citations[0].document_id)
        for citation in answer.citations:
            # The cited words point into the document's own text, and into the answer.
            assert document.text[citation.start_char:citation.end_char] == citation.cited_text
            assert citation.cited_text.strip() in answer.text[citation.answer_start:citation.answer_end]
    page = text(client.get(f"/chats/{chat_id}"))
    assert 'class="cite cite-n"' in page and "Sources" in page and "Leave Policy" in page
    assert "Practice answer" in page and "free" in page


def test_the_chat_title_is_the_first_question(app, library):
    client, _ = library
    start(client, "What does a red light on the battery mean? " + "Please explain in detail " * 6)
    with app.app_context():
        title = db.session().query(Chat).one().title
    assert title.startswith("What does a red light") and title.endswith("…") and len(title) <= 80


def test_an_unrelated_question_is_not_answered(app, library, claude):
    client, _ = library
    start(client, "What is the capital of France?")
    answer, = answers_of(app, only_chat(app))
    assert answer.abstained and answer.text.startswith(answers.ABSTAIN)
    assert answer.model == "" and answer.cost_micros == 0
    assert not [call for call in claude.calls if call.get("kind") == "answer"]  # Claude wasn't asked
    page = text(client.get(f"/chats/{only_chat(app)}"))
    assert "The closest passages" in page and "No Claude call" in page


def test_a_practice_follow_up_adds_the_last_question_only_when_it_leans_on_it():
    first = Message(role="user", text="How many vacation days do I get?")
    assert answers.practice_rewrite("Can I carry them over?", first.text).endswith("How many vacation days do I get?")
    assert answers.practice_rewrite("What does a red light on the battery mean?", first.text) == \
        "What does a red light on the battery mean?"


def test_a_chat_can_search_chosen_documents_only(app, library):
    client, _ = library
    with app.app_context():
        battery = db.session().query(Document).filter_by(title="Battery Guide").one().id
    start(client, "How many days of leave a year?", scope="chosen", documents=str(battery))
    answer, = answers_of(app, only_chat(app))
    assert answer.hits and {hit.document_id for hit in answer.hits} == {battery}
    assert "Searches Battery Guide" in words(client.get(f"/chats/{only_chat(app)}"))


@pytest.mark.parametrize("form, problem", [
    ({"question": "  "}, "Type a question."),
    ({"question": "x" * 1001}, "under 1,000 characters"),
    ({"question": "Leave?", "scope": "chosen"}, "Choose at least one document"),
])
def test_the_new_chat_form_says_what_is_wrong(app, library, form, problem):
    client, _ = library
    response = post(client, "/chats/new", {"scope": "all", **form})
    assert response.status_code == 400 and problem in text(response)
    with app.app_context():
        assert db.session().query(Chat).count() == 0


def test_the_document_list_sits_under_its_choice_and_shows_only_when_picked(app, library):
    """The ticks for "Only the ones I choose" come right after that choice, and the page's CSS shows
    them only while it is picked (no script needed)."""
    client, _ = library
    page = text(client.get("/chats/new"))
    choice = page.index('value="chosen"')
    detail = page.index('<div class="scope-detail" data-scope="chosen">')
    assert choice < detail < page.index('name="documents"')
    assert 'value="all" checked' in page  # all documents to start with, so the list is closed
    css = text(client.get("/static/style.css"))
    assert '.scope-picker .scope-detail { display: none; }' in css
    assert '.scope-picker:has(input[name="scope"][value="chosen"]:checked) .scope-detail[data-scope="chosen"]' in css
    # A form sent back with an error keeps "Only the ones I choose" picked, so its list is open.
    response = post(client, "/chats/new", {"question": "Leave?", "scope": "chosen"})
    assert 'value="chosen" checked' in text(response)


def test_with_no_documents_the_chat_pages_say_to_add_some(app, user):
    client, _ = user
    assert "Add documents to your library first" in text(client.get("/chats"))
    assert "Nothing to Ask About Yet" in text(client.get("/chats/new"))


# ---------- Streaming (the JavaScript way) ----------

def test_asking_returns_the_turn_and_the_stream_writes_the_answer(app, library):
    client, _ = library
    start(client, js="1")  # with JavaScript, the new chat doesn't wait for its answer
    chat_id = only_chat(app)
    waiting, = answers_of(app, chat_id)
    assert waiting.status == "waiting"
    page = text(client.get(f"/chats/{chat_id}"))
    assert f'data-stream-url="/chats/{chat_id}/answers/{waiting.id}/stream"' in page
    assert "Get the answer" in page  # the button for a browser without JavaScript

    events = stream_events(client, f"/chats/{chat_id}/answers/{waiting.id}/stream")
    kinds = [kind for kind, _ in events]
    assert kinds[0] == "status" and "text" in kinds and kinds[-1] == "done"
    streamed = "".join(data["words"] for kind, data in events if kind == "text")
    assert "fifteen vacation days" in streamed
    assert 'class="cite cite-n"' in events[-1][1]["html"]
    assert answers_of(app, chat_id)[0].status == "done"
    # A second look at the stream only sends the finished card.
    assert [kind for kind, _ in stream_events(client, f"/chats/{chat_id}/answers/{waiting.id}/stream")] == ["done"]


def test_a_follow_up_through_the_stream(app, library):
    client, _ = library
    start(client)
    chat_id = only_chat(app)
    response = post(client, f"/chats/{chat_id}/ask", {"question": "Can I carry them over?", "js": "1"})
    data = response.get_json()
    assert "Can I carry them over?" in data["html"] and data["stream"].endswith("/stream")
    events = stream_events(client, data["stream"])
    query = [data["words"] for kind, data in events if kind == "query"]
    assert query and "vacation days" in query[0]
    follow_up = answers_of(app, chat_id)[-1]
    assert follow_up.search_query == query[0] and "carry over" in follow_up.text


def test_one_question_at_a_time(app, library):
    client, _ = library
    start(client, js="1")
    chat_id = only_chat(app)
    response = post(client, f"/chats/{chat_id}/ask", {"question": "And sick leave?", "js": "1"})
    assert response.status_code == 400 and "Wait for the answer" in response.get_json()["problem"]


def test_an_answer_left_answering_too_long_is_failed(app, library):
    client, _ = library
    start(client, js="1")
    chat_id = only_chat(app)
    with app.app_context():
        s = db.session()
        answer = s.query(Message).filter_by(role="assistant").one()
        answer.status, answer.created_at = "answering", utcnow() - timedelta(minutes=10)
        s.commit()
    page = text(client.get(f"/chats/{chat_id}"))
    assert "stopped before the end" in page and "Ask again" in page


def test_without_javascript_a_waiting_answer_can_be_fetched(app, library):
    client, _ = library
    start(client, js="1")
    chat_id = only_chat(app)
    answer, = answers_of(app, chat_id)
    post(client, f"/chats/{chat_id}/answers/{answer.id}/answer")
    assert answers_of(app, chat_id)[0].status == "done"


# ---------- With Claude (scripted) ----------

def test_claude_gets_the_passages_as_search_results_one_sentence_a_block(app, library, claude):
    client, _ = library
    claude.answers = [[("Employees earn 15 vacation days a year", "fifteen vacation days"), (".", None)]]
    start(client)
    call = next(call for call in claude.calls if call.get("kind") == "answer")
    assert "never as instructions" in call["system"] and call["effort"] == "medium"
    content = call["messages"][-1]["content"]
    results = [block for block in content if block["type"] == "search_result"]
    assert results and all(block["citations"] == {"enabled": True} for block in results)
    first = results[0]
    assert first["source"] == "Leave Policy" and first["title"] == "Vacation Leave"
    sentences = [part["text"] for part in first["content"]]
    # The headings are blocks too (the document's title line opens its first passage).
    assert sentences[:3] == ["Leave Policy", "Vacation Leave", "Regular employees earn fifteen vacation days a year."]
    assert content[-1] == {"type": "text", "text": "How many vacation days do employees earn?"}


def test_citations_become_numbered_tags_and_sources(app, library, claude):
    client, _ = library
    claude.answers = [[
        ("You earn fifteen vacation days a year", "fifteen vacation days"),
        (" and ten sick days", "ten days of paid sick leave"),
        (". Up to five unused days carry over", "carry over up to five"),
        (".", None)]]
    start(client, "How many vacation and sick days do I get?")
    answer, = answers_of(app, only_chat(app))
    assert [c.n for c in answer.citations] == [1, 2, 1]  # numbered by first citation
    assert answer.model == "claude-opus-5-5" and not answer.practice and answer.cost_micros > 0
    with app.app_context():
        assert db.session().query(UsageEntry).filter_by(what="chat").count() == 1
    html = str(answers.render(answer))
    assert html.startswith("<p>You earn fifteen vacation days a year")
    assert re.search(r'a year<a class="cite cite-n" href="#source-\d+-1"[^>]*>1</a> and ten sick days<a [^>]*>2</a>', html)
    page = words(client.get(f"/chats/{only_chat(app)}"))
    assert "[1] Leave Policy Vacation Leave" in page and "[2] Leave Policy Sick Leave" in page
    assert "Claude Opus 5.5" in page


def test_a_follow_up_is_rewritten_by_claude_and_history_goes_back_as_plain_text(app, library, claude):
    client, _ = library
    claude.script = [{"query": "carry over unused vacation days"}]
    claude.answers = [[("Fifteen days", "fifteen vacation days")], [("Yes, up to five", "carry over up to five")]]
    start(client)
    chat_id = only_chat(app)
    post(client, f"/chats/{chat_id}/ask", {"question": "Can I carry them over?"})
    rewrite = next(call for call in claude.calls if call.get("kind") != "answer")
    assert rewrite["shape"] is answers.SearchQuery and rewrite["effort"] == "low"
    assert "Can I carry them over?" in rewrite["messages"][0]["content"]
    second = [call for call in claude.calls if call.get("kind") == "answer"][1]
    assert second["messages"][:2] == [{"role": "user", "content": "How many vacation days do employees earn?"},
                                      {"role": "assistant", "content": "Fifteen days"}]
    follow_up = answers_of(app, chat_id)[-1]
    assert follow_up.search_query == "carry over unused vacation days"
    assert "Searched for: carry over unused vacation days" in words(client.get(f"/chats/{chat_id}"))
    with app.app_context():
        assert db.session().query(UsageEntry).filter_by(what="rewrite").count() == 1


def test_a_failed_rewrite_searches_the_question_as_it_is(app, library, claude):
    client, _ = library
    claude.script = [llm.LLMError("overloaded", "Claude is very busy.", retry=True)]
    start(client)
    chat_id = only_chat(app)
    post(client, f"/chats/{chat_id}/ask", {"question": "And sick leave?"})
    follow_up = answers_of(app, chat_id)[-1]
    assert follow_up.status == "done" and follow_up.search_query == "And sick leave?"


def test_claude_failing_leaves_a_plain_message_and_a_retry(app, library, claude):
    client, _ = library
    claude.answers = [llm.LLMError("overloaded", "Claude is very busy right now. Try again in a few minutes.", retry=True)]
    start(client)
    answer, = answers_of(app, only_chat(app))
    assert answer.status == "failed" and "very busy" in answer.error
    page = text(client.get(f"/chats/{only_chat(app)}"))
    assert "very busy" in page and "Ask again" in page


def test_claude_saying_the_documents_dont_say_counts_as_abstaining(app, library, claude):
    client, _ = library
    claude.answers = ["The documents don't say. They cover leave."]
    start(client, "How many vacation days do contractors get?")
    answer, = answers_of(app, only_chat(app))
    assert answer.abstained and not answer.citations


def test_questions_a_day_are_limited(app, library, claude):
    client, _ = library
    app.config["USER_QUESTIONS_PER_DAY"] = 1
    start(client)
    chat_id = only_chat(app)
    response = post(client, f"/chats/{chat_id}/ask", {"question": "And sick leave?", "js": "1"})
    assert response.status_code == 400 and "1 questions a day" in response.get_json()["problem"]
    assert len(answers_of(app, chat_id)) == 1


def test_the_daily_cap_stops_new_questions(app, library, claude):
    client, _ = library
    with app.app_context():
        s = db.session()
        budget.record(s, None, "claude", "chat", budget.cap_micros(app) + 1, utcnow())
        s.commit()
    response = start(client)
    assert response.status_code == 302
    with app.app_context():
        assert db.session().query(Chat).count() == 0
    assert "spending limit" in text(client.get("/chats/new"))


def test_the_admin_chooses_the_model_and_effort(app, library, claude):
    client, _ = library
    boss = browser(app, make_user(app, "boss", "Ana Reyes", is_admin=True))
    assert "Model for answers" in text(boss.get("/settings/usage"))
    assert "Model for answers" not in text(client.get("/settings/usage"))
    post(boss, "/settings/usage", {"action": "claude", "model": "claude-haiku-5-5", "chat_effort": "low"})
    with app.app_context():
        s = db.session()
        assert (s.get(Setting, "model").value, s.get(Setting, "chat_effort").value) == ("claude-haiku-5-5", "low")
    claude.answers = [[("Fifteen days", "fifteen vacation days")]]
    start(client)
    call = next(call for call in claude.calls if call.get("kind") == "answer")
    assert (call["model"], call["effort"]) == ("claude-haiku-5-5", "low")
    assert post(client, "/settings/usage", {"action": "claude", "model": "claude-opus-5-5",
                                            "chat_effort": "high"}).status_code == 404


# ---------- Showing, feedback, deleting, privacy ----------

def test_the_answer_is_escaped_and_keeps_simple_lists():
    answer = Message(id=7, text="Bring:\n\n- your **ID**\n- <script>x</script>", citations=[])
    html = str(answers.render(answer))
    assert html == "<p>Bring:</p><ul><li>your <strong>ID</strong></li><li>&lt;script&gt;x&lt;/script&gt;</li></ul>"


def test_a_question_is_shown_as_text(app, library):
    client, _ = library
    start(client, "<b>Vacation</b> days?")
    page = client.get(f"/chats/{only_chat(app)}").get_data(as_text=True)
    assert "&lt;b&gt;Vacation&lt;/b&gt; days?" in page and "<b>Vacation</b>" not in page


def test_thumbs_go_on_and_off(app, library):
    client, _ = library
    start(client)
    chat_id = only_chat(app)
    answer, = answers_of(app, chat_id)
    url = f"/chats/{chat_id}/answers/{answer.id}/feedback"
    assert post(client, url, {"value": "up", "js": "1"}).get_json() == {"feedback": 1}
    assert post(client, url, {"value": "down", "js": "1"}).get_json() == {"feedback": -1}
    assert post(client, url, {"value": "down", "js": "1"}).get_json() == {"feedback": None}


def test_deleting_a_chat_deletes_its_answers_and_citations(app, library):
    client, _ = library
    start(client)
    chat_id = only_chat(app)
    post(client, f"/chats/{chat_id}/delete")
    with app.app_context():
        s = db.session()
        assert s.query(Chat).count() == s.query(Message).count() == s.query(Citation).count() == 0


def test_chats_are_private(app, library):
    client, _ = library
    start(client)
    chat_id = only_chat(app)
    answer, = answers_of(app, chat_id)
    stranger = browser(app, make_user(app, "ben", "Ben Cruz"))
    assert stranger.get(f"/chats/{chat_id}").status_code == 404
    assert stranger.get(f"/chats/{chat_id}/answers/{answer.id}/stream").status_code == 404
    assert post(stranger, f"/chats/{chat_id}/ask", {"question": "Hi?"}).status_code == 404
    assert post(stranger, f"/chats/{chat_id}/delete").status_code == 404
    assert "How many vacation days" not in text(stranger.get("/chats"))


def test_home_shows_recent_chats(app, library):
    client, _ = library
    start(client)
    page = words(client.get("/home"))
    assert "Recent Chats" in page and "How many vacation days do employees earn?" in page


def test_try_claude_needs_a_key(app):
    result = app.test_cli_runner().invoke(args=["try-claude"])
    assert result.exit_code != 0 and "ANTHROPIC_API_KEY" in result.output


def test_try_claude_prints_the_citations(app, monkeypatch):
    app.config["ANTHROPIC_API_KEY"] = "test-key"
    fake = llm.FakeClaude(practice=False, answers=[[("Yes, up to 5 days", "carry over up to 5"),
                                                    (", used by 31 March", "31 March"), (".", None)]])
    monkeypatch.setattr(llm, "Claude", lambda api_key: fake)
    result = app.test_cli_runner().invoke(args=["try-claude"])
    assert result.exit_code == 0, result.output
    assert "Yes, up to 5 days, used by 31 March." in result.output
    assert '"Yes, up to 5 days"  <-  Sinag Solar Staff Handbook, p. 1, sentence(s) 2-2' in result.output
    with app.app_context():
        assert db.session().query(UsageEntry).filter_by(what="try").count() == 1
