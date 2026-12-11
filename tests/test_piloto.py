"""Pruebas de seguridad. Usan un Wallbit simulado SOLO aquí: el agente siempre habla con la API real."""
from __future__ import annotations

import asyncio
import json
import random
from datetime import datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from mcp import Client

from piloto import committee, engine as engine_mod, market, mcp_server
from piloto.config import Config
from piloto.engine import Engine
from piloto.executor import NeedsReview
from piloto.guardian import review
from piloto.journal import Journal
from piloto.server import create_app
from piloto.wallbit import Wallbit, WallbitError

PRICE = 500.0


class FakeWallbit:
    """Imita la API documentada, con fallos inyectables."""
    current = None

    def __init__(self, cash=100.0, checking=0.0, shares=None):
        self.cash, self.checking, self.shares = cash, checking, dict(shares or {})
        self.txs, self.posts, self.price = [], [], PRICE
        self.lose_response = self.drop_order = self.no_shares = False
        self.reject = 0
        self.status, self.part = "COMPLETED", 1.0
        FakeWallbit.current = self

    def __call__(self, req: httpx.Request) -> httpx.Response:
        path = req.url.path.removeprefix("/api/public/v1")
        body = json.loads(req.content) if req.content else {}
        if path == "/trades":
            self.posts.append(body)
            if self.reject:
                return httpx.Response(self.reject, json={"message": "no"})
            if not self.drop_order:
                self._fill(body)
            if self.lose_response:
                raise httpx.ReadTimeout("perdida", request=req)
            return httpx.Response(200, json={"data": {**body, "status": "REQUESTED"}})
        if path == "/operations/internal":
            self.cash += body["amount"]
            self.checking -= body["amount"]
            return httpx.Response(200, json={"uuid": "f"})
        data = {
            "/balance/checking": [{"currency": "USD", "balance": self.checking}],
            "/balance/stocks": [{"symbol": "USD", "shares": self.cash}] + [{"symbol": s, "shares": n} for s, n in self.shares.items()],
            "/transactions": {"data": list(reversed(self.txs)), "pages": 1, "current_page": 1, "count": len(self.txs)},
            "/fees": {"fee_type": "TRADE", "percentage_fee": "0.4", "fixed_fee_usd": "0"},
        }.get(path, {"symbol": path.split("/")[-1], "price": self.price})
        return httpx.Response(200, json={"data": data})

    def _fill(self, b):
        sign = 1 if b["direction"] == "BUY" else -1
        usd = b.get("amount") or b["shares"] * self.price
        n = (b.get("shares") or usd / self.price) * self.part
        usd *= self.part
        self.cash -= sign * usd
        if not self.no_shares:
            self.shares[b["symbol"]] = self.shares.get(b["symbol"], 0) + sign * n
        self.txs.append({"uuid": f"tx{len(self.txs)}", "type": "TRADE", "status": self.status, "created_at": datetime.now(timezone.utc).isoformat(),
                         "source_currency": {"code": "USD" if sign == 1 else b["symbol"]},
                         "dest_currency": {"code": b["symbol"] if sign == 1 else "USD"},
                         "source_amount": usd / self.part if sign == 1 else n, "dest_amount": n if sign == 1 else usd,
                         "trade_info": {"shares": n, "share_price": self.price, "symbol": b["symbol"], "direction": b["direction"]}})


def make(fake, tmp_path, live=True):
    cfg = Config("k", "https://x.test", live, 100.0, ("SPY", "QQQ", "SGOV"), tmp_path / "t.db")
    eng = Engine(cfg, api=Wallbit("k", cfg.base_url, httpx.MockTransport(fake)))
    eng.ex.poll, eng.ex.patience = 0.001, 0.2
    return eng


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    async def real(symbol, ttl=0):
        """Segunda fuente de precio: coincide con el bróker de la prueba."""
        return {"at": datetime.now(timezone.utc).isoformat(), "price": FakeWallbit.current.price, "sobre_media_200": True, "momento_20d_pct": -1, "volatilidad_anual_pct": 12}

    async def snap(symbols):
        return {s: await real(s) for s in symbols}

    async def news():
        return []

    monkeypatch.setattr(market, "snapshot", snap)
    monkeypatch.setattr(market, "yahoo", real)
    monkeypatch.setattr(market, "quote", real)
    monkeypatch.setattr(market, "headlines", news)
    monkeypatch.setattr(market, "is_open", lambda at=None: True)
    monkeypatch.setattr(committee, "credentials", lambda: False)
    monkeypatch.setattr(engine_mod, "HOLD_EVERY", 0.01)
    monkeypatch.setattr(engine_mod, "RETRY", 0.01)


