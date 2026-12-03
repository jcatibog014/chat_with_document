"""The Library: your documents. Add (upload files or paste text), read, rename, download, delete."""
import io

from flask import Blueprint, flash, g, redirect, render_template, request, send_file, url_for

from .. import db, documents, parsing
from ..auth import login_required
from . import home

bp = Blueprint("documents", __name__)
MAX_FILES = 10  # in one upload


@bp.get("/library")
@login_required
def index():
    s = db.session()
    docs = documents.listing(s, g.user)
    count, words, size = documents.used(s, g.user)
    return render_template("library.html", docs=docs, used_words=words, used_bytes=size,
                           room=documents.room_of(g.user))


@bp.route("/documents/new", methods=["GET", "POST"])
@login_required
def new():
    errors, form = {}, {}
    if request.method == "POST":
        s = db.session()
        if request.form.get("action") == "paste":
            form = {"title": request.form.get("title", ""), "text": request.form.get("text", "")}
            try:
                parsed = parsing.parse_text(form["text"])
            except parsing.ParseProblem as problem:
                errors["text"] = str(problem)
            else:
                errors["text"] = documents.room_problem(s, g.user, parsed)
                if not errors["text"]:
                    document = documents.save(s, g.user, parsed, title=form["title"])
                    s.commit()
                    flash(f"Added {document.title}.")
                    return redirect(url_for("documents.show", document_id=document.id))
        else:
            files = [file for file in request.files.getlist("files") if file and file.filename]
            if not files:
                errors["files"] = "Choose at least one file."
            elif len(files) > MAX_FILES:
                errors["files"] = f"Add at most {MAX_FILES} files at a time."
            else:
                added, problems = [], []
                for file in files:
                    data = file.read()
                    try:
                        parsed = parsing.parse_upload(file.filename, data)
                    except parsing.ParseProblem as problem:
                        problems.append(f"{file.filename}: {problem}")
                        continue
                    problem = documents.room_problem(s, g.user, parsed, len(data))
                    if problem:
                        problems.append(f"{file.filename}: {problem}")
                        continue
                    added.append(documents.save(s, g.user, parsed, source_name=file.filename, data=data))
                    s.flush()
                s.commit()
                for problem in problems:
                    flash(problem, "error")
                if len(added) == 1 and not problems:
                    flash(f"Added {added[0].title}.")
                    return redirect(url_for("documents.show", document_id=added[0].id))
                if added:
                    flash(f"Added {len(added)} document{'s' if len(added) != 1 else ''}.")
                    return redirect(url_for("documents.index"))
                errors["files"] = "None of those files could be added (see the messages)."
    status = 400 if any(errors.values()) else 200
    return render_template("document_new.html", errors=errors, form=form, max_mb=parsing.MAX_BYTES // 1_000_000,
                           max_files=MAX_FILES), status


@bp.get("/documents/<int:document_id>")
@login_required
def show(document_id):
    s = db.session()
    document = documents.load(s, g.user, document_id)
    return render_template("document.html", document=document, pages=documents.page_blocks(document),
                           has_file=documents.original(s, document) is not None)


@bp.post("/documents/<int:document_id>/rename")
@login_required
def rename(document_id):
    s = db.session()
    document = documents.load(s, g.user, document_id)
    title = documents.clean_title(request.form.get("title"))
    if not title:
        flash("A document needs a title.", "error")
    else:
        document.title = title
        s.commit()
        flash("The title is saved.")
    return redirect(url_for("documents.show", document_id=document.id))


@bp.post("/documents/<int:document_id>/delete")
@login_required
def delete(document_id):
    s = db.session()
    document = documents.load(s, g.user, document_id)
    title = document.title
    s.delete(document)  # its pages, file (and later its passages) go with it
    s.commit()
    flash(f"Deleted {title}.")
    return redirect(url_for("documents.index"))


@bp.get("/documents/<int:document_id>/original")
@login_required
def original(document_id):
    """The file as it was uploaded. A PDF opens in the browser (so #page=N works); others download."""
    s = db.session()
    document = documents.load(s, g.user, document_id)
    file = documents.original(s, document)
    if file is None:
        return redirect(url_for("documents.show", document_id=document.id))
    # send_file writes the name safely, even with letters like "ñ" in it.
    return send_file(io.BytesIO(file.data), mimetype=file.content_type, as_attachment=document.kind != "pdf",
                     download_name=document.source_name or f"document-{document.id}.{document.kind}")


def library_panel(s, user):
    return {"recent_documents": documents.listing(s, user)[:4]}


if ("_home_library.html", library_panel) not in home.panels:
    home.panels.append(("_home_library.html", library_panel))
