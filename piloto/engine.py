"""Motor: máquina de estados que lleva un mandato de principio a fin."""
from __future__ import annotations

import asyncio
import sys
import uuid
from datetime import datetime

from . import committee, market
from .config import Config
from .executor import EPS, Executor, NeedsReview
from .guardian import Verdict, review, validate_mandate
from .journal import Journal
from .wallbit import Wallbit, WallbitError

HOLD_EVERY = 30
CONFIRMATIONS = 3        # lecturas seguidas bajo el límite, con segunda fuente
CONFIRMATIONS_ALONE = 6  # si la segunda fuente no responde
RETRY = 15               # segundos; se duplica hasta 5 minutos
FATAL = {400, 401, 403, 404, 412, 422}  # reintentar no cambiaría nada


def keep_awake(on: bool) -> None:
    """Evita que Windows se suspenda mientras hay un mandato activo."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (1 if on else 0))


class Engine:
    def __init__(self, cfg: Config, journal: Journal | None = None, api: Wallbit | None = None):
        self.cfg = cfg
        self.j = journal or Journal(cfg.db_path)
        self.api = api or Wallbit(cfg.api_key, cfg.base_url)
        self.ex = Executor(self.api, self.j)
        self.state, self.message = "LISTO", "Esperando tu mandato."
        self.account: dict = {}
        self.position: dict = {}
        self.task: asyncio.Task | None = None
        self.analyzing = False

    # ---------- consultas ----------
    def set(self, state: str, message: str) -> None:
        if (state, message) != (self.state, self.message):
            self.state, self.message = state, message
            self.j.log("estado", f"{state}: {message}")

    async def refresh_account(self) -> dict:
        if not self.cfg.api_key:
            self.account = {"ok": False, "status": 401,
                            "error": "Falta vincular tu cuenta: ejecuta «python -m piloto conectar»."}
            return self.account
        try:
            checking, holdings, fee = await asyncio.gather(self.api.checking(), self.api.holdings(), self.api.fee_rate())
            self.account = {"ok": True, "checking": checking, "invest_cash": holdings.pop("USD", 0.0),
                            "holdings": holdings, "fee_pct": round(fee[0] * 100, 3)}
        except (WallbitError, KeyError, ValueError, TypeError, AttributeError) as exc:
            self.account = {"ok": False, "error": str(exc), "status": getattr(exc, "status", None)}
        return self.account

    async def background(self) -> None:
        await self.refresh_account()
        if not self.busy() and self.cfg.api_key and self.j.open_intents():
            try:
                await self.ex.sweep()
            except WallbitError:
                return
            if self.state == "REVISAR" and self._should_run() and not self.j.open_intents():
                self._start(self._cycle)  # la duda se resolvió: continúa vigilando

    def status(self) -> dict:
        m = self.j.get("mandate")
        return {"state": self.state, "message": self.message, "live": self.cfg.live, "hard_cap": self.cfg.hard_cap,
                "symbols": self.cfg.symbols, "ai": committee.credentials(), "account": self.account,
                "market_open": market.is_open(),
                "next_open": None if market.is_open() else market.next_open().isoformat(),
                "armed": bool(self.j.get("armed")), "running": self.busy(), "holding": self.holding_shares() > EPS,
                "mandate": m, "plan": self.j.get("plan"), "position": self.position,
                "intents": [self._public(i) for i in self.j.intents(m["id"])] if m else [],
                "open": [self._public(i) for i in self.j.open_intents()],
                "events": self.j.events(40), "chain_ok": self.j.verify_chain()}

    @staticmethod
    def _public(i: dict) -> dict:
        return {k: i[k] for k in ("id", "kind", "symbol", "side", "amount", "shares", "state", "created", "result")}

    def receipt(self) -> dict:
        m = self.j.get("mandate") or {}
        filled = [i for i in self.j.intents(m.get("id", "-")) if i["state"] == "FILLED" and i["side"] != "FUND"]
        keys = {"transaccion_wallbit": "uuid", "estado": "tx_status", "acciones": "shares", "usd": "usd", "precio": "price",
                "fecha": "settled", "efectivo_antes": "cash_before", "efectivo_despues": "cash_after"}
        return {"producto": "Proofline para Wallbit", "mandato": m, "decision": (self.j.get("plan") or {}).get("decision"),
                "operaciones": [{"tipo": i["kind"], "lado": i["side"], "simbolo": i["symbol"],
                                 **{name: i["result"].get(k) for name, k in keys.items()}} for i in filled],
                "inversion_verificada": any(i["side"] == "BUY" for i in filled),
                "bitacora_integra": self.j.verify_chain(),
                "huella_bitacora": (self.j.events(1) or [{"hash": ""}])[0]["hash"]}

    def _filled(self, side: str) -> list[dict]:
        m = self.j.get("mandate")
        return [i for i in self.j.intents(m["id"]) if i["side"] == side and i["state"] == "FILLED"] if m else []

    def holding_shares(self) -> float:
        bought = sum(i["result"]["shares"] for i in self._filled("BUY"))
        return max(0.0, bought - sum(i["result"]["shares"] for i in self._filled("SELL")))

    # ---------- plan (solo lectura) ----------
    async def make_plan(self, mandate: dict) -> Verdict:
        acc = await self.refresh_account()
        if not acc.get("ok"):
            raise WallbitError(acc["error"], acc.get("status"))
        data, news = await asyncio.gather(market.snapshot(self.cfg.symbols), market.headlines())
        decision = await committee.decide(self.cfg.symbols, data, news, mandate)
        asset, fee = await asyncio.gather(self.api.asset(decision["simbolo"]), self.api.fee_rate())
        if not self.cfg.live:  # en modo guiado compras en la app, que cobra 0.40% en Classic aunque la API cobre 0%
            fee = (max(fee[0], 0.004), fee[1])
        second = data.get(decision["simbolo"])
        bought = any(i["side"] == "BUY" and i["state"] != "REJECTED" for i in self.j.intents(mandate["id"]))
        verdict = review(mandate=mandate, decision=decision, symbols=self.cfg.symbols, hard_cap=self.cfg.hard_cap,
                         invest_cash=acc["invest_cash"], checking=acc["checking"],
                         wallbit_price=float(asset.get("price") or 0), second_price=second["price"] if second else None,
                         fee=fee, already_bought=bought)
        self.j.put("plan", {"decision": decision, "verdict": vars(verdict), "senales": data, "titulares": news})
        self.j.log("decision", f"{decision['fuente']} propone {decision['simbolo']}: {decision['razon']}")
        self.j.log("guardian", "Guardián: aprobado" if verdict.approved else "Guardián: rechazado. " + self._why(verdict))
        return verdict

    @staticmethod
    def _why(v: Verdict) -> str:
        return "; ".join(c["text"] for c in v.checks if not c["ok"])

    # ---------- control ----------
    def busy(self) -> bool:
        return self.analyzing or bool(self.task and not self.task.done())

    def _should_run(self) -> bool:
        assisted = (self.j.get("mandate") or {}).get("assisted")
        return bool(self.j.get("armed") and self.cfg.api_key and (self.cfg.live or assisted))

    def _start(self, job) -> None:
        self.task = asyncio.create_task(self._wrap(job))

    async def _cancel(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    def _new_mandate(self, amount: float, max_loss_pct: float, allow_funding: bool, text: str) -> dict:
        if self.busy():
            raise ValueError("Proofline ya está trabajando. Deténlo antes de empezar otro mandato.")
        if self.j.open_intents():
            raise ValueError("Hay una operación sin confirmar. Revísala primero.")
        if self.holding_shares() > EPS:
            raise ValueError("Proofline ya mantiene una inversión. Véndela antes de abrir otro mandato.")
        m = {"id": uuid.uuid4().hex[:8], "amount": round(amount, 2), "max_loss_pct": max_loss_pct,
             "allow_funding": allow_funding, "text": text[:200]}
        if error := validate_mandate(m, self.cfg.hard_cap):
            raise ValueError(error)
        self.j.put("mandate", m)
        self.j.put("plan", None)
        self.position = {}
        return m

    async def analyze(self, **kw) -> dict:
        m = self._new_mandate(**kw)
        self.j.put("armed", False)
        self.set("ANALIZANDO", "Leyendo tu cuenta y el mercado. No se envía ninguna orden.")
        self.analyzing = True  # impide que otra acción cambie el plan a medias
        try:
            v = await self.make_plan(m)
        except WallbitError as exc:
            self.set("LISTO", str(exc))
            raise ValueError(str(exc)) from exc
        finally:
            self.analyzing = False
        self.set("PLAN LISTO" if v.approved else "PLAN RECHAZADO", "Análisis terminado. No se movió dinero." if v.approved
                 else "El guardián rechazó el plan: " + self._why(v))
        return self.status()

    async def arm(self, assisted: bool = False, **kw) -> dict:
        """assisted: con clave de solo lectura, la persona compra en la app y Proofline verifica."""
        if not assisted and not self.cfg.live:
            raise ValueError("El dinero real está apagado. Actívalo con «python -m piloto conectar».")
        if assisted and not (await self.refresh_account()).get("ok"):
            raise ValueError(self.account["error"])
        m = {**self._new_mandate(**kw), "assisted": assisted}
        self.j.put("mandate", m)
        self.j.put("armed", True)
        self.j.log("mandato", f"Activado por el usuario: ${m['amount']:.2f}, pérdida máxima {m['max_loss_pct']:g}%")
        self._start(self._cycle)
        return self.status()

    async def resume(self) -> None:
        """Al reiniciar: primero concilia lo pendiente; nunca reenvía."""
        await self.refresh_account()
        if self._should_run():
            self.j.log("reinicio", "Proofline se reinició: revisa lo pendiente antes de continuar.")
            self._start(self._cycle)

    async def stop(self) -> dict:
        self.j.put("armed", False)
        await self._cancel()
        for i in self.j.open_intents():
            if i["kind"] == "manual":
                self.j.set_intent(i["id"], "REJECTED", error="Cancelada antes de detectar la compra")
        extra = " Tu inversión sigue en tu cuenta, pero ya no se vigila el límite de pérdida." if self.holding_shares() > EPS else ""
        self.set("DETENIDO", "Detenido por ti. No se enviarán más órdenes." + extra)
        return self.status()

    async def sell(self) -> dict:
        if not self.cfg.live:
            raise ValueError("El dinero real está apagado.")
        if self.holding_shares() <= EPS:
            raise ValueError("Proofline no tiene acciones compradas.")
        if self.j.open_intents():
            raise ValueError("Hay una operación sin confirmar.")
        if not market.is_open():
            raise ValueError("La bolsa está cerrada: la venta quedaría pendiente y no se puede cancelar por la API.")
        await self._cancel()
        self._start(lambda: self._exit("Venta pedida por ti"))
        return self.status()

    def resolve(self, intent_id: str) -> dict:
        """El usuario comprobó en la app de Wallbit que esa operación NO se ejecutó."""
        if self.busy():
            raise ValueError("Detén Proofline antes de marcarla.")
        if intent_id not in {i["id"] for i in self.j.open_intents()}:
            raise ValueError("Esa operación no está pendiente.")
        self.j.set_intent(intent_id, "REJECTED", error="Marcada por el usuario como no ejecutada")
        self.j.log("revision", "El usuario confirmó que la operación no se ejecutó.", intent=intent_id)
        self.set("LISTO", "Operación resuelta.")
        return self.status()

    # ---------- ciclo autónomo ----------
    async def _wrap(self, job) -> None:
        """Supervisor. Repetir el ciclo es seguro: la bitácora impide reenviar una orden ya intentada."""
        delay = RETRY
        keep_awake(True)
        try:
            while True:
                try:
                    return await job()
                except WallbitError as exc:
                    if exc.status in FATAL or not self._should_run():
                        return self.set("ERROR", str(exc))
                    self.set("REINTENTANDO", f"{exc} Vuelvo a probar en unos segundos; no se reenvía ninguna orden.")
                    await asyncio.sleep(delay)
                    delay = min(delay * 2, 300)
        except NeedsReview as exc:
            self.set("REVISAR", str(exc))
        except Exception as exc:  # frontera del proceso: informa y se detiene sin operar
            self.j.log("error", f"Fallo interno: {type(exc).__name__}: {exc}")
            self.set("ERROR", "Fallo interno. Proofline se detuvo sin enviar más órdenes.")
        finally:
            keep_awake(False)

    async def _wait_market(self) -> None:
        while not market.is_open():
            opens = market.next_open().astimezone()
            self.set("ESPERANDO APERTURA", f"La bolsa está cerrada. Compraré desde el {opens:%d/%m} a las {opens:%H:%M}.")
            left = (opens - datetime.now().astimezone()).total_seconds()
            await asyncio.sleep(min(20, max(1, left)))

    async def _cycle(self) -> None:
        m = self.j.get("mandate")
        mid = m["id"]
        if m.get("assisted"):
            return await self._assisted(m)
        await self._settle_pending()
        if self._filled("SELL"):
            return self._finish("La posición ya fue vendida.")

        if not self._filled("BUY"):
            if any(i["side"] == "BUY" for i in self.j.intents(mid)):
                return self._finish("Wallbit rechazó la compra de prueba. No se reintenta.", "ERROR")
            await self._wait_market()
            self.set("ANALIZANDO", "Evaluando el mercado y el riesgo.")
            v = await self.make_plan(m)
            if not v.approved:
                return self._finish("El guardián rechazó el plan: " + self._why(v), "ERROR")
            if v.funding:
                self.set("FONDEANDO", f"Moviendo ${v.funding:.2f} a tu cuenta de inversión.")
                if (await self.ex.fund(mid, v.funding))["state"] != "FILLED":
                    return self._finish("Wallbit no permitió mover el dinero.", "ERROR")
            if not market.is_open():
                return self._finish("La bolsa cerró antes de comprar. No se envió ninguna orden.", "ERROR")
            self.set("COMPRA DE PRUEBA", f"Comprando ${v.probe:.2f} de {v.symbol} para validar la ejecución.")
            probe = await self.ex.order(mid, "probe", v.symbol, "BUY", amount=v.probe)
            if probe["state"] != "FILLED":
                return self._finish(f"Wallbit rechazó la compra: {probe['result'].get('error', 'sin detalle')}", "ERROR")

        plan = self.j.get("plan")["verdict"]
        if plan["main"] and not any(i["kind"] == "main" for i in self.j.intents(mid)):
            await self._wait_market()
            self.set("COMPRA PRINCIPAL", f"Prueba confirmada. Invirtiendo ${plan['main']:.2f} en {plan['symbol']}.")
            main = await self.ex.order(mid, "main", plan["symbol"], "BUY", amount=plan["main"])
            if main["state"] != "FILLED":
                self.j.log("aviso", "La compra principal fue rechazada; se mantiene la de prueba.")
        self.j.log("victoria", "Inversión real completada y verificada en Wallbit.")
        await self._hold()

    async def _assisted(self, m: dict) -> None:
        """Con clave de solo lectura: propone, espera la compra hecha en la app y la verifica."""
        mid = m["id"]
        if not self._filled("BUY"):
            pending = next((i for i in self.j.open_intents() if i["mandate"] == mid), None)
            if not pending:
                await self._wait_market()
                self.set("ANALIZANDO", "Evaluando el mercado y el riesgo.")
                v = await self.make_plan(m)
                if not v.approved:
                    return self._finish("El guardián rechazó el plan: " + self._why(v), "ERROR")
                holdings, known = await asyncio.gather(self.api.holdings(), self.api.trades())
                iid = self.j.new_intent(mid, "manual", v.symbol, "BUY", v.total, None, {
                    "cash": holdings.get("USD", 0.0), "shares": holdings.get(v.symbol, 0.0),
                    "uuids": [t["uuid"] for t in known], "price": 0})
                self.j.set_intent(iid, "SENT")
                pending = self.j.intent(iid)
            plan = self.j.get("plan")["verdict"]
            move = f"pasa ${plan['funding']:.2f} a inversión y " if plan["funding"] else ""
            self.set("TU TURNO", f"En la app de Wallbit, {move}compra ${pending['amount']:.2f} de {pending['symbol']}. "
                                 "Lo detectaré y verificaré solo.")
            while pending["state"] != "FILLED":
                await asyncio.sleep(self.ex.poll * 3)
                try:
                    pending = await self.ex.check_once(pending["id"])
                except WallbitError as exc:
                    self.j.log("aviso", f"No se pudo consultar: {exc}")
                if pending["state"] == "REJECTED":
                    return self._finish("Wallbit rechazó la compra. Revísala en la app.", "ERROR")
        self.j.log("victoria", "Inversión real completada y verificada en Wallbit.")
        await self._hold()

    async def _settle_pending(self) -> None:
        for i in self.j.open_intents():
            self.set("CONCILIANDO", "Buscando en Wallbit una operación pendiente. No se reenvía.")
            if i["kind"] != "fund":
                await self.ex.reconcile(i["id"])
            elif not await self.ex.fund_arrived(i["id"]):
                raise NeedsReview("Hay un traspaso sin confirmar. Revísalo en la app de Wallbit.")

    async def _hold(self) -> None:
        m, symbol = self.j.get("mandate"), self.j.get("plan")["verdict"]["symbol"]
        limit, breaches, assisted = m["max_loss_pct"], 0, m.get("assisted")
        while True:
            try:
                price = float((await self.api.asset(symbol))["price"])
                alert = False
                if assisted and (await self.api.holdings()).get(symbol, 0.0) < self.holding_shares() * 0.01:
                    sold = self.holding_shares()
                    iid = self.j.new_intent(m["id"], "manual_exit", symbol, "SELL", None, sold, {})
                    self.j.set_intent(iid, "FILLED", shares=sold, price=price, usd=round(sold * price, 2),
                                      tx_status="PRECIO ESTIMADO")
                    self.position = {}
                    return self._finish("Ya vendiste la posición en la app.")
                shares, cost = self.holding_shares(), sum(i["result"]["usd"] for i in self._filled("BUY"))
                pnl = (shares * price / cost - 1) * 100 if cost else 0.0
                self.position = {"symbol": symbol, "shares": shares, "price": price, "cost": cost,
                                 "value": round(shares * price, 2), "pnl_pct": round(pnl, 3), "stop_pct": -limit}
                if market.is_open() and pnl <= -limit:
                    second = await market.yahoo(symbol)
                    agrees = second is None or abs(second["price"] / price - 1) <= 0.015
                    breaches = breaches + 1 if agrees else 0
                    need = CONFIRMATIONS if second else CONFIRMATIONS_ALONE
                    self.j.log("riesgo", f"Pérdida {pnl:.2f}%: lectura {breaches} de {need}")
                    alert = breaches >= need
                    if alert and not assisted:
                        return await self._exit(f"Límite de pérdida alcanzado ({pnl:.2f}%)")
                else:
                    breaches = 0
                if alert:
                    self.set("VENDE AHORA", f"{symbol} superó tu límite de pérdida de {limit:g}%. Véndelo en la app de Wallbit.")
                else:
                    self.set("INVERTIDO", f"Inversión verificada en {symbol}. Vigilando el límite de pérdida.")
            except WallbitError as exc:
                self.j.log("aviso", f"Sin datos por ahora: {exc}")
            await asyncio.sleep(HOLD_EVERY)

    async def _exit(self, reason: str) -> None:
        m, symbol = self.j.get("mandate"), self.j.get("plan")["verdict"]["symbol"]
        self.set("VENDIENDO", reason)
        owned = (await self.api.holdings()).get(symbol, 0.0)
        shares = min(owned, self.holding_shares())  # nunca vende acciones que ya tenías
        if shares <= EPS:
            return self._finish("Ya no hay acciones para vender.")
        price = float((await self.api.asset(symbol))["price"])
        r = await self.ex.order(m["id"], "exit", symbol, "SELL", shares=shares, price=price)
        if r["state"] == "FILLED":
            self.position = {}
            self._finish(f"Posición vendida. {reason}.")
        else:
            self._finish(f"Wallbit rechazó la venta: {r['result'].get('error', 'sin detalle')}. Vende desde la app.", "ERROR")

    def _finish(self, message: str, state: str = "TERMINADO") -> None:
        self.j.put("armed", False)
        self.set(state, message)
