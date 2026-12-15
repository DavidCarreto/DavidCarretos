"""Texto por cima e legendas num vídeo que já existe; estilos à escolha do David (15/12/2026)."""
import json
import subprocess

import pytest

from carretos_social.media import text_styles as ts


def _video(tmp_path, name="v.mp4", seconds=6, size="1080x1920"):
    out = tmp_path / name
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=black:s={size}:r=30:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=330:duration={seconds}", "-c:v", "libx264",
                    "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(out)], check=True)
    return out


def _post(tmp_path, account="ig_carretosgroup", script=None, **kw):
    from carretos_social.db import add_media, add_post, connect
    v = _video(tmp_path, **kw)
    with connect() as conn:
        mid = add_media(conn, "video", str(v), None, {"account": account})
        pid = add_post(conn, account_id=account, format="reel", title="Vídeo teste", caption="Legenda original",
                       media_ids=[mid], script=json.dumps(script or {}), status="rejected")
    return pid, v


def _rows_with_light(jpg, threshold=80):
    from PIL import Image
    import numpy as np
    a = np.asarray(Image.open(jpg).convert("L"))
    return np.where(a.max(axis=1) > threshold)[0]


class _Me:
    id = 1
    name = "David"
    is_admin = True

    def can_see(self, _a):
        return True

    can_create = can_approve = can_see


# ------------------------------------------------------------------ estilos
def test_estilos_prontos_ajustes_e_erros():
    assert {"sobrio", "palavra", "caixa", "tiktok", "minimal"} <= set(ts.PRESETS)
    s = ts.resolve(None, "tiktok", {"cor": "amarelo", "posicao": "cima", "linhas": 5})
    assert s["cor"] == "#FFD400" and s["posicao"] == "cima" and s["linhas"] == 2 and s["fonte"] == "anton"
    assert ts.resolve(None, "Com caixa de fundo")["caixa"] is True
    with pytest.raises(ts.StyleError):
        ts.resolve(None, "")                                     # nunca aplica um estilo sozinho
    with pytest.raises(ts.StyleError):
        ts.resolve(None, "sobrio", {"cor": "cor-de-burro"})
    assert "MAIÚSCULAS" in ts.describe(ts.PRESETS["palavra"])


def test_guardar_estilo_e_preferido_por_conta():
    from carretos_social.db import connect
    with connect() as conn:
        s = ts.save(conn, "Meu estilo Reels", ts.resolve(conn, "palavra", {"destaque": "#D4AF37"}))
        assert ts.resolve(conn, "meu estilo reels")["destaque"] == "#D4AF37"
        ts.set_preferred(conn, "ig_davidcarreto", s["nome"])
        assert ts.preferred(conn, "ig_davidcarreto") == "Meu estilo Reels"
        assert any(c["tipo"] == "guardado" for c in ts.catalogue(conn))


@pytest.mark.parametrize("pos", ["cima", "baixo"])
def test_zonas_livres_9x16(tmp_path, pos):
    v = _video(tmp_path, seconds=3)
    style = ts.resolve(None, "tiktok", {"posicao": pos, "tamanho": "enorme", "palavras": 2, "linhas": 2})
    text = "TEXTO MUITO GRANDE EM VÁRIAS LINHAS PARA TESTAR AS MARGENS DO ECRÃ"
    jpg = ts.preview_frame(v, ts.overlay_ass(style, text, 1080, 1920, 0, 3), 1.0)
    rows = _rows_with_light(jpg)
    assert len(rows) and rows.min() >= 250 and rows.max() <= 1920 - 340


# ------------------------------------------------------------------ ferramenta 1: texto por cima
def test_texto_por_cima_cria_rascunho_novo_com_som(tmp_path):
    from carretos_social.db import connect, get_post, media_paths
    from carretos_social.media import video_text as vt
    from carretos_social.media.video_editor import probe
    pid, src = _post(tmp_path)
    with connect() as conn:
        res = vt.overlay(conn, pid, "Como é que vai estar o tempo amanhã?", ts.resolve(conn, "sobrio"), 1, 4)
        new = get_post(conn, res["post_id"])
        orig = get_post(conn, pid)
        path = media_paths(conn, json.loads(new["media_ids"]))[0]
    assert res["post_id"] != pid and new["status"] == "draft" and new["scheduled_at"] is None
    assert orig["status"] == "rejected" and json.loads(orig["media_ids"]) != json.loads(new["media_ids"])
    assert new["caption"] == "Legenda original"
    info = probe(path)
    assert info.has_audio and abs(info.duration - probe(src).duration) < 0.2
    sc = json.loads(new["script"])
    assert sc["origem"] == pid and sc["texto_por_cima"]["inicio"] == 1 and sc["texto_por_cima"]["fim"] == 4
    with connect() as conn, pytest.raises(vt.VideoTextError):
        vt.overlay(conn, pid, "x", ts.resolve(None, "sobrio"), 2, 99)


