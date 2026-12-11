"""Edición web: la misma terminal, sin estado.

Cada persona usa su propia clave de Wallbit. Llega en la cabecera X-Wallbit-Key, se usa en esa solicitud y se descarta:
no se guarda, no se registra y no se mezcla con la de nadie. Aquí no se envían órdenes ni se mueve dinero.
"""
from __future__ import annotations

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
       "pulso": 300, "comparar": 300, "estrategias": 1800, "escenarios": 1800, "aportes": 1800}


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


@app.middleware("http")
async def guard(req: Request, call_next):
    origin = req.headers.get("origin")
    if req.method == "POST" and origin and origin.split("//")[-1] != req.headers.get("host"):
        resp = JSONResponse({"detail": "Origen no permitido."}, 403)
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
