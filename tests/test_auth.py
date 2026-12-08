"""Signing up, logging in, the recovery code, the lockout and the admin command."""
import re

from page_turner import auth, db
from page_turner.dates import utcnow
from page_turner.models import User

from .conftest import PASSWORD, browser, is_logged_in, make_user, post, text


def sign_up(client, username="bea", password="long enough pw", **extra):
    return post(client, "/signup", {"username": username, "password": password, "confirm_password": password, **extra})


def test_signing_up_logs_in_and_shows_the_recovery_code_once(app, client):
    response = sign_up(client, "Bea_S", name="Bea Santos")
    assert response.status_code == 302 and response.location.endswith("/recovery-code")
    page = text(client.get("/recovery-code"))
    code = re.search(r'value="([A-Z0-9]{4}(?:-[A-Z0-9]{4}){3})"', page).group(1)
    assert "Your Recovery Code" in page
    # Shown once: the second visit goes home.
    assert client.get("/recovery-code").status_code == 302
    with app.app_context():
        user = auth.find_user(db.session(), "bea_s")
        assert user.name == "Bea Santos" and user.recovery_hash and code not in user.recovery_hash
    assert is_logged_in(client)


def test_sign_up_problems_are_explained(client):
    assert "Use 3 to 40 characters." in text(sign_up(client, "ab"))
    assert "Use only letters, numbers, - and _." in text(sign_up(client, "bea santos"))
    assert "That username is not available." in text(sign_up(client, "admin"))
    assert "That username is not available." in text(sign_up(client, "demo-1"))
    assert "Use at least 8 characters." in text(sign_up(client, "bea", "short"))
    response = post(client, "/signup", {"username": "bea", "password": "long enough pw", "confirm_password": "other one"})
    assert "The two passwords are not the same." in text(response)


def test_a_taken_username_is_refused(app, client):
    make_user(app, "bea")
    assert "That username is already taken." in text(sign_up(client, "BEA"))


def test_robots_that_fill_the_hidden_field_make_no_account(app, client):
    response = sign_up(client, "robot", website="http://spam.example")
    assert response.status_code == 302
    with app.app_context():
        assert auth.find_user(db.session(), "robot") is None


def test_one_network_can_make_only_a_few_accounts_an_hour(client):
    for n in range(auth.SIGNUPS_PER_IP):
        assert sign_up(browser(client.application), f"user{n}").status_code == 302
    assert "Many accounts were made" in text(sign_up(client, "one-more"))


def test_logging_in_and_out(app, client):
    make_user(app, "maria")
    response = post(client, "/login", {"username": " Maria ", "password": PASSWORD})
    assert response.status_code == 302 and response.location.endswith("/home")
    assert is_logged_in(client)
    post(client, "/logout")
    assert not is_logged_in(client)


def test_a_wrong_password_says_the_same_as_a_missing_user(app, client):
    make_user(app, "maria")
    wrong = text(post(client, "/login", {"username": "maria", "password": "nope"}))
    missing = text(post(client, "/login", {"username": "nobody", "password": "nope"}))
    assert auth.WRONG_LOGIN in wrong and auth.WRONG_LOGIN in missing


def test_five_wrong_passwords_lock_the_account(app, client):
    make_user(app, "maria")
    for _ in range(auth.MAX_FAILED_LOGINS):
        post(client, "/login", {"username": "maria", "password": "nope"})
    response = post(client, "/login", {"username": "maria", "password": PASSWORD})
    assert auth.LOCKED in text(response) and not is_logged_in(client)


def test_after_logging_in_you_go_back_only_to_this_site(app, client):
    make_user(app, "maria")
    response = post(client, "/login", {"username": "maria", "password": PASSWORD, "next": "//evil.example/x"})
    assert response.location.endswith("/home")
    post(client, "/logout")
    response = post(client, "/login", {"username": "maria", "password": PASSWORD, "next": "/settings"})
    assert response.location.endswith("/settings")


def test_the_recovery_code_sets_a_new_password_and_is_replaced(app, client):
    sign_up(client, "bea")
    code = re.search(r'value="([A-Z0-9-]{19})"', text(client.get("/recovery-code"))).group(1)
    post(client, "/logout")
    response = post(client, "/forgot", {"username": "bea", "code": code.lower().replace("-", " "),
                                        "new_password": "brand new pw", "confirm_password": "brand new pw"})
    assert response.status_code == 302 and response.location.endswith("/recovery-code")
    new_code = re.search(r'value="([A-Z0-9-]{19})"', text(client.get("/recovery-code"))).group(1)
    assert new_code != code
    post(client, "/logout")
    # The old code no longer works; the new password does.
    again = post(client, "/forgot", {"username": "bea", "code": code, "new_password": "another pw 1",
                                     "confirm_password": "another pw 1"})
    assert auth.WRONG_RECOVERY in text(again)
    assert post(client, "/login", {"username": "bea", "password": "brand new pw"}).status_code == 302


def test_a_password_change_logs_out_other_devices(app, user):
    client, user_id = user
    other = browser(app, user_id)
    response = post(client, "/settings", {"action": "password", "current_password": PASSWORD,
                                          "new_password": "a new password", "confirm_password": "a new password"})
    assert response.status_code == 302
    assert is_logged_in(client) and not is_logged_in(other)


def test_pages_need_a_login(client):
    response = client.get("/home")
    assert response.status_code == 302 and "/login?next=/home" in response.location


def test_a_post_without_the_form_secret_is_refused(user):
    client, _ = user
    response = client.post("/settings", data={"action": "account", "name": "X", "time_zone": "Asia/Manila"})
    assert response.status_code == 400 and "This form has expired" in text(response)


def test_the_login_cookie_has_its_own_name(app, client):
    """Browsers share cookies between every port of 127.0.0.1, so Flask's default name
    'session' would let the owner's other apps log Page Turner out (flask-cookie-names)."""
    make_user(app, "maria")
    response = post(client, "/login", {"username": "maria", "password": PASSWORD})
    assert "page_turner_session=" in response.headers["Set-Cookie"]


def test_create_owner_makes_the_admin(app):
    runner = app.test_cli_runner()
    result = runner.invoke(args=["create-owner", "boss"], input="secret pw 123\nsecret pw 123\n")
    assert result.exit_code == 0, result.output
    assert "Recovery code" in result.output
    with app.app_context():
        assert auth.find_user(db.session(), "boss").is_admin
    # Running it for an existing account makes that account the admin.
    make_user(app, "maria")
    assert "now the admin" in runner.invoke(args=["create-owner", "maria"]).output


def test_try_demo_makes_a_private_sample_account(app, demo):
    client, user_id = demo
    page = text(client.get("/home"))
    assert "Hello, Lia" in page and "Demo" in page
    with app.app_context():
        me = db.session().get(User, user_id)
        assert me.is_demo and me.demo_expires_at > utcnow()
    # Nobody can log in to it with a password.
    assert post(browser(app), "/login", {"username": me.username, "password": PASSWORD}).status_code == 401


def test_an_old_demo_logs_out_and_is_purged(app, demo):
    from datetime import timedelta

    from page_turner import seed
    client, user_id = demo
    with app.app_context():
        s = db.session()
        s.get(User, user_id).demo_expires_at = utcnow() - timedelta(minutes=1)
        s.commit()
    assert not is_logged_in(client)
    with app.app_context():
        s = db.session()
        assert seed.purge(s, utcnow()) == 1
        s.commit()
        assert s.get(User, user_id) is None
