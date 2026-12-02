"""Telegram por pessoa: ligar, avisos de publicação para quem aprova, «✓ Aprovar» pelo Telegram."""
import json
from datetime import datetime, timedelta

import pytest

pytest.importorskip("fastapi")


@pytest.fixture
def tg(monkeypatch):
    """Telegram simulado: guarda cada chamada à API (nada sai para a rede)."""
    from carretos_social import team_telegram as tt
    calls = []

    def fake_api(method, data=None, files=None, timeout=60):
        calls.append((method, dict(data or {})))
        return {"ok": True, "result": {"username": "CarretosStudioBot"}}
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:segredo-do-bot")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "999")                  # chat de sempre do David
    monkeypatch.setenv("TELEGRAM_BOT_USERNAME", "CarretosStudioBot")
    monkeypatch.setattr(tt, "api", fake_api)
    monkeypatch.setattr(tt, "thumbnail", lambda conn, row: None)
    return calls


@pytest.fixture
def team(tmp_data):
    from carretos_social.web import users
    david = users.create("david", "David", "segredo123", is_admin=True, email="david@exemplo.pt")
    ana = users.create("ana", "Ana Teste", "senha-ana-1", email="ana@exemplo.pt")
    users.set_account_perms(ana, {"ig_carretosgroup": {"aprovar"}})
    filipe = users.create("filipe", "Filipe", "senha-fil-1", email="filipe@exemplo.pt")
    users.set_account_perms(filipe, {"ig_carretosgroup": {"criar"}})
    return {"david": david, "ana": ana, "filipe": filipe}


def _start(tt, code, chat="555", ctype="private"):
    return tt.handle_update({"update_id": 1, "message": {"chat": {"id": int(chat), "type": ctype},
                                                         "text": f"/start {code}"}})


def _press(tt, data, chat="555", ctype="private"):
    return tt.handle_update({"update_id": 2, "callback_query": {"id": "cb1", "data": data,
                                                                "message": {"chat": {"id": int(chat), "type": ctype}}}})


def _draft(account="ig_carretosgroup", days=3, title="[TESTE] Aviso Telegram"):
    from carretos_social.db import add_post, connect
    when = (datetime.now() + timedelta(days=days)).astimezone().replace(second=0, microsecond=0)
    with connect() as conn:
        return add_post(conn, account_id=account, format="image", title=title, caption="Legenda de teste.",
                        status="draft", scheduled_at=when.isoformat())


def _link(tt, uid, chat="555"):
    url = tt.new_link(uid)
    code = url.split("start=")[1]
    return code, _start(tt, code, chat)


def test_link_once_24h_and_test_notice(tg, team):
    from carretos_social import team_telegram as tt
    from carretos_social.db import connect
    from carretos_social.web import users
    url = tt.new_link(team["ana"])
    assert url.startswith("https://t.me/CarretosStudioBot?start=")
    code = url.split("start=")[1]
    with connect() as conn:
        stored = conn.execute("SELECT telegram_code FROM users WHERE id=?", (team["ana"],)).fetchone()[0]
    assert stored != code and len(stored) == 64                          # só o hash fica guardado
    line = _start(tt, code)
    assert users.load(team["ana"]).telegram_chat == "555"
    assert code not in line and "Ana Teste ligou" in line                 # o registo não mostra o código
    assert "Telegram ligado" in tg[-1][1]["text"]
    assert "inválido ou expirado" in _start(tt, code, chat="556")          # uso único
    code2 = tt.new_link(team["filipe"]).split("start=")[1]
    with connect() as conn:                                               # validade de 24 h
        conn.execute("UPDATE users SET telegram_code_exp='2000-01-01T00:00:00' WHERE id=?", (team["filipe"],))
    _start(tt, code2, chat="557")
    assert users.load(team["filipe"]).telegram_chat == ""


