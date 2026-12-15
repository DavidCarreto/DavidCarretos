"""Comentários das contas da Carretos (02/12/2026): pública sem link + mensagem privada no Facebook, número nas outras
redes, só agradecimento sem pergunta, travão de 5 privadas por pessoa por dia, continuações e outras marcas."""
import re

import pytest

FORBIDDEN = re.compile(r"https?://|wa\.me|assistente|\bagente|\bbot\b|autom[áa]tic|24 horas|24/7|a qualquer hora", re.I)


def _ai(text):
    """IA simulada (sem chamadas reais): classificação e resposta como a IA as devolve no modo da regra."""
    t = text.lower()
    if "óleo da caixa" in t:
        return {"intent": "pergunta", "categoria": "duvida_tecnica", "confianca": "alta", "pergunta": True,
                "reply": "O intervalo depende do modelo e da caixa, confirmamos consigo para o seu carro.", "lang": "pt"}
    if "revisão do c220" in t or "quanto custa" in t:
        return {"intent": "preco", "categoria": "pergunta_simples", "confianca": "alta", "pergunta": True,
                "reply": "Depende do modelo e do historial. O nosso assistente responde 24 horas: https://wa.me/123",
                "lang": "pt"}
    if "mahle" in t:
        return {"intent": "outro", "categoria": "neutro", "confianca": "alta", "pergunta": False,
                "reply": "A MAHLE é uma boa referência, boa escolha!", "lang": "pt"}
    if "bmw" in t:
        return {"intent": "pergunta", "categoria": "pergunta_simples", "confianca": "alta", "pergunta": True,
                "outra_marca": "BMW", "reply": "Sim, fazemos a revisão do seu BMW!", "lang": "pt"}
    if "smart fortwo" in t:
        return {"intent": "pergunta", "categoria": "pergunta_simples", "confianca": "alta", "pergunta": True,
                "outra_marca": "Smart", "reply": "Sim, também trabalhamos em Smart, com peças originais.", "lang": "pt"}
    if "audi" in t:
        return {"intent": "pergunta", "categoria": "pergunta_simples", "confianca": "alta", "pergunta": True,
                "outra_marca": "Audi", "reply": "Não fazemos Audi.", "lang": "pt"}
    if t.strip() == "é 7g":
        return {"intent": "outro", "categoria": "incerto", "confianca": "baixa", "pergunta": False,
                "reply": "Obrigado pela informação.", "lang": "pt"}
    if "smart" in t:          # a IA às vezes diz que é pergunta (visto no servidor a 02/12/2026)
        return {"intent": "pergunta", "categoria": "pergunta_simples", "confianca": "alta", "pergunta": True,
                "outra_marca": "Smart", "reply": "A máquina é top, esperamos por si!", "lang": "pt"}
    return {"intent": "elogio", "categoria": "elogio", "confianca": "alta", "pergunta": False,
            "reply": "Obrigado pelo comentário!", "lang": "pt"}


@pytest.fixture
def env(monkeypatch):
    from carretos_social import inbox
    monkeypatch.setenv("SOCIAL_ANTHROPIC_API_KEY", "teste-sem-chamadas")
    monkeypatch.setattr("carretos_social.content.ai.inbox_reply",
                        lambda acc, kind, text, author, wa, post_text="", avoid=None, rule=False: dict(_ai(text)))
    sent, private, tg = [], [], []
    monkeypatch.setattr(inbox, "_send", lambda acc, row, res: sent.append((acc.id, res["reply"])) or "R1")
    monkeypatch.setattr(inbox, "_send_private", lambda acc, row, text: private.append((acc.id, text)) or "PSID-1")
    monkeypatch.setattr(inbox, "_tg", lambda text, buttons=None, silent=False: tg.append(text))
    monkeypatch.setattr(inbox, "answered_elsewhere", lambda acc, row: None)
    monkeypatch.setattr(inbox, "fetch_post_text", lambda acc, ctx: "")
    monkeypatch.setattr(inbox, "in_fb_group", lambda acc, row: False)
    for acc_id in ("fb_carretosgroup", "ig_carretosgroup", "li_carretosgroup", "yt_carretosgroup", "fb_auron"):
        inbox.save_account_settings(acc_id, mode="simples", enabled=True)
    return sent, private, tg


_N = [0]


