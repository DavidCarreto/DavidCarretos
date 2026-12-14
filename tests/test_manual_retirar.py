"""«Publicar à mão» → «✕ Retirar» (14/12/2026): sai da lista como «retirada», sem publicar e sem apagar ficheiros;
só quem tem «Aprovar» nessa conta."""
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
    return c


def _login(c, user, pw):
    c.cookies.clear()
    return c.post("/login", data={"username": user, "password": pw}, follow_redirects=False)


def _posts(tmp_path, acc="tt_davidcarreto"):
    """#11, #12 e #13: [TESTE] rascunhos do TikTok do David (como no servidor)."""
    from carretos_social.db import add_media, add_post, connect
    f = tmp_path / "v.mp4"
    f.write_bytes(b"x")
    with connect() as conn:
        for _ in range(10):
            add_post(conn, account_id="ig_davidcarreto", format="image", status="idea")
        ids = []
        for n in range(3):
            mid = add_media(conn, "video", str(f))
            ids.append(add_post(conn, account_id=acc, format="video", media_ids=[mid],
                                title=f"[TESTE] TikTok {n + 1}", caption="[TESTE] não publicar", status="tiktok_draft"))
    return ids, f


def test_button_shows_for_11_12_13_with_confirmation(client, tmp_path):
    ids, _ = _posts(tmp_path)
    assert ids == [11, 12, 13]
    _login(client, "david", "segredo123")
    page = client.get("/manual").text
    for pid in ids:
        assert f'action="/manual/{pid}/retirar"' in page
    assert page.count("✕ Retirar") == 3 and page.count('form="pub') == 3
    assert 'data-confirm="Retirar esta publicação da lista? Não foi publicada."' in page
    assert "@media (max-width:560px)" in page                         # telemóvel: botões a toda a largura


def test_withdraw_marks_withdrawn_keeps_files_and_not_published(client, tmp_path):
    from carretos_social.db import connect, get_post
    ids, f = _posts(tmp_path)
    _login(client, "david", "segredo123")
    r = client.post(f"/manual/{ids[0]}/retirar", follow_redirects=False)
    assert r.status_code == 303 and "retirada=1" in r.headers["location"]
    with connect() as conn:
        p = get_post(conn, ids[0])
        assert p["status"] == "withdrawn"
        assert conn.execute("SELECT COUNT(*) FROM posts WHERE status='published'").fetchone()[0] == 0
    assert f.exists()                                                  # ficheiro intacto
    page = client.get("/manual?retirada=1").text
    assert f'/manual/{ids[0]}/retirar' not in page and "retirada da lista" in page
    assert f'/manual/{ids[1]}/retirar' in page
    # não se aprova outra vez; não volta a sair
    assert client.post(f"/post/{ids[0]}", data={"action": "aprovar"}, follow_redirects=False).status_code in (403, 303, 404)
    with connect() as conn:
        assert get_post(conn, ids[0])["status"] == "withdrawn"


def test_only_approvers_can_withdraw(client, tmp_path):
    from carretos_social.db import connect, get_post
    from carretos_social.web import users
    ids, _ = _posts(tmp_path, "tt_carretosgroup")
    uid = users.create("ana", "Ana", "senha-ana-123")
    users.set_levels(uid, {"tt_carretosgroup": "criar"})
    _login(client, "ana", "senha-ana-123")
    page = client.get("/manual").text
    assert 'form="pub' in page and "✕ Retirar" not in page           # «Criar»: só «Já publiquei»
    assert client.post(f"/manual/{ids[0]}/retirar", follow_redirects=False).status_code == 403
    with connect() as conn:
        assert get_post(conn, ids[0])["status"] == "tiktok_draft"
    users.set_levels(uid, {"tt_carretosgroup": "aprovar"})
    _login(client, "ana", "senha-ana-123")
    assert "✕ Retirar" in client.get("/manual").text


def test_withdrawn_not_counted(client, tmp_path):
    from datetime import datetime
    from carretos_social import routine
    from carretos_social.db import connect, update_post
    ids, _ = _posts(tmp_path)
    with connect() as conn:
        update_post(conn, ids[0], status="withdrawn")
    sent = []
    import carretos_social.notify as notify
    orig = notify.send
    notify.send = lambda text, *a, **k: sent.append(text)
    try:
        routine.weekly_summary(datetime.now().astimezone())
    finally:
        notify.send = orig
    text = "\n".join(sent)
    assert "0 publicada(s)" in text or not text
