"""Saves everything the app must remember. A SQLite file on this computer, or Postgres when DATABASE_URL is set."""
import threading
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import JSON, Column, Float, Integer, MetaData, String, Table, create_engine, delete, insert, select, update

meta = MetaData()

# One application per row. The owner is the signed-in user, and nobody else can open it.
sessions = Table(
    "sessions", meta,
    Column("id", String, primary_key=True),
    Column("owner", String, nullable=False, index=True),
    Column("created_at", String, nullable=False),
    Column("data", JSON, nullable=False),
)

# One row per call to the model: how long, how many tokens, what it cost. Never what the document said.
llm_calls = Table(
    "llm_calls", meta,
    Column("id", Integer, primary_key=True),
    Column("at", String, nullable=False),
    Column("session_id", String), Column("run_id", String), Column("request_id", String), Column("purpose", String),
    Column("model", String), Column("ms", Integer),
    Column("input_tokens", Integer), Column("cached_tokens", Integer), Column("output_tokens", Integer),
    Column("cost_usd", Float), Column("finish_reason", String), Column("provider_id", String), Column("error", String),
)

# One row per tool the assistant asked for, and whether it was allowed to run.
tool_calls = Table(
    "tool_calls", meta,
    Column("id", Integer, primary_key=True),
    Column("at", String, nullable=False),
    Column("session_id", String), Column("run_id", String), Column("request_id", String),
    Column("tool", String), Column("outcome", String), Column("ms", Integer),
)

# Each operator's connection to their Google Sheet. The permission in it is encrypted (agent/sheets.py).
sheet_links = Table("sheet_links", meta, Column("owner", String, primary_key=True), Column("data", JSON, nullable=False))

# What the model read in a specimen document, so the public demo asks only once.
readings = Table("readings", meta, Column("key", String, primary_key=True), Column("fields", JSON, nullable=False))


def utc_now():
    return datetime.now(UTC).isoformat(timespec="microseconds")  # exact, because lists are sorted by it


class Store:
    def __init__(self, url="sqlite:///var/app.db"):
        if url.startswith("sqlite:///"):
            Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
        # hide_parameters: a database error must not print the names and dates it was saving.
        # pool_pre_ping: a hosted database may close idle connections, so test one before using it.
        self.engine = create_engine(url.replace("postgresql://", "postgresql+psycopg://", 1),
                                    hide_parameters=True, pool_pre_ping=True)
        # ponytail: one lock for all edits, because SQLite can't lock a row. Enough for one server.
        self.lock = threading.Lock()
        meta.create_all(self.engine)

    def add(self, session):
        with self.engine.begin() as db:
            db.execute(insert(sessions).values(id=session["sessionId"], owner=session["owner"], created_at=utc_now(), data=session))

    def get(self, session_id, owner):
        with self.engine.begin() as db:
            return db.scalar(select(sessions.c.data).where(sessions.c.id == session_id, sessions.c.owner == owner))

    def all(self, owner=None):
        """This owner's sessions, newest first. Without an owner, everyone's: only for the clean-up at startup."""
        query = select(sessions.c.data).order_by(sessions.c.created_at.desc())
        with self.engine.begin() as db:
            return list(db.scalars(query.where(sessions.c.owner == owner) if owner else query))

    @contextmanager
    def edit(self, session_id, owner):
        """Load a session, let the caller change it, then save it. Nothing is saved if the caller raises.
        A session that the caller emptied, with clear(), is deleted."""
        row = (sessions.c.id == session_id) & (sessions.c.owner == owner)
        with self.lock, self.engine.begin() as db:
            session = db.scalar(select(sessions.c.data).where(row).with_for_update())
            yield session
            db.execute(update(sessions).where(row).values(data=session) if session else delete(sessions).where(row))

    def log_call(self, call):
        with self.engine.begin() as db:
            db.execute(insert(llm_calls).values(at=utc_now(), **call))

    def log_tool(self, call):
        with self.engine.begin() as db:
            db.execute(insert(tool_calls).values(at=utc_now(), **call))

    def calls(self, table=llm_calls, limit=1000):
        """The latest calls to the model or, with table=tool_calls, to the assistant's tools."""
        with self.engine.begin() as db:
            return [dict(r) for r in db.execute(select(table).order_by(table.c.id.desc()).limit(limit)).mappings()]

    def link(self, owner):
        with self.engine.begin() as db:
            return db.scalar(select(sheet_links.c.data).where(sheet_links.c.owner == owner))

    def save_link(self, owner, link):
        with self.engine.begin() as db:
            db.execute(delete(sheet_links).where(sheet_links.c.owner == owner))
            db.execute(insert(sheet_links).values(owner=owner, data=link))

    def drop_link(self, owner):
        with self.engine.begin() as db:
            db.execute(delete(sheet_links).where(sheet_links.c.owner == owner))

    def reading(self, key):
        with self.engine.begin() as db:
            return db.scalar(select(readings.c.fields).where(readings.c.key == key))

    def save_reading(self, key, fields):
        with self.engine.begin() as db:
            if db.scalar(select(readings.c.key).where(readings.c.key == key)) is None:
                db.execute(insert(readings).values(key=key, fields=fields))
