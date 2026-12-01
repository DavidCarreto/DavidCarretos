"""Avisos de mensagens privadas do LinkedIn (só aviso, nunca responde).

A API de mensagens do LinkedIn só está aberta a parceiros. Por isso: o Hotmail do David redireciona os emails
de notificação do LinkedIn ("… enviou-lhe uma mensagem") para uma caixa do Carretos Studio:
- Microsoft 365 (recomendado): caixa partilhada (ex.: studio@carretos.pt) lida pela aplicação registada
  "Carretos Studio" (MS_TENANT_ID, MS_CLIENT_ID, MS_CLIENT_SECRET, LINKEDIN_EMAILS_CAIXA), que só tem acesso a ela;
- ou IMAP com utilizador e palavra-passe (SMTP_*/IMAP_* em ⚙), para fornecedores que ainda o permitem.
De N em N minutos o agendador lê essa caixa, só os emails NOVOS do LinkedIn (guarda o último UID IMAP visto;
a pesquisa limita-se aos últimos 3 dias e cada leitura tenta 3 vezes antes de dar erro),
manda um aviso pelo Telegram (e o email de parcerias, se for o caso) e apaga o email.
Não guarda o conteúdo: só uma marca (hash) para não avisar duas vezes. Os outros emails da caixa não são tocados.
"""
from __future__ import annotations

import email
import hashlib
import imaplib
import json
import os
import re
import time
from datetime import datetime
from email.header import decode_header, make_header
from email.utils import parseaddr

from . import config as _cfg

# mensagens privadas (PT e EN, incluindo InMail): o assunto é o que decide primeiro
# (o corpo das sugestões do LinkedIn também tem botões "Enviar mensagem")
MSG_SUBJECT = re.compile(
    r"enviou-(lhe|te|vos) (uma |um )?(nova )?(mensagem|inmail)|nova mensagem|novas mensagens|mensagem de |"
    r"(tem|tens) (uma )?(nova |\d+ novas? )?mensage|respondeu à (sua|tua) mensagem|"
    r"sent you (a |an )?(new )?(message|inmail)|new message|message from |messaged you|"
    r"you have (a |\d+ )?(new )?(unread )?messages?\b|replied to your message|inmail", re.I)
MSG_WORDS = MSG_SUBJECT
# na dúvida (emails de messages-noreply@ sem assunto conhecido, ex.: só a pré-visualização) é mensagem, exceto estes
NOT_MSG_SUBJECT = re.compile(
    r"em alta|talvez conhe|pessoas? que (talvez|pode)|vagas?\b|emprego|est[áa] a contratar|candidatura enviada|"
    r"convite|convidou|aceitou o (seu|teu) convite|ligar-se|conectar|visualiz|viu o (seu|teu) perfil|"
    r"quem viu|apareceu em|pesquisas?|notifica[çc]|resumo|semanal|novidades|parab[ée]ns|anivers|"
    r"coment(ou|ário)|reagiu|gostou|mencionou|publica(ção|cões)|partilhou|segue-?(o|te)|seguidores|"
    r"compet[êe]ncia|recomenda|palavra-passe|c[óo]digo|seguran[çc]a|verifi|subscri|premium|fatura|"
    r"trending|people you may know|may know|jobs?\b|hiring|applied|application|invitation|invited|"
    r"accepted your|connect\b|connection|viewed your|who viewed|profile views|appeared in|searches|"
    r"digest|weekly|newsletter|congratulat|birthday|work anniversary|commented|reacted|liked|mentioned|"
    r"\bposts?\b|shared|follow|endorse|skill|password|security|verification|sign-?in|subscription|"
    r"receipt|invoice", re.I)
# para emails de messages-noreply@ (na dúvida são mensagens): só o que é claramente outra coisa
NOT_MSG_NOREPLY = re.compile(
    r"em alta|talvez conhe|pessoas? que (talvez|pode)|vagas?\b|emprego|est[áa] a contratar|convite|convidou|"
    r"viu o (seu|teu) perfil|visualizou|quem viu|apareceu em \d+ pesquisas|"
    r"people you may know|trending|\bjobs?\b|is hiring|invitation|invited you|viewed your profile|who viewed|"
    r"appeared in \d+ search|password|palavra-passe|security|seguran[çc]a", re.I)
