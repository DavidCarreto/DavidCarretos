"""Métricas do YouTube (02/12/2026): por vídeo/Short e por canal (7/28/90 dias), «privado», «Voltar a ligar»."""
from datetime import date

import pytest

from tests.test_users import _login, _setup_admin, client  # noqa: F401  (fixture)


class _R:
    def __init__(self, data):
        self._d = data

    def json(self):
        return self._d


def _fake(analytics_error=None):
    calls = []

    def req(method, url, headers=None, params=None, retries=3, **k):
        calls.append((url, params))
        if url.endswith("/channels"):
            return _R({"items": [{"snippet": {"title": "Carretos Group"},
                                  "statistics": {"subscriberCount": "1234", "viewCount": "98765", "videoCount": "12"},
                                  "contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]})
        if url.endswith("/playlistItems"):
            return _R({"items": [{"contentDetails": {"videoId": "v1"}}, {"contentDetails": {"videoId": "v2"}}]})
        if url.endswith("/videos"):
            return _R({"items": [
                {"id": "v1", "snippet": {"title": "Revisão C220", "publishedAt": "2026-11-20T10:00:00Z"},
                 "statistics": {"viewCount": "500", "likeCount": "40", "commentCount": "5"},
                 "contentDetails": {"duration": "PT45S"}, "status": {"privacyStatus": "private"}},
                {"id": "v2", "snippet": {"title": "Caixa 7G explicada", "publishedAt": "2026-10-01T10:00:00Z"},
                 "statistics": {"viewCount": "2000", "likeCount": "90", "commentCount": "12"},
                 "contentDetails": {"duration": "PT8M10S"}, "status": {"privacyStatus": "public"}}]})
        if "youtubeanalytics" in url:
            if analytics_error:
                from carretos_social.http import ApiError
                raise ApiError(analytics_error)
            if params.get("dimensions") == "video":
                return _R({"columnHeaders": [{"name": n} for n in
                                             ["video", "views", "estimatedMinutesWatched", "averageViewDuration",
                                              "likes", "comments", "shares", "subscribersGained"]],
                           "rows": [["v1", 500, 210, 25, 40, 5, 7, 3], ["v2", 2000, 9000, 270, 90, 12, 15, 20]]})
            days = (date.fromisoformat(params["endDate"]) - date.fromisoformat(params["startDate"])).days + 1
            return _R({"columnHeaders": [{"name": n} for n in
                                         ["views", "estimatedMinutesWatched", "subscribersGained", "subscribersLost"]],
                       "rows": [[days * 10, days * 30, days, days // 7]]})
        raise AssertionError(url)
    return req, calls


@pytest.fixture
def yt(monkeypatch):
    monkeypatch.setenv("YT_CARRETOSGROUP_REFRESH_TOKEN", "r")
    monkeypatch.setenv("YT_CARRETOSGROUP_CHANNEL_ID", "UC1")
    monkeypatch.setattr("carretos_social.youtube_connect.headers", lambda acc: {"Authorization": "Bearer x"})
    from carretos_social.config import accounts, save_account_override
    save_account_override("yt_carretosgroup", status="ligada")        # como fica depois de «Ligar o YouTube»
    return accounts()["yt_carretosgroup"]


def test_collect_videos_and_channel_periods(yt):
    from carretos_social import youtube_metrics as ytm
    req, calls = _fake()
    out = ytm.collect(yt, request=req, today=date(2026, 12, 2))
    assert out["followers"] == 1234 and out["note"] == ""
    v1 = next(p for p in out["posts"] if p["remote_id"] == "v1")
    assert v1["privacy"] == "private" and v1["format"] == "reel" and v1["watch_minutes"] == 210
    assert v1["avg_view_seconds"] == 25 and v1["shares"] == 7 and v1["subs_gained"] == 3 and v1["likes"] == 40
    v2 = next(p for p in out["posts"] if p["remote_id"] == "v2")
    assert v2["format"] == "video" and v2["privacy"] == "public"
    st = ytm.state("yt_carretosgroup")
    assert st["subscribers"] == 1234 and st["analytics"] == "ok"
    assert st["periods"]["7"] == {"views": 70, "minutes": 210, "subs_gained": 7, "subs_lost": 1,
                                  "start": "2026-11-25", "end": "2026-12-01"}
    assert st["periods"]["28"]["views"] == 280 and st["periods"]["90"]["views"] == 900
    assert ytm.need_reconnect("yt_carretosgroup") == ""
    assert "YouTube · Carretos Group (7 dias): 70 visualizações, 3 h 30 min vistos, +6 subscritores" in ytm.weekly_line()


def test_missing_analytics_scope_asks_to_reconnect(yt):
    from carretos_social import youtube_metrics as ytm
    req, _ = _fake('GET https://youtubeanalytics.googleapis.com/v2/reports -> 403: {"error": {"code": 403, '
                   '"message": "Request had insufficient authentication scopes.", "status": "PERMISSION_DENIED"}}')
    out = ytm.collect(yt, request=req, today=date(2026, 12, 2))
    assert out["followers"] == 1234 and len(out["posts"]) == 2                 # os números da Data API ficam
    assert "Voltar a ligar" in out["note"] and "yt-analytics.readonly" in out["note"]
    assert "Voltar a ligar" in ytm.need_reconnect("yt_carretosgroup")


def test_analytics_api_disabled_only_warns(yt):
    from carretos_social import youtube_metrics as ytm
    req, _ = _fake("GET x -> 403: YouTube Analytics API has not been used in project 123 before or it is disabled")
    ytm.collect(yt, request=req, today=date(2026, 12, 2))
    st = ytm.state("yt_carretosgroup")
    assert st["analytics"] == "api_off" and "carretos-studio-youtube" in st["analytics_why"]
    assert ytm.need_reconnect("yt_carretosgroup") == ""


def test_missing_scope_at_link_time_asks_to_reconnect(yt):
    from carretos_social import youtube_metrics as ytm
    from carretos_social.config import save_account_override
    save_account_override("yt_carretosgroup", yt_missing_scopes="yt-analytics.readonly")
    assert "yt-analytics.readonly" in ytm.need_reconnect("yt_carretosgroup")


def test_sync_stores_youtube_metrics_and_page_shows_them(client, yt, monkeypatch):  # noqa: F811
    req, _ = _fake()
    monkeypatch.setattr("carretos_social.http.request", req)
    from carretos_social.analytics.analyzer import sync
    from carretos_social.db import connect
    with connect() as conn:
        st = sync(conn, ["yt_carretosgroup"])
        assert st["yt_carretosgroup"].startswith("ok — 2 publicações")
        r = conn.execute("SELECT watch_minutes, avg_view_seconds, subs_gained, privacy FROM metrics "
                         "WHERE account_id='yt_carretosgroup' AND remote_id='v1'").fetchone()
        assert tuple(r) == (210, 25, 3, "private")
    _setup_admin(client)
    _login(client, "david", "segredo123")
    page = client.get("/").text
    assert "▶ YouTube · " in page and "Revisão C220" in page and "privado" in page
    assert "Últimos 7 dias" in page and "Últimos 28 dias" in page and "Últimos 90 dias" in page
    assert "Duração média vista" in page and "0:25" in page and "3 h 30 min" in page
    assert "Comparação entre redes" in page                                    # as outras redes continuam
    # sem a permissão: «Voltar a ligar» na Visão e no cartão de Contas
    req2, _ = _fake("GET x -> 403: insufficient authentication scopes")
    monkeypatch.setattr("carretos_social.http.request", req2)
    with connect() as conn:
        sync(conn, ["yt_carretosgroup"])
    page = client.get("/").text
    assert "Voltar a ligar" in page and "yt-analytics.readonly" in page
    assert "Métricas do YouTube" in client.get("/contas").text


def test_weekly_summary_includes_youtube(yt, monkeypatch):
    from datetime import datetime
    from carretos_social import routine, youtube_metrics as ytm
    req, _ = _fake()
    ytm.collect(yt, request=req, today=date(2026, 12, 2))
    sent = []
    monkeypatch.setattr("carretos_social.notify.send", lambda t, **k: sent.append(t))
    routine.weekly_summary(datetime(2026, 12, 7, 9, 0))
    assert "YouTube · Carretos Group (7 dias)" in sent[-1]
