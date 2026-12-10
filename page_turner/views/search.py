"""Find Passages: search the library without asking Claude, and see why each passage came up.

It is a GET form, so a search has its own address (back, reload and bookmarks work).
"""
from flask import Blueprint, current_app, g, render_template, request
from sqlalchemy import select

from .. import collections, db, demo_samples, embeddings, indexing, parsing, pricing, reranking, retrieval
from ..auth import login_required
from ..models import Document

bp = Blueprint("search", __name__)


def number(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


@bp.get("/search")
@login_required
def index():
    s = db.session()
    app = current_app._get_current_object()
    main = indexing.main_set(s, app, g.user)
    s.commit()
    docs = s.execute(select(Document.id, Document.title, Document.kind, Document.page_count)
                     .where(Document.user_id == g.user.id).order_by(Document.title)).all()
    query = " ".join(request.args.get("q", "").split())
    mode = request.args.get("mode") if request.args.get("mode") in retrieval.MODES else "hybrid"
    k = number(request.args.get("k"), retrieval.DEFAULT_K)
    k = k if k in retrieval.TOP_KS else retrieval.DEFAULT_K
    rerank = request.args.get("rerank") == "1"
    shelf = collections.listing(s, g.user)
    where, where_id = collections.parse_scope(request.args.get("doc"), {row.id for row in docs},
                                              {collection.id for collection, _ in shelf}, many=True)
    if where == "documents":  # from a chat that searches the documents it was given
        doc, searched = ",".join(map(str, where_id)), where_id
    else:
        doc = {"all": "", "document": str(where_id), "collection": f"c{where_id}"}[where]
        if where == "collection":
            searched = collections.document_ids(s, next(c for c, _ in shelf if c.id == where_id))
        else:
            searched = [where_id] if where == "document" else None
    # The demo never shows an empty page: with no question yet, it shows the first example.
    example = not query and g.user.is_demo and bool(docs)
    if example:
        query = demo_samples.SEARCHES[0]
    result, problem = None, None
    if query and docs:
        try:
            result = retrieval.search(s, app, g.user, main, query, mode, k, rerank, searched)
        except retrieval.SearchProblem as stop:
            problem = str(stop)
        s.commit()
    titles = {row.id: row.title for row in docs}
    # As on a document's page: only a PDF (or a Word file with page breaks) has pages worth naming.
    has_pages = {row.id: row.kind == "pdf" or row.page_count > 1 for row in docs}
    return render_template(
        "search.html", query=query, mode=mode, k=k, rerank=rerank, doc=doc, docs=docs, shelf=shelf, titles=titles,
        picked=where_id if where == "documents" else [],
        has_pages=has_pages,
        result=result, problem=problem, example=example, index=main, progress=indexing.progress(s, main),
        modes=retrieval.MODES, mode_notes=retrieval.MODE_NOTES, top_ks=retrieval.TOP_KS,
        examples=demo_samples.SEARCHES if g.user.is_demo else [], blocks_of=parsing.blocks,
        highlight=retrieval.highlight, model_label=embeddings.label(main.embed_model),
        reranker_label=reranking.label(reranking.model_for(app, g.user)),
        candidates=reranking.CANDIDATES, dollars=pricing.dollars)
