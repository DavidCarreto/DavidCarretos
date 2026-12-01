"""TikTok API for Business: comentários das contas da empresa (sem chamadas reais: o http é simulado)."""
import time
from urllib.parse import parse_qs, urlparse

import pytest


class R:
    def __init__(self, d):
        self._d = d

    def json(self):
        return self._d


@pytest.fixture
def ttb(monkeypatch):
    from carretos_social import tiktok_business
    import carretos_social.http as http
    monkeypatch.setenv("TTB_APP_ID", "APP1")
    monkeypatch.setenv("TTB_APP_SECRET", "s" * 24)
    monkeypatch.delenv("TTB_AUTH_URL", raising=False)
    tiktok_business._CACHE.clear()
    calls = []
    now = int(time.time())

    def fake(m, u, **k):
        calls.append((m, u, k))
        if u in (tiktok_business.TOKEN, tiktok_business.REFRESH):
            return R({"code": 0, "message": "OK", "data": {"access_token": "AT", "refresh_token": "RT",
                                                           "open_id": "BIZ1", "expires_in": 86400}})
        if u.endswith("/business/video/list/"):
            return R({"code": 0, "data": {"has_more": False, "videos": [
                {"item_id": "V1", "create_time": now - 3600, "caption": "AMG", "share_url": "https://t/v1"},
                {"item_id": "V0", "create_time": now - 60 * 86400}]}})
        if u.endswith("/business/comment/list/"):
            return R({"code": 0, "data": {"comments": [
                {"comment_id": "C1", "user_id": "U1", "username": "rui_m", "text": "Que máquina! 🔥",
                 "create_time": now - 600, "owner": False,
                 "reply_list": [{"comment_id": "C2", "user_id": "BIZ1", "username": "carretos_group",
                                 "text": "Obrigado!", "create_time": now - 300, "owner": True},
                                {"comment_id": "C3", "user_id": "U2", "username": "ana", "text": "Quanto custa?",
                                 "create_time": now - 200}]},
                {"comment_id": "C4", "user_id": "BIZ1", "text": "Fixado", "create_time": now - 100, "is_owner": True},
                {"comment_id": "C5", "user_id": "U3", "username": "velho", "text": "antigo",
                 "create_time": now - 40 * 86400}]}})
        if u.endswith("/business/comment/reply/create/"):
            return R({"code": 0, "data": {"comment_id": "R1"}})
        if u.endswith("/business/comment/delete/"):
            return R({"code": 0, "data": {}})
        if u.endswith("/business/get/"):
            return R({"code": 0, "data": {"display_name": "Carretos Group"}})
        return R({"code": 40001, "message": "não simulado"})
    monkeypatch.setattr(http, "request", fake)
    return tiktok_business, calls


def _link(monkeypatch, acc="tt_carretosgroup"):
    from carretos_social import tiktok_business
    names = tiktok_business.env_names(acc)
    monkeypatch.setenv(names["refresh_token"], "RT")
    monkeypatch.setenv(names["business_id"], "BIZ1")


def test_env_names_and_login_url(ttb):
    tb, _ = ttb
    assert tb.env_names("tt_carretosgroup") == {"refresh_token": "TTB_TT_CARRETOSGROUP_REFRESH_TOKEN",
                                                "business_id": "TTB_TT_CARRETOSGROUP_BUSINESS_ID"}
    assert tb.configured()
    url = tb.login_url("https://x/contas/tiktok-business/callback", "st123")
    q = parse_qs(urlparse(url).query)
    assert url.startswith(tb.AUTH) and q == {"app_id": ["APP1"], "state": ["st123"],
                                             "redirect_uri": ["https://x/contas/tiktok-business/callback"]}
    assert "União Europeia" in tb.DM_NOTE and "app TikTok" in tb.DM_NOTE


def test_exchange_parses_tokens(ttb, monkeypatch):
    tb, calls = ttb
    env = tb.exchange("CODE", "https://x/cb", "tt_carretoclips")
    assert env == {"TTB_TT_CARRETOCLIPS_REFRESH_TOKEN": "RT", "TTB_TT_CARRETOCLIPS_BUSINESS_ID": "BIZ1"}
    m, u, k = calls[0]
    assert m == "POST" and u == tb.TOKEN and k["json"]["auth_code"] == "CODE" and \
        k["json"]["grant_type"] == "authorization_code" and k["json"]["client_id"] == "APP1"
    assert tb.access_token("tt_carretoclips") == "AT" and len(calls) == 1     # ficou em memória


