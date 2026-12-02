"""Proteções do dashboard depois de 02/12/2026 (502 com ~110 pedidos simultâneos)."""
import asyncio

import pytest

pytest.importorskip("fastapi")


async def _call(app_mod, cookie, inner):
    """Chama o limitador como o servidor faz (ASGI) e devolve o código HTTP."""
    out = {}
    async def receive():
        return {"type": "http.request", "body": b""}
    async def send(msg):
        if msg["type"] == "http.response.start":
            out["status"] = msg["status"]
    scope = {"type": "http", "method": "GET", "path": "/post/1", "query_string": b"",
             "headers": [(b"cookie", f"cs={cookie}".encode())], "client": ("1.2.3.4", 1)}
    await app_mod._Limiter(inner)(scope, receive, send)
    return out.get("status")


async def _ok(scope, receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


def test_busy_returns_503_instead_of_hanging(monkeypatch):
    import carretos_social.web.app as app_mod
    monkeypatch.setenv("WEB_ESPERA_SEGUNDOS", "0.05")

    async def run():
        app_mod._BUSY.update(sem=asyncio.Semaphore(0), loop=asyncio.get_running_loop(), per={})   # tudo ocupado
        return await _call(app_mod, "x", _ok)
    assert asyncio.run(run()) == 503


def test_cancelled_request_frees_its_slot(monkeypatch):
    import carretos_social.web.app as app_mod
    monkeypatch.setenv("WEB_ESPERA_SEGUNDOS", "0.2")
    monkeypatch.setenv("WEB_MAX_PEDIDOS", "1")

    async def run():
        app_mod._BUSY.update(sem=None, loop=None, per={})
        async def stuck(scope, receive, send):
            await asyncio.sleep(3600)
        t = asyncio.create_task(_call(app_mod, "a", stuck))
        await asyncio.sleep(0.02)
        t.cancel()                                               # o cliente desistiu (CancelledError)
        try:
            await t
        except asyncio.CancelledError:
            pass
        return await _call(app_mod, "a", _ok)                    # a vaga foi libertada
    assert asyncio.run(run()) == 200


def test_watchdog_restart_alert_and_escalation():
    from carretos_social import web_watchdog as w
    w._STATE.update(fails=0, last_restart=0.0, down=False, escalated=False)
    restarted, alerts = [], []
    def bad():
        raise OSError("ligação recusada")
    kw = dict(get=bad, restart=lambda: restarted.append(1), alert=alerts.append)
    t0 = 1_000_000
    for i in range(2):                                                    # 1.º e 2.º minuto: ainda não
        assert "sem responder" in w.check_once(now=t0 + 60 * i, **kw)
    assert not restarted and not alerts
    assert "reiniciado às" in w.check_once(now=t0 + 120, **kw)            # 3.ª falha seguida
    assert restarted == [1] and alerts[-1].startswith("⚠️ Studio em baixo — reiniciado às")
    for m in range(1, 5):                                                 # continua em baixo: sem reiniciar outra vez
        w.check_once(now=t0 + 120 + 60 * m, **kw)
    assert restarted == [1] and len(alerts) == 1
    assert "intervenção" in w.check_once(now=t0 + 120 + 300, **kw)       # 5 min depois do reinício: 2.º aviso
    assert "Precisa de intervenção" in alerts[-1]
    w.check_once(now=t0 + 120 + 360, **kw)
    assert sum("intervenção" in a for a in alerts) == 1                   # só uma vez
    assert w.check_once(get=lambda: 200, alert=alerts.append, now=t0 + 900) == "dashboard voltou a responder"
    assert "voltou a responder" in alerts[-1]
    assert w.check_once(get=lambda: 200, alert=alerts.append, now=t0 + 960) == ""


def test_watchdog_restarts_a_really_stuck_process(tmp_path):
    """Bloqueio simulado: um servidor que aceita a ligação mas nunca responde (como a 02/12) → reinício."""
    import socket
    import threading
    import requests
    from carretos_social import web_watchdog as w
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(50)
    port = srv.getsockname()[1]
    conns = []
    threading.Thread(target=lambda: [conns.append(srv.accept()) for _ in range(10)], daemon=True).start()
    get = lambda: requests.get(f"http://127.0.0.1:{port}/login", timeout=0.5).status_code
    w._STATE.update(fails=0, last_restart=0.0, down=False, escalated=False)
    restarted, alerts = [], []
    lines = [w.check_once(get=get, restart=lambda: restarted.append(1), alert=alerts.append, now=5000 + 60 * i)
             for i in range(3)]
    srv.close()
    assert restarted == [1] and "reiniciado às" in lines[-1] and alerts


def test_one_session_cannot_take_all_slots(monkeypatch):
    import carretos_social.web.app as app_mod
    monkeypatch.setenv("WEB_ESPERA_SEGUNDOS", "0.05")
    monkeypatch.setenv("WEB_MAX_POR_SESSAO", "1")

    async def run():
        app_mod._BUSY.update(sem=None, loop=None, per={})
        hold = asyncio.Event()
        async def slow(scope, receive, send):
            await hold.wait()
            await _ok(scope, receive, send)
        first = asyncio.create_task(_call(app_mod, "a", slow))
        await asyncio.sleep(0.01)
        same = await _call(app_mod, "a", _ok)                    # a mesma sessão já tem 1 pedido a correr
        other = await _call(app_mod, "b", _ok)                   # outra pessoa entra
        hold.set()
        return same, other, await first
    assert asyncio.run(run()) == (503, 200, 200)


def test_missing_post_is_404_and_server_survives(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import carretos_social.web.app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "ROOT", tmp_path)
    monkeypatch.setenv("SETUP_CODE", "codigo-teste")
    monkeypatch.setenv("DICTATION_PRELOAD", "0")
    monkeypatch.delenv("DASHBOARD_PASSWORD", raising=False)
    c = TestClient(app_mod.app)
    c.post("/configurar", data={"codigo": "codigo-teste", "admin_password": "segredo123", "admin_email": "d@e.pt"})
    c.post("/login", data={"username": "david", "password": "segredo123"})
    for path in ("/post/99999", "/post/99999/copiar"):
        r = c.get(path)
        assert r.status_code == 404 and "não existe" in r.text
    assert c.get("/login").status_code == 200


def test_route_guard_turns_systemexit_into_500(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import carretos_social.web.app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)

    @app_mod.app.get("/sobre/_teste_sair")              # caminho público (sem login)
    def _sair():
        raise SystemExit("isto terminava o servidor")
    c = TestClient(app_mod.app)
    r = c.get("/sobre/_teste_sair", follow_redirects=False)
    assert r.status_code == 500 and "continua a funcionar" in r.text
    assert c.get("/login", follow_redirects=False).status_code in (200, 303)


def test_only_one_process_is_leader(tmp_path, monkeypatch):
    import subprocess
    import sys
    import carretos_social.web.app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    app_mod._LEADER["fh"] = None
    assert app_mod._try_leader() is True
    code = ("import carretos_social.web.app as a, pathlib; a.DATA_DIR = pathlib.Path(%r); "
            "print(a._try_leader())" % str(tmp_path))
    other = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip().splitlines()[-1]
    assert other == "False"                                                  # o 2.º processo não é líder


def test_no_systemexit_outside_cli():
    """SystemExit só na linha de comando (cli.py). Nos módulos usados pelo dashboard e pelo agendador termina o
    processo inteiro (causa do 502 de 02/12/2026). Única exceção: o agendador sai de propósito quando o código é
    atualizado, para o systemd o arrancar com a versão nova."""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "carretos_social"
    allowed = {("scheduler.py", "raise SystemExit(0)")}
    bad = []
    for f in root.rglob("*.py"):
        if f.name in ("cli.py", "__main__.py"):
            continue
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("#")[0]
            if re.search(r"raise\s+SystemExit|sys\.exit\(|os\._exit\(", code) and \
                    (f.name, code.strip()) not in allowed:
                bad.append(f"{f.relative_to(root)}:{n}: {code.strip()}")
    assert not bad, "SystemExit fora da linha de comando:\n" + "\n".join(bad)


def test_only_one_scheduler_at_a_time(tmp_data):
    import subprocess
    import sys
    from carretos_social import scheduler
    scheduler._INSTANCE["fh"] = None
    scheduler.hold_single_instance()
    code = ("import carretos_social.config as c, pathlib, threading, time, sys; c.DATA_DIR = pathlib.Path(%r); "
            "from carretos_social import scheduler as s; "
            "t = threading.Thread(target=s.hold_single_instance, daemon=True); t.start(); t.join(3); "
            "print('a espera' if t.is_alive() else 'entrou')" % str(tmp_data))
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30).stdout
    assert "a espera" in out and "outro agendador" in out
    scheduler._INSTANCE["fh"].close()
    scheduler._INSTANCE["fh"] = None
