"""The Evaluation Suite's pages: Test Sets and Runs, under Lab in the Settings menu.

    /lab/sets                        the test sets; make one
    /lab/sets/<id>                   its questions: add, write with Claude, review drafts; run it
    /lab/sets/<id>/confirm           what an answer run will cost, before it starts
    /lab/runs                        every run, newest first; pick two to compare
    /lab/runs/<id>                   one run's scores and its questions (the page follows a running run)
    /lab/runs/<id>/cases/<n>         one question in one run: the passages, the answer, the judge
    /lab/runs/compare?a=&b=          two runs side by side: a chart, a table, and what changed
"""
import json

from flask import Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request, url_for

from .. import budget, collections, db, documents, evals, indexing, llm, pricing, retrieval
from ..auth import login_required
from ..dates import utcnow
from .search import number

bp = Blueprint("evals", __name__)


def settings_from(form, sets, main):
    """A run's settings from a form or an address, made safe."""
    chunk_set = sets.get(number(form.get("index"), 0)) or main
    mode = form.get("mode", "hybrid")
    mode = mode if mode in retrieval.MODES else "hybrid"
    k = number(form.get("k"), retrieval.DEFAULT_K)
    k = k if k in retrieval.TOP_KS else retrieval.DEFAULT_K
    kind = form.get("kind", "retrieval")
    kind = kind if kind in evals.KINDS else "retrieval"
    return kind, chunk_set, mode, k, form.get("rerank") == "1"


def index_choices(s, app, user):
    main = indexing.main_set(s, app, user)
    sets = {chunk_set.id: chunk_set for chunk_set in indexing.listing(s, user)}
    return main, sets


# ---------- Test sets ----------

@bp.get("/lab/sets")
@login_required
def sets():
    s = db.session()
    found = evals.sets_of(s, g.user)
    latest = {}
    for test_set in found:
        runs = evals.runs_of(s, g.user, test_set)
        latest[test_set.id] = next((run for run in runs if run.status == "done"), None)
    return render_template("eval_sets.html", sets=found, latest=latest, shelf=collections.listing(s, g.user),
                           most=evals.sets_most(g.user), metrics_of=evals.metrics_of, show=evals.show,
                           label=evals.label, kept=evals.kept, tab="sets")


@bp.post("/lab/sets")
@login_required
def create():
    s = db.session()
    try:
        found = evals.new_set(s, g.user, request.form.get("name", ""), number(request.form.get("collection"), 0))
    except evals.EvalProblem as problem:
        flash(str(problem), "error")
        return redirect(url_for("evals.sets"))
    s.commit()
    flash(f"Made the test set {found.name}. Add its questions.")
    return redirect(url_for("evals.show_set", set_id=found.id))


@bp.get("/lab/sets/<int:set_id>")
@login_required
def show_set(set_id):
    s = db.session()
    app = current_app._get_current_object()
    test_set = evals.load_set(s, g.user, set_id)
    main, chunk_sets = index_choices(s, app, g.user)
    s.commit()
    docs = evals.documents_for(s, g.user, test_set)
    drafts = [case for case in test_set.cases if case.status == "draft"]
    return render_template(
        "eval_set.html", test_set=test_set, kept=evals.kept(test_set), drafts=drafts, docs=docs,
        titles={d.id: d.title for d in documents.listing(s, g.user)}, chunk_sets=list(chunk_sets.values()),
        main=main, modes=retrieval.MODES, top_ks=retrieval.TOP_KS, kinds=evals.KINDS,
        runs=evals.runs_of(s, g.user, test_set)[:8], practice=llm.is_practice(app), label=evals.label,
        metrics_of=evals.metrics_of, show=evals.show, describe=indexing.describe, quotes_of=evals.quotes_of,
        cases_most=evals.CASES_MOST, count=evals.GENERATE_COUNT, dollars=pricing.dollars, tab="sets")


@bp.post("/lab/sets/<int:set_id>/delete")
@login_required
def delete_set(set_id):
    s = db.session()
    test_set = evals.load_set(s, g.user, set_id)
    name = test_set.name
    s.delete(test_set)
    s.commit()
    flash(f"Deleted the test set {name} and its runs.")
    return redirect(url_for("evals.sets"))


