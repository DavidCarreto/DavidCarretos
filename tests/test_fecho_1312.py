"""«Fechar tudo o que falta» (13/12/2026): texto do ⚙ em todos os processos, erro «falhou: None», palavras
proibidas nos textos públicos, estado real do TikTok/YouTube e destino do Telegram."""
import json
import os

import pytest


def test_envfile_first_request_always_reloads(tmp_path, monkeypatch):
    from carretos_social import envfile
    env = tmp_path / ".env"
    env.write_text("POUCOS_CANAIS_TEXTO=novo\n", encoding="utf-8")
    monkeypatch.setenv("POUCOS_CANAIS_TEXTO", "antigo")        # o processo arrancou com o texto antigo
    envfile._SEEN.pop(str(env), None)
    assert envfile.refresh_if_changed(tmp_path) is True
    assert os.environ["POUCOS_CANAIS_TEXTO"] == "novo"
    assert envfile.refresh_if_changed(tmp_path) is False       # sem mudanças: não relê outra vez


def test_http_request_with_zero_retries_still_sends(monkeypatch):
    from carretos_social import http

    calls = []

    class R:
        status_code = 200
        text = "{}"
        ok = True

        def json(self):
            return {}

        def raise_for_status(self):
            return None

    def fake(*a, **k):
        calls.append(a)
        return R()
    import requests
    monkeypatch.setattr(requests, "request", fake)
    monkeypatch.setattr(requests.Session, "request", lambda self, *a, **k: fake(*a, **k), raising=False)
    http.request("GET", "https://graph.facebook.com/v24.0/me/messenger_profile", retries=0)
    assert len(calls) == 1


def test_meta_error_text_is_understandable():
    from carretos_social.poucos_canais import meta_error_text
    exc = RuntimeError('GET https://graph.facebook.com/x falhou: 400 {"error":{"message":"Error validating access '
                       'token: Session has expired","type":"OAuthException","code":190}}')
    t = meta_error_text(exc)
    assert "None" not in t and ("expir" in t.lower() or "token" in t.lower())


def test_greeting_and_wa_line_without_forbidden_words():
    from carretos_social import poucos_canais as pc
    from carretos_social.comment_rule import SECOND_WA
    assert pc.DEFAULT_GREETING == ("Olá {{user_first_name}}! Para tratarmos do seu pedido, fale connosco no WhatsApp "
                                   "211 45 46 46.")
    for t in (pc.DEFAULT_TEXT, pc.DEFAULT_GREETING, pc.DEFAULT_REMINDER, pc.DEFAULT_COMMENT, pc.WA_LINE, *SECOND_WA):
        assert not pc.PUBLIC_FORBIDDEN.search(t), t
    assert pc.PUBLIC_FORBIDDEN.search("tem resposta na hora") and pc.PUBLIC_FORBIDDEN.search("ligue 91 030 34 08")
    assert not pc.PUBLIC_FORBIDDEN.search("saiba o preço da revisão na hora")   # o benefício do preço continua


def test_forbidden_texts_in_settings_go_back_to_default(tmp_path, monkeypatch):
    from carretos_social import poucos_canais as pc
    (tmp_path / ".env").write_text("", encoding="utf-8")
    monkeypatch.setenv("POUCOS_CANAIS_SAUDACAO", "Olá! O nosso assistente responde 24 horas.")
    monkeypatch.setenv("POUCOS_CANAIS_LEMBRETE", "Fale connosco no WhatsApp 211 45 46 46 👉 {link}")
    assert pc.migrate_forbidden_texts(root=tmp_path) == ["POUCOS_CANAIS_SAUDACAO"]
    assert os.environ["POUCOS_CANAIS_SAUDACAO"] == pc.DEFAULT_GREETING
    assert "POUCOS_CANAIS_SAUDACAO=" in (tmp_path / ".env").read_text(encoding="utf-8")


def test_messages_page_texts():
    from pathlib import Path
    m = Path("carretos_social/web/templates/mensagens.html").read_text(encoding="utf-8")
    p = Path("carretos_social/web/templates/poucos_canais.html").read_text(encoding="utf-8")
    assert "link do assistente" not in m and "link do WhatsApp" in m
    assert "WhatsApp 24 horas" not in p and "encaminha para o WhatsApp 211 45 46 46" in p


def test_tiktok_status_linked_since_and_last_read(tmp_path, monkeypatch):
    from carretos_social import tiktok_business as ttb
    for k in ("TTB_TT_CARRETOSGROUP_REFRESH_TOKEN", "TTB_TT_CARRETOSGROUP_BUSINESS_ID", "TTB_TT_CARRETOSGROUP_LINKED_AT"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("TTB_APP_ID", "a")
    monkeypatch.setenv("TTB_APP_SECRET", "b")
    assert "Por ligar" in ttb.status("tt_carretosgroup")["text"]
    monkeypatch.setenv("TTB_TT_CARRETOSGROUP_REFRESH_TOKEN", "r")
    monkeypatch.setenv("TTB_TT_CARRETOSGROUP_BUSINESS_ID", "b1")
    monkeypatch.setenv("TTB_TT_CARRETOSGROUP_LINKED_AT", "2026-12-13T10:05")
    st = ttb.status("tt_carretosgroup")
    assert st["linked"] and "Ligada desde 13/12/2026 10:05" in st["text"] and "ainda sem leitura" in st["text"]
    (tmp_path / "tiktok_comentarios.json").write_text(json.dumps(
        {"accounts": {"tt_carretosgroup": {"at": 1765620000, "ok": True, "msg": "2 novo(s)"}}}), encoding="utf-8")
    st = ttb.status("tt_carretosgroup")
    assert "última leitura" in st["text"] and "2 novo(s)" in st["text"] and st["last_ok"] is True
    assert "Ainda não lidos" not in st["text"]


def test_tiktok_exchange_saves_linked_at(monkeypatch):
    from carretos_social import tiktok_business as ttb
    monkeypatch.setattr(ttb, "_token", lambda url, data: {"access_token": "x", "refresh_token": "r", "open_id": "o"})
    out = ttb.exchange("c", "https://x/cb", "tt_carretoclips")
    import re
    assert out["TTB_TT_CARRETOCLIPS_BUSINESS_ID"] == "o"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", out["TTB_TT_CARRETOCLIPS_LINKED_AT"])


def test_poucos_canais_tiktok_row_shows_real_state(monkeypatch):
    from carretos_social import poucos_canais as pc
    rows = [r for r in pc.survey(read_api=False) if r["acc"].platform == "tiktok" and r["canal"] == "Comentários"]
    assert rows and all("Ainda não lidos" not in r["existe"] and "TikTok for Business" in r["existe"] for r in rows)


def test_telegram_log_has_chat_tail(monkeypatch, tmp_path):
    from carretos_social import inbox, notify
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123456789")
    assert notify.chat_tail() == "…6789"
    inbox._log_aviso(491, "Carretos Group", "Facebook", "à espera", True)
    line = inbox.avisos_log(1)[0]["linha"]
    assert "#491" in line and "enviado para o chat …6789" in line and "123456789" not in line


def test_simulated_team_comment_aviso(capsys, monkeypatch):
    from carretos_social import cli
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    cli.main(["aviso-teste", "--conta", "fb_carretosgroup", "--texto", "Bom trabalho! 👏"])
    out = capsys.readouterr().out
    assert "🙈 <b>Ignorado</b>" in out and "Facebook" in out and "Porquê:" in out
