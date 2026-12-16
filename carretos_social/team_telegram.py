"""Telegram por pessoa (a equipa recebe os avisos sem depender do Telegram do David).

- Cada utilizador liga o SEU Telegram na ficha («Ligar o meu Telegram»): link t.me/<bot>?start=<código> com um
  código pessoal, válido 24 h e de uso único (na base de dados só fica o hash). Ao carregar em «Iniciar», o bot
  guarda o chat dessa pessoa.
- Avisos de publicação («Para aprovar» com «✓ Aprovar», «Hora de publicar à mão», «Rascunho enviado para o
  TikTok», «Publicado», «Falhou») vão para quem tem «Aprovar e agendar» nessa conta: pelo Telegram, ou por email
  se a pessoa não ligou o Telegram. O David (dono) continua a receber tudo no chat de sempre (TELEGRAM_CHAT_ID).
- Mensagens e comentários de clientes, reclamações e alertas do sistema NÃO passam por aqui: continuam só no chat
  do David (inbox/notify).
- Segurança: o bot só aceita botões de chats privados ligados a um utilizador ativo (o chat de sempre conta como o
  do dono); desativar/apagar o utilizador desliga o Telegram; os registos nunca mostram tokens nem códigos.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import secrets
import subprocess
import threading
from datetime import datetime, timedelta
from pathlib import Path

from .notify import PREFIX

CODE_HOURS = 24
_POLLER: dict = {"thread": None}


# ------------------------------------------------------------------ API do Telegram (sem tokens nos erros)
def _token() -> str:
    return os.environ.get("TELEGRAM_BOT_TOKEN", "")


def _clean(text: str) -> str:
    tok = _token()
    text = str(text or "")
    return text.replace(tok, "***") if tok else text


def api(method: str, data: dict | None = None, files: dict | None = None, timeout: int = 60) -> dict:
    from .http import request
    if not _token():
        raise RuntimeError("Telegram não configurado (falta o token do bot)")
    try:
        r = request("POST", f"https://api.telegram.org/bot{_token()}/{method}", data=data or {}, files=files,
                    timeout=timeout, retries=1)
        return r.json()
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(_clean(str(exc))) from None


def _keyboard(buttons: list[tuple[str, str]] | None) -> str | None:
    """buttons: [(texto, destino)]; destino «cb:…» = botão do bot; «https://…» = link (outros são ignorados)."""
    keys = []
    for text, dest in buttons or []:
        if dest.startswith("cb:"):
            keys.append({"text": text, "callback_data": dest[3:][:64]})
        elif dest.startswith("https://") and "localhost" not in dest and "127.0.0.1" not in dest:
            keys.append({"text": text, "url": dest})
    return json.dumps({"inline_keyboard": [keys]}) if keys else None


def send_to(chat_id: str, text: str, buttons: list[tuple[str, str]] | None = None, photo: str | None = None,
            prefix: bool = True) -> None:
    """Mensagem (HTML) para um chat. Com `photo`, segue como foto com legenda (até 1024 carateres)."""
    body = (html.escape(PREFIX) if prefix else "") + text
    data = {"chat_id": str(chat_id), "parse_mode": "HTML"}
    kb = _keyboard(buttons)
    if kb:
        data["reply_markup"] = kb
    if photo and Path(photo).exists() and len(body) <= 1024:
        with open(photo, "rb") as fh:
            api("sendPhoto", {**data, "caption": body}, files={"photo": fh}, timeout=120)
        return
    if photo and Path(photo).exists():
        try:
            with open(photo, "rb") as fh:
                api("sendPhoto", {"chat_id": str(chat_id)}, files={"photo": fh}, timeout=120)
        except Exception:  # noqa: BLE001
            pass
    api("sendMessage", {**data, "text": body[:4000]})


def bot_username() -> str:
    user = os.environ.get("TELEGRAM_BOT_USERNAME", "")
    if user or not _token():
        return user
    try:
        return api("getMe").get("result", {}).get("username", "")
    except Exception:  # noqa: BLE001
        return ""


def owner_chat() -> str:
    return os.environ.get("TELEGRAM_CHAT_ID", "")


# ------------------------------------------------------------------ ligar / desligar
def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def new_link(user_id: int) -> str:
    """Gera um código pessoal (24 h, uso único) e devolve o link para o bot. Só o hash fica guardado."""
    from .db import connect
    code = secrets.token_urlsafe(18).replace("-", "a").replace("_", "b")
    exp = (datetime.now() + timedelta(hours=CODE_HOURS)).isoformat(timespec="seconds")
    with connect() as conn:
        conn.execute("UPDATE users SET telegram_code=?, telegram_code_exp=? WHERE id=?", (_hash(code), exp, user_id))
    bot = bot_username()
    return f"https://t.me/{bot}?start={code}" if bot else ""


