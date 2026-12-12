"""O Studio é uma ferramenta interna: não pode aparecer nos motores de pesquisa (12/12/2026)."""


def _client(tmp_path, monkeypatch, logged_in=False):
    from fastapi.testclient import TestClient
    import carretos_social.web.app as app_mod
    monkeypatch.setattr(app_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(app_mod, "ROOT", tmp_path)
    monkeypatch.setenv("SETUP_CODE", "codigo-teste")
    monkeypatch.setenv("DICTATION_PRELOAD", "0")
    monkeypatch.delenv("DASHBOARD_PASSWORD", raising=False)
    c = TestClient(app_mod.app)
    c.post("/configurar", data={"codigo": "codigo-teste", "admin_password": "segredo123", "admin_email": "d@e.pt"})
    if logged_in:
        c.post("/login", data={"username": "david", "password": "segredo123"})
    return c


META = '<meta name="robots" content="noindex, nofollow">'


def test_robots_txt_is_a_real_file_not_the_login_page(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    r = c.get("/robots.txt", follow_redirects=False)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    # fase 1: rastreio permitido, para o Google ver o noindex (a fase 2 passa a «Disallow: /»)
    assert r.text == "User-agent: *\nDisallow:\n"
    assert "<html" not in r.text.lower()


def test_html_pages_carry_header_and_meta(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    for path in ("/login", "/recuperar", "/sobre", "/privacidade", "/termos"):
        r = c.get(path, follow_redirects=False)
        assert r.status_code == 200, path
        assert r.headers.get("x-robots-tag") == "noindex, nofollow", path
        assert r.text.count(META) == 1, path               # só uma vez, mesmo onde o modelo já a tinha
    # página inicial sem sessão (como o Google a vê): redireciona para o login, que já vem marcada
    c.cookies.clear()
    r = c.get("/", follow_redirects=True)
    assert r.url.path == "/login" and r.headers.get("x-robots-tag") == "noindex, nofollow" and META in r.text


def test_logged_in_pages_and_404_carry_header_and_meta(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch, logged_in=True)
    r = c.get("/")
    assert r.status_code == 200 and r.headers.get("x-robots-tag") == "noindex, nofollow" and META in r.text
    r = c.get("/post/99999")
    assert r.status_code == 404 and r.headers.get("x-robots-tag") == "noindex, nofollow" and META in r.text


def test_non_html_responses_untouched(tmp_path, monkeypatch):
    c = _client(tmp_path, monkeypatch)
    r = c.get("/robots.txt")
    assert "x-robots-tag" not in r.headers
