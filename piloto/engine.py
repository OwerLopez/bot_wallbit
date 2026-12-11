"""Motor: máquina de estados que lleva un mandato de principio a fin."""
from __future__ import annotations

import asyncio
import hashlib
import json
import sys
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from . import committee, market
from .config import Config
from .executor import EPS, Executor, NeedsReview
from .guardian import Verdict, fee_for, review, validate_mandate
from .journal import Journal, now
from .wallbit import Wallbit, WallbitError

HOLD_EVERY = 30
CONFIRMATIONS = 3        # lecturas seguidas bajo el límite, con segunda fuente
RETRY = 15               # segundos; se duplica hasta 5 minutos
PLAN_TTL = 120           # segundos que vale una cotización aprobada
DRIFT = 0.01             # si el precio se mueve más que esto, hay que confirmar de nuevo
APP_FEE = 0.004          # comisión publicada por Wallbit (plan Classic) al comprar en la app
FATAL = {400, 401, 403, 404, 412, 422}  # reintentar no cambiaría nada


class PlanChanged(Exception):
    """Lo aprobado ya no es lo que se ejecutaría."""


def keep_awake(on: bool) -> None:
    """Evita que Windows se suspenda mientras hay un mandato activo."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (1 if on else 0))


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Engine:
    def __init__(self, cfg: Config, journal: Journal | None = None, api=None, sim: bool = False):
        self.cfg, self.sim = cfg, sim
        self.live = sim or cfg.live
        self.j = journal or Journal(cfg.account_path())
        self.api = api or Wallbit(cfg.api_key, cfg.base_url)
        self.ex = Executor(self.api, self.j)
        if sim:
            self.ex.poll, self.ex.patience = 2, 40
        self.state, self.message = "LISTO", "Dinos cuánto quieres invertir."
        self.account: dict = {}
        self.position: dict = {}
        self.watch: dict = {"on": False, "since": None, "price_at": None}
        self.task: asyncio.Task | None = None
        self.analyzing = False
        self.sync_lock = asyncio.Lock()

    # ---------- consultas ----------
    @property
    def linked(self) -> bool:
        return self.sim or bool(self.cfg.api_key)

    def open_now(self) -> bool:
        return self.sim or market.is_open()

    def set(self, state: str, message: str) -> None:
        if (state, message) != (self.state, self.message):
            self.state, self.message = state, message
            self.j.log("estado", f"{state}: {message}")

    async def refresh_account(self) -> dict:
        async with self.sync_lock:
            return await self._read_account()

    async def _read_account(self) -> dict:
        if not self.linked:
            self.account = {"ok": False, "status": 401, "error": "Conecta tu cuenta de Wallbit para ver tu saldo."}
            return self.account
        pen = self.account.get("pen")
        try:
            checking, holdings, fee = await asyncio.gather(self.api.checking(), self.api.holdings(), self.api.fee_rate())
            self.account = {"ok": True, "checking": checking, "invest_cash": holdings.pop("USD", 0.0), "holdings": holdings,
                            "fee_pct": round(fee[0] * 100, 3), "fixed_fee": fee[1], "at": now(), "pen": pen}
        except (WallbitError, KeyError, ValueError, TypeError, AttributeError) as exc:
            self.account = {"ok": False, "error": str(exc), "status": getattr(exc, "status", None), "pen": pen}
            return self.account
        try:
            self.account["pen"] = await self.api.rate() or pen
        except (WallbitError, KeyError, ValueError, TypeError, AttributeError):
            pass  # el cambio es informativo: conserva el último, que lleva su hora
        return self.account

    async def background(self) -> None:
        await self.refresh_account()
        if not self.busy() and self.linked and self.j.open_intents():
            try:
                await self.ex.sweep()
            except WallbitError:
                return
            if self.state == "REVISAR" and not self.j.open_intents():
                if self._should_run():
                    self._start(self._cycle)  # la duda se resolvió: continúa vigilando
                else:
                    self.set("LISTO", "La operación pendiente ya se resolvió.")

    def status(self) -> dict:
        m, is_open = self.j.get("mandate"), self.open_now()
        pending = [self._public(i) for i in self.j.open_intents()]
        return {"mode": "sim" if self.sim else "real", "state": self.state, "message": self.message, "live": self.live,
                "linked": self.linked, "hard_cap": self.cfg.hard_cap, "symbols": self.cfg.symbols,
                "ai": committee.credentials(), "account": self.account, "market_open": is_open,
                "next_open": None if is_open else market.next_open().isoformat(), "now": now(),
                "armed": bool(self.j.get("armed")), "running": self.busy(), "holding": self.holding_shares() > EPS,
                "paused": bool(self.j.get("paused")), "watch": self.watch, "mandate": m, "plan": self.j.get("plan"),
                "position": self.position, "intents": [self._public(i) for i in self.j.intents(m["id"])] if m else [],
                "open": pending, "reserved": round(sum(i["amount"] or 0 for i in pending if i["side"] == "BUY"), 2),
                "divergences": self.j.get("divergences", []), "events": self.j.events(40), "chain_ok": self.j.verify_chain()}

    @staticmethod
    def _public(i: dict) -> dict:
        return {k: i[k] for k in ("id", "mandate", "kind", "symbol", "side", "amount", "shares", "state", "created", "result", "plan")}

    def operations(self) -> list[dict]:
        """Historial de todas las órdenes, para exportar."""
        out = []
        for i in reversed(self.j.intents()):
            r = i["result"]
            out.append({"fecha": i["created"], "modo": "simulación" if self.sim else "real", "mandato": i["mandate"], "plan": i["plan"],
                        "operacion": i["kind"], "lado": i["side"], "activo": i["symbol"], "pedido_usd": i["amount"],
                        "estado": i["state"], "verificada": "sí" if r.get("verified") else "no", "acciones": r.get("shares"),
                        "usd": r.get("usd"), "precio": r.get("price"), "comision_usd": r.get("fee"), "transaccion": r.get("uuid"),
                        "nota": r.get("error", "")})
        return out

    def receipt(self) -> dict:
        m, plan = self.j.get("mandate") or {}, self.j.get("plan") or {}
        trades = [i for i in self.j.intents(m.get("id", "-")) if i["side"] in ("BUY", "SELL") and i["result"].get("shares")]
        purchases = [i for i in self.j.intents(m.get("id", "-")) if i["side"] == "BUY"]
        verified = bool(purchases) and all(i["state"] == "FILLED" and i["result"].get("verified") for i in purchases)
        verified = verified and not self.j.open_intents() and not self.j.get("divergences") and self.j.verify_chain()
        if plan.get("ticket", {}).get("principal") and not m.get("assisted"):
            verified = verified and any(i["kind"] == "main" for i in purchases)
        last = (self.j.events(1) or [{"hash": ""}])[0]
        keys = {"transaccion_wallbit": "uuid", "acciones": "shares", "usd": "usd", "precio": "price", "comision_usd": "fee",
                "salio_de_tu_cuenta": "outlay", "fecha": "settled", "efectivo_antes": "cash_before", "efectivo_despues": "cash_after"}
        return {"producto": "Proofline (independiente, no es un producto de Wallbit)",
                "modo": "SIMULACIÓN: dinero ficticio" if self.sim else "REAL", "generado": now(), "mandato": m,
                "plan_aprobado": plan.get("ticket"), "decision": plan.get("decision"),
                "operaciones": [{"tipo": i["kind"], "lado": i["side"], "simbolo": i["symbol"], "estado": i["state"],
                                 "verificada": bool(i["result"].get("verified")),
                                 **{name: i["result"].get(k) for name, k in keys.items()},
                                 "evidencia": i["result"].get("evidence", []), "nota": i["result"].get("error", "")} for i in trades],
                "inversion_verificada": bool(verified) and not self.sim, "simulacion_verificada": bool(verified) and self.sim,
                "diferencias": self.j.get("divergences", []),
                "integridad_local": self.j.verify_chain(), "huella_local": last["hash"],
                "alcance": "La huella detecta cambios en esta bitácora local. La prueba externa es la transacción en tu cuenta de Wallbit."}

    def holding_shares(self) -> float:
        """Solo lo atribuido al mandato, nunca lo que ya tenías."""
        if not (m := self.j.get("mandate")):
            return 0.0
        bought, sold = (self.j.filled(mandate=m["id"], side=s)[0] for s in ("BUY", "SELL"))
        return float(max(Decimal(0), bought - sold))

    def _cost(self, mid: str) -> tuple[float, float]:
        """Costo total con comisión observada, y la parte que corresponde a lo que aún se mantiene."""
        bought, usd = self.j.filled(mandate=mid, side="BUY")
        fees = sum(i["result"].get("fee") or 0 for i in self.j.intents(mid) if i["side"] == "BUY")
        total = float(usd) + fees
        return total, total * (self.holding_shares() / float(bought) if bought else 0)

    # ---------- plan (solo lectura) ----------
    async def make_plan(self, mandate: dict) -> Verdict:
        acc = await self.refresh_account()
        if not acc.get("ok"):
            raise WallbitError(acc["error"], acc.get("status"))
        chosen = mandate.get("symbol")  # la persona puede elegir el activo; si no, propone el comité
        allowed = (chosen,) if chosen else self.cfg.symbols
        data, news = await asyncio.gather(market.snapshot(allowed), market.headlines())
        decision = ({"fuente": "Tu elección", "simbolo": chosen, "fraccion": 1.0, "razon": "Activo elegido por ti.", "en_contra": ""}
                    if chosen else await committee.decide(self.cfg.symbols, data, news, mandate))
        symbol = decision["simbolo"]
        asset, fee = await asyncio.gather(self.api.asset(symbol), self.api.fee_rate())
        if not self.live:  # en modo guiado compras en la app, cuya tarifa puede ser mayor que la de la API
            fee = (max(fee[0], APP_FEE), fee[1])
        second, price = data.get(symbol), float(asset.get("price") or 0)
        verdict = review(mandate=mandate, decision=decision, symbols=allowed, hard_cap=self.cfg.hard_cap,
                         invest_cash=acc["invest_cash"], checking=acc["checking"], wallbit_price=price,
                         second_price=second["price"] if second else None, fee=fee,
                         stale="El precio de la segunda fuente está atrasado" if second and not self.sim and market.is_stale(second) else "",
                         already_bought=any(i["side"] == "BUY" and i["state"] != "REJECTED" for i in self.j.intents(mandate["id"])))
        if not self.live and verdict.approved:
            verdict.probe, verdict.main = verdict.total, 0.0
            verdict.fee_usd = fee_for(verdict.total, fee)
            verdict.outlay = round(verdict.total + verdict.fee_usd, 2)
            verdict.even_pct = round(2 * verdict.fee_usd / verdict.total * 100, 2)
        ticket = {"mandato": mandate["id"], "simbolo": symbol, "lado": "BUY", "tipo": "MARKET", "precio": price,
                  "precio_hora": now(), "segundo_precio": second and second["price"], "segundo_hora": second and second.get("at"),
                  "traspaso": verdict.funding, "prueba": verdict.probe, "principal": verdict.main, "total": verdict.total,
                  "canal": "sim" if self.sim else "api" if self.live else "app", "fijo": fee[1], "comision": verdict.fee_usd, "comision_pct": round(fee[0] * 100, 3), "desembolso": verdict.outlay,
                  "equilibrio_pct": verdict.even_pct, "vence": (utcnow() + timedelta(seconds=PLAN_TTL)).isoformat(timespec="seconds")}
        ticket["id"] = hashlib.sha256(json.dumps(ticket, sort_keys=True).encode()).hexdigest()[:16]
        self.j.put("plan", {"ticket": ticket, "decision": decision, "verdict": vars(verdict), "titulares": news,
                            "senales": {k: v and {x: y for x, y in v.items() if x not in {"serie", "serie_fechas"}} for k, v in data.items()}})
        self.j.log("decision", f"{decision['fuente']} propone {symbol}: {decision['razon']}")
        self.j.log("guardian", "Guardián: aprobado" if verdict.approved else "Guardián: rechazado. " + self._why(verdict), plan=ticket["id"])
        return verdict

    @staticmethod
    def _why(v: Verdict) -> str:
        return "; ".join(c["text"] for c in v.checks if not c["ok"])

    def _valid_window(self, ticket: dict) -> None:
        if self.j.get("paused"):
            raise PlanChanged("Pausaste las órdenes nuevas.")
        if not self.open_now():
            raise PlanChanged("La bolsa cerró.")
        if utcnow() >= datetime.fromisoformat(ticket["vence"]):
            raise PlanChanged("La cotización venció.")

    async def _recheck(self, ticket: dict, amount: float) -> None:
        """Justo antes de cada orden: lo aprobado sigue siendo cierto y cabe en el presupuesto."""
        self._valid_window(ticket)
        asset, fee, holdings = await asyncio.gather(self.api.asset(ticket["simbolo"]), self.api.fee_rate(), self.api.holdings())
        price = float(asset.get("price") or 0)
        if not price or abs(price / ticket["precio"] - 1) > DRIFT:
            raise PlanChanged(f"El precio de {ticket['simbolo']} pasó de ${ticket['precio']:,.2f} a ${price:,.2f}.")
        if not self.live:
            fee = (max(fee[0], APP_FEE), fee[1])
        if round(fee[0] * 100, 3) > ticket["comision_pct"] or fee[1] > ticket.get("fijo", 0):
            raise PlanChanged("La comisión subió.")
        if not self.sim:
            second = await market.quote(ticket["simbolo"])
            if market.is_stale(second) or not second.get("price") or abs(price / second["price"] - 1) > 0.03:
                raise PlanChanged("Falta una segunda cotización reciente y consistente.")
        self._valid_window(ticket)
        cost = amount + fee_for(amount, fee) if amount else 0
        available = holdings.get("USD", 0.0)
        if ticket["traspaso"] and not self.live:
            available += min(ticket["traspaso"], await self.api.checking())
        if cost > available + 0.001:
            raise PlanChanged("Ya no alcanza el saldo en tu cuenta de inversión.")
        if self._cost(ticket["mandato"])[0] + cost > min(ticket["desembolso"], self.j.get("mandate")["amount"]) + 0.001:
            raise PlanChanged("El costo total superaría tu mandato.")

    # ---------- control ----------
    def busy(self) -> bool:
        return self.analyzing or bool(self.task and not self.task.done())

    def _should_run(self) -> bool:
        assisted = (self.j.get("mandate") or {}).get("assisted")
        return bool(self.j.get("armed") and self.linked and (self.live or assisted))

    def _start(self, job) -> None:
        self.task = asyncio.create_task(self._wrap(job))

    async def _cancel(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    def _new_mandate(self, amount: float, max_loss_pct: float, allow_funding: bool, text: str, symbol: str = "") -> dict:
        if self.busy():
            raise ValueError("Proofline ya está trabajando. Deténlo antes de empezar otro mandato.")
        if self.j.open_intents():
            raise ValueError("Hay una operación sin confirmar. Revísala primero.")
        if self.holding_shares() > EPS:
            raise ValueError("Proofline ya mantiene una inversión. Véndela antes de abrir otro mandato.")
        m = {"id": uuid.uuid4().hex[:8], "amount": round(amount, 2), "max_loss_pct": max_loss_pct,
             "allow_funding": allow_funding, "text": text[:200], "symbol": symbol, "created": now()}
        if error := validate_mandate(m, self.cfg.hard_cap):
            raise ValueError(error)
        for key, value in (("mandate", m), ("plan", None), ("divergences", [])):
            self.j.put(key, value)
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
        self.set("PLAN LISTO" if v.approved else "PLAN RECHAZADO", "Revisa el plan. Todavía no se movió dinero." if v.approved
                 else "El guardián rechazó el plan: " + self._why(v))
        return self.status()

    async def arm(self, plan_id: str) -> dict:
        """Ejecuta exactamente el plan que la persona vio y aprobó."""
        if not self.live:
            raise ValueError("Las órdenes reales están apagadas en esta instalación.")
        if self.j.get("paused") or not self.linked:
            raise ValueError("Revisa la conexión y la pausa de órdenes.")
        if self.busy() or self.j.open_intents():
            raise ValueError("Proofline ya está trabajando o hay una operación sin confirmar.")
        plan, m = self.j.get("plan") or {}, self.j.get("mandate")
        ticket = plan.get("ticket") or {}
        if not m or ticket.get("id") != plan_id or ticket.get("canal") != ("sim" if self.sim else "api"):
            raise ValueError("El plan cambió. Revísalo y confirma de nuevo.")
        if not plan["verdict"]["approved"]:
            raise ValueError("El guardián rechazó este plan.")
        if utcnow() > datetime.fromisoformat(ticket["vence"]):
            raise ValueError("La cotización venció. Analiza otra vez para confirmar con el precio actual.")
        if not self.open_now():
            raise ValueError("La bolsa está cerrada. Aprueba el plan cuando abra, con el precio de ese momento.")
        if not self.j.consume_plan(plan_id):
            raise ValueError("Ese plan ya se usó.")
        self.j.put("armed", True)
        self.j.log("mandato", f"Aprobaste el plan {plan_id}: hasta ${ticket['desembolso']:.2f} en {ticket['simbolo']}", plan=plan_id)
        self._start(self._cycle)
        return self.status()

    async def guide(self, plan_id: str) -> dict:
        """Vincula la compra manual a la cotización que se revisó en el panel."""
        if self.live or not self.linked or self.busy() or self.j.open_intents() or self.holding_shares() > EPS:
            raise ValueError("La cuenta no está disponible para iniciar una guía.")
        plan, mandate = self.j.get("plan") or {}, self.j.get("mandate")
        ticket = plan.get("ticket") or {}
        if (not mandate or ticket.get("id") != plan_id or ticket.get("canal") != "app"
                or ticket.get("mandato") != mandate["id"] or not plan["verdict"]["approved"]):
            raise ValueError("El plan cambió o fue rechazado. Revisa el análisis.")
        self.analyzing = True
        try:
            await self._recheck(ticket, ticket["total"])
            before = await self.ex.snapshot(ticket["simbolo"])
            self._valid_window(ticket)
            if self.j.get("plan") != plan or not self.j.consume_plan(plan_id):
                raise ValueError("El plan ya se usó o cambió.")
            self.j.new_intent(mandate["id"], "manual", ticket["simbolo"], "BUY", ticket["total"], None,
                              {**before, "price": ticket["precio"], "expires": ticket["vence"]},
                              plan=plan_id, state="WAITING")
            self.j.put("mandate", {**mandate, "assisted": True})
            self.j.put("armed", True)
            self.j.log("mandato", "Guía de compra manual activada.", plan=plan_id)
            self._start(self._cycle)
        except (WallbitError, PlanChanged) as exc:
            raise ValueError(f"{exc} Vuelve a analizar antes de operar.") from exc
        finally:
            self.analyzing = False
        return self.status()

    async def assist(self, **kw) -> dict:
        """Entrada local heredada para iniciar una guía de solo lectura."""
        if not self.open_now():
            self.set("ESPERANDO APERTURA", "Analiza de nuevo al abrir la bolsa para revisar el precio vigente.")
            return self.status()
        await self.analyze(**kw)
        return await self.guide(self.j.get("plan")["ticket"]["id"])

    async def resume(self) -> None:
        """Al reiniciar: primero concilia lo pendiente; nunca reenvía."""
        await self.refresh_account()
        if self._should_run():
            self.j.log("reinicio", "Proofline se reinició: revisa lo pendiente antes de continuar.")
            self._start(self._cycle)
        elif self.j.open_intents():
            self.set("REVISAR", "Hay una operación sin confirmar.")

    def pause(self, on: bool) -> dict:
        """Frena compras y ventas automáticas. La vigilancia y los avisos siguen."""
        self.j.put("paused", on)
        self.j.log("freno", "Órdenes nuevas en pausa. La vigilancia sigue." if on else "Órdenes nuevas permitidas otra vez.")
        return self.status()

    async def stop(self) -> dict:
        self.j.put("armed", False)
        await self._cancel()
        for i in self.j.open_intents():
            if i["kind"] == "manual" and i["state"] == "WAITING":
                self.j.set_intent(i["id"], "CANCELLED", error="Detenida antes de detectar la compra")
        self._watching(False)
        notes = ["Detenido por ti. No se enviarán más órdenes."]
        if self.j.open_intents():
            notes.append("Hay una orden ya enviada: Proofline no puede cancelarla; hazlo en la app de Wallbit.")
        if self.holding_shares() > EPS:
            notes.append("Tu inversión sigue abierta y ya no se vigila el límite de pérdida.")
        self.set("DETENIDO", " ".join(notes))
        return self.status()

    async def sell(self) -> dict:
        if not self.live or (self.j.get("mandate") or {}).get("assisted"):
            raise ValueError("Con clave de solo lectura, vende desde la app de Wallbit. Proofline lo detectará.")
        if self.holding_shares() <= EPS:
            raise ValueError("Proofline no tiene acciones compradas.")
        if self.j.open_intents():
            raise ValueError("Hay una operación sin confirmar.")
        if not self.open_now():
            raise ValueError("La bolsa está cerrada: la venta quedaría pendiente hasta la apertura.")
        await self._cancel()
        self.j.put("armed", True)  # si falla la red, el supervisor sigue conciliando
        self._start(lambda: self._exit("Venta pedida por ti"))
        return self.status()

    async def resolve(self, intent_id: str, executed: bool) -> dict:
        """La persona comprobó en la app de Wallbit qué pasó con esa operación."""
        if self.busy():
            raise ValueError("Detén Proofline antes de resolverla.")
        intent = next((i for i in self.j.open_intents() if i["id"] == intent_id), None)
        if not intent:
            raise ValueError("Esa operación no está pendiente.")
        try:
            shares = (await self.api.holdings()).get(intent["symbol"], 0.0) if executed else 0.0
        except WallbitError as exc:
            raise ValueError(str(exc)) from exc
        self.ex.settle_by_user(intent_id, executed, shares)
        self.j.log("revision", f"Declaraste que la operación {'sí' if executed else 'no'} se ejecutó.", intent=intent_id)
        self.j.put("armed", False)
        self.set("LISTO", "Operación resuelta con lo que declaraste.")
        if self.holding_shares() > EPS:
            self.j.put("armed", True)
            self._start(self._hold)
        return self.status()

    # ---------- ciclo autónomo ----------
    async def _wrap(self, job) -> None:
        """Supervisor. Repetir el ciclo es seguro: la base de datos impide reenviar una etapa ya enviada."""
        delay = RETRY
        keep_awake(True)
        try:
            while True:
                try:
                    return await job()
                except WallbitError as exc:
                    if exc.status in FATAL or not self._should_run():
                        return self._finish(str(exc), "ERROR")
                    self._watching(False)
                    self.set("REINTENTANDO", f"{exc} Vuelvo a probar en unos segundos; no se reenvía ninguna orden.")
                    await asyncio.sleep(delay)
                    delay = min(delay * 2, 300)
        except NeedsReview as exc:
            self.set("REVISAR", str(exc))
        except Exception as exc:  # frontera del proceso: informa y se detiene sin operar
            self.j.log("error", f"Fallo interno: {type(exc).__name__}")
            self.set("ERROR", "Fallo interno. Proofline se detuvo sin enviar más órdenes.")
        finally:
            self._watching(False)
            keep_awake(False)

    def _watching(self, on: bool) -> None:
        if self.watch["on"] != on:
            self.watch = {**self.watch, "on": on, "since": now()}

    async def _wait_market(self) -> None:
        while not self.open_now():
            opens = market.next_open().astimezone()
            self.set("ESPERANDO APERTURA", f"La bolsa está cerrada. Seguiré el {opens:%d/%m} a las {opens:%H:%M}.")
            left = (opens - datetime.now().astimezone()).total_seconds()
            await asyncio.sleep(min(20, max(1, left)))

    async def _cycle(self) -> None:
        m = self.j.get("mandate")
        mid = m["id"]
        if m.get("assisted"):
            return await self._assisted(m)
        if not self.live:
            return self._finish("Revisa la configuración de ejecución.", "REVISAR")
        await self._settle_pending()
        if self.holding_shares() <= EPS and self.j.filled(mandate=mid, side="SELL")[0]:
            return self._finish("La posición ya fue vendida.")

        ticket = self.j.get("plan")["ticket"]
        sent = {i["kind"]: i for i in self.j.intents(mid)}
        symbol, plan = ticket["simbolo"], ticket["id"]
        if "probe" not in sent:
            try:
                if ticket["traspaso"] and "fund" not in sent:
                    self._valid_window(ticket)
                    await self._recheck({**ticket, "traspaso": 0}, 0)
                    self._valid_window(ticket)
                    self.set("PASANDO FONDOS", f"Moviendo ${ticket['traspaso']:.2f} a tu cuenta de inversión.")
                    if (await self.ex.fund(mid, ticket["traspaso"], plan))["state"] != "FILLED":
                        return self._finish("Wallbit no permitió mover el dinero.", "ERROR")
                await self._recheck(ticket, ticket["prueba"])
            except PlanChanged as exc:
                return self._finish(f"{exc} No se envió la compra. Analiza otra vez para confirmar.", "CONFIRMAR DE NUEVO")
            self.set("COMPRANDO", f"Compra de prueba: ${ticket['prueba']:.2f} de {symbol}.")
            sent["probe"] = await self.ex.order(mid, "probe", symbol, "BUY", amount=ticket["prueba"], price=ticket["precio"], plan=plan)

        probe = sent["probe"]
        if self.holding_shares() <= EPS:
            return self._finish(f"Wallbit no ejecutó la compra: {probe['result'].get('error') or probe['state']}", "ERROR")
        if probe["state"] == "FILLED" and ticket["principal"] and "main" not in sent:
            try:
                await self._recheck(ticket, ticket["principal"])
                self.set("COMPRANDO", f"Prueba confirmada. Comprando ${ticket['principal']:.2f} de {symbol}.")
                sent["main"] = await self.ex.order(mid, "main", symbol, "BUY", amount=ticket["principal"], price=ticket["precio"], plan=plan)
            except PlanChanged as exc:
                self.j.log("aviso", f"{exc} Se mantiene solo la compra de prueba.")
        for i in (probe, sent.get("main")):
            if i and i["state"] != "FILLED":
                self.j.log("aviso", f"Una compra quedó {i['state']}; cuenta solo lo ejecutado.")
        await self._hold()

    async def _assisted(self, m: dict) -> None:
        mid = m["id"]
        if not self.j.filled(mandate=mid, side="BUY")[0]:
            pending = next((i for i in self.j.open_intents() if i["mandate"] == mid), None)
            if not pending:
                return self._finish("La guía terminó. Revisa la operación antes de crear otro plan.", "REVISAR")
            t = self.j.get("plan")["ticket"]
            move = f"pasa ${t['traspaso']:.2f} a inversión y " if t["traspaso"] else ""
            self.set("TU TURNO", f"En la app de Wallbit, {move}compra ${pending['amount']:.2f} de {pending['symbol']}. Lo detectaré y verificaré.")
            while pending["state"] != "FILLED":
                if pending["state"] == "WAITING" and (utcnow() >= datetime.fromisoformat(t["vence"]) or not self.open_now()):
                    self.set("CONCILIANDO", "Guía vencida. Revisa si ya operaste en Wallbit antes de iniciar otro plan.")
                    raise NeedsReview("Guía vencida. Comprueba en Wallbit si ya compraste. La conciliación sigue activa.")
                await asyncio.sleep(self.ex.poll * 3)
                try:
                    pending = await self.ex.check_once(pending["id"])
                except WallbitError as exc:
                    self.j.log("aviso", f"No se pudo consultar: {exc}")
                if pending["state"] == "DIVERGENT":
                    raise NeedsReview(f"{pending['result']['error']} Revísala en la app de Wallbit.")
                if pending["state"] in ("REJECTED", "CANCELLED", "EXPIRED"):
                    if self.holding_shares() > EPS:
                        break
                    return self._finish("Wallbit no ejecutó la compra. Revísala en la app.", "ERROR")
        await self._hold()

    async def _settle_pending(self) -> None:
        for i in self.j.open_intents():
            self.set("CONCILIANDO", "Buscando en Wallbit una operación pendiente. No se reenvía.")
            if i["kind"] != "fund":
                await self.ex.reconcile(i["id"])
            elif not await self.ex.fund_arrived(i["id"]):
                raise NeedsReview("Hay un traspaso sin confirmar. Revísalo en la app de Wallbit.")

    # ---------- vigilancia ----------
    def _diverge(self, key: str, text: str) -> None:
        found = self.j.get("divergences", [])
        if key not in {d["key"] for d in found}:
            self.j.put("divergences", [*found, {"key": key, "text": text, "ts": now()}])
            self.j.log("diferencia", text)

    async def _external_moves(self, mid: str, symbol: str, price: float) -> None:
        """Operaciones hechas por fuera. Nunca se atribuyen en silencio al mandato."""
        owned, mine = (await self.api.holdings()).get(symbol, 0.0), self.holding_shares()
        first = next(i for i in self.j.intents(mid) if i["side"] == "BUY")
        expected = first["before"]["shares"] + mine
        if abs(owned - expected) > max(EPS, expected * 0.005):
            self._diverge(f"{symbol}:{owned:.6f}", f"Tu cuenta tiene {owned:.6f} acciones de {symbol} y Proofline esperaba {expected:.6f}. "
                                                   "Puede ser una operación tuya o un ajuste del activo.")
        if owned < mine * 0.995:  # falta parte de lo nuestro: se descuenta como estimado
            gone = mine - owned
            iid = self.j.new_intent(mid, f"external-{uuid.uuid4().hex[:6]}", symbol, "SELL", None, gone, {"shares": owned})
            self.j.record_fill(iid, gone, gone * price, estimated=True)
            self.j.set_intent(iid, "FILLED", shares=gone, usd=round(gone * price, 2), price=price, verified=False,
                              error="Venta hecha fuera de Proofline; importe estimado")
            self.j.log("diferencia", f"Salieron {gone:.6f} acciones de {symbol}. Importe estimado: ${gone * price:.2f}.")

    async def _hold(self) -> None:
        await self.refresh_account()
        m, symbol = self.j.get("mandate"), self.j.get("plan")["ticket"]["simbolo"]
        mid, limit, breaches = m["id"], m["max_loss_pct"], 0
        self.set("INVERTIDO", f"Inversión en {symbol}. Vigilando tu límite de pérdida.")
        while True:
            problem = ""
            try:
                price = float((await self.api.asset(symbol))["price"])
                await self._external_moves(mid, symbol, price)
                if self.holding_shares() <= EPS:
                    self.position = {}
                    await self.refresh_account()
                    return self._finish("La posición se vendió fuera de Proofline. El importe es estimado.")
                shares, (_, cost) = self.holding_shares(), self._cost(mid)
                pnl = (shares * price / cost - 1) * 100 if cost else 0.0
                self.position = {"symbol": symbol, "shares": shares, "price": price, "price_at": now(), "cost": round(cost, 2),
                                 "value": round(shares * price, 2), "pnl_pct": round(pnl, 3), "stop_pct": -limit}
                self.watch["price_at"] = now()
                if self.open_now():
                    second = await market.quote(symbol)
                    if not self.sim and market.is_stale(second):
                        problem = "La segunda fuente de precio no responde o está atrasada."
                    elif second and abs(second["price"] / price - 1) > 0.015:
                        problem = "Las dos fuentes de precio no coinciden."
                alert = False
                if problem or pnl > -limit:
                    breaches = 0
                elif self.open_now():
                    breaches += 1
                    self.j.log("riesgo", f"Pérdida {pnl:.2f}%: lectura {breaches} de {CONFIRMATIONS}")
                    alert = breaches >= CONFIRMATIONS
                if alert and self.live and not m.get("assisted") and not self.j.get("paused"):
                    return await self._exit(f"Límite de pérdida alcanzado ({pnl:.2f}%)")
                if not problem:
                    self._watching(True)
                    if alert:
                        self.set("VENDE AHORA", f"{symbol} superó tu límite de pérdida de {limit:g}%. Véndelo en la app de Wallbit.")
                    else:
                        self.set("INVERTIDO", f"Inversión en {symbol}. Vigilando tu límite de pérdida.")
            except WallbitError as exc:
                problem, breaches = str(exc), 0
            if problem:
                self._watching(False)
                since = datetime.fromisoformat(self.watch["since"] or now()).astimezone()
                self.set("VIGILANCIA INTERRUMPIDA", f"{problem} Sin vigilancia desde las {since:%H:%M}. Se reanuda con datos recientes.")
            await asyncio.sleep(HOLD_EVERY)

    async def _exit(self, reason: str) -> None:
        m, symbol = self.j.get("mandate"), self.j.get("plan")["ticket"]["simbolo"]
        self.set("VENDIENDO", reason)
        pending = next((i for i in self.j.open_intents() if i["kind"] == "exit"), None)
        if pending:  # tras un reintento: concilia la venta ya enviada
            r = await self.ex.reconcile(pending["id"])
        else:
            owned = (await self.api.holdings()).get(symbol, 0.0)
            shares = min(owned, self.holding_shares())  # nunca vende acciones que ya tenías
            if shares <= EPS:
                return self._finish("Ya no hay acciones para vender.")
            price = float((await self.api.asset(symbol))["price"])
            r = await self.ex.order(m["id"], "exit", symbol, "SELL", shares=shares, price=price)
        if r["state"] == "FILLED":
            self.position = {}
            await self.refresh_account()
            self._finish(f"Posición vendida. {reason}.")
        else:
            self._finish(f"La venta quedó {r['state']}: {r['result'].get('error') or 'sin detalle'}. Termina de vender en la app.", "ERROR")

    def _finish(self, message: str, state: str = "TERMINADO") -> None:
        self.j.put("armed", False)
        self.set(state, message)
