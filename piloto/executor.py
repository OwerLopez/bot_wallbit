"""Ejecutor: envía una orden UNA vez y exige evidencia antes de darla por ejecutada.

La documentación de Wallbit no describe un identificador de orden ni idempotencia. Por eso:
  1. la intención se guarda en disco antes de enviar;
  2. jamás se reenvía: ante la duda se concilia contra historial, acciones y efectivo;
  3. cada campo se compara y, si Wallbit no lo entrega, se declara así;
  4. dos candidatas posibles, o cifras que no cuadran, dejan la orden en revisión.
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone

from .journal import Duplicate, Journal
from .wallbit import AmbiguousWrite, Wallbit, WallbitError

DONE = {"COMPLETED", "FILLED", "EXECUTED", "SETTLED"}
DEAD = {"REJECTED": "REJECTED", "FAILED": "REJECTED", "ERROR": "REJECTED", "DECLINED": "REJECTED",
        "CANCELLED": "CANCELLED", "CANCELED": "CANCELLED", "EXPIRED": "EXPIRED"}
FIAT = {"USD", "EUR", "ARS", "MXN", "USDC", "USDT", "BOB", "COP", "PEN", "DOP", "BRL", "PHP", "CLP", "GTQ", "PAB", "CRC"}
EPS = 1e-7
MARGIN = 0.05        # diferencia tolerada entre efectivo, acciones y precio
MISMATCH_LIMIT = 3   # lecturas seguidas que no cuadran antes de pedir revisión


class NeedsReview(Exception):
    """Hay una operación sin confirmar: se bloquea cualquier orden nueva."""


def _code(tx: dict, side: str) -> str:
    value = tx.get(f"{side}_currency")
    return str((value or {}).get("code", "") if isinstance(value, dict) else value or "").upper()


def read_tx(tx: dict) -> dict:
    """Extrae lo que Wallbit entregue de una transacción. Lo ausente queda en None."""
    info = tx.get("trade_info") or {}
    if not isinstance(info, dict):
        raise WallbitError("Detalle de operación ilegible.")
    src, dst = _code(tx, "source"), _code(tx, "dest")
    stock = next((c for c in (src, dst) if c and c not in FIAT), None)
    symbol = info.get("symbol") or tx.get("symbol") or stock
    side = info.get("direction") or tx.get("direction") or (("BUY" if stock == dst else "SELL") if stock else None)
    a = Wallbit._number(tx.get("source_amount") or 0)
    b = Wallbit._number(tx.get("dest_amount") or 0)
    currency = (src if side == "BUY" else dst) or info.get("currency") or tx.get("currency")
    usd = (a if side == "BUY" else b) if currency else max(a, b)
    quantity = info.get("shares") or (b if dst == symbol else a if src == symbol else None)
    try:
        at = datetime.fromisoformat(str(tx.get("created_at")).replace("Z", "+00:00"))
        at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
    except ValueError:
        at = None
    return {"uuid": tx.get("uuid"), "symbol": symbol and str(symbol).upper(), "side": side and str(side).upper(), "usd": usd, "at": at,
            "currency": currency, "shares": Wallbit._number(quantity or 0) or None,
            "price": Wallbit._number(info.get("share_price") or 0) or None,
            "status": str(tx.get("status", "")).upper(), "settled": info.get("settlement_date")}


class Executor:
    def __init__(self, api: Wallbit, journal: Journal, *, poll: float = 5, patience: float = 900):
        self.api, self.j, self.poll, self.patience = api, journal, poll, patience

    async def snapshot(self, symbol: str) -> dict:
        """Foto previa: efectivo total (así un traspaso interno no confunde), acciones e historial conocido."""
        holdings, checking, known = await asyncio.gather(self.api.holdings(), self.api.checking(), self.api.trades())
        return {"cash": holdings.get("USD", 0.0), "checking": checking, "total": holdings.get("USD", 0.0) + checking,
                "shares": holdings.get(symbol, 0.0), "uuids": [t["uuid"] for t in known]}

    async def order(self, mandate: str, kind: str, symbol: str, side: str, *, amount: float | None = None,
                    shares: float | None = None, price: float = 0, plan: str = "") -> dict:
        before = {**await self.snapshot(symbol), "price": price}
        try:
            iid = self.j.new_intent(mandate, kind, symbol, side, amount, shares, before, plan=plan)
        except Duplicate as exc:
            raise NeedsReview(str(exc)) from exc
        size = f"${amount:.2f}" if amount is not None else f"{shares:g} acciones"
        self.j.log("orden", f"Enviando {'compra' if side == 'BUY' else 'venta'} de {size} de {symbol}", intent=iid, plan=plan)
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
            order_id = next((ack[k] for k in ("uuid", "id", "order_id") if ack.get(k)), None)
            self.j.set_intent(iid, "ACCEPTED", ack=ack.get("status"), order_id=order_id)
            self.j.log("orden", f"Wallbit recibió la orden ({ack.get('status', 'sin estado')}). Falta confirmarla.", intent=iid)
        return await self.reconcile(iid)

    # ---------- conciliación ----------
    def _candidates(self, intent: dict, trades: list[dict]) -> list[dict]:
        bound = intent["result"].get("uuid")
        if bound:
            return [t for t in trades if t["uuid"] == bound]
        if order_id := intent["result"].get("order_id"):
            return [t for t in trades if order_id in (t["uuid"], t.get("order_id"))]
        taken = set(intent["before"]["uuids"])
        taken |= {i["result"].get("uuid") for i in self.j.intents() if i["id"] != intent["id"]}
        by_amount = intent["amount"] is not None
        expected = intent["amount"] if by_amount else (intent["shares"] or 0) * intent["before"]["price"]
        exact = by_amount and intent["kind"] != "manual"  # a mano, la persona puede redondear
        tolerance = max(0.10, expected * (0.02 if exact else 0.15))
        since = datetime.fromisoformat(intent["created"])
        out = []
        for t in trades:
            f = read_tx(t)
            if (t["uuid"] not in taken and abs(f["usd"] - expected) <= tolerance and f["symbol"] in (None, intent["symbol"])
                    and f["side"] in (None, intent["side"]) and (f["at"] is None or f["at"] >= since)):
                out.append(t)
        return out

    async def check_once(self, iid: str) -> dict:
        """Una pasada de conciliación. Solo lee de Wallbit."""
        intent = self.j.intent(iid)
        found = self._candidates(intent, await self.api.trades())
        if not found:
            return intent
        if len(found) > 1:
            if intent["state"] != "DIVERGENT":
                self.j.set_intent(iid, "DIVERGENT", error="Hay más de una transacción posible en tu historial.",
                                  candidates=[t["uuid"] for t in found])
                self.j.log("revision", "Dos transacciones podrían ser esta orden: no se confirma ninguna.", intent=iid)
            return self.j.intent(iid)

        tx, symbol, before = read_tx(found[0]), intent["symbol"], intent["before"]
        created = datetime.fromisoformat(intent["created"])
        expires = before.get("expires")
        within_window = bool(tx["at"] and created <= tx["at"] <= datetime.now(timezone.utc)
                             and (not expires or tx["at"] <= datetime.fromisoformat(expires)))
        if intent["result"].get("uuid") != tx["uuid"]:
            self.j.set_intent(iid, intent["state"], uuid=tx["uuid"])
            self.j.log("prueba", f"Transacción encontrada en Wallbit ({tx['status']})", intent=iid, uuid=tx["uuid"])
        holdings, checking = await asyncio.gather(self.api.holdings(), self.api.checking())
        sign = 1 if intent["side"] == "BUY" else -1
        delta = (holdings.get(symbol, 0.0) - before["shares"]) * sign
        cash = (before["total"] - holdings.get("USD", 0.0) - checking) * sign
        price = tx["price"] or (tx["usd"] / tx["shares"] if tx["shares"] else before.get("price", 0))
        worth = delta * price
        slack = max(0.05, worth * MARGIN)
        done, dead = tx["status"] in DONE, DEAD.get(tx["status"])

        if delta <= EPS:  # las acciones aún no se reflejan
            if dead:
                self.j.set_intent(iid, dead, tx_status=tx["status"])
                self.j.log("rechazo", f"Wallbit marcó la orden como {tx['status']}", intent=iid)
            elif not done and intent["state"] in ("SENDING", "UNKNOWN", "WAITING"):
                self.j.set_intent(iid, "ACCEPTED", tx_status=tx["status"])
            return self.j.intent(iid)
        if not (done or dead or "PARTIAL" in tx["status"]):
            return self.j.intent(iid)

        fields = [
            self._field("Activo", symbol, tx["symbol"], tx["symbol"] == symbol),
            self._field("Lado", intent["side"], tx["side"], tx["side"] == intent["side"]),
            self._field("Moneda", "USD", tx["currency"], tx["currency"] == "USD"),
            self._field("Fecha", f"desde {intent['created']}", tx["at"] and tx["at"].isoformat(), within_window),
            self._field("Cantidad informada", f"{delta:.8f}", tx["shares"],
                        bool(tx["shares"] and abs(tx["shares"] - delta) <= max(EPS, delta * 0.001))),
            self._field("Acciones en tu cuenta", f"{worth / price if price else 0:.6f}", f"{delta:.6f}",
                        not tx["shares"] or abs(tx["shares"] - delta) <= max(EPS, delta * 0.001)),
            self._field("Importe", f"${tx['usd']:.2f}", f"${worth:.2f} en acciones",
                        not done or abs(tx["usd"] - worth) <= slack),
            self._field("Efectivo", f"${worth:.2f}", f"${cash:.2f}", abs(cash - worth) <= slack),
        ]
        if done and intent["amount"] is not None:
            fields.append(self._field("Nominal aprobado", f"{intent['amount']:.2f}", f"{tx['usd']:.2f}",
                                      abs(tx["usd"] - intent["amount"]) <= 0.005))
        if done and intent["shares"] is not None:
            fields.append(self._field("Cantidad aprobada", intent["shares"], delta,
                                      abs(delta - intent["shares"]) <= EPS))
        if any(f["ok"] is not True for f in fields):
            misses = intent["result"].get("misses", 0) + 1
            state = "DIVERGENT" if misses >= MISMATCH_LIMIT else intent["state"]
            why = "No cuadra: " + ", ".join(f["campo"].lower() for f in fields if f["ok"] is not True) + "."
            self.j.set_intent(iid, state, verified=False, misses=misses, evidence=fields, error=why)
            if state == "DIVERGENT" and intent["state"] != "DIVERGENT":
                self.j.log("revision", why + " No se confirma la orden.", intent=iid)
            return self.j.intent(iid)

        usd = tx["usd"] if done else round(worth, 2)
        self.j.record_fill(iid, delta, usd)
        state = "FILLED" if done else dead or "PARTIAL"
        self.j.set_intent(iid, state, tx_status=tx["status"], shares=delta, usd=usd, price=usd / delta, misses=0, error="",
                          verified=done, evidence=fields, settled=tx["settled"] or (tx["at"] and tx["at"].isoformat()),
                          outlay=round(cash, 4), fee=round(max(0.0, (cash - usd) * sign), 4),
                          cash_before=before["total"], cash_after=holdings.get("USD", 0.0) + checking)
        if state != intent["state"]:
            label = {"FILLED": "Ejecutada", "PARTIAL": "Ejecución parcial"}.get(state, f"Quedó {state} tras ejecutarse en parte")
            self.j.log("confirmado", f"{label}: {delta:.6f} acciones de {symbol} por ${usd:.2f}", intent=iid, uuid=tx["uuid"])
        return self.j.intent(iid)

    @staticmethod
    def _field(name: str, approved: str, reported: str | None, ok: bool) -> dict:
        """ok=None significa que Wallbit no entrega ese dato."""
        return {"campo": name, "esperado": approved, "wallbit": reported, "ok": ok if reported is not None else None}

    async def reconcile(self, iid: str) -> dict:
        deadline = time.monotonic() + self.patience
        while True:
            try:
                intent = await self.check_once(iid)
                if intent["state"] in ("FILLED", "REJECTED", "CANCELLED", "EXPIRED"):
                    return intent
                if intent["state"] == "DIVERGENT":
                    raise NeedsReview(f"{intent['result']['error']} Revísala en la app de Wallbit; Proofline no la repetirá.")
            except WallbitError as exc:
                self.j.log("aviso", f"No se pudo consultar: {exc}")
            if time.monotonic() >= deadline:
                if self.j.intent(iid)["state"] != "PARTIAL":
                    self.j.set_intent(iid, "UNKNOWN")
                raise NeedsReview("La orden no se confirmó a tiempo. Revísala en la app de Wallbit; Proofline no la repetirá.")
            await asyncio.sleep(self.poll)

    def settle_by_user(self, iid: str, executed: bool, shares_now: float) -> None:
        """La persona lo comprobó en la app. Queda como declarado, nunca como verificado."""
        i = self.j.intent(iid)
        if not executed:
            return self.j.set_intent(iid, "REJECTED", verified=False, error="Marcada por ti como no ejecutada")
        if i["kind"] == "fund":
            return self.j.set_intent(iid, "FILLED", verified=False, error="Declarado por ti")
        delta = (shares_now - i["before"]["shares"]) * (1 if i["side"] == "BUY" else -1)
        if delta <= EPS:
            raise ValueError("Wallbit aún no muestra ese cambio de acciones en tu cuenta.")
        usd = i["amount"] or delta * i["before"]["price"]
        self.j.record_fill(iid, delta, usd, estimated=True)
        self.j.set_intent(iid, "FILLED", verified=False, shares=delta, usd=usd, price=usd / delta, error="Declarada por ti; cifras estimadas")

    # ---------- traspaso ----------
    async def fund(self, mandate: str, amount: float, plan: str = "") -> dict:
        """Pasa USD de la cuenta corriente a la de inversión, una sola vez."""
        holdings, checking = await asyncio.gather(self.api.holdings(), self.api.checking())
        before = {"cash": holdings.get("USD", 0.0), "checking": checking, "shares": 0, "uuids": [], "price": 1}
        try:
            iid = self.j.new_intent(mandate, "fund", "USD", "FUND", amount, None, before, plan=plan)
        except Duplicate as exc:
            raise NeedsReview(str(exc)) from exc
        self.j.log("fondos", f"Moviendo ${amount:.2f} a la cuenta de inversión", intent=iid)
        try:
            await self.api.fund(amount)
            self.j.set_intent(iid, "ACCEPTED")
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
        """Exige que suba inversión y baje la cuenta corriente en el mismo monto."""
        i = self.j.intent(iid)
        try:
            holdings, checking = await asyncio.gather(self.api.holdings(), self.api.checking())
        except WallbitError:
            return False
        cash, need = holdings.get("USD", 0.0), i["amount"] * 0.99
        if cash < i["before"]["cash"] + need or checking > i["before"]["checking"] - need:
            return False
        self.j.set_intent(iid, "FILLED", usd=i["amount"], cash_after=cash, verified=True)
        self.j.log("fondos", f"Dinero disponible para invertir: ${cash:.2f}", intent=iid)
        return True

    async def sweep(self) -> None:
        """Conciliación de fondo: resuelve lo pendiente leyendo, sin operar."""
        for i in self.j.open_intents():
            if i["kind"] == "fund":
                await self.fund_arrived(i["id"])
            else:
                await self.check_once(i["id"])
