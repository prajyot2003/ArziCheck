"""Saves each application session as one JSON row in SQLite, so a refresh or a restart loses nothing."""
import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path


class Store:
    # ponytail: one connection behind one lock, fine for one shop. Move to Postgres when this is deployed.
    def __init__(self, path):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, data TEXT NOT NULL)")

    def _load(self, session_id):
        row = self.db.execute("SELECT data FROM sessions WHERE id = ?", (session_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def _save(self, session):
        with self.db:  # commits, or rolls back on an error
            self.db.execute("INSERT OR REPLACE INTO sessions VALUES (?, ?)",
                            (session["sessionId"], json.dumps(session, ensure_ascii=False)))

    def add(self, session):
        with self.lock:
            self._save(session)

    def get(self, session_id):
        with self.lock:
            return self._load(session_id)

    def all(self):
        with self.lock:
            return [json.loads(row[0]) for row in self.db.execute("SELECT data FROM sessions ORDER BY rowid DESC")]

    @contextmanager
    def edit(self, session_id):
        """Load a session, let the caller change it, then save it. Nothing is saved if the caller raises."""
        with self.lock:
            session = self._load(session_id)
            yield session
            self._save(session)