def _comment(acc_id, network, text, author_id="joao", author="João Silva", parent_id=None, context="POST_1"):
    from carretos_social import inbox
    _N[0] += 1
    return inbox.receive_items([{"account_id": acc_id, "network": network, "kind": "comment",
                                 "external_id": f"c{_N[0]}", "author_id": author_id, "author": author, "text": text,
                                 "context": context, "own": "PAGE", "parent_id": parent_id}], background=False)[0]


def _row(iid):
    from carretos_social.db import connect
    with connect() as conn:
        return dict(conn.execute("SELECT * FROM inbox WHERE id=?", (iid,)).fetchone())


def _public_clean(text):
    assert text and not FORBIDDEN.search(text), text


def test_facebook_question_public_short_and_private_with_link(env):
    sent, private, tg = env
    a = _comment("fb_carretosgroup", "facebook", "Boa noite com quantos km se deve mudar o óleo da caixa?")
    r = _row(a)
    assert r["status"] == "respondido"
    pub = sent[-1][1]
    _public_clean(pub)
    assert pub.startswith(("Olá Sr. João!", "Sr. João,", "Obrigado pela pergunta, Sr. João!")) and "privada" in pub
    assert "211" not in pub
    priv = private[-1][1]
    assert priv.startswith("Olá Sr. João, bem-vindo à Carretos Group")
    assert "O intervalo depende do modelo e da caixa" in priv
    assert "Fale connosco no WhatsApp 211 45 46 46 👉 https://wa.me/message/DZWX5EZATYSWF1" in priv and "na hora" not in priv
    assert priv.endswith("Equipa Carretos Group")
    assert r["private_reply"] == priv and "mensagem privada enviada" in r["note"]
    assert any("Mensagem privada enviada" in t for t in tg)          # aviso no Telegram com o texto


def test_second_question_same_day_new_private_without_welcome(env):
    sent, private, tg = env
    _comment("fb_carretosgroup", "facebook", "Boa noite com quantos km se deve mudar o óleo da caixa?")
    _comment("fb_carretosgroup", "facebook", "E quanto custa a revisão do C220?", context="POST_2")
    assert len(private) == 2
    second = private[-1][1]
    assert "bem-vindo" not in second and "Depende do modelo e do historial" in second
    assert "assistente" not in second and "24 horas" not in second
    assert "https://wa.me/message/DZWX5EZATYSWF1" in second and second.endswith("Equipa Carretos Group")
    _public_clean(sent[-1][1])


def test_sixth_question_same_day_only_public_and_telegram(env):
    sent, private, tg = env
    for i in range(5):
        _comment("fb_carretosgroup", "facebook", f"Quanto custa a revisão do C220? ({i})", context=f"P{i}")
    assert len(private) == 5
    n_tg = len(tg)
    f = _comment("fb_carretosgroup", "facebook", "Quanto custa a revisão do C220? (6)", context="P6")
    assert len(private) == 5                                         # nenhuma 6.ª privada
    pub = sent[-1][1]
    _public_clean(pub)
    assert "Respondemos-lhe por mensagem privada" in pub or "respondemos-lhe por mensagem privada" in pub
    assert any("5 mensagens privadas hoje" in t for t in tg[n_tg:])
    assert _row(f)["status"] == "respondido"


def test_comment_without_question_only_thanks(env):
    sent, private, tg = env
    a = _comment("fb_carretosgroup", "facebook", "Já tenho há 6 anos marca MAHLE.")
    pub = sent[-1][1]
    _public_clean(pub)
    assert "obrigado" in pub.lower() and "211" not in pub and "preço" not in pub.lower() and "marcaç" not in pub.lower()
    assert not private and not _row(a)["private_reply"]
    # concorrência: só agradecimento neutro, nunca elogio nem comentário à qualidade
    assert "experiência" in pub and "João" in pub
    assert not re.search(r"refer[êe]ncia|escolha|marca|qualidade|MAHLE", pub, re.I)


def test_continuation_info_only_short_public(env):
    sent, private, tg = env
    a = _comment("fb_carretosgroup", "facebook", "Boa noite com quantos km se deve mudar o óleo da caixa?",
                 author="António Costa", author_id="ant")
    ext = _row(a)["external_id"]
    b = _comment("fb_carretosgroup", "facebook", "é 7G", author="António Costa", author_id="ant", parent_id=ext)
    assert _row(b)["status"] == "respondido" and len(private) == 1
    pub = sent[-1][1]
    _public_clean(pub)
    assert pub in ("Obrigado, Sr. António! Respondemos-lhe por mensagem privada 🙂",
                   "Sr. António, respondemos-lhe por mensagem privada 🙂")


