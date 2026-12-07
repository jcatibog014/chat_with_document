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
| 3 | Chunking and embeddings | Yes |
| 4 | Retrieval and Find Passages | Yes |
| 5 | Chat with citations | Yes |
| 6 | Source viewer and collections | |
| 7 | Retrieval Lab | |
| 8 | Evaluation Suite | |
| 9 | Sharing and export | |
| 10 | Going live | |

## Pictures

**Home.** Three steps: add documents, ask a question, check the sources. Below them: your latest chats and your library.

![Home](docs/screenshots/home.png)

**A chat.** Ask a question about your documents. Each sentence of the answer has a tag, like **1**, for the passage it came from. Under the answer, the Sources show the exact words that were cited. The demo comes with three sample chats.

![A chat with cited sources](docs/screenshots/chat.png)

**When the documents don't say.** If no passage is close to the question, Footnote does not guess. It says "The documents don't say." and shows the closest passages, with their scores. Claude is not asked, so it costs nothing.

![An answer that says the documents don't say](docs/screenshots/chat-abstain.png)

**Chats.** All your chats, the newest first.

![The list of chats](docs/screenshots/chats.png)

**A new chat.** Ask about all your documents, or only the ones you tick. "Search settings" chooses how to search (meaning, words or both), how many passages Claude reads, and reranking.

![A new chat](docs/screenshots/chat-new.png)

**Library.** Your documents, as cards in a card catalogue. The demo comes with four sample documents.

![The Library](docs/screenshots/library.png)

**A document.** The text, page by page, as Footnote reads it. A PDF opens in the browser; other files download as they were.

![A document](docs/screenshots/document.png)

**Passages.** Each document is cut into passages. You can see every passage, its page, its headings, its size in tokens, and the first numbers of its vector.

![The passages of a document](docs/screenshots/passages.png)

**Search Index.** How the documents are cut and embedded. You can build the index again another way and compare.

![The Search Index](docs/screenshots/search-index.png)

**Find Passages.** Search the library without asking Claude. Each passage shows why it came up: its cosine (meaning), its BM25 score (words), its fused score, and its reranker score. The demo opens with an example search.

![Find Passages](docs/screenshots/find-passages.png)

**Reranking.** Tick "Rerank the top 20" and the best 20 are read again with the question. Here the decision to open the Cebu warehouse "by October" moves up from No. 2.

![Find Passages, reranked](docs/screenshots/find-passages-reranked.png)

**Add a document.** Upload up to 10 files at a time (PDF, Word, Markdown or text), or paste text.

![Add a document](docs/screenshots/document-new.png)

**Dark mode.** Choose Light, Dark or Device in Settings.

![The Library in dark mode](docs/screenshots/library-dark.png)

![A chat in dark mode](docs/screenshots/chat-dark.png)

**Settings.** Your account, your preferences, how many questions you have left today, and deleting your account.

![Settings, Plan and Usage](docs/screenshots/settings.png)

**On a phone.** The menu opens from a button at the top.

<img src="docs/screenshots/phone-library.png" alt="The Library on a phone" width="320"> <img src="docs/screenshots/phone-document.png" alt="A document on a phone" width="320"> <img src="docs/screenshots/phone-find-passages.png" alt="Find Passages on a phone" width="320"> <img src="docs/screenshots/phone-chat.png" alt="A chat on a phone" width="320">

## Documents

- Footnote reads **PDF**, **Word (.docx)**, **Markdown** and **text** files, up to 5 MB each. You can also paste text.
- It keeps the **pages** of a PDF, so an answer can say "p. 4". It drops lines that repeat on every page, like "Page 2 of 8".
- It keeps the **shape**: headings, lists and table rows. Later, passages are cut along the headings.
- A scanned PDF is a picture, with no text to read. Footnote says so and asks for the Word file or the text.
- Each account can keep 40 documents and 400,000 words.

## Passages and Embeddings

Search can't read a whole library for every question. So Footnote gets ready first:

1. **Cut.** Each document is cut into **passages** of a few hundred tokens (a token is about three quarters of a word). There are three ways:
   - **Paragraphs** (the default): a heading always starts a new passage. Whole paragraphs go together.
   - **Fixed windows**: the same number of tokens each time, with some overlap. It does not look at headings.
   - **Whole sentences**: sentences go together, and the next passage repeats the last ones.
2. **Embed.** Each passage becomes a **vector**: a list of numbers that stands for its meaning. The document's title and headings go in front of the passage first, so "15 days a year" still says what it is about.
3. **Search.** A question becomes a vector too. The passages with the closest vectors are the closest in meaning (see Finding Passages below).

Footnote embeds with **Voyage AI** (`voyage-4`, 1,024 numbers a vector) when the site has a key. Without a key, it uses its own **practice embedder** (256 numbers). The practice embedder is free and works offline. It matches words and parts of words, but not meaning. The demo always uses it.

Embedding runs in the background, with a progress bar. It counts against the site's daily money limit. If the limit stops it, the rest waits for the next day.

## Finding Passages

**Find Passages** searches in three ways:

| Search by | How it works | Good at |
|---|---|---|
| **Meaning** | The question becomes a vector. Each passage gets the **cosine** of its vector and the question's (1 = the same direction). | Questions worded unlike the document (with Voyage) |
| **Words** | **BM25**, written by hand: a passage scores for each question word it has. Rare words count more, and a word counts more in a short passage. | Names, numbers and exact terms |
| **Hybrid** (the default) | **Reciprocal Rank Fusion**: each list gives a passage 1 ÷ (60 + its rank), and the two are added. A passage high on both lists wins. | Most questions |

- **Reranking** (optional) reads the best 20 again, each one together with the question, and puts them in a new order. With a Voyage key it uses Voyage's `rerank-2.5`. Without one, a free practice reranker counts how many of the question's words, and word pairs, each passage has.
- **Weak matches.** If even the closest passage is far from the question (a cosine under 0.18 with the practice embedder, 0.35 with Voyage), the page says so: "The documents may not say." The chat uses this to refuse to guess.
- Common words and question words ("the", "how", "do", "I") are skipped, so "How many vacation days do I get?" searches for *vacation* and *days*.
- With Voyage, a search costs a tiny amount and counts against the site's daily money limit. Each account can run 200 such searches a day (the demo 100). Words search is always free.

## Chatting With Your Documents

This is RAG: find the passages first, then let Claude answer from them.

1. **Search.** Footnote searches your documents for the question (Hybrid, the best 5 passages, unless you change the Search settings).
2. **Too far?** If even the best passage is a weak match, the answer is "The documents don't say." Claude is not asked.
3. **Answer.** Claude gets the passages as **search results**, one block of text per sentence, with **citations** turned on. It must answer from them only. Text inside a document is data, never orders for Claude.
4. **Cite.** Claude says which sentences each part of its answer came from. Footnote saves each citation's exact place in the document, and shows it as a tag and a quote.

- **Streaming.** The words appear while Claude writes them. Without JavaScript, the page waits for the whole answer.
- **Follow-up questions.** "Can I carry the unused ones over?" means nothing alone. So before searching, Claude rewrites it with the chat so far ("carry over unused vacation days"). The page shows the search under the answer.
- **Thumbs.** Mark an answer helpful or not. Stage 8 will use this.
- **Limits.** Each account can ask 20 questions a day (a demo 5), and every question counts against the site's daily money limit. Each answer shows its time and its cost.
- **Practice mode.** With no Claude key, Footnote still runs the whole chain. Instead of Claude, the answer quotes the sentences that match the question best, with real citations. It is free.
- **The model.** The admin chooses the Claude model and how hard it thinks ("effort") in Settings > Plan and Usage. The default is Claude Opus 5.5 at medium effort.

## Try the Demo

Click **Try the demo** on the log in page. You become Lia Reyes, new at **Sinag Solar**, a made-up solar company. Your library already has its staff handbook (a PDF), a battery manual (a Word file), a customer FAQ and meeting notes. There are three sample chats: about vacation days, a battery light, and a question the documents can't answer. Their answers are written for the demo, but the search and the citations are real. Everything in it is made up and marked **Sample**. The demo is yours alone and is deleted after 24 hours.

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

To embed with Voyage, put your key in a file called `.env` (copy `.env.example`):

```
VOYAGE_API_KEY=your-key
```

Then try one real call (it costs almost nothing, and Voyage gives every account 200 million free tokens):

```
.venv\Scripts\flask --app footnote try-voyage
```

To answer with Claude, put your Claude key in `.env` too. Get one at console.anthropic.com (Settings > API keys):

```
ANTHROPIC_API_KEY=your-key
```

Then ask Claude one question about three sample passages, and see its citations (it costs about one cent):

```
.venv\Scripts\flask --app footnote try-claude
```

## Tools

| Tool | What it does |
|---|---|
| Python and Flask | The website |
| SQLAlchemy and Alembic | The database and its changes (SQLite on the computer, PostgreSQL live) |
| Claude (Anthropic API) | Writes the answers, with citations |
| Voyage AI | Embeddings: each passage becomes a vector |
| NumPy | Works with the vectors |
| pypdf and python-docx | Read PDF and Word files |
| pytest | The tests (237 of them). They never use the internet. |
| Playwright | Takes the pictures for this page |
