"""Pruebas de la terminal en un navegador. El mercado y Wallbit se imitan SOLO aquí; la aplicación usa datos reales."""
from __future__ import annotations

import json
import math
import os
import re
import socket
import time
from datetime import date, datetime, timedelta, timezone
from threading import Thread

import httpx
import pytest
import uvicorn
from playwright.sync_api import expect, sync_playwright

from piloto import datos, market, nube
from piloto.config import Config
from piloto.engine import Engine
from piloto.server import create_app
from piloto.wallbit import Wallbit

KEY = "clave-de-prueba-solo-lectura"
VIEWS = ("terminal", "graficos", "mercado", "cartera", "agente", "laboratorio", "calendario", "conexion")
TOOLS = ("calculadora", "alertas", "noticias", "mundo", "cambio")
PRICE = {"SPY": 500.0, "QQQ": 400.0, "NVDA": 125.5}
SEEN: list[tuple[str, str]] = []  # (método, ruta) que llegó al Wallbit imitado


def wallbit_api(req: httpx.Request) -> httpx.Response:
    path = req.url.path.removeprefix("/api/public/v1")
    SEEN.append((req.method, path))
    if req.headers.get("x-api-key") != KEY:
        return httpx.Response(401, json={"message": "no"})
    if path.startswith("/assets/"):
        sym = path.split("/")[-1]
        return httpx.Response(200, json={"data": {"symbol": sym, "name": f"Empresa {sym}", "price": PRICE.get(sym, 100.0)}})
    if path == "/assets":
        return httpx.Response(200, json={"data": [{"symbol": "SPY", "name": "Empresa SPY", "price": 500.0}], "pages": 1, "count": 1})
    data = {"/balance/checking": [{"currency": "USD", "balance": 250.0}],
            "/balance/stocks": [{"symbol": "USD", "shares": 40.0}, {"symbol": "SPY", "shares": 2.0}],
            "/transactions": {"data": [], "pages": 1, "current_page": 1, "count": 0}, "/cards": [], "/wallets": [],
            "/fees": {"fee_type": "TRADE", "percentage_fee": "0", "fixed_fee_usd": "0"},
            "/rates": {"source_currency": "USD", "dest_currency": "PEN", "rate": 3.4, "pair": "USDPEN", "updated_at": "2026-12-10T12:00:00Z"}}
    return httpx.Response(200, json={"data": data[path]}) if path in data else httpx.Response(404, json={"message": "no"})


@pytest.fixture
def fake_market(monkeypatch, tmp_path):
    now = datetime.now(timezone.utc)
    wave = lambda n, p: [round(p * (0.9 + i / n * 0.1 + math.sin(i / 9) * 0.02), 2) for i in range(n)]

    async def quotes(symbols):
        return [{"s": s, "p": PRICE.get(s, 100.0), "prev": 99.0, "c": 1.01, "serie": wave(20, PRICE.get(s, 100.0)), "at": now.isoformat()} for s in symbols]

    async def candles(symbol, rango):
        p, t0 = PRICE.get(symbol, 100.0), int(now.timestamp()) - 200 * 86400
        velas = [[t0 + i * 86400, v, round(v * 1.01, 2), round(v * .99, 2), round(v * 1.003, 2), 1000 + i] for i, v in enumerate(wave(200, p))]
        return {"s": symbol, "rango": rango, "velas": velas, "desde": None, "p": p, "prev": None, "c": 1.0, "nombre": f"Empresa {symbol}", "bolsa": "NYSE",
                "tipo": "EQUITY", "moneda": "USD", "max_dia": p, "min_dia": p, "max_52": p, "min_52": p, "volumen": 1000, "at": now.isoformat(), "fuente": "prueba"}

    async def closes(symbol, span="2y"):
        return {(date(2024, 1, 1) + timedelta(days=i)).isoformat(): v for i, v in enumerate(wave(600, PRICE.get(symbol, 100.0)))}

    def row(i, sector):
        return {"s": f"E{i}", "n": f"Empresa {i}", "p": 10.0 + i, "c": (i % 7) - 3, "m": 1e9 * (60 - i), "v": 1e6, "vm": 1e6, "pe": 20, "pef": 18, "div": 1, "max": 99, "min": 1,
                "a": 5, "rating": None, "eps": 1, "resultados": now.timestamp() + 86400, "estimado": True, "post": None, "postc": None, "sector": sector}

    async def universe():
        return {"empresas": [row(i, list(datos.SECTORS.values())[i % 11]) for i in range(40)], "sectores": list(datos.SECTORS.values()), "at": now.isoformat()}

    async def movers():
        return {k: [row(i, "") for i in range(8)] for k in datos.MOVERS} | {"at": now.isoformat()}

    async def news(q):
        return [{"t": "Titular de prueba", "f": "Fuente", "u": "https://example.com/", "at": now.isoformat(), "img": None, "r": []}]

    async def economic():
        return [{"t": "Dato", "pais": "USD", "at": (now + timedelta(hours=5)).isoformat(), "impacto": "High", "prev": "1%", "est": "2%", "real": None}]

    async def company(symbol):
        return {"s": symbol, "informes": [], "anual": {}, "actividad": None}

    async def search(q):
        return [{"s": "NVDA", "n": "Empresa NVDA", "tipo": "Equity", "bolsa": "NASDAQ"}]

    async def quote(symbol, **_):
        return {"price": PRICE.get(symbol, 100.0), "at": now.isoformat()}

    for f in (quotes, candles, closes, universe, movers, news, economic, company, search):
        monkeypatch.setattr(datos, f.__name__, f)
    monkeypatch.setattr(market, "quote", quote)
    SEEN.clear()
    # una pausa real de Wallbit en este equipo no debe afectar a las pruebas simuladas
    import piloto.wallbit as wb
    monkeypatch.setattr(wb, "_PAUSE_FILE", tmp_path / "pausa.json")
    wb._paused.clear()
    nube._seen.clear()


