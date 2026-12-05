"""Montagem com cortes NA BATIDA da música (05/12/2026, 2.ª versão depois do #117/#118).

  vídeos e fotos do David → análise de cada clipe (movimento, nitidez, luz, tremido, rosto; voz e voz de
  criança) → faixa «Impacto» (BPM, batidas e drop já analisados) → plano em batidas inteiras:
    • a música começa no momento forte (drop) e o 1.º corte cai nele;
    • os 2–3 primeiros cortes têm 2 batidas; depois alternam 4 e 2; fotos 2 batidas com zoom suave;
    • cada mudança de imagem cai numa batida (frames arredondados: erro ≤ 17 ms);
    • a duração total fecha numa frase musical (múltiplo de 16 ou 8 batidas), com fade de 0,3 s.
  Som:
    • «musica» (por omissão): só música. O som dos vídeos fica desligado e não há legendas de fala.
    • «voz»: música + voz original em no máximo 2 cortes de 3–4 s com uma frase completa (alinhada pela
      transcrição, nunca a meio de uma palavra). A música baixa para −18 dB nesses cortes.
Tudo corre no servidor (ffmpeg, OpenCV, whisper): sem custo externo.
"""
from __future__ import annotations

import json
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
DEFAULT_BPM = 120.0                    # sem música
VOICE_MIN, VOICE_MAX = 3.0, 4.3        # cortes com voz: 3–4 s
MAX_VOICE_CUTS = 2
MUSIC_UNDER_VOICE_DB = -18.0
END_FADE = 0.3
SOUND_MODES = {"musica": "Só música (recomendado)", "voz": "Música + voz original"}
CHILD_F0 = 285.0                       # Hz: acima disto, em mediana, é provavelmente voz de criança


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
    child_voice: bool = False

    def to_json(self) -> dict:
        return {"path": str(self.path), "src": str(self.src), "duration": self.duration,
                "has_audio": self.has_audio, "still": self.still, "child_voice": self.child_voice,
                "segments": self.segments,
                **{k: [round(float(x), 3) for x in getattr(self, k)] for k in
                   ("t", "motion", "sharp", "bright", "shake", "face")}}

    @classmethod
    def from_json(cls, d: dict) -> "ClipInfo":
        ci = cls(path=Path(d["path"]), src=Path(d["src"]), duration=d["duration"], has_audio=d["has_audio"],
                 still=d["still"], child_voice=d.get("child_voice", False), segments=d.get("segments", []))
        for k in ("t", "motion", "sharp", "bright", "shake", "face"):
            setattr(ci, k, np.array(d[k], dtype=float))
        ci.words = [w for s in ci.segments for w in s.get("words", []) if w.get("end", 0) > w.get("start", 0)]
        return ci


def _frames(src: Path, info, width: int = 320) -> np.ndarray:
    h = max(2, int(round(width * info.height / max(1, info.width) / 2)) * 2)
    out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(src), "-vf",
                          f"fps={SAMPLE_FPS},scale={width}:{h},format=gray", "-f", "rawvideo", "-"],
                         capture_output=True, check=True).stdout
    n = len(out) // (width * h)
    return np.frombuffer(out[: n * width * h], dtype=np.uint8).reshape(n, h, width)


def _cache_file(src: Path) -> Path:
    from ..config import DATA_DIR
    d = DATA_DIR / "cache" / "analise_clipes"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{src.stem}.json"


def child_voice(src: Path, segments: list[dict]) -> bool:
    """Voz de criança provável: frequência fundamental mediana alta nas palavras ditas (autocorrelação)."""
    from .video_editor import load_audio
    words = [w for s in segments for w in s.get("words", []) if w.get("end", 0) > w.get("start", 0)]
    if not words:
        return False
    try:
        y = load_audio(src, 16000)
    except Exception:  # noqa: BLE001
        return False
    sr, win, hop = 16000, 640, 320
    f0s = []
    for w in words:
        seg = y[int(w["start"] * sr):int(w["end"] * sr)]
        for i in range(0, max(0, len(seg) - win), hop):
            fr = seg[i:i + win] * np.hanning(win)
            if np.sqrt(np.mean(fr ** 2)) < 0.01:
                continue
            ac = np.correlate(fr, fr, mode="full")[win - 1:]
            lo, hi = int(sr / 500), int(sr / 80)
            j = lo + int(np.argmax(ac[lo:hi]))
            if ac[0] > 0 and ac[j] / ac[0] > 0.45:
                f0s.append(sr / j)
    return len(f0s) >= 10 and float(np.median(f0s)) > CHILD_F0


