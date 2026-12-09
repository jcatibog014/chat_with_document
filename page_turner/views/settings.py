"""Settings: several small pages with their own menu (a "master-detail" layout).

    Account          your name, password, recovery code, log out, and deleting the account (last, in red)
    Preferences      time zone and theme
    Plan and Usage   your questions today
    Lab              Indexes, Compare, Test Sets, Runs (views/lab.py and views/evals.py: their own
                     addresses under /lab, drawn in the same frame, _settings_frame.html)

The menus elsewhere only navigate: the theme and Log out live here (the owner's
rule). Every page has its own Save button. Other modules add to a page through
`sections` (page, template, function(s, user) -> dict of values) and handle their
own form actions through `handlers` ({"action": (page, function(s, user) -> response)}).
"""
from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

from .. import auth, budget, db, llm, pricing
from ..dates import is_zone, utcnow, zone_names
from ..models import User

bp = Blueprint("settings", __name__)
PAGES = (("account", "Account", "user"), ("preferences", "Preferences", "settings"),
         ("usage", "Plan and Usage", "gauge"))
PAGE_NAMES = {name for name, _, _ in PAGES}
# The Lab's pages in the Settings menu: (menu key, label, icon, endpoint). The key is "lab-" and the
# `tab` the Lab's views give their templates.
LAB_PAGES = (("lab-indexes", "Indexes", "card", "lab.indexes"), ("lab-compare", "Compare", "compare", "lab.compare"),
             ("lab-sets", "Test Sets", "check", "evals.sets"), ("lab-runs", "Runs", "clock", "evals.runs"))
sections = []   # (page, template name, function(s, user) -> dict of template values)
handlers = {}   # {"action": (page, function(s, user) -> response)}


@bp.app_context_processor
def menu():
    return {"settings_pages": PAGES, "lab_pages": LAB_PAGES}


def to(page, anchor=None):
    return redirect(url_for("settings.page", name=page, _anchor=anchor))


def show(name, errors=None, form=None, status=200):
    s = db.session()
    app = current_app._get_current_object()
    values = {"zones": sorted(zone_names()), "page_templates": []}
    for page, template, values_of in sections:
        if page == name:
            values["page_templates"].append(template)
            values.update(values_of(s, g.user))
    if name == "usage":
        values.update(practice=llm.is_practice(app), questions_left=budget.left_today(s, app, g.user, utcnow()),
                      per_day=budget.allowed_per_day(app, g.user), model_label=pricing.model(llm.current_model(s)).label)
    return render_template("settings.html", page=name, errors=errors or {}, form=form or {},
                           **values), status


@bp.route("/settings", methods=["GET", "POST"])
@auth.login_required
def index():
    if request.method == "POST":  # older forms post here: they still work
        return act()
    return to("account")


@bp.route("/settings/<name>", methods=["GET", "POST"])
@auth.login_required
def page(name):
    if name == "danger":  # the Danger Zone page is part of Account now
        return to("account", "delete-account")
    if name not in PAGE_NAMES:
        abort(404)
    if request.method == "POST":
        return act()
    return show(name)


def act():
    s = db.session()
    action = request.form.get("action")
    user = g.user
    errors = {}

    if action == "account":
        auth.not_for_demo("The demo can't change its account.")
        name = " ".join(request.form.get("name", "").split())
        problem = auth.name_problem(name)
        if problem:
            return show("account", {"name": problem}, request.form, 400)
        user.name = name or None
        s.commit()
        flash("Your account is saved.")
        return to("account")

    if action == "preferences":
        zone = request.form.get("time_zone", "")
        if not is_zone(zone):
            return show("preferences", {"time_zone": "Choose a time zone from the list."}, request.form, 400)
        user.time_zone = zone
        s.commit()
        flash("Your preferences are saved.")
        return to("preferences")

    if action == "password":
        auth.not_for_demo("The demo can't change its password.")
        if not check_password_hash(user.password_hash, request.form.get("current_password", "")):
            errors["current_password"] = "That isn't your current password."
        problem = auth.password_problem(request.form.get("new_password", ""), request.form.get("confirm_password", ""))
        if problem:
            errors["new_password"] = problem
        if errors:
            return show("account", errors, {}, 400)
        auth.set_password(user, request.form["new_password"])
        s.commit()
        auth.log_in(user)  # this device stays logged in; every other one is logged out
        flash("Your password is changed. Other devices are logged out.")
        return to("account")

    if action == "recovery":
        auth.not_for_demo("The demo has no recovery code.")
        code = auth.set_recovery_code(user)
        s.commit()
        return auth.show_recovery_code(code, "settings")

    if action == "delete":
        auth.not_for_demo("The demo is deleted by itself after 24 hours.")
        if request.form.get("confirm_username", "").strip().lower() != user.username:
            return show("account", {"confirm_username": "Type your username to delete your account."}, {}, 400)
        # ON DELETE CASCADE removes every document, chat and test set with it.
        s.delete(s.get(User, user.id))
        s.commit()
        session.clear()
        flash("Your account and everything in it are deleted.")
        return redirect(url_for("auth.login"))

    if action in handlers:
        return handlers[action][1](s, user)
    return to("account")
