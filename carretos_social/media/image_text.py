"""Texto por cima das IMAGENS e de CADA SLIDE dos carrosséis (pedido do David, 15/12/2026).

- Em TODAS as contas e em qualquer imagem (escura, clara, foto real, gerada no fal.ai ou da biblioteca).
- Nas contas «Escuro premium» o feed continua sem texto por omissão; leva texto só quando o David pede.
- Estilo à escolha do David (text_styles: letra, tamanho, cor, contorno, sombra, caixa, posição, maiúsculas…),
  com pré-visualização antes de gerar.
- A cor adapta-se à imagem (campo «adaptar», ligado por omissão): letra clara em fundos escuros e letra escura,
  com contorno claro, em fundos claros, medido na zona onde o texto fica.
- Feed 4:5 (1080×1350): texto a ≥70 px das margens laterais (acima dos 35 px pedidos) e 80 px em cima/em baixo.
- Uma publicação que já existe dá sempre um RASCUNHO NOVO (o original fica igual). Sem custo externo.
"""
from __future__ import annotations

import json
import subprocess
from datetime import datetime
from pathlib import Path

from .. import config
from ..db import add_media, add_post, get_post, media_paths
from . import text_styles as ts

IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp")
BRIGHT = 0.58                                   # luminância média (0–1) a partir da qual o fundo conta como claro


class ImageTextError(ValueError):
    pass


def zones_for(width: int, height: int) -> str:
    return "story" if abs(width / height - 9 / 16) < 0.02 else "feed"


def band_luminance(path: str | Path, position: str) -> float:
    """Luminância média da faixa onde o texto fica (cima, meio ou baixo)."""
    from PIL import Image, ImageStat
    with Image.open(path) as im:
        g = im.convert("L")
        w, h = g.size
        box = {"cima": (0, 0, w, int(h * 0.38)), "meio": (0, int(h * 0.3), w, int(h * 0.7)),
               "baixo": (0, int(h * 0.62), w, h)}[position]
        return ImageStat.Stat(g.crop(box)).mean[0] / 255


def adapted(style: dict, path: str | Path) -> tuple[dict, bool]:
    """(estilo, fundo_claro): com «adaptar», a letra passa a escura num fundo claro (se não houver caixa)."""
    s = ts.normalize(style)
    if not s["adaptar"] or s["caixa"]:
        return s, False
    if band_luminance(path, s["posicao"]) < BRIGHT:
        return s, False
    return {**s, "cor": "#141414", "destaque": s["destaque"] if s["destaque"] != s["cor"] else "#141414"}, True


def render(src: str | Path, text: str, style: dict, out: str | Path) -> Path:
    """Uma imagem com o texto por cima (sem animação: é uma imagem)."""
    from PIL import Image
    src, out = Path(src), Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src) as im:
        w, h = im.size
    s, light = adapted({**ts.normalize(style), "animacao": "nenhuma"}, src)
    ass_path = out.with_suffix(".ass")
    ass_path.write_text(ts.overlay_ass(s, text, w, h, 0, 10, zones_for(w, h), light), encoding="utf-8")
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vf", ts.subs_filter(ass_path),
                        "-frames:v", "1", "-q:v", "2", str(out)], capture_output=True, text=True)
    ass_path.unlink(missing_ok=True)
    if r.returncode != 0 or not out.exists():
        raise ImageTextError("Não consegui pôr o texto na imagem: " + (r.stderr or "")[-300:])
    return out


def post_images(conn, post_id: int) -> tuple[dict, list[tuple[int, Path]]]:
    row = get_post(conn, int(post_id))
    if not row:
        raise ImageTextError(f"A publicação #{post_id} não existe.")
    ids = json.loads(row["media_ids"] or "[]")
    imgs = [(int(i), Path(p)) for i, p in zip(ids, media_paths(conn, ids))
            if str(p).lower().endswith(IMAGE_EXT) and Path(p).exists()]
    if not imgs:
        raise ImageTextError(f"A publicação #{post_id} não tem imagens (para vídeos: texto_em_video).")
    return dict(row), imgs


def slide_texts(row: dict) -> list[str]:
    """As frases que o Studio guardou para os slides (carrosséis com rosto/de frases, imagem com frase)."""
    try:
        sc = json.loads(row.get("script") or "{}") or {}
    except ValueError:
        sc = {}
    texts = sc.get("slides") or []
    if not texts and sc.get("story", {}).get("texto"):
        texts = [sc["story"]["texto"]]
    return [str(t) for t in texts if str(t).strip()]


