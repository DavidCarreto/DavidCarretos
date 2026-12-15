"""Estilos do texto por cima dos vídeos e das legendas (pedido do David, 15/12/2026): SEMPRE à escolha dele.

- Estilos prontos (PRESETS) que se podem ajustar campo a campo (letra, tamanho, cor, destaque, contorno, sombra,
  caixa de fundo, posição, palavras por linha, linhas e animação).
- Estilos guardados com nome (ex.: «Meu estilo Reels») e um estilo preferido por conta (tabela settings).
- O mesmo estilo serve para o texto por cima (ferramenta 1), as legendas de um vídeo pronto (ferramenta 2) e as
  legendas automáticas da edição de vídeos gravados.
- Tudo é desenhado com o libass (filtro «subtitles» do ffmpeg): sem custo externo. A pré-visualização é um
  fotograma (ou 3 s) do próprio vídeo com o estilo aplicado.
- As zonas tapadas pela app no 9:16 ficam livres: 250 px em cima e 340 px em baixo (em 1080×1920).
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import subprocess
from pathlib import Path

from .. import config
from ..config import ROOT

FONTS_DIR = ROOT / "assets" / "fonts"

# id → (nome para mostrar, família no libass, negrito)
FONTES = {
    "inter": ("Inter (sóbria)", "Inter", False),
    "inter_forte": ("Inter forte", "Inter", True),
    "anton": ("Anton (alta e forte, tipo TikTok)", "Anton", False),
    "archivo": ("Archivo Black (grossa)", "Archivo Black", False),
    "poppins": ("Poppins (redonda, forte)", "Poppins", True),
    "poppins_leve": ("Poppins leve", "Poppins Light", False),
}
TAMANHOS = {"pequeno": 48, "medio": 64, "grande": 84, "enorme": 112}       # px numa largura de 1080
POSICOES = ("cima", "meio", "baixo")
ANIMACOES = {"nenhuma": "nenhuma", "aparecer": "aparecer", "palavra": "palavra a palavra"}

SAFE_TOP, SAFE_BOTTOM, SIDE = 250, 340, 70          # em 1080×1920; a margem lateral fica acima dos 35 px pedidos
GAP = 30                                             # folga dentro das zonas livres

# estilos prontos: o David escolhe um e pode ajustar qualquer campo
PRESETS: dict[str, dict] = {
    "sobrio": {"nome": "Sóbrio branco/prata", "fonte": "inter", "tamanho": "medio", "cor": "#F4F4F4",
               "destaque": "#C9CED6", "contorno": 0, "sombra": 3, "caixa": False, "caixa_cor": "#000000",
               "caixa_opacidade": 55, "posicao": "baixo", "palavras": 4, "linhas": 2, "animacao": "aparecer",
               "maiusculas": False},
    "palavra": {"nome": "Palavra a palavra com destaque", "fonte": "poppins", "tamanho": "grande", "cor": "#FFFFFF",
                "destaque": "#FFD400", "contorno": 5, "sombra": 0, "caixa": False, "caixa_cor": "#000000",
                "caixa_opacidade": 55, "posicao": "baixo", "palavras": 3, "linhas": 1, "animacao": "palavra",
                "maiusculas": True},
    "caixa": {"nome": "Com caixa de fundo", "fonte": "inter_forte", "tamanho": "medio", "cor": "#FFFFFF",
              "destaque": "#FFFFFF", "contorno": 0, "sombra": 0, "caixa": True, "caixa_cor": "#000000",
              "caixa_opacidade": 60, "posicao": "baixo", "palavras": 5, "linhas": 2, "animacao": "aparecer",
              "maiusculas": False},
    "tiktok": {"nome": "Grande e forte (tipo TikTok)", "fonte": "anton", "tamanho": "enorme", "cor": "#FFFFFF",
               "destaque": "#FFD400", "contorno": 7, "sombra": 2, "caixa": False, "caixa_cor": "#000000",
               "caixa_opacidade": 55, "posicao": "meio", "palavras": 2, "linhas": 1, "animacao": "palavra",
               "maiusculas": True},
    "minimal": {"nome": "Minimalista pequeno", "fonte": "inter", "tamanho": "pequeno", "cor": "#FFFFFF",
                "destaque": "#FFFFFF", "contorno": 0, "sombra": 2, "caixa": False, "caixa_cor": "#000000",
                "caixa_opacidade": 55, "posicao": "baixo", "palavras": 6, "linhas": 1, "animacao": "aparecer",
                "maiusculas": False},
}

CURTO = {"sobrio": "Sóbrio", "palavra": "Palavra a palavra", "caixa": "Caixa de fundo", "tiktok": "Grande TikTok",
         "minimal": "Minimalista"}

CAMPOS = ("fonte", "tamanho", "cor", "destaque", "contorno", "sombra", "caixa", "caixa_cor", "caixa_opacidade",
          "posicao", "palavras", "linhas", "animacao", "maiusculas", "adaptar")

# outros nomes que o agente (ou o David) usam para os campos
ALIASES = {"letra": "fonte", "tipodeletra": "fonte", "font": "fonte", "corletra": "cor", "cordotexto": "cor",
           "cordestaque": "destaque", "destaquecor": "destaque", "realce": "destaque", "corcaixa": "caixa_cor",
           "cordacaixa": "caixa_cor", "caixacor": "caixa_cor", "transparencia": "caixa_opacidade",
           "opacidade": "caixa_opacidade", "caixaopacidade": "caixa_opacidade", "posicao": "posicao",
           "palavrasporlinha": "palavras", "palavras": "palavras", "numerodelinhas": "linhas",
           "animacao": "animacao", "maiusculas": "maiusculas", "caixaalta": "maiusculas", "tamanho": "tamanho",
           "contorno": "contorno", "sombra": "sombra", "caixa": "caixa", "cor": "cor", "destaque": "destaque",
           "linhas": "linhas", "fonte": "fonte", "nome": "nome", "adaptar": "adaptar",
           "adaptarcor": "adaptar", "coradaptada": "adaptar", "corautomatica": "adaptar"}

_SAVED_KEY = "estilos_texto"
_PREF_KEY = "estilo_texto_preferido:"


class StyleError(ValueError):
    pass


# ------------------------------------------------------------------ validação e ajustes
def _hex(v, default: str) -> str:
    s = str(v or "").strip()
    named = {"branco": "#FFFFFF", "preto": "#000000", "prata": "#C9CED6", "cinzento": "#9AA0A6", "amarelo": "#FFD400",
             "dourado": "#D4AF37", "vermelho": "#E53935", "azul": "#2F80ED", "verde": "#27AE60", "laranja": "#FF8A00"}
    s = named.get(s.lower(), s)
    if re.fullmatch(r"#?[0-9a-fA-F]{6}", s):
        return "#" + s.lstrip("#").upper()
    if s:
        raise StyleError(f"Cor «{v}» não reconhecida: usa #RRGGBB ou {', '.join(named)}.")
    return default


def _int(v, lo: int, hi: int, name: str) -> int:
    try:
        n = int(round(float(v)))
    except (TypeError, ValueError):
        raise StyleError(f"«{name}» tem de ser um número entre {lo} e {hi}.") from None
    return max(lo, min(hi, n))


def _bool(v) -> bool:
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "sim", "s", "true", "yes", "on")


def _norm_word(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", str(s).lower())
    return "".join(c for c in s if c.isalnum())


def normalize(style: dict) -> dict:
    """Valida e completa um estilo (campos em falta vêm do «Sóbrio»). Erros claros, em português."""
    base = copy.deepcopy(PRESETS["sobrio"])
    out = {**base, **{k: v for k, v in (style or {}).items() if v is not None and v != ""}}
    f = str(out["fonte"]).strip().lower().replace(" ", "_")
    alias = {n: k for k, (lbl, fam, _b) in FONTES.items() for n in (_norm_word(lbl.split(" (")[0]), _norm_word(fam))}
    f = f if f in FONTES else alias.get(_norm_word(f), "")
    if not f:
        raise StyleError(f"Letra «{out['fonte']}» não existe. Opções: {', '.join(FONTES)}.")
    out["fonte"] = f
    t = out["tamanho"]
    if isinstance(t, str) and _norm_word(t) in {_norm_word(k): k for k in TAMANHOS}:
        out["tamanho"] = {_norm_word(k): k for k in TAMANHOS}[_norm_word(t)]
    else:
        out["tamanho"] = _int(t, 28, 160, "tamanho")
    out["cor"] = _hex(out["cor"], "#FFFFFF")
    out["destaque"] = _hex(out["destaque"], out["cor"])
    out["caixa_cor"] = _hex(out["caixa_cor"], "#000000")
    out["contorno"] = _int(out["contorno"], 0, 12, "contorno")
    out["sombra"] = _int(out["sombra"], 0, 8, "sombra")
    out["caixa_opacidade"] = _int(out["caixa_opacidade"], 0, 100, "caixa_opacidade")
    out["caixa"] = _bool(out["caixa"])
    out["maiusculas"] = _bool(out["maiusculas"])
    out["adaptar"] = _bool(out.get("adaptar", True))      # nas imagens: letra escura se o fundo for claro
    p = _norm_word(out["posicao"])
    p = {"topo": "cima", "top": "cima", "centro": "meio", "middle": "meio", "fundo": "baixo", "bottom": "baixo"}.get(p, p)
    if p not in POSICOES:
        raise StyleError("Posição: cima, meio ou baixo.")
    out["posicao"] = p
    out["palavras"] = _int(out["palavras"], 1, 8, "palavras por linha")
    out["linhas"] = _int(out["linhas"], 1, 2, "linhas")
    a = _norm_word(out["animacao"])
    a = {"palavraapalavra": "palavra", "karaoke": "palavra", "fade": "aparecer", "nada": "nenhuma",
         "sem": "nenhuma"}.get(a, a)
    if a not in ANIMACOES:
        raise StyleError("Animação: nenhuma, aparecer ou palavra (palavra a palavra).")
    out["animacao"] = a
    out["nome"] = str(out.get("nome") or "Personalizado")[:60]
    return {k: out[k] for k in ("nome", *CAMPOS)}


def describe(style: dict) -> str:
    """Uma linha legível (para o agente mostrar ao David)."""
    s = normalize(style)
    tam = s["tamanho"] if isinstance(s["tamanho"], str) else f"{s['tamanho']} px"
    bits = [FONTES[s["fonte"]][0], f"tamanho {tam}", f"cor {s['cor']}"]
    if s["animacao"] == "palavra":
        bits.append(f"destaque {s['destaque']}")
    if s["contorno"]:
        bits.append(f"contorno {s['contorno']}")
    if s["sombra"]:
        bits.append(f"sombra {s['sombra']}")
    bits.append(f"caixa {s['caixa_cor']} a {s['caixa_opacidade']}%" if s["caixa"] else "sem caixa")
    bits += [s["posicao"], f"{s['palavras']} palavras/linha, {s['linhas']} linha(s)",
             f"animação: {ANIMACOES[s['animacao']]}"]
    if s["maiusculas"]:
        bits.append("MAIÚSCULAS")
    if not s["adaptar"]:
        bits.append("cor fixa (não se adapta ao fundo nas imagens)")
    return f"{s['nome']}: " + ", ".join(bits)


# ------------------------------------------------------------------ guardar, preferido por conta
def _get(conn, key: str, default=None):
    r = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    if not r:
        return default
    try:
        return json.loads(r["value"])
    except (ValueError, TypeError):
        return default


def _put(conn, key: str, value) -> None:
    conn.execute("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, json.dumps(value, ensure_ascii=False)))


def saved(conn) -> dict[str, dict]:
    return _get(conn, _SAVED_KEY, {}) or {}


def save(conn, name: str, style: dict) -> dict:
    name = " ".join(str(name or "").split())[:40]
    if not name:
        raise StyleError("Dá um nome ao estilo (ex.: «Meu estilo Reels»).")
    s = normalize({**style, "nome": name})
    data = saved(conn)
    data[name] = s
    _put(conn, _SAVED_KEY, data)
    return s


def delete_saved(conn, name: str) -> bool:
    data = saved(conn)
    hit = next((k for k in data if k.lower() == str(name).strip().lower()), None)
    if not hit:
        return False
    data.pop(hit)
    _put(conn, _SAVED_KEY, data)
    return True


def preferred(conn, account_id: str) -> str:
    return _get(conn, _PREF_KEY + account_id, "") or ""


def set_preferred(conn, account_id: str, name: str) -> None:
    if name:
        resolve(conn, name)                       # tem de existir
    _put(conn, _PREF_KEY + account_id, name or "")


def catalogue(conn) -> list[dict]:
    """Prontos + guardados: [{id, nome, tipo, descricao, estilo}]."""
    out = [{"id": k, "nome": v["nome"], "tipo": "pronto", "descricao": describe(v), "estilo": normalize(v)}
           for k, v in PRESETS.items()]
    out += [{"id": k, "nome": k, "tipo": "guardado", "descricao": describe(v), "estilo": normalize(v)}
            for k, v in saved(conn).items()]
    return out


def resolve(conn, spec, ajustes: dict | None = None) -> dict:
    """Estilo pedido: id de um pronto (sobrio, palavra, caixa, tiktok, minimal), nome de um guardado, o nome de um
    pronto («Com caixa de fundo») ou um JSON com os campos; `ajustes` muda campos por cima."""
    if isinstance(spec, dict):
        base = spec
    else:
        s = str(spec or "").strip()
        if not s:
            raise StyleError("Falta escolher o estilo do texto (não aplico um estilo sem o David escolher).")
        if s.startswith("{"):
            try:
                base = json.loads(s)
            except ValueError:
                raise StyleError("O estilo em JSON não é válido.") from None
        else:
            key = _norm_word(s)
            base = next((v for k, v in PRESETS.items() if key in (_norm_word(k), _norm_word(v["nome"]))), None)
            if base is None and conn is not None:
                base = next((v for k, v in saved(conn).items() if _norm_word(k) == key), None)
            if base is None:
                names = list(PRESETS) + (list(saved(conn)) if conn is not None else [])
                raise StyleError(f"Não conheço o estilo «{s}». Opções: {', '.join(names)}.")
    if isinstance(ajustes, str):
        try:
            ajustes = json.loads(ajustes) if ajustes.strip() else {}
        except ValueError:
            raise StyleError("Os ajustes têm de vir em JSON (ex.: {\"cor\": \"#FFD400\"}).") from None
    fixed = {}
    for k, v in (ajustes or {}).items():
        key = ALIASES.get(_norm_word(k), k)
        if key not in CAMPOS and key != "nome":
            raise StyleError(f"Não conheço o ajuste «{k}». Campos: {', '.join(CAMPOS)}.")
        fixed[key] = v
    ajustes = fixed
    merged = {**base, **ajustes}
    if ajustes and "nome" not in (ajustes or {}):
        merged["nome"] = f"{base.get('nome', 'Estilo')} (ajustado)"
    return normalize(merged)


# ------------------------------------------------------------------ ASS (libass)
def _ass_color(hex_color: str, alpha: int = 0) -> str:
    h = hex_color.lstrip("#")
    return f"&H{alpha:02X}{h[4:6]}{h[2:4]}{h[0:2]}".upper()


def _t(t: float) -> str:
    t = max(0.0, t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️‍]+")


def _esc(s: str) -> str:
    s = _EMOJI.sub("", s)
    return s.replace("\\", "").replace("{", "(").replace("}", ")").strip()


def font_px(style: dict, width: int) -> int:
    t = style["tamanho"]
    px = TAMANHOS[t] if isinstance(t, str) else int(t)
    return max(12, int(round(px * width / 1080)))


FEED_MARGIN = 80                                     # imagens do feed (4:5): margem em cima e em baixo, em 1350


def safe_margins(width: int, height: int, zones: str = "story") -> tuple[int, int, int]:
    """(lateral, cima, baixo) em px: no 9:16 as zonas livres (250/340 em 1920); no feed 80 px (em 1350).
    A lateral fica sempre acima dos 35 px pedidos para o feed."""
    if zones == "feed":
        k = height / 1350
        return int(round(SIDE * width / 1080)), int(round(FEED_MARGIN * k)), int(round(FEED_MARGIN * k))
    k = height / 1920
    return int(round(SIDE * width / 1080)), int(round((SAFE_TOP + GAP) * k)), int(round((SAFE_BOTTOM + GAP) * k))


def header(style: dict, width: int, height: int, zones: str = "story", light_bg: bool = False) -> str:
    s = style
    fam, bold = FONTES[s["fonte"]][1], FONTES[s["fonte"]][2]
    size = font_px(s, width)
    side, top, bottom = safe_margins(width, height, zones)
    align, margin_v = {"cima": (8, top), "meio": (5, 0), "baixo": (2, bottom)}[s["posicao"]]
    k = width / 1080
    if s["caixa"]:
        alpha = int(round(255 * (1 - s["caixa_opacidade"] / 100)))
        border_style, outline, shadow = 3, max(6, int(size * 0.22)), 0
        outline_col = back_col = _ass_color(s["caixa_cor"], alpha)
    else:
        border_style, outline, shadow = 1, round(s["contorno"] * k, 1), round(s["sombra"] * k, 1)
        shade = "#FFFFFF" if light_bg else "#000000"      # fundo claro: contorno/sombra claros à volta da letra escura
        outline_col = _ass_color(shade)
        back_col = _ass_color(shade, 0x60)                # sombra suave (semitransparente)
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {height}", "WrapStyle: 0",
        "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        f"Style: T,{fam},{size},{_ass_color(s['cor'])},{_ass_color(s['destaque'])},{outline_col},{back_col},"
        f"{-1 if bold else 0},0,0,0,100,100,0,0,{border_style},{outline},{shadow},{align},{side},{side},{margin_v},1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text", ""])


def _case(style: dict, text: str) -> str:
    return text.upper() if style["maiusculas"] else text


def _words_line(style: dict, words: list[str], current: int | None = None, shown: int | None = None) -> str:
    """Palavras com quebra de linha a cada `palavras`; `current` em destaque; as de índice ≥ `shown` ficam
    invisíveis (mantêm o lugar, para o texto não saltar)."""
    per = style["palavras"]
    out = []
    hl = _ass_color(style["destaque"])
    base = _ass_color(style["cor"])
    for i, w in enumerate(words):
        w = _esc(_case(style, w))
        if not w:
            continue
        if i and i == per and style["linhas"] > 1:          # no máximo 2 linhas
            out.append("\\N")
        elif i:
            out.append(" ")
        if shown is not None and i >= shown:
            out.append(f"{{\\alpha&HFF&}}{w}{{\\alpha&H00&}}")
        elif current is not None and i == current:
            out.append(f"{{\\c{hl}}}{w}{{\\c{base}}}")
        else:
            out.append(w)
    return "".join(out).replace(" \\N", "\\N")


def overlay_ass(style: dict, text: str, width: int, height: int, start: float, end: float, zones: str = "story",
                light_bg: bool = False) -> str:
    """Texto exato por cima (ferramenta 1) entre `start` e `end` (segundos). As quebras de linha do David ficam;
    o resto quebra sozinho dentro das margens."""
    s = normalize(style)
    lines = [ln for ln in str(text).replace("\r", "").split("\n")]
    body = "\\N".join(_esc(_case(s, ln)) for ln in lines).strip()
    if not body:
        raise StyleError("O texto está vazio.")
    ev = [header(s, width, height, zones, light_bg)]
    if s["animacao"] == "palavra":                 # as palavras vão aparecendo (no máx. 2 s), depois fica inteiro
        words = " ".join(lines).split()
        step = min(0.35, max(0.12, 2.0 / max(1, len(words))))
        t = start
        for k in range(1, len(words) + 1):
            nxt = min(end, start + k * step) if k < len(words) else end
            txt = _words_line({**s, "palavras": 10 ** 6, "linhas": 1}, words, shown=k)
            ev.append(f"Dialogue: 0,{_t(t)},{_t(nxt)},T,,0,0,0,,{txt}")
            t = nxt
    else:
        fx = "{\\fad(250,200)}" if s["animacao"] == "aparecer" else ""
        ev.append(f"Dialogue: 0,{_t(start)},{_t(end)},T,,0,0,0,,{fx}{body}")
    return "\n".join(ev) + "\n"


def chunk_words(style: dict, words: list[dict]) -> list[list[dict]]:
    """Agrupa as palavras (com tempos) em blocos de até palavras×linhas, a cortar nas pausas e na pontuação."""
    s = normalize(style)
    cap = s["palavras"] * s["linhas"]
    chunks, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        pause = nxt is not None and nxt["start"] - w["end"] > 0.45
        punct = bool(re.search(r"[.!?…:;]$", w["word"]))
        # não deixa uma palavra sozinha no fim da frase (ex.: «NINGUÉM SABE AO» + «CERTO.»)
        orphan = (nxt is not None and len(cur) == cap and re.search(r"[.!?…]$", nxt["word"])
                  and nxt["start"] - w["end"] <= 0.45 and not punct)
        if orphan:
            continue
        if len(cur) >= cap + 1 or (len(cur) >= cap and not orphan) or pause or \
                (punct and len(cur) >= max(2, cap // 2)) or nxt is None:
            chunks.append(cur)
            cur = []
    return chunks


def subtitles_ass(style: dict, phrases: list[dict], width: int, height: int) -> str:
    """Legendas sincronizadas (ferramenta 2 e edição de vídeos gravados). phrases: [{start, end, words:[{start,
    end, word}]}] (sem «words» as palavras repartem o tempo da frase)."""
    s = normalize(style)
    ev = [header(s, width, height)]
    words = []
    for p in phrases:
        ws = p.get("words") or spread_words(p.get("text", ""), p["start"], p["end"])
        words += [w for w in ws if str(w.get("word", "")).strip()]
    for chunk in chunk_words(s, words):
        start, end = chunk[0]["start"], max(chunk[-1]["end"], chunk[0]["start"] + 0.3)
        toks = [w["word"].strip() for w in chunk]
        if s["animacao"] == "palavra":
            for i, w in enumerate(chunk):
                a = w["start"] if i else start
                b = chunk[i + 1]["start"] if i + 1 < len(chunk) else end
                if b - a < 0.02:
                    continue
                ev.append(f"Dialogue: 0,{_t(a)},{_t(b)},T,,0,0,0,,{_words_line(s, toks, current=i)}")
        else:
            fx = "{\\fad(120,80)}" if s["animacao"] == "aparecer" else ""
            ev.append(f"Dialogue: 0,{_t(start)},{_t(end)},T,,0,0,0,,{fx}{_words_line(s, toks)}")
    return "\n".join(ev) + "\n"


def spread_words(text: str, start: float, end: float) -> list[dict]:
    """Reparte o tempo de uma frase pelas palavras, proporcional ao comprimento de cada uma."""
    toks = str(text).split()
    if not toks:
        return []
    weights = [max(2, len(t)) for t in toks]
    total, t, out = sum(weights), start, []
    for tok, w in zip(toks, weights):
        d = (end - start) * w / total
        out.append({"start": round(t, 3), "end": round(t + d, 3), "word": tok})
        t += d
    return out


# ------------------------------------------------------------------ ffmpeg
def _ff(p) -> str:
    return str(p).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def subs_filter(ass_path: Path) -> str:
    return f"subtitles='{_ff(ass_path)}':fontsdir='{_ff(FONTS_DIR)}'"


def burn(src: str | Path, ass_text: str, out: str | Path) -> Path:
    """Queima o texto no vídeo; o som (voz e música) é copiado tal e qual."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    ass = out.with_suffix(".ass")
    ass.write_text(ass_text, encoding="utf-8")
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-map", "0:v:0", "-map", "0:a?", "-vf", subs_filter(ass),
           "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "copy",
           "-movflags", "+faststart", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise StyleError("O ffmpeg não conseguiu pôr o texto: " + (r.stderr or "")[-300:])
    return out


