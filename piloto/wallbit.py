"""Cliente de la API pública de Wallbit.

Regla central: las lecturas se reintentan; las escrituras NUNCA. La API no
documenta claves de idempotencia, así que repetir un POST podría comprar dos veces.
"""
from __future__ import annotations

import asyncio
import json
import math
import re
import tempfile
import time
from collections import deque
from pathlib import Path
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
}

# Pausa que pidió Wallbit, por servidor. Insistir durante la pausa la alarga, así que nadie consulta hasta que termine.
_paused: dict[str, float] = {}
_recent: dict[str, deque] = {}
PER_MINUTE = 15  # tope propio por servidor: Wallbit no publica el suyo y corta cerca de las 20 seguidas
SLOW = {"/fees", "/rates", "/cards", "/wallets"}  # casi no cambian: se leen una vez cada 10 minutos
_PAUSE_FILE = Path(tempfile.gettempdir()) / "proofline-pausa.json"


def _recall(base: str) -> None:
    """Un reinicio no borra la pausa que pidió Wallbit."""
    if base not in _paused:
        _paused[base] = 0.0
        try:
            _paused[base] = min(float(json.loads(_PAUSE_FILE.read_text())[base]), time.time() + 7200)
        except (OSError, ValueError, KeyError, TypeError):
            pass


