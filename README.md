# Footnote

*Every answer, with its source.*

Footnote is a website where you chat with your documents. You upload files. You ask a question. Footnote finds the parts of your files that answer it. Claude writes the answer from those parts only, and every sentence shows where it came from.

![The log in page](docs/screenshots/login.png)

## What I Am Learning

| Skill | What it means here |
|---|---|
| Embeddings | Each passage becomes a list of numbers. Passages with close numbers have close meanings. |
| RAG | "Retrieval-augmented generation": find the right passages first, then let Claude answer from them. |
| Retrieval | Ways to find passages: by meaning (vectors), by words (BM25), or both together. |
| Evaluations | Tests with known answers, to measure how good the search and the answers are. |

## How Far It Is

Footnote is built in 10 stages. Each stage is one pull request. The plan is in [docs/PLAN.md](docs/PLAN.md).

| Stage | What it adds | Done |
|---|---|---|
| 1 | Setup: accounts, settings, the look | Yes |
| 2 | Documents and Try the demo | Yes |
| 3 | Chunking and embeddings | |
| 4 | Retrieval and Find Passages | |
| 5 | Chat with citations | |
| 6 | Source viewer and collections | |
| 7 | Retrieval Lab | |
| 8 | Evaluation Suite | |
| 9 | Sharing and export | |
| 10 | Going live | |

## Pictures

**Home.** Three steps: add documents, ask a question, check the sources.

![Home](docs/screenshots/home.png)

**Library.** Your documents, as cards in a card catalogue. The demo comes with four sample documents.

![The Library](docs/screenshots/library.png)

**A document.** The text, page by page, as Footnote reads it. A PDF opens in the browser; other files download as they were.

![A document](docs/screenshots/document.png)

**Add a document.** Upload up to 10 files at a time (PDF, Word, Markdown or text), or paste text.

![Add a document](docs/screenshots/document-new.png)

**Dark mode.** Choose Light, Dark or Device in Settings.

![The Library in dark mode](docs/screenshots/library-dark.png)

**Settings.** Your account, your preferences, how many questions you have left today, and deleting your account.

![Settings, Plan and Usage](docs/screenshots/settings.png)

**On a phone.** The menu opens from a button at the top.

<img src="docs/screenshots/phone-library.png" alt="The Library on a phone" width="320"> <img src="docs/screenshots/phone-document.png" alt="A document on a phone" width="320">

## Documents

- Footnote reads **PDF**, **Word (.docx)**, **Markdown** and **text** files, up to 5 MB each. You can also paste text.
- It keeps the **pages** of a PDF, so an answer can say "p. 4". It drops lines that repeat on every page, like "Page 2 of 8".
- It keeps the **shape**: headings, lists and table rows. Later, passages are cut along the headings.
- A scanned PDF is a picture, with no text to read. Footnote says so and asks for the Word file or the text.
- Each account can keep 40 documents and 400,000 words.

## Try the Demo

Click **Try the demo** on the log in page. You become Lia Reyes, new at **Sinag Solar**, a made-up solar company. Your library already has its staff handbook (a PDF), a battery manual (a Word file), a customer FAQ and meeting notes. Everything in it is made up and marked **Sample**. The demo is yours alone and is deleted after 24 hours.

## Accounts

- Anyone can make an account. You get a **recovery code** once. Keep it: it is the only way to set a new password.
- Each account has a few questions a day, and the whole site has a daily money limit.
- The owner makes the admin account on the computer: `flask --app footnote create-owner <name>`.
- With no Claude key, Footnote runs in **practice mode**. It is free and every page says so.

## Run It On Your Computer

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\flask --app footnote upgrade-db
.venv\Scripts\flask --app footnote run --debug --port 5018
```

Then open http://127.0.0.1:5018.

## Tools

| Tool | What it does |
|---|---|
| Python and Flask | The website |
| SQLAlchemy and Alembic | The database and its changes (SQLite on the computer, PostgreSQL live) |
| Claude (Anthropic API) | Writes the answers, with citations |
| Voyage AI | Embeddings (from stage 3) |
| pypdf and python-docx | Read PDF and Word files |
| pytest | The tests (97 of them). They never use the internet. |
| Playwright | Takes the pictures for this page |
