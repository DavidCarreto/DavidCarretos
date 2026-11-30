"""Ligar o canal de YouTube da Carretos Group (dashboard → Contas → "Ligar o YouTube").

Projeto Google Cloud PRÓPRIO do Carretos Studio: «carretos-studio-youtube» (nunca o «carretos-reviews» do sistema de
avaliações nem outro projeto existente). APIs: YouTube Data API v3 (vídeos e comentários) e YouTube Analytics API.
Chaves em ⚙ Configurar: YT_CLIENT_ID e YT_CLIENT_SECRET. Guia e prompt do Chrome: docs/YOUTUBE.md.

- O "refresh token" fica no .env (YT_CARRETOSGROUP_REFRESH_TOKEN); o token de acesso (1 h) renova-se sozinho e fica
  só em memória.
- Enquanto a Google não auditar a app, os vídeos enviados pela API ficam PRIVADOS (regra da Google): o Studio avisa no
  Telegram para os tornar públicos no YouTube Studio. Depois da auditoria: ⚙ → YT_PUBLICO = sim.
"""
from __future__ import annotations

import os
import time
from datetime import datetime
from urllib.parse import urlencode

from .config import Account, save_account_override
from . import http as _http

AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
REVOKE = "https://oauth2.googleapis.com/revoke"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"
ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",          # publicar vídeos e Shorts
    "https://www.googleapis.com/auth/youtube.force-ssl",       # ler e responder a comentários (e apagar as respostas)
    "https://www.googleapis.com/auth/yt-analytics.readonly",   # estatísticas do canal
]
_CACHE: dict[str, tuple[str, float]] = {}          # conta → (token de acesso, expira em)


def configured() -> bool:
    return bool(os.environ.get("YT_CLIENT_ID") and os.environ.get("YT_CLIENT_SECRET"))


def public_uploads() -> bool:
    """Depois da auditoria da Google (⚙ YT_PUBLICO = sim) os vídeos saem públicos; antes, privados."""
    return os.environ.get("YT_PUBLICO", "").strip().lower() in ("sim", "s", "yes", "1", "true")


def login_url(redirect_uri: str, state: str, english: bool = False, hint: str = "") -> str:
    """english: ecrã da Google em inglês (vídeo da verificação); hint: conta Google já escolhida (sem a lista de
    contas, para não aparecerem emails de outras pessoas na gravação)."""
    q = {"client_id": os.environ["YT_CLIENT_ID"], "redirect_uri": redirect_uri, "response_type": "code",
         "scope": " ".join(SCOPES), "access_type": "offline", "prompt": "consent", "include_granted_scopes": "true",
         "state": state}
    if english:
        q["hl"] = "en"
    if hint:
        q["login_hint"] = hint
    return AUTH + "?" + urlencode(q)


def _token(data: dict) -> dict:
    r = _http.request("POST", TOKEN, data={"client_id": os.environ["YT_CLIENT_ID"],
                                     "client_secret": os.environ["YT_CLIENT_SECRET"], **data}).json()
    if r.get("error") or not r.get("access_token"):
        raise RuntimeError(f"A Google recusou: {r.get('error_description') or r.get('error') or r}")
    return r


def exchange(code: str, redirect_uri: str) -> dict:
    return _token({"code": code, "grant_type": "authorization_code", "redirect_uri": redirect_uri})


def channel(token: str) -> dict:
    items = _http.request("GET", f"{API}/channels", params={"part": "snippet,statistics", "mine": "true"},
                    headers={"Authorization": f"Bearer {token}"}).json().get("items", [])
    if not items:
        raise RuntimeError("esta conta Google não tem canal de YouTube (escolha a conta/canal da Carretos Group)")
    return items[0]


