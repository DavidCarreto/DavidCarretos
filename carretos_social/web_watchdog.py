"""Vigilância do dashboard (corre no agendador).

Desde 02/12/2026 (dashboard sem responder depois de ~110 pedidos ao mesmo tempo): a cada minuto o agendador abre
http://127.0.0.1:8000/login. Se falhar 2 vezes seguidas (em baixo há mais de 2 minutos), avisa o David pelo
Telegram e reinicia o carretos-web (o servidor já deixa o utilizador
da app fazer `sudo systemctl restart carretos-web` sem palavra-passe; ver deploy/setup_servidor.sh). Quando voltar
a responder, avisa outra vez. No máximo um reinício a cada 10 minutos. Fora do servidor (sem o serviço) não faz nada.
"""
from __future__ import annotations

import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

URL = "http://127.0.0.1:8000/login"
FAILS_TO_RESTART = 2
COOLDOWN = 600
UNIT = Path("/etc/systemd/system/carretos-web.service")
_STATE = {"fails": 0, "last_restart": 0.0, "thread": None, "down": False}


def check_once(get=None, restart=None, alert=None, now=None) -> str:
    """Uma verificação. Devolve uma linha para o registo (vazia se estiver tudo bem)."""
    import requests
    get = get or (lambda: requests.get(URL, timeout=10, allow_redirects=False).status_code)
    now = now if now is not None else time.time()
    try:
        ok = get() in (200, 303)
    except Exception:  # noqa: BLE001
        ok = False
    if ok:
        _STATE["fails"] = 0
        if _STATE["down"]:
            _STATE["down"] = False
            try:
                (alert or _alert)(f"✅ O dashboard voltou a responder. {datetime.fromtimestamp(now):%d/%m %H:%M}")
            except Exception:  # noqa: BLE001
                pass
            return "dashboard voltou a responder"
        return ""
    _STATE["fails"] += 1
    if _STATE["fails"] < FAILS_TO_RESTART:
        return f"dashboard sem responder ({_STATE['fails']}/{FAILS_TO_RESTART})"
    if now - _STATE["last_restart"] < COOLDOWN:
        return "dashboard sem responder (reiniciado há pouco: espera)"
    restart = restart or (lambda: subprocess.run(["sudo", "-n", "/usr/bin/systemctl", "restart", "carretos-web"],
                                                 timeout=60, check=True, capture_output=True))
    _STATE["last_restart"], _STATE["fails"], _STATE["down"] = now, 0, True
    try:
        restart()
        msg = "⚠️ O dashboard está em baixo há mais de 2 minutos: foi reiniciado sozinho."
    except Exception as exc:  # noqa: BLE001
        msg = f"⚠️ O dashboard deixou de responder e NÃO consegui reiniciá-lo ({type(exc).__name__})."
    try:
        (alert or _alert)(msg + f" {datetime.fromtimestamp(now):%d/%m %H:%M}")
    except Exception:  # noqa: BLE001
        pass
    return msg


def _alert(text: str) -> None:
    from . import notify
    notify.send(text)                      # alerta do sistema: só para o David (chat de sempre)


def _loop() -> None:
    while True:
        time.sleep(60)
        try:
            line = check_once()
            if line:
                print(datetime.now().strftime("%H:%M"), line, flush=True)
        except Exception as exc:  # noqa: BLE001
            print("vigilância do dashboard:", exc, flush=True)


def start() -> None:
    if _STATE["thread"] is None and UNIT.exists():
        t = threading.Thread(target=_loop, name="vigia-dashboard", daemon=True)
        t.start()
        _STATE["thread"] = t
