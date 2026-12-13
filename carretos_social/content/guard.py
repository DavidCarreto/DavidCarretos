"""Palavras que não podem aparecer nas legendas (fora de links). Vêm da base de conhecimento:
  - "Palavras proibidas" de cada marca (ex.: AURON nas contas do David e da Carretos Group);
  - palavras das fichas "interno" e "em desenvolvimento" (ex.: OfficeGest, Carretos Care).
Os links não contam (auron.carretos.pt/schedule é o endereço real e pode aparecer).
"""
from __future__ import annotations

import re

URL = re.compile(r"(https?://\S+|\b[\w-]+(\.[\w-]+)+(/\S*)?)", re.I)


def found_terms(account_id: str, text: str) -> list[tuple[str, str]]:
    """[(palavra, aviso)] das palavras proibidas presentes no texto (fora de links)."""
    from .. import knowledge
    from ..config import facts_brand
    if not text:
        return []
    clean = URL.sub(" ", text)
    out, seen = [], set()
    for term, warning in knowledge.blocked_terms(facts_brand(account_id), account_id):
        if term.lower() in seen:
            continue
        if re.search(rf"(?<!\w){re.escape(term)}(?!\w)", clean, re.I):
            out.append((term, warning))
            seen.add(term.lower())
    return out


def sanitize(account_id: str, text: str) -> str:
    """Depois da IA: troca uma palavra proibida por [PREENCHER] (fica bloqueado até alguém reescrever)."""
    for term, _ in found_terms(account_id, text):
        hint = "descreva o benefício sem o nome" if term.upper() == "AURON" else "retire"
        pattern = re.compile(rf"(?<![\w./]){re.escape(term)}(?![\w]|\.[a-z])", re.I)
        text = pattern.sub(f"[PREENCHER: {hint} {term}]", text)
    return text


# ------------------------------------------------------------------ peças (decisão do David, 13/12/2026)
# A Carretos Group trabalha com DOIS tipos de peças: «peças Mercedes» (as peças da marca) e «peças de qualidade
# equivalente à original» (aftermarket, dos mesmos fabricantes que fornecem a Mercedes-Benz). Nunca se escreve só
# uma delas. Os nomes antigos («peças originais [Mercedes-Benz]», «peças de qualidade original», …) passam aos novos.
PARTS_MERC = "peças Mercedes"
PARTS_QUAL = "peças de qualidade equivalente à original"
PARTS_BOTH = f"{PARTS_MERC} e {PARTS_QUAL}"
_PARTS = re.compile(
    r"(?P<both>peças\s+Mercedes\s+e\s+peças\s+de\s+qualidade\s+equivalente\s+[àáa]\s+original)"
    r"|(?P<qual>peças\s+(?:de\s+qualidade\s+(?:equivalente\s+[àáa]\s+)?original|aftermarket))"
    r"|(?P<merc>peças\s+(?:originais(?:\s+(?:da\s+|de\s+)?Mercedes(?:[-\s]Benz)?)?|Mercedes(?:[-\s]Benz)?"
    r"|de\s+origem|genuínas))(?!\w)", re.I)
_CANON = {"both": PARTS_BOTH, "merc": PARTS_MERC, "qual": PARTS_QUAL}


def fix_parts(text: str) -> str:
    """Nomes antigos das peças → nomes novos; quem fala só de um tipo de peças passa a dizer os dois."""
    if not text:
        return ""
    kinds = {m.lastgroup for m in _PARTS.finditer(text)}
    if not kinds:
        return text
    both = "both" in kinds or {"merc", "qual"} <= kinds

    def repl(m):
        out = _CANON[m.lastgroup] if both else PARTS_BOTH
        return out[0].upper() + out[1:] if m.group(0)[0].isupper() else out
    return _PARTS.sub(repl, text)
