"""Métricas do TikTok (Display API v2, com paginação) e das Páginas de Facebook — respostas simuladas."""
import time

import pytest


class R:
    def __init__(self, data):
        self._d = data

    def json(self):
        return self._d


def test_tiktok_paginates_and_reads_followers(monkeypatch):
    from carretos_social.analytics import connectors as c
    from carretos_social import tiktok_connect
    from carretos_social.config import accounts
    monkeypatch.setenv("TT_CARRETOSGROUP_TOKEN", "tok")
    monkeypatch.setattr(tiktok_connect, "ensure_fresh", lambda acc: "tok")
    now = int(time.time())
    calls = []

    def fake(method, url, **kw):
        calls.append((method, url, kw))
        if url.endswith("/user/info/"):
            assert "follower_count" in kw["params"]["fields"] and "likes_count" in kw["params"]["fields"]
            return R({"data": {"user": {"follower_count": 1234}}, "error": {"code": "ok"}})
        cur = (kw.get("json") or {}).get("cursor")
        page = {None: (1, True, 111), 111: (2, True, 222), 222: (3, False, 0)}[cur]
        vids = [{"id": f"v{page[0]}{i}", "create_time": now - i * 3600, "view_count": 100, "like_count": 10,
                 "comment_count": 2, "share_count": 1, "video_description": "Revisão"} for i in range(20)]
        return R({"data": {"videos": vids, "has_more": page[1], "cursor": page[2]}})
    monkeypatch.setattr(c, "request", fake)
    out = c.fetch_tiktok(accounts()["tt_carretosgroup"])
    assert out["followers"] == 1234 and len(out["posts"]) == 60
    lists = [k for m, u, k in calls if u.endswith("/video/list/")]
    assert [k["json"].get("cursor") for k in lists] == [None, 111, 222] and all(k["json"]["max_count"] == 20 for k in lists)
    assert "duration" in lists[0]["params"]["fields"] and "cover_image_url" in lists[0]["params"]["fields"]
    p = out["posts"][0]
    assert p["views"] == 100 and p["likes"] == 10 and p["comments"] == 2 and p["shares"] == 1 and p["format"] == "video"


def test_tiktok_missing_scopes_is_not_configured(monkeypatch):
    from carretos_social.analytics import connectors as c
    from carretos_social import tiktok_connect
    from carretos_social.config import accounts, save_account_override
    from carretos_social.http import ApiError
    monkeypatch.setenv("TT_CARRETOSGROUP_TOKEN", "tok")
    monkeypatch.setattr(tiktok_connect, "ensure_fresh", lambda acc: "tok")
    save_account_override("tt_carretosgroup", tt_scopes="user.info.basic,video.upload")
    with pytest.raises(c.NotConfigured, match="Volte a ligar o TikTok"):
        c.fetch_tiktok(accounts()["tt_carretosgroup"])
    assert tiktok_connect.missing_metric_scopes("tt_carretosgroup") == ["user.info.stats", "video.list"]
    save_account_override("tt_carretosgroup", tt_scopes=None)              # desconhecidas: tenta e a TikTok recusa
    monkeypatch.setattr(c, "request", lambda *a, **k: (_ for _ in ()).throw(
        ApiError('GET /v2/user/info/ -> 401: {"error":{"code":"scope_not_authorized"}}')))
    with pytest.raises(c.NotConfigured, match="novas autorizações de métricas"):
        c.fetch_tiktok(accounts()["tt_carretosgroup"])


def test_tiktok_login_asks_metric_scopes_unless_disabled(monkeypatch):
    from carretos_social import tiktok_connect
    monkeypatch.setenv("TIKTOK_CLIENT_KEY", "k")
    assert "user.info.stats" in tiktok_connect.login_url("https://x/cb", "s") and "video.list" in tiktok_connect.login_url("https://x/cb", "s")
    assert "video.publish" not in tiktok_connect.login_url("https://x/cb", "s")
    monkeypatch.setenv("TIKTOK_SEM_METRICAS", "sim")
    assert "user.info.stats" not in tiktok_connect.login_url("https://x/cb", "s")
    assert "user.info.profile" not in tiktok_connect.login_url("https://x/cb", "s")


