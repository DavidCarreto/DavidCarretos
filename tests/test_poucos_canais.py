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
    monkeypatch.setattr(inbox, "team_replied", lambda acc, row: False)
    monkeypatch.setattr("carretos_social.content.ai.dm_line", lambda acc, text, instr, facts, prev:
                        {"line": "Percebemos o seu pedido, vemos isso com os dados do seu carro.",
                         "urgente": "reclama" in text.lower()})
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
    assert t.startswith("Olá! Obrigado pela mensagem 🙂\n\nPara tratarmos do seu pedido")
    assert "👉 https://wa.me/message/SIWCQMV2LKOAN1\n\n" in t and "?text=" not in t
    assert "Se for outro assunto" not in t and t.endswith("É por lá que acompanhamos tudo.\nCARRETO CLIPS")
    assert "https://wa.me/message/UBJQHBPV3Y4IC1" in pc.first_message_text(accounts()["ig_auron"])
    assert "https://wa.me/message/ZCWJ3PUVU2PAN1" in pc.first_message_text(accounts()["tt_carretosgroup"])
    assert not pc.in_rule(accounts()["ig_davidcarreto"]) and not pc.in_rule(accounts()["fb_davidpagina"])
    assert pc.in_rule(accounts()["ig_carretoclips"]) and pc.in_rule(accounts()["yt_carretosgroup"])


