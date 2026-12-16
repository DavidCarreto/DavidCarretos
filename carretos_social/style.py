"""Perfil de estilo «Escuro premium» (pedido do David a 08/12/2026).

Só nas contas com `style: escuro_premium` em config/accounts.yaml: o Instagram pessoal @davidcarretos
(ig_davidcarreto), a Página «David Carreto Especialista Mercedes» (fb_davidpagina) e, desde 16/12/2026, o TikTok
pessoal (tt_davidcarreto). A Carretos Group, a AURON e o Carreto Clips ficam como estavam.

Regra de 16/12/2026: base preto/branco/cinzento, letras brancas, sem dourado, sem riscas, sem assinatura nas
imagens, legendas muito curtas, capas limpas. A cor é uma exceção intencional (tom «cor»), nunca por omissão.
«Imagem com frase» leva a frase em branco; carrosséis informativos levam texto branco curto (o Studio decide pelo
tema, o David troca: --slide-text sim|nao).

- Imagem: preto, cinzento escuro, prata e luz branca dirigida. Pouca cor (dessaturado), exposição baixa, contraste
  alto, sombras profundas, mas a cara, o carro e o detalhe técnico têm de se ler: uma imagem demasiado escura é
  aclarada e, se mesmo assim ficar escura demais, é recusada. Um só tema, sem texto, molduras nem logótipos.
  Fotos e carrosséis em 4:5; vídeos em 9:16. Capa do reel = fotograma escuro do próprio vídeo, sem título.
- Legendas: 1–2 linhas, até 150 caracteres, tom confiante, simples, premium e humano; sem linguagem de venda,
  preços nem descontos; até 3 hashtags (assinatura #Continue quando fizer sentido); no máximo 1 emoji.
- Grelha: as propostas alternam automóvel → retrato do David → detalhe técnico → oficina → equipa → liderança.
- Colaboração: quando outra conta convida @davidcarretos como colaborador, avisa se a imagem não segue o estilo.
"""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
from pathlib import Path

ESCURO = "escuro_premium"
LABEL = "Escuro premium"

# afinável em config/brand.yaml → estilos.escuro_premium (os valores abaixo são o ponto de partida)
DEFAULTS = {
    "saturation": 0.10,        # 0 = preto e branco; fica um resto de cor (pele, metal) para não ficar «morto»
    "contrast": 1.22,
    "brightness": -0.04,
    "gamma": 0.95,             # < 1 escurece os meios-tons
    "target_min": 40,          # luminância média (0–255) depois do tratamento: abaixo disto aclara
    "target_max": 92,          # acima disto escurece (fundos claros)
    "reject_below": 30,        # mesmo aclarada, abaixo disto recusa (cara/carro deixam de se ler)
    "vignette": 0.32,
    "caption_max": 150,
    "hashtags_max": 3,
    "emoji_max": 1,
}

CAPTION_MODELS = [
    "Sem atalhos. Só precisão.",
    "O problema raramente está onde parece.",
    "Segunda-feira. Mangas arregaçadas.",
    "Ninguém chega longe sozinho.",
    "Comecei com uma chave na mão. Hoje, com uma equipa.",
    "Desde 2014. O mesmo sonho.",
]
SIGNATURE_TAG = "#Continue"

GRID_SEQUENCE = ["automovel", "retrato", "detalhe_tecnico", "oficina", "equipa", "lideranca"]
GRID_LABELS = {"automovel": "Automóvel", "retrato": "Retrato do David", "detalhe_tecnico": "Detalhe técnico",
               "oficina": "Oficina", "equipa": "Equipa", "lideranca": "Liderança"}
# o que se pede à imagem de cada tema (cenas para «O meu rosto» e pesquisa na biblioteca)
GRID_SCENES = {
    "automovel": "a dark Mercedes-Benz car in a dim workshop, single directional white light, deep shadows",
    "retrato": "portrait, serious confident look, dark background, single directional white light",
    "detalhe_tecnico": "close detail of an engine part, metal reflections, dark background, directional light",
    "oficina": "inside a dark workshop at night, one car on the lift, cold white light, lots of shadow",
    "equipa": "a mechanic team working in a dim workshop, silhouettes, directional white light",
    "lideranca": "standing alone in an empty dark workshop, thinking, single beam of light",
}
LIGHT_PROMPT = ("bright editorial photo, soft natural daylight, light airy tones, clean high-key lighting, "
                "natural colors, single subject, plain clean background, no stripes, no repeating patterns, "
                "no text, no logo, no frame")


