"""Page Turner: chat with your documents. "Every answer, with its source."

Upload documents and ask questions about them. Page Turner cuts each document
into passages (chunks), turns every passage into a list of numbers that
stands for its meaning (an EMBEDDING, from Voyage AI), and when you ask
something, it finds the passages closest to your question (RETRIEVAL) and
gives only those to Claude, who answers with CITATIONS to the exact
sentences (RAG: retrieval-augmented generation). The Lab measures how well
each step works (EVALUATIONS).

Flask builds the app inside create_app() (the "app factory" pattern).
Tests call it with their own settings, so each test gets a fresh app and database.
"""
import os
from datetime import timedelta
from pathlib import Path

from flask import Flask, g, render_template
from werkzeug.middleware.proxy_fix import ProxyFix

APP_NAME = "Page Turner"
TAGLINE = "Every answer, with its source."
DEV_SECRET_KEY = "dev-only-not-secret"
LOCAL_PORT = 5018


def content_security_policy():
    """What the browser may load. Scripts, styles and fonts come only from this site,
    so even if an uploaded document had a <script> in it, the browser would refuse to run it."""
    return "; ".join([
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self'",
        "font-src 'self'",
        "img-src 'self' data:",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ])


def env_int(name, default):
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    on_render = bool(os.environ.get("RENDER"))  # Render sets RENDER=true on its servers
    app.config.from_mapping(
        # Signs the login cookie and other links. Never change it on the live site.
        SECRET_KEY=os.environ.get("SECRET_KEY", DEV_SECRET_KEY),
        # Local SQLite file, in the instance/ folder (git ignores it).
        DATABASE=str(Path(app.instance_path) / "page_turner.sqlite"),
        # Set on the live site: then we use PostgreSQL (Neon) instead of SQLite.
        DATABASE_URL=os.environ.get("DATABASE_URL"),
        ON_RENDER=on_render,
        BASE_URL=os.environ.get("BASE_URL", f"http://127.0.0.1:{LOCAL_PORT}").rstrip("/"),
        # Claude. Without a key the app runs in practice mode (llm.FakeClaude), clearly labelled.
        ANTHROPIC_API_KEY=os.environ.get("ANTHROPIC_API_KEY", ""),
        # Voyage AI, for embeddings. Without a key, indexes use the free practice embedder.
        VOYAGE_API_KEY=os.environ.get("VOYAGE_API_KEY", ""),
        VOYAGE_MODEL=os.environ.get("VOYAGE_MODEL", "voyage-4"),
        VOYAGE_RERANK_MODEL=os.environ.get("VOYAGE_RERANK_MODEL", "rerank-2.5"),
        # The most the whole site may spend on Claude and Voyage in one day (UTC), in US cents.
        DAILY_CAP_CENTS=env_int("DAILY_CAP_CENTS", 100),
        # Real questions one account may ask in a day, and one demo visitor.
        USER_QUESTIONS_PER_DAY=env_int("USER_QUESTIONS_PER_DAY", 20),
        DEMO_QUESTIONS_PER_DAY=env_int("DEMO_QUESTIONS_PER_DAY", 5),
        # Background work (indexing) runs in a thread. Tests run it straight away instead.
        RUN_IN_THREAD=True,
        # The login cookie has its own name. Browsers keep cookies per HOST, not per port,
        # and every Flask app calls its cookie "session": the owner's other apps on
        # 127.0.0.1 (ports 5000-5017) would overwrite Page Turner's login.
        SESSION_COOKIE_NAME="page_turner_session",
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=on_render,
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
        # One upload may hold up to 10 files (5 MB each, parsing.MAX_BYTES), 26 MB in all.
        MAX_CONTENT_LENGTH=26 * 1000 * 1000,
        # A pasted text is a plain form field: Werkzeug's default (500 KB) would refuse a long paste.
        MAX_FORM_MEMORY_SIZE=2 * 1000 * 1000,
        CSRF_EXEMPT=set(),
    )
    if test_config:
        app.config.update(test_config)
    if app.testing:
        app.config["RUN_IN_THREAD"] = bool(test_config and test_config.get("RUN_IN_THREAD"))
    if on_render:
        # Render's proxy talks HTTPS to the visitor and HTTP to us: believe its X-Forwarded-* headers.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
        if app.config["SECRET_KEY"] == DEV_SECRET_KEY:
            raise RuntimeError("Set the SECRET_KEY environment variable on Render.")
        if not app.config["DATABASE_URL"]:
            raise RuntimeError("Set the DATABASE_URL environment variable on Render (Neon's connection string).")

    from . import auth, cli, db, demo_samples, formatting, seed
    from .views import (admin, chats, collections, demo, documents, evals, home, lab, search, search_index, settings,
                        sharing)

    db.init_app(app)
    auth.init_app(app)
    formatting.init_app(app)
    seed.init_app(app)
    cli.init_app(app)
    # The library first: the collections hold its documents, and the chats search them.
    for fill in (demo_samples.fill, demo_samples.fill_lab, demo_samples.fill_collections, demo_samples.fill_chats,
                 demo_samples.fill_evals):
        if fill not in seed.fillers:
            seed.fillers.append(fill)
    # auth comes first: its before_request (load_user) must run before the others'.
    for blueprint in (auth.bp, home.bp, documents.bp, collections.bp, search_index.bp, search.bp, chats.bp, sharing.bp,
                      lab.bp, evals.bp, admin.bp, settings.bp, demo.bp):
        app.register_blueprint(blueprint)

    from .dates import utcnow
    app.jinja_env.globals.update(APP_NAME=APP_NAME, TAGLINE=TAGLINE, now=utcnow, zip=zip,
                                 has_page=lambda endpoint: endpoint in app.view_functions)

    @app.get("/healthz")
    def healthz():
        return "ok"

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("Content-Security-Policy", content_security_policy())
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        if g.get("user") is not None:
            # Pages with someone's documents on them are never kept by the browser or a proxy.
            response.headers.setdefault("Cache-Control", "no-store")
        if on_render:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return response

    def error_page(code, message):
        return render_template("error.html", code=code, message=message), code

    @app.errorhandler(400)
    def bad_request(error):
        return error_page(400, error.description or "Something in that request was wrong.")

    @app.errorhandler(403)
    def forbidden(error):
        return error_page(403, error.description or "You can't do that.")

    @app.errorhandler(404)
    def not_found(error):
        return error_page(404, "We couldn't find that. It may have been deleted, or it isn't yours to see.")

    @app.errorhandler(409)
    def conflict(error):
        return error_page(409, error.description or "That can't be done right now.")

    @app.errorhandler(413)
    def too_big(error):
        return error_page(413, "That is too much at once. A file can be at most 5 MB, and one upload at most 25 MB.")

    @app.errorhandler(429)
    def too_many(error):
        return error_page(429, error.description or "Too many tries. Please wait a little and try again.")

    return app
