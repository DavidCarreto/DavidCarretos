"""Regra «Poucos canais» (01/12/2026): 1.ª mensagem privada → resposta fixa com o WhatsApp; depois só aviso."""
import pytest


@pytest.fixture
def rule(monkeypatch):
    from carretos_social import inbox, poucos_canais as pc
    sent, tg = [], []
    monkeypatch.setattr(inbox, "_send", lambda acc, row, res: sent.append((acc.id, row["kind"], res["reply"])) or "R1")
    monkeypatch.setattr(inbox, "_tg", lambda text, buttons=None, silent=False: tg.append(text))
    monkeypatch.setattr(inbox, "answered_elsewhere", lambda acc, row: None)
    monkeypatch.setattr(inbox, "sender_name", lambda acc, sid: "Eurico Vieira")
    monkeypatch.setattr(inbox, "fetch_post_text", lambda acc, ctx: "")
    pc.set_enabled(True, by="teste")
    return sent, tg


def _item(acc_id, network, kind, text, author_id="u1", author="", parent_id=None, context="", ext=None):
    from carretos_social import inbox
    return inbox.receive_items([{"account_id": acc_id, "network": network, "kind": kind,
                                 "external_id": ext or f"{acc_id}-{kind}-{text}-{author_id}", "author_id": author_id,
                                 "author": author, "text": text, "context": context, "own": "PAGE",
                                 "parent_id": parent_id}], background=False)[0]


def _row(iid):
    from carretos_social.db import connect
    with connect() as conn:
        return dict(conn.execute("SELECT * FROM inbox WHERE id=?", (iid,)).fetchone())


def test_first_message_text_per_account():
    from carretos_social import poucos_canais as pc
    from carretos_social.config import accounts
    t = pc.first_message_text(accounts()["fb_carretoclips"])
    assert t.startswith("Olá! Obrigado pela mensagem 🙂\n\nPara saber o preço da revisão")
    assert "👉 https://wa.me/351211454646?text=Ol%C3%A1!%20Venho%20do%20Facebook%20da%20Carreto%20Clips\n\n" in t
    assert "Se for outro assunto" not in t and t.endswith("acompanhamos o seu pedido.\nCARRETO CLIPS")
    assert "Venho%20do%20Instagram%20da%20AURON" in pc.first_message_text(accounts()["ig_auron"])
    assert "Venho%20do%20TikTok%20da%20Carretos%20Group" in pc.first_message_text(accounts()["tt_carretosgroup"])
    assert not pc.in_rule(accounts()["ig_davidcarreto"]) and not pc.in_rule(accounts()["fb_davidpagina"])
    assert pc.in_rule(accounts()["ig_carretoclips"]) and pc.in_rule(accounts()["yt_carretosgroup"])


def test_messenger_first_photo_second_and_instagram(rule):
    sent, tg = rule
    a = _item("fb_carretosgroup", "facebook", "message", "Bom dia, quanto custa a revisão?", author_id="p1")
    r = _row(a)
    assert r["status"] == "respondido" and r["category"] == "primeira_mensagem" and r["approved_via"] == "fixa"
    assert sent[-1][2].startswith("Olá! Obrigado pela mensagem") and "Venho%20do%20Facebook%20da%20Carretos%20Group" in sent[-1][2]
    # 2.ª mensagem da mesma pessoa: só aviso (sem resposta automática)
    n = len(sent)
    b = _item("fb_carretosgroup", "facebook", "message", "É para um C220 de 2018", author_id="p1")
    assert _row(b)["status"] == "aviso" and _row(b)["category"] == "depois_primeira" and len(sent) == n
    assert "precisar de resposta" in tg[-1]
    # mensagem só com foto (caso Eurico Vieira 30/11): agora conta e recebe o texto fixo
    from carretos_social import inbox
    payload = {"object": "page", "entry": [{"id": "PAGE", "messaging": [{
        "sender": {"id": "p2"}, "recipient": {"id": ""},
        "message": {"mid": "m-foto", "attachments": [{"type": "image", "payload": {"url": "https://x/y.jpg"}}]}}]}]}
    items = inbox.parse(payload)
    assert items and items[0]["text"] == "[📷 foto]"
    c = _item("fb_carretosgroup", "facebook", "message", items[0]["text"], author_id="p2")
    assert _row(c)["status"] == "respondido" and len(sent) == n + 1
    # Instagram Direct: o Studio não envia nada (a Meta já responde à 1.ª), só aviso
    d = _item("ig_carretosgroup", "instagram", "message", "Olá, fazem revisões?", author_id="p3")
    assert _row(d)["status"] == "aviso" and _row(d)["category"] == "primeira_mensagem_ig" and len(sent) == n + 1


