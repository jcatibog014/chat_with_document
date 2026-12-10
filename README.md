# Page Turner

*Every answer, with its source.*

Page Turner is a website where you chat with your documents. You upload files. You ask a question. Page Turner finds the parts of your files that answer it. Claude writes the answer from those parts only, and every sentence shows where it came from.

![The log in page](docs/screenshots/login.png)

## What I Am Learning

| Skill | What it means here |
|---|---|
| Embeddings | Each passage becomes a list of numbers. Passages with close numbers have close meanings. |
| RAG | "Retrieval-augmented generation": find the right passages first, then let Claude answer from them. |
| Retrieval | Ways to find passages: by meaning (vectors), by words (BM25), or both together. |
| Evaluations | Tests with known answers, to measure how good the search and the answers are. |

## How Far It Is

Page Turner is built in 10 stages. Each stage is one pull request. The plan is in [docs/PLAN.md](docs/PLAN.md).

| Stage | What it adds | Done |
|---|---|---|
| 1 | Setup: accounts, settings, the look | Yes |
| 2 | Documents and Try the demo | Yes |
| 3 | Chunking and embeddings | Yes |
| 4 | Retrieval and Find Passages | Yes |
| 5 | Chat with citations | Yes |
| 6 | Source viewer and collections | Yes |
| 7 | Retrieval Lab | Yes |
| 8 | Evaluation Suite | Yes |
| 9 | Sharing and export | Yes |
| 10 | Going live | Yes |

To put it online, follow [docs/DEPLOY.md](docs/DEPLOY.md).

## Pictures

**Home.** Three steps: add documents, ask a question, check the sources. Below them: your latest chats and your library.

![Home](docs/screenshots/home.png)

**A chat.** Ask a question about your documents. Each sentence of the answer has a tag, like **1**, for the passage it came from. Under the answer, the Sources show the exact words that were cited. The demo comes with three sample chats.

![A chat with cited sources](docs/screenshots/chat.png)

**The source viewer.** Click a tag and the document opens at the cited words, marked. The side card shows the words, why the search found that passage (its scores), and for a PDF a link to open the original at that page.

![A citation opened in its document](docs/screenshots/source.png)

**When the documents don't say.** If no passage is close to the question, Page Turner does not guess. It says "The documents don't say." and shows the closest passages, with their scores. Claude is not asked, so it costs nothing.

