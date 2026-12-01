"""Avisos de mensagens privadas do LinkedIn lidas dos emails de notificação (PT/EN/InMail, repetição, recuperação)."""
import socket
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import format_datetime

import pytest

from carretos_social import linkedin_mail, notify


def mk(subject, body="", frm="LinkedIn <messages-noreply@linkedin.com>", html=None, mid="<x@linkedin.com>",
       when=None, cte=None):
    m = EmailMessage()
    m["From"], m["Subject"], m["Message-ID"] = frm, subject, mid
    m["Date"] = format_datetime(when or datetime.now(timezone.utc) - timedelta(hours=1))
    if html is not None and not body:
        m.set_content(html, subtype="html", cte=cte) if cte else m.set_content(html, subtype="html")
    else:
        m.set_content(body, cte=cte) if cte else m.set_content(body)
        if html is not None:
            m.add_alternative(html, subtype="html")
    return m


@pytest.mark.parametrize("subject,name", [
    ("Ericka Schaitl sent you a message", "Ericka Schaitl"),
    ("New message from Iuri Calado", "Iuri Calado"),
    ("Gautam Priyadarshi just messaged you", "Gautam Priyadarshi"),
    ("Mike Okimoto sent you an InMail", "Mike Okimoto"),
    ("Ana Costa enviou-lhe uma mensagem", "Ana Costa"),
    ("Rui Lopes enviou-te uma mensagem", "Rui Lopes"),
    ("Nova mensagem de João Simões", "João Simões"),
    ("Marta Reis enviou-lhe um InMail", "Marta Reis"),
])
def test_parse_named_subjects_pt_en_inmail(subject, name):
    info = linkedin_mail.parse_message_email(mk(subject, f"{name}\nOlá David, gostava de falar sobre a oficina.\nResponder"))
    assert info and info["name"] == name and info["preview"] == "Olá David, gostava de falar sobre a oficina."


@pytest.mark.parametrize("subject", ["You have a new message", "Tem uma nova mensagem", "Tens uma nova mensagem",
                                     "InMail: proposta de colaboração"])
def test_parse_generic_subjects_use_from_display_name(subject):
    info = linkedin_mail.parse_message_email(mk(subject, "Bom dia, podemos marcar uma reunião?",
                                                frm='"Ericka Schaitl via LinkedIn" <messages-noreply@linkedin.com>'))
    assert info and info["name"] == "Ericka Schaitl" and "reunião" in info["preview"]


def test_parse_subject_is_preview_and_encoded_html_only():
    # assunto codificado (=?UTF-8?B?…?=), só HTML em base64, remetente "Nome (via LinkedIn)"
    m = mk("Olá David, ainda tem vagas para o curso de mecânica?", html=(
        "<html><head><style>p{color:red}</style></head><body><table><tr><td>Iuri Calado</td></tr>"
        "<tr><td>Formador na Escola X</td></tr><tr><td><p>Olá&nbsp;David, ainda tem vagas para o curso?</p></td></tr>"
        "<tr><td><a href='https://www.linkedin.com/messaging/thread/77/?trk=a'>Responder</a></td></tr></table></body></html>"),
        frm="Iuri Calado (via LinkedIn) <messages-noreply@linkedin.com>", cte="base64")
    raw = m.as_bytes()
    assert b"=?utf-8?" in raw.lower() and b"<table>" not in raw         # está mesmo codificado
    import email
    info = linkedin_mail.parse_message_email(email.message_from_bytes(raw))
    assert info["name"] == "Iuri Calado" and info["preview"] == "Olá David, ainda tem vagas para o curso?"
    assert info["link"] == "https://www.linkedin.com/messaging/thread/77/"


def test_parse_quoted_printable_body():
    m = mk("Gautam Priyadarshi sent you a message", "Gautam Priyadarshi\nHello David, can we discuss a partnership for çàé parts?",
           cte="quoted-printable")
    assert b"=C3=A7" in m.as_bytes()
    import email
    info = linkedin_mail.parse_message_email(email.message_from_bytes(m.as_bytes()))
    assert info["preview"].startswith("Hello David") and "çàé" in info["preview"] and info["kind"] == "parceria"


