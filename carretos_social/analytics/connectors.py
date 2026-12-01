"""Recolha de métricas de cada plataforma.

Cada conector devolve uma lista de dicionários normalizados:
  remote_id, published_at, format, caption, views, reach, likes, comments, shares, saves
e, se disponível, o número de seguidores da conta.

Plataformas sem API de métricas (Facebook pessoal; LinkedIn pessoal sem a permissão
de analytics) podem ser alimentadas por importação de CSV — ver `import_csv`.
"""
from __future__ import annotations

from ..linkedin_connect import rest as li_rest

import csv
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from ..config import Account
from ..http import ApiError, request

def _graph() -> str:
    from ..meta_connect import graph           # a mesma versão da Graph API do resto do Studio (nunca abaixo da v24)
    return graph()


GRAPH = _graph()
TIKTOK = "https://open.tiktokapis.com/v2"
LINKEDIN = "https://api.linkedin.com/rest"


def _linkedin_headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",           # a versão da API é posta por li_rest()
        "X-Restli-Protocol-Version": "2.0.0",
    }


class NotConfigured(RuntimeError):
    pass


def _need(acc: Account, *keys: str) -> list[str]:
    values = [acc.secret(k) for k in keys]
    if not all(values):
        missing = [acc.credentials.get(k, k) for k, v in zip(keys, values) if not v]
        raise NotConfigured(f"{acc.id}: faltam credenciais ({', '.join(missing)}) no .env")
    return values  # type: ignore[return-value]


# ---------------------------------------------------------------- Instagram
def fetch_instagram(acc: Account, limit: int = 50) -> dict:
    token, user_id = _need(acc, "access_token_env", "user_id_env")
    profile = request("GET", f"{GRAPH}/{user_id}", params={
        "fields": "followers_count,media_count,username", "access_token": token}).json()
    media = request("GET", f"{GRAPH}/{user_id}/media", params={
        "fields": "id,caption,media_type,media_product_type,timestamp,like_count,comments_count,permalink",
        "limit": limit, "access_token": token}).json().get("data", [])
    posts = []
    for m in media:
        insights = {}
        try:
            data = request("GET", f"{GRAPH}/{m['id']}/insights", params={
                "metric": "views,reach,saved,shares", "access_token": token}).json()["data"]
            insights = {d["name"]: d["values"][0]["value"] for d in data}
        except (ApiError, KeyError, IndexError):
            pass  # publicações antigas ou tipos sem insights
        fmt = {"REELS": "reel", "CAROUSEL_ALBUM": "carousel"}.get(
            m.get("media_product_type") if m.get("media_product_type") == "REELS" else m.get("media_type"), "image")
        posts.append({
            "remote_id": m["id"], "published_at": m["timestamp"], "format": fmt,
            "caption": m.get("caption", ""), "views": insights.get("views", 0),
            "reach": insights.get("reach", 0), "likes": m.get("like_count", 0),
            "comments": m.get("comments_count", 0), "shares": insights.get("shares", 0),
            "saves": insights.get("saved", 0),
        })
    return {"followers": profile.get("followers_count"), "posts": posts}


# ---------------------------------------------------------------- TikTok
TIKTOK_RELINK = "Volte a ligar o TikTok em ⚙ Contas para dar as novas autorizações de métricas."
TIKTOK_VIDEO_FIELDS = ("id,title,video_description,create_time,view_count,like_count,comment_count,share_count,"
                       "duration,cover_image_url")


def _tiktok_scope_error(exc: Exception) -> bool:
    t = str(exc).lower()
    return "scope_not_authorized" in t or "scope not authorized" in t or "access_token_invalid" in t and "scope" in t


