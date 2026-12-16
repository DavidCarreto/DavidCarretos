"""Estilo «Escuro premium» do Instagram pessoal @davidcarretos (08/12/2026): só ig_davidcarreto e a Página do David;
imagens escuras e limpas (4:5, sem texto), capa do reel = fotograma escuro sem título, legendas curtas, grelha
alternada com pré-visualização na Agenda, aviso nas colaborações. A Carretos Group fica como estava."""
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageStat

from tests.test_users import _login, _setup_admin, client  # noqa: F401  (fixture)


def _ff(*a):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *a], check=True)


def _photo(path: Path, kind: str) -> Path:
    """Fotografias de teste coloridas e claras (o estilo tem de as escurecer e tirar a cor)."""
    im = Image.new("RGB", (1600, 1200), {"carro": (40, 90, 200), "retrato": (220, 180, 150),
                                         "oficina": (230, 200, 40)}[kind])
    d = ImageDraw.Draw(im)
    d.rectangle((420, 300, 1180, 900), fill=(200, 30, 30))
    d.ellipse((620, 420, 980, 780), fill=(250, 250, 250))
    im.save(path, quality=92)
    return path


def _has_text_like_overlay(path: Path) -> bool:
    """A imagem do estilo é a foto tratada: sem texto/grafismo novo (sem dourado, sem barra de destaque)."""
    im = Image.open(path).convert("RGB")
    a = np.asarray(im).astype(int)
    gold = (a[..., 0] > 170) & (a[..., 1] > 140) & (a[..., 2] < 90)
    return gold.mean() > 0.001


@pytest.fixture
def uploads(tmp_data):
    d = tmp_data / "uploads" / "20261208_100000"
    d.mkdir(parents=True)
    return d


def _last_post(conn, acc):
    return conn.execute("SELECT * FROM posts WHERE account_id=? ORDER BY id DESC LIMIT 1", (acc,)).fetchone()


# ------------------------------------------------------------------ só nas contas certas
def test_style_only_on_david_instagram_and_page():
    from carretos_social import style
    from carretos_social.config import accounts
    # 16/12/2026: o TikTok pessoal entrou na regra das contas pessoais
    assert set(style.dark_accounts()) == {"ig_davidcarreto", "fb_davidpagina", "tt_davidcarreto"}
    for other in ("ig_carretosgroup", "fb_carretosgroup", "ig_carretoclips", "fb_carretoclips", "fb_davidcarreto"):
        assert other in accounts() and not style.is_dark(other)
    auron = [a for a, o in accounts().items() if o.group == "auron"]
    assert auron and not any(style.is_dark(a) for a in auron)


# ------------------------------------------------------------------ T1: 3 rascunhos (carro, retrato, oficina)
def test_t1_three_dark_drafts_45_no_text_short_captions(uploads):
    from carretos_social import cli, style
    from carretos_social.db import connect, get_post, media_paths
    frases = {"carro": "Sem atalhos. Só precisão. 🔧🚗 Preço especial esta semana! #Mercedes #AMG #Oficina #Continue",
              "retrato": "Comecei com uma chave na mão. Hoje, com uma equipa. E continuo a aprender todos os dias, "
                         "com cada carro e cada cliente que entra pela porta da oficina.",
              "oficina": "Segunda-feira. Mangas arregaçadas."}
    ids = []
    for kind, text in frases.items():
        photo = _photo(uploads / f"{kind}.jpg", kind)
        cli.main(["image", "quote", "--account", "ig_davidcarreto", "--text", text, "--photo", str(photo)])
        with connect() as conn:
            ids.append(_last_post(conn, "ig_davidcarreto")["id"])
    assert len(set(ids)) == 3
    with connect() as conn:
        for pid in ids:
            r = get_post(conn, pid)
            assert r["status"] == "draft" and r["scheduled_at"] is None          # rascunho sem data
            path = Path(media_paths(conn, json.loads(r["media_ids"]))[0])
            im = Image.open(path)
            assert im.size == (1080, 1350)                                       # 4:5
            assert 30 <= style.luminance(im) <= 100                             # escura mas legível
            assert style.saturation(im) < 30                                     # preto, cinzento, prata
            assert not _has_text_like_overlay(path)                              # sem texto/assinatura dourada
            tags = json.loads(r["hashtags"] or "[]")
            body = r["caption"]
            assert len(body) <= 150 and len(body.splitlines()) <= 2
            assert len(tags) <= 3 and "#" not in body
            assert style.caption_issues(body, tags) == []
    with connect() as conn:
        first = get_post(conn, ids[0])
    assert "Preço" not in first["caption"] and "#Continue" in json.loads(first["hashtags"])
    assert len(style.EMOJI.findall(first["caption"])) <= 1


