"""Bróker de simulación: mismo contrato que el cliente de Wallbit, dinero ficticio y precios reales.

Permite practicar el flujo completo, incluidos rechazos, ejecuciones parciales y cortes de red.
Nunca envía nada a Wallbit: solo lee precios.
"""
from __future__ import annotations

import uuid

from . import market
from .journal import Journal, now
from .wallbit import AmbiguousWrite, WallbitError

SCENARIOS = {"normal": "Todo sale bien", "rechazo": "Wallbit rechaza la orden",
             "parcial": "Se ejecuta solo una parte", "corte": "Se corta la red al enviar"}
FEE = 0.004  # comisión publicada por Wallbit para el plan Classic
SETTLE_READS = 2


class SimBroker:
    def __init__(self, journal: Journal, prices=None):
        self.j, self.prices = journal, prices  # prices: cliente real de Wallbit, o None
        if not self._s():
            self.reset()

    def _s(self) -> dict:
        return self.j.get("broker") or {}

    def reset(self, cash: float = 500, scenario: str = "normal") -> None:
        self.j.put("broker", {"checking": round(cash, 2), "cash": 0.0, "shares": {}, "txs": [], "scenario": scenario})

    async def close(self) -> None:
        pass

    async def checking(self) -> float:
        return self._s()["checking"]

    async def holdings(self) -> dict[str, float]:
        s = self._s()
        return {"USD": s["cash"], **{k: v for k, v in s["shares"].items() if v > 1e-9}}

    async def fee_rate(self) -> tuple[float, float]:
        return FEE, 0.0

    async def asset(self, symbol: str) -> dict:
        if self.prices:
            try:
                return await self.prices.asset(symbol)
            except (WallbitError, KeyError, TypeError):
                pass
        q = await market.quote(symbol)
        if not q:
            raise WallbitError(f"No hay precio real de {symbol} en este momento.")
        return {"symbol": symbol, "price": q["price"]}

    async def rate(self) -> dict | None:
        return await self.prices.rate() if self.prices else None

    async def trades(self) -> list[dict]:
        """Cada consulta hace avanzar la ejecución, como en un bróker real."""
        s = self._s()
        for t in s["txs"]:
            if t["status"] == "PENDING":
                t["reads"] += 1
                if t["reads"] >= SETTLE_READS:
                    part = 0.5 if t["scenario"] == "parcial" else 1.0
                    self._apply(s, t, part)
                    t["status"] = "COMPLETED" if part == 1 else "PARTIALLY_FILLED"
            elif t["status"] == "PARTIALLY_FILLED":
                t["status"] = "CANCELLED"
        self.j.put("broker", s)
        return list(reversed(s["txs"]))

    @staticmethod
    def _apply(s: dict, t: dict, part: float) -> None:
        info = t["trade_info"]
        shares, sign = info["shares"] * part, 1 if info["direction"] == "BUY" else -1
        usd = shares * info["share_price"]
        s["cash"] = round(s["cash"] - sign * usd - usd * FEE, 6)
        s["shares"][info["symbol"]] = s["shares"].get(info["symbol"], 0.0) + sign * shares
        info["shares"] = shares

    async def create_trade(self, symbol: str, side: str, *, amount: float | None = None, shares: float | None = None) -> dict:
        s = self._s()
        if s["scenario"] == "rechazo":
            raise WallbitError("Simulación: Wallbit rechazó la orden.", 412)
        price = float((await self.asset(symbol))["price"])
        n = shares if shares is not None else amount / price
        if side == "BUY" and n * price * (1 + FEE) > s["cash"] + 0.005:
            raise WallbitError("Simulación: saldo insuficiente.", 422)
        s["txs"].append({"uuid": f"SIM-{uuid.uuid4().hex[:10]}", "type": "TRADE", "status": "PENDING", "reads": 0,
                         "scenario": s["scenario"], "currency": "USD",
                         "source_amount": round(n * price, 2) if side == "BUY" else n,
                         "dest_amount": n if side == "BUY" else round(n * price, 2), "created_at": now(),
                         "trade_info": {"symbol": symbol, "direction": side, "shares": n, "share_price": price}})
        self.j.put("broker", s)
        if s["scenario"] == "corte":
            raise AmbiguousWrite("Simulación: se perdió la respuesta.")
        return {"symbol": symbol, "direction": side, "status": "REQUESTED"}

    async def fund(self, amount: float) -> dict:
        s = self._s()
        if amount > s["checking"]:
            raise WallbitError("Simulación: saldo insuficiente.", 422)
        s["checking"], s["cash"] = round(s["checking"] - amount, 2), round(s["cash"] + amount, 2)
        self.j.put("broker", s)
        return {"status": "COMPLETED"}