# frase do corpo que diz que há uma mensagem (não basta "Enviar mensagem", que é um botão das sugestões)
MSG_BODY = re.compile(r"enviou-(lhe|te) (uma |um )?(nova )?(mensagem|inmail)|sent you (a |an )?(new )?(message|inmail)|"
                      r"just messaged you|messaged you|nova mensagem de|new message from", re.I)
# remetentes do LinkedIn que só enviam mensagens privadas (e InMail)
MSG_SENDERS = ("messages-noreply@linkedin.com", "inmail-hit-reply@linkedin.com", "hit-reply@linkedin.com",
               "inmail@linkedin.com", "messaging-digest-noreply@linkedin.com")
PARTNER_WORDS = re.compile(r"parceri|fornecedor|colabora|patroc|proposta comercial|partnership|sponsor", re.I)
JOB_WORDS = re.compile(r"candidat|emprego|\bvaga|\bcv\b|curr[ií]culo|trabalhar convosco|recrutamento|job", re.I)

CATCHUP_DAYS = 3        # a 1.ª leitura (e cada leitura) vê os emails dos últimos 3 dias que ainda não deram aviso
RETRIES = 3             # tentativas de leitura da caixa antes de dar erro
RETRY_WAITS = (3, 10)   # segundos entre tentativas
MAX_PER_POLL = 50
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def receive_address(create: bool = True) -> str:
    """Endereço secreto deste servidor que recebe os emails redirecionados (criado uma vez e guardado no .env)."""
    addr = os.environ.get("LINKEDIN_EMAIL_ENDERECO", "").strip()
    if addr or not create:
        return addr
    import secrets
    from urllib.parse import urlparse
    from .envfile import set_env
    from .routine import dashboard_url
    host = urlparse(dashboard_url("/")).hostname or ""
    if not host or host in ("localhost", "127.0.0.1"):
        return ""
    addr = f"linkedin-{secrets.token_hex(5)}@{host}"
    set_env({"LINKEDIN_EMAIL_ENDERECO": addr})
    return addr


def handle_message(msg) -> bool:
    """Um email recebido diretamente pelo servidor (recetor da porta 25): avisa se for de mensagem do LinkedIn."""
    info = parse(msg)
    if not info:
        return False
    h = _key(msg)
    if _already_alerted(h):
        return False
    _alert(info, key=h)
    _remember(h)
    print(f"correio: aviso de mensagem do LinkedIn ({'página' if info['page'] else 'perfil'})", flush=True)
    return True


def interval_minutes() -> int:
    """A caixa de email não gasta pedidos do LinkedIn: lê-se de minuto a minuto (decisão do David, 30/11/2026)."""
    try:
        return max(1, int(os.environ.get("LINKEDIN_EMAILS_MINUTES", "1")))
    except ValueError:
        return 1


def enabled() -> bool:
    return os.environ.get("LINKEDIN_EMAILS_ATIVO", "").strip().lower() in ("sim", "s", "yes", "1", "true")


def imap_settings() -> dict:
    smtp = os.environ.get("SMTP_HOST", "")
    host = os.environ.get("IMAP_HOST", "").strip() or (re.sub(r"^smtp", "imap", smtp) if smtp.startswith("smtp") else smtp)
    return {"host": host, "port": int(os.environ.get("IMAP_PORT") or 993),
            "user": os.environ.get("IMAP_USER") or os.environ.get("SMTP_USER", ""),
            "password": os.environ.get("IMAP_PASSWORD") or os.environ.get("SMTP_PASSWORD", "")}


def _seen_path():
    return _cfg.DATA_DIR / "linkedin_emails_vistos.json"


def _seen() -> list[str]:
    try:
        return json.loads(_seen_path().read_text(encoding="utf-8")) if _seen_path().exists() else []
    except (OSError, ValueError):
        return []


def _remember(h: str) -> None:
    items = (_seen() + [h])[-500:]
    _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _seen_path().write_text(json.dumps(items), encoding="utf-8")


_INVISIBLE = re.compile("[͏­​-‏⁠﻿]")


def _clean_text(t: str) -> str:
    import html
    t = _INVISIBLE.sub("", html.unescape(t)).replace("\xa0", " ")
    t = re.sub(r"[ \t\r\f\v]+", " ", t)
    return re.sub(r" *\n[ \n]*", "\n", t).strip()