def link(acc: Account, tok: dict) -> dict[str, str]:
    """Liga o canal com o resultado da autorização. Devolve as variáveis a guardar no .env."""
    if not tok.get("refresh_token"):
        raise RuntimeError("a Google não devolveu o refresh token: volte a carregar em «Ligar o YouTube»")
    ch = channel(tok["access_token"])
    sn = ch.get("snippet") or {}
    granted = set((tok.get("scope") or "").split())
    missing = [s.rsplit("/", 1)[-1] for s in SCOPES if granted and s not in granted]
    save_account_override(acc.id, status="ligada", handle=(sn.get("customUrl") or "").lstrip("@") or acc.handle,
                          meta_name=sn.get("title") or "", linked_at=datetime.now().isoformat(timespec="minutes"),
                          yt_missing_scopes=",".join(missing) or None)
    _CACHE[acc.id] = (tok["access_token"], time.time() + int(tok.get("expires_in", 3600)) - 120)
    return {acc.credentials["refresh_token_env"]: tok["refresh_token"], acc.credentials["channel_id_env"]: ch["id"]}


def access_token(acc: Account) -> str:
    """Token válido (renova com o refresh token; dura ~1 h)."""
    tok, exp = _CACHE.get(acc.id, ("", 0.0))
    if tok and exp > time.time():
        return tok
    refresh = acc.secret("refresh_token_env")
    if not refresh:
        raise RuntimeError(f"{acc.name}: por ligar (Contas → Ligar o YouTube)")
    r = _token({"grant_type": "refresh_token", "refresh_token": refresh})
    _CACHE[acc.id] = (r["access_token"], time.time() + int(r.get("expires_in", 3600)) - 120)
    return r["access_token"]


def headers(acc: Account) -> dict:
    return {"Authorization": f"Bearer {access_token(acc)}"}


def test(acc: Account) -> tuple[bool, str]:
    try:
        ch = channel(access_token(acc))
        subs = (ch.get("statistics") or {}).get("subscriberCount")
        note = "" if public_uploads() else " (até à auditoria da Google, os vídeos ficam privados)"
        return True, f"YouTube «{(ch.get('snippet') or {}).get('title', '?')}» ✓ · {subs or '?'} subscritores{note}"
    except Exception as exc:  # noqa: BLE001
        return False, f"a ligação falhou: {exc}"


def unlink(acc: Account) -> dict[str, str]:
    refresh = acc.secret("refresh_token_env")
    if refresh:
        try:
            _http.request("POST", REVOKE, data={"token": refresh}, retries=0)
        except Exception:  # noqa: BLE001
            pass
    _CACHE.pop(acc.id, None)
    save_account_override(acc.id, status="desligada", linked_at=None, meta_name=None, yt_missing_scopes=None)
    return {env: "" for env in acc.credentials.values()}


def delete_video(acc: Account, video_id: str) -> None:
    """Apaga um vídeo do canal (usado só para o Short de TESTE)."""
    _http.request("DELETE", f"{API}/videos", params={"id": video_id}, headers=headers(acc))


TEST_TITLE = "[TESTE] Carretos Studio"


def test_videos(acc: Account) -> list[str]:
    """Ids dos Shorts de TESTE do Studio no canal (título «[TESTE] Carretos Studio» e privados). Só estes se apagam."""
    h = headers(acc)
    ch = _http.request("GET", f"{API}/channels", headers=h, params={"part": "contentDetails", "mine": "true"}).json()
    uploads = (((ch.get("items") or [{}])[0].get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
    if not uploads:
        return []
    items = _http.request("GET", f"{API}/playlistItems", headers=h, params={
        "part": "contentDetails", "playlistId": uploads, "maxResults": 50}).json().get("items", [])
    ids = [i["contentDetails"]["videoId"] for i in items]
    if not ids:
        return []
    vids = _http.request("GET", f"{API}/videos", headers=h, params={"part": "snippet,status", "id": ",".join(ids)}
                         ).json().get("items", [])
    return [v["id"] for v in vids if (v.get("snippet") or {}).get("title", "").startswith(TEST_TITLE)
            and (v.get("status") or {}).get("privacyStatus") in ("private", "unlisted")]


def video_status(acc: Account, video_id: str) -> dict:
    """Estado do vídeo no YouTube (privacyStatus, uploadStatus, motivo de rejeição/bloqueio)."""
    items = _http.request("GET", f"{API}/videos", headers=headers(acc),
                          params={"part": "status", "id": video_id}).json().get("items", [])
    return (items[0].get("status") or {}) if items else {}
