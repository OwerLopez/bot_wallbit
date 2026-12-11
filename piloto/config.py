from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

ROOT = (Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Proofline"
        if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent)
ENV_FILE = ROOT / ".env"
OFFICIAL_HOST = "api.wallbit.io"
VAULT = ("Proofline", "wallbit")  # entrada en el almacén seguro del sistema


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


# ---------- clave ----------
def vault_get() -> str:
    try:
        import keyring
        return keyring.get_password(*VAULT) or ""
    except Exception:  # sin almacén disponible (por ejemplo, un servidor Linux)
        return ""


def vault_set(key: str) -> None:
    import keyring
    keyring.set_password(*VAULT, key)


def vault_delete() -> None:
    try:
        import keyring
        keyring.delete_password(*VAULT)
    except Exception:
        pass


def find_key() -> tuple[str, str]:
    """(clave, origen). Prefiere el almacén seguro del sistema; luego entorno y archivo."""
    if key := vault_get():
        return key, "almacén seguro"
    if key := os.environ.get("WALLBIT_API_KEY", "").strip():
        return key, "archivo .env"
    file = os.environ.get("WALLBIT_API_KEY_FILE", "").strip()
    path = ROOT / file  # una ruta absoluta reemplaza a ROOT
    if not file or not path.is_file():
        return "", ""
    text = path.read_text(encoding="utf-8-sig", errors="ignore").strip()
    found = re.search(r"wlb_\w+", text)  # el archivo puede traer texto alrededor de la clave
    return (found.group(0) if found else text), f"archivo {path.name}"


def _base_url() -> str:
    """La clave solo viaja al servidor oficial, por HTTPS."""
    url = os.environ.get("WALLBIT_BASE_URL", f"https://{OFFICIAL_HOST}").rstrip("/")
    parts = urlparse(url)
    if parts.scheme != "https" or parts.netloc != OFFICIAL_HOST:
        raise SystemExit(f"WALLBIT_BASE_URL debe ser https://{OFFICIAL_HOST}")
    return url


@dataclass(frozen=True)
class Config:
    api_key: str
    base_url: str
    live: bool
    hard_cap: float
    symbols: tuple[str, ...]
    db_path: Path
    key_source: str = ""

    def __repr__(self) -> str:  # la clave nunca aparece en registros ni errores
        return f"Config(live={self.live}, hard_cap={self.hard_cap}, symbols={self.symbols})"

    @classmethod
    def load(cls) -> "Config":
        if getattr(sys, "frozen", False):
            ROOT.mkdir(parents=True, exist_ok=True)
        load_env()
        symbols = tuple(s.strip().upper() for s in os.environ.get("PILOTO_SYMBOLS", "SPY,QQQ,SGOV").split(",") if s.strip())
        key, source = find_key()
        return cls(api_key=key, base_url=_base_url(), live=os.environ.get("PILOTO_LIVE", "0").strip() == "1",
                   hard_cap=float(os.environ.get("PILOTO_HARD_CAP_USD", "100")), symbols=symbols,
                   db_path=Path(os.environ.get("PILOTO_DB", ROOT / "piloto.db")), key_source=source)
