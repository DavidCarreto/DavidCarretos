"""Telegram do David: TODOS os comentários das contas da equipa (Carretos Group e AURON), com o que aconteceu."""
import pytest


@pytest.fixture
def tg(monkeypatch):
    from carretos_social import inbox, poucos_canais as pc
    out = []
    monkeypatch.setattr(inbox, "_tg", lambda text, buttons=None, silent=False: out.append((text, silent)))
    monkeypatch.setattr(inbox, "_send", lambda acc, row, res: "R1")
    monkeypatch.setattr(inbox, "answered_elsewhere", lambda acc, row: None)
    monkeypatch.setattr(inbox, "fetch_post_text", lambda acc, ctx: "")
    monkeypatch.setattr(inbox, "team_replied", lambda acc, row: False)
    monkeypatch.setattr(inbox, "in_fb_group", lambda acc, row: False)
    pc.set_enabled(True, by="teste")
    return out


def _item(acc_id, network, text, author="Rui", author_id="u1", ext=None):
    from carretos_social import inbox
    return inbox.receive_items([{"account_id": acc_id, "network": network, "kind": "comment",
                                 "external_id": ext or f"{acc_id}-{text}-{author_id}", "author_id": author_id,
                                 "author": author, "text": text, "context": "POST1", "own": "PAGE"}],
                               background=False)[0]


def test_team_accounts_cover_carretos_and_auron_only():
    from carretos_social import inbox
    from carretos_social.config import accounts
    accs = accounts()
    for a in ("ig_carretosgroup", "fb_carretosgroup", "tt_carretosgroup", "li_carretosgroup", "yt_carretosgroup",
              "ig_auron", "fb_auron"):
        assert inbox.all_team_comments(accs[a]), a
    for a in ("ig_davidcarreto", "fb_davidpagina", "tt_davidcarreto"):
        assert not inbox.all_team_comments(accs[a]), a


def test_waiting_comment_reaches_david_with_what_happened(tg, monkeypatch):
    from carretos_social import inbox
    monkeypatch.setattr(inbox, "compose", lambda *a, **k: {"intent": "polemica", "categoria": "polemica",
                                                            "reply": "Obrigado pelo comentário.", "confianca": "baixa"})
    _item("ig_carretosgroup", "instagram", "Cambqda de ladrões", author="joao_x")
    text, silent = tg[-1]
    assert "APROVAR" in text and "Carretos Group" in text and "Instagram" in text
    assert "@joao_x" in text and "Cambqda de ladrões" in text and "Proposta" in text and not silent


def test_auto_reply_reaches_david_with_the_reply(tg, monkeypatch):
    from carretos_social import inbox
    inbox.save_account_settings("fb_auron", mode="simples")
    monkeypatch.setattr(inbox, "compose", lambda *a, **k: {"intent": "elogio", "categoria": "elogio",
                                                            "reply": "Obrigado, Ana!", "private_reply": "",
                                                            "confianca": "alta"})
    _item("fb_auron", "facebook", "Muito bom!", author="Ana")
    text, _ = tg[-1]
    assert "Respondido sozinho" in text and "AURON" in text and "Ana" in text and "Obrigado, Ana!" in text


def test_ignored_at_entry_reaches_david_with_reason(tg):
    from carretos_social import inbox
    inbox.save_account_settings("li_carretosgroup", enabled=False)
    iid = _item("li_carretosgroup", "linkedin", "Parabéns pela equipa", author="Marta Silva")
    from carretos_social.db import connect
    with connect() as conn:
        assert conn.execute("SELECT status FROM inbox WHERE id=?", (iid,)).fetchone()[0] == "desligado"
    text, silent = tg[-1]
    assert "Ignorado" in text and "Porquê: respostas automáticas desligadas" in text and "Marta Silva" in text
    assert silent                                                       # informação: sem som


def test_personal_account_ignored_at_entry_does_not_add_aviso(tg):
    from carretos_social import inbox
    inbox.save_account_settings("ig_davidcarreto", enabled=False)
    _item("ig_davidcarreto", "instagram", "olá", author="x")
    assert tg == []


def test_definicoes_avisos_shows_the_rule(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    from carretos_social.web import definicoes
    row = next(r for r in definicoes.sec_avisos() if r["nome"].startswith("Comentários das contas da equipa"))
    assert "Carretos Group (Instagram, Facebook, TikTok, LinkedIn, YouTube)" in row["estado"]
    assert "AURON (Instagram, Facebook)" in row["estado"] and "ignorado e porquê" in row["estado"]