def _html_to_text(t: str) -> str:
    """HTML → texto (com quebras de linha nos blocos, para se conseguir tirar a pré-visualização da mensagem)."""
    t = re.sub(r"<!--.*?-->", " ", t, flags=re.S)
    t = re.sub(r"<(script|style|head)\b.*?</\1>", " ", t, flags=re.S | re.I)
    # mantém os endereços das ligações do LinkedIn (o botão "Responder" leva à conversa)
    t = re.sub(r"<a\b[^>]*?href=[\"'](https://www\.linkedin\.com/[^\"']+)[\"'][^>]*>", r"\n\1\n", t, flags=re.I)
    t = re.sub(r"<\s*(br|/p|/div|/tr|/td|/th|/li|/h\d|/table|p|div|tr|li|h\d|table)\b[^>]*>", "\n", t, flags=re.I)
    return _clean_text(re.sub(r"<[^>]+>", " ", t))


def _text(msg) -> str:
    """Texto do email (quoted-printable/base64 já descodificados; HTML sem etiquetas). Prefere o texto simples."""
    plain, htmls = [], []
    for part in (msg.walk() if msg.is_multipart() else [msg]):
        ctype = part.get_content_type()
        if ctype in ("text/plain", "text/html") and not part.get_filename():
            try:
                raw = part.get_payload(decode=True) or b""
                t = raw.decode(part.get_content_charset() or "utf-8", errors="replace")
            except Exception:  # noqa: BLE001
                continue
            (htmls if ctype == "text/html" else plain).append(_html_to_text(t) if ctype == "text/html" else _clean_text(t))
    return "\n".join(plain + htmls)


def _decode(value) -> str:
    """Cabeçalho MIME (=?UTF-8?B?…?=) → texto."""
    if value is None:
        return ""
    try:
        return " ".join(str(make_header(decode_header(str(value)))).split())
    except Exception:  # noqa: BLE001
        return " ".join(str(value).split())


def parse_message_email(msg) -> dict | None:
    """Aviso a partir de um email de notificação do LinkedIn (ou reencaminhado do Hotmail), ou None se não for de
    mensagem privada. Função pura (não lê nem grava nada). Devolve name, preview, subject, page, link, kind, snippet."""
    subject = _decode(msg.get("Subject", ""))
    raw_from = str(msg.get("From", "") or "")
    name, addr = parseaddr(raw_from)
    return parse_parts(subject, addr.lower(), _text(msg), from_name=_decode(name))


parse = parse_message_email


_NAME_PATTERNS = (
    r"^(.+?) (?:enviou-(?:lhe|te|vos)|sent you|has sent you|just messaged you|messaged you|escreveu|wrote|"
    r"respondeu|replied)\b",
    r"(?:nova |new )?(?:mensagem|message|inmail) (?:de|from) (.+?)(?:$| na | no | para | on | via |:| -)",
)
_NOT_A_NAME = re.compile(r"^(linkedin|linkedin messages?|mensagens do linkedin|linkedin messaging|inmail|"
                         r"you|tu|voc[êe]|algu[ée]m|someone|.*\bnew\b.*|.*\bnova\b.*)$", re.I)


def _name_from(text: str) -> str:
    for pat in _NAME_PATTERNS:
        m = re.search(pat, text, re.I | re.M)
        if m:
            n = m.group(1).strip(" .:-«»\"'")
            n = re.sub(r"^(inmail|mensagem|message)\s*:\s*", "", n, flags=re.I)
            if n and len(n) <= 60 and not _NOT_A_NAME.match(n) and not re.search(r"https?://|@", n):
                return n
    return ""


def _name_from_display(display: str) -> str:
    """"Ericka Schaitl via LinkedIn" / "Ana Costa (via LinkedIn)" → nome da pessoa."""
    m = re.match(r"^\s*(.+?)\s*\(?\s*(?:via|através do|através de|pelo)\s+linkedin\s*\)?\s*$", display or "", re.I)
    n = (m.group(1) if m else "").strip(" .:-\"'")
    return n if n and not _NOT_A_NAME.match(n) else ""


