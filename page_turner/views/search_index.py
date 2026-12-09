"""The main index's actions: build it again with other settings, index the passages still waiting,
and how far indexing is (for the progress bar). Its page is Settings > Lab > Indexes (views/lab.py);
the old address, /library/index, goes there."""
from flask import Blueprint, current_app, flash, g, jsonify, redirect, request, url_for

from .. import db, indexing
from ..auth import login_required
from ..dates import utcnow

bp = Blueprint("search_index", __name__)


def page():
    return url_for("lab.indexes", _anchor="main-index")


@bp.get("/library/index")
@login_required
def show():
    """The page that was Library > Search Index: it is part of Settings > Indexes now."""
    return redirect(page())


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
        return redirect(page())
    indexing.rebuild(s, app, g.user, main, request.form.get("strategy"), request.form.get("size"),
                     request.form.get("overlap"), model)
    s.commit()
    indexing.start(app, s, main, moment)
    s.refresh(main)
    if main.status == "paused":
        flash(main.error, "error")
    else:
        flash("The documents are cut again." + (" Embedding has started." if main.status == "indexing" else ""))
    return redirect(page())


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
                    else page())


@bp.get("/library/index/status")
@login_required
def status():
    """For the progress bar (app.js asks every 2 seconds, and reloads the page when finished)."""
    s = db.session()
    main = indexing.main_set(s, current_app, g.user)
    s.commit()
    return jsonify(indexing.progress(s, main))
