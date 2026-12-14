"""Stories com texto (14/12/2026): 9:16 com zonas seguras (250 px em cima, 340 px em baixo), estilo «Escuro
premium» com texto só nas stories, publicação pela API da Meta e o formulário «Criar» que já não cria rascunhos
a partir de um pedido ditado ao agente."""
import json
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

TEXTO = ("Queres saber como se ganham muitos cabelos brancos, se arranjam duas hérnias e se consegue ficar uma "
         "semana em casa?")


def _foto(path, size=(1080, 1350), cor=(60, 60, 62)):
    im = Image.new("RGB", size, cor)
    ImageDraw.Draw(im).ellipse((300, 300, 780, 900), fill=(120, 120, 124))
    im.save(path)
    return path


def _max_lum(img, y0, y1):
    return img.convert("L").crop((0, y0, img.width, y1)).getextrema()[1]


@pytest.mark.parametrize("pos", ["cima", "meio", "baixo"])
def test_story_escura_9x16_texto_fora_das_zonas_tapadas(tmp_path, pos):
    from carretos_social.config import account
    from carretos_social.media import story
    account("ig_davidcarreto")                        # «Escuro premium»
    out = story.render(TEXTO, tmp_path / "s.jpg", position=pos)
    img = Image.open(out)
    assert img.size == (1080, 1920)
    assert _max_lum(img, 0, story.SAFE_TOP) < 150       # sem texto (branco) nos 250 px de cima
    assert _max_lum(img, 1920 - story.SAFE_BOTTOM, 1920) < 150   # nem nos 340 px de baixo
    assert _max_lum(img, story.SAFE_TOP, 1920 - story.SAFE_BOTTOM) > 200  # o texto existe e lê-se
    assert story.SAFE_BOTTOM == 340 and story.SAFE_TOP == 250


def test_story_com_foto_4x5_nao_corta_e_outra_conta_usa_a_identidade(tmp_path):
    from carretos_social.config import account
    from carretos_social.media import story
    account("ig_carretosgroup")
    out = story.render(TEXTO, tmp_path / "s.jpg", photo=_foto(tmp_path / "f.jpg"), position="cima")
    assert Image.open(out).size == (1080, 1920)


def test_feed_com_texto_recusado_no_estilo_escuro_e_aceite_noutras(tmp_path):
    from carretos_social.config import account
    from carretos_social.media import story
    foto = _foto(tmp_path / "f.jpg")
    account("ig_davidcarreto")
    with pytest.raises(story.StoryError):
        story.render_feed(TEXTO, foto, tmp_path / "x.jpg")
    account("ig_carretosgroup")
    assert Image.open(story.render_feed(TEXTO, foto, tmp_path / "y.jpg")).size == (1080, 1350)


def test_formato_story_so_no_instagram_e_paginas():
    from carretos_social.media.formats import check, kind_of, kinds_for
    assert kind_of("story") == "story"
    assert "story" in kinds_for("instagram") and "story" in kinds_for("facebook_page")
    assert "story" not in kinds_for("tiktok") and "story" not in kinds_for("facebook_profile")
    assert check("tiktok", "story", []).problems


def test_cli_story_cria_rascunho_sem_legenda_e_sem_data(tmp_path):
    from carretos_social import cli
    from carretos_social.db import connect, get_post, media_paths
    from carretos_social.scheduler import all_problems
    args = cli.build_parser().parse_args(["story", "--account", "ig_davidcarreto", "--text", TEXTO,
                                          "--position", "baixo"])
    args.fn(args)
    with connect() as conn:
        row = conn.execute("SELECT * FROM posts ORDER BY id DESC LIMIT 1").fetchone()
        assert row["format"] == "story" and row["status"] == "draft" and not row["scheduled_at"]
        assert row["caption"] == ""
        extra = json.loads(row["script"])
        assert extra["story"]["texto"] == TEXTO and extra["story"]["posicao"] == "baixo"
        path = media_paths(conn, json.loads(row["media_ids"]))[0]
        assert Image.open(path).size == (1080, 1920)
        conn.execute("UPDATE posts SET scheduled_at='2026-12-20T20:00:00+00:00' WHERE id=?", (row["id"],))
        probs = all_problems(conn, get_post(conn, row["id"]))
    assert "sem legenda" not in probs and not [p for p in probs if p.startswith("formato")], probs