def fetch_tiktok(acc: Account, limit: int = 60) -> dict:
    """TikTok Display API v2: seguidores (user.info.stats) e os vídeos dos últimos 12 meses (video.list), até ~60,
    paginados com cursor/has_more."""
    from ..tiktok_connect import ensure_fresh, missing_metric_scopes
    _need(acc, "access_token_env")
    missing = missing_metric_scopes(acc.id)
    if missing:
        raise NotConfigured(f"faltam as autorizações {', '.join(missing)}. {TIKTOK_RELINK}")
    try:
        token = ensure_fresh(acc)
    except Exception as exc:  # noqa: BLE001
        raise NotConfigured(f"o token do TikTok não renovou ({str(exc)[:120]}). Volte a ligar a conta em ⚙ Contas.")
    headers = {"Authorization": f"Bearer {token}"}
    try:
        user = request("GET", f"{TIKTOK}/user/info/", headers=headers, params={
            "fields": "follower_count,following_count,likes_count,video_count,display_name"}).json()
    except ApiError as exc:
        if _tiktok_scope_error(exc):
            raise NotConfigured(TIKTOK_RELINK) from exc
        raise
    if (user.get("error") or {}).get("code") not in (None, "", "ok"):
        if "scope" in str(user["error"].get("code")):
            raise NotConfigured(TIKTOK_RELINK)
        raise ApiError(f"TikTok: {user['error']}")
    cutoff = datetime.now(timezone.utc).timestamp() - 365 * 86400
    videos, cursor = [], None
    while len(videos) < limit:
        body = {"max_count": 20, **({"cursor": cursor} if cursor else {})}
        try:
            data = request("POST", f"{TIKTOK}/video/list/", headers=headers,
                           params={"fields": TIKTOK_VIDEO_FIELDS}, json=body).json()
        except ApiError as exc:
            if _tiktok_scope_error(exc):
                raise NotConfigured(TIKTOK_RELINK) from exc
            raise
        d = data.get("data") or {}
        page = d.get("videos") or []
        videos += page
        if not d.get("has_more") or not page or min(int(v.get("create_time") or 0) for v in page) < cutoff:
            break
        cursor = d.get("cursor")
        if not cursor:
            break
    posts = [{
        "remote_id": str(v["id"]),
        "published_at": datetime.fromtimestamp(int(v.get("create_time") or 0), tz=timezone.utc).isoformat(),
        "format": "video", "caption": v.get("video_description") or v.get("title", ""),
        "views": v.get("view_count", 0) or 0, "reach": v.get("view_count", 0) or 0,
        "likes": v.get("like_count", 0) or 0, "comments": v.get("comment_count", 0) or 0,
        "shares": v.get("share_count", 0) or 0, "saves": 0,
    } for v in videos[:limit] if int(v.get("create_time") or 0) >= cutoff]
    return {"followers": ((user.get("data") or {}).get("user") or {}).get("follower_count"), "posts": posts}


# ---------------------------------------------------------------- Facebook (Páginas)
FB_PERMISSION_HELP = ("falta a permissão {perm} na ligação da Página (app da Meta). Peça ao David para a confirmar: "
                      "a app tem de ter pages_read_engagement e read_insights aprovadas e a Página voltar a ser ligada.")


def _fb_permission_error(exc: Exception) -> str | None:
    t = str(exc)
    if "pages_read_engagement" in t:
        return "pages_read_engagement"
    if "read_insights" in t:
        return "read_insights"
    if "(#10)" in t or "(#200)" in t or '"code":10,' in t or '"code":200,' in t or "permission" in t.lower():
        return "pages_read_engagement / read_insights"
    return None


FB_RELINK_INSIGHTS = "Volte a ligar o Facebook em Contas para dar a permissão read_insights"


def _fb_insights(post_id: str, token: str) -> dict:
    """{métrica: valor}; «_perm»: True se a Meta recusou por falta de permissão (read_insights)."""
    out = {}
    # Meta (v24/v25): as métricas de impressões foram descontinuadas; o alcance passou a «quem viu» =
    # post_total_media_view_unique e as visualizações a post_media_view. As antigas ficam como último recurso.
    # (diagnóstico de 02/12/2026 no Graph API Explorer v24/v27: post_impressions*, incl. organic, dão «(#100) not a
    # valid insights metric»; post_total_media_view_unique funciona e vem em 2 linhas: «lifetime» (o valor) e «day» (0))
    for metric in ("post_total_media_view_unique", "post_media_view", "post_clicks", "post_video_views"):
        try:                                         # uma a uma: uma métrica inválida faz falhar o pedido todo
            data = request("GET", f"{GRAPH}/{post_id}/insights", retries=1,
                           params={"metric": metric, "period": "lifetime", "access_token": token}).json().get("data", [])
            rows = [d for d in data if d.get("period") == "lifetime"] or [d for d in data if not d.get("period")] or data
            for d in rows[:1]:
                out[d["name"]] = (d.get("values") or [{}])[0].get("value", 0) or 0
        except ApiError as exc:
            if _fb_permission_error(exc):
                out["_perm"] = True
            continue
        except (KeyError, IndexError, ValueError):
            continue
    return out


