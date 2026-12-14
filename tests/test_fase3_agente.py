"""Fase 3 + 4: o agente dentro das janelas de trabalho («Criar com IA» e «Publicar»)."""
import json
from datetime import datetime, timedelta

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

TEAM = ["li_carretosgroup", "ig_carretosgroup", "fb_carretosgroup", "tt_carretosgroup", "yt_carretosgroup",
        "fb_auron", "ig_auron"]
PERSONAL = ["ig_davidcarreto", "fb_davidcarreto", "tt_davidcarreto", "li_davidcarreto", "fb_davidpagina",
            "ig_carretoclips"]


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
    users.set_levels(uid, {a: "criar" for a in TEAM} | {"ig_davidcarreto": "aprovar", "ig_carretoclips": "aprovar"})
    return uid


@pytest.fixture
def image(tmp_path):
    from PIL import Image
    p = tmp_path / "foto.jpg"
    Image.new("RGB", (1080, 1350), (40, 60, 90)).save(p, "JPEG")
    return p


def _lote(client, image, monkeypatch):
    from carretos_social.content import ai
    monkeypatch.setattr(ai, "team_captions", lambda accs, brief, images=None: {
        "legendas": {a.id: {"caption": f"Legenda {a.id}", "hashtags": []} for a in accs}, "logotipos": []})
    r = client.post("/publicar/carregar", files={"ficheiros": ("foto.jpg", image.read_bytes(), "image/jpeg")},
                    data={"descricao": "carro entregue"}, follow_redirects=False)
    return int(r.headers["location"].rsplit("/", 1)[1])


def _job(conn, kind, args, status="done", minutes=5, stage=None, user=1, post_id=None, log="", reason=None,
         ago_hours=0.5):
    start = datetime.now() - timedelta(hours=ago_hours)
    end = start + timedelta(minutes=minutes) if status in ("done", "failed") else None
    return conn.execute("INSERT INTO jobs(kind, args, label, status, created_at, finished_at, created_by, stage, "
                        "post_id, log, reason) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (kind, json.dumps(args), f"{kind} teste", status, start.isoformat(timespec="seconds"),
                         end.isoformat(timespec="seconds") if end else None, user, stage, post_id, log,
                         reason)).lastrowid


