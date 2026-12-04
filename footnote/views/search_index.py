"""The Search Index page (Library > Search Index): how documents are cut and embedded, how far
indexing is, and building the index again with other settings."""
from flask import Blueprint, current_app, flash, g, jsonify, redirect, render_template, request, url_for

from .. import chunking, db, embeddings, indexing, pricing
from ..auth import login_required
from ..dates import utcnow

bp = Blueprint("search_index", __name__)


def cost_words(model, tokens):
    if model == embeddings.PRACTICE_MODEL:
        return "free"
    return pricing.cents(pricing.voyage_cost_micros(model, tokens))


@bp.get("/library/index")
@login_required
def show():
    s = db.session()
    app = current_app._get_current_object()
    main = indexing.main_set(s, app, g.user)
    s.commit()
    tokens = indexing.estimate_tokens(s, g.user)
    choices = embeddings.choices(app, g.user)
    return render_template(
        "search_index.html", index=main, progress=indexing.progress(s, main), sizes=indexing.sizes(s, main),
        strategies=chunking.STRATEGIES,
        size_choices=[(n, f"{n} tokens") for n in chunking.SIZES],
        overlap_choices=[(n, "None" if n == 0 else f"{n} tokens") for n in chunking.OVERLAPS],
        defaults=chunking.DEFAULTS, models=choices, model_label=embeddings.label(main.embed_model),
        has_voyage=embeddings.has_voyage(app), estimate_tokens=tokens,
        estimates={model: cost_words(model, tokens) for model, _, _ in choices},
        cost=pricing.dollars(main.cost_micros), tab="index")


@bp.post("/library/index")
@login_required
def rebuild():
    """Cut every document again with the chosen settings, then embed it all."""
    s = db.session()
    app = current_app._get_current_object()
    main = indexing.main_set(s, app, g.user)
    model = request.form.get("model", main.embed_model)
    moment = utcnow()
    allowed, per_day = indexing.rebuild_allowed(s, g.user, model, moment)
    if not allowed:
        s.commit()
        flash(f"You can build the index {per_day} times a day this way. Please try again tomorrow.", "error")
        return redirect(url_for("search_index.show"))
    indexing.rebuild(s, app, g.user, main, request.form.get("strategy"), request.form.get("size"),
                     request.form.get("overlap"), model)
    s.commit()
    indexing.start(app, s, main, moment)
    s.refresh(main)
    if main.status == "paused":
        flash(main.error, "error")
    else:
        flash("The documents are cut again." + (" Embedding has started." if main.status == "indexing" else ""))
    return redirect(url_for("search_index.show"))


@bp.post("/library/index/start")
@login_required
def resume():
    """Embed the passages still waiting (after a pause, a failure or a restart)."""
    s = db.session()
    app = current_app._get_current_object()
    main = indexing.main_set(s, app, g.user)
    indexing.start(app, s, main, utcnow())
    s.refresh(main)
    if main.status in ("paused", "failed"):
        flash(main.error, "error")
    return redirect(request.form.get("back") if request.form.get("back") == url_for("documents.index")
                    else url_for("search_index.show"))


@bp.get("/library/index/status")
@login_required
def status():
    """For the progress bar (app.js asks every 2 seconds, and reloads the page when finished)."""
    s = db.session()
    main = indexing.main_set(s, current_app, g.user)
    s.commit()
    return jsonify(indexing.progress(s, main))