def test_cli_story_com_imagem_de_publicacao_existente(tmp_path):
    from carretos_social import cli
    from carretos_social.db import add_media, add_post, connect
    foto = _foto(tmp_path / "r.jpg")
    with connect() as conn:
        mid = add_media(conn, "image", str(foto))
        src = add_post(conn, account_id="ig_davidcarreto", format="image", media_ids=[mid], caption="x",
                       script=json.dumps({"ai_generated": True}), status="draft")
    args = cli.build_parser().parse_args(["story", "--account", "ig_davidcarreto", "--text", "Pergunta?",
                                          "--post", str(src)])
    args.fn(args)
    with connect() as conn:
        row = conn.execute("SELECT * FROM posts ORDER BY id DESC LIMIT 1").fetchone()
        orig = conn.execute("SELECT media_ids FROM posts WHERE id=?", (src,)).fetchone()
    extra = json.loads(row["script"])
    assert row["id"] != src and extra["story"]["fundo"] == f"publicação #{src}" and extra["ai_generated"]
    assert json.loads(orig["media_ids"]) == [mid]                  # a publicação original não muda


def test_cli_story_recusa_tiktok():
    from carretos_social import cli
    args = cli.build_parser().parse_args(["story", "--account", "tt_carretosgroup", "--text", "Olá"])
    with pytest.raises(SystemExit):
        args.fn(args)


def test_publicadores_meta_stories(monkeypatch, tmp_path):
    from carretos_social.publishers import facebook, instagram
    from carretos_social.publishers.base import PublishRequest
    calls = []

    class R:
        def __init__(self, d):
            self.d = d

        def json(self):
            return self.d

    def fake(method, url, **kw):
        calls.append((method, url, kw.get("data") or kw.get("params")))
        if url.endswith("/media"):
            return R({"id": "C1"})
        if url.endswith("/media_publish"):
            return R({"id": "M1"})
        if url.endswith("/photos"):
            return R({"id": "P1"})
        if url.endswith("/photo_stories"):
            return R({"post_id": "S1", "success": True})
        return R({"status_code": "FINISHED", "permalink": "https://instagram.com/stories/x"})

    acc = SimpleNamespace(id="ig", secret=lambda k: {"access_token_env": "t", "user_id_env": "u",
                                                     "page_id_env": "pg"}[k])
    img = _foto(tmp_path / "s.jpg", (1080, 1920))
    monkeypatch.setattr(instagram, "request", fake)
    monkeypatch.setattr(instagram, "public_url", lambda p: "https://x/s.jpg")
    res = instagram.InstagramPublisher().publish(PublishRequest(account=acc, format="story", caption="",
                                                                media=[str(img)]))
    ig_media = [c for c in calls if c[1].endswith("/media")][0][2]
    assert ig_media["media_type"] == "STORIES" and "caption" not in ig_media and res.remote_id == "M1"
    calls.clear()
    monkeypatch.setattr(facebook, "request", fake)
    res = facebook.FacebookPagePublisher().publish(PublishRequest(account=acc, format="story", caption="",
                                                                  media=[str(img)]))
    assert [c for c in calls if c[1].endswith("/photos")][0][2]["published"] == "false"
    assert [c for c in calls if c[1].endswith("/photo_stories")][0][2]["photo_id"] == "P1"
    assert res.remote_id == "S1"


def test_pedido_ao_agente_no_formulario_e_detetado():
    pytest.importorskip("fastapi")
    from carretos_social.web.app import looks_like_agent_request as pedido
    assert pedido("Olha, quero que tu cries uma imagem para stories.")
    assert pedido("Podes fazer um vídeo de 30 s sobre disciplina?")
    assert not pedido("Uma lição sobre falhar e voltar a tentar")
    assert not pedido("A consistência vence o talento.\nNão vendemos peças. Vendemos confiança.")
    assert not pedido(TEXTO)


