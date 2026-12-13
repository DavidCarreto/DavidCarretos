"""Fase 1: espaço da equipa (Publicar, Calendário, Resultados)."""
import json
import subprocess
from datetime import datetime, timedelta

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

TEAM = ["li_carretosgroup", "ig_carretosgroup", "fb_carretosgroup", "tt_carretosgroup", "yt_carretosgroup",
        "fb_auron", "ig_auron"]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("DASHBOARD_PASSWORD", raising=False)
    for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("SETUP_CODE", "codigo-teste")
    monkeypatch.setenv("DICTATION_PRELOAD", "0")
    import carretos_social.web.app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "ROOT", tmp_path)
    monkeypatch.setattr(app_mod.jobs, "start_worker", lambda: None)
    c = TestClient(app_mod.app)
    c.post("/configurar", data={"codigo": "codigo-teste", "admin_password": "segredo123",
                                "admin_email": "david@exemplo.pt"}, follow_redirects=False)
    return c


def _login(c, user, pw):
    c.cookies.clear()
    return c.post("/login", data={"username": user, "password": pw}, follow_redirects=False)


def _filipe(levels=None):
    from carretos_social.web import users
    uid = users.create("filipe", "Filipe Costa", "senha-filipe-1", email="filipe@exemplo.pt")
    users.set_levels(uid, levels or {a: "criar" for a in TEAM} | {"ig_davidcarreto": "aprovar",
                                                                     "ig_carretoclips": "aprovar"})
    return uid


@pytest.fixture
def image(tmp_path):
    from PIL import Image
    p = tmp_path / "foto.jpg"
    Image.new("RGB", (1080, 1350), (40, 60, 90)).save(p, "JPEG")
    return p


def test_team_never_sees_personal_accounts(client):
    from carretos_social.web import users
    uid = _filipe()
    u = users.load(uid)
    assert u.team_mode and not users.load(1).team_mode
    assert u.level("ig_davidcarreto") == "nenhum" and u.level("ig_carretoclips") == "nenhum"
    assert set(u.visible_accounts) == set(TEAM)
    assert users.load(1).level("ig_davidcarreto") == "aprovar"          # o David continua a ver tudo


def test_team_menu_and_home_redirect(client):
    _filipe()
    _login(client, "filipe", "senha-filipe-1")
    assert client.get("/", follow_redirects=False).headers["location"] == "/publicar"
    page = client.get("/publicar").text
    for t in ("Publicar", "Calendário", "Resultados"):
        assert f"</span>{t}</a>" in page
    for hidden in ('href="/configurar"', 'href="/contas"', 'href="/conhecimento"', 'href="/rosto"',
                   'href="/aprovar"', 'href="/criar"', 'href="/equipa"', 'href="/tarefas"'):
        assert hidden not in page
    # o David mantém os ecrãs atuais e tem a ligação ao espaço da equipa
    _login(client, "david", "segredo123")
    page = client.get("/").text
    assert 'href="/aprovar"' in page and 'href="/publicar"' in page


def test_apply_rules():
    from carretos_social import equipa
    t, notes, grave = equipa.apply_rules("ig_carretosgroup", "Fale connosco: 211454646 ou 91 030 34 08")
    assert t.count("211 45 46 46") == 2 and "91 030" not in t and notes and not grave
    _, _, grave = equipa.apply_rules("ig_carretosgroup", "Agora com a AURON!")
    assert grave
    _, _, grave = equipa.apply_rules("ig_auron", "Agora com a AURON!")
    assert not grave
    _, _, grave = equipa.apply_rules("fb_carretosgroup", "Preço: [PREENCHER: preço]")
    assert grave
    _, _, grave = equipa.apply_rules("fb_carretosgroup", "   ")
    assert grave


def test_suggest_times_avoid_overlap():
    from carretos_social import equipa
    from carretos_social.db import add_post, connect
    with connect() as conn:
        s1 = equipa.suggest_times(conn, ["ig_carretosgroup"])["ig_carretosgroup"]["quando"]
        add_post(conn, account_id="ig_carretosgroup", format="reel", caption="x", status="approved",
                 scheduled_at=s1 + ":00+00:00")
        s2 = equipa.suggest_times(conn, ["ig_carretosgroup"])["ig_carretosgroup"]["quando"]
    assert s1 != s2
    assert datetime.fromisoformat(s1) > datetime.now() + timedelta(minutes=30)


