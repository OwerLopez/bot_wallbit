"""Entrena y valida el modelo de riesgo del agente con precios diarios reales.

    python -m pip install numpy scikit-learn httpx
    python modelo/entrenar.py            # descarga, valida y escribe piloto/modelo.json

Responde tres preguntas a un mes (21 sesiones):
  1. Entre qué precios es razonable que esté (rango con 80 % de los casos).
  2. Qué tan probable es que en el camino caiga 10 % o más.
  3. Si se puede anticipar la dirección. Solo se publica si gana al azar fuera de muestra.

Reglas: ninguna variable usa datos posteriores al día que describe, cada año se evalúa con un modelo entrenado
solo con años anteriores (dejando 21 sesiones de separación) y 2026 nunca entra en el entrenamiento publicado.
"""
from __future__ import annotations

import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.metrics import brier_score_loss, roc_auc_score

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from piloto.riesgo import FEATURES, H, features  # noqa: E402

CACHE = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "modelo" / "datos"
HOLDOUT = "2026-01-01"
DROP = 0.10
SYMBOLS = """SPY QQQ DIA IWM VTI VOO EFA EEM GLD SLV TLT IEF LQD HYG XLK XLF XLE XLV XLI XLP XLY XLU XLB XLRE XLC SMH ARKK
AAPL MSFT NVDA AMZN GOOGL META TSLA AVGO ORCL CRM ADBE AMD INTC CSCO QCOM TXN IBM MU AMAT NOW INTU NFLX DIS CMCSA T VZ TMUS
JPM BAC WFC C GS MS BLK SCHW AXP V MA PYPL SPGI BRK-B UNH JNJ LLY PFE MRK ABBV TMO ABT BMY AMGN GILD CVS ISRG
WMT COST HD LOW TGT NKE MCD SBUX KO PEP PG PM MO CL MDLZ BKNG F GM XOM CVX COP SLB OXY CAT DE BA GE HON LMT RTX UPS FDX MMM
NEE DUK SO LIN FCX NEM AMT PLD O SHOP UBER SNAP ROKU COIN PLTR MRNA BIIB VKTX AAL DAL CCL GME RIOT MARA""".split()


def load(symbol: str) -> dict[str, float] | None:
    path = CACHE / f"{symbol}.json"
    if not path.exists():
        r = httpx.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}", params={"range": "10y", "interval": "1d"},
                      headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
        time.sleep(0.5)
        try:
            res = r.json()["chart"]["result"][0]
            adj = res["indicators"]["adjclose"][0]["adjclose"]
            rows = {datetime.fromtimestamp(t, timezone.utc).date().isoformat(): p for t, p in zip(res["timestamp"], adj) if p}
        except (KeyError, IndexError, TypeError, ValueError):
            return None
        path.write_text(json.dumps(rows))
    rows = json.loads(path.read_text())
    return rows if len(rows) > 500 else None


def dataset() -> dict[str, np.ndarray]:
    CACHE.mkdir(parents=True, exist_ok=True)
    series = {s: d for s in SYMBOLS if (d := load(s))}
    bench = series["SPY"]
    X, vol, ret, low, day, sym = [], [], [], [], [], []
    for s, d in series.items():
        dates = [x for x in d if x in bench]
        p, m = [d[x] for x in dates], [bench[x] for x in dates]
        lp = np.log(p)
        r = np.diff(lp)
        for i in range(252, len(p) - H, 3):  # un día de cada tres: los vecinos son casi idénticos
            f = features(p[i - 252:i + 1], m[i - 252:i + 1])
            fut = r[i:i + H]
            X.append(f)
            vol.append(math.log(max(1e-4, math.sqrt(float(np.mean(fut ** 2))))))
            ret.append(float(fut.sum()))
            low.append(float(np.min(np.array(p[i + 1:i + H + 1])) / p[i] - 1))
            day.append(dates[i])
            sym.append(s)
    out = {k: np.array(v) for k, v in dict(X=X, vol=vol, ret=ret, low=low, day=day, sym=sym).items()}
    print(f"{len(series)} activos, {len(out['X'])} observaciones, {min(day)} a {max(day)}")
    return out


def fit(X, d, idx):
    mu, sd = X[idx].mean(0), X[idx].std(0) + 1e-9
    Z = (X - mu) / sd
    reg = Ridge(alpha=50).fit(Z[idx], d["vol"][idx])
    sigma = np.exp(reg.predict(Z))
    q = {a: float(np.quantile(d["ret"][idx] / (sigma[idx] * math.sqrt(H)), a)) for a in (.1, .5, .9)}
    drop = LogisticRegression(C=.5, max_iter=500).fit(np.c_[Z, np.log(sigma)][idx], d["low"][idx] <= -DROP)
    up = LogisticRegression(C=.05, max_iter=500).fit(Z[idx], d["ret"][idx] > 0)
    return dict(mu=mu, sd=sd, reg=reg, q=q, drop=drop, up=up, Z=Z, sigma=sigma)


