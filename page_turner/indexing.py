"""Indexing: cutting every document into passages and embedding them, in the background.

    a document is added  ->  cut into passages (chunking.py), straight away
                         ->  each passage waits with no vector
                         ->  a background thread embeds the waiting ones, a batch at a time,
                             saves each batch, and counts its cost

Cutting is quick, so it happens while the page waits. Embedding with Voyage takes a
network call per batch, so it runs in a thread (`launch`), and the Library shows a
progress bar that asks `/library/index/status` every 2 seconds. With the practice
embedder (and in tests) it runs straight away instead: it's done in a blink.

Every batch is saved on its own, so nothing is lost when something fails halfway: the
waiting passages are simply embedded next time ("Index the rest"). A thread that stops
answering for 10 minutes (the server restarted) counts as stopped.

What each passage is embedded AS is not just its text: the document's title and the
passage's heading path go in front (`embed_text`). "15 days a year" alone could be
about anything; "Staff Handbook / Leave > Vacation Leave / 15 days a year" can't.
"""
import logging
import threading
from datetime import timedelta

from flask import abort
from sqlalchemy import delete, func, select, update

from . import budget, chunking, db, embeddings, limits, pricing
from .dates import utcnow
from .models import Chunk, ChunkSet, Document, User

log = logging.getLogger(__name__)
STALE_AFTER = timedelta(minutes=10)
EMBED_BATCH = 64            # passages saved together (Voyage gets them in one request)
REINDEX_PER_DAY = 6         # rebuilds with Voyage, per account
PRACTICE_REINDEX_PER_DAY = 30
INLINE_MOST = 300           # practice passages embedded while the page waits; more go to a thread
HEADING_MAX = 400


# ---------- Chunk sets ----------

def main_set(s, app, user):
    """The user's main index, made on first use with the default settings."""
    found = s.scalar(select(ChunkSet).where(ChunkSet.user_id == user.id, ChunkSet.is_main.is_(True)))
    if found is None:
        model = embeddings.default_model(app, user)
        strategy = "paragraph"
        size, overlap = chunking.DEFAULTS[strategy]
        found = ChunkSet(user_id=user.id, name="Main index", is_main=True, strategy=strategy, size=size,
                         overlap=overlap, embed_model=model, dims=dims_of(model), status="ready",
                         created_at=utcnow(), updated_at=utcnow())
        s.add(found)
        s.flush()
    return found


def load(s, user, chunk_set_id):
    """The user's index, or a 404."""
    found = s.get(ChunkSet, chunk_set_id)
    if found is None or found.user_id != user.id:
        abort(404)
    return found


def dims_of(model):
    if model == embeddings.PRACTICE_MODEL:
        return embeddings.PRACTICE_DIMS
    return pricing.EMBED_MODELS[model].dims


def counts(s, chunk_set):
    """(passages, embedded passages) in this index."""
    row = s.execute(select(func.count(Chunk.id), func.count(Chunk.embedding))
                    .where(Chunk.chunk_set_id == chunk_set.id)).one()
    return int(row[0]), int(row[1])


def passages_per_document(s, chunk_set):
    return dict(s.execute(select(Chunk.document_id, func.count(Chunk.id))
                          .where(Chunk.chunk_set_id == chunk_set.id).group_by(Chunk.document_id)).all())


def sizes(s, chunk_set):
    """(smallest, average, biggest) passage, in tokens; None for an empty index."""
    row = s.execute(select(func.min(Chunk.tokens), func.avg(Chunk.tokens), func.max(Chunk.tokens))
                    .where(Chunk.chunk_set_id == chunk_set.id)).one()
    return None if row[0] is None else (int(row[0]), round(float(row[1])), int(row[2]))


# ---------- Cutting ----------

def chunk_document(s, chunk_set, document):
    """Cut one document into this index's passages (no vectors yet). The caller commits."""
    pieces = chunking.chunk(document.text, [page.start_char for page in document.pages],
                            chunk_set.strategy, chunk_set.size, chunk_set.overlap)
    s.add_all(Chunk(chunk_set_id=chunk_set.id, document_id=document.id, n=n, page=piece.page,
                    page_end=piece.page_end, start_char=piece.start, end_char=piece.end,
                    heading=piece.heading[:HEADING_MAX], text=piece.text, tokens=piece.tokens)
              for n, piece in enumerate(pieces, start=1))
    return len(pieces)


def add_document(s, app, user, document):
    """A new document goes into every index the user has (the main one at least)."""
    main_set(s, app, user)
    for chunk_set in s.scalars(select(ChunkSet).where(ChunkSet.user_id == user.id)):
        chunk_document(s, chunk_set, document)
    s.flush()