def test_continuation_with_new_question_new_private(env):
    sent, private, tg = env
    a = _comment("fb_carretosgroup", "facebook", "Boa noite com quantos km se deve mudar o óleo da caixa?",
                 author="António Costa", author_id="ant")
    _comment("fb_carretosgroup", "facebook", "E quanto custa a revisão do C220?", author="António Costa",
             author_id="ant", parent_id=_row(a)["external_id"])
    assert len(private) == 2


def test_smart_without_question_says_we_do_smart(env):
    sent, private, tg = env
    _comment("fb_carretosgroup", "facebook", "Na próxima revisão do Smart 453 vamos experimentar essa máquina")
    pub = sent[-1][1]
    _public_clean(pub)
    assert "Smart" in pub and "João" in pub and "211" not in pub and not private
    assert "top" not in pub.lower()


def test_smart_question_like_mercedes(env):
    sent, private, tg = env
    _comment("fb_carretosgroup", "facebook", "Fazem revisão ao Smart fortwo?")
    pub, priv = sent[-1][1], private[-1][1]
    _public_clean(pub)
    # decisão de 13/12/2026: as peças dizem-se sempre os dois tipos
    assert "privada" in pub and ("Sim, também trabalhamos em Smart, com peças Mercedes e peças de "
                                 "qualidade equivalente à original.") in priv
    assert "https://wa.me/message/DZWX5EZATYSWF1" in priv and "especialistas em Mercedes-Benz, AMG e Smart!" in priv
    assert "confirmamos consigo" not in priv


def test_other_brand_only_public_no_contact(env):
    sent, private, tg = env
    from carretos_social import comment_rule as cr
    from carretos_social.config import accounts
    a = _comment("fb_carretosgroup", "facebook", "Fazem revisão a um BMW?")
    pub = sent[-1][1]
    _public_clean(pub)
    assert "especializada em Mercedes-Benz, AMG e Smart" in pub and "João" in pub
    assert not private and "211" not in pub and not re.search(r"não fazemos|não trabalhamos|whatsapp|contact", pub, re.I)
    assert not _row(a)["private_reply"]
    with __import__("carretos_social.db", fromlist=["connect"]).connect() as conn:
        assert cr.private_count_today(conn, "fb_carretosgroup", "joao") == 0            # não conta para as 5
    for acc_id, author in (("ig_carretosgroup", "rui_l"), ("li_carretosgroup", "Rui Lopes"), ("yt_carretosgroup", "@rui"),
                           ("tt_carretosgroup", "rui_l")):
        for t in ("Fazem revisão a um BMW?", "Tenho um Audi A4 de 2019"):
            q = cr.plan(accounts()[acc_id], _ai(t), text=t, author=author)
            assert "especializada em Mercedes-Benz, AMG e Smart" in q["public"] and not q["private"], q
            assert "211" not in q["public"] and "Olá!" not in q["public"].split(" ", 1)[-1][:5]
            _public_clean(q["public"])
    assert cr.other_brand("Fazem revisão ao Smart fortwo?", "Smart") == ""
    assert cr.other_brand("O meu C63 AMG precisa de revisão", "AMG") == ""


def test_other_brand_private_message_without_whatsapp(env, monkeypatch):
    sent, private, tg = env
    from carretos_social import inbox, poucos_canais as pc
    pc.set_enabled(True, by="teste")
    monkeypatch.setattr(inbox, "sender_name", lambda acc, sid: "João Silva")
    m = inbox.receive_items([{"account_id": "fb_carretosgroup", "network": "facebook", "kind": "message",
                              "external_id": "m-audi", "author_id": "PS-9", "author": "João Silva",
                              "text": "Fazem revisão a um Audi A4?", "context": "", "own": "PAGE"}], background=False)[0]
    r = _row(m)
    assert r["status"] == "respondido"
    assert r["reply"] == "Olá Sr. João! A Carretos é especializada em Mercedes-Benz, AMG e Smart 🙂\nEquipa Carretos Group"
    assert "wa.me" not in r["reply"] and "211" not in r["reply"]
    from carretos_social.config import accounts
    f = pc.compose_followup(accounts()["fb_carretosgroup"], "E um BMW X5?", "João Silva", [])
    assert f["via"] == "outra_marca" and "wa.me" not in f["reply"]


