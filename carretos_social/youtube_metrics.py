"""Métricas do YouTube (canal da Carretos Group): por vídeo/Short e por canal (últimos 7/28/90 dias).

- YouTube Data API: lista de vídeos, privado/público, totais (visualizações, gostos, comentários) e subscritores.
- YouTube Analytics API (permissão yt-analytics.readonly): tempo de visualização, duração média vista, partilhas,
  subscritores ganhos, e os totais do canal por período.
- Se faltar a permissão, o Studio marca «Voltar a ligar» no cartão do YouTube (Contas) e na Visão, e explica porquê.
  Se a Analytics API não estiver ativa no projeto Google Cloud «carretos-studio-youtube», só avisa: o Studio NUNCA
  mexe no projeto Google Cloud (nem no sistema de avaliações).
- Vídeos privados (até à auditoria da Google) também contam, assinalados como «privado».
O estado fica em data/youtube_metricas.json (lido pela página e pelo resumo semanal).
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta

from .config import Account

PERIODS = (7, 28, 90)                 # mostrados na secção do YouTube
COMPARE_DAYS = 30                     # linha do YouTube na «Comparação entre redes (30 dias)»
STATE_FILE = "youtube_metricas.json"
VIDEO_METRICS = "views,estimatedMinutesWatched,averageViewDuration,likes,comments,shares,subscribersGained"
CHANNEL_METRICS = "views,estimatedMinutesWatched,subscribersGained,subscribersLost,likes,comments,shares"


def _path():
    from . import config
    return config.DATA_DIR / STATE_FILE


def state(acc_id: str | None = None) -> dict:
    try:
        data = json.loads(_path().read_text(encoding="utf-8")) if _path().exists() else {}
    except (OSError, ValueError):
        data = {}
    return data.get(acc_id, {}) if acc_id else data


def _save(acc_id: str, st: dict) -> None:
    data = state()
    data[acc_id] = st
    _path().parent.mkdir(parents=True, exist_ok=True)
    _path().write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def classify_error(exc: Exception) -> tuple[str, str]:
    """(tipo, explicação): scope (falta a permissão → voltar a ligar) | api_off (API desligada no projeto) | outro."""
    msg = str(exc)
    low = msg.lower()
    if "insufficient" in low or "scope" in low or "insufficientpermissions" in low.replace(" ", ""):
        return "scope", ("falta a permissão de estatísticas do YouTube (yt-analytics.readonly): é preciso «Voltar a "
                         "ligar» o canal em Contas e aceitar todas as permissões")
    if "has not been used" in low or "service_disabled" in low or "is disabled" in low or "accessnotconfigured" in low:
        return "api_off", ("a YouTube Analytics API não está ativa no projeto Google Cloud «carretos-studio-youtube»: "
                           "o David tem de a ativar (o Studio não mexe no projeto)")
    if "-> 401" in msg or "invalid_grant" in low:
        return "scope", "a ligação ao YouTube expirou ou foi retirada: é preciso «Voltar a ligar» o canal em Contas"
    m = re.search(r"-> (\d{3})", msg)
    return "outro", f"a YouTube Analytics API respondeu com erro{(' ' + m.group(1)) if m else ''}"


def _is_short(duration: str) -> bool:
    """Shorts: até 3 minutos (regra do YouTube desde 10/2024)."""
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", duration or "")
    if not m:
        return False
    h, mi, s = (int(x or 0) for x in m.groups())
    return h == 0 and mi * 60 + s <= 180


def _report(get, h: dict, params: dict) -> dict:
    from .youtube_connect import ANALYTICS
    return get("GET", ANALYTICS, headers=h, retries=1, params={"ids": "channel==MINE", **params}).json()


def _rows_by(rep: dict) -> list[dict]:
    cols = [c.get("name") for c in rep.get("columnHeaders", [])]
    return [dict(zip(cols, r)) for r in rep.get("rows", []) or []]


def collect(acc: Account, limit: int = 50, request=None, today: date | None = None) -> dict:
    """Lê o canal e devolve {followers, posts, note} para a recolha de métricas (analytics.connectors) e grava o
    estado do YouTube (canal por período, vídeos, permissão em falta)."""
    from .http import request as _req
    from .youtube_connect import API, headers
    get = request or _req
    today = today or date.today()
    h = headers(acc)
    ch = get("GET", f"{API}/channels", headers=h, params={"part": "snippet,statistics,contentDetails",
                                                         "mine": "true"}).json()
    item = (ch.get("items") or [{}])[0]
    stats = item.get("statistics") or {}
    uploads = ((item.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
    ids: list[str] = []
    if uploads:
        pl = get("GET", f"{API}/playlistItems", headers=h, params={
            "part": "contentDetails", "playlistId": uploads, "maxResults": min(limit, 50)}).json()
        ids = [i["contentDetails"]["videoId"] for i in pl.get("items", [])]
    vids = get("GET", f"{API}/videos", headers=h, params={
        "part": "snippet,statistics,contentDetails,status", "id": ",".join(ids)}).json().get("items", []) if ids else []

    st = {"at": datetime.now().isoformat(timespec="seconds"), "channel": (item.get("snippet") or {}).get("title", ""),
          "subscribers": int(stats.get("subscriberCount", 0) or 0), "total_views": int(stats.get("viewCount", 0) or 0),
          "video_count": int(stats.get("videoCount", 0) or 0), "periods": {}, "analytics": "ok", "analytics_why": ""}
    per_video: dict[str, dict] = {}
    end = today - timedelta(days=1)                  # os números do YouTube Analytics chegam com ~1-2 dias de atraso
    try:
        if ids:
            rep = _report(get, h, {"startDate": "2006-01-01", "endDate": today.isoformat(), "metrics": VIDEO_METRICS,
                                   "dimensions": "video", "filters": "video==" + ",".join(ids[:50]),
                                   "sort": "-views", "maxResults": 50})
            per_video = {r["video"]: r for r in _rows_by(rep)}
        for n in sorted({*PERIODS, COMPARE_DAYS}):
            rep = _report(get, h, {"startDate": (end - timedelta(days=n - 1)).isoformat(), "endDate": end.isoformat(),
                                   "metrics": CHANNEL_METRICS})
            row = (_rows_by(rep) or [{}])[0]
            st["periods"][str(n)] = {"views": int(row.get("views", 0) or 0),
                                     "minutes": int(row.get("estimatedMinutesWatched", 0) or 0),
                                     "subs_gained": int(row.get("subscribersGained", 0) or 0),
                                     "subs_lost": int(row.get("subscribersLost", 0) or 0),
                                     "likes": int(row.get("likes", 0) or 0),
                                     "comments": int(row.get("comments", 0) or 0),
                                     "shares": int(row.get("shares", 0) or 0),
                                     "start": (end - timedelta(days=n - 1)).isoformat(), "end": end.isoformat()}
    except Exception as exc:  # noqa: BLE001 — sem Analytics ficam os números da Data API
        kind, why = classify_error(exc)
        st.update(analytics=kind, analytics_why=why)

    posts, videos = [], []
    for v in vids:
        s, sn = v.get("statistics") or {}, v.get("snippet") or {}
        a = per_video.get(v["id"], {})
        privacy = (v.get("status") or {}).get("privacyStatus", "")
        short = _is_short((v.get("contentDetails") or {}).get("duration", ""))
        views = int(s.get("viewCount", 0) or 0)
        p = {"remote_id": v["id"], "published_at": sn.get("publishedAt", ""), "format": "reel" if short else "video",
             "caption": sn.get("title", ""), "views": views, "reach": views,
             "likes": int(s.get("likeCount", 0) or 0), "comments": int(s.get("commentCount", 0) or 0),
             "shares": int(a.get("shares", 0) or 0), "saves": 0,
             "watch_minutes": int(a.get("estimatedMinutesWatched", 0) or 0),
             "avg_view_seconds": int(a.get("averageViewDuration", 0) or 0),
             "subs_gained": int(a.get("subscribersGained", 0) or 0), "privacy": privacy}
        posts.append(p)
        videos.append({**p, "short": short, "url": f"https://youtu.be/{v['id']}"})
    st["videos"] = videos
    _save(acc.id, st)
    note = "" if st["analytics"] == "ok" else st["analytics_why"]
    return {"followers": st["subscribers"], "posts": posts, "note": note}


def compare_row(acc_id: str, row: dict) -> dict:
    """Linha do YouTube na «Comparação entre redes (30 dias)» com os totais do canal da YouTube Analytics (últimos
    30 dias, até ontem), em vez da soma dos vídeos publicados nesse período (que fica a 0 sem vídeos novos).
    Taxa de interação = (gostos + comentários + partilhas) ÷ visualizações; sem visualizações, ÷ seguidores."""
    st = state(acc_id)
    p = (st.get("periods") or {}).get(str(COMPARE_DAYS))
    if st.get("analytics") != "ok" or not p:
        return row
    followers = row.get("followers") if row.get("followers") is not None else st.get("subscribers")
    inter = p.get("likes", 0) + p.get("comments", 0) + p.get("shares", 0)
    base, base_name = (p["views"], "visualizações") if p["views"] else ((followers or 0), "seguidores")
    out = {**row, "followers": followers, "posts": row.get("posts") or 1, "tot_views": p["views"], "tot_reach": 0,
           "tot_likes": p.get("likes", 0), "tot_comments": p.get("comments", 0), "tot_shares": p.get("shares", 0),
           "interaction_pct": round(inter / base * 100, 2) if base else None,
           "interaction_base": base_name if base else "", "source": "YouTube Analytics, canal"}
    out.pop("period", None)
    return out


def need_reconnect(acc_id: str) -> str:
    """Motivo para «Voltar a ligar» (falta a permissão de estatísticas), ou ""."""
    from .config import account_overrides
    st = state(acc_id)
    if st.get("analytics") == "scope":
        return st.get("analytics_why") or "falta a permissão de estatísticas do YouTube"
    missing = (account_overrides().get(acc_id) or {}).get("yt_missing_scopes")
    if missing and "yt-analytics" in str(missing):
        return ("na última ligação a Google não deu a permissão de estatísticas (yt-analytics.readonly): «Voltar a "
                "ligar» e aceitar todas as permissões")
    return ""


def fmt_minutes(minutes: int) -> str:
    minutes = int(minutes or 0)
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h {minutes % 60:02d} min"


def fmt_seconds(seconds: int) -> str:
    seconds = int(seconds or 0)
    return f"{seconds // 60}:{seconds % 60:02d}"


def weekly_line() -> str:
    """Linha para o resumo semanal (últimos 7 dias de cada canal), ou ""."""
    from .config import accounts
    lines = []
    for acc_id, st in state().items():
        p = (st.get("periods") or {}).get("7")
        name = accounts()[acc_id].name if acc_id in accounts() else acc_id
        name = re.sub(r"\s*\(YouTube\)\s*$", "", name)
        if p:
            net = p["subs_gained"] - p["subs_lost"]
            lines.append(f"YouTube · {name} (7 dias): {p['views']} visualizações, {fmt_minutes(p['minutes'])} vistos, "
                         f"{'+' if net >= 0 else ''}{net} subscritores ({st.get('subscribers', '?')} no total)")
        elif st.get("analytics_why"):
            lines.append(f"YouTube · {name}: sem estatísticas — {st['analytics_why']}")
    return "\n".join(lines)
