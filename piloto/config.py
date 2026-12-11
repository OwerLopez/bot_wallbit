from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"


def load_env(path: Path = ENV_FILE) -> None:
    """Lee .env sin pisar variables ya definidas en el sistema."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip('"').strip("'")
        if value:
            os.environ.setdefault(key.strip(), value)


def _key() -> str:
    """WALLBIT_API_KEY o, igual que wallbit-cli, un archivo privado en WALLBIT_API_KEY_FILE."""
    if key := os.environ.get("WALLBIT_API_KEY", "").strip():
        return key
    file = os.environ.get("WALLBIT_API_KEY_FILE", "").strip()
    path = ROOT / file  # una ruta absoluta reemplaza a ROOT
    if not file or not path.is_file():
        return ""
    text = path.read_text(encoding="utf-8-sig", errors="ignore").strip()
    found = re.search(r"wlb_\w+", text)  # el archivo puede traer texto alrededor de la clave
    return found.group(0) if found else text


@dataclass(frozen=True)
class Config:
    api_key: str
    base_url: str
    live: bool
    hard_cap: float
    symbols: tuple[str, ...]
    db_path: Path

    @classmethod
    def load(cls) -> "Config":
        load_env()
        symbols = tuple(
            s.strip().upper()
            for s in os.environ.get("PILOTO_SYMBOLS", "SPY,QQQ,SGOV").split(",")
            if s.strip()
        )
        return cls(
            api_key=_key(),
            base_url=os.environ.get("WALLBIT_BASE_URL", "https://api.wallbit.io").rstrip("/"),
            live=os.environ.get("PILOTO_LIVE", "0").strip() == "1",
            hard_cap=float(os.environ.get("PILOTO_HARD_CAP_USD", "100")),
            symbols=symbols,
            db_path=Path(os.environ.get("PILOTO_DB", ROOT / "piloto.db")),
        )