def test_linkedin_public_starts_with_name():
    from carretos_social import comment_rule as cr
    from carretos_social.config import accounts
    li = accounts()["li_carretosgroup"]
    for t in ("Quanto custa a revisão do C220?", "Já tenho há 6 anos marca MAHLE.", "Top!",
              "Na próxima revisão do Smart 453 vamos experimentar essa máquina"):
        p = cr.plan(li, _ai(t), text=t, author="João Silva")
        assert p["public"].startswith("Olá Sr. João!"), p["public"]
        _public_clean(p["public"])
    assert cr.plan(li, _ai("Top!"), text="Top!", author="")["public"].startswith("Olá!")


@pytest.mark.parametrize("acc_id,network,author", [("ig_carretosgroup", "instagram", "joao_s"),
                                                   ("li_carretosgroup", "linkedin", ""),
                                                   ("yt_carretosgroup", "youtube", "@joaos")])
def test_other_networks_number_without_link(env, acc_id, network, author):
    sent, private, tg = env
    _comment(acc_id, network, "Quanto custa a revisão do C220?", author=author, author_id="x" + acc_id)
    pub = sent[-1][1]
    _public_clean(pub)
    assert "Fale connosco no WhatsApp 211 45 46 46." in pub and "Depende do modelo e do historial" in pub
    assert not private
    if author:
        assert pub.startswith("@" if network != "linkedin" else "Olá")


def test_private_failure_falls_back_to_number_and_alerts(env, monkeypatch):
    sent, private, tg = env
    from carretos_social import inbox

    def boom(acc, row, text):
        raise RuntimeError("(#10) This message is sent outside of allowed window")
    monkeypatch.setattr(inbox, "_send_private", boom)
    a = _comment("fb_carretosgroup", "facebook", "Boa noite com quantos km se deve mudar o óleo da caixa?")
    pub = sent[-1][1]
    _public_clean(pub)
    assert pub.endswith("Fale connosco no WhatsApp 211 45 46 46.") and "privada" not in pub
    assert any("A mensagem privada falhou" in t and "outside of allowed window" in t for t in tg)
    assert "falhou" in _row(a)["note"] and not _row(a)["private_reply"]


def test_old_comment_no_private():
    from carretos_social import comment_rule as cr
    from carretos_social.config import accounts
    res = _ai("Boa noite com quantos km se deve mudar o óleo da caixa?")
    p = cr.plan(accounts()["fb_carretosgroup"], res, text="óleo da caixa?", author="Ana", age_days=8)
    assert not p["private"] and "7 dias" in p["private_why"] and "211 45 46 46" in p["public"]


def test_instagram_private_after_meta_approval(monkeypatch):
    from carretos_social import comment_rule as cr
    from carretos_social.config import accounts
    res = _ai("Boa noite com quantos km se deve mudar o óleo da caixa?")
    p = cr.plan(accounts()["ig_carretosgroup"], res, text="óleo da caixa?", author="ana_c")
    assert not p["private"] and "Meta" in p["private_why"]
    monkeypatch.setenv("POUCOS_CANAIS_IG_PRIVADAS", "sim")
    p = cr.plan(accounts()["ig_carretosgroup"], res, text="óleo da caixa?", author="ana_c")
    assert p["private"] and "https://wa.me/message/X6VMXCYAK4XAF1" in p["private"]
    assert p["public"].startswith("@ana_c ") and "privada" in p["public"]


def test_complaint_goes_to_approval_and_approve_sends_private_first(env, monkeypatch):
    sent, private, tg = env
    from carretos_social import inbox
    monkeypatch.setattr("carretos_social.content.ai.inbox_reply",
                        lambda *a, **k: {"intent": "reclamacao", "categoria": "reclamacao", "confianca": "alta",
                                         "pergunta": False, "alert": True,
                                         "reply": "Lamentamos a situação. Fale com o assistente 24 horas: https://wa.me/x"})
    a = _comment("fb_carretosgroup", "facebook", "Péssimo serviço, ninguém me respondeu")
    r = _row(a)
    assert r["status"] == "proposta" and not sent
    _public_clean(r["reply"])
    assert r["reply"].endswith("Fale connosco no WhatsApp 211 45 46 46.")
    # pergunta com aprovação (confiança baixa): ao aprovar sai primeiro a privada e depois a pública
    monkeypatch.setattr("carretos_social.content.ai.inbox_reply",
                        lambda *a, **k: {"intent": "pergunta", "categoria": "duvida_tecnica", "confianca": "baixa",
                                         "pergunta": True, "reply": "Depende do motor."})
    b = _comment("fb_carretosgroup", "facebook", "A caixa dá esticões, o que pode ser?", author_id="z")
    rb = _row(b)
    assert rb["status"] == "proposta" and rb["private_reply"] and "privada" in rb["reply"]
    monkeypatch.setattr(inbox, "comment_exists", lambda acc, row: True)
    monkeypatch.setattr(inbox, "already_answered", lambda acc, row: False)
    inbox.approve(b)
    assert private[-1][1] == rb["private_reply"] and sent[-1][1] == rb["reply"]
    assert _row(b)["private_reply"] == rb["private_reply"]


