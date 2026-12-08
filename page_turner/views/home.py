"""Home: where you land after logging in. The three steps (add documents, ask,
check the sources); later stages add panels under them (recent chats, your library)."""
from flask import Blueprint, g, render_template

from .. import db
from ..auth import login_required

bp = Blueprint("home", __name__)
# Later stages add panels: (template name, function(s, user) -> dict of template values)
panels = []


@bp.get("/home")
@login_required
def index():
    s = db.session()
    values = {}
    for _, values_of in panels:
        values.update(values_of(s, g.user))
    return render_template("home.html", home_panels=[name for name, _ in panels], **values)
