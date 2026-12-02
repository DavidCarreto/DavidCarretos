"""Vigilância do dashboard (corre no agendador, que é um serviço à parte).

Desde 02/12/2026 (dashboard vivo mas sem responder durante 5,5 h; o systemd só reinicia quando o processo morre):
- a cada minuto o agendador abre http://127.0.0.1:8000/login;
- 3 falhas seguidas → reinicia o carretos-web (`sudo -n systemctl restart carretos-web`, que o servidor já permite
  ao utilizador da app; ver deploy/setup_servidor.sh) e avisa o David: «Studio em baixo — reiniciado às HH:MM»;
- se 5 minutos depois do reinício ainda não responder → 2.º aviso, a pedir intervenção (uma vez);
- quando volta a responder → «Studio voltou a responder»;
- no máximo um reinício a cada 10 minutos. Fora do servidor (sem o serviço instalado) não faz nada.
"""
from __future__ import annotations

import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

URL = "http://127.0.0.1:8000/login"
FAILS_TO_RESTART = 3
ESCALATE_AFTER = 300            # 5 minutos depois do reinício
COOLDOWN = 600
UNIT = Path("/etc/systemd/system/carretos-web.service")
_STATE = {"fails": 0, "last_restart": 0.0, "thread": None, "down": False, "escalated": False}


def _hhmm(now: float) -> str:
    return datetime.fromtimestamp(now).strftime("%H:%M")


def check_once(get=None, restart=None, alert=None, now=None) -> str:
    """Uma verificação. Devolve uma linha para o registo (vazia se estiver tudo bem)."""
    import requests
    get = get or (lambda: requests.get(URL, timeout=10, allow_redirects=False).status_code)
    alert = alert or _alert
    now = now if now is not None else time.time()
    try:
        ok = get() in (200, 303)
    except Exception:  # noqa: BLE001
        ok = False
    if ok:
        _STATE["fails"] = 0
        if _STATE["down"]:
            _STATE.update(down=False, escalated=False)
            _safe(alert, f"✅ Studio voltou a responder ({_hhmm(now)}).")
            return "dashboard voltou a responder"
        return ""
    _STATE["fails"] += 1
    if _STATE["down"] and not _STATE["escalated"] and now - _STATE["last_restart"] >= ESCALATE_AFTER:
        _STATE["escalated"] = True
        _safe(alert, f"🆘 Studio continua em baixo {int((now - _STATE['last_restart']) // 60)} minutos depois do "
                     "reinício automático. Precisa de intervenção: consola da Hetzner → "
                     "systemctl restart carretos-web (ver journalctl -u carretos-web).")
        return "dashboard continua em baixo depois do reinício: pedida intervenção"
    if _STATE["fails"] < FAILS_TO_RESTART:
        return f"dashboard sem responder ({_STATE['fails']}/{FAILS_TO_RESTART})"
    if now - _STATE["last_restart"] < COOLDOWN:
        return "dashboard sem responder (reiniciado há pouco: à espera)"
    restart = restart or (lambda: subprocess.run(["sudo", "-n", "/usr/bin/systemctl", "restart", "carretos-web"],
                                                 timeout=90, check=True, capture_output=True))
    _STATE.update(last_restart=now, fails=0, down=True, escalated=False)
    try:
        restart()
        msg = f"⚠️ Studio em baixo — reiniciado às {_hhmm(now)}."
    except Exception as exc:  # noqa: BLE001
        msg = f"⚠️ Studio em baixo desde há 3 minutos e o reinício automático falhou às {_hhmm(now)} ({type(exc).__name__})."
    _safe(alert, msg)
    return msg


def _safe(alert, text: str) -> None:
    try:
        alert(text)
    except Exception:  # noqa: BLE001
        pass


def _alert(text: str) -> None:
    from . import notify
    notify.send(text)                      # alerta do sistema: só para o David (chat de sempre)


def _loop() -> None:
    while True:
        time.sleep(60)
        try:
            line = check_once()
            if line:
                print(datetime.now().strftime("%H:%M"), "vigilância:", line, flush=True)
        except Exception as exc:  # noqa: BLE001
            print("vigilância do dashboard:", exc, flush=True)


def can_restart() -> bool:
    """O servidor deixa o utilizador da app reiniciar o carretos-web sem palavra-passe? (sudoers da instalação)"""
    try:
        r = subprocess.run(["sudo", "-n", "-l", "/usr/bin/systemctl", "restart", "carretos-web"],
                           timeout=15, capture_output=True)
        return r.returncode == 0
    except Exception:  # noqa: BLE001
        return False


def start() -> None:
    if _STATE["thread"] is not None:
        return
    if not UNIT.exists():
        print("Vigilância do dashboard: inativa (o serviço carretos-web não está instalado nesta máquina).", flush=True)
        return
    t = threading.Thread(target=_loop, name="vigia-dashboard", daemon=True)
    t.start()
    _STATE["thread"] = t
    ok = can_restart()
    print("Vigilância do dashboard ATIVA: verifica o /login a cada minuto; 3 falhas seguidas → reinicia o "
          "carretos-web e avisa no Telegram." + ("" if ok else " ⚠ ATENÇÃO: sem permissão para reiniciar o "
                                                            "carretos-web (sudo): só vai avisar."), flush=True)
    if not ok:
        _safe(_alert, "⚠️ Vigilância do Studio: o servidor não deixa reiniciar o dashboard sozinho (permissão sudo). "
                      "Se ficar bloqueado, só chega o aviso.")