def analyze(path: str | Path, transcriber=transcribe, warnings: list | None = None, use_cache: bool = True) -> ClipInfo:
    import cv2
    path = Path(path)
    src = normalize_input(path)
    cache = _cache_file(src)
    if use_cache and cache.exists():
        try:
            ci = ClipInfo.from_json(json.loads(cache.read_text()))
            ci.path = path
            return ci
        except (ValueError, KeyError):
            pass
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
    ci.motion = np.array([0.0] + [float(np.abs(small[i].astype(np.int16) - small[i - 1]).mean())
                                  for i in range(1, n)])
    shifts = [(0.0, 0.0)] + [cv2.phaseCorrelate(np.float32(small[i - 1]), np.float32(small[i]))[0]
                             for i in range(1, n)]
    sh = np.array(shifts)
    jitter = np.zeros(n)
    if n > 2:                             # tremido: a câmara vai e volta (2.ª diferença do deslocamento)
        jitter[1:-1] = np.abs(np.diff(sh, n=2, axis=0)).sum(axis=1)
    ci.shake = jitter
    casc = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    faces = np.zeros(n)
    for i in range(0, n, 2):
        found = casc.detectMultiScale(frames[i], scaleFactor=1.15, minNeighbors=5, minSize=(28, 28))
        faces[i:i + 2] = 1.0 if len(found) else 0.0
    ci.face = faces
    if info.has_audio:
        try:
            ci.segments = transcriber(src) or []
        except NoAudio:
            ci.has_audio = False
        except Exception as exc:  # noqa: BLE001  (sem voz analisada, mas segue)
            if warnings is not None:
                warnings.append(f"{path.name}: voz não analisada ({str(exc).splitlines()[0][:100] if str(exc) else exc.__class__.__name__})")
        ci.words = [w for s in ci.segments for w in s.get("words", []) if w.get("end", 0) > w.get("start", 0)]
        ci.child_voice = child_voice(src, ci.segments) if ci.words else False
    ci.still = (not ci.has_audio) and float(np.percentile(ci.motion, 90)) < 1.2
    try:
        cache.write_text(json.dumps(ci.to_json(), ensure_ascii=False))
    except OSError:
        pass
    return ci


def reference(clips: list[ClipInfo]) -> dict:
    vids = [c for c in clips if not c.still and len(c.t)]
    if not vids:
        return {"motion": 1.0, "sharp": 1.0, "shake": 99.0}
    mot = np.concatenate([c.motion for c in vids])
    sharp = np.concatenate([c.sharp for c in vids])
    shake = np.concatenate([c.shake for c in vids])
    return {"motion": float(np.percentile(mot, 90)) or 1.0, "sharp": float(np.median(sharp)) or 1.0,
            "shake": max(6.0, float(np.percentile(shake, 95)))}


def score_samples(ci: ClipInfo, ref: dict) -> np.ndarray:
    """Melhor movimento e nitidez (o rosto ajuda um pouco); escuro, desfocado e tremido nunca entram."""
    mot = np.clip(ci.motion / max(ref["motion"], 1e-6), 0, 1.3)
    sharp = np.clip(ci.sharp / max(ref["sharp"], 1e-6), 0, 2) / 2
    s = 0.55 * np.minimum(mot, 1.0) + 0.3 * sharp + 0.15 * ci.face + 0.05
    s -= np.where(ci.bright < 35, 2.0, 0.0)                               # escuro
    s -= np.where(ci.sharp < 0.3 * ref["sharp"], 1.0, 0.0)                # desfocado
    s -= np.where(ci.shake > ref["shake"], 1.0, 0.0)                      # tremido
    s -= np.where(mot > 1.25, 0.25, 0.0)                                  # mudança brusca (arrasto)
    return s