def test_messenger_first_photo_second_and_instagram(rule):
    sent, tg = rule
    a = _item("fb_carretosgroup", "facebook", "message", "Bom dia, quanto custa a revisão?", author_id="p1")
    r = _row(a)
    assert r["status"] == "respondido" and r["category"] == "primeira_mensagem" and r["approved_via"] == "ia"
    assert sent[-1][2] == ("Olá Sr. Eurico, bem-vindo à Carretos Group, especialistas em Mercedes-Benz, AMG e Smart! Percebemos o seu pedido, "
                           "vemos isso com os dados do seu carro.\nFale connosco no WhatsApp 211 45 46 46 👉 https://wa.me/message/DZWX5EZATYSWF1\nEquipa Carretos Group")
    # 2.ª mensagem da mesma pessoa: a IA encaminha para o WhatsApp (02/12/2026)
    n = len(sent)
    b = _item("fb_carretosgroup", "facebook", "message", "É para um C220 de 2018", author_id="p1")
    assert _row(b)["status"] == "respondido" and _row(b)["category"] == "seguinte_ia" and _row(b)["approved_via"] == "ia"
    assert len(sent) == n + 1 and "https://wa.me/message/DZWX5EZATYSWF1" in sent[-1][2]
    n += 1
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
    # spam vazio de «autodistribution»: ignorado sem proposta; desde 13/12/2026 o David recebe na mesma um aviso
    # curto (todos os comentários das contas da equipa chegam ao Telegram dele, com o porquê)
    n_tg = len(tg)
    a = _item("fb_carretosgroup", "facebook", "comment", "", author="Autodistribution Portugal", context="PAGE_1")
    assert _row(a)["status"] == "ignorado" and len(tg) == n_tg + 1
    assert "Ignorado" in tg[-1] and "Porquê: spam" in tg[-1]
    # grupo do Facebook (publicação que não é da Página): só aviso
    monkeypatch.setattr(inbox, "in_fb_group", lambda acc, row: True)
    b = _item("fb_carretosgroup", "facebook", "comment", "Alguém conhece?", author="Rui", context="GROUP_9")
    assert _row(b)["status"] == "aviso" and not sent
    monkeypatch.setattr(inbox, "in_fb_group", lambda acc, row: False)
    # continuação do cliente no fio da nossa resposta: responde-se (02/12/2026), sem link no comentário
    inbox.save_account_settings("fb_carretosgroup", mode="simples")
    from carretos_social.db import connect
    with connect() as conn:
        conn.execute("UPDATE inbox SET reply_id='OURS' WHERE id=?", (b,))
    monkeypatch.setattr(inbox, "compose", lambda *a, **k: {"intent": "elogio", "categoria": "elogio",
                                                            "reply": "Obrigado, Rui!", "private_reply": "", "confianca": "alta"})
    c = _item("fb_carretosgroup", "facebook", "comment", "Obrigado!", author_id="rui", author="Rui",
              parent_id="OURS", context="PAGE_1")
    assert _row(c)["status"] == "respondido"
    assert "wa.me" not in _row(c)["reply"] and "211" not in _row(c)["reply"]
    # sem ciclos: no máximo 6 respostas automáticas à mesma pessoa na mesma publicação por dia
    monkeypatch.setattr(inbox, "compose", lambda acc, kind, text, *a, **k: {
        "intent": "elogio", "categoria": "elogio", "reply": f"Obrigado ({text})", "private_reply": "", "confianca": "alta"})
    for i in range(6):
        d = _item("fb_carretosgroup", "facebook", "comment", f"Top {i}!", author_id="ana", author="Ana", context="PAGE_2")
        assert _row(d)["status"] == "respondido"
    e = _item("fb_carretosgroup", "facebook", "comment", "Mesmo top!", author_id="ana", author="Ana", context="PAGE_2")
    assert _row(e)["status"] == "proposta" and "ciclos" in _row(e)["note"]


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
    assert "saudação simples" in s["action"] and s["reply"].startswith("Olá Sr. Jorge, bem-vindo à AURON, a plataforma tecnológica")
    assert "Obrigado pela mensagem 🙂" in s["reply"] and "NGDIGOBTYOLQC1" in s["reply"] and s["reply"].endswith("Equipa AURON")
    s = inbox.simulate(accounts()["fb_carretoclips"], "message", "Quanto custa a revisão?", "Marta Reis", "repetir")
    assert s["reply"].startswith("Olá Sra. Marta, que bom voltar a falar consigo! Percebemos") and s["reply"].endswith("Equipa Carreto Clips")
    s = inbox.simulate(accounts()["fb_carretoclips"], "message", "Olá, tenho uma dúvida sobre o GLA", "Rui", "regresso")
    assert s["reply"].startswith("Olá Sr. Rui, obrigado por acompanhar o Carreto Clips!")
    assert "sem resposta" in inbox.simulate(accounts()["fb_auron"], "message", "ok", "J", "seg2")["action"]
    s2 = inbox.simulate(accounts()["fb_auron"], "message", "E o preço?", "Joana", "seg2")
    assert "resposta da IA" in s2["action"] and s2["reply"].startswith("Olá Sra. Joana! Percebemos") and "NGDIGOBTYOLQC1" in s2["reply"]
    assert "só aviso" in inbox.simulate(accounts()["fb_auron"], "message", "E o preço?", "J", "seg5")["action"]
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
    assert "WhatsApp pelo Studio (Messenger): <b>1</b>" in t and "(IA ou lembrete): <b>1</b>" in t
    assert "precisam de resposta humana: <b>0</b>" in t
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
    assert "https://wa.me/message/UBJQHBPV3Y4IC1" in pc.first_message_text(accounts()["ig_auron"])
    assert pc.whatsapp_for_comment(accounts()["fb_auron"]) == "https://wa.me/message/ABC123"


def test_repeat_first_message_after_24h(rule, monkeypatch):
    sent, tg = rule
    from datetime import datetime, timedelta
    from carretos_social import inbox, poucos_canais as pc
    from carretos_social.config import accounts
    from carretos_social.db import connect
    a = _item("fb_carretosgroup", "facebook", "message", "Olá", author_id="w1")
    assert _row(a)["status"] == "respondido" and len(sent) == 1
    b = _item("fb_carretosgroup", "facebook", "message", "Obrigado", author_id="w1")     # «obrigado»: sem resposta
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
    e = _item("fb_carretosgroup", "facebook", "message", "ok", author_id="w1")           # só 0 h desde a última
    assert _row(e)["status"] == "aviso"
    s = inbox.simulate(accounts()["fb_auron"], "message", "olá", "J", "repetir")
    assert "1.ª mensagem" in s["action"] and "2 dias ou mais depois da última" in s["why"]


