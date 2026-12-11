"""Guardián: código puro y determinista. Ninguna decisión de la IA puede saltárselo."""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from decimal import ROUND_DOWN, ROUND_UP, Decimal

MIN_ORDER = Decimal(1)
CENT = Decimal("0.01")


def dec(x: float | str) -> Decimal:
    return Decimal(str(x))


def down(x: Decimal) -> Decimal:
    return max(Decimal(0), x).quantize(CENT, ROUND_DOWN)


def fee_for(amount: float, fee: tuple[float, float]) -> float:
    """Comisión de una orden, redondeada hacia arriba: nunca se subestima."""
    return float((dec(amount) * dec(fee[0]) + dec(fee[1])).quantize(CENT, ROUND_UP))


@dataclass
class Verdict:
    approved: bool = False
    symbol: str = ""
    total: float = 0.0    # se convierte en acciones
    probe: float = 0.0
    main: float = 0.0
    funding: float = 0.0
    fee_usd: float = 0.0
    outlay: float = 0.0   # lo que sale de tu cuenta: total + comisión
    even_pct: float = 0.0
    checks: list[dict] = field(default_factory=list)

    def check(self, ok: bool, text: str) -> bool:
        self.checks.append({"ok": ok, "text": text})
        return ok


def validate_mandate(m: dict, hard_cap: float) -> str | None:
    if not (2 <= m["amount"] <= hard_cap):
        return f"El monto debe estar entre $2 y tu tope de ${hard_cap:g}."
    if not (1 <= m["max_loss_pct"] <= 10):
        return "La pérdida máxima debe estar entre 1% y 10%."
    return None


def review(*, mandate: dict, decision: dict, symbols: tuple[str, ...], hard_cap: float, invest_cash: float,
           checking: float, wallbit_price: float, second_price: float | None, fee: tuple[float, float],
           already_bought: bool, stale: str = "", rng: random.Random | None = None) -> Verdict:
    rng = rng or random.Random()
    v = Verdict(symbol=decision["simbolo"])
    error = validate_mandate(mandate, hard_cap)
    ok = v.check(error is None, error or f"Mandato dentro del tope de ${hard_cap:g}")
    ok &= v.check(v.symbol in symbols, f"{v.symbol} está en la lista permitida")
    ok &= v.check(not already_bought, "No hay otra compra de este mandato")
    ok &= v.check(wallbit_price > 0, f"Wallbit cotiza {v.symbol} a ${wallbit_price:,.2f}")
    if second_price and wallbit_price > 0:
        gap = abs(wallbit_price / second_price - 1) * 100
        ok &= v.check(gap <= 3, f"Precio contrastado con una segunda fuente (diferencia {gap:.2f}%)")
        ok &= v.check(not stale, stale or "Los precios son recientes")
    else:
        ok &= v.check(False, "Sin segunda fuente de precio: no se compra a ciegas")

    pct, fixed = dec(fee[0]), dec(fee[1])
    # El mandato es el tope de desembolso: la comisión sale de ahí (1 centavo de margen por orden).
    reserve = 2 * (fixed + CENT) if pct or fixed else Decimal(0)
    target = dec(mandate["amount"]) * min(Decimal(1), max(Decimal(0), dec(decision["fraccion"])))
    total, cash = down((target - reserve) / (1 + pct)), dec(invest_cash)
    if target > cash and mandate.get("allow_funding"):
        # 1 USD es el mínimo de la API; si no alcanza, pasa lo que haya y reduce la compra.
        need = min(down(dec(checking)), max(Decimal(1), down(target - cash) + CENT))
        if need >= 1:
            v.funding = float(need)
    total = min(total, down((cash + dec(v.funding) - reserve) / (1 + pct)))
    enough = total >= 2 * MIN_ORDER
    ok &= v.check(enough, f"Monto a invertir: ${total:.2f}" if enough else
                  f"Saldo insuficiente: ${invest_cash:.2f} en inversión y ${checking:.2f} en cuenta")
    if enough:
        # Centavos aleatorios: ayudan a reconocer la orden, porque la API no documenta un identificador.
        probe = down((Decimal(5) if total >= 20 else Decimal(1)) + Decimal(rng.randint(1, 49)) / 100)
        rest = total - probe
        if rest < MIN_ORDER:
            probe, rest = total, Decimal(0)
        v.probe, v.main, v.total = float(probe), float(rest), float(total)
        v.fee_usd = round(sum(fee_for(x, fee) for x in (v.probe, v.main) if x), 2)
        v.outlay = round(v.total + v.fee_usd, 2)
        v.even_pct = round(2 * v.fee_usd / v.total * 100, 2)
        ok &= v.check(dec(v.outlay) <= dec(mandate["amount"]),
                      f"Desembolso máximo: ${v.outlay:.2f}, comisión incluida (${v.fee_usd:.2f})")
        v.check(True, f"Para empezar a ganar debe subir más de {v.even_pct:.2f}% (comisión de compra y venta)")
    v.approved = bool(ok)
    return v