@pytest.mark.parametrize("frm,subject,body", [
    ("LinkedIn <invitations@linkedin.com>", "Ana Costa wants to connect", "Accept invitation · Enviar mensagem"),
    ("LinkedIn <invitations@linkedin.com>", "Convite para se ligar a Ana Costa", "Aceitar"),
    ("LinkedIn <jobs-noreply@linkedin.com>", "Novas vagas para si", "Vagas de mecânico · linkedin.com"),
    ("LinkedIn <notifications-noreply@linkedin.com>", "5 people viewed your profile", "See who viewed"),
    ("LinkedIn <notifications-noreply@linkedin.com>", "O seu resumo semanal", "Enviar mensagem a Ana"),
    ("LinkedIn <messages-noreply@linkedin.com>", "Ana Costa está em alta na sua rede", "Enviar mensagem"),
    ("LinkedIn <messages-noreply@linkedin.com>", "People you may know: Ana Costa", "Message"),
    ("Banco <info@banco.pt>", "Ana enviou-lhe uma mensagem", "nada do LinkedIn"),
])
def test_non_message_emails_ignored(frm, subject, body):
    assert linkedin_mail.parse_message_email(mk(subject, body, frm=frm)) is None


# ------------------------------------------------------------------ leitura da caixa (IMAP falso)
@pytest.fixture
def imap_env(monkeypatch, tmp_path):
    monkeypatch.setattr(linkedin_mail._cfg, "DATA_DIR", tmp_path)
    for k, v in {"LINKEDIN_EMAILS_ATIVO": "sim", "IMAP_HOST": "imap.exemplo.pt", "IMAP_USER": "studio@exemplo.pt",
                 "IMAP_PASSWORD": "x"}.items():
        monkeypatch.setenv(k, v)
    # ativado agora: os emails dos últimos dias só passam pela recuperação (CATCHUP_DAYS)
    (tmp_path / "linkedin_emails_ativacao.txt").write_text(datetime.now(timezone.utc).isoformat(timespec="seconds"))
    sent = []
    monkeypatch.setattr(notify, "send", lambda t, buttons=None: sent.append(t))
    monkeypatch.setattr(linkedin_mail.time, "sleep", lambda s: None)
    return sent


class FakeBox:
    """IMAP com UID: guarda as pesquisas feitas e os emails apagados."""
    mails: dict = {}
    searches: list = []
    deleted: list = []
    fail_connects = 0
    connects = 0
    timeouts: list = []

    def __init__(self, host, port, timeout=0):
        FakeBox.connects += 1
        FakeBox.timeouts.append(timeout)
        if FakeBox.fail_connects:
            FakeBox.fail_connects -= 1
            raise socket.timeout("The read operation timed out")

    def login(self, u, p): pass
    def select(self, box): return "OK", [b"1"]
    def response(self, code): return code, [b"42"]
    def expunge(self): pass
    def logout(self): pass

    def uid(self, cmd, *args):
        if cmd == "SEARCH":
            FakeBox.searches.append(args[0])
            m = __import__("re").search(r"UID (\d+):\*", args[0])
            low = int(m.group(1)) if m else 0
            ids = [u for u in sorted(FakeBox.mails) if u >= low] or [max(FakeBox.mails)]   # como o IMAP: n:* dá o último
            return "OK", [" ".join(str(u) for u in ids).encode()]
        if cmd == "FETCH":
            return "OK", [(b"1 (UID x BODY[] {1}", FakeBox.mails[int(args[0])].as_bytes()), b")"]
        if cmd == "STORE":
            FakeBox.deleted.append(int(args[0]))
            return "OK", []
        raise AssertionError(cmd)


@pytest.fixture
def box(monkeypatch):
    FakeBox.mails, FakeBox.searches, FakeBox.deleted = {}, [], []
    FakeBox.fail_connects, FakeBox.connects, FakeBox.timeouts = 0, 0, []
    monkeypatch.setattr(linkedin_mail.imaplib, "IMAP4_SSL", FakeBox)
    return FakeBox


