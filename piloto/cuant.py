"""Cálculo cuantitativo sobre precios reales. Puro, sin red y con pruebas.

Convenciones: rendimientos diarios simples, 252 sesiones por año, y ninguna señal usa datos que aún no existían.
"""
from __future__ import annotations

import math
import random
import statistics as st

YEAR = 252


def returns(p: list[float]) -> list[float]:
    return [b / a - 1 for a, b in zip(p, p[1:])]


def sma(p: list[float], n: int) -> float | None:
    return st.fmean(p[-n:]) if len(p) >= n else None


def ema(p: list[float], n: int) -> list[float]:
    k, out = 2 / (n + 1), [p[0]]
    for x in p[1:]:
        out.append(out[-1] + k * (x - out[-1]))
    return out


def rsi(p: list[float], n: int = 14) -> float | None:
    """RSI con el suavizado original de Wilder."""
    if len(p) <= n:
        return None
    moves = [b - a for a, b in zip(p, p[1:])]
    up, down = st.fmean(max(x, 0) for x in moves[:n]), st.fmean(max(-x, 0) for x in moves[:n])
    for x in moves[n:]:
        up, down = (up * (n - 1) + max(x, 0)) / n, (down * (n - 1) + max(-x, 0)) / n
    if not down:
        return 100.0 if up else 50.0
    return 100 - 100 / (1 + up / down)


def drawdown(p: list[float]) -> list[float]:
    top, out = p[0], []
    for x in p:
        top = max(top, x)
        out.append(x / top - 1)
    return out


