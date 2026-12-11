"""Datos de mercado para la terminal. Todo viene de una fuente externa y lleva su hora; si la fuente falla, se dice.

Yahoo Finance: precios, velas, noticias y empresas por sector. SEC: informes oficiales de las empresas.
Faireconomy: calendario económico.
"""
from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime, timezone
from weakref import WeakKeyDictionary

import httpx

YAHOO = "https://query1.finance.yahoo.com"
SYMBOL = re.compile(r"^[A-Z0-9^][A-Z0-9.\-=^]{0,14}$")
RANGES = {  # pestaña: (historia pedida, intervalo, historia visible en segundos)
    "1D": ("1d", "2m", 0), "5D": ("5d", "15m", 0), "1M": ("1mo", "60m", 0), "6M": ("1y", "1d", 182 * 86400),
    "1A": ("2y", "1d", 365 * 86400), "5A": ("5y", "1wk", 0), "MAX": ("max", "1mo", 0)}
SECTORS = {"ms_technology": "Tecnología", "ms_communication_services": "Comunicaciones", "ms_consumer_cyclical": "Consumo",
           "ms_financial_services": "Finanzas", "ms_healthcare": "Salud", "ms_industrials": "Industria",
           "ms_consumer_defensive": "Básicos", "ms_energy": "Energía", "ms_basic_materials": "Materiales",
           "ms_utilities": "Servicios públicos", "ms_real_estate": "Inmobiliario"}
MOVERS = {"suben": ("day_gainers", 25), "bajan": ("day_losers", 25), "activas": ("most_actives", 50)}


class SinDatos(Exception):
    """La fuente no respondió. Se informa; nunca se rellena con datos inventados."""


def symbol_ok(s: str) -> str:
    s = s.strip().upper()
    if not SYMBOL.match(s):
        raise ValueError("Símbolo inválido.")
    return s


# ---------- red y memoria breve ----------
_clients: WeakKeyDictionary = WeakKeyDictionary()
_cache: dict = {}
_locks: dict = {}


def _http() -> httpx.AsyncClient:
    loop = asyncio.get_running_loop()  # un cliente por bucle: en la nube puede haber varios
    if loop not in _clients:
        _clients[loop] = httpx.AsyncClient(timeout=12, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"})
    return _clients[loop]


async def _json(url: str, params: dict | None = None, headers: dict | None = None):
    for attempt in range(2):
        try:
            r = await _http().get(url, params=params, headers=headers)
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError) as exc:
            if attempt or getattr(getattr(exc, "response", None), "status_code", 500) in (400, 401, 403, 404, 422):
                raise SinDatos(f"{httpx.URL(url).host} no respondió.") from exc
            await asyncio.sleep(0.4)


async def cached(key, ttl: float, load):
    """Una sola consulta a la vez por dato. Si la fuente cae, sirve lo último hasta 30 minutos."""
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    lock = _locks.setdefault((key, id(asyncio.get_running_loop())), asyncio.Lock())
    async with lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < ttl:
            return hit[1]
        try:
            value = await load()
        except SinDatos:
            if hit and time.monotonic() - hit[0] < 1800:
                return hit[1]
            raise
        if len(_cache) > 600:
            _cache.clear()
        _cache[key] = (time.monotonic(), value)
        return value


def _y(symbol: str) -> str:
    return symbol.replace(".", "-") if not symbol.startswith("^") else symbol


def _iso(ts) -> str | None:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat() if ts else None


# ---------- precios ----------
async def quotes(symbols: list[str]) -> list[dict]:
    async def batch(part: tuple[str, ...]):
        data = await _json(f"{YAHOO}/v8/finance/spark", {"symbols": ",".join(_y(s) for s in part), "range": "1d", "interval": "15m"})
        out = []
        for s in part:
            q = data.get(_y(s)) or {}
            serie = [x for x in q.get("close") or [] if x]
            if not serie:
                continue
            prev, price = q.get("chartPreviousClose") or q.get("previousClose"), serie[-1]
            out.append({"s": s, "p": price, "prev": prev, "c": round((price / prev - 1) * 100, 3) if prev else None,
                        "serie": [round(x, 4) for x in serie], "at": _iso((q.get("timestamp") or [0])[-1])})
        return out

    unique = list(dict.fromkeys(symbols))[:60]
    parts = [tuple(unique[i:i + 20]) for i in range(0, len(unique), 20)]
    found = await asyncio.gather(*(cached(("q", p), 12, lambda p=p: batch(p)) for p in parts), return_exceptions=True)
    good = [x for x in found if not isinstance(x, BaseException)]
    if not good:
        raise SinDatos("Yahoo Finance no respondió.")
    return [q for part in good for q in part]


