# AGENTS.md

This file guides AI coding agents (Claude Code, Codex, Cursor, Copilot and others) working in this repository.

## Overview

**Footnote** ("Every answer, with its source."), a "chat with your documents" app in Python (Flask). The repo is `chat_with_document` and the Python package is `footnote`. You upload documents; Footnote cuts them into passages, embeds them (Voyage AI), finds the passages closest to a question (retrieval), and Claude answers from those passages only, citing the exact sentences (RAG). The Lab measures each step (evaluations). The plan is `docs/PLAN.md`; it is built in 10 stages, **one PR per stage**, and the owner reviews and merges each one before the next starts.

It is a learning project for **embeddings, RAG, retrieval and evaluations**, so those parts stay easy to read: short comments that explain *why*, the official `anthropic` SDK, retrieval maths written by hand (cosine, BM25, Reciprocal Rank Fusion, recall@k, MRR, nDCG), and no extra libraries unless the owner asks for them. Write the README in simple (A1-level) English.

Python 3.13 is at `%LOCALAPPDATA%\Programs\Python\Python313\python.exe`. Use the virtual environment:

- Install: `.venv\Scripts\python -m pip install -r requirements.txt` (create `.venv` with `python -m venv .venv` first if it's missing).
- First time: `.venv\Scripts\flask --app footnote upgrade-db` (makes the tables), then `.venv\Scripts\flask --app footnote create-owner <username>` (the admin's login). Anyone else signs up on the site.
- Claude: put `ANTHROPIC_API_KEY=...` in `.env` (git ignores it; copy `.env.example`). Without a key the app runs in **practice mode** (`llm.FakeClaude`), and every page says so.
- Run: `.venv\Scripts\flask --app footnote run --debug --port 5018`, then open http://127.0.0.1:5018. (Ports: Swap Meter 5000, Ambon Alert 5001, Ang Gastos! 5002, Sangkap 5003, Gawi 5004, Akda 5005, Hire Wire 5006, Plan-It 5007, ShiroMoto 5008, DFJC 5009, Ticket Tock 5010, Tally Ho! 5011, J: Drive 5012, Right On Cue 5013, Pulse Check 5014, Paper Plane 5015, Sticky Minutes 5016, Swak 5017.)
- Test: `.venv\Scripts\python -m pytest`. Every test gets a fresh SQLite file and **never calls Claude, Voyage or the internet**. Set `TEST_DATABASE_URL` to an **empty** PostgreSQL database to run the same tests there. SQLAlchemy warnings fail the tests (`pytest.ini`).
- Other commands: `set-password <username>`.

## Architecture

Much of the base is ported from Swak (`..\AI_resume_job_matcher`); read it there when in doubt.

- **The login cookie is `footnote_session`, not Flask's `session`:** browsers keep cookies per host, not per port, so the owner's other Flask apps on 127.0.0.1 would overwrite it (`tests/test_auth.py::test_the_login_cookie_has_its_own_name`).
- **Accounts (`auth.py`), open sign-up:** username + password, and a one-time **recovery code** instead of email (sign-up shows it once; `/forgot` sets a new password with it and gives a new code; Settings can make a new one). A hidden `website` field catches robots. 5 wrong passwords lock the account for 15 minutes; one network may try 30 logins per 15 minutes and make 5 accounts an hour (`limits.py`). `load_user()` checks `session_version` (a password change logs out every other cookie) and a demo's expiry. The **admin** is made from the PC with `create-owner <username>` (`users.is_admin`); `auth.admin_required` answers 404 to everyone else.
- **Money (`pricing.py`, `budget.py`):** micro-dollars (ints). `usage_ledger` rows say who was paid (`service`: claude or voyage) and for what. `budget.check_question` holds each account to `USER_QUESTIONS_PER_DAY` (demo: `DEMO_QUESTIONS_PER_DAY`) and everyone, the admin too, to the site's `DAILY_CAP_CENTS`. Practice mode is free and has no limits; `budget.record` skips zero costs.
- **Claude (`llm.py`):** `Claude.ask` = `client.beta.messages.create` with structured outputs (`output_config.format`), explicit `effort`, and the server-side refusal fallback (`fallbacks="default"`, beta `server-side-fallback-2026-07-01`) for Opus and Sonnet. `check_stop()` reads `stop_reason` before any content. Every SDK error becomes an `LLMError` with plain words. `client_for(app)` is the real Claude with a key, else `FakeClaude` (practice); tests may put a scripted `FakeClaude(script=[...])` on `app.extensions["claude"]`. `current_model(s)` is the admin's choice (`settings` table) or `claude-opus-5-5`.
- **Settings (`views/settings.py`)** is master-detail: Account, Preferences, Plan and Usage, Danger Zone at `/settings/<name>`. Other modules add cards through `settings.sections` and form actions through `settings.handlers`; Home takes panels through `home.panels`.
- **Database (`db.py`, `models.py`, `migrations/`):** SQLAlchemy 2.0 typed models, SQLite locally and in tests, PostgreSQL (Neon) live through `DATABASE_URL`. `upgrade-db` runs Alembic (foreign keys off on SQLite during the run, then `foreign_key_check`), and Render runs it before every start. New migration: `.venv\Scripts\alembic revision --autogenerate -m "what" --rev-id 000N`, then fix booleans to `server_default=sa.false()` and give a new NOT NULL column a `server_default`. `tests/test_migrations.py` checks that the migrations and models agree.
  - Every foreign key to a parent that is deleted in bulk (`ON DELETE CASCADE` / `SET NULL`) needs an index that STARTS with that column (`test_bulk_deleted_parents_have_an_index_for_each_child`).
- **Every page works without JavaScript.** `app.js` only adds extras. The CSP has no inline scripts or styles, so **never use `style=""` or inline `<script>`** (`tests/test_look.py`).
- Commit messages and PR bodies go through files (`git commit -F`, `gh pr create --body-file`): PowerShell 5.1 breaks quotes in arguments.

## UI rules (the owner's priority is neatness)

- **Look: "Library card".** A warm paper page with faint ruled lines (`--board`, `--board-line`), dark green ink and buttons (`--accent`), a brass accent (`--brass`, `--brass-soft`, `--brass-ink`), and a library-green sidebar with cream words (`--sidebar*`). Things you can pick up are **catalogue cards** (`.catalog-card`, `.step`): a red rule at the top (`--card-rule`) and a punched hole at the bottom. **Citations are typed card tags** (`.cite`, JetBrains Mono): `[1] Handbook, p. 4`. Cited words are marked with `--highlight`. Source Serif 4 for headings, Inter for text, all self-hosted in `static/fonts/`. Page titles stand on a short brass rule (`.title-tab`). The logo (`static/icons/logo.svg` = `docs/logo/footnote-logo.svg`) is a catalogue card with a dagger (†) over a brass card; `docs/make_icons.py` draws the PNG icons from it. Dark mode (a dim reading room) is defined twice in `style.css` (device setting + the choice in Settings); change both blocks together. `tests/test_look.py` checks both themes for 4.5:1 text and 3:1 edges.
- **Settings holds the controls, and the menus only navigate.** The theme and Log out are in Settings only; the menu's bottom row (your name) opens Settings.
- **Messages are toasts** (`_toasts.html`, bottom right): `flash(msg)` fades after 6 seconds; `flash(msg, "error")` stays until closed.
- **No decorative emoji.** Icons are the line SVGs in `_icons.html`.
- **Page titles are bare:** `page_head(title)` from `_macros.html`, with no line of text under the title.
- **Title Case** for the menu, page titles, section headings, tabs and empty-state titles. **Sentence case** for everything else: buttons ("Add a document", "Ask"), labels, hints, messages. The main button of a page is last on the right.
- Controls are the same height (`--control-height`). Sizes in `rem`; the root font steps up at 1600 / 1920 / 2300px. Pages fill wide screens (the owner dislikes empty space beside lists). Tabs are pills that wrap, never a sideways scroll. Phone layouts fit the screen with no sideways scrolling, and filter rows stay on one line. Check phones at 390 and 320 px.
- The sidebar shows from 56rem up; below that, a sticky top bar with a Menu button.
- **Every page the demo can open must show an example** (from stage 2): add sample data with every new feature.
- **Every PR must keep the README's pictures up to date (the owner's standing rule).** Screenshots live in `docs/screenshots/` and every one is shown in the README. Retake them with `docs/take_screenshots.py` (Playwright + Edge, borrowed from `..\expense_tracker\.venv`; the app must be running on 5018 with `--debug`). `tests/test_readme.py` fails if the README and the folder disagree, or the README's test count drifts. In a PR description, link pictures with a full `raw.githubusercontent.com` address.