def test_formulario_criar_nao_cria_com_pedido_ao_agente(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    monkeypatch.delenv("DASHBOARD_PASSWORD", raising=False)
    monkeypatch.setenv("SETUP_CODE", "codigo-teste")
    monkeypatch.setenv("DICTATION_PRELOAD", "0")
    import carretos_social.web.app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "ROOT", tmp_path)
    monkeypatch.setattr(app_mod.jobs, "start_worker", lambda: None)
    queued = []
    monkeypatch.setattr(app_mod.jobs, "enqueue", lambda *a, **k: queued.append(a) or 1)
    c = TestClient(app_mod.app)
    c.post("/configurar", data={"codigo": "codigo-teste", "admin_password": "segredo123", "admin_email": "d@e.pt"})
    c.post("/login", data={"username": "david", "password": "segredo123"})
    form = {"tipo": "zero", "contas": ["ig_davidcarreto", "fb_davidpagina"],
            "tema": "Olha, quero que tu cries uma imagem para stories.", "segundos": "35"}
    r = c.post("/criar", data=form, follow_redirects=False)
    assert r.status_code == 200 and "Isto parece um pedido para o agente" in r.text and not queued
    assert "Enviar ao agente" in r.text and 'name="pedido_ok"' in r.text
    r = c.post("/criar", data={**form, "pedido_ok": "1"}, follow_redirects=False)
    assert r.status_code == 303 and queued                         # «Criar mesmo assim»: cria


def test_capa_do_reel_dentro_da_area_3x4(tmp_path):
    """Capa 1080×1920: título e logótipo dentro de 1012×1350 ao centro (o que a grelha do perfil mostra)."""
    from carretos_social.config import account
    from carretos_social.media import image_gen
    account("ig_carretosgroup")
    assert image_gen._cover_safe_box(1080, 1920) == (34, 285, 1046, 1635)
    preto = tmp_path / "p.jpg"
    Image.new("RGB", (1080, 1920), (0, 0, 0)).save(preto)
    out = image_gen.cover(preto, "Três sinais de que a caixa automática está a pedir revisão", tmp_path / "c.jpg",
                          subtitle="Mercedes-Benz · 7G-Tronic e 9G-Tronic")
    img = Image.open(out)
    assert _max_lum(img, 0, 280) < 60 and _max_lum(img, 1640, 1920) < 60     # nada fora da área 3:4


def test_story_de_video_aceite_e_publicada(monkeypatch, tmp_path):
    from carretos_social.media.formats import spec_for
    from carretos_social.publishers import facebook, instagram
    from carretos_social.publishers.base import PublishRequest
    assert spec_for("instagram", "story")["seconds"] == (1, 60)
    calls = []

    class R:
        def __init__(self, d):
            self.d = d

        def json(self):
            return self.d

    def fake(method, url, **kw):
        calls.append((url, kw.get("data")))
        if url.endswith("/media"):
            return R({"id": "C1"})
        if url.endswith("/media_publish"):
            return R({"id": "M1"})
        if url.endswith("/video_stories"):
            return R({"video_id": "V1"} if (kw.get("data") or {}).get("upload_phase") == "start" else
                     {"post_id": "S2", "success": True})
        return R({"status_code": "FINISHED"})

    acc = SimpleNamespace(id="x", secret=lambda k: {"access_token_env": "t", "user_id_env": "u", "page_id_env": "pg"}[k])
    v = tmp_path / "s.mp4"
    v.write_bytes(b"video")
    monkeypatch.setattr(instagram, "request", fake)
    monkeypatch.setattr(instagram, "public_url", lambda p: "https://x/s.mp4")
    instagram.InstagramPublisher().publish(PublishRequest(account=acc, format="story", caption="", media=[str(v)]))
    assert [d for u, d in calls if u.endswith("/media")][0]["video_url"] == "https://x/s.mp4"
    monkeypatch.setattr(facebook, "request", fake)
    res = facebook.FacebookPagePublisher().publish(PublishRequest(account=acc, format="story", caption="",
                                                                  media=[str(v)]))
    assert res.remote_id == "S2"


