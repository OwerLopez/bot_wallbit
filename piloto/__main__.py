"""Uso: python -m piloto [conectar | revisar | panel | demo | mcp | validar | --version]"""
from __future__ import annotations

import asyncio
import getpass
import os
import sys
from dataclasses import replace

from .config import ENV_FILE, Config, vault_set


def _save(values: dict[str, str]) -> None:
    ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
    lines = ENV_FILE.read_text(encoding="utf-8-sig").splitlines() if ENV_FILE.exists() else []
    out = [line for line in lines if line.split("=", 1)[0].strip() not in values]
    out += [f"{k}={v}" for k, v in values.items()]
    ENV_FILE.write_text("\n".join(out) + "\n", encoding="utf-8")


def connect() -> None:
    print("Vincular tu cuenta de Wallbit")
    print("1) Entra a https://developer.wallbit.io/dashboard > Agents > Create agent")
    print("2) Marca read y, si tu plan es Pro o Max, trade. Copia la clave (se muestra una sola vez)\n")
    key = getpass.getpass("Pega aquí tu clave (no se verá en pantalla) y pulsa Enter: ").strip()
    if not key:
        sys.exit("No se guardó nada.")
    cap = input("Tope máximo en USD que Proofline podrá invertir [100]: ").strip() or "100"
    try:
        float(cap)
    except ValueError:
        sys.exit("El tope debe ser un número.")
    live = input("¿Permitir órdenes con dinero real? Escribe SI para aceptar [no]: ").strip().upper() in ("SI", "SÍ")
    vault_set(key)
    _save({"PILOTO_HARD_CAP_USD": cap, "PILOTO_LIVE": "1" if live else "0"})
    print("\nClave guardada en el almacén seguro de tu sistema. Comprobando...\n")
    asyncio.run(check(replace(Config.load(), api_key=key, hard_cap=float(cap), live=live)))
    panel()


def panel(demo: bool = False) -> None:
    import socket
    import threading
    import webbrowser
    from pathlib import Path
    from tempfile import TemporaryDirectory

    import uvicorn

    from .engine import Engine
    from .server import create_app
    # Un solo Proofline a la vez: dos procesos con el mismo mandato podrían comprar dos veces.
    port, lock_port = (8766, 8767) if demo else (8765, 8764)
    url = f"http://127.0.0.1:{port}"
    with socket.socket() as lock:
        try:
            lock.bind(("127.0.0.1", lock_port))
            lock.listen()
        except OSError:
            sys.exit(f"Proofline ya está abierto en {url}")
        print(f"\nPanel abierto en {url}. Deja esta ventana abierta.")
        if not os.environ.get("PILOTO_NO_BROWSER"):
            threading.Timer(1.5, webbrowser.open, (url,)).start()
        if demo:
            with TemporaryDirectory(prefix="proofline-demo-") as directory:
                cfg = Config("", "https://api.wallbit.io", False, 100, ("SPY", "QQQ", "SGOV"),
                             Path(directory) / "demo.db")
                uvicorn.run(create_app(Engine(cfg), demo=True), host="127.0.0.1", port=port,
                            log_level="warning", access_log=False, server_header=False)
        else:
            uvicorn.run(create_app(), host="127.0.0.1", port=port, log_level="warning",
                        access_log=False, server_header=False)


async def check(cfg: Config) -> None:
    from . import market
    from .wallbit import Wallbit, WallbitError

    if not cfg.api_key:
        sys.exit("Falta la clave. Ejecuta: python -m piloto conectar")
    api = Wallbit(cfg.api_key, cfg.base_url)
    try:
        holdings = await api.holdings()
        print(f"  Cuenta corriente : ${await api.checking():,.2f}")
        print(f"  Para invertir    : ${holdings.get('USD', 0):,.2f}")
        rate, _ = await api.fee_rate()
        print(f"  Comisión         : {rate * 100:.2f}% por operación")
        for s in cfg.symbols:
            try:
                print(f"  {s:<5}en Wallbit  : ${float((await api.asset(s))['price']):,.2f}")
            except WallbitError as exc:
                print(f"  {s:<5}en Wallbit  : no disponible ({exc})")
        print(f"  Dinero real      : {'ACTIVADO' if cfg.live else 'apagado'} (tope ${cfg.hard_cap:g})")
        opens = "abierta" if market.is_open() else f"cerrada; abre {market.next_open().astimezone():%d/%m %H:%M}"
        print(f"  Bolsa            : {opens}\n\nVinculación correcta.")
    except WallbitError as exc:
        sys.exit(f"\nNo se pudo vincular: {exc}")
    finally:
        await api.close()


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else "panel"
    if command == "conectar":
        connect()
    elif command == "revisar":
        asyncio.run(check(Config.load()))
    elif command == "panel":
        panel()
    elif command == "demo":
        panel(demo=True)
    elif command == "--version":
        print("Proofline 0.2.0")
    elif command == "validar":
        from .validar import main as validate
        asyncio.run(validate())
    elif command == "mcp":
        from .mcp_server import server
        server.run()
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