def test_facebook_page_metrics(monkeypatch):
    from carretos_social.analytics import connectors as c
    from carretos_social.config import accounts
    from carretos_social.http import ApiError
    monkeypatch.setenv("FB_AURON_PAGE_TOKEN", "t")
    monkeypatch.setenv("FB_AURON_PAGE_ID", "PAGE")

    def fake(method, url, retries=3, **kw):
        p = kw.get("params") or {}
        if url.endswith("/PAGE"):
            return R({"followers_count": 850, "fan_count": 800, "name": "AURON"})
        if url.endswith("/PAGE/published_posts"):
            return R({"data": [
                {"id": "PAGE_1", "message": "Revisão", "created_time": "2026-11-20T10:00:00+0000", "status_type": "added_photos",
                 "permalink_url": "https://facebook.com/x/posts/1", "shares": {"count": 3},
                 "comments": {"summary": {"total_count": 4}}, "reactions": {"summary": {"total_count": 25}}},
                {"id": "PAGE_2", "message": "Reel", "created_time": "2026-11-21T10:00:00+0000", "status_type": "added_video",
                 "permalink_url": "https://facebook.com/reel/2",
                 "comments": {"summary": {"total_count": 1}}, "reactions": {"summary": {"total_count": 9}}}]})
        if url.endswith("/insights"):
            if p["metric"] == "post_clicks":
                raise ApiError("GET -> 400: metric deprecated")                # descontinuada: ignorada
            if p["metric"] == "post_total_media_view_unique":
                return R({"data": [{"name": p["metric"], "period": "lifetime", "values": [{"value": 500}]}]})
            return R({"data": []})
        if url.endswith("/PAGE_2"):
            return R({"attachments": {"data": [{"media_type": "video", "target": {"id": "VID"}}]}})
        if url.endswith("/VID/video_insights"):
            return R({"data": [{"name": "total_video_views", "values": [{"value": 1200}]}]})
        raise AssertionError(url)
    monkeypatch.setattr(c, "request", fake)
    out = c.fetch_facebook_page(accounts()["fb_auron"])
    assert out["followers"] == 850
    a, b = out["posts"]
    assert (a["format"], a["likes"], a["comments"], a["shares"], a["reach"], a["views"], a["saves"]) == ("image", 25, 4, 3, 500, 500, 0)
    assert (b["format"], b["views"], b["reach"], b["likes"]) == ("reel", 1200, 500, 9)
    assert c.FETCHERS["facebook_page"] is c.fetch_facebook_page


def test_facebook_missing_permission(monkeypatch):
    from carretos_social.analytics import connectors as c
    from carretos_social.config import accounts
    from carretos_social.http import ApiError
    monkeypatch.setenv("FB_AURON_PAGE_TOKEN", "t")
    monkeypatch.setenv("FB_AURON_PAGE_ID", "PAGE")
    monkeypatch.setattr(c, "request", lambda *a, **k: (_ for _ in ()).throw(
        ApiError('GET -> 403: {"error":{"message":"(#10) This endpoint requires the pages_read_engagement permission"}}')))
    with pytest.raises(c.NotConfigured, match="pages_read_engagement"):
        c.fetch_facebook_page(accounts()["fb_auron"])


def test_sync_status_saved_and_shown(monkeypatch):
    from carretos_social.analytics import analyzer, connectors as c
    from carretos_social.db import connect
    monkeypatch.setattr(c, "fetch", lambda acc: (_ for _ in ()).throw(c.NotConfigured("faltam as autorizações X")) if acc.id == "tt_carretosgroup"
                        else {"followers": 10, "posts": [{"remote_id": "p1", "published_at": "2026-11-30T10:00:00+00:00",
                              "format": "image", "caption": "x", "views": 100, "reach": 80, "likes": 5, "comments": 1,
                              "shares": 1, "saves": 0}]})
    with connect() as conn:
        res = analyzer.sync(conn, ["tt_carretosgroup", "fb_auron"])
        s = analyzer.summary(conn, "fb_auron", 3650)
    st = analyzer.sync_status()
    assert not st["tt_carretosgroup"]["ok"] and "autorizações" in st["tt_carretosgroup"]["msg"] and st["fb_auron"]["ok"]
    assert res["fb_auron"].startswith("ok") and s["followers"] == 10 and s["tot_views"] == 100 and s["interaction_pct"] == 8.75


