"""Todas as rotas do dashboard com números/identificadores no endereço, chamadas com valores que NÃO existem:
nenhuma pode derrubar o processo (502 de 02/12/2026) nem dar erro 500; o dashboard continua a responder.
Inclui as ações do bot do Telegram com números de publicações inexistentes."""
import re

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

VAL = {"pid": "999999", "mid": "999999", "iid": "999999", "uid": "999999", "acc_id": "conta_inexistente",
       "vid": "voz_inexistente", "stamp": "20990101_000000", "name": "nao_existe.jpg", "theme": "tema_inexistente",
       "grupo": "grupo_inexistente", "key": "aviso_inexistente", "pasta": "fotos", "nome": "nao_existe.jpg",
       "qual": "10", "sid": "seg_inexistente", "tid": "faixa_inexistente",
       "lote_id": "999999", "n": "0", "jid": "999999"}


@pytest.fixture
def admin(tmp_path, monkeypatch):
    import carretos_social.web.app as app_mod
    for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "SOCIAL_ANTHROPIC_API_KEY", "ELEVENLABS_API_KEY",
              "DASHBOARD_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SETUP_CODE", "codigo-teste")
    monkeypatch.setenv("DICTATION_PRELOAD", "0")
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "ROOT", tmp_path)
    monkeypatch.setattr(app_mod.jobs, "start_worker", lambda: None)
    c = TestClient(app_mod.app, raise_server_exceptions=False)
    c.post("/configurar", data={"codigo": "codigo-teste", "admin_password": "segredo123", "admin_email": "d@e.pt"})
    c.post("/login", data={"username": "david", "password": "segredo123"})
    return c, app_mod


def test_every_route_with_missing_ids_survives(admin):
    from starlette.routing import Route
    c, app_mod = admin
    seen, bad = 0, []
    for r in app_mod.app.routes:
        if not isinstance(r, Route) or "{" not in r.path:
            continue
        unknown = set(re.findall(r"\{(\w+)\}", r.path)) - set(VAL)
        assert not unknown, f"rota nova com parâmetro sem valor de teste: {r.path} → acrescentar a VAL"
        path = re.sub(r"\{(\w+)\}", lambda m: VAL[m.group(1)], r.path)
        for method in sorted((r.methods or set()) - {"HEAD"}):
            resp = c.request(method, path, data={"action": "guardar"} if method == "POST" else None,
                             follow_redirects=False)
            seen += 1
            if resp.status_code >= 500:
                bad.append(f"{resp.status_code} {method} {r.path}")
    assert seen >= 40
    assert not bad, "rotas com erro ao receber identificadores inexistentes:\n" + "\n".join(bad)
    assert c.get("/login", follow_redirects=False).status_code == 200


def test_unknown_account_toggle_writes_nothing(admin):
    c, _ = admin
    from carretos_social.db import connect
    r = c.post("/mensagens/conta/conta_inexistente", data={"enabled": "1"}, follow_redirects=False)
    assert r.status_code == 404
    with connect() as conn:
        dump = " ".join(f"{k} {v}" for k, v in conn.execute("SELECT key, value FROM settings"))
    assert "conta_inexistente" not in dump


def test_telegram_bot_actions_with_missing_posts(tmp_data, monkeypatch):
    from carretos_social import team_telegram as tt
    from carretos_social.web import users
    calls = []
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:segredo-do-bot")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "999")
    monkeypatch.setattr(tt, "api", lambda m, d=None, files=None, timeout=60: calls.append((m, d)) or {"ok": True})
    users.create("david", "David", "segredo123", is_admin=True)
    for data in ("ap:999999", "ok:999999:209912312359", "no:999999", "ap:abc", "xx:1", "ok:", ""):
        tt.handle_update({"update_id": 1, "callback_query": {"id": "c", "data": data,
                                                             "message": {"chat": {"id": 999, "type": "private"}}}})
    texts = [d.get("text", "") for m, d in calls if m in ("sendMessage", "answerCallbackQuery")]
    assert any("já não existe" in t for t in texts)
    tt.handle_update({"update_id": 2, "message": {"chat": {"id": 5, "type": "private"}, "text": "/start " + "x" * 300}})
    tt.handle_update({"update_id": 3})                                     # atualização vazia