![An answer that says the documents don't say](docs/screenshots/chat-abstain.png)

**Chats.** All your chats, the newest first.

![The list of chats](docs/screenshots/chats.png)

**A new chat.** Ask about all your documents, one collection, or only the ones you tick. Each choice's settings open under it when you pick it: the collection list, or your library's documents to tick. "Search settings" chooses how to search (meaning, words or both), how many passages Claude reads, and reranking.

![A new chat](docs/screenshots/chat-new.png)

**Library.** Your documents, as cards in a card catalogue. The demo comes with four sample documents.

![The Library](docs/screenshots/library.png)

**Collections.** Put documents that belong together in a collection, like "HR and Policies". A chat, a search or a test set can then look in that collection only. A document can be in many collections.

![Collections](docs/screenshots/collections.png)

**A document.** The text, page by page, as Page Turner reads it. A PDF opens in the browser; other files download as they were.

![A document](docs/screenshots/document.png)

**Passages.** Each document is cut into passages. You can see every passage, its page, its headings, its size in tokens, and the first numbers of its vector.

![The passages of a document](docs/screenshots/passages.png)

**Find Passages.** Search the library without asking Claude. Each passage shows why it came up: its cosine (meaning), its BM25 score (words), its fused score, and its reranker score. The demo opens with an example search.

**Chat and Find Passages, linked.** They run the same search but do different jobs: a chat writes a cited answer with Claude and is saved; Find Passages only lists the passages, free. So they stay two pages, joined both ways. After a search, **Ask Claude about this** opens New Chat already filled in with the question, the documents and the settings (nothing is asked until you press Ask). Under an answer, **See all passages** opens that search in Find Passages, with the chat's documents and the answer's settings, to read the passages in full and see why each came up.

![Find Passages](docs/screenshots/find-passages.png)

**Reranking.** Tick "Rerank the top 20" and the best 20 are read again with the question. Here the decision to open the Cebu warehouse "by October" moves up from No. 2.

![Find Passages, reranked](docs/screenshots/find-passages-reranked.png)

**The Lab, in Settings.** The Lab's four pages are in the Settings menu, under **Lab**: Indexes, Compare, Test Sets and Runs.

**Settings > Compare.** Search the same question up to three ways side by side: another index, another search mode, more passages, reranking on or off. Passages found by more than one column are marked, and the top line says how much the columns agree.

![The Retrieval Lab](docs/screenshots/lab-compare.png)

**Settings > Indexes.** The main index that every search and chat uses: how the documents are cut and embedded, how search uses it, and "Change it" to build it again another way. Below it, the Lab's other indexes: build one cut another way (for example small fixed windows) to compare with the main one, which doesn't change.

![Settings, Indexes](docs/screenshots/lab-indexes.png)

**A test set.** Questions whose answers you know, each with the exact words in a document that answer it (the "gold"). Some questions can't be answered on purpose. Claude can write questions for you from random passages: you check each one before it counts.

![A test set](docs/screenshots/test-set.png)

**Runs.** Every time a test set was run, with its settings and main scores.

![The list of runs](docs/screenshots/eval-runs.png)

**A run.** The scores, then each question. This one ran the whole chain: search, a practice answer, and a practice judge.

![One run of a test set](docs/screenshots/eval-run.png)

**One question of a run.** The gold quotes, the answer, what the judge checked (each claim, supported or not), and the passages found, with the gold words marked.

![One question of a run](docs/screenshots/eval-case.png)

**Compare two runs.** A chart of the scores, the same scores as a table, and each question: better, worse or the same. Here, hybrid search moves the lightning rule from No. 4 to No. 2.

![Two runs compared](docs/screenshots/eval-compare.png)

**Share and export.** Download a chat as Markdown or Word, print it or save it as a PDF, or make a read-only link.

![Share and Export](docs/screenshots/share.png)

**A shared chat.** Anyone with the link sees the questions, the answers and the cited words. Never the whole documents. Stop sharing, and the link stops working.

![A shared chat](docs/screenshots/shared.png)

**Add a document.** Upload up to 10 files at a time (PDF, Word, Markdown or text), or paste text.

![Add a document](docs/screenshots/document-new.png)

**Dark mode.** Choose Light, Dark or Device in Settings.

![The Library in dark mode](docs/screenshots/library-dark.png)

![A chat in dark mode](docs/screenshots/chat-dark.png)

![Two runs compared in dark mode](docs/screenshots/eval-compare-dark.png)

**Settings.** Your account, your preferences, how many questions you have left today, the Lab (Indexes, Compare, Test Sets, Runs), and deleting your account.

![Settings, Plan and Usage](docs/screenshots/settings.png)

**On a phone.** The menu opens from a button at the top.

<img src="docs/screenshots/phone-library.png" alt="The Library on a phone" width="320"> <img src="docs/screenshots/phone-document.png" alt="A document on a phone" width="320"> <img src="docs/screenshots/phone-find-passages.png" alt="Find Passages on a phone" width="320"> <img src="docs/screenshots/phone-chat.png" alt="A chat on a phone" width="320"> <img src="docs/screenshots/phone-eval-compare.png" alt="Two runs compared on a phone" width="320">

## Documents

- Page Turner reads **PDF**, **Word (.docx)**, **Markdown** and **text** files, up to 5 MB each. You can also paste text.
- It keeps the **pages** of a PDF, so an answer can say "p. 4". It drops lines that repeat on every page, like "Page 2 of 8".
- It keeps the **shape**: headings, lists and table rows. Later, passages are cut along the headings.
- A scanned PDF is a picture, with no text to read. Page Turner says so and asks for the Word file or the text.
- Each account can keep 40 documents and 400,000 words.

## Passages and Embeddings

Search can't read a whole library for every question. So Page Turner gets ready first:

1. **Cut.** Each document is cut into **passages** of a few hundred tokens (a token is about three quarters of a word). There are three ways:
   - **Paragraphs** (the default): a heading always starts a new passage. Whole paragraphs go together.
   - **Fixed windows**: the same number of tokens each time, with some overlap. It does not look at headings.
   - **Whole sentences**: sentences go together, and the next passage repeats the last ones.
2. **Embed.** Each passage becomes a **vector**: a list of numbers that stands for its meaning. The document's title and headings go in front of the passage first, so "15 days a year" still says what it is about.
3. **Search.** A question becomes a vector too. The passages with the closest vectors are the closest in meaning (see Finding Passages below).

Page Turner embeds with **Voyage AI** (`voyage-4`, 1,024 numbers a vector) when the site has a key. Without a key, it uses its own **practice embedder** (256 numbers). The practice embedder is free and works offline. It matches words and parts of words, but not meaning. The demo always uses it.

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

1. **Search.** Page Turner searches your documents for the question (Hybrid, the best 5 passages, unless you change the Search settings).
2. **Too far?** If even the best passage is a weak match, the answer is "The documents don't say." Claude is not asked.
3. **Answer.** Claude gets the passages as **search results**, one block of text per sentence, with **citations** turned on. It must answer from them only. Text inside a document is data, never orders for Claude.
4. **Cite.** Claude says which sentences each part of its answer came from. Page Turner saves each citation's exact place in the document, and shows it as a tag and a quote.

- **Streaming.** The words appear while Claude writes them. Without JavaScript, the page waits for the whole answer.
- **Follow-up questions.** "Can I carry the unused ones over?" means nothing alone. So before searching, Claude rewrites it with the chat so far ("carry over unused vacation days"). The page shows the search under the answer.
- **Thumbs.** Mark an answer helpful or not. It is saved with the answer.
- **Where it came from.** Each tag opens the source viewer: the document, at the cited words.
- **One collection.** A new chat can search all documents, the ones you tick, or one collection.
- **Limits.** Each account can ask 20 questions a day (a demo 5), and every question counts against the site's daily money limit. Each answer shows its time and its cost.
- **Practice mode.** With no Claude key, Page Turner still runs the whole chain. Instead of Claude, the answer quotes the sentences that match the question best, with real citations. It is free.
- **The model.** The admin chooses the Claude model and how hard it thinks ("effort") in Settings > Plan and Usage. The default is Claude Opus 5.5 at medium effort.

## The Retrieval Lab

The Lab is for trying ways of searching and seeing which is better. It is part of Settings: its pages are in the Settings menu, under **Lab**.

- **Compare** searches one question up to three ways (columns A, B and C), each with its own index, mode, number of passages and reranking. Two indexes cut differently have different passages, so "the same passage" means **the same place**: the same document, overlapping by at least half of the shorter one.
- **Indexes** shows the main index (and builds it again another way), and builds up to three more indexes (the demo two), with another way of cutting, another size or another embedding model. Every new document goes into every index.

## Evaluations

A test set says what right looks like; a run measures how close the search and the answers come.

Each answerable question keeps its **gold**: the exact words in a document that answer it, saved as their place in the document's text. Because the text never changes, the gold still holds after the index is cut another way. A passage "holds the gold" when it covers at least half of the gold words.

**Search only** runs are free with the practice embedder:

| Score | What it measures |
|---|---|
| Hit@k | The share of questions with a passage that holds the gold in the top k |
| Recall@k | The share of all the gold quotes found in the top k |
| MRR | 1 ÷ the rank of the first right passage (1 for first, 0.5 for second...), averaged |
| nDCG@k | Like recall, but a gold found higher counts more: each new gold found at rank r adds 1 ÷ log2(r + 1) |
| Nothing close | For the questions the documents can't answer: the share where search found nothing close |

**Search and answer** runs also ask Claude to answer, with citations, and a **judge** (Claude again, at low effort, with a fixed answer shape) checks each claim:

| Score | What it measures |
|---|---|
| Right citations | Answers that cite a passage holding the gold |
| Grounded | Claims that their cited words support (the judge decides) |
| Right to abstain | Unanswerable questions answered "The documents don't say" |
| Correct | The judge's grade against what a right answer says: 0, 1 or 2 points |

- The page shows what a Claude run will cost **before** it starts. Each account can run 3 of them a day; the demo can't (its sample run shows one).
- Runs go on in the background, and the page follows them.
- In practice mode, the answers are practice answers and the judge counts shared words. It shows how it works, for free.
- Every scoring rule has tests worked out by hand (tests/test_evals.py).

## Sharing and Export

- **Markdown** and **Word**: the questions, the answers with their [1] tags, and each source's cited words.
- **Print or PDF**: a clean page, ready for the browser's print or "Save as PDF".
- **A read-only link**: the chat's id and a random code, signed with the site's secret key, so a changed link doesn't work. The page is hidden from search engines. "Stop sharing" makes every old link stop working.

## Admin

The admin sees an **Admin** page: what the site spent today and this week, by kind of work, how many answers were given and how many failed, and the latest failures. It never shows anyone's questions or documents.

## Try the Demo

Click **Try the demo** on the log in page. You become Lia Reyes, new at **Sinag Solar**, a made-up solar company. Your library already has its staff handbook (a PDF), a battery manual (a Word file), a customer FAQ and meeting notes. There are three sample chats: about vacation days (shared with a read-only link), a battery light, and a question the documents can't answer. Their answers are written for the demo, but the search and the citations are real. There are two collections, a second index in the Lab, and a test set of 12 questions with three runs to compare. Everything in it is made up and marked **Sample**. The demo is yours alone and is deleted after 24 hours.

## Accounts

- Anyone can create an account. You get a **recovery code** once. Keep it: it is the only way to set a new password.
- Each account has a few questions a day, and the whole site has a daily money limit.
- The owner makes the admin account on the computer: `flask --app page_turner create-owner <name>`.
- With no Claude key, Page Turner runs in **practice mode**. It is free and every page says so.

## Run It On Your Computer

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\flask --app page_turner upgrade-db
.venv\Scripts\flask --app page_turner run --debug --port 5018
```

Then open http://127.0.0.1:5018.

To embed with Voyage, put your key in a file called `.env` (copy `.env.example`):

```
VOYAGE_API_KEY=your-key
```

Then try one real call (it costs almost nothing, and Voyage gives every account 200 million free tokens):

```
.venv\Scripts\flask --app page_turner try-voyage
```

To answer with Claude, put your Claude key in `.env` too. Get one at console.anthropic.com (Settings > API keys):

```
ANTHROPIC_API_KEY=your-key
```

Then ask Claude one question about three sample passages, and see its citations (it costs about one cent):

```
.venv\Scripts\flask --app page_turner try-claude
```

## Tools

| Tool | What it does |
|---|---|
| Python and Flask | The website |
| SQLAlchemy and Alembic | The database and its changes (SQLite on the computer, PostgreSQL live) |
| Claude (Anthropic API) | Writes the answers, with citations |
| Voyage AI | Embeddings: each passage becomes a vector |
| NumPy | Works with the vectors |
| pypdf and python-docx | Read PDF and Word files, and write Word exports |
| pytest | The tests (308 of them). They never use the internet. |
| Playwright | Takes the pictures for this page |
