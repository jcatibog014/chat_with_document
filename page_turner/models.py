"""The data model: every table, as a Python class (SQLAlchemy 2.0, typed).

Anyone can sign up, and each account is private: its documents, chats and
test sets belong to that user alone (every table hangs off users.id).
Every Try Demo click makes a demo user of its own, deleted after 24 hours
with everything in it (ON DELETE CASCADE does the deleting).

Times are naive UTC. Money is in MICRO-DOLLARS (1 = $0.000001), an int, so
adding up many small Claude and Voyage calls never collects float rounding errors.
"""
from datetime import date, datetime

from sqlalchemy import (Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, LargeBinary, String, Text,
                        UniqueConstraint, false)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .dates import utcnow
from .db import Base


class User(Base):
    __tablename__ = "users"
    # AUTOINCREMENT: SQLite would otherwise give a deleted demo's id to the next one,
    # and an old cookie could open the new demo (ShiroMoto's lesson).
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(40), unique=True)
    # The name the pages greet you with. Empty = the username.
    name: Mapped[str | None] = mapped_column(String(80))
    password_hash: Mapped[str] = mapped_column(String(255))
    # Sign-up shows a recovery code once; only its hash is kept (auth.py). It sets a new password.
    recovery_hash: Mapped[str | None] = mapped_column(String(255))
    # The admin (made with `flask --app page_turner create-owner`) sees the Admin pages.
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    demo_expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    time_zone: Mapped[str] = mapped_column(String(64), default="Asia/Manila", server_default="Asia/Manila")
    # Part of the login cookie. Changing the password adds 1, so every old cookie stops working.
    session_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    failed_logins: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    @property
    def display_name(self):
        return self.name or self.username

    @property
    def initial(self):
        return (self.display_name or "?")[:1].upper()

    @property
    def first_name(self):
        return (self.display_name or "").split(" ")[0]


class RateLimit(Base):
    """A counter per key ("login-ip:1.2.3.4") and when its window started (limits.py)."""
    __tablename__ = "rate_limits"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)
    window_start: Mapped[datetime] = mapped_column(DateTime)


class Setting(Base):
    """One site-wide choice the admin makes ("model", "chat_effort")."""
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class UsageEntry(Base):
    """What one paid call cost, for the daily spending cap (budget.py). Kept when a user is deleted.

    `service` says who was paid: "claude" (answers, judging) or "voyage" (embeddings, reranking).
    """
    __tablename__ = "usage_ledger"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    service: Mapped[str] = mapped_column(String(10), default="claude", server_default="claude")
    what: Mapped[str] = mapped_column(String(20), default="", server_default="")  # answer, embed, rerank, judge...
    day: Mapped[date] = mapped_column(Date, index=True)  # the UTC day
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    cost_micros: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Document(Base):
    """One uploaded or pasted document, as PAGES of clean text (parsing.py).

    Its full text is its pages joined by a blank line. Later stages point into that text
    by character offsets (chunks, citations), so the text never changes once saved:
    renaming changes only the title.
    """
    __tablename__ = "documents"
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(10))                 # pdf, docx, md, txt, paste
    source_name: Mapped[str | None] = mapped_column(String(200))  # the uploaded file's name
    page_count: Mapped[int] = mapped_column(Integer, default=1)
    word_count: Mapped[int] = mapped_column(Integer, default=0)
    char_count: Mapped[int] = mapped_column(Integer, default=0)
    file_bytes: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # the original file's size
    # The demo's sample documents (written for the demo, made up).
    sample: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    pages: Mapped[list["DocPage"]] = relationship(back_populates="document", order_by="DocPage.n",
                                                  cascade="all, delete-orphan", passive_deletes=True)

    @property
    def has_pages(self):
        """Only a PDF (or a Word file with page breaks) has pages worth naming in a citation."""
        return self.kind == "pdf" or self.page_count > 1

    @property
    def text(self):
        from .parsing import PAGE_JOIN
        return PAGE_JOIN.join(page.text for page in self.pages)