def tone_of(tone: str | None, account_id: str | None = None) -> str:
    """«escuro» | «claro»: o pedido do David manda; sem pedido, as contas «Escuro premium» ficam escuras."""
    t = str(tone or "").strip().lower()
    if t in ("escuro", "escura", "dark"):
        return "escuro"
    if t in ("claro", "clara", "light"):
        return "claro"
    if t in ("cor", "cores", "com cor", "colorido", "colorida", "color", "colour"):
        return "cor"          # 16/12/2026: cor como exceção intencional e elegante (nunca por omissão nas pessoais)
    return "escuro" if is_dark(account_id) else ""


DARK_PROMPT = ("dark premium editorial photo, black and charcoal tones with silver highlights, low key lighting, "
               "high contrast, deep shadows, single subject, lots of negative space, muted desaturated colors, "
               "plain clean background, no stripes, no repeating patterns, no blinds, "
               "no text, no logo, no frame, no saturated colors, no red, no yellow, no gold")
# 16/12/2026: a cor é uma exceção intencional e elegante (uma cor dominante, controlada), nunca ruído
COLOR_PROMPT = ("premium editorial photo, one intentional elegant color accent in a controlled palette, natural "
                "rich but restrained colors, soft directional light, single subject, clean composition, plain clean "
                "background, no stripes, no repeating patterns, no text, no logo, no frame, no gold")


# 16/12/2026: nas contas pessoais as letras são brancas, curtas e sem dourado. Carrosséis INFORMATIVOS (dicas, passos,
# «3 sinais de…», perguntas) levam texto nos slides por omissão; os de imagem/autoridade ficam limpos. As capas nunca.
INFORMATIVE = re.compile(
    r"(\b\d+\s+(dicas?|passos?|sinais?|erros?|raz[õo]es|regras?|coisas|formas|maneiras|sintomas?|mitos?|perguntas?)\b|"
    r"\b(dicas?|passos?|sinais?|erros?\s+a\s+evitar|como\s+(saber|evitar|fazer|escolher|identificar)|checklist|"
    r"sintomas?|mitos?|guia|o\s+que\s+(fazer|saber|verificar)|porqu[eê]|quando\s+(trocar|mudar|fazer))\b|\?)", re.I)


def informative(*texts: str) -> bool:
    """O tema/as frases pedem texto nos slides (conteúdo informativo)?"""
    return any(INFORMATIVE.search(t or "") for t in texts)


def slide_text_choice(choice: str | None, *texts: str) -> bool:
    """«Texto nos slides»: «sim»/«não» do David mandam; «automático» (ou vazio) = o Studio decide pelo tema."""
    c = str(choice or "").strip().lower()
    if c in ("sim", "s", "yes", "1", "true", "com"):
        return True
    if c in ("nao", "não", "n", "no", "0", "false", "sem"):
        return False
    return informative(*texts)


def white_text_style() -> dict:
    """Letra branca, sóbria e curta para as contas pessoais (sem dourado; não muda de cor com o fundo)."""
    from .media.text_styles import PRESETS
    return {**PRESETS["sobrio"], "nome": "Branco (contas pessoais)", "cor": "#FFFFFF", "destaque": "#FFFFFF",
            "adaptar": False, "posicao": "baixo"}


class StyleError(ValueError):
    """A imagem/vídeo não pode seguir o estilo (ex.: demasiado escuro para se ver a cara ou o carro)."""


# ------------------------------------------------------------------ configuração
def settings(name: str = ESCURO) -> dict:
    from .config import _brand_base
    over = ((_brand_base().get("estilos") or {}).get(name) or {})
    return {**DEFAULTS, **{k: v for k, v in over.items() if v is not None}}


def of_account(account_id: str | None) -> str:
    from .config import accounts
    acc = accounts().get(account_id or "")
    return (acc.style if acc else "") or ""


def is_dark(account_id: str | None = None) -> bool:
    """A conta (ou, sem conta, a conta ativa nesta tarefa) usa o estilo «Escuro premium»?"""
    if account_id is not None:
        return of_account(account_id) == ESCURO
    from .config import active_style
    return active_style() == ESCURO


