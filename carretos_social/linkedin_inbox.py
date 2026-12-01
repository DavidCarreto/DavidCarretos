"""Comentários nos posts da PÁGINA LinkedIn Carretos Group (2.ª app, Community Management API).

De N em N minutos (LINKEDIN_COMMENTS_MINUTES, 60 por omissão) o agendador lê os comentários novos dos posts da
página dos últimos 30 dias (GET /rest/socialActions/{post}/comments) e passa-os ao mesmo fluxo
das respostas do Instagram/Facebook (inbox.process): categoria, resposta proposta ou enviada, avisos.
Responde como página: POST /rest/socialActions/{comentário}/comments com actor = página e parentComment.

Guarda só o necessário: URN do comentário, URN de quem comentou, texto, data e o post. Não lê perfis.
Não responde a comentários da própria página nem a comentários anteriores à ativação.
O perfil pessoal fica de fora: o LinkedIn só dá a leitura (r_member_social) a parceiros aprovados.

Limites do Nível de Desenvolvimento da Community Management API (documentação do LinkedIn, "Increasing Access"):
500 pedidos por app e 100 pedidos por membro em 24 h (repõem à meia-noite UTC). Todos os pedidos da página saem
com o token do David, por isso os comentários têm um ORÇAMENTO diário próprio (LINKEDIN_COMMENTS_DAILY_CALLS, 60
por omissão), deixando margem para publicar e para as métricas: a lista de posts é lida de 6 em 6 horas e, em cada
leitura, só se veem tantos posts quantos o orçamento deixa (os mais recentes primeiro; os outros em rotação).
"""
from __future__ import annotations

import os
import re
import time
from datetime import datetime, timedelta
from urllib.parse import quote

from .config import Account, accounts
from .linkedin_connect import REST, rest

ORG_ACCOUNT = "li_carretosgroup"
SCOPES_HELP = ("o LinkedIn recusou o acesso aos comentários (403). Volte a 'Ligar a página da empresa' em Contas "
               "(o Carretos Studio pede agora também r_organization_social_feed e w_organization_social_feed) e "
               "aceite as autorizações; a app da página tem de ter a Community Management API.")


def interval_minutes() -> int:
    try:
        return max(15, int(os.environ.get("LINKEDIN_COMMENTS_MINUTES", "60")))
    except ValueError:
        return 60


def daily_budget() -> int:
    try:
        return max(10, min(90, int(os.environ.get("LINKEDIN_COMMENTS_DAILY_CALLS", "60"))))
    except ValueError:
        return 60


class BudgetExceeded(RuntimeError):
    """Orçamento diário de pedidos ao LinkedIn para os comentários esgotado (repõe à meia-noite UTC)."""


def _budget_path():
    from . import config as _cfg
    return _cfg.DATA_DIR / "linkedin_orcamento.json"


def _today() -> str:
    from datetime import timezone
    return datetime.now(timezone.utc).date().isoformat()


