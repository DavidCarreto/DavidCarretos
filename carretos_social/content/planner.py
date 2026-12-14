"""Plano e agenda de conteúdos: distribui temas, formatos e horários pela estrutura acordada."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from ..analytics.analyzer import WEEKDAYS, best_times
from ..config import accounts, strategy


def _weighted_sequence(weights: dict[str, float], n: int) -> list[str]:
    """Sequência de n itens respeitando os pesos e intercalando (sem 3 iguais seguidos se possível)."""
    if not weights or n <= 0:
        return []
    total = sum(weights.values())
    credit = {k: 0.0 for k in weights}
    out = []
    for _ in range(n):
        for k, w in weights.items():
            credit[k] += w / total
        pick = max(credit, key=lambda k: credit[k])
        credit[pick] -= 1
        out.append(pick)
    return out


def _times_for(conn, account_id: str, cfg: dict) -> list[str]:
    """Horas da conta: seguidores online + envolvimento (audience.ranked_hours); sem dados, as melhores horas por
    envolvimento; sem nada, as horas definidas em config/strategy.yaml."""
    times = []
    if cfg.get("best_times") == "auto" and conn is not None:
        try:
            from ..analytics.audience import ranked_hours
            times = [r["hora"] for r in ranked_hours(conn, account_id)]
        except Exception:  # noqa: BLE001
            times = []
        times = times or best_times(conn, account_id)
    return times or cfg.get("default_times", ["12:00"])


def slot_reason(conn, account_id: str, when: str | None) -> str:
    """Porque é que esta hora foi sugerida, numa linha (ex.: «seguidores mais ativos»)."""
    if not when:
        return ""
    cfg = strategy()["accounts"].get(account_id) or {}
    hh = str(when)[11:13]
    if cfg.get("best_times") == "auto" and conn is not None:
        try:
            from ..analytics.audience import ranked_hours
            for r in ranked_hours(conn, account_id, top=6):
                if r["hora"][:2] == hh:
                    return r["porque"]
        except Exception:  # noqa: BLE001
            pass
        if any(t[:2] == hh for t in best_times(conn, account_id)):
            return "melhor envolvimento"
    return "hora definida para a conta (ainda sem dados suficientes do público)"


def slots_for_account(conn, account_id: str, start: date, days: int) -> list[dict]:
    cfg = strategy()["accounts"][account_id]
    tz = ZoneInfo(strategy().get("timezone", "Europe/Lisbon"))
    allowed = cfg.get("days", WEEKDAYS)
    per_week = cfg["posts_per_week"]
    times = _times_for(conn, account_id, cfg)

    # dias candidatos no período
    candidates = [start + timedelta(d) for d in range(days)
                  if WEEKDAYS[(start + timedelta(d)).weekday()] in allowed]
    target = round(per_week * days / 7)
    # se houver mais publicações do que dias, usa várias horas por dia
    per_day = max(1, -(-target // max(1, len(candidates))))
    datetimes = []
    for day in candidates:
        for i in range(per_day):
            hhmm = times[(day.toordinal() + i) % len(times)] if per_day == 1 else times[i % len(times)]
            h, m = map(int, hhmm.split(":"))
            datetimes.append(datetime.combine(day, time(h, m), tzinfo=tz))
    # distribui uniformemente se houver mais candidatos do que o alvo
    if len(datetimes) > target and target > 0:
        step = len(datetimes) / target
        datetimes = [datetimes[int(i * step)] for i in range(target)]
    datetimes = datetimes[:target]

    pillars = _weighted_sequence(cfg["pillar_mix"], len(datetimes))
    formats = _weighted_sequence(cfg["formats"], len(datetimes))
    slots = [{"account_id": account_id, "scheduled_at": dt.isoformat(), "pillar": p, "format": f}
             for dt, p, f in zip(datetimes, pillars, formats)]
    from .. import style
    if style.is_dark(account_id) and slots:
        # «Escuro premium»: a grelha alterna automóvel → retrato → detalhe técnico → oficina → equipa → liderança
        import json
        for slot, g in zip(slots, style.next_grid_themes(conn, account_id, len(slots))):
            slot["script"] = json.dumps({"grelha": g}, ensure_ascii=False)
    return slots


def build_plan(conn, start: date, days: int = 7, account_ids: list[str] | None = None,
               persist: bool = True) -> list[dict]:
    """Cria os slots do período para todas as contas (estado 'idea'). Não duplica slots existentes."""
    from ..db import add_post

    plan = []
    for acc_id in accounts():
        if account_ids and acc_id not in account_ids:
            continue
        if acc_id not in strategy()["accounts"]:
            continue
        for slot in slots_for_account(conn, acc_id, start, days):
            if persist:
                exists = conn.execute("SELECT 1 FROM posts WHERE account_id=? AND scheduled_at=?",
                                      (acc_id, slot["scheduled_at"])).fetchone()
                if exists:
                    continue
                slot["id"] = add_post(conn, **slot, status="idea")
            plan.append(slot)
    return sorted(plan, key=lambda s: s["scheduled_at"])


def calendar(conn, start: date, days: int = 14) -> list[dict]:
    end = start + timedelta(days)
    rows = conn.execute(
        "SELECT * FROM posts WHERE substr(scheduled_at,1,10) >= ? AND substr(scheduled_at,1,10) < ? "
        "ORDER BY scheduled_at", (start.isoformat(), end.isoformat())).fetchall()
    return [dict(r) for r in rows]


def suggested_slot(conn, post_id: int, account_id: str) -> str | None:
    """Hora sugerida para uma publicação SEM data: a próxima livre da conta, sem repetir as horas já ocupadas
    nem as sugeridas às outras publicações sem data dessa conta (por ordem de criação). As stories contam à
    parte das publicações do feed."""
    row = conn.execute("SELECT format FROM posts WHERE id=?", (post_id,)).fetchone()
    story = bool(row and row["format"] == "story")
    pending = [r["id"] for r in conn.execute(
        "SELECT id FROM posts WHERE account_id=? AND scheduled_at IS NULL AND status IN ('idea','draft') "
        f"AND COALESCE(format,'') {'=' if story else '!='} 'story' ORDER BY id", (account_id,))]
    skip: set[str] = set()
    slot = None
    for pid in pending:
        slot = next_free_slot(conn, account_id, skip=skip, story=story)
        if not slot or pid == post_id:
            break
        skip.add(slot[:16])
    return slot


def next_free_slot(conn, account_id: str, after: datetime | None = None, horizon_days: int = 21,
                   skip: set[str] | None = None, story: bool = False) -> str | None:
    """Próximo horário livre da conta segundo a estrutura acordada (dias e horas; melhores horas se houver
    métricas). Nunca hoje antes de 2 horas a partir de agora. Devolve ISO com fuso horário, ou None.
    story=True: as stories têm horas próprias (todos os dias, mesmas melhores horas) e não ocupam as do feed
    — nem o feed as delas."""
    from datetime import timedelta as _td
    cfg = strategy()["accounts"].get(account_id)
    if not cfg:
        return None
    tz = ZoneInfo(strategy().get("timezone", "Europe/Lisbon"))
    start = (after or datetime.now(tz)).astimezone(tz) + _td(hours=2)
    times = sorted(_times_for(conn, account_id, cfg))
    allowed = WEEKDAYS if story else cfg.get("days", WEEKDAYS)
    same = "=" if story else "!="
    taken = {r["scheduled_at"][:16] for r in conn.execute(
        "SELECT scheduled_at FROM posts WHERE account_id=? AND scheduled_at IS NOT NULL AND status NOT IN ('rejected','withdrawn') "
        f"AND COALESCE(format,'') {same} 'story'", (account_id,))}
    for d in range(horizon_days):
        day = (start + _td(days=d)).date()
        if WEEKDAYS[day.weekday()] not in allowed:
            continue
        for hhmm in times:
            h, m = map(int, hhmm.split(":"))
            dt = datetime.combine(day, time(h, m), tzinfo=tz)
            if dt >= start and dt.isoformat()[:16] not in taken and dt.isoformat()[:16] not in (skip or ()):
                return dt.isoformat()
    return None