def dark_accounts() -> list[str]:
    from .config import accounts
    return [i for i, a in accounts().items() if a.style == ESCURO]


# ------------------------------------------------------------------ legendas
SALES = re.compile(
    r"(pre[çc]os?\b|descontos?\b|promo[çc]|promo\b|oferta|gr[áa]tis|gratuit|€|\beuros?\b|\d+\s*%|"
    r"\bcompr[ae]\b|compre j[áa]|marc[ae] j[áa]|marca j[áa]|marque|agend[ae] j[áa]|reserv[ae] j[áa]|"
    r"liga j[áa]|ligue|contacte|aproveit|[úu]ltim[ao]s? (dias|unidades|oportunidade)|s[óo] hoje|"
    r"campanha|or[çc]amento)", re.I)
EMOJI = re.compile("[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF⭐⬆↔-↪"
                   "⤴⤵〰〽㊗㊙‼⁉©®™Ⓜ⬛⬜⭕]"
                   "[️‍]?")
HASHTAG = re.compile(r"(?<![\w&])#(\w[\w-]*)", re.U)
MARKER = re.compile(r"\[PREENCHER[^\]]*\]")
AI_LABEL = "Conteúdo gerado com IA"


def _visible_len(text: str) -> int:
    """Tamanho como o leitor o vê: um [PREENCHER: …] conta como 4 caracteres (vai ser substituído)."""
    return len(MARKER.sub("····", text))


