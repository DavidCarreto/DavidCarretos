"""TikTok: confirmar que a conta autorizada é a pedida; contas com o mesmo open_id ficam bloqueadas."""
import pytest


def _setenv(monkeypatch):
    for a in ("CARRETOSGROUP", "CARRETOCLIPS", "DAVIDCARRETO"):
        monkeypatch.setenv(f"TT_{a}_TOKEN", f"tok-{a}")


def test_identity_with_username(monkeypatch):
    from carretos_social import tiktok_connect as tc
    from carretos_social.config import accounts
    a = accounts()
    assert tc.check_identity(a["tt_carretoclips"], {"open_id": "X", "username": "carretos_group"}) == (False, "carretos_group")
    assert tc.check_identity(a["tt_carretoclips"], {"open_id": "Y", "username": "@Clips.do.Carreto"})[0]
    assert tc.check_identity(a["tt_davidcarreto"], {"open_id": "Z", "username": "davidcarretos"}) == (True, "davidcarretos")


def test_identity_without_username_uses_open_id(monkeypatch):
    from carretos_social import tiktok_connect as tc
    from carretos_social.config import accounts, save_account_override
    _setenv(monkeypatch)
    save_account_override("tt_carretosgroup", tt_open_id="OID-CG", tt_username="carretos_group")
    a = accounts()
    ok, got = tc.check_identity(a["tt_carretoclips"], {"open_id": "OID-CG", "display_name": "Carretos Group"})
    assert not ok and got == "carretos_group"
    assert tc.check_identity(a["tt_carretoclips"], {"open_id": "OID-CC", "display_name": "Clips"})[0]


def test_callback_refuses_wrong_account_and_keeps_token(monkeypatch, tmp_path):
    import sys
    sys.path.insert(0, "tests")
    from urllib.parse import unquote
    from fastapi.testclient import TestClient
    from test_users import _login, _setup_admin
    import carretos_social.web.app as app_mod
    from carretos_social import tiktok_connect as tc
    monkeypatch.setenv("SETUP_CODE", "codigo-teste")
    monkeypatch.setenv("DICTATION_PRELOAD", "0")
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "ROOT", tmp_path)
    monkeypatch.setattr(app_mod.jobs, "start_worker", lambda: None)
    monkeypatch.setattr(tc, "exchange", lambda code, uri: {"access_token": "NEW", "refresh_token": "R", "scope": "user.info.basic"})
    monkeypatch.setattr(tc, "backfill_identities", lambda skip="": None)
    who = {"u": {"open_id": "OID-CG", "username": "carretos_group", "display_name": "Carretos Group"}}
    monkeypatch.setattr(tc, "user_info", lambda tok: who["u"])
    c = TestClient(app_mod.app)
    _setup_admin(c)
    _login(c, "david", "segredo123")
    c.cookies.set("tt_state", "S1|tt_carretoclips")
    r = c.get("/contas/tiktok/callback?code=abc&state=S1", follow_redirects=False)
    msg = unquote(r.headers["location"])
    assert "O TikTok autorizou @carretos_group, não @clips.do.carreto" in msg
    env = (tmp_path / ".env").read_text(encoding="utf-8") if (tmp_path / ".env").exists() else ""
    assert "NEW" not in env                                                      # nada gravado
    who["u"] = {"open_id": "OID-CC", "username": "clips.do.carreto"}
    c.cookies.set("tt_state", "S2|tt_carretoclips")
    r = c.get("/contas/tiktok/callback?code=abc&state=S2", follow_redirects=False)
    assert "ligada (@clips.do.carreto, confirmado pelo TikTok)" in unquote(r.headers["location"])
    assert "TT_CARRETOCLIPS_TOKEN=NEW" in (tmp_path / ".env").read_text(encoding="utf-8")


def test_duplicate_open_id_blocks_drafts(monkeypatch):
    from carretos_social import tiktok_connect as tc
    from carretos_social.config import accounts, save_account_override
    from carretos_social.publishers.base import PublishRequest, PublishStepError
    from carretos_social.publishers.tiktok import TikTokPublisher
    _setenv(monkeypatch)
    save_account_override("tt_carretosgroup", tt_open_id="OID-CG", tt_username="carretos_group")
    save_account_override("tt_carretoclips", tt_open_id="OID-CG", tt_username="carretos_group")
    save_account_override("tt_davidcarreto", tt_open_id="OID-DC", tt_username="davidcarretos")
    assert tc.mark_duplicates() == ["tt_carretoclips"]
    a = accounts()
    assert tc.wrong_account(a["tt_carretoclips"]) and not tc.wrong_account(a["tt_carretosgroup"])
    monkeypatch.setattr(tc, "ensure_fresh", lambda acc: (_ for _ in ()).throw(AssertionError("não devia chegar aqui")))
    with pytest.raises(PublishStepError, match="conta errada"):
        TikTokPublisher().publish(PublishRequest(account=a["tt_carretoclips"], format="video", caption="x", media=["v.mp4"]))
    # religar com a conta certa limpa o bloqueio
    tc.link(a["tt_carretoclips"], {"access_token": "T", "refresh_token": "R"}, {"open_id": "OID-CC", "username": "clips.do.carreto"})
    assert not tc.wrong_account(accounts()["tt_carretoclips"]) and tc.mark_duplicates() == []


def test_facebook_insights_permission_note(monkeypatch):
    from carretos_social.analytics import connectors as c
    from carretos_social.config import accounts
    from carretos_social.http import ApiError
    from carretos_social import meta_connect
    monkeypatch.setenv("FB_AURON_PAGE_TOKEN", "t")
    monkeypatch.setenv("FB_AURON_PAGE_ID", "PAGE")
    assert "read_insights" in meta_connect.SCOPES

    class R:
        def __init__(self, d): self.d = d
        def json(self): return self.d

    def fake(method, url, retries=3, **kw):
        if url.endswith("/PAGE"):
            return R({"followers_count": 10})
        if url.endswith("/published_posts"):
            return R({"data": [{"id": "PAGE_1", "created_time": "2026-11-20T10:00:00+0000", "status_type": "added_photos",
                                "reactions": {"summary": {"total_count": 3}}}]})
        raise ApiError('GET -> 403: {"error":{"message":"(#10) requires read_insights permission"}}')
    monkeypatch.setattr(c, "request", fake)
    out = c.fetch_facebook_page(accounts()["fb_auron"])
    assert out["note"] == "Volte a ligar o Facebook em Contas para dar a permissão read_insights"
    assert out["posts"][0]["likes"] == 3
    monkeypatch.setenv("META_APP_ID", "1")
    monkeypatch.setenv("META_APP_SECRET", "s")
    monkeypatch.setattr(meta_connect, "request", lambda *a, **k: R({"data": {"scopes": ["pages_read_engagement"]}}))
    meta_connect._SCOPES_CACHE.clear()
    assert meta_connect.missing_insights(accounts()["fb_auron"])