def test_test_notice_and_unlink_routes(tg, team, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    import carretos_social.web.app as app_mod
    from carretos_social import team_telegram as tt
    from carretos_social.web import users
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "ROOT", tmp_path)
    monkeypatch.setattr(app_mod.jobs, "start_worker", lambda: None)
    monkeypatch.setenv("DICTATION_PRELOAD", "0")
    c = TestClient(app_mod.app)
    c.post("/login", data={"username": "ana", "password": "senha-ana-1"})
    page = c.post("/conta/telegram", data={"action": "ligar"}).text
    assert "Abrir o bot do Carretos Studio" in page and "Instale o Telegram" in page
    code = page.split("start=")[1].split('"')[0]
    _start(tt, code)
    r = c.post("/conta/telegram", data={"action": "teste"}, follow_redirects=False)
    assert "tg=teste_ok" in r.headers["location"] and tg[-1][1]["chat_id"] == "555"
    assert "Teste" in tg[-1][1]["text"]
    c.post("/conta/telegram", data={"action": "desligar"})
    assert users.load(team["ana"]).telegram_chat == ""


def test_pending_notice_to_approver_and_david_only(tg, team, monkeypatch):
    from carretos_social import team_telegram as tt
    from carretos_social.db import connect
    from carretos_social.web import mailer
    mails = []
    monkeypatch.setattr(mailer, "configured", lambda: True)
    monkeypatch.setattr(mailer, "send", lambda to, s, b: mails.append((to, s)))
    _link(tt, team["ana"])
    _link(tt, team["filipe"], chat="777")
    old = _draft(title="Antiga")
    with connect() as conn:
        assert tt.sweep_pending(conn) == 0                               # 1.ª vez: só marca as que já existiam
    tg.clear()
    pid = _draft()
    with connect() as conn:
        assert tt.sweep_pending(conn) == 1
        assert tt.sweep_pending(conn) == 0                               # não repete
    chats = {d["chat_id"]: d for m, d in tg if m in ("sendMessage", "sendPhoto")}
    assert set(chats) == {"999", "555"}                                  # David e Ana; o Filipe (só «Criar») não
    for d in chats.values():
        kb = json.loads(d["reply_markup"])["inline_keyboard"][0]
        assert kb[0] == {"text": "✓ Aprovar", "callback_data": f"ap:{pid}"}
        assert kb[1]["text"] == "Abrir no Studio" and kb[1]["url"].endswith(f"/post/{pid}")
        assert "Para aprovar" in d["text"] and "Carretos Group" in d["text"]
    assert old != pid and not mails                                      # todos com Telegram: nenhum email


def test_approve_via_telegram_with_confirmation(tg, team, monkeypatch):
    from carretos_social import team_telegram as tt
    from carretos_social.db import connect, get_post
    monkeypatch.setattr("carretos_social.scheduler.all_problems", lambda conn, row: [])   # publicação pronta
    _link(tt, team["ana"])
    pid = _draft()
    tg.clear()
    _press(tt, f"ap:{pid}")
    ask = [d for m, d in tg if m == "sendMessage"][-1]
    assert f"Aprovar #{pid} em Carretos Group (Instagram) para " in ask["text"] and ask["text"].endswith("?")
    ok = json.loads(ask["reply_markup"])["inline_keyboard"][0][0]["callback_data"]
    with connect() as conn:
        assert get_post(conn, pid)["status"] == "draft"                  # ainda nada aprovado
    line = _press(tt, ok)
    with connect() as conn:
        row = get_post(conn, pid)
        notes = [h["note"] for h in conn.execute("SELECT note FROM post_history WHERE post_id=?", (pid,))]
    assert row["status"] == "approved" and row["approved_by"] == team["ana"]
    assert "Aprovada por Ana Teste pelo Telegram" in notes and "Aprovada" in line
    _press(tt, ok)                                                        # 2.ª vez: já não está «Para aprovar»
    assert "já não está «Para aprovar»" in [d for m, d in tg if m == "sendMessage"][-1]["text"]


def test_david_chat_can_approve_and_past_date_refused(tg, team):
    from carretos_social import team_telegram as tt
    from carretos_social.db import connect, get_post
    pid = _draft(days=-1)
    _press(tt, f"ap:{pid}", chat="999")
    assert "data já passou" in [d for m, d in tg if m == "sendMessage"][-1]["text"]
    with connect() as conn:
        assert get_post(conn, pid)["status"] == "draft"


def test_without_approve_cannot_approve_and_unknown_chats_ignored(tg, team):
    from carretos_social import team_telegram as tt
    from carretos_social.db import connect, get_post
    _link(tt, team["filipe"], chat="777")
    pid = _draft()
    stamp = "".join(ch for ch in _row(pid)["scheduled_at"][:16] if ch.isdigit())
    _press(tt, f"ok:{pid}:{stamp}", chat="777")                          # mesmo saltando a confirmação
    assert "Não tem permissão" in [d for m, d in tg if m == "sendMessage"][-1]["text"]
    assert "não ligado" in _press(tt, f"ok:{pid}:{stamp}", chat="31337")  # chat desconhecido
    assert "não é uma conversa privada" in _press(tt, f"ok:{pid}:{stamp}", chat="999", ctype="group")
    with connect() as conn:
        assert get_post(conn, pid)["status"] == "draft"