def test_home_comparison_and_refresh(monkeypatch, tmp_path):
    import sys
    sys.path.insert(0, "tests")
    from fastapi.testclient import TestClient
    from test_users import _login, _setup_admin
    import carretos_social.web.app as app_mod
    from carretos_social.analytics import connectors as c
    monkeypatch.setenv("SETUP_CODE", "codigo-teste")
    monkeypatch.setenv("DICTATION_PRELOAD", "0")
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "ROOT", tmp_path)
    monkeypatch.setattr(app_mod.jobs, "start_worker", lambda: None)
    monkeypatch.setattr(c, "fetch", lambda acc: (_ for _ in ()).throw(c.NotConfigured(
        "faltam as autorizações user.info.stats. Volte a ligar o TikTok em ⚙ Contas para dar as novas autorizações de métricas.")))
    cl = TestClient(app_mod.app)
    _setup_admin(cl)
    _login(cl, "david", "segredo123")
    r = cl.post("/metricas/atualizar/tt_carretosgroup", follow_redirects=False)
    assert r.status_code == 303 and "ignorada" in __import__("urllib.parse").parse.unquote(r.headers["location"])
    page = cl.get("/").text
    assert "Comparação entre redes" in page and "Atualizar agora" in page and "Volte a ligar o TikTok" in page
    assert "Atualizado agora mesmo" in page
    assert cl.get("/contas").status_code == 200


def test_facebook_new_reach_metric_followers_fallback_and_base(monkeypatch):
    from carretos_social.analytics import analyzer, connectors as c
    from carretos_social.config import accounts
    from carretos_social.db import connect
    from carretos_social.http import ApiError
    monkeypatch.setenv("FB_DAVIDPAGINA_PAGE_TOKEN", "t")
    monkeypatch.setenv("FB_DAVIDPAGINA_PAGE_ID", "DP")
    acc = accounts()["fb_davidpagina"]
    assert acc.credentials["page_id_env"] == "FB_DAVIDPAGINA_PAGE_ID"

    def fake(method, url, retries=3, **kw):
        m = (kw.get("params") or {}).get("metric")
        if url.endswith("/DP"):
            return R({"name": "David Carreto Especialista Mercedes"})                    # sem followers_count/fan_count
        if url.endswith("/DP/insights"):
            if m == "page_follows":
                return R({"data": [{"name": "page_follows", "values": [{"value": 1500}, {"value": 1510}]}]})
            raise ApiError("400 invalid metric")
        if url.endswith("/DP/published_posts"):
            return R({"data": [{"id": "DP_1", "created_time": "2026-11-29T10:00:00+0000", "status_type": "added_photos",
                                "reactions": {"summary": {"total_count": 40}}, "comments": {"summary": {"total_count": 5}},
                                "shares": {"count": 5}}]})
        if url.endswith("/DP_1/insights"):
            if m == "post_impressions_unique":
                raise ApiError("400 (#100) The value must be a valid insights metric")      # descontinuada
            if m == "post_total_media_view_unique":
                return R({"data": [{"name": m, "values": [{"value": 400}]}]})
            if m == "post_media_view":
                return R({"data": [{"name": m, "values": [{"value": 900}]}]})
            return R({"data": []})
        raise AssertionError(url)
    monkeypatch.setattr(c, "request", fake)
    out = c.fetch_facebook_page(acc)
    assert out["followers"] == 1510 and out["posts"][0]["reach"] == 400 and out["posts"][0]["views"] == 900
    assert "note" not in out
    # taxa: interações ÷ alcance (50/400 = 12,5%), não ÷ visualizações
    monkeypatch.setattr(c, "fetch", lambda a: out)
    with connect() as conn:
        analyzer.sync(conn, ["fb_davidpagina"])
        s = analyzer.summary(conn, "fb_davidpagina", 3650)
    assert s["interaction_pct"] == 12.5 and s["interaction_base"] == "alcance"
    # sem alcance: ÷ seguidores, e a nota «alcance n/d (Meta)»
    for p in out["posts"]:
        p["reach"] = 0
    out2 = {"followers": 1000, "posts": out["posts"], "note": "alcance n/d (Meta)"}
    monkeypatch.setattr(c, "fetch", lambda a: out2)
    with connect() as conn:
        res = analyzer.sync(conn, ["fb_davidpagina"])
        s = analyzer.summary(conn, "fb_davidpagina", 3650)
    assert s["interaction_base"] == "seguidores" and s["interaction_pct"] == 5.0 and "alcance n/d" in res["fb_davidpagina"]


