"""Modelo de riesgo del agente: qué tanto puede moverse un activo en el próximo mes.

Se entrena con modelo/entrenar.py y aquí solo se aplica, sin dependencias. Estima rango y probabilidad de caída;
no anticipa si el precio subirá o bajará, porque en la validación eso no superó al azar.
"""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

H = 21  # sesiones: un mes de bolsa
FEATURES = ("vol_5", "vol_22", "vol_66", "vol_252", "baja_22", "ret_21", "ret_126", "caida", "mercado_22", "mercado_252", "ret_mercado_21")
# Escala de riesgo de 1 a 7 de los fondos europeos (SRRI): topes de volatilidad anual en %.
SRRI = (0.5, 2, 5, 10, 15, 25)


def _vol(r: list[float]) -> float:
    return math.log(max(1e-4, math.sqrt(sum(x * x for x in r) / len(r))))


def features(p: list[float], market: list[float]) -> list[float]:
    """Variables del último día de `p`. Pide 253 cierres del activo y del S&P 500, de las mismas fechas."""
    lp, lm = [math.log(x) for x in p[-253:]], [math.log(x) for x in market[-253:]]
    r, m = [b - a for a, b in zip(lp, lp[1:])], [b - a for a, b in zip(lm, lm[1:])]
    month = r[-22:]
    total = sum(x * x for x in month) or 1e-9
    return [_vol(r[-5:]), _vol(month), _vol(r[-66:]), _vol(r), sum(x * x for x in month if x < 0) / total, lp[-1] - lp[-22], lp[-1] - lp[-127],
            lp[-1] - max(lp), _vol(m[-22:]), _vol(m), lm[-1] - lm[-22]]


@lru_cache(1)
def model() -> dict:
    return json.loads((Path(__file__).parent / "modelo.json").read_text(encoding="utf-8"))


def estimate(p: list[float], market: list[float]) -> dict:
    """Desvío diario esperado, rango a un mes y probabilidad de caer 10 % o más en el camino."""
    m = model()
    z = [(x - a) / s for x, a, s in zip(features(p, market), m["media"], m["desvio"])]
    log_sigma = m["vol"]["base"] + sum(c * x for c, x in zip(m["vol"]["coef"], z))
    sigma = math.exp(log_sigma)
    score = m["caida"]["base"] + sum(c * x for c, x in zip(m["caida"]["coef"], z + [log_sigma]))
    return {"sigma": sigma, "caida": 1 / (1 + math.exp(-score)), "q": {k: float(v) for k, v in m["cuantiles"].items()}}


def level(vol_pct: float) -> int:
    return 1 + sum(vol_pct >= x for x in SRRI)


def outlook(hist: dict[str, float], bench: dict[str, float]) -> dict | None:
    """Estimación de hoy y cuántas veces habría acertado este mismo modelo con el activo en 2026, año que no vio."""
    dates = [d for d in hist if d in bench]
    if len(dates) < 260:
        return None
    p, b = [hist[d] for d in dates], [bench[d] for d in dates]
    e = estimate(p, b)
    last, root = p[-1], e["sigma"] * math.sqrt(H)
    at = lambda q, days=H: last * math.exp(e["q"][q] * e["sigma"] * math.sqrt(days))
    cut = model()["ficha"]["hasta"]
    hits = tested = 0
    for i in range(252, len(p) - H):
        if dates[i] <= cut:
            continue
        x = estimate(p[i - 252:i + 1], b[i - 252:i + 1])
        move = math.log(p[i + H] / p[i]) / (x["sigma"] * math.sqrt(H))
        tested += 1
        hits += x["q"]["0.1"] <= move <= x["q"]["0.9"]
    annual = e["sigma"] * math.sqrt(252) * 100
    return {"precio": last, "fecha": dates[-1], "bajo": round(at("0.1"), 4), "alto": round(at("0.9"), 4),
            "bajo_pct": round((at("0.1") / last - 1) * 100, 2), "alto_pct": round((at("0.9") / last - 1) * 100, 2),
            "caida_pct": round(e["caida"] * 100, 1), "vol_pct": round(annual, 1), "nivel": level(annual), "sesiones": H,
            "abanico": [[d, round(at("0.1", d), 4), round(at("0.9", d), 4)] for d in range(0, H + 1, 3)],
            "historia": [[d, round(x, 4)] for d, x in zip(dates[-90:], p[-90:])],
            "aciertos_pct": round(hits / tested * 100) if tested >= 40 else None, "pruebas": tested, "movimiento_pct": round(root * 100, 2)}