def _why(ci: ClipInfo, a: float, b: float, voice: bool) -> str:
    m = (ci.t >= a) & (ci.t < b)
    if not m.any():
        return "melhor parte"
    bits = ["voz (frase completa)"] if voice else []
    if ci.motion[m].mean() > 0.5 * max(1e-6, float(np.percentile(ci.motion, 90))):
        bits.append("movimento")
    if ci.sharp[m].mean() >= np.median(ci.sharp):
        bits.append("nítido")
    if ci.face[m].mean() > 0.4:
        bits.append("rosto")
    return " + ".join(bits) or "melhor parte"


# ------------------------------------------------------------------ grelha de batidas
def music_grid(track: dict | None, target: float) -> tuple[float, list[float], str]:
    """(início da música em s, batidas relativas a esse início, onde começa). Começa no drop (o 1.º corte cai
    no momento forte); se não houver música suficiente depois dele, começa onde a energia arranca."""
    if not track or not track.get("beats"):
        beat = 60 / DEFAULT_BPM
        return 0.0, [round(i * beat, 4) for i in range(400)], "sem música"
    beats = np.array(track["beats"])
    for where, t0 in (("no momento forte (drop)", track.get("drop", 0.0)),
                      ("onde a energia arranca", track.get("energy_start", 0.0)), ("no início", 0.0)):
        i = int(np.argmin(np.abs(beats - t0)))
        rel = beats[i:] - beats[i]
        if rel[-1] >= min(target, 8.0) and (rel[-1] >= target or where == "no início"):
            return float(beats[i]), [round(float(x), 4) for x in rel], where
    i = 0
    return float(beats[0]), [round(float(x - beats[0]), 4) for x in beats], "no início"


def total_beats(grid: list[float], target: float) -> int:
    """Nº de batidas do vídeo: fecha numa frase musical (múltiplo de 16; de 8 se ficar muito longe)."""
    beat = float(np.median(np.diff(grid[:64]))) if len(grid) > 2 else 0.5
    avail = len(grid) - 1
    best, best_cost = 8, 1e9
    for mult, penalty in ((16, 0.0), (8, 0.8)):
        for n in range(mult, avail + 1, mult):
            cost = abs(grid[n] - target) + penalty
            if cost < best_cost:
                best, best_cost = n, cost
    return min(best, avail) if avail >= 8 else max(2, avail - avail % 2)


# ------------------------------------------------------------------ plano
def _best_window(ci: ClipInfo, s: np.ndarray, length: float, taken: list[tuple[float, float]],
                 gap: float = 0.3, min_score: float = 0.15) -> tuple[float, float, float] | None:
    """Melhor trecho de `length` s que não repete nenhum já usado (nem encosta a ele)."""
    if ci.duration < length + 0.05:
        return None
    best = None
    a = 0.1 if ci.duration > length + 0.4 else 0.0
    while a + length <= ci.duration - 0.03:
        b = a + length
        if not any(a < e + gap and b > s0 - gap for s0, e in taken):
            m = (ci.t >= a) & (ci.t < b)
            if m.any():
                val = float(s[m].mean())
                if (ci.bright[m] < 35).any():          # nada escuro
                    val = -9
                if val >= min_score and (best is None or val > best[2]):
                    best = (a, b, val)
        a += 1.0 / SAMPLE_FPS
    return best


def _sentences(ci: ClipInfo) -> list[dict]:
    """Frases completas (segmentos da transcrição) com 1–3,9 s, para os cortes com voz."""
    out = []
    for seg in ci.segments:
        ws = [w for w in seg.get("words", []) if w.get("end", 0) > w.get("start", 0)]
        if len(ws) < 2:
            continue
        a, b = ws[0]["start"], ws[-1]["end"]
        if 1.0 <= b - a <= VOICE_MAX - 0.3:
            out.append({"de": a, "ate": b, "texto": " ".join(w["word"].strip() for w in ws), "words": ws})
    return out


