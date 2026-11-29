"""Criar para várias redes de uma vez (Criar → várias contas).

- O conteúdo (vídeo, imagem, carrossel) é feito UMA vez por marca (grupo de contas: David, Carretos, AURON) e reusado
  nas outras contas desse grupo; cada conta fica com a SUA publicação (para aprovar à parte), a SUA legenda
  (adaptada pela IA à rede e à voz da conta) e a SUA hora (a melhor hora de cada rede, que se pode mudar).
- Marcas diferentes nunca partilham conteúdo nem factos: cada grupo é gerado à parte.
"""
from __future__ import annotations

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
    """Separa as contas por marca (grupo), pela ordem em que aparecem."""
    by: dict[str, list[str]] = {}
    for a in account_ids:
        acc = accounts().get(a)
        if acc:
            by.setdefault(acc.group, []).append(a)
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
