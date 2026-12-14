"""Fase 3/4: o agente dentro das janelas de trabalho.

- /progresso: cartões de progresso das criações (etapas, tempo passado e o que falta, pré-visualização no fim).
- /criar/tarefa/{id}/outra: «Outra versão» (mesma criação outra vez; o que custa dinheiro pede confirmação na página).
- /publicar/{lote}/agente: o agente do «Publicar» (equipa).
"""
from __future__ import annotations

import json
import re
from datetime import datetime

from fastapi import Request
from fastapi.responses import JSONResponse, RedirectResponse

from .. import progress
from ..config import accounts
from ..db import connect
from . import jobs
from .app import _forbidden, app

RECENT_HOURS = 6          # cartões das criações das últimas horas (o cartão volta se sair e voltar à página)
_COST = re.compile(r"Custo estimado: ([\d.]+) USD")
_LOTE = re.compile(r"Pronto no Publicar: conteúdo #(\d+)")


def _account_of(args: list[str]) -> str:
    """A conta da criação (num «multi», a primeira das contas)."""
    if "--account" in args and args.index("--account") + 1 < len(args):
        return args[args.index("--account") + 1]
    if "--accounts" in args and args.index("--accounts") + 1 < len(args):
        return args[args.index("--accounts") + 1].split(",")[0]
    return ""


def _preview(conn, post_id: int | None) -> dict:
    if not post_id:
        return {}
    row = conn.execute("SELECT format, media_ids, cover_id FROM posts WHERE id=?", (post_id,)).fetchone()
    if not row:
        return {}
    ids = json.loads(row["media_ids"] or "[]")
    if row["format"] in ("reel", "video", "short") and ids:
        return {"tipo": "video", "url": f"/media/{ids[0]}",
                "capa": f"/media/{row['cover_id']}" if row["cover_id"] else ""}
    if row["format"] == "text":
        return {}
    mid = row["cover_id"] or (ids[0] if ids else None)
    return {"tipo": "imagem", "url": f"/media/{mid}"} if mid else {}


def card(conn, job: dict, me, now: datetime | None = None) -> dict:
    """Um cartão: etapas, tempo, fim (pré-visualização e botões) ou a etapa que falhou e porquê."""
    now = now or datetime.now()
    args = json.loads(job["args"] or "[]")
    stages = progress.stages_for(job["kind"], args)
    cur = job.get("stage") or ""
    if job["status"] == "done":
        idx = len(stages) - 1
    elif cur in stages:
        idx = stages.index(cur)
    else:
        idx = 0
    eta, first = progress.estimate(conn, job["kind"], args)
    try:
        start = datetime.fromisoformat(job["created_at"])
        end = datetime.fromisoformat(job["finished_at"]) if job.get("finished_at") else now
        elapsed = max(0.0, (end - start).total_seconds())
    except (TypeError, ValueError):
        elapsed = 0.0
    log = job.get("log") or ""
    lote = _LOTE.search(log)
    acc = _account_of(args)
    post_id = job.get("post_id")
    cost = _COST.search(log)
    out = {"id": job["id"], "label": job["label"], "status": job["status"],
           "etapas": [{"id": s, "nome": progress.NAMES[s]} for s in stages], "etapa": idx,
           "decorrido": int(elapsed), "estimado": int(eta), "primeira_vez": first,
           "estimado_txt": (f"primeira vez: cerca de {progress.minutes_txt(eta)}" if first else
                            f"normalmente {progress.minutes_txt(eta)} (média das últimas)"),
           "restante": int(max(0.0, eta - elapsed)) if job["status"] in ("queued", "running") else 0,
           "na_fila": job["status"] == "queued"}
    if job["status"] == "failed":
        out["falhou_em"] = progress.NAMES[stages[min(idx, len(stages) - 2)]]   # nunca «Pronto»
        out["porque"] = (job.get("reason") or "parou sem explicação; veja os detalhes em Tarefas.").strip()
    if job["status"] == "done":
        out["pre"] = _preview(conn, post_id) if not lote else {}
        if lote:
            out["abrir"] = f"/publicar/{lote.group(1)}"
        elif post_id:
            out["abrir"] = f"/post/{post_id}"
        out["aprovar"] = bool(post_id and not lote and acc in accounts() and me.can_approve(acc))
        out["post_id"] = post_id
        if out["aprovar"]:                     # story de imagem / vídeo sem música: o Aprovar pergunta
            from ..db import get_post
            from ..post_music import without_music
            row = get_post(conn, post_id)
            out["sem_musica"] = bool(row and without_music(conn, row))
    if job["status"] in ("done", "failed"):
        k_in, a_in = progress.inner(job["kind"], args)
        is_rosto = k_in == "rosto-criar" or (k_in == "story" and "--scene" in a_in)   # volta a gastar no fal.ai
        out["outra"] = f"/criar/tarefa/{job['id']}/outra"
        if is_rosto:
            usd = cost.group(1) if cost else ""
            out["outra_aviso"] = (f"Outra versão custa cerca de {usd} USD (fal.ai)." if usd else
                                  "Outra versão volta a gastar no fal.ai.") + " Continuar?"
    return out


