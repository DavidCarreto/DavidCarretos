"""Fase 2: «Definições» (só o dono) e menu do dia a dia arrumado."""
import re

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

TEAM = ["li_carretosgroup", "ig_carretosgroup", "fb_carretosgroup", "tt_carretosgroup", "yt_carretosgroup",
        "fb_auron", "ig_auron"]
SECOES = ["Contas ligadas", "Pessoas e acessos", "Respostas a comentários e mensagens", "Voz e rosto",
          "Regras de marca", "Avisos e técnico"]
# endereços antigos que têm de continuar a responder ao David (sem 404 nem erro)
OLD = ["/contas", "/equipa", "/mensagens", "/mensagens/poucos-canais", "/mensagens/testes", "/conhecimento", "/rosto",
       "/vozes", "/configurar", "/tarefas", "/configurar/registos", "/configurar/atualizacao", "/verificacao",
       "/manual", "/publicar", "/semana", "/resultados", "/", "/calendario", "/aprovar", "/criar", "/assistente"]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("DASHBOARD_PASSWORD", raising=False)
    for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"):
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


def _filipe():
    from carretos_social.web import users
    uid = users.create("filipe", "Filipe Costa", "senha-filipe-1", email="filipe@exemplo.pt")
    users.set_levels(uid, {a: "criar" for a in TEAM})
    return uid


def test_team_cannot_open_definicoes(client):
    _filipe()
    _login(client, "filipe", "senha-filipe-1")
    r = client.get("/definicoes", follow_redirects=False)
    assert r.status_code in (303, 403)
    if r.status_code == 303:
        assert r.headers["location"] == "/publicar"
    assert "/definicoes" not in client.get("/publicar").text            # nem aparece no menu da equipa


def test_team_admin_who_is_not_owner_cannot_open_definicoes(client):
    from carretos_social.web import users
    uid = _filipe()
    users.set_admin(uid, True)                                        # acesso total, mas não é o dono
    _login(client, "filipe", "senha-filipe-1")
    assert client.get("/definicoes", follow_redirects=False).status_code in (303, 403)


