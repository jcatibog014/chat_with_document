"""Library > Collections: named groups of documents. Make one, choose its documents, rename it,
delete it (its documents stay). A chat, a search or a test set can be limited to one."""
from flask import Blueprint, flash, g, redirect, render_template, request, url_for
from sqlalchemy import select

from .. import collections, db, documents
from ..auth import login_required
from ..dates import utcnow
from ..models import Chat, Collection

bp = Blueprint("collections", __name__)


def chosen_ids():
    return {int(x) for x in request.form.getlist("documents") if x.isdigit()}


@bp.get("/library/collections")
@login_required
def index():
    s = db.session()
    return render_template("collections.html", rows=collections.listing(s, g.user),
                           has_docs=bool(documents.listing(s, g.user)), most=collections.most_of(g.user),
                           tab="collections")


@bp.route("/library/collections/new", methods=["GET", "POST"])
@login_required
def new():
    s = db.session()
    docs = documents.listing(s, g.user)
    form, errors, picked = {}, {}, set()
    if request.method == "POST":
        form = request.form
        picked = chosen_ids()
        name = collections.clean_name(request.form.get("name"))
        errors = collections.form_problems(s, g.user, name)
        if not errors:
            found = Collection(user_id=g.user.id, name=name, note=collections.clean_note(request.form.get("note")),
                               created_at=utcnow())
            s.add(found)
            s.flush()
            collections.set_documents(s, g.user, found, picked)
            s.commit()
            flash(f"Made the collection {found.name}.")
            return redirect(url_for("collections.show", collection_id=found.id))
    return render_template("collection_form.html", collection=None, docs=docs, form=form, errors=errors,
                           picked=picked), 400 if errors else 200


@bp.get("/library/collections/<int:collection_id>")
@login_required
def show(collection_id):
    s = db.session()
    found = collections.load(s, g.user, collection_id)
    chats = s.scalars(select(Chat).where(Chat.collection_id == found.id).order_by(Chat.updated_at.desc())).all()
    return render_template("collection.html", collection=found, chats=chats)


@bp.route("/library/collections/<int:collection_id>/edit", methods=["GET", "POST"])
@login_required
def edit(collection_id):
    s = db.session()
    found = collections.load(s, g.user, collection_id)
    docs = documents.listing(s, g.user)
    form, errors, picked = {"name": found.name, "note": found.note}, {}, set(collections.document_ids(s, found))
    if request.method == "POST":
        form = request.form
        picked = chosen_ids()
        name = collections.clean_name(request.form.get("name"))
        errors = collections.form_problems(s, g.user, name, found)
        if not errors:
            found.name, found.note = name, collections.clean_note(request.form.get("note"))
            collections.set_documents(s, g.user, found, picked)
            s.commit()
            flash("The collection is saved.")
            return redirect(url_for("collections.show", collection_id=found.id))
    return render_template("collection_form.html", collection=found, docs=docs, form=form, errors=errors,
                           picked=picked), 400 if errors else 200


@bp.post("/library/collections/<int:collection_id>/delete")
@login_required
def delete(collection_id):
    s = db.session()
    found = collections.load(s, g.user, collection_id)
    name = found.name
    s.delete(found)  # its documents stay; chats about it then search nothing (they say so)
    s.commit()
    flash(f"Deleted the collection {name}. Its documents are still in your library.")
    return redirect(url_for("collections.index"))