def plan_cuts(items: list[str | Path], target: float = 25.0, track: dict | None = None, som: str = "musica",
              transcriber=transcribe, clips: list | None = None) -> dict:
    """Plano de cortes em batidas inteiras. items pela ordem do David; target em segundos."""
    require_ffmpeg()
    items = [Path(i) for i in items]
    missing = [i.name for i in items if not i.exists()]
    if missing:
        raise VideoError("Ficheiro não encontrado: " + ", ".join(missing))
    if not 2 <= len(items) <= 12:
        raise VideoError(f"A montagem com cortes junta 2 a 12 vídeos e fotos (recebi {len(items)}).")
    som = som if som in SOUND_MODES else "musica"
    target = max(8.0, min(90.0, float(target)))
    warnings: list[str] = []
    analyzed: list[ClipInfo | None] = list(clips) if clips is not None else \
        [None if is_image(p) else analyze(p, transcriber, warnings) for p in items]
    for p, ci in zip(items, analyzed):
        if ci is not None and ci.child_voice:
            warnings.append(f"⚠ voz de criança no vídeo {p.name} — som desligado")
        if ci is not None and ci.still:
            warnings.append(f"{p.name}: quase parado e sem som — tratado como foto (2 batidas)")
    ref = reference([c for c in analyzed if c])
    scores = {i: score_samples(c, ref) for i, c in enumerate(analyzed) if c and not c.still}
    if not scores:
        raise VideoError("Preciso de pelo menos um vídeo com imagem a mexer (só fotos: use «Carrossel»).")
    music_start, grid, start_where = music_grid(track, target)
    n_total = total_beats(grid, target)
    beat = float(np.median(np.diff(grid[:64])))

    # frases para cortes com voz (modo «voz»): no máximo 2, vídeos sem vozes de criança, 3–4 s em batidas
    voice_pick: dict[int, dict] = {}
    if som == "voz":
        cands = []
        for i, ci in enumerate(analyzed):
            if ci is None or ci.still or ci.child_voice or not ci.has_audio:
                continue
            for snt in _sentences(ci):
                k = next((k for k in range(2, 17) if k * beat >= snt["ate"] - snt["de"] + 0.25
                          and VOICE_MIN - 0.01 <= k * beat <= VOICE_MAX), None)
                if k:
                    m = (ci.t >= snt["de"]) & (ci.t < snt["ate"])
                    q = float(scores[i][m].mean()) if m.any() else 0
                    cands.append((q + 0.1 * len(snt["words"]) / 8, i, {**snt, "batidas": k}))
        for q, i, snt in sorted(cands, key=lambda x: -x[0]):
            if i not in voice_pick and len(voice_pick) < MAX_VOICE_CUTS:
                voice_pick[i] = snt
        if not voice_pick:
            warnings.append("Nenhuma frase completa de 3–4 s encontrada: ficou só música")

    def lengths(seq: list[dict]) -> list[int]:
        out, last = [], 2
        for p, e in enumerate(seq):
            if e.get("voz"):
                k = e["voz"]["batidas"]
            elif e["kind"] != "video" or p < 3:
                k = 2
            else:
                k = 4 if last == 2 else 2
                last = k
            out.append(k)
        return out

    def build(extra: dict[int, int]) -> list[dict]:
        """Ordem: gancho, depois cada peça pela ordem do David (com os cortes extra a seguir ao 1.º)."""
        seq = [{"item": hook_item, "kind": "video", "gancho": True}]
        for i, ci in enumerate(analyzed):
            kind = "video" if (ci is not None and not ci.still) else ("foto" if ci is None else "foto com movimento")
            n = (1 if i != hook_item else 0) + extra.get(i, 0)
            for j in range(n):
                e = {"item": i, "kind": kind}
                if j == 0 and i in voice_pick:
                    e["voz"] = voice_pick[i]
                seq.append(e)
            if i == hook_item and i in voice_pick and not any(x.get("voz") for x in seq if x["item"] == i):
                seq.append({"item": i, "kind": "video", "voz": voice_pick[i]})
        return seq

    # gancho: o melhor trecho de 2 batidas de todos os vídeos
    hook_len = grid[2] - grid[0]
    best_hook = max(((w[2], i) for i in scores
                     if (w := _best_window(analyzed[i], scores[i], hook_len, [], min_score=-1))), default=(0, None))
    hook_item = best_hook[1] if best_hook[1] is not None else next(iter(scores))
    extra: dict[int, int] = {}

    def assign(seq: list[dict]) -> tuple[list[dict], list[int]] | None:
        """Escolhe os trechos de cada corte; devolve None se algum não tiver material bom."""
        ks = lengths(seq)
        taken: dict[int, list[tuple[float, float]]] = {}
        last_end: dict[int, float] = {}
        cuts, b = [], 0
        for e, k in zip(seq, ks):
            if b + k > len(grid) - 1:
                return None
            L = grid[b + k] - grid[b]
            i = e["item"]
            ci = analyzed[i]
            c = {"item": i, "ficheiro": items[i].name, "batida": b + 1, "batidas": k, "inicio": round(grid[b], 3),
                 "dur": round(L, 3), "voz": False, "gancho": bool(e.get("gancho"))}
            if e["kind"] != "video":
                c.update(tipo=e["kind"], de=0.0, ate=round(L, 2), motivo="foto com zoom suave")
            elif e.get("voz"):
                snt = e["voz"]
                sd = snt["ate"] - snt["de"]
                start = max(0.0, min(snt["de"] - (L - sd) / 2, ci.duration - L))
                if start > snt["de"] or start + L < snt["ate"] + 0.05:
                    return None
                taken.setdefault(i, []).append((start, start + L))
                c.update(tipo="vídeo", de=round(start, 3), ate=round(start + L, 3), voz=True, frase=snt["texto"],
                         voz_de=round(max(start, snt["de"] - 0.04), 3), voz_ate=round(min(start + L, snt["ate"] + 0.1), 3),
                         words=snt["words"], motivo=_why(ci, start, start + L, True))
            else:
                ms = -1 if e.get("gancho") else 0.15
                later = [(0.0, last_end[i])] if i in last_end and not e.get("gancho") else []
                # de preferência mais à frente no mesmo clipe (a ação segue a ordem do vídeo; o gancho não conta)
                w = (_best_window(ci, scores[i], L, taken.get(i, []) + later, min_score=ms) if later else None) \
                    or _best_window(ci, scores[i], L, taken.get(i, []), min_score=ms)
                if w is None:
                    return None
                taken.setdefault(i, []).append((w[0], w[1]))
                if not e.get("gancho"):
                    last_end[i] = w[1]
                c.update(tipo="vídeo", de=round(w[0], 3), ate=round(w[1], 3), score=round(w[2], 3),
                         motivo=_why(ci, w[0], w[1], False))
            cuts.append(c)
            b += k
        # dentro de cada clipe, os trechos com a mesma duração seguem a ordem do vídeo (o gancho fica à parte)
        groups: dict[tuple[int, int], list[dict]] = {}
        for c in cuts:
            if c["tipo"] == "vídeo" and not c["voz"] and not c["gancho"]:
                groups.setdefault((c["item"], c["batidas"]), []).append(c)
        for g in groups.values():
            wins = sorted(((c["de"], c["ate"], c.get("score"), c["motivo"]) for c in g), key=lambda x: x[0])
            for c, (de, ate, sc_, mo) in zip(g, wins):
                c.update(de=de, ate=ate, score=sc_, motivo=mo)
        return cuts, ks

    # peças de vídeo sem nenhum trecho bom (escuro, tremido ou curto) ficam de fora
    dropped: set[int] = set()
    for i in list(scores):
        if i != hook_item and i not in voice_pick and \
                _best_window(analyzed[i], scores[i], grid[2] - grid[0], [], min_score=0.15) is None:
            dropped.add(i)
            scores.pop(i)
            warnings.append(f"{items[i].name}: sem trechos bons (escuro, tremido ou curto) — ficou de fora")

    def seq_for(ex: dict[int, int]) -> list[dict]:
        return [e for e in build(ex) if e["item"] not in dropped]

    res = assign(seq_for(extra))
    if res is None:
        raise VideoError("Não encontrei trechos bons suficientes nos vídeos (escuros, tremidos ou curtos).")
    cuts, ks = res
    guard = 0
    while sum(ks) < n_total and guard < 40:
        guard += 1
        order = sorted(scores, key=lambda i: (extra.get(i, 0), -analyzed[i].duration))
        grown = False
        for i in order:
            if extra.get(i, 0) < 0:
                continue
            trial = {**extra, i: extra.get(i, 0) + 1}
            r = assign(seq_for(trial))
            if r is not None:
                extra, (cuts, ks), grown = trial, r, True
                break
        if not grown:
            break
    # acerta para fechar exatamente na frase musical: passa o último corte de 4 para 2 / tira cortes extra
    while sum(ks) > n_total and len(cuts) > 2:
        last = cuts[-1]
        if ks[-1] == 4 and last["tipo"] == "vídeo" and not last["voz"] and sum(ks) - 2 >= n_total:
            b = last["batida"] - 1
            L = grid[b + 2] - grid[b]
            last.update(batidas=2, dur=round(L, 3), ate=round(last["de"] + L, 3))
            ks[-1] = 2
            continue
        cand = [i for i, n in extra.items() if n > 0]
        r = None
        if cand:
            i = max(cand, key=lambda x: extra[x])
            trial = {**extra, i: extra[i] - 1}
            r = assign(seq_for(trial))
        if r is None:
            break
        extra, (cuts, ks) = trial, r
    if sum(ks) < n_total:                    # falta pouco: estica o último corte de vídeo sem voz (2 → 4)
        last = cuts[-1]
        if last["tipo"] == "vídeo" and not last["voz"] and last["batidas"] == 2 and sum(ks) + 2 <= len(grid) - 1:
            b = last["batida"] - 1
            L = grid[b + 4] - grid[b]
            ci = analyzed[last["item"]]
            if last["de"] + L <= ci.duration:
                last.update(batidas=4, dur=round(L, 3), ate=round(last["de"] + L, 3))
                ks[-1] = 4
    n_used = sum(ks)
    if n_used % 8:
        warnings.append(f"Só há material bom para {n_used} batidas ({grid[n_used]:.1f} s)")
    for n, c in enumerate(cuts, 1):
        c["n"] = n
    total = grid[n_used]
    return {"cuts": cuts, "total": round(total, 3), "target": target, "som": som, "beat": round(beat, 4),
            "bpm": round(60 / beat, 1), "n_beats": n_used, "music_start": round(music_start, 4),
            "music_start_where": start_where, "grid": grid[: n_used + 1],
            "track": {k: track.get(k) for k in ("id", "title", "category", "bpm", "file", "source", "license")}
            if track else None, "music": track["file"] if track else "", "items": [str(p) for p in items],
            "warnings": list(dict.fromkeys(warnings))}