def test_publicar_flow_creates_scheduled_posts(client, image, monkeypatch):
    from carretos_social import equipa
    from carretos_social.content import ai
    from carretos_social.db import connect
    _filipe()
    _login(client, "filipe", "senha-filipe-1")
    monkeypatch.setattr(ai, "team_captions", lambda accs, brief, images=None: {
        "legendas": {a.id: {"caption": f"Legenda {a.id} 211454646", "hashtags": ["carros"]} for a in accs},
        "logotipos": []})
    r = client.post("/publicar/carregar", files={"ficheiros": ("foto.jpg", image.read_bytes(), "image/jpeg")},
                    data={"descricao": "carro entregue"}, follow_redirects=False)
    assert r.status_code == 303
    lid = int(r.headers["location"].rsplit("/", 1)[1])
    page = client.get(f"/publicar/{lid}").text
    assert "Aceitar todas as sugeridas" in page and "Mudar" in page and "Publicar em todas" in page
    assert "Sugerida" in page and "ig_davidcarreto" not in page
    res = client.post(f"/publicar/{lid}/legendas").json()
    assert "211 45 46 46" in res["legendas"]["ig_carretosgroup"] and "#carros" in res["legendas"]["ig_auron"]
    with connect() as conn:
        lote = equipa.get_lote(conn, lid)
    assert lote["contas"]["yt_carretosgroup"].get("indisponivel")          # YouTube: só vídeo
    form = {}
    for a, c in lote["contas"].items():
        if c.get("indisponivel"):
            continue
        form[f"marcar_{a}"] = "1"
        form[f"legenda_{a}"] = c["legenda"]
        form[f"quando_{a}"] = ""                                              # ainda sem hora escolhida
    r = client.post(f"/publicar/{lid}", data=form, follow_redirects=False)
    assert "erro=" in r.headers["location"]                                   # nada sai sem hora escolhida
    form = {k: (lote["contas"][k[7:]]["sugerida"] if k.startswith("quando_") else v) for k, v in form.items()}
    form.pop("marcar_fb_auron")                                               # desmarca uma conta
    r = client.post(f"/publicar/{lid}", data=form, follow_redirects=False)
    assert r.headers["location"].startswith("/semana")
    with connect() as conn:
        job = conn.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT 1").fetchone()
        assert job["kind"] == "publicar-lote"
        lote = equipa.get_lote(conn, lid)
        assert lote["status"] == "a_preparar"
        from carretos_social.web import users
        ids = equipa.publish_lote(conn, lote, users.load(2), image.parent / "out")
        rows = [dict(r) for r in conn.execute("SELECT * FROM posts WHERE id IN (%s)" % ",".join("?" * len(ids)), ids)]
    assert len(rows) == 5 and {r["account_id"] for r in rows} == {"li_carretosgroup", "ig_carretosgroup",
                                                                    "fb_carretosgroup", "tt_carretosgroup", "ig_auron"}
    assert all(r["status"] == "approved" and r["approved_by"] == 2 for r in rows)
    assert all(json.loads(r["script"])["origem"] == "equipa" for r in rows)
    page = client.get("/semana?s=" + rows[0]["scheduled_at"][:10]).text
    assert "Agendado" in page


def test_publicar_blocks_auron_in_carretos(client, image, monkeypatch):
    from carretos_social import equipa
    from carretos_social.db import connect
    _filipe({"ig_carretosgroup": "criar"})
    _login(client, "filipe", "senha-filipe-1")
    r = client.post("/publicar/carregar", files={"ficheiros": ("foto.jpg", image.read_bytes(), "image/jpeg")},
                    follow_redirects=False)
    lid = int(r.headers["location"].rsplit("/", 1)[1])
    with connect() as conn:
        sug = equipa.get_lote(conn, lid)["contas"]["ig_carretosgroup"]["sugerida"]
    r = client.post(f"/publicar/{lid}", data={"marcar_ig_carretosgroup": "1", "quando_ig_carretosgroup": sug,
                                              "legenda_ig_carretosgroup": "Novidade AURON"}, follow_redirects=False)
    assert "erro=" in r.headers["location"]