def rebuild(s, app, user, chunk_set, strategy, size, overlap, model):
    """Cut every document again with new settings (and maybe a new model). Old passages go.
    The caller commits, then calls start()."""
    strategy, size, overlap = chunking.clean_settings(strategy, size, overlap)
    if model not in {choice[0] for choice in embeddings.choices(app, user)}:
        model = chunk_set.embed_model
    s.execute(delete(Chunk).where(Chunk.chunk_set_id == chunk_set.id))
    chunk_set.strategy, chunk_set.size, chunk_set.overlap = strategy, size, overlap
    chunk_set.embed_model, chunk_set.dims = model, dims_of(model)
    chunk_set.status, chunk_set.error, chunk_set.indexed_at = "ready", None, None
    chunk_set.tokens_embedded = chunk_set.cost_micros = 0
    chunk_set.sample = False
    for document in s.scalars(select(Document).where(Document.user_id == user.id).order_by(Document.id)):
        chunk_document(s, chunk_set, document)
    s.flush()


def new_set(s, app, user, name, strategy, size, overlap, model, sample=False):
    """Another index for the Retrieval Lab: every document cut with these settings (no vectors
    yet). New documents join it too. The caller commits, then calls start()."""
    strategy, size, overlap = chunking.clean_settings(strategy, size, overlap)
    if model not in {choice[0] for choice in embeddings.choices(app, user)}:
        model = embeddings.default_model(app, user)
    found = ChunkSet(user_id=user.id, name=name, is_main=False, strategy=strategy, size=size, overlap=overlap,
                     embed_model=model, dims=dims_of(model), status="ready", sample=sample,
                     created_at=utcnow(), updated_at=utcnow())
    s.add(found)
    s.flush()
    for document in s.scalars(select(Document).where(Document.user_id == user.id).order_by(Document.id)):
        chunk_document(s, found, document)
    s.flush()
    return found


def listing(s, user):
    """Every index of the user: the main one first, then the Lab's, oldest first."""
    return s.scalars(select(ChunkSet).where(ChunkSet.user_id == user.id)
                     .order_by(ChunkSet.is_main.desc(), ChunkSet.id)).all()


def describe(chunk_set):
    """"Paragraphs, 300 tokens" (for menus)."""
    short = {"paragraph": "Paragraphs", "fixed": "Fixed windows", "sentence": "Sentences"}
    words = f"{short.get(chunk_set.strategy, chunk_set.strategy)}, {chunk_set.size} tokens"
    return words + (f", {chunk_set.overlap} overlap" if chunk_set.overlap else "")


def rebuild_allowed(s, user, model, moment):
    """Rebuilding costs money (with Voyage) and time: a few a day. Counts one."""
    paid = model != embeddings.PRACTICE_MODEL
    allowed = REINDEX_PER_DAY if paid else PRACTICE_REINDEX_PER_DAY
    return limits.hit(s, f"reindex:{'paid' if paid else 'free'}:{user.id}", allowed, 86400, moment), allowed


def estimate_tokens(s, user):
    """About how many tokens embedding the whole library takes (passages overlap a little,
    and each carries its title and headings: about 10% more than the text)."""
    texts = s.scalars(select(Document.char_count).where(Document.user_id == user.id)).all()
    return int(sum(texts) / 4 * 1.1)


def waiting_tokens(s, chunk_set):
    return int(s.scalar(select(func.coalesce(func.sum(Chunk.tokens), 0))
                        .where(Chunk.chunk_set_id == chunk_set.id, Chunk.embedding.is_(None))) * 1.1)


# ---------- Embedding ----------

def embed_text(title, heading, text):
    """What a passage is embedded as: where it is from, then its words."""
    where = f"{title} / {heading}" if heading else title
    return f"{where}\n\n{text}"


def is_stale(chunk_set, moment):
    return chunk_set.status == "indexing" and chunk_set.updated_at < moment - STALE_AFTER


def start(app, s, chunk_set, moment):
    """Embed this index's waiting passages (in the background with Voyage). Commits."""
    total, done = counts(s, chunk_set)
    if done >= total:
        chunk_set.status, chunk_set.error = "ready", None
        s.commit()
        return
    if chunk_set.status == "indexing" and not is_stale(chunk_set, moment):
        s.commit()  # the running job takes the new passages too
        return
    paid = chunk_set.embed_model != embeddings.PRACTICE_MODEL
    if paid:
        try:
            budget.check_cap(s, app, moment, pricing.voyage_cost_micros(chunk_set.embed_model, waiting_tokens(s, chunk_set)))
        except budget.OverBudget as stop:
            chunk_set.status, chunk_set.error = "paused", str(stop)
            s.commit()
            return
    chunk_set.status, chunk_set.error, chunk_set.updated_at = "indexing", None, moment
    s.commit()
    launch(app, run, chunk_set.id, inline=not paid and total - done <= INLINE_MOST)


