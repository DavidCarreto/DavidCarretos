"""Música nas publicações já criadas (pedido do David, 14/12/2026).

Uma story de imagem, ou um vídeo criado «sem música», pergunta antes de aprovar se é para ir assim. No próprio
cartão de «Para aprovar» (e na página da publicação) há a escolha «🎵 Música» ao lado do «✓ Aprovar»:
- deixar «Sem música» → o «✓ Aprovar» pede confirmação («Vai sem música. Aprovar assim?»);
- escolher uma faixa ou categoria → o Studio junta a música (story → vídeo 9:16 com a imagem parada; vídeo → música
  por baixo do som que já tem) numa tarefa e aprova no fim, se a publicação estiver pronta.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

VIDEO_EXT = (".mp4", ".mov", ".m4v", ".webm")
VIDEO_FORMATS = ("reel", "video", "short")


def _extra(row) -> dict:
    try:
        return json.loads(row["script"] or "{}") or {}
    except (ValueError, TypeError, KeyError, IndexError):
        return {}


def without_music(conn, row) -> bool:
    """A publicação vai sem música? Story de imagem (sem vídeo) ou vídeo criado com «sem música»."""
    from .db import media_paths
    fmt = row["format"] or ""
    paths = media_paths(conn, json.loads(row["media_ids"] or "[]"))
    if not paths:
        return False
    first_video = str(paths[0]).lower().endswith(VIDEO_EXT)
    if fmt == "story":
        return not first_video
    if fmt in VIDEO_FORMATS and first_video:
        return _extra(row).get("musica") == "sem música"
    return False


def mix_under(video: str | Path, music: str | Path, out: str | Path, start: float = 0.0,
              volume: float = 0.14) -> Path:
    """Música por baixo do som do vídeo (voz em cima); sem som original, a música fica como som principal."""
    from .media.video_editor import probe
    info = probe(video)
    dur = float(info.duration or 0) or 30.0
    fade = min(1.5, dur / 6)
    has_audio = bool(getattr(info, "has_audio", True))
    out = Path(out)
    if has_audio:
        filt = (f"[1:a]volume={volume},afade=t=in:d=0.5,afade=t=out:st={max(0.0, dur - fade):.2f}:d={fade:.2f}[m];"
                f"[0:a][m]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]")
    else:
        filt = f"[1:a]afade=t=in:d=0.4,afade=t=out:st={max(0.0, dur - fade):.2f}:d={fade:.2f}[a]"
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(video), "-ss", f"{max(0.0, start):.2f}", "-i", str(music),
           "-filter_complex", filt, "-map", "0:v", "-map", "[a]", "-t", f"{dur:.2f}", "-c:v", "copy",
           "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out)]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"não consegui juntar a música: {res.stderr[-300:]}")
    return out


def add_music(conn, post_id: int, choice: str, seconds: int = 15) -> str:
    """Junta a música escolhida à publicação (rascunho). Devolve o título da faixa usada."""
    from datetime import datetime
    from .db import add_media, get_post, media_paths, update_post
    from .media import music_library as ml, story
    row = get_post(conn, post_id)
    if not row:
        raise ValueError(f"A publicação #{post_id} não existe.")
    if not without_music(conn, row):
        raise ValueError(f"A publicação #{post_id} já tem música (ou não é uma story/vídeo).")
    stamp = f"{datetime.now():%Y%m%d_%H%M%S_%f}"
    track_file, track = ml.resolve(choice or "impacto", seed=stamp)
    if track_file == "auto":
        track_file, track = ml.resolve("impacto", seed=stamp)
    if not track_file:
        raise ValueError("Escolheste «sem música»: não há nada a juntar.")
    extra = _extra(row)
    src = media_paths(conn, json.loads(row["media_ids"] or "[]"))[0]
    title = (track or {}).get("title") or Path(track_file).stem
    if row["format"] == "story":
        secs = max(story.STORY_SECONDS[0], min(story.STORY_SECONDS[1], int(seconds or 15)))
        start = ml.story_start(track, secs)
        out = story.to_video(src, track_file, Path(src).with_name(f"{Path(src).stem}_musica_{stamp}.mp4"), secs,
                             start)
        img_id = json.loads(row["media_ids"])[0]
        vid = add_media(conn, "video", str(out), img_id, {"account": row["account_id"], "story": True})
        st = extra.get("story") or {}
        st["musica"] = {"id": (track or {}).get("id"), "titulo": title, "inicio": start, "segundos": secs}
        extra["story"] = st
        update_post(conn, post_id, media_ids=[vid], cover_id=img_id, script=json.dumps(extra, ensure_ascii=False),
                    _note=f"Música junta: {title} ({secs} s)")
    else:
        start = ml.story_start(track, 30)
        out = mix_under(src, track_file, Path(src).with_name(f"{Path(src).stem}_musica_{stamp}.mp4"), start)
        vid = add_media(conn, "video", str(out), json.loads(row["media_ids"])[0], {"account": row["account_id"]})
        extra["musica"] = title
        update_post(conn, post_id, media_ids=[vid], script=json.dumps(extra, ensure_ascii=False),
                    _note=f"Música junta: {title}")
    return title
