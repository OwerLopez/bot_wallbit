"""Reloj de la bolsa de EE. UU. y señales de mercado (fuente secundaria: Yahoo Finance)."""
from __future__ import annotations

import asyncio
import math
import statistics as st
import time as clock
import xml.etree.ElementTree as ET
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

import httpx

NY = ZoneInfo("America/New_York")
MARGIN = timedelta(minutes=5)      # evita la apertura y el cierre, que son más volátiles
FRESH = timedelta(minutes=20)      # con la bolsa abierta, un precio más viejo no sirve para operar


# ---------- calendario, calculado con las reglas de la NYSE ----------
def _nth(y: int, m: int, weekday: int, n: int) -> date:
    first = date(y, m, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def _easter(y: int) -> date:
    a, b, c = y % 19, y // 100, y % 100
    d = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    e = (32 + 2 * (b % 4) + 2 * (c // 4) - d - c % 4) % 7
    f = d + e - 7 * ((a + 11 * d + 22 * e) // 451) + 114
    return date(y, f // 31, f % 31 + 1)


def _observed(d: date) -> date:
    return d + timedelta(days={5: -1, 6: 1}.get(d.weekday(), 0))


@lru_cache
def calendar(y: int) -> tuple[frozenset[date], frozenset[date]]:
    """(cerrados, cierre a las 13:00). No conoce cierres extraordinarios."""
    thanks = _nth(y, 11, 3, 4)
    new_year = date(y, 1, 1)
    memorial = date(y, 5, 31) - timedelta(days=date(y, 5, 31).weekday())
    closed = {memorial, new_year + timedelta(days=new_year.weekday() == 6), _nth(y, 1, 0, 3), _nth(y, 2, 0, 3),
              _easter(y) - timedelta(days=2), _nth(y, 9, 0, 1), thanks, _observed(date(y, 6, 19)), _observed(date(y, 7, 4)), _observed(date(y, 12, 25))}
    early = {d for d in (thanks + timedelta(days=1), date(y, 7, 3), date(y, 12, 24)) if d.weekday() < 5 and d not in closed}
    return frozenset(closed), frozenset(early)


def _session(d: date) -> tuple[datetime, datetime] | None:
    closed, early = calendar(d.year)
    if d.weekday() >= 5 or d in closed:
        return None
    close = time(13) if d in early else time(16)
    return datetime.combine(d, time(9, 30), NY) + MARGIN, datetime.combine(d, close, NY) - MARGIN


def is_open(at: datetime | None = None) -> bool:
    at = (at or datetime.now(NY)).astimezone(NY)
    s = _session(at.date())
    return bool(s and s[0] <= at <= s[1])


def next_open(at: datetime | None = None) -> datetime:
    at = (at or datetime.now(NY)).astimezone(NY)
    for i in range(12):
        s = _session(at.date() + timedelta(days=i))
        if s and at < s[0]:
            return s[0]
    raise RuntimeError("No se encontró la próxima apertura")


# ---------- precios ----------
def signals(closes: list[float]) -> dict:
    last = closes[-1]
    rets = [b / a - 1 for a, b in zip(closes[-21:-1], closes[-20:])]
    return {
        "sobre_media_200": last > st.mean(closes[-200:]) if len(closes) >= 200 else None,
        "momento_20d_pct": round((last / closes[-21] - 1) * 100, 2),
        "momento_60d_pct": round((last / closes[-61] - 1) * 100, 2) if len(closes) > 60 else None,
        "volatilidad_anual_pct": round(st.pstdev(rets) * math.sqrt(252) * 100, 1),
        "caida_desde_maximo_pct": round((last / max(closes) - 1) * 100, 2),
    }


async def yahoo(symbol: str) -> dict | None:
    """Precio, hora del precio y señales. Devuelve None si la fuente falla: nunca inventa datos."""
    for host in ("query2", "query1"):
        try:
            async with httpx.AsyncClient(timeout=8, headers={"User-Agent": "Mozilla/5.0"}) as c:
                r = await c.get(f"https://{host}.finance.yahoo.com/v8/finance/chart/{symbol}?range=1y&interval=1d")
                r.raise_for_status()
                res = r.json()["chart"]["result"][0]
                observations = [(ts, value) for ts, value in zip(res.get("timestamp", ()), res["indicators"]["quote"][0]["close"])
                                if ts is not None and value and value > 0]
                closes = [value for _, value in observations]
                at = datetime.fromtimestamp(res["meta"]["regularMarketTime"], timezone.utc)
                return {"price": float(res["meta"]["regularMarketPrice"]), "at": at.isoformat(),
                        "serie": [round(x, 2) for x in closes[-120:]],
                        "serie_fechas": [datetime.fromtimestamp(ts, NY).date().isoformat() for ts, _ in observations[-120:]],
                        **signals(closes)}
        except Exception:
            continue
    return None


_cache: dict[str, tuple[float, dict]] = {}


async def quote(symbol: str, ttl: float = 20) -> dict | None:
    """yahoo() con memoria breve, para no repetir consultas."""
    hit = _cache.get(symbol)
    if hit and clock.monotonic() - hit[0] < ttl:
        return hit[1]
    q = await yahoo(symbol)
    if q:
        _cache[symbol] = (clock.monotonic(), q)
    return q


def is_stale(q: dict | None) -> bool:
    """Con la bolsa abierta, exige un precio reciente. Cerrada, el último cierre es válido."""
    if not q:
        return True
    at = q.get("at")
    try:
        age = datetime.now(timezone.utc) - datetime.fromisoformat(at)
    except (TypeError, ValueError):
        return True
    return age < -timedelta(seconds=30) or age > (FRESH if is_open() else timedelta(days=5))


async def snapshot(symbols: tuple[str, ...]) -> dict[str, dict | None]:
    data = await asyncio.gather(*(yahoo(s) for s in symbols))
    return dict(zip(symbols, data))


async def headlines() -> list[str]:
    try:
        async with httpx.AsyncClient(timeout=8, follow_redirects=True) as c:
            r = await c.get("https://news.google.com/rss/search?q=US+stock+market+when:1d&hl=en-US&gl=US&ceid=US:en")
            return [t.text[:160] for t in ET.fromstring(r.content).findall(".//item/title")[:8] if t.text]
    except Exception:
        return []
