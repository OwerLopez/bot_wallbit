"""Bitácora en SQLite: eventos encadenados, órdenes y ejecuciones.

Los índices únicos hacen cumplir en la base de datos, también entre procesos, que exista
como máximo una orden pendiente y un solo envío por etapa de cada mandato.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

# WAITING: espera que la persona compre en la app. DIVERGENT: la evidencia no cuadra.
OPEN_STATES = ("SENDING", "ACCEPTED", "WAITING", "PARTIAL", "UNKNOWN", "DIVERGENT")
FINAL_STATES = ("FILLED", "REJECTED", "CANCELLED", "EXPIRED")
_OPEN = ",".join(f"'{s}'" for s in OPEN_STATES)
VERSION = 2


class Duplicate(Exception):
    """Esa etapa ya se envió, o hay otra orden pendiente."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Journal:
    def __init__(self, path: Path | str):
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript(f"""
            CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, ts TEXT, kind TEXT, data TEXT, hash TEXT);
            CREATE TABLE IF NOT EXISTS intents(
                id TEXT PRIMARY KEY, mandate TEXT, kind TEXT, symbol TEXT, side TEXT, amount REAL, shares REAL,
                state TEXT, created TEXT, before TEXT, result TEXT);
            CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
            CREATE TABLE IF NOT EXISTS plans_used(id TEXT PRIMARY KEY, ts TEXT);
            CREATE TABLE IF NOT EXISTS fills(
                id INTEGER PRIMARY KEY, intent TEXT, mandate TEXT, symbol TEXT, side TEXT,
                shares TEXT, usd TEXT, ts TEXT, estimated INTEGER DEFAULT 0);
        """)
        if self.db.execute("PRAGMA user_version").fetchone()[0] < VERSION:
            self.db.executescript(f"""
                UPDATE intents SET state='ACCEPTED' WHERE state='SENT';
                ALTER TABLE intents ADD COLUMN plan TEXT DEFAULT '';
                ALTER TABLE intents ADD COLUMN lock INTEGER DEFAULT 1;
                CREATE UNIQUE INDEX one_open ON intents(lock) WHERE state IN ({_OPEN});
                CREATE UNIQUE INDEX one_send ON intents(mandate, kind) WHERE state NOT IN ('REJECTED','CANCELLED','EXPIRED');
                PRAGMA user_version={VERSION};
            """)

    def close(self) -> None:
        self.db.close()

    # ---- eventos ----
    def log(self, kind: str, text: str, **extra: Any) -> None:
        self.db.execute("BEGIN IMMEDIATE")  # dos escritores no pueden bifurcar la cadena
        try:
            row = self.db.execute("SELECT hash FROM events ORDER BY id DESC LIMIT 1").fetchone()
            ts, data = now(), json.dumps({"text": text, **extra}, ensure_ascii=False, sort_keys=True, default=str)
            digest = hashlib.sha256(f"{row['hash'] if row else ''}|{ts}|{kind}|{data}".encode()).hexdigest()
            self.db.execute("INSERT INTO events(ts,kind,data,hash) VALUES(?,?,?,?)", (ts, kind, data, digest))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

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

    # ---- órdenes ----
    def consume_plan(self, plan_id: str) -> bool:
        """Un plan aprobado sirve una sola vez, aunque se pulse dos veces el botón."""
        return self.db.execute("INSERT OR IGNORE INTO plans_used VALUES(?,?)", (plan_id, now())).rowcount == 1

    def new_intent(self, mandate: str, kind: str, symbol: str, side: str, amount: float | None, shares: float | None,
                   before: dict, *, plan: str = "", state: str = "SENDING") -> str:
        iid = uuid.uuid4().hex[:12]
        try:
            self.db.execute(
                "INSERT INTO intents(id,mandate,kind,symbol,side,amount,shares,state,created,before,result,plan)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (iid, mandate, kind, symbol, side, amount, shares, state, now(), json.dumps(before), "{}", plan))
        except sqlite3.IntegrityError as exc:
            raise Duplicate("Esa etapa ya se envió o hay otra operación pendiente. No se repite.") from exc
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

    # ---- ejecuciones ----
    def record_fill(self, iid: str, shares: float, usd: float, estimated: bool = False) -> None:
        """Recibe el acumulado de la orden y anota solo lo nuevo."""
        i, (done, spent) = self.intent(iid), self.filled(intent=iid)
        new = Decimal(str(round(shares, 9))) - done
        if new > 0:
            cost = Decimal(str(round(usd, 4))) - spent
            self.db.execute("INSERT INTO fills(intent,mandate,symbol,side,shares,usd,ts,estimated) VALUES(?,?,?,?,?,?,?,?)",
                            (iid, i["mandate"], i["symbol"], i["side"], str(new), str(cost), now(), int(estimated)))

    def filled(self, **where: str) -> tuple[Decimal, Decimal]:
        """(acciones, usd) ejecutados. Filtros: intent, mandate, side."""
        clause = " AND ".join(f"{k}=?" for k in where if k in ("intent", "mandate", "side"))
        rows = self.db.execute(f"SELECT shares, usd FROM fills WHERE {clause}", tuple(where.values())).fetchall()
        return sum((Decimal(r["shares"]) for r in rows), Decimal(0)), sum((Decimal(r["usd"]) for r in rows), Decimal(0))

    def fills(self, mandate: str) -> list[dict]:
        return [dict(r) for r in self.db.execute("SELECT * FROM fills WHERE mandate=? ORDER BY id", (mandate,))]

    # ---- estado ----
    def get(self, key: str, default: Any = None) -> Any:
        r = self.db.execute("SELECT v FROM kv WHERE k=?", (key,)).fetchone()
        return json.loads(r["v"]) if r else default

    def put(self, key: str, value: Any) -> None:
        self.db.execute("INSERT INTO kv VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (key, json.dumps(value, default=str)))