def test_lote_of_other_user_is_private(client, image):
    from carretos_social.web import users
    _filipe()
    uid = users.create("marta", "Marta Gonçalves", "senha-marta-1", email="marta@exemplo.pt")
    users.set_levels(uid, {a: "criar" for a in TEAM})
    _login(client, "filipe", "senha-filipe-1")
    r = client.post("/publicar/carregar", files={"ficheiros": ("foto.jpg", image.read_bytes(), "image/jpeg")},
                    follow_redirects=False)
    lid = int(r.headers["location"].rsplit("/", 1)[1])
    _login(client, "marta", "senha-marta-1")
    assert client.get(f"/publicar/{lid}").status_code == 403
    assert client.get(f"/publicar/{lid}/ficheiro/f/0").status_code == 403


def test_retry_then_warn_publisher(client, monkeypatch):
    from carretos_social import equipa
    from carretos_social.db import add_post, connect, get_post
    uid = _filipe()
    told = []
    monkeypatch.setattr(equipa, "tell", lambda user, html, subject, plain, files=None: told.append((user.id, subject)))
    with connect() as conn:
        pid = add_post(conn, account_id="ig_carretosgroup", format="image", caption="x", status="publishing",
                       scheduled_at="2030-01-01T10:00:00+00:00", created_by=uid,
                       script=json.dumps({"origem": "equipa", "publicado_por": uid, "tentativas": 0}))
        assert equipa.retry_or_fail(conn, get_post(conn, pid), "erro de rede") is True
        row = get_post(conn, pid)
        assert row["status"] == "approved" and not told
        assert equipa.retry_or_fail(conn, row, "erro de rede") is False
    assert told and told[0][0] == uid


def test_tiktok_and_assist_go_to_publisher(client, monkeypatch):
    from carretos_social import equipa, notify
    from carretos_social.publishers.base import PublishRequest
    from carretos_social.web import users
    uid = _filipe()
    users.load(uid)
    sent, owner = [], []
    monkeypatch.setattr(equipa, "tell", lambda user, html, subject, plain, files=None: sent.append((user.id, subject)))
    monkeypatch.setattr(notify, "send", lambda *a, **k: owner.append(a))
    from carretos_social.config import accounts
    from carretos_social.publishers.assist import AssistPublisher
    acc = accounts()["li_carretosgroup"]
    req = PublishRequest(account=acc, format="image", caption="Olá", notify_user=users.load(uid), title="t")
    res = AssistPublisher().publish(req)
    assert res.status == "assist_sent"
    assert sent and sent[0][0] == uid and not owner
    from carretos_social.publishers import tiktok
    out = tiktok._send_caption(PublishRequest(account=accounts()["tt_carretosgroup"], format="video", caption="Olá",
                                              notify_user=users.load(uid)))
    assert "quem publicou" in out[0] and len(sent) == 2 and sent[1][0] == uid and not owner


def test_week_and_results_pages(client):
    _filipe()
    _login(client, "filipe", "senha-filipe-1")
    assert "Semana" in client.get("/semana").text
    page = client.get("/resultados").text
    assert "Carretos Group" in page and "David Carreto (" not in page


def _lote_with_captions(client, image, monkeypatch, levels=None):
    from carretos_social.content import ai
    _filipe(levels)
    _login(client, "filipe", "senha-filipe-1")
    monkeypatch.setattr(ai, "team_captions", lambda accs, brief, images=None: {
        "geral": f"Base {accs[0].group}",
        "legendas": {a.id: {"caption": f"Legenda {a.id}", "hashtags": ["carros"]} for a in accs},
        "logotipos": []})
    r = client.post("/publicar/carregar", files={"ficheiros": ("foto.jpg", image.read_bytes(), "image/jpeg")},
                    follow_redirects=False)
    lid = int(r.headers["location"].rsplit("/", 1)[1])
    client.post(f"/publicar/{lid}/legendas")
    return lid


def test_one_caption_per_brand_with_per_network_view(client, image, monkeypatch):
    lid = _lote_with_captions(client, image, monkeypatch)
    page = client.get(f"/publicar/{lid}").text
    assert page.count('class="brand-ta"') == 2                           # Carretos Group e AURON
    assert 'name="marca_carretos"' in page and 'name="marca_auron"' in page
    assert "Base carretos" in page and "Base auron" in page
    assert page.count("<summary>Ver por rede</summary>") == 2
    assert page.count('data-act="curta"') == 2                           # botões rápidos só na legenda da marca