def test_personal_accounts_untouched(rule):
    sent, tg = rule
    a = _item("ig_davidcarreto", "instagram", "message", "Olá David!", author_id="p9")
    assert _row(a)["status"] == "aviso" and not sent


def test_switch_replaces_pending_dm_proposals():
    from carretos_social import poucos_canais as pc
    from carretos_social.db import connect, now
    with connect() as conn:
        conn.execute("INSERT INTO inbox(account_id, network, kind, external_id, author_id, text, status, created_at) "
                     "VALUES ('fb_auron','facebook','message','x1','z','olá','proposta',?)", (now(),))
        conn.execute("INSERT INTO inbox(account_id, network, kind, external_id, author_id, text, status, created_at) "
                     "VALUES ('ig_davidcarreto','instagram','message','x2','z','olá','proposta',?)", (now(),))
    assert pc.set_enabled(True) == 1
    with connect() as conn:
        st = {r["external_id"]: r["status"] for r in conn.execute("SELECT external_id, status FROM inbox")}
    assert st == {"x1": "substituido", "x2": "proposta"}


def test_comments_group_spam_and_cycles(rule, monkeypatch):
    sent, tg = rule
    from carretos_social import inbox
    # spam vazio de «autodistribution»: ignorado sem proposta nem aviso
    n_tg = len(tg)
    a = _item("fb_carretosgroup", "facebook", "comment", "", author="Autodistribution Portugal", context="PAGE_1")
    assert _row(a)["status"] == "ignorado" and len(tg) == n_tg
    # grupo do Facebook (publicação que não é da Página): só aviso
    monkeypatch.setattr(inbox, "in_fb_group", lambda acc, row: True)
    b = _item("fb_carretosgroup", "facebook", "comment", "Alguém conhece?", author="Rui", context="GROUP_9")
    assert _row(b)["status"] == "aviso" and not sent
    monkeypatch.setattr(inbox, "in_fb_group", lambda acc, row: False)
    # sem ciclos: comentário que responde a uma resposta da própria conta não sai sozinho
    inbox.save_account_settings("fb_carretosgroup", mode="simples")
    from carretos_social.db import connect
    with connect() as conn:
        conn.execute("UPDATE inbox SET reply_id='OURS' WHERE id=?", (b,))
    monkeypatch.setattr(inbox, "compose", lambda *a, **k: {"intent": "pergunta", "categoria": "elogio",
                                                            "reply": "Obrigado, Rui!", "private_reply": "", "confianca": "alta"})
    c = _item("fb_carretosgroup", "facebook", "comment", "Obrigado!", author_id="rui", author="Rui",
              parent_id="OURS", context="PAGE_1")
    assert _row(c)["status"] == "proposta" and "ciclos" in _row(c)["note"]
    # a resposta aos comentários leva sempre o WhatsApp
    assert "wa.me/351211454646" in _row(c)["reply"]
    # 1 resposta automática por pessoa e publicação em 24 h
    d = _item("fb_carretosgroup", "facebook", "comment", "Top!", author_id="ana", author="Ana", context="PAGE_2")
    assert _row(d)["status"] == "respondido"
    e = _item("fb_carretosgroup", "facebook", "comment", "Mesmo top!", author_id="ana", author="Ana", context="PAGE_2")
    assert _row(e)["status"] == "proposta" and "24 h" in _row(e)["note"]


