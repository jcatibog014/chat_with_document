"""Chats: ask questions about your documents, and get answers with their sources.

    /chats                         your chats
    /chats/new                     start one: the first question, and which documents
    /chats/<id>                    the conversation, with the box for the next question
    POST /chats/<id>/ask           a question: saved with a waiting answer
    GET  /chats/<id>/answers/<a>/stream    the answer, streamed (server-sent events)
    POST /chats/<id>/answers/<a>/answer    the answer, without JavaScript (the page waits)

With JavaScript, Ask saves the question and the page opens the stream at once: the
words appear as Claude writes them, and when it ends the server sends the finished
answer card (its citations and sources), which replaces the streamed words. Without
JavaScript, Ask waits for the whole answer and shows the page again.
"""
import json

from flask import (Blueprint, Response, abort, current_app, flash, g, jsonify, redirect, render_template, request,
                   stream_with_context, url_for)
from sqlalchemy import func, select

from .. import (answers, budget, collections, db, documents, embeddings, llm, pricing, reranking, retrieval,
               sharing, sources)
from ..auth import login_required
from ..dates import utcnow
from ..models import Chat, ChatDocument, Document, Message, Setting, User
from . import home, settings

bp = Blueprint("chats", __name__)
MAX_CHATS, DEMO_MAX_CHATS = 200, 20
MAX_QUESTIONS = 40   # in one chat
SCOPES = ("all", "chosen", "collection")


def load(s, chat_id):
    chat = s.get(Chat, chat_id)
    if chat is None or chat.user_id != g.user.id:
        abort(404)
    return chat


def load_answer(s, chat, answer_id):
    answer = s.get(Message, answer_id)
    if answer is None or answer.chat_id != chat.id or answer.role != "assistant":
        abort(404)
    return answer


def search_settings(form, chat=None):
    """The search settings of a question (from the form), made safe."""
    mode = form.get("mode") if form.get("mode") in retrieval.MODES else "hybrid"
    try:
        k = int(form.get("k", retrieval.DEFAULT_K))
    except ValueError:
        k = retrieval.DEFAULT_K
    return mode, (k if k in retrieval.TOP_KS else retrieval.DEFAULT_K), form.get("rerank") == "1"


def question_problem(question):
    if not question:
        return "Type a question."
    if len(question) > answers.MAX_QUESTION:
        return f"Keep the question under {answers.MAX_QUESTION:,} characters."
    return None


def ask(s, chat, question, form):
    """Save a question and its waiting answer. Counts one of today's questions (with Claude).
    Returns the answer, or raises budget.OverBudget."""
    app = current_app._get_current_object()
    budget.check_question(s, app, g.user, utcnow())
    mode, k, rerank = search_settings(form)
    chat.messages.append(Message(role="user", text=question, created_at=utcnow()))
    answer = Message(role="assistant", status="waiting", mode=mode, k=k, rerank=rerank, created_at=utcnow())
    chat.messages.append(answer)
    chat.updated_at = utcnow()
    s.flush()
    return answer


def answer_now(s, chat, answer):
    """Answer while the page waits (no JavaScript, or a demo seed)."""
    for _ in answers.run(s, current_app._get_current_object(), g.user, answer):
        pass


def open_answer(chat):
    return next((m for m in chat.messages if m.role == "assistant" and m.status in ("waiting", "answering")), None)


def page_values(s):
    app = current_app._get_current_object()
    moment = utcnow()
    return {"practice": llm.is_practice(app), "left": budget.left_today(s, app, g.user, moment),
            "per_day": budget.allowed_per_day(app, g.user), "modes": retrieval.MODES, "top_ks": retrieval.TOP_KS,
            "candidates": reranking.CANDIDATES, "model_label": pricing.model(llm.current_model(s)).label,
            "embed_label": embeddings.label(embeddings.default_model(app, g.user))}


# ---------- Pages ----------

@bp.get("/chats")
@login_required
def index():
    s = db.session()
    rows = s.execute(select(Chat, func.count(Message.id)).outerjoin(Message, (Message.chat_id == Chat.id) & (Message.role == "user"))
                     .where(Chat.user_id == g.user.id).group_by(Chat.id).order_by(Chat.updated_at.desc(), Chat.id.desc())).all()
    has_docs = s.scalar(select(func.count(Document.id)).where(Document.user_id == g.user.id)) > 0
    return render_template("chats.html", chats=rows, has_docs=has_docs)