def test_brand_quick_action_applies_to_all_networks_of_that_brand(client, image, monkeypatch):
    from carretos_social import equipa
    from carretos_social.content import ai
    from carretos_social.db import connect
    lid = _lote_with_captions(client, image, monkeypatch)
    seen = {}

    def fake(accs, base, action="", request="", brief=""):
        seen["accs"] = [a.id for a in accs]
        return {"geral": "Curta", "legendas": {a.id: f"Curta {a.id} 211454646" for a in accs}}
    monkeypatch.setattr(ai, "team_rewrite_brand", fake)
    r = client.post(f"/publicar/{lid}/marca", data={"marca": "auron", "acao": "curta", "legenda": "Base auron"}).json()
    assert set(seen["accs"]) == {"ig_auron", "fb_auron"}                  # nunca mistura marcas
    assert set(r["legendas"]) == {"ig_auron", "fb_auron"} and "211 45 46 46" in r["legendas"]["ig_auron"]
    with connect() as conn:
        lote = equipa.get_lote(conn, lid)
    assert lote["marcas"]["auron"]["legenda"] == "Curta"
    assert lote["contas"]["ig_carretosgroup"]["legenda"].startswith("Legenda ig_carretosgroup")  # Carretos intacta


def test_verify_returns_grave_per_network(client, image, monkeypatch):
    lid = _lote_with_captions(client, image, monkeypatch)
    r = client.post(f"/publicar/{lid}/verificar", data={"legenda_ig_carretosgroup": "Novidade AURON",
                                                       "legenda_ig_auron": "Novidade AURON",
                                                       "legenda_fb_carretosgroup": ""}).json()["avisos"]
    assert r["ig_carretosgroup"]["grave"] and not r["ig_auron"]["grave"] and r["fb_carretosgroup"]["grave"]


def test_brand_and_own_captions_are_saved_on_publish(client, image, monkeypatch):
    from carretos_social import equipa
    from carretos_social.db import connect
    lid = _lote_with_captions(client, image, monkeypatch, {"ig_carretosgroup": "criar", "fb_carretosgroup": "criar"})
    with connect() as conn:
        lote = equipa.get_lote(conn, lid)
    data = {"marca_carretos": "Texto da marca"}
    for a in ("ig_carretosgroup", "fb_carretosgroup"):
        data |= {f"marcar_{a}": "1", f"quando_{a}": lote["contas"][a]["sugerida"], f"legenda_{a}": "Texto da marca"}
    data |= {"legenda_fb_carretosgroup": "Só no Facebook", "propria_fb_carretosgroup": "1"}
    r = client.post(f"/publicar/{lid}", data=data, follow_redirects=False)
    assert r.headers["location"].startswith("/semana")
    with connect() as conn:
        lote = equipa.get_lote(conn, lid)
    assert lote["marcas"]["carretos"]["legenda"] == "Texto da marca"
    assert lote["contas"]["fb_carretosgroup"]["propria"] and not lote["contas"]["ig_carretosgroup"]["propria"]


@pytest.mark.parametrize("text", [
    "Fale connosco pelo WhatsApp 211 45 46 46: o nosso assistente dá-lhe o preço da revisão.",
    "Fale com o assistente no 211 45 46 46",
    "Os nossos agentes respondem já",
    "Fale com o nosso bot",
    "O nosso chatbot ajuda",
    "Respostas com inteligência artificial",
    "Atendimento 24 horas",
    "Respondemos 24h por dia",
    "Abertos 24/7",
])
def test_no_assistant_nor_24h_in_any_account(text):
    from carretos_social import equipa
    for acc in ("ig_carretosgroup", "fb_auron"):
        _, _, grave = equipa.apply_rules(acc, text)
        assert (equipa.MSG_ASSISTANT_AURON if acc == "fb_auron" else equipa.MSG_ASSISTANT) in grave, (acc, text)


