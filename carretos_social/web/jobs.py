"""Fila de tarefas do dashboard: cada tarefa corre um comando `carretos` em segundo plano (uma de cada vez,
porque criar vídeos usa muito processador)."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import threading
import time
from datetime import datetime

from ..db import connect, now

_lock = threading.Lock()
_started = False


def enqueue(kind: str, args: list[str], label: str = "", user_id: int | None = None, conn=None) -> int:
    """Põe uma tarefa na fila. Quem já tem uma ligação aberta à base de dados passa-a em `conn`
    (abrir outra enquanto a primeira tem alterações por gravar dava 'database is locked')."""
    sql = "INSERT INTO jobs(kind, args, label, created_at, created_by) VALUES (?,?,?,?,?)"
    vals = (kind, json.dumps(args, ensure_ascii=False), label or kind, now(), user_id)
    if conn is not None:
        return conn.execute(sql, vals).lastrowid
    with connect() as own:
        return own.execute(sql, vals).lastrowid


def _run(job) -> None:
    args = json.loads(job["args"])
    with connect() as conn:
        conn.execute("UPDATE jobs SET status='running' WHERE id=?", (job["id"],))
    import os
    try:                                   # a tarefa leva as definições atuais do .env (ex.: chave guardada agora)
        from .. import envfile
        from ..config import ROOT
        envfile.refresh_if_changed(ROOT)
    except Exception:  # noqa: BLE001
        pass
    env = {**os.environ, "CARRETOS_USER_ID": str(job["created_by"] or ""), "CARRETOS_JOB_ID": str(job["id"]),
           "CARRETOS_JOB_KIND": job["kind"], "CARRETOS_JOB_ARGS": job["args"]}   # etapas do cartão (progress.py)
    proc = subprocess.run([sys.executable, "-m", "carretos_social", job["kind"], *args],
                          capture_output=True, text=True, env=env)
    log = (proc.stdout + "\n" + "\n".join(l for l in proc.stderr.splitlines()
                                         if "warn" not in l.lower()))[-6000:]
    post = re.findall(r"[Pp]ublica[çc][ãa]o #(\d+)", proc.stdout)
    from ..errors import reason_from_log
    reason = reason_from_log(proc.stdout, proc.stderr, proc.returncode)
    with connect() as conn:
        conn.execute("UPDATE jobs SET status=?, log=?, post_id=?, finished_at=?, reason=?, "
                     "stage=CASE WHEN ?=0 THEN 'pronto' ELSE stage END WHERE id=?",
                     ("done" if proc.returncode == 0 else "failed", log, int(post[-1]) if post else None,
                      datetime.now().isoformat(timespec="seconds"), reason, proc.returncode, job["id"]))


def _worker() -> None:
    while True:
        with connect() as conn:
            job = conn.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY id LIMIT 1").fetchone()
        if job:
            try:
                _run(job)
            except Exception as exc:  # noqa: BLE001
                with connect() as conn:
                    conn.execute("UPDATE jobs SET status='failed', log=?, reason=?, finished_at=? WHERE id=?",
                                 (str(exc), f"Erro interno a correr a tarefa: {str(exc)[:150]}", now(), job["id"]))
        else:
            time.sleep(2)


def start_worker() -> None:
    global _started
    with _lock:
        if not _started:
            with connect() as conn:  # tarefas interrompidas por um reinício voltam à fila
                conn.execute("UPDATE jobs SET status='queued' WHERE status='running'")
            threading.Thread(target=_worker, daemon=True).start()
            _started = True