def evaluate(m, d, idx) -> dict:
    y, s, r = d["vol"][idx], np.log(m["sigma"][idx]), d["ret"][idx]
    naive = d["X"][idx][:, FEATURES.index("vol_252")]
    month = d["X"][idx][:, FEATURES.index("vol_22")]
    lo, hi = m["q"][.1] * m["sigma"][idx] * math.sqrt(H), m["q"][.9] * m["sigma"][idx] * math.sqrt(H)
    fall = d["low"][idx] <= -DROP
    pf = m["drop"].predict_proba(np.c_[m["Z"], np.log(m["sigma"])][idx])[:, 1]
    pu = m["up"].predict_proba(m["Z"][idx])[:, 1]
    mse = lambda a: float(np.mean((y - a) ** 2))
    return {"n": int(len(idx)), "cobertura": float(np.mean((r >= lo) & (r <= hi))), "mejora_vs_anual": 1 - mse(s) / mse(naive),
            "mejora_vs_mes": 1 - mse(s) / mse(month), "auc_caida": float(roc_auc_score(fall, pf)), "tasa_caida": float(fall.mean()),
            "brier_caida": 1 - brier_score_loss(fall, pf) / brier_score_loss(fall, np.full(len(fall), fall.mean())),
            "auc_direccion": float(roc_auc_score(r > 0, pu)), "calibracion": [[float(pf[b].mean()), float(fall[b].mean()), int(b.sum())]
            for b in [(pf >= a) & (pf < c) for a, c in ((0, .05), (.05, .1), (.1, .2), (.2, .35), (.35, 1.01))] if b.sum() > 100]}


def main() -> None:
    d = dataset()
    X, day = d["X"], d["day"]
    order = sorted(set(day))
    folds = {}
    for year in range(2020, 2027):
        start = f"{year}-01-01"
        cut = order[max(0, np.searchsorted(order, start) - H - 1)]  # separación: ningún resultado cruza al año de prueba
        tr, te = np.where(day < cut)[0], np.where((day >= start) & (day < f"{year + 1}-01-01"))[0]
        if len(tr) < 3000 or len(te) < 500:
            continue
        m = fit(X, d, tr)
        folds[str(year)] = e = evaluate(m, d, te)
        gb = HistGradientBoostingRegressor(max_iter=200, learning_rate=.05).fit(X[tr], d["vol"][tr])
        gc = HistGradientBoostingClassifier(max_iter=150, learning_rate=.05).fit(X[tr], d["low"][tr] <= -DROP)
        print(year, {k: round(v, 3) for k, v in e.items() if isinstance(v, float)},
              "| árboles: mejora", round(1 - np.mean((d["vol"][te] - gb.predict(X[te])) ** 2) / np.mean((d["vol"][te] - X[te][:, FEATURES.index("vol_252")]) ** 2), 3),
              "auc", round(roc_auc_score(d["low"][te] <= -DROP, gc.predict_proba(X[te])[:, 1]), 3))
    cut = order[np.searchsorted(order, HOLDOUT) - H - 1]
    m = fit(X, d, np.where(day < cut)[0])
    final = evaluate(m, d, np.where(day >= HOLDOUT)[0])
    avg = lambda k: float(np.average([f[k] for f in folds.values()], weights=[f["n"] for f in folds.values()]))
    summary = {k: round(avg(k), 4) for k in ("cobertura", "mejora_vs_anual", "mejora_vs_mes", "auc_caida", "brier_caida", "auc_direccion")}
    print("promedio fuera de muestra", summary, "\n2026:", final)
    r6 = lambda v: [round(float(x), 6) for x in v]
    model = {"version": 1, "horizonte": H, "caida_pct": DROP * 100, "variables": list(FEATURES), "media": r6(m["mu"]), "desvio": r6(m["sd"]),
             "vol": {"coef": r6(m["reg"].coef_), "base": round(float(m["reg"].intercept_), 6)},
             "cuantiles": {str(k): round(v, 4) for k, v in m["q"].items()},
             "caida": {"coef": r6(m["drop"].coef_[0]), "base": round(float(m["drop"].intercept_[0]), 6)},
             "ficha": {"entrenado": datetime.now(timezone.utc).date().isoformat(), "desde": str(order[0]), "hasta": str(cut), "prueba_hasta": str(order[-1]),
                       "activos": int(len(set(d["sym"]))), "observaciones": int((day < cut).sum()), "probadas": int(sum(f["n"] for f in folds.values())),
                       "fuente": "Yahoo Finance, cierres diarios ajustados", "fuera_de_muestra": summary,
                       "por_anio": {y: {k: round(v, 4) if isinstance(v, float) else v for k, v in f.items() if k != "calibracion"} for y, f in folds.items()},
                       "calibracion": [[round(a, 4), round(b, 4), n] for a, b, n in final["calibracion"]]}}
    (ROOT / "piloto" / "modelo.json").write_text(json.dumps(model, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
