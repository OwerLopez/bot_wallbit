"""Guardián: código puro y determinista. Ninguna decisión de la IA puede saltárselo."""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from decimal import ROUND_DOWN, Decimal

MIN_ORDER = 1.0


def cents(x: float) -> float:
    return float(Decimal(str(x)).quantize(Decimal("0.01"), ROUND_DOWN))


@dataclass
class Verdict:
    approved: bool = False
    symbol: str = ""
    total: float = 0.0
    probe: float = 0.0
    main: float = 0.0
    funding: float = 0.0
    fee_usd: float = 0.0
    checks: list[dict] = field(default_factory=list)

    def check(self, ok: bool, text: str) -> bool:
        self.checks.append({"ok": ok, "text": text})
        return ok


def validate_mandate(m: dict, hard_cap: float) -> str | None:
    if not (2 <= m["amount"] <= hard_cap):
        return f"El monto debe estar entre $2 y tu tope de ${hard_cap:g} (PILOTO_HARD_CAP_USD)."
    if not (1 <= m["max_loss_pct"] <= 10):
        return "La pérdida máxima debe estar entre 1% y 10%."
    return None


def review(*, mandate: dict, decision: dict, symbols: tuple[str, ...], hard_cap: float, invest_cash: float,
           checking: float, wallbit_price: float, second_price: float | None, fee: tuple[float, float],
           already_bought: bool, rng: random.Random | None = None) -> Verdict:
    rng = rng or random.Random()
    v = Verdict(symbol=decision["simbolo"])
    error = validate_mandate(mandate, hard_cap)
    ok = v.check(error is None, error or f"Mandato dentro del tope de ${hard_cap:g}")
    ok &= v.check(v.symbol in symbols, f"{v.symbol} está en la lista permitida")
    ok &= v.check(not already_bought, "No hay otra compra de este mandato")
    ok &= v.check(wallbit_price > 0, f"Wallbit cotiza {v.symbol} a ${wallbit_price:,.2f}")
    if second_price:
        gap = abs(wallbit_price / second_price - 1) * 100
        ok &= v.check(gap <= 3, f"Precio contrastado con segunda fuente (diferencia {gap:.2f}%)")
    else:
        v.check(True, "Segunda fuente de precio no disponible; se usa solo Wallbit")

    target = cents(mandate["amount"] * min(1.0, max(0.0, decision["fraccion"])))
    if target * 1.02 > invest_cash and mandate.get("allow_funding"):
        # 1 USD es el mínimo de la API; si no alcanza, pasa lo que haya y reduce la compra.
        need = min(cents(checking), max(1.0, cents(target * 1.02 - invest_cash) + 0.01))
        if need >= 1:
            v.funding = cents(need)
    total = cents(min(target, (invest_cash + v.funding) * 0.98))
    ok &= v.check(total >= 2 * MIN_ORDER,
                  f"Monto a invertir: ${total:.2f}" if total >= 2 * MIN_ORDER else
                  f"Saldo insuficiente: ${invest_cash:.2f} en inversión y ${checking:.2f} en cuenta")
    if total >= 2 * MIN_ORDER:
        # Centavos aleatorios: la huella que permite reconocer la orden, porque la API no da un id.
        base = 5.0 if total >= 20 else 1.0
        v.probe = cents(base + rng.randint(1, 49) / 100)
        rest = cents(total - v.probe)
        if rest < MIN_ORDER:
            v.probe, rest = total, 0.0
        v.main, v.total = rest, cents(v.probe + rest)
        orders = 1 + (rest > 0)
        v.fee_usd = round(v.total * fee[0] + fee[1] * orders, 2)
        v.check(True, f"Comisión estimada de compra: ${v.fee_usd:.2f} ({fee[0] * 100:.2f}%)")
        even = 2 * v.fee_usd / v.total * 100
        v.check(True, f"Para empezar a ganar debe subir más de {even:.2f}% (comisión de compra y venta)")
    v.approved = bool(ok)
    return v
