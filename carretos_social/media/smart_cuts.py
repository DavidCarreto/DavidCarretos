"""Montagem com cortes inteligentes ao ritmo da música (05/12/2026).

  vídeos e fotos do David → análise de cada clipe (movimento, rosto, voz, nitidez, luz, tremido)
  → batida da música → plano de cortes (1,5–3 s por plano, até 4 s com voz; gancho primeiro; duração pedida)
  → (o David vê o plano) → corta, junta ao ritmo, voz original com legendas e música baixa por baixo,
  música alta nos outros planos.

Tudo corre no servidor (ffmpeg, OpenCV, whisper): sem custo externo.
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np

from .montage_mixed import is_image
from .video_editor import (EditOptions, NoAudio, VideoError, best_frame, normalize_input, probe, render,
                           require_ffmpeg, transcribe)

FPS = 30
SAMPLE_FPS = 5
MIN_SHOT, MAX_SHOT, MAX_VOICE_SHOT = 1.5, 3.0, 4.0
PHOTO_MIN, PHOTO_MAX = 1.5, 2.5
DEFAULT_BEAT = 0.5                      # 120 BPM quando não há música
MUSIC_LOW, MUSIC_HIGH = 0.18, 0.9       # música por baixo da voz / nos outros planos


# ------------------------------------------------------------------ análise de cada clipe
@dataclass
class ClipInfo:
    path: Path                           # ficheiro original
    src: Path                            # cópia normalizada (H.264 30 fps)
    duration: float
    has_audio: bool
    t: np.ndarray = field(default_factory=lambda: np.zeros(0))
    motion: np.ndarray = field(default_factory=lambda: np.zeros(0))
    sharp: np.ndarray = field(default_factory=lambda: np.zeros(0))
    bright: np.ndarray = field(default_factory=lambda: np.zeros(0))
    shake: np.ndarray = field(default_factory=lambda: np.zeros(0))
    face: np.ndarray = field(default_factory=lambda: np.zeros(0))
    words: list[dict] = field(default_factory=list)
    segments: list[dict] = field(default_factory=list)
    still: bool = False                  # «foto com movimento» (quase parado, sem som) → tratado como foto


def _frames(src: Path, info, width: int = 320) -> np.ndarray:
    h = max(2, int(round(width * info.height / max(1, info.width) / 2)) * 2)
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(src), "-vf",
                          f"fps={SAMPLE_FPS},scale={width}:{h},format=gray", "-f", "rawvideo", "-"],
                         capture_output=True, check=True).stdout
    n = len(out) // (width * h)
    return np.frombuffer(out[: n * width * h], dtype=np.uint8).reshape(n, h, width)


def analyze(path: str | Path, transcriber=transcribe, warnings: list | None = None) -> ClipInfo:
    import cv2
    path = Path(path)
    src = normalize_input(path)
    info = probe(src)
    ci = ClipInfo(path=path, src=src, duration=info.duration, has_audio=info.has_audio)
    frames = _frames(src, info)
    n = len(frames)
    if n == 0:
        raise VideoError(f"{path.name}: não consegui ler imagens do vídeo")
    ci.t = np.arange(n) / SAMPLE_FPS
    small = [cv2.resize(f, (160, int(160 * f.shape[0] / f.shape[1]))) for f in frames]
    ci.bright = np.array([float(f.mean()) for f in frames])
    ci.sharp = np.array([float(cv2.Laplacian(f, cv2.CV_64F).var()) for f in frames])
    diffs = [0.0] + [float(np.abs(small[i].astype(np.int16) - small[i - 1]).mean()) for i in range(1, n)]
    ci.motion = np.array(diffs)
    shifts = [(0.0, 0.0)]
    for i in range(1, n):
        (dx, dy), _ = cv2.phaseCorrelate(np.float32(small[i - 1]), np.float32(small[i]))
        shifts.append((dx, dy))
    sh = np.array(shifts)
    jitter = np.zeros(n)
    if n > 2:                             # tremido: a câmara vai e volta (2.ª diferença do deslocamento)
        acc = np.abs(np.diff(sh, n=2, axis=0)).sum(axis=1)
        jitter[1:-1] = acc
    ci.shake = jitter
    casc = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    faces = np.zeros(n)
    for i in range(0, n, 2):              # rosto: de 0,4 em 0,4 s chega
        found = casc.detectMultiScale(frames[i], scaleFactor=1.15, minNeighbors=5, minSize=(28, 28))
        faces[i] = 1.0 if len(found) else 0.0
        if i + 1 < n:
            faces[i + 1] = faces[i]
    ci.face = faces
    if info.has_audio:
        try:
            ci.segments = transcriber(src) or []
        except NoAudio:
            ci.has_audio = False
        except Exception as exc:  # noqa: BLE001  (sem legendas, mas segue)
            if warnings is not None:
                warnings.append(f"{path.name}: voz não analisada ({str(exc).splitlines()[0][:100] if str(exc) else exc.__class__.__name__})")
        ci.words = [w for s in ci.segments for w in s.get("words", [])
                    if w.get("end", 0) > w.get("start", 0)]
    ci.still = (not ci.has_audio) and float(np.percentile(ci.motion, 90)) < 1.2
    return ci


def score_samples(ci: ClipInfo, ref: dict) -> np.ndarray:
    """Pontuação de cada amostra: movimento/ação, rosto e voz contam; escuro, desfocado e tremido descontam."""
    mot = np.clip(ci.motion / max(ref["motion"], 1e-6), 0, 1.3)
    voice = np.zeros(len(ci.t))
    for w in ci.words:
        voice[(ci.t >= w["start"] - 0.1) & (ci.t <= w["end"] + 0.1)] = 1.0
    s = 0.45 * np.minimum(mot, 1.0) + 0.3 * ci.face + 0.45 * voice + 0.1
    s -= np.where(ci.bright < 35, 0.8, 0.0)                               # escuro
    s -= np.where(ci.sharp < 0.3 * ref["sharp"], 0.6, 0.0)                # desfocado
    s -= np.where(ci.shake > ref["shake"], 0.6, 0.0)                      # tremido
    s -= np.where(mot > 1.25, 0.2, 0.0)                                   # mudança brusca (passagem/arrasto)
    return s


def reference(clips: list[ClipInfo]) -> dict:
    vids = [c for c in clips if not c.still and len(c.t)]
    if not vids:
        return {"motion": 1.0, "sharp": 1.0, "shake": 99.0}
    mot = np.concatenate([c.motion for c in vids])
    sharp = np.concatenate([c.sharp for c in vids])
    shake = np.concatenate([c.shake for c in vids])
    return {"motion": float(np.percentile(mot, 90)) or 1.0, "sharp": float(np.median(sharp)) or 1.0,
            "shake": max(6.0, float(np.percentile(shake, 95)))}


def _why(ci: ClipInfo, a: int, b: int, voice: bool) -> str:
    bits = []
    if voice:
        bits.append("voz")
    if ci.face[a:b].mean() > 0.4:
        bits.append("rosto")
    if ci.motion[a:b].mean() > 0.5 * max(1e-6, float(np.percentile(ci.motion, 90))):
        bits.append("movimento")
    return " + ".join(bits) or "melhor parte"


# ------------------------------------------------------------------ batida da música
def beat_grid(music: str | Path | None, sr: int = 22050) -> tuple[float, float]:
    """(duração de uma batida em s, posição da 1.ª batida em s). Sem música: 120 BPM a partir de 0."""
    if not music or not Path(music).exists():
        return DEFAULT_BEAT, 0.0
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(music), "-t", "60", "-ac", "1", "-ar", str(sr),
                          "-f", "s16le", "-"], capture_output=True).stdout
    y = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    hop = 512
    if len(y) < sr * 4:
        return DEFAULT_BEAT, 0.0
    frames = len(y) // hop
    energy = np.array([float(np.sum(y[i * hop:(i + 1) * hop] ** 2)) for i in range(frames)])
    env = np.log1p(energy * 100)
    onset = np.maximum(0.0, np.diff(env, prepend=env[0]))
    onset -= onset.mean()
    fps = sr / hop
    ac = np.correlate(onset, onset, mode="full")[len(onset) - 1:]
    lo, hi = int(fps * 60 / 180), int(fps * 60 / 70)       # 70–180 BPM
    if hi >= len(ac) or lo >= hi:
        return DEFAULT_BEAT, 0.0
    lag = lo + int(np.argmax(ac[lo:hi]))
    beat = lag / fps
    phases = [float(onset[p::lag].sum()) for p in range(lag)]
    first = int(np.argmax(phases)) / fps
    while beat < 0.4:                                       # muito rápido: conta em meias batidas
        beat *= 2
    return round(beat, 4), round(first, 4)


def shot_lengths(beat: float, lo: float = MIN_SHOT, hi: float = MAX_SHOT) -> list[float]:
    """Durações possíveis de um plano em múltiplos inteiros da batida, entre lo e hi."""
    out = [k * beat for k in range(1, 33) if lo - 1e-6 <= k * beat <= hi + 1e-6]
    return out or [max(lo, min(hi, round(lo / beat) * beat or beat))]


# ------------------------------------------------------------------ plano
def _best_window(ci: ClipInfo, s: np.ndarray, length: float, taken: list[tuple[float, float]],
                 gap: float = 0.4) -> tuple[float, float, float] | None:
    """Melhor janela [a, a+length) do clipe que não toca nas já usadas. Devolve (início, fim, pontuação)."""
    if ci.duration < length + 0.05:
        return None
    best = None
    step = 1.0 / SAMPLE_FPS
    a = 0.15 if ci.duration > length + 0.5 else 0.0          # nunca o primeiro instante (arranque morto)
    while a + length <= ci.duration - 0.05:
        b = a + length
        if not any(a < e + gap and b > s0 - gap for s0, e in taken):
            m = (ci.t >= a) & (ci.t < b)
            val = float(s[m].mean()) if m.any() else -9
            if m.any() and (ci.bright[m] < 35).mean() > 0.2:    # janelas com partes escuras ficam de fora
                val = -9 if taken or best is not None else val - 1
            if best is None or val > best[2]:
                best = (a, b, val)
        a += step
    return best


def _voice_in(ci: ClipInfo, a: float, b: float) -> bool:
    return any(w["start"] < b and w["end"] > a for w in ci.words)


def _snap_voice(ci: ClipInfo, a: float, b: float, beat: float) -> tuple[float, float]:
    """Plano com voz: não corta palavras a meio (estica até ao fim da frase, máx. 4 s, em batidas)."""
    ws = [w for w in ci.words if w["start"] < b and w["end"] > a]
    if not ws:
        return a, b
    a2 = min(a, max(0.0, ws[0]["start"] - 0.08))
    end_word = max(w["end"] for w in ws)
    need = max(b, end_word + 0.12) - a2
    k = max(1, math.ceil(need / beat - 1e-6))
    length = min(k * beat, max(shot_lengths(beat, MIN_SHOT, MAX_VOICE_SHOT)))
    if a2 + length > ci.duration:
        a2 = max(0.0, ci.duration - length)
    return a2, a2 + length


def plan_cuts(items: list[str | Path], target: float = 25.0, music: str | Path | None = None,
              transcriber=transcribe, clips: list | None = None) -> dict:
    """Plano de cortes. items pela ordem do David; target em segundos."""
    require_ffmpeg()
    items = [Path(i) for i in items]
    missing = [i.name for i in items if not i.exists()]
    if missing:
        raise VideoError("Ficheiro não encontrado: " + ", ".join(missing))
    if not 2 <= len(items) <= 12:
        raise VideoError(f"A montagem com cortes junta 2 a 12 vídeos e fotos (recebi {len(items)}).")
    target = max(8.0, min(90.0, float(target)))
    warnings: list[str] = []
    beat, first_beat = beat_grid(music)
    analyzed: list[ClipInfo | None] = list(clips) if clips is not None else \
        [None if is_image(p) else analyze(p, transcriber, warnings) for p in items]
    ref = reference([c for c in analyzed if c])
    photo_len = min(shot_lengths(beat, PHOTO_MIN, PHOTO_MAX), key=lambda x: abs(x - 2.0))
    shots = shot_lengths(beat)
    scores = {i: score_samples(c, ref) for i, c in enumerate(analyzed) if c and not c.still}

    cuts: list[dict] = []
    taken: dict[int, list[tuple[float, float]]] = {i: [] for i in range(len(items))}

    def add_video_cut(i: int, length: float) -> dict | None:
        ci = analyzed[i]
        w = _best_window(ci, scores[i], length, taken[i])
        if w is None:
            if ci.duration >= MIN_SHOT * 0.9 and not taken[i]:   # clipe curto: usa-o todo (em batidas)
                k = max(1, int(ci.duration / beat))
                w = (0.0, k * beat, float(scores[i].mean()))
            else:
                return None
        a, b, val = w
        voice = _voice_in(ci, a, b)
        if voice:
            a, b = _snap_voice(ci, a, b, beat)
        taken[i].append((a, b))
        ia, ib = int(a * SAMPLE_FPS), max(int(a * SAMPLE_FPS) + 1, int(b * SAMPLE_FPS))
        return {"item": i, "ficheiro": items[i].name, "tipo": "vídeo", "de": round(a, 2), "ate": round(b, 2),
                "dur": round(b - a, 3), "voz": voice, "score": round(val, 3), "motivo": _why(ci, ia, ib, voice)}

    # 1) cada peça entra pelo menos uma vez
    for i, p in enumerate(items):
        ci = analyzed[i]
        if ci is None or ci.still:
            kind = "foto" if ci is None else "foto com movimento"
            if ci is not None:
                warnings.append(f"{p.name}: quase parado e sem som — tratado como foto ({photo_len:.1f} s)")
            cuts.append({"item": i, "ficheiro": p.name, "tipo": kind, "de": 0.0, "ate": round(photo_len, 2),
                         "dur": round(photo_len, 3), "voz": False, "score": 0.15, "motivo": "foto com zoom lento"})
            continue
        best = max(shots, key=lambda L: (_best_window(ci, scores[i], L, []) or (0, 0, -9))[2] - 0.02 * L)
        c = add_video_cut(i, best)
        if c:
            cuts.append(c)
        else:
            warnings.append(f"{p.name}: demasiado curto, ficou de fora")
    if not any(c["tipo"] == "vídeo" for c in cuts):
        raise VideoError("Preciso de pelo menos um vídeo com imagem a mexer (só fotos: use «Carrossel»).")

    def total() -> float:
        return sum(c["dur"] for c in cuts)

    # 2) mais cortes dos clipes longos e bons até chegar à duração pedida
    guard = 0
    while total() < target - beat * 1.5 and guard < 60:
        guard += 1
        best = None
        for i in scores:
            used = len(taken[i])
            for L in shots:
                w = _best_window(analyzed[i], scores[i], L, taken[i])
                if w and w[2] >= 0.2:                              # só cortes que valem a pena
                    val = w[2] - 0.12 * used                       # espalha pelos vários clipes
                    if best is None or val > best[0]:
                        best = (val, i, L)
        if best is None:
            break
        c = add_video_cut(best[1], best[2])
        if c:
            cuts.append(c)
    # 3) passou muito: tira os piores (fora o gancho e a última foto de cada peça)
    while total() > target + beat * 1.5 and len(cuts) > 2:
        counts = {}
        for c in cuts:
            counts[c["item"]] = counts.get(c["item"], 0) + 1
        removable = [c for c in cuts if counts[c["item"]] > 1] or [c for c in cuts if c["tipo"] != "vídeo"] or cuts
        worst = min(removable, key=lambda c: c["score"])
        cuts.remove(worst)
        if worst["tipo"] == "vídeo":
            taken[worst["item"]] = [(s, e) for s, e in taken[worst["item"]]
                                    if not (abs(s - worst["de"]) < 1e-6)]
        if len(cuts) <= 2:
            break

    # 4) ordem: o gancho (plano mais forte, de preferência com voz ou rosto) primeiro; o resto pela ordem do David
    vids = [c for c in cuts if c["tipo"] == "vídeo"]
    hook = max(vids, key=lambda c: c["score"] + (0.15 if c["voz"] else 0) + (0.1 if "rosto" in c["motivo"] else 0))
    rest = sorted([c for c in cuts if c is not hook], key=lambda c: (c["item"], c["de"]))
    cuts = [hook, *rest]
    hook["gancho"] = True
    # 5) acerta a duração esticando/encurtando planos de vídeo sem voz (sempre em batidas, sem sobrepor)
    opts = shot_lengths(beat, MIN_SHOT, MAX_SHOT + beat)
    for c in reversed(cuts):
        diff = target - total()
        if abs(diff) < beat * 0.99:
            break
        if c["tipo"] != "vídeo" or c["voz"]:
            continue
        ci = analyzed[c["item"]]
        others = [(o["de"], o["ate"]) for o in cuts if o is not c and o["item"] == c["item"] and o["tipo"] == "vídeo"]
        for new in sorted(opts, key=lambda L: abs(L - (c["dur"] + diff))):
            end = c["de"] + new
            if end <= ci.duration and not any(c["de"] < e and end > s0 for s0, e in others):
                c["dur"], c["ate"] = round(new, 3), round(end, 2)
                break
    if total() < target - beat * 2:
        warnings.append(f"Só há material bom para {total():.0f} s (pedido {target:.0f} s)")
    t = 0.0
    for n, c in enumerate(cuts, 1):
        c["n"], c["inicio"] = n, round(t, 2)
        t += c["dur"]
    return {"cuts": cuts, "total": round(t, 2), "target": target, "beat": beat, "first_beat": first_beat,
            "bpm": round(60 / beat, 1), "music": str(music) if music else "", "items": [str(p) for p in items],
            "warnings": list(dict.fromkeys(warnings))}


def plan_table(plan: dict) -> str:
    lines = [f"{'#':>2}  {'peça':28} {'de–até':>13} {'dur.':>5}  notas"]
    for c in plan["cuts"]:
        rng = "—" if c["tipo"] != "vídeo" else f"{c['de']:.1f}–{c['ate']:.1f} s"
        notes = ("GANCHO · " if c.get("gancho") else "") + (c["tipo"] if c["tipo"] != "vídeo" else c["motivo"])
        lines.append(f"{c['n']:>2}  {c['ficheiro'][:28]:28} {rng:>13} {c['dur']:>4.1f}s  {notes}")
    lines.append(f"Total: {plan['total']:.1f} s (pedido {plan['target']:.0f} s) · música {plan['bpm']:.0f} BPM, "
                 f"planos cortados na batida")
    return "\n".join(lines)


# ------------------------------------------------------------------ guardar / ler planos
def plans_dir() -> Path:
    from ..config import DATA_DIR
    d = DATA_DIR / "planos_cortes"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_plan(plan: dict) -> int:
    d = plans_dir()
    ids = [int(p.stem) for p in d.glob("*.json") if p.stem.isdigit()]
    pid = max(ids, default=0) + 1
    import os
    uid = os.environ.get("CARRETOS_USER_ID", "")
    plan = {**plan, "id": pid, "criado": datetime.now().isoformat(timespec="seconds"),
            "user_id": int(uid) if uid.isdigit() else plan.get("user_id")}
    (d / f"{pid}.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1))
    return pid


def latest_plan(user_id: int | None = None) -> dict | None:
    ids = sorted((int(p.stem) for p in plans_dir().glob("*.json") if p.stem.isdigit()), reverse=True)
    for i in ids:
        plan = load_plan(i)
        if plan and (user_id is None or plan.get("user_id") in (None, user_id)):
            return plan
    return None


def load_plan(pid: int) -> dict | None:
    p = plans_dir() / f"{int(pid)}.json"
    return json.loads(p.read_text()) if p.exists() else None


# ------------------------------------------------------------------ render
def _frames_of(sec: float) -> int:
    return max(1, int(round(sec * FPS)))


def _video_part(src: Path, start: float, nframes: int, out: Path, W: int, H: int, fill: str) -> None:
    if fill == "crop":
        vf = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps={FPS}"
    else:
        vf = (f"split[a][b];[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=30:3[bg];"
              f"[b]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,"
              f"setsar=1,fps={FPS}")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-i", str(src), "-filter_complex",
                    f"[0:v]{vf},tpad=stop_mode=clone:stop_duration=1,format=yuv420p[v]", "-map", "[v]",
                    "-frames:v", str(nframes), "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
                    "-r", str(FPS), str(out)], check=True)


def _photo_part(img: Path, nframes: int, out: Path, W: int, H: int, n: int) -> None:
    z = f"1+0.10*on/{nframes}" if n % 2 == 0 else f"1.10-0.10*on/{nframes}"
    vf = (f"scale={W * 2}:{H * 2}:force_original_aspect_ratio=increase,crop={W * 2}:{H * 2},"
          f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={nframes}:s={W}x{H}:fps={FPS},"
          f"setsar=1,format=yuv420p")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(img), "-vf", vf, "-frames:v", str(nframes),
                    "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-r", str(FPS), str(out)],
                   check=True)


def _still_frame(src: Path, out: Path) -> Path:
    d = probe(src).duration
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{d / 2:.2f}", "-i", str(src), "-frames:v", "1",
                    "-q:v", "2", str(out)], check=True)
    return out


def render_plan(plan: dict, out_dir: str | Path, *, width: int = 1080, height: int = 1920, music: bool = True,
                subtitles: bool = True, fill: str = "crop", max_seconds: float | None = None,
                transcriber=transcribe) -> dict:
    require_ffmpeg()
    items = [Path(p) for p in plan["items"]]
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="cortes_"))
    W, H = width, height
    parts, audio_parts, subs, voice_spans = [], [], [], []
    seg_cache: dict[int, list[dict]] = {}
    t_frames, cum = 0, 0.0
    first_video = None
    for k, c in enumerate(plan["cuts"]):
        src_item = items[c["item"]]
        start_t = t_frames / FPS
        cum += c["dur"]
        end_frames = max(t_frames + 1, int(round(cum * FPS)))   # cortes no frame certo da batida (sem deriva)
        nf = end_frames - t_frames
        dur = nf / FPS
        part = tmp / f"v{k:02d}.mp4"
        if c["tipo"] == "foto":
            _photo_part(src_item, nf, part, W, H, k)
        elif c["tipo"] == "foto com movimento":
            src = normalize_input(src_item)
            _photo_part(_still_frame(src, tmp / f"s{k}.jpg"), nf, part, W, H, k)
        else:
            src = normalize_input(src_item)
            _video_part(src, c["de"], nf, part, W, H, fill)
            first_video = first_video or part
        apart = tmp / f"a{k:02d}.wav"
        if c.get("voz"):
            src = normalize_input(src_item)
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{c['de']:.3f}", "-i", str(src), "-vn",
                            "-af", f"aresample=48000,aformat=channel_layouts=stereo,apad,atrim=0:{dur:.4f},"
                            f"afade=t=in:d=0.04,afade=t=out:st={max(0.0, dur - 0.06):.4f}:d=0.06",
                            "-ar", "48000", "-ac", "2", str(apart)], check=True)
            voice_spans.append((start_t, start_t + dur))
            if subtitles:
                if c["item"] not in seg_cache:
                    try:
                        seg_cache[c["item"]] = transcriber(src) or []
                    except Exception:  # noqa: BLE001
                        seg_cache[c["item"]] = []
                from .montage import _words_in
                subs += _words_in(seg_cache[c["item"]], c["de"], c["de"] + dur, start_t - c["de"])
        else:
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                            "-t", f"{dur:.4f}", str(apart)], check=True)
        parts.append(part)
        audio_parts.append(apart)
        t_frames = end_frames
    total = t_frames / FPS
    lst = tmp / "v.txt"
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts))
    video = tmp / "video.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy",
                    str(video)], check=True)
    alst = tmp / "a.txt"
    alst.write_text("".join(f"file '{p.as_posix()}'\n" for p in audio_parts))
    voice = tmp / "voz.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(alst), "-c", "copy",
                    str(voice)], check=True)
    mix = tmp / "mix.wav"
    track = Path(plan["music"]) if music and plan.get("music") and Path(plan["music"]).exists() else None
    if track:
        cond = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in voice_spans) or "0"
        offset = plan.get("first_beat", 0.0)            # a 1.ª batida cai no 1.º corte
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(voice), "-ss", f"{offset:.3f}", "-stream_loop",
                        "-1", "-i", str(track), "-filter_complex",
                        f"[1:a]aresample=48000,aformat=channel_layouts=stereo,"
                        f"volume='if({cond},{MUSIC_LOW},{MUSIC_HIGH})':eval=frame,"
                        f"afade=t=out:st={max(0.0, total - 0.8):.3f}:d=0.8[m];"
                        f"[0:a][m]amix=inputs=2:duration=first:normalize=0[out]", "-map", "[out]",
                        "-t", f"{total:.4f}", "-ar", "48000", "-ac", "2", str(mix)], check=True)
    else:
        shutil.copy(voice, mix)
    timeline = tmp / "timeline.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-i", str(mix), "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", str(timeline)], check=True)
    stem = f"cortes_{items[0].stem}"[:50]
    final = out_dir / f"{stem}_{W}x{H}.mp4"
    render(timeline, final, EditOptions(width=W, height=H, fill="crop", subtitles=subs if subs else None,
                                        music=None, max_seconds=max_seconds))
    frame = best_frame(first_video or parts[0], out_dir / f"{stem}_frame.jpg", samples=8)
    res = {"video": str(final), "cover_frame": str(frame), "duration": round(probe(final).duration, 2),
           "subtitles": len(subs), "music": track.name if track else "", "voice_spans": voice_spans,
           "cuts": plan["cuts"]}
    shutil.rmtree(tmp, ignore_errors=True)
    return res


def pick_music() -> Path | None:
    from .video_editor import EditOptions as _E, _pick_music
    try:
        return _pick_music(_E(music="auto"))
    except Exception:  # noqa: BLE001
        return None
