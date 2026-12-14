"""Caso real (13/12/2026, 23:50): o David comentou «como posso saber o preço da revisão?» num vídeo da @carretos_group
e todas as leituras diziam «0 novo(s)». Causas corrigidas a 14/12/2026:
- só se liam os vídeos dos últimos 14 dias (o vídeo comentado era mais antigo);
- só a 1.ª página de comentários, na ordem da TikTok (não os mais recentes primeiro);
- a 1.ª leitura contava só a partir dela própria (o que foi escrito entre a ligação e a 1.ª leitura ficava de fora).
O comentário recuperado entra, mas NUNCA tem resposta automática (só aprovação)."""
import json
import time
from datetime import datetime

import pytest

COMMENT = "como posso saber o preço da revisão?"


class R:
    def __init__(self, body):
        self._b = body

    def json(self):
        return self._b


def _ts(s):
    return int(datetime.fromisoformat(s).timestamp())


@pytest.fixture
def api(monkeypatch):
    from carretos_social import tiktok_business as tb
    import carretos_social.http as http
    monkeypatch.setenv("TTB_APP_ID", "APP1")
    monkeypatch.setenv("TTB_APP_SECRET", "s" * 24)
    monkeypatch.setenv("TTB_TT_CARRETOSGROUP_REFRESH_TOKEN", "RT")
    monkeypatch.setenv("TTB_TT_CARRETOSGROUP_BUSINESS_ID", "BIZ1")
    monkeypatch.delenv("TTB_TT_CARRETOSGROUP_LINKED_AT", raising=False)
    tb._CACHE.clear()
    refuse_sort = {"on": False}
    calls = []
    old_video = _ts("2026-10-20T18:00:00")               # mais de 14 dias antes
    # 35 comentários antigos com muitos «gostos» à frente (a TikTok ordena por gostos se não se pedir outra ordem)
    popular = [{"comment_id": f"P{i}", "user_id": f"U{i}", "username": f"fa{i}", "text": "top", "likes": 100 - i,
                "create_time": _ts("2026-10-21T10:00:00")} for i in range(35)]
    david = {"comment_id": "CD1", "user_id": "DAVID_PESSOAL", "username": "davidcarretos", "text": COMMENT,
             "create_time": _ts("2026-12-13T23:50:00"), "owner": False, "likes": 0}

    def fake(m, u, **k):
        calls.append((u, dict(k.get("params") or {})))
        if u in (tb.TOKEN, tb.REFRESH):
            return R({"code": 0, "data": {"access_token": "AT", "refresh_token": "RT", "expires_in": 86400}})
        if u.endswith("/business/video/list/"):
            return R({"code": 0, "data": {"has_more": False, "videos": [{"item_id": "VOLD", "create_time": old_video}]}})
        if u.endswith("/business/comment/list/"):
            p = k.get("params") or {}
            if "sort_field" in p and refuse_sort["on"]:
                return R({"code": 40002, "message": "invalid param sort_field"})
            ordered = [david] + popular if p.get("sort_field") == "create_time" else popular + [david]
            start = int(p.get("cursor") or 0)
            page = ordered[start:start + 30]
            return R({"code": 0, "data": {"comments": page, "has_more": start + 30 < len(ordered),
                                          "cursor": start + 30}})
        return R({"code": 40001, "message": "não simulado"})
    monkeypatch.setattr(http, "request", fake)
    return tb, calls, refuse_sort


def _old_state(tb, first_poll="2026-12-13T23:55:00"):
    tb._state_path().parent.mkdir(parents=True, exist_ok=True)
    tb._state_path().write_text(json.dumps({"last_poll": 0, "since": {"tt_carretosgroup": first_poll}}))


def test_comment_on_old_video_after_link_is_found(api):
    tb, calls, _ = api
    _old_state(tb)
    st = json.loads(tb._state_path().read_text())
    since = tb.start_of_reading("tt_carretosgroup", st)
    assert since < "2026-12-13T23:50:00"                   # o estado antigo (23:55) é corrigido
    res = tb.scan("tt_carretosgroup", since)
    hit = [i for i in res["items"] if i["text"] == COMMENT]
    assert hit and hit[0]["late"] is True and hit[0]["author"] == "davidcarretos"
    assert res["videos"][0]["id"] == "VOLD"
    assert all(i["text"] != COMMENT for i in tb.scan("tt_carretosgroup", "2026-12-13T23:55:00")["items"])


def test_falls_back_when_sort_refused_and_reads_page_two(api):
    tb, calls, refuse = api
    refuse["on"] = True
    res = tb.scan("tt_carretosgroup", "2026-12-13T00:00:00")
    assert any(i["text"] == COMMENT for i in res["items"])  # 2.ª página (o comentário novo estava em 36.º)
    assert not res["errors"]


def test_linked_at_is_the_start(api, monkeypatch):
    tb, _, _ = api
    monkeypatch.setenv("TTB_TT_CARRETOSGROUP_LINKED_AT", "2026-12-13T23:30")
    _old_state(tb)
    assert tb.start_of_reading("tt_carretosgroup", json.loads(tb._state_path().read_text())) == "2026-12-13T23:30"


def test_poll_all_delivers_but_never_auto_replies(api, monkeypatch):
    """O comentário entra no Studio e fica à espera de aprovação, mesmo em «Responder sozinho ao simples»."""
    tb, _, _ = api
    from carretos_social import inbox
    from carretos_social.db import connect
    _old_state(tb)
    sent, tg = [], []
    monkeypatch.setattr(tb, "reply", lambda *a, **k: sent.append(a) or "R1")
    monkeypatch.setattr(inbox, "_tg", lambda text, buttons=None, silent=False: tg.append(text))
    monkeypatch.setattr(inbox, "account_settings", lambda acc_id: {"enabled": True, "mode": "simples", "limit": 50})
    monkeypatch.setattr(inbox, "answered_elsewhere", lambda acc, row: None)
    monkeypatch.setattr(inbox, "fetch_post_text", lambda acc, ctx: "")
    from carretos_social import autoreply
    monkeypatch.setattr(inbox, "compose", lambda *a, **k: {"categoria": "pergunta", "intent": "preco",
                                                           "reply": "Fale connosco no WhatsApp 211 45 46 46."})
    monkeypatch.setattr(autoreply, "decide", lambda *a, **k: ("auto", "simples"))     # a IA diria «responder sozinho»
    lines = tb.poll_all(force=True)
    assert any("comentário(s) novo(s)" in l and "vídeo(s)" in l for l in lines)
    with connect() as conn:
        row = conn.execute("SELECT * FROM inbox WHERE external_id='CD1'").fetchone()
    assert row is not None and inbox.LATE_NOTE in (row["note"] or "")
    with connect() as conn:
        row = conn.execute("SELECT * FROM inbox WHERE external_id='CD1'").fetchone()
    assert sent == []                                       # nada foi respondido
    assert (row["approved_via"] or "") != "auto" and row["status"] != "respondido", dict(row)