def test_para_aprovar_mostra_story_e_descarregar(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    monkeypatch.delenv("DASHBOARD_PASSWORD", raising=False)
    monkeypatch.setenv("SETUP_CODE", "codigo-teste")
    monkeypatch.setenv("DICTATION_PRELOAD", "0")
    import carretos_social.web.app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "ROOT", tmp_path)
    monkeypatch.setattr(app_mod.jobs, "start_worker", lambda: None)
    from carretos_social.db import add_media, add_post, connect
    img = _foto(tmp_path / "s.jpg", (1080, 1920))
    with connect() as conn:
        mid = add_media(conn, "image", str(img))
        pid = add_post(conn, account_id="ig_davidcarreto", format="story", caption="", media_ids=[mid],
                       title="Story: pergunta", status="draft")
    c = TestClient(app_mod.app)
    c.post("/configurar", data={"codigo": "codigo-teste", "admin_password": "segredo123", "admin_email": "d@e.pt"})
    c.post("/login", data={"username": "david", "password": "segredo123"})
    page = c.get("/aprovar").text
    assert "Story 9:16" in page and f'href="/media/{mid}" download' in page
    assert "Descarregar a story" in c.get(f"/post/{pid}").text


# ------------------------------------------------------------------ música (14/12/2026)
def _faixa(tmp_path, monkeypatch):
    """Biblioteca com uma faixa curta (tom de 20 s) para não gerar as faixas «Impacto»."""
    import subprocess
    from carretos_social.media import music_library as ml
    f = tmp_path / "faixa.m4a"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=20",
                    "-c:a", "aac", str(f)], check=True)
    t = {"id": "faixa1", "file": str(f), "title": "Faixa de teste", "category": "impacto", "analysed": True,
         "beats": [0.5, 1.0], "bpm": 120.0, "duration": 20.0, "drop": 6.0, "energy_start": 0.5}
    monkeypatch.setattr(ml, "all_tracks", lambda: [t])
    monkeypatch.setattr(ml, "ensure_impact", lambda *a, **k: [t])
    return t


def test_story_com_musica_e_video_9x16(tmp_path, monkeypatch):
    from carretos_social import cli
    from carretos_social.db import connect, media_paths
    from carretos_social.media.video_editor import probe
    _faixa(tmp_path, monkeypatch)
    args = cli.build_parser().parse_args(["story", "--account", "ig_davidcarreto", "--text", TEXTO,
                                          "--music", "faixa1", "--seconds", "10"])
    args.fn(args)
    with connect() as conn:
        row = conn.execute("SELECT * FROM posts ORDER BY id DESC LIMIT 1").fetchone()
        path = media_paths(conn, json.loads(row["media_ids"]))[0]
    info = probe(path)
    assert path.endswith(".mp4") and (info.width, info.height) == (1080, 1920) and info.has_audio
    assert 9.5 <= info.duration <= 10.5 and row["cover_id"]
    assert json.loads(row["script"])["story"]["musica"]["id"] == "faixa1"


def test_sem_musica_pergunta_ao_aprovar_e_junta_musica(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from carretos_social import cli
    from carretos_social.db import connect, get_post, media_paths
    from carretos_social.post_music import without_music
    _faixa(tmp_path, monkeypatch)
    monkeypatch.delenv("DASHBOARD_PASSWORD", raising=False)
    monkeypatch.setenv("SETUP_CODE", "codigo-teste")
    monkeypatch.setenv("DICTATION_PRELOAD", "0")
    import carretos_social.web.app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "ROOT", tmp_path)
    monkeypatch.setattr(app_mod.jobs, "start_worker", lambda: None)
    queued = []
    monkeypatch.setattr(app_mod.jobs, "enqueue", lambda kind, args, *a, **k: queued.append((kind, args)) or 1)
    args = cli.build_parser().parse_args(["story", "--account", "ig_davidcarreto", "--text", "Pergunta?",
                                          "--schedule", "2026-12-20T20:00"])
    args.fn(args)
    with connect() as conn:
        pid = conn.execute("SELECT id FROM posts ORDER BY id DESC LIMIT 1").fetchone()["id"]
        assert without_music(conn, get_post(conn, pid))
    c = TestClient(app_mod.app)
    c.post("/configurar", data={"codigo": "codigo-teste", "admin_password": "segredo123", "admin_email": "d@e.pt"})
    c.post("/login", data={"username": "david", "password": "segredo123"})
    page = c.get("/aprovar").text
    assert 'name="musica"' in page and "Faixa de teste" in page and "Vai sem música. Aprovar assim?" in page
    r = c.post(f"/post/{pid}", data={"action": "aprovar", "musica": "faixa1", "musica_segundos": "10"},
               follow_redirects=False)
    assert r.status_code == 303 and queued[-1][0] == "musica-post" and "--approve" in queued[-1][1]
    with connect() as conn:
        assert get_post(conn, pid)["status"] == "draft"          # só aprova depois de juntar a música
    a2 = cli.build_parser().parse_args([queued[-1][0], *queued[-1][1]])
    a2.fn(a2)
    with connect() as conn:
        row = get_post(conn, pid)
        assert row["status"] == "approved", row["error"]
        assert media_paths(conn, json.loads(row["media_ids"]))[0].endswith(".mp4")
        assert not without_music(conn, row)