def _budget_state() -> dict:
    import json
    try:
        st = json.loads(_budget_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st = {}
    if st.get("day") != _today():
        st = {"day": _today(), "calls": 0, **{k: st[k] for k in ("rot", "posts", "posts_at", "threads", "activity",
                                                                    "last", "last_poll", "read", "names") if k in st}}
    return st


def _budget_save(st: dict) -> None:
    import json
    _budget_path().parent.mkdir(parents=True, exist_ok=True)
    _budget_path().write_text(json.dumps(st), encoding="utf-8")


def calls_today() -> int:
    return _budget_state().get("calls", 0)


def _spend(n: int = 1, force: bool = False) -> None:
    st = _budget_state()
    if not force and st["calls"] + n > daily_budget():
        raise BudgetExceeded(f"limite diário de {daily_budget()} pedidos para os comentários atingido "
                             "(o LinkedIn dá 100 por dia a cada membro no Nível de Desenvolvimento); continua amanhã")
    st["calls"] += n
    _budget_save(st)


def org_account() -> Account | None:
    acc = accounts().get(ORG_ACCOUNT)
    return acc if acc and acc.has_credentials else None


def _h(acc: Account) -> dict:
    return {"Authorization": f"Bearer {acc.secret('access_token_env')}", "Content-Type": "application/json"}


def _org(acc: Account) -> str:
    return acc.secret("author_urn_env") or ""


def _thread(comment_urn: str) -> str:
    """urn:li:comment:(urn:li:activity:123,456) → urn:li:activity:123"""
    m = re.match(r"urn:li:comment:\((urn:li:[a-zA-Z]+:\d+),\d+\)", comment_urn or "")
    return m.group(1) if m else ""


def _call(method: str, url: str, acc: Account, force: bool = False, **kw):
    """Pedido ao LinkedIn, contado no orçamento diário (force=True: responder a um comentário aprovado à mão
    conta mas nunca é bloqueado)."""
    from .http import ApiError
    _spend(1, force=force)
    try:
        return rest(method, url, headers=_h(acc), retries=1, timeout=30, **kw)
    except ApiError as exc:
        if "-> 403" in str(exc):
            raise ApiError(SCOPES_HELP + f" Detalhe: {str(exc)[:300]}") from exc
        raise


def recent_posts(acc: Account, days: int = 30) -> list[str]:
    """Posts da página dos últimos 30 dias (mais recentes primeiro). A lista é lida de 6 em 6 horas."""
    st = _budget_state()
    limit = (time.time() - days * 86400) * 1000
    if time.time() - st.get("posts_at", 0) > 6 * 3600 or not st.get("posts"):
        data = _call("GET", f"{REST}/posts", acc, params={"q": "author", "author": _org(acc), "count": 30,
                                                          "sortBy": "CREATED"}).json()
        st = _budget_state()
        st["posts"] = [[p["id"], p.get("publishedAt") or p.get("createdAt") or 0]
                       for p in data.get("elements", []) if p.get("id")]
        st["posts_at"] = time.time()
        _budget_save(st)
    return [pid for pid, t in sorted(st["posts"], key=lambda x: -x[1]) if t >= limit]


def posts_this_round(posts: list[str]) -> list[str]:
    """Que posts ver nesta leitura, dentro do orçamento diário:
    - o mais recente e os que tiveram comentários nos últimos 2 dias: de hora a hora;
    - os outros dos últimos 30 dias: de 3 em 3 horas (em rotação, o que está há mais tempo sem ser visto primeiro);
    - nunca mais do que o orçamento que resta até à meia-noite UTC permite."""
    from datetime import timezone
    if not posts:
        return []
    st = _budget_state()
    now_s = time.time()
    act, read = st.get("activity", {}), st.get("read", {})
    hot = {posts[0]} | {p for p in posts if now_s * 1000 - act.get(p, 0) < 2 * 86400000}
    due = [p for p in posts if now_s - read.get(p, 0) >= (3300 if p in hot else 3 * 3600 - 300)]
    due.sort(key=lambda p: (p not in hot, posts.index(p) if p in hot else read.get(p, 0)))
    now = datetime.now(timezone.utc)
    secs_left = (now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1) - now).total_seconds()
    rounds_left = max(1, int(secs_left // (interval_minutes() * 60)) + 1)
    reserve = 6                                          # para verificar respostas e responder
    remaining = daily_budget() - reserve - st["calls"]
    if remaining <= 0:
        return []
    allowance = max(1, int(remaining / rounds_left * 2.5))      # nem todas as leituras têm posts em dia
    chosen = due[:allowance]
    for p in chosen:
        read[p] = now_s
    st["read"] = read
    _budget_save(st)
    return chosen


def _clean_message(msg: dict) -> tuple[str, dict]:
    """Texto sem as menções automáticas do início (ex.: «David Carreto  E também ao GLA?» → «E também ao GLA?»)
    e os nomes que as menções revelam ({URN: nome}), para mostrar quem escreveu noutros comentários."""
    text = (msg or {}).get("text") or ""
    names, cut = {}, 0
    for a in sorted((msg or {}).get("attributes") or [], key=lambda a: a.get("start", 0)):
        start, length = int(a.get("start") or 0), int(a.get("length") or 0)
        val = a.get("value") or {}
        urn = ((val.get("person") or {}).get("person") or (val.get("organization") or {}).get("organization") or "")
        name = text[start:start + length].strip()
        if urn and name:
            names[urn] = name
        if start <= cut + 1 and length:          # menção logo no início (ou encostada a outra): sai do texto
            cut = start + length
    return text[cut:].strip(" \u00a0") if cut else text.strip(), names


_NAMES: dict = {}


def _actor_name(c: dict) -> str:
    """Nome real do autor quando o LinkedIn o devolve decorado («actor~»: localizedFirstName/LastName, ou o nome da
    organização)."""
    d = c.get("actor~") or {}
    name = " ".join(x for x in (d.get("localizedFirstName"), d.get("localizedLastName")) if x) or d.get("localizedName", "")
    return str(name or "").strip()


def _element(c: dict, post_urn: str, parent: str = "") -> dict:
    text, names = _clean_message(c.get("message") or {})
    actor = c.get("actor") or (c.get("created") or {}).get("actor", "")
    if actor and _actor_name(c):
        names[actor] = _actor_name(c)
    _NAMES.update(names)
    summ = c.get("commentsSummary") or {}
    return {"urn": c.get("commentUrn") or "", "actor": c.get("actor") or (c.get("created") or {}).get("actor", ""),
            "text": text, "time": int((c.get("created") or {}).get("time") or 0), "post": post_urn, "parent": parent,
            "replies": int(summ.get("aggregatedTotalComments") or summ.get("totalFirstLevelComments") or 0)}


# pedir ao LinkedIn o nome do autor decorado nos comentários (sem chamadas extras). Se a API recusar a decoração,
# o Studio deixa de a pedir (fica registado no estado) e volta à leitura simples.
NAME_PROJECTION = "(paging,elements*(*,actor~(localizedFirstName,localizedLastName,localizedName)))"


def _comments_call(acc: Account, urn: str) -> dict:
    from .http import ApiError
    st = _budget_state()
    url = f"{REST}/socialActions/{quote(urn, safe='')}/comments"
    if not st.get("no_names"):
        try:
            return _call("GET", url, acc, params={"count": 100, "projection": NAME_PROJECTION}).json()
        except ApiError as exc:
            if "-> 400" not in str(exc) and "-> 403" not in str(exc):
                raise
            st = _budget_state()
            st["no_names"] = str(exc)[:200]
            _budget_save(st)
    return _call("GET", url, acc, params={"count": 100}).json()


def comments(acc: Account, post_urn: str) -> list[dict]:
    data = _comments_call(acc, post_urn)
    return [_element(c, post_urn) for c in data.get("elements", [])]


def thread_replies(acc: Account, parent: dict) -> list[dict]:
    """Respostas dentro do fio de um comentário (exceto as da própria página são tratadas pelo chamador)."""
    data = _comments_call(acc, parent["urn"])
    return [_element(c, parent["post"], parent["urn"]) for c in data.get("elements", [])]


def comment_exists(acc: Account, comment_urn: str, context: str = "") -> bool | None:
    """O comentário ainda existe? (404 = apagado). Conta no orçamento mas nunca é bloqueado."""
    from .http import ApiError
    m = re.match(r"urn:li:comment:\((.+),(\d+)\)$", comment_urn or "")
    if not m:
        return None
    parent = context.split("|", 1)[1] if "|" in context else ""
    container = parent or m.group(1)
    try:
        _call("GET", f"{REST}/socialActions/{quote(container, safe='')}/comments/{m.group(2)}", acc, force=True)
        return True
    except ApiError as exc:
        return False if ("-> 404" in str(exc) or "-> 410" in str(exc)) else None


def page_reply_text(acc: Account, comment_urn: str) -> str | None:
    """Texto da resposta da página a este comentário feita fora do Carretos Studio, ou None (ou na dúvida)."""
    try:
        data = _call("GET", f"{REST}/socialActions/{quote(comment_urn, safe='')}/comments", acc,
                     params={"count": 50}).json()
        for c in data.get("elements", []):
            if (c.get("actor") or "") == _org(acc):
                return _clean_message(c.get("message") or {})[0]
        return None
    except Exception:  # noqa: BLE001
        return None


def page_replied(acc: Account, comment_urn: str) -> bool:
    return page_reply_text(acc, comment_urn) is not None


def reply(acc: Account, comment_urn: str, text: str, parent: str = "") -> str:
    """Resposta da página no fio do comentário (numa resposta dentro de um fio, responde no mesmo fio)."""
    top = parent or comment_urn
    body = {"actor": _org(acc), "object": _thread(top), "parentComment": top, "message": {"text": text}}
    r = _call("POST", f"{REST}/socialActions/{quote(top, safe='')}/comments", acc, force=True, json=body)
    return r.headers.get("x-restli-id", "")


def poll(include_old: bool = False) -> list[str]:
    """Lê os comentários novos e trata-os. Devolve linhas para o registo do agendador (sem tokens).
    include_old=True (botão em Mensagens): traz também os anteriores à ativação, só como propostas."""
    from . import inbox
    from .db import connect, now
    acc = org_account()
    if not acc:
        return []
    st = inbox.account_settings(acc.id)
    if not st.get("enabled") and not include_old:
        return []
    if not st.get("enabled_at"):
        inbox.save_account_settings(acc.id, enabled_at=now())   # só comentários a partir de agora
        st = inbox.account_settings(acc.id)
    since = st["enabled_at"]
    since_ms = datetime.fromisoformat(since[:19]).timestamp() * 1000
    try:
        posts = recent_posts(acc)
        checking = posts if include_old else posts_this_round(posts)
    except BudgetExceeded as exc:
        return [f"LinkedIn comentários: {exc}"]
    new_ids, seen = [], 0
    st_b = _budget_state()
    threads, activity = st_b.get("threads", {}), st_b.get("activity", {})
    names = st_b.get("names", {})
    deleted = []
    with connect() as conn:
        for post in checking:
            try:
                found = comments(acc, post)
            except BudgetExceeded:
                break
            # respostas dentro dos fios: só quando o n.º de respostas mudou desde a última leitura
            for c in list(found):
                changed = include_old or threads.get(c["urn"]) != c["replies"]
                if c["replies"] and changed:
                    try:
                        replies = thread_replies(acc, c)
                    except BudgetExceeded:
                        break
                    except Exception:  # noqa: BLE001
                        continue
                    found += replies
                    threads[c["urn"]] = c["replies"]
                    # respostas pendentes deste fio que já não estão lá: apagadas pelo autor
                    have = {r["urn"] for r in replies}
                    for r in conn.execute("SELECT * FROM inbox WHERE account_id=? AND status='proposta' AND context=?",
                                          (acc.id, f"{post}|{c['urn']}")).fetchall():
                        if r["external_id"] not in have:
                            deleted.append(r)
                elif not c["replies"] and threads.get(c["urn"]):
                    threads[c["urn"]] = 0          # o fio ficou sem respostas: as pendentes foram apagadas
                    deleted += conn.execute("SELECT * FROM inbox WHERE account_id=? AND status='proposta' AND context=?",
                                            (acc.id, f"{post}|{c['urn']}")).fetchall()
            if found:
                activity[post] = max([activity.get(post, 0)] + [c["time"] for c in found])
            names.update(_NAMES)
            # propostas pendentes deste post cujo comentário (de 1.º nível) desapareceu: apagado pelo autor
            urns = {c["urn"] for c in found}
            for r in conn.execute("SELECT * FROM inbox WHERE account_id=? AND status='proposta' AND context=?",
                                  (acc.id, post)).fetchall():
                if r["external_id"] not in urns:
                    deleted.append(r)
            for c in found:
                seen += 1
                if not c["urn"] or c["actor"] == _org(acc) or (c["time"] < since_ms and not include_old):
                    continue                      # da própria página, ou anterior à ativação
                if conn.execute("SELECT 1 FROM inbox WHERE external_id=?", (c["urn"],)).fetchone():
                    continue
                ctx = f"{post}|{c['parent']}" if c["parent"] else post
                author = names.get(c["actor"], "")            # nome conhecido de uma menção noutro comentário
                new_ids.append(conn.execute(
                    "INSERT INTO inbox(account_id, network, kind, external_id, author_id, author, text, context, "
                    "status, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (acc.id, "linkedin", "comment", c["urn"], c["actor"], author, c["text"][:3000], ctx, "novo",
                     now())).lastrowid)
    st_b = _budget_state()
    st_b["threads"], st_b["activity"], st_b["names"] = threads, activity, dict(list(names.items())[-300:])
    st_b["last"] = {"at": now(), "seen": len(checking), "total": len(posts), "new": len(new_ids),
                    "left": max(0, len(posts) - len(checking)), "manual": include_old}
    _budget_save(st_b)
    for r in deleted:
        inbox.mark_deleted(r["id"], acc, r)
    lines = [f"LinkedIn comentários: {len(checking)} de {len(posts)} posts (30 dias) vistos "
             f"({max(0, len(posts) - len(checking))} por ver nesta leitura), {seen} comentários lidos, "
             f"{len(new_ids)} novos, {len(deleted)} apagados · pedidos hoje {calls_today()}/{daily_budget()}"]
    for iid in new_ids:
        lines.append(f"LinkedIn comentário #{iid}: {inbox.process(iid, force_propose=include_old)}")
    return lines


_last_fail_alert = 0.0


def next_poll_at() -> str:
    """Hora (Lisboa) da próxima leitura automática."""
    from zoneinfo import ZoneInfo
    st = _budget_state()
    nxt = max(time.time(), st.get("last_poll", 0) + interval_minutes() * 60)
    return datetime.fromtimestamp(nxt, ZoneInfo("Europe/Lisbon")).strftime("%H:%M")


def last_round() -> dict:
    return _budget_state().get("last") or {}


def poll_due() -> list[str]:
    """Para o agendador (chamado a cada minuto): só lê quando passou o intervalo desde a ÚLTIMA leitura guardada
    (um reinício do agendador não gasta pedidos)."""
    st = _budget_state()
    if time.time() - st.get("last_poll", 0) < interval_minutes() * 60:
        return []
    st["last_poll"] = time.time()
    _budget_save(st)
    return poll_safe()


def poll_safe() -> list[str]:
    """Nunca rebenta; se a leitura falhar, avisa no Telegram (no máximo de 6 em 6 horas)."""
    global _last_fail_alert
    try:
        return poll()
    except BudgetExceeded as exc:
        return [f"LinkedIn comentários: {exc}"]
    except Exception as exc:  # noqa: BLE001
        from .redact import redact
        msg = redact(str(exc))[:600]
        if time.time() - _last_fail_alert > 6 * 3600:
            _last_fail_alert = time.time()
            try:
                from . import notify
                notify.send(f"⚠️ Não consegui ler os comentários da página LinkedIn Carretos Group: {msg}")
            except Exception:  # noqa: BLE001
                pass
        return [f"LinkedIn comentários: falhou — {msg}"]