def test_facebook_lifetime_rows_and_zero_followers(monkeypatch):
    from carretos_social.analytics import connectors as c
    from carretos_social.config import accounts
    from carretos_social.http import ApiError
    monkeypatch.setenv("FB_DAVIDPAGINA_PAGE_TOKEN", "t")
    monkeypatch.setenv("FB_DAVIDPAGINA_PAGE_ID", "DP")
    asked = []

    def fake(method, url, retries=3, **kw):
        p = kw.get("params") or {}
        if url.endswith("/DP"):
            return R({"followers_count": 0, "fan_count": 0})
        if url.endswith("/DP/published_posts"):
            return R({"data": [{"id": "DP_1", "created_time": "2026-11-29T10:00:00+0000", "status_type": "added_photos",
                                "reactions": {"summary": {"total_count": 9}}},
                               {"id": "DP_2", "created_time": "2026-11-30T10:00:00+0000", "status_type": "added_video",
                                "permalink_url": "https://facebook.com/reel/2"}]})
        if url.endswith("/insights"):
            asked.append(p["metric"])
            assert p.get("period") == "lifetime"
            if p["metric"] == "post_total_media_view_unique":
                v = 904 if "DP_1" in url else 890
                return R({"data": [{"name": p["metric"], "period": "lifetime", "values": [{"value": v}]},
                                   {"name": p["metric"], "period": "day", "values": [{"value": 0}]}]})
            return R({"data": []})
        if url.endswith("/DP_2"):
            return R({"attachments": {"data": [{"media_type": "video", "target": {"id": "V2"}}]}})
        if url.endswith("/V2/video_insights"):
            asked.append(p["metric"])
            if p["metric"] == "blue_reels_play_count":
                return R({"data": [{"name": p["metric"], "values": [{"value": 901}]}]})
            raise ApiError("400 (#100) not a valid insights metric")
        raise AssertionError(url)
    monkeypatch.setattr(c, "request", fake)
    out = c.fetch_facebook_page(accounts()["fb_davidpagina"])
    assert out["followers"] == 0 and "note" not in out
    a, b = out["posts"]
    assert a["reach"] == 904 and b["reach"] == 890 and b["views"] == 901
    for bad in ("post_impressions_unique", "post_impressions_organic_unique", "post_impressions",
                "total_video_views_unique"):
        assert bad not in asked


def test_home_hides_accounts_without_metrics_api(monkeypatch, tmp_path):
    import sys
    sys.path.insert(0, "tests")
    from fastapi.testclient import TestClient
    from test_users import _login, _setup_admin
    import carretos_social.web.app as app_mod
    monkeypatch.setenv("SETUP_CODE", "codigo-teste")
    monkeypatch.setenv("DICTATION_PRELOAD", "0")
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "ROOT", tmp_path)
    monkeypatch.setattr(app_mod.jobs, "start_worker", lambda: None)
    cl = TestClient(app_mod.app)
    _setup_admin(cl)
    _login(cl, "david", "segredo123")
    page = cl.get("/").text
    table = page.split("Comparação entre redes", 1)[1].split("Desempenho (30 dias)", 1)[0]
    assert "/metricas/atualizar/fb_davidcarreto" not in table and "/metricas/atualizar/fb_carretosgroup" in table
    assert "Perfis pessoais do Facebook não têm métricas disponíveis (limitação da Meta)." in table
