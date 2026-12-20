"""Modo inglês (20/12/2026): só para gravar os vídeos da revisão da app na Meta."""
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
    c.post("/login", data={"username": "david", "password": "segredo123"})
    return c


def test_portugues_por_omissao(client):
    page = client.get("/mensagens").text
    assert "Mensagens e comentários" in page and 'lang="pt-PT"' in page


def test_liga_e_desliga_o_ingles(client):
    client.get("/idioma?l=en")
    page = client.get("/mensagens").text
    assert "Messages and comments" in page and "Latest comments and messages" in page and 'lang="en"' in page
    assert "Mensagens e comentários" not in page
    contas = client.get("/contas").text
    assert "Check all connections now" in contas and "Facebook and Instagram (Meta)" in contas
    client.get("/idioma?l=pt")
    assert "Mensagens e comentários" in client.get("/mensagens").text


def test_scripts_ficam_iguais():
    from carretos_social.web.i18n_en import translate
    html = '<html lang="pt-PT"><p>Testar resposta</p><script>var x="Testar resposta";</script></html>'
    out = translate(html)
    assert "<p>Test a reply</p>" in out and 'var x="Testar resposta"' in out and 'lang="en"' in out