def test_company_voice_is_allowed():
    from carretos_social import equipa
    ok = "Fale connosco pelo WhatsApp 211 45 46 46: dizemos-lhe o preço da revisão e tratamos da marcação."
    for acc in ("ig_carretosgroup", "fb_auron"):
        assert equipa.apply_rules(acc, ok)[2] == []
    # palavras parecidas não contam (ex.: «botão», «robot», «agenda»)
    assert equipa.apply_rules("ig_carretosgroup", "Carregue no botão e agende já pelo WhatsApp 211 45 46 46")[2] == []


def test_auron_link_only_in_auron_accounts():
    from carretos_social import equipa
    text = "Prefere fazer sozinho? auron.carretos.pt/schedule"
    assert equipa.MSG_AURON_LINK in equipa.apply_rules("ig_carretosgroup", text)[2]
    assert equipa.MSG_AURON_LINK in equipa.apply_rules("fb_carretosgroup", "Marque em https://auron.carretos.pt")[2]
    assert equipa.apply_rules("ig_auron", text)[2] == []                   # nas contas AURON o link é permitido


def test_new_rules_block_publish_button_check(client, image, monkeypatch):
    lid = _lote_with_captions(client, image, monkeypatch)
    r = client.post(f"/publicar/{lid}/verificar", data={
        "legenda_ig_carretosgroup": "Fale com o assistente no 211 45 46 46",
        "legenda_fb_carretosgroup": "Prefere fazer sozinho? auron.carretos.pt/schedule",
        "legenda_fb_auron": "Fale com o assistente no 211 45 46 46"}).json()["avisos"]
    from carretos_social import equipa
    assert equipa.MSG_ASSISTANT in r["ig_carretosgroup"]["grave"]
    assert equipa.MSG_AURON_LINK in r["fb_carretosgroup"]["grave"]
    assert equipa.MSG_ASSISTANT_AURON in r["fb_auron"]["grave"]


def test_ai_instructions_carry_the_new_rules():
    from carretos_social.content import ai
    for word in ("assistente", "24/7", "auron.carretos.pt", "dizemos-lhe o preço da revisão"):
        assert word in ai.TEAM_RULES


# ---------------- 13/12/2026: peças (os dois tipos), marcas e aviso do AURON
@pytest.mark.parametrize("text", [
    "Trabalhamos com peças originais.",
    "Usamos peças originais Mercedes-Benz em todas as revisões.",
    "Só peças de qualidade original.",
    "Peças de origem, sempre.",
    "Peças genuínas e mão de obra especializada.",
    "Só peças de qualidade equivalente à original.",
    "Usamos peças Mercedes em todas as revisões.",
    "Trabalhamos com peças aftermarket.",
])
def test_parts_always_both_types(text):
    from carretos_social import equipa, poucos_canais
    from carretos_social.content.guard import PARTS_BOTH, fix_parts
    out = fix_parts(text)
    assert PARTS_BOTH.lower() in out.lower()
    fixed, notes, grave = equipa.apply_rules("ig_carretosgroup", text)       # legendas
    assert PARTS_BOTH.lower() in fixed.lower() and notes and not grave
    assert PARTS_BOTH.lower() in poucos_canais.fix_wording(text).lower()     # respostas a comentários e mensagens


def test_parts_already_both_unchanged():
    from carretos_social.content.guard import fix_parts
    ok = "Trabalhamos com peças Mercedes e peças de qualidade equivalente à original."
    assert fix_parts(ok) == ok
    # nomes antigos dos dois tipos → nomes novos (13/12/2026)
    assert fix_parts("Peças originais Mercedes-Benz e peças de qualidade original.") == \
        "Peças Mercedes e peças de qualidade equivalente à original."
    # «peças de qualidade equivalente» não é a palavra bloqueada «peças equivalentes» (ficha em desenvolvimento)
    from carretos_social.content.guard import found_terms
    assert not [t for t, _ in found_terms("ig_carretosgroup", ok) if t.lower() == "peças equivalentes"]
    assert fix_parts("Sem falar de peças.") == "Sem falar de peças."


def test_ai_instructions_parts_and_brands():
    from carretos_social.content import ai
    from carretos_social import poucos_canais as pc
    for rules in (ai.FIXED_RULES, ai.TEAM_RULES):                             # agente e legendas
        assert "peças Mercedes e peças de qualidade equivalente à original" in rules
        assert "Mercedes-Benz, AMG e Smart" in rules
    assert "peças Mercedes e peças de qualidade equivalente à original" in pc.DEFAULT_AI_INSTRUCTIONS   # respostas