class Server:
    def __init__(self, app):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{self.sock.getsockname()[1]}"
        self.server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
        self.thread = Thread(target=self.server.run, kwargs={"sockets": [self.sock]}, daemon=True)
        self.thread.start()
        end = time.monotonic() + 10
        while not self.server.started and time.monotonic() < end:
            time.sleep(0.02)
        assert self.server.started

    def stop(self):
        self.server.should_exit = True
        self.thread.join(timeout=10)
        self.sock.close()


@pytest.fixture
def local(fake_market, tmp_path):
    cfg = Config(KEY, "https://api.wallbit.io", False, 100, ("SPY", "QQQ", "SGOV"), tmp_path / "e2e.db")
    s = Server(create_app(Engine(cfg, api=Wallbit(KEY, cfg.base_url, httpx.MockTransport(wallbit_api)))))
    yield s.url
    s.stop()


@pytest.fixture
def web(fake_market, monkeypatch):
    monkeypatch.setattr(nube, "Wallbit", lambda key, url: Wallbit(key, url, httpx.MockTransport(wallbit_api)))
    s = Server(nube.app)
    yield s.url
    s.stop()


@pytest.fixture
def chromium():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.environ.get("PROOFLINE_BROWSER_CHANNEL") or None)
        yield browser
        browser.close()


def open_page(chromium, url, width=1440, height=900):
    page = chromium.new_page(viewport={"width": width, "height": height}, reduced_motion="reduce")
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.on("response", lambda r: r.status >= 400 and page.errors.append(f"{r.status} {r.url}"))
    page.on("console", lambda m: m.type == "error" and "static.atomicvest.com" not in m.location.get("url", "") and page.errors.append(m.text))
    page.route(re.compile(r"^https://"), lambda r: r.abort())  # las pruebas no salen a internet
    page.goto(url)
    expect(page.locator("body")).to_have_class(re.compile("ready"))
    return page


def real_errors(page):
    return [e for e in page.errors if "ERR_FAILED" not in e]


OVERLAP = """() => { const r = [...document.querySelectorAll('.win:not([hidden])')].map(w => w.getBoundingClientRect()); let n = 0;
  for (const a of r) if (a.left < 0 || a.top < 58 || a.right > innerWidth + 1 || a.bottom > innerHeight + 1) n++;
  r.forEach((a, i) => r.slice(i + 1).forEach(b => { if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1) n++; })); return n; }"""


@pytest.mark.parametrize("size", [(1440, 900), (1024, 768), (768, 1024), (375, 812), (320, 640)])
def test_todas_las_pantallas_sin_errores_ni_desbordes(local, chromium, size):
    page = open_page(chromium, local, *size)
    for name in VIEWS:
        page.evaluate("v => { location.hash = v; }", name)
        expect(page.locator(f"#view-{name}")).to_be_visible()
        page.wait_for_timeout(700)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (name, size)
        assert page.locator(f"#view-{name}").inner_text().strip(), name
        assert "No se pudo cargar" not in page.locator(f"#view-{name}").inner_text(), name
    assert not real_errors(page)


def test_cuenta_orden_y_ninguna_escritura(local, chromium):
    page = open_page(chromium, local)
    expect(page.locator("#account-btn")).to_contain_text("US$ 1,290.00")  # 250 + 40 + 2 × 500
    page.keyboard.press("b")
    amount = page.locator("#amount")
    expect(amount).to_be_focused()
    amount.fill("5,50")
    expect(page.locator(".side-right")).to_contain_text("5.5")
    page.locator("#review").click()
    expect(page.get_by_role("dialog")).to_contain_text("SPY")
    assert not [x for x in SEEN if x[0] == "POST" and x[1] != "/fees"]
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_have_count(0)
    page.evaluate("location.hash = 'cartera'")
    expect(page.locator("#view-cartera")).to_contain_text("SPY")
    assert not real_errors(page)


