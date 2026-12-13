"""Comentários do canal de YouTube da Carretos Group: o Studio vai buscá-los de tempos a tempos (o YouTube não avisa
por webhook) e trata-os como os das outras redes (mesmas regras: «Responder sozinho ao simples», aprovação, avisos
no Telegram). Quota: commentThreads.list gasta 1 unidade por pedido (a quota diária grátis é 10 000)."""
from __future__ import annotations

import json
import os
import time

from . import config as _cfg
from .config import Account, accounts
from .db import now


def interval_minutes() -> int:
    try:
        return max(5, int(os.environ.get("YT_COMMENTS_MINUTES", "15")))
    except ValueError:
        return 15


def youtube_accounts() -> list[Account]:
    return [a for a in accounts().values() if a.platform == "youtube" and a.has_credentials]


def _state_path():
    return _cfg.DATA_DIR / "youtube_comentarios.json"


def _state() -> dict:
    try:
        return json.loads(_state_path().read_text(encoding="utf-8")) if _state_path().exists() else {}
    except (OSError, ValueError):
        return {}


def poll(force: bool = False) -> list[str]:
    """Lê os comentários novos (e respostas) dos vídeos do canal. Na 1.ª leitura só conta daqui para a frente."""
    from .http import request
    from .inbox import receive_items
    from .youtube_connect import API, headers
    st = _state()
    if not force and time.time() - st.get("last_poll", 0) < interval_minutes() * 60:
        return []
    st["last_poll"] = time.time()
    lines = []
    for acc in youtube_accounts():
        channel_id = acc.secret("channel_id_env")
        since = st.setdefault("since", {}).setdefault(acc.id, now())
        try:
            data = request("GET", f"{API}/commentThreads", retries=1, headers=headers(acc), params={
                "part": "snippet,replies", "allThreadsRelatedToChannelId": channel_id, "order": "time",
                "maxResults": 50, "textFormat": "plainText"}).json().get("items", [])
        except Exception as exc:  # noqa: BLE001
            from .redact import redact
            lines.append(f"YouTube comentários {acc.name}: erro — {redact(str(exc))[:300]}")
            st.setdefault("accounts", {})[acc.id] = {"at": time.time(), "ok": False, "msg": redact(str(exc))[:200]}
            continue
        items = []
        for th in data:
            top = (th.get("snippet") or {}).get("topLevelComment") or {}
            video = (th.get("snippet") or {}).get("videoId", "")
            comments = [top] + list(((th.get("replies") or {}).get("comments")) or [])
            for c in comments:
                sn = c.get("snippet") or {}
                author_ch = ((sn.get("authorChannelId") or {}).get("value")) or ""
                when = (sn.get("publishedAt") or "")[:19]
                if not c.get("id") or author_ch == channel_id or (when and when < since[:19]):
                    continue                                   # as nossas respostas e os antigos não contam
                items.append({"account_id": acc.id, "network": "youtube", "kind": "comment",
                              "external_id": c["id"], "author_id": author_ch,
                              "author": sn.get("authorDisplayName", ""), "text": sn.get("textOriginal")
                              or sn.get("textDisplay", ""), "context": f"{video}|{top.get('id', c['id'])}",
                              "own": channel_id})
        new = receive_items(items, background=False)
        st.setdefault("accounts", {})[acc.id] = {"at": time.time(), "ok": True, "msg": f"{len(new)} novo(s)"}
        lines.append(f"YouTube comentários {acc.name}: {len(data)} conversas lidas, {len(new)} comentário(s) novo(s)")
    _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _state_path().write_text(json.dumps(st), encoding="utf-8")
    return lines


# ------------------------------------------------------------------ usado pelo inbox (enviar, verificar, apagar)
def _ids(row) -> tuple[str, str]:
    video, _, parent = (row["context"] or "").partition("|")
    return video, parent or row["external_id"]


def reply(acc: Account, row, text: str) -> str:
    from .http import request
    from .youtube_connect import API, headers
    _, parent = _ids(row)
    r = request("POST", f"{API}/comments", params={"part": "snippet"}, headers=headers(acc),
                json={"snippet": {"parentId": parent, "textOriginal": text}}).json()
    return str(r.get("id") or "")


def comment_exists(acc: Account, row) -> bool | None:
    from .http import request
    from .youtube_connect import API, headers
    try:
        items = request("GET", f"{API}/comments", retries=1, headers=headers(acc),
                        params={"part": "id", "id": row["external_id"]}).json().get("items", [])
        return bool(items)
    except Exception:  # noqa: BLE001
        return None


def answered_elsewhere(acc: Account, row) -> str | None:
    """O canal já respondeu a este comentário fora do Studio? Texto da resposta, ou None."""
    from .http import request
    from .youtube_connect import API, headers
    _, parent = _ids(row)
    try:
        items = request("GET", f"{API}/comments", retries=1, headers=headers(acc), params={
            "part": "snippet", "parentId": parent, "maxResults": 50, "textFormat": "plainText"}).json().get("items", [])
    except Exception:  # noqa: BLE001
        return None
    mine = acc.secret("channel_id_env")
    for c in items:
        sn = c.get("snippet") or {}
        if ((sn.get("authorChannelId") or {}).get("value")) == mine and (sn.get("publishedAt") or "") >= \
                (row["created_at"] or "")[:19]:
            return sn.get("textOriginal") or sn.get("textDisplay") or ""
    return None


def delete(acc: Account, reply_id: str) -> None:
    from .http import request
    from .youtube_connect import API, headers
    request("DELETE", f"{API}/comments", params={"id": reply_id}, headers=headers(acc))


def video_text(acc: Account, row) -> str:
    from .http import request
    from .youtube_connect import API, headers
    video, _ = _ids(row)
    try:
        items = request("GET", f"{API}/videos", retries=0, headers=headers(acc),
                        params={"part": "snippet", "id": video}).json().get("items", [])
        sn = (items[0].get("snippet") or {}) if items else {}
        return f"{sn.get('title', '')}\n{sn.get('description', '')}"[:800]
    except Exception:  # noqa: BLE001
        return ""


def view_link(row) -> str:
    video, _ = _ids(row)
    return f"https://www.youtube.com/watch?v={video}&lc={row['external_id']}"


def status(acc) -> dict:
    """Estado dos comentários do YouTube desta conta (para /mensagens): ligada? e última leitura."""
    from datetime import datetime
    acc_id = getattr(acc, "id", acc)
    st = _state()
    last = st.get("accounts", {}).get(acc_id) or {}
    at = last.get("at") or (st.get("last_poll") if acc_id in st.get("since", {}) else None)
    when = datetime.fromtimestamp(at).astimezone().strftime("%d/%m/%Y %H:%M") if at else ""
    linked = any(a.id == acc_id for a in youtube_accounts())
    if not linked:
        text = "canal por ligar (Contas → YouTube)"
    elif not when:
        text = f"ligado; ainda sem leitura (lê de {interval_minutes()} em {interval_minutes()} min)"
    elif last and not last.get("ok"):
        text = f"ligado; última leitura {when} com ERRO: {last.get('msg', '')}"
    else:
        text = f"ligado (API do YouTube); última leitura {when}" + (f" ({last['msg']})" if last.get("msg") else "")
    return {"linked": linked, "last_read": when, "ok": last.get("ok"), "text": text}
