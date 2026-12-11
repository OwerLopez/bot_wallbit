"""Terminal: cálculos, privacidad de la cuenta, límite de consultas y edición web."""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from piloto import config, cuant, datos, nube, terminal, wallbit
from piloto.wallbit import Wallbit, WallbitError

KEY = "clave-de-prueba-solo-lectura"


@pytest.fixture(autouse=True)
def sin_pausa(tmp_path, monkeypatch):
    monkeypatch.setattr(wallbit, "_PAUSE_FILE", tmp_path / "pausa.json")  # nunca la pausa real del equipo
    wallbit._paused.clear()
    wallbit._recent.clear()
    nube._seen.clear()
    yield
    wallbit._paused.clear()


# ---------- cálculos ----------
def test_rsi_y_caida_maxima():
    assert cuant.rsi([float(i) for i in range(1, 40)]) == 100
    assert min(cuant.drawdown([100, 120, 60, 90])) == pytest.approx(-0.5)


def test_correlacion_y_beta():
    base = [0.01, -0.02, 0.015, 0.003, -0.007]
    assert cuant.corr(base, [x * 2 for x in base]) == pytest.approx(1)
    assert cuant.beta([x * 2 for x in base], base) == pytest.approx(2)


def test_backtest_no_mira_el_futuro():
    up = [100 * 1.001 ** i for i in range(400)]
    crash = up[:-1] + [up[-1] / 2]
    for name in cuant.STRATEGIES:  # cambiar el último día no puede cambiar lo anterior
        a, b = cuant.backtest(name, up, 0.004)["curva"], cuant.backtest(name, crash, 0.004)["curva"]
        assert a[:-1] == b[:-1], name


def test_montecarlo_es_reproducible():
    p = [100 * (1 + (i % 5 - 2) / 300) * 1.0004 ** i for i in range(400)]
    assert cuant.montecarlo(p, 60, runs=80) == cuant.montecarlo(p, 60, runs=80)


def test_aportes_mensuales_descuentan_la_comision():
    flat = {f"2026-{m:02d}-{d:02d}": 10.0 for m in (1, 2, 3) for d in (5, 20)}
    r = cuant.dca(flat, 50, 0.004)
    assert r["aportado"] == 150 and r["valor"] == pytest.approx(149.4)
    assert len(r["curva"]) == len(r["puesto"]) == len(r["fechas"]) == 6


# ---------- cuenta ----------
def test_los_movimientos_no_llevan_datos_de_terceros():
    raw = {"uuid": "1", "type": "DEPOSIT", "status": "COMPLETED", "created_at": "2026-12-01T00:00:00Z", "source_amount": 5, "dest_amount": 5,
           "source_currency": {"code": "USD"}, "dest_currency": {"code": "USD"}, "source_user": {"name": "Persona Privada"}, "external_address": "calle 123", "comment": "secreto"}
    text = json.dumps(terminal.clean_tx(raw))
    assert "Privada" not in text and "calle" not in text and "secreto" not in text


def test_costo_promedio_y_operacion_sin_acciones():
    t = lambda side, usd, shares, sym="SPY": {"status": "COMPLETED", "symbol": sym, "side": side, "usd": usd, "shares": shares, "at": None}
    assert terminal.cost_basis([t("BUY", 100, 1), t("BUY", 200, 1), t("SELL", 170, 1)])["SPY"] == pytest.approx(150)
    assert terminal.cost_basis([t("BUY", 100, None, "QQQ")]) == {"QQQ": None}


def test_429_respeta_la_pausa_y_no_insiste():
    calls = []

    def limited(req):
        calls.append(req.url.path)
        return httpx.Response(429, headers={"retry-after": "3581"})

    async def run():
        w = Wallbit(KEY, "https://api.wallbit.io", httpx.MockTransport(limited))
        for op in (w.balances, w.holdings, lambda: w.create_trade("SPY", "BUY", amount=5)):
            with pytest.raises(WallbitError, match="pausa") as exc:
                await op()
            assert exc.value.status == 429
        await w.close()

    asyncio.run(run())
    assert len(calls) == 1


def test_clave_desde_el_archivo_privado(tmp_path, monkeypatch):
    fake = "wlb_" + "x" * 24
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setattr(config, "vault_get", lambda: "")
    monkeypatch.delenv("WALLBIT_API_KEY_FILE", raising=False)
    assert config.find_key() == ("", "")
    (tmp_path / "llave.txt").write_text(f"mi clave: {fake}\n", encoding="utf-8")
    (tmp_path / ".env").write_text("WALLBIT_API_KEY_FILE=llave.txt\n", encoding="utf-8")
    assert config.find_key() == (fake, "archivo privado")


