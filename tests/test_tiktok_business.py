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
                                                "business_id": "TTB_TT_CARRETOSGROUP_BUSINESS_ID",
                                                "linked_at": "TTB_TT_CARRETOSGROUP_LINKED_AT"}
    assert tb.configured()
    url = tb.login_url("https://x/contas/tiktok-business/callback", "st123")
    q = parse_qs(urlparse(url).query)
    assert url.startswith("https://www.tiktok.com/v2/auth/authorize?")
    assert q == {"client_key": ["APP1"], "scope": [tb.SCOPES], "response_type": ["code"], "state": ["st123"],
                 "redirect_uri": ["https://x/contas/tiktok-business/callback"]}
    assert "scope=user.info.basic,user.info.username," in url and "comment.list.manage" in url
    assert "União Europeia" in tb.DM_NOTE and "app TikTok" in tb.DM_NOTE


def test_exchange_parses_tokens(ttb, monkeypatch):
    tb, calls = ttb
    env = tb.exchange("CODE", "https://x/cb", "tt_carretoclips")
    linked_at = env.pop("TTB_TT_CARRETOCLIPS_LINKED_AT")                # data da ligação (13/12/2026)
    assert linked_at[:2] == "20" and "T" in linked_at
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
    params = next(k["params"] for m, u, k in calls if u.endswith("/comment/list/"))
    assert params["sort_field"] == "create_time" and params["sort_order"] == "desc"     # os mais recentes primeiro
    c1 = next(i for i in items if i["external_id"] == "C1")
    assert c1 == {"account_id": "tt_carretosgroup", "network": "tiktok", "kind": "comment", "external_id": "C1",
                  "author_id": "U1", "author": "rui_m", "text": "Que máquina! 🔥", "context": "V1", "own": "BIZ1"}
    assert next(i for i in items if i["external_id"] == "C3")["context"] == "V1|C1"
    # os vídeos mais recentes, sejam de quando forem (14/12/2026: antes só os dos últimos 14 dias); header Access-Token
    vids = [k["params"]["video_id"] for m, u, k in calls if u.endswith("/comment/list/")]
    assert vids == ["V1", "V0"] and all(k["headers"]["Access-Token"] == "AT" for m, u, k in calls if "/business/" in u)
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 86400))
    assert {i["external_id"] for i in tb.poll("tt_carretosgroup", since)} == {"C1", "C3"}


def test_poll_all_feeds_inbox(ttb, monkeypatch):
    tb, _ = ttb
    import carretos_social.inbox as inbox
    _link(monkeypatch)
    got = []
    monkeypatch.setattr(inbox, "receive_items", lambda items, background=True: got.extend(items) or [1] * len(items))
    # 1.ª leitura sem data de ligação: as últimas 24 h (C1 e C3); o antigo (C5) e os da própria conta ficam de fora
    assert tb.poll_all(force=True) and {i["external_id"] for i in got} == {"C1", "C3"}
    got.clear()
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


PORTAL = ("https://www.tiktok.com/v2/auth/authorize?client_key=7715355412752515124&scope=user.info.basic,"
          "user.info.username,user.info.stats,user.info.profile,user.account.type,user.insights,comment.list,"
          "comment.list.manage,video.list,video.insights&response_type=code&redirect_uri=https://carretosstudio."
          "duckdns.org/contas/tiktok-business/callback")


def test_default_login_url_matches_portal(ttb, monkeypatch):
    tb, _ = ttb
    monkeypatch.setenv("TTB_APP_ID", "7715355412752515124")
    cb = "https://carretosstudio.duckdns.org/contas/tiktok-business/callback"
    q = parse_qs(urlparse(tb.login_url(cb, "s1")).query)
    portal = parse_qs(urlparse(PORTAL).query)
    assert {k: v for k, v in q.items() if k != "state"} == portal and q["state"] == ["s1"]


def test_ttb_auth_url_from_configurar(ttb, monkeypatch):
    tb, _ = ttb
    monkeypatch.setenv("TTB_AUTH_URL", PORTAL.replace("video.insights", "video.insights,extra.scope"))
    url = tb.login_url("https://novo/contas/tiktok-business/callback", "s2")
    q = parse_qs(urlparse(url).query)
    assert q["redirect_uri"] == ["https://novo/contas/tiktok-business/callback"] and q["state"] == ["s2"]
    assert q["scope"][0].endswith("video.insights,extra.scope") and q["client_key"] == ["7715355412752515124"]
    monkeypatch.setenv("TTB_AUTH_URL", "https://outro.exemplo/auth")             # só a base
    q = parse_qs(urlparse(tb.login_url("https://x/cb", "s3")).query)
    assert tb.login_url("https://x/cb", "s3").startswith("https://outro.exemplo/auth?")
    assert q["client_key"] == ["APP1"] and q["scope"] == [tb.SCOPES] and q["response_type"] == ["code"]