def preview_dir() -> Path:
    d = config.DATA_DIR / "cache" / "previas_texto"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _frame_with(src: str | Path, ass_text: str, at: float, out: Path) -> Path:
    ass = out.with_suffix(".ass")
    ass.write_text(ass_text, encoding="utf-8")
    vf = f"setpts=PTS+{at:.3f}/TB,{subs_filter(ass)}"
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{at:.3f}", "-i", str(src), "-frames:v", "1",
                        "-vf", vf, "-q:v", "3", str(out)], capture_output=True, text=True)
    ass.unlink(missing_ok=True)
    if r.returncode != 0 or not out.exists():
        raise StyleError("Não consegui fazer a pré-visualização: " + (r.stderr or "")[-300:])
    return out


def preview_clip(src: str | Path, ass_text: str, at: float, seconds: float = 3.0) -> Path:
    """3 s do vídeo, com som, a partir de `at`, com o texto (pré-visualização rápida)."""
    key = hashlib.sha1(f"{src}{at}{seconds}{ass_text}".encode()).hexdigest()[:16]
    out = preview_dir() / f"p_{key}.mp4"
    if out.exists():
        return out
    ass = out.with_suffix(".ass")
    ass.write_text(ass_text, encoding="utf-8")
    vf = f"setpts=PTS+{at:.3f}/TB,{subs_filter(ass)},setpts=PTS-STARTPTS"
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{at:.3f}", "-t", f"{seconds:.2f}", "-i", str(src),
                        "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out)],
                       capture_output=True, text=True)
    ass.unlink(missing_ok=True)
    if r.returncode != 0:
        raise StyleError("Não consegui fazer a pré-visualização: " + (r.stderr or "")[-300:])
    return out


