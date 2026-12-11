"""Validación histórica de las reglas con precios reales (Yahoo). No es rentabilidad obtenida ni una promesa.

Cada 20 sesiones decide solo con datos anteriores, entra al cierre siguiente y mantiene 20 sesiones.
"""
from __future__ import annotations

import httpx

from .committee import rules
from .market import signals

SYMBOLS = ("SPY", "QQQ", "BIL")  # BIL sustituye a SGOV, que solo existe desde 2020
HOLD = 20


async def _history(http: httpx.AsyncClient, symbol: str) -> dict[int, float]:
    for host in ("query2", "query1"):
        try:
            r = await http.get(f"https://{host}.finance.yahoo.com/v8/finance/chart/{symbol}?range=15y&interval=1d")
            r.raise_for_status()
            res = r.json()["chart"]["result"][0]
            prices = res["indicators"]["adjclose"][0]["adjclose"]
            return {t // 86400: p for t, p in zip(res["timestamp"], prices) if p}
        except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
            continue
    raise SystemExit(f"No se pudieron descargar los precios de {symbol}.")


def backtest(prices: dict[str, list[float]], fee: float, pick=None) -> dict:
    """pick=None usa las reglas; si no, mantiene siempre ese símbolo."""
    n, value, peak, drawdown, wins, periods, held = len(prices[SYMBOLS[0]]), 1.0, 1.0, 0.0, 0, 0, None
    for t in range(252, n - HOLD - 1, HOLD):
        choice = pick or rules(SYMBOLS, {s: signals(p[t - 251:t + 1]) for s, p in prices.items()})["simbolo"]
        start = value
        if choice != held:
            value *= (1 - fee) if held is None else (1 - fee) ** 2
            held = choice
        p = prices[choice]
        entry = value
        for d in range(t + 2, t + HOLD + 2):
            value = entry * p[d] / p[t + 1]
            peak = max(peak, value)
            drawdown = min(drawdown, value / peak - 1)
        wins += value > start
        periods += 1
    years = periods * HOLD / 252
    return {"anual": (value ** (1 / years) - 1) * 100, "caida": drawdown * 100, "aciertos": wins / periods * 100, "anios": years}


async def main() -> None:
    async with httpx.AsyncClient(timeout=25, headers={"User-Agent": "Mozilla/5.0"}) as http:
        raw = {s: await _history(http, s) for s in SYMBOLS}
    days = sorted(set.intersection(*(set(v) for v in raw.values())))
    prices = {s: [v[d] for d in days] for s, v in raw.items()}
    print(f"Historia real: {len(days)} sesiones\n")
    print(f"{'Estrategia':<30}{'Anual':>9}{'Peor caída':>13}{'Meses ganados':>16}")
    for fee in (0.0, 0.004):
        for name, pick in (("Reglas de Proofline", None), ("Comprar y mantener SPY", "SPY")):
            r = backtest(prices, fee, pick)
            print(f"{name + f' ({fee:.1%})':<30}{r['anual']:>8.1f}%{r['caida']:>12.1f}%{r['aciertos']:>15.0f}%")
    print("\nLo pasado no garantiza lo futuro.")