@bp.post("/lab/sets/<int:set_id>/cases")
@login_required
def add_case(set_id):
    s = db.session()
    test_set = evals.load_set(s, g.user, set_id)
    form = request.form
    try:
        evals.add_case(s, g.user, test_set, form.get("question", ""), form.get("quotes", ""), form.get("expected", ""),
                       form.get("unanswerable") == "1", number(form.get("document"), 0) or None)
    except evals.EvalProblem as problem:
        s.rollback()
        flash(str(problem), "error")
        return redirect(url_for("evals.show_set", set_id=set_id, _anchor="add"))
    s.commit()
    flash("Added the question.")
    return redirect(url_for("evals.show_set", set_id=set_id))


def load_case(s, test_set, case_id):
    case = next((case for case in test_set.cases if case.id == case_id), None)
    if case is None:
        abort(404)
    return case


@bp.post("/lab/sets/<int:set_id>/cases/<int:case_id>/keep")
@login_required
def keep_case(set_id, case_id):
    s = db.session()
    test_set = evals.load_set(s, g.user, set_id)
    load_case(s, test_set, case_id).status = "kept"
    s.commit()
    flash("Kept the question.")
    return redirect(url_for("evals.show_set", set_id=set_id))


@bp.post("/lab/sets/<int:set_id>/cases/<int:case_id>/delete")
@login_required
def delete_case(set_id, case_id):
    s = db.session()
    test_set = evals.load_set(s, g.user, set_id)
    s.delete(load_case(s, test_set, case_id))
    s.commit()
    flash("Deleted the question.")
    return redirect(url_for("evals.show_set", set_id=set_id))


@bp.post("/lab/sets/<int:set_id>/generate")
@login_required
def generate(set_id):
    s = db.session()
    app = current_app._get_current_object()
    test_set = evals.load_set(s, g.user, set_id)
    moment = utcnow()
    allowed, why = evals.generate_allowed(s, app, g.user, moment)
    if not allowed:
        s.commit()
        flash(why, "error")
        return redirect(url_for("evals.show_set", set_id=set_id))
    try:
        added = evals.generate(s, app, g.user, test_set, moment=moment)
    except (evals.EvalProblem, budget.OverBudget) as problem:
        s.commit()
        flash(str(problem), "error")
        return redirect(url_for("evals.show_set", set_id=set_id))
    s.commit()
    if added:
        flash(f"Wrote {added} question{'s' if added != 1 else ''}. Check each one, then keep it or delete it.")
    else:
        flash("No question could be written this time. Please try again.", "error")
    return redirect(url_for("evals.show_set", set_id=set_id, _anchor="drafts"))


@bp.get("/lab/sets/<int:set_id>/confirm")
@login_required
def confirm(set_id):
    s = db.session()
    app = current_app._get_current_object()
    test_set = evals.load_set(s, g.user, set_id)
    main, chunk_sets = index_choices(s, app, g.user)
    s.commit()
    kind, chunk_set, mode, k, rerank = settings_from(request.args, chunk_sets, main)
    cost = evals.estimate(s, app, test_set, kind, chunk_set, k, rerank)
    return render_template("eval_confirm.html", test_set=test_set, kind=kind, chunk_set=chunk_set, mode=mode, k=k,
                           rerank=rerank, cost=cost, cases=len(evals.kept(test_set)), modes=retrieval.MODES,
                           kinds=evals.KINDS, dollars=pricing.dollars, cents=pricing.cents,
                           per_day=evals.ANSWER_RUNS_PER_DAY, tab="sets")


@bp.post("/lab/sets/<int:set_id>/runs")
@login_required
def start(set_id):
    s = db.session()
    app = current_app._get_current_object()
    test_set = evals.load_set(s, g.user, set_id)
    main, chunk_sets = index_choices(s, app, g.user)
    kind, chunk_set, mode, k, rerank = settings_from(request.form, chunk_sets, main)
    moment = utcnow()
    evals.expire_stale(s, g.user, moment)
    if evals.estimate(s, app, test_set, kind, chunk_set, k, rerank) and request.form.get("confirmed") != "1":
        s.commit()
        return redirect(url_for("evals.confirm", set_id=set_id, kind=kind, index=chunk_set.id, mode=mode, k=k,
                                rerank="1" if rerank else ""))
    try:
        cost = evals.check_start(s, app, g.user, test_set, kind, chunk_set, k, rerank, moment)
    except evals.EvalProblem as problem:
        s.commit()
        flash(str(problem), "error")
        return redirect(url_for("evals.show_set", set_id=set_id))
    found = evals.new_run(s, app, g.user, test_set, kind, chunk_set, mode, k, rerank, cost, moment=moment)
    s.commit()
    evals.launch(app, found.id)
    return redirect(url_for("evals.show_run", run_id=found.id))


