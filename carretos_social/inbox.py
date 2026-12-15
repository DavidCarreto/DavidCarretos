"""Respostas automáticas a comentários e mensagens (Instagram e Páginas de Facebook), a encaminhar para o
WhatsApp 211 45 46 46 (preço, orçamento, serviços e marcação).

Fluxo: a Meta entrega cada comentário/mensagem no webhook (/webhooks/meta) → fica na caixa de entrada (tabela
inbox) → se as respostas automáticas estiverem ligadas nessa conta, a IA classifica e escreve uma resposta curta
(com o link do WhatsApp) → resposta pública ao comentário (+ mensagem privada, se ligado) ou resposta à mensagem.

Proteções: desligado por defeito em cada conta; nunca responde à própria conta; uma resposta por comentário;
nas mensagens privadas, uma resposta automática por pessoa em 24 h (a conversa segue no WhatsApp); spam e
ofensas não são respondidos; reclamações e urgências avisam o David pelo Telegram.
Atenção: com a app da Meta em modo de desenvolvimento só chegam eventos de quem tem função na app.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import threading
from datetime import datetime, timedelta

from . import config as _cfg
from .config import Account, accounts
from .db import connect, now

DEFAULT_WHATSAPP = "https://wa.me/351211454646"
FALLBACK = {   # só quando a IA falha; sem «24 horas», «assistente» nem «resposta na hora» (13/12/2026)
    "comment": "Obrigado pelo seu comentário! Para saber o preço, pedir orçamento ou marcar, fale connosco no "
               "WhatsApp 211 45 46 46.",
    "private": "Olá! Obrigado pelo comentário. Para preço, orçamento e marcação, fale connosco no WhatsApp "
               "211 45 46 46: {wa}",
    "message": "Olá! Obrigado pela mensagem. Para preço, orçamento e marcação, fale connosco no WhatsApp "
               "211 45 46 46: {wa}",
}


# ------------------------------------------------------------------ definições por conta
def _settings_path():
    return _cfg.DATA_DIR / "respostas.json"


def settings() -> dict:
    try:
        return json.loads(_settings_path().read_text(encoding="utf-8")) if _settings_path().exists() else {}
    except (OSError, ValueError):
        return {}


META_NETWORKS = ("facebook", "instagram")


def _meta_switch_path():
    return _cfg.DATA_DIR / "meta_publico.json"


def meta_switch() -> dict:
    """Interruptor geral do Facebook/Instagram no Carretos Studio: {on, changed_at, by}. Ligado por omissão."""
    try:
        data = json.loads(_meta_switch_path().read_text(encoding="utf-8")) if _meta_switch_path().exists() else {}
    except (OSError, ValueError):
        data = {}
    return {"on": True, "changed_at": "", "by": "", **data}


def meta_on() -> bool:
    return bool(meta_switch()["on"])


def set_meta_on(on: bool, by: str = "") -> None:
    """Desligado: o Studio deixa de ler, guardar, avisar e responder comentários e mensagens do Facebook/Instagram
    (as publicações agendadas continuam). Ao voltar a ligar, só conta o que chegar a partir desse momento."""
    _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    data = {"on": bool(on), "changed_at": now(), "by": by}
    if on:
        data["on_since"] = now()
    _meta_switch_path().write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def account_settings(acc_id: str) -> dict:
    """enabled: responder (ou propor) nesta conta; mode: "propor" (eu aprovo) ou "auto" (responde sozinho)."""
    # regra do David: todos os comentários vão ao Telegram e nada é publicado sem aprovação
    base = {"enabled": True, "private": True, "mode": "propor"}
    if acc_id.startswith("yt_") or acc_id in ("tt_carretosgroup", "tt_carretoclips"):
        base.update(mode="simples", limit=50)   # YouTube e TikTok: mesmas regras das redes da Carretos (29/11 e 01/12/2026)
    return {**base, **(settings().get(acc_id) or {})}


def save_account_settings(acc_id: str, **fields) -> None:
    data = settings()
    data.setdefault(acc_id, {}).update(fields)
    _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _settings_path().write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def eligible_accounts() -> list[Account]:
    from . import tiktok_business as ttb
    return [a for a in accounts().values()
            if (a.platform in ("instagram", "facebook_page", "linkedin_org", "youtube") and a.has_credentials)
            or (a.platform == "tiktok" and ttb.allowed(a) and ttb.linked(a))]


# ------------------------------------------------------------------ respostas fixas (candidaturas e parcerias)
def candidatura_email() -> str:
    return os.environ.get("CANDIDATURAS_EMAIL", "").strip() or "rh@carretos.pt"


def parcerias_email() -> str:
    return os.environ.get("PARCERIAS_EMAIL_PUBLICO", "").strip() or "davidcarreto@carretos.pt"


def parcerias_avisos() -> list[str]:
    raw = os.environ.get("PARCERIAS_AVISOS_EMAILS", "").strip() or "davidcarreto@carretos.pt,marcia.palmeirao@carretos.pt"
    return [e.strip() for e in raw.replace(";", ",").split(",") if "@" in e]


def fixed_reply(intent: str, lang: str = "pt", personal: bool = False) -> str:
    if personal and (lang or "pt").lower()[:2] in ("pt", ""):
        # redes pessoais do David: na voz dele, a tratar por tu (nunca "nós" em nome da empresa)
        if intent == "candidatura":
            return f"Obrigado! Envia o teu CV para {candidatura_email()}, a equipa vê com atenção 👊"
        if intent == "parceria":
            return f"Obrigado pela proposta! Envia-me os detalhes para {parcerias_email()} e vejo com atenção 👊"
    if (lang or "pt").lower()[:2] not in ("pt", ""):
        if intent == "candidatura":
            return (f"Thank you for your interest in joining Carretos Group! Please send your CV to {candidatura_email()}, "
                    "with the role and the workshop you are interested in. Good luck!")
        if intent == "parceria":
            return (f"Thank you for reaching out! For partnership proposals, please send us the details at "
                    f"{parcerias_email()} and we will reply with all due attention.")
    if intent == "candidatura":
        return (f"Obrigado pelo interesse em juntar-se à Carretos Group! Envie o seu CV para {candidatura_email()}, "
                "com a função e a oficina que lhe interessam. Boa sorte!")
    if intent == "parceria":
        return (f"Obrigado pelo contacto! Para propostas de parceria, envie-nos os detalhes para {parcerias_email()}, "
                "que respondemos com toda a atenção.")
    return ""


def has_contacts(text: str) -> bool:
    """O comentário tem um telefone ou um email? (não se repetem na resposta e avisa-se pelo Telegram)"""
    import re
    t = text or ""
    return bool(re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", t) or re.search(r"(?:\+?351[\s.-]?)?\b9\d(?:[\s.-]?\d){7}\b", t)
                or re.search(r"\b2\d(?:[\s.-]?\d){7}\b", t))


NETWORK_NAME = {"instagram": "Instagram", "facebook": "Facebook", "linkedin": "LinkedIn", "youtube": "YouTube",
                "tiktok": "TikTok"}


def post_link(row) -> str:
    """Link para a publicação comentada (LinkedIn: o URN da publicação; Meta: o dashboard)."""
    from .routine import dashboard_url
    ctx = ((row["context"] or "") if row is not None else "").split("|", 1)[0]
    if ctx.startswith("urn:li:"):
        return f"https://www.linkedin.com/feed/update/{ctx}/"
    return dashboard_url("/mensagens")


def whatsapp_link(acc: Account) -> str:
    """Link curto oficial do WhatsApp desta conta e rede (poucos_canais; nunca links longos com «?text=»)."""
    from .poucos_canais import whatsapp_link as short_link
    return short_link(acc)


# ------------------------------------------------------------------ webhook
def verify_token() -> str:
    """Token de verificação do webhook (gerado uma vez e guardado no .env)."""
    tok = os.environ.get("META_WEBHOOK_VERIFY_TOKEN")
    if not tok:
        import secrets
        from .envfile import set_env
        tok = "cs-" + secrets.token_urlsafe(18)
        set_env({"META_WEBHOOK_VERIFY_TOKEN": tok})
    return tok


def valid_signature(body: bytes, header: str) -> bool:
    secret = os.environ.get("META_APP_SECRET", "")
    if not secret or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.split("=", 1)[1])


def own_ids() -> set[str]:
    """Ids de todas as Páginas e Instagrams ligados ao Carretos Studio (para nunca responder a contas nossas)."""
    ids: set[str] = set()
    for a in eligible_accounts():
        for key in ("page_id_env", "user_id_env"):
            if a.secret(key):
                ids.add(str(a.secret(key)))
    try:
        from .meta_connect import discovered
        for p in discovered().get("pages", []):
            ids.add(str(p["id"]))
            if p.get("ig"):
                ids.add(str(p["ig"]["id"]))
    except Exception:  # noqa: BLE001
        pass
    return ids


def own_handles() -> set[str]:
    out = {"davidcarretos", "carretoclips", "carretos_group", "_auron_2026"}
    for a in accounts().values():
        if a.platform in ("instagram", "facebook_page") and a.handle:
            out.add(a.handle.lower().lstrip("@"))
    try:
        from .meta_connect import discovered
        for p in discovered().get("pages", []):
            out.add((p.get("name") or "").lower())
            if p.get("ig") and p["ig"].get("username"):
                out.add(p["ig"]["username"].lower())
    except Exception:  # noqa: BLE001
        pass
    out.discard("")
    return out


def is_own(author_id: str, author: str) -> bool:
    return (bool(author_id) and author_id in own_ids()) or ((author or "").lower().lstrip("@") in own_handles())


def _account_for(network: str, entry_id: str) -> Account | None:
    for a in eligible_accounts():
        if network == "facebook" and a.platform == "facebook_page" and a.secret("page_id_env") == entry_id:
            return a
        if network == "instagram" and a.platform == "instagram" and a.secret("user_id_env") == entry_id:
            return a
    return None


def parse(payload: dict) -> list[dict]:
    """Eventos de um webhook da Meta → [{account_id, network, kind, external_id, author_id, author, text, context}]."""
    obj = payload.get("object")
    network = "instagram" if obj == "instagram" else "facebook" if obj == "page" else ""
    out = []
    for entry in payload.get("entry", []) or []:
        acc = _account_for(network, str(entry.get("id", "")))
        own = str(entry.get("id", ""))
        for ch in entry.get("changes", []) or []:
            v = ch.get("value") or {}
            if network == "facebook" and ch.get("field") == "feed" and v.get("item") == "comment" and v.get("verb") == "add":
                frm = v.get("from") or {}
                parent = str(v.get("parent_id") or "")
                out.append({"account_id": acc.id if acc else None, "network": network, "kind": "comment",
                            "external_id": v.get("comment_id"), "author_id": str(frm.get("id", "")),
                            "author": frm.get("name", ""), "text": v.get("message", "") or _attach_text(v),
                            "context": v.get("post_id", ""), "own": own,
                            "parent_id": "" if parent == str(v.get("post_id") or "") else parent})
            elif network == "instagram" and ch.get("field") == "comments":
                frm = v.get("from") or {}
                out.append({"account_id": acc.id if acc else None, "network": network, "kind": "comment",
                            "external_id": v.get("id"), "author_id": str(frm.get("id", "")),
                            "author": frm.get("username", ""), "text": v.get("text", ""),
                            "context": (v.get("media") or {}).get("id", ""), "own": own,
                            "parent_id": str(v.get("parent_id") or "")})
        for m in entry.get("messaging", []) or []:
            msg = m.get("message") or {}
            # mensagens só com fotos, anexos, autocolantes ou partilhas também contam (antes eram ignoradas)
            if not msg or msg.get("is_echo") or not (msg.get("text") or msg.get("attachments") or msg.get("sticker_id")):
                continue
            # a conta é a do DESTINATÁRIO (quando duas contas nossas conversam, a Meta avisa as duas)
            recipient = str((m.get("recipient") or {}).get("id", ""))
            racc = _account_for(network, recipient) or (acc if recipient in ("", own) else None)
            out.append({"account_id": racc.id if racc else None, "network": network, "kind": "message",
                        "external_id": msg.get("mid"), "author_id": str((m.get("sender") or {}).get("id", "")),
                        "author": "", "text": " ".join(x for x in (_story_label(msg), msg.get("text", ""),
                                                                    _attach_text(msg)) if x),
                        "context": "", "own": recipient or own})
    return [e for e in out if e["external_id"]]


ATTACH_LABEL = {"image": "📷 foto", "video": "🎬 vídeo", "audio": "🎤 áudio", "file": "📎 ficheiro",
                "sticker": "autocolante", "share": "🔗 partilha", "fallback": "🔗 partilha", "story_mention": "menção na story",
                "reel": "🎬 reel", "ig_reel": "🎬 reel", "template": "🔗 partilha", "location": "📍 localização"}


STORY_LABEL = "[↩ resposta à story]"


def _story_label(msg: dict) -> str:
    """A Meta marca as respostas a uma story com reply_to.story: indica-o no aviso (não muda o que se responde)."""
    reply_to = msg.get("reply_to") or {}
    return STORY_LABEL if isinstance(reply_to, dict) and reply_to.get("story") else ""


def _attach_text(obj: dict) -> str:
    """Descrição curta dos anexos de uma mensagem/comentário: «[📷 foto] [autocolante] [🔗 partilha: url]»."""
    out = []
    if obj.get("sticker_id"):
        out.append("[autocolante]")
    for a in obj.get("attachments") or []:
        kind = str(a.get("type") or "")
        url = ((a.get("payload") or {}).get("url") or "") if kind in ("share", "fallback", "template") else ""
        if (a.get("payload") or {}).get("sticker_id") and "[autocolante]" not in out:
            out.append("[autocolante]")
            continue
        out.append(f"[{ATTACH_LABEL.get(kind, '📎 anexo')}{(': ' + url[:120]) if url else ''}]")
    if obj.get("photo") and not out:                       # comentário do Facebook só com foto/autocolante
        out.append("[📷 foto]")
    return " ".join(out)


def log_event(payload: dict | None, signature_ok: bool) -> None:
    """Guarda um resumo dos últimos 100 avisos recebidos da Meta (sem tokens) para diagnóstico."""
    entries = []
    for e in (payload or {}).get("entry", []) or []:
        changes = [{"field": c.get("field"), "item": (c.get("value") or {}).get("item"),
                    "verb": (c.get("value") or {}).get("verb"),
                    "from": ((c.get("value") or {}).get("from") or {}).get("name")
                    or ((c.get("value") or {}).get("from") or {}).get("username"),
                    "text": ((c.get("value") or {}).get("message") or (c.get("value") or {}).get("text") or "")[:120]}
                   for c in e.get("changes", []) or []]
        msgs = [{"sender": str((m.get("sender") or {}).get("id", "")), "recipient": str((m.get("recipient") or {}).get("id", "")),
                 "echo": bool((m.get("message") or {}).get("is_echo")),
                 "text": ((m.get("message") or {}).get("text") or "")[:120]} for m in e.get("messaging", []) or []]
        entries.append({"id": str(e.get("id", "")), "changes": changes, "messaging": msgs})
    path = _cfg.DATA_DIR / "webhooks.json"
    try:
        items = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    except (OSError, ValueError):
        items = []
    items.insert(0, {"at": now(), "signature_ok": signature_ok, "object": (payload or {}).get("object"),
                     "entries": entries})
    _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(items[:100], ensure_ascii=False), encoding="utf-8")


def recent_events() -> list[dict]:
    path = _cfg.DATA_DIR / "webhooks.json"
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    except (OSError, ValueError):
        return []


def receive(payload: dict, background: bool = True) -> list[int]:
    """Guarda os eventos novos e responde (em segundo plano, para o webhook responder logo à Meta)."""
    return receive_items(parse(payload), background)


LATE_NOTE = "lido com atraso"          # comentários recuperados (ex.: TikTok, 14/12/2026): nunca saem sozinhos


def receive_items(items: list[dict], background: bool = True) -> list[int]:
    if not meta_on():                                    # interruptor geral desligado: o Facebook/Instagram não entra
        items = [e for e in items if e.get("network") not in META_NETWORKS]
    ids = []
    with connect() as conn:
        for e in items:
            if conn.execute("SELECT 1 FROM inbox WHERE external_id=?", (e["external_id"],)).fetchone():
                continue                                          # a Meta pode reenviar o mesmo evento
            status, note = "novo", None
            if e["author_id"] and e["author_id"] == e["own"]:
                status, note = "ignorado", "escrito pela própria conta"
            elif is_own(e["author_id"], e["author"]):
                # outra conta nossa: avisa e espera pela aprovação como os outros (só a própria conta é ignorada);
                # em «Responder sozinho» é ignorado, para as contas não se responderem umas às outras
                note = "comentário de outra conta ligada ao Carretos Studio"
            elif not e["account_id"]:
                status, note = "ignorado", "conta não ligada no Carretos Studio"
            if e.get("late") and status == "novo":
                note = "; ".join(x for x in (note, LATE_NOTE) if x)
            ids.append(conn.execute(
                "INSERT INTO inbox(account_id, network, kind, external_id, author_id, author, text, context, status, "
                "note, created_at, parent_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (e["account_id"], e["network"], e["kind"], e["external_id"], e["author_id"], e["author"], e["text"],
                 e["context"], status, note, now(), e.get("parent_id") or None)).lastrowid)
    for iid in ids:
        if background:
            threading.Thread(target=process, args=(iid, delay()), daemon=True).start()
        else:
            process(iid)
    return ids


def delay() -> int:
    """Segundos de espera antes de responder (para ver se o Business Suite ou alguém da equipa já respondeu)."""
    try:
        return max(0, int(os.environ.get("INBOX_DELAY_SECONDS", "60")))
    except ValueError:
        return 60


def process_pending() -> int:
    """No arranque do dashboard: responde aos eventos que ficaram por tratar (ex.: reinício durante a espera)."""
    limit = (datetime.now() - timedelta(hours=24)).isoformat(timespec="seconds")
    with connect() as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM inbox WHERE status='novo' AND created_at >= ?", (limit,))]
    for iid in ids:
        threading.Thread(target=process, args=(iid, 5), daemon=True).start()
    return len(ids)


def answered_elsewhere(acc: Account, row) -> str | None:
    """A conta já respondeu fora do Carretos Studio (ManyChat, Meta Business Suite, uma pessoa)?
    Devolve o texto dessa resposta ("" se não o conseguir ler) ou None se não houver resposta (ou na dúvida)."""
    if acc.platform.startswith("linkedin"):
        from .linkedin_inbox import page_reply_text
        return page_reply_text(acc, row["external_id"])
    if acc.platform == "youtube":
        from .youtube_inbox import answered_elsewhere as yt_elsewhere
        return yt_elsewhere(acc, row)
    from .http import request
    from .meta_connect import graph
    token = acc.secret("access_token_env")
    mine = own_ids() | {str(acc.secret("page_id_env") or ""), str(acc.secret("user_id_env") or "")}
    handles = own_handles()
    try:
        if row["kind"] == "comment":
            edge = "replies" if acc.platform == "instagram" else "comments"
            fields = "from,username,text" if acc.platform == "instagram" else "from,message"
            data = request("GET", f"{graph()}/{row['external_id']}/{edge}", retries=1,
                           params={"fields": fields, "limit": 25, "access_token": token}).json()
            for c in data.get("data", []):
                frm = c.get("from") or {}
                if str(frm.get("id", "")) in mine or (c.get("username") or frm.get("username") or "").lower() in handles:
                    return (c.get("message") or c.get("text") or "").strip()
            return None
        platform = "instagram" if acc.platform == "instagram" else "messenger"
        data = request("GET", f"{graph()}/me/conversations", retries=1, params={
            "platform": platform, "user_id": row["author_id"], "access_token": token,
            "fields": "messages.limit(5){from,created_time,message}"}).json()
        for conv in data.get("data", []):
            msgs = (conv.get("messages") or {}).get("data", [])
            if msgs and str((msgs[0].get("from") or {}).get("id", "")) in mine:   # a mais recente é nossa
                return (msgs[0].get("message") or "").strip()
    except Exception:  # noqa: BLE001
        return None
    return None


def already_answered(acc: Account, row) -> bool:
    return answered_elsewhere(acc, row) is not None


# ------------------------------------------------------------------ decidir e responder
def _previous_replies(context: str, acc_id: str, limit: int = 5) -> list[str]:
    if not context:
        return []
    with connect() as conn:
        return [r[0] for r in conn.execute(
            "SELECT reply FROM inbox WHERE account_id=? AND context=? AND status='respondido' AND reply IS NOT NULL "
            "ORDER BY id DESC LIMIT ?", (acc_id, context, limit))]


def fetch_post_text(acc: Account, context: str) -> str:
    """Texto da publicação comentada (para a IA perceber o tom: leve ou séria). "" se não der."""
    post = (context or "").split("|", 1)[0]
    if acc.platform == "youtube" and post:
        from .youtube_inbox import video_text
        return video_text(acc, {"context": context, "external_id": ""})
    if not post or acc.platform not in ("facebook_page", "instagram"):
        return ""
    from .http import request
    from .meta_connect import graph
    try:
        field = "caption" if acc.platform == "instagram" else "message"
        d = request("GET", f"{graph()}/{post}", retries=0, params={
            "fields": field, "access_token": acc.secret("access_token_env")}).json()
        return (d.get(field) or "")[:800]
    except Exception:  # noqa: BLE001
        return ""


_EMOJI_REPLIES = {
    "positivo": ["Obrigado! 🔥", "🙌", "Obrigado! 😎", "Muito obrigado! 💪"],
    "humor": ["Ainda bem que gostou! 😂"],
    "ambiguo": ["Ficou curioso? Pergunte à vontade 😉"],
}
_EMOJI_REPLIES_TU = {
    "positivo": ["Obrigado! 🙌", "🙌", "Obrigado! 🔥", "Abraço! 💪"],
    "humor": ["Ainda bem que gostaste! 😂"],
    "ambiguo": ["Diz lá o que estás a pensar 😉"],
}
_EMOJI_CAT = {"positivo": "emoji_positivo", "humor": "humor", "ambiguo": "emoji_ambiguo", "negativo": "emoji_negativo"}
_INTENT_OF = {"elogio": "elogio", "emoji_positivo": "elogio", "humor": "elogio", "elogio_equipa": "elogio",
              "neutro": "outro", "emoji_ambiguo": "outro", "pergunta_simples": "pergunta", "duvida_tecnica": "pergunta",
              "politica_pergunta": "pergunta", "contacto_pessoal": "outro", "reclamacao": "reclamacao",
              "garantia_legal": "reclamacao", "politica_critica": "reclamacao", "critica_equipa": "reclamacao",
              "polemica": "outro", "emoji_negativo": "outro", "incerto": "outro", "spam": "spam",
              "candidatura": "candidatura", "parceria": "parceria"}


_AGE_KM = re.compile(r"\b(19|20)\d{2}\b|\bkm\b|quil[óo]metr|\bmil\b|antig|\banos?\b|idade|old|years?|mileage|miles",
                     re.I)
_COMPANY_VOICE = re.compile(r"\b(n[óo]s\b|envie-nos|contacte-nos|fale connosco|connosco|a nossa equipa|nossa equipa|"
                            r"nossas oficinas|nossa oficina|os nossos|as nossas|temos|estamos c[áa]|agradecemos|"
                            r"fale com o nosso|o nosso assistente|somos|trabalhamos|aceitamos|fazemos|"
                            r"respondemos|ajudamos)", re.I)


def _norm(s: str) -> str:
    return _re.sub(r"[^a-z0-9]", "", (s or "").lower())


def compose(acc: Account, kind: str, text: str, author: str = "", post_text: str = "", context: str = "") -> dict:
    """Classificação + resposta (IA; sem chave ou com erro: categoria «incerto», que fica para aprovação).
    Não envia nada. O WhatsApp vai como NÚMERO nos comentários do Instagram e como LINK com a origem no resto."""
    import random
    from .autoreply import AUTO, WITH_WHATSAPP, emoji_only, whatsapp_target
    from .content.guard import sanitize
    base = whatsapp_link(acc)
    wa = whatsapp_target(acc, kind, base)
    avoid = _previous_replies(context, acc.id)
    res = None
    if os.environ.get("SOCIAL_ANTHROPIC_API_KEY"):
        try:
            from .content.ai import inbox_reply
            from .poucos_canais import in_rule
            try:
                if kind == "comment" and in_rule(acc):
                    res = inbox_reply(acc, kind, text, author, wa, post_text=post_text, avoid=avoid, rule=True)
                else:
                    res = inbox_reply(acc, kind, text, author, wa, post_text=post_text, avoid=avoid)
            except TypeError:                         # versões/simulações antigas sem os parâmetros novos
                res = inbox_reply(acc, kind, text, author, wa)
        except Exception as exc:  # noqa: BLE001
            res = {"intent": "outro", "categoria": "incerto", "reply": "", "error": str(exc)}
    res = dict(res or {"intent": "outro", "categoria": "incerto", "reply": ""})
    if not res.get("categoria"):                     # resposta sem categoria (ex.: formato antigo): pela intenção
        res["categoria"] = {"spam": "spam", "elogio": "elogio", "candidatura": "candidatura", "parceria": "parceria",
                            "reclamacao": "reclamacao", "pergunta": "pergunta_simples", "preco": "pergunta_simples",
                            "marcacao": "pergunta_simples"}.get(res.get("intent") or "", "incerto")
    personal = getattr(acc, "voice", "") == "pessoal"
    emo = emoji_only(text) if kind == "comment" else None
    if emo:                                          # só emojis: a categoria decide-se aqui, não pela IA
        res["categoria"] = _EMOJI_CAT[emo]
        res["confianca"] = "alta"
        if emo != "negativo" and not res.get("reply"):
            res["reply"] = random.choice((_EMOJI_REPLIES_TU if personal else _EMOJI_REPLIES)[emo])
    cat = res["categoria"]
    res["intent"] = res.get("intent") if res.get("intent") in ("candidatura", "parceria", "spam") \
        else _INTENT_OF.get(cat, res.get("intent") or "outro")
    if cat in ("candidatura", "parceria"):
        res["intent"] = cat
    if not res.get("reply") and cat not in ("spam",) and not emo:
        res["reply"] = FALLBACK["comment" if kind == "comment" else "message"].format(wa=wa)
        res["categoria"] = cat = cat if cat != "incerto" else "incerto"
        res["confianca"] = "baixa"                    # resposta-padrão: nunca sai sozinha num comentário
    from .poucos_canais import fix_wording
    txt = fix_wording(sanitize(acc.id, (res.get("reply") or "").strip()))
    res["reply"] = "" if "[PREENCHER" in txt else txt
    res["private_reply"] = ""
    wants_wa = (cat in WITH_WHATSAPP and not (personal and cat in ("reclamacao", "garantia_legal"))) or \
        (kind == "message" and cat not in ("spam", "candidatura", "parceria"))
    if res.get("intent") in ("candidatura", "parceria"):
        res["reply"] = fixed_reply(res["intent"], res.get("lang") or "pt", personal=personal)
    elif res["reply"]:
        has_wa = "wa.me/" in res["reply"] or "211454646" in _re.sub(r"\D", "", res["reply"])
        if not wants_wa and has_wa:                  # nunca link comercial em elogios, emojis, polémicas…
            res["reply"] = _re.sub(r"\s*https?://wa\.me/\S+", "", res["reply"]).strip()
        elif wants_wa and not has_wa:
            res["reply"] = f"{res['reply']} {wa}"
        elif wants_wa and "wa.me/" in res["reply"] and "wa.me/" in wa:
            res["reply"] = _re.sub(r"https?://wa\.me/\S+", wa, res["reply"])     # sempre o link curto certo
    if personal and cat == "contacto_pessoal" and (not res["reply"] or "@" in res["reply"].replace(f"@{author}", "")
                                                   or "mensagem" not in res["reply"].lower()):
        # convites/media nas redes pessoais: sempre "manda-me mensagem", nunca um email
        res["reply"] = "Obrigado pelo convite! Envia-me mensagem por Direct e falamos 👊"
    if personal and acc.platform == "facebook_page" and res["reply"]:
        # Página do Facebook: «Direct» é do Instagram; aqui é mensagem privada (Messenger)
        res["reply"] = _re.sub(r"\b(?:pelo|por|no|via) Direct\b", "pelo Messenger", res["reply"], flags=_re.I)
        res["reply"] = _re.sub(r"\bDirect\b", "Messenger", res["reply"])
    if personal and cat == "contacto_pessoal" and res["reply"] and acc.platform == "facebook_page" \
            and "m.me/" not in res["reply"] and acc.secret("page_id_env"):
        res["reply"] = f"{res['reply']} https://m.me/{acc.secret('page_id_env')}"   # Página: link para o Messenger
    if personal and res["reply"] and _COMPANY_VOICE.search(res["reply"]):
        res["voz_empresa"] = True                    # conta pessoal a falar como a empresa: fica para aprovação
    if res["reply"] and _re.search(r"15 anos|400[.\s]?000|400 mil", res["reply"], _re.I) \
            and not _AGE_KM.search(text or ""):
        # a política só se diz quando o comentário fala de idade, ano ou quilómetros (decisão do David, 29/11/2026)
        res["categoria"], res["confianca"] = "pergunta_simples", "baixa"
        res["politica_sem_pergunta"] = True
    if cat in AUTO and res["reply"] and any(_norm(res["reply"]) == _norm(a) for a in avoid):
        res["repetida"] = True                       # nunca a mesma resposta seguida na mesma publicação
    return personalize(acc, kind, author, res)


# ------------------------------------------------------------------ identificar quem comentou
import re as _re

_GREETING = _re.compile(r"^\s*(ol[áa]|oi|bom dia|boa tarde|boa noite|hi|hello|hey|dear|good (morning|afternoon|evening)"
                        r"|hola|buenos d[ií]as|bonjour)\b[^!.,\n]{0,30}[!.,]?\s*", _re.I)


def _hello(lang: str, name: str = "") -> str:
    """Saudação na língua do comentário."""
    l = (lang or "pt").lower()[:2]
    word = {"pt": "Olá", "en": "Hi", "es": "Hola", "fr": "Bonjour", "it": "Ciao", "de": "Hallo"}.get(l, "Hi" if l else "Olá")
    return f"{word} {name}!" if name else f"{word}!"


def first_name(name: str) -> str:
    """Primeiro nome de quem comentou no Facebook (ex.: "joão silva" → "João"); vazio se não parecer um nome."""
    token = (name or "").strip().split(" ")[0] if name else ""
    return token[:1].upper() + token[1:].lower() if token.isalpha() and 1 < len(token) <= 20 else ""


def personalize(acc: Account, kind: str, author: str, res: dict) -> dict:
    """Comentários: a resposta pública começa por @username (Instagram) ou "Olá {primeiro nome}!" (Facebook);
    a mensagem privada começa com a saudação. Spam/ofensas não têm resposta, logo nunca levam o nome.
    (Facebook: a resposta usa o primeiro nome; ao enviar, fb_mention troca-o pela menção à pessoa — @[PSID].)"""
    if res.get("intent") == "spam" or not res.get("reply"):
        return {**res, "reply": "", "private_reply": ""}
    at_handle = (author or "").strip().startswith("@")
    author = (author or "").strip().lstrip("@")
    if acc.platform == "instagram" and author:
        body = _re.sub(rf"^\s*@{_re.escape(author)}\b[\s,:]*", "", res["reply"], flags=_re.I)
        body = _GREETING.sub("", body, count=1)
        res["reply"] = f"@{author} {body[:1].upper() + body[1:]}".strip()
        hello = _hello(res.get("lang"), f"@{author}")
    elif acc.platform.startswith("linkedin"):
        # a API não dá o nome de quem comentou (só o URN): a resposta fica no fio do comentário, sem nome
        res["reply"] = _GREETING.sub("", res["reply"], count=1)
        res["reply"] = res["reply"][:1].upper() + res["reply"][1:]
        hello = _hello(res.get("lang"))
    elif acc.platform == "youtube" and kind == "comment" and at_handle and author:
        hello = _hello(res.get("lang"))
        body = _re.sub(rf"^\s*@{_re.escape(author)}\b[\s,:]*", "", res["reply"], flags=_re.I)
        body = _GREETING.sub("", body, count=1)
        res["reply"] = f"@{author} {body[:1].upper() + body[1:]}".strip()
    elif acc.platform in ("facebook_page", "youtube"):
        from .poucos_canais import honorific
        pt = (res.get("lang") or "pt").lower()[:2] == "pt"       # «Sr./Sra.» só em português
        name = honorific(acc, first_name(author)) if pt else first_name(author)
        hello = _hello(res.get("lang"), name)
        if kind == "comment":
            body = _GREETING.sub("", res["reply"], count=1)
            res["reply"] = f"{hello} {body[:1].upper() + body[1:]}".strip()
    else:
        hello = _hello(res.get("lang"))
    if kind == "message" and res.get("reply") and not acc.platform.startswith("linkedin"):
        from .poucos_canais import honorific
        pt = (res.get("lang") or "pt").lower()[:2] == "pt"
        name = (honorific(acc, first_name(author)) if pt else first_name(author)) \
            if acc.platform == "facebook_page" else author
        body = _GREETING.sub("", res["reply"], count=1)
        res["reply"] = f"{_hello(res.get('lang'), name)} {body[:1].upper() + body[1:]}".strip()
    if res.get("private_reply"):
        body = _GREETING.sub("", res["private_reply"], count=1)
        res["private_reply"] = f"{hello} {body[:1].upper() + body[1:]}".strip()
    return res


def _recent_auto_dm(conn, acc_id: str, author_id: str) -> bool:
    limit = (datetime.now() - timedelta(hours=24)).isoformat(timespec="seconds")
    return bool(conn.execute(
        "SELECT 1 FROM inbox WHERE account_id=? AND author_id=? AND kind='message' AND status='respondido' "
        "AND replied_at >= ?", (acc_id, author_id, limit)).fetchone())


def _names_path():
    return _cfg.DATA_DIR / "nomes_mensagens.json"


GROUP_NOTE = ("comentário num Grupo do Facebook (não numa publicação da Página): a Meta não deixa as apps responderem "
              "em grupos; responda no próprio Facebook")


def in_fb_group(acc: Account | None, row) -> bool:
    """Comentário do Facebook numa publicação que NÃO é da Página (ex.: um Grupo gerido pela Página). As publicações
    da Página têm o id «<id da Página>_<id>»; as dos grupos não. A Meta não deixa responder a estes pela API."""
    if not acc or acc.platform != "facebook_page" or row["kind"] != "comment" or row["network"] != "facebook":
        return False
    post = str(row["context"] or "")
    pid = str(acc.secret("page_id_env") or "")
    return bool(post and pid and not post.startswith(pid + "_"))


def _names_cache() -> dict:
    try:
        return json.loads(_names_path().read_text(encoding="utf-8")) if _names_path().exists() else {}
    except (OSError, ValueError):
        return {}


def name_reason(sender_id: str) -> str:
    """Porque é que não há nome (o que a Meta respondeu na última tentativa), para o diagnóstico."""
    return _names_cache().get("_motivo:" + (sender_id or ""), "")


def sender_name(acc: Account, sender_id: str) -> str:
    """Nome de quem enviou uma mensagem privada (a Meta não o manda no aviso). 1.º o perfil (User Profile API);
    se vier vazio, os participantes da conversa. Guardado em cache (e o motivo, se falhar). "" se a Meta não o der."""
    if not sender_id or not acc or acc.platform not in ("facebook_page", "instagram"):
        return ""
    cache = _names_cache()
    if cache.get(sender_id):
        return cache[sender_id]
    from .http import request
    from .meta_connect import graph
    from .redact import redact
    token = acc.secret("access_token_env")
    if not token:
        return ""
    ig = acc.platform == "instagram"
    name, why = "", []

    def _err(step, exc):
        body = getattr(getattr(exc, "response", None), "text", "") or str(exc)
        why.append(f"{step}: {redact(body)[:200]}")

    try:
        d = request("GET", f"{graph()}/{sender_id}", retries=0, params={
            "fields": "name,username" if ig else "name,first_name,last_name", "access_token": token}).json()
        name = (("@" + d["username"]) if ig and d.get("username") else d.get("name")
                or " ".join(x for x in (d.get("first_name"), d.get("last_name")) if x))
        if not name:
            why.append("perfil: a Meta respondeu sem nome")
    except Exception as exc:  # noqa: BLE001
        _err("perfil", exc)
    if not name:
        try:
            owner = acc.secret("user_id_env") if ig else page_id_for(acc)
            data = request("GET", f"{graph()}/{owner}/conversations", retries=0, params={
                "platform": "instagram" if ig else "messenger", "user_id": sender_id,
                "fields": "participants", "access_token": token}).json().get("data", [])
            for conv in data:
                for prt in (conv.get("participants") or {}).get("data", []):
                    if str(prt.get("id")) == sender_id:
                        name = ("@" + prt["username"]) if ig and prt.get("username") else prt.get("name", "")
            if not name:
                why.append(f"conversa: {len(data)} conversa(s), sem o nome desta pessoa")
        except Exception as exc:  # noqa: BLE001
            _err("conversa", exc)
    if name:
        cache[sender_id] = name
        cache.pop("_motivo:" + sender_id, None)
    else:
        cache["_motivo:" + sender_id] = " · ".join(why)
    _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _names_path().write_text(json.dumps(dict(list(cache.items())[-2000:]), ensure_ascii=False), encoding="utf-8")
    return name


def _apply_comment_plan(acc: Account, row, res: dict) -> dict:
    """Troca a resposta da IA pelo que a regra dos comentários manda sair (pública + privada). Devolve o plano."""
    from . import comment_rule as cr
    avoid = _previous_replies(row["context"] or "", acc.id)
    with connect() as conn:
        plan = cr.plan_for_row(conn, acc, row, res, avoid=avoid)
    res["reply"], res["private_reply"], res["reply_fallback"] = plan["public"], plan["private"], plan["fallback"]
    res["regra_comentario"], res["private_why"] = plan["kind"], plan["private_why"]
    cr.adjust_for_auto(res, plan, row["text"] or "")      # respostas fixas e seguras saem sozinhas (ex.: «é 7G»)
    res["repetida"] = bool(plan["public"]) and any(_norm(plan["public"]) == _norm(a) for a in avoid)
    return plan


def _send_private(acc: Account, row, text: str) -> str:
    """Private Reply da Meta (1 por comentário, até 7 dias). Devolve o id da pessoa no Messenger (recipient_id)."""
    from .http import request
    from .meta_connect import graph
    from .poucos_canais import fix_links, fix_wording
    r = request("POST", f"{graph()}/me/messages", json={
        "recipient": {"comment_id": row["external_id"]}, "message": {"text": fix_wording(fix_links(acc, text, "message"))}},
        params={"access_token": acc.secret("access_token_env")})
    try:
        return str((r.json() or {}).get("recipient_id") or "")
    except Exception:  # noqa: BLE001
        return ""


def _send_comment_rule(acc: Account, row, res: dict, item_id: int) -> tuple[str, dict]:
    """Comentários da Carretos: primeiro a mensagem privada (se houver); se falhar, a resposta pública passa a ser a
    do número (sem link). Depois a resposta pública. Fica tudo registado (private_replies)."""
    from . import comment_rule as cr
    info = {"private_sent": "", "private_error": ""}
    priv = (res.get("private_reply") or "").strip()
    if priv:
        try:
            rid, ok, err = _send_private(acc, row, priv), True, ""
        except Exception as exc:  # noqa: BLE001
            rid, ok, err = "", False, str(exc)[:300] or type(exc).__name__
        with connect() as conn:
            cr.record_private(conn, acc.id, item_id, row["author_id"] or "", rid, priv, ok, err)
        if ok:
            info["private_sent"] = priv
        else:
            info["private_error"] = err
            res["reply"] = res.get("reply_fallback") or res.get("reply") or ""
            res["private_reply"] = ""
    if not cr.public_ok(res.get("reply") or ""):
        res["reply"] = cr.clean_public(res["reply"])          # última proteção: nada de link/«assistente»/«24 horas»
    return _send(acc, row, {"reply": res["reply"], "private_reply": ""}), info


def _notify_private_limit(acc: Account, row, item_id: int) -> None:
    from .comment_rule import MAX_PRIVATE_PER_DAY
    rede = NETWORK_NAME.get(row["network"] or "", row["network"] or "")
    ok, err = True, ""
    try:
        _tg("\n".join([_head("✋", f"{MAX_PRIVATE_PER_DAY} mensagens privadas hoje à mesma pessoa", acc, row), *_body(row),
                       "Já não sai mais nenhuma privada hoje: só resposta pública curta. Convém ver pessoalmente."]),
            buttons=[("🔗 Ver", _view_link(row, item_id))])
    except Exception as exc:  # noqa: BLE001
        ok, err = False, str(exc)
    _log_aviso(item_id, acc.name, rede, f"travão: {MAX_PRIVATE_PER_DAY} privadas hoje à mesma pessoa", ok, err)


MAX_AUTO_PER_PERSON_POST = 6   # sem ciclos: mais do que isto à mesma pessoa na mesma publicação, no mesmo dia → aprovação


def _no_auto_reason(acc: Account, row) -> str:
    """Comentários (contas da Carretos): motivos para NÃO responder sozinho (vai para aprovação).
    - responde a um comentário escrito pela própria conta;
    - já houve 6 respostas automáticas a esta pessoa nesta publicação hoje (sem ciclos com outras automações).
    Continuações do cliente no mesmo fio respondem-se (decisão do David, 02/12/2026)."""
    parent = row["parent_id"] if "parent_id" in row.keys() else None
    with connect() as conn:
        if parent and conn.execute("SELECT 1 FROM inbox WHERE account_id=? AND external_id=? AND status='ignorado' "
                                   "AND note LIKE 'escrito pela própria conta%'", (acc.id, parent)).fetchone():
            return "responde a um comentário da própria conta (sem ciclos): espera aprovação"
        day = datetime.now().strftime("%Y-%m-%d")
        n = conn.execute("SELECT COUNT(*) FROM inbox WHERE account_id=? AND author_id=? AND context=? AND kind='comment' "
                         "AND id<>? AND approved_via='auto' AND replied_at >= ?",
                         (acc.id, row["author_id"] or "", row["context"] or "", row["id"], day)).fetchone()[0] \
            if row["author_id"] else 0
        if n >= MAX_AUTO_PER_PERSON_POST:
            return (f"já houve {n} respostas automáticas a esta pessoa nesta publicação hoje (sem ciclos): "
                    "espera aprovação")
    return ""


def _process_dm_rule(acc: Account, row, item_id: int, first: bool) -> str:
    """Mensagens privadas na regra «Poucos canais» (Carretos Group, AURON, Carreto Clips). Sem IA e sem aprovação.
    - Messenger, 1.ª mensagem da conversa, ou 24 h (⚙) ou mais depois da última mensagem dessa pessoa: o Studio envia o
      texto fixo (WhatsApp). Mensagens seguidas dentro desse tempo: só aviso.
    - Instagram, 1.ª mensagem: quem responde é a regra automática do Business Suite; o Studio só regista e avisa.
    - Depois da 1.ª mensagem: só aviso no Telegram (precisa de resposta humana)."""
    from . import poucos_canais as pc
    ig = row["network"] == "instagram"
    if first and not ig:
        other = answered_elsewhere(acc, row)
        if other is None:
            with connect() as conn:
                mode = pc.returning_mode(conn, acc.id, row["author_id"] or "", item_id)
            res = pc.compose_first(acc, row["text"] or "", row["author"] or "", mode)
            if res.get("ai_error") and pc.ai_key_problem(res["ai_error"]):
                pc.notify_ai_key_problem(res["ai_error"])
            text = res["reply"]
            label = {"ia": "personalizada pela IA", "simples": "saudação simples", "fixa": "resposta fixa",
                     "outra_marca": "outra marca: só «especializada em Mercedes-Benz, AMG e Smart», sem WhatsApp"}[res["via"]]
            try:
                rid = _send(acc, row, {"reply": text})
                status = "respondido"
                note = f"1.ª mensagem ({'boas-vindas' if mode == 'novo' else 'cliente que volta'}): {label}" + \
                    (f" ({res['why']})" if res["via"] == "fixa" and res["why"] else "")
            except Exception as exc:  # noqa: BLE001
                rid, status, note = None, "erro", f"1.ª mensagem: o envio falhou: {exc}"
            with connect() as conn:
                conn.execute("UPDATE inbox SET intent='mensagem', category='primeira_mensagem', reply=?, status=?, note=?, "
                             "replied_at=?, approved_via=?, reply_id=? WHERE id=?",
                             (text, status, note, now() if status == "respondido" else None,
                              "fixa" if res["via"] == "fixa" else "ia", rid, item_id))
            _notify_first(acc, row, item_id, text, status == "respondido", note, urgent=bool(res.get("urgente")))
            return status
        note, cat = "1.ª mensagem já respondida fora do Studio: só aviso", "primeira_mensagem"
    elif first and ig:
        note, cat = ("Instagram: a 1.ª mensagem é respondida pela regra automática da Meta (Business Suite); o Studio "
                     "não envia nada"), "primeira_mensagem_ig"
    else:
        return _process_dm_followup(acc, row, item_id)
    with connect() as conn:
        conn.execute("UPDATE inbox SET intent='mensagem', category=?, status='aviso', note=? WHERE id=?",
                     (cat, note, item_id))
    _notify_dm_rule(acc, row, item_id, cat)
    return "aviso"


def team_replied(acc: Account, row) -> bool:
    """Alguém da equipa respondeu nesta conversa (uma mensagem da Página/conta que não foi enviada pelo Studio) desde
    o início da janela atual? Na dúvida (sem acesso à conversa): False."""
    from . import poucos_canais as pc
    from .http import request
    from .meta_connect import graph
    with connect() as conn:
        start = pc.window_start(conn, acc.id, row["author_id"] or "") or ""
        ours = {(r["reply"] or "").strip() for r in conn.execute(
            "SELECT reply FROM inbox WHERE account_id=? AND author_id=? AND kind='message' AND reply IS NOT NULL",
            (acc.id, row["author_id"] or ""))}
        from .comment_rule import private_texts_to
        ours |= {t.strip() for t in private_texts_to(conn, acc.id, row["author_id"] or "")}   # Private Replies do Studio
    mine = own_ids() | {str(acc.secret("page_id_env") or ""), str(acc.secret("user_id_env") or "")}
    try:
        data = request("GET", f"{graph()}/me/conversations", retries=1, params={
            "platform": "instagram" if acc.platform == "instagram" else "messenger", "user_id": row["author_id"],
            "access_token": acc.secret("access_token_env"), "fields": "messages.limit(15){from,created_time,message}"}).json()
    except Exception:  # noqa: BLE001
        return False
    for conv in data.get("data", []):
        for m in (conv.get("messages") or {}).get("data", []):
            when = str(m.get("created_time") or "")[:19]
            if str((m.get("from") or {}).get("id", "")) in mine and (m.get("message") or "").strip() not in ours \
                    and (not start or when >= start[:19]):
                return True
    return False


def _process_dm_followup(acc: Account, row, item_id: int) -> str:
    """Mensagem seguinte à 1.ª (dentro das 24 h): a IA responde, no máximo 3 vezes por janela, só para encaminhar
    para o WhatsApp (proteção: sem o link certo, com €, > 400 caracteres ou IA em falha → lembrete fixo). Não responde
    a «obrigado»/«ok»/emoji/autocolante nem quando alguém da equipa já respondeu."""
    from . import poucos_canais as pc
    text = row["text"] or ""
    with connect() as conn:
        used = pc.ai_replies_in_window(conn, acc.id, row["author_id"] or "")
        prev = pc.previous_replies(conn, acc.id, row["author_id"] or "")

    def _aviso(note: str, cat: str = "depois_primeira", silent: bool = False) -> str:
        with connect() as conn:
            conn.execute("UPDATE inbox SET intent='mensagem', category=?, status='aviso', note=? WHERE id=?",
                         (cat, note, item_id))
        if silent:
            _log_aviso(item_id, acc.name, NETWORK_NAME.get(row["network"] or "", ""), "mensagem seguinte (só registo)", True)
        else:
            _notify_dm_rule(acc, row, item_id, cat)
        return "aviso"
    if pc.is_trivial(text):
        return _aviso("mensagem seguinte só com «obrigado»/«ok»/emoji/autocolante: sem resposta", "seguinte_trivial", silent=True)
    if used >= pc.AI_MAX_PER_WINDOW:
        return _aviso(f"já houve {used} respostas da IA nesta janela de 24 h: sem resposta automática (resposta humana)")
    if team_replied(acc, row):
        return _aviso("alguém da equipa já respondeu nesta conversa: sem resposta automática")
    res = pc.compose_followup(acc, text, row["author"] or "", prev)
    if res.get("ai_error") and pc.ai_key_problem(res["ai_error"]):
        pc.notify_ai_key_problem(res["ai_error"])
    n = used + 1
    note = ("outra marca: só «especializada em Mercedes-Benz, AMG e Smart», sem WhatsApp" if res["via"] == "outra_marca"
            else f"resposta da IA {n}/{pc.AI_MAX_PER_WINDOW} nesta janela" if res["via"] == "ia"
            else f"lembrete fixo {n}/{pc.AI_MAX_PER_WINDOW} nesta janela ({res['why']})")
    try:
        rid = _send(acc, row, {"reply": res["reply"]})
        status = "respondido"
    except Exception as exc:  # noqa: BLE001
        rid, status, note = None, "erro", f"{note} · o envio falhou: {exc}"
    with connect() as conn:
        conn.execute("UPDATE inbox SET intent='mensagem', category='seguinte_ia', reply=?, status=?, note=?, replied_at=?, "
                     "approved_via=?, reply_id=?, private_reply=NULL WHERE id=?",
                     (res["reply"], status, note, now() if status == "respondido" else None, res["via"], rid, item_id))
    _notify_followup(acc, row, item_id, res, status == "respondido", note)
    return status


def process(item_id: int, wait: int = 0, force_propose: bool = False) -> str:
    if wait:
        import time
        time.sleep(wait)
    with connect() as conn:
        row = conn.execute("SELECT * FROM inbox WHERE id=?", (item_id,)).fetchone()
        if not row or row["status"] != "novo":
            return row["status"] if row else "?"
        acc = accounts().get(row["account_id"])
        if acc and row["kind"] == "message" and not row["author"] and row["network"] in META_NETWORKS:
            name = sender_name(acc, row["author_id"] or "")
            if name:
                conn.execute("UPDATE inbox SET author=? WHERE id=?", (name, item_id))
                row = conn.execute("SELECT * FROM inbox WHERE id=?", (item_id,)).fetchone()
        if not acc or (not account_settings(acc.id)["enabled"] and not force_propose):
            conn.execute("UPDATE inbox SET status='desligado', note=? WHERE id=?",
                         ("respostas automáticas desligadas nesta conta", item_id))
            _notify_team_ignored(acc, row, item_id, "respostas automáticas desligadas nesta conta (sem proposta)")
            return "desligado"
        if (row["note"] or "").startswith("comentário de outra conta") and account_settings(acc.id).get("mode") == "auto":
            conn.execute("UPDATE inbox SET status='ignorado', note=? WHERE id=?",
                         ("conta nossa (em «Responder sozinho» não se responde a contas ligadas)", item_id))
            _notify_team_ignored(acc, row, item_id, "é de uma conta nossa (não se responde a contas ligadas)")
            return "ignorado"
        from . import poucos_canais as pc
        if pc.enabled() and pc.in_rule(acc):
            dm_first = row["kind"] == "message" and pc.is_first_message(conn, acc.id, row["author_id"] or "", item_id)
        if row["kind"] == "message" and pc.enabled() and pc.in_rule(acc):
            pass                                        # regra «Poucos canais»: tratada abaixo (sem o limite de 24 h)
        elif row["kind"] == "comment" and pc.enabled() and pc.in_rule(acc) and pc.is_empty_spam(row["author"], row["text"]):
            conn.execute("UPDATE inbox SET status='ignorado', category='spam', note=? WHERE id=?",
                         ("spam: comentário vazio/só autocolante de uma conta de spam (sem proposta)", item_id))
            _notify_team_ignored(acc, row, item_id, "spam: comentário vazio/só autocolante de uma conta de spam")
            return "ignorado"
        elif row["kind"] == "message" and _recent_auto_dm(conn, acc.id, row["author_id"]):
            conn.execute("UPDATE inbox SET status='ignorado', note=? WHERE id=?",
                         ("já respondeu a esta pessoa nas últimas 24 h (a conversa segue no WhatsApp)", item_id))
            return "ignorado"
    if in_fb_group(acc, row):
        with connect() as conn:
            conn.execute("UPDATE inbox SET status='aviso', note=? WHERE id=?", (GROUP_NOTE, item_id))
        _notify_group(acc, row, item_id)
        return "aviso"
    if row["kind"] == "message" and pc.enabled() and pc.in_rule(acc):
        return _process_dm_rule(acc, row, item_id, dm_first)
    if row["kind"] == "message" and getattr(acc, "voice", "") == "pessoal":
        # conta pessoal do David: mensagens privadas só com aviso no Telegram, sem proposta de resposta
        with connect() as conn:
            conn.execute("UPDATE inbox SET status='aviso', note=? WHERE id=?",
                         ("mensagem privada na conta pessoal: só aviso, sem proposta", item_id))
        _notify_dm(acc, row, item_id)
        return "aviso"
    if row["kind"] == "message" and pc.empty_text(row["text"] or ""):
        # só fotos/anexos/autocolante (sem a regra «Poucos canais» ligada): aviso, sem proposta da IA
        with connect() as conn:
            conn.execute("UPDATE inbox SET status='aviso', note=? WHERE id=?",
                         ("mensagem só com anexos/autocolante: só aviso", item_id))
        _notify_dm(acc, row, item_id)
        return "aviso"
    other = answered_elsewhere(acc, row)
    if other is not None:
        with connect() as conn:
            conn.execute("UPDATE inbox SET status='ignorado', reply=?, note=? WHERE id=?",
                         (other or None, "já respondido fora do Carretos Studio (outra automação ou uma pessoa)", item_id))
        _notify_elsewhere(acc, row, item_id, other)
        return "ignorado"
    res = compose(acc, row["kind"], row["text"] or "", row["author"] or "",
                  post_text=fetch_post_text(acc, row["context"] or "") if row["kind"] == "comment" else "",
                  context=row["context"] or "")
    intent = res.get("intent")
    no_auto = ""
    plan = None
    if row["kind"] == "comment" and pc.in_rule(acc):
        # comentários das contas da Carretos: pública sem link + mensagem privada (ou o número) — comment_rule
        plan = _apply_comment_plan(acc, row, res)
        no_auto = _no_auto_reason(acc, row)
    settings_acc = account_settings(acc.id)
    mode = settings_acc.get("mode", "propor")
    contacts = has_contacts(row["text"] or "")
    status, note, via, reply_id, auto_sent = "respondido", res.get("error"), None, None, False
    try:
        if mode in ("simples", "auto") and not force_propose:
            from .autoreply import daily_limit, decide, sent_today
            with connect() as conn:
                limit_reached = sent_today(conn, acc.id) >= daily_limit(settings_acc)
            action, why = decide(acc, row["kind"], res, limit_reached=limit_reached)
            if action == "auto" and no_auto:
                action, why = "aprovacao", no_auto
            if action == "auto" and LATE_NOTE in (row["note"] or ""):
                action, why = "aprovacao", "comentário lido com atraso: espera aprovação (nunca responde sozinho)"
            from .poucos_canais import ADMITS
            if action == "auto" and ADMITS.search(res.get("reply") or ""):
                action, why = "aprovacao", "a resposta pede desculpa/assume culpa: espera aprovação (só lamentar)"
            from .poucos_canais import PUBLIC_FORBIDDEN
            bad = PUBLIC_FORBIDDEN.search(" ".join(str(res.get(k) or "") for k in ("reply", "private_reply")))
            if action == "auto" and bad:
                action, why = "aprovacao", f"a resposta tem «{bad.group(0)}» (proibido em textos públicos): espera aprovação"
            if limit_reached and why.startswith("limite"):
                _notify_limit(acc, daily_limit(settings_acc))
            if action == "auto":
                if plan is not None:
                    reply_id, pinfo = _send_comment_rule(acc, row, res, item_id)
                    res.update(pinfo)
                else:
                    reply_id = _send(acc, row, res)
                via, note, auto_sent = "auto", f"respondido sozinho ({why})", True
                if res.get("private_sent"):
                    note += " · mensagem privada enviada"
                elif res.get("private_error"):
                    note += f" · a mensagem privada falhou ({res['private_error'][:150]}): resposta pública com o número"
            elif action == "registar":
                status, note = "ignorado", why
            else:
                status, note = "proposta", why
        elif intent == "spam" or not res.get("reply"):
            # vem também ao Telegram, com a proposta de ignorar (o David decide)
            status, note = "proposta", "spam (proposta: ignorar)" if intent == "spam" else "sem resposta proposta"
        else:
            # modo «Propor e eu aprovo»: nada sai sem aprovação
            status, note = "proposta", ("parceria: espera sempre pela aprovação" if intent == "parceria" else
                                        "à espera de aprovação" + (" (reclamação/urgência)" if intent == "reclamacao"
                                                                   or res.get("alert") else ""))
    except Exception as exc:  # noqa: BLE001
        status, note = "erro", str(exc)
    if contacts:
        note = ((note + " · ") if note else "") + "o comentário tem telefone/email (não repetido na resposta)"
    with connect() as conn:
        conn.execute("UPDATE inbox SET intent=?, category=?, reply=?, private_reply=?, status=?, note=?, replied_at=?, "
                     "approved_via=?, reply_id=?, reply_fallback=? WHERE id=?",
                     (res.get("intent"), res.get("categoria"), res.get("reply"), res.get("private_reply") or None, status,
                      note, now() if status == "respondido" else None, via, reply_id, res.get("reply_fallback") or None,
                      item_id))
    if plan is not None and plan.get("limit_hit"):
        _notify_private_limit(acc, row, item_id)
    if auto_sent:
        _notify_auto(acc, row, res, item_id, deletable=bool(reply_id) and row["kind"] == "comment"
                     and acc.platform in ("facebook_page", "instagram", "youtube", "tiktok"))
    elif status == "ignorado" and res.get("categoria") == "spam" and mode in ("simples", "auto"):
        _notify_spam(acc, row, item_id)
    else:
        _notify(acc, row, res, status, note, contacts, item_id)
    return status


def approve(item_id: int, text: str | None = None, user_id: int | None = None, via: str = "dashboard") -> str:
    """Envia uma resposta proposta (com o texto editado, se houver)."""
    with connect() as conn:
        row = conn.execute("SELECT * FROM inbox WHERE id=?", (item_id,)).fetchone()
    if not row or row["status"] not in ("proposta", "erro"):
        raise ValueError("Esta resposta já não está à espera de aprovação.")
    if row["network"] in META_NETWORKS and not meta_on():
        raise ValueError("O Facebook/Instagram está desligado no Carretos Studio (Mensagens → interruptor da Meta): "
                         "não enviei nada.")
    acc = accounts().get(row["account_id"])
    if in_fb_group(acc, row):
        with connect() as conn:
            conn.execute("UPDATE inbox SET status='aviso', note=? WHERE id=?", (GROUP_NOTE, item_id))
        raise ValueError("Este comentário é num Grupo do Facebook: a Meta não deixa a app responder em grupos. "
                         "Não enviei nada; se quiser, responda no próprio Facebook.")
    reply = (text if text is not None else row["reply"] or "").strip()
    if not reply:
        raise ValueError("A resposta está vazia.")
    from .content.guard import found_terms
    bad = [w for _, w in found_terms(acc.id, reply)]
    if bad or "[PREENCHER" in reply:
        raise ValueError("A resposta tem palavras proibidas ou partes por preencher: " + "; ".join(bad or ["[PREENCHER]"]))
    if row["kind"] == "comment" and comment_exists(acc, row) is False:
        mark_deleted(item_id, acc, row)
        raise ValueError("O comentário foi apagado pelo autor: não enviei nada.")
    if already_answered(acc, row):
        with connect() as conn:
            conn.execute("UPDATE inbox SET status='ignorado', note=? WHERE id=?",
                         ("já respondido por outra pessoa ou automação", item_id))
        raise ValueError("Já tinha sido respondido por outra pessoa: não enviei.")
    from .poucos_canais import in_rule
    pinfo = {"private_sent": "", "private_error": ""}
    if row["kind"] == "comment" and in_rule(acc):
        # contas da Carretos: sai a mensagem privada que estava na proposta (vista por quem aprova) e depois a pública;
        # se a privada falhar, a pública passa a ser a do número (se o texto aprovado falava da mensagem privada)
        fallback = row["reply_fallback"] if "reply_fallback" in row.keys() else ""
        res = {"reply": reply, "private_reply": row["private_reply"] or "",
               "reply_fallback": (fallback if (fallback and "privad" in reply.lower()) else reply)}
        reply_id, pinfo = _send_comment_rule(acc, row, res, item_id)
        reply = res["reply"]
        if pinfo["private_error"]:
            _tg("\n".join([_head("⚠️", "Mensagem privada falhou", acc, row), *_body(row, 200),
                           f"Motivo: {_h(pinfo['private_error'][:300])}", f"Saiu no comentário: {_h(reply)}"]))
    else:
        # só sai o texto aprovado: nunca uma mensagem privada extra (com texto não revisto)
        reply_id = _send(acc, row, {"reply": reply, "private_reply": ""})
    via = via if via in ("dashboard", "telegram") else "dashboard"
    who = ""
    with connect() as conn:
        if user_id:
            u = conn.execute("SELECT name, username FROM users WHERE id=?", (user_id,)).fetchone()
            who = (u["name"] or u["username"]) if u else f"utilizador {user_id}"
        extra = (" · mensagem privada enviada" if pinfo["private_sent"] else
                 f" · a mensagem privada falhou ({pinfo['private_error'][:150]})" if pinfo["private_error"] else "")
        conn.execute("UPDATE inbox SET reply=?, status='respondido', note=?, replied_at=?, approved_by=?, approved_via=?, "
                     "reply_id=?, private_reply=? WHERE id=?",
                     (reply, f"aprovado por {who or '?'} ({'botão do Telegram' if via == 'telegram' else 'dashboard'})" + extra,
                      now(), user_id, via, reply_id or None, pinfo["private_sent"] or None, item_id))
    _log_aviso(item_id, acc.name, NETWORK_NAME.get(row["network"] or "", ""),
               f"resposta aprovada por {who or '?'} via {via} e enviada", True)
    return "respondido"


def comment_exists(acc: Account, row) -> bool | None:
    """O comentário ainda existe na rede? False = apagado; None = não foi possível confirmar."""
    try:
        if acc.platform.startswith("linkedin"):
            from .linkedin_inbox import comment_exists as li_exists
            return li_exists(acc, row["external_id"], row["context"] or "")
        if acc.platform == "youtube":
            from .youtube_inbox import comment_exists as yt_exists
            return yt_exists(acc, row)
        if acc.platform == "tiktok":
            from .tiktok_business import comment_exists as tt_exists
            return tt_exists(acc, row)
        from .http import ApiError, request
        from .meta_connect import graph
        try:
            request("GET", f"{graph()}/{row['external_id']}", retries=1,
                    params={"fields": "id", "access_token": acc.secret("access_token_env")})
            return True
        except ApiError as exc:
            msg = str(exc)
            if "does not exist" in msg or '"code":100' in msg.replace(" ", "") or "-> 404" in msg:
                return False
            return None
    except Exception:  # noqa: BLE001
        return None


def mark_deleted(item_id: int, acc: Account, row) -> None:
    """Comentário apagado pelo autor: deixa de esperar pela aprovação e avisa no Telegram."""
    with connect() as conn:
        conn.execute("UPDATE inbox SET status='apagado', note=? WHERE id=?", ("apagado pelo autor", item_id))
    try:
        _tg("\n".join([_head("🗑", "Apagado pelo autor", acc, row), *_body(row, 200),
                       "Já não precisa de decidir nada."]), silent=True)
    except Exception:  # noqa: BLE001
        pass
    _log_aviso(item_id, acc.name, NETWORK_NAME.get(row["network"] or "", ""), "apagado pelo autor", True)


RETENTION_DAYS = 365      # política de privacidade: comentários e mensagens guardados no máximo 12 meses


YOUTUBE_RETENTION_DAYS = 30   # regras da API do YouTube: comentários de terceiros no máximo 30 dias


def purge_old(days: int = RETENTION_DAYS) -> int:
    """Apaga os comentários e mensagens com mais de 12 meses (política de privacidade) e os do YouTube com mais de
    30 dias (regras da API do YouTube). Devolve quantos apagou."""
    limit = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    yt_limit = (datetime.now() - timedelta(days=YOUTUBE_RETENTION_DAYS)).isoformat(timespec="seconds")
    with connect() as conn:
        n = conn.execute("DELETE FROM inbox WHERE created_at < ?", (limit,)).rowcount
        n += conn.execute("DELETE FROM inbox WHERE network='youtube' AND created_at < ?", (yt_limit,)).rowcount
    return n


def ignore(item_id: int) -> None:
    with connect() as conn:
        conn.execute("UPDATE inbox SET status='ignorado', note=? WHERE id=? AND status IN ('proposta','erro','novo')",
                     ("ignorado no dashboard", item_id))


def _send(acc: Account, row, res: dict) -> str:
    """Publica a resposta. Devolve o id da resposta publicada ("" se a rede não o der).
    Última proteção: nenhum link longo do WhatsApp sai (troca pelo link curto da conta e rede)."""
    from .poucos_canais import fix_links, fix_wording
    res = {**res, "reply": fix_wording(fix_links(acc, res.get("reply") or "", row["kind"])),
           "private_reply": fix_wording(fix_links(acc, res.get("private_reply") or "", "message"))}
    if acc.platform.startswith("linkedin"):
        from .linkedin_inbox import reply as li_reply
        ctx = row["context"] or ""
        return li_reply(acc, row["external_id"], res["reply"], parent=ctx.split("|", 1)[1] if "|" in ctx else "") or ""
    if acc.platform == "youtube":
        from .youtube_inbox import reply as yt_reply
        return yt_reply(acc, row, res["reply"])
    if acc.platform == "tiktok":
        from .tiktok_business import reply as tt_reply
        return tt_reply(acc, row, res["reply"])
    from .http import request
    from .meta_connect import graph
    token = acc.secret("access_token_env")

    def _id(r):
        try:
            d = r.json() or {}
            return str(d.get("id") or d.get("message_id") or "")
        except Exception:  # noqa: BLE001
            return ""
    if row["kind"] == "comment":
        edge = "replies" if acc.platform == "instagram" else "comments"
        tagged = fb_mention(acc, res["reply"], row["author"], row["author_id"])
        r = None
        if tagged != res["reply"]:
            # Facebook: a Página identifica quem comentou (@[PSID] → o nome dele, com aviso); se a Meta não deixar,
            # sai a resposta normal, com o nome escrito
            try:
                r = request("POST", f"{graph()}/{row['external_id']}/{edge}", retries=1,
                            data={"message": tagged, "access_token": token})
                rid = _id(r)
                if rid:
                    got = request("GET", f"{graph()}/{rid}", retries=1,
                                  params={"fields": "message,message_tags", "access_token": token}).json()
                    if not got.get("message_tags") and "@[" in (got.get("message") or ""):
                        request("POST", f"{graph()}/{rid}", data={"message": res["reply"], "access_token": token})
            except Exception:  # noqa: BLE001
                r = None
        if r is None:
            r = request("POST", f"{graph()}/{row['external_id']}/{edge}", data={"message": res["reply"], "access_token": token})
        if res.get("private_reply") and account_settings(acc.id)["private"]:
            request("POST", f"{graph()}/me/messages", json={
                "recipient": {"comment_id": row["external_id"]}, "message": {"text": res["private_reply"]}},
                params={"access_token": token})
        return _id(r)
    r = request("POST", f"{graph()}/me/messages", json={
        "recipient": {"id": row["author_id"]}, "messaging_type": "RESPONSE", "message": {"text": res["reply"]}},
        params={"access_token": token})
    return _id(r)


def fb_mention(acc: Account, reply: str, author: str, author_id: str) -> str:
    """Facebook (Página): troca o primeiro nome da saudação pela menção à pessoa (@[PSID]), que aparece com o nome
    dela e lhe chega como aviso (a Meta deixa a Página mencionar quem comentou nas suas publicações).
    «Olá Sr. Armindo! …» → «Olá Sr. @[123]! …» (aparece «Olá Sr. Armindo Pereira! …»)."""
    if acc.platform != "facebook_page" or not author_id or not reply or is_own(author_id, author):
        return reply
    name = first_name(author)
    if not name:
        return reply
    head, rest = reply[:60], reply[60:]
    new_head, n = _re.subn(rf"\b{_re.escape(name)}\b", f"@[{author_id}]", head, count=1)
    return new_head + rest if n else reply


def delete_reply(item_id: int, user_name: str = "") -> None:
    """Apaga a resposta publicada (só comentários do Facebook/Instagram; as mensagens privadas não se apagam)."""
    from .http import request
    from .meta_connect import graph
    with connect() as conn:
        row = conn.execute("SELECT * FROM inbox WHERE id=?", (item_id,)).fetchone()
    if not row or row["status"] != "respondido" or not row["reply_id"]:
        raise ValueError("Não há resposta publicada que se possa apagar.")
    acc = accounts().get(row["account_id"])
    if not acc or row["kind"] != "comment" or acc.platform not in ("facebook_page", "instagram", "youtube", "tiktok"):
        raise ValueError("Esta resposta não se pode apagar pelo Studio: apague-a na própria rede.")
    if acc.platform == "youtube":
        from .youtube_inbox import delete as yt_delete
        yt_delete(acc, row["reply_id"])
    elif acc.platform == "tiktok":
        from .tiktok_business import delete as tt_delete
        tt_delete(acc, row["reply_id"], (row["context"] or "").split("|")[0])
    else:
        request("DELETE", f"{graph()}/{row['reply_id']}", params={"access_token": acc.secret("access_token_env")})
    with connect() as conn:
        conn.execute("UPDATE inbox SET status='retirado', note=? WHERE id=?",
                     (f"resposta apagada por {user_name or '?'} em {now()[:16].replace('T', ' ')}", item_id))
    _log_aviso(item_id, acc.name, NETWORK_NAME.get(row["network"] or "", ""), f"resposta apagada por {user_name}", True)


INTENT_NAME = {"elogio": "elogio", "preco": "preço", "marcacao": "marcação", "pergunta": "pergunta",
               "candidatura": "candidatura", "parceria": "parceria", "reclamacao": "reclamação", "spam": "spam",
               "outro": "outro"}


def _who(row) -> str:
    if row["network"] == "linkedin":
        return (row["author"] or "um membro do LinkedIn (o LinkedIn não dá o nome)")
    a = (row["author"] or "").strip()
    if not a:
        return "desconhecido"
    return f"@{a.lstrip('@')}" if row["network"] == "instagram" else a


# ------------------------------------------------------------------ avisos no Telegram (formato aprovado a 29/11/2026)
# 1.ª linha: o que tem de fazer + conta + rede a negrito; 2.ª linha: o tipo (comentário / mensagem privada) a negrito.
# Tocam só os que pedem ação (✋ aprovar, ⚠️ reclamação, ✉️ mensagem privada pessoal); o resto chega sem som.
def _h(s) -> str:
    import html as _html
    return _html.escape(str(s or ""), quote=False)


def _short(acc: Account) -> str:
    return acc.name.split("(")[0].strip() or acc.name


def _kind_line(row) -> str:
    if row["kind"] != "message":
        return "Comentário a uma publicação"
    return {"facebook": "Mensagem privada (Messenger)", "instagram": "Mensagem privada (Direct)"}.get(
        row["network"] or "", "Mensagem privada")


def _head(icon: str, title: str, acc: Account, row, extra: str = "") -> str:
    rede = NETWORK_NAME.get(row["network"] or "", row["network"] or "")
    return (f"{icon} <b>{_h(title)}</b> · <b>{_h(_short(acc))}</b> · <b>{_h(rede)}</b>"
            + (f" · {_h(extra)}" if extra else "") + f"\n<b>{_kind_line(row)}</b>")


def _body(row, limit: int = 300) -> list[str]:
    text = (row["text"] or "").strip()
    return [f"👤 {_h(_who(row))}", f"💬 «{_h(text[:limit])}{'…' if len(text) > limit else ''}»"]


def _view_link(row, item_id: int) -> str:
    from .routine import dashboard_url
    if row["network"] == "facebook" and row["kind"] == "comment" and row["external_id"]:
        return f"https://www.facebook.com/{row['external_id']}"
    if row["network"] == "linkedin":
        return post_link(row)
    if row["network"] == "youtube":
        from .youtube_inbox import view_link
        return view_link(row)
    if row["network"] == "tiktok":
        from .tiktok_business import view_link as tt_link
        return tt_link(row)
    return dashboard_url(f"/mensagens/item/{item_id}")


def _tg(text: str, buttons=None, silent: bool = False) -> None:
    from . import notify
    try:
        notify.send(text, buttons=buttons, html=True, silent=silent, per_row=2)
    except TypeError:                                  # simulações antigas de notify.send (testes)
        notify.send(text, buttons=buttons)


def _notify(acc: Account, row, res: dict, status: str, note, contacts: bool, item_id: int) -> None:
    """Aviso de cada comentário/mensagem que NÃO saiu sozinho: à espera de aprovação (toca) ou só informação."""
    from .autoreply import CATEGORIES
    from .routine import dashboard_url
    rede = NETWORK_NAME.get(row["network"] or "", row["network"] or "")
    intent = res.get("intent") or "outro"
    catkey = res.get("categoria")
    cat = "spam (proposta: ignorar)" if intent == "spam" else (
        CATEGORIES[catkey][1] if catkey in CATEGORIES else INTENT_NAME.get(intent, intent))
    item_url = dashboard_url(f"/mensagens/item/{item_id}")
    waiting = status in ("proposta", "erro")
    if waiting:
        title = {"parceria": "APROVAR · Pedido de parceria", "candidatura": "APROVAR · Candidatura"}.get(intent, "APROVAR")
        if catkey == "elogio_equipa":
            title = f"APROVAR · Elogio a {res['elogiado']}" if res.get("elogiado") else "APROVAR · Elogio à equipa"
        elif catkey == "contacto_pessoal":
            title = "APROVAR · Convite/assunto pessoal"
        icon = "⚠️" if intent == "reclamacao" or res.get("alert") else "✋"
        if status == "erro":
            icon, title = "⚠️", "FALHOU · tente outra vez"
    elif status == "ignorado":
        icon, title = "🙈", "Ignorado"
    else:
        icon, title = "ℹ️", "Comentário recebido"
    lines = [_head(icon, title, acc, row), *_body(row), f"🏷 {_h(cat)}"]
    if contacts:
        lines.append("⚠️ Tem telefone/email: não é repetido na resposta.")
    if intent == "spam" or not res.get("reply"):
        lines.append("✍️ <b>Proposta:</b> ignorar (não responder)")
    else:
        lines.append(f"✍️ <b>Proposta:</b> {_h(res.get('reply'))}")
        if res.get("private_reply") and row["kind"] == "comment":
            lines.append(f"✉️ <b>Mensagem privada (sai antes, ao aprovar):</b>\n{_h(res['private_reply'])}")
    if status == "erro":
        lines.append(f"Erro: {_h(note)}")
    elif status == "ignorado":
        lines.append(f"<i>Porquê: {_h(note or 'sem resposta proposta')}</i>")
    elif waiting and note and catkey:
        lines.append(f"<i>Porquê aprovação: {_h(note)}</i>")
    buttons = ([("✓ Aprovar", item_url + "?acao=aprovar"), ("✎ Editar", item_url + "?acao=editar"),
                ("✕ Ignorar", item_url + "?acao=ignorar")] if waiting else []) + [("🔗 Ver", _view_link(row, item_id))]
    ok, err = True, ""
    try:
        _tg("\n".join(lines), buttons=buttons, silent=not waiting)
    except Exception as exc:  # noqa: BLE001
        ok, err = False, str(exc)
    _log_aviso(item_id, acc.name, rede, cat, ok, err)
    if intent == "parceria":
        _email_parceria(acc, row, rede)


def _notify_elsewhere(acc: Account, row, item_id: int, other: str) -> None:
    """Houve resposta fora do Carretos Studio: só informação (sem som)."""
    rede = NETWORK_NAME.get(row["network"] or "", row["network"] or "")
    ok, err = True, ""
    try:
        _tg("\n".join([_head("ℹ️", "Já respondido fora do Studio", acc, row), *_body(row),
                       f"↩️ {_h((other or '(não foi possível ler o texto)')[:300])}"]),
            buttons=[("🔗 Ver", _view_link(row, item_id))], silent=True)
    except Exception as exc:  # noqa: BLE001
        ok, err = False, str(exc)
    _log_aviso(item_id, acc.name, rede, "já respondido fora do Studio", ok, err)


def _notify_dm(acc: Account, row, item_id: int) -> None:
    """Mensagem privada numa conta pessoal: só aviso (toca), sem resposta automática."""
    rede = NETWORK_NAME.get(row["network"] or "", row["network"] or "")
    ok, err = True, ""
    try:
        story = (row["text"] or "").startswith(STORY_LABEL)
        _tg("\n".join([_head("↩️" if story else "✉️", "Responderam à tua story" if story else "Tens uma mensagem privada",
                              acc, row, "sem resposta automática"), *_body(row, 500),
                       "Responde na app."]), buttons=[("🔗 Abrir no Studio", _view_link(row, item_id))])
    except Exception as exc:  # noqa: BLE001
        ok, err = False, str(exc)
    _log_aviso(item_id, acc.name, rede, "mensagem privada (só aviso)", ok, err)


def _conversation_link(acc: Account) -> str:
    """Caixa de entrada do Business Suite desta Página/conta (abre a conversa na app ou no computador)."""
    pid = page_id_for(acc) if acc.platform == "facebook_page" else ""
    return "https://business.facebook.com/latest/inbox/all" + (f"?asset_id={pid}" if pid else "")


def _notify_first(acc: Account, row, item_id: int, text: str, ok_sent: bool, note: str, urgent: bool = False) -> None:
    """1.ª mensagem do Messenger respondida (sem som; reclamação/urgência ou falha: com som)."""
    rede = NETWORK_NAME.get(row["network"] or "", row["network"] or "")
    if urgent and ok_sent:
        head = _head("⚠️", "Reclamação/urgência na 1.ª mensagem · respondida com o WhatsApp", acc, row, "")
    else:
        head = _head("📲", "1.ª mensagem → WhatsApp" if ok_sent else "1.ª mensagem: o envio FALHOU", acc, row,
                     "resposta enviada" if ok_sent else "")
    lines = [head, *_body(row, 400), *([f"↩️ {_h(text)}"] if ok_sent else [f"⚠️ {_h(note)}"])]
    if urgent and ok_sent:
        lines.append("👀 <b>Convém ver pessoalmente.</b>")
    ok, err = True, ""
    try:
        _tg("\n".join(lines), buttons=[("💬 Abrir a conversa", _conversation_link(acc)), ("🔗 Ver", _view_link(row, item_id))],
            silent=ok_sent and not urgent)
    except Exception as exc:  # noqa: BLE001
        ok, err = False, str(exc)
    _log_aviso(item_id, acc.name, rede, ("1.ª mensagem: reclamação/urgência" if urgent else "1.ª mensagem → WhatsApp")
               if ok_sent else "1.ª mensagem: erro", ok, err)


def _notify_followup(acc: Account, row, item_id: int, res: dict, ok_sent: bool, note: str) -> None:
    """Mensagem seguinte respondida pela IA (ou com o lembrete fixo). Reclamações/urgências: com som."""
    rede = NETWORK_NAME.get(row["network"] or "", row["network"] or "")
    urgent = bool(res.get("urgente")) or not ok_sent
    title = ("⚠️", "Reclamação/urgência · respondida com o WhatsApp") if res.get("urgente") else \
        ("💬", "Mensagem seguinte · respondida com o WhatsApp")
    if not ok_sent:
        title = ("⚠️", "Mensagem seguinte · o envio FALHOU")
    lines = [_head(title[0], title[1], acc, row, note), *_body(row, 500), f"↩️ {_h(res.get('reply'))}"]
    if res.get("urgente"):
        lines.append("👀 <b>Convém ver pessoalmente.</b>")
    ok, err = True, ""
    try:
        _tg("\n".join(lines), buttons=[("💬 Abrir a conversa", _conversation_link(acc)), ("🔗 Ver", _view_link(row, item_id))],
            silent=not urgent)
    except Exception as exc:  # noqa: BLE001
        ok, err = False, str(exc)
    _log_aviso(item_id, acc.name, rede, f"mensagem seguinte ({'IA' if res.get('via') == 'ia' else 'lembrete fixo'})", ok, err)


def _notify_dm_rule(acc: Account, row, item_id: int, cat: str) -> None:
    """Mensagem privada na regra «Poucos canais» que não leva resposta automática: aviso (toca), com o nome, a conta,
    o texto/anexos e o botão para abrir a conversa."""
    rede = NETWORK_NAME.get(row["network"] or "", row["network"] or "")
    if cat == "primeira_mensagem_ig":
        head, tail = _head("✉️", "1.ª mensagem no Instagram", acc, row, "respondida pela Meta"), \
            "A regra automática da Meta já enviou o WhatsApp; o Studio não enviou nada."
    elif cat == "primeira_mensagem":
        head, tail = _head("✉️", "1.ª mensagem", acc, row, "já respondida fora do Studio"), "Veja na conversa."
    else:
        head, tail = _head("✉️", "Mensagem a precisar de resposta", acc, row, "depois da 1.ª mensagem"), \
            "Responda na conversa (sem resposta automática)."
    ok, err = True, ""
    try:
        _tg("\n".join([head, *_body(row, 600), tail]),
            buttons=[("💬 Abrir a conversa", _conversation_link(acc)), ("🔗 Ver no Studio", _view_link(row, item_id))])
    except Exception as exc:  # noqa: BLE001
        ok, err = False, str(exc)
    _log_aviso(item_id, acc.name, rede, {"primeira_mensagem_ig": "1.ª mensagem Instagram (só aviso)",
                                         "depois_primeira": "mensagem depois da 1.ª (resposta humana)"}.get(cat, "mensagem (só aviso)"),
               ok, err)


TEAM_COMMENT_GROUPS = ("carretos", "auron")   # Carretos Group (IG, FB, TikTok, LinkedIn, YouTube) e AURON (IG, FB)


def all_team_comments(acc) -> bool:
    """Decisão do David (13/12/2026): o Telegram dele recebe TODOS os comentários das contas da equipa, incluindo os
    que o Studio ignora logo à entrada (cada um com o que aconteceu e porquê). Os avisos à equipa não mudam."""
    return bool(acc) and getattr(acc, "group", "") in TEAM_COMMENT_GROUPS


def _notify_team_ignored(acc, row, item_id: int, reason: str) -> None:
    """Comentário de uma conta da equipa que o Studio ignora sem passar pela IA: aviso curto, sem som, ao David."""
    if not all_team_comments(acc) or row["kind"] != "comment":
        return
    rede = NETWORK_NAME.get(row["network"] or "", row["network"] or "")
    ok, err = True, ""
    try:
        _tg("\n".join([_head("🙈", "Ignorado", acc, row), *_body(row), f"<i>Porquê: {_h(reason)}</i>"]),
            buttons=[("🔗 Ver", _view_link(row, item_id))], silent=True)
    except Exception as exc:  # noqa: BLE001
        ok, err = False, str(exc)
    _log_aviso(item_id, acc.name, rede, f"ignorado ({reason})", ok, err)


def _notify_auto(acc: Account, row, res: dict, item_id: int, deletable: bool) -> None:
    """Cada resposta automática enviada: o que chegou, o que saiu e o botão para APAGAR. Sem som, exceto
    reclamações/assuntos sensíveis (já respondidos com o WhatsApp, mas convém ver)."""
    from .autoreply import CATEGORIES, SERIOUS
    from .routine import dashboard_url
    rede = NETWORK_NAME.get(row["network"] or "", row["network"] or "")
    cat = res.get("categoria") or ""
    serious = cat in SERIOUS or (bool(res.get("alert")) and cat not in ("contacto_pessoal", "elogio_equipa"))
    if cat == "contacto_pessoal":
        head = _head("📨", "Convite/assunto pessoal", acc, row, "respondido sozinho")
    elif cat == "elogio_equipa":
        head = _head("👏", f"Elogio a {res['elogiado']}" if res.get("elogiado") else "Elogio à equipa", acc, row,
                     "respondido sozinho")
    elif serious:
        head = _head("⚠️", "Reclamação", acc, row, "já respondido com o WhatsApp")
    else:
        head = _head("🤖", "Respondido sozinho", acc, row)
    lines = [head, *_body(row), f"↩️ {_h(res.get('reply'))}"]
    if res.get("private_sent"):
        lines.append(f"✉️ <b>Mensagem privada enviada:</b>\n{_h(res['private_sent'])}")
    elif res.get("private_error"):
        lines.append(f"⚠️ <b>A mensagem privada falhou</b> ({_h(res['private_error'][:300])}): respondido no comentário "
                     "com o número.")
        serious = True
    if serious:
        lines.append("👀 <b>Convém ver pessoalmente.</b>")
    elif cat == "elogio_equipa":
        lines.append("<i>Para reencaminhar à equipa.</i>")
    buttons = ([("🗑 Apagar resposta", dashboard_url(f"/mensagens/item/{item_id}?acao=apagar"))] if deletable else []) \
        + [("🔗 Ver", _view_link(row, item_id))]
    ok, err = True, ""
    try:
        _tg("\n".join(lines), buttons=buttons, silent=not serious)
    except Exception as exc:  # noqa: BLE001
        ok, err = False, str(exc)
    _log_aviso(item_id, acc.name, rede, f"respondido sozinho ({CATEGORIES.get(cat, ('', cat))[1]})", ok, err)


def _notify_spam(acc: Account, row, item_id: int) -> None:
    """Ofensa/spam: sem resposta, fica registado e chega um aviso curto, sem som."""
    rede = NETWORK_NAME.get(row["network"] or "", row["network"] or "")
    ok, err = True, ""
    try:
        _tg("\n".join([_head("🚫", "Spam / ofensa", acc, row, "sem resposta"), *_body(row),
                       "Se quiser, apague ou oculte na rede."]), buttons=[("🔗 Ver", _view_link(row, item_id))],
            silent=True)
    except Exception as exc:  # noqa: BLE001
        ok, err = False, str(exc)
    _log_aviso(item_id, acc.name, rede, "ofensa/spam (registado, sem resposta)", ok, err)


def _limit_path():
    return _cfg.DATA_DIR / "limite_respostas.json"


def _notify_limit(acc: Account, limit: int) -> None:
    """Uma vez por dia e por conta: chegou ao limite de respostas automáticas (tudo passa a aprovação)."""
    day = datetime.now().strftime("%Y-%m-%d")
    try:
        data = json.loads(_limit_path().read_text(encoding="utf-8")) if _limit_path().exists() else {}
    except (OSError, ValueError):
        data = {}
    if data.get(acc.id) == day:
        return
    data[acc.id] = day
    _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _limit_path().write_text(json.dumps(data), encoding="utf-8")
    try:
        _tg(f"⏸ <b>Limite atingido</b> · <b>{_h(_short(acc))}</b>\n{limit} respostas automáticas hoje. Até amanhã, "
            "tudo passa a esperar pela sua aprovação.")
    except Exception:  # noqa: BLE001
        pass


def _notify_group(acc: Account, row, item_id: int) -> None:
    ok, err = True, ""
    try:
        _tg("\n".join([_head("👥", "Comentário num Grupo do Facebook", acc, row, "sem resposta"), *_body(row, 500),
                       "A Meta não deixa a app responder em grupos: responda no Facebook se quiser."]),
            buttons=[("🔗 Ver publicação", f"https://www.facebook.com/{row['context']}")], silent=True)
    except Exception as exc:  # noqa: BLE001
        ok, err = False, str(exc)
    _log_aviso(item_id, acc.name, "Facebook", "comentário em grupo (só aviso)", ok, err)


def _log_aviso(item_id: int, conta: str, rede: str, cat: str, ok: bool, err: str = "") -> None:
    """Uma linha por aviso (enviado ou falhado): no registo do processo e em data/avisos_comentarios.jsonl
    (⚙ Configurar → Registos)."""
    from .redact import redact
    from .notify import chat_tail
    line = (f"aviso Telegram comentário #{item_id} ({conta} · {rede} · {cat}): "
            + (f"enviado para o chat {chat_tail()}" if ok else f"FALHOU — {redact(err)[:300]}"))
    print(datetime.now().strftime("%H:%M"), line, flush=True)
    try:
        path = _cfg.DATA_DIR / "avisos_comentarios.jsonl"
        _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
        rows = path.read_text(encoding="utf-8").splitlines()[-299:] if path.exists() else []
        rows.append(json.dumps({"at": now(), "linha": line, "ok": ok}, ensure_ascii=False))
        path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    except OSError:
        pass


def avisos_log(limit: int = 50) -> list[dict]:
    try:
        rows = [json.loads(x) for x in (_cfg.DATA_DIR / "avisos_comentarios.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    except (OSError, ValueError):
        return []
    return rows[-limit:][::-1]


def _email_parceria(acc: Account, row, rede: str) -> None:
    from .web import mailer
    if not mailer.configured():
        return
    body = (f"Chegou um pedido de parceria num comentário do {rede} ({acc.name}).\n\n"
            f"Excerto: «{(row['text'] or '')[:500]}»\n\nPublicação: {post_link(row)}\n\n"
            "A resposta proposta está no Carretos Studio → Mensagens, à espera de aprovação (nunca sai sozinha).")
    for to in parcerias_avisos():
        try:
            mailer.send(to, f"Pedido de parceria no {rede}", body)
        except Exception:  # noqa: BLE001
            pass


def _alert(acc: Account, row, res: dict, status: str, note) -> None:
    from . import notify
    from .routine import dashboard_url
    what = "Comentário" if row["kind"] == "comment" else "Mensagem"
    head = "⚠️ Resposta automática falhou" if status == "erro" else f"👀 {what} a ver ({res.get('intent')})"
    try:
        notify.send(f"{head} em {acc.name}:\n«{(row['text'] or '')[:400]}»\n"
                    + (f"Resposta enviada: {res.get('reply')}\n" if status == "respondido" else f"Erro: {note}\n")
                    + dashboard_url("/mensagens"))
    except Exception:  # noqa: BLE001
        pass


# ------------------------------------------------------------------ ativar na Meta
def page_id_for(acc: Account) -> str | None:
    if acc.platform == "facebook_page":
        return acc.secret("page_id_env")
    from .meta_connect import discovered
    ig = acc.secret("user_id_env")
    return next((p["id"] for p in discovered().get("pages", []) if (p.get("ig") or {}).get("id") == ig), None)


# ------------------------------------------------------------------ Páginas de Facebook: ir buscar os comentários
def fb_interval_minutes() -> int:
    try:
        return max(2, int(os.environ.get("FACEBOOK_COMMENTS_MINUTES", "5")))
    except ValueError:
        return 5


def _fb_state_path():
    return _cfg.DATA_DIR / "facebook_leitura.json"


def poll_facebook_pages(force: bool = False) -> list[str]:
    """Além dos avisos (webhooks) da Meta, vai buscar os comentários recentes das Páginas de Facebook e das contas
    Instagram ligadas
    (posts dos últimos 30 dias) e trata os novos como se tivessem chegado pelo webhook (mesmo id: não duplica).
    Só comentários depois de a conta estar ligada; os da própria Página não contam."""
    from .http import request
    from .meta_connect import graph
    try:
        st = json.loads(_fb_state_path().read_text(encoding="utf-8")) if _fb_state_path().exists() else {}
    except (OSError, ValueError):
        st = {}
    import time as _t
    if not meta_on():
        return []
    if not force and _t.time() - st.get("last_poll", 0) < fb_interval_minutes() * 60:
        return []
    st["last_poll"] = _t.time()
    lines = []
    since_30d = int(_t.time() - 30 * 86400)
    for acc in eligible_accounts():
        if acc.platform not in ("facebook_page", "instagram"):
            continue
        cfg = account_settings(acc.id)
        if not cfg.get("enabled"):
            continue
        first = st.setdefault("since", {}).setdefault(acc.id, now())      # 1.ª leitura: só daqui para a frente
        since = max(first, cfg.get("enabled_at") or first, meta_switch().get("on_since") or first)
        token = acc.secret("access_token_env")
        if acc.platform == "instagram":
            lines.append(_poll_instagram(acc, token, since, since_30d))
            continue
        pid = page_id_for(acc)
        if not pid or not token:
            continue
        try:
            fields = ("id,created_time,comments.limit(50).order(reverse_chronological){id,message,created_time,from,"
                      "comments.limit(25){id,message,created_time,from}}")
            # as 15 publicações mais recentes, mesmo que antigas (um comentário novo num post antigo também conta)
            data = request("GET", f"{graph()}/{pid}/posts", retries=1, params={
                "fields": fields, "limit": 15, "access_token": token}).json().get("data", [])
        except Exception as exc:  # noqa: BLE001
            from .redact import redact
            lines.append(f"Facebook comentários {acc.name}: erro — {redact(str(exc))[:300]}")
            continue
        items = []
        for post in data:
            for c in ((post.get("comments") or {}).get("data") or []):
                for cc in [c] + (((c.get("comments") or {}).get("data")) or []):
                    frm = cc.get("from") or {}
                    when = (cc.get("created_time") or "")[:19]
                    if not cc.get("id") or str(frm.get("id", "")) == str(pid) or (when and when < since[:19]):
                        continue
                    items.append({"account_id": acc.id, "network": "facebook", "kind": "comment",
                                  "external_id": cc["id"], "author_id": str(frm.get("id", "")),
                                  "author": frm.get("name", ""), "text": cc.get("message", ""),
                                  "context": post.get("id", ""), "own": str(pid)})
        new = receive_items(items, background=False)
        lines.append(f"Facebook comentários {acc.name}: {len(data)} posts lidos, {len(new)} comentário(s) novo(s)")
    _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _fb_state_path().write_text(json.dumps(st), encoding="utf-8")
    return lines


def _poll_instagram(acc: Account, token: str, since: str, since_30d: int) -> str:
    """Comentários (e respostas) novos nas 15 publicações mais recentes de uma conta Instagram ligada (mesmo que a
    publicação seja antiga); os da própria conta não contam; o mesmo id do webhook, por isso nunca duplica."""
    from .http import request
    from .meta_connect import graph
    ig = acc.secret("user_id_env")
    if not ig or not token:
        return f"Instagram comentários {acc.name}: sem conta ligada"
    try:
        fields = ("id,timestamp,comments.limit(50){id,text,timestamp,username,from,"
                  "replies.limit(25){id,text,timestamp,username,from}}")
        data = request("GET", f"{graph()}/{ig}/media", retries=1, params={
            "fields": fields, "limit": 15, "access_token": token}).json().get("data", [])
    except Exception as exc:  # noqa: BLE001
        from .redact import redact
        return f"Instagram comentários {acc.name}: erro — {redact(str(exc))[:300]}"
    own_user = (acc.handle or "").lower().lstrip("@")
    items = []
    for media in data:
        # todas as publicações recentes (15), mesmo antigas: o que conta é a data do COMENTÁRIO
        for c in ((media.get("comments") or {}).get("data") or []):
            for cc in [c] + (((c.get("replies") or {}).get("data")) or []):
                frm = cc.get("from") or {}
                user = (cc.get("username") or frm.get("username") or "").lower()
                when = (cc.get("timestamp") or "")[:19]
                if not cc.get("id") or str(frm.get("id", "")) == str(ig) or (own_user and user == own_user) \
                        or (when and when < since[:19]):
                    continue
                items.append({"account_id": acc.id, "network": "instagram", "kind": "comment",
                              "external_id": cc["id"], "author_id": str(frm.get("id", "")), "author": user,
                              "text": cc.get("text", ""), "context": media.get("id", ""), "own": str(ig)})
    new = receive_items(items, background=False)
    return f"Instagram comentários {acc.name}: {len(data)} publicações lidas, {len(new)} comentário(s) novo(s)"


def meta_diagnose() -> dict:
    """Diagnóstico dos avisos da Meta (só leitura): campos subscritos na app (objeto page/instagram) e, por
    Página, se a app está instalada (subscribed_apps) e com que campos, e as autorizações do token."""
    from .http import request
    from .meta_connect import graph
    app_id, secret = os.environ.get("META_APP_ID", ""), os.environ.get("META_APP_SECRET", "")
    out: dict = {"app": {}, "pages": [], "at": now()}
    app_token = f"{app_id}|{secret}" if app_id and secret else ""
    if app_token:
        try:
            subs = request("GET", f"{graph()}/{app_id}/subscriptions", retries=1,
                           params={"access_token": app_token}).json().get("data", [])
            out["app"] = {s.get("object"): {"active": s.get("active"), "fields": [f.get("name") for f in s.get("fields", [])],
                                            "callback": s.get("callback_url", "")} for s in subs}
        except Exception as exc:  # noqa: BLE001
            out["app_error"] = str(exc)[:300]
    for acc in eligible_accounts():
        if acc.platform not in ("facebook_page", "instagram"):
            continue
        row = {"account": acc.name, "platform": acc.platform}
        pid, token = page_id_for(acc), acc.secret("access_token_env")
        row["page_id"] = pid or ""
        try:
            apps = request("GET", f"{graph()}/{pid}/subscribed_apps", retries=1,
                           params={"access_token": token}).json().get("data", []) if pid else []
            mine = next((a for a in apps if str(a.get("id")) == str(app_id)), None)
            row["installed"] = bool(mine)
            row["fields"] = (mine or {}).get("subscribed_fields", [])
            # TODAS as apps instaladas na Página (ex.: ManyChat): nome, id e campos (só leitura)
            row["apps"] = [{"name": a.get("name", "?"), "id": str(a.get("id", "")),
                            "fields": a.get("subscribed_fields", []), "ours": str(a.get("id")) == str(app_id)}
                           for a in apps]
        except Exception as exc:  # noqa: BLE001
            row["error"] = str(exc)[:300]
        if app_token and token:
            try:
                d = request("GET", f"{graph()}/debug_token", retries=1,
                            params={"input_token": token, "access_token": app_token}).json().get("data", {})
                scopes = set(d.get("scopes", []))
                need = {"pages_manage_metadata", "pages_read_user_content", "pages_manage_engagement",
                        "pages_read_engagement", "pages_show_list"} | (
                    {"pages_messaging"} if acc.platform == "facebook_page" else {"instagram_manage_comments"})
                row["missing"] = sorted(need - scopes)
                row["token_type"] = d.get("type", "")
            except Exception as exc:  # noqa: BLE001
                row["token_error"] = str(exc)[:200]
        out["pages"].append(row)
    _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    (_cfg.DATA_DIR / "meta_diagnostico.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def last_meta_diagnose() -> dict:
    try:
        return json.loads((_cfg.DATA_DIR / "meta_diagnostico.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def subscribe(acc: Account) -> str:
    """Subscreve a Página (a da conta, ou a ligada ao Instagram) para a Meta enviar comentários e mensagens."""
    from .http import request
    from .meta_connect import graph
    pid = page_id_for(acc)
    if not pid:
        raise ValueError("não encontrei a Página ligada a esta conta (volte a 'Ligar com o Facebook')")
    request("POST", f"{graph()}/{pid}/subscribed_apps",
            data={"subscribed_fields": "feed,messages", "access_token": acc.secret("access_token_env")})
    save_account_settings(acc.id, subscribed_at=now())
    return pid


# ------------------------------------------------------------------ resumo do arranque (primeiras 48 horas)
def _summary_path():
    return _cfg.DATA_DIR / "resumo_automaticas.json"


def summary_state() -> dict:
    try:
        return json.loads(_summary_path().read_text(encoding="utf-8")) if _summary_path().exists() else {}
    except (OSError, ValueError):
        return {}


def mark_auto_started() -> None:
    """Chamado quando uma conta passa a «Responder sozinho ao simples»: começa a janela de 48 h dos resumos."""
    st = summary_state()
    if not st.get("start"):
        st["start"] = now()
        _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
        _summary_path().write_text(json.dumps(st), encoding="utf-8")


def daily_summary_text(day: str) -> str:
    """Resumo de um dia: respostas automáticas por conta e por categoria, e quantas foram para aprovação."""
    from .autoreply import CATEGORIES
    with connect() as conn:
        rows = conn.execute("SELECT account_id, category, status, approved_via FROM inbox WHERE created_at >= ? "
                            "AND created_at < ?", (day, day + "T99")).fetchall()
    names = {a.id: a.name for a in accounts().values()}
    auto, prop, per_acc, per_cat = 0, 0, {}, {}
    for r in rows:
        if r["approved_via"] == "auto":
            auto += 1
            per_acc[r["account_id"]] = per_acc.get(r["account_id"], 0) + 1
            c = CATEGORIES.get(r["category"] or "", ("", r["category"] or "?"))[1]
            per_cat[c] = per_cat.get(c, 0) + 1
        elif r["status"] in ("proposta", "erro"):
            prop += 1
    lines = [f"📊 <b>Resumo de {day}</b> · respostas automáticas",
             f"🤖 Enviadas sozinhas: <b>{auto}</b> · ✋ à espera de aprovação: <b>{prop}</b> · recebidos: {len(rows)}"]
    if per_acc:
        lines.append("Por conta: " + "; ".join(f"{names.get(k, k)} {v}" for k, v in sorted(per_acc.items(), key=lambda x: -x[1])))
    if per_cat:
        lines.append("Por categoria: " + "; ".join(f"{k} {v}" for k, v in sorted(per_cat.items(), key=lambda x: -x[1])))
    lines.append("Rever: Mensagens → «só automáticas».")
    return "\n".join(lines)


def maybe_send_daily_summary(local_now: datetime) -> bool:
    """Às 21:30 (hora de Lisboa), nos 2 primeiros dias depois de ligar o modo novo, envia o resumo ao Telegram."""
    st = summary_state()
    start = (st.get("start") or "")[:10]
    if not start or local_now.strftime("%H:%M") < "21:30":
        return False
    day = local_now.date().isoformat()
    last_day = (datetime.fromisoformat(start) + timedelta(days=1)).date().isoformat()
    if day > last_day or day in st.get("sent", []):
        return False
    from . import notify
    try:
        _tg(daily_summary_text(day), buttons=[("🔗 Ver as automáticas", __import__("carretos_social.routine",
            fromlist=["x"]).dashboard_url("/mensagens?auto=1"))], silent=True)
    except Exception as exc:  # noqa: BLE001
        print("resumo das respostas automáticas:", exc)
        return False
    st.setdefault("sent", []).append(day)
    _summary_path().write_text(json.dumps(st), encoding="utf-8")
    return True


# ------------------------------------------------------------------ regra «Poucos canais»: resumo diário e pendentes
def poucos_canais_summary_text(day: str) -> str:
    """1.ªs mensagens encaminhadas para o WhatsApp (por conta e canal) e mensagens «depois da 1.ª» que precisam de
    resposta humana, num dia."""
    with connect() as conn:
        rows = conn.execute("SELECT account_id, network, category, status FROM inbox WHERE kind='message' AND "
                            "created_at >= ? AND created_at < ?", (day, day + "T99")).fetchall()
    names = {a.id: a.name for a in accounts().values()}
    first, human, meta_ig, ia = {}, {}, {}, {}
    for r in rows:
        key = names.get(r["account_id"], r["account_id"] or "?")
        if r["category"] == "primeira_mensagem" and r["status"] == "respondido":
            first[key] = first.get(key, 0) + 1
        elif r["category"] == "primeira_mensagem_ig":
            meta_ig[key] = meta_ig.get(key, 0) + 1
        elif r["category"] == "depois_primeira":
            human[key] = human.get(key, 0) + 1
        elif r["category"] == "seguinte_ia" and r["status"] == "respondido":
            ia[key] = ia.get(key, 0) + 1
    fmt = lambda d: "; ".join(f"{k} {v}" for k, v in sorted(d.items(), key=lambda x: -x[1])) or "nenhuma"  # noqa: E731
    return "\n".join([
        f"📊 <b>Poucos canais · {day}</b>",
        f"📲 1.ªs mensagens enviadas para o WhatsApp pelo Studio (Messenger): <b>{sum(first.values())}</b> · {fmt(first)}",
        f"📲 1.ªs mensagens no Instagram (respondidas pela Meta): <b>{sum(meta_ig.values())}</b> · {fmt(meta_ig)}",
        f"💬 Mensagens seguintes respondidas (IA ou lembrete): <b>{sum(ia.values())}</b> · {fmt(ia)}",
        f"✋ Mensagens que precisam de resposta humana: <b>{sum(human.values())}</b> · {fmt(human)}",
    ])


def stale_proposals(hours: int = 24) -> list:
    limit = (datetime.now() - timedelta(hours=hours)).isoformat(timespec="seconds")
    with connect() as conn:
        return conn.execute("SELECT id, account_id, network, author, text, created_at FROM inbox WHERE kind='comment' "
                            "AND status='proposta' AND created_at < ? ORDER BY created_at", (limit,)).fetchall()


def stale_text(rows) -> str:
    names = {a.id: a.name for a in accounts().values()}
    lines = [f"⏳ <b>{len(rows)} comentário(s) à espera de aprovação há mais de 24 h</b>"]
    for r in rows[:10]:
        lines.append(f"• {_h(names.get(r['account_id'], r['account_id']))} · {_h(r['author'] or '?')}: "
                     f"«{_h((r['text'] or '')[:80])}» ({r['created_at'][8:10]}/{r['created_at'][5:7]})")
    if len(rows) > 10:
        lines.append(f"… e mais {len(rows) - 10}.")
    return "\n".join(lines)


def _pc_state_path():
    return _cfg.DATA_DIR / "poucos_canais_avisos.json"


def maybe_send_poucos_canais_daily(local_now: datetime) -> bool:
    """Todos os dias às 21:35 (hora de Lisboa), com a regra ligada: resumo do dia e, se houver, os comentários à espera
    há mais de 24 h."""
    from . import poucos_canais as pc
    if not pc.enabled() or local_now.strftime("%H:%M") < "21:35":
        return False
    day = local_now.date().isoformat()
    try:
        st = json.loads(_pc_state_path().read_text(encoding="utf-8")) if _pc_state_path().exists() else {}
    except (OSError, ValueError):
        st = {}
    if day in st.get("sent", []):
        return False
    from .routine import dashboard_url
    try:
        _tg(poucos_canais_summary_text(day), buttons=[("🔗 Mensagens", dashboard_url("/mensagens"))], silent=True)
        stale = stale_proposals()
        if stale:
            _tg(stale_text(stale), buttons=[("✋ Rever", dashboard_url("/mensagens"))])
    except Exception as exc:  # noqa: BLE001
        print("resumo Poucos canais:", exc)
        return False
    st["sent"] = (st.get("sent", []) + [day])[-30:]
    _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _pc_state_path().write_text(json.dumps(st), encoding="utf-8")
    return True


def simulate(acc: Account, kind: str, text: str, author: str = "", situacao: str = "primeira", privadas: int = 0) -> dict:
    """Simulador (Mensagens → Testar resposta): o que o Studio FARIA, sem enviar nada. Nas contas da regra «Poucos
    canais» mostra o comportamento da regra (mesmo que o interruptor ainda esteja desligado).
    situacao: primeira | repetir (24 h ou mais depois da última) | seguinte (mensagens) · normal | grupo | resposta (comentário a uma resposta da conta)."""
    from . import autoreply
    from . import poucos_canais as pc
    rule = pc.in_rule(acc)
    base = {"rule": rule, "rule_on": pc.enabled(), "reply": "", "private_reply": "", "intent": "", "categoria": "",
            "alert": False, "error": None}
    if kind == "message" and rule:
        if acc.platform == "instagram":
            if situacao in ("primeira", "repetir"):
                return {**base, "categoria": "primeira_mensagem_ig", "action": "📝 nada enviado pelo Studio · aviso no Telegram",
                        "why": "a 1.ª mensagem é respondida pela regra automática da Meta (Business Suite)"}
        if situacao in ("primeira", "repetir", "regresso"):
            mode = "volta" if situacao == "repetir" else "novo"
            res = pc.compose_first(acc, text, author, mode)
            label = {"ia": "📲 1.ª mensagem personalizada pela IA", "simples": "📲 1.ª mensagem (saudação simples)",
                     "fixa": "📲 resposta fixa", "outra_marca": "📲 outra marca (sem WhatsApp)"}[res["via"]]
            return {**base, "categoria": "primeira_mensagem", "reply": res["reply"], "alert": res.get("urgente"),
                    "action": label + " · sem aprovação · " + ("aviso no Telegram COM som (reclamação/urgência)"
                                                               if res.get("urgente") else "aviso no Telegram sem som"),
                    "why": ({"primeira": "1.º contacto de sempre: boas-vindas",
                             "repetir": f"volta a escrever ({pc.repeat_label()} ou mais depois da última, menos de "
                                        f"{pc.welcome_months()} meses): «que bom voltar a falar consigo»",
                             "regresso": f"volta a escrever passados {pc.welcome_months()} meses ou mais: boas-vindas outra vez"}
                            [situacao]) + (f" · {res['why']}" if res["why"] else "")}
        n = {"seguinte": 2, "seg2": 2, "seg3": 3, "seg4": 4, "seg5": 5}.get(situacao, 2)
        if pc.is_trivial(text):
            return {**base, "categoria": "seguinte_trivial", "action": "📝 sem resposta (só registo)",
                    "why": "só «obrigado»/«ok»/emoji/gosto/autocolante"}
        if n - 1 > pc.AI_MAX_PER_WINDOW:
            return {**base, "categoria": "depois_primeira", "action": "✉️ só aviso no Telegram (toca)",
                    "why": f"já houve {pc.AI_MAX_PER_WINDOW} respostas da IA nesta janela de {pc.repeat_label()}: resposta humana"}
        res = pc.compose_followup(acc, text, author, [])
        return {**base, "categoria": "seguinte_ia", "reply": res["reply"], "alert": res.get("urgente"),
                "action": ("💬 resposta da IA" if res["via"] == "ia" else "💬 outra marca (sem WhatsApp)"
                           if res["via"] == "outra_marca" else "💬 lembrete fixo") +
                          f" ({n - 1}/{pc.AI_MAX_PER_WINDOW} nesta janela)" + (" · aviso com som (reclamação/urgência)"
                                                                               if res.get("urgente") else " · aviso sem som"),
                "why": res["why"] or f"{n}.ª mensagem em menos de {pc.repeat_label()}: a IA encaminha para o WhatsApp"}
    if kind == "comment" and rule and situacao == "grupo" and acc.platform == "facebook_page":
        return {**base, "action": "✉️ só aviso", "why": "comentário num Grupo do Facebook: nunca responde nem propõe"}
    if kind == "comment" and rule and pc.is_empty_spam(author, text):
        return {**base, "categoria": "spam", "action": "📝 ignorado (sem proposta nem aviso)",
                "why": "comentário vazio/só autocolante de uma conta de spam"}
    res = compose(acc, kind, text, author)
    if kind == "comment" and rule:
        return _simulate_comment_rule(acc, res, text, author, situacao, privadas, base)
    action, why = autoreply.decide(acc, kind, res)
    label = {"auto": "🤖 sai sozinho (no modo «Responder sozinho ao simples»)", "aprovacao": "✋ espera pela aprovação",
             "registar": "📝 só regista"}[action]
    return {**base, **res, "action": label, "why": why}


def _simulate_comment_rule(acc: Account, res: dict, text: str, author: str, situacao: str, privadas: int,
                           base: dict) -> dict:
    """Simulador dos comentários das contas da Carretos: a resposta pública E a mensagem privada (ou porque não há),
    nesta conta e nas outras redes da mesma marca, com «n.º de privadas já enviadas hoje a esta pessoa»."""
    from . import autoreply, comment_rule as cr
    from . import poucos_canais as pc
    cont = situacao in ("continuacao", "continuacao_numero")
    kw = dict(text=text, author=author, private_today=privadas, continuation=cont,
              thread_private=situacao == "continuacao", thread_number=situacao == "continuacao_numero")
    p = cr.plan(acc, res, **kw)
    out = {**res, "reply": p["public"], "private_reply": p["private"], "private_why": p["private_why"],
           "regra_comentario": p["kind"], "outra_marca": p["other_brand"]}
    cr.adjust_for_auto(out, p, text)
    action, why = autoreply.decide(acc, "comment", out)
    label = {"auto": "🤖 sai sozinho (no modo «Responder sozinho ao simples»)", "aprovacao": "✋ espera pela aprovação",
             "registar": "📝 só regista"}[action]
    if p["limit_hit"]:
        label += " · ✋ aviso no Telegram (travão das 5 privadas por dia)"
    others = []
    for other in accounts().values():
        if other.platform not in cr.COMMENT_PLATFORMS or not pc.in_rule(other) or pc.brand(other) != pc.brand(acc):
            continue
        q = cr.plan(other, res, **kw)
        others.append({"conta": other.name, "rede": pc.network(other), "atual": other.id == acc.id,
                       "public": q["public"], "private": q["private"], "private_why": q["private_why"]})
    return {**base, **out, "action": label, "why": why, "redes": others, "privadas": privadas}
