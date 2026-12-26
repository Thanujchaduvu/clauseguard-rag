import sqlite3
import json
from datetime import datetime, timezone


def now():
    return datetime.now(timezone.utc).isoformat()


class Registry:
    def __init__(self, path):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS documents(
          doc_id TEXT PRIMARY KEY, filename TEXT UNIQUE, sha256 TEXT,
          access_level TEXT, department TEXT, version TEXT, updated_at TEXT);
        CREATE TABLE IF NOT EXISTS audit_logs(
          id INTEGER PRIMARY KEY, timestamp TEXT, role TEXT, query TEXT,
          retrieved_doc_ids TEXT, top_score REAL, refused INTEGER,
          latency_ms REAL, input_tokens INTEGER, output_tokens INTEGER);
        """)

    def rows(self, sql, args=()):
        return [dict(r) for r in self.conn.execute(sql, args)]

    def documents(self):
        return self.rows("SELECT * FROM documents ORDER BY filename")

    def save(self, doc_id, record):
        with self.conn:
            self.conn.execute("DELETE FROM documents WHERE doc_id=?", (doc_id,))
            if record:
                self.conn.execute("""INSERT INTO documents VALUES
                    (:doc_id,:filename,:sha256,:access_level,:department,:version,:updated_at)""", record)

    def audit(self, role, query, hits, refused, latency, tokens):
        ids = list(dict.fromkeys(h["doc_id"] for h in hits))
        with self.conn:
            self.conn.execute("INSERT INTO audit_logs VALUES(NULL,?,?,?,?,?,?,?,?,?)",
                              (now(), role, query, json.dumps(ids), hits[0]["score"] if hits else None,
                               refused, latency, *tokens))

    def logs(self):
        rows = self.rows("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 100")
        for row in rows:
            row["retrieved_doc_ids"] = json.loads(row["retrieved_doc_ids"])
            row["refused"] = bool(row["refused"])
        return rows
