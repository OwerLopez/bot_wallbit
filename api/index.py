"""Entrada de Vercel."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from piloto.nube import app  # noqa: E402,F401