def _sentences(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        # divide em frases sem partir os [PREENCHER: …]
        parts, buf, depth = [], "", 0
        for ch in line:
            buf += ch
            depth += ch == "["
            depth -= ch == "]"
            if ch in ".!?…" and depth <= 0:
                parts.append(buf.strip())
                buf = ""
        if buf.strip():
            parts.append(buf.strip())
        out += [p for p in parts if p.strip(" .")]
    return out


def _cut(sentence: str, limit: int) -> str:
    """Corta uma frase comprida numa palavra, sem partir um [PREENCHER: …]."""
    if _visible_len(sentence) <= limit:
        return sentence
    words, out = sentence.split(" "), ""
    for w in words:
        test = f"{out} {w}".strip()
        if _visible_len(test) > limit - 1:
            break
        out = test
    if out.count("[") > out.count("]"):
        out = out[:out.rfind("[")].rstrip()
    return out.rstrip(",;:—- ") + "…"


def fit_hashtags(tags, caption_tags=()) -> list[str]:
    s = settings()
    seen, out = set(), []
    for t in [*(tags or []), *caption_tags]:
        t = str(t).strip().lstrip("#").strip()
        if not t or t.lower() in seen:
            continue
        seen.add(t.lower())
        out.append("#" + t)
    # a assinatura pessoal fica sempre que a IA (ou o David) a pôs
    sig = [t for t in out if t.lower() == SIGNATURE_TAG.lower()]
    rest = [t for t in out if t.lower() != SIGNATURE_TAG.lower()]
    keep = rest[: s["hashtags_max"] - len(sig)] + sig
    return keep[: s["hashtags_max"]]


def fit_caption(caption: str, hashtags=None) -> tuple[str, list[str]]:
    """Legenda e hashtags dentro das regras do estilo: 1–2 linhas, ≤150 caracteres, ≤3 hashtags, ≤1 emoji,
    sem frases de venda. Os [PREENCHER: …] nunca se apagam (a publicação continua bloqueada até alguém os
    completar). A linha «Conteúdo gerado com IA» (etiqueta obrigatória) fica no fim e não conta para o limite."""
    s = settings()
    text = (caption or "").replace("\r", "")
    has_ai = AI_LABEL.lower() in text.lower()
    text = re.sub(re.escape(AI_LABEL), "", text, flags=re.I)
    caption_tags = [m.group(1) for m in HASHTAG.finditer(MARKER.sub("", text))]
    text = HASHTAG.sub("", text)
    # emojis: só o primeiro
    seen = [0]

    def _emoji(m):
        seen[0] += 1
        return m.group(0) if seen[0] <= s["emoji_max"] else ""
    text = EMOJI.sub(_emoji, text)
    sentences = [re.sub(r"\s{2,}", " ", x).strip() for x in _sentences(text)]
    sentences = [x for x in sentences if x and (MARKER.search(x) or not SALES.search(x))]
    lines: list[str] = []
    for sent in sentences:
        if len(lines) == 2:
            break
        candidate = "\n".join([*lines, sent])
        if _visible_len(candidate) <= s["caption_max"]:
            lines.append(sent)
        elif not lines:
            lines.append(_cut(sent, s["caption_max"]))
            break
        else:
            break
    out = "\n".join(lines).strip()
    if has_ai:
        out = f"{out}\n\n{AI_LABEL}".strip()
    return out, fit_hashtags(hashtags or [], caption_tags)


def caption_issues(caption: str, hashtags=None) -> list[str]:
    """O que não segue as regras da legenda (para mostrar na publicação antes de aprovar)."""
    s = settings()
    text = re.sub(re.escape(AI_LABEL), "", caption or "", flags=re.I).strip()
    tags = list(hashtags or []) + [m.group(1) for m in HASHTAG.finditer(text)]
    body = HASHTAG.sub("", text).strip()
    out = []
    if _visible_len(body) > s["caption_max"]:
        out.append(f"legenda com {_visible_len(body)} caracteres (máximo {s['caption_max']})")
    if len([l for l in body.splitlines() if l.strip()]) > 2:
        out.append("legenda com mais de 2 linhas")
    if len({str(t).lstrip('#').lower() for t in tags}) > s["hashtags_max"]:
        out.append(f"mais de {s['hashtags_max']} hashtags")
    if len(EMOJI.findall(body)) > s["emoji_max"]:
        out.append("mais de 1 emoji")
    m = SALES.search(MARKER.sub("", body))
    if m:
        out.append(f"linguagem de venda («{m.group(0)}»)")
    return out


def caption_rules() -> str:
    """Regras para a IA (vão no pedido das contas com este estilo)."""
    s = settings()
    models = " / ".join(f"«{m}»" for m in CAPTION_MODELS)
    return (f" ESTILO «{LABEL}» desta conta: legenda com 1–2 linhas e no máximo {s['caption_max']} caracteres; tom "
            f"confiante, simples, premium e humano; nada de linguagem de venda, preços, descontos nem chamadas à "
            f"ação comerciais; no máximo {s['hashtags_max']} hashtags (a assinatura pessoal {SIGNATURE_TAG} quando "
            f"fizer sentido); no máximo 1 emoji (de preferência nenhum). Nunca inventes o local, a atividade nem "
            f"números. Usa como base o ritmo destes modelos: {models}. Imagens e capas SEM texto por cima "
            f"por omissão (cover_text vazio), MAS as frases de cada slide/cena (campo «texto») escreve-as SEMPRE: "
            f"ficam guardadas e só vão para cima da imagem se o David pedir.")


def model_caption(index: int = 0) -> str:
    return CAPTION_MODELS[index % len(CAPTION_MODELS)]


# ------------------------------------------------------------------ tratamento de cor (imagem)
def _lut(contrast: float, brightness: float, gamma: float) -> list[int]:
    """A mesma curva do filtro eq do ffmpeg: v = (v−0,5)·contraste + 0,5 + brilho; depois v^(1/gama)."""
    out = []
    for x in range(256):
        v = (x / 255 - 0.5) * contrast + 0.5 + brightness
        v = min(1.0, max(0.0, v)) ** (1 / gamma)
        out.append(int(round(v * 255)))
    return out


def _vignette(size, strength: float):
    from PIL import Image
    W, H = size
    small = Image.new("L", (64, 80))
    px = small.load()
    for y in range(80):
        for x in range(64):
            dx, dy = (x - 31.5) / 32, (y - 39.5) / 40
            px[x, y] = int(255 * (1 - strength * min(1.0, (dx * dx + dy * dy) / 1.6)))
    return small.resize((W, H), Image.BICUBIC)


def grade(img, gamma: float | None = None, brightness: float | None = None):
    """Aplica o tratamento «Escuro premium» a uma imagem PIL (devolve RGB)."""
    from PIL import Image, ImageChops, ImageEnhance
    s = settings()
    img = img.convert("RGB")
    img = ImageEnhance.Color(img).enhance(s["saturation"])
    lut = _lut(s["contrast"], s["brightness"] if brightness is None else brightness,
               gamma if gamma is not None else s["gamma"])
    img = img.point(lut * 3)
    # tom prata/frio muito leve: tira um pouco de vermelho, junta um pouco de azul
    r, g, b = img.split()
    r = r.point(lambda v: max(0, v - 3))
    b = b.point(lambda v: min(255, v + 4))
    img = Image.merge("RGB", (r, g, b))
    if s["vignette"]:
        mask = _vignette(img.size, s["vignette"])
        img = ImageChops.multiply(img, Image.merge("RGB", (mask, mask, mask)))
    return img


def luminance(img) -> float:
    from PIL import ImageStat
    small = img.convert("L")
    small.thumbnail((256, 256))
    return float(ImageStat.Stat(small).mean[0])


def saturation(img) -> float:
    """Cor média (croma = máx − mín dos canais, 0–255): perto de 0 é preto, cinzento e prata."""
    from PIL import ImageChops, ImageStat
    small = img.convert("RGB")
    small.thumbnail((256, 256))
    r, g, b = small.split()
    hi = ImageChops.lighter(ImageChops.lighter(r, g), b)
    lo = ImageChops.darker(ImageChops.darker(r, g), b)
    return float(ImageStat.Stat(ImageChops.subtract(hi, lo)).mean[0])


def exposure(samples) -> tuple[float, float, float]:
    """Escolhe a exposição (gama e brilho) que deixa a luminância média dentro do alvo.
    Devolve (gama, brilho, luminância). StyleError se a imagem é escura demais para se ler o tema."""
    s = settings()
    small = []
    for im in samples:
        im = im.convert("RGB")
        im.thumbnail((240, 240))
        small.append(im)
    src = sum(luminance(im) for im in small) / max(1, len(small))

    def mean(g, b):
        return sum(luminance(grade(im, g, b)) for im in small) / max(1, len(small))
    g, b = s["gamma"], s["brightness"]
    lum = mean(g, b)
    steps = 0
    while lum < s["target_min"] and steps < 14:      # aclara: primeiro o brilho (não esmaga as sombras), depois a gama
        if b < 0.10:
            b = round(b + 0.03, 3)
        else:
            g = round(g + 0.12, 2)
        lum = mean(g, b)
        steps += 1
    while lum > s["target_max"] and g > 0.4:        # escurece as claras
        g = round(g - 0.1, 2)
        lum = mean(g, b)
    if src < s["reject_below"] * 0.6 or lum < s["reject_below"]:
        raise StyleError(f"imagem demasiado escura para o estilo «{LABEL}» (luminância média {src:.0f}/255): a cara, "
                         f"o carro ou o detalhe deixam de se ver. Usa outra foto/vídeo com mais luz.")
    return g, b, lum


def best_gamma(samples) -> tuple[float, float]:
    g, _, lum = exposure(samples)
    return g, lum


def prepare(img):
    """Tratamento com exposição automática (aclara as muito escuras, escurece as claras)."""
    g, b, _ = exposure([img])
    return grade(img, g, b)


def fit_45(img, size=(1080, 1350)):
    from PIL import ImageOps
    return ImageOps.fit(ImageOps.exif_transpose(img).convert("RGB"), size, centering=(0.5, 0.42))


def photo(src: str | Path | None, out: str | Path, size=(1080, 1350)) -> Path:
    """Foto/slide do estilo: a fotografia tratada, em 4:5, sem texto, moldura nem logótipo."""
    from PIL import Image
    if not src or not Path(src).exists():
        raise StyleError(f"o estilo «{LABEL}» não usa imagens só com texto: falta uma fotografia (carro, retrato, "
                         f"detalhe técnico, oficina ou equipa). Carrega uma foto ou cria com «🧑 O meu rosto».")
    W, H = size
    if abs(W / H - 0.8) > 0.01:              # fotos e carrosséis sempre em 4:5
        size = (1080, 1350)
    img = prepare(fit_45(Image.open(src), size))
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out, quality=95, subsampling=0, optimize=True)
    return out


