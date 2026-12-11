"""Edición web: la misma terminal, sin estado.

Cada persona usa su propia clave de Wallbit. Llega en la cabecera X-Wallbit-Key, se usa en esa solicitud y se descarta:
no se guarda, no se registra y no se mezcla con la de nadie. Aquí no se envían órdenes ni se mueve dinero.
"""
from __future__ import annotations

import hashlib
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import terminal
from .config import OFFICIAL_HOST
from .server_headers import HEADERS, STATIC
from .wallbit import Wallbit

# Cuánto puede guardar la red de Vercel cada dato público, en segundos.
TTL = {"precios": 10, "velas": 10, "movimientos": 30, "mapa": 45, "noticias": 120, "calendario": 1800, "empresa": 21600, "buscar": 600,
       "pulso": 300, "comparar": 300, "estrategias": 1800, "escenarios": 1800, "aportes": 1800, "perspectiva": 900, "radar": 900, "modelo": 3600}


@asynccontextmanager
async def wallbit(req: Request):
    key = req.headers.get("x-wallbit-key", "").strip()
    if not (20 <= len(key) <= 300 and key.isascii() and key.isprintable() and " " not in key):
        yield None
        return
    client = Wallbit(key, f"https://{OFFICIAL_HOST}")
    try:
        yield client
    finally:
        await client.close()


app = FastAPI(title="Proofline", docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(terminal.build("web", wallbit))


# Solicitudes por minuto de cada visitante. Frena abusos y que alguien use la web para probar claves ajenas.
LIMITS = {"w": 30, "t": 240}
_seen: dict[tuple, int] = {}


def too_many(req: Request, zone: str) -> bool:
    who = req.headers.get("x-real-ip") or (req.client.host if req.client else "")
    slot = (zone, hashlib.sha256(who.encode()).digest()[:8], int(time.time() // 60))
    if len(_seen) > 5000:
        _seen.clear()
    _seen[slot] = _seen.get(slot, 0) + 1
    return _seen[slot] > LIMITS[zone]


@app.middleware("http")
async def guard(req: Request, call_next):
    origin = req.headers.get("origin")
    if req.method == "POST" and origin and origin.split("//")[-1] != req.headers.get("host"):
        resp = JSONResponse({"detail": "Origen no permitido."}, 403)
    elif (zone := (req.url.path.split("/") + ["", "", ""])[2]) in LIMITS and req.url.path.startswith("/api/") and too_many(req, zone):
        resp = JSONResponse({"detail": "Vas muy rápido. Espera un minuto."}, 429, {"Retry-After": "60"})
    else:
        resp = await call_next(req)
    for name, value in HEADERS.items():
        resp.headers[name] = value
    parts = req.url.path.split("/")
    if len(parts) > 3 and parts[2] == "t" and resp.status_code == 200 and parts[3] in TTL:
        resp.headers["Cache-Control"] = f"public, max-age=0, s-maxage={TTL[parts[3]]}, stale-while-revalidate=60"
    elif parts[1] == "static":
        resp.headers["Cache-Control"] = "public, max-age=300, s-maxage=86400"
    else:
        resp.headers["Cache-Control"] = "no-store"  # nada de una cuenta queda guardado en el camino
    return resp


@app.exception_handler(RequestValidationError)
async def invalid(_: Request, __):
    return JSONResponse({"detail": "Revisa los datos ingresados."}, 422)


@app.get("/", response_class=HTMLResponse)
async def page():
    return (STATIC / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", "").replace("__EDICION__", "web")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