def test_exchange_top_level_token_and_refresh(ttb, monkeypatch):
    tb, calls = ttb
    import carretos_social.http as http
    import carretos_social.envfile as envfile
    saved = {}
    monkeypatch.setattr(envfile, "set_env", lambda d, root=None: saved.update(d))
    monkeypatch.setattr(http, "request", lambda m, u, **k: R({"code": 0, "access_token": "AT2",
                                                              "refresh_token": "RT2", "open_id": "B2"}))
    assert tb.exchange("C", "https://x/cb", "tt_carretosgroup")["TTB_TT_CARRETOSGROUP_BUSINESS_ID"] == "B2"
    tb._CACHE.clear()
    _link(monkeypatch)
    assert tb.access_token("tt_carretosgroup") == "AT2"
    assert saved == {"TTB_TT_CARRETOSGROUP_REFRESH_TOKEN": "RT2"}             # refresh token rodado guardado


def test_personal_account_refused(ttb, monkeypatch):
    tb, calls = ttb
    _link(monkeypatch, "tt_davidcarreto")
    assert not tb.linked("tt_davidcarreto") and tb.poll("tt_davidcarreto") == []
    with pytest.raises(ValueError):
        tb.exchange("C", "https://x/cb", "tt_davidcarreto")
    with pytest.raises(ValueError):
        tb.reply("tt_davidcarreto", {"context": "V1", "external_id": "C1"}, "olá")
    assert not tb.test("tt_davidcarreto")[0] and calls == []


def test_poll_items_format_skips_own_and_old(ttb, monkeypatch):
    tb, calls = ttb
    _link(monkeypatch)
    items = tb.poll("tt_carretosgroup")
    assert {i["external_id"] for i in items} == {"C1", "C3", "C5"}
    c1 = next(i for i in items if i["external_id"] == "C1")
    assert c1 == {"account_id": "tt_carretosgroup", "network": "tiktok", "kind": "comment", "external_id": "C1",
                  "author_id": "U1", "author": "rui_m", "text": "Que máquina! 🔥", "context": "V1", "own": "BIZ1"}
    assert next(i for i in items if i["external_id"] == "C3")["context"] == "V1|C1"
    # só o vídeo recente; header Access-Token
    vids = [k["params"]["video_id"] for m, u, k in calls if u.endswith("/comment/list/")]
    assert vids == ["V1"] and all(k["headers"]["Access-Token"] == "AT" for m, u, k in calls if "/business/" in u)
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 86400))
    assert {i["external_id"] for i in tb.poll("tt_carretosgroup", since)} == {"C1", "C3"}


def test_poll_all_feeds_inbox(ttb, monkeypatch):
    tb, _ = ttb
    import carretos_social.inbox as inbox
    _link(monkeypatch)
    got = []
    monkeypatch.setattr(inbox, "receive_items", lambda items, background=True: got.extend(items) or [1] * len(items))
    assert tb.poll_all(force=True) and got == []                             # 1.ª leitura: só daqui para a frente
    import json
    st = json.loads(tb._state_path().read_text())
    st["since"]["tt_carretosgroup"] = "2000-01-01T00:00:00"
    tb._state_path().write_text(json.dumps(st))
    lines = tb.poll_all(force=True)
    assert any("Carretos Group" in l for l in lines) and got and all(i["network"] == "tiktok" for i in got)
    assert tb.poll_all() == []                                                # intervalo mínimo


def test_reply_delete_exists_and_link(ttb, monkeypatch):
    tb, calls = ttb
    _link(monkeypatch)
    row = {"context": "V1|C1", "external_id": "C3", "account_id": "tt_carretosgroup"}
    assert tb.reply("tt_carretosgroup", row, "@ana Olá!") == "R1"
    m, u, k = calls[-1]
    assert m == "POST" and u.endswith("/business/comment/reply/create/") and \
        k["json"] == {"business_id": "BIZ1", "video_id": "V1", "comment_id": "C1", "text": "@ana Olá!"}
    tb.delete_reply("tt_carretosgroup", "V1", "R1")
    assert calls[-1][2]["json"] == {"business_id": "BIZ1", "comment_id": "R1", "video_id": "V1"}
    assert tb.comment_exists("tt_carretosgroup", row) is True
    assert tb.comment_exists("tt_carretosgroup", {"context": "V1", "external_id": "ZZ"}) is None
    assert tb.view_link(row) == "https://www.tiktok.com/@carretos_group/video/V1"
    assert tb.view_link("https://t/v1") == "https://t/v1"
    assert tb.test("tt_carretosgroup") == (True, "TikTok comentários («Carretos Group») ✓")


def test_error_code_raises(ttb, monkeypatch):
    tb, _ = ttb
    import carretos_social.http as http
    _link(monkeypatch)
    tb._CACHE["tt_carretosgroup"] = ("AT", time.time() + 999)
    monkeypatch.setattr(http, "request", lambda m, u, **k: R({"code": 40100, "message": "No permission"}))
    with pytest.raises(RuntimeError, match="No permission"):
        tb.reply("tt_carretosgroup", {"context": "V1", "external_id": "C1"}, "x")
    with pytest.raises(RuntimeError, match="No permission"):
        tb.exchange("C", "https://x/cb", "tt_carretosgroup")
    assert tb.comment_exists("tt_carretosgroup", {"context": "V1", "external_id": "C1"}) is None