# ---------- Runs ----------

@bp.get("/lab/runs")
@login_required
def runs():
    s = db.session()
    evals.expire_stale(s, g.user, utcnow())
    s.commit()
    found = evals.runs_of(s, g.user)
    done = [run for run in found if run.status == "done"]
    return render_template("eval_runs.html", runs=found, done=done, label=evals.label, metrics_of=evals.metrics_of,
                           show=evals.show, kinds=evals.KINDS, dollars=pricing.dollars,
                           first=done[1].id if len(done) > 1 else None, second=done[0].id if done else None,
                           tab="runs")


@bp.get("/lab/runs/<int:run_id>")
@login_required
def show_run(run_id):
    s = db.session()
    evals.expire_stale(s, g.user, utcnow())
    s.commit()
    found = evals.load_run(s, g.user, run_id)
    outcomes = {result.id: evals.case_outcome(found, result)[0] for result in found.results}
    return render_template("eval_run.html", run=found, metrics=evals.metrics_of(found),
                           rows=evals.metric_rows(found.kind), show=evals.show, label=evals.label,
                           progress=evals.progress(found), outcomes=outcomes, kinds=evals.KINDS,
                           dollars=pricing.dollars, tab="runs")


@bp.get("/lab/runs/<int:run_id>/status")
@login_required
def status(run_id):
    s = db.session()
    found = evals.load_run(s, g.user, run_id)
    return jsonify(evals.progress(found))


@bp.get("/lab/runs/<int:run_id>/cases/<int:n>")
@login_required
def show_case(run_id, n):
    s = db.session()
    found = evals.load_run(s, g.user, run_id)
    result = next((result for result in found.results if result.n == n), None)
    if result is None:
        abort(404)
    case = s.get(evals.TestCase, result.case_id) if result.case_id else None
    hits, claims = evals.result_parts(result)
    golds = evals.golds_of(case) if case else []
    for hit in hits:
        hit["html"] = evals.passage_html(hit, golds)
    before = next((r.n for r in reversed(found.results) if r.n < n), None)
    after = next((r.n for r in found.results if r.n > n), None)
    return render_template("eval_case.html", run=found, result=result, case=case, hits=hits, claims=claims,
                           citations=json.loads(result.citations or "[]"), quotes=evals.quotes_of(case) if case else [],
                           outcome=evals.case_outcome(found, result)[0], label=evals.label, before=before, after=after,
                           show=evals.show, dollars=pricing.dollars, tab="runs")


@bp.get("/lab/runs/compare")
@login_required
def compare():
    s = db.session()
    done = [run for run in evals.runs_of(s, g.user) if run.status == "done"]
    by_id = {run.id: run for run in done}
    a = by_id.get(number(request.args.get("a"), 0))
    b = by_id.get(number(request.args.get("b"), 0))
    if a is None and b is None and len(done) > 1:
        a, b = done[1], done[0]   # the two newest: the older is A
    if a is None or b is None or a.id == b.id:
        return render_template("eval_compare.html", a=None, b=None, done=done, label=evals.label, tab="runs",
                               problem="Choose two different finished runs." if request.args else None)
    rows = evals.compare_rows(a, b)
    return render_template("eval_compare.html", a=a, b=b, done=done, rows=rows, bars=evals.chart_bars(rows),
                           cases=evals.case_differences(a, b), label=evals.label, show=evals.show, change=evals.change_words,
                           kinds=evals.KINDS, dollars=pricing.dollars, tab="runs", problem=None)


@bp.post("/lab/runs/<int:run_id>/delete")
@login_required
def delete_run(run_id):
    s = db.session()
    found = evals.load_run(s, g.user, run_id)
    s.delete(found)
    s.commit()
    flash("Deleted the run.")
    return redirect(url_for("evals.runs"))
