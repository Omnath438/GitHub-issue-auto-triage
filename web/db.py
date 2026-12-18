"""PART: database. Tables and helpers. SQLite by default, Postgres via DATABASE_URL."""
import datetime as dt

from sqlalchemy import (JSON, Boolean, Column, DateTime, ForeignKey, Integer, MetaData,
                        String, Table, Text, UniqueConstraint, create_engine, event)

meta = MetaData()


def now():
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


users = Table(
    "users", meta,
    Column("id", Integer, primary_key=True),
    Column("email", String(254), unique=True, nullable=False),
    Column("name", String(80), nullable=False),
    Column("password_hash", String(256)),          # empty for GitHub-only accounts
    Column("github_id", Integer, unique=True),
    Column("github_login", String(80)),
    Column("github_token", Text),                  # encrypted, never sent to the browser
    Column("created_at", DateTime, default=now))

repos = Table(
    "repos", meta,
    Column("id", Integer, primary_key=True),
    Column("user_id", ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("full_name", String(200), nullable=False),
    Column("is_sample", Boolean, default=False, nullable=False),
    Column("auto_label", Boolean, default=False, nullable=False),
    Column("auto_comment", Boolean, default=False, nullable=False),
    Column("hook_id", Integer),
    Column("hook_secret", Text),                   # encrypted
    Column("connected_at", DateTime, default=now),
    Column("last_sync", DateTime),
    Column("last_error", String(300)),
    UniqueConstraint("user_id", "full_name"))

issues = Table(
    "issues", meta,
    Column("id", Integer, primary_key=True),
    Column("repo_id", ForeignKey("repos.id", ondelete="CASCADE"), nullable=False),
    Column("number", Integer, nullable=False),
    Column("title", Text, nullable=False),
    Column("body", Text, default=""),
    Column("url", Text),
    Column("source", String(100)),
    Column("comments", Integer, default=0),
    Column("reactions", Integer, default=0),
    Column("opened_at", String(40)),
    Column("state", String(10), default="open"),
    Column("is_new", Boolean, default=False),      # arrived after the first import
    Column("done", Boolean, default=False),        # hidden by the maintainer
    Column("result", JSON),                        # output of the triage engine
    Column("type_override", String(20)),
    Column("band_override", String(10)),
    Column("applied_labels", JSON),                # labels this bot put on GitHub
    Column("commented", Boolean, default=False),
    Column("updated_at", DateTime, default=now),
    UniqueConstraint("repo_id", "number"))

corrections = Table(
    "corrections", meta,
    Column("id", Integer, primary_key=True),
    Column("user_id", ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("title", Text, nullable=False),
    Column("body", Text, default=""),
    Column("label", String(20), nullable=False),
    Column("updated_at", DateTime, default=now))


def connect(url):
    # hosting providers give "postgres://"; SQLAlchemy wants the driver spelled out
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg://" + url[len(prefix):]
    engine = create_engine(url, pool_pre_ping=True)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def _pragmas(conn, _):
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=10000")
    meta.create_all(engine)
    return engine
