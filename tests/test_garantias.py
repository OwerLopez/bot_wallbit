"""Garantías con dinero real: aprobación, envío único, conciliación, parciales, presupuesto y seguridad."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from test_piloto import ARGS, PRICE, FakeWallbit, go_live, make, offline, until  # noqa: F401  (offline es fixture)

from piloto import config, engine as engine_mod, market
from piloto.config import Config
from piloto.engine import Engine
from piloto.executor import NeedsReview, read_tx
from piloto.guardian import fee_for, review
from piloto.journal import Duplicate, Journal
from piloto.server import create_app
from piloto.sim import SimBroker
from piloto.wallbit import Wallbit, WallbitError


def run(coro):
    return asyncio.run(coro)


# ---------- la orden concreta ----------
def test_solo_se_ejecuta_el_plan_aprobado(tmp_path):
    async def go():
        fake = FakeWallbit()
        eng = make(fake, tmp_path)
        await eng.analyze(**ARGS)
        viejo = eng.j.get("plan")["ticket"]["id"]
        await eng.analyze(**ARGS)
        with pytest.raises(ValueError, match="cambió"):
            await eng.arm(viejo)
        assert fake.posts == []
    run(go())


def test_cotizacion_vencida_pide_confirmar_otra_vez(tmp_path, monkeypatch):
    async def go():
        monkeypatch.setattr(engine_mod, "PLAN_TTL", -1)
        fake = FakeWallbit()
        with pytest.raises(ValueError, match="venció"):
            await go_live(make(fake, tmp_path))
        assert fake.posts == []
    run(go())


def test_si_el_precio_se_mueve_no_compra(tmp_path):
    async def go():
        fake = FakeWallbit()
        eng = make(fake, tmp_path)
        await eng.analyze(**ARGS)
        fake.price = PRICE * 1.02
        await eng.arm(eng.j.get("plan")["ticket"]["id"])
        await until(eng, "CONFIRMAR DE NUEVO")
        assert fake.posts == []
    run(go())


def test_doble_clic_envia_una_sola_vez(tmp_path):
    async def go():
        fake = FakeWallbit()
        eng = make(fake, tmp_path)
        await eng.analyze(**ARGS)
        plan = eng.j.get("plan")["ticket"]["id"]
        await eng.arm(plan)
        with pytest.raises(ValueError):
            await eng.arm(plan)
        await until(eng, "INVERTIDO")
        assert len(fake.posts) == 2  # prueba y principal
        await eng.stop()
    run(go())


def test_dos_procesos_no_pueden_enviar_la_misma_etapa(tmp_path):
    a, b = Journal(tmp_path / "j.db"), Journal(tmp_path / "j.db")
    iid = a.new_intent("m", "probe", "SPY", "BUY", 5, None, {})
    with pytest.raises(Duplicate):
        b.new_intent("otro", "probe", "SPY", "BUY", 5, None, {})  # ya hay una pendiente
    a.set_intent(iid, "FILLED")
    with pytest.raises(Duplicate):
        b.new_intent("m", "probe", "SPY", "BUY", 5, None, {})     # esa etapa ya se envió
    assert a.consume_plan("p") and not b.consume_plan("p")


# ---------- conciliación ----------
async def perdida(tmp_path):
    """Una orden que no llegó a Wallbit y cuya respuesta se perdió."""
    fake = FakeWallbit()
    fake.lose_response = fake.drop_order = True
    eng = make(fake, tmp_path)
    with pytest.raises(NeedsReview):
        await eng.ex.order("m", "probe", "SPY", "BUY", amount=5.13, price=PRICE)
    return fake, eng, eng.j.open_intents()[0]["id"]


def ajena(fake, n=1, **extra):
    for k in range(n):
        fake.txs.append({"uuid": f"ajena{k}", "type": "TRADE", "status": "COMPLETED", "source_amount": 5.13, "dest_amount": 0, **extra})


def test_transaccion_ajena_del_mismo_monto_no_confirma(tmp_path):
    async def go():
        fake, eng, iid = await perdida(tmp_path)
        ajena(fake)  # sin cambio de acciones
        for _ in range(5):
            assert (await eng.ex.check_once(iid))["state"] != "FILLED"
    run(go())


@pytest.mark.parametrize("extra", [
    {"trade_info": {"symbol": "TSLA"}}, {"trade_info": {"symbol": "SPY", "direction": "SELL"}},
    {"dest_currency": {"code": "AAPL"}, "source_currency": {"code": "USD"}},
    {"created_at": (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()}])
def test_otro_activo_lado_o_fecha_no_confirma(tmp_path, extra):
    async def go():
        fake, eng, iid = await perdida(tmp_path)
        ajena(fake, **extra)
        fake.shares["SPY"], fake.cash = 5.13 / PRICE, fake.cash - 5.13
        assert not (await eng.ex.check_once(iid))["result"].get("uuid")
    run(go())


def test_posicion_que_cambio_por_otra_causa_no_confirma(tmp_path):
    async def go():
        fake, eng, iid = await perdida(tmp_path)
        ajena(fake)
        fake.shares["SPY"] = 1.0  # llegaron acciones, pero el efectivo no se movió
        for _ in range(4):
            r = await eng.ex.check_once(iid)
        assert r["state"] == "DIVERGENT" and not eng.receipt()["inversion_verificada"]
    run(go())


def test_dos_coincidencias_posibles_no_confirman(tmp_path):
    async def go():
        fake, eng, iid = await perdida(tmp_path)
        ajena(fake, 2)
        fake.shares["SPY"], fake.cash = 5.13 / PRICE, fake.cash - 5.13
        r = await eng.ex.check_once(iid)
        assert r["state"] == "DIVERGENT" and len(r["result"]["candidates"]) == 2
    run(go())


def test_el_historial_se_lee_completo(tmp_path):
    async def go():
        pages = []

        def paged(req):
            page = int(req.url.params.get("page", 1))
            pages.append(page)
            return httpx.Response(200, json={"data": {"data": [{"uuid": f"t{page}"}], "pages": 3, "current_page": page}})

        from piloto.wallbit import Wallbit
        rows = await Wallbit("k", "https://x.test", httpx.MockTransport(paged)).trades()
        assert pages == [1, 2, 3] and len(rows) == 3
    run(go())


def test_lo_que_declara_la_persona_nunca_queda_como_verificado(tmp_path):
    async def go():
        fake, eng, iid = await perdida(tmp_path)
        with pytest.raises(ValueError):  # dice que sí, pero la cuenta no muestra acciones
            await eng.resolve(iid, True)
        fake.shares["SPY"] = 5.13 / PRICE
        eng.j.put("mandate", {"id": "m", **ARGS})
        eng.j.put("plan", {"ticket": {"simbolo": "SPY"}})
        await eng.resolve(iid, True)
        r = eng.receipt()
        assert r["operaciones"] and not r["inversion_verificada"]
        await eng.stop()
    run(go())


# ---------- parciales ----------
def test_ejecucion_parcial_cuenta_solo_lo_ejecutado(tmp_path):
    async def go():
        fake = FakeWallbit()
        fake.status, fake.part = "PARTIALLY_FILLED", 0.5
        eng = make(fake, tmp_path)
        with pytest.raises(NeedsReview):
            await eng.ex.order("m", "probe", "SPY", "BUY", amount=10, price=PRICE)
        assert eng.j.open_intents()[0]["state"] == "PARTIAL"
        fake.txs[0]["status"] = "CANCELLED"
        r = await eng.ex.check_once(eng.j.open_intents()[0]["id"])
        shares, usd = eng.j.filled(mandate="m", side="BUY")
        assert r["state"] == "CANCELLED" and float(shares) == pytest.approx(0.01) and float(usd) == pytest.approx(5)
    run(go())


# ---------- operaciones por fuera ----------
def test_comprar_o_vender_en_la_app_no_altera_el_mandato(tmp_path):
    async def go():
        fake = FakeWallbit(shares={"SPY": 2.0})
        eng = make(fake, tmp_path)
        await go_live(eng)
        await until(eng, "INVERTIDO")
        mine = eng.holding_shares()
        fake.shares["SPY"] += 1
        await asyncio.sleep(0.1)
        assert eng.holding_shares() == pytest.approx(mine) and eng.j.get("divergences")
        fake.shares["SPY"] = mine / 2  # vendió todo lo previo y la mitad de lo del mandato
        await asyncio.sleep(0.1)
        assert eng.holding_shares() == pytest.approx(mine / 2, rel=1e-3)
        assert [f["estimated"] for f in eng.j.fills(eng.j.get("mandate")["id"]) if f["side"] == "SELL"] == [1]
        await eng.stop()
    run(go())


# ---------- presupuesto ----------
@pytest.mark.parametrize("monto", [5, 20, 33.33, 100])
@pytest.mark.parametrize("fee", [(0, 0), (0.004, 0), (0.01, 0.5)])
def test_el_mandato_es_el_tope_de_desembolso(monto, fee):
    v = review(mandate={"amount": monto, "max_loss_pct": 4}, decision={"simbolo": "SPY", "fraccion": 1}, symbols=("SPY",), hard_cap=100,
               invest_cash=1000, checking=0, wallbit_price=500, second_price=500, fee=fee, already_bought=False)
    assert v.approved
    assert sum(x + fee_for(x, fee) for x in (v.probe, v.main) if x) <= monto + 1e-9


# ---------- datos y freno ----------
def test_sin_datos_frescos_se_interrumpe_y_se_recupera(tmp_path, monkeypatch):
    async def go():
        eng = make(FakeWallbit(), tmp_path)
        await go_live(eng)
        await until(eng, "INVERTIDO")
        monkeypatch.setattr(market, "is_stale", lambda q: True)
        await until(eng, "VIGILANCIA INTERRUMPIDA")
        assert not eng.watch["on"]
        monkeypatch.setattr(market, "is_stale", lambda q: False)
        await until(eng, "INVERTIDO")
        await asyncio.sleep(0.05)
        assert eng.watch["on"]
        await eng.stop()
    run(go())


def test_en_pausa_avisa_pero_no_vende(tmp_path):
    async def go():
        fake = FakeWallbit()
        eng = make(fake, tmp_path)
        await go_live(eng)
        await until(eng, "INVERTIDO")
        sent = len(fake.posts)
        eng.pause(True)
        fake.price = PRICE * 0.9
        await until(eng, "VENDE AHORA")
        assert len(fake.posts) == sent
        eng.pause(False)
        await until(eng, "TERMINADO")
        assert fake.posts[-1]["direction"] == "SELL"
    run(go())


def test_precio_viejo_con_bolsa_abierta():
    old = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    assert market.is_stale(None) and market.is_stale({"price": 1, "at": old})
    assert not market.is_stale({"price": 1, "at": datetime.now(timezone.utc).isoformat()})


@pytest.mark.parametrize("dia", [date(2026, 12, 25), date(2027, 3, 26), date(2028, 7, 4), date(2029, 11, 22), date(2030, 4, 19), date(2033, 1, 17)])
def test_calendario_no_caduca(dia):
    assert dia in market.calendar(dia.year)[0]


# ---------- simulación ----------
def simulado(tmp_path, scenario="normal"):
    j = Journal(tmp_path / "sim.db")
    broker = SimBroker(j)
    broker.reset(100, scenario)
    eng = Engine(Config("", "https://x.test", False, 100.0, ("SPY", "QQQ", "SGOV"), tmp_path / "sim.db"), j, broker, sim=True)
    eng.ex.poll, eng.ex.patience = 0.001, 0.3
    FakeWallbit()  # solo fija el precio de referencia
    return eng


@pytest.mark.parametrize("scenario,final", [("normal", "INVERTIDO"), ("rechazo", "ERROR"), ("parcial", "INVERTIDO"), ("corte", "INVERTIDO")])
def test_simulacion_de_inicio_a_fin(tmp_path, scenario, final):
    async def go():
        eng = simulado(tmp_path, scenario)
        await go_live(eng, allow_funding=True)
        await until(eng, final)
        r = eng.receipt()
        assert r["modo"].startswith("SIMULACIÓN") and not r["inversion_verificada"]
        assert all(o["modo"] == "simulación" for o in eng.operations())
        await eng.stop()
    run(go())


def test_simulacion_respeta_el_mandato_y_se_vende(tmp_path):
    async def go():
        eng = simulado(tmp_path)
        await go_live(eng, allow_funding=True)
        await until(eng, "INVERTIDO")
        assert await eng.api.checking() + (await eng.api.holdings())["USD"] >= 60 - 1e-6  # gastó como mucho 40
        await eng.sell()
        await until(eng, "TERMINADO")
        assert eng.holding_shares() == 0
    run(go())


# ---------- seguridad ----------
@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "vault_set", lambda key: None)
    with TestClient(create_app(make(FakeWallbit(), tmp_path), simulado(tmp_path)), base_url="http://127.0.0.1:8765") as c:
        c.token = c.get("/").text.split('name="token" content="')[1].split('"')[0]
        c.headers["X-Piloto-Token"] = c.token
        yield c


def test_cabeceras_de_seguridad(web):
    h = web.get("/").headers
    assert "default-src 'none'" in h["content-security-policy"] and "unsafe-inline" not in h["content-security-policy"]
    assert h["x-content-type-options"] == "nosniff" and h["referrer-policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in h["content-security-policy"]


def test_rechaza_origen_ajeno_y_cuerpos_raros(web):
    body = {"amount": 10}
    assert web.post("/api/sim/analyze", json=body, headers={"Origin": "https://malo.com"}).status_code == 403
    assert web.post("/api/sim/analyze", json={**body, "live": True}).status_code == 422       # campo no previsto
    assert web.post("/api/sim/analyze", json={"amount": "NaN"}).status_code == 422
    assert web.post("/api/sim/analyze", content=b"x" * 20000).status_code == 413
    assert web.get("/api/otro/status").status_code == 422
    assert web.get("/static/../config.py").status_code == 404


def test_la_clave_nunca_sale_por_la_web(web, tmp_path):
    web.app.state.engines["real"].cfg = Config("wlb_secreta_123456", "https://x.test", False, 100.0, ("SPY",), tmp_path / "x.db")
    paths = ["/", "/api/real/status", "/api/real/receipt", "/api/real/operations.csv", "/api/health"]
    assert all("wlb_secreta" not in web.get(p).text for p in paths)
    assert "wlb_secreta" not in repr(web.app.state.engines["real"].cfg)
    r = web.post("/api/connect", json={"key": "corta"})
    assert r.status_code == 422 and "corta" not in r.text


def test_error_wallbit_oculta_credenciales_reflejadas():
    async def go():
        key = "credencial-de-prueba-con-formato-distinto"
        transport = httpx.MockTransport(
            lambda _: httpx.Response(403, json={"message": f"Token {key} rechazado. Otro wlb_valor_privado"})
        )
        api = Wallbit(key, "https://x.test", transport)
        try:
            for run in (api.checking, lambda: api.create_trade("SPY", "BUY", amount=10)):
                with pytest.raises(WallbitError) as outcome:
                    await run()
                assert key not in str(outcome.value)
                assert "wlb_valor_privado" not in str(outcome.value)
                assert "[clave oculta]" in str(outcome.value)
        finally:
            await api.close()
    asyncio.run(go())


def test_csv_neutraliza_formulas(web):
    eng = web.app.state.engines["sim"]
    iid = eng.j.new_intent("m", "probe", "=CMD()", "BUY", 1, None, {})
    eng.j.set_intent(iid, "REJECTED", error="+SUM(A1)")
    text = web.get("/api/sim/operations.csv").text
    assert "'=CMD()" in text and "'+SUM(A1)" in text


def test_limita_las_solicitudes(web):
    codes = {web.post("/api/sim/pause", json={"on": False}).status_code for _ in range(80)}
    assert 429 in codes


def test_la_clave_solo_viaja_a_wallbit(monkeypatch):
    for url in ("https://malo.com", "http://api.wallbit.io", "https://api.wallbit.io.malo.com", "https://x@malo.com"):
        monkeypatch.setenv("WALLBIT_BASE_URL", url)
        with pytest.raises(SystemExit):
            config._base_url()


def test_lee_lo_que_wallbit_entregue():
    tx = read_tx({"uuid": "u", "source_currency": {"code": "USD"}, "dest_currency": {"code": "SPY"}, "source_amount": 5, "dest_amount": 0.01,
                  "status": "completed", "created_at": "2026-12-11T15:00:00Z"})
    assert (tx["symbol"], tx["side"], tx["usd"], tx["status"]) == ("SPY", "BUY", 5, "COMPLETED")
    assert read_tx({"uuid": "u", "source_amount": 5, "created_at": "x"})["symbol"] is None