def parse_parts(subject: str, sender: str, body: str, from_name: str = "") -> dict | None:
    sender = (sender or "").lower()
    body = body or ""
    forwarded = bool(re.match(r"^\s*(fw|fwd|enc|reenc)\b", subject or "", re.I))
    from_linkedin = "linkedin.com" in sender or ("linkedin.com" in body.lower() and forwarded)
    clean_subj = re.sub(r"^\s*((fw|fwd|enc|reenc|re)\s*:\s*)+", "", subject or "", flags=re.I).strip()
    if not from_linkedin:
        return None
    via_name = _name_from_display(from_name)
    msg_sender = sender in MSG_SENDERS or "inmail" in sender or "hit-reply" in sender or bool(via_name)
    subj_known = bool(MSG_SUBJECT.search(clean_subj))
    if not subj_known:
        if via_name:
            pass                          # "Nome via LinkedIn": é uma pessoa a escrever (o assunto é a pré-visualização)
        elif msg_sender:
            if NOT_MSG_NOREPLY.search(clean_subj):
                return None               # sugestões de rede, "talvez conheça", vagas…
        elif not (MSG_BODY.search(body[:3000]) and not NOT_MSG_SUBJECT.search(clean_subj)):
            return None                   # outros emails do LinkedIn (convites, vagas, quem viu o perfil, resumos…)
    name = _name_from(clean_subj) or via_name or _name_from(body[:3000])
    page = "Carretos Group" if re.search(r"carreto'?s group", subject + " " + body, re.I) else ""
    preview = _preview(body, clean_subj, name)
    if not preview and not subj_known and clean_subj:
        preview = clean_subj[:200]        # o assunto é a própria pré-visualização da mensagem
    link = next(iter(re.findall(r"https://www\.linkedin\.com/(?:messaging|comm/messaging|company/[^\s\"'<>]*inbox)[^\s\"'<>]*", body)),
                "https://www.linkedin.com/messaging/")
    snippet = " ".join(body.split())[:400]
    kind = "parceria" if PARTNER_WORDS.search(clean_subj + " " + snippet) else (
        "candidatura" if JOB_WORDS.search(clean_subj + " " + snippet) else "")
    return {"name": name, "subject": clean_subj[:160], "page": page, "link": link.split("?")[0], "kind": kind,
            "snippet": snippet, "preview": preview}


_BOILER = re.compile(r"linkedin|responder|reply|ver mensagem|view message|unsubscribe|anular a subscri|cancelar|"
                     r"definições|settings|privacidade|privacy|©|this email|este email|enviou-lhe|enviou-te|sent you|"
                     r"messaged you|nova mensagem|new message|tem uma|tens uma|you have|"
                     r"^(de|from|para|to|assunto|subject|enviado|sent|data|date)\s*:|https?://", re.I)


def _preview(body: str, subject: str, name: str) -> str:
    """Início da mensagem, se o LinkedIn o incluiu no email (a 1.ª linha de texto que não é do modelo do email)."""
    after_name = False
    for ln in body.splitlines():
        t = " ".join(ln.split())
        if not t:
            continue
        if name and t.strip(" .:").lower() == name.lower():
            after_name = True              # a linha seguinte costuma ser o cargo da pessoa ("Recrutadora at X")
            continue
        if after_name:
            after_name = False
            if len(t) <= 120 and re.search(r" at | na | no | em | da | do |\||·|@", t):
                continue
        if len(t) < 12 or t == subject or _BOILER.search(t):
            continue
        return t[:200]
    return ""


# ------------------------------------------------------------------ Microsoft 365 (aplicação registada)
def graph_settings() -> dict:
    return {"tenant": os.environ.get("MS_TENANT_ID", "").strip(), "client": os.environ.get("MS_CLIENT_ID", "").strip(),
            "secret": os.environ.get("MS_CLIENT_SECRET", "").strip(),
            "mailbox": os.environ.get("LINKEDIN_EMAILS_CAIXA", "").strip()}


def graph_mode() -> bool:
    g = graph_settings()
    return all(g.values())


def _graph_token(g: dict) -> str:
    from .http import request
    return request("POST", f"https://login.microsoftonline.com/{g['tenant']}/oauth2/v2.0/token", retries=2, data={
        "client_id": g["client"], "client_secret": g["secret"], "grant_type": "client_credentials",
        "scope": "https://graph.microsoft.com/.default"}).json()["access_token"]


