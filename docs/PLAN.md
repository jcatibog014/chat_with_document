# Page Turner: Chat with Your Documents (the Plan)

"Every answer, with its source."

## Context

The user wants a new learning project: upload documents, ask questions, and get answers built from the relevant passages, with citations. The skills to practise are **embeddings, RAG, retrieval and evaluations**. It follows the same pattern as their other Workspace projects (Flask, SQLAlchemy + Alembic, pytest, Render + Neon, owner/admin + Try Demo). The closest earlier project is **Swak** (`Documents\Workspace\AI_resume_job_matcher`). Most of the base is ported from it: accounts, demo, Claude wrapper, parsing, Lab, look tokens, deploy.

What the user chose:
- **Embeddings:** Voyage AI. Tests and the demo use a built-in practice embedder that needs no key.
- **Accounts:** open sign-up with a recovery code, per-user daily limits and a site-wide cost cap; admin via `create-owner`; per-visitor Try Demo.
- **Extras:** all four groups (Source Viewer, Retrieval Lab, Evaluation Suite, Collections & Sharing).
- **Look:** "Library card": warm paper page, dark green ink, brass accent, citations shown as small catalogue-card tags.
- **Name:** Page Turner.
- **PRs:** one PR per stage, stopping for the user's review and merge after each. This differs from Swak. Before starting each stage, check `git log origin/main..` so that commits from a merged branch don't get left behind.
- **Repo:** `github.com/jcatibog014/chat_with_document` (exists, README only). Clone it to `C:\Users\USER\Documents\Workspace\chat_with_document`.

Fixed names: package `page_turner`, local port **5018**, `SESSION_COOKIE_NAME="page_turner_session"`, Render service `page-turner`.

## How an Answer Works (the RAG pipeline)

1. **Parse.** PDF, DOCX, TXT, MD or pasted text become pages of text. Character offsets and page numbers are kept for each page.
2. **Chunk.** A *chunk set* is one way of cutting the documents: a strategy plus a size plus an overlap. There are three strategies:
   - `paragraph`: heading-aware; the default.
   - `fixed`: a fixed token window with overlap.
   - `sentence-window`.

   Each chunk stores its document, page, `start_char` / `end_char`, heading path and text. It also stores its sentences with their offsets, which the citations need.
3. **Embed.** `embeddings.py` defines an `Embedder` interface with two kinds:
   - `VoyageEmbedder`: the `voyageai` package with `input_type="document"`/`"query"`, batched, every token counted in the ledger.
   - `PracticeEmbedder`: deterministic hashed words plus character trigrams, 256 dimensions, normalised. Retrieval with it really works, so tests and the demo behave sensibly.

   Each chunk set records its embedder model and dimension. A query is always embedded with the same model as the chunk set it searches. Vectors are stored as float32 BLOBs. Indexing runs as a background job with a progress bar (the `runs.launch()` thread pattern), and re-indexing is supported.
4. **Retrieve.** `retrieval.py` has four parts, all tested on small toy corpora:
   - **Vector:** numpy cosine over the collection's chunks. This is the same code on SQLite and Postgres. With a cap of about 5,000 chunks per user it stays fast, and pgvector is noted as a later option.
   - **Keyword:** BM25 written by hand (tokenise, idf, k1/b), the same on both databases.
   - **Hybrid:** Reciprocal Rank Fusion (k=60) of the two lists.
   - **Optional rerank:** Voyage `rerank` model, or a practice reranker based on word overlap.

   Each hit keeps all of its scores, which the "Why this passage" panel shows.
5. **Answer with citations.** Claude gets the top-k chunks as **`search_result` content blocks with `citations: {enabled: true}`**:
   - Each block has `source` = document title plus page and `title` = the heading.
   - **Each sentence is its own text block**, so a citation points to exact sentences that can be highlighted.
   - Citations can't be combined with structured outputs, so this call is plain text.
   - The answer is streamed to the page (`beta.messages.stream`, SSE through Flask `stream_with_context`), and the citations are rendered when it ends.
   - The `search_result_location` citations are mapped back to chunk id + sentence range → catalogue-card tags `[1] Handbook, p. 4`.
