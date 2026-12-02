"""Proteções do dashboard depois de 02/12/2026 (502 com ~110 pedidos simultâneos)."""
import asyncio

import pytest

pytest.importorskip("fastapi")


def test_busy_returns_503_instead_of_hanging(monkeypatch):
    import carretos_social.web.app as app_mod
    monkeypatch.setenv("WEB_ESPERA_SEGUNDOS", "0.05")

    async def run():
        app_mod._BUSY["sem"], app_mod._BUSY["loop"] = asyncio.Semaphore(0), asyncio.get_running_loop()  # tudo ocupado
        from starlette.requests import Request
        req = Request({"type": "http", "method": "GET", "path": "/post/1", "headers": [], "query_string": b""})
        async def nxt(r):
            raise AssertionError("não devia chegar aqui")
        return await app_mod.limit_concurrency(req, nxt)
    resp = asyncio.run(run())
    assert resp.status_code == 503 and resp.headers["retry-after"] == "10"


def test_watchdog_restarts_after_three_failures():
    from carretos_social import web_watchdog as w
    w._STATE.update(fails=0, last_restart=0.0)
    restarted, alerts = [], []
    def bad():
        raise OSError("ligação recusada")
    w._STATE["down"] = False
    assert "sem responder" in w.check_once(get=bad, restart=lambda: restarted.append(1), alert=alerts.append, now=1000)
    assert not restarted and not alerts                                   # 1 minuto: ainda não
    assert "reiniciado" in w.check_once(get=bad, restart=lambda: restarted.append(1), alert=alerts.append, now=1000)
    assert restarted == [1] and alerts and "mais de 2 minutos" in alerts[0]
    for _ in range(3):                                                    # 10 min de intervalo entre reinícios
        w.check_once(get=bad, restart=lambda: restarted.append(1), alert=alerts.append, now=1100)
    assert restarted == [1]
    assert w.check_once(get=lambda: 200, alert=alerts.append, now=2000) == "dashboard voltou a responder"
    assert "voltou a responder" in alerts[-1] and w._STATE["fails"] == 0
    assert w.check_once(get=lambda: 200, alert=alerts.append, now=2060) == ""


def test_one_session_cannot_take_all_slots(monkeypatch):
    import carretos_social.web.app as app_mod
    monkeypatch.setenv("WEB_ESPERA_SEGUNDOS", "0.05")
    monkeypatch.setenv("WEB_MAX_POR_SESSAO", "1")

    async def run():
        from starlette.requests import Request
        app_mod._BUSY.update(sem=None, loop=None, per={})
        hold = asyncio.Event()
        def req(cookie):
            return Request({"type": "http", "method": "GET", "path": "/post/1", "query_string": b"",
                            "headers": [(b"cookie", f"cs={cookie}".encode())]})
        async def slow(r):
            await hold.wait()
            from starlette.responses import PlainTextResponse
            return PlainTextResponse("ok")
        async def fast(r):
            from starlette.responses import PlainTextResponse
            return PlainTextResponse("ok")
        first = asyncio.create_task(app_mod.limit_concurrency(req("a"), slow))
        await asyncio.sleep(0.01)
        same = await app_mod.limit_concurrency(req("a"), fast)        # a mesma sessão já tem 1 pedido a correr
        other = await app_mod.limit_concurrency(req("b"), fast)       # outra pessoa entra
        hold.set()
        return same.status_code, other.status_code, (await first).status_code
    assert asyncio.run(run()) == (503, 200, 200)