def test_texto_so_entre_os_segundos(tmp_path):
    from carretos_social.db import connect
    from carretos_social.media import video_text as vt
    pid, _src = _post(tmp_path)
    style = ts.resolve(None, "caixa", {"caixa_cor": "#FFFFFF", "caixa_opacidade": 100, "animacao": "nenhuma"})
    with connect() as conn:
        _row, _mid, src = vt.post_video(conn, pid)
    ass = ts.overlay_ass(style, "Só aqui", 1080, 1920, 2, 4)
    assert len(_rows_with_light(ts.preview_frame(src, ass, 3.0))) > 0
    assert len(_rows_with_light(ts.preview_frame(src, ass, 5.0))) == 0


def test_cli_texto_video(tmp_path, capsys):
    from carretos_social import cli
    pid, _ = _post(tmp_path)
    args = cli.build_parser().parse_args(["texto-video", "--post", str(pid), "--text", "Olá", "--style", "minimal"])
    args.fn(args)
    assert "Criada publicação #" in capsys.readouterr().out


# ------------------------------------------------------------------ ferramenta 2: legendas
def test_alinhamento_com_o_guiao():
    from carretos_social.media import video_text as vt
    heard = [{"start": 0.0, "end": 0.4, "word": "a"}, {"start": 0.4, "end": 0.9, "word": "mercedes"},
             {"start": 1.0, "end": 1.5, "word": "precisa"}, {"start": 1.5, "end": 1.9, "word": "de"},
             {"start": 2.0, "end": 2.6, "word": "revizão"}]
    out, used = vt.align_to_script(heard, "A Mercedes precisa de revisão.")
    assert used and [w["word"] for w in out] == ["A", "Mercedes", "precisa", "de", "revisão."]
    assert out[4]["start"] == pytest.approx(2.0) and out[4]["end"] == pytest.approx(2.6)
    out2, used2 = vt.align_to_script(heard, "texto completamente diferente sem nada a ver")
    assert not used2 and out2 == heard


def _fake_transcriber(_path):
    return [{"start": 0.5, "end": 2.4, "text": "olá eu sou o david",
             "words": [{"start": 0.5, "end": 0.8, "word": "olá"}, {"start": 0.9, "end": 1.1, "word": "eu"},
                       {"start": 1.1, "end": 1.4, "word": "sou"}, {"start": 1.4, "end": 1.6, "word": "o"},
                       {"start": 1.6, "end": 2.4, "word": "david."}]},
            {"start": 3.4, "end": 5.0, "text": "faço revisões mercedes",
             "words": [{"start": 3.4, "end": 3.9, "word": "faço"}, {"start": 3.9, "end": 4.5, "word": "revisões"},
                       {"start": 4.5, "end": 5.0, "word": "mercedes"}]}]


def test_legendas_preparar_corrigir_e_gravar(tmp_path):
    from carretos_social.db import connect, get_post, media_paths
    from carretos_social.media import video_text as vt
    from carretos_social.media.video_editor import probe
    pid, _ = _post(tmp_path)
    with connect() as conn:
        d = vt.prepare(conn, pid, transcriber=_fake_transcriber)
        assert d["fonte"] == "transcrição" and len(d["frases"]) == 2
        d = vt.correct(conn, pid, [{"n": 1, "texto": "Olá, eu sou o David Carreto."}, {"n": 2, "texto": "Faço revisões Mercedes-Benz."}])
        assert d["frases"][0]["texto"].endswith("Carreto.") and d["frases"][0]["corrigida"]
        assert d["frases"][1]["palavras"][2]["start"] == pytest.approx(4.5)   # mesmo nº de palavras: tempos ficam
        jpg = vt.subtitle_preview(conn, pid, ts.resolve(conn, "palavra"))
        assert len(_rows_with_light(jpg)) > 0
        res = vt.subtitle(conn, pid, ts.resolve(conn, "palavra"))
        new = get_post(conn, res["post_id"])
        path = media_paths(conn, json.loads(new["media_ids"]))[0]
    assert probe(path).has_audio and json.loads(new["script"])["legendas"]["frases"] == 2
    assert "David Carreto" in json.loads(new["script"])["guiao"]


