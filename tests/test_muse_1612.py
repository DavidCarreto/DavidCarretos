"""Correções do teste do Muse (16/12/2026): P0 de segurança ao aprovar e a regra de imagem das contas pessoais."""
import json
from datetime import datetime, timedelta

import numpy as np
import pytest
from PIL import Image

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


def _img(path, color=(20, 20, 20), size=(1080, 1350)):
    Image.new("RGB", size, color).save(path, quality=95)
    return path


def _post(tmp_path, account="ig_carretosgroup", caption="Legenda", title="Título", when="future", fmt="image"):
    from carretos_social.db import add_media, add_post, connect
    from carretos_social.scheduler import _tz
    now = datetime.now(_tz())
    sched = {"future": now + timedelta(days=2), "past": now - timedelta(hours=3), None: None}[when]
    with connect() as conn:
        mid = add_media(conn, "image", str(_img(tmp_path / f"i{datetime.now().timestamp()}.jpg")))
        return add_post(conn, account_id=account, format=fmt, caption=caption, title=title, media_ids=[mid],
                        status="draft", scheduled_at=sched.isoformat() if sched else None)


# ------------------------------------------------------------------ P0: testes e datas passadas
@pytest.mark.parametrize("text,blocked", [
    ("TESTE INTERNO — NÃO PUBLICAR. Frase curta", True),
    ("[TESTE] Carrossel de exemplo", True),
    ("Teste interno: eu a falar", True),
    ("Isto é para não publicar", True),
    ("Fazemos testes de diagnóstico a todos os Mercedes", False),
    ("O teste da suspensão demora 10 minutos", False),
])
def test_marcadores_de_teste(text, blocked):
    from carretos_social.scheduler import test_marker
    assert bool(test_marker(text)) is blocked


def test_teste_bloqueia_aprovar_e_publicar(tmp_path):
    from carretos_social.db import connect, get_post
    from carretos_social.scheduler import all_problems
    pid = _post(tmp_path, title="TESTE INTERNO — NÃO PUBLICAR", caption="Uma legenda normal")
    with connect() as conn:
        probs = all_problems(conn, get_post(conn, pid))
    assert any("marcada como teste" in p for p in probs)          # também no agendador: nunca sai


def test_data_passada_so_bloqueia_aprovar(tmp_path):
    from carretos_social.db import connect, get_post
    from carretos_social.scheduler import all_problems, approval_problems
    pid = _post(tmp_path, when="past")
    with connect() as conn:
        row = get_post(conn, pid)
        assert not any("passado" in p for p in all_problems(conn, row))      # aprovada antes: continua a sair
        assert any(p.startswith("data no passado") for p in approval_problems(conn, row))


def test_aprovar_um_com_data_passada_ou_teste_fica_por_aprovar(client, tmp_path):
    from carretos_social.db import connect, get_post
    late = _post(tmp_path, when="past")
    test = _post(tmp_path, caption="NÃO PUBLICAR")
    for pid in (late, test):
        client.post(f"/post/{pid}", data={"action": "aprovar"})
    with connect() as conn:
        assert get_post(conn, late)["status"] == "draft" and "passado" in get_post(conn, late)["error"]
        assert get_post(conn, test)["status"] == "draft" and "teste" in get_post(conn, test)["error"]


def test_cartoes_dizem_a_rede_e_marcam_testes_e_atrasados(client, tmp_path):
    _post(tmp_path, account="tt_davidcarreto", caption="TESTE INTERNO", fmt="video")
    _post(tmp_path, account="ig_davidcarreto", when="past")
    page = client.get("/aprovar").text
    assert "<b>David Carreto (TikTok pessoal)</b>" in page and "<b>David Carreto (Instagram pessoal)</b>" in page
    assert "🧪 TESTE: não sai" in page and "⏰ data no passado" in page


def test_aprovar_todas_mostra_resumo_e_so_aprova_o_que_foi_mostrado(client, tmp_path, monkeypatch):
    import carretos_social.scheduler as sch
    from carretos_social.db import connect
    monkeypatch.setattr(sch, "format_report", lambda conn, row: type("R", (), {"blocking": lambda self: []})())
    ok = _post(tmp_path)
    test = _post(tmp_path, title="TESTE INTERNO — NÃO PUBLICAR")
    late = _post(tmp_path, when="past")
    r = client.post("/aprovar/todas", data={})
    assert "Vão ser aprovadas: 1" in r.text and "Ficam de fora: 2" in r.text
    assert "🧪" in r.text and "⏰" in r.text and "Carretos Group (Instagram)" in r.text
    new = _post(tmp_path)                          # chegou outra depois de ver o resumo: não entra
    client.post("/aprovar/todas", data={"confirmado": "1", "ids": [str(ok)]})
    with connect() as conn:
        st = {r["id"]: r["status"] for r in conn.execute("SELECT id, status FROM posts")}
    assert st[ok] == "approved" and st[test] == st[late] == st[new] == "draft"