class DocPage(Base):
    """One page of a document. start_char is where it begins in the document's full text."""
    __tablename__ = "doc_pages"
    __table_args__ = (UniqueConstraint("document_id", "n"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    n: Mapped[int] = mapped_column(Integer)
    start_char: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)

    document: Mapped[Document] = relationship(back_populates="pages")


class DocumentFile(Base):
    """The original uploaded file, kept for "Download the original" and for opening a PDF at a page."""
    __tablename__ = "document_files"

    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True)
    content_type: Mapped[str] = mapped_column(String(100))
    data: Mapped[bytes] = mapped_column(LargeBinary)


class ChunkSet(Base):
    """One way of cutting and embedding a user's documents: an INDEX that search reads.

    Every user has a main one (`is_main`), which every new document goes into. The
    Retrieval Lab (stage 7) adds others to compare. `embed_model` and `dims` say which
    model made the vectors: a question must be embedded with the same one.

    `status`: "ready", "indexing" (a background thread is embedding passages), "paused"
    (the daily spending limit stopped it; `error` says so) or "failed" (`error` says why).
    Passages still waiting have no embedding yet.
    """
    __tablename__ = "chunk_sets"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    is_main: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    strategy: Mapped[str] = mapped_column(String(20))       # paragraph, fixed, sentence (chunking.py)
    size: Mapped[int] = mapped_column(Integer)               # tokens a passage
    overlap: Mapped[int] = mapped_column(Integer, default=0)
    embed_model: Mapped[str] = mapped_column(String(40))    # "voyage-4" or "practice-256"
    dims: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(12), default="ready")
    error: Mapped[str | None] = mapped_column(Text)
    tokens_embedded: Mapped[int] = mapped_column(Integer, default=0)  # as the embedding service counted them
    cost_micros: Mapped[int] = mapped_column(Integer, default=0)
    sample: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)  # the last sign of life while indexing
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime)


class Chunk(Base):
    """One passage: a span of a document's full text (start_char to end_char), in one chunk set.

    `heading` is its heading path ("Leave > Vacation Leave"); `page` and `page_end` are the
    pages it starts and ends on. `embedding` is its vector as float32 bytes (embeddings.py),
    empty until the background job has embedded it.
    """
    __tablename__ = "chunks"
    __table_args__ = (Index("ix_chunks_set_document_n", "chunk_set_id", "document_id", "n"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    chunk_set_id: Mapped[int] = mapped_column(ForeignKey("chunk_sets.id", ondelete="CASCADE"))
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    n: Mapped[int] = mapped_column(Integer)                 # its place in the document, from 1
    page: Mapped[int] = mapped_column(Integer, default=1)
    page_end: Mapped[int] = mapped_column(Integer, default=1)
    start_char: Mapped[int] = mapped_column(Integer)
    end_char: Mapped[int] = mapped_column(Integer)
    heading: Mapped[str] = mapped_column(String(400), default="", server_default="")
    text: Mapped[str] = mapped_column(Text)
    tokens: Mapped[int] = mapped_column(Integer)            # an estimate (chunking.approx_tokens)
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary)


class Collection(Base):
    """A named group of the user's documents ("HR and Policies"). A document can be in many.
    A chat, a search or a test set can be limited to one collection."""
    __tablename__ = "collections"
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    note: Mapped[str] = mapped_column(String(200), default="", server_default="")
    sample: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    documents: Mapped[list[Document]] = relationship(secondary="collection_documents", order_by="Document.title")


class CollectionDocument(Base):
    """A document in a collection (many-to-many)."""
    __tablename__ = "collection_documents"

    collection_id: Mapped[int] = mapped_column(ForeignKey("collections.id", ondelete="CASCADE"), primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True,
                                             index=True)


class Chat(Base):
    """One conversation about the user's documents.

    `scope` says which documents its questions search: "all" (every document, also ones
    added later), "chosen" (only those in chat_documents) or "collection" (the documents
    in `collection` at the time of each question).
    """
    __tablename__ = "chats"
    __table_args__ = {"sqlite_autoincrement": True}  # share links name chats by id

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(160))
    scope: Mapped[str] = mapped_column(String(10), default="all", server_default="all")
    collection_id: Mapped[int | None] = mapped_column(ForeignKey("collections.id", ondelete="SET NULL"), index=True)
    sample: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)  # the last question
    # A read-only share link names the chat and this nonce, signed (sharing.py). A new nonce
    # makes a new link; none means the chat isn't shared, and every old link stops working.
    share_nonce: Mapped[str | None] = mapped_column(String(24))
    shared_at: Mapped[datetime | None] = mapped_column(DateTime)

    messages: Mapped[list["Message"]] = relationship(back_populates="chat", order_by="Message.id",
                                                     cascade="all, delete-orphan", passive_deletes=True)
    documents: Mapped[list[Document]] = relationship(secondary="chat_documents", order_by="Document.title")
    collection: Mapped[Collection | None] = relationship()


