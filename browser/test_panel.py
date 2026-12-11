"""Pruebas del panel completo contra FastAPI y un bróker exclusivamente simulado."""
from __future__ import annotations

import os
import re
import socket
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from threading import Thread

import httpx
import pytest
import uvicorn
from playwright.sync_api import expect, sync_playwright

from piloto import committee, engine, market
from piloto.config import Config
from piloto.engine import Engine
from piloto.server import create_app
from piloto.wallbit import Wallbit


@pytest.fixture
def panel(tmp_path, monkeypatch):
    use_public_prices = os.environ.get("PROOFLINE_CAPTURE_MARKET") == "public"
    async def demo_quote(symbol, **_):
        price = {"SPY": 500.0, "QQQ": 400.0, "SGOV": 100.0}[symbol]
        series = [round(price * (0.96 + n / 3000 + ((n % 7) - 3) * 0.001), 2) for n in range(120)]
        return {"price": price, "at": datetime.now(timezone.utc).isoformat(), "serie": series,
                "serie_fechas": [(date(2026, 1, 1) + timedelta(days=n)).isoformat() for n in range(len(series))],
                "sobre_media_200": True, "momento_20d_pct": 1.0,
                "volatilidad_anual_pct": 14.0, "caida_desde_maximo_pct": -0.4}

    async def quotes(symbols):
        return {symbol: await demo_quote(symbol) for symbol in symbols}

    async def news():
        return []

    def forbid_wallbit(request):
        raise AssertionError(f"Tráfico externo prohibido en las pruebas: {request.method} {request.url.path}")

    monkeypatch.setattr(committee, "credentials", lambda: False)
    if not use_public_prices:
        monkeypatch.setattr(market, "quote", demo_quote)
        monkeypatch.setattr(market, "snapshot", quotes)
    monkeypatch.setattr(market, "headlines", news)
    monkeypatch.setattr(engine, "HOLD_EVERY", 0.18)
    cfg = Config("", "https://api.wallbit.io", False, 100, ("SPY", "QQQ", "SGOV"), tmp_path / "e2e.db")
    app = create_app(Engine(cfg, api=Wallbit("", cfg.base_url, httpx.MockTransport(forbid_wallbit))))
    app.state.engines["sim"].ex.poll = 0.08
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        worker = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started and time.monotonic() < deadline:
                time.sleep(0.025)
            assert server.started
            yield f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            worker.join(timeout=10)


@pytest.fixture
def chromium():
    with sync_playwright() as playwright:
        channel = os.environ.get("PROOFLINE_BROWSER_CHANNEL")
        browser = playwright.chromium.launch(channel=channel or None)
        yield browser
        browser.close()