# ------------------------------------------------------------------ espaço do David
def test_assistente_redirects_to_criar_com_ia(client):
    _login(client, "david", "segredo123")
    r = client.get("/assistente", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/criar")


def test_owner_menu_has_criar_com_ia_and_no_assistente(client):
    _login(client, "david", "segredo123")
    html = client.get("/").text
    assert 'href="/assistente"' not in html and ">Assistente<" not in html
    assert "Criar com IA" in html and 'href="/criar"' in html


def test_criar_com_ia_has_only_creation_types_and_the_agent(client):
    _login(client, "david", "segredo123")
    html = client.get("/criar").text
    for gone in ("Editar vídeo meu", "Juntar vídeos", "Vídeos + fotos", 'value="editar"', 'value="montagem"',
                 'value="mista"'):
        assert gone not in html
    for kept in ("Vídeo do zero", "Com o meu rosto", "Imagem com frase", "Carrossel de frases", "Só texto"):
        assert kept in html
    assert "<h1>Criar e aprovar</h1>" in html and "✓ Pendentes" in html   # 14/12/2026: criar e aprovar juntos
    assert 'data-tab="agente"' in html and 'id="agbox"' in html and 'id="progresso"' in html


def test_editing_code_and_routes_are_kept(client):
    from carretos_social.web import app as app_mod
    kind, args, _ = app_mod._inner_args("editar", "ig_davidcarreto", "", 30, "", ["/tmp/a.mp4"])
    assert kind == "edit-video"
    paths = {r.path for r in app_mod.app.routes}
    assert {"/montagem/plano/{pid}", "/tarefas", "/criar"} <= paths


def test_agent_chat_keeps_the_old_assistente_history(client):
    from carretos_social.db import connect
    with connect() as conn:
        conn.execute("INSERT INTO chat(role, content, created_at, user_id) VALUES ('user','planeia a semana antiga',"
                     "'2026-12-01T10:00:00',1)")
        conn.execute("INSERT INTO chat(role, content, created_at, user_id, contexto) VALUES "
                     "('user','conversa da equipa','2026-12-01T10:00:00',1,'equipa')")
    _login(client, "david", "segredo123")
    html = client.get("/criar").text
    assert "planeia a semana antiga" in html and "conversa da equipa" not in html


def test_agent_tools_never_approve_or_publish(client):
    from carretos_social.web import agente_equipa, assistant
    names = {t.name for t in assistant.TOOLS}
    team = {t.name for t in agente_equipa.TEAM_TOOLS}
    assert "aprovar" not in names and callable(assistant.aprovar.func)      # a função fica no código
    for n in names | team:
        assert not n.startswith(("aprovar", "publicar"))
    assert team == {"ver_conteudo", "reescrever_legenda", "melhores_horas", "agendar_quando", "criar_com_rosto",
                    "estado_tarefas"}
    assert "NUNCA aprovas nem publicas" in assistant._system(_owner())


def _owner():
    from carretos_social.web import users
    return users.load(1)


def test_rosto_in_form_shows_cost_and_waits_for_yes(client, monkeypatch):
    from carretos_social.db import connect
    from carretos_social.web import assistant
    monkeypatch.setattr(assistant, "rosto_quote", lambda *a, **k: {
        "usd": 1.25, "desc": "vídeo de teste", "spent": 2.0, "cap": 50.0, "label": "Vídeo com o rosto: teste",
        "args": ["--account", "ig_davidcarreto", "--kind", "video", "--topic", "teste"]})
    _login(client, "david", "segredo123")
    data = {"tipo": "rosto", "formato": "video", "contas": "ig_davidcarreto", "tema": "teste", "segundos": "20"}
    r = client.post("/criar", data=data, follow_redirects=False)
    assert r.status_code == 200 and "Custo estimado: 1.25 USD" in r.text and "Sim, criar" in r.text
    with connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
    r = client.post("/criar", data=data | {"confirmado": "1"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/criar")
    with connect() as conn:
        assert conn.execute("SELECT kind FROM jobs").fetchone()["kind"] == "rosto-criar"


# ------------------------------------------------------------------ cartão de progresso
def test_estimate_uses_history_median_and_first_time_default():
    from carretos_social import progress
    from carretos_social.db import connect
    args = ["--account", "ig_davidcarreto", "--topic", "x"]
    with connect() as conn:
        secs, first = progress.estimate(conn, "create-video", args)
        assert first and secs == progress.DEFAULT_MIN["create-video"] * 60
        for m in (4, 6, 10):
            _job(conn, "create-video", args, minutes=m)
        _job(conn, "create-video", args, status="failed", minutes=90)         # as que falharam não contam
        _job(conn, "rosto-criar", ["--account", "ig_davidcarreto", "--kind", "imagem"], minutes=1)
        secs, first = progress.estimate(conn, "create-video", args)
        assert not first and secs == 6 * 60
        # «multi» conta como o comando de dentro; o rosto em vídeo não usa o tempo das imagens
        secs, first = progress.estimate(conn, "multi", ["--accounts", "a,b", "--", "create-video", *args])
        assert secs == 6 * 60
        secs, first = progress.estimate(conn, "rosto-criar", ["--account", "ig_davidcarreto", "--kind", "video"])
        assert first and secs == progress.DEFAULT_MIN["rosto-criar:video"] * 60


def test_stage_only_moves_forward(monkeypatch):
    from carretos_social import progress
    from carretos_social.db import connect
    args = ["--account", "ig_davidcarreto", "--kind", "video"]
    with connect() as conn:
        jid = _job(conn, "rosto-criar", args, status="running")
    monkeypatch.setenv("CARRETOS_JOB_ID", str(jid))
    monkeypatch.setenv("CARRETOS_JOB_KIND", "rosto-criar")
    monkeypatch.setenv("CARRETOS_JOB_ARGS", json.dumps(args))
    monkeypatch.setattr(progress, "_current", None)
    progress.stage("voz")
    progress.stage("rosto")
    progress.stage("voz")                    # o vídeo volta à voz no plano seguinte: o cartão não recua
    with connect() as conn:
        assert conn.execute("SELECT stage FROM jobs WHERE id=?", (jid,)).fetchone()["stage"] == "rosto"


def test_card_shows_stages_time_end_and_failure(client):
    from carretos_social.db import add_media, add_post, connect
    with connect() as conn:
        args = ["--account", "ig_davidcarreto", "--topic", "x"]
        for m in (4, 6, 8):
            _job(conn, "create-video", args, minutes=m, ago_hours=30)       # histórico (fora das últimas horas)
        run = _job(conn, "create-video", args, status="running", stage="voz", ago_hours=0.05)
        mid = add_media(conn, "image", "/tmp/nao-existe.jpg")
        pid = add_post(conn, account_id="ig_davidcarreto", format="image", media_ids=[mid], cover_id=mid,
                       status="draft", caption="x")
        done = _job(conn, "image", ["quote", "--account", "ig_davidcarreto", "--text", "x"], post_id=pid,
                    stage="pronto", minutes=1)
        bad = _job(conn, "rosto-criar", ["--account", "ig_davidcarreto", "--kind", "video"], status="failed",
                   stage="rosto", log="Custo estimado: 1.40 USD (x)", reason="O fal.ai recusou a imagem de referência.")
        _job(conn, "sync", [], status="running")                                # não é criação: sem cartão
    _login(client, "david", "segredo123")
    cards = {c["id"]: c for c in client.get("/progresso").json()["cartoes"]}
    assert set(cards) == {run, done, bad}
    c = cards[run]
    assert [s["nome"] for s in c["etapas"]] == ["Guião", "Voz", "Montagem", "Pronto"]
    assert c["etapa"] == 1 and c["estimado"] == 6 * 60 and not c["primeira_vez"]
    assert 0 < c["decorrido"] < c["estimado"] and c["restante"] > 0
    c = cards[done]
    assert c["etapa"] == len(c["etapas"]) - 1 and c["pre"]["url"] == f"/media/{mid}"
    assert c["abrir"] == f"/post/{pid}" and c["aprovar"] and c["outra"].endswith(f"/{done}/outra")
    c = cards[bad]
    assert c["falhou_em"] == "Rosto (fal.ai)" and "recusou" in c["porque"]
    assert "1.40 USD" in c["outra_aviso"]


def test_card_survives_leaving_the_page(client):
    """O cartão vem da base de dados: ao voltar à página continua lá."""
    from carretos_social.db import connect
    with connect() as conn:
        jid = _job(conn, "carrossel-tema", ["--account", "ig_davidcarreto", "--topic", "x"], status="queued")
    _login(client, "david", "segredo123")
    client.get("/")
    ids = [c["id"] for c in client.get("/progresso").json()["cartoes"]]
    assert jid in ids
    c = client.get("/progresso").json()["cartoes"][0]
    assert c["primeira_vez"] and "primeira vez: cerca de 2 min" in c["estimado_txt"]


def test_outra_versao_requeues_without_schedule(client):
    from carretos_social.db import connect
    with connect() as conn:
        jid = _job(conn, "create-video", ["--account", "ig_davidcarreto", "--topic", "x", "--schedule",
                                          "2026-12-20T10:00"])
    _login(client, "david", "segredo123")
    r = client.post(f"/criar/tarefa/{jid}/outra", follow_redirects=False)
    assert r.status_code == 303
    with connect() as conn:
        row = conn.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT 1").fetchone()
    assert row["id"] != jid and "--schedule" not in json.loads(row["args"]) and "outra versão" in row["label"]


# ------------------------------------------------------------------ espaço da equipa
def test_team_agent_only_sees_team_accounts(client, image, monkeypatch):
    from carretos_social.web import agente_equipa as team, assistant, users
    uid = _filipe()
    for who in (users.load(uid), users.load(1)):                   # nem o David, no Publicar, vê as pessoais
        prompt = team.system(who, None)
        for a in PERSONAL:
            assert a not in prompt
        assert "ig_carretosgroup" in prompt and "ig_auron" in prompt
    assistant._USER.set(users.load(uid))
    assert "não é uma conta da equipa" in team.criar_com_rosto.call({"conta": "ig_davidcarreto", "tipo": "imagem"})
    assert "não está entre as suas contas" in team.melhores_horas.call({"conta": "ig_carretoclips"})


def test_team_agent_fills_quando_and_captions_but_never_publishes(client, image, monkeypatch):
    from carretos_social import equipa
    from carretos_social.content import ai
    from carretos_social.db import connect
    from carretos_social.web import agente_equipa as team, assistant
    _filipe()
    _login(client, "filipe", "senha-filipe-1")
    lid = _lote(client, image, monkeypatch)
    page = client.get(f"/publicar/{lid}").text
    assert "✦ Agente" in page and 'id="pa"' in page and "Fechar" in page
    monkeypatch.setattr(ai, "team_rewrite_brand", lambda accs, base, action="", request="", brief="": {
        "geral": "Nova legenda. Ligue 211454646", "legendas": {a.id: f"Nova {a.id} 211454646" for a in accs}})

    def fake_reply(message, user, contexto="", lote_id=None):         # o modelo pede as ferramentas
        assert contexto == "equipa" and lote_id == lid
        assistant._USER.set(user)
        team.LOTE.set(lote_id)
        team.reescrever_legenda.call({"marca": "carretos", "pedido": "mais curta"})
        team.agendar_quando.call({})
        return "Feito: legenda e horas no ecrã. Falta carregar em «Publicar em todas»."
    monkeypatch.setattr(assistant, "reply", fake_reply)
    r = client.post(f"/publicar/{lid}/agente", data={"mensagem": "agenda assim"}).json()
    m = r["mudancas"]
    assert "211 45 46 46" in m["legendas"]["ig_carretosgroup"]                # regras da marca aplicadas
    assert "ig_auron" not in m["legendas"]                                      # só a marca pedida
    assert m["quando"] and all(v for v in m["quando"].values())
    with connect() as conn:
        lote = equipa.get_lote(conn, lid)
        assert lote["status"] == "aberto"                                       # nada foi publicado
        assert conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM jobs WHERE kind='publicar-lote'").fetchone()[0] == 0
    assert lote["contas"]["ig_carretosgroup"]["quando"] == m["quando"]["ig_carretosgroup"]


def test_team_agent_best_hours_warns_on_thin_history(client, image, monkeypatch):
    from carretos_social.web import agente_equipa as team, assistant, users
    uid = _filipe()
    assistant._USER.set(users.load(uid))
    team.LOTE.set(None)
    out = json.loads(team.melhores_horas.call({"conta": "ig_carretosgroup"}))
    assert out[0]["conta"] == "ig_carretosgroup" and out[0]["proxima_sugerida"]
    assert "Histórico fraco" in out[0]["aviso"] and "hora habitual" in out[0]["porque"]


def test_team_face_creation_shows_cost_and_goes_to_publicar(client, monkeypatch):
    from carretos_social.db import connect
    from carretos_social.web import agente_equipa as team, assistant, users
    uid = _filipe()
    assistant._USER.set(users.load(uid))
    seen = {}

    def quote(conta, tipo, tema="", segundos=20, slides=6, modo="", frase="", explicit=False, *a, **k):
        seen["explicit"] = explicit
        return {"usd": 0.9, "desc": "teste", "spent": 1.0, "cap": 50.0, "label": "Imagem com o rosto: x",
                "args": ["--account", conta, "--kind", tipo, "--topic", "x", "--explicit"]}
    monkeypatch.setattr(assistant, "rosto_quote", quote)
    txt = team.criar_com_rosto.call({"conta": "ig_carretosgroup", "tipo": "imagem", "tema": "x"})
    assert "Custo estimado: 0.90 USD" in txt and "sim" in txt
    with connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
    txt = team.criar_com_rosto.call({"conta": "ig_carretosgroup", "tipo": "imagem", "tema": "x", "confirmado": True})
    assert "Publicar" in txt and seen["explicit"] is True
    with connect() as conn:
        args = json.loads(conn.execute("SELECT args FROM jobs").fetchone()["args"])
    assert "--para-equipa" in args


def test_team_progress_only_shows_team_creations(client):
    from carretos_social.db import connect
    from carretos_social.web import users
    uid = _filipe()
    with connect() as conn:
        mine = _job(conn, "rosto-criar", ["--account", "ig_carretosgroup", "--kind", "imagem", "--para-equipa"],
                    status="done", user=uid, log="Pronto no Publicar: conteúdo #7 (…)")
        _job(conn, "rosto-criar", ["--account", "ig_davidcarreto", "--kind", "imagem"], status="done", user=1)
    _login(client, "filipe", "senha-filipe-1")
    cards = client.get("/progresso?onde=publicar").json()["cartoes"]
    assert [c["id"] for c in cards] == [mine] and cards[0]["abrir"] == "/publicar/7" and not cards[0]["aprovar"]
    assert users.load(uid).team_mode


def test_team_creation_lands_in_publicar_not_in_para_aprovar(client, image, monkeypatch):
    from carretos_social import cli, equipa
    from carretos_social.db import add_media, add_post, connect
    uid = _filipe()
    with connect() as conn:
        mid = add_media(conn, "image", str(image))
        pid = add_post(conn, account_id="ig_carretosgroup", format="image", media_ids=[mid], cover_id=mid,
                       status="draft", caption="x")
    monkeypatch.setenv("CARRETOS_USER_ID", str(uid))
    cli._to_team_publish(pid, "o David na oficina")
    with connect() as conn:
        assert conn.execute("SELECT status FROM posts WHERE id=?", (pid,)).fetchone()["status"] == "equipa"
        lote = equipa.open_lote(conn, uid)
    assert lote["ficheiros"] == [str(image)] and lote["descricao"] == "o David na oficina"
    assert lote["contas"]["ig_carretosgroup"]["marcada"] and lote["contas"]["ig_carretosgroup"]["sugerida"]
    assert not set(lote["contas"]) & set(PERSONAL)
    _login(client, "david", "segredo123")
    assert "o David na oficina" not in client.get("/aprovar").text


# ── correções: voz do David por defeito na equipa, tabelas do agente, caixa no telemóvel ──

def test_team_account_without_voice_uses_david_voice_by_default():
    from carretos_social.config import accounts
    from carretos_social.media import rosto
    accs = accounts()
    for aid in ("ig_carretosgroup", "fb_auron"):
        assert accs[aid].narrator == "generica"
        assert rosto.team_default_voice(accs[aid])
        assert rosto.face_account(accs[aid]).narrator == rosto.david_voice() == "david_elevenlabs"
    for aid in PERSONAL:                                   # contas pessoais: nada muda
        if aid in accs:
            assert not rosto.team_default_voice(accs[aid])
            assert rosto.face_account(accs[aid]) is accs[aid]


def test_team_face_quote_uses_david_voice_and_still_shows_cost(monkeypatch):
    from carretos_social.media import fal, fal_video, rosto, voice
    from carretos_social.web import assistant
    monkeypatch.setattr(fal, "configured", lambda: True)
    monkeypatch.setattr(fal, "check_budget", lambda usd: None)
    monkeypatch.setattr(fal, "status", lambda: {"spent": 0, "cap": 50})
    monkeypatch.setattr(rosto, "ready", lambda: True)
    monkeypatch.setattr(voice, "narrator", lambda name, test=False: {"engine": "elevenlabs" if name ==
                                                                     "david_elevenlabs" else "piper"})
    q = assistant.rosto_quote("ig_carretosgroup", "video", "revisão de inverno", 20, modo="narracao", explicit=True)
    assert q["usd"] > 0 and "voz do David" in q["desc"]
    q = assistant.rosto_quote("ig_davidcarreto", "video", "revisão de inverno", 20, modo="narracao")
    assert "voz do David (ElevenLabs), por defeito" not in q["desc"]
    assert fal_video  # o custo vem da estimativa normal


def test_agent_renders_markdown_tables():
    from pathlib import Path
    js = (Path(__file__).parents[1] / "carretos_social/web/static/agente.js").read_text(encoding="utf-8")
    assert "<table>" in js and "isSep" in js and "render" in js
    css = (Path(__file__).parents[1] / "carretos_social/web/static/style.css").read_text(encoding="utf-8")
    assert ".ag-tbl" in css and "overflow-wrap:break-word" in css
    assert "stack" in js and ".ag-tbl.stack" in css and "data-h" in js   # não cabe: fichas empilhadas


def test_phone_agent_box_fits_above_bottom_bar(client):
    page = client.get("/criar").text
    assert "function fit()" in page and "nav.tabs" in page


def test_agent_never_shows_internal_account_ids_and_keeps_default_voice_note(client, monkeypatch):
    from types import SimpleNamespace
    from carretos_social.web import assistant, users
    monkeypatch.setenv("SOCIAL_ANTHROPIC_API_KEY", "teste")
    seen = {}

    class FakeRunner:
        def __init__(self, **kw):
            seen.update(kw)

        def __iter__(self):
            assistant._note(f"Voz: {assistant.VOZ_DEFEITO}.")     # como faz criar_com_rosto numa conta da equipa
            yield SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(
                type="text", text="| Conta | Hora |\n|---|---|\n| ig_davidcarreto | 19:30 |\n| `li_carretosgroup` | 12:15 |")])

    fake = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(tool_runner=lambda **kw: FakeRunner(**kw))))
    monkeypatch.setattr(assistant.anthropic, "Anthropic", lambda api_key: fake)
    me = users.load(1)
    out = assistant.reply("melhores horas?", me)
    assert "ig_davidcarreto" not in out and "li_carretosgroup" not in out
    assert "David Carreto (Instagram pessoal)" in out and "Carretos Group (LinkedIn empresa)" in out
    assert out.rstrip().endswith("Voz: voz do David (ElevenLabs), por defeito nesta conta.")
    assert "Nunca escrevas ids internos" in seen["system"] and "no máximo 3 colunas" in seen["system"]
    assert "ig_davidcarreto" not in assistant.history(me)[-1]["content"]


def test_phone_agent_help_text_is_short():
    from pathlib import Path
    page = (Path(__file__).parents[1] / "carretos_social/web/templates/create.html").read_text(encoding="utf-8")
    assert 'placeholder="Escreve ou fala…"' in page and "toca no 🎤 para falar" not in page