def preview_frame(src: str | Path, ass_text: str, at: float) -> Path:
    key = hashlib.sha1(f"{src}{at}{ass_text}".encode()).hexdigest()[:16]
    out = preview_dir() / f"f_{key}.jpg"
    return out if out.exists() else _frame_with(src, ass_text, at, out)


def contact_sheet(frames: list[tuple[str, Path]], out_name: str) -> Path:
    """Várias pré-visualizações lado a lado, numeradas (uma só imagem para ver no telemóvel)."""
    from PIL import Image, ImageDraw, ImageFont
    thumbs = []
    for _label, p in frames:
        with Image.open(p) as im:
            im = im.convert("RGB")
            w = 360
            thumbs.append(im.resize((w, int(im.height * w / im.width))))
    cols = 3 if len(thumbs) > 4 else min(len(thumbs), 2) or 1
    rows = (len(thumbs) + cols - 1) // cols
    tw, th = 360, max(t.height for t in thumbs)
    lab = 54
    sheet = Image.new("RGB", (cols * tw + (cols + 1) * 12, rows * (th + lab) + (rows + 1) * 12), (18, 18, 20))
    d = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype("/usr/share/fonts/opentype/inter/Inter-Bold.otf", 21)
    except OSError:
        font = ImageFont.load_default()
    for i, (t, (label, _p)) in enumerate(zip(thumbs, frames)):
        x = 12 + (i % cols) * (tw + 12)
        y = 12 + (i // cols) * (th + lab + 12)
        sheet.paste(t, (x, y))
        d.text((x + 4, y + th + 10), f"{i + 1}. {label}"[:28], fill=(235, 235, 235), font=font)
    out = preview_dir() / out_name
    sheet.save(out, quality=86)
    return out


def preview_url(path: Path) -> str:
    return f"/texto/previa/{Path(path).name}"
