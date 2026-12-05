"""Montagem mista: 3–8 vídeos e fotos escolhidos pelo David → um só Reel/Short/TikTok (9:16).

  • ordem dada pelo David;
  • vídeos com o som original (os que não têm som entram com silêncio, sem falhar); quando há voz, cortam-se os
    tempos mortos do início e do fim;
  • fotos 2–3 s com movimento suave (zoom lento);
  • transições simples (fundido de 0,3 s);
  • legendas onde há voz; música opcional por baixo; assinatura da marca (render).

Tudo é feito no servidor com ffmpeg/whisper: não tem custo externo (só o texto da legenda, pela IA, se pedido).
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from . import stock
from .montage import FPS, _norm_clip, _words_in
from .video_editor import (EditOptions, NoAudio, VideoError, best_frame, detect_speech, normalize_input, probe,
                           render, require_ffmpeg, transcribe)

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".bmp"}
MIN_ITEMS, MAX_ITEMS = 3, 8
PHOTO_SECONDS = 2.5
TRANSITION = 0.3


def is_image(path: str | Path) -> bool:
    return Path(path).suffix.lower() in IMAGE_EXT


def _photo_clip(img: Path, seconds: float, out: Path, W: int, H: int, n: int) -> Path:
    """Foto com movimento suave (zoom lento, alterna a entrar e a sair) e faixa de silêncio para se juntar."""
    frames = int(round(seconds * FPS))
    z = f"1+0.08*on/{frames}" if n % 2 == 0 else f"1.08-0.08*on/{frames}"
    vf = (f"scale={W * 2}:{H * 2}:force_original_aspect_ratio=increase,crop={W * 2}:{H * 2},"
          f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS},"
          f"setsar=1,format=yuv420p")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(img), "-f", "lavfi", "-i",
                    "anullsrc=r=48000:cl=stereo", "-filter_complex", f"[0:v]{vf}[v]", "-map", "[v]", "-map", "1:a",
                    "-t", f"{seconds:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
                    "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", str(out)], check=True)
    return out


def _join(parts: list[Path], durs: list[float], out: Path, t: float) -> Path:
    """Junta com fundidos (xfade/acrossfade). Com uma só peça, copia."""
    if len(parts) == 1:
        shutil.copy(parts[0], out)
        return out
    inputs, graph = [], []
    for p in parts:
        inputs += ["-i", str(p)]
    for k in range(len(parts)):
        graph.append(f"[{k}:v]settb=AVTB,fps={FPS},format=yuv420p[v{k}]")
        graph.append(f"[{k}:a]aresample=48000,aformat=channel_layouts=stereo[a{k}]")
    lv, la, acc = "[v0]", "[a0]", durs[0]
    for k in range(1, len(parts)):
        off = max(0.0, acc - t)
        graph.append(f"{lv}[v{k}]xfade=transition=fade:duration={t:.3f}:offset={off:.3f}[xv{k}]")
        graph.append(f"{la}[a{k}]acrossfade=d={t:.3f}[xa{k}]")
        lv, la = f"[xv{k}]", f"[xa{k}]"
        acc = acc + durs[k] - t
    subprocess.run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(graph), "-map", lv,
                    "-map", la, "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", str(out)], check=True)
    return out


def montage_mixed(items: list[str | Path], out_dir: str | Path, *, width: int = 1080, height: int = 1920,
                  music: str | None = "auto", subtitles: bool = True, max_seconds: float | None = None,
                  clip_max: float | None = None, photo_seconds: float = PHOTO_SECONDS, fill: str = "blur",
                  transcriber=transcribe) -> dict:
    require_ffmpeg()
    items = [Path(i) for i in items]
    if not MIN_ITEMS <= len(items) <= MAX_ITEMS:
        raise VideoError(f"A montagem mista junta {MIN_ITEMS} a {MAX_ITEMS} vídeos e fotos (recebi {len(items)}).")
    missing = [i.name for i in items if not i.exists()]
    if missing:
        raise VideoError("Ficheiro não encontrado: " + ", ".join(missing))
    photo_seconds = max(2.0, min(3.0, photo_seconds))
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="mista_"))
    W, H = width, height
    result: dict = {"steps": [], "warnings": [], "items": [], "transcripts": []}
    parts, durs, subs, offset = [], [], [], 0.0
    first_video = None
    for n, item in enumerate(items):
        if is_image(item):
            part = _photo_clip(item, photo_seconds, tmp / f"p{n:02d}.mp4", W, H, n)
            d = probe(part).duration
            result["items"].append({"ficheiro": item.name, "tipo": "foto", "segundos": round(d, 1)})
            result["steps"].append(f"{item.name}: foto {d:.1f} s com zoom lento")
        else:
            src = normalize_input(item)
            info = probe(src)
            segs: list[dict] = []
            if info.has_audio and subtitles:
                try:
                    segs = transcriber(src)
                except NoAudio as exc:
                    result["warnings"].append(str(exc).replace(src.name, item.name))
                except Exception as exc:  # noqa: BLE001  (nunca falhar por causa das legendas)
                    result["warnings"].append(f"{item.name}: legendas não geradas "
                                              f"({str(exc).splitlines()[0][:120] if str(exc) else exc.__class__.__name__})")
            elif not info.has_audio:
                result["warnings"].append(f"{item.name} não tem som — entra com silêncio e sem legendas")
            start, end = 0.0, info.duration
            if info.has_audio:                    # tira os tempos mortos do início e do fim (só pela voz)
                ranges = detect_speech(src)
                if ranges:
                    start, end = max(0.0, ranges[0][0] - 0.15), min(info.duration, ranges[-1][1] + 0.25)
            if clip_max and end - start > clip_max:
                end = start + clip_max
            part = _norm_clip(src, start, end, tmp / f"p{n:02d}.mp4", W, H, fill)
            d = probe(part).duration
            subs += _words_in(segs, start, end, offset - start)
            first_video = first_video or part
            result["items"].append({"ficheiro": item.name, "tipo": "vídeo", "segundos": round(d, 1),
                                    "som": info.has_audio, "de": round(start, 1), "ate": round(end, 1)})
            result["transcripts"].append({"ficheiro": item.name,
                                          "texto": " ".join(s["text"] for s in segs if s.get("text"))[:600]})
            result["steps"].append(f"{item.name}: vídeo {d:.1f} s" + ("" if info.has_audio else " (sem som)")
                                   + (f", {len(segs)} frases legendadas" if segs else ""))
        parts.append(part)
        durs.append(d)
        offset += d - (TRANSITION if n < len(items) - 1 else 0.0)
    timeline = _join(parts, durs, tmp / "timeline.mp4", TRANSITION)
    result["steps"].append(f"{len(items)} peças juntas com fundidos de {TRANSITION:.1f} s")

    stem = f"mista_{items[0].stem}"[:50]
    final = out_dir / f"{stem}_{W}x{H}.mp4"
    render(timeline, final, EditOptions(width=W, height=H, fill="crop", subtitles=subs if subs else None,
                                        music=music, max_seconds=max_seconds))
    frame_src = first_video or parts[0]
    frame = best_frame(frame_src, out_dir / f"{stem}_frame.jpg", samples=10)
    result.update(video=str(final), cover_frame=str(frame), duration=round(probe(final).duration, 2),
                  subtitles=len(subs), music=bool(music))
    result["warnings"] = list(dict.fromkeys(result["warnings"]))
    shutil.rmtree(tmp, ignore_errors=True)
    return result


def uploads_list(kind: str = "any") -> list[dict]:
    """Ficheiros carregados no Studio (DATA_DIR/uploads/<data>/), mais recentes primeiro."""
    from ..config import DATA_DIR
    root = DATA_DIR / "uploads"
    out = []
    if root.exists():
        for f in sorted(root.glob("*/*"), key=lambda p: p.stat().st_mtime, reverse=True):
            if not f.is_file() or f.name.startswith(".") or f.name.endswith(".part.mp4"):
                continue
            img = is_image(f)
            vid = f.suffix.lower() in stock.VIDEO_EXT
            if not (img or vid) or (kind == "image" and not img) or (kind == "video" and not vid):
                continue
            out.append({"ficheiro": f"{f.parent.name}/{f.name}", "nome": f.name, "tipo": "foto" if img else "vídeo",
                        "mb": round(f.stat().st_size / 1e6, 1), "path": str(f)})
    return out


def resolve_upload(ref: str) -> Path | None:
    """«20261205_090746/130617.mp4», «130617.mp4» ou caminho absoluto dentro das pastas do Studio → ficheiro."""
    from ..config import DATA_DIR
    root = (DATA_DIR / "uploads").resolve()
    ref = (ref or "").strip()
    if not ref:
        return None
    p = Path(ref)
    cand = p if p.is_absolute() else root / ref
    try:
        cand = cand.resolve()
    except OSError:
        return None
    if cand.is_file() and (root in cand.parents or any(d.resolve() in cand.parents for d in stock.own_dirs()
                                                         if d.exists())):
        return cand
    if "/" not in ref:                            # só o nome: o mais recente com esse nome
        for u in uploads_list():
            if u["nome"] == ref:
                return Path(u["path"])
    return None