def test_la_pausa_sobrevive_a_un_reinicio():
    base = "https://api.wallbit.io"

    async def run():
        w = Wallbit(KEY, base, httpx.MockTransport(lambda r: httpx.Response(429, headers={"retry-after": "600"})))
        with pytest.raises(WallbitError):
            await w.balances()
        await w.close()

    asyncio.run(run())
    wallbit._paused.clear()  # como si el programa volviera a empezar
    assert 590 <= wallbit.usage(base)["pausa_s"] <= 600


def test_visitante_que_abusa_recibe_429():
    web = TestClient(nube.app)
    codes = [web.get("/api/w/consumo").status_code for _ in range(nube.LIMITS["w"] + 1)]
    assert codes[:-1] == [200] * nube.LIMITS["w"] and codes[-1] == 429


def test_modelo_de_riesgo():
    import math
    import random
    from piloto import riesgo
    rng, price, hist = random.Random(1), 100.0, {}
    for i in range(400):
        price *= math.exp(rng.gauss(0, .01))
        hist[f"2025-{i:04d}"] = price
    o = riesgo.outlook(hist, hist)
    assert o["bajo"] < o["precio"] < o["alto"] and 0 < o["caida_pct"] < 100 and 1 <= o["nivel"] <= 7
    calm = {k: 100 * math.exp(math.log(v / 100) / 5) for k, v in hist.items()}
    assert riesgo.outlook(calm, hist)["vol_pct"] < o["vol_pct"]  # un activo más tranquilo estima menos riesgo
    assert riesgo.outlook(dict(list(hist.items())[:100]), hist) is None


# ---------- datos ----------
@pytest.mark.parametrize("bad", ["../etc", "A/B", "a b", "", "X" * 20, "<script>"])
def test_simbolos_peligrosos(bad):
    with pytest.raises(ValueError):
        datos.symbol_ok(bad)


def test_sin_fuente_se_informa_y_no_se_inventa(monkeypatch):
    async def down(*_, **__):
        raise datos.SinDatos("Yahoo Finance no respondió.")
    monkeypatch.setattr(datos, "candles", down)
    r = TestClient(nube.app).get("/api/t/velas?s=SPY")
    assert r.status_code == 503 and "no respondió" in r.json()["detail"]


# ---------- edición web ----------
def test_web_exige_la_clave_de_cada_persona():
    web = TestClient(nube.app)
    for path in ("cuenta", "activos", "movimientos", "operaciones", "banco"):
        assert web.get("/api/w/" + path).status_code == 401, path
    assert web.post("/api/w/orden", json={"symbol": "SPY", "side": "BUY", "amount": 5}).status_code == 401


def test_web_no_guarda_nada_de_la_cuenta(monkeypatch):
    used = []

    def api(req):
        used.append(req.headers["x-api-key"])
        path = req.url.path.split("/v1")[-1]
        data = {"/balance/checking": [{"currency": "USD", "balance": 7}], "/balance/stocks": [],
                "/transactions": {"data": [], "pages": 0, "current_page": 1}}.get(path)
        return httpx.Response(200, json={"data": data}) if data is not None else httpx.Response(404, json={})

    monkeypatch.setattr(nube, "Wallbit", lambda key, url: Wallbit(key, url, httpx.MockTransport(api)))
    web = TestClient(nube.app)
    r = web.get("/api/w/cuenta?completa=false", headers={"X-Wallbit-Key": KEY})
    assert r.status_code == 200 and r.json()["corriente_usd"] == 7
    assert r.headers["cache-control"] == "no-store" and KEY not in r.text and set(used) == {KEY}
    assert web.get("/api/w/cuenta").status_code == 401


def test_web_cabeceras_y_origen():
    web = TestClient(nube.app)
    r = web.get("/")
    assert "script-src 'self'" in r.headers["content-security-policy"] and "unsafe-inline" not in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff" and "__" not in r.text.split("<body")[0]
    assert web.post("/api/w/orden", json={}, headers={"Origin": "https://malo.example"}).status_code == 403
    assert web.get("/static/../nube.py").status_code == 404
    assert web.get("/api/real/execute").status_code == 404  # en la web no existe ninguna ruta que envíe dinero


def test_web_no_expone_rutas_que_muevan_dinero():
    posts = [path for path, ops in nube.app.openapi()["paths"].items() if set(ops) - {"get"}]
    assert posts == ["/api/w/orden"]  # solo revisa: no envía