def test_new_default_text_and_multiline_config(client_admin=None):
    from carretos_social import poucos_canais as pc
    from carretos_social.config import accounts
    t = pc.first_message_text(accounts()["fb_carretosgroup"])
    assert t == ("Olá! Obrigado pela mensagem 🙂\n\nPara tratarmos do seu pedido, fale connosco no WhatsApp "
                 "211 45 46 46 👉 https://wa.me/message/DZWX5EZATYSWF1\n\nÉ por lá que acompanhamos tudo.\nCARRETOS GROUP")
    assert "na hora" not in t and "qualquer hora" not in t and "24" not in t.replace("211 45 46 46", "")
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


def test_never_long_whatsapp_links(monkeypatch):
    from carretos_social import autoreply, inbox, poucos_canais as pc
    from carretos_social.config import accounts
    acc = accounts()
    assert pc.whatsapp_link(acc["li_carretosgroup"]) == "https://wa.me/message/DZWX5EZATYSWF1"        # LinkedIn → CG Facebook
    assert pc.whatsapp_link(acc["yt_carretosgroup"]) == "https://wa.me/message/DQUIMMUGJIDIG1"
    monkeypatch.setenv("WA_LINK_FB_AURON", "https://wa.me/351211454646?text=x")                     # longo no ⚙: ignorado
    assert pc.whatsapp_link(acc["fb_auron"]) == "https://wa.me/message/NGDIGOBTYOLQC1"
    assert autoreply.whatsapp_target(acc["ig_auron"], "comment") == "211 45 46 46 (diga que vem do Instagram)"
    assert pc.fix_links(acc["fb_carretoclips"], "Fale: https://wa.me/351211454646?text=Ol%C3%A1 já") == \
        "Fale: https://wa.me/message/SIWCQMV2LKOAN1 já"
    sent = []
    monkeypatch.setattr("carretos_social.http.request", lambda *a, **k: sent.append(k) or type("R", (), {"json": lambda s: {"id": "1"}})())
    row = {"kind": "message", "author_id": "u", "external_id": "m", "context": ""}
    inbox._send(acc["fb_auron"], row, {"reply": "Veja https://wa.me/351211454646?text=Ol%C3%A1%20x"})
    assert "wa.me/message/NGDIGOBTYOLQC1" in sent[-1]["json"]["message"]["text"] and "?text=" not in str(sent[-1])


def test_old_config_text_and_pending_links_migrated(monkeypatch, tmp_path):
    from carretos_social import poucos_canais as pc
    from carretos_social.db import connect, now
    old = ("Olá! Obrigado pela mensagem 🙂 Para preço da revisão, orçamentos e marcações, o nosso WhatsApp responde de "
           "imediato às suas questões: {link} É no WhatsApp que tratamos e acompanhamos o seu pedido.")
    monkeypatch.setenv("POUCOS_CANAIS_TEXTO", old)
    (tmp_path / ".env").write_text(f"POUCOS_CANAIS_TEXTO={old}\n", encoding="utf-8")
    assert pc.migrate_old_text(root=tmp_path)
    assert pc._template("POUCOS_CANAIS_TEXTO", "") == pc.DEFAULT_TEXT
    assert "\\n" in (tmp_path / ".env").read_text(encoding="utf-8") and not pc.migrate_old_text(root=tmp_path)
    with connect() as conn:
        conn.execute("INSERT INTO inbox(account_id, network, kind, external_id, text, reply, status, created_at) VALUES "
                     "('fb_carretoclips','facebook','comment','c1','Preço?','Fale connosco: https://wa.me/351211454646?text=Ol%C3%A1','proposta',?)", (now(),))
    assert pc.fix_pending_links() == 1
    with connect() as conn:
        assert conn.execute("SELECT reply FROM inbox WHERE external_id='c1'").fetchone()[0] == \
            "Fale connosco: https://wa.me/message/SIWCQMV2LKOAN1"