def test_catch_up_of_last_days_and_dedupe(imap_env, box):
    sent = imap_env
    day = datetime.now(timezone.utc) - timedelta(days=1)
    box.mails = {
        10: mk("Ericka Schaitl sent you a message", "Ericka Schaitl\nHi David, quick question.", mid="<e@l>", when=day),
        11: mk("Hi David, are you open to a call?", "", frm="Iuri Calado via LinkedIn <messages-noreply@linkedin.com>",
               mid="<i@l>", when=day),
        12: mk("Gautam Priyadarshi enviou-lhe uma mensagem", "Olá David, tudo bem consigo?", mid="<g@l>", when=day),
        13: mk("Mike Okimoto sent you an InMail", "Hello David, interested in your workshop.", mid="<m@l>", when=day),
        14: mk("Novas vagas para si", "vagas", frm="LinkedIn <jobs-noreply@linkedin.com>", mid="<j@l>", when=day),
    }
    lines = linkedin_mail.poll()
    assert "4 aviso(s)" in lines[0] and len(sent) == 4
    for n in ("Ericka Schaitl", "Iuri Calado", "Gautam Priyadarshi", "Mike Okimoto"):
        assert any(f"de {n}" in t for t in sent)
    assert box.deleted == [10, 11, 12, 13] and "SINCE" in box.searches[0] and "UID" not in box.searches[0]
    assert box.timeouts == [60]
    log = linkedin_mail.alerts_log()
    assert [e["name"] for e in log] == ["Mike Okimoto", "Gautam Priyadarshi", "Iuri Calado", "Ericka Schaitl"]
    assert all(e["ok"] and e["type"] == "aviso" for e in log) and log[2]["preview"] == "Hi David, are you open to a call?"
    assert len(linkedin_mail.pending_open()) == 4

    # leitura seguinte: só UIDs novos; o mesmo email (mesmo Message-ID) que volte a aparecer não dá novo aviso
    sent.clear()
    box.mails[15] = mk("Ericka Schaitl sent you a message", "Ericka Schaitl\nHi David, quick question.", mid="<e@l>", when=day)
    lines = linkedin_mail.poll()
    assert "UID 15:*" in box.searches[-1] and sent == [] and "0 aviso(s)" in lines[0]
    assert box.deleted[-1] == 15                          # já avisado: sai da caixa sem novo aviso
    assert len(linkedin_mail.alerts_log()) == 4 and len(linkedin_mail.pending_open()) == 4
    sent.clear()
    linkedin_mail.poll()                                   # nada de novo (o servidor devolve só o último UID)
    assert sent == []


def test_old_emails_before_activation_beyond_catch_up_not_alerted(imap_env, box):
    box.mails = {5: mk("Ana Costa enviou-lhe uma mensagem", "Olá David!", mid="<old@l>",
                       when=datetime.now(timezone.utc) - timedelta(days=10))}
    lines = linkedin_mail.poll()
    assert imap_env == [] and any("antigo" in l for l in lines)


def test_retry_on_timeout_then_works(imap_env, box, monkeypatch):
    monkeypatch.setenv("LINKEDIN_EMAILS_TIMEOUT", "90")
    box.fail_connects = 2
    box.mails = {1: mk("Ana Costa enviou-lhe uma mensagem", "Olá David, tudo bem?", mid="<a@l>")}
    lines = linkedin_mail.poll()
    assert box.connects == 3 and box.timeouts == [90, 90, 90] and "1 aviso(s)" in lines[0] and len(imap_env) == 1
    assert not any(e["type"] == "leitura" for e in linkedin_mail.alerts_log())


def test_timeout_after_all_retries_reported_once(imap_env, box, monkeypatch):
    box.fail_connects = 5
    box.mails = {1: mk("Ana Costa enviou-lhe uma mensagem", "Olá", mid="<a@l>")}
    with pytest.raises(RuntimeError, match="timed out.*3 tentativas"):
        linkedin_mail.poll()
    assert box.connects == 3
    box.fail_connects, box.connects = 5, 0
    lines = linkedin_mail.poll_safe()
    assert "erro" in lines[0] and box.connects == 3
    assert any("Não consegui ler" in t for t in imap_env)               # aviso de falha só depois das 3 tentativas
    errs = [e for e in linkedin_mail.alerts_log() if e["type"] == "leitura"]
    assert len(errs) == 2 and not errs[0]["ok"] and "timed out" in errs[0]["error"]


def test_telegram_failure_logged_and_retried_without_duplicate(imap_env, box, monkeypatch):
    box.mails = {1: mk("Ana Costa enviou-lhe uma mensagem", "Olá David, tudo bem?", mid="<a@l>")}

    def boom(t, buttons=None):
        raise RuntimeError("Telegram em baixo")
    monkeypatch.setattr(notify, "send", boom)
    lines = linkedin_mail.poll()
    assert "0 aviso(s)" in lines[0] and any("erro ao avisar" in l for l in lines) and box.deleted == []
    assert linkedin_mail.alerts_log()[0]["ok"] is False
    sent = []
    monkeypatch.setattr(notify, "send", lambda t, buttons=None: sent.append(t))
    lines = linkedin_mail.poll()
    assert len(sent) == 1 and "1 aviso(s)" in lines[0] and box.deleted == [1]
    assert len(linkedin_mail.pending_all()) == 1 and linkedin_mail.alerts_log()[0]["ok"] is True
