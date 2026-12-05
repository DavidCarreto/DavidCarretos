"""Motivo de uma falha numa frase clara (para «Tarefas» e para o Assistente), além do registo técnico."""
from __future__ import annotations

import re
import subprocess

REASON_PREFIX = "MOTIVO: "
WARNING_PREFIX = "AVISO: "


def _file_in(cmd) -> str:
    try:
        args = list(cmd)
        i = args.index("-i")
        return str(args[i + 1]).rsplit("/", 1)[-1]
    except (ValueError, IndexError, TypeError):
        return ""


def explain(exc: BaseException) -> str:
    """Frase curta em português de Portugal a partir de uma exceção."""
    from .media.video_editor import NoAudio, VideoError
    if isinstance(exc, NoAudio):
        return str(exc)
    if isinstance(exc, subprocess.CalledProcessError):
        name = _file_in(exc.cmd)
        err = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        if exc.returncode == 234 or "does not contain any stream" in err:
            return f"{name or 'Um dos ficheiros'} não tem som — o passo que precisava do som falhou"
        if "Invalid data found" in err or "moov atom not found" in err:
            return f"{name or 'Um dos ficheiros'} está danificado ou num formato que não consigo ler"
        if "No space left" in err:
            return "O disco do servidor está cheio"
        return f"O ffmpeg falhou a tratar {name or 'um ficheiro'} (código {exc.returncode})"
    msg = str(exc).strip()
    if isinstance(exc, VideoError):
        if "No space left" in msg:
            return "O disco do servidor está cheio"
        if "não tem faixa de vídeo" in msg:
            return msg.splitlines()[0]
        first = msg.splitlines()[0]
        return first if len(first) < 200 else first[:200] + "…"
    if isinstance(exc, FileNotFoundError):
        return f"Ficheiro não encontrado: {getattr(exc, 'filename', '') or msg}"
    if isinstance(exc, MemoryError):
        return "O servidor ficou sem memória a tratar o vídeo"
    first = msg.splitlines()[0] if msg else exc.__class__.__name__
    return first[:200]


def reason_from_log(stdout: str, stderr: str, returncode: int) -> str:
    """Motivo guardado na tarefa: a linha MOTIVO (falhas), os AVISOS (tarefas prontas com avisos) ou, numa falha
    sem linha MOTIVO, a última linha do erro."""
    lines = (stdout + "\n" + stderr).splitlines()
    reasons = [l[len(REASON_PREFIX):].strip() for l in lines if l.startswith(REASON_PREFIX)]
    warnings = list(dict.fromkeys(l[len(WARNING_PREFIX):].strip() for l in lines if l.startswith(WARNING_PREFIX)))
    if returncode != 0:
        if reasons:
            return reasons[-1]
        tail = [l.strip() for l in stderr.splitlines() if l.strip() and "warn" not in l.lower()]
        if tail:
            last = re.sub(r"^[\w.]+(Error|Exception|Exit): ", "", tail[-1])
            return last[:200]
        return "A tarefa falhou sem mensagem (ver detalhes)"
    return "; ".join(warnings)[:400]