def _fb_video(post_id: str, token: str) -> dict:
    """Vídeos/reels: /video_insights do vídeo → {views, reach} (o que a Meta der; o resto fica 0)."""
    out = {"views": 0, "reach": 0}
    try:
        att = request("GET", f"{GRAPH}/{post_id}", retries=1, params={
            "fields": "attachments{media_type,target}", "access_token": token}).json()
        vid = next((a.get("target", {}).get("id") for a in (att.get("attachments") or {}).get("data", [])
                    if "video" in str(a.get("media_type", "")).lower()), None)
    except (ApiError, ValueError, TypeError):
        return out
    if not vid:
        return out
    for metric, key in (("blue_reels_play_count", "views"), ("total_video_views", "views")):
        if out[key]:
            continue
        try:
            data = request("GET", f"{GRAPH}/{vid}/video_insights", retries=1, params={
                "metric": metric, "access_token": token}).json().get("data", [])
            out[key] = int(((data[0].get("values") or [{}])[0].get("value")) or 0) if data else 0
        except (ApiError, KeyError, IndexError, ValueError, TypeError):
            continue
    return out


def _fb_video_views(post_id: str, token: str) -> int:
    try:
        att = request("GET", f"{GRAPH}/{post_id}", retries=1, params={
            "fields": "attachments{media_type,target}", "access_token": token}).json()
        vid = next((a.get("target", {}).get("id") for a in (att.get("attachments") or {}).get("data", [])
                    if "video" in str(a.get("media_type", "")).lower()), None)
        if not vid:
            return 0
        data = request("GET", f"{GRAPH}/{vid}/video_insights", retries=1, params={
            "metric": "total_video_views", "access_token": token}).json().get("data", [])
        return int(((data[0].get("values") or [{}])[0].get("value")) or 0) if data else 0
    except (ApiError, KeyError, IndexError, ValueError, TypeError):
        return 0


def fetch_facebook_page(acc: Account, limit: int = 50) -> dict:
    """Página de Facebook: seguidores e as publicações recentes (reações, comentários, partilhas; alcance, cliques e
    visualizações quando a Meta os dá)."""
    token, page_id = _need(acc, "access_token_env", "page_id_env")
    try:
        page = request("GET", f"{GRAPH}/{page_id}", params={
            "fields": "followers_count,fan_count,name", "access_token": token}).json()
        items = request("GET", f"{GRAPH}/{page_id}/published_posts", params={
            "fields": "id,message,created_time,permalink_url,status_type,shares,"
                      "comments.summary(true).limit(0),reactions.summary(true).limit(0)",
            "limit": limit, "access_token": token}).json().get("data", [])
    except ApiError as exc:
        perm = _fb_permission_error(exc)
        if perm:
            raise NotConfigured(FB_PERMISSION_HELP.format(perm=perm)) from exc
        raise
    posts, perm_missing = [], False
    for p in items:
        st = str(p.get("status_type") or "")
        link = str(p.get("permalink_url") or "")
        fmt = "reel" if "/reel" in link else "video" if "video" in st else "image" if "photo" in st else "text"
        ins = _fb_insights(p["id"], token)
        perm_missing = perm_missing or bool(ins.get("_perm"))
        reach = ins.get("post_total_media_view_unique") or 0
        views = ins.get("post_media_view") or ins.get("post_video_views") or 0
        if fmt in ("video", "reel") and (not views or not reach):
            v = _fb_video(p["id"], token)
            views, reach = views or v["views"], reach or v["reach"]
        posts.append({
            "remote_id": p["id"], "published_at": p.get("created_time", ""), "format": fmt,
            "caption": p.get("message", "") or "", "views": views or reach, "reach": reach,
            "likes": ((p.get("reactions") or {}).get("summary") or {}).get("total_count", 0) or 0,
            "comments": ((p.get("comments") or {}).get("summary") or {}).get("total_count", 0) or 0,
            "shares": (p.get("shares") or {}).get("count", 0) or 0, "saves": 0,
        })
    out = {"followers": _fb_followers(page_id, token, page), "posts": posts}
    if perm_missing and not any(x["reach"] for x in posts):
        out["note"] = FB_RELINK_INSIGHTS          # reações/comentários/partilhas lidos; alcance e visualizações não
    elif posts and not any(x["reach"] for x in posts):
        out["note"] = "alcance n/d (Meta): a Meta não devolveu o alcance destas publicações"
    return out


