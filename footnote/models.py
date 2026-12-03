"""The data model: every table, as a Python class (SQLAlchemy 2.0, typed).

Anyone can sign up, and each account is private: its documents, chats and
test sets belong to that user alone (every table hangs off users.id).
Every Try Demo click makes a demo user of its own, deleted after 24 hours
with everything in it (ON DELETE CASCADE does the deleting).

Times are naive UTC. Money is in MICRO-DOLLARS (1 = $0.000001), an int, so
adding up many small Claude and Voyage calls never collects float rounding errors.
"""
from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Text, false
from sqlalchemy.orm import Mapped, mapped_column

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
    # The admin (made with `flask --app footnote create-owner`) sees the Admin pages.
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