def test_messenger_reply_after_private_is_followup(env, monkeypatch):
    sent, private, tg = env
    from carretos_social import inbox, poucos_canais as pc
    pc.set_enabled(True, by="teste")
    monkeypatch.setattr(inbox, "sender_name", lambda acc, sid: "João Silva")
    monkeypatch.setattr(inbox, "team_replied", lambda acc, row: False)
    monkeypatch.setattr("carretos_social.content.ai.dm_line", lambda acc, text, instr, facts, prev:
                        {"line": "Vemos isso consigo pelo WhatsApp.", "urgente": False})
    _comment("fb_carretosgroup", "facebook", "Boa noite com quantos km se deve mudar o óleo da caixa?")
    m = inbox.receive_items([{"account_id": "fb_carretosgroup", "network": "facebook", "kind": "message",
                              "external_id": "m1", "author_id": "PSID-1", "author": "João Silva",
                              "text": "É um C220 de 2016", "context": "", "own": "PAGE"}], background=False)[0]
    r = _row(m)
    assert r["category"] == "seguinte_ia" and "bem-vindo" not in (r["reply"] or "")
    assert r["reply"].startswith("Olá Sr. João!")


def test_simulator_shows_public_and_private_per_network():
    from carretos_social import inbox
    from carretos_social.config import accounts
    import carretos_social.content.ai as ai
    ai_orig = ai.inbox_reply
    try:
        ai.inbox_reply = lambda *a, **k: _ai("Boa noite com quantos km se deve mudar o óleo da caixa?")
        import os
        os.environ["SOCIAL_ANTHROPIC_API_KEY"] = "teste-sem-chamadas"
        r = inbox.simulate(accounts()["fb_carretosgroup"], "comment", "Boa noite com quantos km se deve mudar o óleo da caixa?",
                           "João Silva", "normal", 0)
        assert r["private_reply"] and "privada" in r["reply"]
        nets = {n["rede"]: n for n in r["redes"]}
        assert nets["Facebook"]["private"] and not nets["Instagram"]["private"]
        assert "211 45 46 46" in nets["Instagram"]["public"] and "211 45 46 46" in nets["LinkedIn"]["public"]
        for n in r["redes"]:
            _public_clean(n["public"])
        r5 = inbox.simulate(accounts()["fb_carretosgroup"], "comment", "óleo da caixa?", "João Silva", "normal", 5)
        assert not r5["private_reply"] and "máximo 5" in r5["private_why"]
        r1 = inbox.simulate(accounts()["fb_carretosgroup"], "comment", "óleo da caixa?", "João Silva", "normal", 1)
        assert "bem-vindo" not in r1["private_reply"]
    finally:
        ai.inbox_reply = ai_orig
        os.environ.pop("SOCIAL_ANTHROPIC_API_KEY", None)


def test_no_public_reply_ever_has_link_or_forbidden_words():
    from carretos_social import comment_rule as cr
    from carretos_social.config import accounts
    texts = ["Boa noite com quantos km se deve mudar o óleo da caixa?", "E quanto custa a revisão do C220?",
             "Fazem revisão ao Smart fortwo?", "Fazem revisão a um BMW?",
             "Já tenho há 6 anos marca MAHLE.", "é 7G", "Na próxima revisão do Smart 453 vamos experimentar essa máquina",
             "Top!"]
    for acc in accounts().values():
        if acc.platform not in cr.COMMENT_PLATFORMS or not __import__("carretos_social.poucos_canais",
                                                                      fromlist=["x"]).in_rule(acc):
            continue
        for t in texts:
            for n in (0, 1, 5):
                for cont in (False, True):
                    p = cr.plan(acc, _ai(t), text=t, author="Maria Lopes", private_today=n, continuation=cont,
                                thread_private=cont)
                    _public_clean(p["public"])