def _row(pid):
    from carretos_social.db import connect, get_post
    with connect() as conn:
        return dict(get_post(conn, pid))


def test_deactivate_unlinks_and_blocks_buttons(tg, team):
    from carretos_social import team_telegram as tt
    from carretos_social.web import users
    _link(tt, team["ana"])
    users.set_active(team["ana"], False)
    assert tt.user_for_chat("555") is None
    pid = _draft()
    assert "não ligado" in _press(tt, f"ap:{pid}")
    users.set_active(team["ana"], True)
    assert users.load(team["ana"]).telegram_chat == ""                    # tem de ligar outra vez


def test_outcomes_go_to_approvers_by_telegram_or_email(tg, team, monkeypatch):
    from carretos_social import team_telegram as tt
    from carretos_social.db import connect, get_post
    from carretos_social.web import mailer, users
    mails = []
    monkeypatch.setattr(mailer, "configured", lambda: True)
    monkeypatch.setattr(mailer, "send", lambda to, s, b: mails.append((to, s, b)))
    pid = _draft()
    with connect() as conn:
        row = get_post(conn, pid)
        tt.notify_outcome(conn, row, "tiktok")                           # Ana sem Telegram → email
    assert mails and mails[0][0] == "ana@exemplo.pt" and "Legenda de teste." in mails[0][2]
    assert not any(m[0] == "filipe@exemplo.pt" for m in mails)
    _link(tt, team["ana"])
    tg.clear()
    with connect() as conn:
        tt.notify_outcome(conn, get_post(conn, pid), "falhou", "token expirado")
        tt.notify_outcome(conn, get_post(conn, pid), "manual")
    texts = [d["text"] for m, d in tg if m == "sendMessage"]
    assert any("Falhou" in t and "token expirado" in t for t in texts)
    assert any("Hora de publicar à mão" in t and "<pre>Legenda de teste.</pre>" in t for t in texts)
    assert all(d["chat_id"] == "555" for m, d in tg if m == "sendMessage")   # o David já tem o seu aviso
    assert users.load(team["david"]).is_admin


def test_customer_comment_notice_only_david(tg, team, monkeypatch):
    from carretos_social import inbox, notify
    sent = []
    monkeypatch.setattr(notify, "send", lambda *a, **k: sent.append(a[0]))
    from carretos_social import team_telegram as tt
    _link(tt, team["ana"])
    tg.clear()
    inbox._tg("💬 Comentário novo de um cliente")
    assert sent == ["💬 Comentário novo de um cliente"] and tg == []      # só o chat de sempre (David)


def test_david_chat_cannot_be_linked_to_someone_else(tg, team):
    from carretos_social import team_telegram as tt
    from carretos_social.web import users
    code = tt.new_link(team["ana"]).split("start=")[1]
    assert "inválido" in _start(tt, code, chat="999")
    assert users.load(team["ana"]).telegram_chat == "" and tt.user_for_chat("999").id == team["david"]
    code = tt.new_link(team["david"]).split("start=")[1]
    _start(tt, code, chat="999")                                          # o próprio David pode
    assert users.load(team["david"]).telegram_chat == "999"


def test_owner_card_shows_main_chat(tg, team, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    import carretos_social.web.app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "ROOT", tmp_path)
    monkeypatch.setenv("DICTATION_PRELOAD", "0")
    c = TestClient(app_mod.app)
    c.post("/login", data={"username": "david", "password": "segredo123"})
    page = c.get("/conta").text
    assert "ligado (chat principal do Studio)" in page and "Ligar o meu Telegram" not in page
    r = c.post("/conta/telegram", data={"action": "teste"}, follow_redirects=False)
    assert "tg=teste_ok" in r.headers["location"] and tg[-1][1]["chat_id"] == "999"
    c.post("/login", data={"username": "ana", "password": "senha-ana-1"})
    assert "Ligar o meu Telegram" in c.get("/conta").text                   # os outros continuam a ligar o seu
