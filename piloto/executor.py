"""Ejecutor: envía una orden UNA vez y demuestra si se ejecutó.

Wallbit no documenta id de orden, cancelación ni idempotencia. Por eso:
  1. se guarda la intención en disco antes de enviar;
  2. jamás se reenvía: ante la duda, se concilia contra el historial y el portafolio;
  3. solo cuenta como ejecutada si coinciden transacción COMPLETED y cambio de acciones.
"""
from __future__ import annotations

import asyncio
import time

from .journal import Journal
from .wallbit import AmbiguousWrite, Wallbit, WallbitError

DEAD = {"CANCELLED", "CANCELED", "REJECTED", "FAILED", "EXPIRED", "ERROR", "DECLINED"}
EPS = 1e-7


class NeedsReview(Exception):
    """Hay una operación sin confirmar: se bloquea cualquier compra nueva."""


def usd_of(tx: dict) -> float:
    return max(float(tx.get("source_amount") or 0), float(tx.get("dest_amount") or 0))


class Executor:
    def __init__(self, api: Wallbit, journal: Journal, *, poll: float = 5, patience: float = 900):
        self.api, self.j, self.poll, self.patience = api, journal, poll, patience

    async def order(self, mandate: str, kind: str, symbol: str, side: str, *,
                    amount: float | None = None, shares: float | None = None, price: float = 0) -> dict:
        if self.j.open_intents():
            raise NeedsReview("Hay una operación anterior sin confirmar.")
        holdings, known = await self.api.holdings(), await self.api.trades()
        before = {"cash": holdings.get("USD", 0.0), "shares": holdings.get(symbol, 0.0),
                  "uuids": [t["uuid"] for t in known], "price": price}
        iid = self.j.new_intent(mandate, kind, symbol, side, amount, shares, before)
        size = f"${amount:.2f}" if amount is not None else f"{shares:g} acciones"
        verb = "compra" if side == "BUY" else "venta"
        self.j.log("orden", f"Enviando {verb} de {size} de {symbol}", intent=iid)
        try:
            ack = await self.api.create_trade(symbol, side, amount=amount, shares=shares)
        except WallbitError as exc:
            self.j.set_intent(iid, "REJECTED", error=str(exc))
            self.j.log("rechazo", f"Wallbit rechazó la orden: {exc}", intent=iid)
            return self.j.intent(iid)
        except AmbiguousWrite as exc:
            self.j.set_intent(iid, "UNKNOWN", error=str(exc))
            self.j.log("duda", f"{exc} No se reenvía: se busca en el historial.", intent=iid)
        else:
            self.j.set_intent(iid, "SENT", ack=ack.get("status"))
            self.j.log("orden", f"Wallbit recibió la orden ({ack.get('status', 'sin estado')}). Falta confirmarla.", intent=iid)
        return await self.reconcile(iid)

    def _match(self, intent: dict, trades: list[dict]) -> dict | None:
        uuid = intent["result"].get("uuid")
        if uuid:
            return next((t for t in trades if t["uuid"] == uuid), None)
        taken = set(intent["before"]["uuids"])
        taken |= {i["result"].get("uuid") for i in self.j.intents() if i["id"] != intent["id"]}
        by_amount = intent["amount"] is not None
        expected = intent["amount"] if by_amount else (intent["shares"] or 0) * intent["before"]["price"]
        exact = by_amount and intent["kind"] != "manual"  # a mano, la persona puede redondear
        tolerance = max(0.10, expected * (0.02 if exact else 0.15))
        fresh = [t for t in trades if t["uuid"] not in taken and abs(usd_of(t) - expected) <= tolerance]
        return min(fresh, key=lambda t: abs(usd_of(t) - expected)) if fresh else None

    async def check_once(self, iid: str) -> dict:
        """Una pasada de conciliación. Solo lee de Wallbit."""
        intent = self.j.intent(iid)
        tx = self._match(intent, await self.api.trades())
        if not tx:
            return intent
        holdings = await self.api.holdings()
        sign = 1 if intent["side"] == "BUY" else -1
        delta = (holdings.get(intent["symbol"], 0.0) - intent["before"]["shares"]) * sign
        status = str(tx.get("status", "")).upper()
        if intent["result"].get("uuid") != tx["uuid"]:
            self.j.set_intent(iid, intent["state"], uuid=tx["uuid"])
            self.j.log("prueba", f"Transacción encontrada en Wallbit ({status})", intent=iid, uuid=tx["uuid"])
        if status in DEAD:
            self.j.set_intent(iid, "REJECTED", tx_status=status)
            self.j.log("rechazo", f"Wallbit marcó la orden como {status}", intent=iid)
        elif status == "COMPLETED" and delta > EPS:
            info, usd = tx.get("trade_info") or {}, usd_of(tx)
            self.j.set_intent(
                iid, "FILLED", tx_status=status, shares=delta, usd=usd,
                price=float(info.get("share_price") or 0) or usd / delta,
                settled=info.get("settlement_date") or tx.get("created_at"),
                cash_before=intent["before"]["cash"], cash_after=holdings.get("USD", 0.0))
            self.j.log("confirmado", f"Ejecutada: {delta:.6f} acciones de {intent['symbol']} por ${usd:.2f}",
                       intent=iid, uuid=tx["uuid"])
        return self.j.intent(iid)

    async def reconcile(self, iid: str) -> dict:
        deadline = time.monotonic() + self.patience
        while True:
            try:
                intent = await self.check_once(iid)
                if intent["state"] in ("FILLED", "REJECTED"):
                    return intent
            except WallbitError as exc:
                self.j.log("aviso", f"No se pudo consultar: {exc}")
            if time.monotonic() >= deadline:
                raise NeedsReview("La orden no se confirmó a tiempo. Revísala en la app de Wallbit; Proofline no la repetirá.")
            await asyncio.sleep(self.poll)

    async def fund(self, mandate: str, amount: float) -> dict:
        """Pasa USD de la cuenta corriente a la de inversión, una sola vez."""
        if self.j.open_intents():
            raise NeedsReview("Hay una operación anterior sin confirmar.")
        cash = (await self.api.holdings()).get("USD", 0.0)
        iid = self.j.new_intent(mandate, "fund", "USD", "FUND", amount, None,
                                {"cash": cash, "shares": 0, "uuids": [], "price": 1})
        self.j.log("fondos", f"Moviendo ${amount:.2f} a la cuenta de inversión", intent=iid)
        try:
            await self.api.fund(amount)
            self.j.set_intent(iid, "SENT")
        except WallbitError as exc:
            self.j.set_intent(iid, "REJECTED", error=str(exc))
            self.j.log("rechazo", f"No se pudo mover el dinero: {exc}", intent=iid)
            return self.j.intent(iid)
        except AmbiguousWrite as exc:
            self.j.set_intent(iid, "UNKNOWN", error=str(exc))
        deadline = time.monotonic() + min(self.patience, 300)
        while not await self.fund_arrived(iid):
            if time.monotonic() >= deadline:
                raise NeedsReview("El traspaso a inversión aún no se refleja. Revísalo en la app de Wallbit.")
            await asyncio.sleep(self.poll)
        return self.j.intent(iid)

    async def fund_arrived(self, iid: str) -> bool:
        intent = self.j.intent(iid)
        try:
            cash = (await self.api.holdings()).get("USD", 0.0)
        except WallbitError:
            return False
        if cash < intent["before"]["cash"] + intent["amount"] * 0.99:
            return False
        self.j.set_intent(iid, "FILLED", usd=intent["amount"], cash_after=cash)
        self.j.log("fondos", f"Dinero disponible para invertir: ${cash:.2f}", intent=iid)
        return True

    async def sweep(self) -> None:
        """Conciliación de fondo: resuelve lo pendiente leyendo, sin operar."""
        for i in self.j.open_intents():
            if i["kind"] == "fund":
                await self.fund_arrived(i["id"])
            else:
                await self.check_once(i["id"])