ARGS = {"amount": 40, "max_loss_pct": 4, "allow_funding": False, "text": ""}


async def go_live(eng, **kw):
    """Lo que hace la persona: ver el plan y aprobar exactamente ese."""
    await eng.analyze(**{**ARGS, **kw})
    return await eng.arm(eng.j.get("plan")["ticket"]["id"])


async def until(eng, *states):
    for _ in range(400):
        if eng.state in states:
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"quedó en {eng.state}: {eng.message}")


def test_ciclo_completo_invierte_y_verifica(tmp_path):
    async def go():
        fake = FakeWallbit()
        eng = make(fake, tmp_path)
        await go_live(eng)
        await until(eng, "INVERTIDO")
        r = eng.receipt()
        assert len(fake.posts) == 2 and all(p["order_type"] == "MARKET" for p in fake.posts)
        assert r["inversion_verificada"] and r["integridad_local"]
        assert sum(o["usd"] for o in r["operaciones"]) <= 40
        await eng.stop()
    asyncio.run(go())


def test_respuesta_perdida_no_duplica(tmp_path):
    async def go():
        fake = FakeWallbit()
        fake.lose_response = True
        eng = make(fake, tmp_path)
        r = await eng.ex.order("m", "probe", "SPY", "BUY", amount=5.13)
        assert r["state"] == "FILLED" and len(fake.posts) == 1
    asyncio.run(go())


def test_orden_perdida_bloquea_y_no_reenvia(tmp_path):
    async def go():
        fake = FakeWallbit()
        fake.lose_response = fake.drop_order = True
        eng = make(fake, tmp_path)
        with pytest.raises(NeedsReview):
            await eng.ex.order("m", "probe", "SPY", "BUY", amount=5.13)
        with pytest.raises(NeedsReview):
            await eng.ex.order("m", "probe", "SPY", "BUY", amount=5.13)
        assert len(fake.posts) == 1
    asyncio.run(go())


def test_reinicio_concilia_sin_reenviar(tmp_path):
    async def go():
        fake = FakeWallbit()
        eng = make(fake, tmp_path)
        m = eng._new_mandate(**ARGS)
        eng.j.put("armed", True)
        eng.j.put("plan", {"decision": {}, "ticket": {"id": "p", "simbolo": "SPY", "principal": 0, "prueba": 5.13, "traspaso": 0}})
        eng.j.new_intent(m["id"], "probe", "SPY", "BUY", 5.13, None, {"total": 100, "shares": 0, "uuids": [], "price": PRICE})
        fake._fill({"symbol": "SPY", "direction": "BUY", "amount": 5.13})  # se ejecutó justo antes del corte
        otro = make(fake, tmp_path)
        await otro.resume()
        await until(otro, "INVERTIDO")
        assert fake.posts == []
        await otro.stop()
    asyncio.run(go())


def test_acuse_que_no_coincide_no_se_reenvia(tmp_path):
    async def go():
        fake = FakeWallbit()
        eng = make(fake, tmp_path)
        real, n = eng.api._write, []

        async def raro(path, body):
            n.append(1)
            await real(path, body)
            return {"data": {"symbol": "OTRO"}}

        eng.api._write = raro
        r = await eng.ex.order("m", "probe", "SPY", "BUY", amount=5.13)
        assert r["state"] == "FILLED" and len(n) == 1
    asyncio.run(go())


def test_sin_acciones_no_se_da_por_ejecutada(tmp_path):
    async def go():
        fake = FakeWallbit()
        fake.no_shares = True
        with pytest.raises(NeedsReview):
            await make(fake, tmp_path).ex.order("m", "probe", "SPY", "BUY", amount=5.13)
    asyncio.run(go())


def test_rechazo_detiene_sin_insistir(tmp_path):
    async def go():
        fake = FakeWallbit()
        fake.reject = 412
        eng = make(fake, tmp_path)
        await go_live(eng)
        await until(eng, "ERROR")
        assert len(fake.posts) == 1 and not eng.j.get("armed")
    asyncio.run(go())


def test_stop_loss_vende_solo_lo_de_piloto(tmp_path):
    async def go():
        fake = FakeWallbit(shares={"SPY": 3.0})
        eng = make(fake, tmp_path)
        await go_live(eng)
        await until(eng, "INVERTIDO")
        fake.price = PRICE * 0.9
        await until(eng, "TERMINADO")
        assert fake.posts[-1]["direction"] == "SELL"
        assert fake.shares["SPY"] == pytest.approx(3.0)
    asyncio.run(go())