def test_simular_conciliar_pausar_vender_e_imprimir(panel, chromium, tmp_path):
    page = chromium.new_page(viewport={"width": 1440, "height": 900}, accept_downloads=True, reduced_motion="reduce")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(panel)
    expect(page.locator("#analyze")).to_be_enabled(timeout=20000)
    expect(page.locator("#mode-label")).to_have_text("Simulación · dinero ficticio")
    expect(page.locator("#chart-price")).not_to_have_text("—", timeout=25000)
    assert page.evaluate("document.documentElement.scrollHeight <= innerHeight + 1")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    for panel_id in ("#chart-panel", ".left-desk", ".trade-desk", ".activity-panel"):
        rect = page.locator(panel_id).bounding_box()
        assert rect and rect["y"] >= 0 and rect["y"] + rect["height"] <= 900, panel_id
    page.get_by_role("button", name="Abrir detalle del estado").click()
    expect(page.get_by_role("dialog", name="Estado de la ejecución")).to_contain_text("LISTO")
    page.keyboard.press("Escape")
    expect(page.get_by_role("button", name="Abrir detalle del estado")).to_be_focused()
    if axe := os.environ.get("PROOFLINE_AXE"):
        page.evaluate(Path(axe).read_text(encoding="utf-8"))
        audit = page.evaluate("""async () => await axe.run({
            runOnly: {type: 'tag', values: ['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']}
        })""")
        assert not audit["violations"], {v["id"]: [x["target"] for x in v["nodes"]] for v in audit["violations"]}
    capture = os.environ.get("PROOFLINE_CAPTURAS")
    if capture:
        target = Path(capture)
        target.mkdir(parents=True, exist_ok=True)
        page.locator("[data-dialog=guide-dialog]").click()
        expect(page.get_by_role("dialog", name="De la orden al recibo")).to_be_visible()
        page.screenshot(path=target / "portada.png", animations="disabled")
        page.keyboard.press("Escape")
    page.locator("#watchlist button[data-symbol=SPY]").click()
    page.get_by_role("button", name="60", exact=True).click()
    slider = page.locator("#chart-slider")
    slider.focus()
    slider.press("ArrowLeft")
    expect(slider).to_have_attribute("aria-valuetext", re.compile(r"Cierre 59 de 60"))
    page.locator("#chart-expand").click()
    expect(page.get_by_role("dialog", name="Vista ampliada del gráfico").locator("#chart")).to_be_visible()
    expect(page.locator("#chart-slider")).to_have_attribute("aria-valuetext", re.compile(r"Cierre 59 de 60"))
    page.keyboard.press("Escape")
    expect(page.locator("#chart-expand")).to_be_focused()
    page.get_by_role("button", name="Mercados", exact=True).click()
    expect(page.get_by_role("dialog", name="Catálogo de mercado")).to_be_visible()
    page.locator("#market-list .market-card").nth(1).get_by_role("button", name="Ver en gráfico").click()
    expect(page.locator("#chart-asset")).to_contain_text("QQQ")
    page.locator("#tab-account").focus()
    page.keyboard.press("ArrowRight")
    expect(page.locator("#tab-orders")).to_have_attribute("aria-selected", "true")
    page.keyboard.press("Home")
    expect(page.locator("#tab-account")).to_have_attribute("aria-selected", "true")
    page.locator("#analyze").click()
    expect(page.locator("#engine-state")).to_have_text("PLAN LISTO", timeout=35000)
    expect(page.locator("#plan-expires")).to_be_visible()
    page.locator("#amount").fill("30")
    expect(page.locator("#execute")).to_be_disabled()
    page.locator("#amount").fill("25")
    if capture:
        page.screenshot(path=target / "plan.png", animations="disabled")
    page.locator("#execute").click()
    expect(page.locator("#seal-state")).to_contain_text("Ejecución simulada verificada", timeout=25000)
    expect(page.locator("#engine-state")).to_have_text("INVERTIDO", timeout=12000)
    expect(page.locator("#metric-value-note")).to_contain_text("1 posición")
    expect(page.locator("#seal-hash")).to_have_text(re.compile(r"^[a-f0-9]{64}$"))
    if capture:
        page.screenshot(path=target / "dashboard.png", animations="disabled")
    page.locator("#tab-orders").click()
    page.locator("#operations details").nth(1).locator("summary").click()
    expect(page.get_by_text("Activo · Coincide").first).to_be_visible()
    page.locator("#pause").click()
    expect(page.locator("#pause")).to_have_attribute("aria-pressed", "true")
    page.locator("#pause").click()
    expect(page.locator("#pause")).to_have_attribute("aria-pressed", "false")
    with page.expect_download() as download:
        page.locator("#csv").click()
    file = tmp_path / "operations.csv"
    download.value.save_as(file)
    assert "simulación" in file.read_text(encoding="utf-8-sig")
    page.locator("#view-orders").get_by_role("button", name="Abrir recibo").click()
    expect(page.get_by_role("dialog", name="Sello del recibo")).to_be_visible()
    if capture:
        page.screenshot(path=target / "evidencia.png", animations="disabled")
    page.evaluate("window.print = () => { document.documentElement.dataset.printRequested = 'true'; }")
    page.locator("#print-receipt").click()
    expect(page.locator("html")).to_have_attribute("data-print-requested", "true")
    expect(page.locator("#print-sheet")).to_contain_text("SIMULACIÓN: dinero ficticio")
    page.pdf(path=(target.parent / "recibo-simulacion.pdf" if capture else tmp_path / "receipt.pdf"), format="A4")
    page.keyboard.press("Escape")
    page.once("dialog", lambda confirm: confirm.accept())
    page.locator("#sell").click()
    expect(page.locator("#engine-state")).to_have_text("TERMINADO", timeout=12000)
    page.locator("#sim-settings-open").click()
    page.locator("#reset").click()
    expect(page.locator("#engine-state")).to_have_text("LISTO")
    expect(page.locator("#seal-state")).to_contain_text("En espera")
    assert not errors


def test_movil_teclado_y_escenario_de_rechazo(panel, chromium):
    page = chromium.new_page(viewport={"width": 390, "height": 844}, reduced_motion="reduce")
    page.goto(panel)
    page.keyboard.press("Tab")
    expect(page.get_by_role("link", name="Ir al simulador y al panel")).to_be_focused()
    page.keyboard.press("Enter")
    expect(page).to_have_url(re.compile(r"#workspace$"))
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator("#connect-open").focus()
    page.keyboard.press("Enter")
    expect(page.get_by_role("dialog")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).not_to_be_visible()
    expect(page.locator("#connect-open")).to_be_focused()
    capture = os.environ.get("PROOFLINE_CAPTURAS")
    if capture:
        page.locator("#workspace").evaluate("(el) => el.scrollIntoView()")
        page.screenshot(path=Path(capture) / "movil.png", animations="disabled")
    page.locator("#mode-real").click()
    expect(page.locator("#mode-label")).to_have_text("Wallbit real")
    expect(page.locator("#analyze")).to_be_disabled()
    page.locator("#mode-sim").click()
    expect(page.locator("#mode-label")).to_have_text("Simulación · dinero ficticio")
    page.get_by_role("button", name="Orden", exact=True).click()
    expect(page.locator("#mandate-title")).to_be_focused()
    page.locator("#sim-settings-open").click()
    page.locator("#scenario").select_option("rechazo")
    page.locator("#reset").click()
    expect(page.locator("#engine-message")).to_have_text("Práctica reiniciada.")
    page.locator("#analyze").click()
    page.locator("#execute").click()
    expect(page.locator("#engine-state")).to_have_text("ERROR", timeout=13000)
    expect(page.locator("#seal-state")).to_contain_text("En espera")
