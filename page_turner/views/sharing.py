"""Sharing and exporting a chat.

    POST /chats/<id>/share         make a read-only link (a new one each time)
    POST /chats/<id>/unshare       stop sharing: every link to the chat stops working
    GET  /s/<token>                the shared chat, for anyone with the link (not indexed)
    GET  /chats/<id>/export.md     the chat as Markdown
    GET  /chats/<id>/export.docx   the chat as a Word file
    GET  /chats/<id>/print         the chat as a page to print or save as a PDF
"""
from flask import Blueprint, Response, flash, redirect, render_template, url_for

from .. import answers, db, sharing
from ..auth import login_required
from .chats import load

bp = Blueprint("sharing", __name__)

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@bp.post("/chats/<int:chat_id>/share")
@login_required
def share(chat_id):
    s = db.session()
    chat = load(s, chat_id)
    sharing.share(chat)
    s.commit()
    flash("Anyone with the link can now read this chat and the words it cites, but nothing else.")
    return redirect(url_for("chats.show", chat_id=chat_id, _anchor="share"))


@bp.post("/chats/<int:chat_id>/unshare")
@login_required
def unshare(chat_id):
    s = db.session()
    chat = load(s, chat_id)
    sharing.unshare(chat)
    s.commit()
    flash("Stopped sharing. The link no longer works.")
    return redirect(url_for("chats.show", chat_id=chat_id, _anchor="share"))


def transcript_page(chat, shared):
    return render_template("chat_transcript.html", chat=chat, turns=sharing.transcript(chat), shared=shared,
                           made=sharing.made_line(chat), render_answer=answers.render, sources_of=answers.sources,
                           source_line=sharing.source_line)


@bp.get("/s/<token>")
def shared(token):
    s = db.session()
    chat = sharing.chat_from(s, token)
    response = Response(transcript_page(chat, shared=True))
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "private, no-store"
    return response


@bp.get("/chats/<int:chat_id>/print")
@login_required
def print_page(chat_id):
    return transcript_page(load(db.session(), chat_id), shared=False)


def download(body, mimetype, name):
    return Response(body, mimetype=mimetype, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@bp.get("/chats/<int:chat_id>/export.md")
@login_required
def export_markdown(chat_id):
    chat = load(db.session(), chat_id)
    return download(sharing.markdown(chat), "text/markdown; charset=utf-8", sharing.filename(chat, "md"))


@bp.get("/chats/<int:chat_id>/export.docx")
@login_required
def export_word(chat_id):
    chat = load(db.session(), chat_id)
    return download(sharing.word(chat), DOCX, sharing.filename(chat, "docx"))
