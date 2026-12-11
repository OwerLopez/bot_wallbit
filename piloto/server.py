"""Panel local. Solo escucha en 127.0.0.1 y exige un token en cada llamada."""
from __future__ import annotations

import asyncio
import csv
import io
import secrets
import time
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import config, datos, market, terminal
from .config import Config
from .engine import APP_FEE, Engine
from .executor import read_tx
from .guardian import fee_for
from .journal import Journal, now
from .server_headers import HEADERS, STATIC
from .sim import SCENARIOS, SimBroker
from .wallbit import Wallbit, WallbitError

Mode = Literal["real", "sim"]
MAX_BODY = 8_000
WRITES_PER_MINUTE = 60


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Mandate(Strict):
    amount: float = Field(gt=0, le=1_000_000, allow_inf_nan=False)
    max_loss_pct: float = Field(default=4, gt=0, le=100, allow_inf_nan=False)
    allow_funding: bool = False
    text: str = Field(default="", max_length=200)
    symbol: str = Field(default="", max_length=15)

    @field_validator("symbol")
    @classmethod
    def known(cls, v: str) -> str:
        return datos.symbol_ok(v) if v else ""


class Approval(Strict):
    plan: str = Field(pattern=r"^[0-9a-f]{16}$")


class Arm(Approval):
    confirm: str = Field(max_length=20)


class Pause(Strict):
    on: bool


class Resolve(Strict):
    intent: str = Field(pattern=r"^[0-9a-f]{12}$")
    executed: bool


class Connect(Strict):
    key: SecretStr = Field(min_length=20, max_length=300)

    @field_validator("key")
    @classmethod
    def printable(cls, v: SecretStr) -> SecretStr:
        text = v.get_secret_value()
        if not (text.isascii() and text.isprintable()) or " " in text:
            raise ValueError("formato")
        return v


class Reset(Strict):
    cash: float = Field(default=500, ge=10, le=100_000, allow_inf_nan=False)
    scenario: Literal["normal", "rechazo", "parcial", "corte"] = "normal"


class Empty(Strict):
    pass


def _cell(value) -> str:
    """Evita que una hoja de cálculo ejecute texto como fórmula."""
    text = "" if value is None else str(value)
    return "'" + text if text and text[0] in "=+-@\t\r" and not isinstance(value, (int, float)) else text