async def candles(symbol: str, rango: str) -> dict:
    span, interval, visible = RANGES[rango]

    async def load():
        data = await _json(f"{YAHOO}/v8/finance/chart/{_y(symbol)}", {"range": span, "interval": interval, "includePrePost": "false"})
        try:
            res = data["chart"]["result"][0]
            m, q = res["meta"], res["indicators"]["quote"][0]
            rows = {}
            for t, o, h, l, c, v in zip(res.get("timestamp", ()), q["open"], q["high"], q["low"], q["close"], q["volume"]):
                if None not in (o, h, l, c):
                    rows[t] = [t, round(o, 4), round(h, 4), round(l, 4), round(c, 4), v or 0]
            velas = [rows[t] for t in sorted(rows)]
        except (KeyError, IndexError, TypeError) as exc:
            raise SinDatos(f"No hay precios de {symbol}.") from exc
        if not velas:
            raise SinDatos(f"No hay precios de {symbol}.")
        price = m.get("regularMarketPrice") or velas[-1][4]
        prev = m.get("chartPreviousClose") if rango == "1D" else None
        return {"s": symbol, "rango": rango, "velas": velas, "desde": velas[-1][0] - visible if visible else None, "p": price,
                "prev": prev, "c": m.get("regularMarketChangePercent"), "nombre": m.get("longName") or m.get("shortName") or symbol,
                "bolsa": m.get("fullExchangeName"), "tipo": m.get("instrumentType"), "moneda": m.get("currency"),
                "max_dia": m.get("regularMarketDayHigh"), "min_dia": m.get("regularMarketDayLow"), "max_52": m.get("fiftyTwoWeekHigh"),
                "min_52": m.get("fiftyTwoWeekLow"), "volumen": m.get("regularMarketVolume"), "at": _iso(m.get("regularMarketTime")),
                "fuente": "Yahoo Finance"}

    return await cached(("c", symbol, rango), 12 if rango == "1D" else 60, load)


async def closes(symbol: str, span: str = "2y") -> dict[str, float]:
    """Cierres diarios ajustados por dividendos y divisiones: {fecha: precio}."""
    async def load():
        data = await _json(f"{YAHOO}/v8/finance/chart/{_y(symbol)}", {"range": span, "interval": "1d"})
        try:
            res = data["chart"]["result"][0]
            adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose") or res["indicators"]["quote"][0]["close"]
            out = {datetime.fromtimestamp(t, timezone.utc).date().isoformat(): v for t, v in zip(res["timestamp"], adj) if v}
        except (KeyError, IndexError, TypeError) as exc:
            raise SinDatos(f"No hay historia de {symbol}.") from exc
        if len(out) < 30:
            raise SinDatos(f"No hay historia suficiente de {symbol}.")
        return out

    return await cached(("h", symbol, span), 900, load)


def _row(q: dict, sector: str = "") -> dict:
    g = q.get
    return {"s": g("symbol"), "n": g("longName") or g("shortName") or g("symbol"), "p": g("regularMarketPrice"),
            "c": g("regularMarketChangePercent"), "m": g("marketCap"), "v": g("regularMarketVolume"), "vm": g("averageDailyVolume3Month"),
            "pe": g("trailingPE"), "pef": g("forwardPE"), "div": g("dividendYield"), "max": g("fiftyTwoWeekHigh"), "min": g("fiftyTwoWeekLow"),
            "a": g("fiftyTwoWeekChangePercent"), "rating": g("averageAnalystRating"), "eps": g("epsTrailingTwelveMonths"),
            "resultados": g("earningsTimestampStart") or g("earningsTimestamp"), "estimado": g("isEarningsDateEstimate"),
            "post": g("postMarketPrice"), "postc": g("postMarketChangePercent"), "sector": sector}


async def _screen(sid: str, count: int, sector: str = "") -> list[dict]:
    data = await _json(f"{YAHOO}/v1/finance/screener/predefined/saved", {"scrIds": sid, "count": count})
    try:
        rows = data["finance"]["result"][0]["quotes"]
    except (KeyError, IndexError, TypeError) as exc:
        raise SinDatos("Yahoo Finance no entregó la lista.") from exc
    return [_row(q, sector) for q in rows if q.get("regularMarketPrice")]


async def movers() -> dict:
    async def load():
        found = await asyncio.gather(*(_screen(sid, n) for sid, n in MOVERS.values()))
        return {**dict(zip(MOVERS, found)), "at": datetime.now(timezone.utc).isoformat()}
    return await cached("movers", 45, load)


