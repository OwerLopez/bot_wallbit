"""Bitácora en SQLite. Cada evento enlaza el hash del anterior: si alguien la edita, se nota."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

OPEN_STATES = ("SENDING", "SENT", "UNKNOWN")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Journal:
    def __init__(self, path: Path | str):
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, ts TEXT, kind TEXT, data TEXT, hash TEXT);
            CREATE TABLE IF NOT EXISTS intents(
                id TEXT PRIMARY KEY, mandate TEXT, kind TEXT, symbol TEXT, side TEXT, amount REAL, shares REAL,
                state TEXT, created TEXT, before TEXT, result TEXT);
            CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
        """)

    # ---- eventos ----
    def log(self, kind: str, text: str, **extra: Any) -> None:
        row = self.db.execute("SELECT hash FROM events ORDER BY id DESC LIMIT 1").fetchone()
        ts, data = now(), json.dumps({"text": text, **extra}, ensure_ascii=False, sort_keys=True, default=str)
        digest = hashlib.sha256(f"{row['hash'] if row else ''}|{ts}|{kind}|{data}".encode()).hexdigest()
        self.db.execute("INSERT INTO events(ts,kind,data,hash) VALUES(?,?,?,?)", (ts, kind, data, digest))

    def events(self, limit: int = 60) -> list[dict]:
        rows = self.db.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [{"id": r["id"], "ts": r["ts"], "kind": r["kind"], "hash": r["hash"], **json.loads(r["data"])} for r in rows]

    def verify_chain(self) -> bool:
        prev = ""
        for r in self.db.execute("SELECT * FROM events ORDER BY id"):
            if hashlib.sha256(f"{prev}|{r['ts']}|{r['kind']}|{r['data']}".encode()).hexdigest() != r["hash"]:
                return False
            prev = r["hash"]
        return True

    # ---- intenciones de orden ----
    def new_intent(self, mandate: str, kind: str, symbol: str, side: str, amount: float | None,
                   shares: float | None, before: dict) -> str:
        iid = uuid.uuid4().hex[:12]
        self.db.execute("INSERT INTO intents VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (iid, mandate, kind, symbol, side, amount, shares, "SENDING", now(), json.dumps(before), "{}"))
        return iid

    def set_intent(self, iid: str, state: str, **result: Any) -> None:
        current = self.intent(iid)["result"]
        current.update(result)
        self.db.execute("UPDATE intents SET state=?, result=? WHERE id=?", (state, json.dumps(current, default=str), iid))

    @staticmethod
    def _row(r: sqlite3.Row) -> dict:
        d = dict(r)
        d["before"], d["result"] = json.loads(d["before"]), json.loads(d["result"])
        return d

    def intent(self, iid: str) -> dict:
        return self._row(self.db.execute("SELECT * FROM intents WHERE id=?", (iid,)).fetchone())

    def intents(self, mandate: str | None = None) -> list[dict]:
        rows = self.db.execute("SELECT * FROM intents ORDER BY rowid").fetchall()
        return [self._row(r) for r in rows if mandate is None or r["mandate"] == mandate]

    def open_intents(self) -> list[dict]:
        return [i for i in self.intents() if i["state"] in OPEN_STATES]

    # ---- estado ----
    def get(self, key: str, default: Any = None) -> Any:
        r = self.db.execute("SELECT v FROM kv WHERE k=?", (key,)).fetchone()
        return json.loads(r["v"]) if r else default

    def put(self, key: str, value: Any) -> None:
        self.db.execute("INSERT INTO kv VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (key, json.dumps(value, default=str)))