def test_logged_out_goes_to_login(client):
    client.cookies.clear()
    r = client.get("/definicoes", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_owner_sees_six_sections_with_real_state(client):
    _filipe()
    _login(client, "david", "segredo123")
    r = client.get("/definicoes")
    assert r.status_code == 200
    html = r.text
    assert "<h1>Definições</h1>" in html
    assert "Tudo o que se decide uma vez. Nada disto aparece à equipa no dia a dia." in html
    for i, s in enumerate(SECOES, 1):
        assert f"{i}. {s}</h2>" in html
    # estado real: grupos de contas, pessoas da base de dados, regra da mensagem privada, rosto, técnico recolhido
    for t in ("Carretos Group", "AURON", "Contas pessoais e Carreto Clips", "Filipe Costa", "espaço da equipa",
              "espaço do David", "Convidar pessoa", "Mensagem privada (Poucos canais)", "211 45 46 46",
              "Voz do David (ElevenLabs)", "Rosto do David (fal.ai)", "Base de conhecimento", "Telegram do David",
              "<summary>Técnico</summary>", "Configurar (chaves)", "Tarefas", "Registos", "Atualização",
              "Verificação"):
        assert t in html, t
    assert "Não foi possível ler o estado" not in html               # todas as secções leram o sistema
    for href in ("/contas", "/equipa", "/mensagens", "/vozes", "/rosto", "/conhecimento", "/configurar", "/tarefas",
                 "/configurar/registos", "/configurar/atualizacao", "/verificacao"):
        assert f'href="{href}"' in html, href
    assert re.search(r'class="df-st (ok|aviso|off)"', html)


def test_brand_rules_are_all_active():
    from carretos_social.db import connect
    from carretos_social import knowledge
    from carretos_social.web.definicoes import brand_rules
    with connect() as conn:
        knowledge.ensure_seeded(conn)
    rules = brand_rules()
    assert len(rules) == 6
    assert all(ok for _, ok in rules), [n for n, ok in rules if not ok]
    names = " ".join(n for n, _ in rules)
    for t in ("estrela da Mercedes-Benz", "AURON", "211 45 46 46", "«assistente»", "«24h»",
              "peças Mercedes e peças de qualidade equivalente à original", "Mercedes-Benz, AMG e Smart"):
        assert t in names


def test_account_states():
    from carretos_social.config import accounts
    from carretos_social.web.definicoes import account_state
    accs = accounts()
    tt = accs["tt_carretosgroup"]
    li = accs["li_carretosgroup"]
    st, cor = account_state(tt, {}, {})
    assert (st, cor) in (("TikTok · modo rascunho", "ok"), ("por ligar · os posts vão para o telemóvel", "off"),
                         ("por ligar", "off"))
    if tt.status != "por_ligar" and tt.has_credentials:
        assert (st, cor) == ("TikTok · modo rascunho", "ok")
    st, cor = account_state(li, {}, {})
    assert cor in ("aviso", "off", "ok")
    if li.assist_reason and li.status != "por_ligar":
        assert st.startswith("à espera da aprovação do LinkedIn")
    ig = accs["ig_carretosgroup"]
    assert account_state(ig, {"ig_carretosgroup": {"ok": False, "text": "token inválido"}}, {})[1] in ("aviso", "off")


def test_rosto_training_states(monkeypatch):
    from carretos_social.media import fal, rosto
    from carretos_social.web import definicoes
    monkeypatch.setattr(fal, "status", lambda: {"configured": True})
    for status, esperado, cor in (("", "por treinar", "off"), ("a treinar", "a treinar", "aviso"),
                                  ("pronto", "treinado", "ok"), ("erro", "com erro", "aviso")):
        monkeypatch.setattr(rosto, "state", lambda s=status: {"status": s, "error": "falhou", "trained": "2026-12-01"})
        row = next(r for r in definicoes.sec_voz_rosto() if r["nome"].startswith("Rosto"))
        assert (row["estado"], row["cor"]) == (esperado, cor)


def test_old_addresses_still_work(client):
    _login(client, "david", "segredo123")
    for path in OLD:
        r = client.get(path, follow_redirects=False)
        assert r.status_code in (200, 303), (path, r.status_code)
        if r.status_code == 303:
            assert r.headers["location"] not in ("/login",), path


def test_owner_menu_has_only_daily_entries(client):
    _login(client, "david", "segredo123")
    html = client.get("/").text
    header = html.split("</header>")[0]
    tabs = html.split("</header>")[1].split("</nav>")[0]
    for t in ("Visão", "Agenda", "Aprovar", "Criar com IA"):      # Fase 3: o «Assistente» está dentro de «Criar com IA»
        assert t in tabs
    assert "Assistente" not in tabs
    for t in ("Publicar à mão", "Espaço da equipa", "Definições"):
        assert t in header
    assert 'href="/definicoes"' in header
    for gone in ('href="/tarefas"', 'href="/mensagens"', 'href="/equipa"', 'href="/contas"', 'href="/conhecimento"',
                 'href="/rosto"', 'href="/configurar"', "Configurar</a>"):
        assert gone not in header, gone


def test_config_screens_link_back_to_definicoes(client):
    _login(client, "david", "segredo123")
    for path in ("/contas", "/equipa", "/mensagens", "/conhecimento", "/rosto", "/vozes", "/configurar", "/tarefas",
                 "/configurar/registos", "/configurar/atualizacao", "/verificacao", "/mensagens/poucos-canais"):
        assert "‹ Definições</a>" in client.get(path).text, path
    for path in ("/", "/publicar", "/manual", "/definicoes"):
        assert "‹ Definições</a>" not in client.get(path).text, path


def test_team_has_no_back_link(client):
    _filipe()
    _login(client, "filipe", "senha-filipe-1")
    assert "‹ Definições" not in client.get("/mensagens").text


def test_account_states_tiktok_draft_and_linkedin_waiting():
    from types import SimpleNamespace as NS
    from carretos_social.web.definicoes import account_state
    tt = NS(id="tt", status="", platform="tiktok", has_credentials=True, mode="draft", assist_reason="")
    assert account_state(tt, {}, {}) == ("TikTok · modo rascunho", "ok")
    li = NS(id="li", status="", platform="linkedin_org", has_credentials=False, mode="assist",
            assist_reason="O LinkedIn ainda não aprovou…")
    assert account_state(li, {}, {})[0].startswith("à espera da aprovação do LinkedIn")
    ok = NS(id="ig", status="", platform="instagram", has_credentials=True, mode="auto", assist_reason="")
    assert account_state(ok, {}, {}) == ("ligada", "ok")
    assert account_state(ok, {"ig": {"ok": False, "text": "token inválido"}}, {}) == \
        ("com problemas: token inválido", "aviso")
    assert account_state(ok, {}, {"ig": {"until": "2026-12-20", "days": 7}}) == ("renovar até 2026-12-20", "aviso")
    assert account_state(NS(**{**vars(ok), "status": "por_ligar"}), {}, {}) == ("por ligar", "off")


def test_team_failures_amber_unless_everyone_has_telegram(client, monkeypatch):
    from carretos_social.db import connect
    from carretos_social.web import definicoes
    from carretos_social.web import mailer
    monkeypatch.setattr(mailer, "configured", lambda: True)          # mesmo com email configurado
    uid = _filipe()
    row = lambda: next(r for r in definicoes.sec_avisos() if r["nome"] == "Falhas para quem publicou")  # noqa: E731
    r = row()
    assert r["cor"] == "aviso" and r["estado"].startswith("0 de 1 pessoas com o Telegram ligado")
    with connect() as conn:
        conn.execute("UPDATE users SET telegram_chat_id='12345' WHERE id=?", (uid,))
    assert row()["cor"] == "ok"


def test_status_labels_wrap_on_phone():
    from pathlib import Path
    css = Path(__file__).parents[1].joinpath("carretos_social/web/templates/definicoes.html").read_text()
    st = css.split(".df-st{", 1)[1].split("}", 1)[0]
    assert "white-space:normal" in st and "overflow-wrap:anywhere" in st and "min-width:0" in st
    phone = css.split("@media(max-width:640px){", 1)[1]
    assert ".df-st{max-width:100%" in phone
