"""Try Demo: a sample account for one visitor, deleted after 24 hours.

The visitor is "Lia Reyes", who has just joined Sinag Solar, a MADE-UP solar
installer, and has the company's documents in her library. Nobody can log in
to a demo with a password: Try Demo logs the browser straight in
(views/demo.py), and the user starts with a random session_version, so an old
cookie never fits a new demo.

Deleting the user deletes everything in it (ON DELETE CASCADE), except the
spending ledger's rows, which keep counting towards the site's daily cap
(budget.py).
"""
import secrets
from datetime import timedelta

from sqlalchemy import delete, func, select
from werkzeug.security import generate_password_hash

from .models import User

DEMO_LIFETIME = timedelta(hours=24)
MAX_DEMOS = 20
DEMO_NAME = "Lia Reyes"
# Each stage adds its sample data: function(s, me, moment)
fillers = []


def count(s):
    return s.scalar(select(func.count()).select_from(User).where(User.is_demo.is_(True)))


def purge(s, moment):
    """Delete every demo past its time. Called on each Try Demo click and by purge-demos."""
    old = s.scalars(select(User.id).where(User.is_demo.is_(True), User.demo_expires_at <= moment)).all()
    if old:
        s.execute(delete(User).where(User.id.in_(old)))
    return len(old)


def build(s, moment):
    """A new demo user with the sample library. The caller commits."""
    me = User(username=f"demo-{secrets.token_hex(6)}", name=DEMO_NAME, is_demo=True,
              demo_expires_at=moment + DEMO_LIFETIME,
              # A password no one knows: a demo is only opened with the button.
              password_hash=generate_password_hash(secrets.token_urlsafe(24)),
              session_version=secrets.randbelow(1_000_000) + 2, created_at=moment)
    s.add(me)
    s.flush()
    for fill in fillers:
        fill(s, me, moment)
    return me


def init_app(app):
    import click
    from flask.cli import with_appcontext

    from . import db
    from .dates import utcnow

    @click.command("purge-demos")
    @with_appcontext
    def purge_demos_command():
        """Delete demos older than 24 hours."""
        s = db.session()
        gone = purge(s, utcnow())
        s.commit()
        click.echo(f"Deleted {gone} old demo{'s' if gone != 1 else ''}.")

    app.cli.add_command(purge_demos_command)