def test_too_dark_photo_is_rejected(uploads, capsys):
    from carretos_social import cli
    p = uploads / "escura.jpg"
    Image.fromarray((np.random.rand(600, 480, 3) * 10).astype("uint8")).save(p)
    with pytest.raises(SystemExit):
        cli.main(["image", "quote", "--account", "ig_davidcarreto", "--text", "Teste", "--photo", str(p)])
    cap = capsys.readouterr()
    assert "demasiado escura" in cap.out + cap.err


def test_dark_photo_is_lifted_not_rejected():
    from carretos_social import style
    np.random.seed(3)
    a = np.clip(np.random.normal(20, 16, (600, 480, 3)), 0, 255).astype("uint8")
    a[200:420, 150:330] = np.clip(a[200:420, 150:330].astype(int) + 110, 0, 255)     # tema iluminado
    out = style.prepare(Image.fromarray(a))
    assert style.luminance(out) >= style.settings()["target_min"] - 2


def test_text_only_image_needs_a_photo(capsys, monkeypatch):
    from carretos_social import cli
    from carretos_social.media import stock
    monkeypatch.setattr(stock, "find_visual", lambda *a, **k: None)
    with pytest.raises(SystemExit):
        cli.main(["image", "quote", "--account", "ig_davidcarreto", "--text", "Ninguém chega longe sozinho."])
    cap = capsys.readouterr()
    assert "não usa imagens só com texto" in cap.out + cap.err


# ------------------------------------------------------------------ legendas
def test_fit_caption_rules():
    from carretos_social import style
    cap, tags = style.fit_caption("Ninguém chega longe sozinho. 💪🔥🚀 Marca já a tua revisão com 20% de desconto! "
                                  "Obrigado equipa.\nTerceira linha a mais. #equipa #oficina #mercedes #amg",
                                  ["#Continue"])
    assert cap.splitlines()[0] == "Ninguém chega longe sozinho."
    assert len(style.EMOJI.findall(cap)) <= 1
    assert "desconto" not in cap and len(cap.splitlines()) <= 2 and len(cap) <= 150
    assert len(tags) == 3 and "#Continue" in tags
    # [PREENCHER] nunca se apaga; a etiqueta de IA fica no fim
    cap, _ = style.fit_caption("Em [PREENCHER: confirmar «Leiria»] o trabalho começa cedo.\n\nConteúdo gerado com IA")
    assert "[PREENCHER" in cap and cap.endswith("Conteúdo gerado com IA")
    long = "Palavra " * 40
    cap, _ = style.fit_caption(long)
    assert len(cap) <= 150 and cap.endswith("…")
    assert style.CAPTION_MODELS[0] == "Sem atalhos. Só precisão."


def test_ai_prompt_has_rules_only_for_dark_accounts():
    from carretos_social.config import account
    from carretos_social.content.ai import _account_line
    line = _account_line(account("ig_davidcarreto"))
    assert "Escuro premium" in line and "150 caracteres" in line and "Sem atalhos. Só precisão." in line
    assert "Escuro premium" not in _account_line(account("ig_davidcarreto"), captions=False)
    assert "Escuro premium" not in _account_line(account("ig_carretosgroup"))


def test_face_prompt_dark_only_on_style_account():
    from carretos_social.config import account
    from carretos_social.media import rosto
    account("ig_davidcarreto")
    assert "low key lighting" in rosto.prompt_for("in the workshop")
    account("fb_davidcarreto")
    assert "low key lighting" not in rosto.prompt_for("in the workshop")


