"""Documents in the database: saving a parsed document, finding one, the limits.

`load()` is the only way a page finds a document: another person's document is a
404, never a 403, so nobody learns that it exists.
"""
from dataclasses import dataclass

from flask import abort
from sqlalchemy import func, select

from . import parsing
from .models import DocPage, Document, DocumentFile

TITLE_MAX = 160

# What one account may keep. Every document is indexed (embedded) and searched on every
# question, so these keep both the money and the waiting small.
@dataclass(frozen=True)
class Room:
    documents: int
    words: int
    file_bytes: int


ROOM = Room(documents=40, words=400_000, file_bytes=40 * 1000 * 1000)
DEMO_ROOM = Room(documents=12, words=60_000, file_bytes=10 * 1000 * 1000)


def load(s, user, document_id):
    """The user's document, or a 404."""
    document = s.get(Document, document_id)
    if document is None or document.user_id != user.id:
        abort(404)
    return document


def listing(s, user):
    return s.scalars(select(Document).where(Document.user_id == user.id)
                     .order_by(Document.created_at.desc(), Document.id.desc())).all()


def room_of(user):
    return DEMO_ROOM if user.is_demo else ROOM


def used(s, user):
    """(documents, words, file bytes) this account keeps now."""
    row = s.execute(select(func.count(Document.id), func.coalesce(func.sum(Document.word_count), 0),
                           func.coalesce(func.sum(Document.file_bytes), 0))
                    .where(Document.user_id == user.id)).one()
    return int(row[0]), int(row[1]), int(row[2])


def room_problem(s, user, parsed=None, file_bytes=0):
    """Why this account can't add this document, or None."""
    room = room_of(user)
    count, words, size = used(s, user)
    if count >= room.documents:
        return f"You can keep at most {room.documents} documents. Delete one you no longer need first."
    if parsed is not None and words + parsed.word_count > room.words:
        return (f"Your library can hold {room.words:,} words in all, and this document would go over "
                f"({words:,} used, this one has {parsed.word_count:,}). Delete a document first.")
    if size + file_bytes > room.file_bytes:
        return f"Your files can take {room.file_bytes // 1_000_000} MB in all. Delete a document first."
    return None


def clean_title(text):
    return " ".join((text or "").split())[:TITLE_MAX] or None


def save(s, user, parsed, title=None, source_name=None, data=None, sample=False):
    """Make the Document, its pages and (for an upload) its original file. The caller commits."""
    document = Document(user_id=user.id, title=clean_title(title) or clean_title(parsing.guess_title(parsed, source_name)),
                        kind=parsed.kind, source_name=clean_title(source_name), page_count=len(parsed.pages),
                        word_count=parsed.word_count, char_count=len(parsed.text), file_bytes=len(data or b""),
                        sample=sample)
    s.add(document)
    s.flush()
    s.add_all(DocPage(document_id=document.id, n=n, start_char=start, text=text)
              for n, (start, text) in enumerate(zip(parsed.page_starts(), parsed.pages), start=1))
    if data:
        s.add(DocumentFile(document_id=document.id, content_type=parsing.CONTENT_TYPES[parsed.kind], data=data))
    s.flush()
    return document


def original(s, document):
    return s.get(DocumentFile, document.id)


def page_blocks(document):
    """[(page, [Block])] for the document page: every block knows its place in the full text."""
    return [(page, parsing.blocks(page.text, page.start_char)) for page in document.pages]