def cover(frame: str | Path | None, out: str | Path, size=(1080, 1920)) -> Path:
    """Capa do reel: fotograma escuro do próprio vídeo, tratado, sem título nem logótipo (9:16)."""
    from PIL import Image, ImageDraw, ImageFilter, ImageOps
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if frame and Path(frame).exists():
        img = ImageOps.fit(ImageOps.exif_transpose(Image.open(frame)).convert("RGB"), size, centering=(0.5, 0.45))
        img = prepare(img)
    else:                                    # sem fotograma: fundo escuro com uma luz prateada, sem texto
        W, H = size
        img = Image.new("RGB", size, (8, 8, 9))
        glow = Image.new("RGB", size, (0, 0, 0))
        ImageDraw.Draw(glow).ellipse((W * 0.1, H * 0.15, W * 0.9, H * 0.55), fill=(70, 72, 76))
        img = Image.blend(img, glow.filter(ImageFilter.GaussianBlur(W // 4)), 0.8)
    img.save(out, quality=95, subsampling=0, optimize=True)
    return out


def check_image(path: str | Path) -> list[str]:
    """Avisos (sem bloquear) quando uma imagem não segue o estilo. Usado nas colaborações com @davidcarretos."""
    from PIL import Image
    p = Path(path)
    if not p.exists():
        return []
    if p.suffix.lower() in (".mp4", ".mov", ".m4v", ".webm"):
        frames = sample_frames(p, 3)
        if not frames:
            return []
        img = frames[len(frames) // 2]
    else:
        img = Image.open(p)
    out = []
    lum, sat = luminance(img), saturation(img)
    s = settings()
    if lum > s["target_max"] + 25:
        out.append(f"imagem clara (luminância {lum:.0f}/255): o estilo pede fundo escuro")
    if sat > 45:
        out.append(f"cores saturadas (cor média {sat:.0f}/255): o estilo é preto, cinzento e prata")
    if lum < s["reject_below"]:
        out.append(f"demasiado escura (luminância {lum:.0f}/255): não se lê o tema")
    if p.suffix.lower() not in (".mp4", ".mov", ".m4v", ".webm"):
        W, H = img.size
        if abs(W / H - 0.8) > 0.02:
            out.append(f"formato {W}×{H}: o estilo pede 4:5 (ex.: 1080×1350)")
    # muito texto/grafismo: muitas arestas finas de alto contraste espalhadas (cartaz promocional)
    try:
        from PIL import ImageFilter, ImageStat
        g = img.convert("L")
        g.thumbnail((320, 400))
        edges = g.filter(ImageFilter.FIND_EDGES).point(lambda v: 255 if v > 90 else 0)
        if ImageStat.Stat(edges).mean[0] / 255 > 0.11:
            out.append("parece ter texto ou grafismo por cima (cartaz): o estilo pede imagem limpa")
    except Exception:  # noqa: BLE001
        pass
    return out


# ------------------------------------------------------------------ vídeo
def sample_frames(video: str | Path, n: int = 6) -> list:
    """n fotogramas espalhados pelo vídeo (PIL), para medir a luz e escolher a capa."""
    from PIL import Image
    try:
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                    "default=nw=1:nk=1", str(video)], capture_output=True, text=True,
                                   timeout=60).stdout.strip() or 0)
    except Exception:  # noqa: BLE001
        dur = 0
    tmp = Path(tempfile.mkdtemp(prefix="estilo_"))
    out = []
    for i in range(n):
        t = dur * (0.08 + 0.84 * i / max(1, n - 1)) if dur else 0
        f = tmp / f"f{i:02d}.jpg"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                        "-vf", "scale=360:-2", "-q:v", "3", str(f)], capture_output=True, timeout=120)
        if f.exists():
            out.append(Image.open(f).convert("RGB"))
    return out


