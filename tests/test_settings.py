"""Settings: your name and time zone, a new recovery code, and deleting your account."""
from page_turner import db
from page_turner.models import User

from .conftest import is_logged_in, post, text


def test_saving_the_account(app, user):
    client, user_id = user
    response = post(client, "/settings/account", {"action": "account", "name": "  Maria   S. "})
    assert response.location.endswith("/settings/account")
    response = post(client, "/settings/preferences", {"action": "preferences", "time_zone": "Asia/Tokyo"})
    assert response.location.endswith("/settings/preferences")
    with app.app_context():
        me = db.session().get(User, user_id)
        assert (me.name, me.time_zone) == ("Maria S.", "Asia/Tokyo")
    bad = post(client, "/settings/preferences", {"action": "preferences", "time_zone": "Mars/Base"})
    assert bad.status_code == 400 and "Choose a time zone from the list." in text(bad)


def test_a_new_recovery_code(user):
    client, _ = user
    response = post(client, "/settings", {"action": "recovery"})
    assert response.location.endswith("/recovery-code")
    assert "Your old recovery code no longer works." in text(client.get("/recovery-code"))


def test_deleting_the_account_needs_the_username(app, user):
    client, user_id = user
    wrong = post(client, "/settings", {"action": "delete", "confirm_username": "someone"})
    # The mistake shows on Account, where the card is, with the box ready to type in again.
    assert wrong.status_code == 400 and 'href="/settings/account" aria-current="page"' in text(wrong)
    assert "Type your username to delete your account." in text(wrong) and "autofocus" in text(wrong)
    post(client, "/settings", {"action": "delete", "confirm_username": "Maria"})
    with app.app_context():
        assert db.session().get(User, user_id) is None
    assert not is_logged_in(client)


def test_settings_has_a_page_for_each_part(user):
    client, _ = user
    for name, heading in [("account", "Account"), ("preferences", "Preferences"), ("usage", "Plan and Usage")]:
        page = text(client.get(f"/settings/{name}"))
        assert f'href="/settings/{name}" aria-current="page"' in page and heading in page, name
    assert client.get("/settings/nothing").status_code == 404
    # Deleting the account is the last card on Account; the Danger Zone page is gone from the menu.
    account = text(client.get("/settings/account"))
    assert "Delete Your Account" in account and account.index('id="log-out"') < account.index('id="delete-account"')
    assert "Danger Zone" not in account and "Delete Your Account" not in text(client.get("/settings/preferences"))
    assert client.get("/settings/danger").location.endswith("/settings/account#delete-account")


def test_the_lab_is_part_of_settings(user):
    """The Lab's four pages are in the Settings menu, under "Lab"; the sidebar has no Lab link, and
    Settings stays marked there while a Lab page is open."""
    client, _ = user
    for url, label in [("/lab/indexes", "Indexes"), ("/lab/compare", "Compare"), ("/lab/sets", "Test Sets"),
                       ("/lab/runs", "Runs")]:
        page = text(client.get(url))
        assert f'href="{url}" aria-current="page"' in page, url
        assert 'id="settings-lab-group">Lab</p>' in page and f'<h2 class="settings-title">{label}</h2>' in page
        assert 'href="/settings" aria-current="page"' in page  # the sidebar's Settings link
        assert 'href="/lab"' not in page and 'href="/lab/compare"><svg' not in page.split('class="settings-menu"')[0]
    account = text(client.get("/settings/account"))
    assert 'href="/lab/indexes"' in account and 'href="/settings/account" aria-current="page"' in account
    assert client.get("/lab").headers["Location"].endswith("/lab/indexes")
    # A page deeper in the Lab marks its part of the menu: Compare Runs is under Runs.
    assert 'href="/lab/runs" aria-current="page"' in text(client.get("/lab/runs/compare"))


def test_the_demo_cannot_change_its_account(demo):
    client, _ = demo
    assert post(client, "/settings", {"action": "account", "name": "X", "time_zone": "Asia/Manila"}).status_code == 403
    assert post(client, "/settings", {"action": "delete", "confirm_username": "x"}).status_code == 403
    assert client.get("/settings").location.endswith("/settings/account")
    assert "Leave the demo" in text(client.get("/settings/account"))
    account = text(client.get("/settings/account"))
    assert "Delete Your Account" not in account and "stays for 24 hours" in account