@bp.route("/chats/new", methods=["GET", "POST"])
@login_required
def new():
    s = db.session()
    docs = documents.listing(s, g.user)
    shelf = [(collection, count) for collection, count in collections.listing(s, g.user)]
    shelf_ids = {collection.id for collection, _ in shelf}
    asked_for = request.args.get("collection", "")
    errors, form, chosen = {}, {"scope": "all"}, set()
    if asked_for.isdigit() and int(asked_for) in shelf_ids:
        form = {"scope": "collection", "collection": asked_for}
    # From Find Passages ("Ask Claude about this"): the same question, documents and settings.
    where, where_id = collections.parse_scope(request.args.get("doc"), {d.id for d in docs}, shelf_ids, many=True)
    if where == "collection":
        form = {"scope": "collection", "collection": str(where_id)}
    elif where in ("document", "documents"):
        form, chosen = {"scope": "chosen"}, set(where_id if where == "documents" else [where_id])
    if request.args.get("q"):
        form = {**form, "question": " ".join(request.args["q"].split())[:answers.MAX_QUESTION]}
    defaults = search_settings(request.args) if "mode" in request.args else ("hybrid", retrieval.DEFAULT_K, False)
    collection_id = None
    if request.method == "POST":
        form = request.form
        question = " ".join(request.form.get("question", "").split())
        scope = request.form.get("scope") if request.form.get("scope") in SCOPES else "all"
        chosen = {int(x) for x in request.form.getlist("documents") if x.isdigit()} & {d.id for d in docs}
        errors["question"] = question_problem(question)
        if scope == "chosen" and not chosen:
            errors["documents"] = "Choose at least one document, or ask about all of them."
        if scope == "collection":
            picked = request.form.get("collection", "")
            collection_id = int(picked) if picked.isdigit() and int(picked) in shelf_ids else None
            if collection_id is None:
                errors["collection"] = "Choose a collection, or ask about all your documents."
        allowed = DEMO_MAX_CHATS if g.user.is_demo else MAX_CHATS
        if s.scalar(select(func.count(Chat.id)).where(Chat.user_id == g.user.id)) >= allowed:
            errors["question"] = f"You have {allowed} chats, the most there can be. Delete some old ones first."
        errors = {key: value for key, value in errors.items() if value}
        if not errors and docs:
            chat = Chat(user_id=g.user.id, title=answers.title_from(question), scope=scope,
                        collection_id=collection_id, created_at=utcnow(), updated_at=utcnow())
            s.add(chat)
            s.flush()
            for document_id in sorted(chosen) if scope == "chosen" else []:
                s.add(ChatDocument(chat_id=chat.id, document_id=document_id))
            s.flush()
            s.refresh(chat)
            try:
                answer = ask(s, chat, question, request.form)
            except budget.OverBudget as stop:
                s.rollback()
                flash(str(stop), "error")
                return redirect(url_for("chats.new"))
            s.commit()
            if request.form.get("js") != "1":
                answer_now(s, chat, answer)
            return redirect(url_for("chats.show", chat_id=chat.id))
    return render_template("chat_new.html", docs=docs, errors=errors, form=form, picked=chosen, shelf=shelf,
                           defaults=defaults, **page_values(s)), 400 if errors else 200


@bp.get("/chats/<int:chat_id>")
@login_required
def show(chat_id):
    s = db.session()
    chat = load(s, chat_id)
    moment = utcnow()
    for message in chat.messages:  # an answer whose stream died with the server
        if answers.is_stale(message, moment):
            message.status, message.error = "failed", "The answer stopped before the end. Please ask again."
    s.commit()
    last = next((m for m in reversed(chat.messages) if m.role == "assistant"), None)
    defaults = (last.mode, last.k, last.rerank) if last else ("hybrid", retrieval.DEFAULT_K, False)
    return render_template("chat.html", chat=chat, turns=answers.turns(chat), busy=open_answer(chat) is not None,
                           defaults=defaults, share_link=sharing.link(chat), **page_values(s), **card_helpers())


def card_helpers():
    def render_answer(answer):
        # Each tag opens the source viewer at the cited words.
        return answers.render(answer, link=lambda n: url_for("chats.source", chat_id=answer.chat_id,
                                                              answer_id=answer.id, n=n, _anchor="cited"))
    return {"render_answer": render_answer, "sources_of": answers.sources, "cost_of": answers.cost_words,
            "question_of": answers.question_of, "find_link": find_link,
            "model_name": lambda model: pricing.MODELS[model].label if model in pricing.MODELS else model}