def _poll_graph() -> list[str]:
    """Caixa do Microsoft 365 lida pela aplicação "Carretos Studio" (só tem acesso a essa caixa)."""
    from urllib.parse import quote
    from .http import request
    g = graph_settings()
    h = {"Authorization": f"Bearer {_graph_token(g)}"}
    base = f"https://graph.microsoft.com/v1.0/users/{quote(g['mailbox'], safe='@')}"
    data = request("GET", f"{base}/mailFolders/inbox/messages", headers=h, retries=2, params={
        "$top": 50, "$select": "id,subject,from,body,internetMessageId,receivedDateTime",
        "$orderby": "receivedDateTime desc"}).json()
    seen, n = set(_seen()), 0
    for m in data.get("value", []):
        sender = ((m.get("from") or {}).get("emailAddress") or {}).get("address", "")
        body = (m.get("body") or {}).get("content", "")
        if (m.get("body") or {}).get("contentType", "").lower() == "html":
            body = _html_to_text(body)
        info = parse_parts(m.get("subject") or "", sender, body)
        if not info:
            continue                                   # outros emails não se tocam
        hsh = hashlib.sha256((m.get("internetMessageId") or m.get("id", "")).encode()).hexdigest()[:24]
        if hsh not in seen and not _already_alerted(hsh, seen):
            _alert(info, key=hsh)
            _remember(hsh)
            n += 1
        request("DELETE", f"{base}/messages/{quote(m['id'])}", headers=h, retries=1)   # vai para "Itens eliminados"
    return [f"LinkedIn mensagens (email): ok, {n} aviso(s)"]


def _key(msg) -> str:
    """Marca de um email (Message-ID + data) para não avisar duas vezes; sem guardar o conteúdo."""
    return hashlib.sha256((msg.get("Message-ID") or "").encode() + (msg.get("Date") or "").encode()).hexdigest()[:24]


def _already_alerted(h: str, seen: set | None = None) -> bool:
    if h in (seen if seen is not None else set(_seen())):
        return True
    return any(p.get("key") == h and p.get("sent", True) for p in pending_all())


def timeout_seconds() -> int:
    """Tempo de espera de cada leitura da caixa (LINKEDIN_EMAILS_TIMEOUT, em segundos; 60 por omissão)."""
    try:
        return max(10, int(os.environ.get("LINKEDIN_EMAILS_TIMEOUT", "60")))
    except ValueError:
        return 60


def _state_path():
    return _cfg.DATA_DIR / "linkedin_emails_estado.json"


