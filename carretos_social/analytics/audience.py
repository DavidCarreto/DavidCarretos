"""Quando o público está ativo (pedido do David, 14/12/2026).

A hora sugerida para publicar junta duas coisas:
1. Seguidores online, hora a hora (Instagram, métrica `online_followers` da Graph API): quando o público está
   de facto no telemóvel. A Meta só dá os últimos 30 dias e só em contas com 100 ou mais seguidores; as horas vêm
   no fuso do Pacífico (os dias acabam às 07:00 UTC) e passam aqui para a hora de Lisboa.
2. Envolvimento das publicações anteriores por hora (métricas do Studio): quando as publicações resultaram.

Os seguidores online são lidos na recolha de métricas («carretos sync») e guardados em settings
(`online_followers:<conta>`). As Páginas de Facebook usam os do Instagram da mesma marca, se houver (a Meta já
não dá os fãs online das Páginas).
"""
from __future__ import annotations

import json
import statistics
from collections import defaultdict
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

LISBON = ZoneInfo("Europe/Lisbon")
PACIFIC = ZoneInfo("America/Los_Angeles")
KEY = "online_followers:"
W_ONLINE, W_ENGAGEMENT = 0.6, 0.4          # peso de cada fonte quando há as duas


def parse_online(payload: dict) -> dict[int, float]:
    """Resposta da Graph API → média de seguidores online por hora de LISBOA (0–23)."""
    by_hour: dict[int, list[float]] = defaultdict(list)
    for metric in payload.get("data") or []:
        if metric.get("name") != "online_followers":
            continue
        for v in metric.get("values") or []:
            hours = v.get("value") or {}
            if not isinstance(hours, dict) or not hours:
                continue
            try:
                end = datetime.fromisoformat(str(v.get("end_time", "")).replace("+0000", "+00:00"))
                day = end.astimezone(PACIFIC).date()
            except ValueError:
                day = date.today()
            for h, n in hours.items():
                try:
                    local = datetime.combine(day, time(int(h)), tzinfo=PACIFIC).astimezone(LISBON)
                except (ValueError, TypeError):
                    continue
                by_hour[local.hour].append(float(n or 0))
    return {h: round(statistics.mean(v), 1) for h, v in by_hour.items() if v}


def fetch(acc) -> dict[int, float]:
    """Lê os seguidores online de uma conta de Instagram (vazio se a Meta não os der)."""
    from ..http import request
    from ..meta_connect import graph
    token, user_id = acc.secret("access_token_env"), acc.secret("user_id_env")
    if not token or not user_id:
        return {}
    import time as _t
    base = {"metric": "online_followers", "period": "lifetime", "access_token": token}
    r = request("GET", f"{graph()}/{user_id}/insights", retries=1, params=base).json()
    hours = parse_online(r)
    if not hours:                     # sem intervalo, a Meta às vezes responde sem valores: pede os últimos 29 dias
        now = int(_t.time())
        r = request("GET", f"{graph()}/{user_id}/insights", retries=1,
                    params={**base, "since": now - 29 * 86400, "until": now}).json()
        hours = parse_online(r)
    if not hours:                     # a Meta respondeu sem horas: fica escrito na recolha (para se ver porquê)
        from ..redact import redact
        vals = [m.get("values") for m in (r.get("data") or [])]
        raise ValueError("a Meta não devolveu horas: " + redact(json.dumps(vals)[:220]))
    return hours


def save(conn, account_id: str, hours: dict[int, float]) -> None:
    if not hours:
        return
    conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)",
                 (KEY + account_id, json.dumps({"at": datetime.now().isoformat(timespec="seconds"),
                                                "horas": {str(h): v for h, v in hours.items()}})))


def load(conn, account_id: str) -> dict[int, float]:
    """Seguidores online por hora de Lisboa (a Página usa o Instagram da mesma marca)."""
    from ..config import accounts
    ids = [account_id]
    acc = accounts().get(account_id)
    if acc and acc.platform != "instagram":
        ids += [a.id for a in accounts().values() if a.group == acc.group and a.platform == "instagram"]
    for i in ids:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (KEY + i,)).fetchone()
        if row:
            try:
                return {int(h): float(v) for h, v in (json.loads(row["value"]).get("horas") or {}).items()}
            except (ValueError, TypeError, AttributeError):
                continue
    return {}


def _norm(d: dict[int, float]) -> dict[int, float]:
    if not d:
        return {}
    lo, hi = min(d.values()), max(d.values())
    return {h: (v - lo) / (hi - lo) if hi > lo else 1.0 for h, v in d.items()}


def ranked_hours(conn, account_id: str, top: int = 3) -> list[dict]:
    """As melhores horas (Lisboa), por ordem, com o motivo: [{"hora": "19:00", "porque": "…"}]. Vazio sem dados."""
    from .analyzer import hour_engagement
    online = load(conn, account_id)
    eng = hour_engagement(conn, account_id)
    on_n, en_n = _norm(online), _norm(eng)
    hours = set(on_n) | set(en_n)
    if not hours:
        return []
    def score(h):
        if on_n and en_n:
            return W_ONLINE * on_n.get(h, 0) + W_ENGAGEMENT * en_n.get(h, 0)
        return (on_n or en_n).get(h, 0)
    best = sorted(hours, key=score, reverse=True)
    on_top = set(sorted(on_n, key=on_n.get, reverse=True)[:4])
    en_top = set(sorted(en_n, key=en_n.get, reverse=True)[:4])
    out = []
    for h in best:
        if h < 7 or h > 23:                   # de madrugada não se publica, mesmo com gente online
            continue
        why = []
        if h in on_top:
            why.append("seguidores mais ativos")
        if h in en_top:
            why.append("melhor envolvimento")
        out.append({"hora": f"{h:02d}:00", "porque": " e ".join(why) or "boa hora segundo as análises"})
        if len(out) >= top:
            break
    return out