def test_knowledge_smart_policy_updated():
    from carretos_social import knowledge
    from carretos_social.content.ai import verified_facts
    from carretos_social.db import connect
    old = "A Carretos só trabalha em Mercedes-Benz e aceita viaturas com até 15 anos (desde a 1.ª matrícula) e até 400.000 km."
    with connect() as conn:
        knowledge.ensure_seeded(conn)
        if not conn.execute("SELECT 1 FROM knowledge WHERE base_key='g-politica-aceitacao'").fetchone():
            knowledge.apply_auto_items(conn)
        conn.execute("UPDATE knowledge SET text=? WHERE base_key='g-politica-aceitacao'", (old,))
        knowledge._set_setting(conn, "fact_fixes_done", [])
        knowledge.apply_fact_fixes(conn)
        t = conn.execute("SELECT text FROM knowledge WHERE base_key='g-politica-aceitacao'").fetchone()[0]
    assert "Mercedes-Benz, AMG e Smart" in t and "15 anos" in t and "400.000 km" in t
    facts = " ".join(verified_facts("geral"))
    assert "Smart" in facts and "só trabalha em Mercedes" not in facts
    from carretos_social import poucos_canais as pc
    assert "Smart" in pc.DEFAULT_AI_INSTRUCTIONS and "concorrência" in pc.DEFAULT_AI_INSTRUCTIONS
    assert "OU mais de 400.000 km" in pc.DEFAULT_AI_INSTRUCTIONS and "peças Mercedes e peças de qualidade equivalente à original" in pc.DEFAULT_AI_INSTRUCTIONS


def test_knowledge_limits_or_and_parts():
    from carretos_social import knowledge
    from carretos_social.db import connect
    with connect() as conn:
        knowledge.ensure_seeded(conn)
        for key, old in (("g-limites", "A Carretos Group não aceita viaturas com mais de 15 anos e mais de 400.000 km."),
                         ("g-pecas-originais", "As oficinas usam peças originais Mercedes-Benz.")):
            if not conn.execute("SELECT 1 FROM knowledge WHERE base_key=?", (key,)).fetchone():
                knowledge.apply_auto_items(conn)
            conn.execute("UPDATE knowledge SET text=? WHERE base_key=?", (old, key))
        knowledge._set_setting(conn, "fact_fixes_done", [])
        knowledge.apply_fact_fixes(conn)
        lim = conn.execute("SELECT text FROM knowledge WHERE base_key='g-limites'").fetchone()[0]
        pec = conn.execute("SELECT text FROM knowledge WHERE base_key='g-pecas-originais'").fetchone()[0]
    assert lim == ("A Carretos Group não aceita viaturas (Mercedes-Benz, AMG e Smart) com mais de 15 anos ou mais de "
                   "400.000 km (basta uma das condições).")
    assert pec == ("As oficinas trabalham com peças Mercedes (as peças da marca) e peças de qualidade equivalente à "
                   "original (aftermarket, feitas pelos mesmos fabricantes que fornecem a Mercedes-Benz).")
    from carretos_social import poucos_canais as pc
    assert pc.fix_wording("peças originais; mais de 15 anos e mais de 400.000 km") == \
        "peças Mercedes e peças de qualidade equivalente à original; mais de 15 anos ou mais de 400.000 km"