def find_link(chat, answer):
    """Find Passages, for the words an answer searched for, in the chat's documents, with its settings."""
    question = answers.question_of(answer)
    query = answer.search_query or (question.text if question else "")
    if chat.scope == "collection":
        doc = f"c{chat.collection_id}" if chat.collection_id else None
    elif chat.scope == "chosen":
        doc = ",".join(str(i) for i in sorted(d.id for d in chat.documents)) or None
    else:
        doc = None
    return url_for("search.index", q=query, doc=doc, mode=answer.mode, k=answer.k, rerank="1" if answer.rerank else None)


# ---------- The source viewer ----------

def hit_for(answer, citation):
    """The passage the search found that holds a citation (its scores), if any."""
    for hit in answer.hits:
        if citation.chunk_id is not None and hit.chunk_id == citation.chunk_id:
            return hit
    return next((hit for hit in answer.hits if hit.document_id == citation.document_id
                 and hit.start_char <= citation.start_char < hit.end_char), None)


def show_source(chat, answer, document, ranges, hit, **values):
    s = db.session()
    pages = sources.pages_with(document, ranges)
    first_page = pages[0][0].n if pages else 1
    return render_template("source.html", chat=chat, answer=answer, question=answers.question_of(answer),
                           document=document, pages=pages, hit=hit, first_page=first_page,
                           has_file=documents.original(s, document) is not None, **values)


@bp.get("/chats/<int:chat_id>/answers/<int:answer_id>/sources/<int:n>")
@login_required
def source(chat_id, answer_id, n):
    """Source [n] of an answer: its document, open at the cited words, and why it was found."""
    s = db.session()
    chat = load(s, chat_id)
    answer = load_answer(s, chat, answer_id)
    cited = [citation for citation in answer.citations if citation.n == n]
    if not cited:
        abort(404)
    quotes = []
    for citation in cited:
        quote = " ".join(citation.cited_text.split())
        if quote and quote not in quotes:
            quotes.append(quote)
    return show_source(chat, answer, cited[0].document, [(c.start_char, c.end_char) for c in cited],
                       hit_for(answer, cited[0]), n=n, quotes=quotes, rank=None)


@bp.get("/chats/<int:chat_id>/answers/<int:answer_id>/passages/<int:rank>")
@login_required
def passage(chat_id, answer_id, rank):
    """A passage the search found for an answer (cited or not), marked in its document."""
    s = db.session()
    chat = load(s, chat_id)
    answer = load_answer(s, chat, answer_id)
    hit = next((hit for hit in answer.hits if hit.rank == rank), None)
    if hit is None:
        abort(404)
    return show_source(chat, answer, hit.document, [(hit.start_char, hit.end_char)], hit, n=None, quotes=[],
                       rank=rank)


@bp.post("/chats/<int:chat_id>/ask")
@login_required
def ask_more(chat_id):
    s = db.session()
    chat = load(s, chat_id)
    wants_json = request.form.get("js") == "1"
    question = " ".join(request.form.get("question", "").split())
    problem = question_problem(question)
    if problem is None and open_answer(chat) is not None:
        problem = "Wait for the answer to finish, then ask the next question."
    if problem is None and sum(1 for m in chat.messages if m.role == "user") >= MAX_QUESTIONS:
        problem = f"A chat can have {MAX_QUESTIONS} questions. Start a new chat to ask more."
    if problem is None:
        try:
            answer = ask(s, chat, question, request.form)
        except budget.OverBudget as stop:
            s.rollback()
            problem = str(stop)
    if problem:
        if wants_json:
            return jsonify({"problem": problem}), 400
        flash(problem, "error")
        return redirect(url_for("chats.show", chat_id=chat.id))
    s.commit()
    if wants_json:
        question_message = answers.question_of(answer)
        html = render_template("_turn.html", chat=chat, question=question_message, answer=answer, streaming=True,
                               **card_helpers())
        return jsonify({"html": html, "stream": url_for("chats.stream", chat_id=chat.id, answer_id=answer.id)})
    answer_now(s, chat, answer)
    return redirect(url_for("chats.show", chat_id=chat.id, _anchor=f"answer-{answer.id}"))


