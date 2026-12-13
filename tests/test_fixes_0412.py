"""Correções de 03/12/2026: ZIP do treino acessível ao fal.ai, definições iguais em todos os processos, vídeos
das contas pessoais só com material do David, «tu» nas contas pessoais, estrela da Mercedes-Benz opcional."""
import json
import os
import time
from pathlib import Path

import pytest

from tests.test_users import _login, _setup_admin, client  # noqa: F401  (fixture)


class _Resp:
    def __init__(self, data, status=200):
        self._d, self.status_code, self.text = data, status, json.dumps(data)

    def json(self):
        return self._d


def test_publico_serves_zip_and_audio(client, tmp_path):  # noqa: F811
    pub = tmp_path / "publico"
    pub.mkdir()
    (pub / ("a" * 32 + ".zip")).write_bytes(b"PK")
    (pub / ("b" * 32 + ".wav")).write_bytes(b"RIFF")
    assert client.get("/publico/" + "a" * 32 + ".zip").status_code == 200
    assert client.get("/publico/" + "b" * 32 + ".wav").status_code == 200
    assert client.get("/publico/" + "c" * 32 + ".exe").status_code == 404


def test_upload_to_fal_storage(monkeypatch, tmp_path):
    monkeypatch.setenv("FAL_KEY", "abcd1234-ef56:0123456789abcdef0123")
    from carretos_social.media import fal
    calls = []

    class S:
        def request(self, method, url, headers=None, json=None, data=None, timeout=None):
            calls.append((method, url, json, headers))
            if method == "POST":
                return _Resp({"upload_url": "https://storage.example/put?sig=1",
                              "file_url": "https://v3.fal.media/files/zip/fotos.zip"})
            return _Resp({}, 200)
    f = tmp_path / "fotos_treino.zip"
    f.write_bytes(b"PK\x03\x04")
    url = fal.upload_file(f, session=S())
    assert url == "https://v3.fal.media/files/zip/fotos.zip"
    assert calls[0][1].startswith(fal.STORAGE_INITIATE) and calls[0][2]["content_type"] == "application/zip"
    assert calls[0][3]["Authorization"].startswith("Key ")
    assert calls[1][0] == "PUT" and calls[1][3]["Content-Type"] == "application/zip"


def test_upload_falls_back_to_public_url_only_if_reachable(monkeypatch, tmp_path):
    monkeypatch.setenv("FAL_KEY", "abcd1234-ef56:0123456789abcdef0123")
    from carretos_social.media import fal

    class S:
        def request(self, method, url, headers=None, json=None, data=None, timeout=None):
            return _Resp({"detail": "not found"}, 404)
    f = tmp_path / "x.zip"
    f.write_bytes(b"PK")
    monkeypatch.setattr("carretos_social.publishers.media_host.public_url", lambda p: "https://studio/publico/x.zip")
    monkeypatch.setattr("requests.head", lambda *a, **k: _Resp({}, 200))
    assert fal.upload_file(f, session=S()) == "https://studio/publico/x.zip"
    monkeypatch.setattr("requests.head", lambda *a, **k: _Resp({}, 404))
    with pytest.raises(fal.FalError):
        fal.upload_file(f, session=S())


def test_env_refresh_between_processes(tmp_path, monkeypatch):
    from carretos_social import envfile
    envfile._SEEN.clear()
    env = tmp_path / ".env"
    env.write_text("OUTRA=1\n")
    monkeypatch.delenv("FAL_KEY", raising=False)
    assert envfile.refresh_if_changed(tmp_path) is True           # 1.º pedido: relê sempre (13/12/2026)
    assert envfile.refresh_if_changed(tmp_path) is False          # depois: só quando o .env muda
    # outro processo guarda a chave no .env
    time.sleep(0.01)
    env.write_text("OUTRA=1\nFAL_KEY=abcd1234-ef56:0123456789abcdef0123\n")
    os.utime(env, (time.time() + 5, time.time() + 5))
    assert envfile.refresh_if_changed(tmp_path) is True
    assert os.environ["FAL_KEY"].startswith("abcd1234")
    assert envfile.refresh_if_changed(tmp_path) is False          # sem mudanças: não relê
    monkeypatch.delenv("FAL_KEY", raising=False)


def test_personal_account_uses_only_david_media(tmp_path, monkeypatch):
    from carretos_social.media import stock
    lib = tmp_path / "library"
    (lib / "david").mkdir(parents=True)
    (lib / "david" / "david_palestra.jpg").write_bytes(b"x")
    (lib / "david" / "david_escritorio.jpg").write_bytes(b"x")
    monkeypatch.setattr(stock, "LIBRARY", lib)
    monkeypatch.setattr(stock, "OWN_DIR", lib / "david")
    monkeypatch.setattr(stock, "pixabay_video", lambda *a, **k: pytest.fail("Pixabay numa conta pessoal"))
    monkeypatch.setattr(stock, "pixabay_photo", lambda *a, **k: pytest.fail("Pixabay numa conta pessoal"))
    got = stock.find_own("risk business chart")
    assert got.parent.name == "david"
    other = stock.find_own("risk business chart", used={str(got)})
    assert other != got


def test_voice_label_and_tu_rule(monkeypatch):
    from carretos_social import cli
    from carretos_social.config import account
    from carretos_social.content import ai
    from carretos_social.media import voice
    monkeypatch.setattr(voice, "narrator", lambda n, test=False: {"engine": "elevenlabs"})
    monkeypatch.setattr(voice, "choices", lambda: [{"id": "david_elevenlabs", "label": "David Carreto (ElevenLabs)"}])
    assert cli._voice_used("david_elevenlabs") == "David Carreto (ElevenLabs)"
    monkeypatch.setattr(voice, "narrator", lambda n, test=False: {"engine": "piper"})
    assert cli._voice_used("david_elevenlabs").startswith("Voz genérica")
    line = ai._account_line(account("ig_davidcarreto"))
    assert "«tu»" in line and "você" in line
    assert "«tu»" not in ai._account_line(account("ig_carretosgroup"))


def test_post_page_shows_voice(client):  # noqa: F811
    from carretos_social.db import add_post, connect
    _setup_admin(client)
    _login(client, "david", "segredo123")
    with connect() as conn:
        pid = add_post(conn, account_id="ig_davidcarreto", format="reel", title="t", caption="c", status="draft",
                       script=json.dumps({"locucao": "David Carreto (ElevenLabs)",
                                          "fundos": {"do_david": 6, "banco_imagens": 0, "cenas": 6,
                                                     "so_material_do_david": True}}))
    page = client.get(f"/post/{pid}").text
    assert "Locução: <b>David Carreto (ElevenLabs)</b>" in page and "6 de 6 cenas com fotos/vídeos do David" in page


def test_mercedes_star_never(monkeypatch):
    from carretos_social.media import fal_video, rosto
    monkeypatch.setenv("FAL_ESTRELA_MERCEDES", "sim")             # mesmo que alguém o ponha no .env
    p = rosto.prompt_for("sitting in a parked Mercedes-Benz car")
    assert "never the Mercedes-Benz star" in p and "three-pointed" not in p
    assert "Mercedes-Benz star emblem" in fal_video.NEGATIVE
    from carretos_social.web.app import CONFIG_FIELDS
    assert not [k for k, *_ in CONFIG_FIELDS if "ESTRELA" in k]