def video_filter(src: str | Path | None) -> str:
    """Filtro ffmpeg com o mesmo tratamento das fotos (exposição escolhida a partir do próprio vídeo)."""
    s = settings()
    g, b = s["gamma"], s["brightness"]
    if src:
        frames = sample_frames(src, 6)
        if frames:
            g, b, _ = exposure(frames)
    vign = ",vignette=angle=PI/5" if s["vignette"] else ""
    return (f"eq=contrast={s['contrast']}:brightness={b}:saturation={s['saturation']}:gamma={g},"
            f"colorbalance=rs=-0.012:bs=0.016:rm=-0.008:bm=0.01{vign}")


def dark_frame(video: str | Path, out: str | Path, samples: int = 16) -> Path:
    """Fotograma para a capa: nítido, com o tema legível e naturalmente escuro (não o mais claro do vídeo)."""
    from PIL import ImageFilter, ImageStat
    frames = sample_frames(video, samples)
    if not frames:
        raise StyleError("não consegui tirar fotogramas do vídeo para a capa")
    s = settings()
    best, best_score = frames[0], -1.0
    ideal = (s["target_min"] + s["target_max"]) / 2
    for im in frames:
        lum = luminance(grade(im))
        if lum < s["reject_below"]:
            continue
        g = im.convert("L")
        sharp = ImageStat.Stat(g.filter(ImageFilter.FIND_EDGES)).var[0]
        score = sharp * (1.2 - min(1.0, abs(lum - ideal) / ideal))
        if score > best_score:
            best, best_score = im, score
    # volta a tirar o fotograma escolhido em tamanho real
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    idx = frames.index(best)
    try:
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                    "default=nw=1:nk=1", str(video)], capture_output=True, text=True,
                                   timeout=60).stdout.strip() or 0)
    except Exception:  # noqa: BLE001
        dur = 0
    t = dur * (0.08 + 0.84 * idx / max(1, samples - 1)) if dur else 0
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                    "-q:v", "2", str(out)], capture_output=True, timeout=120)
    if not out.exists():
        best.save(out, quality=95)
    return out


