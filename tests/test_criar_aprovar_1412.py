"""Criar e aprovar na mesma janela + hora sugerida pelo público (14/12/2026)."""
import json

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("DASHBOARD_PASSWORD", raising=False)
    monkeypatch.setenv("SETUP_CODE", "codigo-teste")
    monkeypatch.setenv("DICTATION_PRELOAD", "0")
    import carretos_social.web.app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "ROOT", tmp_path)
    monkeypatch.setattr(app_mod.jobs, "start_worker", lambda: None)
    c = TestClient(app_mod.app)
    c.post("/configurar", data={"codigo": "codigo-teste", "admin_password": "segredo123", "admin_email": "d@e.pt"})
    c.post("/login", data={"username": "david", "password": "segredo123"})
    return c


def _story(tmp_path, when=None):
    from PIL import Image
    from carretos_social.db import add_media, add_post, connect
    f = tmp_path / "s.jpg"
    Image.new("RGB", (1080, 1920), (10, 10, 10)).save(f)
    with connect() as conn:
        mid = add_media(conn, "image", str(f))
        return add_post(conn, account_id="ig_davidcarreto", format="story", caption="", media_ids=[mid],
                        title="Story: teste", status="draft", scheduled_at=when,
                        script=json.dumps({"story": {"texto": "Teste?"}}))


def test_online_followers_passam_para_hora_de_lisboa():
    from carretos_social.analytics.audience import parse_online
    payload = {"data": [{"name": "online_followers", "values": [
        {"value": {"11": 100, "12": 50}, "end_time": "2026-12-10T08:00:00+0000"}]}]}
    out = parse_online(payload)
    assert out == {19: 100.0, 20: 50.0}          # 11h no Pacífico (inverno) = 19h em Lisboa


def test_hora_sugerida_usa_seguidores_online_e_diz_porque(tmp_path):
    from carretos_social.analytics.audience import ranked_hours, save
    from carretos_social.content.planner import slot_reason
    from carretos_social.db import connect
    with connect() as conn:
        save(conn, "ig_davidcarreto", {19: 300.0, 21: 250.0, 9: 40.0, 3: 900.0})
        r = ranked_hours(conn, "ig_davidcarreto")
        assert [x["hora"] for x in r][:2] == ["19:00", "21:00"]        # madrugada (03h) fica de fora
        assert r[0]["porque"] == "seguidores mais ativos"
        assert slot_reason(conn, "ig_davidcarreto", "2026-12-20T19:00:00+00:00") == "seguidores mais ativos"
        # a Página da mesma marca usa os seguidores online do Instagram
        assert ranked_hours(conn, "fb_davidpagina")[0]["hora"] == "19:00"


def test_stories_nao_ocupam_as_horas_do_feed(tmp_path):
    from carretos_social.content.planner import next_free_slot
    from carretos_social.db import add_post, connect
    with connect() as conn:
        feed = next_free_slot(conn, "ig_davidcarreto")
        add_post(conn, account_id="ig_davidcarreto", format="story", status="draft", scheduled_at=feed)
        assert next_free_slot(conn, "ig_davidcarreto") == feed            # a story não tirou a hora ao feed
        assert next_free_slot(conn, "ig_davidcarreto", story=True) != feed  # e a próxima story vai para outra


def test_cartao_aprova_na_mesma_janela_com_hora_sugerida(client, tmp_path):
    pid = _story(tmp_path)
    from carretos_social.db import connect
    from carretos_social.web.agente_routes import approve_panel
    with connect() as conn:
        panel = approve_panel(conn, pid)
    assert panel["quando"] and panel["quando_porque"].startswith("hora sugerida") and panel["sem_musica"]
    r = client.post(f"/criar/aprovar/{pid}", data={}).json()            # sem data: diz o que falta
    assert not r["ok"] and "sem data" in r["msg"]
    r = client.post(f"/criar/aprovar/{pid}", data={"quando": panel["quando"]}).json()
    assert r["ok"] and r["msg"].startswith("✓ Aprovada")
    with connect() as conn:
        row = conn.execute("SELECT status, scheduled_at FROM posts WHERE id=?", (pid,)).fetchone()
        assert row["status"] == "approved" and row["scheduled_at"][:16] == panel["quando"]
        assert approve_panel(conn, pid)["ja"].startswith("✓ Aprovada")