6. **Follow-ups.** A short structured-output call (low effort) rewrites the latest question plus the chat history into a standalone search query, and the rewrite is shown under the question. History is sent back as plain assistant text, with no `citations` in user turns (API 2026-10-21 rule).
7. **Abstain.** If no hit passes a score floor, or Claude finds nothing, the answer is "The documents don't say", with the closest passages shown. The system prompt treats passages as untrusted data and never as instructions (prompt-injection guard).

Claude settings:
- Model `claude-opus-5-5` with `betas=["server-side-fallback-2026-07-01"]` and `fallbacks="default"`. Tell the user this is on.
- Effort set explicitly: chat `medium`, query rewrite and judge `low`. The admin can change them in Settings.
- `check_stop()` handles refusals and `max_tokens`.
- Top-level `cache_control` auto-caching for multi-turn chats.
- Money in micro-dollars. `pricing.py` adds Voyage embed and rerank prices; check Voyage's current model names and prices at build time.

**Practice mode** (no key) uses `FakeClaude`. Its chat answer is *extractive*: it picks the best-matching sentences from the given search results and returns them with real citation objects. The whole pipeline therefore runs end to end without keys.

## Ported from Swak (reuse, don't rewrite)

| Swak file | Page Turner use |
|---|---|
| `swak/__init__.py` | app factory, CSP, headers, `/healthz` (port 5018, own cookie) |
| `swak/auth.py` | sign-up, recovery code, CSRF, `login_required`, `admin_required`, `not_for_demo`, `create-owner` |
| `swak/db.py`, `models.py` base, `migrations/env.py`, `alembic.ini` | DB, `upgrade_db` (FK-off on SQLite), `PlainNumberLoader`, sqlite_autoincrement on users |
| `swak/llm.py`, `pricing.py`, `budget.py`, `limits.py` | Claude wrapper + FakeClaude, caps and ledger. Extended with `stream_answer()` for citations, and Voyage costs in the ledger |
| `swak/runs.py` | background `launch()`, stale-run expiry, versioned `prompts/v1/*.md` |
| `swak/parsing.py` | PDF/DOCX/TXT reading and limits. The resume-only parts are dropped (sections, PII hiding); pages and char offsets are kept |
| `swak/documents.py` | `save`/`load` (404 for others' documents) |
| `swak/seed.py`, `views/demo.py`, `demo_samples.py` | Try Demo, purge, MAX_DEMOS, `sample=True` labels |
| `swak/tokens.py` | signed share links |
| `swak/views/settings.py` + `settings.html` | Settings master-detail with `sections`/`handlers` plug-ins |
| `swak/cli.py` | `try-claude`; new `try-voyage` |
| `swak/builder.py` (Word/PDF download) | chat export |
| `tests/conftest.py`, `test_look.py`, `test_migrations.py`, `test_readme.py`, `test_demo.py` | fixtures and guard tests |
| `docs/take_screenshots.py`, `docs/make_icons.py`, `AGENTS.md` layout, `render.yaml` | docs and deploy |

New dependencies: `voyageai`, `numpy`.

## Pages

The sidebar has:
- **Library:** documents and collections.
- **Chats.**
- **Find Passages:** search only.
- **Lab:** Retrieval Lab plus the Evaluation Suite.
- **Settings.**

Admin pages are by role. Log out and the theme switch live in Settings. There are no subtitle lines under page titles. Phone view comes with every stage.

## Data (main tables)

`users`, `rate_limits`, `settings`, `usage_ledger`, `runs`, `run_issues`

- `documents` (kind, title, pages, words, sample)
- `doc_pages` (document, n, text, start_char)
- `collections`, `collection_documents` (many-to-many)
- `chunk_sets` (strategy, size, overlap, embed_model, dims, status, progress)
- `chunks` (chunk_set, document, page, start/end char, heading, text, tokens, embedding BLOB)
- `chunk_sentences`
- `chats` (scope: all / collection / chosen docs; chunk_set; share token nonce)
- `messages` (role, text, rewritten_query, settings used, cost)
- `citations` (message, chunk, sentence range, cited_text, n)
- `retrieval_hits` (message, chunk, rank, vector/keyword/fused/rerank scores)
- `feedback`
- `test_sets`, `test_cases`: question; gold = document + quote, **so a gold item survives re-chunking**; expected answer notes; `unanswerable` flag; source = written / generated.
- `eval_runs`, `eval_results`

Every foreign key to a parent that is deleted in bulk gets an index that starts with that column (Swak's guard test).

## Stages (one PR each, stop for review after each)

1. **Setup** (branch `stage-1-setup`):
   - Clone the repo.
   - Port the app factory, DB, auth, recovery code, `create-owner`, Settings, limits and ledger.
   - Library card look: CSS tokens light + dark, self-hosted serif headings + sans body, contrast tests.
   - A drawn SVG logo (a dagger † footnote mark on a catalogue card) plus icons.
   - Home page, `AGENTS.md` + `CLAUDE.md`, `docs/PLAN.md` (this plan plus "Where the Build Differs"), README, tests.
2. **Documents:**
   - Upload PDF/DOCX/TXT/MD and paste text. Page-aware parsing with limits: per file, per user count and total words.
   - Library list, a document page (text by page), rename and delete.
   - **Try Demo** starts here: demo visitor with fictional sample documents, all labelled Sample. The samples are a staff handbook PDF (made once by `docs/make_samples.py`), a product manual DOCX and a few Markdown notes.
3. **Chunking & Embeddings:**
   - Chunkers, the `Embedder` interface (Voyage + Practice), chunk sets, a background indexing job with progress, Voyage costs in the ledger and caps.
   - `flask --app page_turner try-voyage`.
   - The demo comes pre-indexed with the practice embedder.
4. **Retrieval + Find Passages:** vector, BM25, hybrid RRF, rerank, score floor. The Find Passages page shows ranked passages with every score. The demo gets sample searches.
5. **Chat with Citations:**
   - Chats and scope, follow-up query rewrite, `search_result` citations, SSE streaming, citation tags, abstain rule, injection-safe prompt.
   - Per-user daily question limits plus the site cap, feedback thumbs, `try-claude`.
   - Demo chats come from real retrieval plus a scripted FakeClaude, labelled Sample. The demo also gets a few real Claude questions a day when a key is set.
6. **Source Viewer + Collections:**
   - A citation opens the document at the highlighted sentences, on the right page. "Open original PDF at page N" uses the browser viewer with `#page=N`.
   - "Why this passage" panel with all scores.
   - Collections (many-to-many) and a chat scope picker.
7. **Retrieval Lab:**
   - Compare up to 3 settings side by side on one question: search mode, chunk set, top-k, rerank on/off. It shows overlap, timings and cost.
   - Build an alternate chunk set (embedding cost shown first, limited per day).
8. **Evaluation Suite:**
   - Test sets per collection, cases written by hand or generated by Claude from random chunks (structured output). Generated cases are reviewed before they are kept.
   - **Retrieval runs** (free, no Claude): hit@k / recall@k, MRR, nDCG@k for each setting, with a comparison table.
   - **Answer runs** (Claude + judge at low effort):
     - citation accuracy: does a cited passage contain the gold quote?
     - groundedness: does every sentence have a citation, and does the judge confirm the citation supports it?
     - correct abstention on unanswerable cases
     - correctness against the expected notes, judged against a rubric
   - Cost estimate before each run, run history, compare two runs, drill-down per question.
   - Admin overview: Swak's Quality Lab Runs/Problems for Claude calls.
   - Charts follow the dataviz skill and its validator.
   - The demo gets a sample test set plus two sample runs, so comparisons show a difference.
9. **Sharing & Export:**
   - Export a chat with its sources as Markdown, Word or PDF.
   - Read-only share link (HMAC token, revocable). It shows only the chat and the cited passages, never the whole documents.
   - Demo samples for both.
10. **Go-live prep:**
    - `render.yaml` with `upgrade-db` before gunicorn: one gthread worker, which keeps SSE working.
    - `docs/DEPLOY.md` in simple English: Neon + Render Blueprint `page-turner`, `create-owner` from the PC, keys.
    - README with every feature and screenshots (`docs/take_screenshots.py`).
    - The test that every demo page shows an example.

Rules for every stage:
- Add sample data for each new feature in the same PR.
- Retake the changed README screenshots.
- Title Case headings, sentence-case buttons, toasts for messages, no emoji, phone view checked at 390px and 320px.

## Verification (each stage)

- `pytest` (SQLite). The suite runs with no keys, using FakeClaude and the PracticeEmbedder. The pipeline gets unit tests:
  - chunk offsets rebuild the source text
  - BM25/RRF give known rankings
  - citation mapping returns the right chunk and sentences
  - metrics (recall@k, MRR, nDCG) are checked against hand-worked examples
- Run the app with `flask --app page_turner run --port 5018 --debug` and walk through the stage's pages as the demo and as a new user. Check the stream, the citation click → highlight, and the phone width.
- Real services, as the user's steps (paid, only with their OK):
  - put `VOYAGE_API_KEY` in `.env`, then run `try-voyage`
  - run `ant auth login` or set `ANTHROPIC_API_KEY`, then `try-claude --case handbook` (a few cents)
  - after stage 8, run one answer eval on the demo test set
- Not covered: PostgreSQL runs (the user can run the suite on an empty Neon branch), and the real Voyage/Claude calls until the user adds keys.


## Progress

- [x] Stage 1: Setup (PR #1)
- [x] Stage 2: Documents + Try Demo (PR #2)
- [x] Stage 3: Chunking & Embeddings (PR #3)
- [x] Stage 4: Retrieval + Find Passages (PR #4)
- [x] Stage 5: Chat with Citations (PR #5)
- [x] Stage 6: Source Viewer + Collections
- [x] Stage 7: Retrieval Lab
- [x] Stage 8: Evaluation Suite
- [x] Stage 9: Sharing & Export
- [x] Stage 10: Go-live prep

Stages 6 to 10 came in one pull request (the owner's choice), with one commit per stage.

## Where the Build Differs

From the plan approved on 2026-12-03:

- **Fonts:** headings are Source Serif 4 (copied from Akda), text is Inter, and citation tags are JetBrains Mono (a typed catalogue card); all were already in the owner's other projects, so nothing was downloaded.
- **Try Demo** came in stage 2, as planned: the visitor is Lia Reyes, new at Sinag Solar (made up). The README pictures are of a fresh demo.
- **The ledger** has `service` (claude or voyage) and `what` columns from the start, so stage 3's Voyage costs count against the same daily cap.
- **The sidebar** got its own lighter brass (`--sidebar-edge`): the page brass was only 2.85:1 on the green.
- **PDF paragraphs** come from pypdf's *layout* mode, which keeps a blank line between paragraphs (plain mode lost them when a paragraph's last line was full). Layout mode sets columns side by side, so a page where many lines have a wide gap (`parsing.in_columns`) is read the plain way. A PDF keeps its blank pages, so page numbers match the file.
- **Pages:** a PDF has its real pages; a Word file splits only at page breaks it was given; Markdown and text only at form feeds. Headings are kept as Markdown `#` lines (a PDF's are guessed: short, title-like lines), so stage 3 can cut passages along them. A PDF's opening heading becomes its `#` title.
- **The originals are kept** in `document_files` (a BLOB), for "Open the PDF" (inline, so `#page=N` works later) and "Download the original". Room per account: 40 documents, 400,000 words, 40 MB (demo: 12, 60,000, 10 MB).
- **The demo's samples** are real files run through the real parser: a 4-page PDF printed by Edge with a header and a "Page N of M" footer (to test the furniture removal), a Word file with headings, lists, two tables and page breaks, and two Markdown files. `docs/make_samples.py` makes the PDF and Word file.
- **Voyage models (stage 3):** the voyage-4 family had replaced voyage-3.5 by build time: `voyage-4` ($0.06 per million tokens, the default), `voyage-4-lite` ($0.02) and `voyage-4-large` ($0.12), all 1,024 numbers a vector by default; rerank-2.5 ($0.05) and rerank-2.5-lite ($0.02) are priced for stage 4. Prices from docs.voyageai.com/docs/pricing; the ledger counts list price even though each account's first 200M tokens are free. The model is set by `VOYAGE_MODEL` (not an admin page), and each person can rebuild their index with another model on the Search Index page.
- **No `chunk_sentences` table:** sentences are found again from a passage's text when needed (`sentences.spans`, simple rules, no model). It is cheap and always matches the text; stage 5 stores each citation's own character range, so a later change to the rules can't move an old citation.
- **The sentence-window strategy** is called `sentence`: whole sentences packed up to the size, with the last sentences repeated as overlap; it never crosses a heading.
- **Each user has one main index** in stage 3 (Library > Search Index), which every new document joins. Changing its settings rebuilds it (6 times a day with Voyage, 30 with the practice embedder); stage 7 adds other indexes to compare side by side.
- **What is embedded** is `title / heading path` + a blank line + the passage (contextual headers), not the bare passage. A PDF's headings are all one level (no font sizes are read), so its heading path is one heading.
- **Tokens** are estimated by `chunking.approx_tokens` (words and marks, long words twice) for sizes and cost estimates; the money uses Voyage's own count. `voyageai.count_tokens` was not used: it downloads a tokenizer.
- **Search reads the index from memory** (stage 4): `retrieval.index_data` loads a chunk set's vectors into one numpy matrix, and its BM25 word lists, and keeps the last 4 indexes; it loads again when the passages, their vectors or a document's title change. Fine for about 5,000 passages a user; pgvector stays a later option.
- **BM25 counts** the document's title and the heading path with the passage's words, like the embedding does. Words are lowercased and given a rough root (`embeddings.stem`).
- **Question words are stop words** ("how", "many", "do", "I", "get"...), in BM25 and in the practice embedder too, so "How many vacation days do I get?" no longer matched the FAQ's "How much can I save?" by its wording. Practice indexes made before this still work (the question just has fewer features).
- **The weak-match floor** is a cosine: 0.18 for the practice embedder, set from the demo (questions the samples answer scored 0.23 to 0.71; unrelated ones 0.13 to 0.16), and 0.35 for Voyage, a starting guess until real Voyage searches are measured (stage 8). Words search has no cosine, so there the best passage must hold at least half the question's words.
- **Reranking** reads the top 20. Voyage's model is set by `VOYAGE_RERANK_MODEL` (default `rerank-2.5`). Without a key (and in the demo) a practice reranker scores 0.7 x the share of the question's words a passage has + 0.3 x the share of its word pairs.
- **Find Passages is a GET form**, so a search has its own address. Searches that call Voyage are limited to 200 a day per account (100 for a demo) besides the daily money cap; words search and the practice embedder are free and unlimited. The filter is one document or all (collections come in stage 6).
- **Chats (stage 5)** are `chats` + `chat_documents` (the ticked documents, for scope "chosen"; collections come in stage 6) and `messages`, one row per question and per answer. An answer row keeps the settings it used (mode, k, rerank, index), the search it ran (`search_query`), its state (`waiting` -> `answering` -> `done`/`failed`), and its model, tokens, cost and time. **Feedback is a column** on the answer (1, -1 or empty), not a table. `citations` keep each cited range's own character offsets in the document's full text; `retrieval_hits` keep every score of each passage searched (the "why" panel of stage 6 reads them).
- **Streaming** is Server-Sent Events: asking saves a `waiting` answer, and the page's EventSource opens `/chats/<id>/answers/<a>/stream`. The stream's generator runs after the request's database session has closed, so it opens its own (`db.new_session`). Words are sent as Claude writes them; at the end the finished card (the same template as a page load) replaces the live one. An answer left `waiting` or `answering` for 3 minutes is marked failed, with "Ask again". Without JavaScript, the form answers before the page loads. Only one answer at a time per chat.
- **Citations** use `search_result` blocks (one text block per sentence, `sentences.spans`) in the user turn; earlier turns go back as plain text (at most 3 pairs), as citations aren't allowed in user turns. A citation's `start_block_index`/`end_block_index` map back to sentence offsets. Citation numbers count passages, not sentences: every sentence from the same passage shares its tag.
- **The follow-up rewrite** is a structured-output call (`SearchQuery`, effort low) made only when the chat has earlier turns; on any error the plain question is searched. Practice mode can't rewrite, so it adds the last question to the search when the new one leans on it ("it", "they", "and", "what about"...) or has one word or fewer.
- **Abstaining** happens twice: a weak search (stage 4's floor) answers "The documents don't say." with no Claude call; and an answer from Claude that starts with those words and has no citations counts as abstained too.
- **The practice answer is extractive**: it quotes the 1 to 3 sentences of the found passages that share the most words with the question, with real citation objects, so the whole chain (citations, offsets, sources) runs offline.
- **Sample chats** run the real `answers.run` (rewrite, search, citations) with a scripted `FakeClaude(answers=...)`: each sample sentence names the words it cites, and the real code finds them in the passages found. `Message.sample` marks those answers "Sample answer, written for the demo", so a live question asked in a sample chat isn't labelled as a sample.
- **The model and the chat effort** (low, medium, high; default medium) are the admin's, in Settings > Plan and Usage. Sources link to the document page at the cited page; stage 6's source viewer will mark the words.
- **The upload box** is the whole drop area: with JavaScript it takes dropped files and lists the chosen names; without it, the browser's own file button shows.
- **The source viewer (stage 6)** finds the cited words by their character places in the document's full text, not by passage, so it still works after the index is cut again. It opens the document at those words (`#cited`), marks them, and shows the passage's scores ("Why This Passage"); a PDF also gets "Open the PDF at page N". The thumbs (feedback) are saved but not used by the Evaluation Suite: it measures against test sets only.
- **Collections** are many-to-many (`collections`, `collection_documents`). A chat about a collection reads the collection's documents at each question, so a document added later is searched too; if the collection is deleted, the chat says so. Find Passages, the Lab and test sets can be limited to a collection.
- **The Lab (stage 7)** compares up to 3 columns. Indexes cut differently can't share passage ids, so two hits are "the same" when they are in the same document and overlap by at least half of the shorter (`lab.same_place`); the gold rule of stage 8 is the same. Lab indexes: 3 per account (the demo 2: "Small windows" comes ready). Every new document joins every index.
- **Gold (stage 8)** is kept as quotes plus their character places (`test_cases.spans`), found when the case is saved; a quote that isn't in the document is refused. Generated questions are drafts until kept; a quote Claude didn't copy exactly is dropped, not kept as a wrong gold.
- **nDCG** gives each passage a gain of the golds it covers that no passage above covered, divided by log2(rank + 1); the ideal is one new gold at each of the first ranks, and the score is capped at 1 (so one passage holding two golds is perfect).
- **Answer runs** don't use the chat's history or rewrite: each question is asked alone. The judge is called only when there is an answer; a weak search or an abstained answer is graded by rule (2 points for an unanswerable question, 0 otherwise). Practice mode judges by shared words (60% of a claim's words in its cited words = supported).
- **Run limits:** 3 answer runs and 30 search runs a day per account (the admin isn't held, only by the money cap), one run at a time, the newest 40 runs kept. The demo can't start a run that pays Claude. A run's thread that stops for 10 minutes is marked failed.
- **The run comparison chart** is grouped horizontal bars drawn as inline SVG (no chart library, no inline style or script: the CSP forbids them). Its two colours were checked with the dataviz validator for light and dark (#2f6fb0 / #c0862a, #5598d8 / #c98d2c); each bar also has its letter, a hover title and a table view.
- **The Admin overview** replaces Swak's Quality Lab: today's spending by service and kind of work, the last 7 days, answers this week, the latest failures (time and error only, never the question) and the latest test runs.
- **PDF export (stage 9)** is a print page ("Print or save as PDF"), not a PDF file made on the server: no PDF library is needed and the browser's PDF keeps the page's look. Markdown and Word are files.
- **Share links** sign the chat's id and a random nonce (`tokens.py`, from Swak, purpose "share"). Stopping clears the nonce; sharing again makes a new one, so a stopped link never comes back. The shared page sends `X-Robots-Tag: noindex`, `Referrer-Policy: no-referrer` and `Cache-Control: no-store`.
- **Going live (stage 10):** `render.yaml` runs `upgrade-db`, then gunicorn with one gthread worker and 8 threads (streams and background work share one process). `docs/DEPLOY.md` has the steps.
- **The name (2026-12-08):** the app was renamed from Footnote to Page Turner after stage 10: the package is `page_turner`, the cookie `page_turner_session`, the local database `page_turner.sqlite` and the Render service `page-turner`. The logo changed the same day, in its own PR: the owner's drawing of an open book under a mint speech bubble, with one highlighted line (the passage an answer comes from), used as given. It replaced the catalogue card with a dagger.
- **PDFs drawn word by word (2026-12-08):** Google Docs draws each word of a PDF on its own, and pypdf's plain mode then gives one word per line. A form's label and answer looked like two columns, so its page was read the plain way and every capitalised word became a heading. Now plain mode is used for columns only when it keeps whole lines; a short line that finishes a full line is not a heading; and on a page where most lines look like headings (a form), only the first line can be one. A document added before the fix keeps its old text until it is added again.
- **The Lab moved into Settings (2026-12-09):** the sidebar's Lab link is gone; the Settings menu has a "Lab" group (Indexes, Compare, Test Sets, Runs) and those pages are drawn beside it, at their old `/lab/...` addresses. Library > Search Index and Lab > Indexes showed the same main index, so they are one page now, Settings > Indexes (`/library/index` redirects there). Find Passages stays in the sidebar: it is the everyday search, Compare the Lab's.
- **Chat and Find Passages linked, not merged (2026-12-10):** one page would mix cited answers (Claude, counted, saved) with passage lists (free, one-off). Find Passages has **Ask Claude about this** (New Chat filled in from `q`, `doc`, `mode`, `k`, `rerank`; nothing asked until Ask); an answer has **See all passages** (`chats.find_link`: the searched words, the chat's scope, the answer's settings). A chat of chosen documents passes them as `doc=4,7`, which `collections.parse_scope(..., many=True)` reads; Find Passages then shows "N chosen documents" in its In list.
- **No Danger Zone page (2026-12-09):** deleting the account is the last card on Settings > Account, in red, after Log Out; the menu lost its Danger Zone entry and `/settings/danger` redirects to the card. The demo doesn't show it (it can't delete itself, and Leave the Demo already says it goes after 24 hours).