def test_code_from_v2_authorize_exchanged_and_renewed(ttb, monkeypatch):
    """O regresso de www.tiktok.com/v2/auth/authorize traz «code»: troca-se em /tt_user/oauth2/token/ (auth_code,
    redirect_uri igual ao da autorização) e renova-se em /tt_user/oauth2/refresh_token/."""
    tb, calls = ttb
    cb = "https://carretosstudio.duckdns.org/contas/tiktok-business/callback"
    env = tb.exchange("abc*1!xyz", cb, "tt_carretosgroup")
    m, u, k = calls[0]
    assert u.endswith("/open_api/v1.3/tt_user/oauth2/token/") and k["json"] == {
        "client_id": "APP1", "client_secret": "s" * 24, "grant_type": "authorization_code",
        "auth_code": "abc*1!xyz", "redirect_uri": cb}
    assert env["TTB_TT_CARRETOSGROUP_BUSINESS_ID"] == "BIZ1"
    tb._CACHE.clear()
    _link(monkeypatch)
    assert tb.access_token("tt_carretosgroup") == "AT"
    m, u, k = calls[-1]
    assert u.endswith("/open_api/v1.3/tt_user/oauth2/refresh_token/") and k["json"] == {
        "client_id": "APP1", "client_secret": "s" * 24, "grant_type": "refresh_token", "refresh_token": "RT"}


def test_web_flow_ligar_and_callback_with_code(tmp_path, monkeypatch):
    """Contas → «Ligar os comentários» vai para www.tiktok.com/v2/auth/authorize; o regresso com «code» liga a conta."""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    monkeypatch.delenv("DASHBOARD_PASSWORD", raising=False)
    monkeypatch.setenv("SETUP_CODE", "codigo-teste")
    monkeypatch.setenv("DICTATION_PRELOAD", "0")
    monkeypatch.setenv("TTB_APP_ID", "7715355412752515124")
    monkeypatch.setenv("TTB_APP_SECRET", "s" * 24)
    monkeypatch.delenv("TTB_AUTH_URL", raising=False)
    import carretos_social.envfile as envfile
    import carretos_social.web.app as app_mod
    from carretos_social import tiktok_business as tb
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "ROOT", tmp_path)
    monkeypatch.setattr(app_mod.jobs, "start_worker", lambda: None)
    (tmp_path / "ENDERECO_DASHBOARD.txt").write_text("https://carretosstudio.duckdns.org")
    got, saved = {}, {}
    monkeypatch.setattr(tb, "exchange", lambda code, cb, acc: got.update(code=code, cb=cb, acc=acc.id) or
                        {"TTB_TT_CARRETOSGROUP_REFRESH_TOKEN": "RT", "TTB_TT_CARRETOSGROUP_BUSINESS_ID": "B"})
    monkeypatch.setattr(tb, "test", lambda acc: (True, "ligado"))
    monkeypatch.setattr(envfile, "set_env", lambda d, root=None: saved.update(d))
    c = TestClient(app_mod.app)
    c.post("/configurar", data={"codigo": "codigo-teste", "admin_password": "segredo123",
                                "admin_email": "david@exemplo.pt"}, follow_redirects=False)
    r = c.get("/contas/tiktok-business/ligar?conta=tt_carretosgroup", follow_redirects=False)
    loc = r.headers["location"]
    q = parse_qs(urlparse(loc).query)
    assert loc.startswith("https://www.tiktok.com/v2/auth/authorize?") and q["response_type"] == ["code"]
    assert {k: v for k, v in q.items() if k != "state"} == parse_qs(urlparse(PORTAL).query)
    r = c.get("/contas/tiktok-business/callback", params={"code": "abc*1!", "state": q["state"][0],
                                                         "scopes": "comment.list"}, follow_redirects=False)
    assert r.status_code == 303 and "msg=" in r.headers["location"]
    assert got == {"code": "abc*1!", "cb": "https://carretosstudio.duckdns.org/contas/tiktok-business/callback",
                   "acc": "tt_carretosgroup"} and saved["TTB_TT_CARRETOSGROUP_BUSINESS_ID"] == "B"
