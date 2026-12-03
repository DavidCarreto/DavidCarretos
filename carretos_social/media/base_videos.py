"""Vídeos base do David para o modo «Eu a falar» (decisão do David, 03/12/2026).

Vídeos reais do David a falar para a câmara → segmentos bons de 5–15 s (só ele no plano, rosto de frente, boa luz,
a falar, sem cortes de câmara, sem logótipos de terceiros), recortados a 9:16 centrados no rosto e sem som.
O David aprova ou exclui cada segmento; o «Eu a falar» usa só os aprovados, com lip-sync vídeo-para-vídeo.
O som dos vídeos base NUNCA é usado (a voz é a ElevenLabs da conta).
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm"}
MIN_SEG, MAX_SEG, TARGET_SEG = 5.0, 15.0, 10.0
MIN_SIDE = 720                    # ≥ 720p
SAMPLE_FPS = 2                    # fotogramas analisados por segundo
SCENE_CUT = 0.35                  # limiar de mudança de plano (ffmpeg scene)


class BaseVideoError(RuntimeError):
    pass


def base_dir() -> Path:
    from ..config import DATA_DIR
    d = DATA_DIR / "rosto" / "base"
    for sub in ("originais", "segmentos"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    return d


def index() -> dict:
    p = base_dir() / "base.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, ValueError):
        data = {}
    data.setdefault("videos", [])
    data.setdefault("segments", [])
    return data


def _save(data: dict) -> None:
    (base_dir() / "base.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def segments(status: str | None = None) -> list[dict]:
    return [s for s in index()["segments"] if status is None or s["status"] == status]


def approved() -> list[dict]:
    return [s for s in segments("aprovado") if (base_dir() / "segmentos" / s["file"]).exists()]


def set_status(seg_id: str, status: str) -> dict:
    if status not in ("aprovado", "excluido", "pendente"):
        raise BaseVideoError("estado inválido")
    data = index()
    for s in data["segments"]:
        if s["id"] == seg_id:
            if status == "aprovado" and s.get("bloqueado"):
                raise BaseVideoError(f"Este segmento não pode ser aprovado: {s['bloqueado']}")
            s["status"] = status
            _save(data)
            return s
    raise BaseVideoError("segmento desconhecido")


# ------------------------------------------------------------------ entrada de vídeos
def add_video(src: Path, name: str, source: str = "carregado") -> dict:
    """Guarda o vídeo original (cópia) e regista-o para análise."""
    ext = Path(name).suffix.lower()
    if ext not in VIDEO_EXT:
        raise BaseVideoError(f"{name}: formato não suportado (usa mp4, mov, m4v ou webm)")
    vid = uuid.uuid4().hex[:10]
    dest = base_dir() / "originais" / f"{vid}{ext}"
    shutil.copyfile(src, dest)
    info = probe(dest)
    entry = {"id": vid, "name": Path(name).name, "file": dest.name, "source": source, "status": "por analisar",
             "added": datetime.now().isoformat(timespec="minutes"), **info}
    if min(info["width"], info["height"]) < MIN_SIDE:
        entry["status"] = "recusado"
        entry["nota"] = f"resolução {info['width']}×{info['height']}: precisa de pelo menos 720p"
    data = index()
    data["videos"].append(entry)
    _save(data)
    return entry


def library_videos() -> list[dict]:
    """Vídeos que já estão no Studio (biblioteca do David e vídeos gravados carregados), para escolher."""
    from ..config import DATA_DIR
    from . import stock
    out, seen = [], set()
    for p in stock.own_media("video") + sorted((DATA_DIR / "uploads").glob("**/*")):
        if p.is_file() and p.suffix.lower() in VIDEO_EXT and str(p) not in seen:
            seen.add(str(p))
            out.append({"token": _token(p), "name": p.name, "path": str(p)})
    return out


def _token(p: Path) -> str:
    import hashlib
    return hashlib.sha1(str(p).encode()).hexdigest()[:16]


def add_from_library(token: str) -> dict:
    for v in library_videos():
        if v["token"] == token:
            return add_video(Path(v["path"]), v["name"], source="biblioteca")
    raise BaseVideoError("vídeo da biblioteca não encontrado")


# ------------------------------------------------------------------ análise
def probe(path: Path) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "stream=codec_type,width,height:stream_tags=rotate:stream_side_data=rotation:format=duration",
                          "-of", "json", str(path)], capture_output=True, text=True)
    try:
        data = json.loads(out.stdout or "{}")
    except ValueError:
        data = {}
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    if not v:
        raise BaseVideoError(f"{path.name}: não é um vídeo válido")
    w, h = int(v.get("width") or 0), int(v.get("height") or 0)
    rot = abs(int(float((v.get("tags") or {}).get("rotate") or
                        next((sd.get("rotation") for sd in v.get("side_data_list") or [] if "rotation" in sd), 0) or 0)))
    if rot in (90, 270):
        w, h = h, w
    has_audio = any(s.get("codec_type") == "audio" for s in data.get("streams", []))
    return {"width": w, "height": h, "duration": round(float((data.get("format") or {}).get("duration") or 0), 2),
            "has_audio": has_audio, "orientation": "vertical" if h >= w else "horizontal"}


def scene_cuts(path: Path) -> list[float]:
    out = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-vf",
                          f"scale=320:-2,select='gt(scene,{SCENE_CUT})',showinfo", "-an", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    return [float(m) for m in re.findall(r"pts_time:([0-9.]+)", out)]


def speech_spans(path: Path, duration: float) -> list[tuple[float, float]]:
    """Trechos com fala (complemento dos silêncios). Sem som: não se pode confirmar que está a falar."""
    out = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", "silencedetect=noise=-32dB:d=0.7",
                          "-vn", "-f", "null", "-"], capture_output=True, text=True).stderr
    starts = [float(x) for x in re.findall(r"silence_start: (-?[0-9.]+)", out)]
    ends = [float(x) for x in re.findall(r"silence_end: ([0-9.]+)", out)]
    spans, cur = [], 0.0
    for i, s in enumerate(starts):
        if s - cur > 0.3:
            spans.append((max(0.0, cur), s))
        cur = ends[i] if i < len(ends) else duration
    if duration - cur > 0.3:
        spans.append((cur, duration))
    return spans


def sample_frames(path: Path, tmp: Path) -> list[tuple[float, Path]]:
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"fps={SAMPLE_FPS},scale=480:-2",
                    "-q:v", "4", str(tmp / "f_%05d.jpg")], check=True)
    frames = sorted(tmp.glob("f_*.jpg"))
    return [((i + 0.5) / SAMPLE_FPS, f) for i, f in enumerate(frames)]


def frame_quality(img_path: Path) -> dict:
    """Um fotograma: n.º de rostos de frente, tamanho e centro do rosto, luz, nitidez (OpenCV)."""
    import cv2  # type: ignore
    img = cv2.imread(str(img_path))
    if img is None:
        return {"faces": 0}
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    casc = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    faces = casc.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=6, minSize=(int(w * 0.08), int(w * 0.08)))
    faces = sorted(faces, key=lambda f: f[2] * f[3], reverse=True)
    q = {"faces": len(faces), "w": w, "h": h, "brightness": float(gray.mean()),
         "sharpness": float(cv2.Laplacian(gray, cv2.CV_64F).var())}
    if len(faces):
        x, y, fw, fh = faces[0]
        face = gray[y:y + fh, x:x + fw]
        q.update(cx=(x + fw / 2) / w, cy=(y + fh / 2) / h, size=fw / w, face_brightness=float(face.mean()))
        # um 2.º «rosto» muito pequeno é quase sempre falso positivo
        q["faces"] = 1 + sum(1 for f in faces[1:] if f[2] >= fw * 0.6)
    return q


def good_frame(q: dict) -> bool:
    return (q.get("faces") == 1 and q.get("size", 0) >= 0.12 and 55 <= q.get("face_brightness", 0) <= 215
            and q.get("sharpness", 0) >= 25)


def candidate_spans(samples: list[tuple[float, dict]], cuts: list[float], speech: list[tuple[float, float]],
                    duration: float) -> list[tuple[float, float]]:
    """Trechos contínuos de fotogramas bons, dentro da fala e sem cortes de câmara, partidos em 5–15 s."""
    step = 1.0 / SAMPLE_FPS
    runs, start, last = [], None, None
    for t, q in samples:
        ok = good_frame(q) and any(a - 0.4 <= t <= b + 0.4 for a, b in speech)
        if ok and start is None:
            start = t - step / 2
        if not ok and start is not None:
            runs.append((max(0.0, start), t - step / 2))
            start = None
        last = t
    if start is not None:
        runs.append((max(0.0, start), min(duration, (last or 0) + step / 2)))
    # partir nos cortes de câmara (com folga de 0,3 s)
    pieces = []
    for a, b in runs:
        bounds = [a] + [c for c in cuts if a + 0.3 < c < b - 0.3] + [b]
        for x, y in zip(bounds, bounds[1:]):
            x2, y2 = (x + 0.3 if x in cuts else x), (y - 0.3 if y in cuts else y)
            if y2 - x2 >= MIN_SEG:
                pieces.append((round(x2, 2), round(y2, 2)))
    out = []
    for a, b in pieces:
        length = b - a
        n = max(1, round(length / TARGET_SEG))
        while length / n > MAX_SEG:
            n += 1
        while n > 1 and length / n < MIN_SEG:
            n -= 1
        for i in range(n):
            out.append((round(a + i * length / n, 2), round(a + (i + 1) * length / n, 2)))
    return out


def crop_filter(info: dict, cx: float) -> str:
    """9:16 centrado no rosto (horizontal) ou só redimensionar (vertical), sempre 1080×1920."""
    w, h = info["width"], info["height"]
    if w / h > 9 / 16 + 0.01:
        cw = int(h * 9 / 16) // 2 * 2
        x = int(min(max(0, cx * w - cw / 2), w - cw))
        return f"crop={cw}:{h}:{x}:0,scale=1080:1920,setsar=1"
    return "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1"


def analyze(video_id: str, check=None) -> dict:
    """Analisa um vídeo original e cria os segmentos (pendentes de aprovação). check: verificação dos fotogramas
    pela IA (pessoas, rosto, luz, fala, logótipos); por omissão a da chave das redes sociais."""
    data = index()
    v = next((x for x in data["videos"] if x["id"] == video_id), None)
    if not v:
        raise BaseVideoError("vídeo desconhecido")
    src = base_dir() / "originais" / v["file"]
    if v.get("status") == "recusado":
        return v
    info = probe(src)
    tmp = Path(tempfile.mkdtemp(prefix="base_"))
    try:
        cuts = scene_cuts(src)
        speech = speech_spans(src, info["duration"]) if info["has_audio"] else []
        samples = [(t, frame_quality(f)) for t, f in sample_frames(src, tmp)]
        spans = candidate_spans(samples, cuts, speech, info["duration"])
        if check is None:
            check = _ai_check
        made = []
        for a, b in spans:
            inside = [q for t, q in samples if a <= t <= b and q.get("faces") == 1]
            cx = sorted(q["cx"] for q in inside)[len(inside) // 2] if inside else 0.5
            seg_id = uuid.uuid4().hex[:10]
            out = base_dir() / "segmentos" / f"{seg_id}.mp4"
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{a:.2f}", "-i", str(src), "-t", f"{b - a:.2f}",
                            "-vf", crop_filter(info, cx) + ",fps=30", "-an", "-c:v", "libx264", "-preset", "veryfast",
                            "-crf", "18", "-pix_fmt", "yuv420p", str(out)], check=True)
            thumb = base_dir() / "segmentos" / f"{seg_id}.jpg"
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{(b - a) / 2:.2f}", "-i", str(out),
                            "-frames:v", "1", "-vf", "scale=270:-2", str(thumb)], check=True)
            seg = {"id": seg_id, "video_id": video_id, "video_name": v["name"], "start": a, "end": b,
                   "duration": round(b - a, 2), "file": out.name, "thumb": thumb.name, "status": "pendente",
                   "face_cx": round(cx, 3), "nota": ""}
            verdict = check(out, b - a)
            if verdict:
                seg["verificacao"] = verdict
                problems = []
                if verdict.get("logotipos_terceiros"):
                    problems.append(f"logótipos de terceiros ({verdict.get('logotipos') or 'visíveis'})")
                if (verdict.get("pessoas") or 1) > 1:
                    problems.append("mais de uma pessoa")
                if verdict.get("rosto_de_frente") is False:
                    problems.append("rosto não está de frente")
                if verdict.get("luz_boa") is False:
                    problems.append("luz fraca")
                if verdict.get("a_falar") is False:
                    problems.append("não parece estar a falar")
                if problems:
                    seg["status"] = "excluido"
                    seg["nota"] = "Excluído automaticamente: " + ", ".join(problems)
                    if verdict.get("logotipos_terceiros"):
                        seg["bloqueado"] = seg["nota"]            # logótipos de terceiros: nunca se aprova
                else:
                    seg["nota"] = verdict.get("nota") or ""
            else:
                seg["nota"] = "Logótipos e pessoas não verificados pela IA: confirma antes de aprovar."
            made.append(seg)
        data = index()
        for x in data["videos"]:
            if x["id"] == video_id:
                x.update(status="analisado", analyzed=datetime.now().isoformat(timespec="minutes"),
                         segmentos=len(made), cortes=len(cuts),
                         nota=("" if made else "Nenhum segmento bom de 5–15 s (rosto de frente, a falar, sem cortes)."
                               + ("" if info["has_audio"] else " O vídeo não tem som: não dá para confirmar a fala.")))
        data["segments"] = [s for s in data["segments"] if s["video_id"] != video_id] + made
        _save(data)
        return {"video": video_id, "segments": made}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _ai_check(seg_path: Path, seconds: float) -> dict | None:
    """Três fotogramas (início, meio, fim) à IA. Sem chave da IA: None (o David confirma ao aprovar)."""
    import os
    if not os.environ.get("SOCIAL_ANTHROPIC_API_KEY"):
        return None
    frames = []
    with tempfile.TemporaryDirectory() as td:
        for k, t in enumerate((0.4, seconds / 2, max(0.5, seconds - 0.5))):
            f = Path(td) / f"c{k}.jpg"
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(seg_path), "-frames:v", "1",
                            "-vf", "scale=540:-2", "-q:v", "4", str(f)], check=True)
            frames.append(f.read_bytes())
    try:
        from ..content.ai import check_frames
        return check_frames(frames)
    except Exception as exc:  # noqa: BLE001  (sem verificação: o David confirma ao aprovar)
        print("vídeos base: verificação pela IA falhou:", str(exc)[:200])
        return None


# ------------------------------------------------------------------ montar o vídeo para o lip-sync
def pick_sequence(seconds: float, last_used: str | None = None, segs: list[dict] | None = None,
                  offset: int = 0) -> list[dict]:
    """Segmentos aprovados para cobrir `seconds`: um só se chegar; senão vários seguidos, nunca o mesmo duas vezes
    seguidas (nem a seguir ao último usado no plano anterior)."""
    segs = segs if segs is not None else approved()
    if not segs:
        raise BaseVideoError("não há vídeos base aprovados")
    order = segs[offset % len(segs):] + segs[:offset % len(segs)]
    long_enough = [s for s in order if s["duration"] >= seconds and s["id"] != last_used]
    if long_enough:
        return [long_enough[0]]
    seq, total, prev, used = [], 0.0, last_used, {}
    while total < seconds:
        options = [x for x in order if x["id"] != prev]
        if not options:
            raise BaseVideoError("Só há 1 segmento aprovado e é mais curto do que a fala: aprova mais segmentos "
                                 "(não se repete o mesmo plano duas vezes seguidas).")
        nxt = min(options, key=lambda x: (used.get(x["id"], 0), -x["duration"]))
        seq.append(nxt)
        used[nxt["id"]] = used.get(nxt["id"], 0) + 1
        total += nxt["duration"]
        prev = nxt["id"]
    return seq


def build_source(seq: list[dict], seconds: float, dest: Path) -> Path:
    """Junta os segmentos escolhidos e corta à duração do áudio (sem som)."""
    lst = dest.with_suffix(".txt")
    lst.write_text("".join(f"file '{(base_dir() / 'segmentos' / s['file']).as_posix()}'\n" for s in seq))
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-t",
                    f"{seconds:.3f}", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt",
                    "yuv420p", "-r", "30", str(dest)], check=True)
    return dest
