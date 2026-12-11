"""Panel local. Solo escucha en 127.0.0.1 y exige un token en cada llamada."""
from __future__ import annotations

import asyncio
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .config import Config
from .engine import Engine

PAGE = Path(__file__).parent / "static" / "index.html"


class Mandate(BaseModel):
    amount: float = Field(gt=0)
    max_loss_pct: float = Field(default=4, gt=0)
    allow_funding: bool = False
    text: str = ""


class Arm(Mandate):
    confirm: str


class Resolve(BaseModel):
    intent: str


def create_app(engine: Engine | None = None) -> FastAPI:
    eng = engine or Engine(Config.load())
    token = secrets.token_urlsafe(24)

    async def refresher() -> None:
        while True:
            await asyncio.sleep(60)  # la API permite 10 000 solicitudes al día
            await eng.background()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await eng.resume()
        bg = asyncio.create_task(refresher())
        yield
        bg.cancel()
        if eng.task:
            eng.task.cancel()
        await eng.api.close()

    app = FastAPI(title="Proofline", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])

    def auth(x_piloto_token: str = Header("")) -> None:
        if not secrets.compare_digest(x_piloto_token.encode(), token.encode()):
            raise HTTPException(403, "Recarga el panel.")

    async def run(call):
        try:
            result = call()
            return await result if asyncio.iscoroutine(result) else result
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/", response_class=HTMLResponse)
    async def page():
        return HTMLResponse(PAGE.read_text(encoding="utf-8").replace("__TOKEN__", token),
                            headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})

    @app.get("/api/status", dependencies=[Depends(auth)])
    async def status():
        return eng.status()

    @app.get("/api/receipt", dependencies=[Depends(auth)])
    async def receipt():
        return eng.receipt()

    @app.post("/api/analyze", dependencies=[Depends(auth)])
    async def analyze(m: Mandate):
        return await run(lambda: eng.analyze(**m.model_dump()))

    @app.post("/api/arm", dependencies=[Depends(auth)])
    async def arm(m: Arm):
        if m.confirm.strip().upper() != "INVERTIR":
            raise HTTPException(400, "Escribe INVERTIR para confirmar.")
        return await run(lambda: eng.arm(**m.model_dump(exclude={"confirm"})))

    @app.post("/api/assist", dependencies=[Depends(auth)])
    async def assist(m: Mandate):
        return await run(lambda: eng.arm(assisted=True, **m.model_dump()))

    @app.post("/api/stop", dependencies=[Depends(auth)])
    async def stop():
        return await run(eng.stop)

    @app.post("/api/sell", dependencies=[Depends(auth)])
    async def sell():
        return await run(eng.sell)

    @app.post("/api/resolve", dependencies=[Depends(auth)])
    async def resolve(r: Resolve):
        return await run(lambda: eng.resolve(r.intent))

    return app
