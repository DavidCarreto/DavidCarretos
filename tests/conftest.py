import pytest


@pytest.fixture(autouse=True)
def tmp_data(tmp_path, monkeypatch):
    import carretos_social.config as cfg
    import carretos_social.db as db
    monkeypatch.setattr(cfg, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "DATA_DIR", tmp_path)
    from carretos_social.media import music_library as ml   # nos testes não se geram as faixas «Impacto» em fundo
    monkeypatch.setattr(ml, "_ensure_impact_background", lambda: None)
    yield tmp_path
