from __future__ import annotations

import hashlib
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

ROOT = (Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Proofline"
        if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent)
OFFICIAL_HOST = "api.wallbit.io"
VAULT = ("Proofline", "wallbit")  # entrada en el almacén seguro del sistema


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
    import keyring
    if keyring.get_password(*VAULT):
        keyring.delete_password(*VAULT)
    if keyring.get_password(*VAULT):
        raise RuntimeError("No se pudo retirar la credencial.")


def find_key() -> tuple[str, str]:
    """(clave, origen). Primero el almacén seguro; si no hay, el archivo privado que la persona indicó en .env."""
    if key := vault_get():
        return key, "almacén seguro"
    name = os.environ.get("WALLBIT_API_KEY_FILE", "").strip()
    if not name and (env := ROOT / ".env").is_file():
        for line in env.read_text(encoding="utf-8-sig").splitlines():
            k, _, v = line.partition("=")
            if k.strip() == "WALLBIT_API_KEY_FILE":
                name = v.strip()
    path = ROOT / name if name else None
    if path and path.is_file():
        text = path.read_text(encoding="utf-8-sig")
        found = re.search(r"wlb_[A-Za-z0-9_.\-]{16,}", text)
        if found:
            return found.group(0), "archivo privado"
    return "", ""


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

    def account_path(self) -> Path:
        """Una credencial nueva nunca hereda órdenes ni decisiones de otra sesión."""
        if not self.api_key:
            suffix = "desconectado"
        else:
            suffix = hashlib.sha256(self.api_key.encode()).hexdigest()[:24]
        return self.db_path.with_name(f"{self.db_path.stem}-{suffix}.db")

    @classmethod
    def load(cls) -> "Config":
        if getattr(sys, "frozen", False):
            ROOT.mkdir(parents=True, exist_ok=True)
        symbols = tuple(s.strip().upper() for s in os.environ.get("PILOTO_SYMBOLS", "SPY,QQQ,SGOV").split(",") if s.strip())
        key, source = find_key()
        return cls(api_key=key, base_url=_base_url(), live=os.environ.get("PILOTO_LIVE", "0").strip() == "1",
                   hard_cap=float(os.environ.get("PILOTO_HARD_CAP_USD", "100")), symbols=symbols,
                   db_path=Path(os.environ.get("PILOTO_DB", ROOT / "piloto.db")), key_source=source)