def test_bolsa_cerrada_no_envia(tmp_path, monkeypatch):
    async def go():
        monkeypatch.setattr(market, "is_open", lambda at=None: False)
        fake = FakeWallbit()
        eng = make(fake, tmp_path)
        with pytest.raises(ValueError, match="cerrada"):
            await go_live(eng)
        await eng.assist(**ARGS)
        await until(eng, "ESPERANDO APERTURA")
        await eng.stop()
        assert fake.posts == []
    asyncio.run(go())


def test_fondea_solo_con_permiso(tmp_path):
    async def go():
        for allow, ok in ((True, True), (False, False)):
            fake = FakeWallbit(cash=0, checking=100)
            eng = make(fake, tmp_path / str(allow)) if (tmp_path / str(allow)).mkdir() is None else None
            if ok:
                await go_live(eng, allow_funding=allow)
                await until(eng, "INVERTIDO")
            else:
                with pytest.raises(ValueError):
                    await go_live(eng, allow_funding=allow)
            await eng.stop()
    asyncio.run(go())


def test_analizar_y_modo_lectura_nunca_operan(tmp_path):
    async def go():
        fake = FakeWallbit()
        eng = make(fake, tmp_path, live=False)
        await eng.analyze(**ARGS)
        assert eng.state == "PLAN LISTO" and fake.posts == []
        with pytest.raises(ValueError):
            await eng.arm(eng.j.get("plan")["ticket"]["id"])
    asyncio.run(go())


@pytest.mark.parametrize("cambio", [{"simbolo": "TSLA"}, {"monto": 500}, {"saldo": 1}, {"segundo": 400}, {"segundo": None}, {"viejo": "atrasado"}, {"precio": 0}])
def test_guardian_rechaza(cambio):
    v = review(mandate={"amount": cambio.get("monto", 40), "max_loss_pct": 4}, symbols=("SPY", "QQQ"), hard_cap=100,
               decision={"simbolo": cambio.get("simbolo", "SPY"), "fraccion": 1.0}, invest_cash=cambio.get("saldo", 100),
               checking=0, wallbit_price=cambio.get("precio", 500), second_price=cambio.get("segundo", 500), fee=(0.004, 0),
               stale=cambio.get("viejo", ""), already_bought=False, rng=random.Random(1))
    assert not v.approved


def test_ia_no_puede_exceder_el_monto():
    v = review(mandate={"amount": 40, "max_loss_pct": 4}, decision={"simbolo": "SPY", "fraccion": 99}, symbols=("SPY",),
               hard_cap=100, invest_cash=1000, checking=0, wallbit_price=500, second_price=500, fee=(0.004, 0), already_bought=False)
    assert v.approved and v.outlay <= 40


@pytest.mark.parametrize("monto", [5, 6])
def test_cuenta_pequena_puede_invertir(monto):
    v = review(mandate={"amount": monto, "max_loss_pct": 4, "allow_funding": True}, decision={"simbolo": "SPY", "fraccion": 1},
               symbols=("SPY",), hard_cap=100, invest_cash=0, checking=6, wallbit_price=500, second_price=500, fee=(0.004, 0),
               already_bought=False)
    assert v.approved and 1 <= v.funding <= 6 and v.outlay <= v.funding and v.probe >= 1 and v.main >= 1


def test_calendario(monkeypatch):
    monkeypatch.undo()
    ny = lambda *a: datetime(*a, tzinfo=market.NY)
    assert market.is_open(ny(2026, 12, 11, 10, 0))
    assert not market.is_open(ny(2026, 12, 12, 10, 0))    # sábado
    assert not market.is_open(ny(2026, 12, 25, 10, 0))    # Navidad
    assert not market.is_open(ny(2026, 12, 24, 14, 0))    # cierre temprano
    assert market.next_open(ny(2026, 12, 11, 18, 0)) == ny(2026, 12, 14, 9, 35)


def test_bitacora_detecta_alteraciones(tmp_path):
    j = Journal(tmp_path / "j.db")
    j.log("a", "uno")
    j.log("b", "dos")
    assert j.verify_chain()
    j.db.execute("UPDATE events SET data='{}' WHERE id=1")
    assert not j.verify_chain()


def test_comision_acepta_ambos_formatos():
    async def go():
        for raw, want in (("0.4", 0.004), ("0.004", 0.004)):
            t = httpx.MockTransport(lambda r, raw=raw: httpx.Response(200, json={"data": {"percentage_fee": raw, "fixed_fee_usd": "0"}}))
            assert (await Wallbit("k", "https://x.test", t).fee_rate())[0] == pytest.approx(want)
    asyncio.run(go())


