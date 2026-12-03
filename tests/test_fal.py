"""fal.ai (03/12/2026): FAL_KEY no ⚙, chamadas só por IPv4, gasto do mês contado pelo Studio, aviso 80 %, bloqueio 100 %."""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from tests.test_users import _login, _setup_admin, client  # noqa: F401  (fixture)

NOW = datetime(2026, 12, 3, 10, 0, tzinfo=ZoneInfo("Europe/Lisbon"))


class _Resp:
    def __init__(self, data, status=200, text=None):
        self._d, self.status_code, self.text = data, status, text if text is not None else str(data)

    def json(self):
        return self._d


class _Sess:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def request(self, method, url, headers=None, json=None, timeout=None):
        self.calls.append((method, url, headers, json))
        return self.responses.pop(0)

    def get(self, url, timeout=None):
        return _Resp({}, text="2.29.177.117")


@pytest.fixture
def fal(monkeypatch, tmp_path):
    monkeypatch.setenv("FAL_KEY", "abcd1234-ef56:0123456789abcdef0123")
    from carretos_social.media import fal as f
    return f


def test_ipv4_adapter_binds_ipv4_source():
    from carretos_social.media import fal
    s = fal.session_v4()
    ad = s.get_adapter("https://fal.run/x")
    assert isinstance(ad, fal._IPv4Adapter)
    assert ad.poolmanager.connection_pool_kw.get("source_address") == ("0.0.0.0", 0)


def test_key_sent_in_header_and_never_in_errors(fal):
    s = _Sess([_Resp({}, 401, text="Unauthorized key abcd1234-ef56:0123456789abcdef0123")])
    with pytest.raises(fal.FalError) as e:
        fal.run_sync("fal-ai/flux/schnell", {"prompt": "x"}, session=s)
    assert s.calls[0][2]["Authorization"] == "Key abcd1234-ef56:0123456789abcdef0123"
    assert "0123456789abcdef0123" not in str(e.value)


def test_ip_refused_is_explained(fal):
    s = _Sess([_Resp({}, 403, text='{"detail": "IP address not permitted by allowlist"}')])
    with pytest.raises(fal.FalError) as e:
        fal.run_sync("fal-ai/flux/schnell", {"prompt": "x"}, session=s)
    assert "lista de IPs" in str(e.value) and "2.29.177.117" in str(e.value)


def test_budget_warn_80_and_block_100(fal, monkeypatch):
    sent = []
    monkeypatch.setattr("carretos_social.notify.send", lambda t, **k: sent.append(t))
    monkeypatch.setenv("FAL_TETO_USD", "60")
    fal.record("teste", "fal-ai/flux-lora", 40, now=NOW)
    assert sent == []
    fal.record("teste", "fal-ai/flux-lora", 9, now=NOW)            # 49 USD = 82 %
    assert len(sent) == 1 and "82%" in sent[0] and "49.00 de 60.00 USD" in sent[0]
    fal.record("teste", "fal-ai/flux-lora", 1, now=NOW)             # não repete o aviso dos 80 %
    assert len(sent) == 1
    with pytest.raises(fal.BudgetError) as e:
        fal.check_budget(15, now=NOW)                                # 50 + 15 > 60
    assert "passaria o teto" in str(e.value)
    fal.record("teste", "fal-ai/flux-lora", 10, now=NOW)            # 60 USD = 100 %
    assert len(sent) == 2 and "bloqueada" in sent[1]
    with pytest.raises(fal.BudgetError) as e:
        fal.check_budget(0.01, now=NOW)
    assert "já chegou ao teto" in str(e.value)
    assert fal.month_spent(NOW) == 60
    assert fal.month_spent(datetime(2027, 1, 1, tzinfo=ZoneInfo("Europe/Lisbon"))) == 0   # mês novo


def test_cap_default_and_comma(fal, monkeypatch):
    monkeypatch.delenv("FAL_TETO_USD", raising=False)
    assert fal.cap() == 60
    monkeypatch.setenv("FAL_TETO_USD", "75,5")
    assert fal.cap() == 75.5


def test_queue_polls_until_completed(fal):
    s = _Sess([_Resp({"request_id": "r1", "status_url": "https://queue.fal.run/m/requests/r1/status",
                      "response_url": "https://queue.fal.run/m/requests/r1"}),
               _Resp({"status": "IN_QUEUE"}), _Resp({"status": "IN_PROGRESS"}), _Resp({"status": "COMPLETED"}),
               _Resp({"video": {"url": "https://v3.fal.media/x.mp4"}})])
    out = fal.run_queue("m", {"a": 1}, session=s, sleep=lambda x: None)
    assert out["video"]["url"].endswith("x.mp4") and len(s.calls) == 5


def test_test_call_records_cost(fal):
    s = _Sess([_Resp({"images": [{"url": "https://v3.fal.media/t.jpg"}]})])
    r = fal.test_call(session=s)
    assert r["ok"] and r["ipv4"] == "2.29.177.117" and r["usd"] > 0
    assert fal.month_spent() == r["usd"]


def test_config_page_shows_fal_card_without_key(client, fal):  # noqa: F811
    _setup_admin(client)
    _login(client, "david", "segredo123")
    page = client.get("/configurar").text
    assert "fal.ai · chave (FAL_KEY" in page and "fal.ai · teto mensal" in page
    assert "✓ definida" in page and "60.00 USD" in page and "Testar o fal.ai" in page
    assert "0123456789abcdef0123" not in page


def test_config_rejects_bad_fal_key_format():
    from carretos_social.web.app import _bad_key
    assert _bad_key("FAL_KEY", "abcd1234-ef56:0123456789abcdef0123") is None
    assert _bad_key("FAL_KEY", "david@example.com") is not None
    assert _bad_key("FAL_TETO_USD", "60") is None and _bad_key("FAL_TETO_USD", "sessenta") is not None
