"""The Admin overview: what the site spends, how answers go, and what failed.

Only the admin sees it. It shows counts and money, never anyone's questions or documents:
a failure shows its error and time only.
"""
from flask import Blueprint, current_app, render_template

from .. import budget, db, evals, pricing
from ..auth import admin_required
from ..dates import utcnow

bp = Blueprint("admin", __name__)

WHAT = {"chat": "Chat answers", "rewrite": "Follow-up rewrites", "search": "Searches", "embed": "Indexing",
        "eval": "Test answers", "judge": "Test judge", "generate": "Writing test questions", "try": "Trying a key"}


@bp.get("/admin")
@admin_required
def index():
    s = db.session()
    moment = utcnow()
    numbers = evals.admin_numbers(s, moment)
    answered = {"done": 0, "failed": 0, "abstained": 0, "practice": 0, "other": 0}
    took, timed = 0.0, 0
    for status, abstained, practice, count, average in numbers["answered"]:
        if status == "done":
            answered["done"] += count
            answered["abstained"] += count if abstained else 0
            took += (average or 0) * count
            timed += count
        elif status == "failed":
            answered["failed"] += count
        else:
            answered["other"] += count
        answered["practice"] += count if practice else 0
    spent = budget.spent_today(s, moment)
    cap = budget.cap_micros(current_app)
    return render_template("admin.html", numbers=numbers, answered=answered,
                           average_seconds=(took / timed / 1000) if timed else None, spent=spent, cap=cap,
                           share=spent / cap if cap else 0, what=WHAT, dollars=pricing.dollars,
                           day_change=budget.DAY_CHANGE, label=evals.label, kinds=evals.KINDS)