def unlink(user_id: int) -> None:
    from .db import connect
    with connect() as conn:
        conn.execute("UPDATE users SET telegram_chat_id=NULL, telegram_code=NULL, telegram_code_exp=NULL, "
                     "telegram_linked_at=NULL WHERE id=?", (user_id,))


def link_with_code(code: str, chat_id: str) -> str | None:
    """Liga o chat ao utilizador dono do código (ativo, dentro da validade). Devolve o nome, ou None."""
    from .db import connect
    if not code or len(code) > 64:
        return None
    with connect() as conn:
        r = conn.execute("SELECT id, name, username, telegram_code_exp FROM users WHERE telegram_code=? AND active=1",
                         (_hash(code),)).fetchone()
        if not r or not r["telegram_code_exp"] or r["telegram_code_exp"] < datetime.now().isoformat(timespec="seconds"):
            return None
        from .web import users
        if owner_chat() and str(chat_id) == owner_chat() and r["id"] != users.owner_id():
            return None                   # o Telegram do David só fica ligado ao David (senão os botões dele mudavam de dono)
        # um chat só fica ligado a uma pessoa
        conn.execute("UPDATE users SET telegram_chat_id=NULL WHERE telegram_chat_id=? AND id<>?", (str(chat_id), r["id"]))
        conn.execute("UPDATE users SET telegram_chat_id=?, telegram_code=NULL, telegram_code_exp=NULL, "
                     "telegram_linked_at=? WHERE id=?", (str(chat_id), datetime.now().isoformat(timespec="seconds"),
                                                         r["id"]))
    return r["name"] or r["username"]


def user_for_chat(chat_id: str):
    """Utilizador ATIVO ligado a este chat. O chat de sempre (TELEGRAM_CHAT_ID) conta como o do dono."""
    from .db import connect
    from .web import users
    with connect() as conn:
        r = conn.execute("SELECT id FROM users WHERE telegram_chat_id=? AND active=1", (str(chat_id),)).fetchone()
    if r:
        return users.load(r["id"])
    if owner_chat() and str(chat_id) == owner_chat():
        oid = users.owner_id()
        return users.load(oid) if oid else None
    return None


# ------------------------------------------------------------------ quem recebe os avisos de publicação
def approvers(account_id: str) -> list:
    """Quem tem «Aprovar e agendar» nesta conta (ativo), sem o dono (esse recebe tudo no chat de sempre)."""
    from .db import connect
    from .web import users
    owner = users.owner_id()
    with connect() as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM users WHERE active=1")]
    out = []
    for uid in ids:
        u = users.load(uid)
        if u and uid != owner and u.can_approve(account_id):
            out.append(u)
    return out


def _deliver(people: list, text_html: str, subject: str, text_plain: str, buttons=None, photo=None) -> list[str]:
    """Telegram de cada pessoa; quem não ligou o Telegram recebe por email (se houver email e SMTP)."""
    from .web import mailer
    done = []
    for u in people:
        if u.telegram_chat and u.telegram_chat != owner_chat():
            try:
                send_to(u.telegram_chat, text_html, buttons=buttons, photo=photo)
                done.append(f"telegram:{u.username}")
                continue
            except Exception as exc:  # noqa: BLE001
                print("Telegram da equipa:", u.username, _clean(str(exc))[:200])
        if u.telegram_chat == owner_chat() and u.telegram_chat:
            continue                                   # já recebe no chat de sempre
        if u.email and mailer.configured():
            try:
                mailer.send(u.email, subject, text_plain)
                done.append(f"email:{u.username}")
            except Exception as exc:  # noqa: BLE001
                print("Email da equipa:", u.username, type(exc).__name__)
    return done


def _acc_name(account_id: str) -> str:
    from .config import accounts
    acc = accounts().get(account_id)
    return acc.name if acc else account_id


def _when(row) -> str:
    from .scheduler import parse_dt
    try:
        return parse_dt(row["scheduled_at"]).strftime("%d/%m %H:%M") if row["scheduled_at"] else "sem data"
    except (TypeError, ValueError):
        return "sem data"


def _stamp(row) -> str:
    return "".join(ch for ch in (row["scheduled_at"] or "")[:16] if ch.isdigit()) or "0"


def _short(text: str, n: int = 220) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:n - 1] + "…"