def test_criar_video_com_musica_escolhida_no_formulario(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    _faixa(tmp_path, monkeypatch)
    monkeypatch.delenv("DASHBOARD_PASSWORD", raising=False)
    monkeypatch.setenv("SETUP_CODE", "codigo-teste")
    monkeypatch.setenv("DICTATION_PRELOAD", "0")
    import carretos_social.web.app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "ROOT", tmp_path)
    monkeypatch.setattr(app_mod.jobs, "start_worker", lambda: None)
    queued = []
    monkeypatch.setattr(app_mod.jobs, "enqueue", lambda kind, args, *a, **k: queued.append((kind, args)) or 1)
    c = TestClient(app_mod.app)
    c.post("/configurar", data={"codigo": "codigo-teste", "admin_password": "segredo123", "admin_email": "d@e.pt"})
    c.post("/login", data={"username": "david", "password": "segredo123"})
    assert "Faixa de teste" in c.get("/criar").text
    c.post("/criar", data={"tipo": "zero", "contas": ["ig_carretosgroup"], "tema": "Disciplina na oficina",
                           "segundos": "30", "musica": "faixa1"}, follow_redirects=False)
    assert queued and "--music" in queued[-1][1] and "faixa1" in queued[-1][1]


def test_agente_lista_musicas_e_valida_a_escolha(monkeypatch, tmp_path):
    _faixa(tmp_path, monkeypatch)
    from carretos_social.web import assistant as a
    opts = json.loads(a.listar_musicas.call({"categoria": "impacto"}) if hasattr(a.listar_musicas, "call")
                      else a.listar_musicas("impacto"))
    assert opts[0]["id"] == "faixa1" and opts[0]["ouvir"] == "/musica/ouvir/faixa1"
    assert a._music_ok("faixa1") is None and a._music_ok("impacto") is None and a._music_ok("nenhuma") is None
    assert "Não encontrei" in a._music_ok("nao-existe")


def test_ouvir_toca_o_trecho_da_story(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from carretos_social.media.video_editor import probe
    _faixa(tmp_path, monkeypatch)
    monkeypatch.delenv("DASHBOARD_PASSWORD", raising=False)
    monkeypatch.setenv("SETUP_CODE", "codigo-teste")
    monkeypatch.setenv("DICTATION_PRELOAD", "0")
    import carretos_social.config as cfg
    import carretos_social.web.app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "ROOT", tmp_path)
    monkeypatch.setattr(app_mod.jobs, "start_worker", lambda: None)
    c = TestClient(app_mod.app)
    c.post("/configurar", data={"codigo": "codigo-teste", "admin_password": "segredo123", "admin_email": "d@e.pt"})
    c.post("/login", data={"username": "david", "password": "segredo123"})
    r = c.get("/musica/ouvir/faixa1?segundos=10")
    assert r.status_code == 200 and r.headers["content-type"].startswith("audio/mpeg")
    f = tmp_path / "t.mp3"
    f.write_bytes(r.content)
    assert 9.5 <= probe(f, allow_audio_only=True).duration <= 10.6
    page = c.get("/criar").text
    assert 'class="musica-audio"' in page and "musica_sel.js" in page