def plan_table(plan: dict) -> str:
    tr = plan.get("track") or {}
    lines = [f"Som: {SOUND_MODES.get(plan.get('som', 'musica'))}",
             f"Música: {tr.get('title', 'sem música')}" + (f" ({tr.get('category', '')}, {plan['bpm']:.0f} BPM; "
                                                          f"começa {plan.get('music_start_where', '')})" if tr else ""),
             f"{'#':>2}  {'peça':26} {'de–até':>13} {'batida':>6} {'nº':>3} {'dur.':>6}  notas"]
    for c in plan["cuts"]:
        rng = "—" if c["tipo"] != "vídeo" else f"{c['de']:.1f}–{c['ate']:.1f} s"
        notes = ("GANCHO · " if c.get("gancho") else "") + (c["tipo"] if c["tipo"] != "vídeo" else c["motivo"])
        if c.get("frase"):
            notes += f" «{c['frase'][:40]}»"
        lines.append(f"{c['n']:>2}  {c['ficheiro'][:26]:26} {rng:>13} {c['batida']:>6} {c['batidas']:>3} "
                     f"{c['dur']:>5.2f}s  {notes}")
    lines.append(f"Total: {plan['total']:.1f} s = {plan['n_beats']} batidas (pedido {plan['target']:.0f} s), "
                 f"cada corte na batida, fade final de {END_FADE:.1f} s")
    return "\n".join(lines)