def test_menu_criar_e_aprovar_com_pendentes(client, tmp_path):
    _story(tmp_path)
    html = client.get("/criar").text
    tabs = html.split("</header>")[1].split("</nav>")[0]
    assert "Criar e aprovar" in tabs and 'class="badge">1<' in tabs and ">Aprovar</a>" not in tabs
    assert "✓ Pendentes (1)" in html
    page = client.get("/aprovar").text
    assert "✓ Pendentes (1)" in page and 'name="quando"' in page


def test_pendentes_traz_a_hora_ja_preenchida(client, tmp_path):
    pid = _story(tmp_path)
    page = client.get("/aprovar").text
    card = page.split(f"#{pid}")[1]
    import re
    m = re.search(r'name="quando" value="([0-9T:\-]{16})"', card)
    assert m, "a hora sugerida devia vir no campo"


def test_pedir_legenda_a_ia_ja_nao_falha(monkeypatch):
    """14/12/2026: havia duas funções _ai_caption e a 2.ª apagava a 1.ª («takes 1 positional argument but 3 were
    given»). A legenda pela IA chama a função certa; a etiqueta «Conteúdo gerado com IA» tem nome próprio."""
    import inspect
    from carretos_social import cli
    assert list(inspect.signature(cli._ai_caption).parameters) == ["acc", "fmt", "brief"]
    assert cli._with_ai_label("Olá").endswith("Conteúdo gerado com IA")
    src = inspect.getsource(cli)
    assert src.count("def _ai_caption(") == 1
    from carretos_social.db import add_post, connect
    with connect() as conn:
        pid = add_post(conn, account_id="ig_carretosgroup", format="image", title="Travões", hook="Sinais",
                       status="draft")
    monkeypatch.setattr(cli, "_ai_caption", lambda acc, fmt, brief: ("Legenda nova", ["#mercedes"]))
    a = cli.build_parser().parse_args(["legenda-ia", str(pid)])
    a.fn(a)
    with connect() as conn:
        assert conn.execute("SELECT caption FROM posts WHERE id=?", (pid,)).fetchone()["caption"].startswith("Legenda nova")


def test_publicar_agora_no_cartao_e_em_pendentes(client, tmp_path):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from carretos_social.db import connect
    from carretos_social.scheduler import due_posts
    pid = _story(tmp_path, when="2030-01-01T18:00:00+00:00")
    r = client.post(f"/criar/aprovar/{pid}", data={"agora": "1"}).json()
    assert r["ok"] and "publicar já" in r["msg"]
    with connect() as conn:
        row = conn.execute("SELECT status, scheduled_at FROM posts WHERE id=?", (pid,)).fetchone()
        assert row["status"] == "approved" and row["scheduled_at"][:4] != "2030"
        assert pid in [p["id"] for p in due_posts(conn, datetime.now(ZoneInfo("Europe/Lisbon")).replace(second=59))]
    pid2 = _story(tmp_path, when="2030-01-01T18:00:00+00:00")
    assert "⚡ Publicar agora" in client.get("/aprovar").text
    r = client.post(f"/post/{pid2}", data={"action": "aprovar_agora"}, follow_redirects=False)
    assert r.status_code == 303
    with connect() as conn:
        row = conn.execute("SELECT status, scheduled_at FROM posts WHERE id=?", (pid2,)).fetchone()
        assert row["status"] == "approved" and row["scheduled_at"][:4] != "2030"