def _recent(conn, me, onde: str) -> list[dict]:
    from datetime import timedelta
    since = (datetime.now() - timedelta(hours=RECENT_HOURS)).isoformat(timespec="seconds")
    rows = [dict(r) for r in conn.execute("SELECT * FROM jobs WHERE created_by=? AND created_at>=? ORDER BY id DESC "
                                          "LIMIT 20", (me.id, since))]
    out = []
    from .. import equipa
    for r in rows:
        args = json.loads(r["args"] or "[]")
        if not progress.is_creation(r["kind"], args):
            continue
        team_job = "--para-equipa" in args
        if onde == "publicar" and not (team_job and equipa.is_team(_account_of(args))):
            continue
        if onde != "publicar" and team_job:
            continue
        out.append(r)
    return out[:6]


@app.get("/progresso")
def progress_cards(request: Request, onde: str = "criar"):
    me = request.state.user
    with connect() as conn:
        return JSONResponse({"cartoes": [card(conn, r, me) for r in _recent(conn, me, onde)]})


@app.post("/criar/tarefa/{jid}/outra")
def another_version(request: Request, jid: int):
    """«Outra versão»: a mesma criação outra vez (só quem a pediu; o custo do fal.ai foi confirmado na página)."""
    me = request.state.user
    with connect() as conn:
        job = conn.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
        if not job or job["created_by"] != me.id:
            return _forbidden("Esta criação não é sua.")
        args = json.loads(job["args"] or "[]")
        acc = _account_of(args)
        if not progress.is_creation(job["kind"], args) or (acc and not me.can_create(acc)):
            return _forbidden("Não tem permissão para criar nesta conta.")
        args = [a for i, a in enumerate(args) if a != "--schedule" and (i == 0 or args[i - 1] != "--schedule")]
        new = jobs.enqueue(job["kind"], args, (job["label"] or "")[:180] + " (outra versão)", user_id=me.id, conn=conn)
    back = "/publicar" if "--para-equipa" in args else "/criar"
    if request.headers.get("accept", "").startswith("application/json"):
        return JSONResponse({"tarefa": new})
    return RedirectResponse(f"{back}#progresso", 303)


@app.post("/publicar/{lote_id}/agente")
async def team_agent(request: Request, lote_id: int):
    """Agente do «Publicar». A página manda a mensagem e o que está no ecrã (legendas por gravar); a resposta traz as
    mudanças para a página aplicar (legendas e horas). Nunca publica: «Publicar em todas» é sempre um clique."""
    from .. import equipa
    from . import agente_equipa as team
    from .assistant import reply
    from .equipa_routes import _avisos, _lote_for
    me = request.state.user
    form = await request.form()
    msg = str(form.get("mensagem") or "").strip()
    if not msg:
        return JSONResponse({"erro": "Escreva a mensagem."}, 400)
    if not equipa.accounts_for(me):
        return JSONResponse({"erro": "Ainda não tem contas da equipa onde trabalhar."}, 403)
    with connect() as conn:
        lote = _lote_for(conn, me, lote_id) if lote_id else None     # 0 = ainda sem conteúdo carregado
        if lote_id and (not lote or lote["status"] != "aberto"):
            return JSONResponse({"erro": "Este conteúdo não existe ou já foi enviado."}, 403)
        for a, c in (lote or {"contas": {}})["contas"].items():          # o que está no ecrã (ainda por gravar) é o que o agente vê
            if f"legenda_{a}" in form and me.can_create(a):
                c["legenda"] = str(form.get(f"legenda_{a}") or "")
                c["propria"] = form.get(f"propria_{a}") == "1"
            if f"marcar_{a}" in form:
                c["marcada"] = form.get(f"marcar_{a}") == "1" and not c.get("indisponivel")
            if f"quando_{a}" in form:
                c["quando"] = str(form.get(f"quando_{a}") or "")
        if lote:
            for g in ("carretos", "auron"):
                if f"marca_{g}" in form:
                    lote.setdefault("marcas", {})[g] = {"legenda": str(form.get(f"marca_{g}") or "")}
            equipa.save_lote(conn, lote)
    changes: dict = {}
    team.CHANGES.set(changes)
    try:
        text = reply(msg, me, contexto="equipa", lote_id=lote_id or None)
    except Exception as exc:  # noqa: BLE001
        text = f"Ocorreu um erro: {exc}"
    if changes.get("legendas"):
        changes["avisos"] = _avisos(changes["legendas"])
    return JSONResponse({"reply": text, "mudancas": changes})