# ------------------------------------------------------------------ T2: reel com capa escura sem título
def test_t2_reel_cover_is_dark_frame_without_title(uploads):
    from carretos_social import cli, style
    from carretos_social.db import connect, media_paths
    clip = uploads / "reel.mp4"
    _ff("-f", "lavfi", "-i", "testsrc2=size=360x640:rate=30:duration=6", "-f", "lavfi", "-i",
        "sine=frequency=440:duration=6", "-c:v", "libx264", "-c:a", "aac", "-shortest", str(clip))
    cli.main(["edit-video", str(clip), "--account", "ig_davidcarreto", "--seconds", "45", "--no-ai", "--no-music",
              "--no-subs", "--hook", "VÊ ISTO AGORA"])
    with connect() as conn:
        r = _last_post(conn, "ig_davidcarreto")
        cover = Path(media_paths(conn, [r["cover_id"]])[0])
        video = Path(media_paths(conn, json.loads(r["media_ids"]))[0])
    im = Image.open(cover)
    assert im.size == (1080, 1920)
    assert 30 <= style.luminance(im) <= 100 and style.saturation(im) < 30
    assert not _has_text_like_overlay(cover)                                     # sem título nem barra dourada
    frames = style.sample_frames(video, 3)
    assert frames and all(style.saturation(f) < 35 for f in frames)              # vídeo com o mesmo tratamento
    w, h = frames[0].size
    assert abs(h / w - 16 / 9) < 0.02                                            # 9:16
    assert r["scheduled_at"] is None


# ------------------------------------------------------------------ T3: grelha na Agenda
def test_t3_grid_preview_next3_and_last9(client):  # noqa: F811
    from carretos_social import style
    from carretos_social.db import add_media, add_post, connect, upsert_metric
    _setup_admin(client)
    _login(client, "david", "segredo123")
    with connect() as conn:
        for i in range(10):
            upsert_metric(conn, account_id="ig_davidcarreto", remote_id=f"r{i}", published_at=f"2026-11-{10 + i}T12:00",
                          format="image", caption=f"antiga {i}", thumb=f"https://cdn.exemplo/{i}.jpg")
        img = Path(conn.execute("SELECT 1").fetchone() and "/tmp") / "g.jpg"
        Image.new("RGB", (1080, 1350), (20, 20, 22)).save(img)
        mid = add_media(conn, "image", str(img))
        nxt = [add_post(conn, account_id="ig_davidcarreto", format="image", caption=f"próxima {i}", media_ids=[mid],
                        status="draft", scheduled_at=f"2026-12-{10 + i}T12:30:00+00:00") for i in range(4)]
        add_post(conn, account_id="ig_carretosgroup", format="image", caption="da CG", status="draft",
                 scheduled_at="2026-12-09T12:00:00+00:00")
        g = style.grid_preview(conn, "ig_davidcarreto")
    assert len(g["last"]) == 9 and g["last"][0]["thumb"].endswith("/9.jpg")     # as 9 mais recentes
    assert [x["post_id"] for x in g["next"]] == list(reversed(nxt[:3]))         # as 3 próximas (a 1.ª à direita)
    html = client.get("/calendario?mes=2026-12").text
    assert "Grelha @" in html and html.count('class="gcell prox') == 3 and html.count("cdn.exemplo/") == 9
    page = client.get(f"/post/{nxt[0]}").text
    assert "Pré-visualização da grelha" in page and 'gcell prox atual' in page


def test_planner_alternates_grid_themes():
    from datetime import date
    from carretos_social import style
    from carretos_social.content.planner import build_plan
    from carretos_social.db import connect
    with connect() as conn:
        plan = build_plan(conn, date(2026, 12, 14), 14, ["ig_davidcarreto", "ig_carretosgroup"])
        rows = conn.execute("SELECT account_id, script FROM posts ORDER BY scheduled_at").fetchall()
    dav = [style.grid_of(r["script"]) for r in rows if r["account_id"] == "ig_davidcarreto"]
    assert dav[:6] == style.GRID_SEQUENCE and len(dav) >= 6
    assert all(not style.grid_of(r["script"]) for r in rows if r["account_id"] == "ig_carretosgroup")
    assert plan


