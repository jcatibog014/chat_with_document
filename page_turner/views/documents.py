"""The Library: your documents. Add (upload files or paste text), read, rename, download, delete,
and see the passages each one was cut into."""
import io

from flask import Blueprint, current_app, flash, g, redirect, render_template, request, send_file, url_for
from sqlalchemy import select

from .. import chunking, collections, db, documents, embeddings, indexing, parsing
from ..auth import login_required
from ..dates import utcnow
from ..models import Chunk, ChunkSet
from . import home

bp = Blueprint("documents", __name__)
MAX_FILES = 10  # in one upload


@bp.get("/library")
@login_required
def index():
    s = db.session()
    docs = documents.listing(s, g.user)
    count, words, size = documents.used(s, g.user)
    main = indexing.main_set(s, current_app, g.user)
    s.commit()
    return render_template("library.html", docs=docs, used_words=words, used_bytes=size,
                           room=documents.room_of(g.user), passages=indexing.passages_per_document(s, main),
                           index=main, progress=indexing.progress(s, main), tab="documents")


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
                    index_new(s, [document])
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
                index_new(s, added)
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
                           has_file=documents.original(s, document) is not None, tab="text",
                           passage_count=passage_count(s, document),
                           in_collections=collections.of_document(s, document))


@bp.get("/documents/<int:document_id>/passages")
@login_required
def passages(document_id):
    """The passages this document was cut into, in the main index, with a peek at their vectors."""
    s = db.session()
    document = documents.load(s, g.user, document_id)
    main = indexing.main_set(s, current_app, g.user)
    s.commit()
    chunks = s.scalars(select(Chunk).where(Chunk.chunk_set_id == main.id, Chunk.document_id == document.id)
                       .order_by(Chunk.n)).all()
    return render_template("document_passages.html", document=document, chunks=chunks, index=main, tab="passages",
                           has_file=documents.original(s, document) is not None, passage_count=len(chunks),
                           peek=peek, model_label=embeddings.label(main.embed_model), blocks_of=parsing.blocks,
                           strategies=chunking.STRATEGIES, progress=indexing.progress(s, main))


def peek(chunk, how_many=8):
    """The first numbers of a passage's vector, for people to see what an embedding is."""
    if chunk.embedding is None:
        return None
    vector = embeddings.from_blob(chunk.embedding)
    return [f"{value:+.3f}" for value in vector[:how_many]]


def passage_count(s, document):
    main = s.scalar(select(ChunkSet).where(ChunkSet.user_id == document.user_id, ChunkSet.is_main.is_(True)))
    if main is None:
        return 0
    return indexing.passages_per_document(s, main).get(document.id, 0)


def index_new(s, added):
    """Cut the new documents into passages now, then embed them (in the background with Voyage).
    Commits."""
    app = current_app._get_current_object()
    for document in added:
        indexing.add_document(s, app, g.user, document)
    s.commit()
    for chunk_set in s.scalars(select(ChunkSet).where(ChunkSet.user_id == g.user.id)).all():
        indexing.start(app, s, chunk_set, utcnow())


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
    main = s.scalar(select(ChunkSet).where(ChunkSet.user_id == user.id, ChunkSet.is_main.is_(True)))
    return {"recent_documents": documents.listing(s, user)[:4],
            "passages": indexing.passages_per_document(s, main) if main is not None else {}}


if ("_home_library.html", library_panel) not in home.panels:
    home.panels.append(("_home_library.html", library_panel))