def metrics(p: list[float], rf: float = 0.0) -> dict:
    r = returns(p)
    years = len(r) / YEAR
    annual = (p[-1] / p[0]) ** (1 / years) - 1 if years else 0.0
    vol = st.pstdev(r) * math.sqrt(YEAR)
    worst = sorted(r)[:max(1, len(r) // 20)]
    return {"total_pct": round((p[-1] / p[0] - 1) * 100, 2), "anual_pct": round(annual * 100, 2), "vol_pct": round(vol * 100, 2),
            "sharpe": round((annual - rf) / vol, 2) if vol else None, "caida_max_pct": round(min(drawdown(p)) * 100, 2),
            "var95_pct": round(worst[-1] * 100, 2), "cvar95_pct": round(st.fmean(worst) * 100, 2),
            "dias_verdes_pct": round(sum(x > 0 for x in r) / len(r) * 100, 1)}


def align(series: dict[str, dict[str, float]]) -> tuple[list[str], dict[str, list[float]]]:
    """Deja solo las fechas que todos los activos comparten."""
    dates = sorted(set.intersection(*(set(s) for s in series.values()))) if series else []
    return dates, {k: [s[d] for d in dates] for k, s in series.items()}


def corr(a: list[float], b: list[float]) -> float | None:
    ma, mb = st.fmean(a), st.fmean(b)
    sa, sb = math.sqrt(sum((x - ma) ** 2 for x in a)), math.sqrt(sum((x - mb) ** 2 for x in b))
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb) if sa and sb else None


def beta(asset: list[float], bench: list[float]) -> float | None:
    mb, ma = st.fmean(bench), st.fmean(asset)
    var = sum((y - mb) ** 2 for y in bench)
    return sum((x - ma) * (y - mb) for x, y in zip(asset, bench)) / var if var else None


# ---------- lectura técnica ----------
def pulse(p: list[float]) -> dict:
    """Siete indicadores conocidos. Cada uno vota +1, 0 o −1; el resultado describe la tendencia, no recomienda."""
    last, out = p[-1], []

    def add(name: str, value: str, vote: int, why: str) -> None:
        out.append({"nombre": name, "valor": value, "voto": vote, "lectura": why})

    for n in (20, 50, 200):
        if m := sma(p, n):
            above = last > m
            add(f"Media de {n} días", f"{m:,.2f}", 1 if above else -1, "El precio está por encima" if above else "El precio está por debajo")
    if (x := rsi(p)) is not None:
        add("RSI 14", f"{x:.0f}", -1 if x > 70 else 1 if x < 30 else 0, "Sobrecomprado" if x > 70 else "Sobrevendido" if x < 30 else "Neutral")
    if len(p) > 35:
        line = [a - b for a, b in zip(ema(p, 12), ema(p, 26))]
        hist = line[-1] - ema(line, 9)[-1]
        add("MACD", f"{hist:+.2f}", 1 if hist > 0 else -1, "Impulso al alza" if hist > 0 else "Impulso a la baja")
    if len(p) > 20:
        mid, sd = st.fmean(p[-20:]), st.pstdev(p[-20:])
        z = (last - mid) / (2 * sd) if sd else 0
        add("Bandas de Bollinger", f"{z * 100:+.0f}%", -1 if z > 1 else 1 if z < -1 else 0,
            "Sobre la banda superior" if z > 1 else "Bajo la banda inferior" if z < -1 else "Dentro de las bandas")
    if len(p) > 63:
        m3 = last / p[-64] - 1
        add("Impulso de 3 meses", f"{m3 * 100:+.1f}%", 1 if m3 > 0.02 else -1 if m3 < -0.02 else 0, "Sube" if m3 > 0.02 else "Baja" if m3 < -0.02 else "Lateral")
    score = round(sum(x["voto"] for x in out) / len(out) * 100) if out else 0
    label = "Alcista fuerte" if score >= 60 else "Alcista" if score >= 20 else "Bajista fuerte" if score <= -60 else "Bajista" if score <= -20 else "Neutral"
    return {"puntaje": score, "etiqueta": label, "indicadores": out}


# ---------- prueba de estrategias ----------
STRATEGIES = {"mantener": "Comprar y mantener", "medias": "Cruce de medias 50/200", "media200": "Precio sobre su media de 200 días",
              "impulso": "Impulso de 6 meses", "rsi": "Rebote con RSI"}


def _wanted(name: str, p: list[float], i: int, holding: bool) -> bool:
    """¿Estar invertido mañana, sabiendo solo los cierres hasta el día i?"""
    past = p[max(0, i - 260):i + 1]
    if name == "medias":
        return sma(past, 50) > sma(past, 200)
    if name == "media200":
        return past[-1] > sma(past, 200)
    if name == "impulso":
        return past[-1] > past[-127]
    if name == "rsi":
        x = rsi(past[-90:])
        return x < 35 or (holding and x < 65)
    return True


def backtest(name: str, p: list[float], fee: float = 0.004, warmup: int = 200) -> dict:
    """Simula la estrategia sobre precios reales. Todas empiezan el mismo día para poder compararlas."""
    if name not in STRATEGIES:
        raise ValueError("Estrategia desconocida.")
    if len(p) < warmup + 60:
        raise ValueError("Hace falta más historia para esta prueba.")
    value, inside, trades, curve, days_in = 1.0, False, 0, [1.0], 0
    for i in range(warmup, len(p) - 1):
        want = _wanted(name, p, i, inside)
        if want != inside:  # se decide con el cierre de hoy y se paga la comisión al cambiar
            value *= 1 - fee
            inside, trades = want, trades + 1
        if inside:
            value *= p[i + 1] / p[i]
            days_in += 1
        curve.append(value)
    return {"estrategia": name, "nombre": STRATEGIES[name], "curva": [round(x, 5) for x in curve], "operaciones": trades,
            "expuesto_pct": round(days_in / (len(curve) - 1) * 100), **metrics(curve)}


def dca(hist: dict[str, float], monthly: float, fee: float = 0.004) -> dict:
    """Aporta la misma cantidad el primer día de bolsa de cada mes y valora la posición cada día."""
    shares = put = 0.0
    month, curve, paid = "", [], []
    for day, price in hist.items():
        if day[:7] != month:
            month = day[:7]
            shares += monthly * (1 - fee) / price
            put += monthly
        curve.append(round(shares * price, 2))
        paid.append(round(put, 2))
    return {"fechas": list(hist), "curva": curve, "puesto": paid, "aportado": paid[-1], "valor": curve[-1],
            "resultado_pct": round((curve[-1] / paid[-1] - 1) * 100, 2)}


def montecarlo(p: list[float], days: int = YEAR, runs: int = 600, block: int = 10, seed: int = 7) -> dict:
    """Remuestrea bloques de rendimientos reales pasados. Es un abanico de escenarios, no un pronóstico."""
    r, rng = returns(p), random.Random(seed)
    if len(r) < 60:
        raise ValueError("Hace falta más historia para proyectar.")
    paths = []
    for _ in range(runs):
        v, path = 1.0, [1.0]
        while len(path) <= days:
            k = rng.randrange(len(r) - block + 1)
            for x in r[k:k + block]:
                v *= 1 + x
                path.append(v)
        paths.append(path[:days + 1])
    step = max(1, days // 60)
    at = list(range(0, days + 1, step))
    bands = {q: [] for q in (5, 25, 50, 75, 95)}
    for d in at:
        column = sorted(path[d] for path in paths)
        for q in bands:
            bands[q].append(round(column[min(runs - 1, int(q / 100 * runs))], 4))
    ends = [path[-1] for path in paths]
    return {"dias": at, "bandas": {f"p{q}": v for q, v in bands.items()}, "prob_perdida_pct": round(sum(x < 1 for x in ends) / runs * 100),
            "escenarios": runs}