# ------------------------------------------------------------------ grelha
def _grid_of(script: str | None) -> str:
    try:
        return (json.loads(script or "{}") or {}).get("grelha") or ""
    except (ValueError, AttributeError):
        return ""


grid_of = _grid_of

GRID_WORDS = {
    "automovel": r"carro|mercedes|autom[óo]vel|viatura|amg|classe [a-z]|\bcar\b",
    "retrato": r"retrato|\bo david\b|selfie|portrait|\bcara\b",
    "detalhe_tecnico": r"detalhe|motor|pe[çc]a|travões|travoes|suspens|diagn[óo]stic|t[ée]cnic|engine",
    "oficina": r"oficina|elevador|bancada|workshop|garagem",
    "equipa": r"equipa|mec[âa]nicos|colegas|team|juntos|sozinho",
    "lideranca": r"lideran|l[íi]der|decis|sonho|desde 2014|continue",
}


def guess_grid(text: str) -> str:
    """Tema da grelha a partir do texto (ex.: «carro» → automóvel); vazio se não se percebe."""
    t = (text or "").lower()
    for g in GRID_SEQUENCE:
        if re.search(GRID_WORDS[g], t):
            return g
    return ""


def scene_query(text: str, grelha: str | None = None) -> str:
    """Pesquisa de fotografia (biblioteca própria → banco de imagens) para um tema da grelha ou texto."""
    g = grelha or guess_grid(text)
    base = {"automovel": "mercedes car dark", "retrato": "man portrait dark", "detalhe_tecnico": "engine detail dark",
            "oficina": "car workshop dark", "equipa": "mechanics team workshop", "lideranca": "man silhouette dark"}
    return base.get(g) or (text or "mercedes workshop dark")[:60]


def next_grid_themes(conn, account_id: str, n: int) -> list[str]:
    """Os próximos n temas da grelha, a continuar a sequência a partir da última publicação com tema."""
    last = ""
    if conn is not None:
        for r in conn.execute("SELECT script FROM posts WHERE account_id=? AND status NOT IN ('rejected','withdrawn') "
                              "ORDER BY COALESCE(scheduled_at, created_at) DESC, id DESC LIMIT 40", (account_id,)):
            last = _grid_of(r["script"])
            if last:
                break
    i = GRID_SEQUENCE.index(last) + 1 if last in GRID_SEQUENCE else 0
    return [GRID_SEQUENCE[(i + k) % len(GRID_SEQUENCE)] for k in range(n)]


def grid_prompt() -> str:
    return ("Cada slot traz «grelha» (tema da imagem para a grelha do Instagram, por esta ordem: automóvel → retrato "
            "do David → detalhe técnico → oficina → equipa → liderança): a publicação TEM de mostrar esse tema "
            "(um só tema, muito espaço negativo, luz dirigida, escuro).")


PENDING = ("idea", "draft", "approved", "publishing", "failed")


