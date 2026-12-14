"""Comentários das contas TikTok da empresa (Carretos Group e Carreto Clips) pela TikTok API for Business.

É uma app À PARTE da app TikTok dos rascunhos (tiktok_connect.py, Content Posting API): outra app, outras chaves
(⚙ Configurar: TTB_APP_ID e TTB_APP_SECRET) e outra autorização por conta (Contas → «Ligar os comentários»).
Guia para o David: docs/TIKTOK_COMENTARIOS.md.

- A TikTok não avisa por webhook: o Studio vai buscar os comentários dos vídeos recentes de tempos a tempos e trata-os
  como os das outras redes (mesmas regras: «Responder sozinho ao simples», aprovação, avisos no Telegram).
- Só as contas da marca/empresa (contas Business). A conta pessoal (tt_davidcarreto) NUNCA passa por aqui.
- Mensagens privadas: a TikTok não as dá pela API na UE (ver DM_NOTE).
- O «refresh token» e o business_id ficam no .env (TTB_<CONTA>_REFRESH_TOKEN / TTB_<CONTA>_BUSINESS_ID); o token de
  acesso fica só em memória e renova-se sozinho.
- Os nomes exatos de alguns campos das respostas da TikTok estão por confirmar no portal: o código aceita as variantes
  conhecidas (ex.: data.access_token ou access_token no topo).
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta
from urllib.parse import urlencode

from . import http as _http

API = "https://business-api.tiktok.com/open_api/v1.3"
AUTH = "https://www.tiktok.com/v2/auth/authorize"       # autorização das contas (account holder); ⚙ TTB_AUTH_URL troca-a
SCOPES = ("user.info.basic,user.info.username,user.info.stats,user.info.profile,user.account.type,user.insights,"
          "comment.list,comment.list.manage,video.list,video.insights")   # os que o portal da app mostra
TOKEN = f"{API}/tt_user/oauth2/token/"
REFRESH = f"{API}/tt_user/oauth2/refresh_token/"
ALLOWED = ("tt_carretosgroup", "tt_carretoclips")        # só as contas da empresa/marca; nunca a pessoal
CALLBACK_PATH = "/contas/tiktok-business/callback"
LIGAR_PATH = "/contas/tiktok-business/ligar"
DAYS = 14                                                # (antigo) já não limita: ver videos()
MAX_VIDEOS = 20                                          # os 20 vídeos mais recentes, sejam de quando forem
COMMENT_PAGES = 2                                        # até 2 páginas de 30 comentários por vídeo (mais recentes)
LATE_HOURS = 2                                           # comentário lido com mais atraso do que isto: só aprovação
FIRST_READ_HOURS = 24                                    # 1.ª leitura sem data de ligação: conta as últimas 24 h

DM_NOTE = ("As mensagens privadas do TikTok não se podem ler nem responder pelo Carretos Studio: a TikTok não "
           "disponibiliza a API de mensagens (Business Messaging API) às contas da União Europeia. As mensagens "
           "privadas respondem-se na app TikTok. A mensagem automática de boas-vindas também tem de ser ligada pelo "
           "David na app TikTok (Perfil → ☰ → Ferramentas de negócio → Mensagens automáticas).")

_CACHE: dict[str, tuple[str, float]] = {}                # conta → (token de acesso, expira em)


# ------------------------------------------------------------------ configuração
def _acc_id(acc) -> str:
    return str(getattr(acc, "id", acc) or "")


def allowed(acc) -> bool:
    return _acc_id(acc) in ALLOWED


def env_names(acc_id) -> dict[str, str]:
    """Nomes das variáveis da conta: tt_carretosgroup → TTB_TT_CARRETOSGROUP_REFRESH_TOKEN / _BUSINESS_ID."""
    key = "".join(c if c.isalnum() else "_" for c in _acc_id(acc_id).upper())
    return {"refresh_token": f"TTB_{key}_REFRESH_TOKEN", "business_id": f"TTB_{key}_BUSINESS_ID",
            "linked_at": f"TTB_{key}_LINKED_AT"}


def configured() -> bool:
    return bool(os.environ.get("TTB_APP_ID") and os.environ.get("TTB_APP_SECRET"))


def linked(acc) -> bool:
    if not allowed(acc):
        return False
    names = env_names(acc)
    return bool(os.environ.get(names["refresh_token"]) and os.environ.get(names["business_id"]))


def business_id(acc) -> str:
    return os.environ.get(env_names(acc)["business_id"], "")


def _refuse(acc) -> None:
    if not allowed(acc):
        raise ValueError(f"{_acc_id(acc) or '?'}: os comentários pela TikTok API for Business são só para as contas "
                         "da empresa (Carretos Group e Carreto Clips)")


# ------------------------------------------------------------------ chamadas à API
def _check(r) -> dict:
    """Respostas: {code: 0, message: "OK", data: {...}}; outro code = erro."""
    try:
        body = r.json() if hasattr(r, "json") else r
    except ValueError:
        raise RuntimeError("TikTok (Business): resposta inválida") from None
    body = body or {}
    if str(body.get("code", 0)) != "0":
        raise RuntimeError(f"TikTok (Business) recusou: {body.get('message') or body.get('code')}")
    return body.get("data") if isinstance(body.get("data"), dict) else {}


def _get(acc, path: str, params: dict) -> dict:
    return _check(_http.request("GET", f"{API}{path}", retries=1, params=params,
                                headers={"Access-Token": access_token(acc)}))


def _post(acc, path: str, payload: dict) -> dict:
    return _check(_http.request("POST", f"{API}{path}", json=payload,
                                headers={"Access-Token": access_token(acc), "Content-Type": "application/json"}))


# ------------------------------------------------------------------ autorização (OAuth das contas TikTok)
def login_url(redirect_uri: str, state: str) -> str:
    """Endereço de autorização da conta TikTok (www.tiktok.com/v2/auth/authorize: client_key = TTB_APP_ID, os scopes
    da app, response_type=code). O regresso traz «code», que se troca em /tt_user/oauth2/token/.
    ⚙ TTB_AUTH_URL (opcional) troca o endereço: pode ser só a base ou o URL inteiro copiado do portal; os parâmetros
    que trouxer ficam (ex.: outros scopes), mas o state e o redirect_uri são sempre os deste pedido."""
    from urllib.parse import parse_qsl, urlsplit, urlunsplit
    base = os.environ.get("TTB_AUTH_URL", "").strip() or AUTH
    parts = urlsplit(base)
    q = {"client_key": os.environ["TTB_APP_ID"], "scope": SCOPES, "response_type": "code"}
    q.update(dict(parse_qsl(parts.query, keep_blank_values=True)))
    q.pop("app_id", None)                                 # endereço antigo (portal/auth) usava app_id
    q.update({"state": state, "redirect_uri": redirect_uri})
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(q, safe=",.:/"), ""))


def _token(url: str, data: dict) -> dict:
    """Pede um token. Aceita o token dentro de data{} ou no topo da resposta (confirmar no portal)."""
    body = _http.request("POST", url, json={"client_id": os.environ["TTB_APP_ID"],
                                            "client_secret": os.environ["TTB_APP_SECRET"], **data},
                         headers={"Content-Type": "application/json"}).json() or {}
    if str(body.get("code", 0)) != "0":
        raise RuntimeError(f"TikTok (Business) recusou: {body.get('message') or body.get('code')}")
    tok = body.get("data") if isinstance(body.get("data"), dict) else {}
    tok = {**{k: v for k, v in body.items() if k not in ("data", "code", "message", "request_id")}, **tok}
    if not tok.get("access_token"):
        raise RuntimeError("TikTok (Business) não devolveu o token de acesso")
    return tok


def _remember(acc, tok: dict) -> None:
    _CACHE[_acc_id(acc)] = (tok["access_token"], time.time() + int(tok.get("expires_in") or 86400) - 300)


def exchange(code: str, redirect_uri: str, acc) -> dict[str, str]:
    """Troca o código da autorização pelos tokens. Devolve as variáveis a guardar no .env (refresh token e
    business_id da conta). `acc` = a conta que se está a ligar (vem no `state`)."""
    _refuse(acc)
    tok = _token(TOKEN, {"grant_type": "authorization_code", "auth_code": code, "redirect_uri": redirect_uri})
    bid = str(tok.get("open_id") or tok.get("business_id") or "")
    if not bid:
        raise RuntimeError("TikTok (Business) não devolveu o id da conta (open_id)")
    _remember(acc, tok)
    names = env_names(acc)
    from datetime import datetime
    return {names["refresh_token"]: tok.get("refresh_token", ""), names["business_id"]: bid,
            names["linked_at"]: datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M")}


def access_token(acc) -> str:
    """Token válido (em memória); renova-o com o refresh token quando falta pouco para expirar."""
    _refuse(acc)
    cached = _CACHE.get(_acc_id(acc))
    if cached and cached[1] > time.time():
        return cached[0]
    names = env_names(acc)
    refresh = os.environ.get(names["refresh_token"], "")
    if not refresh:
        raise RuntimeError(f"{_acc_id(acc)}: comentários do TikTok por ligar (Contas → Ligar os comentários)")
    if not configured():
        raise RuntimeError("faltam TTB_APP_ID e TTB_APP_SECRET em ⚙ Configurar")
    tok = _token(REFRESH, {"grant_type": "refresh_token", "refresh_token": refresh})
    new_refresh = tok.get("refresh_token") or refresh
    if new_refresh != refresh:                            # a TikTok pode rodar o refresh token: guardar o novo
        from .envfile import set_env
        set_env({names["refresh_token"]: new_refresh})
    _remember(acc, tok)
    return tok["access_token"]


def account_info(acc) -> dict:
    return _get(acc, "/business/get/", {"business_id": business_id(acc),
                                        "fields": json.dumps(["username", "display_name"])})


def test(acc) -> tuple[bool, str]:
    if not allowed(acc):
        return False, "só as contas TikTok da empresa (Carretos Group e Carreto Clips) usam a API for Business"
    try:
        info = account_info(acc)
        name = info.get("display_name") or info.get("username") or ""
        return True, f"TikTok comentários{f' («{name}»)' if name else ''} ✓"
    except Exception as exc:  # noqa: BLE001
        from .redact import redact
        return False, f"a ligação falhou: {redact(str(exc))[:300]}"


def unlink(acc) -> dict[str, str]:
    _CACHE.pop(_acc_id(acc), None)
    return {env: "" for env in env_names(acc).values()}


# ------------------------------------------------------------------ ler comentários
def _when(v) -> str:
    """create_time vem em segundos (Unix); aceita também texto ISO."""
    if v in (None, ""):
        return ""
    try:
        return datetime.fromtimestamp(int(float(v))).isoformat(timespec="seconds")
    except (TypeError, ValueError, OverflowError, OSError):
        return str(v)[:19]


def videos(acc, days: int | None = None) -> list[dict]:
    """Os MAX_VIDEOS vídeos mais recentes (mais recentes primeiro). Até 14/12/2026 só se liam os dos últimos 14 dias:
    um comentário novo num vídeo mais antigo nunca entrava. `days` (opcional) volta a limitar pela data."""
    limit = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds") if days else ""
    out, cursor = [], None
    for _ in range(3):                                    # no máximo 3 páginas
        params = {"business_id": business_id(acc), "max_count": MAX_VIDEOS,
                  "fields": json.dumps(["item_id", "create_time", "caption", "share_url"])}
        if cursor not in (None, ""):
            params["cursor"] = cursor
        data = _get(acc, "/business/video/list/", params)
        page = data.get("videos") or data.get("list") or []
        out += [v for v in page if not limit or not _when(v.get("create_time")) or _when(v.get("create_time")) >= limit]
        if not data.get("has_more") or len(out) >= MAX_VIDEOS or not page:
            break
        cursor = data.get("cursor")
    out.sort(key=lambda v: _when(v.get("create_time")) or "", reverse=True)
    return out[:MAX_VIDEOS]


_SORTED = {"sort_field": "create_time", "sort_order": "desc", "include_replies": "true"}


def _comments(acc, video_id: str, pages: int = COMMENT_PAGES) -> list[dict]:
    """Comentários do vídeo, os mais recentes primeiro (até `pages` páginas de 30). Se a TikTok recusar os
    parâmetros de ordenação, repete sem eles (ordem da TikTok)."""
    base = {"business_id": business_id(acc), "video_id": video_id, "max_count": 30}
    extra = dict(_SORTED)
    out, cursor = [], None
    for _ in range(max(1, pages)):
        params = {**base, **extra}
        if cursor not in (None, ""):
            params["cursor"] = cursor
        try:
            data = _get(acc, "/business/comment/list/", params)
        except RuntimeError:
            if not extra:
                raise
            extra = {}                                     # sem ordenação: tenta outra vez como antes
            data = _get(acc, "/business/comment/list/", {**base, **({"cursor": cursor} if cursor else {})})
        page = list(data.get("comments") or data.get("list") or [])
        out += page
        if not data.get("has_more") or not page:
            break
        cursor = data.get("cursor")
    return out


def _is_owner(c: dict, bid: str) -> bool:
    if any(c.get(k) in (True, 1, "true", "True") for k in ("owner", "is_owner", "is_author", "from_owner")):
        return True
    uid = str(c.get("user_id") or (c.get("user") or {}).get("user_id") or "")
    return bool(bid and uid and uid == bid)


def _item(acc, video_id: str, c: dict, bid: str) -> dict:
    user = c.get("user") if isinstance(c.get("user"), dict) else {}
    parent = str(c.get("parent_comment_id") or "")
    if parent in ("0", video_id):
        parent = ""
    return {"account_id": _acc_id(acc), "network": "tiktok", "kind": "comment",
            "external_id": str(c.get("comment_id") or c.get("id") or ""),
            "author_id": str(c.get("user_id") or user.get("user_id") or user.get("open_id") or ""),
            "author": c.get("username") or user.get("username") or c.get("display_name")
            or user.get("display_name") or "",
            "text": c.get("text") or "",
            "context": f"{video_id}|{parent}" if parent else video_id,
            "own": bid}


def scan(acc, since_iso: str | None = None) -> dict:
    """Lê os vídeos e os comentários e diz o que acontece a cada um (para a leitura e para o diagnóstico).
    Devolve {"items": [...para o inbox...], "videos": [...], "errors": [...], "skipped": {motivo: n}, "seen": [...]}.
    Só pedidos de leitura (GET): nunca responde nem apaga."""
    out = {"items": [], "videos": [], "errors": [], "skipped": {}, "seen": []}
    if not allowed(acc) or not linked(acc):
        out["errors"].append("conta não ligada (ou não é da empresa)")
        return out
    bid = business_id(acc)
    late = (datetime.now() - timedelta(hours=LATE_HOURS)).isoformat(timespec="seconds")
    for v in videos(acc):
        vid = str(v.get("item_id") or v.get("video_id") or "")
        if not vid:
            continue
        info = {"id": vid, "quando": _when(v.get("create_time")), "legenda": (v.get("caption") or "")[:60],
                "comentarios": 0}
        out["videos"].append(info)
        try:
            comments = _comments(acc, vid)
        except Exception as exc:  # noqa: BLE001
            from .redact import redact
            out["errors"].append(f"vídeo {vid}: {redact(str(exc))[:200]}")
            continue
        if comments and "raw_keys" not in out:
            out["raw_keys"] = sorted(comments[0].keys())          # para confirmar os nomes dos campos
        for c in comments:
            nested = c.get("reply_list") or c.get("replies_list") or []
            for cc in [c] + [r for r in nested if isinstance(r, dict)]:
                if cc is not c and not cc.get("parent_comment_id"):
                    cc = {**cc, "parent_comment_id": c.get("comment_id")}
                info["comentarios"] += 1
                when = _when(cc.get("create_time"))
                it = _item(acc, vid, cc, bid)
                if _is_owner(cc, bid):
                    why = "escrito pela própria conta"
                elif since_iso and when and when < since_iso[:19]:
                    why = f"anterior ao início da leitura ({since_iso[:16].replace('T', ' ')})"
                elif not it["external_id"]:
                    why = "sem id do comentário"
                else:
                    why = ""
                    if when and when < late:
                        it["late"] = True                 # lido com atraso: nunca responde sozinho
                    out["items"].append(it)
                if why:
                    out["skipped"][why] = out["skipped"].get(why, 0) + 1
                out["seen"].append({"video": vid, "id": it["external_id"], "quando": when, "autor": it["author"],
                                    "texto": (it["text"] or "")[:120], "fica_de_fora": why})
    return out


def poll(acc, since_iso: str | None = None) -> list[dict]:
    """Comentários (e respostas) dos vídeos recentes, no formato de inbox.receive_items(). Os escritos pela própria
    conta ficam de fora; com `since_iso` só os posteriores a essa data. A conta pessoal devolve sempre []."""
    return scan(acc, since_iso)["items"]


def start_of_reading(acc_id: str, st: dict) -> str:
    """Desde quando contam os comentários desta conta: a data em que foi ligada (TTB_…_LINKED_AT) ou, sem ela,
    24 h antes da 1.ª leitura. Corrige o estado antigo (14/12/2026), que contava só a partir da 1.ª leitura e
    deixava de fora os comentários feitos entre a ligação e essa leitura."""
    from .db import now
    since = st.setdefault("since", {})
    linked_at = os.environ.get(env_names(acc_id)["linked_at"], "").strip()
    fixed = st.setdefault("since_fixed", [])
    if acc_id not in since or acc_id not in fixed:
        first = since.get(acc_id) or now()
        try:
            back = (datetime.fromisoformat(first[:19]) - timedelta(hours=FIRST_READ_HOURS)).isoformat(timespec="seconds")
        except ValueError:
            back = first
        since[acc_id] = min(linked_at[:19], first[:19]) if linked_at else back
        fixed.append(acc_id)
    return since[acc_id]


# ------------------------------------------------------------------ leitura periódica (como o youtube_inbox.poll)
def interval_minutes() -> int:
    try:
        return max(5, int(os.environ.get("TTB_COMMENTS_MINUTES", "15")))
    except ValueError:
        return 15


def _state_path():
    from . import config as _cfg
    return _cfg.DATA_DIR / "tiktok_comentarios.json"


def poll_all(force: bool = False) -> list[str]:
    """Lê as contas ligadas e entrega os comentários novos ao inbox. Na 1.ª leitura só conta daqui para a frente."""
    from . import config as _cfg
    from .db import now
    from .inbox import receive_items
    try:
        st = json.loads(_state_path().read_text(encoding="utf-8")) if _state_path().exists() else {}
    except (OSError, ValueError):
        st = {}
    if not force and time.time() - st.get("last_poll", 0) < interval_minutes() * 60:
        return []
    st["last_poll"] = time.time()
    lines = []
    if configured():
        for acc_id in ALLOWED:
            if not linked(acc_id):
                continue
            acc = _cfg.accounts().get(acc_id)
            name = acc.name if acc else acc_id
            since = start_of_reading(acc_id, st)
            try:
                res = scan(acc or acc_id, since)
            except Exception as exc:  # noqa: BLE001
                from .redact import redact
                lines.append(f"TikTok comentários {name}: erro — {redact(str(exc))[:300]}")
                st.setdefault("accounts", {})[acc_id] = {"at": time.time(), "ok": False,
                                                         "msg": redact(str(exc))[:200]}
                continue
            new = receive_items(res["items"], background=False)
            fora = ", ".join(f"{n} {k}" for k, n in res["skipped"].items())
            detail = (f"{len(res['videos'])} vídeo(s), {sum(v['comentarios'] for v in res['videos'])} comentário(s) "
                      f"lidos{'; de fora: ' + fora if fora else ''}{'; erros: ' + str(len(res['errors'])) if res['errors'] else ''}")
            lines.append(f"TikTok comentários {name}: {len(new)} comentário(s) novo(s) · {detail}")
            for e in res["errors"][:3]:
                lines.append(f"TikTok comentários {name}: {e}")
            st.setdefault("accounts", {})[acc_id] = {"at": time.time(), "ok": not res["errors"] or bool(res["videos"]),
                                                     "msg": f"{len(new)} novo(s) · {detail}"}
    _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _state_path().write_text(json.dumps(st), encoding="utf-8")
    return lines


def _fmt(ts) -> str:
    from datetime import datetime
    try:
        if isinstance(ts, (int, float)):
            return datetime.fromtimestamp(ts).astimezone().strftime("%d/%m/%Y %H:%M")
        return datetime.fromisoformat(str(ts)).strftime("%d/%m/%Y %H:%M")
    except (ValueError, OSError, OverflowError):
        return ""


def status(acc) -> dict:
    """Estado real dos comentários desta conta (para Contas e Poucos canais): ligada?, desde quando,
    última leitura e se correu bem. Nunca chama a API (só lê o .env e o estado da última leitura)."""
    acc_id = _acc_id(acc)
    out = {"allowed": allowed(acc_id), "configured": configured(), "linked": linked(acc_id),
           "linked_at": "", "last_read": "", "last_ok": None, "last_msg": ""}
    if not out["allowed"]:
        out["text"] = "Não usa a API for Business (só as contas Carretos Group e Carreto Clips)."
        return out
    try:
        st = json.loads(_state_path().read_text(encoding="utf-8")) if _state_path().exists() else {}
    except (OSError, ValueError):
        st = {}
    out["linked_at"] = _fmt(os.environ.get(env_names(acc_id)["linked_at"], "")) or (
        _fmt(st.get("since", {}).get(acc_id, "")) and "antes de " + _fmt(st.get("since", {}).get(acc_id, "")))
    last = st.get("accounts", {}).get(acc_id) or {}
    if last:
        out.update(last_read=_fmt(last.get("at")), last_ok=bool(last.get("ok")), last_msg=last.get("msg", ""))
    if not out["configured"]:
        out["text"] = "Por ligar: faltam TTB_APP_ID e TTB_APP_SECRET em ⚙ Configurar."
    elif not out["linked"]:
        out["text"] = "Por ligar (Contas → Ligar os comentários)."
    else:
        t = "Ligada" + (f" desde {out['linked_at']}" if out["linked_at"] else "")
        if not last:
            t += f"; ainda sem leitura (o Studio lê de {interval_minutes()} em {interval_minutes()} min)"
        elif out["last_ok"]:
            t += f"; última leitura {out['last_read']} ({out['last_msg']})"
        else:
            t += f"; última leitura {out['last_read']} com ERRO: {out['last_msg']}"
        out["text"] = t + "."
    return out


# ------------------------------------------------------------------ usado pelo inbox (enviar, verificar, apagar)
def _ids(row) -> tuple[str, str]:
    """(vídeo, comentário a que se responde). Às respostas responde-se no comentário de topo (a TikTok só tem um
    nível de respostas)."""
    video, _, parent = (row["context"] or "").partition("|")
    return video, parent or row["external_id"]


def reply(acc, row, text: str) -> str:
    _refuse(acc)
    video, comment = _ids(row)
    data = _post(acc, "/business/comment/reply/create/", {"business_id": business_id(acc), "video_id": video,
                                                          "comment_id": comment, "text": text})
    return str(data.get("comment_id") or data.get("reply_id") or data.get("id") or "")


def delete_reply(acc, video_id: str, comment_id: str) -> None:
    """Apaga uma resposta NOSSA (a TikTok só deixa apagar comentários da própria conta nos seus vídeos)."""
    _refuse(acc)
    payload = {"business_id": business_id(acc), "comment_id": comment_id}
    if video_id:
        payload["video_id"] = video_id
    _post(acc, "/business/comment/delete/", payload)


def delete(acc, reply_id: str, video_id: str = "") -> None:
    """Mesma forma do youtube_inbox.delete (o inbox só tem o id da resposta)."""
    delete_reply(acc, video_id, reply_id)


def comment_exists(acc, row) -> bool | None:
    """O comentário ainda existe? None = não foi possível confirmar (só se vê a 1.ª página de comentários)."""
    try:
        video, parent = _ids(row)
        ext = str(row["external_id"])
        for c in _comments(acc, video):
            cid = str(c.get("comment_id") or "")
            if cid == ext:
                return True
            if cid == parent and any(str(r.get("comment_id")) == ext for r in (c.get("reply_list") or [])):
                return True
        return None
    except Exception:  # noqa: BLE001
        return None


def view_link(row_or_video, handle: str = "") -> str:
    """Link para o vídeo (a TikTok não tem link direto para um comentário). Aceita a linha do inbox, o id do vídeo
    ou o share_url."""
    if isinstance(row_or_video, str):
        video = row_or_video
        if video.startswith("http"):
            return video
    else:
        video, _ = _ids(row_or_video)
        if not handle:
            try:
                from .config import accounts
                acc = accounts().get(row_or_video["account_id"])
                handle = acc.handle if acc else ""
            except Exception:  # noqa: BLE001
                handle = ""
    return f"https://www.tiktok.com/@{handle.lstrip('@')}/video/{video}" if handle else \
        f"https://www.tiktok.com/video/{video}"