def usage(base: str) -> dict:
    """Consultas del último minuto y pausa vigente, sin llamar a Wallbit."""
    _recall(base)
    now = time.time()
    return {"minuto": sum(now - t < 60 for t in _recent.get(base, ())), "tope": PER_MINUTE, "pausa_s": max(0, math.ceil(_paused[base] - now))}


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
        self._live = transport is None and base_url.endswith("wallbit.io")
        self._memo: dict[str, tuple[float, Any]] = {}
        self._http = httpx.AsyncClient(
            base_url=base_url,
            headers={"X-API-Key": api_key, "Accept": "application/json"},
            timeout=20,
            transport=transport,
            follow_redirects=False,
        )

    async def close(self) -> None:
        await self._http.aclose()

    def _check_pause(self) -> None:
        _recall(self._base_url)
        left = _paused[self._base_url] - time.time()
        if left > 0:
            raise WallbitError(f"Wallbit pidió una pausa por demasiadas consultas. Vuelve en {max(1, math.ceil(left / 60))} min.", 429)

    def _pause(self, resp: httpx.Response) -> None:
        raw = resp.headers.get("retry-after", "")
        _paused[self._base_url] = time.time() + (min(max(int(raw), 5), 7200) if raw.isdigit() else 60)
        if self._base_url.endswith("wallbit.io"):  # también vale para el próximo arranque
            try:
                _PAUSE_FILE.write_text(json.dumps({self._base_url: _paused[self._base_url]}))
            except OSError:
                pass

    async def _pace(self) -> None:
        """Reparte las lecturas: hasta PER_MINUTE por minuto. Si el cupo se llena, espera unos segundos o avisa."""
        if not self._live:
            return  # pruebas sin red
        times = _recent.setdefault(self._base_url, deque(maxlen=PER_MINUTE))
        for _ in range(16):
            now = time.time()
            if len(times) < PER_MINUTE or now - times[0] > 60:
                times.append(now)
                return
            await asyncio.sleep(0.5)
        raise WallbitError("Hay muchas consultas a la vez. Vuelve a intentarlo en un minuto.", 429)

    async def _read(self, method: str, path: str, **kw: Any) -> Any:
        slot = path + json.dumps(kw, sort_keys=True, default=str)
        if path in SLOW and slot in self._memo and time.time() - self._memo[slot][0] < 600:
            return self._memo[slot][1]
        last: Exception | None = None
        for attempt in range(3):
            self._check_pause()
            await self._pace()
            try:
                resp = await self._http.request(method, PREFIX + path, **kw)
            except httpx.HTTPError as exc:
                last = WallbitError(f"No se pudo conectar con Wallbit ({type(exc).__name__}).")
            else:
                if resp.status_code < 300:
                    try:
                        payload = resp.json()
                    except ValueError:
                        raise WallbitError("Wallbit devolvió una respuesta ilegible.") from None
                    if not isinstance(payload, dict) or "data" not in payload:
                        raise WallbitError("Respuesta de Wallbit sin datos reconocibles.")
                    if path in SLOW:
                        self._memo[slot] = (time.time(), payload)
                    return payload
                if resp.status_code == 429:
                    self._pause(resp)
                    self._check_pause()
                last = WallbitError(_message(resp, self._api_key, self._base_url), resp.status_code)
                if resp.status_code < 500:
                    raise last
            if attempt < 2:
                await asyncio.sleep(1.5 * (attempt + 1))
        raise last or WallbitError("Error desconocido")

    async def _write(self, path: str, body: dict) -> Any:
        self._check_pause()  # antes de enviar: la orden todavía no salió
        try:
            resp = await self._http.post(PREFIX + path, json=body)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise WallbitError("Sin conexión: la orden no llegó a salir.") from exc
        except httpx.HTTPError as exc:
            raise AmbiguousWrite(f"Se perdió la respuesta ({type(exc).__name__}).") from exc
        if resp.status_code == 429:
            self._pause(resp)
        if 400 <= resp.status_code < 500 and resp.status_code != 408:
            raise WallbitError(_message(resp, self._api_key, self._base_url), resp.status_code)
        if resp.status_code >= 300:
            raise AmbiguousWrite(f"Wallbit respondió {resp.status_code}.")
        try:
            return resp.json()
        except ValueError as exc:
            raise AmbiguousWrite("Respuesta ilegible de Wallbit.") from exc

    # ---- Lecturas ----
    @staticmethod
    def _number(value) -> float:
        try:
            result = float(value)
        except (TypeError, ValueError):
            raise WallbitError("Wallbit devolvió una cifra ilegible.") from None
        if isinstance(value, bool) or not math.isfinite(result):
            raise WallbitError("Wallbit devolvió una cifra fuera de rango.")
        return result

    async def checking(self) -> float:
        rows = (await self._read("GET", "/balance/checking"))["data"]
        if not isinstance(rows, list) or any(not isinstance(r, dict) or not r.get("currency") for r in rows):
            raise WallbitError("Saldo corriente de Wallbit incompleto.")
        return next((self._number(r.get("balance")) for r in rows if r["currency"] == "USD"), 0.0)

    async def balances(self) -> list[dict]:
        """Saldos de la cuenta corriente en todas sus monedas."""
        rows = await self._rows("/balance/checking")
        return [{"currency": str(r.get("currency")), "balance": self._number(r.get("balance"))} for r in rows]

    async def _rows(self, path: str, **kw: Any) -> list[dict]:
        rows = (await self._read("GET", path, **kw))["data"]
        if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
            raise WallbitError("Wallbit devolvió una lista ilegible.")
        return rows

    async def cards(self) -> list[dict]:
        return await self._rows("/cards")

    async def wallets(self) -> list[dict]:
        return [{k: r.get(k) for k in ("address", "network", "currency_code")} for r in await self._rows("/wallets")]

    async def transactions(self, page: int) -> dict:
        data = (await self._read("GET", "/transactions", params={"limit": 20, "page": page}))["data"]
        if not isinstance(data, dict) or not isinstance(data.get("data"), list):
            raise WallbitError("Historial de Wallbit incompleto.")
        return {"data": [t for t in data["data"] if isinstance(t, dict)], "pages": data.get("pages") or 0}

    async def assets(self, search: str = "", category: str = "", page: int = 1) -> dict:
        """Catálogo completo de Wallbit, con su precio oficial."""
        params = {"limit": 20, "page": page, **({"search": search} if search else {}), **({"category": category} if category else {})}
        body = await self._read("GET", "/assets", params=params)
        if not isinstance(body["data"], list):
            raise WallbitError("Catálogo de Wallbit incompleto.")
        keep = ("symbol", "name", "price", "asset_type", "exchange", "sector", "logo_url", "country")
        return {"activos": [{k: a.get(k) for k in keep} for a in body["data"] if isinstance(a, dict)], "pagina": page,
                "paginas": body.get("pages") or 0, "total": body.get("count") or 0}

    async def bank(self, country: str, currency: str) -> dict:
        data = (await self._read("GET", "/account-details", params={"country": country, "currency": currency}))["data"]
        return data if isinstance(data, dict) else {}

    async def holdings(self) -> dict[str, float]:
        rows = (await self._read("GET", "/balance/stocks"))["data"]
        if not isinstance(rows, list) or any(not isinstance(r, dict) or not isinstance(r.get("symbol"), str)
                                             or not r["symbol"] for r in rows):
            raise WallbitError("Cartera de Wallbit incompleta.")
        result = {r["symbol"]: self._number(r.get("shares")) for r in rows}
        if len(result) != len(rows):
            raise WallbitError("Wallbit devolvió posiciones duplicadas.")
        return result

    async def asset(self, symbol: str) -> dict:
        data = (await self._read("GET", f"/assets/{symbol}"))["data"]
        if not isinstance(data, dict) or data.get("symbol", symbol) != symbol or self._number(data.get("price")) <= 0:
            raise WallbitError("Ficha de activo inválida en Wallbit.")
        return data

    async def trade_page(self, page: int) -> tuple[list[dict], int]:
        data = (await self._read("GET", "/transactions", params={"type": "TRADE", "limit": 50, "page": page}))["data"]
        if not isinstance(data, dict) or not isinstance(data.get("data"), list):
            raise WallbitError("Historial de Wallbit incompleto.")
        rows = data["data"]
        pages = data.get("pages")
        if (not isinstance(pages, int) or pages < 0 or data.get("current_page", page) != page
                or (rows and page > pages) or any(not isinstance(t, dict) or not t.get("uuid")
                or t.get("type", "TRADE") != "TRADE" for t in rows)):
            raise WallbitError("Página de operaciones de Wallbit inválida.")
        return rows, pages

    async def trades(self) -> list[dict]:
        rows, pages = await self.trade_page(1)
        if pages > 20:
            raise WallbitError("El historial supera las 1 000 operaciones. Requiere revisión antes de conciliar.")
        for page in range(2, pages + 1):
            batch, count = await self.trade_page(page)
            if count != pages:
                raise WallbitError("El historial cambió durante la consulta. Vuelve a intentarlo.")
            rows.extend(batch)
        if len({t["uuid"] for t in rows}) != len(rows):
            raise WallbitError("El historial incluye referencias duplicadas.")
        return rows

    async def rate(self, dest: str = "PEN") -> dict | None:
        """Tipo de cambio de referencia que guarda Wallbit, con su hora."""
        data = (await self._read("GET", "/rates", params={"source_currency": "USD", "dest_currency": dest})).get("data") or {}
        return {"rate": float(data["rate"]), "at": data.get("updated_at"), "moneda": dest} if data.get("rate") else None

    async def fee_rate(self) -> tuple[float, float]:
        """Comisión (fracción, fijo USD). La documentación muestra '0.5' y '0.005' para lo mismo."""
        data = (await self._read("POST", "/fees", json={"type": "TRADE"})).get("data") or {}
        if not isinstance(data, dict) or data.get("percentage_fee") is None:
            raise WallbitError("Wallbit no informó la comisión de trading.")
        pct = self._number(data["percentage_fee"])
        fixed = self._number(data.get("fixed_fee_usd") or 0)
        if pct < 0 or fixed < 0:
            raise WallbitError("Comisión de Wallbit fuera de rango.")
        return (pct / 100 if pct >= 0.05 else pct), fixed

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