def plan(conn, post_id: int, textos=None) -> tuple[dict, list[tuple[int, Path]], list[str]]:
    """(publicação, imagens, texto de cada imagem). Sem textos: os do Studio. Texto vazio = slide sem texto."""
    row, imgs = post_images(conn, post_id)
    if isinstance(textos, str):
        try:
            textos = json.loads(textos)
        except ValueError:
            textos = [textos]
    texts = [str(t or "") for t in (textos or [])]
    if not any(t.strip() for t in texts):              # nada dado (ou só vazios): as frases que o Studio guardou
        texts = slide_texts(row)
    if not any(t.strip() for t in texts):
        try:
            keys = sorted((json.loads(row.get("script") or "{}") or {}).keys())
        except (ValueError, AttributeError):
            keys = []
        raise ImageTextError(f"Não tenho as frases da #{post_id} guardadas (dados da publicação: "
                             f"{', '.join(keys) or 'nenhuns'}): diz-me o texto de cada imagem.")
    if len(texts) > len(imgs):
        raise ImageTextError(f"A #{post_id} tem {len(imgs)} imagem(ns) e vieram {len(texts)} textos.")
    texts += [""] * (len(imgs) - len(texts))
    return row, imgs, texts


def _out_dir(account_id: str) -> Path:
    d = config.DATA_DIR / "media" / account_id / "texto" / f"imagens_{datetime.now():%Y%m%d_%H%M%S_%f}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def apply(conn, post_id: int, style: dict, textos=None) -> dict:
    """Rascunho NOVO com o texto por cima de cada imagem (o original não muda)."""
    row, imgs, texts = plan(conn, post_id, textos)
    out = _out_dir(row["account_id"])
    new_ids = []
    for k, ((mid, path), text) in enumerate(zip(imgs, texts), 1):
        dst = render(path, text, style, out / f"slide_{k:02d}.jpg") if text.strip() else path
        meta = {"account": row["account_id"], "origem_post": row["id"], "texto_por_cima": bool(text.strip())}
        new_ids.append(add_media(conn, "image", str(dst), mid, meta))
    try:
        sc = json.loads(row.get("script") or "{}") or {}
    except ValueError:
        sc = {}
    sc.update({"origem": row["id"], "texto_nas_imagens": {"textos": texts, "estilo": ts.normalize(style)}})
    try:
        tags = json.loads(row.get("hashtags") or "[]")
    except ValueError:
        tags = []
    pid = add_post(conn, account_id=row["account_id"], format=row.get("format") or "image", pillar=row.get("pillar"),
                   title=f"{row.get('title') or 'Imagens'} · texto"[:80], hook=row.get("hook") or "",
                   caption=row.get("caption") or "", hashtags=tags, media_ids=new_ids, cover_id=new_ids[0],
                   script=json.dumps(sc, ensure_ascii=False), scheduled_at=None, status="draft")
    return {"post_id": pid, "imagens": len(new_ids), "com_texto": sum(1 for t in texts if t.strip())}


def preview(conn, post_id: int, style: dict, textos=None) -> Path:
    """Todas as imagens com o texto, numa só folha (para ver no telemóvel antes de gerar)."""
    _row, imgs, texts = plan(conn, post_id, textos)
    d = ts.preview_dir() / f"img_{post_id}_{datetime.now():%H%M%S%f}"
    d.mkdir(parents=True, exist_ok=True)
    frames = []
    for k, ((_mid, path), text) in enumerate(zip(imgs, texts), 1):
        p = render(path, text, style, d / f"{k:02d}.jpg") if text.strip() else path
        frames.append((f"slide {k}", p))
    return ts.contact_sheet(frames, f"imgs_{post_id}_{datetime.now():%H%M%S%f}.jpg")


def styles_sheet(conn, post_id: int, text: str = "") -> Path:
    """Os estilos (prontos + guardados) na 1.ª imagem da publicação, numerados."""
    row, imgs = post_images(conn, post_id)
    sample = text or (slide_texts(row) or [row.get("hook") or row.get("title") or "O teu texto aqui"])[0]
    d = ts.preview_dir() / f"est_{post_id}_{datetime.now():%H%M%S%f}"
    d.mkdir(parents=True, exist_ok=True)
    frames = []
    for i, item in enumerate(ts.catalogue(conn)[:9], 1):
        label = ts.CURTO.get(item["id"], item["nome"]) if item["tipo"] == "pronto" else item["nome"]
        frames.append((label, render(imgs[0][1], sample, item["estilo"], d / f"{i:02d}.jpg")))
    return ts.contact_sheet(frames, f"estilos_img_{post_id}_{datetime.now():%H%M%S}.jpg")
