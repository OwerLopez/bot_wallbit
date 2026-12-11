"""API de la terminal: /api/t (mercado, público) y /api/w (tu cuenta de Wallbit).

La comparten la edición local y la web; solo cambia de dónde sale la clave.
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from . import cuant, datos, market, riesgo
from .config import OFFICIAL_HOST
from .executor import read_tx
from .guardian import fee_for, review
from .wallbit import Wallbit, WallbitError, usage

APP_FEE = 0.004      # tarifa publicada del plan Classic en la app
MAX_WEB = 1_000_000  # en la web no se envían órdenes: solo acota el cálculo
TAPE = ["SPY", "QQQ", "DIA", "IWM", "^VIX", "^TNX", "GC=F", "CL=F", "BTC-USD", "ETH-USD", "PEN=X", "EURUSD=X"]
CARD_FIELDS = ("last_four", "card_last4", "status", "card_type", "card_network", "type")


class Ticket(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(max_length=15)
    side: str = Field(pattern="^(BUY|SELL)$")
    amount: float = Field(gt=0, le=MAX_WEB, allow_inf_nan=False)


def clean_tx(t: dict) -> dict:
    """Movimiento sin datos de terceros (nombres y direcciones se descartan)."""
    code = lambda k: (t.get(k) or {}).get("code") if isinstance(t.get(k), dict) else t.get(k)
    out = {"id": t.get("uuid"), "tipo": t.get("type"), "estado": t.get("status"), "at": t.get("created_at"), "de": code("source_currency"),
           "a": code("dest_currency"), "sale": t.get("source_amount"), "entra": t.get("dest_amount")}
    if t.get("type") == "TRADE":
        try:
            f = read_tx(t)
            out.update(simbolo=f["symbol"], lado=f["side"], acciones=f["shares"], precio=f["price"], usd=f["usd"])
        except (WallbitError, ValueError):
            pass
    return out


def cost_basis(trades: list[dict]) -> dict[str, float | None]:
    """Costo promedio por acción. None si alguna operación no informa cuántas acciones fueron."""
    held: dict[str, list[float]] = {}
    unknown: set[str] = set()
    for f in sorted((t for t in trades if t["status"] == "COMPLETED" and t["symbol"]), key=lambda t: t["at"] or datetime.min.replace(tzinfo=timezone.utc)):
        s, qty = f["symbol"], f["shares"]
        if not qty:
            unknown.add(s)
            continue
        shares, cost = held.get(s, [0.0, 0.0])
        if f["side"] == "BUY":
            held[s] = [shares + qty, cost + f["usd"]]
        elif shares > 0:
            left = max(0.0, shares - qty)
            held[s] = [left, cost * left / shares]
    return {s: None if s in unknown else cost / shares for s, (shares, cost) in held.items() if shares > 1e-9} | {s: None for s in unknown}


async def account(w: Wallbit, full: bool = True) -> dict:
    """Lo que la API de Wallbit permite leer. Sin `full`, solo lo que cambia: Wallbit limita las consultas."""
    services: list[dict] = []

    async def call(name: str, path: str, make, default):
        t = time.perf_counter()
        try:
            value, row = await make(), {"ok": True}
        except WallbitError as exc:
            value, row = default, {"ok": False, "estado": exc.status, "error": str(exc)}
        services.append({"nombre": name, "ruta": path, "ms": round((time.perf_counter() - t) * 1000), **row})
        return value

    cash, stocks, page = await asyncio.gather(
        call("Cuenta corriente", "GET /balance/checking", w.balances, None),
        call("Inversiones", "GET /balance/stocks", w.holdings, None),
        call("Movimientos", "GET /transactions", lambda: w.transactions(1), {"data": [], "pages": 0}))
    if cash is None and stocks is None:
        bad = next(x for x in services if not x["ok"])
        status = bad.get("estado")
        raise HTTPException(status if status in (401, 403, 429) else 502, bad["error"])
    cards, wallets, fee, rate = [], [], None, None
    if full:
        cards, wallets, fee, rate = await asyncio.gather(
            call("Tarjetas", "GET /cards", w.cards, []), call("Billeteras", "GET /wallets", w.wallets, []),
            call("Comisiones", "POST /fees", w.fee_rate, None), call("Tipo de cambio", "GET /rates", w.rate, None))
    has_positions = bool(set(stocks or {}) - {"USD"})
    trades = await call("Operaciones", "GET /transactions?type=TRADE", w.trades, []) if has_positions else []
    stocks = dict(stocks or {})
    invest_cash = stocks.pop("USD", 0.0)
    try:
        basis = cost_basis([read_tx(t) for t in trades])
    except (WallbitError, ValueError):
        basis = {}

    async def position(symbol: str, shares: float) -> dict:
        try:
            a = await w.asset(symbol)
        except WallbitError:
            a = {}
        price, avg = a.get("price"), basis.get(symbol)
        value = price * shares if price else None
        return {"s": symbol, "n": a.get("name") or symbol, "logo": a.get("logo_url"), "sector": a.get("sector"), "acciones": shares, "p": price,
                "valor": value, "costo": avg, "ganancia": value - avg * shares if value is not None and avg else None,
                "ganancia_pct": (price / avg - 1) * 100 if price and avg else None}

    positions = await asyncio.gather(*(position(s, n) for s, n in stocks.items()))
    usd = next((b["balance"] for b in cash or [] if b["currency"] == "USD"), 0.0)
    worth = None if any(p["valor"] is None for p in positions) else usd + invest_cash + sum(p["valor"] for p in positions)
    return {"at": datetime.now(timezone.utc).isoformat(), "saldos": cash or [], "corriente_usd": usd, "inversion_usd": invest_cash,
            "posiciones": sorted(positions, key=lambda p: -(p["valor"] or 0)), "patrimonio_usd": worth,
            "movimientos": [clean_tx(t) for t in page["data"]], "paginas": page["pages"], "billeteras": wallets,
            "tarjetas": [{k: c[k] for k in CARD_FIELDS if k in c} for c in cards],
            "comision_api_pct": round(fee[0] * 100, 3) if fee else None, "comision_app_pct": APP_FEE * 100, "cambio": rate,
            "completa": full, "servicios": sorted(services, key=lambda s: s["nombre"])}


async def ticket(w: Wallbit, t: Ticket, cap: float) -> dict:
    """Revisa una orden sin enviarla, con los mismos controles que usa el motor."""
    symbol = datos.symbol_ok(t.symbol)
    cash, stocks, asset, quote = await asyncio.gather(w.checking(), w.holdings(), w.asset(symbol), market.quote(symbol))
    price = float(asset["price"])
    if t.side == "BUY":
        v = review(mandate={"amount": t.amount, "max_loss_pct": 5, "allow_funding": True}, decision={"simbolo": symbol, "fraccion": 1.0},
                   symbols=(symbol,), hard_cap=cap, invest_cash=stocks.get("USD", 0.0), checking=cash, wallbit_price=price,
                   second_price=quote and quote["price"], fee=(APP_FEE, 0), already_bought=False,
                   stale="El precio de la segunda fuente está atrasado" if quote and market.is_stale(quote) else "")
        hidden = ("lista permitida", "No hay otra compra", "Mandato dentro")  # no aplican a una orden que elegiste tú
        checks = [c for c in v.checks if not c["ok"] or not any(x in c["text"] for x in hidden)]
        ok, total, funding = v.approved, v.total, v.funding
        fee = fee_for(total, (APP_FEE, 0)) if total else 0.0
    else:
        held = stocks.get(symbol, 0.0)
        ok = 0 < t.amount <= held * price + 0.01
        checks = [{"ok": ok, "text": f"Tienes {held:g} acciones de {symbol}, unos ${held * price:,.2f}"}]
        total, funding, fee = t.amount, 0.0, fee_for(t.amount, (APP_FEE, 0))
    return {"s": symbol, "nombre": asset.get("name"), "lado": t.side, "ok": ok, "controles": checks, "precio": price, "total": total, "comision": fee,
            "desembolso": round(total + fee, 2) if t.side == "BUY" else round(total - fee, 2), "acciones": total / price, "traspaso": funding,
            "abierta": market.is_open(), "abre": None if market.is_open() else market.next_open().isoformat(), "at": datetime.now(timezone.utc).isoformat()}


async def dossier(symbol: str, w: Wallbit | None) -> dict:
    """Expediente de riesgo de un activo: precio, tendencia, riesgo, empresa y noticias."""
    async def safe(coro):
        try:
            return await coro
        except (datos.SinDatos, WallbitError, ValueError):
            return None

    hist, bench, official, firm, stories, irx = await asyncio.gather(
        safe(datos.closes(symbol)), safe(datos.closes("SPY")), safe(w.asset(symbol)) if w else asyncio.sleep(0), safe(datos.company(symbol)),
        safe(datos.news(symbol)), safe(datos.quotes(["^IRX"])))
    if not hist:
        raise datos.SinDatos(f"No hay historia suficiente de {symbol}.")
    prices = list(hist.values())
    rf = irx[0]["p"] / 100 if irx else 0.0
    risk = cuant.metrics(prices[-253:], rf)
    if bench and symbol != "SPY":
        _, both = cuant.align({symbol: hist, "SPY": bench})
        ra, rb = cuant.returns(both[symbol][-253:]), cuant.returns(both["SPY"][-253:])
        if len(ra) > 40:
            b, c = cuant.beta(ra, rb), cuant.corr(ra, rb)
            risk.update(beta=round(b, 2) if b is not None else None, correlacion_spy=round(c, 2) if c is not None else None)
    pulse = cuant.pulse(prices)
    vol = risk["vol_pct"]
    level = "Muy alto" if vol > 70 else "Alto" if vol > 40 else "Medio" if vol > 20 else "Bajo"
    gap = abs(official["price"] / prices[-1] - 1) * 100 if official and official.get("price") else None
    checks = [
        {"ok": None if gap is None else gap <= 3, "text": ("Wallbit no informó su precio ahora" if w else "Conecta Wallbit para contrastar el precio oficial") if gap is None
         else f"Wallbit y Yahoo difieren {gap:.2f}% (puede incluir la negociación fuera de hora)"},
        {"ok": vol <= 40, "text": f"Volatilidad de {vol:.0f}% anual: riesgo {level.lower()}"},
        {"ok": risk["caida_max_pct"] > -30, "text": f"Peor caída del último año: {risk['caida_max_pct']:.1f}%"},
        {"ok": risk["cvar95_pct"] > -4, "text": f"En sus peores días pierde {abs(risk['cvar95_pct']):.1f}% de media"},
        {"ok": bool(firm and firm["informes"]), "text": "Publica informes en la SEC" if firm and firm["informes"] else "Sin informes propios en la SEC (normal en un ETF)"},
        {"ok": True, "text": f"Comprar y vender en la app cuesta {APP_FEE * 200:.2f}%: debe subir más que eso para ganar"}]
    return {"s": symbol, "riesgo": risk, "nivel": level, "pulso": pulse, "controles": checks, "oficial": official, "empresa": firm,
            "noticias": (stories or [])[:6], "libre_de_riesgo_pct": round(rf * 100, 2), "at": datetime.now(timezone.utc).isoformat()}


def build(edition: str, wallbit, cap=lambda: MAX_WEB) -> APIRouter:
    """wallbit(request): gestor de contexto asíncrono que entrega el cliente, o None si no hay clave."""
    api = APIRouter()

    async def guard(coro):
        try:
            return await coro
        except datos.SinDatos as exc:
            raise HTTPException(503, str(exc)) from exc
        except WallbitError as exc:
            headers = {"Retry-After": "60"} if exc.status == 429 else None
            raise HTTPException(exc.status if exc.status in (401, 403, 429) else 502, str(exc), headers) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    async def mine(req: Request, job):
        async with wallbit(req) as w:
            if w is None:
                raise HTTPException(401, "Conecta tu cuenta de Wallbit.")
            return await guard(job(w))

    def sym(s: str) -> str:
        try:
            return datos.symbol_ok(s)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    def many(s: str, limit: int) -> list[str]:
        out = list(dict.fromkeys(sym(x) for x in s.split(",") if x.strip()))
        if not 1 <= len(out) <= limit:
            raise HTTPException(400, f"Indica entre 1 y {limit} activos.")
        return out

    # ---------- mercado ----------
    @api.get("/api/t/sesion")
    async def session():
        is_open = market.is_open()
        return {"edicion": edition, "abierta": is_open, "abre": None if is_open else market.next_open().isoformat(),
                "ahora": datetime.now(timezone.utc).isoformat(), "cinta": TAPE}

    @api.get("/api/t/precios")
    async def prices(s: str = Query(max_length=600)):
        return await guard(datos.quotes(many(s, 60)))

    @api.get("/api/t/velas")
    async def candles(s: str, r: str = "1D"):
        if r not in datos.RANGES:
            raise HTTPException(400, "Rango inválido.")
        return await guard(datos.candles(sym(s), r))

    @api.get("/api/t/movimientos")
    async def movers():
        return await guard(datos.movers())

    @api.get("/api/t/mapa")
    async def heatmap():
        return await guard(datos.universe())

    @api.get("/api/t/buscar")
    async def search(q: str = Query(min_length=1, max_length=40)):
        return await guard(datos.search(q.strip()))

    @api.get("/api/t/noticias")
    async def news(s: str = ""):
        return await guard(datos.news(sym(s) if s else "stock market"))

    @api.get("/api/t/calendario")
    async def calendar():
        return await guard(datos.economic())

    @api.get("/api/t/pulso")
    async def pulse(s: str):
        async def job():
            hist = await datos.closes(sym(s))
            return {"s": sym(s), **cuant.pulse(list(hist.values()))}
        return await guard(job())

    @api.get("/api/t/expediente")
    async def public_dossier(s: str):
        """El análisis sin la cuenta: sigue disponible aunque Wallbit pida una pausa."""
        return await guard(dossier(sym(s), None))

    @api.get("/api/t/empresa")
    async def company(s: str):
        return await guard(datos.company(sym(s)))

    @api.get("/api/t/comparar")
    async def compare(s: str, r: str = "1y"):
        symbols = many(s, 8)
        if r not in ("6mo", "1y", "2y", "5y"):
            raise HTTPException(400, "Periodo inválido.")

        async def job():
            found = await asyncio.gather(*(datos.closes(x, r) for x in symbols), datos.quotes(["^IRX"]), return_exceptions=True)
            series = {x: f for x, f in zip(symbols, found) if isinstance(f, dict)}
            if not series:
                raise datos.SinDatos("No hay historia de esos activos.")
            rf = found[-1][0]["p"] / 100 if isinstance(found[-1], list) and found[-1] else 0.0
            dates, p = cuant.align(series)
            if len(dates) < 30:
                raise ValueError("Esos activos no comparten historia suficiente.")
            rets = {k: cuant.returns(v) for k, v in p.items()}
            return {"fechas": dates, "base100": {k: [round(x / v[0] * 100, 3) for x in v] for k, v in p.items()},
                    "metricas": {k: cuant.metrics(v, rf) for k, v in p.items()}, "faltan": [x for x in symbols if x not in series],
                    "correlacion": {a: {b: round(cuant.corr(rets[a], rets[b]) or 0, 3) for b in rets} for a in rets}, "libre_de_riesgo_pct": round(rf * 100, 2)}
        return await guard(job())

    @api.get("/api/t/estrategias")
    async def strategies(s: str, r: str = "5y", comision: float = 0.4):
        if r not in ("2y", "5y", "10y") or not 0 <= comision <= 2:
            raise HTTPException(400, "Revisa el periodo y la comisión.")

        async def job():
            hist = await datos.closes(sym(s), r)
            p = list(hist.values())
            rows = await asyncio.to_thread(lambda: [cuant.backtest(k, p, comision / 100) for k in cuant.STRATEGIES])
            return {"s": sym(s), "fechas": list(hist)[200:], "comision_pct": comision, "estrategias": rows}
        return await guard(job())

    @api.get("/api/t/aportes")
    async def contributions(s: str, monto: float = Query(50, ge=1, le=MAX_WEB), r: str = "5y", comision: float = 0.4):
        if r not in ("2y", "5y", "10y") or not 0 <= comision <= 2:
            raise HTTPException(400, "Revisa el periodo y la comisión.")

        async def job():
            return {"s": sym(s), **cuant.dca(await datos.closes(sym(s), r), monto, comision / 100)}
        return await guard(job())

    @api.get("/api/t/escenarios")
    async def scenarios(s: str, dias: int = 252):
        if not 21 <= dias <= 504:
            raise HTTPException(400, "Plazo inválido.")

        async def job():
            p = list((await datos.closes(sym(s), "5y")).values())
            return {"s": sym(s), **await asyncio.to_thread(cuant.montecarlo, p, dias)}
        return await guard(job())

    # ---------- modelo de riesgo ----------
    async def forecast(symbol: str) -> dict:
        hist, bench = await asyncio.gather(datos.closes(symbol), datos.closes("SPY"))
        out = await asyncio.to_thread(riesgo.outlook, hist, bench)
        if not out:
            raise datos.SinDatos(f"{symbol} tiene menos de un año de historia: no alcanza para estimar.")
        return {"s": symbol, **out}

    @api.get("/api/t/perspectiva")
    async def outlook(s: str):
        return await guard(datos.cached(("persp", sym(s)), 900, lambda: forecast(sym(s))))

    @api.get("/api/t/radar")
    async def radar(s: str = Query(max_length=200)):
        async def one(x):
            try:
                f = await datos.cached(("persp", x), 900, lambda: forecast(x))
                trend = cuant.pulse(list((await datos.closes(x)).values()))
                keep = ("s", "precio", "bajo_pct", "alto_pct", "caida_pct", "vol_pct", "nivel")
                return {**{k: f[k] for k in keep}, "tendencia": trend["etiqueta"], "puntaje": trend["puntaje"]}
            except datos.SinDatos:
                return None

        async def job():
            rows = await asyncio.gather(*(one(x) for x in many(s, 12)))
            return [r for r in rows if r]
        return await guard(job())

    @api.get("/api/t/modelo")
    async def model_card():
        m = riesgo.model()
        return {"horizonte": m["horizonte"], "caida_pct": m["caida_pct"], **m["ficha"]}

    # ---------- tu cuenta ----------
    @api.get("/api/w/consumo")
    async def consumption():
        return usage(f"https://{OFFICIAL_HOST}")

    @api.get("/api/w/cuenta")
    async def my_account(req: Request, completa: bool = True):
        return await mine(req, lambda w: account(w, completa))

    @api.get("/api/w/expediente")
    async def my_dossier(req: Request, s: str):
        async with wallbit(req) as w:
            return await guard(dossier(sym(s), w))

    @api.get("/api/w/activos")
    async def assets(req: Request, q: str = Query("", max_length=40), categoria: str = Query("", max_length=30, pattern="^[A-Z_]*$"), pagina: int = Query(1, ge=1, le=2000)):
        return await mine(req, lambda w: w.assets(q.strip(), categoria, pagina))

    @api.get("/api/w/activo")
    async def asset(req: Request, s: str):
        return await mine(req, lambda w: w.asset(sym(s)))

    @api.get("/api/w/movimientos")
    async def transactions(req: Request, pagina: int = Query(1, ge=1, le=10000)):
        async def job(w):
            page = await w.transactions(pagina)
            return {"movimientos": [clean_tx(t) for t in page["data"]], "paginas": page["pages"], "pagina": pagina}
        return await mine(req, job)

    @api.get("/api/w/operaciones")
    async def trades(req: Request):
        async def job(w):
            rows, _ = await w.trade_page(1)
            return [clean_tx(t) for t in rows]
        return await mine(req, job)

    @api.get("/api/w/banco")
    async def bank(req: Request, pais: str = Query("US", pattern="^(US|EU)$")):
        return await mine(req, lambda w: w.bank(pais, "USD" if pais == "US" else "EUR"))

    @api.post("/api/w/orden")
    async def check_order(req: Request, t: Ticket):
        return await mine(req, lambda w: ticket(w, t, cap()))

    return api
