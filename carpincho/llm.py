"""Cliente mínimo de Ollama. Solo stdlib.

Dónde está Ollama sale de config/sources.yaml (llm:), y se puede pisar con variables de entorno:
- CARPINCHO_OLLAMA=http://host:puerto: Ollama directo (por defecto http://127.0.0.1:11434);
- CARPINCHO_LLM_HOST=host: Ollama escucha en 127.0.0.1 en otra máquina; se abre un túnel ssh propio
  mientras dura la edición y se cierra al terminar;
- CARPINCHO_MODELO=nombre: el modelo.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import time
import urllib.request
from contextlib import contextmanager

MODELO = os.environ.get("CARPINCHO_MODELO", "qwen3:8b")
HOST_SSH = os.environ.get("CARPINCHO_LLM_HOST", "")
URL = os.environ.get("CARPINCHO_OLLAMA", "")


def configurar(cfg: dict) -> None:
    """Lo de config/sources.yaml (llm: modelo, url, ssh); las variables de entorno mandan."""
    global MODELO, HOST_SSH, URL
    MODELO = os.environ.get("CARPINCHO_MODELO") or cfg.get("modelo") or MODELO
    HOST_SSH = os.environ.get("CARPINCHO_LLM_HOST") or cfg.get("ssh") or HOST_SSH
    URL = os.environ.get("CARPINCHO_OLLAMA") or cfg.get("url") or URL


class SinLLM(RuntimeError):
    pass


def _puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def ollama():
    """Da la URL base de Ollama; si hace falta, con un túnel ssh que vive lo que dura el bloque."""
    if URL or not HOST_SSH:
        base = (URL or "http://127.0.0.1:11434").rstrip("/")
        try:
            urllib.request.urlopen(base + "/api/tags", timeout=5).read()
        except OSError as ex:
            raise SinLLM(f"Ollama no responde en {base}: {ex}") from ex
        yield base
        return
    port = _puerto_libre()
    p = subprocess.Popen(
        ["ssh", "-N", "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes",
         "-o", "ControlMaster=no", "-o", "ControlPath=none",
         "-L", f"127.0.0.1:{port}:127.0.0.1:11434", HOST_SSH],
        stdin=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(40):
            if p.poll() is not None:
                raise SinLLM(f"túnel a {HOST_SSH}: {p.stderr.read().decode(errors='replace').strip()}")
            try:
                urllib.request.urlopen(base + "/api/tags", timeout=2).read()
                break
            except OSError:
                time.sleep(0.25)
        else:
            raise SinLLM(f"Ollama no responde por el túnel a {HOST_SSH}")
        yield base
    finally:
        p.terminate()
        p.wait(timeout=5)


def chat(base: str, sistema: str, usuario: str, esquema: dict, temperatura: float = 0.3,
         timeout: int = 600) -> dict:
    """Una llamada con salida JSON forzada por esquema. Sin 'thinking': más rápido y alcanza."""
    cuerpo = {
        "model": MODELO, "stream": False, "think": False, "format": esquema,
        "options": {"temperature": temperatura, "num_ctx": 16384},
        "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": usuario}],
    }
    req = urllib.request.Request(base + "/api/chat", data=json.dumps(cuerpo).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.load(r)
    except OSError as ex:
        raise SinLLM(str(ex)) from ex
    try:
        return json.loads(d["message"]["content"])
    except (KeyError, json.JSONDecodeError) as ex:
        raise SinLLM(f"respuesta no es JSON: {d.get('message', {}).get('content', '')[:200]}") from ex