def test_shop_facts_mafra_not_open():
    from carretos_social.content.ai import verified_facts
    facts = " ".join(verified_facts("geral"))
    assert "Cacém (sede), Lisboa, Almada e Santarém" in facts and "franchising" in facts
    assert "Mafra ainda NÃO está aberta" in facts and "5 oficinas" not in facts


def test_old_shop_fact_corrected_once():
    from carretos_social import knowledge
    from carretos_social.db import connect
    old = "A Carretos Group tem 5 oficinas: Almada, Cacém, Lisboa, Mafra e Santarém."
    with connect() as conn:
        conn.execute("UPDATE knowledge SET text=? WHERE base_key='g-oficinas'", (old,))
        knowledge._set_setting(conn, "fact_fixes_done", [])
        knowledge.apply_fact_fixes(conn)
        t = conn.execute("SELECT text FROM knowledge WHERE base_key='g-oficinas'").fetchone()[0]
    assert t.startswith("A Carretos Group tem 4 oficinas abertas") and "Mafra" not in t


def test_simulator(rule):
    from carretos_social import inbox
    from carretos_social.config import accounts
    s = inbox.simulate(accounts()["fb_auron"], "message", "[📷 foto]", "Jorge Alberto", "primeira")
    assert "resposta fixa" in s["action"] and "Venho%20do%20Facebook%20da%20AURON" in s["reply"]
    assert "só aviso" in inbox.simulate(accounts()["fb_auron"], "message", "ok", "J", "seguinte")["action"]
    assert "nada enviado" in inbox.simulate(accounts()["ig_auron"], "message", "olá", "j", "primeira")["action"]
    assert "Grupo" in inbox.simulate(accounts()["fb_carretosgroup"], "comment", "x", "R", "grupo")["why"]
    assert "ignorado" in inbox.simulate(accounts()["fb_carretosgroup"], "comment", "", "autodistribution", "normal")["action"]


def test_daily_summary_and_stale(rule):
    from carretos_social import inbox
    from carretos_social.db import connect
    _item("fb_carretoclips", "facebook", "message", "olá", author_id="q1")
    _item("fb_carretoclips", "facebook", "message", "mais uma", author_id="q1")
    day = _row(1)["created_at"][:10]
    t = inbox.poucos_canais_summary_text(day)
    assert "WhatsApp pelo Studio (Messenger): <b>1</b>" in t and "resposta humana): <b>1</b>" in t
    with connect() as conn:
        conn.execute("INSERT INTO inbox(account_id, network, kind, external_id, author, text, status, created_at) "
                     "VALUES ('fb_auron','facebook','comment','old1','Zé','Preço?','proposta','2026-01-01T10:00:00')")
    assert len(inbox.stale_proposals()) == 1 and "há mais de 24 h" in inbox.stale_text(inbox.stale_proposals())


def test_short_whatsapp_links(monkeypatch):
    from carretos_social import poucos_canais as pc
    from carretos_social.config import accounts
    monkeypatch.setenv("WA_LINK_FB_AURON", "https://wa.me/message/ABC123")
    t = pc.first_message_text(accounts()["fb_auron"])
    assert "👉 https://wa.me/message/ABC123\n" in t and "?text=" not in t
    assert "?text=Ol%C3%A1!%20Venho%20do%20Instagram%20da%20AURON" in pc.first_message_text(accounts()["ig_auron"])
    assert pc.whatsapp_for_comment(accounts()["fb_auron"]) == "https://wa.me/message/ABC123"