@bp.post("/chats/<int:chat_id>/answers/<int:answer_id>/answer")
@login_required
def answer_waiting(chat_id, answer_id):
    """Without JavaScript: answer a question that is still waiting."""
    s = db.session()
    chat = load(s, chat_id)
    answer = load_answer(s, chat, answer_id)
    if answer.status == "waiting":
        answer_now(s, chat, answer)
    return redirect(url_for("chats.show", chat_id=chat.id, _anchor=f"answer-{answer.id}"))


def event(name, data):
    return f"event: {name}\ndata: {json.dumps(data)}\n\n"


@bp.get("/chats/<int:chat_id>/answers/<int:answer_id>/stream")
@login_required
def stream(chat_id, answer_id):
    """The answer as server-sent events: status, query, text (as it is written), then done
    with the finished card's HTML."""
    s = db.session()
    chat = load(s, chat_id)
    answer = load_answer(s, chat, answer_id)
    app = current_app._get_current_object()
    user_id = g.user.id

    def events():
        # The request's session closes when the view returns, before the first event: the
        # stream has a session of its own.
        own = db.new_session(app)
        mine = own.get(Message, answer.id)
        try:
            if mine.status == "waiting":
                for kind, value in answers.run(own, app, own.get(User, user_id), mine):
                    if kind in ("status", "query", "text"):
                        yield event(kind, {"words": value})
            own.refresh(mine)
            yield event("done", {"html": render_template("_answer.html", chat=mine.chat, answer=mine, **card_helpers())})
        except GeneratorExit:  # the visitor left: the answer can't finish
            own.rollback()
            if mine.status in ("waiting", "answering"):
                mine.status, mine.error = "failed", "The answer stopped before the end. Please ask again."
                own.commit()
            raise
        finally:
            own.close()

    return Response(stream_with_context(events()), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@bp.post("/chats/<int:chat_id>/answers/<int:answer_id>/feedback")
@login_required
def feedback(chat_id, answer_id):
    s = db.session()
    chat = load(s, chat_id)
    answer = load_answer(s, chat, answer_id)
    value = {"up": 1, "down": -1}.get(request.form.get("value"))
    answer.feedback = None if value == answer.feedback else value  # the same button again takes it back
    s.commit()
    if request.form.get("js") == "1":
        return jsonify({"feedback": answer.feedback})
    return redirect(url_for("chats.show", chat_id=chat.id, _anchor=f"answer-{answer.id}"))


@bp.post("/chats/<int:chat_id>/delete")
@login_required
def delete(chat_id):
    s = db.session()
    chat = load(s, chat_id)
    title = chat.title
    s.delete(chat)
    s.commit()
    flash(f"Deleted the chat “{title}”.")
    return redirect(url_for("chats.index"))


# ---------- Home: recent chats ----------

def recent_chats(s, user):
    return {"recent_chats": s.scalars(select(Chat).where(Chat.user_id == user.id)
                                      .order_by(Chat.updated_at.desc(), Chat.id.desc()).limit(4)).all()}


if ("_home_chats.html", recent_chats) not in home.panels:
    home.panels.insert(0, ("_home_chats.html", recent_chats))  # above the library


# ---------- Settings: the admin's Claude choices ----------

def claude_values(s, user):
    if not user.is_admin:
        return {}
    return {"claude_models": [(m.id, m.label, m.note) for m in pricing.MODELS.values()],
            "claude_model": llm.current_model(s), "chat_effort": answers.chat_effort(s), "efforts": answers.EFFORTS}


def save_claude(s, user):
    if not user.is_admin:
        abort(404)
    model = request.form.get("model")
    effort = request.form.get("chat_effort")
    if model not in pricing.MODELS or effort not in answers.EFFORTS:
        flash("Choose a model and an effort from the lists.", "error")
        return settings.to("usage", "claude")
    for key, value in (("model", model), ("chat_effort", effort)):
        row = s.get(Setting, key)
        if row is None:
            s.add(Setting(key=key, value=value))
        else:
            row.value = value
    s.commit()
    flash(f"Answers now come from {pricing.MODELS[model].label}, with {effort} effort.")
    return settings.to("usage", "claude")


if ("usage", "_settings_claude.html", claude_values) not in settings.sections:
    settings.sections.append(("usage", "_settings_claude.html", claude_values))
settings.handlers["claude"] = ("usage", save_claude)