def test_followup_ai_flow(rule, monkeypatch):
    """1.ª → fixa; 2.ª, 3.ª, 4.ª → IA com link; 5.ª → nada; ≥24 h → fixa de novo."""
    sent, tg = rule
    from datetime import datetime, timedelta
    from carretos_social.db import connect
    ids = [_item("fb_carretoclips", "facebook", "message", t, author_id="f1")
           for t in ("Olá", "Quanto custa?", "Para um GLA", "E amanhã?", "Está aí?")]
    rows = [_row(i) for i in ids]
    assert rows[0]["approved_via"] == "ia" and rows[0]["reply"].startswith("Olá, bem-vindo à Carretos") is False
    assert [r["approved_via"] for r in rows[1:4]] == ["ia", "ia", "ia"]
    assert all("https://wa.me/message/SIWCQMV2LKOAN1" in r["reply"] for r in rows[1:4])
    assert "3/3" in rows[3]["note"]
    assert rows[4]["status"] == "aviso" and rows[4]["reply"] is None and len(sent) == 4
    old = (datetime.now() - timedelta(hours=25)).isoformat(timespec="seconds")
    with connect() as conn:
        conn.execute("UPDATE inbox SET created_at=? WHERE author_id='f1'", (old,))
    again = _row(_item("fb_carretoclips", "facebook", "message", "Bom dia de novo", author_id="f1"))
    assert again["category"] == "primeira_mensagem" and "que bom voltar a falar consigo" in again["reply"]


def test_followup_no_reply_cases_and_fallbacks(rule, monkeypatch):
    sent, tg = rule
    from carretos_social import inbox, poucos_canais as pc
    from carretos_social.config import accounts
    _item("fb_auron", "facebook", "message", "Olá", author_id="g1")
    n = len(sent)
    assert _row(_item("fb_auron", "facebook", "message", "obrigado!", author_id="g1"))["status"] == "aviso"
    assert _row(_item("fb_auron", "facebook", "message", "👍", author_id="g1"))["status"] == "aviso"
    monkeypatch.setattr(inbox, "team_replied", lambda acc, row: True)                  # a equipa já respondeu
    r = _row(_item("fb_auron", "facebook", "message", "E então?", author_id="g1"))
    assert r["status"] == "aviso" and "equipa" in r["note"] and len(sent) == n
    monkeypatch.setattr(inbox, "team_replied", lambda acc, row: False)
    # frase da IA com um link → lembrete fixo
    monkeypatch.setattr("carretos_social.content.ai.dm_line", lambda *a: {"line": "Veja em https://exemplo.pt", "urgente": False})
    r = _row(_item("fb_auron", "facebook", "message", "Preço?", author_id="g1"))
    assert r["approved_via"] == "lembrete" and r["reply"] == pc.reminder_text(accounts()["fb_auron"]) and "links" in r["note"]
    # frase da IA com € → lembrete fixo (seguinte) / resposta fixa (1.ª mensagem)
    monkeypatch.setattr("carretos_social.content.ai.dm_line", lambda *a: {"line": "A revisão custa 150 €.", "urgente": False})
    first = _row(_item("fb_auron", "facebook", "message", "Quanto custa?", author_id="g2b"))
    assert first["approved_via"] == "fixa" and first["reply"] == pc.first_message_text(accounts()["fb_auron"])
    r = _row(_item("fb_auron", "facebook", "message", "Quanto mesmo?", author_id="g2b"))
    assert r["approved_via"] == "lembrete" and "€" in r["note"] and "€" not in r["reply"]
    # IA falha → lembrete fixo e aviso da chave (uma vez por dia)
    notes = []
    monkeypatch.setattr("carretos_social.notify.send", lambda text, **k: notes.append(text))
    def boom(*a):
        raise RuntimeError("Error code: 400 - Your credit balance is too low to access the Anthropic API")
    monkeypatch.setattr("carretos_social.content.ai.dm_line", boom)
    r = _row(_item("fb_auron", "facebook", "message", "Olá? Há novidades?", author_id="g2b"))
    assert r["approved_via"] == "lembrete" and "falhou" in r["note"]
    _item("fb_auron", "facebook", "message", "Bom dia, quanto custa?", author_id="g3")
    _item("fb_auron", "facebook", "message", "Olá outra vez, e então?", author_id="g3")
    assert len([x for x in notes if "chave da IA" in x]) == 1
    # reclamação: a IA pede desculpa, sem boas-vindas, e o aviso toca
    monkeypatch.setattr("carretos_social.content.ai.dm_line", lambda *a: {"line": "Lamentamos muito o sucedido.", "urgente": True})
    r = _row(_item("fb_carretosgroup", "facebook", "message", "Quero reclamar do serviço!", author_id="g4", author="Rita Gomes"))
    assert r["reply"].startswith("Olá Sra. Rita! Lamentamos muito") and "bem-vind" not in r["reply"]


