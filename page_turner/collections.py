"""Collections: named groups of a user's documents ("HR and Policies", "Customer Support").

A document can be in many collections, and a collection holds many documents
(MANY-TO-MANY, through collection_documents). A chat, a search, a Lab comparison
or a test set can be limited to one collection: it then searches the documents
that are in the collection AT THAT MOMENT, so adding a document to a collection
adds it to every chat about that collection.

`load()` is the only way a page finds a collection: another person's is a 404.
"""
from flask import abort
from sqlalchemy import func, select

from .models import Collection, CollectionDocument, Document

NAME_MAX = 80
NOTE_MAX = 200
MOST, DEMO_MOST = 30, 10


def load(s, user, collection_id):
    found = s.get(Collection, collection_id)
    if found is None or found.user_id != user.id:
        abort(404)
    return found


def listing(s, user):
    """[(collection, documents in it)], by name."""
    return s.execute(select(Collection, func.count(CollectionDocument.document_id))
                     .outerjoin(CollectionDocument, CollectionDocument.collection_id == Collection.id)
                     .where(Collection.user_id == user.id).group_by(Collection.id)
                     .order_by(func.lower(Collection.name), Collection.id)).all()


def most_of(user):
    return DEMO_MOST if user.is_demo else MOST


def clean_name(text):
    return " ".join((text or "").split())[:NAME_MAX]


def clean_note(text):
    return " ".join((text or "").split())[:NOTE_MAX]


def document_ids(s, collection):
    return [row for row in s.scalars(select(CollectionDocument.document_id)
                                     .where(CollectionDocument.collection_id == collection.id))]


def set_documents(s, user, collection, wanted):
    """Make the collection hold exactly these documents (only the user's own count)."""
    mine = set(s.scalars(select(Document.id).where(Document.user_id == user.id)))
    wanted = set(wanted) & mine
    have = set(document_ids(s, collection))
    for document_id in have - wanted:
        s.delete(s.get(CollectionDocument, (collection.id, document_id)))
    for document_id in sorted(wanted - have):
        s.add(CollectionDocument(collection_id=collection.id, document_id=document_id))
    s.flush()
    s.expire(collection, ["documents"])


def of_document(s, document):
    """The collections a document is in, by name."""
    return s.scalars(select(Collection).join(CollectionDocument, CollectionDocument.collection_id == Collection.id)
                     .where(CollectionDocument.document_id == document.id)
                     .order_by(func.lower(Collection.name))).all()


def form_problems(s, user, name, collection=None):
    problems = {}
    if not name:
        problems["name"] = "A collection needs a name."
    else:
        clash = s.scalar(select(Collection.id).where(Collection.user_id == user.id,
                                                     func.lower(Collection.name) == name.lower()))
        if clash is not None and (collection is None or clash != collection.id):
            problems["name"] = "You already have a collection with that name."
    if collection is None:
        count = s.scalar(select(func.count(Collection.id)).where(Collection.user_id == user.id))
        if count >= most_of(user):
            problems["name"] = f"You can keep {most_of(user)} collections. Delete one you no longer need first."
    return problems


def parse_scope(value, doc_ids, collection_ids, many=False):
    """A "search in" choice from a form: "" (all documents), "12" (a document) or "c3" (a
    collection). Returns ("all"|"document"|"collection", id or None), safe. With `many`,
    "4,7" (some documents, as a chat that searches chosen ones) gives ("documents", [4, 7])."""
    value = (value or "").strip()
    if many and "," in value:
        picked = sorted({int(x) for x in value.split(",") if x.strip().isdigit()} & set(doc_ids))
        if len(picked) > 1:
            return "documents", picked
        value = str(picked[0]) if picked else ""
    if value.startswith("c") and value[1:].isdigit() and int(value[1:]) in collection_ids:
        return "collection", int(value[1:])
    if value.isdigit() and int(value) in doc_ids:
        return "document", int(value)
    return "all", None
