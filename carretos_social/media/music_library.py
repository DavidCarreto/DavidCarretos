"""Biblioteca de música por categorias, com BPM, batidas e momento forte de cada faixa (05/12/2026).

Categorias:
  • «impacto»  120–150 BPM, batida forte, energia nos primeiros 2 s e um momento forte (drop). É a
    categoria por omissão nas montagens com cortes rápidos.
  • «calma»    piano, corporate, ambient, lo-fi, cinemático. Nunca é escolhida por omissão nas montagens com
    cortes.
  • «outras».

Cada faixa guarda o título, a fonte, a licença, o BPM, as batidas, os tempos fortes (1.º tempo de cada compasso),
o início da energia e o drop, em data/musica/biblioteca.json.

As faixas «Impacto» de origem são ORIGINAIS, geradas aqui (sem direitos de terceiros: livres para redes
sociais). Faixas da Pixabay Music (ou outra fonte livre) podem ser carregadas em 🎵 Música, com a fonte e a
licença; são analisadas automaticamente.

A análise (BPM, batidas, drop) é feita com numpy, sem bibliotecas pesadas: fluxo espectral, tempo por
autocorrelação, seguimento de batidas por programação dinâmica (método de Ellis, o mesmo do librosa) e energia
por batida.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

import numpy as np

SR = 44100
CATEGORIES = {"impacto": "Impacto", "calma": "Calma", "outras": "Outras"}
BANNED_WORDS = ("piano", "corporate", "ambient", "lofi", "lo-fi", "lo_fi", "cinematic", "inspiring", "calm",
                "relax", "chill", "acoustic", "background")
LICENSE_OWN = ("Original gerada pelo Carretos Studio (sem direitos de terceiros; livre para redes sociais, "
               "incluindo uso comercial)")
AUDIO_EXT = {".mp3", ".m4a", ".wav", ".aac", ".ogg", ".flac"}


# ------------------------------------------------------------------ pastas e índice
def music_dir() -> Path:
    from ..config import DATA_DIR
    d = DATA_DIR / "musica"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _index_path() -> Path:
    return music_dir() / "biblioteca.json"


def load_index() -> list[dict]:
    p = _index_path()
    if not p.exists():
        return []
    try:
        return json.loads(p.read_text())
    except ValueError:
        return []


def save_index(tracks: list[dict]) -> None:
    p = _index_path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(tracks, ensure_ascii=False, indent=1))
    tmp.replace(p)


def track_id(path: Path) -> str:
    return hashlib.sha1(f"{path.name}|{path.stat().st_size}".encode()).hexdigest()[:10]


def get_track(tid: str) -> dict | None:
    return next((t for t in all_tracks() if t["id"] == tid), None)


def guess_category(name: str, bpm: float | None = None, energy_start: float | None = None) -> str:
    low = name.lower()
    if any(w in low for w in BANNED_WORDS):
        return "calma"
    if bpm and 118 <= bpm <= 152 and (energy_start is None or energy_start <= 2.5):
        return "impacto"
    return "outras"


def all_tracks() -> list[dict]:
    """Biblioteca + faixas antigas de assets/music (calma/outras), analisadas uma vez e guardadas."""
    tracks = [t for t in load_index() if Path(t["file"]).exists()]
    known = {t["file"] for t in tracks}
    try:
        from .video_editor import _brand_path
        legacy = _brand_path("music_dir")
    except Exception:  # noqa: BLE001
        legacy = None
    changed = False
    if legacy and legacy.exists():
        for f in sorted(legacy.iterdir()):
            if f.suffix.lower() in AUDIO_EXT and str(f) not in known:
                tracks.append({"id": track_id(f), "file": str(f), "title": f.stem.replace("_", " "),
                               "category": guess_category(f.name), "source": "assets/music (biblioteca antiga)",
                               "license": "ver assets/music/README", "analysed": False})
                changed = True
    if changed:
        save_index(tracks)
    return tracks


def by_category(cat: str) -> list[dict]:
    return [t for t in all_tracks() if t.get("category") == cat]


def ensure_analysed(t: dict) -> dict:
    if t.get("analysed") and t.get("beats"):
        return t
    t.update(analyse(t["file"]), analysed=True)
    tracks = load_index()
    for i, x in enumerate(tracks):
        if x["id"] == t["id"]:
            tracks[i] = t
            break
    else:
        tracks.append(t)
    save_index(tracks)
    return t


def add_track(src: str | Path, title: str, category: str, source: str, license_: str) -> dict:
    """Junta uma faixa (ex.: da Pixabay Music) com a fonte e a licença; analisa BPM, batidas e drop."""
    src = Path(src)
    if src.suffix.lower() not in AUDIO_EXT:
        raise ValueError("Formato de áudio não suportado (usa MP3, M4A, WAV, AAC, OGG ou FLAC)")
    if not source.strip() or not license_.strip():
        raise ValueError("Indica a fonte e a licença da faixa")
    dest_dir = music_dir() / "faixas"
    dest_dir.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^\w.-]+", "_", src.name)[:80]
    dest = dest_dir / safe
    if src.resolve() != dest.resolve():
        dest.write_bytes(src.read_bytes())
    info = analyse(dest)
    if category not in CATEGORIES:
        category = guess_category(title + " " + dest.name, info["bpm"], info["energy_start"])
    if category == "impacto" and any(w in (title + dest.name).lower() for w in BANNED_WORDS):
        category = "calma"
    t = {"id": track_id(dest), "file": str(dest), "title": title.strip() or dest.stem, "category": category,
         "source": source.strip(), "license": license_.strip(), "analysed": True,
         "added": datetime.now().isoformat(timespec="seconds"), **info}
    tracks = [x for x in load_index() if x["id"] != t["id"]]
    tracks.append(t)
    save_index(tracks)
    return t


# ------------------------------------------------------------------ análise (BPM, batidas, drop)
ASR, HOP, NFFT = 22050, 512, 2048


def _load(path: str | Path, seconds: float = 180) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-t", str(seconds), "-ac", "1", "-ar",
                          str(ASR), "-f", "s16le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def _onset_envelope(y: np.ndarray) -> np.ndarray:
    n = 1 + max(0, len(y) - NFFT) // HOP
    win = np.hanning(NFFT).astype(np.float32)
    idx = np.arange(NFFT)[None, :] + HOP * np.arange(n)[:, None]
    frames = y[np.minimum(idx, len(y) - 1)] * win
    mag = np.abs(np.fft.rfft(frames, axis=1))
    logm = np.log1p(100 * mag)
    flux = np.maximum(0.0, np.diff(logm, axis=0, prepend=logm[:1])).sum(axis=1)
    flux -= np.convolve(flux, np.ones(16) / 16, mode="same")       # tira a tendência lenta
    flux = np.maximum(flux, 0)
    return flux / (flux.std() + 1e-9)


def _tempo(onset: np.ndarray, fps: float, prior_bpm: float = 128.0) -> float:
    ac = np.correlate(onset - onset.mean(), onset - onset.mean(), mode="full")[len(onset) - 1:]
    best, best_bpm = -1e18, prior_bpm
    for lag in range(int(fps * 60 / 190), int(fps * 60 / 60) + 1):
        if lag >= len(ac):
            break
        bpm = 60 * fps / lag
        w = np.exp(-0.5 * (np.log2(bpm / prior_bpm) / 0.9) ** 2)   # preferência suave por ~128 BPM
        val = ac[lag] * w
        if val > best:
            best, best_bpm = val, bpm
    # afina com interpolação parabólica no lag escolhido
    lag = 60 * fps / best_bpm
    li = int(round(lag))
    if 1 <= li < len(ac) - 1:
        a, b, c = ac[li - 1], ac[li], ac[li + 1]
        den = a - 2 * b + c
        if den:
            lag = li + 0.5 * (a - c) / den
    return 60 * fps / lag


def _track_beats(onset: np.ndarray, fps: float, bpm: float, tightness: float = 100.0) -> np.ndarray:
    period = 60 * fps / bpm
    n = len(onset)
    score = onset.copy()
    back = -np.ones(n, dtype=int)
    lo, hi = int(round(period / 2)), int(round(period * 2))
    offsets = np.arange(-hi, -lo + 1)
    penalty = -tightness * np.log(-offsets / period) ** 2
    for t in range(n):
        cand = t + offsets
        ok = cand >= 0
        if not ok.any():
            continue
        vals = score[cand[ok]] + penalty[ok]
        j = int(np.argmax(vals))
        if vals[j] > 0:
            score[t] = onset[t] + vals[j]
            back[t] = cand[ok][j]
    # última batida: o máximo nos últimos períodos
    tail = max(0, n - int(period * 2))
    t = tail + int(np.argmax(score[tail:]))
    beats = [t]
    while back[t] >= 0:
        t = back[t]
        beats.append(t)
    return np.array(beats[::-1], dtype=float)


def analyse(path: str | Path) -> dict:
    """BPM, batidas (s), tempos fortes, início da energia e momento forte (drop) de uma faixa."""
    y = _load(path)
    if len(y) < ASR * 3:
        raise ValueError("Faixa demasiado curta")
    duration = len(y) / ASR
    onset = _onset_envelope(y)
    fps = ASR / HOP
    bpm = _tempo(onset, fps)
    comb = _comb_grid(y, bpm, duration)
    if comb is not None:                     # tempo fixo (o normal em música electrónica/pop): grelha exata
        beats, bpm = comb
    else:                                    # tempo variável: seguimento batida a batida
        beats = _refine(y, _track_beats(onset, fps, bpm) * HOP / ASR + NFFT / 2 / ASR)
    rms = np.array([float(np.sqrt(np.mean(y[int(a * ASR):max(int(a * ASR) + 1, int(b * ASR))] ** 2)))
                    for a, b in zip(beats[:-1], beats[1:])] + [0.0])
    loud = np.median(np.sort(rms)[len(rms) // 2:]) if len(rms) else 0.0
    start_i = int(np.argmax(rms >= 0.5 * loud)) if loud > 0 else 0
    low = _low_energy(y, beats)
    # drop: a batida com a maior subida de energia nos graves (4 compassos depois vs 1 antes); a mais cedo
    # das subidas fortes (≥ 80 % da maior). Define também a fase dos tempos fortes (1.º tempo do compasso).
    rises = np.full(len(beats), -np.inf)
    for i in range(4, len(beats) - 16):
        rises[i] = low[i:i + 16].mean() - low[i - 4:i].mean()
    if np.isfinite(rises).any() and rises.max() > 0.15 * (low.mean() + 1e-12):
        strong = np.where(rises >= 0.8 * rises.max())[0]
        di = int(strong[0])
    else:
        di = start_i
    drop = float(beats[di]) if len(beats) else 0.0
    downbeats = beats[di % 4::4]
    return {"bpm": round(float(bpm), 2), "beats": [round(float(b), 4) for b in beats],
            "downbeats": [round(float(b), 4) for b in downbeats],
            "energy_start": round(float(beats[start_i]), 3) if len(beats) else 0.0,
            "drop": round(drop, 3), "drop_beat": di, "duration": round(duration, 2)}


def _lowpass(y: np.ndarray, cutoff: float) -> np.ndarray:
    spec = np.fft.rfft(y)
    f = np.fft.rfftfreq(len(y), 1 / ASR)
    spec *= 1 / (1 + (f / cutoff) ** 8)
    return np.fft.irfft(spec, n=len(y)).astype(np.float32)


def _attack_curve(y: np.ndarray, step: float = 0.002) -> np.ndarray:
    """Curva de ataques nos graves, de `step` em `step` s: subida da energia (janela de 20 ms, que apaga a
    ondulação do próprio som grave). O pico fica ~no início de cada bombo."""
    low = _lowpass(y, 160)
    hop = int(step * ASR)
    win = int(0.02 * ASR)
    e = np.convolve(low ** 2, np.ones(win) / win, mode="full")[win - 1:][::hop]   # janela a seguir ao instante
    le = np.log(e + 1e-7)
    lag = max(1, int(0.01 / step))
    d = np.maximum(0, le[lag:] - le[:-lag])
    pos = d[d > 0]
    if len(pos):                              # ataques excecionais (pratos, drop) não mandam no tempo
        d = np.minimum(d, np.percentile(pos, 90))
    return np.concatenate([d, np.zeros(lag)])


def _comb_grid(y: np.ndarray, bpm: float, duration: float, step: float = 0.002):
    """Tempo e fase exatos por filtro em pente sobre os ataques dos graves (bombo). Devolve (batidas, bpm) ou
    None se a faixa não tiver tempo fixo."""
    d = _attack_curve(y, step)
    step = int(step * ASR) / ASR                              # passo real (44 amostras ≠ 2 ms exatos)
    if d.mean() <= 0:
        return None
    best = (-1.0, None, None)
    cands = list(bpm * (1 + np.linspace(-0.02, 0.02, 161)))
    for b in cands:
        period = 60 / b / step
        k = np.arange(int((len(d) - 1) / period))
        if len(k) < 8:
            continue
        phases = np.arange(int(period))
        idx = (phases[:, None] + k[None, :] * period).astype(int)
        idx = np.minimum(idx, len(d) - 1)
        sc = d[idx].mean(axis=1)
        j = int(np.argmax(sc))
        if sc[j] > best[0]:
            best = (float(sc[j]), b, phases[j] * step)
    if best[1] is not None:                                  # 2.ª passagem, mais fina, à volta do melhor
        for b in best[1] * (1 + np.linspace(-0.0004, 0.0004, 41)):
            period = 60 / b / step
            k = np.arange(int((len(d) - 1) / period))
            phases = np.arange(int(period))
            idx = np.minimum((phases[:, None] + k[None, :] * period).astype(int), len(d) - 1)
            sc = d[idx].mean(axis=1)
            j = int(np.argmax(sc))
            if sc[j] > best[0]:
                best = (float(sc[j]), b, phases[j] * step)
    score, b, phase = best
    if b is None or score < 2.5 * d.mean():
        return None
    period = 60 / b
    return np.arange(phase % period, duration - 0.05, period), float(b)


def _steady_grid(beats: np.ndarray, duration: float, tol: float = 0.025) -> np.ndarray | None:
    """Ajuste robusto de uma grelha de tempo fixo às batidas (ignora as que caíram num contratempo)."""
    if len(beats) < 12:
        return None
    k = np.arange(len(beats))
    keep = np.ones(len(beats), bool)
    for _ in range(6):
        slope, icpt = np.polyfit(k[keep], beats[keep], 1)
        resid = np.abs(beats - (icpt + slope * k))
        new = resid < max(tol, np.percentile(resid, 60))
        if new.sum() < 8 or (new == keep).all():
            keep = new if new.sum() >= 8 else keep
            break
        keep = new
    slope, icpt = np.polyfit(k[keep], beats[keep], 1)
    resid = np.abs(beats - (icpt + slope * k))
    if (resid < tol).mean() < 0.6:
        return None
    first = icpt % slope
    return np.arange(first, duration - 0.05, slope)


def _refine(y: np.ndarray, approx: np.ndarray, radius: float = 0.09) -> np.ndarray:
    """Acerta cada batida no ataque real (subida mais forte da energia, em passos de ~2 ms)."""
    d = _attack_curve(y)
    st = int(0.002 * ASR) / ASR
    out = []
    for b in approx:
        c = int(b / st)
        lo, hi = max(0, c - int(radius / st)), min(len(d), c + int(radius / st))
        out.append((lo + int(np.argmax(d[lo:hi]))) * st if hi > lo else b)
    return np.array(out)


def _low_energy(y: np.ndarray, beats: np.ndarray) -> np.ndarray:
    """Energia nos graves (bombo + baixo, 30–200 Hz) em cada batida."""
    out = []
    for a, b in zip(beats, list(beats[1:]) + [beats[-1] + (beats[-1] - beats[-2] if len(beats) > 1 else 0.5)]):
        seg = y[int(a * ASR):int(b * ASR)]
        if len(seg) < 256:
            out.append(0.0)
            continue
        spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2
        freqs = np.fft.rfftfreq(len(seg), 1 / ASR)
        out.append(float(spec[(freqs > 30) & (freqs < 200)].sum() / len(seg)))
    return np.array(out)


# ------------------------------------------------------------------ gerador «Impacto» (original)
IMPACT_SET = [  # (título, BPM, nota raiz em Hz, progressão em semitons, seed)
    ("Arranque", 128, 55.00, (0, -4, 3, -2), 1),
    ("Pista Livre", 124, 49.00, (0, 3, -2, -4), 2),
    ("Turbo", 132, 58.27, (0, -2, -4, -5), 3),
    ("Linha da Frente", 126, 51.91, (0, -4, -2, 3), 4),
    ("Motor a Fundo", 140, 55.00, (0, 0, -4, -2), 5),
    ("Ignição", 136, 46.25, (0, -5, -4, -2), 6),
    ("Reta Final", 145, 49.00, (0, 3, 5, -2), 7),
    ("Explosão", 150, 51.91, (0, -4, 3, 5), 8),
    ("Contra-Relógio", 122, 58.27, (0, -2, 3, -4), 9),
    ("Sem Travões", 130, 46.25, (0, 3, -4, -2), 10),
]


def _env_exp(n: int, decay: float) -> np.ndarray:
    return np.exp(-np.arange(n) / SR * decay)


def _kick(rng) -> np.ndarray:
    n = int(0.45 * SR)
    t = np.arange(n) / SR
    f = 52 + 170 * np.exp(-t * 32)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 6.5)
    click = rng.standard_normal(n) * np.exp(-t * 400) * 0.35
    return np.tanh(2.2 * (body + click)) * 0.95


def _clap(rng) -> np.ndarray:
    n = int(0.3 * SR)
    t = np.arange(n) / SR
    noise = rng.standard_normal(n)
    noise = np.diff(noise, prepend=0)                     # mais agudo
    env = np.exp(-t * 22)
    for d in (0.0, 0.011, 0.022):                         # três batidas de mãos
        k = int(d * SR)
        env[k:k + int(0.004 * SR)] += 0.8
    tone = np.sin(2 * np.pi * 190 * t) * np.exp(-t * 30) * 0.5
    return (noise * env * 0.35 + tone) * 0.8


def _hat(rng, open_: bool = False) -> np.ndarray:
    n = int((0.22 if open_ else 0.05) * SR)
    x = rng.standard_normal(n)
    x = np.diff(np.diff(x, prepend=0), prepend=0)
    return x * _env_exp(n, 14 if open_ else 70) * (0.10 if open_ else 0.07)


def _saw(f: float, n: int, detunes=(-0.12, -0.05, 0.0, 0.05, 0.12)) -> np.ndarray:
    t = np.arange(n) / SR
    out = np.zeros(n)
    for d in detunes:
        ff = f * 2 ** (d / 12)
        out += 2 * ((t * ff + d) % 1.0) - 1
    return out / len(detunes)


def _lowpass_fft(x: np.ndarray, cutoff: float) -> np.ndarray:
    spec = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(len(x), 1 / SR)
    spec *= 1 / (1 + (freqs / cutoff) ** 4)
    return np.fft.irfft(spec, n=len(x))


def _add(mix: np.ndarray, start: int, sig: np.ndarray, gain: float = 1.0) -> None:
    end = min(len(mix), start + len(sig))
    if end > start >= 0:
        mix[start:end] += sig[:end - start] * gain


def generate_impact(out: str | Path, bpm: float, root: float, prog, seed: int) -> Path:
    """Faixa electrónica com energia desde o 1.º segundo: intro curta com bombo (2 compassos), subida com
    rufo e «riser» (2 compassos), DROP (8 compassos), pausa (2), 2.º drop (8) e final no fecho da frase."""
    rng = np.random.default_rng(seed)
    beat = 60 / bpm
    bars = {"intro": 2, "build": 2, "drop": 8, "break": 2, "drop2": 8, "outro": 2}
    total_bars = sum(bars.values())
    n = int(total_bars * 4 * beat * SR) + SR
    drums, bass, synth, fx = (np.zeros(n) for _ in range(4))
    kick, clap = _kick(rng), _clap(rng)
    hat_c, hat_o = _hat(rng), _hat(rng, True)
    pump = np.ones(n)                                     # «sidechain»: baixa o baixo/sintetizador em cada bombo
    sections = []
    b0 = 0
    for name, nb in bars.items():
        sections.append((name, b0, b0 + nb))
        b0 += nb

    def at(bar: int, beat_i: float) -> int:
        return int((bar * 4 + beat_i) * beat * SR)

    for name, s, e in sections:
        for bar in range(s, e):
            chord_root = root * 2 ** (prog[(bar // 2) % 4] / 12)
            full = name in ("drop", "drop2")
            for k in range(4):
                if name in ("intro", "drop", "drop2", "outro") or (name == "build" and bar == s):
                    _add(drums, at(bar, k), kick, 1.0 if full else 0.85)
                    p0 = at(bar, k)
                    plen = int(beat * SR * 0.8)
                    if p0 + plen <= n:
                        pump[p0:p0 + plen] = np.minimum(pump[p0:p0 + plen],
                                                        0.25 + 0.75 * np.linspace(0, 1, plen) ** 0.6)
                if full and k in (1, 3):
                    _add(drums, at(bar, k), clap, 0.9)
                if name != "break":
                    _add(drums, at(bar, k + 0.5), hat_o if full else hat_c, 1.0)
                    if full:
                        _add(drums, at(bar, k + 0.25), hat_c, 0.7)
                        _add(drums, at(bar, k + 0.75), hat_c, 0.7)
            # baixo em colcheias fora do tempo (no drop) / notas longas (intro e final)
            if name in ("drop", "drop2", "intro", "outro"):
                for k in range(8):
                    if full or k % 2 == 1:
                        ln = int(beat / 2 * SR * 0.9)
                        tone = _saw(chord_root, ln, (-0.03, 0.03)) * _env_exp(ln, 6)
                        sub = np.sin(2 * np.pi * chord_root * np.arange(ln) / SR) * _env_exp(ln, 4)
                        _add(bass, at(bar, k / 2), tone * 0.35 + sub * 0.6, 0.9 if full else 0.6)
            # acordes «supersaw» (raiz, 3.ª menor, 5.ª, oitava) em ritmo sincopado no drop
            if name in ("drop", "drop2", "break", "build"):
                pattern = (0, 0.75, 1.5, 2.5, 3.0) if full else (0,)
                for p in pattern:
                    ln = int(beat * (0.6 if full else 4) * SR)
                    ch = sum(_saw(chord_root * 4 * 2 ** (iv / 12), ln) for iv in (0, 3, 7, 12)) / 4
                    _add(synth, at(bar, p), ch * _env_exp(ln, 3 if full else 0.6), 0.55 if full else 0.35)
        if name == "build":                                # rufo de tarola a acelerar + «riser» de ruído
            steps = [(i / 4) for i in range(16)] + [4 + i / 8 for i in range(16)]
            for i, st in enumerate(steps):
                _add(drums, at(s, st), clap[: int(0.12 * SR)], 0.25 + 0.6 * i / len(steps))
            ln = at(e, 0) - at(s, 0)
            rise = rng.standard_normal(ln) * np.linspace(0, 1, ln) ** 2 * 0.25
            _add(fx, at(s, 0), np.diff(rise, prepend=0))
        if name in ("drop", "drop2"):                      # «crash» no início do drop
            ln = int(1.6 * SR)
            crash = np.diff(rng.standard_normal(ln), prepend=0) * _env_exp(ln, 2.5) * 0.18
            _add(fx, at(s, 0), crash)
        if name == "break":
            ln = at(e, 0) - at(s, 0)
            rise = rng.standard_normal(ln) * np.linspace(0, 1, ln) ** 2 * 0.2
            _add(fx, at(s, 0), np.diff(rise, prepend=0))
    synth = _lowpass_fft(synth, 5200)
    bass = _lowpass_fft(bass, 900)
    mix = drums * 0.95 + bass * pump * 0.8 + synth * pump * 0.7 + fx
    end = at(total_bars, 0)
    mix = mix[: end + int(0.6 * SR)]                      # cauda curta depois do último compasso
    tail = int(0.6 * SR)
    mix[-tail:] *= np.linspace(1, 0, tail)
    mix = np.tanh(1.4 * mix / (np.abs(mix).max() + 1e-9)) * 0.9
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    raw = out.with_suffix(".raw.wav")
    import soundfile as sf  # type: ignore
    stereo = np.stack([mix, np.roll(mix, int(0.0007 * SR))], 1).astype(np.float32)
    sf.write(raw, stereo, SR)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-af",
                    "highpass=f=28,acompressor=threshold=-14dB:ratio=3:attack=5:release=80,loudnorm=I=-11:TP=-1",
                    "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "192k", str(out)], check=True)
    raw.unlink(missing_ok=True)
    return out


def ensure_impact(min_tracks: int = 8) -> list[dict]:
    """Garante pelo menos `min_tracks` faixas «Impacto» (gera as originais que faltarem e analisa-as)."""
    have = by_category("impacto")
    if len(have) >= min_tracks:
        return have
    d = music_dir() / "impacto"
    tracks = load_index()
    known = {t["file"] for t in tracks}
    for i, (title, bpm, root, prog, seed) in enumerate(IMPACT_SET, 1):
        if len([t for t in tracks if t.get("category") == "impacto" and Path(t["file"]).exists()]) >= max(
                min_tracks, len(IMPACT_SET)):
            break
        f = d / f"impacto_{i:02d}_{re.sub(r'[^a-z0-9]+', '_', title.lower()).strip('_')}_{bpm}bpm.mp3"
        if str(f) in known and f.exists():
            continue
        if not f.exists():
            generate_impact(f, bpm, root, prog, seed)
        info = analyse(f)
        tracks = [t for t in tracks if t["file"] != str(f)]
        tracks.append({"id": track_id(f), "file": str(f), "title": f"Impacto {i:02d} — {title}",
                       "category": "impacto", "source": f"Carretos Studio (gerador local, seed {seed})",
                       "license": LICENSE_OWN, "analysed": True, "nominal_bpm": bpm,
                       "added": datetime.now().isoformat(timespec="seconds"), **info})
        save_index(tracks)
    return by_category("impacto")


def pick(category: str = "impacto", exclude: tuple[str, ...] = (), min_seconds: float = 0.0,
         seed: str | None = None) -> dict | None:
    """Escolhe uma faixa da categoria (analisada). Por omissão, nunca calma (piano/corporate/ambient/lo-fi)."""
    if category == "impacto":
        ensure_impact()
    cands = [t for t in by_category(category) if t["id"] not in exclude]
    cands = [ensure_analysed(t) for t in cands]
    ok = [t for t in cands if t["duration"] - t.get("drop", 0) >= min_seconds] or cands
    if not ok:
        return None
    rng = np.random.default_rng(int(hashlib.sha1((seed or datetime.now().isoformat()).encode()).hexdigest()[:8], 16))
    return ok[int(rng.integers(len(ok)))]


def alternatives(current: str, n: int = 3, category: str = "impacto") -> list[dict]:
    if category == "impacto":
        ensure_impact()
    cands = [ensure_analysed(t) for t in by_category(category) if t["id"] != current]
    cands.sort(key=lambda t: t["id"])
    return cands[:n] if len(cands) <= n else [cands[i] for i in
                                             np.random.default_rng(len(current)).choice(len(cands), n, replace=False)]


# ------------------------------------------------------------------ escolha da música (14/12/2026)
# Valores aceites onde se escolhe a música (formulário «Criar», agente, linha de comandos):
#   ""/"auto"   automática (como antes)          "nenhuma"   sem música
#   "impacto" | "calma" | "outras"   uma faixa dessa categoria       <id>   uma faixa concreta da biblioteca
NONE_WORDS = ("nenhuma", "sem", "sem musica", "sem música", "none", "no")


def choice_label(choice: str) -> str:
    c = (choice or "").strip().lower()
    if c in ("", "auto"):
        return "automática"
    if c in NONE_WORDS:
        return "sem música"
    if c in CATEGORIES:
        return f"uma faixa «{CATEGORIES[c]}»"
    t = get_track(choice)
    return f"«{t['title']}»" if t else choice


def resolve(choice: str, seed: str | None = None) -> tuple[str | None, dict | None]:
    """Escolha → (valor para EditOptions.music: "auto", caminho ou None; a faixa escolhida ou None).
    Levanta ValueError com uma frase clara se a faixa/categoria não existir."""
    c = (choice or "").strip()
    low = c.lower()
    if low in ("", "auto"):
        return "auto", None
    if low in NONE_WORDS:
        return None, None
    if low in CATEGORIES:
        t = pick(low, seed=seed)
        if not t:
            raise ValueError(f"Ainda não há faixas na categoria «{CATEGORIES[low]}» (🎵 Música → carregar).")
        return t["file"], t
    t = get_track(c)
    if not t or not Path(t["file"]).exists():
        raise ValueError(f"Não encontrei a faixa «{c}» na biblioteca (vê as opções em 🎵 Música).")
    return t["file"], t


_IMPACT_THREAD = None


def _ensure_impact_background() -> None:
    """Gera as faixas «Impacto» que faltem numa tarefa à parte (uma de cada vez); a lista mostra as que já existem."""
    global _IMPACT_THREAD
    import threading
    if _IMPACT_THREAD is not None and _IMPACT_THREAD.is_alive():
        return
    try:
        have = [t for t in load_index() if t.get("category") == "impacto" and Path(t["file"]).exists()]
    except Exception:  # noqa: BLE001
        have = []
    if len(have) >= len(IMPACT_SET):
        return

    def run():
        try:
            ensure_impact()
        except Exception:  # noqa: BLE001 — sem gerar não há faixas «Impacto», mas as outras continuam
            pass
    _IMPACT_THREAD = threading.Thread(target=run, daemon=True, name="musica-impacto")
    _IMPACT_THREAD.start()


def options(category: str = "", n: int = 6) -> list[dict]:
    """Faixas para escolher (formulário e agente): id, título, categoria, BPM, duração e o link para ouvir."""
    if category in ("", "impacto"):
        _ensure_impact_background()      # nunca gera música dentro de um pedido: a página abria a demorar minutos
    tracks = [t for t in all_tracks() if not category or t.get("category") == category]
    out = []
    for t in tracks[: max(1, n)] if n else tracks:
        out.append({"id": t["id"], "titulo": t.get("title") or t["id"], "categoria": CATEGORIES.get(
            t.get("category", ""), t.get("category", "")), "bpm": round(t["bpm"]) if t.get("bpm") else None,
            "segundos": round(t["duration"]) if t.get("duration") else None, "ouvir": f"/musica/ouvir/{t['id']}"})
    return out


def story_start(t: dict | None, seconds: float) -> float:
    """Onde começa a música numa story curta: um pouco antes do momento forte, sem passar o fim da faixa."""
    if not t:
        return 0.0
    try:
        t = ensure_analysed(t)
    except Exception:  # noqa: BLE001
        return 0.0
    dur = float(t.get("duration") or 0)
    start = max(0.0, float(t.get("drop") or t.get("energy_start") or 0) - 2.0)
    if dur and start + seconds > dur:
        start = max(0.0, dur - seconds)
    return round(start, 2)


def excerpt(t: dict, seconds: int) -> Path:
    """MP3 do trecho que vai para a story/vídeo (mesmo início de story_start, entrada e saída suaves).
    Fica em cache (data/cache/trechos) para tocar logo à segunda vez."""
    from ..config import DATA_DIR
    start = story_start(t, seconds)
    d = DATA_DIR / "cache" / "trechos"
    d.mkdir(parents=True, exist_ok=True)
    out = d / f"{t['id']}_{int(start * 100)}_{seconds}.mp3"
    if out.exists() and out.stat().st_size > 1000:
        return out
    fade = min(1.5, seconds / 6)
    tmp = out.with_suffix(".tmp.mp3")
    res = subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.2f}", "-t", str(seconds), "-i", t["file"],
                          "-af", f"afade=t=in:d=0.4,afade=t=out:st={max(0.0, seconds - fade):.2f}:d={fade:.2f}",
                          "-c:a", "libmp3lame", "-b:a", "160k", str(tmp)], capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(res.stderr[-200:])
    tmp.replace(out)
    return out