def test_ventanas_ordenadas(local, chromium):
    page = open_page(chromium, local + "#mercado")
    main = lambda: page.locator("#main").bounding_box()["width"]
    before = main()
    page.locator("[data-tool=calculadora]").click()
    expect(page.locator("#tool-panel")).to_be_visible()
    assert main() < before - 300  # el contenido se reacomoda: nada queda tapado
    page.locator("#tool-panel [aria-label^=Cerrar]").click()
    assert main() == before
    for i, tool in enumerate(TOOLS, 1):
        page.locator(f"[data-tool={tool}]").click()
        page.locator("#tool-panel [aria-label^=Desprender]").click()
        expect(page.locator(".win")).to_have_count(i)
        page.wait_for_timeout(120)
        assert page.evaluate(OVERLAP) == 0, tool
    page.locator(".win [aria-label=Minimizar]").first.click()
    expect(page.locator(".win:visible")).to_have_count(4)
    page.get_by_role("button", name="Ordenar", exact=True).click()
    expect(page.locator(".win:visible")).to_have_count(5)
    assert page.evaluate(OVERLAP) == 0
    page.locator(".win .tool-head").last.focus()
    page.keyboard.press("Escape")
    expect(page.locator(".win")).to_have_count(4)
    page.reload()
    expect(page.locator(".win")).to_have_count(4)  # recuerda el espacio de trabajo
    page.get_by_role("button", name="Cerrar todas").click()
    expect(page.locator(".win")).to_have_count(0)
    assert not real_errors(page)


def test_alerta_acepta_coma_decimal(local, chromium):
    page = open_page(chromium, local)
    page.keyboard.press("a")
    price = page.locator("#tool-panel").get_by_label("Avisar al llegar a (US$)")
    price.fill("510,25")
    page.get_by_role("button", name="Crear alerta", exact=True).click()
    expect(page.locator("#tool-panel")).to_contain_text("SPY sube a US$ 510.25")
    price.fill("abc")
    page.get_by_role("button", name="Crear alerta", exact=True).click()
    expect(page.locator("#toasts")).to_contain_text("mayor que cero")
    assert page.locator("#tool-panel .rows li").count() == 1


def test_se_reconecta_sola(local, chromium):
    page = open_page(chromium, local)
    page.route("**/api/**", lambda r: r.abort())
    page.route(local + "/", lambda r: r.abort())
    page.evaluate("location.hash = 'mercado'")
    expect(page.locator("#offline")).to_be_visible(timeout=20000)
    expect(page.get_by_role("button", name="Reintentar").first).to_be_visible()
    page.unroute("**/api/**")
    page.unroute(local + "/")
    expect(page.locator("#offline")).to_be_hidden(timeout=10000)
    expect(page.locator("#brief")).to_contain_text("Resumen de hoy")
    expect(page.locator("#view-mercado")).not_to_contain_text("Sin conexión")


def test_teclado_y_buscador(local, chromium):
    page = open_page(chromium, local + "#mercado")
    page.keyboard.press("Tab")
    expect(page.get_by_role("link", name="Ir al contenido")).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.locator("#view-mercado")).to_be_visible()  # saltar al contenido no cambia de sección
    page.keyboard.press("Control+k")
    page.locator("#palette-input").fill("compra 5 de NVDA")
    page.wait_for_timeout(500)
    page.keyboard.press("Enter")
    expect(page.locator("#amount")).to_have_value("5")
    expect(page.locator("#view-terminal")).to_contain_text("NVDA")


def test_movil(local, chromium):
    page = open_page(chromium, local, 375, 812)
    page.locator("#more").click()
    page.get_by_role("button", name="Calculadora").click()
    box = page.locator("#tool-panel").bounding_box()
    assert box["width"] >= 355 and box["height"] == 812  # toda la pantalla, salvo la barra de desplazamiento
    page.locator("#tool-panel [aria-label^=Cerrar]").click()
    page.locator("#more").click()
    page.get_by_role("button", name="Laboratorio").click()
    expect(page.locator("#view-laboratorio")).to_be_visible()


def test_web_cada_visitante_usa_su_clave_y_no_se_guarda(web, chromium):
    page = open_page(chromium, web)
    sent = []
    page.on("request", lambda r: sent.append((r.url, r.headers.get("x-wallbit-key"))))
    expect(page.locator("#account-btn")).to_contain_text("Conectar Wallbit")
    page.locator("#account-btn").click()
    page.locator("#connect-key").fill("clave-equivocada-000000000")
    page.locator("#connect-go").click()
    expect(page.locator("#connect-error")).to_contain_text("inválida")
    page.locator("#connect-key").fill(KEY)
    page.locator("#connect-go").click()
    expect(page.locator("#account-btn")).to_contain_text("US$ 1,290.00")
    page.wait_for_timeout(1500)
    assert KEY not in json.dumps(page.evaluate("({...localStorage})"))
    assert not [u for u, k in sent if k and "/api/w/" not in u]  # la clave solo viaja a las rutas de la cuenta
    assert not [u for u, _ in sent if KEY in u]
