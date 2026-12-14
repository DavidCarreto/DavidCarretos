"""Ditado por microfone (14/12/2026): mensagens de erro distintas e cabeçalho Permissions-Policy."""
from pathlib import Path

MIC = Path(__file__).resolve().parents[1] / "carretos_social" / "web" / "static" / "mic.js"


def test_mic_js_distingue_erros():
    js = MIC.read_text(encoding="utf-8")
    for nome in ("NotAllowedError", "NotFoundError", "NotReadableError", "SecurityError", "OverconstrainedError"):
        assert nome in js
    assert "O Studio tem de abrir em https://" in js
    assert "Não foi encontrado nenhum microfone" in js
    assert "está a ser usado por outra aplicação" in js
    assert "audio/mp4" in js
    assert "Sem acesso ao microfone (autoriza nas definições do browser)." not in js


def test_html_permite_microfone(tmp_path, monkeypatch):
    import pytest
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    monkeypatch.setenv("DICTATION_PRELOAD", "0")
    import carretos_social.web.app as app_mod
    monkeypatch.setattr(app_mod.jobs, "start_worker", lambda: None)
    r = TestClient(app_mod.app).get("/login")
    assert r.headers.get("permissions-policy") == "microphone=(self)"