def test_so_texto_avisa_contas_que_ficam_de_fora(client):
    r = client.post("/criar", data={"tipo": "texto", "contas": ["li_carretosgroup", "ig_carretosgroup"],
                                    "tema": "Texto de teste para o LinkedIn", "pedido_ok": "1",
                                    "quando_li_carretosgroup": "", "quando_ig_carretosgroup": ""},
                    follow_redirects=False)
    assert r.status_code == 303 and "Ficaram%20de%20fora" in r.headers["location"]
    assert "Instagram" in __import__("urllib.parse").parse.unquote(r.headers["location"])


# ------------------------------------------------------------------ regra de imagem das contas pessoais
def test_contas_pessoais_sem_dourado_nem_assinatura():
    from carretos_social.config import account, brand
    for acc in ("ig_davidcarreto", "fb_davidpagina", "tt_davidcarreto"):
        account(acc)
        b = brand()
        assert b["visual"]["colors"]["accent"].upper() == "#FFFFFF" and b["visual"]["colors"]["text"] == "#FFFFFF"
        assert not b["signature"] and not b["visual"]["quote_author"] and not b["visual"]["logo"]
    account("ig_carretosgroup")
    assert brand()["visual"]["colors"]["accent"].upper() != "#FFFFFF" or brand()["visual"]["logo"]   # mais liberdade


def test_logo_nao_desenha_nada_nas_pessoais():
    from carretos_social.config import account
    from carretos_social.media import image_gen
    account("ig_davidcarreto")
    img = Image.new("RGBA", (1080, 1350), (0, 0, 0, 255))
    image_gen._logo(img)
    assert np.asarray(img.convert("L")).max() == 0


def test_imagem_com_frase_leva_a_frase_em_branco(tmp_path):
    from carretos_social.config import account
    from carretos_social.media import image_gen
    account("ig_davidcarreto")
    photo = _img(tmp_path / "p.jpg", (60, 60, 60))
    out = image_gen.quote_card("Disciplina antes da pressa.", tmp_path / "q.jpg", photo=photo)
    a = np.asarray(Image.open(out).convert("RGB")).astype(int)
    assert a.max() > 230                                           # há letra branca
    gold = (a[..., 0] > 150) & (a[..., 2] < 90) & (a[..., 0] - a[..., 2] > 80)
    assert gold.sum() == 0                                         # sem dourado


def test_tom_cor_e_prompts_sem_riscas():
    from carretos_social import style
    from carretos_social.config import account
    from carretos_social.media import rosto
    account("ig_carretosgroup")
    assert style.tone_of("com cor") == "cor" and style.tone_of("") == ""
    assert "no stripes" in style.DARK_PROMPT and "no gold" in style.DARK_PROMPT
    account("ig_davidcarreto")
    assert style.tone_of("") == "escuro"                           # cor nunca por omissão nas pessoais
    p = rosto.prompt_for("standing in a workshop", "meio", "cor")
    assert style.COLOR_PROMPT in p and style.DARK_PROMPT not in p


@pytest.mark.parametrize("choice,texts,expected", [
    ("", ["3 sinais de que a caixa vai avariar"], True),
    ("", ["Sem pressa. Só detalhe."], False),
    ("", ["Quando trocar o óleo?"], True),
    ("sim", ["Sem pressa."], True),
    ("nao", ["5 erros a evitar"], False),
])
def test_texto_nos_slides_decide_pelo_tema(choice, texts, expected):
    from carretos_social import style
    assert style.slide_text_choice(choice, *texts) is expected


@pytest.mark.parametrize("slide_text,with_text", [("", True), ("nao", False)])
def test_carrossel_de_frases_pessoal_com_ou_sem_texto(tmp_path, monkeypatch, slide_text, with_text):
    from carretos_social import cli
    from carretos_social.db import connect, get_post
    monkeypatch.delenv("SOCIAL_ANTHROPIC_API_KEY", raising=False)
    photos = [str(_img(tmp_path / f"f{i}.jpg", (50, 50, 55))) for i in range(3)]
    with connect() as conn:
        pid = cli.make_quote_carousel(conn, "ig_davidcarreto", ["Sem atalhos.", "Só precisão.", "Continue."],
                                      photos=photos, use_ai=False, slide_text=slide_text)
        row = get_post(conn, pid)
        metas = [json.loads(m["meta"] or "{}") for m in conn.execute(
            f"SELECT meta FROM media WHERE id IN ({','.join('?' * 3)}) ORDER BY id",
            json.loads(row["media_ids"]))]
    assert all(("frase" in m) is with_text for m in metas)
