"""SQLite-backed run status for a single container with a persistent volume."""
import json
import sqlite3
from collections.abc import MutableMapping
from pathlib import Path
from contextlib import contextmanager


class RunStore(MutableMapping):
    def __init__(self, path):
        self.path = Path(path)
        self.initialized = False

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        if not self.initialized:
            db.execute("CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, data TEXT NOT NULL, created INTEGER NOT NULL DEFAULT (unixepoch()))")
            db.execute("CREATE TABLE IF NOT EXISTS usage (day TEXT NOT NULL, visitor TEXT NOT NULL, count INTEGER NOT NULL, PRIMARY KEY(day, visitor))")
            db.commit()
            self.initialized = True
        try:
            with db:
                yield db
        finally:
            db.close()

    def __getitem__(self, key):
        with self.connect() as db:
            row = db.execute("SELECT data FROM runs WHERE id = ?", (key,)).fetchone()
        if row is None:
            raise KeyError(key)
        return json.loads(row[0])

    def __setitem__(self, key, value):
        with self.connect() as db:
            db.execute("INSERT INTO runs (id, data) VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET data=excluded.data", (key, json.dumps(value)))

    def __delitem__(self, key):
        with self.connect() as db:
            cursor = db.execute("DELETE FROM runs WHERE id = ?", (key,))
        if not cursor.rowcount:
            raise KeyError(key)

    def __iter__(self):
        with self.connect() as db:
            keys = [row[0] for row in db.execute("SELECT id FROM runs ORDER BY created, rowid")]
        return iter(keys)

    def __len__(self):
        with self.connect() as db:
            return db.execute("SELECT COUNT(*) FROM runs").fetchone()[0]

    def pending(self):
        with self.connect() as db:
            rows = db.execute("SELECT id, data FROM runs WHERE json_extract(data, '$.status') IN ('queued', 'running') ORDER BY created, rowid").fetchall()
        return [(key, json.loads(data)) for key, data in rows]

    def update_run(self, key, **changes):
        run = self[key]
        run.update(changes)
        self[key] = run
        return run

    def usage(self, visitor):
        with self.connect() as db:
            total = db.execute("SELECT COALESCE(SUM(count), 0) FROM usage WHERE day=date('now')").fetchone()[0]
            row = db.execute("SELECT count FROM usage WHERE day=date('now') AND visitor=?", (visitor,)).fetchone()
            return (row[0] if row else 0), total

    def reserve_usage(self, visitor, visitor_limit, site_limit):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            total = db.execute("SELECT COALESCE(SUM(count), 0) FROM usage WHERE day=date('now')").fetchone()[0]
            row = db.execute("SELECT count FROM usage WHERE day=date('now') AND visitor=?", (visitor,)).fetchone()
            if (row[0] if row else 0) >= visitor_limit:
                raise ValueError('Your daily trial limit has been reached. Try again after 00:00 UTC.')
            if total >= site_limit:
                raise ValueError('The daily public trial allowance is used up. Try again after 00:00 UTC.')
            db.execute("INSERT INTO usage(day,visitor,count) VALUES(date('now'),?,1) ON CONFLICT(day,visitor) DO UPDATE SET count=count+1", (visitor,))
            db.execute("DELETE FROM usage WHERE day < date('now','-7 days')")
