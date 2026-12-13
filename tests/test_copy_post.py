"""«⧉ Copiar para outras contas» na página da publicação."""
import json
from datetime import datetime, timedelta

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from test_users import _login, _setup_admin, client  # noqa: F401,E402


def _video(tmp_path, acc="ig_davidcarreto"):
    from carretos_social.db import add_media, add_post, connect
    p = tmp_path / "v.mp4"
    p.write_bytes(b"x")
    when = (datetime.now() + timedelta(days=3)).replace(hour=19, minute=30, second=0, microsecond=0)
    with connect() as conn:
        mid = add_media(conn, "video", str(p))
        pid = add_post(conn, account_id=acc, format="reel", title="Teste cópia",
                       caption="Legenda original do Instagram.", media_ids=[mid], status="draft",
                       scheduled_at=when.astimezone().isoformat())
    return pid, mid, when


def test_copy_ig_to_fb_profile_and_page(client, tmp_path, monkeypatch):  # noqa: F811
    from carretos_social.db import connect, get_post
    from carretos_social.media import formats
    monkeypatch.setattr(formats, "measure", lambda path: (1080, 1920, 30.0, 30.0))
    monkeypatch.setattr(formats, "is_blank_video", lambda path: False)
    _setup_admin(client)
    _login(client, "david", "segredo123")
    pid, mid, when = _video(tmp_path)
    with connect() as conn:
        before = dict(get_post(conn, pid))
    assert "⧉ Copiar para outras contas" in client.get(f"/post/{pid}").text
    page = client.get(f"/post/{pid}/copiar").text                         # o painel só carrega quando se abre
    assert "é a conta desta publicação" in page
    assert "Publicar à mão" in page                                         # Facebook pessoal
    r = client.post(f"/post/{pid}/copiar", data={"contas": ["fb_davidcarreto", "fb_davidpagina"]},
                    follow_redirects=False)
    assert r.status_code == 303 and "copiada=" in r.headers["location"]
    new = [int(x) for x in r.headers["location"].split("copiada=")[1].split("#")[0].split(",")]
    assert len(new) == 2
    with connect() as conn:
        after = dict(get_post(conn, pid))
        rows = [dict(get_post(conn, n)) for n in new]
        hist = [h["note"] for h in conn.execute("SELECT note FROM post_history WHERE post_id=?", (pid,))]
    assert {k: v for k, v in after.items()} == before                       # a original fica igual
    assert {r["account_id"] for r in rows} == {"fb_davidcarreto", "fb_davidpagina"}
    for row in rows:
        assert row["status"] == "draft" and row["approved_by"] is None       # «Para aprovar», nunca aprovada
        assert json.loads(row["media_ids"]) == [mid] and row["caption"] == "Legenda original do Instagram."
        assert row["format"] == "video" and row["scheduled_at"][:16] == before["scheduled_at"][:16]
    assert any(n and n.startswith("Copiada para") and "Facebook pessoal" in n for n in hist)
    from carretos_social.config import accounts
    assert accounts()["fb_davidcarreto"].mode == "assist"                    # publicar à mão (aviso no Telegram)


def test_copy_other_brand_adapt_and_past_date(client, tmp_path, monkeypatch):  # noqa: F811
    from carretos_social import multi
    from carretos_social.db import connect, get_post, update_post
    _setup_admin(client)
    _login(client, "david", "segredo123")
    pid, mid, _ = _video(tmp_path)
    with connect() as conn:
        update_post(conn, pid, scheduled_at="2026-01-01T10:00:00+00:00")     # já passou → melhor hora da conta
    monkeypatch.setattr(multi, "suggest", lambda ids, day="": {a: "2030-05-05T20:30" for a in ids})
    page = client.get(f"/post/{pid}/copiar").text
    assert "Conta de outra marca" in page and "Adaptar legenda com a IA" in page and "2030-05-05T20:30" in page
    r = client.post(f"/post/{pid}/copiar", data={"contas": ["ig_carretosgroup"], "adaptar": ["ig_carretosgroup"]},
                    follow_redirects=False)
    new = int(r.headers["location"].split("copiada=")[1].split("#")[0])
    with connect() as conn:
        row = get_post(conn, new)
        job = conn.execute("SELECT * FROM jobs WHERE kind='adaptar-legenda'").fetchone()
    assert row["scheduled_at"].startswith("2030-05-05T20:30") and row["status"] == "draft"
    assert job and json.loads(job["args"]) == [str(new), "--de", "ig_davidcarreto"]


def test_copy_only_accounts_with_create(client, tmp_path):  # noqa: F811
    from carretos_social.web import users
    _setup_admin(client)
    uid = users.create("ana", "Ana", "senha-ana-1", email="ana@exemplo.pt")
    users.set_levels(uid, {"ig_carretosgroup": "ver", "fb_carretosgroup": "criar", "li_carretosgroup": "ver"})
    pid, _, _ = _video(tmp_path, "ig_carretosgroup")
    _login(client, "ana", "senha-ana-1")
    page = client.get(f"/post/{pid}/copiar").text
    assert 'value="fb_carretosgroup"' in page and 'value="li_carretosgroup"' not in page
    r = client.post(f"/post/{pid}/copiar", data={"contas": ["li_carretosgroup"]}, follow_redirects=False)
    assert "falha=" in r.headers["location"]                                # sem «Criar» nessa conta: nada criado


def test_text_post_disabled_where_not_accepted(client, tmp_path):  # noqa: F811
    from carretos_social.db import add_post, connect
    _setup_admin(client)
    _login(client, "david", "segredo123")
    with connect() as conn:
        pid = add_post(conn, account_id="li_davidcarreto", format="text", caption="Só texto.", status="draft")
    page = client.get(f"/post/{pid}/copiar").text
    assert "Instagram não aceita «Só texto»" in page
    r = client.post(f"/post/{pid}/copiar", data={"contas": ["ig_davidcarreto"]}, follow_redirects=False)
    assert "falha=" in r.headers["location"]


def test_adapt_caption_command_uses_origin(tmp_path, monkeypatch):
    import argparse
    from carretos_social import cli
    from carretos_social.db import add_post, connect, get_post
    seen = {}
    def fake(acc, caption, origin=None):
        seen.update(acc=acc.id, origin=origin.id if origin else None)
        return "Legenda adaptada à Carretos Group."
    monkeypatch.setattr("carretos_social.content.ai.adapt_caption", fake)
    with connect() as conn:
        pid = add_post(conn, account_id="ig_carretosgroup", format="reel", caption="Legenda do David.", status="draft")
    cli.cmd_adapt_caption(argparse.Namespace(post=pid, de="ig_davidcarreto"))
    with connect() as conn:
        row = get_post(conn, pid)
    assert row["caption"] == "Legenda adaptada à Carretos Group." and row["status"] == "draft"
    assert seen == {"acc": "ig_carretosgroup", "origin": "ig_davidcarreto"}


def test_post_page_does_not_compute_copy_panel(client, tmp_path, monkeypatch):  # noqa: F811
    from carretos_social import multi
    _setup_admin(client)
    _login(client, "david", "segredo123")
    pid, _, _ = _video(tmp_path)
    def boom(*a, **k):
        raise AssertionError("a página da publicação não deve calcular o painel de cópia")
    monkeypatch.setattr(multi, "copy_options", boom)
    assert client.get(f"/post/{pid}").status_code == 200