def test_ai_reply_checks():
    from carretos_social import poucos_canais as pc
    from carretos_social.config import accounts
    acc = accounts()["fb_carretosgroup"]
    link = pc.whatsapp_link(acc)
    assert pc.check_ai_reply(acc, f"Fale connosco: {link} CARRETOS GROUP") == ""
    assert pc.check_ai_reply(acc, "Fale connosco: https://wa.me/message/OUTRO") == "sem o link curto certo"
    assert pc.check_ai_reply(acc, f"{link} " + "x" * 400) == "mais de 400 caracteres"
    assert pc.check_ai_reply(acc, f"Custa 120 euros {link}") == "tem valores em €"



def test_ai_never_apologizes(rule, monkeypatch):
    sent, tg = rule
    from carretos_social import poucos_canais as pc
    from carretos_social.config import accounts
    assert "NUNCA peças desculpa" in pc.ai_instructions() and "lamenta a situação" in pc.ai_instructions()
    monkeypatch.setattr("carretos_social.content.ai.dm_line", lambda *a: {"line": "Pedimos desculpa pelo sucedido.", "urgente": True})
    r = _row(_item("fb_carretosgroup", "facebook", "message", "Estou muito insatisfeito!", author_id="z1", author="Rui"))
    assert r["approved_via"] == "fixa" and "desculpa" not in r["reply"].lower()                # 1.ª: resposta fixa
    r = _row(_item("fb_carretosgroup", "facebook", "message", "Ninguém me responde!", author_id="z1", author="Rui"))
    assert r["approved_via"] == "lembrete" and "desculpa" in r["note"] and "desculpa" not in r["reply"].lower()
    monkeypatch.setattr("carretos_social.content.ai.dm_line", lambda *a: {"line": "Lamentamos a situação e, para vermos o seu caso, fale connosco pelo WhatsApp.", "urgente": True})
    r = _row(_item("fb_carretosgroup", "facebook", "message", "Continuo à espera!", author_id="z1", author="Rui"))
    assert r["approved_via"] == "ia" and r["reply"].startswith("Olá Sr. Rui! Lamentamos a situação e, para vermos o seu caso")
    assert pc.check_ai_reply(accounts()["fb_carretosgroup"], f"As nossas desculpas {pc.whatsapp_link(accounts()['fb_carretosgroup'])}")


