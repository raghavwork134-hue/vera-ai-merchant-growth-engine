from __future__ import annotations
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from .config import DB_PATH

SCOPES = {"category", "merchant", "customer", "trigger"}

class ContextStore:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=10, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("""CREATE TABLE IF NOT EXISTS contexts (
                scope TEXT NOT NULL, context_id TEXT NOT NULL, version INTEGER NOT NULL,
                payload TEXT NOT NULL, delivered_at TEXT, stored_at TEXT NOT NULL,
                PRIMARY KEY(scope, context_id))""")
            conn.execute("""CREATE TABLE IF NOT EXISTS sent_actions (
                suppression_key TEXT PRIMARY KEY, conversation_id TEXT NOT NULL,
                merchant_id TEXT NOT NULL, customer_id TEXT, trigger_id TEXT,
                sent_at TEXT NOT NULL)""")
            conn.execute("""CREATE TABLE IF NOT EXISTS conversations (
                conversation_id TEXT PRIMARY KEY, merchant_id TEXT NOT NULL,
                customer_id TEXT, send_count INTEGER NOT NULL DEFAULT 0,
                last_bot_body TEXT, last_reply TEXT, last_reply_at TEXT,
                auto_reply_count INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'open',
                updated_at TEXT NOT NULL)""")
            conn.execute("""CREATE TABLE IF NOT EXISTS auto_reply_patterns (
                merchant_id TEXT NOT NULL, message_hash TEXT NOT NULL, count INTEGER NOT NULL,
                PRIMARY KEY(merchant_id, message_hash))""")
            conn.execute("""CREATE TABLE IF NOT EXISTS recipient_suppressions (
                merchant_id TEXT NOT NULL, customer_id TEXT NOT NULL DEFAULT '', reason TEXT NOT NULL,
                created_at TEXT NOT NULL, PRIMARY KEY(merchant_id, customer_id))""")

    def put_context(self, scope: str, context_id: str, version: int, payload: dict, delivered_at: str | None):
        if scope not in SCOPES:
            return False, "invalid_scope", None
        if not context_id or version < 1 or not isinstance(payload, dict):
            return False, "invalid_payload", None
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT version FROM contexts WHERE scope=? AND context_id=?", (scope, context_id)).fetchone()
            if row and version <= row["version"]:
                return False, "stale_version", int(row["version"])
            conn.execute("""INSERT INTO contexts(scope,context_id,version,payload,delivered_at,stored_at)
                VALUES(?,?,?,?,?,?) ON CONFLICT(scope,context_id) DO UPDATE SET
                version=excluded.version,payload=excluded.payload,delivered_at=excluded.delivered_at,stored_at=excluded.stored_at""",
                (scope, context_id, version, json.dumps(payload, ensure_ascii=False), delivered_at, now))
        return True, uuid.uuid4().hex[:12], now

    def get(self, scope: str, context_id: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute("SELECT payload FROM contexts WHERE scope=? AND context_id=?", (scope, context_id)).fetchone()
        return json.loads(row["payload"]) if row else None

    def all(self, scope: str) -> dict[str, dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT context_id,payload FROM contexts WHERE scope=?", (scope,)).fetchall()
        return {r["context_id"]: json.loads(r["payload"]) for r in rows}

    def counts(self):
        with self._connect() as conn:
            rows = conn.execute("SELECT scope,COUNT(*) n FROM contexts GROUP BY scope").fetchall()
        result = {s: 0 for s in SCOPES}
        result.update({r["scope"]: r["n"] for r in rows})
        return result

    def suppress_recipient(self, merchant_id: str, customer_id: str | None, reason: str):
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute("INSERT OR REPLACE INTO recipient_suppressions VALUES(?,?,?,?)",
                         (merchant_id, customer_id or "", reason, now))

    def is_recipient_suppressed(self, merchant_id: str, customer_id: str | None) -> bool:
        with self._connect() as conn:
            merchant_block = conn.execute("SELECT 1 FROM recipient_suppressions WHERE merchant_id=? AND customer_id=''", (merchant_id,)).fetchone()
            customer_block = None
            if customer_id:
                customer_block = conn.execute("SELECT 1 FROM recipient_suppressions WHERE merchant_id=? AND customer_id=?", (merchant_id, customer_id)).fetchone()
        return bool(merchant_block or customer_block)

    def already_sent(self, key: str) -> bool:
        with self._connect() as conn:
            return conn.execute("SELECT 1 FROM sent_actions WHERE suppression_key=?", (key,)).fetchone() is not None

    def record_action(self, key: str, conv_id: str, merchant_id: str, customer_id: str | None, trigger_id: str, body: str):
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute("INSERT OR IGNORE INTO sent_actions VALUES(?,?,?,?,?,?)", (key, conv_id, merchant_id, customer_id, trigger_id, now))
            conn.execute("""INSERT INTO conversations(conversation_id,merchant_id,customer_id,send_count,last_bot_body,updated_at)
                VALUES(?,?,?,?,?,?) ON CONFLICT(conversation_id) DO UPDATE SET
                send_count=conversations.send_count+1,last_bot_body=excluded.last_bot_body,updated_at=excluded.updated_at""",
                (conv_id, merchant_id, customer_id, 1, body, now))

    def get_conversation(self, conv_id: str):
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM conversations WHERE conversation_id=?", (conv_id,)).fetchone()
        return dict(row) if row else None

    def record_auto_reply(self, merchant_id: str, normalized_message: str) -> int:
        import hashlib
        digest = hashlib.sha256(normalized_message.encode("utf-8")).hexdigest()
        with self._connect() as conn:
            conn.execute("""INSERT INTO auto_reply_patterns(merchant_id,message_hash,count) VALUES(?,?,1)
                ON CONFLICT(merchant_id,message_hash) DO UPDATE SET count=count+1""", (merchant_id, digest))
            row = conn.execute("SELECT count FROM auto_reply_patterns WHERE merchant_id=? AND message_hash=?", (merchant_id, digest)).fetchone()
        return int(row["count"])

    def update_reply(self, conv_id: str, merchant_id: str, customer_id: str | None, message: str, auto_count: int, status: str = "open"):
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute("""INSERT INTO conversations(conversation_id,merchant_id,customer_id,last_reply,last_reply_at,auto_reply_count,status,updated_at)
                VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(conversation_id) DO UPDATE SET
                last_reply=excluded.last_reply,last_reply_at=excluded.last_reply_at,
                auto_reply_count=excluded.auto_reply_count,status=excluded.status,updated_at=excluded.updated_at""",
                (conv_id, merchant_id, customer_id, message, now, auto_count, status, now))
