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


def test_refazer_com_as_mesmas_cenas_e_texto(tmp_path, monkeypatch, capsys):
    """#145: refazer as imagens (mesmas cenas, sem estrela) com as frases alinhadas por cima."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from carretos_social import cli
    from carretos_social.db import connect, get_post
    from carretos_social.media import rosto
    pid, _ = _carousel(tmp_path)
    with connect() as conn:
        row = get_post(conn, pid)
        conn.execute("UPDATE posts SET script=? WHERE id=?", (json.dumps({"slides": ["", "", ""], "framing": "corpo"}), pid))
        at = datetime.fromisoformat(row["created_at"]).astimezone(ZoneInfo("Europe/Lisbon"))
        for i in range(3):
            conn.execute("INSERT INTO fal_costs (at, month, kind, model, usd, ref, note) VALUES (?,?,?,?,?,?,?)",
                         (at.isoformat(timespec="seconds"), at.strftime("%Y-%m"), "carrossel", "m", 0.05,
                          "ig_davidcarreto", f"cena {i} na oficina ao lado de um carro"))
        assert cli._scenes_of(conn, get_post(conn, pid)) == [f"cena {i} na oficina ao lado de um carro" for i in range(3)]
    seen = {}

    def fake_generate(scenes, out_dir, **kw):
        seen.update(scenes=scenes, **kw)
        out_dir.mkdir(parents=True, exist_ok=True)
        return [_img(out_dir / f"r{i}.jpg", (30, 30, 30), (1080, 1350)) for i in range(len(scenes))], [], 0.15
    monkeypatch.setattr(rosto, "generate", fake_generate)
    args = cli.build_parser().parse_args(["rosto-refazer", "--post", str(pid), "--text-style", "sobrio",
                                          "--texts", json.dumps(["Um.", "Dois.", "Três."])])
    args.fn(args)
    out = capsys.readouterr().out
    assert "Criada publicação #" in out and seen["scenes"][0].startswith("cena 0") and seen["framing"] == "corpo"
    new_id = int(out.split("Criada publicação #")[1].split()[0])
    with connect() as conn:
        new = get_post(conn, new_id)
    sc = json.loads(new["script"])
    assert sc["refeito_de"] == pid and sc["slides"] == ["Um.", "Dois.", "Três."] and new["status"] == "draft"
    assert "debadged" in rosto.prompt_for("standing next to a car in a garage")


def test_refazer_so_um_slide_com_cena_nova(tmp_path, monkeypatch, capsys):
    from carretos_social import cli
    from carretos_social.db import connect, get_post, media_paths
    from carretos_social.media import rosto
    pid, paths = _carousel(tmp_path)
    with connect() as conn:
        conn.execute("UPDATE posts SET script=? WHERE id=?", (json.dumps({
            "slides": ["Um.", "Dois.", "Três."], "cenas": ["a", "b with a car", "c"], "framing": "corpo",
            "texto_nas_imagens": {"estilo": ts.resolve(None, "sobrio")}}), pid))
    seen = {}

    def fake_generate(scenes, out_dir, **kw):
        seen["scenes"] = scenes
        out_dir.mkdir(parents=True, exist_ok=True)
        return [_img(out_dir / f"n{i}.jpg", (30, 30, 30)) for i in range(len(scenes))], [], 0.05
    monkeypatch.setattr(rosto, "generate", fake_generate)
    args = cli.build_parser().parse_args(["rosto-refazer", "--post", str(pid), "--only", "2",
                                          "--scene", "empty workshop corridor, no cars"])
    args.fn(args)
    out = capsys.readouterr().out
    new_id = int(out.split("Criada publicação #")[1].split()[0])
    with connect() as conn:
        new = get_post(conn, new_id)
        files = media_paths(conn, json.loads(new["media_ids"]))
    assert seen["scenes"] == ["empty workshop corridor, no cars"]
    assert files[0] == str(paths[0]) and files[2] == str(paths[2]) and files[1] != str(paths[1])
    assert json.loads(new["script"])["cenas"][1] == "empty workshop corridor, no cars"


def test_cena_sem_carros_nao_fala_de_carros(monkeypatch):
    from carretos_social.media import rosto
    monkeypatch.setattr(rosto, "safe_text", lambda: "")
    p = rosto.prompt_for("walking in an empty workshop corridor, no cars")
    assert "debadged" not in p and "car" not in p.split("a portuguese man,")[1].lower() and "empty floor" in p