def test_fixed_safe_replies_go_alone_even_if_ai_unsure(env, monkeypatch):
    """«Já tenho há 6 anos marca MAHLE.» e «…Smart 453…» saem sozinhos no modo simples, mesmo com a IA na dúvida."""
    sent, private, tg = env
    from carretos_social import inbox
    from carretos_social.config import accounts
    unsure = {"Já tenho há 6 anos marca MAHLE.": {"intent": "outro", "categoria": "incerto", "confianca": "baixa",
                                                  "pergunta": False, "reply": "A MAHLE é boa."},
              "Na próxima revisão do Smart 453 vamos experimentar essa máquina": {
                  "intent": "pergunta", "categoria": "pergunta_simples", "confianca": "baixa", "pergunta": True,
                  "reply": "Esperamos por si!"},
              "O serviço foi péssimo, nunca mais": {"intent": "reclamacao", "categoria": "reclamacao", "confianca": "alta",
                                                    "pergunta": False, "alert": True, "reply": "Lamentamos a situação."},
              "A MAHLE da outra oficina é melhor do que a vossa": {"intent": "outro", "categoria": "incerto",
                                                                   "confianca": "baixa", "pergunta": False,
                                                                   "reply": "Obrigado."}}
    monkeypatch.setattr("carretos_social.content.ai.inbox_reply", lambda acc, kind, text, *a, **k: dict(unsure[text]))
    a = _comment("fb_carretosgroup", "facebook", "Já tenho há 6 anos marca MAHLE.")
    assert _row(a)["status"] == "respondido" and "experiência" in sent[-1][1] and not private
    b = _comment("fb_carretosgroup", "facebook", "Na próxima revisão do Smart 453 vamos experimentar essa máquina",
                 context="POST_9")
    assert _row(b)["status"] == "respondido" and "Smart" in sent[-1][1] and not private
    n = len(sent)
    c = _comment("fb_carretosgroup", "facebook", "O serviço foi péssimo, nunca mais", context="POST_8")
    assert _row(c)["status"] == "proposta" and len(sent) == n
    assert any("⚠️" in t and "péssimo" in t for t in tg)                       # alerta no Telegram
    d = _comment("fb_carretosgroup", "facebook", "A MAHLE da outra oficina é melhor do que a vossa", context="POST_7")
    assert _row(d)["status"] == "proposta" and len(sent) == n                  # comparação com a concorrência
    # simulador: «🤖 sai sozinho»
    s1 = inbox.simulate(accounts()["fb_carretosgroup"], "comment", "Já tenho há 6 anos marca MAHLE.", "João Silva", "normal", 0)
    assert s1["action"].startswith("🤖 sai sozinho") and not s1["private_reply"]
    s2 = inbox.simulate(accounts()["fb_carretosgroup"], "comment",
                        "Na próxima revisão do Smart 453 vamos experimentar essa máquina", "João Silva", "normal", 0)
    assert s2["action"].startswith("🤖 sai sozinho") and "Smart" in s2["reply"] and not s2["private_reply"]
    s3 = inbox.simulate(accounts()["fb_carretosgroup"], "comment", "O serviço foi péssimo, nunca mais", "João Silva", "normal", 0)
    assert s3["action"].startswith("✋")


def test_welcome_mentions_amg_and_smart():
    from carretos_social import poucos_canais as pc
    from carretos_social.config import accounts
    for acc_id in ("fb_carretosgroup", "ig_carretosgroup", "li_carretosgroup", "yt_carretosgroup"):
        assert pc.greeting(accounts()[acc_id], "João", "novo") == \
            "Olá João, bem-vindo à Carretos Group, especialistas em Mercedes-Benz, AMG e Smart!"


def test_interesse_para_mais_tarde_vai_para_privado_com_proposta():
    """Decisão do David (15/12/2026): «não é para já», matrícula, «até breve»… → privada a perguntar se quer já o
    preço e a dizer que pode marcar já para garantir a data e a hora; em público só uma frase curta."""
    from carretos_social import comment_rule as cr
    from carretos_social.config import accounts
    acc = accounts()["fb_carretosgroup"]
    res = {"intent": "outro", "categoria": "elogio", "reply": "Obrigado!", "confianca": "alta"}
    casos = {"José Nicolau": "Não é para já que preciso de fazer a revisão, mas quando for vou guardar o vosso contacto",
             "Victor Ramalho": "AI 15 RP CLA 2016 MERCEDES Victor Ramalho",
             "Joao Pereira": "Espero essa oferta para o ano 😅😅"}
    for autor, texto in casos.items():
        p = cr.plan(acc, dict(res), text=texto, author=autor)
        assert p["kind"] == "interesse", (autor, p)
        assert "mensagem privada" in p["public"] and p["public"].count("Sr.") == 1
        assert "preço da revisão" in p["private"] and "garantir a data e a hora" in p["private"]
        assert "211 45 46 46" in p["private"] and "AI 15 RP" not in p["public"]
        assert "€" not in p["private"]
    p = cr.plan(acc, dict(res), text="Muito bom serviço, obrigado!", author="Ana Silva")
    assert p["kind"] != "interesse"
    p = cr.plan(acc, dict(res), text="Até breve", author="Rui", age_days=10)      # privada já não é possível
    assert p["kind"] == "interesse" and not p["private"] and "WhatsApp 211 45 46 46" in p["public"]