def test_panel_exige_token_y_confirmacion(tmp_path):
    with TestClient(create_app(make(FakeWallbit(), tmp_path))) as c:
        assert c.get("/api/real/status").status_code == 403
        token = c.get("/").text.split('name="token" content="')[1].split('"')[0]
        h = {"X-Piloto-Token": token}
        assert c.get("/api/real/status", headers=h).json()["account"]["ok"]
        assert c.post("/api/real/arm", headers=h, json={"plan": "a" * 16, "confirm": "no"}).status_code == 400
        assert c.get("/", headers={"Host": "malo.com"}).status_code == 400


def test_mcp_consulta_pero_no_puede_mover_dinero(tmp_path, monkeypatch):
    async def go():
        fake = FakeWallbit()
        app = create_app(make(fake, tmp_path))
        monkeypatch.setattr(mcp_server, "transport", httpx.ASGITransport(app=app))
        monkeypatch.setattr(mcp_server, "PANEL", "http://127.0.0.1")
        async with Client(mcp_server.server) as c:
            names = {t.name for t in (await c.list_tools()).tools}
            assert names == {"estado", "analizar_inversion", "recibo_verificable", "detener"}
            r = await c.call_tool("analizar_inversion", {"monto_usd": 40})
            assert "PLAN LISTO" in str(r.content)
            assert "DETENIDO" in str((await c.call_tool("detener", {})).content)
        assert fake.posts == []
    asyncio.run(go())


def test_modo_guiado_verifica_sin_enviar_ordenes(tmp_path):
    async def go():
        fake = FakeWallbit(cash=0, checking=6)
        eng = make(fake, tmp_path, live=False)
        await eng.assist(amount=5, max_loss_pct=4, allow_funding=True, text="")
        await until(eng, "TU TURNO")
        fake._fill({"symbol": "SPY", "direction": "BUY", "amount": eng.j.open_intents()[0]["amount"]})  # compra en la app
        await until(eng, "INVERTIDO")
        assert eng.receipt()["inversion_verificada"]
        fake.price = PRICE * 0.9
        await until(eng, "VENDE AHORA")
        fake.shares["SPY"] = 0
        await until(eng, "TERMINADO")
        assert fake.posts == [] and fake.checking == 6 and eng.holding_shares() == 0
    asyncio.run(go())


def test_modo_guiado_se_puede_detener_y_repetir(tmp_path):
    async def go():
        eng = make(FakeWallbit(), tmp_path, live=False)
        for _ in range(2):
            await eng.assist(**ARGS)
            await until(eng, "TU TURNO")
            await eng.stop()
        assert not eng.j.open_intents()
    asyncio.run(go())


@pytest.mark.parametrize("status,final", [(None, "INVERTIDO"), (503, "INVERTIDO"), (403, "ERROR")])
def test_fallo_pasajero_se_reintenta_y_el_definitivo_no(tmp_path, status, final):
    async def go():
        fake = FakeWallbit()
        eng = make(fake, tmp_path)
        check, fails = eng._recheck, []

        async def inestable(*a):
            if len(fails) < 2:
                fails.append(1)
                raise WallbitError("caída", status)
            return await check(*a)

        eng._recheck = inestable
        await go_live(eng)
        await until(eng, final)
        assert len(fake.posts) == (2 if final == "INVERTIDO" else 0)
        await eng.stop()
    asyncio.run(go())


def test_analizar_no_puede_cruzarse_con_una_inversion(tmp_path):
    async def go():
        eng = make(FakeWallbit(), tmp_path)
        t = asyncio.create_task(eng.analyze(**ARGS))
        await asyncio.sleep(0)
        with pytest.raises(ValueError):
            await eng.analyze(**ARGS)
        await t
    asyncio.run(go())


def test_si_la_duda_se_resuelve_retoma_la_vigilancia(tmp_path):
    async def go():
        fake = FakeWallbit()
        fake.no_shares = True  # la compra aparece, pero las acciones aún no se reflejan
        eng = make(fake, tmp_path)
        await go_live(eng)
        await until(eng, "REVISAR")
        fake.no_shares = False
        fake.shares["SPY"] = fake.posts[0]["amount"] / PRICE
        await eng.background()
        await until(eng, "INVERTIDO")
        assert len(fake.posts) == 2  # prueba y principal, ninguna repetida
        await eng.stop()
    asyncio.run(go())
