"""Ditado por microfone, escrito ENQUANTO se fala (Assistente e Criar).

Antes, a cada 3 s o servidor voltava a transcrever a gravação inteira desde o início e, ao parar, transcrevia tudo
outra vez: numa conversa de 30 s ficava 10–15 s «a escrever». Agora cada gravação tem uma sessão: as frases já
acabadas ficam guardadas e só o que falta é ouvido de novo. Ao parar, só se transcrevem os últimos segundos.

Tudo corre no servidor (faster-whisper); o áudio não sai daqui e não é guardado em disco depois do pedido.
"""
from __future__ import annotations

import re
import threading
import time

SR = 16000
MIN_NEW_S = 1.5        # menos do que isto de áudio novo: não vale a pena transcrever na pré-visualização
KEEP_TAIL_S = 1.2      # as frases que acabam mais perto do fim do que isto ainda podem continuar: não se guardam
FORCE_COMMIT_S = 18.0  # se ninguém fizer pausa, guarda-se na mesma (para o resto não crescer sem fim)
EXPIRE_S = 15 * 60

_SESSIONS: dict[str, dict] = {}
_LOCK = threading.Lock()
_ID = re.compile(r"^[A-Za-z0-9_-]{8,40}$")


def valid_id(sid: str) -> bool:
    return bool(sid and _ID.match(sid))


def _session(sid: str) -> dict:
    now = time.time()
    with _LOCK:
        for k in [k for k, v in _SESSIONS.items() if now - v["used"] > EXPIRE_S]:
            _SESSIONS.pop(k, None)
        s = _SESSIONS.setdefault(sid, {"cut": 0, "texts": [], "tail": "", "used": now, "lock": threading.Lock(),
                                       "done": False})
        s["used"] = now
        return s


def _join(parts: list[str]) -> str:
    return re.sub(r"\s+", " ", " ".join(p for p in parts if p)).strip()


def step(sid: str, audio, final: bool, segmenter) -> dict:
    """Uma passagem: `audio` é a gravação TODA até agora (float32, 16 kHz). Devolve {"texto", "final"}.
    `segmenter(audio) -> [(início, fim, texto)]` (em segundos, relativos ao pedaço dado)."""
    s = _session(sid)
    with s["lock"]:                      # pré-visualização e final da mesma gravação: um de cada vez, por ordem
        if s["done"]:
            return {"texto": _join(s["texts"]), "final": True}
        cut = min(s["cut"], len(audio))
        pending = audio[cut:]
        dur = len(pending) / SR
        if not final and dur - s.get("seen", 0.0) < MIN_NEW_S and s.get("seen"):
            return {"texto": _join(s["texts"] + [s["tail"]]), "final": False}
        segs = segmenter(pending) if dur > 0.25 else []
        if final:
            s["texts"].extend(t for _, _, t in segs)
            s["done"] = True
            with _LOCK:
                _SESSIONS.pop(sid, None)
            return {"texto": _join(s["texts"]), "final": True}
        # guarda as frases acabadas; a última (ou as que acabam mesmo no fim) ainda podem mudar
        keep = 0
        for i, (_, end, _) in enumerate(segs):
            if i < len(segs) - 1 and end <= dur - KEEP_TAIL_S:
                keep = i + 1
        if keep == 0 and segs and dur >= FORCE_COMMIT_S:
            keep = max(1, len(segs) - 1) if len(segs) > 1 else 1
        if keep:
            end = segs[keep - 1][1]
            nxt = segs[keep][0] if keep < len(segs) else end
            cut_s = (end + max(end, nxt)) / 2              # corta a meio da pausa entre frases, nunca numa palavra
            s["texts"].extend(t for _, _, t in segs[:keep])
            s["cut"] = cut + int(cut_s * SR)
            s["seen"] = dur - cut_s
        else:
            s["seen"] = dur
        s["tail"] = _join([t for _, _, t in segs[keep:]])
        return {"texto": _join(s["texts"] + [s["tail"]]), "final": False}