def test_legendas_usam_o_guiao_da_voz_clonada(tmp_path):
    from carretos_social.db import connect
    from carretos_social.media import video_text as vt
    pid, _ = _post(tmp_path, script={"planos": [{"fala": "Olá, eu sou o David."}, {"fala": "Faço revisões Mercedes."}]})
    with connect() as conn:
        d = vt.prepare(conn, pid, transcriber=_fake_transcriber)
    assert d["fonte"] == "guião"
    assert " ".join(f["texto"] for f in d["frases"]) == "Olá, eu sou o David. Faço revisões Mercedes."


def test_comparacao_de_estilos_numa_imagem(tmp_path):
    from PIL import Image
    from carretos_social.db import connect
    from carretos_social.media import video_text as vt
    pid, _ = _post(tmp_path)
    with connect() as conn:
        sheet = vt.styles_sheet(conn, pid, "Olá a todos")
    with Image.open(sheet) as im:
        assert im.width > 1000
    assert ts.preview_url(sheet).startswith("/texto/previa/estilos_")


# ------------------------------------------------------------------ agente
def test_agente_pergunta_o_estilo_e_poe_na_fila(tmp_path, monkeypatch):
    from carretos_social.web import assistant as a
    from carretos_social.web import jobs
    pid, _ = _post(tmp_path)
    a._USER.set(_Me())
    queued = []
    monkeypatch.setattr(jobs, "enqueue", lambda kind, args, label="", user_id=None, conn=None: queued.append((kind, args)) or 7)
    call = lambda t, **kw: t.call(kw) if hasattr(t, "call") else t(**kw)   # noqa: E731
    r = call(a.texto_em_video, publicacao=pid, texto="Olá", estilo="")
    assert "FALTA O ESTILO" in r and not queued
    r = call(a.texto_em_video, publicacao=pid, texto="Olá", estilo="tiktok", ajustes='{"posicao": "cima"}', inicio="1",
             fim="3")
    assert queued and queued[-1][0] == "texto-video" and "Tarefa #7" in r
    sent = json.loads(queued[-1][1][queued[-1][1].index("--style") + 1])
    assert sent["posicao"] == "cima" and sent["fonte"] == "anton"
    r = call(a.legendas_em_video, publicacao=pid, estilo="sobrio")
    assert "preparar_legendas" in r
    names = {t.name for t in a.TOOLS}
    assert {"estilos_texto", "texto_em_video", "preparar_legendas", "corrigir_legendas", "legendas_em_video",
            "previa_texto_video", "previa_legendas", "guardar_estilo", "estilo_preferido"} <= names
    assert "TEXTO POR CIMA DE UM VÍDEO" in a.STUDIO and "nunca apliques um estilo sem ele escolher" in a.STUDIO


def test_previa_route_so_serve_ficheiros_da_pasta(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    import carretos_social.web.app as app_mod
    monkeypatch.delenv("DASHBOARD_PASSWORD", raising=False)
    monkeypatch.setenv("SETUP_CODE", "codigo-teste")
    monkeypatch.setenv("DICTATION_PRELOAD", "0")
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    (ts.preview_dir() / "f_abc.jpg").write_bytes(b"\xff\xd8\xff")
    c = TestClient(app_mod.app)
    r = c.get("/texto/previa/..%2F..%2Fsegredo.jpg", follow_redirects=False)
    assert r.status_code in (404, 401, 303, 307)


def test_video_do_zero_no_estilo_escuro_sem_titulo_nem_segue(monkeypatch):
    """A #139 saiu com «COMO É QUE VAI ESTAR…» e «Segue para mais» por cima: no escuro não há texto por omissão."""
    from carretos_social import config
    from carretos_social.media.creator import Overlay
    config.account("ig_davidcarreto")                         # conta «Escuro premium»
    for kind in ("hook", "cta", "text"):
        ov = Overlay({"type": kind, "title": "Como é que vai estar o tempo amanhã?", "voiceover": "x"},
                     270, 480, 3.0, "@davidcarretos", True)
        frame = ov._draw(1.5)
        assert frame.getextrema()[3] == (0, 0)                # camada toda transparente
    config.account("ig_carretosgroup")
    ov = Overlay({"type": "hook", "title": "Olá"}, 270, 480, 3.0, "@carretos_group", True)
    assert ov._draw(1.5).getextrema()[3][1] > 0