def launch(app, work, *args, inline=False):
    """Run work(app, *args) in a background thread. Tests (RUN_IN_THREAD off) and small jobs for
    the free practice embedder run it straight away, so the next page already shows the result."""
    if app.config.get("RUN_IN_THREAD") and not inline:
        threading.Thread(target=_guarded, args=(app, work, *args), name=f"page-turner-{work.__name__}", daemon=True).start()
    else:
        _guarded(app, work, *args)


def _guarded(app, work, *args):
    with app.app_context():
        try:
            work(app, *args)
        except Exception:  # a bug: log it, and mark the index failed so the page can say so
            log.exception("Background work %s%s crashed", work.__name__, args)
            s = db.new_session(app)
            try:
                chunk_set = s.get(ChunkSet, args[0]) if args else None
                if chunk_set is not None and chunk_set.status == "indexing":
                    chunk_set.status, chunk_set.error = "failed", "Something went wrong while indexing. Please try again."
                    s.commit()
            finally:
                s.close()


def run(app, chunk_set_id):
    """The background job: its own database session, saved after every batch."""
    s = db.new_session(app)
    try:
        embed_waiting(s, app, chunk_set_id)
    finally:
        s.close()


def embed_waiting(s, app, chunk_set_id, commit=True):
    """Embed every passage of this index that has no vector yet, a batch at a time."""
    while True:
        chunk_set = s.get(ChunkSet, chunk_set_id)
        if chunk_set is None:
            return  # deleted while we worked
        s.refresh(chunk_set)
        rows = s.execute(select(Chunk.id, Chunk.heading, Chunk.text, Document.title)
                         .join(Document, Document.id == Chunk.document_id)
                         .where(Chunk.chunk_set_id == chunk_set_id, Chunk.embedding.is_(None))
                         .order_by(Chunk.id).limit(EMBED_BATCH)).all()
        moment = utcnow()
        if not rows:
            chunk_set.status, chunk_set.error, chunk_set.indexed_at, chunk_set.updated_at = "ready", None, moment, moment
            save(s, commit)
            # A document may have been added just as we finished: look once more.
            if commit and s.scalar(select(func.count(Chunk.id)).where(Chunk.chunk_set_id == chunk_set_id,
                                                                      Chunk.embedding.is_(None))):
                chunk_set.status = "indexing"
                save(s, commit)
                continue
            return
        paid = chunk_set.embed_model != embeddings.PRACTICE_MODEL
        texts = [embed_text(row.title, row.heading, row.text) for row in rows]
        try:
            if paid:
                budget.check_cap(s, app, moment, pricing.voyage_cost_micros(
                    chunk_set.embed_model, sum(chunking.approx_tokens(text) for text in texts)))
            embedder = embeddings.embedder_for(app, chunk_set.embed_model, chunk_set.dims)
            result = embedder.embed(texts, "document")
        except budget.OverBudget as stop:
            chunk_set.status, chunk_set.error = "paused", str(stop)
            save(s, commit)
            return
        except embeddings.EmbedError as problem:
            chunk_set.status, chunk_set.error = "failed", problem.message
            save(s, commit)
            return
        for row, vector in zip(rows, result.vectors):
            # A plain UPDATE: if the passage was deleted meanwhile (re-index), it changes nothing.
            s.execute(update(Chunk).where(Chunk.id == row.id).values(embedding=embeddings.to_blob(vector)))
        cost = pricing.voyage_cost_micros(chunk_set.embed_model, result.tokens) if paid else 0
        budget.record(s, s.get(User, chunk_set.user_id), "voyage", "embed", cost, moment)
        chunk_set.tokens_embedded += result.tokens
        chunk_set.cost_micros += cost
        chunk_set.updated_at = moment
        save(s, commit)


def save(s, commit):
    if commit:
        s.commit()
    else:
        s.flush()


def progress(s, chunk_set, moment=None):
    """For the page and the status address: how far along, in words."""
    moment = moment or utcnow()
    total, done = counts(s, chunk_set)
    stale = is_stale(chunk_set, moment)
    if chunk_set.status == "indexing" and not stale:
        words = f"Indexing: {done:,} of {total:,} passages"
    elif chunk_set.status == "failed" or stale:
        words = chunk_set.error or "Indexing stopped before the end."
    elif chunk_set.status == "paused":
        words = chunk_set.error or "Indexing is paused."
    elif done < total:
        words = f"{total - done:,} passages are waiting to be indexed."
    else:
        words = f"Ready: {total:,} passages"
    return {"status": "stopped" if stale else chunk_set.status, "total": total, "done": done,
            "percent": round(100 * done / total) if total else 100,
            "finished": chunk_set.status != "indexing" or stale, "words": words,
            "waiting": total - done}

