"""Servidor MCP: cualquier IA (Claude, Cursor, etc.) puede consultar y frenar a Proofline.

Habla con el panel local. A propósito NO ofrece ninguna herramienta que mueva dinero:
activar una inversión lo hace siempre la persona, en el panel.
"""
from __future__ import annotations

import os
import re

import httpx
from mcp.server import MCPServer

PANEL = os.environ.get("PILOTO_PANEL", "http://127.0.0.1:8765")
transport: httpx.AsyncBaseTransport | None = None  # las pruebas lo sustituyen

server = MCPServer("proofline", instructions=(
    "Proofline invierte en Wallbit con control de riesgo y ejecución verificada. Estas herramientas leen, analizan o "
    "detienen; ninguna compra ni vende. Para invertir, la persona debe confirmarlo en el panel."))


async def _call(path: str, body: dict | None = None) -> dict:
    async with httpx.AsyncClient(base_url=PANEL, transport=transport, timeout=120) as http:
        try:
            found = re.search(r'name="token" content="([^"]+)"', (await http.get("/")).text)
            if not found:
                return {"error": "El panel no respondió como se esperaba."}
            headers = {"X-Piloto-Token": found.group(1)}
            r = await (http.get(path, headers=headers) if body is None else http.post(path, headers=headers, json=body))
            data = r.json()
        except (httpx.HTTPError, ValueError):
            return {"error": "El panel está apagado. Ejecuta: python -m piloto panel"}
    return data if r.status_code < 400 else {"error": data.get("detail", "Solicitud rechazada")}


def _brief(s: dict) -> dict:
    if "error" in s:
        return s
    plan = s.get("plan") or {}
    return {"estado": s["state"], "detalle": s["message"], "cuenta": s["account"], "bolsa_abierta": s["market_open"],
            "proxima_apertura": s["next_open"], "dinero_real_activado": s["live"], "posicion": s["position"],
            "decision": plan.get("decision"), "plan": plan.get("ticket"), "guardian": (plan.get("verdict") or {}).get("checks"),
            "bitacora_integra": s["chain_ok"]}


@server.tool()
async def estado() -> dict:
    """Saldo de Wallbit, estado del agente, posición abierta y última decisión."""
    return _brief(await _call("/api/real/status"))


@server.tool()
async def analizar_inversion(monto_usd: float, perdida_maxima_pct: float = 4) -> dict:
    """Analiza el mercado y el riesgo para un monto. No envía órdenes ni mueve dinero."""
    return _brief(await _call("/api/real/analyze", {"amount": monto_usd, "max_loss_pct": perdida_maxima_pct, "allow_funding": True}))


@server.tool()
async def recibo_verificable() -> dict:
    """Evidencia de cada operación: qué se comparó con Wallbit, qué coincide y qué falta."""
    return await _call("/api/real/receipt")


@server.tool()
async def detener() -> dict:
    """Freno de emergencia: no se envían más órdenes. No vende lo ya comprado."""
    return _brief(await _call("/api/real/stop", {}))
