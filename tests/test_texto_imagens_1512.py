"""Texto por cima de cada imagem/slide, em todas as contas; tom escuro ou claro (15/12/2026)."""
import json

import numpy as np
import pytest
from PIL import Image

from carretos_social.media import image_text as it
from carretos_social.media import text_styles as ts


def _img(path, color, size=(1080, 1350)):
    Image.new("RGB", size, color).save(path, quality=95)
    return path


def _carousel(tmp_path, account="ig_davidcarreto", colors=((15, 15, 18), (240, 240, 235), (20, 20, 25))):
    from carretos_social.db import add_media, add_post, connect
    paths = [_img(tmp_path / f"s{i}.jpg", c) for i, c in enumerate(colors)]
    with connect() as conn:
        ids = [add_media(conn, "image", str(p)) for p in paths]
        pid = add_post(conn, account_id=account, format="carousel", title="Percurso", caption="Legenda",
                       media_ids=ids, cover_id=ids[0],
                       script=json.dumps({"slides": ["Sem atalhos.", "Só precisão.", "Continue."]}), status="draft")
    return pid, paths


def _text_pixels(path, band=None):
    a = np.asarray(Image.open(path).convert("L")).astype(int)
    return a


def test_cor_adapta_se_ao_fundo(tmp_path):
    style = ts.resolve(None, "sobrio", {"posicao": "meio", "sombra": 0})
    dark = it.render(_img(tmp_path / "d.jpg", (10, 10, 10)), "TEXTO", style, tmp_path / "d_out.jpg")
    light = it.render(_img(tmp_path / "l.jpg", (245, 245, 245)), "TEXTO", style, tmp_path / "l_out.jpg")
    assert _text_pixels(dark).max() > 200                    # letra clara no fundo escuro
    assert _text_pixels(light).min() < 60                     # letra escura no fundo claro
    fixed = ts.resolve(None, "sobrio", {"posicao": "meio", "adaptar": "não", "sombra": 0})
    same = it.render(tmp_path / "l.jpg", "TEXTO", fixed, tmp_path / "l_fixed.jpg")
    assert _text_pixels(same).min() > 150                     # adaptar=não: fica a cor escolhida (clara)


@pytest.mark.parametrize("pos", ["cima", "baixo"])
def test_margens_do_feed_4x5(tmp_path, pos):
    style = ts.resolve(None, "tiktok", {"posicao": pos, "animacao": "nenhuma", "contorno": 0, "sombra": 0})
    out = it.render(_img(tmp_path / "b.jpg", (0, 0, 0)), "TEXTO GRANDE PARA TESTAR AS MARGENS DO FEED " * 2,
                    style, tmp_path / "o.jpg")
    a = _text_pixels(out)
    rows, cols = np.where(a > 80)
    assert rows.min() >= 75 and rows.max() <= 1350 - 75
    assert cols.min() >= 35 and cols.max() <= 1080 - 35


def test_carrossel_existente_rascunho_novo_com_frases(tmp_path):
    from carretos_social.db import connect, get_post, media_paths
    pid, paths = _carousel(tmp_path)
    with connect() as conn:
        res = it.apply(conn, pid, ts.resolve(conn, "caixa"))
        new = get_post(conn, res["post_id"])
        orig = get_post(conn, pid)
        files = media_paths(conn, json.loads(new["media_ids"]))
    assert res["imagens"] == 3 and res["com_texto"] == 3 and new["status"] == "draft" and new["format"] == "carousel"
    assert json.loads(orig["media_ids"]) != json.loads(new["media_ids"]) and new["caption"] == "Legenda"
    assert all(f != str(p) for f, p in zip(files, paths))
    assert json.loads(new["script"])["texto_nas_imagens"]["textos"][2] == "Continue."


