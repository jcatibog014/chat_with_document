"""The spending guard: practice mode is free, accounts get a few questions a day, and the site has a daily cap."""
from datetime import datetime

import pytest

from page_turner import budget, db, llm
from page_turner.models import UsageEntry, User

from .conftest import make_user, text

NOON = datetime(2026, 12, 3, 4, 0)  # noon in Manila


class RealClaude(llm.FakeClaude):
    """Behaves like the real Claude for the limits (not practice), without any internet."""
    practice = False


def real(app, **config):
    app.config.update(config)
    app.extensions["claude"] = RealClaude(practice=False)


def test_practice_mode_has_no_limits(app):
    user_id = make_user(app)
    with app.app_context():
        s = db.session()
        user = s.get(User, user_id)
        assert budget.left_today(s, app, user, NOON) is None
        for _ in range(50):
            budget.check_question(s, app, user, NOON)


def test_each_account_has_a_few_questions_a_day(app):
    real(app, USER_QUESTIONS_PER_DAY=2)
    user_id = make_user(app)
    with app.app_context():
        s = db.session()
        user = s.get(User, user_id)
        budget.check_question(s, app, user, NOON)
        budget.check_question(s, app, user, NOON)
        assert budget.left_today(s, app, user, NOON) == 0
        with pytest.raises(budget.OverBudget, match="2 questions a day"):
            budget.check_question(s, app, user, NOON)
        tomorrow = NOON.replace(day=4)
        assert budget.left_today(s, app, user, tomorrow) == 2


def test_the_site_cap_holds_everyone_even_the_admin(app):
    real(app, DAILY_CAP_CENTS=1)  # $0.01 = 10,000 micro-dollars
    admin_id = make_user(app, "boss", is_admin=True)
    with app.app_context():
        s = db.session()
        admin = s.get(User, admin_id)
        budget.check_question(s, app, admin, NOON, estimate_micros=9_000)
        budget.record(s, admin, "voyage", "embed", 9_000, NOON)  # Voyage counts too
        s.flush()
        with pytest.raises(budget.OverBudget, match="spending limit"):
            budget.check_question(s, app, admin, NOON, estimate_micros=2_000)


def test_free_work_writes_nothing_to_the_ledger(app):
    user_id = make_user(app)
    with app.app_context():
        s = db.session()
        budget.record(s, s.get(User, user_id), "claude", "answer", 0, NOON)
        s.commit()
        assert s.query(UsageEntry).count() == 0


def test_the_usage_page_says_how_many_are_left(app, user):
    client, _ = user
    assert "practice mode" in text(client.get("/settings/usage"))
    real(app, USER_QUESTIONS_PER_DAY=3)
    page = text(client.get("/settings/usage"))
    assert "3</strong> of 3 left today" in page