class ChatDocument(Base):
    """A document a "chosen" chat searches."""
    __tablename__ = "chat_documents"

    chat_id: Mapped[int] = mapped_column(ForeignKey("chats.id", ondelete="CASCADE"), primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True, index=True)


class Message(Base):
    """One turn of a chat: the person's question (role "user") or the answer ("assistant").

    An answer is made in steps, and `status` says how far it is: "waiting" (asked, not
    answered yet), "answering" (searching, then Claude writing), "done" or "failed"
    (`error` says why, in plain words). `search_query` is what was searched: the question
    itself, or for a follow-up the question rewritten to stand alone. `abstained` is set
    when the documents don't say, and the answer says so instead of guessing. `feedback`
    is the person's thumbs: 1 helpful, -1 not.
    """
    __tablename__ = "messages"
    __table_args__ = (Index("ix_messages_chat_id_id", "chat_id", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    chat_id: Mapped[int] = mapped_column(ForeignKey("chats.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(10))
    text: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(10), default="done", server_default="done")
    error: Mapped[str | None] = mapped_column(Text)
    search_query: Mapped[str | None] = mapped_column(String(1000))
    abstained: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # How it was answered: the search settings, the index, and the model.
    mode: Mapped[str] = mapped_column(String(10), default="hybrid", server_default="hybrid")
    k: Mapped[int] = mapped_column(Integer, default=5, server_default="5")
    rerank: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    chunk_set_id: Mapped[int | None] = mapped_column(ForeignKey("chunk_sets.id", ondelete="SET NULL"), index=True)
    model: Mapped[str] = mapped_column(String(40), default="", server_default="")
    practice: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    cost_micros: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # Claude and Voyage together
    took_ms: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    feedback: Mapped[int | None] = mapped_column(Integer)
    # A demo's written sample answer (demo_samples.CHATS), not Claude's.
    sample: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    chat: Mapped[Chat] = relationship(back_populates="messages")
    citations: Mapped[list["Citation"]] = relationship(order_by="Citation.id", cascade="all, delete-orphan",
                                                       passive_deletes=True)
    hits: Mapped[list["RetrievalHit"]] = relationship(order_by="RetrievalHit.rank", cascade="all, delete-orphan",
                                                      passive_deletes=True)


class Citation(Base):
    """One citation in an answer: some sentences of one passage that back one part of it.

    `n` is the source's number in the answer ([1], [2]...): passages are numbered in the
    order they are first cited. `answer_start`/`answer_end` point into the answer's text;
    `start_char`/`end_char` into the document's full text (the cited sentences), so the
    words can still be found after the index is built again (`chunk_id` is then empty).
    """
    __tablename__ = "citations"

    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[int] = mapped_column(ForeignKey("messages.id", ondelete="CASCADE"), index=True)
    n: Mapped[int] = mapped_column(Integer)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    chunk_id: Mapped[int | None] = mapped_column(ForeignKey("chunks.id", ondelete="SET NULL"), index=True)
    page: Mapped[int] = mapped_column(Integer, default=1)
    heading: Mapped[str] = mapped_column(String(400), default="", server_default="")
    answer_start: Mapped[int] = mapped_column(Integer)
    answer_end: Mapped[int] = mapped_column(Integer)
    start_char: Mapped[int] = mapped_column(Integer)
    end_char: Mapped[int] = mapped_column(Integer)
    cited_text: Mapped[str] = mapped_column(Text)

    document: Mapped[Document] = relationship()


class RetrievalHit(Base):
    """A passage the search found for one answer, with all its scores (as retrieval.Hit)."""
    __tablename__ = "retrieval_hits"

    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[int] = mapped_column(ForeignKey("messages.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    chunk_id: Mapped[int | None] = mapped_column(ForeignKey("chunks.id", ondelete="SET NULL"), index=True)
    rank: Mapped[int] = mapped_column(Integer)
    page: Mapped[int] = mapped_column(Integer, default=1)
    page_end: Mapped[int] = mapped_column(Integer, default=1)
    heading: Mapped[str] = mapped_column(String(400), default="", server_default="")
    start_char: Mapped[int] = mapped_column(Integer)
    end_char: Mapped[int] = mapped_column(Integer)
    vector: Mapped[float | None] = mapped_column(Float)
    vector_rank: Mapped[int | None] = mapped_column(Integer)
    keyword: Mapped[float | None] = mapped_column(Float)
    keyword_rank: Mapped[int | None] = mapped_column(Integer)
    fused: Mapped[float | None] = mapped_column(Float)
    rerank: Mapped[float | None] = mapped_column(Float)
    before_rerank: Mapped[int | None] = mapped_column(Integer)

    document: Mapped[Document] = relationship()


class TestSet(Base):
    """Questions with known answers, to measure search and answers (the Evaluation Suite).
    `collection` limits it to one collection's documents (None: all of them)."""
    __tablename__ = "test_sets"
    __test__ = False  # not a pytest test class, despite the name
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    collection_id: Mapped[int | None] = mapped_column(ForeignKey("collections.id", ondelete="SET NULL"), index=True)
    sample: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    cases: Mapped[list["TestCase"]] = relationship(back_populates="test_set", order_by="TestCase.id",
                                                   cascade="all, delete-orphan", passive_deletes=True)
    collection: Mapped[Collection | None] = relationship()


class TestCase(Base):
    """One question and its GOLD: the quotes in a document that answer it.

    The gold is kept as places in the document's full text (`spans`, JSON [[start, end], ...]),
    found from the quotes when the case is saved. The full text never changes, so the gold
    still holds after the index is cut another way: a passage is right when it covers a gold
    place, whatever its chunk id. `unanswerable` cases have no gold: the right result is to
    say the documents don't say. `status` is "kept" or "draft" (generated, not yet reviewed).
    """
    __tablename__ = "test_cases"
    __test__ = False  # not a pytest test class, despite the name

    id: Mapped[int] = mapped_column(primary_key=True)
    test_set_id: Mapped[int] = mapped_column(ForeignKey("test_sets.id", ondelete="CASCADE"), index=True)
    question: Mapped[str] = mapped_column(String(1000))
    document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    quotes: Mapped[str] = mapped_column(Text, default="")          # one per line
    spans: Mapped[str] = mapped_column(Text, default="[]")
    expected: Mapped[str] = mapped_column(Text, default="")        # what a right answer says (for the judge)
    unanswerable: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    source: Mapped[str] = mapped_column(String(10), default="written", server_default="written")
    status: Mapped[str] = mapped_column(String(10), default="kept", server_default="kept")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    test_set: Mapped[TestSet] = relationship(back_populates="cases")
    document: Mapped[Document | None] = relationship()


class EvalRun(Base):
    """One run of a test set with one set of search settings.

    `kind` "retrieval": only the search, scored with hit rate, recall@k, MRR and nDCG@k (free
    with the practice embedder). "answer": the whole chain, Claude answering and a judge
    checking, scored for citations, groundedness, abstaining and correctness. The index's
    name and settings are copied, so the run still says what it measured after the index goes.
    `metrics` is JSON: {"hit": 0.8, ...}.
    """
    __tablename__ = "eval_runs"
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    test_set_id: Mapped[int] = mapped_column(ForeignKey("test_sets.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(10))
    chunk_set_id: Mapped[int | None] = mapped_column(ForeignKey("chunk_sets.id", ondelete="SET NULL"), index=True)
    index_name: Mapped[str] = mapped_column(String(80), default="")
    index_how: Mapped[str] = mapped_column(String(160), default="")
    mode: Mapped[str] = mapped_column(String(10), default="hybrid")
    k: Mapped[int] = mapped_column(Integer, default=5)
    rerank: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    model: Mapped[str] = mapped_column(String(40), default="", server_default="")
    practice: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    status: Mapped[str] = mapped_column(String(10), default="running")   # running, done, failed
    error: Mapped[str | None] = mapped_column(Text)
    total: Mapped[int] = mapped_column(Integer, default=0)
    done: Mapped[int] = mapped_column(Integer, default=0)
    metrics: Mapped[str] = mapped_column(Text, default="{}")
    estimate_micros: Mapped[int] = mapped_column(Integer, default=0)
    cost_micros: Mapped[int] = mapped_column(Integer, default=0)
    sample: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)   # the last sign of life
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)

    test_set: Mapped[TestSet] = relationship()
    results: Mapped[list["EvalResult"]] = relationship(order_by="EvalResult.n", cascade="all, delete-orphan",
                                                       passive_deletes=True)


class EvalResult(Base):
    """What one test case got in one run. The question and the passages found are copied (JSON),
    so the drill-down still works after the case or the index changes."""
    __tablename__ = "eval_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("eval_runs.id", ondelete="CASCADE"), index=True)
    case_id: Mapped[int | None] = mapped_column(ForeignKey("test_cases.id", ondelete="SET NULL"), index=True)
    n: Mapped[int] = mapped_column(Integer)
    question: Mapped[str] = mapped_column(Text)
    unanswerable: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    golds: Mapped[int] = mapped_column(Integer, default=0)        # gold places
    weak: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # [{document_id, title, page, heading, start, end, golds, text}]; an answer run keeps
    # {"hits": [...], "claims": [{n, text, cited, supported}]} (evals.result_parts reads both).
    hits: Mapped[str] = mapped_column(Text, default="[]")
    first_rank: Mapped[int | None] = mapped_column(Integer)       # the first passage that holds a gold place
    recall: Mapped[float | None] = mapped_column(Float)
    rr: Mapped[float | None] = mapped_column(Float)               # 1 / first_rank
    ndcg: Mapped[float | None] = mapped_column(Float)
    # Answer runs only:
    answer: Mapped[str | None] = mapped_column(Text)
    abstained: Mapped[bool | None] = mapped_column(Boolean)
    citations: Mapped[str] = mapped_column(Text, default="[]")    # [{n, document_id, start, end, text, right}]
    cited_right: Mapped[bool | None] = mapped_column(Boolean)
    grounded: Mapped[float | None] = mapped_column(Float)
    abstain_right: Mapped[bool | None] = mapped_column(Boolean)
    correct: Mapped[int | None] = mapped_column(Integer)          # the judge: 0, 1 or 2
    note: Mapped[str] = mapped_column(Text, default="")
    cost_micros: Mapped[int] = mapped_column(Integer, default=0)
    took_ms: Mapped[int] = mapped_column(Integer, default=0)
