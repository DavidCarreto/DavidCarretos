"""Texto por cima e legendas num vídeo que JÁ EXISTE (pedido do David, 15/12/2026).

1) Texto por cima (`overlay`): o texto exato, no vídeo todo ou entre dois segundos.
2) Legendas (`prepare` → `correct` → `subtitle`): transcrição em português com tempos por palavra
   (faster-whisper, no servidor); nos vídeos feitos com a voz clonada usa o guião para as palavras ficarem certas;
   o David vê e corrige as frases antes de gravar.

Os dois criam sempre um RASCUNHO NOVO (o original não muda), mantêm o som original (voz e música copiadas tal e
qual), respeitam as zonas livres do 9:16 e usam o estilo que o David escolher (text_styles). Sem custo externo.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

from .. import config
from ..db import add_media, add_post, get_post, media_paths
from . import text_styles as ts

VIDEO_EXT = (".mp4", ".mov", ".m4v", ".webm")
_KEY = "legendas:"


class VideoTextError(ValueError):
    pass


def _script(row) -> dict:
    try:
        return json.loads(row["script"] or "{}") or {}
    except (ValueError, TypeError):
        return {}


def post_video(conn, post_id: int) -> tuple[dict, int, Path]:
    """(publicação, id do media, caminho do vídeo) ou erro claro."""
    row = get_post(conn, int(post_id))
    if not row:
        raise VideoTextError(f"A publicação #{post_id} não existe.")
    ids = json.loads(row["media_ids"] or "[]")
    for mid, path in zip(ids, media_paths(conn, ids)):
        if str(path).lower().endswith(VIDEO_EXT) and Path(path).exists():
            return dict(row), int(mid), Path(path)
    raise VideoTextError(f"A publicação #{post_id} não tem um vídeo (só funciona em vídeos).")


def duration(path: Path) -> float:
    from .video_editor import probe
    return float(probe(path, allow_audio_only=False).duration or 0)


def size(path: Path) -> tuple[int, int]:
    from .formats import measure
    w, h, _s, _f = measure(str(path))
    return int(w), int(h)


def _out(account_id: str, stem: str, tag: str) -> Path:
    d = config.DATA_DIR / "media" / account_id / "texto"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{stem[:50]}_{tag}_{datetime.now():%Y%m%d_%H%M%S}.mp4"


def _new_draft(conn, row: dict, src_mid: int, video: Path, extra: dict, label: str) -> int:
    meta_row = conn.execute("SELECT meta FROM media WHERE id=?", (src_mid,)).fetchone()
    try:
        meta = json.loads(meta_row["meta"] or "{}") if meta_row else {}
    except ValueError:
        meta = {}
    meta.update({"account": row["account_id"], "origem_post": row["id"], label: True})
    vid = add_media(conn, "video", str(video), src_mid, meta)
    script = {**_script(row), **extra, "origem": row["id"]}
    hashtags = row.get("hashtags")
    try:
        hashtags = json.loads(hashtags) if isinstance(hashtags, str) else (hashtags or [])
    except ValueError:
        hashtags = []
    title = (row.get("title") or f"Vídeo #{row['id']}")
    return add_post(conn, account_id=row["account_id"], format=row.get("format") or "reel", pillar=row.get("pillar"),
                    title=f"{title} · {'texto' if label == 'texto_por_cima' else 'legendas'}"[:80],
                    hook=row.get("hook") or "", caption=row.get("caption") or "", hashtags=hashtags,
                    media_ids=[vid], cover_id=row.get("cover_id"),      # a capa fica a mesma (no escuro: sem título)
                    script=json.dumps(script, ensure_ascii=False), scheduled_at=None, status="draft")


def parse_time(v, total: float, name: str) -> float | None:
    if v in (None, ""):
        return None
    s = str(v).strip().lower().replace(",", ".").rstrip("s").strip()
    m = re.fullmatch(r"(?:(\d+):)?(\d+(?:\.\d+)?)", s)
    if not m:
        raise VideoTextError(f"«{name}» tem de ser um número de segundos (ex.: 2 ou 1:05).")
    t = float(m.group(2)) + 60 * int(m.group(1) or 0)
    if t > total + 0.05:
        raise VideoTextError(f"O vídeo só tem {total:.1f} s: «{name}» = {t:g} s não existe.")
    return t


# ------------------------------------------------------------------ 1) texto por cima
def overlay(conn, post_id: int, text: str, style: dict, start=None, end=None) -> dict:
    row, mid, src = post_video(conn, post_id)
    if not str(text or "").strip():
        raise VideoTextError("Falta o texto (o texto exato que vai por cima do vídeo).")
    total = duration(src)
    a = parse_time(start, total, "início") or 0.0
    b = parse_time(end, total, "fim")
    b = total if b is None else b
    if b - a < 0.3:
        raise VideoTextError("O intervalo é demasiado curto (o fim tem de vir depois do início).")
    w, h = size(src)
    ass = ts.overlay_ass(style, text, w, h, a, b)
    out = ts.burn(src, ass, _out(row["account_id"], src.stem, "texto"))
    pid = _new_draft(conn, row, mid, out, {"texto_por_cima": {"texto": text, "inicio": round(a, 2), "fim": round(b, 2),
                                                               "estilo": style}}, "texto_por_cima")
    return {"post_id": pid, "video": str(out), "inicio": a, "fim": b, "total": total}


def _sample_time(a: float, b: float, style: dict) -> float:
    """Fotograma da pré-visualização: a meio do intervalo (fora do início/fim, que às vezes já têm título ou
    «Segue para mais»), e depois de as palavras aparecerem todas na animação «palavra a palavra»."""
    at = a + (b - a) * 0.45
    if style.get("animacao") == "palavra":
        at = max(at, a + 2.2)
    return max(0.0, min(b - 0.05, at))


def overlay_preview(conn, post_id: int, text: str, style: dict, start=None, end=None, clip: bool = False) -> Path:
    _row, _mid, src = post_video(conn, post_id)
    total = duration(src)
    a = parse_time(start, total, "início") or 0.0
    b = parse_time(end, total, "fim")
    b = total if b is None else b
    w, h = size(src)
    ass = ts.overlay_ass(style, text, w, h, a, b)
    at = _sample_time(a, b, style)
    return ts.preview_clip(src, ass, a, min(3.0, b - a)) if clip else ts.preview_frame(src, ass, max(0.0, at))


# ------------------------------------------------------------------ 2) legendas
def spoken_script(row: dict, video: Path) -> str:
    """O texto que a voz clonada disse, se o Studio o tiver (guião do vídeo do zero ou falas do «Eu a falar»)."""
    sc = _script(row)
    if sc.get("guiao"):
        return str(sc["guiao"])
    falas = [p.get("fala", "") for p in sc.get("planos") or [] if isinstance(p, dict)]
    if any(falas):
        return " ".join(f for f in falas if f)
    sb = video.parent / "storyboards" / f"{video.stem}.json"
    if not sb.exists() and sc.get("origem"):              # vídeo que já veio de outro (ex.: texto por cima)
        stem = re.sub(r"_(texto|legendas)_\d{8}_\d{6}$", "", video.stem)
        for p in (config.DATA_DIR / "media" / row["account_id"]).rglob(f"storyboards/{stem}*.json"):
            sb = p
            break
    if sb.exists():
        try:
            data = json.loads(sb.read_text(encoding="utf-8"))
            return " ".join(s.get("voiceover", "").strip() for s in data.get("scenes") or [] if s.get("voiceover"))
        except (ValueError, OSError):
            return ""
    return ""


def align_to_script(words: list[dict], script: str, min_ratio: float = 0.5) -> tuple[list[dict], bool]:
    """Troca as palavras ouvidas pelas do guião (mesma ortografia e pontuação), com os tempos ouvidos.
    Devolve (palavras, usou_guião). Se o guião não bater com o que se ouve, fica a transcrição."""
    toks = script.split()
    if not words or not toks:
        return words, False
    a = [ts._norm_word(w["word"]) for w in words]
    b = [ts._norm_word(t) for t in toks]
    sm = SequenceMatcher(None, a, b, autojunk=False)
    if sm.ratio() < min_ratio:
        return words, False
    out: list[dict] = []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            for k in range(i2 - i1):
                out.append({"start": words[i1 + k]["start"], "end": words[i1 + k]["end"], "word": toks[j1 + k]})
        elif op in ("replace", "insert") and j2 > j1:
            if i2 > i1:
                t0, t1 = words[i1]["start"], words[i2 - 1]["end"]
            else:                                       # palavra do guião que não se ouviu: entre as vizinhas
                t0 = words[i1 - 1]["end"] if i1 > 0 else words[0]["start"]
                t1 = words[i1]["start"] if i1 < len(words) else t0 + 0.3 * (j2 - j1)
                if t1 <= t0:
                    t1 = t0 + 0.25 * (j2 - j1)
            out += ts.spread_words(" ".join(toks[j1:j2]), t0, t1)
        # «delete»: palavra ouvida que não está no guião (ruído): fica de fora
    return out, True


def _phrases(words: list[dict], max_words: int = 12) -> list[dict]:
    out, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        end_sentence = bool(re.search(r"[.!?…]$", w["word"]))
        pause = nxt is not None and nxt["start"] - w["end"] > 0.6
        if nxt is None or end_sentence or pause or len(cur) >= max_words:
            out.append({"inicio": round(cur[0]["start"], 2), "fim": round(cur[-1]["end"], 2),
                        "texto": " ".join(x["word"] for x in cur), "palavras": cur})
            cur = []
    return out


def prepare(conn, post_id: int, transcriber=None) -> dict:
    """Transcreve (e alinha com o guião, se houver) e guarda a proposta de legendas para o David rever."""
    from .video_editor import NoAudio, transcribe
    row, _mid, src = post_video(conn, post_id)
    try:
        segs = (transcriber or transcribe)(src)
    except NoAudio:
        raise VideoTextError(f"A #{post_id} não tem som: não há fala para legendar.") from None
    words = [{"start": float(w["start"]), "end": float(w["end"]), "word": w["word"].strip()}
             for s in segs for w in (s.get("words") or ts.spread_words(s["text"], s["start"], s["end"]))
             if str(w.get("word", "")).strip()]
    if not words:
        raise VideoTextError(f"Não ouvi fala na #{post_id} (só música ou silêncio): não há legendas para pôr.")
    script = spoken_script(row, src)
    words, used = align_to_script(words, script) if script else (words, False)
    data = {"video": str(src), "mtime": src.stat().st_mtime, "fonte": "guião" if used else "transcrição",
            "frases": _phrases(words), "criado": datetime.now().isoformat(timespec="seconds")}
    ts._put(conn, _KEY + str(post_id), data)
    return data


def load(conn, post_id: int) -> dict | None:
    d = ts._get(conn, _KEY + str(int(post_id)))
    if not d:
        return None
    if not Path(d["video"]).exists():
        return None
    return d


def correct(conn, post_id: int, correcoes) -> dict:
    """Correções do David: {número da frase (1…): texto novo} ou [{"n": 3, "texto": "…"}]. Texto vazio = tira a
    frase. Com o mesmo número de palavras os tempos ficam; senão repartem-se pela duração da frase."""
    d = load(conn, post_id)
    if not d:
        raise VideoTextError(f"Ainda não há legendas preparadas para a #{post_id} (primeiro: preparar as legendas).")
    if isinstance(correcoes, str):
        try:
            correcoes = json.loads(correcoes)
        except ValueError:
            raise VideoTextError("As correções têm de vir como lista de {n, texto}.") from None
    if isinstance(correcoes, dict):
        correcoes = [{"n": k, "texto": v} for k, v in correcoes.items()]
    frases = d["frases"]
    drop = set()
    for c in correcoes or []:
        try:
            n = int(c["n"])
        except (KeyError, TypeError, ValueError):
            raise VideoTextError("Cada correção precisa do número da frase (n) e do texto.") from None
        if not 1 <= n <= len(frases):
            raise VideoTextError(f"Não há a frase {n} (há {len(frases)}).")
        f = frases[n - 1]
        new = " ".join(str(c.get("texto", "")).split())
        if not new:
            drop.add(n - 1)
            continue
        toks = new.split()
        if len(toks) == len(f["palavras"]):
            f["palavras"] = [{**w, "word": t} for w, t in zip(f["palavras"], toks)]
        else:
            f["palavras"] = ts.spread_words(new, f["inicio"], f["fim"])
        f["texto"] = new
        f["corrigida"] = True
    d["frases"] = [f for i, f in enumerate(frases) if i not in drop]
    ts._put(conn, _KEY + str(post_id), d)
    return d


def _phrases_for_ass(d: dict) -> list[dict]:
    return [{"start": f["inicio"], "end": f["fim"], "words": f["palavras"], "text": f["texto"]} for f in d["frases"]]


def subtitle(conn, post_id: int, style: dict) -> dict:
    row, mid, src = post_video(conn, post_id)
    d = load(conn, post_id)
    if not d or d.get("video") != str(src):
        raise VideoTextError(f"Primeiro preparo as legendas da #{post_id} para o David rever.")
    w, h = size(src)
    ass = ts.subtitles_ass(style, _phrases_for_ass(d), w, h)
    out = ts.burn(src, ass, _out(row["account_id"], src.stem, "legendas"))
    pid = _new_draft(conn, row, mid, out, {"legendas": {"fonte": d["fonte"], "frases": len(d["frases"]),
                                                         "estilo": style},
                                           "guiao": " ".join(f["texto"] for f in d["frases"])}, "legendas")
    return {"post_id": pid, "video": str(out), "frases": len(d["frases"])}


def subtitle_preview(conn, post_id: int, style: dict, clip: bool = False) -> Path:
    _row, _mid, src = post_video(conn, post_id)
    d = load(conn, post_id)
    if not d:
        raise VideoTextError(f"Primeiro preparo as legendas da #{post_id}.")
    w, h = size(src)
    ass = ts.subtitles_ass(style, _phrases_for_ass(d), w, h)
    f = d["frases"][0]
    if clip:
        return ts.preview_clip(src, ass, max(0.0, f["inicio"] - 0.2), 3.0)
    ws = f["palavras"]
    at = ws[min(1, len(ws) - 1)]["start"] + 0.05 if ws else f["inicio"] + 0.2
    return ts.preview_frame(src, ass, at)


def styles_sheet(conn, post_id: int, text: str = "", kind: str = "texto") -> Path:
    """Os estilos prontos (e os guardados) aplicados ao mesmo fotograma do vídeo, numa só imagem numerada."""
    row, _mid, src = post_video(conn, post_id)
    w, h = size(src)
    total = duration(src)
    d = load(conn, post_id) if kind == "legendas" else None
    frames = []
    cat = ts.catalogue(conn)[:9]
    for item in cat:
        st = item["estilo"]
        if d:
            ass = ts.subtitles_ass(st, _phrases_for_ass(d), w, h)
            f = d["frases"][0]
            ws = f["palavras"]
            at = ws[min(1, len(ws) - 1)]["start"] + 0.05 if ws else f["inicio"] + 0.2
        else:
            sample = text or (row.get("hook") or row.get("title") or "O teu texto aqui")
            ass = ts.overlay_ass(st, sample, w, h, 0, total)
            at = _sample_time(0, total, st)
        label = ts.CURTO.get(item["id"], item["nome"]) if item["tipo"] == "pronto" else item["nome"]
        frames.append((label, ts.preview_frame(src, ass, max(0.0, at))))
    return ts.contact_sheet(frames, f"estilos_{post_id}_{kind}_{datetime.now():%H%M%S}.jpg")