def grid_preview(conn, account_id: str, current: int | None = None) -> dict:
    """Pré-visualização da grelha: as próximas 3 (por publicar) por cima das últimas 9 publicadas, como no perfil.
    As publicadas vêm das métricas do Instagram (miniaturas) e, em falta, das publicações feitas pelo Studio."""
    last: list[dict] = []
    try:
        rows = conn.execute("SELECT remote_id, post_id, published_at, format, caption, thumb FROM metrics "
                            "WHERE account_id=? ORDER BY published_at DESC LIMIT 9", (account_id,)).fetchall()
    except Exception:  # noqa: BLE001  (coluna thumb ainda não migrada)
        rows = []
    for r in rows:
        last.append({"thumb": r["thumb"] or (f"/media/{_thumb_media(conn, r['post_id'])}"
                                            if r["post_id"] and _thumb_media(conn, r["post_id"]) else ""),
                     "format": r["format"] or "", "caption": (r["caption"] or "")[:80], "post_id": r["post_id"],
                     "when": (r["published_at"] or "")[:10]})
    if len(last) < 9:
        have = {x["post_id"] for x in last if x["post_id"]}
        for r in conn.execute("SELECT * FROM posts WHERE account_id=? AND status='published' "
                              "AND COALESCE(format,'') != 'story' ORDER BY COALESCE(scheduled_at, updated_at) DESC LIMIT 9",
                              (account_id,)):
            if r["id"] in have or len(last) >= 9:
                continue
            mid = _thumb_media(conn, r["id"])
            last.append({"thumb": f"/media/{mid}" if mid else "", "format": r["format"] or "",
                         "caption": (r["caption"] or "")[:80], "post_id": r["id"],
                         "when": (r["scheduled_at"] or r["updated_at"] or "")[:10]})
    marks = ",".join("?" * len(PENDING))
    nxt_rows = list(conn.execute(
        f"SELECT * FROM posts WHERE account_id=? AND status IN ({marks}) AND scheduled_at IS NOT NULL "
        f"AND scheduled_at != '' AND COALESCE(format,'') != 'story' ORDER BY scheduled_at LIMIT 3", (account_id, *PENDING)))
    if len(nxt_rows) < 3:                    # rascunhos sem data (os mais recentes) completam as 3
        ids = {r["id"] for r in nxt_rows}
        for r in conn.execute(f"SELECT * FROM posts WHERE account_id=? AND status IN ({marks}) "
                              f"AND (scheduled_at IS NULL OR scheduled_at='') AND COALESCE(format,'') != 'story' "
                              f"ORDER BY id DESC LIMIT 6",
                              (account_id, *PENDING)):
            if len(nxt_rows) >= 3:
                break
            if r["id"] not in ids:
                nxt_rows.append(r)
    if current and all(r["id"] != current for r in nxt_rows):
        cur = conn.execute("SELECT * FROM posts WHERE id=? AND account_id=?", (current, account_id)).fetchone()
        if cur and cur["status"] in PENDING:
            nxt_rows = [cur, *nxt_rows[:2]]
    nxt = []
    for r in nxt_rows:
        mid = _thumb_media(conn, r["id"])
        g = _grid_of(r["script"])
        nxt.append({"thumb": f"/media/{mid}" if mid else "", "format": r["format"] or "", "post_id": r["id"],
                    "caption": (r["caption"] or "")[:80], "status": r["status"],
                    "when": (r["scheduled_at"] or "")[:16].replace("T", " ") or "sem data",
                    "grelha": GRID_LABELS.get(g, ""), "current": r["id"] == current})
    # na grelha do perfil a mais recente fica em cima à esquerda: a próxima a sair é a última das 3
    nxt_sorted = list(reversed(nxt))
    return {"account_id": account_id, "next": nxt_sorted, "last": last[:9],
            "sequence": [GRID_LABELS[g] for g in GRID_SEQUENCE]}


def _thumb_media(conn, post_id) -> int | None:
    if not post_id:
        return None
    r = conn.execute("SELECT media_ids, cover_id FROM posts WHERE id=?", (post_id,)).fetchone()
    if not r:
        return None
    ids = ([r["cover_id"]] if r["cover_id"] else []) + json.loads(r["media_ids"] or "[]")
    for mid in ids:
        m = conn.execute("SELECT path FROM media WHERE id=?", (mid,)).fetchone()
        if m and Path(m["path"] or "").suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
            return mid
    return None