def _fb_followers(page_id: str, token: str, page: dict) -> int | None:
    """followers_count; se vier vazio, fan_count; por fim as estatísticas da Página (page_follows / page_fans)."""
    vals = [int(page[k]) for k in ("followers_count", "fan_count") if page.get(k) is not None]
    if vals:                                          # 0 é um valor válido (a Página pode não ter seguidores)
        return max(vals)
    for metric in ("page_follows", "page_fans"):
        try:
            data = request("GET", f"{GRAPH}/{page_id}/insights", retries=1, params={
                "metric": metric, "period": "day", "access_token": token}).json().get("data", [])
            vals = (data[0].get("values") or []) if data else []
            if vals and vals[-1].get("value") is not None:
                return int(vals[-1]["value"])
        except (ApiError, KeyError, IndexError, ValueError, TypeError):
            continue
    return None


# ---------------------------------------------------------------- LinkedIn
def fetch_linkedin(acc: Account, limit: int = 100) -> dict:      # 100 = máximo por página da Posts API
    token, author = _need(acc, "access_token_env", "author_urn_env")
    if acc.platform == "linkedin_member":
        # ler os posts/estatísticas de um perfil pessoal exige r_member_social, que o LinkedIn só dá a parceiros
        raise NotConfigured("métricas do perfil pessoal do LinkedIn precisam da autorização r_member_social, que o "
                            "LinkedIn só dá a parceiros aprovados. Veja-as no LinkedIn ou importe o CSV.")
    headers = _linkedin_headers(token)
    posts_resp = li_rest("GET", f"{LINKEDIN}/posts", headers=headers,
                         params={"q": "author", "author": author, "count": limit}).json()
    posts = []
    stats_by_share: dict = {}
    followers = None
    if acc.platform == "linkedin_org":
        try:
            stats = li_rest("GET", f"{LINKEDIN}/organizationalEntityShareStatistics", headers=headers,
                            params={"q": "organizationalEntity", "organizationalEntity": author}).json()
            for el in stats.get("elements", []):
                key = el.get("share") or el.get("ugcPost")
                if key:
                    stats_by_share[key] = el.get("totalShareStatistics", {})
        except ApiError:
            pass
        from ..linkedin_connect import followers as li_followers   # o mesmo valor da pré-visualização (1.517)
        followers = li_followers(acc)
    for p in posts_resp.get("elements", []):
        s = stats_by_share.get(p["id"], {})
        content = p.get("content") or {}
        fmt = "video" if "media" in content and "video" in str(content).lower() else (
            "image" if content else "text")
        posts.append({
            "remote_id": p["id"],
            "published_at": datetime.fromtimestamp(p.get("publishedAt", p.get("createdAt", 0)) / 1000,
                                                   tz=timezone.utc).isoformat(),
            "format": fmt, "caption": p.get("commentary", ""),
            "views": s.get("impressionCount", 0), "reach": s.get("uniqueImpressionsCount", 0),
            "likes": s.get("likeCount", 0), "comments": s.get("commentCount", 0),
            "shares": s.get("shareCount", 0), "saves": 0,
        })
    return {"followers": followers, "posts": posts}