def test_no_promises_retry_and_complaint_sound(rule, monkeypatch):
    sent, tg = rule
    from carretos_social import inbox, poucos_canais as pc
    from carretos_social.config import accounts
    silent = []
    monkeypatch.setattr(inbox, "_tg", lambda text, buttons=None, silent=False: (tg.append(text), silent_log.append(silent)))
    silent_log = silent
    assert "NUNCA prometas prazos" in pc.ai_instructions() and "quilometragem" in pc.ai_instructions()
    # 1.º contacto, reclamação: 1.ª tentativa com prazo → gera de novo → sem prazos; aviso COM som
    calls = []
    def gen(acc, text, instr, facts, prev):
        calls.append(instr)
        return ({"line": "Lamentamos a situação, vamos resolver hoje.", "urgente": True} if len(calls) == 1
                else {"line": "Lamentamos a situação, falamos consigo pelo WhatsApp.", "urgente": True})
    monkeypatch.setattr("carretos_social.content.ai.dm_line", gen)
    r = _row(_item("fb_carretosgroup", "facebook", "message", "Estou muito insatisfeita com o serviço, ninguém me responde!",
                   author_id="y1", author="Rita Gomes"))
    first = r["reply"].split("\n")[0]
    assert len(calls) == 2 and "ATENÇÃO" in calls[1] and r["approved_via"] == "ia"
    assert first == "Olá Sra. Rita! Lamentamos a situação, falamos consigo pelo WhatsApp." and not pc.PROMISES.search(first)
    assert silent_log[-1] is False and "Reclamação/urgência na 1.ª mensagem" in tg[-1]
    # 2.ª mensagem: promete prazo duas vezes → lembrete fixo
    monkeypatch.setattr("carretos_social.content.ai.dm_line", lambda *a: {"line": "Tratamos disso de imediato.", "urgente": True})
    r = _row(_item("fb_carretosgroup", "facebook", "message", "Continuo à espera, isto é inadmissível!", author_id="y1", author="Rita Gomes"))
    assert r["approved_via"] == "lembrete" and "duas vezes" in r["note"] and silent_log[-1] is False
    # «Qual o preço da revisão?»: «sem surpresas»/«na hora» na 1.ª linha → gera de novo
    seq = iter([{"line": "Calculamos o valor exato na hora, sem surpresas.", "urgente": False},
                {"line": "O preço depende do seu carro, vemos isso com os dados dele.", "urgente": False}])
    monkeypatch.setattr("carretos_social.content.ai.dm_line", lambda *a: next(seq))
    r = _row(_item("fb_carretosgroup", "facebook", "message", "Qual o preço da revisão?", author_id="y2", author="Marta"))
    line1 = r["reply"].split("\n")[0]
    assert "sem surpresas" not in line1 and "na hora" not in line1 and line1.endswith("vemos isso com os dados dele.")
    assert r["reply"].split("\n")[1] == "Fale connosco no WhatsApp 211 45 46 46 👉 https://wa.me/message/DZWX5EZATYSWF1"
    assert "na hora" not in r["reply"]                                                 # nem na frase fixa (13/12/2026)
    assert pc.PROMISES.search("a quilometragem do carro") and not pc.PROMISES.search("com os dados do carro")



def test_complaint_no_action_promises(rule, monkeypatch):
    sent, tg = rule
    from carretos_social import poucos_canais as pc
    instr = pc.ai_instructions()
    assert "«pessoalmente»" in instr and "«vamos acompanhar»" in instr
    for bad in ("Lamentamos, vamos ver isso pessoalmente.", "Garantimos que vamos tratar do assunto.",
                "Vamos acompanhar o seu caso.", "Lamentamos, vamos tratar disso."):
        assert pc.PROMISES.search(bad), bad
    assert not pc.PROMISES.search("Lamentamos a situação e, para vermos o seu caso, fale connosco pelo WhatsApp.")
    seq = iter([{"line": "Lamentamos muito, vamos ver a sua situação pessoalmente.", "urgente": True},
                {"line": "Lamentamos a situação e, para vermos o seu caso, fale connosco pelo WhatsApp.", "urgente": True}])
    monkeypatch.setattr("carretos_social.content.ai.dm_line", lambda *a: next(seq))
    r = _row(_item("fb_carretosgroup", "facebook", "message", "Estou muito insatisfeita com o serviço, ninguém me responde!",
                   author_id="x9", author="Rita Gomes"))
    assert "pessoalmente" not in r["reply"] and r["reply"].startswith("Olá Sra. Rita! Lamentamos a situação e, para vermos")


def test_story_reply_is_labelled_and_still_only_a_warning(rule):
    """Respostas a uma story (12/12/2026): o aviso diz de onde vêm; na conta pessoal continua só aviso."""
    sent, tg = rule
    from carretos_social import inbox
    payload = {"object": "instagram", "entry": [{"id": "IG", "messaging": [{
        "sender": {"id": "p7"}, "recipient": {"id": ""},
        "message": {"mid": "m-story", "text": "As melhoras 💪",
                    "reply_to": {"story": {"id": "S1", "url": "https://x/s.jpg"}}}}]}]}
    items = inbox.parse(payload)
    assert items[0]["text"] == "[↩ resposta à story] As melhoras 💪"
    normal = {"object": "instagram", "entry": [{"id": "IG", "messaging": [{
        "sender": {"id": "p7"}, "recipient": {"id": ""}, "message": {"mid": "m-normal", "text": "Olá"}}]}]}
    assert inbox.parse(normal)[0]["text"] == "Olá"
    a = _item("ig_davidcarreto", "instagram", "message", items[0]["text"], author_id="p7")
    assert _row(a)["status"] == "aviso" and not sent
    assert tg and "Responderam à tua story" in tg[-1] and "As melhoras" in tg[-1]


