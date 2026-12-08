"""Criar para várias redes de uma vez (Criar → várias contas).

- O conteúdo (vídeo, imagem, carrossel) é feito UMA vez por marca (grupo de contas: David, Carretos, AURON) e reusado
  nas outras contas desse grupo; cada conta fica com a SUA publicação (para aprovar à parte), a SUA legenda
  (adaptada pela IA à rede e à voz da conta) e a SUA hora (a melhor hora de cada rede, que se pode mudar).
- Marcas diferentes nunca partilham conteúdo nem factos: cada grupo é gerado à parte.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from .config import accounts, strategy
from .db import connect, get_post, update_post

FALLBACK = {"instagram": "19:30", "facebook_page": "20:30", "facebook_profile": "20:30", "tiktok": "21:00",
            "linkedin_org": "09:00", "linkedin_member": "09:00", "youtube": "18:30"}


def _tz():
    return ZoneInfo(strategy().get("timezone", "Europe/Lisbon"))


def suggest(account_ids: list[str], day: str = "") -> dict[str, str]:
    """Melhor hora de cada conta (AAAA-MM-DDTHH:MM): o próximo horário livre segundo as melhores horas da conta
    (métricas) e a estrutura acordada; a partir do dia pedido, se houver. Sem estrutura: hora habitual da rede."""
    from .content.planner import next_free_slot
    tz = _tz()
    after = None
    if day:
        try:
            after = datetime.combine(datetime.fromisoformat(day).date(), time(0, 0), tzinfo=tz) - timedelta(hours=2)
            after = max(after, datetime.now(tz))
        except ValueError:
            after = None
    out, taken = {}, set()
    with connect() as conn:
        for acc_id in account_ids:
            acc = accounts().get(acc_id)
            if not acc:
                continue
            slot = next_free_slot(conn, acc_id, after=after, skip=taken)
            if not slot:
                hh, mm = map(int, FALLBACK.get(acc.platform, "19:00").split(":"))
                base = (after or datetime.now(tz)) + timedelta(hours=2)
                dt = datetime.combine(base.date(), time(hh, mm), tzinfo=tz)
                if dt < base:
                    dt += timedelta(days=1)
                slot = dt.isoformat()
            out[acc_id] = slot[:16]
            taken.add(slot[:16])
    return out


def groups_of(account_ids: list[str]) -> list[list[str]]:
    """Separa as contas por marca (grupo), pela ordem em que aparecem. Dentro da mesma marca, as contas com outro
    perfil de estilo (ex.: «Escuro premium» do Instagram pessoal e da Página do David) são criadas à parte, para
    as imagens e os vídeos de uma não irem parar à outra."""
    by: dict[tuple[str, str], list[str]] = {}
    for a in account_ids:
        acc = accounts().get(a)
        if acc:
            by.setdefault((acc.group, acc.style or ""), []).append(a)
    return list(by.values())


def _format_for(src_format: str, platform: str) -> str | None:
    from .media.formats import kinds_for
    kinds = kinds_for(platform)
    if src_format in ("reel", "video"):
        return ("reel" if platform == "instagram" else "video") if "video" in kinds else None
    if src_format in ("carousel", "image", "text_image"):
        if src_format == "carousel" and "carousel" not in kinds:
            return None
        return src_format if src_format in kinds or src_format == "text_image" else None
    if src_format == "text":
        return "text" if "text" in kinds else None
    return src_format


def clone(conn, src, acc_id: str, when: str) -> int | None:
    """Publicação igual (mesmo vídeo/imagens) noutra conta da mesma marca, com a legenda adaptada e a sua hora."""
    from .db import add_post
    acc = accounts()[acc_id]
    fmt = _format_for(src["format"] or "", acc.platform)
    if not fmt:
        return None
    caption = src["caption"] or ""
    if os.environ.get("SOCIAL_ANTHROPIC_API_KEY") and caption:
        try:
            from .content.ai import adapt_caption
            caption = adapt_caption(acc, caption) or caption
        except Exception:  # noqa: BLE001
            pass
    from .scheduler import parse_dt
    return add_post(conn, account_id=acc_id, format=fmt, pillar=src["pillar"], title=src["title"], hook=src["hook"],
                    caption=caption, script=src["script"], hashtags=src["hashtags"] or "[]",
                    media_ids=src["media_ids"] or "[]", cover_id=src["cover_id"], status=src["status"] or "draft",
                    scheduled_at=parse_dt(when).isoformat() if when else None)


def run(inner: list[str], account_ids: list[str], when: dict[str, str]) -> int:
    """Corre a criação (comando `inner`, já com --account da 1.ª conta) e reusa o resultado nas outras contas."""
    from .scheduler import parse_dt
    first = account_ids[0]
    with connect() as conn:
        before = conn.execute("SELECT COALESCE(MAX(id), 0) FROM posts").fetchone()[0]
    proc = subprocess.run([sys.executable, "-m", "carretos_social", *inner], env=os.environ.copy())
    if proc.returncode != 0:
        print(f"✘ A criação para {first} falhou: as outras contas ficam por fazer.")
        return proc.returncode
    with connect() as conn:
        rows = conn.execute("SELECT id FROM posts WHERE id > ? AND account_id=? ORDER BY id", (before, first)).fetchall()
        if not rows:
            print("✘ Não encontrei a publicação criada.")
            return 1
        src_id = rows[-1]["id"]
        if when.get(first):
            update_post(conn, src_id, scheduled_at=parse_dt(when[first]).isoformat(), _note="melhor hora (várias redes)")
        src = get_post(conn, src_id)
        print(f"✔ #{src_id} {accounts()[first].name} · {when.get(first, 'sem hora')}")
        for acc_id in account_ids[1:]:
            pid = clone(conn, src, acc_id, when.get(acc_id, ""))
            if pid:
                print(f"✔ #{pid} {accounts()[acc_id].name} · {when.get(acc_id, 'sem hora')}")
            else:
                print(f"– {accounts()[acc_id].name}: esta rede não aceita este tipo de publicação (não criada)")
    return 0


# ------------------------------------------------------------------ «⧉ Copiar para outras contas» (página da publicação)
def _future(iso: str | None) -> bool:
    from .scheduler import parse_dt
    if not iso:
        return False
    try:
        return parse_dt(iso) > datetime.now(_tz()) + timedelta(minutes=5)
    except (TypeError, ValueError):
        return False


def copy_options(conn, src, user) -> list[dict]:
    """Contas para onde a pessoa pode copiar a publicação (só as que tem «Criar»), por grupo.
    Cada conta: {id, name, platform, ok, why, other_brand, manual, notes, when}. As que não aceitam o formato
    ficam com ok=False e o motivo em `why`."""
    from .config import accounts_by_group
    from .db import media_paths
    from .media.formats import KINDS, PLATFORM_NAMES, check, kind_of
    src_acc = accounts().get(src["account_id"])
    src_group = src_acc.group if src_acc else ""
    kind = kind_of(src["format"])
    paths = media_paths(conn, json.loads(src["media_ids"] or "[]"))
    out = []
    for grp, accs in accounts_by_group():
        rows = []
        for acc in accs:
            if not user.can_create(acc.id):
                continue
            item = {"id": acc.id, "name": acc.name, "platform": acc.platform, "ok": True, "why": "",
                    "other_brand": acc.group != src_group, "manual": acc.mode == "assist", "notes": []}
            fmt = _format_for(src["format"] or "", acc.platform)
            if acc.id == src["account_id"]:
                item.update(ok=False, why="é a conta desta publicação")
            elif not fmt:
                item.update(ok=False, why=f"{PLATFORM_NAMES.get(acc.platform, acc.platform)} não aceita "
                                          f"«{KINDS.get(kind, kind)}»")
            else:
                if paths:
                    rep = check(acc.platform, fmt, paths)
                    if rep.problems:
                        item["notes"].append("vai precisar de ajuste: " + rep.problems[0])
                if not acc.connected:
                    item["notes"].append("conta por ligar: a cópia fica guardada, mas não sai enquanto não for ligada")
            rows.append(item)
        if rows:
            out.append({"group": grp, "accounts": rows})
    ok_ids = [a["id"] for g in out for a in g["accounts"] if a["ok"]]
    whens = default_whens(src, ok_ids)
    for g in out:
        for a in g["accounts"]:
            a["when"] = whens.get(a["id"], "")
    return out


def default_whens(src, account_ids: list[str]) -> dict[str, str]:
    """Data por omissão da cópia: a mesma da original; se a original já passou (ou não tem data), a melhor hora
    de cada conta."""
    if _future(src["scheduled_at"]):
        return {a: src["scheduled_at"][:16] for a in account_ids}
    return suggest(account_ids) if account_ids else {}


def copy_post(conn, src, targets: dict[str, str], user_id: int | None) -> list[tuple[str, int]]:
    """Cria, para cada conta em `targets` ({conta: AAAA-MM-DDTHH:MM}), uma publicação NOVA «Para aprovar» com o
    mesmo vídeo/imagens e a mesma legenda. Nunca aprova nem publica; a original fica igual (só ganha uma linha
    no histórico)."""
    from .db import add_post, now
    from .scheduler import parse_dt
    made = []
    for acc_id, when in targets.items():
        acc = accounts().get(acc_id)
        fmt = _format_for(src["format"] or "", acc.platform) if acc else None
        if not fmt or acc_id == src["account_id"]:
            continue
        pid = add_post(conn, account_id=acc_id, format=fmt, pillar=src["pillar"], title=src["title"],
                       hook=src["hook"], caption=src["caption"] or "", script=src["script"],
                       hashtags=src["hashtags"] or "[]", media_ids=src["media_ids"] or "[]",
                       cover_id=src["cover_id"], status="draft", created_by=user_id,
                       scheduled_at=parse_dt(when).isoformat() if when else None)
        src_name = accounts()[src["account_id"]].name if src["account_id"] in accounts() else src["account_id"]
        conn.execute("INSERT INTO post_history(post_id, at, user_id, field, old, new, note) VALUES (?,?,?,?,?,?,?)",
                     (pid, now(), user_id, "copia", None, None, f"Cópia da publicação #{src['id']} ({src_name})"))
        made.append((acc_id, pid))
    if made:
        names = ", ".join(f"{accounts()[a].name} (#{p})" for a, p in made)
        conn.execute("INSERT INTO post_history(post_id, at, user_id, field, old, new, note) VALUES (?,?,?,?,?,?,?)",
                     (src["id"], now(), user_id, "copia", None, None, f"Copiada para {names}"))
    return made
