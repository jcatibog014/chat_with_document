"""Sharing a chat and taking it away: a read-only link, Markdown, Word, and a page to print.

Everything here shows the TRANSCRIPT: each question, its answer with numbered
citation tags, and each source's cited words. Never the whole documents: a
reader of a shared chat sees exactly the words the answers cite, and nothing
else of the library.

A share link is "/s/<token>": the chat's id and a random NONCE, signed
(tokens.py). Stopping sharing clears the nonce, so every old link fails; sharing
again makes a new nonce, so a link that was stopped never comes back.
"""
import io
import re
import secrets

from flask import abort, current_app, url_for

from . import answers, tokens
from .dates import utcnow
from .formatting import day
from .models import Chat

PURPOSE = "share"
BOLD = re.compile(r"\*\*(.+?)\*\*")


# ---------- The share link ----------

def share(chat):
    """Make a new link (an old one stops working)."""
    chat.share_nonce, chat.shared_at = secrets.token_urlsafe(12), utcnow()


def unshare(chat):
    chat.share_nonce, chat.shared_at = None, None


def link(chat):
    """The full address of a shared chat's link, or None."""
    if not chat.share_nonce:
        return None
    path = url_for("sharing.shared", token=tokens.make(PURPOSE, chat.id, chat.share_nonce))
    return current_app.config["BASE_URL"] + path


def chat_from(s, token):
    """The shared chat a token names, or a 404 (a wrong, changed or stopped link)."""
    parts = tokens.read(PURPOSE, token, count=2)
    if parts is None or not parts[0].isdigit():
        abort(404)
    chat = s.get(Chat, int(parts[0]))
    if chat is None or not chat.share_nonce or not secrets.compare_digest(chat.share_nonce, parts[1]):
        abort(404)
    return chat


# ---------- The transcript ----------

def scope_words(chat):
    if chat.scope == "collection":
        return f"the collection {chat.collection.name}" if chat.collection else "a collection that was deleted"
    if chat.scope == "chosen":
        return ", ".join(document.title for document in chat.documents) or "documents that were deleted"
    return "all the documents"


def transcript(chat):
    """[(question text, answer or None)] for the finished turns; a failed or unfinished answer
    shows as None ("not answered")."""
    out = []
    for question, answer in answers.turns(chat):
        if question is None:
            continue
        out.append((question.text, answer if answer is not None and answer.status == "done" else None))
    return out


def tagged_text(answer):
    """The answer's words with a [n] tag after each cited part (for Markdown and Word)."""
    text = answer.text or ""
    after = {}
    for citation in answer.citations:
        after.setdefault(min(citation.answer_end, len(text)), set()).add(citation.n)
    pieces, at = [], 0
    for place in sorted(after):
        pieces.append(text[at:place])
        pieces.append("".join(f" [{n}]" for n in sorted(after[place])))
        at = place
    pieces.append(text[at:])
    return "".join(pieces).strip()


def source_line(source):
    bits = [source["document"].title]
    if source["document"].has_pages:
        bits.append(f"p. {source['page']}")
    line = ", ".join(bits)
    if source["heading"]:
        line += f" · {source['heading'].replace(' > ', ' › ')}"
    return line


def filename(chat, extension):
    stem = re.sub(r"[^A-Za-z0-9]+", "-", chat.title).strip("-")[:60] or "chat"
    return f"{stem}.{extension}"


def made_line(chat):
    return f"Asked in Page Turner on {day(chat.created_at)}. The answers searched {scope_words(chat)}."


def markdown(chat):
    lines = [f"# {chat.title}", "", f"_{made_line(chat)}_", ""]
    for question, answer in transcript(chat):
        lines += [f"## {question}", ""]
        if answer is None:
            lines += ["_Not answered._", ""]
            continue
        lines += [tagged_text(answer), ""]
        found = answers.sources(answer)
        if found:
            lines += ["**Sources**", ""]
            for source in found:
                lines.append(f"{source['n']}. {source_line(source)}")
                for quote in source["quotes"][:3]:
                    lines.append(f"   > {quote}")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def word(chat):
    """The transcript as a Word file (bytes)."""
    from docx import Document as WordDocument
    from docx.shared import Pt

    out = WordDocument()
    out.add_heading(chat.title, level=0)
    made = out.add_paragraph()
    made.add_run(made_line(chat)).italic = True
    for question, answer in transcript(chat):
        out.add_heading(question, level=2)
        if answer is None:
            out.add_paragraph().add_run("Not answered.").italic = True
            continue
        for paragraph in re.split(r"\n\s*\n", tagged_text(answer)):
            for line in [line.strip() for line in paragraph.split("\n") if line.strip()]:
                bullet = line.startswith(("- ", "* "))
                block = out.add_paragraph(style="List Bullet" if bullet else None)
                add_runs(block, line[2:] if bullet else line)
        found = answers.sources(answer)
        if found:
            title = out.add_paragraph()
            title.add_run("Sources").bold = True
            for source in found:
                out.add_paragraph(f"[{source['n']}] {source_line(source)}")
                for quote in source["quotes"][:3]:
                    run = out.add_paragraph(style="Quote").add_run(quote)
                    run.font.size = Pt(10)
    buffer = io.BytesIO()
    out.save(buffer)
    return buffer.getvalue()


def add_runs(paragraph, text):
    """Words with **bold** parts as bold runs."""
    at = 0
    for found in BOLD.finditer(text):
        paragraph.add_run(text[at:found.start()])
        paragraph.add_run(found.group(1)).bold = True
        at = found.end()
    paragraph.add_run(text[at:])