# ---------------------------------------------------------------- YouTube
def fetch_youtube(acc: Account, limit: int = 50) -> dict:
    """Subscritores e estatísticas dos vídeos recentes do canal (Data API: 3 unidades da quota por leitura).
    Partilhas e minutos vistos vêm da YouTube Analytics API (se não der, ficam a 0)."""
    from ..youtube_connect import ANALYTICS, API, headers
    _need(acc, "refresh_token_env", "channel_id_env")
    h = headers(acc)
    ch = request("GET", f"{API}/channels", headers=h, params={"part": "statistics,contentDetails", "mine": "true"}).json()
    item = (ch.get("items") or [{}])[0]
    uploads = ((item.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
    ids = []
    if uploads:
        pl = request("GET", f"{API}/playlistItems", headers=h, params={
            "part": "contentDetails", "playlistId": uploads, "maxResults": min(limit, 50)}).json()
        ids = [i["contentDetails"]["videoId"] for i in pl.get("items", [])]
    vids = request("GET", f"{API}/videos", headers=h, params={
        "part": "snippet,statistics,contentDetails", "id": ",".join(ids)}).json().get("items", []) if ids else []
    shares: dict = {}
    try:
        rep = request("GET", ANALYTICS, headers=h, retries=1, params={
            "ids": "channel==MINE", "startDate": "2020-01-01", "endDate": datetime.now().strftime("%Y-%m-%d"),
            "metrics": "shares", "dimensions": "video", "filters": "video==" + ",".join(ids[:50]),
            "maxResults": 50}).json() if ids else {}
        shares = {r[0]: r[1] for r in rep.get("rows", [])}
    except Exception:  # noqa: BLE001
        pass
    posts = []
    for v in vids:
        st, sn = v.get("statistics") or {}, v.get("snippet") or {}
        views = int(st.get("viewCount", 0) or 0)
        dur = (v.get("contentDetails") or {}).get("duration", "")
        posts.append({"remote_id": v["id"], "published_at": sn.get("publishedAt", ""),
                      "format": "reel" if dur and "H" not in dur and ("M" not in dur or dur.startswith("PT1M")
                                                                     or dur.startswith("PT2M")) else "video",
                      "caption": sn.get("title", ""), "views": views, "reach": views,
                      "likes": int(st.get("likeCount", 0) or 0), "comments": int(st.get("commentCount", 0) or 0),
                      "shares": int(shares.get(v["id"], 0) or 0), "saves": 0})
    return {"followers": int((item.get("statistics") or {}).get("subscriberCount", 0) or 0), "posts": posts}


FETCHERS = {
    "youtube": fetch_youtube,
    "instagram": fetch_instagram,
    "tiktok": fetch_tiktok,
    "facebook_page": fetch_facebook_page,
    "linkedin_member": fetch_linkedin,
    "linkedin_org": fetch_linkedin,
}


def fetch(acc: Account) -> dict:
    fn = FETCHERS.get(acc.platform)
    if not fn:
        raise NotConfigured(f"{acc.id}: {acc.platform} não tem API de métricas — usa `carretos import-csv`.")
    return fn(acc)


# ---------------------------------------------------------------- CSV
CSV_ALIASES = {
    "remote_id": ["remote_id", "id", "post id", "post_id", "url", "link"],
    "published_at": ["published_at", "date", "data", "publish time", "created", "hora de publicação"],
    "caption": ["caption", "description", "descrição", "legenda", "title", "texto"],
    "format": ["format", "type", "tipo", "post type"],
    "views": ["views", "visualizações", "impressions", "impressões", "plays", "reproduções"],
    "reach": ["reach", "alcance", "unique impressions"],
    "likes": ["likes", "gostos", "reactions", "reações", "gosto"],
    "comments": ["comments", "comentários"],
    "shares": ["shares", "partilhas", "reposts"],
    "saves": ["saves", "guardados", "saved"],
}


def import_csv(path: Path) -> list[dict]:
    """Importa um CSV exportado de qualquer plataforma (Meta Business Suite, LinkedIn, TikTok Studio)."""
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        return []
    lower = {h.lower().strip(): h for h in rows[0]}
    mapping = {}
    for field, aliases in CSV_ALIASES.items():
        for alias in aliases:
            if alias in lower:
                mapping[field] = lower[alias]
                break
    out = []
    for i, r in enumerate(rows):
        item = {}
        for field, col in mapping.items():
            val = (r.get(col) or "").strip()
            if field in ("views", "reach", "likes", "comments", "shares", "saves"):
                digits = re.sub(r"[^\d]", "", val.split(".")[0] if re.fullmatch(r"\d+\.0+", val) else val)
                val = int(digits) if digits else 0
            item[field] = val
        item.setdefault("remote_id", f"csv-{path.stem}-{i}")
        item.setdefault("format", "video")
        out.append(item)
    return out