def replan(plan: dict, track: dict | None = None, target: float | None = None, som: str | None = None) -> dict:
    """Recalcula um plano (outra música, duração ou som) com as análises dos clipes em cache (rápido)."""
    items = [Path(p) for p in plan["items"]]
    clips = []
    for p in items:
        if is_image(p):
            clips.append(None)
            continue
        cache = _cache_file(normalize_input(p))
        if not cache.exists():
            raise VideoError("Análise dos clipes não está em cache: refaça o plano")
        ci = ClipInfo.from_json(json.loads(cache.read_text()))
        ci.path = p
        clips.append(ci)
    new = plan_cuts(items, target or plan["target"], track if track is not None else _track_of(plan),
                    som or plan.get("som", "musica"), clips=clips)
    keep = {k: plan[k] for k in ("id", "conta", "contas", "quando", "goal", "user_id", "criado") if k in plan}
    return {**new, **keep}


def _track_of(plan: dict) -> dict | None:
    from . import music_library as ml
    tid = (plan.get("track") or {}).get("id")
    t = ml.get_track(tid) if tid else None
    return ml.ensure_analysed(t) if t else None


# ------------------------------------------------------------------ guardar / ler planos
def plans_dir() -> Path:
    from ..config import DATA_DIR
    d = DATA_DIR / "planos_cortes"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_plan(plan: dict, pid: int | None = None) -> int:
    import os
    d = plans_dir()
    if pid is None:
        ids = [int(p.stem) for p in d.glob("*.json") if p.stem.isdigit()]
        pid = max(ids, default=0) + 1
    uid = os.environ.get("CARRETOS_USER_ID", "")
    plan = {**plan, "id": pid, "criado": plan.get("criado") or datetime.now().isoformat(timespec="seconds"),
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
    z = f"1+0.06*on/{nframes}" if n % 2 == 0 else f"1.06-0.06*on/{nframes}"      # zoom suave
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


def cut_times(plan: dict) -> list[float]:
    """Instantes (s) de cada mudança de imagem no vídeo final (antes de qualquer abertura da marca)."""
    grid = plan["grid"]
    return [round(round(grid[c["batida"] - 1] * FPS) / FPS, 4) for c in plan["cuts"][1:]]


def render_plan(plan: dict, out_dir: str | Path, *, width: int = 1080, height: int = 1920, music: bool = True,
                fill: str = "crop", max_seconds: float | None = None, intro_outro: bool = False) -> dict:
    require_ffmpeg()
    items = [Path(p) for p in plan["items"]]
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="cortes_"))
    W, H = width, height
    grid = plan["grid"]
    frames_at = [int(round(t * FPS)) for t in grid]          # cada batida no frame mais próximo (≤ 17 ms)
    parts, subs, voice_spans, voice_clips = [], [], [], []
    first_video = None
    for k, c in enumerate(plan["cuts"]):
        b0, b1 = c["batida"] - 1, c["batida"] - 1 + c["batidas"]
        f0, f1 = frames_at[b0], frames_at[b1]
        nf = max(1, f1 - f0)
        start_t, dur = f0 / FPS, nf / FPS
        part = tmp / f"v{k:02d}.mp4"
        src_item = items[c["item"]]
        if c["tipo"] == "foto":
            _photo_part(src_item, nf, part, W, H, k)
        elif c["tipo"] == "foto com movimento":
            _photo_part(_still_frame(normalize_input(src_item), tmp / f"s{k}.jpg"), nf, part, W, H, k)
        else:
            _video_part(normalize_input(src_item), c["de"], nf, part, W, H, fill)
            first_video = first_video or part
        if c.get("voz") and plan.get("som") == "voz":
            vd, va = c["voz_de"], c["voz_ate"]
            at = start_t + (vd - c["de"])
            wav = tmp / f"voz{k}.wav"
            ln = max(0.1, min(va - vd, start_t + dur - at))
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{vd:.3f}", "-t", f"{ln:.3f}", "-i",
                            str(normalize_input(src_item)), "-vn", "-af",
                            f"aresample=48000,aformat=channel_layouts=stereo,afade=t=in:d=0.04,"
                            f"afade=t=out:st={max(0.0, ln - 0.06):.3f}:d=0.06", str(wav)], check=True)
            voice_clips.append((at, wav))
            voice_spans.append((start_t, start_t + dur))
            words = [{**w, "start": w["start"] - c["de"] + start_t, "end": w["end"] - c["de"] + start_t}
                     for w in c.get("words", []) if w["start"] >= vd - 0.01 and w["end"] <= va + 0.01]
            if words:
                subs.append({"start": words[0]["start"], "end": words[-1]["end"],
                             "text": " ".join(w["word"].strip() for w in words), "words": words})
        parts.append(part)
    total = frames_at[plan["n_beats"]] / FPS
    lst = tmp / "v.txt"
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts))
    video = tmp / "video.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy",
                    str(video)], check=True)
    track = Path(plan["music"]) if music and plan.get("music") and Path(plan["music"]).exists() else None
    mix = tmp / "mix.wav"
    inputs, graph, labels = [], [], []
    if track:
        low = 10 ** (MUSIC_UNDER_VOICE_DB / 20)
        cond = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in voice_spans) or "0"
        inputs += ["-i", str(track)]
        graph.append(f"[0:a]atrim=start={plan['music_start']:.4f},asetpts=PTS-STARTPTS,aresample=48000,"
                     f"aformat=channel_layouts=stereo,volume='if({cond},{low:.4f},1)':eval=frame[m]")
        labels.append("[m]")
    for j, (at, wav) in enumerate(voice_clips, start=len(inputs) // 2):
        inputs += ["-i", str(wav)]
        graph.append(f"[{j}:a]adelay={int(at * 1000)}|{int(at * 1000)},apad[v{j}]")
        labels.append(f"[v{j}]")
    if labels:
        graph.append(f"{''.join(labels)}amix=inputs={len(labels)}:duration=first:normalize=0,"
                     f"apad,atrim=0:{total:.4f},afade=t=out:st={max(0.0, total - END_FADE):.4f}:d={END_FADE}[out]")
        if not track:                        # sem música: a voz manda na duração
            graph[-1] = graph[-1].replace("duration=first", "duration=longest")
        subprocess.run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", ";".join(graph), "-map", "[out]",
                        "-ar", "48000", "-ac", "2", str(mix)], check=True)
    else:
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t",
                        f"{total:.4f}", str(mix)], check=True)
    timeline = tmp / "timeline.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-i", str(mix), "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", f"{total:.4f}", str(timeline)], check=True)
    stem = f"cortes_{items[0].stem}"[:50]
    final = out_dir / f"{stem}_{W}x{H}.mp4"
    render(timeline, final, EditOptions(width=W, height=H, fill="crop", subtitles=subs if subs else None,
                                        music=None, max_seconds=max_seconds, intro_outro=intro_outro))
    frame = best_frame(first_video or parts[0], out_dir / f"{stem}_frame.jpg", samples=8)
    res = {"video": str(final), "cover_frame": str(frame), "duration": round(probe(final).duration, 2),
           "subtitles": len(subs), "music": (plan.get("track") or {}).get("title", "") if track else "",
           "voice_spans": voice_spans, "cut_times": cut_times(plan), "cuts": plan["cuts"]}
    shutil.rmtree(tmp, ignore_errors=True)
    return res