def test_repeat_first_message_after_24h(rule, monkeypatch):
    sent, tg = rule
    from datetime import datetime, timedelta
    from carretos_social import inbox, poucos_canais as pc
    from carretos_social.config import accounts
    from carretos_social.db import connect
    a = _item("fb_carretosgroup", "facebook", "message", "Olá", author_id="w1")
    assert _row(a)["status"] == "respondido" and len(sent) == 1
    b = _item("fb_carretosgroup", "facebook", "message", "Ainda aí?", author_id="w1")    # seguidas: só aviso
    assert _row(b)["status"] == "aviso" and len(sent) == 1
    old = (datetime.now() - timedelta(hours=25)).isoformat(timespec="seconds")
    with connect() as conn:
        conn.execute("UPDATE inbox SET created_at=? WHERE id IN (?,?)", (old, a, b))
    c = _item("fb_carretosgroup", "facebook", "message", "[📷 foto]", author_id="w1")    # 25 h depois: outra vez
    assert _row(c)["status"] == "respondido" and _row(c)["category"] == "primeira_mensagem" and len(sent) == 2
    # Instagram: continua sem envio do Studio, mesmo 24 h depois
    d = _item("ig_carretosgroup", "instagram", "message", "Olá", author_id="w2")
    assert _row(d)["status"] == "aviso" and len(sent) == 2
    # janela editável em ⚙
    monkeypatch.setenv("POUCOS_CANAIS_HORAS", "48")
    assert pc.repeat_hours() == 48 and pc.repeat_label() == "2 dias"
    e = _item("fb_carretosgroup", "facebook", "message", "Bom dia", author_id="w1")      # só 0 h desde a última
    assert _row(e)["status"] == "aviso"
    s = inbox.simulate(accounts()["fb_auron"], "message", "olá", "J", "repetir")
    assert "resposta fixa" in s["action"] and "2 dias ou mais depois da última" in s["why"]


def test_new_default_text_and_multiline_config(client_admin=None):
    from carretos_social import poucos_canais as pc
    from carretos_social.config import accounts
    t = pc.first_message_text(accounts()["fb_carretosgroup"])
    assert t.startswith("Olá! Obrigado pela mensagem 🙂\n\nPara saber o preço da revisão, pedir orçamento ou marcar, "
                        "fale connosco no WhatsApp 211 45 46 46. Tem resposta na hora, a qualquer hora ⚡\n\n👉 https://wa.me/")
    assert t.endswith("\n\nÉ por lá que tratamos e acompanhamos o seu pedido.\nCARRETOS GROUP")
    assert pc.first_message_text(accounts()["fb_auron"]).endswith("\nAURON")          # a AURON nunca assina Carretos Group


def test_multiline_text_saved_in_config(monkeypatch, tmp_path):
    import sys
    sys.path.insert(0, "tests")
    from test_users import _login, _setup_admin
    from fastapi.testclient import TestClient
    import carretos_social.web.app as app_mod
    monkeypatch.setenv("SETUP_CODE", "codigo-teste")
    monkeypatch.setenv("DICTATION_PRELOAD", "0")
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "ROOT", tmp_path)
    monkeypatch.setattr(app_mod.jobs, "start_worker", lambda: None)
    c = TestClient(app_mod.app)
    _setup_admin(c)
    _login(c, "david", "segredo123")
    text = "Olá! Linha 1\r\n\r\n👉 {link}\r\nFim do texto com mais de quarenta caracteres."
    c.post("/configurar", data={"POUCOS_CANAIS_TEXTO": text})
    env = (tmp_path / ".env").read_text(encoding="utf-8")
    line = [ln for ln in env.splitlines() if ln.startswith("POUCOS_CANAIS_TEXTO=")][0]
    assert "\\n" in line and "\r" not in line                                           # uma só linha no .env
    from carretos_social import poucos_canais as pc
    from carretos_social.config import accounts
    out = pc.first_message_text(accounts()["fb_carretosgroup"])
    assert out.startswith("Olá! Linha 1\n\n👉 https://wa.me/") and out.endswith("\nFim do texto com mais de quarenta caracteres.")
    page = c.get("/configurar").text
    assert "<textarea name=\"POUCOS_CANAIS_TEXTO\"" in page and "Olá! Linha 1\n\n👉 {link}" in page
