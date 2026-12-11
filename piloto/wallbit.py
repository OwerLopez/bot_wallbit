"""Cliente de la API pública de Wallbit.

Regla central: las lecturas se reintentan; las escrituras NUNCA. La API no
documenta claves de idempotencia, así que repetir un POST podría comprar dos veces.
"""
from __future__ import annotations

import asyncio
import re
from typing import Any

import httpx

PREFIX = "/api/public/v1"


class WallbitError(Exception):
    """La API respondió con un error claro: la operación no se realizó."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class AmbiguousWrite(Exception):
    """Se envió una escritura y no sabemos si se ejecutó. Hay que conciliar."""


HINTS = {
    401: "Clave de Wallbit inválida o vencida.",
    403: "La clave no tiene permiso para esto. Para operar hace falta el permiso trade, que Wallbit da en los planes Pro y Max.",
    412: "Wallbit exige completar la verificación (KYC) de la cuenta de inversión.",
    429: "Wallbit limitó las solicitudes; espera un momento.",
}


def _message(resp: httpx.Response, api_key: str, base_url: str) -> str:
    try:
        body = resp.json()
        text = body.get("message") or body.get("error") or ""
        if body.get("errors"):
            text += " " + "; ".join(f"{k}: {', '.join(v)}" for k, v in body["errors"].items())
    except Exception:
        text = ""
    text = str(text)
    # Los errores del proveedor pueden repetir la credencial de la solicitud.
    if api_key:
        text = text.replace(api_key, "[clave oculta]")
    text = re.sub(r"\b(?:wlb|wb)_[\w.-]+", "[clave oculta]", text, flags=re.IGNORECASE)
    # Una URL de diagnóstico puede incluir parámetros de autenticación.
    text = re.sub(re.escape(base_url) + r"\S*", "[URL del proveedor]", text)
    hint = HINTS.get(resp.status_code, "")
    return " ".join(x for x in (hint, text.strip()) if x) or f"Error HTTP {resp.status_code}"


class Wallbit:
    def __init__(self, api_key: str, base_url: str, transport: httpx.AsyncBaseTransport | None = None):
        self._api_key = api_key
        self._base_url = base_url
        self._http = httpx.AsyncClient(
            base_url=base_url,
            headers={"X-API-Key": api_key, "Accept": "application/json"},
            timeout=20,
            transport=transport,
            follow_redirects=False,
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def _read(self, method: str, path: str, **kw: Any) -> Any:
        last: Exception | None = None
        for attempt in range(3):
            try:
                resp = await self._http.request(method, PREFIX + path, **kw)
            except httpx.HTTPError as exc:
                last = WallbitError(f"No se pudo conectar con Wallbit ({type(exc).__name__}).")
            else:
                if resp.status_code < 300:
                    return resp.json()
                last = WallbitError(_message(resp, self._api_key, self._base_url), resp.status_code)
                if resp.status_code != 429 and resp.status_code < 500:
                    raise last
            if attempt < 2:
                await asyncio.sleep(1.5 * (attempt + 1))
        raise last or WallbitError("Error desconocido")

    async def _write(self, path: str, body: dict) -> Any:
        try:
            resp = await self._http.post(PREFIX + path, json=body)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise WallbitError("Sin conexión: la orden no llegó a salir.") from exc
        except httpx.HTTPError as exc:
            raise AmbiguousWrite(f"Se perdió la respuesta ({type(exc).__name__}).") from exc
        if 400 <= resp.status_code < 500 and resp.status_code != 408:
            raise WallbitError(_message(resp, self._api_key, self._base_url), resp.status_code)
        if resp.status_code >= 300:
            raise AmbiguousWrite(f"Wallbit respondió {resp.status_code}.")
        try:
            return resp.json()
        except ValueError as exc:
            raise AmbiguousWrite("Respuesta ilegible de Wallbit.") from exc

    # ---- Lecturas ----
    async def checking(self) -> float:
        rows = (await self._read("GET", "/balance/checking")).get("data") or []
        return next((float(r["balance"]) for r in rows if r.get("currency") == "USD"), 0.0)

    async def holdings(self) -> dict[str, float]:
        rows = (await self._read("GET", "/balance/stocks")).get("data") or []
        return {r["symbol"]: float(r["shares"]) for r in rows}

    async def asset(self, symbol: str) -> dict:
        return (await self._read("GET", f"/assets/{symbol}"))["data"]

    async def trades(self) -> list[dict]:
        """Historial de operaciones, todas las páginas (máximo 1000)."""
        rows: list[dict] = []
        for page in range(1, 21):
            data = (await self._read("GET", "/transactions", params={"type": "TRADE", "limit": 50, "page": page})).get("data") or {}
            rows += data.get("data") or []
            if page >= int(data.get("pages") or 1):
                break
        return rows

    async def rate(self, dest: str = "PEN") -> dict | None:
        """Tipo de cambio de referencia que guarda Wallbit, con su hora."""
        data = (await self._read("GET", "/rates", params={"source_currency": "USD", "dest_currency": dest})).get("data") or {}
        return {"rate": float(data["rate"]), "at": data.get("updated_at"), "moneda": dest} if data.get("rate") else None

    async def fee_rate(self) -> tuple[float, float]:
        """Comisión (fracción, fijo USD). La documentación muestra '0.5' y '0.005' para lo mismo."""
        data = (await self._read("POST", "/fees", json={"type": "TRADE"})).get("data") or {}
        if not isinstance(data, dict):
            return 0.004, 0.0
        pct = float(data.get("percentage_fee") or 0)
        return (pct / 100 if pct >= 0.05 else pct), float(data.get("fixed_fee_usd") or 0)

    # ---- Escrituras (dinero real) ----
    async def create_trade(self, symbol: str, side: str, *, amount: float | None = None,
                           shares: float | None = None) -> dict:
        if (amount is None) == (shares is None):
            raise ValueError("Indica amount o shares, no ambos")
        body: dict[str, Any] = {"symbol": symbol, "direction": side, "currency": "USD", "order_type": "MARKET"}
        body["amount" if amount is not None else "shares"] = amount if amount is not None else shares
        reply = await self._write("/trades", body)
        ack = reply.get("data") if isinstance(reply, dict) else None
        if not isinstance(ack, dict) or str(ack.get("symbol", "")).upper() != symbol.upper() or ack.get("direction") != side:
            raise AmbiguousWrite("El acuse de Wallbit no coincide con la orden enviada.")
        return ack

    async def fund(self, amount: float) -> dict:
        return await self._write("/operations/internal", {
            "currency": "USD", "from": "DEFAULT", "to": "INVESTMENT", "amount": amount})