def verify_cuts(video: str | Path, plan: dict) -> dict:
    """Mede as mudanças de imagem no vídeo final (diferença entre frames) e o erro à batida mais próxima."""
    w, h = 64, 114
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"scale={w}:{h},format=rgb24", "-f",
                          "rawvideo", "-"], capture_output=True).stdout
    n = len(raw) // (w * h * 3)
    if n < 3:
        return {"detetados": 0, "planeados": len(plan["cuts"]) - 1, "erro_max_ms": None}
    fr = np.frombuffer(raw[: n * w * h * 3], np.uint8).reshape(n, h, w, 3).astype(np.float32)
    d = np.abs(np.diff(fr, axis=0)).mean(axis=(1, 2, 3))
    med = float(np.median(d))
    found = [(i + 1) / FPS for i in range(len(d)) if d[i] > max(6.0, 3 * med) and d[i] >= d[max(0, i - 2):i + 3].max()]
    beats = np.array(plan["grid"])
    errs = [float(np.min(np.abs(beats - t))) for t in found]
    return {"detetados": len(found), "planeados": len(plan["cuts"]) - 1,
            "erro_max_ms": round(1000 * max(errs), 1) if errs else None}


def default_track(target: float, seed: str | None = None) -> dict | None:
    """Faixa por omissão das montagens com cortes: categoria «Impacto» (nunca piano/corporate/ambient/lo-fi)."""
    from . import music_library as ml
    try:
        return ml.pick("impacto", min_seconds=target, seed=seed)
    except Exception:  # noqa: BLE001
        return None
