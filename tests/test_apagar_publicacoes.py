"""Apagar publicações DE VEZ (só as que nunca saíram numa rede; só o dono)."""
import json

import pytest

from carretos_social.apagar import delete_posts, parse_ids, summary
from carretos_social.db import add_media, add_post, connect


def _post(conn, tmp, name, status="draft", media=None, cover=None):
    ids = []
    for m in media or [name]:
        f = tmp / f"{m}.mp4"
        if not f.exists():
            f.write_bytes(b"x")
        ids.append(add_media(conn, "video", str(f)))
    return add_post(conn, account_id="ig_davidcarreto", format="reel", title=name, caption="c", media_ids=ids,
                    cover_id=cover, status=status)


def test_parse_ids_accepts_commas_and_ranges():
    assert parse_ids("89,90,91,97-100") == [89, 90, 91, 97, 98, 99, 100]
    assert parse_ids("5, 3 ,5,2-3") == [5, 3, 2]
    with pytest.raises(ValueError):
        parse_ids("89,abc")


def test_deletes_unpublished_with_files_history_and_backup(tmp_data):
    with connect() as conn:
        pid = _post(conn, tmp_data, "a")
        conn.execute("INSERT INTO post_history(post_id, at, field, old, new) VALUES (?, 'x', 'caption', 'a', 'b')", (pid,))
        conn.execute("INSERT INTO tg_avisos(post_id, kind, at) VALUES (?, 'publicado', 'x')", (pid,))
    res = delete_posts([pid])
    assert res["apagadas"] == [pid] and res["ficheiros"] == 1 and not (tmp_data / "a.mp4").exists()
    assert "antes-apagar-publicacoes" in res["copia"] and list((tmp_data / "backups").glob("*antes-apagar*"))
    with connect() as conn:
        assert not conn.execute("SELECT 1 FROM posts WHERE id=?", (pid,)).fetchone()
        assert not conn.execute("SELECT 1 FROM post_history WHERE post_id=?", (pid,)).fetchone()
        assert not conn.execute("SELECT 1 FROM tg_avisos WHERE post_id=?", (pid,)).fetchone()
        assert not conn.execute("SELECT 1 FROM media").fetchone()


def test_never_deletes_published_or_publishing(tmp_data):
    with connect() as conn:
        pub = _post(conn, tmp_data, "p", status="published")
        ing = _post(conn, tmp_data, "q", status="publishing")
        ok = _post(conn, tmp_data, "r", status="rejected")
        tik = _post(conn, tmp_data, "t", status="tiktok_draft")
    res = delete_posts([pub, ing, ok, tik, 99999])
    assert res["apagadas"] == [ok, tik]
    motivos = dict(res["nao"])
    assert "Publicado" in motivos[pub] and "A publicar" in motivos[ing] and motivos[99999] == "não existe"
    assert (tmp_data / "p.mp4").exists() and (tmp_data / "q.mp4").exists()
    with connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0] == 2
    txt = summary(res)
    assert "Apagadas de vez (2)" in txt and "Não apagadas (3)" in txt and f"#{pub}:" in txt


def test_never_deletes_post_with_network_stats(tmp_data):
    with connect() as conn:
        pid = _post(conn, tmp_data, "s", status="failed")
        conn.execute("INSERT INTO metrics(account_id, remote_id, post_id, collected_at) VALUES ('ig_davidcarreto', "
                     "'r1', ?, 'x')", (pid,))
    res = delete_posts([pid])
    assert not res["apagadas"] and "estatísticas" in res["nao"][0][1]


def test_shared_files_and_rosto_folder_are_kept(tmp_data):
    rosto = tmp_data / "rosto" / "base"
    rosto.mkdir(parents=True)
    base = rosto / "v1.mp4"
    base.write_bytes(b"x")
    with connect() as conn:
        a = _post(conn, tmp_data, "a", media=["partilhado", "so_a"])
        shared_id = json.loads(conn.execute("SELECT media_ids FROM posts WHERE id=?", (a,)).fetchone()[0])[0]
        b = add_post(conn, account_id="ig_davidcarreto", format="reel", title="b", caption="c",
                     media_ids=[shared_id], status="draft")
        other_row = add_media(conn, "video", str(tmp_data / "mesmo.mp4"))        # mesmo ficheiro, outro registo
        (tmp_data / "mesmo.mp4").write_bytes(b"x")
        c = add_post(conn, account_id="ig_davidcarreto", format="reel", title="c", caption="c",
                     media_ids=[add_media(conn, "video", str(tmp_data / "mesmo.mp4"))], status="draft")
        d = add_post(conn, account_id="ig_davidcarreto", format="reel", title="d", caption="c",
                     media_ids=[add_media(conn, "video", str(base))], status="draft")
    res = delete_posts([a, c, d])
    assert sorted(res["apagadas"]) == sorted([a, c, d])
    assert (tmp_data / "partilhado.mp4").exists()            # usado pela #b
    assert not (tmp_data / "so_a.mp4").exists()              # só da #a
    assert (tmp_data / "mesmo.mp4").exists()                 # outro registo de media usa o mesmo ficheiro
    assert base.exists()                                     # pasta do rosto: nunca
    with connect() as conn:
        assert conn.execute("SELECT 1 FROM posts WHERE id=?", (b,)).fetchone()
        assert conn.execute("SELECT 1 FROM media WHERE id=?", (shared_id,)).fetchone()
        assert conn.execute("SELECT 1 FROM media WHERE id=?", (other_row,)).fetchone()


# ── web: só o dono vê e usa «Apagar de vez» ──

@pytest.fixture
def client(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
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


def test_owner_sees_and_uses_delete_buttons(client, tmp_data):
    with connect() as conn:
        a, b = _post(conn, tmp_data, "a"), _post(conn, tmp_data, "b")
        pub = _post(conn, tmp_data, "p", status="published")
    page = client.get("/aprovar").text
    assert "Apagar de vez as selecionadas" in page and 'action="/aprovar/apagar"' in page
    assert "/apagar" in client.get(f"/post/{a}").text and "Apagar de vez" in client.get(f"/post/{a}").text
    assert "Apagar de vez" not in client.get(f"/post/{pub}").text           # publicada: sem botão
    r = client.post(f"/post/{a}/apagar", follow_redirects=False)
    assert r.status_code == 303 and "/aprovar" in r.headers["location"]
    r = client.post("/aprovar/apagar", data={"ids": [str(b), str(pub)]}, follow_redirects=False)
    assert r.status_code == 303
    with connect() as conn:
        left = {x[0] for x in conn.execute("SELECT id FROM posts")}
    assert left == {pub}


def test_team_cannot_see_or_use_delete(client, tmp_data):
    from carretos_social.web import users
    uid = users.create("filipe", "Filipe Costa", "senha-filipe-1", email="filipe@exemplo.pt")
    users.set_levels(uid, {"ig_davidcarreto": "aprovar", "ig_carretosgroup": "aprovar"})
    with connect() as conn:
        a = _post(conn, tmp_data, "a")
        g = add_post(conn, account_id="ig_carretosgroup", format="reel", title="g", caption="c", status="draft")
    _login(client, "filipe", "senha-filipe-1")
    assert "Apagar de vez" not in client.get("/aprovar").text
    for pid in (a, g):
        assert "Apagar de vez" not in client.get(f"/post/{pid}").text
        assert client.post(f"/post/{pid}/apagar", follow_redirects=False).status_code == 403
    assert client.post("/aprovar/apagar", data={"ids": [str(a), str(g)]}, follow_redirects=False).status_code == 403
    with connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0] == 2