def test_knowledge_parts_and_brands_fixed_in_dashboard():
    from carretos_social import knowledge
    from carretos_social.db import connect
    with connect() as conn:
        knowledge.ensure_seeded(conn)
        knowledge.apply_auto_items(conn)
        for key, old in (("g-pecas-originais", "As oficinas usam peças de qualidade original."),
                         ("g-mercedes", "As oficinas são especializadas em reparação e manutenção de Mercedes-Benz.")):
            if not conn.execute("SELECT 1 FROM knowledge WHERE base_key=?", (key,)).fetchone():
                knowledge._insert(conn, {"brand": "geral", "section": "servicos", "text": old, "base_key": key})
            conn.execute("UPDATE knowledge SET text=? WHERE base_key=?", (old, key))
        knowledge._set_setting(conn, "fact_fixes_done", [])
        knowledge.apply_fact_fixes(conn)
        pec = conn.execute("SELECT text FROM knowledge WHERE base_key='g-pecas-originais'").fetchone()[0]
        mer = conn.execute("SELECT text FROM knowledge WHERE base_key='g-mercedes'").fetchone()[0]
    assert "peças Mercedes (as peças da marca) e peças de qualidade equivalente à original" in pec
    assert mer.endswith("Mercedes-Benz, AMG e Smart.")
    import yaml
    from carretos_social.config import ROOT
    seed = " ".join(f["texto"] for f in yaml.safe_load((ROOT / "config" / "conhecimento.yaml").read_text())["fichas"]
                    if f.get("marca") == "geral")
    assert "peças Mercedes (as peças da marca) e peças de qualidade equivalente à original" in seed
    assert "peças originais" not in seed and "qualidade original" not in seed


def test_assistant_warning_speaks_as_each_brand():
    from carretos_social import equipa
    text = "Fale com o assistente no 211 45 46 46"
    assert equipa.apply_rules("fb_auron", text)[2] == [
        "Não mencione assistente nem atendimento 24 horas: fale como o AURON"]
    assert equipa.apply_rules("ig_carretosgroup", text)[2] == [
        "Não mencione assistente nem atendimento 24 horas: fale como a Carretos"]


def test_saved_reply_instructions_get_new_parts_rule(tmp_path, monkeypatch):
    from carretos_social import poucos_canais as pc
    saved = "Texto do David.\\n" + pc.OLD_PARTS_LINE + "\\nOutra regra."
    monkeypatch.setenv("POUCOS_CANAIS_IA_INSTRUCOES", saved)
    assert pc.migrate_parts_rule(root=tmp_path)
    import os
    assert pc.NEW_PARTS_LINE in os.environ["POUCOS_CANAIS_IA_INSTRUCOES"] and "Texto do David." in pc.ai_instructions()
    assert pc.OLD_PARTS_LINE not in (tmp_path / ".env").read_text()
    assert not pc.migrate_parts_rule(root=tmp_path)                         # só uma vez


def test_revision_quote_parts_rule():
    from carretos_social.content import ai
    from carretos_social import poucos_canais as pc
    from carretos_social.content.guard import fix_parts
    for rules in (ai.FIXED_RULES, ai.TEAM_RULES, pc.DEFAULT_AI_INSTRUCTIONS, pc.NEW_PARTS_LINE):
        assert "1.ª escolha são peças de qualidade equivalente à original" in rules.replace("\\\n", "").replace("\n", " ")
    import yaml
    from carretos_social.config import ROOT
    fichas = {f["chave"]: f for f in yaml.safe_load((ROOT / "config" / "conhecimento.yaml").read_text())["fichas"]}
    f = fichas["g-pecas-orcamento"]
    assert f["auto"] and "primeira escolha são peças de qualidade equivalente à original" in f["texto"]
    assert "orçamento de revisão com peças Mercedes" in f["texto"]
    assert fix_parts(f["texto"]) == f["texto"]                           # já fala dos dois tipos: não muda


