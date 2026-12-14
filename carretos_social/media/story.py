"""Stories com texto (pedido do David a 14/12/2026).

- Formato 9:16, 1080×1920, com o texto fora das zonas que o Instagram/Facebook tapam: 250 px em cima (nome da
  conta, barra de progresso) e 340 px em baixo (caixa de resposta) — medidas indicadas pelo David a 14/12/2026.
  Posição do texto: cima, meio ou baixo.
- Texto numa imagem do feed 4:5: a grelha do perfil mostra-a em 3:4 (1012×1350) e corta ~34 px de cada lado;
  o texto fica a 70 px das margens laterais (mínimo pedido: 35 px).
- Fundo: uma fotografia (biblioteca, publicação existente ou imagem gerada no fal.ai) ou o fundo da marca.
  Fotografias que não são 9:16 (ex.: 4:5) não se cortam: ficam inteiras ao centro, sobre a mesma foto desfocada.
- Contas com o estilo «Escuro premium» (Instagram pessoal e Página do David): é a exceção das stories ao «sem texto
  por cima». Fundo escuro tratado pelo estilo, letra branca/prata, tipo de letra sóbrio, sem logótipos nem molduras.
- Outras contas: a identidade visual de cada conta (cores, letra, logótipo), como as outras imagens do Studio.
O texto lê-se sempre: atrás dele há um véu escuro suave que acompanha a posição escolhida.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

SIZE = (1080, 1920)
SAFE_TOP = 250            # px (a 1080×1920) sem texto em cima…
SAFE_BOTTOM = 340         # …e em baixo (caixa de resposta da story)
SIDE = 90                 # margem lateral (os botões da story ficam à direita)
POSITIONS = ("cima", "meio", "baixo")
SS = 2                    # supersampling (texto sem serrilhado)

# estilo «Escuro premium»: branco quente e prata, sem dourado nem cor
DARK_TEXT = (242, 242, 240)
DARK_SECOND = (192, 194, 198)


class StoryError(ValueError):
    """A story não se consegue fazer (mensagem pronta a mostrar)."""


def normalize_position(pos: str | None) -> str:
    p = (pos or "").strip().lower()
    p = {"topo": "cima", "em cima": "cima", "top": "cima", "centro": "meio", "center": "meio", "middle": "meio",
         "fundo": "baixo", "em baixo": "baixo", "bottom": "baixo"}.get(p, p)
    return p if p in POSITIONS else "meio"


def _font(bold: bool, size: int, dark: bool) -> ImageFont.FreeTypeFont:
    from ..config import brand
    v = brand()["visual"]
    cands = []
    if dark:                               # sóbrio: peso médio/semi-negrito, nunca o extra-negrito
        reg = str(v.get("font_regular") or "")
        cands += [reg.replace("Medium", "SemiBold"), reg]
    else:
        cands.append(str(v.get("font_bold" if bold else "font_regular") or ""))
    cands += ["DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"]
    for c in cands:
        if not c:
            continue
        try:
            return ImageFont.truetype(c, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _wrap(draw, text: str, font, max_w: int) -> list[str]:
    out: list[str] = []
    for para in text.splitlines() or [""]:
        line = ""
        for word in para.split():
            test = f"{line} {word}".strip()
            if draw.textlength(test, font=font) <= max_w or not line:
                line = test
            else:
                out.append(line)
                line = word
        out.append(line)
    while out and not out[-1]:
        out.pop()
    return out


def _fit(draw, text: str, max_w: int, max_h: int, start: int, dark: bool, min_size: int = 40):
    size = start
    while True:
        font = _font(True, size, dark)
        lines = _wrap(draw, text, font, max_w)
        h = len(lines) * size * 1.22
        if (h <= max_h and all(draw.textlength(l, font=font) <= max_w for l in lines)) or size <= min_size:
            return font, lines, size
        size -= 4


def _background(photo: str | Path | None, size, dark: bool) -> Image.Image:
    """Fundo 9:16: foto 9:16 a encher; outras proporções inteiras ao centro sobre a própria foto desfocada."""
    W, H = size
    if photo and Path(photo).exists():
        src = ImageOps.exif_transpose(Image.open(photo)).convert("RGB")
        if dark:
            from .. import style
            src = style.prepare(src)
        r = src.width / src.height
        if abs(r / (W / H) - 1) <= 0.08 or r < W / H:      # já é 9:16 (ou mais alta): enche, corta pouco
            img = ImageOps.fit(src, (W, H), Image.LANCZOS, centering=(0.5, 0.42))
        else:                                               # 4:5, 1:1, horizontal: não se corta a imagem
            back = ImageOps.fit(src, (W, H), Image.LANCZOS).filter(ImageFilter.GaussianBlur(W // 18))
            back = ImageEnhance.Brightness(back).enhance(0.45 if dark else 0.6)
            fg = src.resize((W, max(1, round(W / r))), Image.LANCZOS)
            back.paste(fg, (0, (H - fg.height) // 2))
            img = back
        if not dark:
            img = ImageEnhance.Contrast(img).enhance(1.05)
        return img.convert("RGBA")
    if dark:                                                # fundo escuro com uma luz prateada, sem cor
        img = Image.new("RGB", (W, H), (8, 8, 9))
        glow = Image.new("RGB", (W, H), (0, 0, 0))
        ImageDraw.Draw(glow).ellipse((W * 0.05, H * 0.18, W * 0.95, H * 0.62), fill=(62, 64, 68))
        return Image.blend(img, glow.filter(ImageFilter.GaussianBlur(W // 4)), 0.8).convert("RGBA")
    from . import image_gen
    return image_gen._background(None, (W, H))


def _scrim(size, y0: int, y1: int, strength: int) -> Image.Image:
    """Véu escuro suave atrás do texto (só na faixa do texto, com as pontas esbatidas)."""
    W, H = size
    pad = int(H * 0.08)
    mask = Image.new("L", (1, H), 0)
    for y in range(H):
        if y0 <= y <= y1:
            a = strength
        elif y0 - pad < y < y0:
            a = int(strength * ((y - (y0 - pad)) / pad) ** 1.6)
        elif y1 < y < y1 + pad:
            a = int(strength * (((y1 + pad) - y) / pad) ** 1.6)
        else:
            a = 0
        mask.putpixel((0, y), a)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    layer.putalpha(mask.resize((W, H)))
    return layer


def render(text: str, out: str | Path, *, photo: str | Path | None = None, position: str = "meio",
           dark: bool | None = None, size=SIZE) -> Path:
    """Desenha a story (texto por cima do fundo) e grava em JPEG. A identidade visual é a da conta ativa
    (config.account(...) antes de chamar); `dark` força o estilo «Escuro premium»."""
    from .. import style
    from ..config import brand
    text = "\n".join(l.strip() for l in (text or "").strip().splitlines())   # quebras de linha do David ficam
    if not text.strip():
        raise StoryError("Falta o texto da story.")
    if len(text) > 400:
        raise StoryError("O texto é demasiado longo para uma story (máximo ~400 caracteres): encurta-o.")
    dark = style.is_dark() if dark is None else dark
    position = normalize_position(position)
    W, H = size[0] * SS, size[1] * SS
    k = W / 1080
    safe_top, safe_bottom, side = int(SAFE_TOP * k), int(SAFE_BOTTOM * k), int(SIDE * k)
    gap = int(60 * k)                                       # folga dentro da zona segura
    img = _background(photo, (W, H), dark)
    d = ImageDraw.Draw(img)
    max_w = W - 2 * side
    zone_h = H - safe_top - safe_bottom - 2 * gap
    font, lines, fs = _fit(d, text, max_w, int(zone_h * (0.75 if position == "meio" else 0.55)),
                           int(92 * k), dark, min_size=int(44 * k))
    line_h = int(fs * 1.22)
    block_h = len(lines) * line_h
    if position == "cima":
        y = safe_top + gap
    elif position == "baixo":
        y = H - safe_bottom - gap - block_h
    else:
        y = safe_top + gap + (zone_h - block_h) // 2
    v = brand()["visual"]
    hexc = lambda c: tuple(int(c.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))   # noqa: E731
    if photo:                                               # foto por trás: véu para o texto se ler
        img.alpha_composite(_scrim((W, H), y - int(30 * k), y + block_h + int(30 * k), 170 if dark else 150))
        d = ImageDraw.Draw(img)
    fill = DARK_TEXT if dark else hexc(v["colors"]["text"])
    align_center = dark or position == "meio"
    if not dark:                                            # identidade da conta: barra de destaque por cima
        bar_w, bar_h = int(W * 0.14), max(6, fs // 9)
        bx = (W - bar_w) // 2 if align_center else side
        d.rectangle((bx, y - int(fs * 0.5), bx + bar_w, y - int(fs * 0.5) + bar_h), fill=hexc(v["colors"]["accent"]))
    for line in lines:
        lw = d.textlength(line, font=font)
        x = (W - lw) / 2 if align_center else side
        if dark:                                            # sombra muito suave (sem contorno nem caixa)
            d.text((x + int(2 * k), y + int(3 * k)), line, font=font, fill=(0, 0, 0, 150))
        d.text((x, y), line, font=font, fill=fill)
        y += line_h
    if not dark:                                            # logótipo do lado oposto ao texto, dentro da zona segura
        _logo(img, top=position != "cima", safe_top=safe_top, safe_bottom=safe_bottom)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").resize(size, Image.LANCZOS).save(out, quality=95, subsampling=0, optimize=True)
    return out


def _logo(img: Image.Image, *, top: bool, safe_top: int, safe_bottom: int) -> None:
    """Logótipo da conta pequeno, ao centro, logo dentro da zona segura (nunca nas zonas tapadas pela app)."""
    from ..config import ROOT, brand
    v = brand()["visual"]
    p = v.get("logo")
    path = (ROOT / p) if p and not Path(p).is_absolute() else Path(p or "")
    if not (p and path.exists()):
        return
    W, H = img.size
    logo = Image.open(path).convert("RGBA")
    if logo.getbbox():
        logo = logo.crop(logo.getbbox())
    logo.thumbnail((int(W * 0.30), int(W * 0.07)), Image.LANCZOS)
    y = safe_top + int(W * 0.02) if top else H - safe_bottom - logo.height - int(W * 0.02)
    img.alpha_composite(logo, ((W - logo.width) // 2, y))


def render_feed(text: str, src: str | Path, out: str | Path, position: str = "baixo") -> Path:
    """Texto por cima de uma imagem do feed, no tamanho dela (contas sem o estilo «Escuro premium»)."""
    from .. import style
    if style.is_dark():
        raise StoryError(f"No feed das contas com o estilo «{style.LABEL}» não vai texto por cima da imagem "
                         f"(só nas stories). Faz uma story com este texto.")
    im = Image.open(src)
    w, h = im.size
    return render(text, out, photo=src, position=position, dark=False, size=(w, h)) if abs(w / h - 9 / 16) < 0.02 \
        else _render_same_size(text, src, out, position)


def _render_same_size(text: str, src, out, position: str) -> Path:
    """Feed (4:5, 1:1…): a imagem inteira, texto na zona escolhida com véu, sem zonas tapadas de story."""
    from ..config import brand
    base = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
    w, h = base.size
    W, H = w * SS, h * SS
    img = base.resize((W, H), Image.LANCZOS).convert("RGBA")
    d = ImageDraw.Draw(img)
    k = W / 1080
    side, gap = int(70 * k), int(70 * k)           # ≥35 px: a grelha 3:4 corta ~34 px de cada lado
    font, lines, fs = _fit(d, text, W - 2 * side, int(H * 0.32), int(80 * k), False, int(36 * k))
    line_h = int(fs * 1.22)
    block_h = len(lines) * line_h
    pos = normalize_position(position)
    y = gap if pos == "cima" else (H - gap - block_h if pos == "baixo" else (H - block_h) // 2)
    img.alpha_composite(_scrim((W, H), y - int(25 * k), y + block_h + int(25 * k), 150))
    d = ImageDraw.Draw(img)
    v = brand()["visual"]
    fill = tuple(int(v["colors"]["text"].lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    for line in lines:
        lw = d.textlength(line, font=font)
        d.text(((W - lw) / 2 if pos == "meio" else side, y), line, font=font, fill=fill)
        y += line_h
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").resize((w, h), Image.LANCZOS).save(out, quality=95, subsampling=0, optimize=True)
    return out


STORY_SECONDS = (5, 60)          # story de vídeo: até 60 s (API da Meta)


def to_video(image: str | Path, music: str | Path, out: str | Path, seconds: float = 15.0,
             start: float = 0.0) -> Path:
    """Story com música: a imagem 9:16 parada durante `seconds`, com a faixa a começar em `start` (perto do momento
    forte), entrada e saída suaves do som. H.264 + AAC, 30 fps (o que o Instagram e o Facebook pedem)."""
    import subprocess
    seconds = max(STORY_SECONDS[0], min(STORY_SECONDS[1], float(seconds or 15)))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    fade = min(1.5, seconds / 6)
    cmd = ["ffmpeg", "-y", "-v", "error", "-loop", "1", "-framerate", "30", "-i", str(image),
           "-ss", f"{max(0.0, start):.2f}", "-i", str(music),
           "-t", f"{seconds:.2f}", "-map", "0:v", "-map", "1:a",
           "-vf", "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,"
                  "setsar=1,format=yuv420p",
           "-af", f"afade=t=in:d=0.4,afade=t=out:st={seconds - fade:.2f}:d={fade:.2f}",
           "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage", "-crf", "18", "-r", "30",
           "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-shortest", "-movflags", "+faststart", str(out)]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise StoryError(f"não consegui juntar a música à story: {res.stderr[-300:]}")
    return out