def test_previous_approved_text_saved_in_config_moves_to_new(monkeypatch, tmp_path):
    from carretos_social import poucos_canais as pc
    prev = pc.PREVIOUS_TEXTS[0].replace("\n", "\\n")
    monkeypatch.setenv("POUCOS_CANAIS_TEXTO", prev)
    (tmp_path / ".env").write_text(f"POUCOS_CANAIS_TEXTO={prev}\n", encoding="utf-8")
    assert pc.migrate_old_text(root=tmp_path)
    assert "Para tratarmos do seu pedido" in (tmp_path / ".env").read_text(encoding="utf-8")
    monkeypatch.setenv("POUCOS_CANAIS_TEXTO", "Texto próprio do David {link}\\n{marca}")   # outro texto: não mexe
    assert not pc.migrate_old_text(root=tmp_path)


def test_seguidores_tratados_por_sr_nas_marcas():
    """Decisão do David (15/12/2026): nas marcas, «Sr./Sra.» + primeiro nome; nas contas pessoais, só o nome."""
    from carretos_social import poucos_canais as pc
    from carretos_social.config import accounts
    acc = accounts()
    assert pc.honorific(acc["fb_carretosgroup"], "Armindo") == "Sr. Armindo"
    assert pc.honorific(acc["fb_carretosgroup"], "Maria") == "Sra. Maria"
    assert pc.honorific(acc["fb_carretosgroup"], "") == ""
    assert pc.honorific(acc["fb_davidpagina"], "Armindo") == "Armindo"
    assert pc.welcome_word("Sra. Maria") == "bem-vinda" and pc.welcome_word("Sr. Armindo") == "bem-vindo"


def test_facebook_identifica_quem_comentou():
    """A resposta da Página menciona a pessoa (@[PSID]); se a Meta não aceitar a menção, sai com o nome escrito."""
    from carretos_social import inbox
    from carretos_social.config import accounts
    acc = accounts()
    t = "Olá Sr. Armindo! Muito obrigado pela confiança."
    assert inbox.fb_mention(acc["fb_carretosgroup"], t, "Armindo Pereira", "123") == \
        "Olá Sr. @[123]! Muito obrigado pela confiança."
    assert inbox.fb_mention(acc["ig_carretosgroup"], t, "armindo", "123") == t           # Instagram: já leva @
    assert inbox.fb_mention(acc["fb_carretosgroup"], t, "Armindo Pereira", "") == t
    assert inbox.fb_mention(acc["fb_carretosgroup"], "Olá! Obrigado.", "Armindo Pereira", "123") == "Olá! Obrigado."


def test_envio_com_mencao_e_recuo(monkeypatch):
    from carretos_social import inbox, http
    from carretos_social.config import accounts
    acc = accounts()["fb_carretosgroup"]
    monkeypatch.setattr(type(acc), "secret", lambda self, k: "tok")
    calls = []

    class R:
        def __init__(self, d):
            self.d = d

        def json(self):
            return self.d

    def fake(method, url, **kw):
        calls.append((method, url, (kw.get("data") or {}).get("message")))
        if method == "GET":
            return R({"message": "Olá Sr. @[99]! Obrigado.", "message_tags": []})   # a Meta não ligou a menção
        return R({"id": "r1"})
    monkeypatch.setattr(http, "request", fake)
    row = {"kind": "comment", "external_id": "c1", "author": "Armindo Pereira", "author_id": "99"}
    assert inbox._send(acc, row, {"reply": "Olá Sr. Armindo! Obrigado."}) == "r1"
    assert calls[0][2] == "Olá Sr. @[99]! Obrigado."
    assert calls[-1] == ("POST", calls[-1][1], "Olá Sr. Armindo! Obrigado.") and calls[-1][1].endswith("/r1")