def test_carretos_tone_speaks_as_the_company():
    """O tom da Carretos Group (seed e o que já está no dashboard) deixa de falar de «assistente 24 horas»."""
    import yaml
    from carretos_social import knowledge
    from carretos_social.config import ROOT
    from carretos_social.db import connect
    seed = yaml.safe_load((ROOT / "config" / "conhecimento.yaml").read_text())
    assert "assistente" not in seed["marcas"]["geral"]["tom"] and "24 horas" not in seed["marcas"]["geral"]["tom"]
    for f in seed["fichas"]:
        if f.get("marca") == "geral" and f.get("estado", "publicavel") == "publicavel":
            assert "assistente" not in f["texto"] and "24 horas" not in f["texto"], f["chave"]
    old = ("Quando falar de revisões, destacar o benefício. A chamada à ação principal é o WhatsApp 211 45 46 46 "
           "(assistente disponível 24 horas que dá o preço\n da revisão, explica o orçamento e os serviços e faz a "
           "marcação); o link de marcação online é a alternativa.")
    with connect() as conn:
        knowledge.ensure_seeded(conn)
        knowledge._set_setting(conn, "tom:geral", old)
        knowledge._set_setting(conn, "tone_updates_done", ["geral-voce"])
        knowledge.apply_tone_updates(conn)
        tom = knowledge._setting(conn, "tom:geral", "")
        assert "assistente" not in tom and "24 horas" not in tom
        assert "fale connosco pelo WhatsApp: dizemos-lhe o preço da revisão" in tom
        assert tom.startswith("Quando falar de revisões") and tom.endswith("o link de marcação online é a alternativa.")
        knowledge._set_setting(conn, "tom:geral", "Tom escrito à mão pelo David.")
        knowledge.apply_tone_updates(conn)                                 # só uma vez: não volta a mexer
        assert knowledge._setting(conn, "tom:geral", "") == "Tom escrito à mão pelo David."


def test_old_parts_ficha_becomes_internal_and_keeps_blocking():
    """Ficha «t-pecas» (13/12/2026): passa de «em desenvolvimento» a «interno», no seed e no dashboard; continua a
    bloquear «peças equivalentes», mas não o nome novo «peças de qualidade equivalente à original»."""
    import yaml
    from carretos_social import knowledge
    from carretos_social.config import ROOT
    from carretos_social.content.guard import found_terms
    from carretos_social.db import connect
    fichas = {f["chave"]: f for f in yaml.safe_load((ROOT / "config" / "conhecimento.yaml").read_text())["fichas"]}
    assert fichas["t-pecas"]["estado"] == "interno" and fichas["t-pecas"]["palavras"] == ["peças equivalentes"]
    old = "Escolha entre peças equivalentes e originais (ainda em desenvolvimento)."
    with connect() as conn:
        knowledge.ensure_seeded(conn)
        if not conn.execute("SELECT 1 FROM knowledge WHERE base_key='t-pecas'").fetchone():
            knowledge._insert(conn, {"brand": "todas", "section": "servicos", "text": old, "base_key": "t-pecas",
                                     "status": "desenvolvimento", "keywords": '["peças equivalentes"]'})
        conn.execute("UPDATE knowledge SET text=?, status='desenvolvimento' WHERE base_key='t-pecas'", (old,))
        knowledge._set_setting(conn, "fact_fixes_done", [])
        knowledge.apply_fact_fixes(conn)
        r = conn.execute("SELECT text, status FROM knowledge WHERE base_key='t-pecas'").fetchone()
    assert r["status"] == "interno" and "peças equivalentes" in r["text"] and "desenvolvimento" not in r["text"]
    assert [t for t, _ in found_terms("ig_carretosgroup", "Temos peças equivalentes.")] == ["peças equivalentes"]
    assert found_terms("ig_carretosgroup", "Temos peças Mercedes e peças de qualidade equivalente à original.") == []


def test_public_comment_prompts_speak_as_the_company():
    """Respostas a comentários públicos (13/12/2026): nunca «assistente»; as mensagens privadas ficam como estavam."""
    import inspect
    from carretos_social.content import ai
    src = inspect.getsource(ai.inbox_reply)
    assert "fale com o assistente" not in src and "o assistente do WhatsApp" not in src
    assert 'fala só como a empresa ("fale connosco pelo WhatsApp")' in src
    assert "Mensagem privada (DM): agradece e encaminha para o WhatsApp" in src