def thumbnail(conn, row) -> str | None:
    """Miniatura da publicação: a capa, a 1.ª imagem, ou um fotograma do vídeo (ffmpeg)."""
    from . import config as cfg
    from .db import media_paths
    ids = json.loads(row["media_ids"] or "[]")
    paths = media_paths(conn, ([row["cover_id"]] if row["cover_id"] else []) + ids)
    for p in paths:
        if Path(p).suffix.lower() in (".jpg", ".jpeg", ".png", ".webp") and Path(p).exists():
            return p
    for p in paths:
        if Path(p).exists():
            out = cfg.DATA_DIR / "telegram_miniaturas" / f"{row['id']}.jpg"
            if out.exists():
                return str(out)
            out.parent.mkdir(parents=True, exist_ok=True)
            try:
                subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "1", "-i", p, "-frames:v", "1",
                                "-vf", "scale=540:-2", str(out)], timeout=60, check=True, capture_output=True)
                return str(out)
            except Exception:  # noqa: BLE001
                return None
    return None


def _studio(path: str) -> str:
    from .routine import dashboard_url
    return dashboard_url(path)


def approval_message(row) -> tuple[str, str]:
    title = row["title"] or row["pillar"] or f"Publicação #{row['id']}"
    h = (f"📝 <b>Para aprovar</b> · #{row['id']}\n<b>{html.escape(title)}</b>\n"
         f"Conta: {html.escape(_acc_name(row['account_id']))}\nData: {_when(row)}\n"
         + (f"«{html.escape(_short(row['caption']))}»" if row["caption"] else "(sem legenda)"))
    link = _studio("/post/" + str(row["id"]))
    cap = _short(row["caption"], 500) if row["caption"] else "(sem legenda)"
    plain = (f"Para aprovar · #{row['id']}\n{title}\nConta: {_acc_name(row['account_id'])}\nData: {_when(row)}\n"
             f"{cap}\n\nAbrir no Studio: {link}")
    return h, plain


def notify_approval(conn, row) -> list[str]:
    """«Para aprovar» com «✓ Aprovar» e «Abrir no Studio»: o David (chat de sempre) e quem aprova nessa conta."""
    h, plain = approval_message(row)
    buttons = [("✓ Aprovar", f"cb:ap:{row['id']}"), ("Abrir no Studio", _studio(f"/post/{row['id']}"))]
    photo = thumbnail(conn, row)
    done = []
    if owner_chat() and _token():
        try:
            send_to(owner_chat(), h, buttons=buttons, photo=photo)
            done.append("telegram:dono")
        except Exception as exc:  # noqa: BLE001
            print("Telegram (Para aprovar):", _clean(str(exc))[:200])
    done += _deliver(approvers(row["account_id"]), h, f"Para aprovar #{row['id']} · {_acc_name(row['account_id'])}",
                     plain, buttons=buttons, photo=photo)
    return done


def notify_outcome(conn, row, kind: str, detail: str = "") -> list[str]:
    """Avisos para quem aprova nessa conta (o David já recebe os seus pelo notify, como sempre).
    kind: manual | tiktok | publicado | falhou."""
    acc = _acc_name(row["account_id"])
    title = row["title"] or row["pillar"] or f"Publicação #{row['id']}"
    cap = row["caption"] or ""
    link = _studio("/manual" if kind in ("manual", "tiktok") else f"/post/{row['id']}")
    if kind == "manual":
        h = (f"📲 <b>Hora de publicar à mão</b> · {html.escape(acc)}\n<b>{html.escape(title)}</b>\n"
             f"Legenda (toque para copiar):\n<pre>{html.escape(cap[:3000])}</pre>")
        subject, plain = f"Hora de publicar à mão · {acc}", f"Hora de publicar à mão em {acc}: {title}\n\n{cap}\n\n{link}"
    elif kind == "tiktok":
        h = (f"♪ <b>Rascunho enviado para o TikTok — cole esta legenda</b> · {html.escape(acc)}\n"
             f"<b>{html.escape(title)}</b>\nAbra a notificação da TikTok, confirme a privacidade e publique.\n"
             f"<pre>{html.escape(cap[:3000])}</pre>")
        subject = f"Rascunho enviado para o TikTok · {acc}"
        plain = f"Rascunho enviado para o TikTok ({acc}): {title}\nCole esta legenda:\n\n{cap}\n\n{link}"
    elif kind == "publicado":
        h = f"✅ <b>Publicado</b> · {html.escape(acc)}\n{html.escape(title)}" + (f"\n{html.escape(detail)}" if detail else "")
        subject, plain = f"Publicado · {acc}", f"Publicado em {acc}: {title}\n{detail}".strip()
    else:
        h = (f"⚠️ <b>Falhou</b> · #{row['id']} · {html.escape(acc)}\n{html.escape(title)}\n"
             f"Motivo: {html.escape(detail[:1200])}")
        subject, plain = f"Falhou #{row['id']} · {acc}", f"Falhou a publicação #{row['id']} em {acc}: {title}\nMotivo: {detail}\n\n{link}"
    return _deliver(approvers(row["account_id"]), h, subject, plain, buttons=[("Abrir no Studio", link)])


