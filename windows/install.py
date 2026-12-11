"""Instalador por usuario de la edición local de Proofline."""
from __future__ import annotations

import os
import shutil
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from win32com.client import Dispatch


def payload() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "Proofline.exe"


def install() -> Path:
    programs = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Proofline"
    programs.mkdir(parents=True, exist_ok=True)
    destination = programs / "Proofline.exe"
    staged = programs / "Proofline.instalando"
    try:
        shutil.copyfile(payload(), staged)
        staged.replace(destination)
    finally:
        staged.unlink(missing_ok=True)

    menu = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    menu.mkdir(parents=True, exist_ok=True)
    shell = Dispatch("WScript.Shell")
    for name, arguments in (("Proofline", "panel"), ("Proofline · Demostración", "demo")):
        link = shell.CreateShortcut(str(menu / f"{name}.lnk"))
        link.TargetPath = str(destination)
        link.Arguments = arguments
        link.WorkingDirectory = str(programs)
        link.Save()
    return destination


def main() -> None:
    if "--verify-package" in sys.argv:
        if not payload().is_file() or payload().stat().st_size < 1024:
            raise SystemExit(1)
        return
    root = tk.Tk()
    root.title("Instalar Proofline")
    root.resizable(False, False)
    box = ttk.Frame(root, padding=24)
    box.grid()
    ttk.Label(box, text="Proofline para Windows", font=("Segoe UI", 17)).grid(sticky="w")
    ttk.Label(box, text="Instalación local para tu usuario. Incluye un acceso a la demostración con dinero ficticio.",
              wraplength=415, justify="left").grid(sticky="w", pady=(12, 18))

    def confirm() -> None:
        try:
            destination = install()
        except (OSError, ValueError) as exc:
            messagebox.showerror("Instalación incompleta",
                                 "Cierra Proofline y revisa el acceso a tu carpeta de programas.\n" + str(exc), parent=root)
            return
        messagebox.showinfo("Instalación terminada", f"Abre Proofline desde el menú Inicio.\n\n{destination}", parent=root)
        root.destroy()

    ttk.Button(box, text="Instalar", command=confirm).grid(row=2, column=0, sticky="w")
    ttk.Button(box, text="Cerrar", command=root.destroy).grid(row=2, column=0, sticky="e")
    root.mainloop()


if __name__ == "__main__":
    main()
