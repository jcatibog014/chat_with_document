# Put Page Turner on the Internet

Page Turner runs on **Render** (the web server) and **Neon** (the PostgreSQL database). Both have free plans. Claude needs an **Anthropic API key**, and embeddings need a **Voyage AI key**. Both are paid by use, and both are optional: without them, Page Turner runs in free practice mode. You need about 30 minutes.

Never paste a password, an API key or a connection string into a chat, an issue or a commit. Keep them only in Render and on your PC.

## Part 1: The Keys

**Claude** (writes the answers):

1. Go to https://platform.claude.com and log in.
2. Open **Billing** and add a little credit (for example $5). One answer with Claude Opus 5.5 costs about 2 to 5 cents. An answer test of 12 questions costs about 45 cents (the page shows the cost before it starts).
3. Open **API keys** and click **Create key**. Name it `page-turner`. Copy the key (it starts with `sk-ant-`). You see it only once.

**Voyage AI** (embeddings: turns passages into vectors):

1. Go to https://dashboard.voyageai.com and sign up.
2. Open **API keys** and click **Create new secret key**. Copy it.
3. Every account gets 200 million free tokens for `voyage-4`. A library of 40 documents is far less than that.

On your PC, make a file called `.env` in the project folder (copy `.env.example`) and put the keys after `ANTHROPIC_API_KEY=` and `VOYAGE_API_KEY=`. Git never uploads `.env`.

Try them on your PC first. Each makes ONE real call (Voyage: almost nothing; Claude: about one cent) and prints what happened. Press Enter after each line:

```
cd C:\Users\USER\Documents\Workspace\chat_with_document
```

```
.venv\Scripts\flask --app page_turner try-voyage
```

```
.venv\Scripts\flask --app page_turner try-claude
```

You should see the tokens and the cost, and Claude's answer with its citations.

## Part 2: The Database (Neon)

1. Go to https://neon.tech and log in.
2. Click **New Project**. Name: `page-turner`. Region: **AWS Asia Pacific (Singapore)** (close to Render's Singapore servers).
3. Open **Connection Details**. Choose **Pooled connection**. Copy the connection string. It starts with `postgresql://`.

## Part 3: The Web Server (Render)

1. Go to https://render.com and log in with GitHub.
2. Click **New** and then **Blueprint**.
3. Choose the repo **jcatibog014/chat_with_document**. Render reads `render.yaml`.
4. Render asks for the values marked "sync: false":
   - `DATABASE_URL`: paste Neon's connection string from Part 2.
   - `ANTHROPIC_API_KEY`: paste your Claude key from Part 1 (or leave it empty for practice answers).
   - `VOYAGE_API_KEY`: paste your Voyage key from Part 1 (or leave it empty for the practice embedder).
   - `BASE_URL`: leave empty for now.
5. Click **Apply**. Render builds the app and makes the tables by itself (`upgrade-db`).
6. When it says **Live**, copy the site's address (like `https://page-turner-xxxx.onrender.com`).
7. In Render, open the service, then **Environment**. Set `BASE_URL` to that address. Save. Render restarts the app. (Share links use this address.)

The limits are in **Environment** too:

| Setting | What it is | Starts at |
|---|---|---|
| `DAILY_CAP_CENTS` | The most the whole site may spend on Claude and Voyage in one day (100 = $1) | 100 |
| `USER_QUESTIONS_PER_DAY` | Real questions each account may ask in a day | 20 |
| `DEMO_QUESTIONS_PER_DAY` | Real questions each demo visitor may ask in a day | 5 |

## Part 4: Your Admin Login

Anyone can sign up on the site. The **admin** (you) also sees the Admin page, chooses the Claude model in Settings, and isn't held by the daily question limits (only by the money limit). Make your login from your PC, on Neon's database. Press Enter after each line:

```
cd C:\Users\USER\Documents\Workspace\chat_with_document
```

```
$env:DATABASE_URL = "paste Neon's connection string here"
```

```
.venv\Scripts\flask --app page_turner create-owner yourname
```

It asks for a password (twice), then shows your recovery code: write it down. If you already signed up on the site, the same command makes that account the admin. Then close this PowerShell window, so the connection string isn't kept.

## Part 5: Try It

1. Open the address and log in.
2. Add a document (a PDF, a Word file, or pasted text). It is indexed in a few seconds.
3. Open **Chats**, ask a question about it, and click a citation tag to see the exact words.
4. Open **Lab > Test Sets**, make a test set with two or three questions, and run **Search only** (free).
5. Log out (in Settings) and click **Try the demo** to see what visitors see.

The free plan sleeps after 15 minutes without visitors. The first visit after that takes about a minute.

Remember: Render's free plan has 750 hours a month for all your Render apps together.