def sweep_pending(conn) -> int:
    """Envia o «Para aprovar» das publicações novas nesse estado (uma vez por publicação). Na 1.ª vez só marca as
    que já existiam (para não mandar dezenas de avisos de uma vez)."""
    from .db import now
    first = not conn.execute("SELECT 1 FROM settings WHERE key='tg_avisos_base'").fetchone()
    rows = conn.execute("SELECT * FROM posts WHERE status='draft' AND id NOT IN "
                        "(SELECT post_id FROM tg_avisos WHERE kind='aprovar') ORDER BY id").fetchall()
    sent = 0
    for r in rows:
        conn.execute("INSERT OR IGNORE INTO tg_avisos(post_id, kind, at) VALUES (?,?,?)", (r["id"], "aprovar", now()))
        conn.commit()
        if first:
            continue
        try:
            notify_approval(conn, r)
            sent += 1
        except Exception as exc:  # noqa: BLE001
            print("aviso «Para aprovar»:", _clean(str(exc))[:200])
    if first:
        conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('tg_avisos_base', ?)", (now(),))
    return sent


# ------------------------------------------------------------------ aprovar pelo Telegram
def check_approve(user, post_id: int, conn) -> tuple[object | None, str]:
    """(publicação, motivo): motivo vazio = pode aprovar."""
    from .db import get_post
    from .scheduler import _tz, parse_dt
    try:
        row = get_post(conn, post_id)
    except Exception:  # noqa: BLE001
        return None, "Essa publicação já não existe."
    if not user or not user.can_approve(row["account_id"]):
        return row, f"Não tem permissão para aprovar em {_acc_name(row['account_id'])}."
    if row["status"] != "draft":
        return row, "Esta publicação já não está «Para aprovar»."
    if not row["scheduled_at"]:
        return row, "Ainda não tem data: escolha a data no Studio."
    if parse_dt(row["scheduled_at"]) <= datetime.now(_tz()):
        return row, "A data já passou: mude a data no Studio antes de aprovar."
    return row, ""


def approve(user, post_id: int, stamp: str, conn) -> str:
    from .db import now, update_post
    from .scheduler import approval_problems
    row, why = check_approve(user, post_id, conn)
    if why:
        return "✕ " + why
    if stamp != _stamp(row):
        return "✕ A data mudou entretanto: carregue outra vez em «✓ Aprovar»."
    problems = approval_problems(conn, row)
    if problems:
        update_post(conn, post_id, error="; ".join(problems))
        return "✕ Não foi aprovada. Falta resolver: " + "; ".join(problems)
    update_post(conn, post_id, _by=user.id, status="approved", error=None, approved_by=user.id)
    conn.execute("INSERT INTO post_history(post_id, at, user_id, field, old, new, note) VALUES (?,?,?,?,?,?,?)",
                 (post_id, now(), user.id, "telegram", None, None, f"Aprovada por {user.name} pelo Telegram"))
    return f"✓ Aprovada: #{post_id} em {_acc_name(row['account_id'])} para {_when(row)}."


def _answer(cb_id: str, text: str) -> None:
    try:
        api("answerCallbackQuery", {"callback_query_id": cb_id, "text": text[:190]})
    except Exception:  # noqa: BLE001
        pass