def test_textos_dados_e_slide_sem_texto(tmp_path):
    from carretos_social.db import connect, get_post
    pid, paths = _carousel(tmp_path)
    with connect() as conn:
        res = it.apply(conn, pid, ts.resolve(conn, "sobrio"), ["Um", "", "Três"])
        assert res["com_texto"] == 2
        with pytest.raises(it.ImageTextError):
            it.apply(conn, pid, ts.resolve(conn, "sobrio"), ["a", "b", "c", "d"])
        sheet = it.preview(conn, pid, ts.resolve(conn, "palavra"))
        assert sheet.exists()


def test_cli_texto_imagens(tmp_path, capsys):
    from carretos_social import cli
    pid, _ = _carousel(tmp_path)
    args = cli.build_parser().parse_args(["texto-imagens", "--post", str(pid), "--style", "minimal"])
    args.fn(args)
    assert "Criada publicação #" in capsys.readouterr().out


class _Me:
    id = 1
    name = "David"
    is_admin = True

    def can_see(self, _a):
        return True

    can_create = can_approve = can_see


def test_agente_texto_em_imagens_e_feed_no_escuro(tmp_path, monkeypatch):
    from carretos_social.web import assistant as a
    from carretos_social.web import jobs
    pid, _ = _carousel(tmp_path)                    # conta «Escuro premium»
    a._USER.set(_Me())
    queued = []
    monkeypatch.setattr(jobs, "enqueue", lambda kind, args, label="", user_id=None, conn=None: queued.append((kind, args)) or 9)
    call = lambda t, **kw: t.call(kw) if hasattr(t, "call") else t(**kw)   # noqa: E731
    assert "FALTA O ESTILO" in call(a.texto_em_imagens, publicacao=pid, estilo="")
    r = call(a.texto_em_imagens, publicacao=pid, estilo="sobrio")
    assert "Tarefa #9" in r and "3 de 3" in r and queued[-1][0] == "texto-imagens"
    r = call(a.por_texto_em_imagem, publicacao=pid, texto="Olá", como="feed", estilo="caixa", posicao="cima")
    assert queued[-1][0] == "texto-imagens" and "Tarefa #9" in r
    sent = json.loads(queued[-1][1][queued[-1][1].index("--style") + 1])
    assert sent["posicao"] == "cima" and sent["caixa"] is True
    prev = json.loads(call(a.previa_texto_imagens, publicacao=pid, estilo="tiktok"))
    assert prev["previa"].startswith("![") and prev["textos"][0]["texto"] == "Sem atalhos."
    est = json.loads(call(a.estilos_texto, publicacao=pid, texto="Sem atalhos."))
    assert est["imagem"].startswith("![estilos](/texto/previa/estilos_img_")


def test_tom_escuro_ou_claro(tmp_path, monkeypatch):
    from carretos_social import config, style
    from carretos_social.cli import _toned_slide
    from carretos_social.media import rosto
    monkeypatch.setattr(rosto, "safe_text", lambda: "")
    config.account("ig_davidcarreto")
    assert style.DARK_PROMPT in rosto.prompt_for("na oficina")              # escuro por omissão
    assert style.LIGHT_PROMPT in rosto.prompt_for("na oficina", tone="claro")
    config.account("ig_carretosgroup")
    assert style.DARK_PROMPT in rosto.prompt_for("na oficina", tone="escuro")
    src = _img(tmp_path / "foto.jpg", (200, 200, 200), (1200, 1600))
    light = _toned_slide(src, "Frase", tmp_path / "c.jpg", (1080, 1350), "claro", None)
    darkp = _toned_slide(src, "Frase", tmp_path / "e.jpg", (1080, 1350), "escuro", None)
    lum = lambda p: np.asarray(Image.open(p).convert("L")).mean()   # noqa: E731
    assert Image.open(light).size == (1080, 1350) and lum(light) > lum(darkp)
    with_text = _toned_slide(src, "Frase", tmp_path / "t.jpg", (1080, 1350), "claro",
                             ts.resolve(None, "sobrio", {"posicao": "meio"}))
    assert np.asarray(Image.open(with_text).convert("L")).min() < 60    # letra escura (fundo claro)