async def universe() -> dict:
    """Las mayores empresas por sector, con su capitalización: alimenta el mapa, el filtro y el calendario."""
    async def load():
        found = await asyncio.gather(*(_screen(sid, 50 if sid == "ms_technology" else 25, name) for sid, name in SECTORS.items()),
                                     return_exceptions=True)
        seen, out = set(), []
        for part in found:
            for r in () if isinstance(part, BaseException) else part:
                if r["s"] not in seen and r["m"]:
                    seen.add(r["s"])
                    out.append(r)
        if not out:
            raise SinDatos("Yahoo Finance no entregó el mapa.")
        return {"empresas": out, "sectores": list(SECTORS.values()), "at": datetime.now(timezone.utc).isoformat()}
    return await cached("universe", 60, load)


# ---------- buscar y leer ----------
async def search(q: str) -> list[dict]:
    async def load():
        data = await _json(f"{YAHOO}/v1/finance/search", {"q": q, "quotesCount": 10, "newsCount": 0})
        return [{"s": x["symbol"], "n": x.get("longname") or x.get("shortname") or x["symbol"], "tipo": x.get("typeDisp"), "bolsa": x.get("exchDisp")}
                for x in data.get("quotes", []) if x.get("quoteType") in ("EQUITY", "ETF", "INDEX", "CRYPTOCURRENCY", "CURRENCY") and SYMBOL.match(x.get("symbol", ""))]
    return await cached(("s", q.lower()), 600, load)


async def news(q: str) -> list[dict]:
    async def load():
        data = await _json(f"{YAHOO}/v1/finance/search", {"q": q, "quotesCount": 0, "newsCount": 20})
        out = []
        for n in data.get("news", []):
            link = str(n.get("link", ""))
            if not link.startswith("https://"):
                continue
            small = [r["url"] for r in (n.get("thumbnail") or {}).get("resolutions", []) if r.get("tag") == "140x140"]
            out.append({"t": n.get("title"), "f": n.get("publisher"), "u": link, "at": _iso(n.get("providerPublishTime")),
                        "img": small[0] if small and small[0].startswith("https://s.yimg.com/") else None, "r": (n.get("relatedTickers") or [])[:4]})
        return out
    return await cached(("n", q), 180, load)


async def economic() -> list[dict]:
    async def load():
        rows = await _json("https://nfs.faireconomy.media/ff_calendar_thisweek.json")
        return [{"t": r.get("title"), "pais": r.get("country"), "at": r.get("date"), "impacto": r.get("impact"),
                 "prev": r.get("previous"), "est": r.get("forecast"), "real": r.get("actual")} for r in rows]
    return await cached("eco", 3600, load)


# ---------- empresas: informes oficiales ----------
_SEC = {"User-Agent": "Proofline terminal"}
_CONCEPTS = {"ingresos": ("RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"), "utilidad": ("NetIncomeLoss",)}


async def _cik(symbol: str) -> int | None:
    async def load():
        data = await _json("https://www.sec.gov/files/company_tickers.json", headers=_SEC)
        return {v["ticker"]: v["cik_str"] for v in data.values()}
    return (await cached("cik", 86400, load)).get(_y(symbol))


def annual(units: list[dict]) -> dict[str, float]:
    """De los valores que reporta la SEC, los de un año fiscal completo."""
    out = {}
    for x in units:
        if x.get("form") not in ("10-K", "20-F", "40-F") or not x.get("start"):
            continue
        days = (datetime.fromisoformat(x["end"]) - datetime.fromisoformat(x["start"])).days
        if 340 < days < 390:
            out[x["end"][:4]] = x["val"]
    return dict(sorted(out.items())[-6:])


async def company(symbol: str) -> dict:
    async def load():
        if not (cik := await _cik(symbol)):
            return {"s": symbol, "informes": [], "anual": {}, "actividad": None}
        base = f"https://data.sec.gov/api/xbrl/companyconcept/CIK{cik:010d}/us-gaap/"

        async def concept(names):
            best: dict[str, float] = {}
            for name in names:  # las empresas cambian de etiqueta con los años
                try:
                    data = await _json(base + name + ".json", headers=_SEC)
                except SinDatos:
                    continue
                best = {**annual(data.get("units", {}).get("USD", [])), **best}
                if len(best) >= 5:
                    break
            return dict(sorted(best.items())[-6:])

        sub, ingresos, utilidad = await asyncio.gather(
            _json(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", headers=_SEC),
            concept(_CONCEPTS["ingresos"]), concept(_CONCEPTS["utilidad"]))
        f = sub["filings"]["recent"]
        docs = [{"tipo": f["form"][i], "fecha": f["filingDate"][i],
                 "u": f"https://www.sec.gov/Archives/edgar/data/{cik}/{f['accessionNumber'][i].replace('-', '')}/{f['primaryDocument'][i]}"}
                for i in range(min(40, len(f["form"])))]
        return {"s": symbol, "actividad": sub.get("sicDescription"), "informes": docs[:12],
                "anual": {"ingresos": ingresos, "utilidad": utilidad}, "fuente": "SEC"}
    return await cached(("co", symbol), 21600, load)