# ------------------------------------------------------------------ T4: a Carretos Group não muda
def test_t4_carretos_group_keeps_current_style(uploads):
    from carretos_social import cli, style
    from carretos_social.db import connect, media_paths
    long = ("Na Carretos Group cada carro é tratado com o máximo cuidado. Diagnóstico completo, peças certas e uma "
            "equipa dedicada. Marca já a tua revisão! 🔧🚗✨ #carretos #mercedes #oficina #leiria #revisao")
    cli.main(["image", "quote", "--account", "ig_carretosgroup", "--text", long])
    with connect() as conn:
        r = _last_post(conn, "ig_carretosgroup")
        path = Path(media_paths(conn, json.loads(r["media_ids"]))[0])
    assert r["caption"] == long                                                   # legenda intacta
    im = Image.open(path).convert("RGB")
    assert im.size == (1080, 1350)
    # continua a ser a «Imagem com frase» da marca: texto branco grande por cima (não é uma foto escura limpa)
    a = np.asarray(im).astype(int)
    assert ((a[..., 0] > 240) & (a[..., 1] > 240) & (a[..., 2] > 240)).mean() > 0.01
    assert not style.is_dark("ig_carretosgroup")


def test_multi_splits_style_accounts():
    from carretos_social.multi import groups_of
    groups = groups_of(["fb_davidcarreto", "ig_davidcarreto", "fb_davidpagina", "ig_carretosgroup"])
    assert ["ig_davidcarreto", "fb_davidpagina"] in groups and ["fb_davidcarreto"] in groups


# ------------------------------------------------------------------ colaboração
def test_collaboration_warns_when_image_not_dark(client, tmp_data):  # noqa: F811
    from carretos_social.db import add_media, add_post, connect, get_post
    _setup_admin(client)
    _login(client, "david", "segredo123")
    poster = tmp_data / "cartaz.jpg"
    Image.new("RGB", (1080, 1080), (240, 200, 30)).save(poster)
    with connect() as conn:
        mid = add_media(conn, "image", str(poster))
        pid = add_post(conn, account_id="ig_carretosgroup", format="image", caption="Promo", media_ids=[mid],
                       status="draft")
    page = client.get(f"/post/{pid}").text
    assert "Convidar @" in page
    client.post(f"/post/{pid}/colaborador", data={"convidar": "1"}, follow_redirects=False)
    with connect() as conn:
        extra = json.loads(get_post(conn, pid)["script"])
        assert extra["colaboradores"] and get_post(conn, pid)["status"] == "draft"    # nada aprovado
    page = client.get(f"/post/{pid}").text
    assert "não segue o estilo «Escuro premium»" in page and "imagem clara" in page and "cores saturadas" in page


def test_instagram_publisher_sends_collaborators(monkeypatch):
    from carretos_social.config import account
    from carretos_social.publishers import instagram as ig
    from carretos_social.publishers.base import PublishRequest
    sent = []

    class R:
        def __init__(self, d):
            self.d = d

        def json(self):
            return self.d

    def fake(method, url, **kw):
        sent.append((url, kw.get("data") or kw.get("params")))
        if url.endswith("/media"):
            return R({"id": "c1"})
        if url.endswith("/media_publish"):
            return R({"id": "m1"})
        if "fields" in (kw.get("params") or {}) and kw["params"]["fields"] == "status_code,status":
            return R({"status_code": "FINISHED"})
        return R({"permalink": "https://instagram.com/p/x"})
    monkeypatch.setattr(ig, "request", fake)
    monkeypatch.setattr(ig, "public_url", lambda p: "https://exemplo/img.jpg")
    acc = account("ig_carretosgroup")
    monkeypatch.setattr(type(acc), "secret", lambda self, k: "x")
    ig.InstagramPublisher().publish(PublishRequest(account=acc, format="image", caption="c", media=["/x.jpg"],
                                                   collaborators=["davidcarretos"]))
    container = next(d for u, d in sent if u.endswith("/media"))
    assert json.loads(container["collaborators"]) == ["davidcarretos"]
