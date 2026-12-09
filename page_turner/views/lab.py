"""The Retrieval Lab, in Settings (Settings > Lab): compare ways of searching on one question, and
build other indexes to compare.

    /lab/indexes      the main index (its details, and building it again: views/search_index.py
                      takes that form) and the Lab's other indexes; build one, delete one
    /lab/compare      one question, up to three columns of settings, side by side (a GET form)

The Evaluation Suite (views/evals.py) is the Lab's other two pages, Test Sets and Runs.
"""
from flask import Blueprint, current_app, flash, g, redirect, render_template, request, url_for

from .. import (chunking, collections, db, demo_samples, documents, embeddings, indexing, lab, parsing, pricing,
                reranking, retrieval)
from ..auth import login_required
from ..dates import utcnow
from .search import number

bp = Blueprint("lab", __name__)


@bp.get("/lab")
@login_required
def index():
    return redirect(url_for("lab.indexes"))


def column_from(args, letter, sets, default):
    """One column's settings from the address (a_set, a_mode, a_k, a_rerank), made safe. None: off."""
    key = letter.lower()
    chosen = args.get(f"{key}_set", default["set"] if default else "")
    if chosen == "off" or (not chosen and not default):
        return None
    chunk_set = sets.get(number(chosen, 0)) or sets[min(sets)]
    mode = args.get(f"{key}_mode", default["mode"] if default else "hybrid")
    mode = mode if mode in retrieval.MODES else "hybrid"
    k = number(args.get(f"{key}_k"), default["k"] if default else retrieval.DEFAULT_K)
    k = k if k in retrieval.TOP_KS else retrieval.DEFAULT_K
    rerank = args.get(f"{key}_rerank", "1" if default and default.get("rerank") else "") == "1"
    return lab.Column(letter, chunk_set, mode, k, rerank)


def defaults(s, sets, main):
    """What the columns start as: the main index by meaning and words (hybrid) and by words only,
    and a Lab index if there is one."""
    others = [chunk_set for chunk_set in sets.values() if not chunk_set.is_main]
    out = {"A": {"set": str(main.id), "mode": "hybrid", "k": 5},
           "B": {"set": str(main.id), "mode": "keyword", "k": 5},
           "C": {"set": str(others[0].id), "mode": "hybrid", "k": 5} if others else None}
    return out


@bp.get("/lab/compare")
@login_required
def compare():
    s = db.session()
    app = current_app._get_current_object()
    main = indexing.main_set(s, app, g.user)
    s.commit()
    sets = {chunk_set.id: chunk_set for chunk_set in indexing.listing(s, g.user)}
    docs = documents.listing(s, g.user)
    shelf = collections.listing(s, g.user)
    starting = defaults(s, sets, main)
    question = " ".join(request.args.get("q", "").split())[:500]
    example = not question and g.user.is_demo and bool(docs)
    if example:
        question = demo_samples.LAB_QUESTION
    columns = [column for column in (column_from(request.args, letter, sets, starting[letter]) for letter in lab.LETTERS)
               if column is not None]
    where, where_id = collections.parse_scope(request.args.get("doc"), {d.id for d in docs},
                                              {collection.id for collection, _ in shelf})
    doc = {"all": "", "document": str(where_id), "collection": f"c{where_id}"}[where]
    searched = None
    if where == "collection":
        searched = collections.document_ids(s, next(c for c, _ in shelf if c.id == where_id))
    elif where == "document":
        searched = [where_id]
    ran = False
    if question and docs and columns:
        lab.run(s, app, g.user, question, columns, searched)
        s.commit()
        ran = True
    titles = {d.id: d.title for d in docs}
    has_pages = {d.id: d.has_pages for d in docs}
    return render_template(
        "lab_compare.html", question=question, example=example, columns=columns, ran=ran, sets=sets, docs=docs,
        shelf=shelf, doc=doc, titles=titles, has_pages=has_pages, modes=retrieval.MODES, top_ks=retrieval.TOP_KS,
        letters=lab.LETTERS, agreement=lab.agreement(columns) if ran else [], describe=indexing.describe,
        model_label=embeddings.label, dollars=pricing.dollars, candidates=reranking.CANDIDATES,
        blocks_of=parsing.blocks, highlight=retrieval.highlight, tab="compare")


