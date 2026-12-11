"""Simulación fija de aportes mensuales con datos de cierre ajustados."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date, timedelta

import httpx

from .validar import _history

SYMBOLS = ("VT", "SGOV", "SPY")
WEIGHTS = {"VT": .60, "SGOV": .40}
START, END = date(2021, 1, 4), date(2026, 11, 30)
MONTHLY, BAND = 100.0, .05


@dataclass
class Result:
    value: float
    deposited: float
    twr: float
    drawdown: float
    orders: int
    costs: float


def simulate(daily, weights, *, fee, band, slippage=0, contribution=MONTHLY) -> Result:
    """Señal al cierre anterior; transacción al siguiente cierre disponible."""
    holdings = dict.fromkeys(weights, 0.0)
    cash = deposited = costs = 0.0
    previous_value, growth, peak, drawdown = 0.0, 1.0, 1.0, 0.0
    previous_month = None
    previous_prices = None
    orders = 0
    rate = fee + slippage
    for day, prices in daily:
        month = (day.year, day.month)
        flow = contribution if month != previous_month else 0.0
        if flow:
            cash += flow
            deposited += flow
            inputs = previous_prices or prices
            before = {s: holdings[s] * inputs[s] for s in weights}
            held = sum(before.values())
            targets = {s: (held + cash) * w for s, w in weights.items()}
            beyond = band is not None and held and any(abs(before[s] / held - w) > band for s, w in weights.items())
            if beyond:
                for ticker in weights:
                    qty = min(holdings[ticker], max(0.0, before[ticker] - targets[ticker]) / inputs[ticker])
                    if qty <= 1e-9:
                        continue
                    gross = qty * prices[ticker]
                    cash += gross * (1 - rate)
                    holdings[ticker] -= qty
                    costs += gross * rate
                    orders += 1
            deficits = {s: max(0.0, targets[s] - holdings[s] * inputs[s]) for s in weights}
            total_deficit = sum(deficits.values())
            available = cash / (1 + rate)
            for ticker, desired in deficits.items():
                nominal = min(desired, available * desired / total_deficit) if total_deficit else 0
                if nominal <= 1e-9:
                    continue
                holdings[ticker] += nominal / prices[ticker]
                cash -= nominal * (1 + rate)
                costs += nominal * rate
                orders += 1
        current = cash + sum(holdings[s] * prices[s] for s in weights)
        growth *= current / (previous_value + flow)
        peak = max(peak, growth)
        drawdown = min(drawdown, growth / peak - 1)
        previous_month, previous_prices, previous_value = month, prices, current
    return Result(previous_value, deposited, growth ** (252 / len(daily)) - 1, drawdown, orders, costs)


async def main() -> None:
    async with httpx.AsyncClient(timeout=25, headers={"User-Agent": "Mozilla/5.0"}) as http:
        raw = dict(zip(SYMBOLS, await asyncio.gather(*(_history(http, s) for s in SYMBOLS))))
    epoch = date(1970, 1, 1)
    days = sorted(set.intersection(*(set(v) for v in raw.values())))
    daily = [(epoch + timedelta(days=key), {s: raw[s][key] for s in SYMBOLS})
             for key in days if START <= epoch + timedelta(days=key) <= END]
    if not daily or daily[0][0] != START or daily[-1][0] != END:
        raise SystemExit("La fuente no cubre las fechas fijadas para el estudio.")
    print(f"Simulación histórica · {START} a {END} · {len(daily)} sesiones · USD {MONTHLY:g} por mes")
    strategies = (
        ("VT/SGOV · aportes", WEIGHTS, None),
        ("VT/SGOV · banda 5 pp", WEIGHTS, BAND),
        ("VT/SGOV · mensual", WEIGHTS, 0.0),
        ("SPY · aportes", {"SPY": 1.0}, None),
    )
    for fee, slip in ((0, 0), (.004, .0005), (.008, .001)):
        print(f"\nComisión {fee:.2%} por orden · deslizamiento {slip:.2%}")
        for label, weights, band in strategies:
            r = simulate(daily, weights, fee=fee, band=band, slippage=slip)
            print(f"{label:24} TWR anual {r.twr:6.2%} · caída {r.drawdown:7.2%} · saldo USD {r.value:,.2f} · "
                  f"aportes USD {r.deposited:,.2f} · {r.orders} órdenes · costos USD {r.costs:,.2f}")


if __name__ == "__main__":
    asyncio.run(main())
