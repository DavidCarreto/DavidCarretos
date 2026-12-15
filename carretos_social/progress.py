"""Etapas e tempo estimado das criações (cartão de progresso de «Criar com IA» e do agente no «Publicar»).

Cada tarefa da fila corre num processo à parte com CARRETOS_JOB_ID no ambiente; os passos do pipeline chamam
`stage("voz")`, `stage("rosto")`… e a etapa atual fica gravada em jobs.stage. A etapa só avança (num vídeo com
vários planos a voz e o rosto alternam: o cartão não anda para trás). Fora de uma tarefa, `stage()` não faz nada.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from statistics import median

NAMES = {"guiao": "Guião", "voz": "Voz", "rosto": "Rosto (fal.ai)", "montagem": "Montagem", "pronto": "Pronto"}

# criações que mostram cartão (as tarefas de edição e de manutenção não têm etapas)
CREATION_KINDS = ("create-video", "rosto-criar", "carrossel-tema", "carrossel-frases", "image", "story",
                  "musica-post", "texto-video", "legendas-video", "texto-imagens",
                  "rosto-refazer")

# primeira vez (sem histórico): minutos por tipo, a partir do que estas criações costumam levar
DEFAULT_MIN = {"create-video": 6, "rosto-criar:video": 12, "rosto-criar:imagem": 3, "rosto-criar:carrossel": 5,
               "carrossel-tema": 2, "carrossel-frases": 2, "image": 1,
               "story": 1, "story:ia": 3, "musica-post": 1,
               "texto-video": 2, "legendas-video": 2, "texto-imagens": 1, "rosto-refazer": 3}

_current: str | None = None


def inner(kind: str, args: list[str]) -> tuple[str, list[str]]:
    """O comando que corre de facto («multi … -- create-video …» é um create-video em várias contas)."""
    if kind == "multi" and "--" in args:
        i = args.index("--")
        if i + 1 < len(args):
            return args[i + 1], args[i + 2:]
    return kind, args


def key_of(kind: str, args: list[str]) -> str:
    """Tipo para comparar tempos: o rosto distingue vídeo, imagem e carrossel (demoram muito diferente)."""
    kind, args = inner(kind, args)
    if kind == "rosto-criar" and "--kind" in args:
        i = args.index("--kind")
        return f"rosto-criar:{args[i + 1] if i + 1 < len(args) else 'video'}"
    if kind == "story" and "--scene" in args:          # story com fundo gerado no fal.ai: demora mais
        return "story:ia"
    return kind


def stages_for(kind: str, args: list[str]) -> list[str]:
    k = key_of(kind, args)
    if k == "create-video":
        return ["guiao", "voz", "montagem", "pronto"]
    if k == "rosto-criar:video":
        return ["guiao", "voz", "rosto", "montagem", "pronto"]
    if k.startswith("rosto-criar"):
        return ["guiao", "rosto", "montagem", "pronto"]
    if k == "carrossel-tema":
        return ["guiao", "montagem", "pronto"]
    if k == "rosto-refazer":
        return ["rosto", "montagem", "pronto"]
    if k == "story:ia":
        return ["rosto", "montagem", "pronto"]
    return ["montagem", "pronto"]


def is_creation(kind: str, args: list[str]) -> bool:
    return inner(kind, args)[0] in CREATION_KINDS


def stage(name: str) -> None:
    """Regista a etapa atual da tarefa em curso (só avança; nunca falha a criação por causa disto)."""
    global _current
    job = os.environ.get("CARRETOS_JOB_ID")
    if not job or name == _current:
        return
    try:
        order = stages_for(os.environ.get("CARRETOS_JOB_KIND", ""), json.loads(os.environ.get("CARRETOS_JOB_ARGS", "[]")))
        if name not in order or (_current in order and order.index(name) <= order.index(_current)):
            return
        from .db import connect
        with connect() as conn:
            conn.execute("UPDATE jobs SET stage=? WHERE id=?", (name, int(job)))
        _current = name
    except Exception:  # noqa: BLE001
        pass


def _secs(a: str | None, b: str | None) -> float | None:
    try:
        return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds()
    except (TypeError, ValueError):
        return None


def estimate(conn, kind: str, args: list[str], recent: int = 15) -> tuple[float, bool]:
    """(segundos estimados, primeira_vez): mediana de created_at → finished_at das últimas tarefas do mesmo tipo
    que acabaram bem; sem histórico, o valor por omissão do tipo."""
    k = key_of(kind, args)
    durs: list[float] = []
    for r in conn.execute("SELECT kind, args, created_at, finished_at FROM jobs WHERE status='done' AND "
                          "finished_at IS NOT NULL ORDER BY id DESC LIMIT 400"):
        try:
            a = json.loads(r["args"] or "[]")
        except ValueError:
            continue
        if key_of(r["kind"], a) != k:
            continue
        s = _secs(r["created_at"], r["finished_at"])
        if s and s > 0:
            durs.append(s)
        if len(durs) >= recent:
            break
    if durs:
        return float(median(durs)), False
    return DEFAULT_MIN.get(k, DEFAULT_MIN.get(k.split(":")[0], 5)) * 60.0, True


def minutes_txt(secs: float) -> str:
    m = max(1, round(secs / 60))
    return f"{m} min"