def handle_update(upd: dict) -> str:
    """Trata uma atualização do bot. Devolve uma linha para o registo (sem códigos nem tokens)."""
    from .db import connect
    msg = upd.get("message") or {}
    if msg:
        chat = msg.get("chat") or {}
        text = (msg.get("text") or "").strip()
        _remember_chat(chat)
        if chat.get("type") != "private":
            return ""
        if text.startswith("/start"):
            code = text.split(maxsplit=1)[1].strip() if " " in text else ""
            if not code:
                return ""
            name = link_with_code(code, str(chat.get("id")))
            if name:
                send_to(str(chat["id"]), f"✓ Telegram ligado ao Carretos Studio: <b>{html.escape(name)}</b>.\n"
                                         "Vai receber aqui os avisos das publicações das suas contas.")
                return f"Telegram: {name} ligou o Telegram"
            send_to(str(chat["id"]), "✕ Este link já foi usado ou expirou (vale 24 horas). Gere outro na sua ficha "
                                     "do Carretos Studio («Ligar o meu Telegram»).")
            return "Telegram: tentativa de ligação com um link inválido ou expirado"
        return ""
    cb = upd.get("callback_query") or {}
    if not cb:
        return ""
    chat = (cb.get("message") or {}).get("chat") or {}
    data = cb.get("data") or ""
    if chat.get("type") != "private":
        _answer(cb.get("id", ""), "Este botão só funciona numa conversa privada com o bot.")
        return "Telegram: botão ignorado (não é uma conversa privada)"
    user = user_for_chat(str(chat.get("id")))
    if not user:
        _answer(cb.get("id", ""), "Este Telegram não está ligado a nenhum utilizador ativo do Studio.")
        return "Telegram: botão ignorado (chat não ligado a um utilizador ativo)"
    parts = data.split(":")
    if parts[0] not in ("ap", "ok", "no") or len(parts) < 2 or not parts[1].isdigit():
        _answer(cb.get("id", ""), "Botão desconhecido.")
        return ""
    pid = int(parts[1])
    if parts[0] == "no":
        _answer(cb.get("id", ""), "Cancelado: nada foi aprovado.")
        return ""
    with connect() as conn:
        if parts[0] == "ap":
            row, why = check_approve(user, pid, conn)
            if why:
                _answer(cb.get("id", ""), why)
                send_to(str(chat["id"]), "✕ " + html.escape(why))
                return f"Telegram: {user.name} não pôde aprovar #{pid}"
            _answer(cb.get("id", ""), "Confirme a aprovação.")
            send_to(str(chat["id"]), f"Aprovar #{pid} em {html.escape(_acc_name(row['account_id']))} para {_when(row)}?",
                    buttons=[("✓ Sim, aprovar", f"cb:ok:{pid}:{_stamp(row)}"), ("Cancelar", f"cb:no:{pid}")])
            return ""
        result = approve(user, pid, parts[2] if len(parts) > 2 else "", conn)
    _answer(cb.get("id", ""), result)
    send_to(str(chat["id"]), html.escape(result))
    return f"Telegram: {user.name} → #{pid}: {result[:80]}"


def _remember_chat(chat: dict) -> None:
    """Último chat que escreveu ao bot (para «⚙ → descobrir o chat», que já não pode ler as mensagens sozinho)."""
    from . import config as cfg
    if chat.get("id"):
        try:
            (cfg.DATA_DIR / "telegram_ultimo_chat.json").write_text(json.dumps(
                {"id": chat["id"], "at": datetime.now().isoformat(timespec="seconds")}))
        except OSError:
            pass


def last_chat(max_minutes: int = 15) -> str:
    from . import config as cfg
    try:
        d = json.loads((cfg.DATA_DIR / "telegram_ultimo_chat.json").read_text())
        if datetime.fromisoformat(d["at"]) >= datetime.now() - timedelta(minutes=max_minutes):
            return str(d["id"])
    except (OSError, ValueError, KeyError):
        pass
    return ""


# ------------------------------------------------------------------ leitura do bot (no agendador)
def poll_forever() -> None:
    import time
    from .db import connect
    offset = 0
    with connect() as conn:
        r = conn.execute("SELECT value FROM settings WHERE key='tg_offset'").fetchone()
        offset = int(r["value"]) if r and str(r["value"]).isdigit() else 0
    while True:
        if not _token():
            time.sleep(60)
            continue
        try:
            res = api("getUpdates", {"offset": offset, "timeout": 25,
                                     "allowed_updates": json.dumps(["message", "callback_query"])}, timeout=40)
            for upd in res.get("result", []):
                offset = max(offset, int(upd["update_id"]) + 1)
                try:
                    line = handle_update(upd)
                    if line:
                        print(datetime.now().strftime("%H:%M"), line, flush=True)
                except Exception as exc:  # noqa: BLE001
                    print("Telegram (botão/mensagem):", _clean(str(exc))[:200], flush=True)
                with connect() as conn:
                    conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('tg_offset', ?)", (str(offset),))
        except Exception as exc:  # noqa: BLE001
            print("Telegram (leitura do bot):", _clean(str(exc))[:200], flush=True)
            time.sleep(20)


def start_poller() -> None:
    if _POLLER["thread"] is None:
        t = threading.Thread(target=poll_forever, name="telegram-bot", daemon=True)
        t.start()
        _POLLER["thread"] = t
