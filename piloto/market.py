"""Reloj de la bolsa de EE. UU. y señales de mercado (fuente secundaria: Yahoo Finance)."""
from __future__ import annotations

import asyncio
import math
import statistics as st
import xml.etree.ElementTree as ET
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import httpx

NY = ZoneInfo("America/New_York")
HOLIDAYS = {date(2026, 12, 25), date(2027, 1, 1), date(2027, 1, 18), date(2027, 2, 15), date(2027, 3, 26),
            date(2027, 5, 31), date(2027, 6, 18), date(2027, 7, 5), date(2027, 9, 6), date(2027, 11, 25), date(2027, 12, 24)}
EARLY = {date(2026, 12, 24), date(2027, 11, 26)}
CALENDAR_UNTIL = date(2027, 12, 31)
MARGIN = timedelta(minutes=5)  # evita la apertura y el cierre, que son más volátiles


def _session(d: date) -> tuple[datetime, datetime] | None:
    if d.weekday() >= 5 or d in HOLIDAYS or d > CALENDAR_UNTIL:
        return None
    close = time(13) if d in EARLY else time(16)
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
    raise RuntimeError("Calendario bursátil agotado: hay que actualizarlo")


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
    """Precio y señales. Devuelve None si la fuente falla: nunca inventa datos."""
    for host in ("query2", "query1"):
        try:
            async with httpx.AsyncClient(timeout=8, headers={"User-Agent": "Mozilla/5.0"}) as c:
                r = await c.get(f"https://{host}.finance.yahoo.com/v8/finance/chart/{symbol}?range=1y&interval=1d")
                r.raise_for_status()
                res = r.json()["chart"]["result"][0]
                closes = [x for x in res["indicators"]["quote"][0]["close"] if x]
                return {"price": float(res["meta"]["regularMarketPrice"]), **signals(closes)}
        except Exception:
            continue
    return None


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
