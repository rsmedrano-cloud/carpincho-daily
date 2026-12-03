"""Lo ya publicado, para no repetir notas entre ediciones.

Todo lo que el diario guarda vive en CASA ($CARPINCHO_HOME, por defecto ~/carpincho)."""
from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

CASA = Path(os.environ.get("CARPINCHO_HOME") or Path.home() / "carpincho").expanduser()
ARCHIVO = CASA / "estado.json"


def cargar() -> dict:
    try:
        return json.loads(ARCHIVO.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {"publicadas": {}}


def ya_salio(estado: dict, url: str) -> bool:
    return url in estado.get("publicadas", {})


def marcar(estado: dict, urls: list[str], dia: date) -> None:
    estado.setdefault("publicadas", {}).update({u: dia.isoformat() for u in urls})
    ARCHIVO.parent.mkdir(parents=True, exist_ok=True)
    tmp = ARCHIVO.with_suffix(".tmp")
    tmp.write_text(json.dumps(estado, ensure_ascii=False, indent=1))
    tmp.replace(ARCHIVO)