def _state() -> dict:
    try:
        return json.loads(_state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_state(st: dict) -> None:
    _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _state_path().write_text(json.dumps(st), encoding="utf-8")


def _imap_date(d) -> str:
    return f"{d.day:02d}-{_MONTHS[d.month - 1]}-{d.year}"      # não depende da língua do servidor


def _within_days(msg, days: int) -> bool:
    from email.utils import parsedate_to_datetime
    from datetime import timedelta, timezone
    try:
        when = parsedate_to_datetime(msg.get("Date"))
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return when >= datetime.now(timezone.utc) - timedelta(days=days)
    except Exception:  # noqa: BLE001
        return False


def _uidvalidity(box) -> str:
    try:
        typ, data = box.response("UIDVALIDITY")
        if data and data[0]:
            return (data[0].decode() if isinstance(data[0], bytes) else str(data[0])).strip()
    except Exception:  # noqa: BLE001
        pass
    return ""


def _raw_bytes(data) -> bytes | None:
    for item in data or []:
        if isinstance(item, tuple) and len(item) > 1 and isinstance(item[1], (bytes, bytearray)):
            return bytes(item[1])
    return None


_RETRYABLE = (OSError, EOFError, imaplib.IMAP4.abort)      # socket.timeout/ssl/ligação cortada (não a palavra-passe)


def poll() -> list[str]:
    """Lê a caixa, avisa e apaga os emails de mensagem do LinkedIn. Devolve linhas para o registo (sem conteúdo).
    É também o que o botão «Verificar a caixa» do dashboard chama. Tenta 3 vezes (com nova ligação) antes de dar erro."""
    if not enabled():
        return []
    if graph_mode():
        return _poll_graph()
    if not os.environ.get("IMAP_USER"):
        return []                         # sem caixa dedicada: os emails chegam ao recetor do servidor (porta 25)
    s = imap_settings()
    if not (s["host"] and s["user"] and s["password"]):
        raise RuntimeError("falta o servidor de entrada (IMAP) ou o utilizador/palavra-passe do email do Carretos Studio")
    last_exc: BaseException | None = None
    for attempt in range(RETRIES):
        try:
            return _poll_imap(s)
        except _RETRYABLE as exc:
            last_exc = exc
            if attempt < RETRIES - 1:
                time.sleep(RETRY_WAITS[min(attempt, len(RETRY_WAITS) - 1)])
    from .redact import redact
    err = f"{redact(str(last_exc) or type(last_exc).__name__)[:300]} (falhou {RETRIES} tentativas seguidas)"
    _log({"type": "leitura", "ok": False, "error": err})
    raise RuntimeError(err) from last_exc


def _poll_imap(s: dict) -> list[str]:
    """Uma tentativa: só os emails NOVOS (UID acima do último visto) dos últimos dias que mencionam o LinkedIn."""
    from datetime import date, timedelta
    seen, n_avisos = set(_seen()), 0
    box = imaplib.IMAP4_SSL(s["host"], s["port"], timeout=timeout_seconds())
    try:
        box.login(s["user"], s["password"])
        box.select("INBOX")
        use_uid = callable(getattr(box, "uid", None))
        st = _state()
        validity = _uidvalidity(box) if use_uid else ""
        last_uid = int(st.get("last_uid") or 0) if (use_uid and st.get("uidvalidity") == validity) else 0
        since = _imap_date(date.today() - timedelta(days=CATCHUP_DAYS))
        crit = f'SINCE {since} OR FROM "linkedin.com" TEXT "linkedin.com"'
        if last_uid:
            crit = f"UID {last_uid + 1}:* {crit}"
        if use_uid:
            typ, data = box.uid("SEARCH", f"({crit})")
        else:
            typ, data = box.search(None, f"({crit})")
        nums = [n for n in (data[0] or b"").split() if n.isdigit()] if data else []
        if use_uid:
            nums = sorted((n for n in nums if int(n) > last_uid), key=int)
        ids = nums[:MAX_PER_POLL]                      # os mais antigos primeiro; o resto fica para a leitura seguinte
        senders: dict[str, int] = {}
        details: list[tuple[str, str]] = []
        deleted = False
        for num in ids:
            if use_uid:
                typ, raw = box.uid("FETCH", num, "(BODY.PEEK[])")
            else:
                typ, raw = box.fetch(num, "(BODY.PEEK[])")
            data_bytes = _raw_bytes(raw) if typ == "OK" else None
            if data_bytes is None:
                continue
            msg = email.message_from_bytes(data_bytes)
            frm = parseaddr(msg.get("From", ""))[1].lower()
            if "linkedin.com" in frm:
                senders[frm] = senders.get(frm, 0) + 1
            h = _key(msg)
            info = parse(msg)
            subj = _decode(msg.get("Subject", ""))[:70]
            if not info:
                details.append((h, f"{frm or '?'} · «{subj}» → ignorado (não é aviso de mensagem)"))
            elif _older_than_activation(msg) and not _within_days(msg, CATCHUP_DAYS):
                details.append((h, f"{frm} · «{subj}» → antigo (anterior à ativação): sem aviso"))
            elif _already_alerted(h, seen):
                details.append((h, f"{frm} · «{subj}» → já avisado antes"))
                _store_deleted(box, num, use_uid)
                deleted = True
            else:
                try:
                    _alert(info, key=h)
                except Exception as exc:  # noqa: BLE001  (Telegram em baixo: tenta outra vez na leitura seguinte)
                    from .redact import redact
                    details.append((h, f"{frm} · «{subj}» → erro ao avisar: {redact(str(exc))[:120]}"))
                    if use_uid:
                        _save_state({"uidvalidity": validity, "last_uid": max(last_uid, int(num) - 1)})
                    break
                _remember(h)
                seen.add(h)
                n_avisos += 1
                details.append((h, f"{frm} · «{subj}» → aviso enviado"))
                _store_deleted(box, num, use_uid)      # aviso dado: o email sai da caixa
                deleted = True
            if use_uid:
                last_uid = max(last_uid, int(num))
                _save_state({"uidvalidity": validity, "last_uid": last_uid})
        if deleted or not use_uid:
            box.expunge()
    finally:
        try:
            box.logout()
        except Exception:  # noqa: BLE001
            pass
    seen_txt = ", ".join(f"{k} ×{v}" for k, v in sorted(senders.items())) or "nenhum"
    lines = [f"LinkedIn mensagens (email): ok, {len(ids)} email(s) do LinkedIn na caixa, {n_avisos} aviso(s) · "
             f"remetentes LinkedIn vistos: {seen_txt}"]
    logged = set(_logged())
    fresh = [(h, d) for h, d in details if h not in logged]
    lines += [f"  • {d}" for _, d in fresh[:20]]       # cada email aparece no registo uma só vez
    _remember_logged([h for h, d in fresh if "erro ao avisar" not in d])
    return lines


def _store_deleted(box, num, use_uid: bool) -> None:
    if use_uid:
        box.uid("STORE", num, "+FLAGS", "\\Deleted")
    else:
        box.store(num, "+FLAGS", "\\Deleted")


def _activation_path():
    return _cfg.DATA_DIR / "linkedin_emails_ativacao.txt"


def _older_than_activation(msg) -> bool:
    """Emails com data anterior à 1.ª leitura com esta versão não geram aviso (eram antigos)."""
    from email.utils import parsedate_to_datetime
    from datetime import timezone
    p = _activation_path()
    if not p.exists():
        _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
        p.write_text(datetime.now(timezone.utc).isoformat(timespec="seconds"))
    try:
        act = datetime.fromisoformat(p.read_text().strip())
        when = parsedate_to_datetime(msg.get("Date"))
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return when < act
    except Exception:  # noqa: BLE001
        return False


def _logged_path():
    return _cfg.DATA_DIR / "linkedin_emails_registados.json"


def _logged() -> list[str]:
    try:
        return json.loads(_logged_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _remember_logged(hs: list[str]) -> None:
    if hs:
        _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
        _logged_path().write_text(json.dumps((_logged() + hs)[-1000:]), encoding="utf-8")


# ------------------------------------------------------------------ mensagens por responder (lembrete às 24 h)
REMIND_HOURS = 24
MAX_REMINDERS = 3


def _pending_path():
    return _cfg.DATA_DIR / "linkedin_mensagens.json"


def pending_all() -> list[dict]:
    try:
        return json.loads(_pending_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def pending_open() -> list[dict]:
    return [m for m in pending_all() if not m.get("done")]


def _save_pending(items: list[dict]) -> None:
    _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _pending_path().write_text(json.dumps(items[-300:], ensure_ascii=False), encoding="utf-8")


def _add_pending(info: dict, where: str, key: str = "") -> str:
    import secrets
    from .db import now
    items = pending_all()
    if key:
        for m in items:
            if m.get("key") == key:
                return m["id"]                 # o mesmo email (aviso que falhou antes): não duplica
    mid = secrets.token_hex(6)
    items.append({"id": mid, "at": now(), "name": info.get("name") or "", "where": where,
                  "preview": (info.get("preview") or "")[:300], "link": info.get("link") or "",
                  "done": False, "reminded": 0, "last": now(), "key": key, "sent": False})
    _save_pending(items)
    return mid


def _mark_sent(mid: str) -> None:
    items = pending_all()
    for m in items:
        if m["id"] == mid:
            m["sent"] = True
            _save_pending(items)
            return


# ------------------------------------------------------------------ registo dos avisos (para o dashboard)
def _log_path():
    return _cfg.DATA_DIR / "linkedin_emails_avisos.json"


def _log(entry: dict) -> None:
    from .db import now
    try:
        items = json.loads(_log_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        items = []
    base = {"at": now(), "type": "aviso", "name": "", "preview": "", "where": "", "link": "", "ok": True, "error": ""}
    items.append({**base, **entry})
    _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _log_path().write_text(json.dumps(items[-300:], ensure_ascii=False), encoding="utf-8")


def alerts_log(limit: int = 50) -> list[dict]:
    """Últimos avisos de mensagens do LinkedIn (o mais recente primeiro). Cada entrada: at (data ISO), type
    ("aviso" = aviso no Telegram; "leitura" = a caixa de email não se conseguiu ler), name, preview, where, link,
    ok (True/False) e error (texto, sem segredos)."""
    try:
        items = json.loads(_log_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return list(reversed(items))[:max(0, limit)]


def mark_done(mid: str, by: str = "") -> bool:
    from .db import now
    items = pending_all()
    for m in items:
        if m["id"] == mid and not m.get("done"):
            m.update(done=True, done_at=now(), done_by=by)
            _save_pending(items)
            return True
    return False


def _buttons(mid: str, link: str) -> list[tuple[str, str]]:
    from .routine import dashboard_url
    b = [("✓ Já respondi", dashboard_url(f"/mensagens/linkedin/tratada/{mid}"))]
    if link.startswith("https://"):
        b.insert(0, ("💬 Abrir no LinkedIn", link))
    return b


def remind_due() -> int:
    """Lembra no Telegram as mensagens do LinkedIn ainda por responder ao fim de 24 h (e outra vez a cada 24 h,
    no máximo 3 vezes). Devolve quantos lembretes enviou."""
    from datetime import datetime, timedelta
    from . import notify
    from .db import now
    items, sent = pending_all(), 0
    limit = (datetime.now() - timedelta(hours=REMIND_HOURS)).isoformat(timespec="seconds")
    for m in items:
        if m.get("done") or m.get("reminded", 0) >= MAX_REMINDERS or (m.get("last") or m["at"]) > limit:
            continue
        hours = int((datetime.now() - datetime.fromisoformat(m["at"][:19])).total_seconds() // 3600)
        try:
            notify.send(f"⏰ <b>Mensagem por responder</b> · <b>LinkedIn</b> · {m['where']}\n"
                        f"👤 {m['name'] or 'alguém (o email não diz o nome)'} · há {hours} h\n"
                        + (f"💬 «{m['preview']}»\n" if m.get("preview") else "")
                        + "Quando responder no LinkedIn, carregue em «✓ Já respondi» para parar os lembretes.",
                        buttons=_buttons(m["id"], m.get("link") or ""), html=True, per_row=2)
            m["reminded"] = m.get("reminded", 0) + 1
            m["last"] = now()
            sent += 1
        except Exception:  # noqa: BLE001
            pass
    if sent:
        _save_pending(items)
    return sent


def _alert(info: dict, key: str = "") -> None:
    from . import notify
    where = f"página {info['page']}" if info["page"] else "perfil do David"
    tag = "\n🤝 Parece um pedido de parceria." if info["kind"] == "parceria" else (
        "\n🧑‍🔧 Parece uma candidatura." if info["kind"] == "candidatura" else "")
    mid = _add_pending(info, where, key)
    entry = {"name": info.get("name") or "", "preview": (info.get("preview") or "")[:200], "where": where,
             "link": info.get("link") or ""}
    try:
        _send_alert(notify, info, where, tag, mid)
    except Exception as exc:
        from .redact import redact
        _log({**entry, "ok": False, "error": redact(str(exc))[:300]})
        raise
    _mark_sent(mid)
    _log(entry)
    _partner_mail(info, where)


def _send_alert(notify, info: dict, where: str, tag: str, mid: str) -> None:
    notify.send(f"💬 Nova mensagem no LinkedIn ({where}) de {info['name'] or 'alguém (o email não diz o nome)'}\n"
                + (f"«{info['preview']}»\n" if info.get("preview") else "")
                + f"{tag.strip() + chr(10) if tag else ''}Abrir: {info['link']}\n(O Carretos Studio não responde: responda no "
                "LinkedIn. Se não carregar em «✓ Já respondi», lembro ao fim de 24 h.)",
                buttons=_buttons(mid, info.get("link") or ""))


def _partner_mail(info: dict, where: str) -> None:
    if info["kind"] == "parceria":
        from .inbox import parcerias_avisos
        from .web import mailer
        if mailer.configured():
            for to in parcerias_avisos():
                try:
                    mailer.send(to, "Pedido de parceria por mensagem no LinkedIn",
                                f"Chegou uma mensagem no LinkedIn ({where}) que parece um pedido de parceria"
                                f"{' de ' + info['name'] if info['name'] else ''}.\n\nAssunto: {info['subject']}\n\n"
                                f"Abrir no LinkedIn: {info['link']}\n\n(O Carretos Studio não responde a mensagens "
                                "do LinkedIn: responda diretamente no LinkedIn.)")
                except Exception:  # noqa: BLE001
                    pass


_last_fail_alert = 0.0


def poll_safe() -> list[str]:
    global _last_fail_alert
    try:
        return poll()
    except Exception as exc:  # noqa: BLE001
        from .redact import redact
        msg = redact(str(exc))[:400]
        if "tentativas seguidas" not in msg:              # as falhas de leitura já ficaram no registo em poll()
            try:
                _log({"type": "leitura", "ok": False, "error": msg[:300]})
            except Exception:  # noqa: BLE001
                pass
        if time.time() - _last_fail_alert > 6 * 3600:
            _last_fail_alert = time.time()
            try:
                from . import notify
                notify.send(f"⚠️ Não consegui ler os avisos de mensagens do LinkedIn (caixa de email do Carretos Studio): {msg}")
            except Exception:  # noqa: BLE001
                pass
        return [f"LinkedIn mensagens (email): erro — {msg}"]