# ---------- Indexes ----------

def lab_room(user):
    return lab.DEMO_LAB_INDEXES if user.is_demo else lab.LAB_INDEXES


@bp.get("/lab/indexes")
@login_required
def indexes():
    s = db.session()
    app = current_app._get_current_object()
    main = indexing.main_set(s, app, g.user)
    s.commit()
    sets = indexing.listing(s, g.user)
    tokens = indexing.estimate_tokens(s, g.user)
    choices = embeddings.choices(app, g.user)
    return render_template(
        "lab_indexes.html", main=main, others=[c for c in sets if not c.is_main],
        states={c.id: indexing.progress(s, c) for c in sets}, open_change=request.args.get("change") == "1",
        sizes={c.id: indexing.sizes(s, c) for c in sets}, describe=indexing.describe, model_label=embeddings.label,
        strategies=chunking.STRATEGIES, size_choices=[(n, f"{n} tokens") for n in chunking.SIZES],
        overlap_choices=[(n, "None" if n == 0 else f"{n} tokens") for n in chunking.OVERLAPS],
        models=choices, estimate_tokens=tokens, has_voyage=embeddings.has_voyage(app),
        estimates={model: ("free" if model == embeddings.PRACTICE_MODEL
                           else pricing.cents(pricing.voyage_cost_micros(model, tokens))) for model, _, _ in choices},
        room=lab_room(g.user), used=sum(1 for c in sets if not c.is_main), dollars=pricing.dollars, tab="indexes")


@bp.post("/lab/indexes")
@login_required
def build():
    s = db.session()
    app = current_app._get_current_object()
    used = sum(1 for c in indexing.listing(s, g.user) if not c.is_main)
    if used >= lab_room(g.user):
        flash(f"You can keep {lab_room(g.user)} Lab indexes. Delete one first.", "error")
        return redirect(url_for("lab.indexes"))
    name = " ".join(request.form.get("name", "").split())[:80]
    if not name:
        flash("Give the index a name, like “Small windows”.", "error")
        return redirect(url_for("lab.indexes"))
    model = request.form.get("model", embeddings.PRACTICE_MODEL)
    moment = utcnow()
    allowed, per_day = indexing.rebuild_allowed(s, g.user, model, moment)
    if not allowed:
        s.commit()
        flash(f"You can build an index {per_day} times a day this way. Please try again tomorrow.", "error")
        return redirect(url_for("lab.indexes"))
    found = indexing.new_set(s, app, g.user, name, request.form.get("strategy"), request.form.get("size"),
                             request.form.get("overlap"), model)
    s.commit()
    indexing.start(app, s, found, moment)
    s.refresh(found)
    if found.status == "paused":
        flash(found.error, "error")
    else:
        flash(f"Built the index {found.name}." + (" Embedding has started." if found.status == "indexing" else ""))
    return redirect(url_for("lab.indexes"))


@bp.post("/lab/indexes/<int:chunk_set_id>/start")
@login_required
def resume(chunk_set_id):
    s = db.session()
    found = indexing.load(s, g.user, chunk_set_id)
    indexing.start(current_app._get_current_object(), s, found, utcnow())
    s.refresh(found)
    if found.status in ("paused", "failed"):
        flash(found.error, "error")
    return redirect(url_for("lab.indexes"))


@bp.post("/lab/indexes/<int:chunk_set_id>/delete")
@login_required
def delete(chunk_set_id):
    s = db.session()
    found = indexing.load(s, g.user, chunk_set_id)
    if found.is_main:
        flash("The main index can't be deleted. Change it to cut and embed it another way.", "error")
        return redirect(url_for("lab.indexes"))
    name = found.name
    s.delete(found)
    s.commit()
    flash(f"Deleted the index {name}.")
    return redirect(url_for("lab.indexes"))


def chunk_sets_of(s, user):
    """For other pages' menus: [(id, "name · how")]."""
    return [(c.id, f"{c.name} · {indexing.describe(c)}") for c in indexing.listing(s, user)]