def create_app(engine: Engine | None = None, sim: Engine | None = None, *, demo: bool = False) -> FastAPI:
    real = engine or Engine(Config.load())
    if sim is None:
        journal = Journal(real.cfg.db_path.with_name(real.cfg.db_path.stem + "-simulacion.db"))
        sim = Engine(replace(real.cfg, hard_cap=10_000), journal, SimBroker(journal, real.api if real.linked else None), sim=True)
    engines = {"real": real, "sim": sim}
    token = secrets.token_urlsafe(24)
    writes: deque[float] = deque()
    health = {"desde": time.time(), "solicitudes": 0, "errores": 0}
    cache: dict[str, tuple[float, object]] = {}

    async def refresher() -> None:
        while True:
            # cada minuto si hay una operación pendiente; si no, cada cinco: cuida el cupo de Wallbit
            for _ in range(5):
                await asyncio.sleep(60)
                if any(e.j.open_intents() for e in engines.values()):
                    break
            for e in tuple(engines.values()):
                await e.background()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await asyncio.gather(*(e.resume() for e in engines.values()))
        bg = asyncio.create_task(refresher())
        yield
        bg.cancel()
        await asyncio.gather(bg, return_exceptions=True)
        for e in engines.values():
            await e._cancel()
            await e.api.close()
            e.j.db.close()

    app = FastAPI(title="Proofline", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.engines = engines
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])

    @app.middleware("http")
    async def guard(req: Request, call_next):
        health["solicitudes"] += 1
        refused = None
        if req.method == "POST":
            origin, now = req.headers.get("origin"), time.monotonic()
            while writes and now - writes[0] > 60:
                writes.popleft()
            if origin and origin != f"{req.url.scheme}://{req.headers.get('host')}":
                refused = (403, "Origen no permitido.")
            elif len(await req.body()) > MAX_BODY:
                refused = (413, "Solicitud demasiado grande.")
            elif len(writes) >= WRITES_PER_MINUTE and not req.url.path.endswith("/stop"):  # el freno nunca se limita
                refused = (429, "Demasiadas acciones seguidas. Espera un minuto.")
            else:
                writes.append(now)
        resp = JSONResponse({"detail": refused[1]}, refused[0]) if refused else await call_next(req)
        health["errores"] += resp.status_code >= 500
        for name, value in HEADERS.items():
            resp.headers[name] = value
        resp.headers["Cache-Control"] = "no-cache" if req.url.path.startswith("/static/") else "no-store"
        return resp

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, __):  # no devuelve lo recibido: podría ser una clave
        return JSONResponse({"detail": "Revisa los datos ingresados."}, 422)

    def auth(x_piloto_token: str = Header("")) -> None:
        if not secrets.compare_digest(x_piloto_token.encode(), token.encode()):
            raise HTTPException(403, "Recarga el panel.")

    secure = {"dependencies": [Depends(auth)]}

    async def run(call):
        try:
            result = call()
            return await result if asyncio.iscoroutine(result) else result
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    def view(mode: Mode) -> dict:
        s = engines[mode].status()
        s["demo"] = demo
        if mode == "sim":
            s["scenario"], s["scenarios"] = sim.api._s().get("scenario"), SCENARIOS
        else:
            s["key_source"] = real.cfg.key_source
        return s

    # ---------- página ----------
    @app.get("/", response_class=HTMLResponse)
    async def page():
        return (STATIC / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", token).replace("__EDICION__", "local")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    # ---------- terminal ----------
    @asynccontextmanager
    async def wallbit(_: Request):
        yield real.api if real.linked and not demo else None

    app.include_router(terminal.build("local", wallbit, lambda: real.cfg.hard_cap), **secure)

    # ---------- consultas ----------
    @app.get("/api/{mode}/status", **secure)
    async def status(mode: Mode):
        return view(mode)

    @app.get("/api/{mode}/receipt", **secure)
    async def receipt(mode: Mode):
        return engines[mode].receipt()

    @app.get("/api/{mode}/operations.csv", **secure)
    async def operations(mode: Mode):
        rows, out = engines[mode].operations(), io.StringIO()
        if rows:
            w = csv.writer(out)
            w.writerow(rows[0])
            w.writerows([_cell(v) for v in r.values()] for r in rows)
        return Response("﻿" + out.getvalue(), media_type="text/csv; charset=utf-8")

    @app.get("/api/market", **secure)
    async def prices():
        """Ficha oficial de Wallbit más la serie de la segunda fuente. Cada dato lleva su origen."""
        async def one(symbol: str) -> dict:
            q, info = await market.quote(symbol, ttl=60), {}
            if real.linked:
                try:
                    info = await real.api.asset(symbol)
                except WallbitError:
                    pass
            return {"symbol": symbol, "name": info.get("name") or symbol, "about": info.get("description_es") or info.get("description") or "",
                    "logo": info.get("logo_url"), "exchange": info.get("exchange"), "price": info.get("price") or (q and q["price"]),
                    "source": "Wallbit" if info.get("price") else "Yahoo Finance",
                    "second": q and {"price": q["price"], "at": q.get("at"), "source": "Yahoo Finance"}, "serie": (q or {}).get("serie", []),
                    "serie_fechas": (q or {}).get("serie_fechas", []),
                    "signals": q and {k: q.get(k) for k in ("sobre_media_200", "momento_20d_pct", "volatilidad_anual_pct", "caida_desde_maximo_pct")}}

        hit = cache.get("market")
        if not hit or time.monotonic() - hit[0] > 60:
            hit = cache["market"] = (time.monotonic(), await asyncio.gather(*(one(s) for s in real.cfg.symbols)))
        return hit[1]

    @app.get("/api/cost", **secure)
    async def cost(amount: float):
        """Costo de entrar y salir. La tarifa de la app es la publicada; la de la API la informa Wallbit."""
        if not 1 <= amount <= 1_000_000:
            raise HTTPException(400, "Escribe un monto desde 1 dólar.")
        acc, app_fee = real.account, fee_for(amount, (APP_FEE, 0))
        return {"amount": amount, "fee_app": app_fee, "out": round(amount + app_fee, 2), "even_pct": round(2 * app_fee / amount * 100, 2),
                "fee_api": fee_for(amount, (acc["fee_pct"] / 100, acc["fixed_fee"])) if acc.get("ok") else None, "pen": acc.get("pen")}

    @app.get("/api/real/history", **secure)
    async def history(page: int = 1):
        if demo or not real.linked:
            raise HTTPException(403, "Conecta una cuenta de Wallbit.")
        if not 1 <= page <= 10000:
            raise HTTPException(400, "Página inválida.")
        account = real
        try:
            items, pages = await account.api.trade_page(page)
            trades = [read_tx(row) for row in items]
        except WallbitError as exc:
            raise HTTPException(502, str(exc)) from exc
        if account is not real:
            raise HTTPException(409, "Cambió la conexión.")
        return {"source": "Wallbit", "at": now(), "page": page, "pages": pages, "trades": trades}

    @app.post("/api/real/refresh", **secure)
    async def sync_account(_: Empty):
        if demo or not real.linked:
            raise HTTPException(403, "Conecta una cuenta de Wallbit.")
        await real.refresh_account()
        return view("real")

    @app.get("/api/health", **secure)
    async def state():
        return {"activo_s": round(time.time() - health["desde"]), "solicitudes": health["solicitudes"], "errores": health["errores"],
                "wallbit": "conectado" if real.account.get("ok") else "sin conexión", "vigilancia": real.watch,
                "bitacora_integra": real.j.verify_chain(), "pendientes": len(real.j.open_intents())}

    # ---------- acciones ----------
    @app.post("/api/{mode}/analyze", **secure)
    async def analyze(mode: Mode, m: Mandate):
        await run(lambda: engines[mode].analyze(**m.model_dump()))
        return view(mode)

    @app.post("/api/{mode}/arm", **secure)
    async def arm(mode: Mode, a: Arm):
        if mode == "real" and a.confirm.strip().upper() != "INVERTIR":
            raise HTTPException(400, "Escribe INVERTIR para confirmar.")
        await run(lambda: engines[mode].arm(a.plan))
        return view(mode)

    @app.post("/api/real/assist", **secure)
    async def assist(m: Approval):
        await run(lambda: real.guide(m.plan))
        return view("real")

    @app.post("/api/{mode}/pause", **secure)
    async def pause(mode: Mode, p: Pause):
        engines[mode].pause(p.on)
        return view(mode)

    @app.post("/api/{mode}/stop", **secure)
    async def stop(mode: Mode, _: Empty):
        await run(engines[mode].stop)
        return view(mode)

    @app.post("/api/{mode}/sell", **secure)
    async def sell(mode: Mode, _: Empty):
        await run(engines[mode].sell)
        return view(mode)

    @app.post("/api/{mode}/resolve", **secure)
    async def resolve(mode: Mode, r: Resolve):
        await run(lambda: engines[mode].resolve(r.intent, r.executed))
        return view(mode)

    @app.post("/api/sim/reset", **secure)
    async def reset(r: Reset):
        """Vuelve a empezar la práctica: cierra lo pendiente y repone el dinero ficticio."""
        await sim.stop()
        for i in sim.j.open_intents():
            sim.j.set_intent(i["id"], "CANCELLED", error="Práctica reiniciada")
        for key in ("mandate", "plan"):
            sim.j.put(key, None)
        sim.position = {}
        sim.api.reset(r.cash, r.scenario)
        await sim.refresh_account()
        sim.set("LISTO", "Práctica reiniciada.")
        return view("sim")

    # ---------- conexión ----------
    connection_lock = asyncio.Lock()

    def check_switch():
        if demo:
            raise HTTPException(403, "La demostración solo admite fondos ficticios.")
        if real.busy() or real.j.open_intents() or real.j.get("armed"):
            raise HTTPException(409, "Detén la vigilancia y revisa las operaciones pendientes antes de cambiar la conexión.")

    async def switch(key: str) -> dict:
        nonlocal real
        check_switch()
        cfg = replace(real.cfg, api_key=key, key_source="almacén seguro" if key else "", live=False)
        candidate = Engine(cfg, api=Wallbit(key, cfg.base_url))
        try:
            account = await candidate.refresh_account()
            if key:
                if not account.get("ok"):
                    raise HTTPException(400, account["error"])
                await candidate.api.trade_page(1)
            check_switch()
            try:
                if key:
                    config.vault_set(key)
                else:
                    config.vault_delete()
            except Exception as exc:
                raise HTTPException(500, "El almacén seguro no pudo guardar el cambio. Comprueba el acceso del sistema.") from exc
        except BaseException as exc:
            await candidate.api.close()
            candidate.j.close()
            if isinstance(exc, WallbitError):
                raise HTTPException(400, str(exc)) from exc
            raise
        old = real
        real = engines["real"] = candidate
        sim.api.prices = real.api if key else None
        cache.clear()
        if key:
            real.j.log("conexion", "Acceso de lectura comprobado con Wallbit.")
            if real.j.open_intents():
                real.set("REVISAR", "Revisa la operación pendiente en Wallbit.")
        else:
            real.set("LISTO", "Cuenta desconectada. Para revocar la clave, abre el panel de Wallbit.")
        await old.api.close()
        old.j.close()
        return view("real")

    @app.post("/api/connect", **secure)
    async def connect(c: Connect):
        async with connection_lock:
            return await switch(c.key.get_secret_value())

    @app.post("/api/disconnect", **secure)
    async def disconnect(_: Empty):
        async with connection_lock:
            return await switch("")

    return app
