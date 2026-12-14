"""Espaço da equipa (Fase 1): a equipa (Filipe, Marta) publica sozinha nas contas Carretos Group e AURON.

- Contas: só as dos grupos «carretos» e «auron» (nunca as pessoais do David nem a Carreto Clips).
- Conteúdo carregado JÁ EDITADO fica num «lote» (tabela lotes) até «Publicar em todas (N)»; só aí nascem as
  publicações, já agendadas e sem aprovação (quem publica decide).
- Regras da marca aplicadas sozinhas (WhatsApp, número antigo, AURON nas contas Carretos Group, fichas internas).
- Avisos (TikTok, LinkedIn da página, falhas) vão para o Telegram de quem publicou.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import datetime, time, timedelta
from pathlib import Path

TEAM_GROUPS = ("carretos", "auron")
ORIGIN = "equipa"                       # extra.origem das publicações feitas em «Publicar»
RETRY_MINUTES = 10
MAX_TRIES = 2                           # 1.ª tentativa + 1 nova tentativa automática

WHATSAPP = "211 45 46 46"
_WA = re.compile(r"(?:\+?\s?351[\s.\-]?)?2\s?1\s?1[\s.\-]?(?:45[\s.\-]?46[\s.\-]?46|454[\s.\-]?646)\b")
_FORBIDDEN_PHONE = re.compile(r"(?:\+?\s?351[\s.\-]?)?9\s?1[\s.\-]?0\s?3\s?0[\s.\-]?3\s?4[\s.\-]?0\s?8\b|"
                              r"(?:\+?\s?351[\s.\-]?)?910[\s.\-]?303[\s.\-]?408\b")
_AURON = re.compile(r"(?<![\w./])auron(?![\w]|\.[a-z])", re.I)
# nenhum texto público dá a entender que há um assistente/bot/IA a responder, nem atendimento 24 h (13/12/2026)
_ASSISTANT = re.compile(r"(?<!\w)(?:assistentes?|agentes?|bots?|chatbots?|intelig[êe]ncia\s+artificial)(?!\w)|"
                        r"(?<!\w)24\s*(?:horas|h)(?!\w)|(?<!\w)24\s*/\s*7(?!\w)", re.I)
MSG_ASSISTANT = "Não mencione assistente nem atendimento 24 horas: fale como a Carretos"
MSG_ASSISTANT_AURON = "Não mencione assistente nem atendimento 24 horas: fale como o AURON"
MSG_AURON_LINK = f"Nas contas Carretos Group o caminho é o WhatsApp {WHATSAPP}"


# ------------------------------------------------------------------ contas da equipa
def is_team(account_id: str) -> bool:
    from .config import accounts
    acc = accounts().get(account_id)
    return bool(acc and acc.group in TEAM_GROUPS)


def team_accounts() -> list[str]:
    from .config import accounts
    return [a for a, acc in accounts().items() if acc.group in TEAM_GROUPS]


def accounts_for(user) -> list[str]:
    """Contas onde esta pessoa pode publicar no espaço da equipa (nível «criar» ou mais, dado em Equipa)."""
    return [a for a in team_accounts() if user and user.can_create(a)]


def _tz():
    from zoneinfo import ZoneInfo
    from .config import strategy
    return ZoneInfo(strategy().get("timezone", "Europe/Lisbon"))


# ------------------------------------------------------------------ regras da marca
def apply_rules(account_id: str, caption: str) -> tuple[str, list[str], list[str]]:
    """Aplica as regras da marca à legenda. Devolve (texto corrigido, notas do que foi corrigido sozinho,
    erros graves que impedem publicar)."""
    from .config import accounts
    from .content.guard import URL, found_terms
    text = caption or ""
    notes: list[str] = []
    grave: list[str] = []
    fixed = _WA.sub(WHATSAPP, text)
    if fixed != text:
        notes.append(f"WhatsApp escrito como {WHATSAPP}")
        text = fixed
    fixed = _FORBIDDEN_PHONE.sub(WHATSAPP, text)
    if fixed != text:
        notes.append(f"o número 91 030 34 08 foi trocado pelo WhatsApp {WHATSAPP}")
        text = fixed
    from .content.guard import fix_parts
    fixed = fix_parts(text)
    if fixed != text:
        notes.append("peças: «peças Mercedes e peças de qualidade equivalente à original» (os dois tipos)")
        text = fixed
    if not text.strip():
        grave.append("legenda vazia")
        return text, notes, grave
    if "[PREENCHER" in text.upper():
        grave.append("há partes por preencher ([PREENCHER: …])")
    acc = accounts().get(account_id)
    if acc and acc.group == "carretos" and _AURON.search(URL.sub(" ", text)):
        grave.append("nas contas Carretos Group não se escreve AURON: destaque o benefício")
    if acc and acc.group == "carretos" and any("auron" in m.group(0).lower() for m in URL.finditer(text)):
        grave.append(MSG_AURON_LINK)                 # links do AURON (auron.carretos.pt, …): só nas contas AURON
    if _ASSISTANT.search(URL.sub(" ", text)):
        grave.append(MSG_ASSISTANT_AURON if acc and acc.group == "auron" else MSG_ASSISTANT)   # todas as contas
    for term, warning in found_terms(account_id, text):
        if term.lower() == "auron":
            continue                          # já tratado acima (só conta nas contas Carretos Group)
        grave.append(warning)
    return text, notes, grave


# ------------------------------------------------------------------ lotes (conteúdo carregado, por publicar)
def new_lote(conn, user_id: int, files: list[str], brief: str = "") -> int:
    from .db import now
    kind = "video" if any(_is_video(f) for f in files) else ("carousel" if len(files) > 1 else "image")
    data = {"ficheiros": files[:10] if kind != "video" else files[:1], "tipo": kind, "descricao": brief.strip(),
            "contas": {}, "capas": [], "capa": "", "logotipos": [], "legendas_ok": False}
    cur = conn.execute("INSERT INTO lotes(user_id, status, data, created_at, updated_at) VALUES (?,?,?,?,?)",
                       (user_id, "aberto", json.dumps(data, ensure_ascii=False), now(), now()))
    return cur.lastrowid


def fill_accounts(conn, lote: dict, mine: list[str]) -> None:
    """Contas do lote (todas marcadas, com a hora sugerida); as redes que não aceitam este tipo ficam de fora."""
    from .config import accounts
    ok = [a for a in mine if platform_ok(accounts()[a].platform, lote["tipo"])]
    sug = suggest_times(conn, ok)
    for a in mine:
        if a in ok:
            lote["contas"][a] = {"marcada": True, "legenda": "", "quando": "",
                                 "sugerida": sug.get(a, {}).get("quando", ""),
                                 "porque": sug.get(a, {}).get("porque", "")}
        else:
            lote["contas"][a] = {"marcada": False, "indisponivel": "esta rede só aceita vídeo"
                                 if accounts()[a].platform == "youtube" else "esta rede não aceita este tipo"}


def lote_from_files(conn, user, files: list[str], brief: str, covers_dir) -> int:
    """Conteúdo novo no «Publicar» de quem pediu (ex.: criado pelo agente com o rosto do David). Fica no bloco 1,
    com as contas e as horas sugeridas; publicar continua a ser um clique de uma pessoa."""
    lid = new_lote(conn, user.id, files, brief)
    lote = get_lote(conn, lid)
    if lote["tipo"] == "video":
        lote["capas"] = cover_candidates(lote["ficheiros"][0], covers_dir)
        lote["capa"] = lote["capas"][0] if lote["capas"] else ""
    fill_accounts(conn, lote, accounts_for(user))
    save_lote(conn, lote)
    return lid


def get_lote(conn, lote_id: int) -> dict | None:
    r = conn.execute("SELECT * FROM lotes WHERE id=?", (lote_id,)).fetchone()
    if not r:
        return None
    return {"id": r["id"], "user_id": r["user_id"], "status": r["status"], **json.loads(r["data"] or "{}")}


def save_lote(conn, lote: dict, status: str | None = None) -> None:
    from .db import now
    data = {k: v for k, v in lote.items() if k not in ("id", "user_id", "status")}
    conn.execute("UPDATE lotes SET data=?, status=COALESCE(?, status), updated_at=? WHERE id=?",
                 (json.dumps(data, ensure_ascii=False), status, now(), lote["id"]))


def open_lote(conn, user_id: int) -> dict | None:
    r = conn.execute("SELECT id FROM lotes WHERE user_id=? AND status='aberto' ORDER BY id DESC LIMIT 1",
                     (user_id,)).fetchone()
    return get_lote(conn, r["id"]) if r else None


def _is_video(path: str) -> bool:
    from .media.formats import is_video
    return is_video(path)


def platform_ok(platform: str, kind: str) -> bool:
    """A rede publica este tipo? (ex.: o YouTube só aceita vídeo)."""
    from .media.formats import kinds_for
    return kind in kinds_for(platform)


# ------------------------------------------------------------------ capa
def cover_candidates(video: str, out_dir: Path, n: int = 4) -> list[str]:
    """4 fotogramas para escolher a capa; o 1.º é o escolhido automaticamente (o mais nítido e bem exposto)."""
    from .media.video_editor import best_frame, probe
    out_dir.mkdir(parents=True, exist_ok=True)
    out = []
    try:
        best = best_frame(video, out_dir / "capa_auto.jpg", samples=12)
        out.append(str(best))
    except Exception:  # noqa: BLE001
        pass
    try:
        dur = probe(video).duration
    except Exception:  # noqa: BLE001
        dur = 0
    for i in range(1, n):
        t = dur * i / n if dur else 0
        f = out_dir / f"capa_{i}.jpg"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", video, "-frames:v", "1", "-q:v", "2",
                        str(f)], capture_output=True, timeout=120)
        if f.exists():
            out.append(str(f))
    return out


def preview_images(lote: dict, max_n: int = 3) -> list[bytes]:
    """Imagens pequenas para a IA ver o conteúdo (capa e fotogramas, ou as imagens carregadas)."""
    from io import BytesIO
    from PIL import Image, ImageOps
    srcs = (lote.get("capas") or [])[:max_n] if lote.get("tipo") == "video" else lote.get("ficheiros", [])[:max_n]
    out = []
    for p in srcs:
        try:
            with Image.open(p) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.thumbnail((768, 768))
                buf = BytesIO()
                im.save(buf, "JPEG", quality=80)
                out.append(buf.getvalue())
        except Exception:  # noqa: BLE001
            continue
    return out


# ------------------------------------------------------------------ horas sugeridas
FALLBACK = {"instagram": "19:30", "facebook_page": "20:30", "tiktok": "21:00", "linkedin_org": "09:00",
            "youtube": "18:00"}


def best_hours(conn, account_id: str, days: int = 30, min_posts: int = 3) -> list[str]:
    """As 2 horas (HH:MM, arredondadas à meia hora) com melhor envolvimento médio nos últimos 30 dias."""
    from .analytics.analyzer import _local, engagement
    cutoff = datetime.now(_tz()) - timedelta(days=days)
    by_hour: dict[str, list[float]] = {}
    for r in conn.execute("SELECT * FROM metrics WHERE account_id=?", (account_id,)):
        dt = _local(r["published_at"] or "")
        if not dt or dt < cutoff:
            continue
        by_hour.setdefault(f"{dt.hour:02d}:{0 if dt.minute < 30 else 30:02d}", []).append(engagement(dict(r)))
    if sum(len(v) for v in by_hour.values()) < min_posts:
        return []
    ranked = sorted(by_hour, key=lambda h: sum(by_hour[h]) / len(by_hour[h]), reverse=True)
    return ranked[:2]


def suggest_times(conn, account_ids: list[str], gap_minutes: int = 90) -> dict[str, dict]:
    """Hora sugerida por conta: as melhores horas dos últimos 30 dias (ou as habituais da conta/rede), no próximo
    dia livre, sem ficar a menos de 90 min de outra publicação dessa conta. Nunca daqui a menos de 1 hora.
    Devolve {conta: {"quando": "AAAA-MM-DDTHH:MM", "porque": "melhores horas (30 dias)" | "hora habitual"}}."""
    from .config import accounts, strategy
    tz = _tz()
    start = datetime.now(tz) + timedelta(hours=1)
    out = {}
    for acc_id in account_ids:
        acc = accounts().get(acc_id)
        if not acc:
            continue
        hours = best_hours(conn, acc_id)
        why = "melhores horas dos últimos 30 dias"
        if not hours:
            cfg = (strategy().get("accounts") or {}).get(acc_id) or {}
            hours = list(cfg.get("default_times") or []) or [FALLBACK.get(acc.platform, "19:00")]
            why = "hora habitual da conta (ainda sem métricas suficientes)"
        busy = []
        for r in conn.execute("SELECT scheduled_at FROM posts WHERE account_id=? AND scheduled_at IS NOT NULL "
                              "AND scheduled_at != '' AND status NOT IN ('rejected','failed','withdrawn')", (acc_id,)):
            try:
                d = datetime.fromisoformat(r["scheduled_at"])
                busy.append(d if d.tzinfo else d.replace(tzinfo=tz))
            except ValueError:
                continue
        found = None
        for d in range(21):
            day = (start + timedelta(days=d)).date()
            for hhmm in sorted(hours):
                h, m = map(int, hhmm.split(":"))
                dt = datetime.combine(day, time(h, m), tzinfo=tz)
                if dt < start or any(abs((dt - b).total_seconds()) < gap_minutes * 60 for b in busy):
                    continue
                found = dt
                break
            if found:
                break
        found = found or start.replace(second=0, microsecond=0)
        out[acc_id] = {"quando": found.strftime("%Y-%m-%dT%H:%M"), "porque": why}
    return out


# ------------------------------------------------------------------ formato por rede
def adapt_for(lote: dict, platform: str, out_dir: Path) -> tuple[list[str], str, list[str]]:
    """Ficheiros para esta rede: os originais «tal como estão» se servem; senão encaixados no tamanho da rede com
    fundo desfocado (nada é cortado). Devolve (ficheiros, nota, problemas que impedem publicar nessa rede)."""
    from .media.formats import check, fit_image, fit_video, format_for, spec_for
    kind = lote["tipo"]
    files = list(lote["ficheiros"])
    fmt = format_for(kind, platform)
    rep = check(platform, fmt, files)
    if rep.verdict == "ok":
        return files, "tal como está", []
    spec = spec_for(platform, kind)
    fixed, changed = [], False
    out_dir.mkdir(parents=True, exist_ok=True)
    for it, f in zip(rep.items, files):
        ratio_or_size = any(k in " ".join(it.notes) for k in ("proporção", "resolução", "pequeno", "largura",
                                                            "imagens por segundo", "fora do aceite"))
        if it.verdict != "ok" and ratio_or_size and spec.get("size"):
            dest = out_dir / f"{Path(f).stem}_{platform}{'.mp4' if it.video else '.jpg'}"
            if not dest.exists():
                if it.video:
                    fps = 30 if spec.get("fps") and it.fps and not (spec["fps"][0] <= it.fps <= spec["fps"][1]) else None
                    fit_video(f, str(dest), tuple(spec["size"]), fps=fps)
                else:
                    fit_image(f, str(dest), tuple(spec["size"]))
            fixed.append(str(dest))
            changed = True
        else:
            fixed.append(f)
    after = check(platform, fmt, fixed)
    W, H = spec.get("size", (0, 0))
    note = f"ajustado a {W}×{H} (sem cortar)" if changed else "tal como está"
    return fixed, note, after.blocking()


def format_preview(lote: dict, platform: str) -> tuple[str, list[str]]:
    """Antes de publicar (sem converter nada): «tal como está», «vai ser ajustado» ou o problema."""
    from .media.formats import check, format_for
    if not platform_ok(platform, lote["tipo"]):
        return "", ["esta rede só aceita vídeo" if platform == "youtube" else "esta rede não aceita este tipo"]
    rep = check(platform, format_for(lote["tipo"], platform), lote["ficheiros"])
    if rep.verdict == "ok":
        return "tal como está", []
    keys = ("proporção", "resolução", "pequeno", "largura", "imagens por segundo", "fora do aceite")
    hard = [n for i in rep.items if i.verdict == "editar" for n in i.notes if not any(k in n for k in keys)]
    hard += rep.problems
    if hard:
        return "", hard
    return "ajusta-se sozinho ao formato da rede (sem cortar)", []


# ------------------------------------------------------------------ publicar (cria as publicações)
def publish_lote(conn, lote: dict, user, out_dir: Path) -> list[int]:
    """Cria uma publicação por conta marcada, já «aprovada» na hora escolhida por quem publica. O agendador
    publica-as à hora. Nada sai sem hora escolhida."""
    from .config import accounts
    from .db import add_media, add_post
    from .media.formats import format_for
    ids, by_platform = [], {}
    cover_id = None
    capa = lote.get("capa") or ((lote.get("capas") or [None])[0])
    for acc_id, c in lote["contas"].items():
        if not c.get("marcada") or not c.get("quando"):
            continue
        acc = accounts()[acc_id]
        if acc.platform not in by_platform:
            by_platform[acc.platform] = adapt_for(lote, acc.platform, out_dir)
        files, note, blocking = by_platform[acc.platform]
        if blocking:
            raise ValueError(f"{acc.name}: {'; '.join(blocking)}")
        caption, notes, grave = apply_rules(acc_id, c.get("legenda") or "")
        if grave:
            raise ValueError(f"{acc.name}: {'; '.join(grave)}")
        kind = "video" if lote["tipo"] == "video" else lote["tipo"]
        media_ids = [add_media(conn, "video" if _is_video(f) else "image", f, None,
                               {"account": acc_id, "lote": lote["id"]}) for f in files]
        if capa and kind == "video":
            cover_id = add_media(conn, "cover", capa, media_ids[0])
        when = datetime.fromisoformat(c["quando"])
        when = (when if when.tzinfo else when.replace(tzinfo=_tz())).isoformat()
        extra = {"origem": ORIGIN, "lote": lote["id"], "publicado_por": user.id, "formato": note,
                 "regras": notes, "tentativas": 0}
        pid = add_post(conn, account_id=acc_id, format=format_for(kind, acc.platform),
                       title=(lote.get("descricao") or Path(files[0]).stem)[:80], caption=caption, hashtags=[],
                       media_ids=media_ids, cover_id=cover_id if kind == "video" else (media_ids[0] if media_ids else None),
                       scheduled_at=when, status="approved", approved_by=user.id, created_by=user.id,
                       script=json.dumps(extra, ensure_ascii=False))
        ids.append(pid)
    return ids


# ------------------------------------------------------------------ avisos para quem publicou
def is_team_post(row) -> bool:
    try:
        return (json.loads(row["script"] or "{}") or {}).get("origem") == ORIGIN
    except (ValueError, TypeError, KeyError):
        return False


def publisher_of(row):
    """Quem publicou (utilizador do Studio) uma publicação da equipa; None nas outras."""
    if not is_team_post(row):
        return None
    from .web import users
    uid = (json.loads(row["script"] or "{}") or {}).get("publicado_por") or row["created_by"]
    return users.load(int(uid)) if uid else None


def tell(user, text_html: str, subject: str, text_plain: str, files: list[str] | None = None) -> str:
    """Telegram de quem publicou; sem Telegram ligado, email (se houver); senão o chat de sempre do Studio."""
    from . import notify
    from .team_telegram import api, send_to
    from .web import mailer
    if user and user.telegram_chat:
        try:
            send_to(user.telegram_chat, text_html)
            for f in files or []:
                method, field = ("sendVideo", "video") if f.endswith(".mp4") else ("sendDocument", "document")
                with open(f, "rb") as fh:
                    api(method, {"chat_id": user.telegram_chat}, files={field: fh}, timeout=600)
            return f"telegram:{user.username}"
        except Exception as exc:  # noqa: BLE001
            print("Telegram de quem publicou:", type(exc).__name__, str(exc)[:160])
    if user and user.email and mailer.configured():
        try:
            mailer.send(user.email, f"Carretos Studio · {subject}", text_plain)
            return f"email:{user.username}"
        except Exception as exc:  # noqa: BLE001
            print("Email de quem publicou:", type(exc).__name__)
    notify.send(text_plain)
    return "studio"


def retry_or_fail(conn, row, msg: str) -> bool:
    """Falha numa publicação da equipa: na 1.ª vez volta a tentar sozinha daqui a 10 min (True). Na 2.ª fica
    «Falhou» e quem publicou recebe o aviso (False)."""
    from .db import update_post
    extra = json.loads(row["script"] or "{}") or {}
    tries = int(extra.get("tentativas") or 0) + 1
    extra["tentativas"] = tries
    if tries < MAX_TRIES:
        nxt = (datetime.now(_tz()) + timedelta(minutes=RETRY_MINUTES)).isoformat(timespec="minutes")
        update_post(conn, row["id"], status="approved", scheduled_at=nxt, script=json.dumps(extra, ensure_ascii=False),
                    error=f"1.ª tentativa falhou ({msg[:300]}); nova tentativa automática às {nxt[11:16]}")
        return True
    update_post(conn, row["id"], script=json.dumps(extra, ensure_ascii=False))
    from .config import accounts
    acc = accounts().get(row["account_id"])
    name = acc.name if acc else row["account_id"]
    import html
    from .routine import dashboard_url
    link = dashboard_url(f"/post/{row['id']}")
    tell(publisher_of(row),
         f"⚠️ <b>Não foi possível publicar</b> · {html.escape(name)}\nTentámos 2 vezes.\nMotivo: "
         f"{html.escape(msg[:900])}\n{link}",
         f"Falhou a publicação em {name}",
         f"Não foi possível publicar em {name} (tentámos 2 vezes).\nMotivo: {msg[:900]}\n{link}")
    return False


# ------------------------------------------------------------------ calendário da equipa
STATE = {"approved": "Agendado", "publishing": "Agendado", "published": "Publicado",
         "tiktok_draft": "Falta terminar na app", "assist_sent": "Falta terminar na app", "failed": "Falhou"}


def week(conn, account_ids: list[str], monday) -> list[dict]:
    """As publicações da semana (seg a dom) nas contas da equipa, com o estado simples."""
    from .config import accounts
    if not account_ids:
        return []
    start, end = monday.isoformat(), (monday + timedelta(days=7)).isoformat()
    marks = ",".join("?" * len(account_ids))
    rows = conn.execute(f"SELECT * FROM posts WHERE account_id IN ({marks}) AND scheduled_at IS NOT NULL "
                        f"AND substr(scheduled_at,1,10) >= ? AND substr(scheduled_at,1,10) < ? "
                        f"AND status IN ({','.join('?' * len(STATE))}) ORDER BY scheduled_at",
                        [*account_ids, start, end, *STATE]).fetchall()
    out = []
    for r in rows:
        acc = accounts()[r["account_id"]]
        out.append({"id": r["id"], "dia": r["scheduled_at"][:10], "hora": r["scheduled_at"][11:16],
                    "conta": acc.name, "platform": acc.platform, "group": acc.group,
                    "estado": STATE.get(r["status"], r["status"]), "status": r["status"],
                    "legenda": (r["caption"] or "")[:90], "url": r["remote_url"] or ""})
    return out


def results(conn, account_ids: list[str], days: int = 30) -> list[dict]:
    """Resultados dos últimos 30 dias por conta: publicações, visualizações, gostos, comentários, partilhas,
    seguidores e a melhor publicação."""
    from .analytics.analyzer import _local
    from .config import accounts
    cutoff = datetime.now(_tz()) - timedelta(days=days)
    out = []
    for a in account_ids:
        acc = accounts()[a]
        rows = [dict(r) for r in conn.execute("SELECT * FROM metrics WHERE account_id=?", (a,))
                if (dt := _local(r["published_at"] or "")) and dt >= cutoff]
        fol = conn.execute("SELECT followers FROM account_stats WHERE account_id=? AND followers IS NOT NULL "
                           "ORDER BY day DESC LIMIT 1", (a,)).fetchone()
        best = max(rows, key=lambda r: (r["views"] or 0) + 10 * (r["likes"] or 0), default=None)
        out.append({"id": a, "name": acc.name, "platform": acc.platform, "group": acc.group, "posts": len(rows),
                    "views": sum(r["views"] or 0 for r in rows), "likes": sum(r["likes"] or 0 for r in rows),
                    "comments": sum(r["comments"] or 0 for r in rows), "shares": sum(r["shares"] or 0 for r in rows),
                    "followers": fol["followers"] if fol else None,
                    "best": {"caption": (best["caption"] or "")[:100], "views": best["views"] or 0,
                             "likes": best["likes"] or 0} if best else None,
                    "connected": acc.connected})
    return out


def discard(conn, lote: dict) -> None:
    """Descartar o carregado (não apaga ficheiros já usados em publicações)."""
    save_lote(conn, lote, status="descartado")


def copy_upload(src: Path, dest_dir: Path) -> str:
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    shutil.copy(src, dest)
    return str(dest)