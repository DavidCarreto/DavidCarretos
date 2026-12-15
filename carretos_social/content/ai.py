"""Geração de conteúdo com Claude: ideias, guiões, legendas, recomendações e escolha de cortes.

Requer SOCIAL_ANTHROPIC_API_KEY no .env (chave própria das redes sociais, separada da do
sistema de avaliações). Todas as respostas são JSON validado por esquema.
"""
from __future__ import annotations

import contextvars
import json
import os
import re

import anthropic

from ..config import Account, brand

MODEL = os.environ.get("CARRETOS_MODEL", "claude-opus-5-5")

_client: anthropic.Anthropic | None = None


def client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        key = os.environ.get("SOCIAL_ANTHROPIC_API_KEY")
        if not key:
            raise RuntimeError("Falta SOCIAL_ANTHROPIC_API_KEY no .env (chave 'carretos-redes-sociais').")
        _client = anthropic.Anthropic(api_key=key)
    return _client


_BRAND: contextvars.ContextVar[str] = contextvars.ContextVar("facts_brand", default="geral")
_ACCOUNT: contextvars.ContextVar[str] = contextvars.ContextVar("facts_account", default="")

_NETWORKS = """Conheces a fundo o que funciona em cada rede: Reels/TikTok (gancho visual e verbal nos 2 primeiros \
segundos, legendas no ecrã, 15–45 s, ritmo rápido, loop no fim), carrosséis (slide 1 = promessa forte, \
1 ideia por slide, último slide = CTA), LinkedIn (primeira linha que obriga a "ver mais", frases curtas, \
história → lição → pergunta), Facebook (comunidade, emoção, histórias mais longas)."""


def _knowledge_text(k: dict, name: str) -> str:
    """Bloco da base de conhecimento (dashboard → Conhecimento) para as instruções da IA."""
    facts = "\n".join(f"- {f}" for f in k["facts"]) or "- (nenhum ainda)"
    parts = [f"""FACTOS CONFIRMADOS — {name} (os ÚNICOS factos concretos que podes afirmar: pessoas, empresa,
produtos, serviços, condições, preços, números, locais, datas, contactos):
{facts}
Qualquer outro facto concreto → [PREENCHER: o que falta]."""]
    if k["cta"]:
        parts.append(f"CHAMADA À AÇÃO PRINCIPAL (usa esta quando houver chamada à ação): {k['cta']}"
                     + (f"\nAlternativa (só como segunda opção): {k['alt']}" if k["alt"] else ""))
    if k["rules"]:
        parts.append("Regras desta marca:\n" + "\n".join(f"- {r}" for r in k["rules"]))
    if k["never"]:
        parts.append("NUNCA publicar (interno ou ainda em desenvolvimento):\n" + "\n".join(f"- {r}" for r in k["never"]))
    if k["forbidden"]:
        parts.append("PALAVRAS PROIBIDAS nestas contas (nunca as escrevas; só podem aparecer dentro de um link): "
                     + ", ".join(k["forbidden"]) + ". Em vez disso descreve o benefício.")
    return "\n\n".join(parts)


def _system(brand_id: str | None = None, account_id: str | None = None) -> str:
    """Instruções da IA para a marca da conta em causa. Cada marca usa SÓ a sua base de conhecimento e o seu tom
    ('geral' = David Carreto + Carretos Group; outras, ex.: 'auron', ficam totalmente separadas)."""
    from .. import knowledge
    brand_id = brand_id or _BRAND.get()
    account_id = account_id if account_id is not None else (_ACCOUNT.get() or None)
    b = brand()
    k = knowledge.prompt_block(brand_id, account_id)
    general_rules = [r for r in b["rules"] if "Mercedes" not in r and "David" not in r]
    if brand_id != "geral":
        name = ((b.get("marcas") or {}).get(brand_id) or {}).get("nome") or brand_id.upper()
        pillars = "\n".join(f"- {p['id']}: {p['name']} — {p['description']}" for p in b["pillars"]
                            if p.get("marca") == brand_id) or "- (sem pilares definidos)"
        tone = k["tone"] or b["voices"].get(brand_id) or "neutro, profissional, frases curtas"
        rules = "\n".join(f"- {r}" for r in general_rules)
        return f"""És o diretor de conteúdo e social media da marca {name}.
Escreves sempre em {b['language']} (português de Portugal).
A {name} é uma marca à parte: NÃO fales do David Carreto, da Carretos Group, das oficinas Carretos nem de
Mercedes, a não ser que esteja nos factos da {name} abaixo.

Tom de comunicação da {name}:
{tone}

Pilares de conteúdo:
{pillars}

{_knowledge_text(k, name)}

Regras obrigatórias:
{rules}
{FIXED_RULES}
- Nunca respondas nem cries respostas a avaliações Google (isso é feito por outro sistema).

{_NETWORKS}"""
    pillars = "\n".join(f"- {p['id']}: {p['name']} — {p['description']}" for p in b["pillars"] if not p.get("marca"))
    voices = "\n".join(f"- {k2}: {v}" for k2, v in b["voices"].items() if k2 not in (b.get("marcas") or {}))
    rules = "\n".join(f"- {r}" for r in b["rules"])
    return f"""És o diretor de conteúdo e social media de {b['owner']} e da {b['company']}.
Escreves sempre em {b['language']} (português de Portugal).

Pilares de conteúdo:
{pillars}

Tom de voz por tipo de conta:
{voices}{chr(10) + "Notas de tom: " + k["tone"] if k["tone"] else ""}

{_knowledge_text(k, "David Carreto e Carretos Group")}
Conhecimento técnico geral sobre Mercedes é permitido; factos sobre a Carretos Group só da lista acima.

Regras obrigatórias:
{rules}
{FIXED_RULES}
- Nunca respondas nem cries respostas a avaliações Google (isso é feito por outro sistema).

{_NETWORKS}"""


def verified_facts(brand_id: str | None = None, account_id: str | None = None) -> list[str]:
    """Factos publicáveis da base de conhecimento (por secção), da marca indicada ou da conta em causa."""
    from .. import knowledge
    # só as fichas válidas para ESTA conta (as limitadas a outras contas não contam)
    return knowledge.publishable_lines(brand_id or _BRAND.get(), account_id or _ACCOUNT.get() or None)


def brand_tone(brand_id: str | None = None) -> str:
    from .. import knowledge
    from ..db import connect
    with connect() as conn:
        return knowledge.tone(conn, brand_id or _BRAND.get())


def _ask(prompt: "str | list", schema: dict, max_tokens: int = 16000, effort: str = "medium") -> dict:
    response = client().beta.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        system=_system(),
        messages=[{"role": "user", "content": prompt}],
        thinking={"type": "adaptive"},
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )
    if response.stop_reason == "refusal":
        raise RuntimeError("O modelo recusou o pedido; reformula o tema.")
    if response.stop_reason == "max_tokens":
        raise RuntimeError("Resposta cortada (max_tokens); pede menos itens de cada vez.")
    text = next(b.text for b in response.content if b.type == "text")
    return scrub_always_open(json.loads(text))


# ------------------------------------------------------------------ guardas depois da IA (decisão do David, 03/12/2026)
FIXED_RULES = """- Nunca sugerir atendimento 24/7, «a qualquer hora», «sem esperas», «dia e noite» ou «sempre abertos».
- Factos concretos (número ou locais das oficinas, franchising, cidades, anos, números da empresa) só se estiverem \
nos FACTOS CONFIRMADOS acima; senão escreve sem os afirmar.
- Nunca inventar números: nenhum número no texto, no ecrã ou na legenda que não esteja nos FACTOS CONFIRMADOS \
(exceto dados técnicos gerais, ex.: «a cada 15 000 km» ou modelos como «C 220»).
- A Carretos Group é especialista em Mercedes-Benz, AMG e Smart.
- Peças da Carretos Group: há DOIS tipos, peças Mercedes (as peças da marca) e peças de qualidade equivalente à \
original (aftermarket, feitas pelos mesmos fabricantes que fornecem a Mercedes-Benz). Quando falares de peças diz \
sempre as duas (ex.: «trabalhamos com peças Mercedes e peças de qualidade equivalente à original»); nunca só uma delas.
- Preços e orçamentos de revisão: a 1.ª escolha são peças de qualidade equivalente à original; o cliente pode \
escolher e pedir o orçamento da revisão com peças Mercedes."""

ALWAYS_OPEN = re.compile(r"24\s*/\s*7|24\s*h(oras)?\s*(por dia)?|a qualquer hora|sem esperas?\b|dia e noite|"
                         r"sempre abert[oa]s?|non[- ]?stop|qualquer dia da semana|7 dias por semana", re.I)


def _drop_always_open(text: str) -> str:
    if not ALWAYS_OPEN.search(text):
        return text
    out = []
    for line in text.split("\n"):
        if ALWAYS_OPEN.search(line):
            parts = re.split(r"(?<=[.!?…])\s+", line)
            kept = [p for p in parts if not ALWAYS_OPEN.search(p)]
            if not kept and line.strip():
                # frase única: corta a partir da vírgula que introduz a promessa (ex.: «…, a qualquer hora»)
                bits = [b for b in re.split(r"\s*[,;:—–-]\s*", line) if b and not ALWAYS_OPEN.search(b)]
                kept = [", ".join(bits).rstrip(" ,") + ("." if bits else "")] if bits else []
            line = " ".join(kept)
            if not line.strip():
                continue
        out.append(line)
    return "\n".join(out).strip()


def scrub_always_open(value):
    """Tira tudo o que sugira atendimento 24/7 (proibido)."""
    if isinstance(value, str):
        return _drop_always_open(value)
    if isinstance(value, list):
        return [scrub_always_open(v) for v in value]
    if isinstance(value, dict):
        return {k: scrub_always_open(v) for k, v in value.items()}
    return value


_NUM = re.compile(r"(?<![\w.,/])(\d{1,3}(?:[ .\u00a0]\d{3})+|\d+)(?:[.,]\d+)?\s*%?(?![\w])")


def _facts_numbers(facts: list[str]) -> set[str]:
    return {re.sub(r"\D", "", m.group(0)) for f in facts for m in _NUM.finditer(f)}


def _unverified(text: str, known: set[str], min_digits: int = 1) -> list[str]:
    bad = []
    for m in _NUM.finditer(text or ""):
        digits = re.sub(r"\D", "", m.group(1))
        if len(digits) < min_digits or digits in known:
            continue
        before = text[max(0, m.start() - 3):m.start()]
        if re.search(r"(^|\s)[A-Z]{1,3}\s?$", before):      # modelos (C 220, GLE 350, E300)
            continue
        if re.search(r"\bkm\b|quil[óo]metros|\bbar\b|\bnm\b|\bcv\b|\bmin|\bseg", text[m.end():m.end() + 14], re.I):
            continue                                             # dados técnicos gerais
        bad.append(m.group(0).strip())
    return bad


PLACES = ("Cacém", "Lisboa", "Almada", "Santarém", "Mafra", "Coimbra", "Sintra", "Porto", "Setúbal", "Amadora",
          "Oeiras", "Cascais", "Loures", "Odivelas", "Leiria", "Faro", "Braga", "Aveiro", "Évora", "Seixal",
          "Barreiro", "Torres Vedras", "Vila Franca de Xira", "Queluz", "Benfica")
_NUMWORD = {"um": "1", "uma": "1", "dois": "2", "duas": "2", "três": "3", "quatro": "4", "cinco": "5", "seis": "6",
            "sete": "7", "oito": "8", "nove": "9", "dez": "10"}
_COUNT = re.compile(r"\b(\d+|um|uma|dois|duas|três|quatro|cinco|seis|sete|oito|nove|dez)\s+(oficinas?|clientes|"
                    r"carros|viaturas|mecânicos|colaboradores|funcionários|lojas|espaços|reparações|equipas|"
                    r"franchis\w*)\b", re.I)
_YEARS = re.compile(r"\b(?:19|20)\d{2}\b")
_SINCE = re.compile(r"\b(?:há|desde há|com|mais de)\s+(\d+|dois|três|quatro|cinco|seis|sete|oito|nove|dez)\s+anos\b", re.I)


def _fold(text: str) -> str:
    import unicodedata
    return unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()


def unverified_claims(text: str, facts: list[str]) -> list[str]:
    """Factos concretos (anos, locais, quantidades da empresa, franchising) que não estão nas fichas publicáveis
    desta conta. Devolve os trechos a confirmar."""
    ft = _fold(" ".join(facts))
    out: list[str] = []
    for m in _YEARS.finditer(text or ""):
        if m.group(0) not in ft:
            out.append(m.group(0))
    for place in PLACES:
        if re.search(rf"\b{re.escape(place)}\b", text or "", re.I) and _fold(place) not in ft:
            out.append(place)
    for m in list(_COUNT.finditer(text or "")) + list(_SINCE.finditer(text or "")):
        n = m.group(1).lower()
        digit = _NUMWORD.get(n, n)
        noun = _fold(m.group(2) if m.re is _COUNT else "anos")[:6]
        if not re.search(rf"\b({digit}|{_fold(n)})\s+(\w+\s+)?{noun}", ft):
            out.append(m.group(0))
    if re.search(r"franchis", text or "", re.I) and "franchis" not in ft:
        out.append("franchising")
    return list(dict.fromkeys(out))


def mark_claims(text: str, facts: list[str]) -> str:
    """Legenda: cada facto por confirmar fica [PREENCHER: confirmar «…»] (bloqueia a aprovação)."""
    for c in unverified_claims(text, facts):
        if f"«{c}»" not in text:
            text = re.sub(rf"(?<!«){re.escape(c)}", f"[PREENCHER: confirmar «{c}»]", text, count=1)
    return text


def drop_claims(text: str, facts: list[str]) -> str:
    """Texto dito pelo David: as frases com factos por confirmar saem (não se diz [PREENCHER] em voz alta)."""
    if not unverified_claims(text, facts):
        return text
    parts = re.split(r"(?<=[.!?…])\s+", text.strip())
    kept = [x for x in parts if not unverified_claims(x, facts)]
    return " ".join(kept).strip()


def guard_numbers(data: dict, facts: list[str] | None = None) -> dict:
    """Nenhum número inventado: cenas «stat» com números fora dos FACTOS CONFIRMADOS passam a texto sem o número;
    números soltos no ecrã saem; na legenda ficam [PREENCHER: …] (bloqueia a aprovação até o David confirmar)."""
    known = _facts_numbers(facts if facts is not None else verified_facts())
    for sc in data.get("scenes") or []:
        if sc.get("type") == "stat" and _unverified(sc.get("value", ""), known):
            sc["type"], sc["value"] = "text", ""
        for key in ("title", "body", "kicker", "value"):
            if sc.get(key):
                for n in _unverified(sc[key], known, 2):
                    sc[key] = re.sub(r"\s{2,}", " ", sc[key].replace(n, "")).strip(" ,.-")
    for sl in data.get("slides") or []:
        if isinstance(sl, dict) and sl.get("texto"):
            for n in _unverified(sl["texto"], known, 2):
                sl["texto"] = re.sub(r"\s{2,}", " ", sl["texto"].replace(n, "")).strip(" ,.-")
    for key in ("cover_text",):
        if data.get(key):
            for n in _unverified(data[key], known, 2):
                data[key] = re.sub(r"\s{2,}", " ", data[key].replace(n, "")).strip(" ,.-")
    if data.get("caption"):
        for n in dict.fromkeys(_unverified(data["caption"], known, 3)):
            data["caption"] = data["caption"].replace(n, f"[PREENCHER: confirmar «{n}»]")
        data["caption"] = mark_claims(data["caption"], facts if facts is not None else verified_facts())
    return data


def _obj(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or list(props),
            "additionalProperties": False}


STR = {"type": "string"}
STRS = {"type": "array", "items": STR}

POST_SCHEMA = _obj({
    "title": STR,
    "pillar": STR,
    "format": STR,
    "hook": STR,
    "script": {"type": "array", "items": _obj({
        "seconds": STR, "visual": STR, "voice_or_text": STR})},
    "on_screen_texts": STRS,
    "caption": STR,
    "hashtags": STRS,
    "cover_text": STR,
    "slides": STRS,
    "filming_notes": STR,
})


def _account_line(acc: Account, captions: bool = True) -> str:
    """Linha da conta no pedido à IA. Também escolhe a marca (factos e tom) das instruções desse pedido."""
    from ..config import facts_brand
    _BRAND.set(facts_brand(acc.id))
    _ACCOUNT.set(acc.id)
    line = f"Conta: {acc.name} (@{acc.handle}) — plataforma {acc.platform} — voz '{acc.voice}'."
    from ..media.rosto import PERSONAL
    if acc.id in PERSONAL:
        # contas pessoais do David: fala ele, de forma próxima (pedido do David a 03/12/2026)
        line += (" Conta PESSOAL do David: escreve na 1.ª pessoa e trata quem lê por «tu» (tu, teu, tua, contigo; "
                 "ex.: «E tu, que tarefa…»), NUNCA por «você» nem «vocês».")
    from .. import style
    if captions and style.is_dark(acc.id):  # «Escuro premium» (Instagram pessoal e a Página do David)
        line += style.caption_rules()
    return line


def generate_posts(acc: Account, slots: list[dict], insights: dict | None = None,
                   context: str = "") -> list[dict]:
    """Gera uma publicação completa para cada slot ({pillar, format, scheduled_at})."""
    schema = _obj({"posts": {"type": "array", "items": POST_SCHEMA}})
    prompt = f"""{_account_line(acc)}

Desempenho recente desta conta (usa para decidir ganchos, temas e formatos):
{json.dumps(insights or {}, ensure_ascii=False, indent=1)}

Contexto/novidades da semana dadas pelo David:
{context or '(nenhum — usa ideias perenes e deixa [PREENCHER] onde for preciso um facto real)'}

Cria exatamente {len(slots)} publicações, uma por slot, pela mesma ordem:
{json.dumps(slots, ensure_ascii=False, indent=1)}

Para cada uma:
- title: nome interno curto
- pillar e format: iguais ao slot
- hook: frase de abertura (máx. 12 palavras)
- script: para vídeo/reel, cenas com tempo, o que filmar e o que dizer/escrever; para imagem/carrossel, vazio
- on_screen_texts: textos curtos a sobrepor no vídeo (máx. 6 palavras cada)
- caption: legenda pronta a publicar, adaptada à plataforma (LinkedIn mais longo, TikTok curto)
- hashtags: 3–8, sem repetir sempre os mesmos
- cover_text: texto da capa (máx. 5 palavras, impactante)
- slides: para carrossel, o texto de cada slide (6–9); caso contrário vazio
- filming_notes: dicas práticas de gravação nas oficinas (enquadramento, luz, som)"""
    from .. import style
    if style.is_dark(acc.id):
        prompt += "\n" + style.grid_prompt()
    return _ask(prompt, schema, effort="high")["posts"]


def rewrite_for_account(post: dict, target: Account) -> dict:
    """Adapta uma publicação existente a outra conta/plataforma (reaproveitamento)."""
    prompt = f"""Adapta esta publicação para {_account_line(target)}
Mantém a ideia central, muda o tom, o tamanho da legenda e os hashtags para a plataforma.

Publicação original:
{json.dumps(post, ensure_ascii=False, indent=1)}"""
    return _ask(prompt, POST_SCHEMA)


def recommendations(report: list[dict]) -> dict:
    schema = _obj({
        "headline": STR,
        "per_account": {"type": "array", "items": _obj({
            "account_id": STR, "diagnosis": STR, "keep_doing": STRS, "change": STRS,
            "next_content_ideas": STRS})},
        "cross_platform": STRS,
    })
    prompt = f"""Analisa as métricas dos últimos 30 dias de todas as contas e dá recomendações \
concretas e acionáveis (o que manter, o que mudar, 3 ideias de conteúdo por conta). \
Se uma conta não tiver dados, diz como começar.

{json.dumps(report, ensure_ascii=False, indent=1)}"""
    return _ask(prompt, schema, effort="high")


def select_highlights(segments: list[dict], target_seconds: int, goal: str) -> dict:
    """Escolhe os melhores momentos de um vídeo pessoal a partir da transcrição.

    segments: [{"start": s, "end": s, "text": "..."}]
    """
    schema = _obj({
        "title": STR,
        "hook_text": STR,
        "cover_text": STR,
        "clips": {"type": "array", "items": _obj({
            "start": {"type": "number"}, "end": {"type": "number"}, "reason": STR})},
        "caption": STR,
        "hashtags": STRS,
    })
    prompt = f"""Tens a transcrição de um vídeo pessoal do David (com tempos em segundos).
Objetivo: um vídeo vertical de cerca de {target_seconds} s. {goal}

Escolhe os cortes (start/end tirados dos segmentos, por ordem cronológica) que:
1. começam com a frase mais forte possível como gancho,
2. eliminam hesitações, repetições e tempos mortos,
3. contam uma história com princípio, meio e fim.
Dá também um texto de gancho para o ecrã, um texto de capa e uma legenda.

Transcrição:
{json.dumps(segments, ensure_ascii=False)}"""
    return _ask(prompt, schema)


def montage_caption(acc: Account, items: list[dict], goal: str = "") -> dict:
    """Título, gancho, capa e legenda para uma montagem de vídeos e fotos do David (o que se diz nos clipes é o
    único conteúdo). Os factos por confirmar ficam [PREENCHER: …]."""
    schema = _obj({"title": STR, "hook_text": STR, "cover_text": STR, "caption": STR, "hashtags": STRS})
    prompt = f"""{_account_line(acc)}
Fizeste uma montagem vertical (Reel/Short/TikTok) com estes clipes e fotos do David, por esta ordem:
{json.dumps(items, ensure_ascii=False)}
{goal}
Dá um título curto, um texto de gancho para o ecrã (máx. 6 palavras), um texto de capa e uma legenda com
hashtags. Usa só o que se diz nos clipes e os FACTOS CONFIRMADOS; não inventes números, anos nem locais.
NÃO SABES onde foi nem o que se estava a fazer (não vês as imagens): nunca escrevas o local (restaurante, casa,
oficina, cidade…) nem a atividade (cozinhar, jantar, treinar, viajar…) se não estiverem no objetivo acima ou
no que se diz nos clipes. Se a legenda precisar disso, escreve [PREENCHER: local] ou [PREENCHER: atividade]."""
    data = _ask(prompt, schema)
    allowed = goal + " " + " ".join(str(i.get("falado", "")) for i in items)
    data = guard_scene_claims(data, allowed)
    return guard_numbers(scrub_always_open(data))


SCENE_TERMS = (r"cozinh\w*", r"restaurante\w*", r"jantar\w*", r"jantámos", r"almo[çc]\w*", r"pequeno-almo[çc]o",
               r"churrasco\w*", r"praia\w*", r"piscina\w*", r"gin[áa]sio\w*", r"treino\w*", r"treinar\w*",
               r"viage\w*", r"f[ée]rias", r"festa\w*", r"anivers[áa]rio\w*", r"casamento\w*", r"escrit[óo]rio\w*",
               r"em casa", r"na oficina", r"na praia", r"no campo", r"esplanada\w*", r"concerto\w*", r"est[áa]dio\w*")


def guard_scene_claims(data: dict, allowed: str) -> dict:
    """Local/atividade que a IA não pode saber (não vê as imagens) → [PREENCHER: confirmar «…»] (bloqueia a
    aprovação), a não ser que esteja no objetivo do David ou no que se diz nos clipes."""
    import re as _re
    ok = _fold(allowed or "")

    def fix(text: str) -> str:
        if not isinstance(text, str) or not text:
            return text
        for pat in SCENE_TERMS:
            def rep(m):
                w = m.group(0)
                if _fold(w) in ok or text[max(0, m.start() - 22):m.start()].endswith("[PREENCHER: confirmar «"):
                    return w
                return f"[PREENCHER: confirmar «{w}»]"
            text = _re.sub(rf"(?<![\w«]){pat}", rep, text, flags=_re.IGNORECASE)
        return text
    out = dict(data)
    for k in ("caption", "title", "hook_text", "cover_text"):
        if k in out:
            out[k] = fix(out[k])
    for k in ("cover_text", "hook_text"):                 # no ecrã nunca aparece um marcador
        if "[PREENCHER" in str(out.get(k, "")):
            out[k] = ""
    if isinstance(out.get("hashtags"), list):             # hashtags com local/atividade não confirmados saem
        out["hashtags"] = [h for h in out["hashtags"] if "[PREENCHER" not in fix(str(h).lstrip("#"))]
    return out


SCENE_SCHEMA = _obj({
    "type": {"type": "string", "enum": ["hook", "text", "list", "stat", "quote", "media", "cta"]},
    "voiceover": STR,
    "title": STR,
    "body": STR,
    "kicker": STR,
    "items": STRS,
    "value": STR,
    "highlight": STRS,
    "visual": STR,
})

STORYBOARD_SCHEMA = _obj({
    "title": STR, "cover_text": STR, "caption": STR, "hashtags": STRS,
    "scenes": {"type": "array", "items": SCENE_SCHEMA},
})


def storyboard(acc: Account, topic: str, seconds: int = 35, pillar: str = "", post: dict | None = None,
               library: list[str] | None = None) -> dict:
    """Guião em cenas para um vídeo criado do zero (narração + grafismo + imagens)."""
    prompt = f"""{_account_line(acc)}
Cria o storyboard de um vídeo vertical de ~{seconds} segundos, feito SEM filmagem: narração em voz \
sintetizada (português de Portugal), grafismo animado e imagens de fundo.

Tema: {topic}
Pilar: {pillar or '(escolhe o mais adequado)'}
{('Publicação planeada (usa o gancho, a ideia e a legenda): ' + json.dumps(post, ensure_ascii=False)) if post else ''}

Regras:
- 5 a 8 cenas. Cena 1 = "hook" (máx. 10 palavras, provoca curiosidade). Última = "cta".
- Usa variedade: "list" para passos/sinais, "stat" para um número (só números reais ou genéricos e \
verdadeiros; nunca inventes estatísticas da empresa; o n.º de oficinas só pelos FACTOS CONFIRMADOS), "text" para ideias, \
"quote" para lições de liderança, "media" quando a imagem fala por si.
- voiceover: frases curtas e naturais para ser lido em voz alta. DURAÇÃO PEDIDA: {seconds} s → a soma das \
narrações de todas as cenas tem {target_words(seconds)} palavras (±10 %); conta-as antes de responder.
- title: texto no ecrã (máx. 8 palavras; no "hook" pode repetir a frase). body/kicker opcionais (vazio se não usar).
- items: só em "list" (2–4 itens, máx. 5 palavras cada). value: só em "stat" (ex.: "5", "90%").
- highlight: 1–2 palavras do title a destacar a azul.
- visual: palavras-chave EM INGLÊS para procurar o fundo (ex.: "mercedes engine close up", \
"mechanic workshop"); dá prioridade a estes ficheiros reais do David se fizerem sentido: {library or []}
- caption, hashtags e cover_text (máx. 5 palavras) prontos a publicar."""
    sb = _ask(prompt, STORYBOARD_SCHEMA, effort="high")
    want, got = target_words(seconds), voiceover_words(sb)
    if got < want * 0.85 or got > want * 1.2:
        # a duração pedida conta (±2 s): uma nova tentativa a ajustar só o comprimento da narração
        fix = (f"{prompt}\n\nEste storyboard tem {got} palavras de narração, mas para ~{seconds} s precisa de "
               f"{want} (±10 %). {'Acrescenta' if got < want else 'Corta'} frases (podes juntar ou tirar cenas) sem "
               f"inventar factos e devolve o storyboard completo:\n{json.dumps(sb, ensure_ascii=False)}")
        sb2 = _ask(fix, STORYBOARD_SCHEMA, effort="high")
        if abs(voiceover_words(sb2) - want) < abs(got - want):
            sb = sb2
    return guard_numbers(sb)


SPOKEN_WPS = 2.6 * 1.08        # palavras por segundo da narração (velocidade 1,08 do create_video)


def target_words(seconds: float) -> int:
    """Palavras de narração para a duração pedida (desconta ~0,35 s de pausa por cena, ~6 cenas)."""
    return max(8, round((float(seconds) - 2.0) * SPOKEN_WPS))


def voiceover_words(sb: dict) -> int:
    return sum(len((s.get("voiceover") or "").split()) for s in sb.get("scenes") or [])


MONTAGE_SCHEMA = _obj({
    "title": STR, "hook_text": STR, "cover_text": STR, "caption": STR, "hashtags": STRS,
    "segments": {"type": "array", "items": _obj({
        "clip": {"type": "integer"}, "start": {"type": "number"}, "end": {"type": "number"}, "reason": STR})},
    "broll": {"type": "array", "items": _obj({
        "at": {"type": "number"}, "seconds": {"type": "number"}, "visual": STR, "caption": STR})},
})


def plan_montage(acc: Account, clips: list[dict], target_seconds: int, goal: str = "",
                 library: list[str] | None = None) -> dict:
    """Escolhe os melhores trechos de vários vídeos e onde encaixar imagens (b-roll).

    clips: [{"clip": i, "name": "...", "segments": [{"start","end","text"}]}]
    """
    prompt = f"""{_account_line(acc)}
Tens a transcrição de {len(clips)} vídeos do David a falar (tempos em segundos, por vídeo).
Monta UM vídeo vertical de ~{target_seconds} s. {goal}

1. segments: escolhe trechos (clip = número do vídeo; start/end dentro dos tempos desse vídeo) e põe-nos
   pela ordem que conta a melhor história: abre com a frase mais forte (gancho), desenvolve, termina com
   uma ideia marcante. Corta hesitações e repetições. Usa trechos de vários vídeos se fizer sentido.
   Cada trecho deve ser uma ou mais frases completas.
2. broll: 2–4 momentos (at = segundo na linha temporal FINAL, depois de juntar os trechos) em que a imagem
   muda para uma foto/vídeo da biblioteca durante 2–4 s enquanto a voz continua. visual = nome do ficheiro
   ou palavras-chave da biblioteca: {library or []}. caption = texto curto opcional (vazio se não houver).
3. hook_text (máx. 8 palavras, no ecrã nos primeiros segundos), cover_text (máx. 5 palavras), caption e
   hashtags prontos a publicar. Não inventes factos.

Vídeos:
{json.dumps(clips, ensure_ascii=False)}"""
    return _ask(prompt, MONTAGE_SCHEMA, effort="high")


def write_caption(acc: Account, fmt: str, brief: str) -> dict:
    """Legenda + hashtags para uma publicação já feita (ex.: carrossel de frases), sem inventar factos."""
    schema = _obj({"caption": STR, "hashtags": STRS})
    prompt = f"""{_account_line(acc)}
Formato: {fmt}.

Conteúdo da publicação (já criado; NÃO o alteres, escreve só a legenda para ele):
{brief}

Escreve:
- caption: legenda pronta a publicar, adaptada à plataforma, que acompanha este conteúdo
  (primeira linha forte). Se houver uma pergunta para o público, vem ANTES da chamada à ação. Se a
  legenda tiver um link de chamada à ação (ex.: para ver o preço e marcar), a ÚLTIMA linha é essa chamada
  com o link (no Instagram pode acrescentar "(link na bio)"); não ponhas nada depois dela. Não acrescentes
  outros contactos (ex.: WhatsApp) quando a chamada à ação já é o link. Sem factos novos:
  se precisares de um facto concreto que não está nos FACTOS CONFIRMADOS, usa [PREENCHER: ...].
  Não acrescentes dados da empresa (n.º de oficinas, localidades, serviços, números) se o conteúdo
  não falar disso: uma legenda curta e pessoal é melhor do que uma com dados a mais.
  Evita [PREENCHER] sempre que a legenda funcione sem esse facto.
  NÃO inventes afirmações sobre a vida, a experiência ou as histórias do David (ex.: "aprendi isto na
  oficina", "estas frases não são de nenhum livro", "quando comecei…"): também são factos. Só as usas se
  estiverem nos FACTOS CONFIRMADOS; caso contrário escreve a legenda sem elas (ou [PREENCHER: …]).
- hashtags: 3 a 8, relevantes."""
    return _ask(prompt, schema, max_tokens=4000, effort="low")


INTENTS = ["pergunta", "preco", "marcacao", "elogio", "candidatura", "parceria", "reclamacao", "spam", "outro"]


def dm_line(acc: Account, text: str, instructions: str, facts: list[str], previous: list[str]) -> dict:
    """Regra «Poucos canais»: UMA frase curta sobre o que o cliente escreveu (a saudação, o WhatsApp e a assinatura
    são postos pelo Studio). {"line", "urgente"}. Não envia nada."""
    schema = _obj({"line": STR, "urgente": {"type": "boolean"}})
    prev = "\n".join(f"- {p}" for p in previous[-3:]) or "(nenhuma)"
    fx = "\n".join(f"- {f}" for f in facts[:40]) or "(nenhum)"
    prompt = (f"{instructions}\n\nFACTOS CONFIRMADOS (os únicos que podes afirmar):\n{fx}\n\n"
              f"Frases já enviadas a este cliente (não repitas a forma de escrever):\n{prev}\n\n"
              f"Mensagem do cliente:\n«{text[:1500]}»\n\n"
              "Devolve JSON: line (só a frase, sem «Olá», sem nome, sem link, sem número, sem assinatura) e urgente "
              "(true se for reclamação, urgência ou cliente insatisfeito).")
    return _ask(prompt, schema, max_tokens=800, effort="low")


def dm_followup(acc: Account, text: str, instructions: str, link: str, marca: str, previous: list[str]) -> dict:
    """Regra «Poucos canais»: resposta curta a uma mensagem privada seguinte à 1.ª, só para encaminhar para o WhatsApp.
    {"reply", "urgente"}. Não envia nada (a proteção e o envio são do inbox)."""
    schema = _obj({"reply": STR, "urgente": {"type": "boolean"}})
    prev = "\n".join(f"- {p}" for p in previous[-3:]) or "(nenhuma)"
    prompt = (f"{instructions.replace('{link}', link).replace('{marca}', marca)}\n\n"
              f"Link curto oficial desta conta (usa EXATAMENTE este): {link}\nAssinatura: {marca}\n"
              f"Respostas já enviadas nesta conversa (não repitas a forma de escrever):\n{prev}\n\n"
              f"Mensagem do cliente:\n«{text[:1500]}»\n\n"
              "Devolve JSON: reply (a resposta, 1 a 3 frases + link + assinatura) e urgente (true se for reclamação, "
              "urgência ou cliente insatisfeito).")
    return _ask(prompt, schema, max_tokens=1500, effort="low")


def inbox_reply(acc: Account, kind: str, text: str, author: str, whatsapp: str, post_text: str = "",
                avoid: list[str] | None = None, rule: bool = False) -> dict:
    """Classificação (categorias a–q) e resposta a um comentário ou mensagem. Não envia nada: quem decide o que sai
    sozinho é carretos_social.autoreply.decide (na dúvida, aprovação)."""
    from ..autoreply import CATEGORIES
    schema = _obj({"intent": {"type": "string", "enum": INTENTS},
                   "categoria": {"type": "string", "enum": list(CATEGORIES)},
                   "confianca": {"type": "string", "enum": ["alta", "baixa"]},
                   "post_leve": {"type": "boolean"}, "elogiado": STR,
                   "reply": STR, "private_reply": STR, "alert": {"type": "boolean"}, "lang": STR,
                   "pergunta": {"type": "boolean"}, "outra_marca": STR, "concorrencia": {"type": "boolean"}})
    where = "comentário público numa publicação" if kind == "comment" else "mensagem privada (DM)"
    personal = (getattr(acc, "voice", "") == "pessoal")
    voice = ("""
VOZ: esta é uma conta PESSOAL do David Carreto. Escreve na VOZ DO DAVID: primeira pessoa, trata por "tu", curto,
autêntico, sem tom comercial (ex.: "Obrigado! Abraço"). Perguntas de oficina (preço, avaria, marcação): "a minha
equipa ajuda-te já no WhatsApp: {wa}". Convites pessoais, podcasts, entrevistas (rádio, TV, imprensa, media),
eventos, colaborações entre criadores → SEMPRE categoria contacto_pessoal (nunca parceria) e resposta como
"Obrigado pelo convite! Envia-me mensagem {dm} e falamos 👊" (sem email). Política de aceitação, na voz do David:
"A minha equipa trabalha com Mercedes-Benz, AMG e Smart até 15 anos e até 400.000 km…" (nunca "somos", "trabalhamos", "aceitamos"). Propostas comerciais de MARCAS/empresas (fornecedores, lubrificantes, patrocínios) →
categoria parceria. Candidaturas → candidatura. NUNCA uses "nós", "connosco", "envie-nos", "a nossa equipa":
fala sempre na primeira pessoa ("a minha equipa", "eu"). NUNCA assumas compromissos em nome do David (encontros,
agenda, preços, prazos, favores) nem dês o número pessoal dele.""" if personal else """
VOZ: conta da marca: curto, simpático, profissional, trata por "você".""").replace("{wa}", whatsapp).replace(
        "{dm}", "pelo Messenger" if acc.platform == "facebook_page" else "por Direct")
    team_line = ("Num elogio a um funcionário pelo nome: agradece usando SÓ o primeiro nome tal como o cliente o "
                 "escreveu (nunca acrescentes apelido, cargo, oficina ou outros dados que ele não tenha dito). Se não "
                 "houver nome, agradece em nome da equipa.")
    prompt = f"""{_account_line(acc, captions=False)}
Recebemos este {where} de "{author or 'alguém'}":
\"\"\"{text[:1500]}\"\"\"
Publicação onde foi feito (pode estar vazio): \"\"\"{(post_text or '')[:600]}\"\"\"
{voice}
LÍNGUA: responde SEMPRE na língua do texto recebido (português de Portugal se for português). lang: o código (pt, en…).
FACTOS: só afirmas factos que estejam nos FACTOS CONFIRMADOS. Nunca dês preços, prazos, disponibilidade nem
diagnósticos. As oficinas são as dos FACTOS CONFIRMADOS: se a pessoa falar de outro sítio (ex.: «Terrugem»), nunca
confirmes que lá há oficina; indica as verdadeiras. Começa sempre pelo que TEMOS (ex.: «a nossa oficina mais próxima
é…»), nunca por «não temos». Termina com UM passo fácil (enviar a matrícula pelo WhatsApp).

categoria (escolhe UMA; na dúvida usa "incerto"):
- elogio: elogio, agradecimento, "top", "boa" · neutro: marcar amigos, comentário neutro
- emoji_positivo / humor (😂🤣) / emoji_ambiguo (🤔👀) / emoji_negativo (👎🤮🤡💩😡, troça): comentários só com emojis
- pergunta_simples: preço, orçamento, horário, localização, como marcar
- duvida_tecnica: problema no carro, avaria, erro, manutenção, se fazem uma reparação
- politica_pergunta: SÓ quando o comentário fala da IDADE do carro, do ANO, dos QUILÓMETROS ou de ser ANTIGO
  (ex.: "aceitam carros antigos?", "o meu é de 2008, posso levar?", "tem 450 mil km"). Uma pergunta só sobre um
  MODELO ("fazem o GLE 350d?", "trabalham com Classe A?") é pergunta_simples: responde que sim, que somos
  especialistas Mercedes-Benz, e encaminha para o WhatsApp, SEM falar de anos nem de quilómetros.
- elogio_equipa: elogio a um funcionário (pelo nome) e/ou a uma oficina
- reclamacao: cliente insatisfeito · polemica: debate/opinião sobre combustíveis, críticas à marca, comparações
  entre oficinas · garantia_legal: garantia, avaria depois de reparação, acidente, questões legais
- politica_critica: reclamação/crítica por recusarem um carro ou à política · critica_equipa: crítica a funcionário
  ou oficina · spam: ofensas, insultos, spam, burlas · candidatura: quer trabalhar connosco · parceria: proposta
  comercial, fornecedor, patrocínio, colaboração{' · contacto_pessoal: assunto pessoal/convite/media (conta pessoal)' if personal else ''}
confianca: "alta" só se tiveres a certeza da categoria; senão "baixa".
post_leve: true se a publicação for leve/divertida; false se for sobre avaria, reclamação, tema sério ou se não a conheces.
elogiado: em elogio_equipa, o primeiro nome do funcionário e/ou a oficina tal como o cliente escreveu; senão vazio.
{team_line}

reply (máximo 2 frases, ~250 carateres; nunca repitas a mesma frase; varia o texto):
- elogio / neutro: agradece curto e natural, SEM WhatsApp.
- emoji_positivo: resposta muito curta ou só emoji, sem WhatsApp (ex.: "Obrigado! 🔥", "É uma máquina! 😎", "🙌").
- humor: "Ainda bem que gostou! 😂" (curto). emoji_ambiguo: convida a perguntar ("Ficou curioso? Pergunte à vontade 😉").
- pergunta_simples: resposta curta + encaminha para o WhatsApp {whatsapp}.
- duvida_tecnica: SEM diagnóstico ("depende do motor e do historial") + fale connosco pelo WhatsApp {whatsapp}.
- politica_pergunta: pela positiva, sem "recusamos/não aceitamos": somos especializados em Mercedes-Benz, AMG e Smart
  até 15 anos
  (desde a 1.ª matrícula) e 400.000 km, para garantir o nível de serviço, com peças Mercedes e peças de qualidade equivalente à original; se o carro estiver
  dentro disso, fale connosco pelo WhatsApp {whatsapp}. NUNCA digas se um carro concreto é aceite.
- elogio_equipa: agradece em nome da equipa e diz que a mensagem vai ser passada (usa só o primeiro nome que o
  cliente escreveu, nunca apelidos, cargos ou outros dados), sem WhatsApp.
- reclamacao / garantia_legal: lamenta a situação, sem admitir culpa nem prometer nada, e convida a falar no WhatsApp
  {whatsapp}. NUNCA peças desculpa («pedimos desculpa», «as nossas desculpas») nem assumas responsabilidade.
- polemica / politica_critica / critica_equipa / emoji_negativo / incerto: proposta calma e curta, SEM link comercial.
- spam: reply vazio. candidatura/parceria: proposta curta (o sistema usa respostas fixas).
- Mensagem privada (DM): agradece e encaminha para o WhatsApp {whatsapp} (orçamento, dúvidas técnicas, marcação,
  24h). Nunca expliques a política de aceitação em privado.
Não comeces com saudação nem com o nome/@ da pessoa: o sistema acrescenta-os.
COMENTÁRIOS PÚBLICOS: fala só como a empresa ("fale connosco pelo WhatsApp"); nunca escrevas "assistente", "agente",
"bot", "24 horas", "24h" nem "24/7".
{('Não repitas nem parafraseies estas respostas já dadas nesta publicação: ' + ' | '.join(avoid)) if avoid else ''}
private_reply: vazio. alert: true se for reclamação, problema sério, urgência ou algo que o David deva ver.
pergunta: true se o texto faz uma pergunta ou mostra interesse num serviço (preço, intervalos, avaria, marcação,
"quanto custa", "fazem…?"); false para opiniões, experiências, elogios ou só informação (ex.: "já tenho uma MAHLE há
6 anos", "é 7G").
outra_marca: se o carro de que fala NÃO for Mercedes-Benz, AMG nem Smart (ex.: BMW), o nome dessa marca; senão vazio.
concorrencia: true se o texto fala de uma marca ou produto da concorrência (ex.: MAHLE, outra máquina, outra oficina).
MARCAS: a Carretos trabalha em Mercedes-Benz, AMG e Smart, com a mesma regra de aceitação: até 15 anos e até
400.000 km, ou seja, não aceita viaturas com mais de 15 anos OU mais de 400.000 km (basta uma das condições; nunca
escrevas "mais de 15 anos e mais de 400.000 km"). Só falas de Smart quando o texto falar de Smart (não o anuncies sem
motivo). Outras marcas (BMW, Audi, VW…): nunca digas "não fazemos" nem recuses; diz só que a Carretos é especializada
em Mercedes-Benz, AMG e Smart. PEÇAS: trabalhamos com dois tipos; diz sempre os dois ("peças Mercedes e
peças de qualidade equivalente à original"), nunca só um deles. Preço/orçamento da revisão: a 1.ª escolha são
peças de qualidade equivalente à original e o cliente pode pedir o orçamento com peças Mercedes.
CONCORRÊNCIA: nunca elogies nem comentes a qualidade de marcas, produtos, máquinas ou oficinas da concorrência
(nada de "é uma boa referência", "boa escolha", "ótima marca"): só agradecimento neutro."""
    if rule and kind == "comment":
        prompt += """

REGRAS DESTA CONTA PARA COMENTÁRIOS (sobrepõem-se às de cima):
- NUNCA escrevas links, números de telefone, "WhatsApp", "assistente", "agente", "bot", "automático", "24 horas",
  "24/7" nem "a qualquer hora": o sistema acrescenta o contacto certo.
- pergunta_simples / duvida_tecnica / politica_pergunta: reply = UMA frase curta e útil sobre a pergunta, sem
  preços, prazos, quilometragens, disponibilidade nem diagnósticos (ex.: "O intervalo depende do modelo e da caixa,
  confirmamos consigo para o seu carro.").
- reclamacao / garantia_legal: lamenta a situação numa frase, sem link nem número, sem pedir desculpa.
- Smart e AMG: trata como Mercedes-Benz.
- Se outra_marca não estiver vazio (marca que não é Mercedes-Benz, AMG nem Smart): o sistema responde só que a
  Carretos é especializada em Mercedes-Benz, AMG e Smart (sem contacto).
- Concorrência (ex.: MAHLE): só "Obrigado por partilhar a sua experiência", sem elogiar nem comentar a qualidade."""
    return _ask(prompt, schema, max_tokens=2000, effort="low")




def adapt_caption(acc: Account, caption: str, origin: Account | None = None) -> str:
    """Legenda de uma publicação adaptada a outra rede/conta (Criar → várias contas; «⧉ Copiar para outras contas»).
    Com `origin` de outra marca, a IA tira o que for dessa marca e só usa os factos da conta de destino."""
    rules = {"instagram": "curta e direta, primeira frase forte, até 5 hashtags no fim",
             "facebook_page": "um pouco mais completa, tom próximo, 2 a 3 hashtags",
             "tiktok": "muito curta (1 a 2 frases), 3 a 5 hashtags",
             "linkedin_org": "profissional, 2 a 4 parágrafos curtos, 3 hashtags",
             "youtube": "1.ª linha serve de título (até 90 carateres); descrição curta; 3 hashtags",
             }.get(acc.platform, "adequada à rede")
    schema = _obj({"caption": STR})
    other = ""
    if origin is not None and origin.group != acc.group:
        other = (f"ATENÇÃO: a legenda original foi escrita para outra marca ({origin.name}). Reescreve-a para esta "
                 "conta: tira nomes, contactos, assinaturas e factos da outra marca; só podes afirmar factos dos "
                 "FACTOS CONFIRMADOS desta conta (o resto sai como [PREENCHER: ...]).\n")
    prompt = f"""{_account_line(acc)}
Adapta esta legenda a esta conta e rede ({rules}), mantendo a mensagem e a voz da conta. Não acrescentes factos,
preços nem promessas que não estejam na legenda original ou nos FACTOS CONFIRMADOS. Língua: português de Portugal.
{other}Legenda original:
\"\"\"{caption[:3000]}\"\"\"
caption: a legenda adaptada."""
    return (_ask(prompt, schema, max_tokens=1500, effort="low") or {}).get("caption", "").strip()


FACE_PLAN_SCHEMA = _obj({
    "title": STR, "caption": STR, "hashtags": STRS, "cover_text": STR,
    "slides": {"type": "array", "items": _obj({"texto": STR, "cena": STR})},
})


def face_post_plan(acc: Account, topic: str, kind: str = "carrossel", n: int = 6, framing: str = "corpo") -> dict:
    """Texto e cenas de uma imagem/carrossel com o rosto do David (fal.ai). kind: imagem | carrossel."""
    n = 1 if kind == "imagem" else max(5, min(7, n))
    prompt = f"""{_account_line(acc)}
Cria {'uma imagem' if n == 1 else f'um carrossel de {n} slides'} para esta conta, com fotos geradas por IA do
próprio David (o rosto dele) em cenários reais. Tema: {topic}

slides: exatamente {n} item(s), por ordem.
- texto: frase no ecrã em português de Portugal (slide 1 = gancho, máx. 9 palavras; restantes máx. 18 palavras;
  {'último = conclusão ou chamada à ação; ' if n > 1 else ''}sem emojis). Só factos da base de conhecimento.
- cena: descrição EM INGLÊS da foto do David nesse slide (cenário, pose, roupa, luz), coerente com o texto.
  Enquadramento pedido: {'corpo inteiro (o David visível da cabeça aos pés, a andar, de pé ou em ação)' if framing == 'corpo' else 'plano americano (dos joelhos para cima)' if framing == 'americano' else 'meio corpo' if framing == 'meio' else 'rosto e ombros'}.
  Regras obrigatórias da cena: o David é a ÚNICA pessoa; nada de outras pessoas reais nem celebridades; nada de
  logótipos ou marcas visíveis; carros SEMPRE parados ou estacionados (nunca velocidade, corridas ou condução
  perigosa); cenários possíveis: oficina, escritório, palco, reunião vazia, rua calma, dentro de um carro parado.
caption (inclui no fim a linha «Conteúdo gerado com IA»), hashtags e cover_text (máx. 5 palavras)."""
    return guard_numbers(_ask(prompt, FACE_PLAN_SCHEMA, effort="high"))


TALK_SCHEMA = _obj({
    "title": STR, "caption": STR, "hashtags": STRS, "cover_text": STR,
    "planos": {"type": "array", "items": _obj({"fala": STR, "cena": STR,
                                               "movimento": {"type": "string", "enum": ["parado", "a caminhar"]}})},
})
TALK_WPS = 2.6                # palavras por segundo da voz do David a falar para a câmara (velocidade 1,0)


def talking_script(acc: Account, topic: str, movements: list[str], seconds: int) -> dict:
    """Guião de um vídeo «Eu a falar»: o David diz tudo para a câmara, em planos (cada um ≤ 15 s com lip-sync).
    movements: um por plano, «parado» ou «a caminhar» (a caminhar: falas mais curtas, ≤ 9 s)."""
    n = len(movements)
    total = max(6, round((seconds - 0.8 * n) * TALK_WPS))
    lines = []
    for i, m in enumerate(movements, 1):
        cap = 9 if m == "a caminhar" else 13
        lines.append(f"  {i}. movimento «{m}»: fala com ~{round(total / n)} palavras (máx. {round(cap * TALK_WPS)})")
    prompt = f"""{_account_line(acc)}
Escreve o guião de um vídeo vertical de ~{seconds} s em que o PRÓPRIO DAVID fala para a câmara, na primeira
pessoa (é a boca dele a dizer as palavras, com a voz dele). Tema: {topic}

planos: exatamente {n}, por esta ordem:
{chr(10).join(lines)}
- fala: o que o David diz nesse plano, em português de Portugal, frases curtas e naturais para dizer em voz alta,
  sem emojis, sem hashtags. Plano 1 abre com um gancho forte; o último fecha com uma ideia marcante ou chamada à ação.
  No total ~{total} palavras. Só factos da base de conhecimento; experiências pessoais só se estiverem nos factos.
- cena: descrição EM INGLÊS do cenário e da pose do David nesse plano (ele olha para a câmara e fala), coerente
  com o movimento («a caminhar»: walking slowly through the place towards the camera). O David é a ÚNICA pessoa;
  nada de outras pessoas, celebridades, logótipos ou marcas; carros sempre parados. Cenários: oficina, escritório,
  palco, rua calma.
- movimento: igual ao pedido acima.
caption (sem a linha da IA; é acrescentada depois), hashtags e cover_text (máx. 5 palavras)."""
    facts = verified_facts()                      # só as fichas publicáveis desta conta
    data = _ask(prompt, TALK_SCHEMA, effort="high")
    words = sum(len((p.get("fala") or "").split()) for p in data.get("planos") or [])
    claims = [c for p in data.get("planos") or [] for c in unverified_claims(p.get("fala", ""), facts)]
    if words < total * 0.9 or words > total * 1.15 or claims:
        # duração pedida (±2 s) e só factos confirmados: uma nova tentativa a corrigir
        fix = (f"{prompt}\n\nCorrige este guião e devolve-o completo: "
               + (f"tem {words} palavras de fala, precisa de ~{total} (±5 %) para ~{seconds} s. " if
                  not total * 0.9 <= words <= total * 1.15 else "")
               + (f"Tira estes factos, que NÃO estão confirmados na base de conhecimento: {', '.join(claims)}. "
                  if claims else "")
               + json.dumps(data, ensure_ascii=False))
        data2 = _ask(fix, TALK_SCHEMA, effort="high")
        w2 = sum(len((p.get("fala") or "").split()) for p in data2.get("planos") or [])
        if len(data2.get("planos") or []) >= n and abs(w2 - total) <= abs(words - total) + 4:
            data = data2
    data = guard_numbers(data, facts)
    planos = (data.get("planos") or [])[:n]
    for i, p in enumerate(planos):
        p["movimento"] = movements[i] if i < len(movements) else p.get("movimento", "parado")
        p["fala"] = drop_claims(p.get("fala", ""), facts)       # nunca dizer em voz alta um facto por confirmar
    data["planos"] = planos
    return data


FRAMES_SCHEMA = _obj({"pessoas": {"type": "integer"}, "rosto_de_frente": {"type": "boolean"},
                      "logotipos_terceiros": {"type": "boolean"}, "logotipos": STR, "luz_boa": {"type": "boolean"},
                      "a_falar": {"type": "boolean"}, "nota": STR})


def check_frames(frames: list[bytes]) -> dict:
    """Vídeos base do David: verifica fotogramas de um segmento (só o David, rosto de frente, luz, a falar,
    logótipos de terceiros na roupa ou no cenário). Usa a chave das redes sociais."""
    import base64
    content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                            "data": base64.b64encode(f).decode()}} for f in frames]
    content.append({"type": "text", "text": (
        "Estes fotogramas são do mesmo segmento de um vídeo (início, meio, fim). Responde em JSON:\n"
        "- pessoas: n.º máximo de pessoas visíveis num fotograma;\n"
        "- rosto_de_frente: a pessoa principal tem o rosto de frente e bem visível em todos;\n"
        "- logotipos_terceiros: há algum logótipo, marca ou emblema de terceiros visível na roupa ou no cenário "
        "(ex.: marcas de roupa, emblemas de carros, nomes de empresas); o volante/tablier sem emblema visível não conta;\n"
        "- logotipos: quais (vazio se nenhum);\n"
        "- luz_boa: a cara está bem iluminada (nem escura nem queimada);\n"
        "- a_falar: a pessoa parece estar a falar (boca a mexer entre fotogramas);\n"
        "- nota: uma frase curta em português de Portugal.")})
    response = client().beta.messages.create(
        model=MODEL, max_tokens=1500, messages=[{"role": "user", "content": content}],
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": FRAMES_SCHEMA}},
        betas=["server-side-fallback-2026-07-01"], fallbacks="default")
    text = next(b.text for b in response.content if b.type == "text")
    return json.loads(text)


# ------------------------------------------------------------------ espaço da equipa (Fase 1): legendas em «Publicar»
TEAM_RULES = """REGRAS DA MARCA (obrigatórias):
- WhatsApp escrito exatamente assim: 211 45 46 46. Nunca escrevas o número 91 030 34 08.
- Nas contas Carretos Group nunca escrevas o nome AURON nem ponhas links do AURON (auron.carretos.pt ou outros):
  destaca o benefício para o cliente e todos os caminhos vão para o WhatsApp 211 45 46 46.
- Nas contas AURON o link do AURON é permitido.
- Em TODAS as contas: nada dá a entender que há um assistente, agente, bot, chatbot ou inteligência artificial a
  responder. Nunca escrevas «assistente», «agente», «bot», «chatbot», «inteligência artificial», «24 horas», «24h»
  nem «24/7». Fala só como a empresa, sempre disponível. Exemplo certo: «Fale connosco pelo WhatsApp
  211 45 46 46: dizemos-lhe o preço da revisão e tratamos da marcação.»
- Não inventes factos (preços, promoções, prazos, números, locais): só os FACTOS CONFIRMADOS; o resto fica de fora.
- A Carretos Group é especialista em Mercedes-Benz, AMG e Smart. Se falares de peças, diz sempre os dois tipos:
  «peças Mercedes e peças de qualidade equivalente à original» (nunca só um deles).
- Preço/orçamento da revisão: a 1.ª escolha são peças de qualidade equivalente à original; o cliente pode pedir o
  orçamento com peças Mercedes.
- Português de Portugal. Sem emojis em excesso (no máximo 2–3)."""

TEAM_NETWORK_RULES = {
    "instagram": "Instagram: 1.ª linha forte, 2–5 frases curtas, chamada à ação, 3–6 hashtags no fim.",
    "facebook_page": "Facebook: tom próximo, pode ser um pouco mais longa, chamada à ação, 0–3 hashtags.",
    "tiktok": "TikTok: muito curta (1–2 frases), gancho, 3–5 hashtags.",
    "linkedin_org": "LinkedIn (página da empresa): profissional, 1.ª linha que obriga a «ver mais», frases curtas, "
                    "0–3 hashtags.",
    "youtube": "YouTube: 1.ª linha = título curto e claro; depois 2–3 frases; 2–4 hashtags.",
}

TEAM_ACTIONS = {
    "curta": "Reescreve MAIS CURTA (metade ou menos), mantendo a ideia principal.",
    "direta": "Reescreve MAIS DIRETA: frases curtas, sem rodeios, a mensagem logo na primeira linha.",
    "comercial": "Reescreve MAIS COMERCIAL: destaca o benefício e termina com uma chamada à ação clara para o "
                 "WhatsApp 211 45 46 46 (sem inventar preços nem promoções).",
    "outra": "Escreve OUTRA VERSÃO, com outro gancho e outra estrutura, mesma mensagem.",
}


def _image_blocks(images: list[bytes]) -> list[dict]:
    import base64
    return [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                         "data": base64.b64encode(b).decode()}} for b in images[:4]]


def team_captions(accs: list[Account], brief: str, images: list[bytes] | None = None) -> dict:
    """Uma legenda por conta (todas da MESMA marca: nunca misturar factos), a partir do que se vê no conteúdo
    carregado e da descrição opcional. Devolve {"legendas": {conta: {caption, hashtags}}, "logotipos": [...]}"""
    if not accs:
        return {"legendas": {}, "logotipos": []}
    item = _obj({"conta": STR, "caption": STR, "hashtags": STRS})
    schema = _obj({"geral": STR, "legendas": {"type": "array", "items": item}, "logotipos": STRS})
    lines = "\n".join(f"- {a.id}: {_account_line(a, captions=True)} {TEAM_NETWORK_RULES.get(a.platform, '')}"
                      for a in accs)
    text = f"""Contas onde vai sair este conteúdo (uma legenda para cada, no tom da marca e da rede):
{lines}

{TEAM_RULES}

O que a equipa diz sobre o conteúdo (pode estar vazio): \"\"\"{(brief or '')[:1500]}\"\"\"
{'As imagens são fotogramas/imagens do conteúdo carregado.' if images else 'Não há imagens: usa só a descrição.'}

Responde:
- geral: a legenda da MARCA (a mensagem base, sem hashtags), que quem publica lê e ajusta.
- legendas: uma por conta (campo conta = o id da conta), a legenda «geral» adaptada a essa rede, pronta a
  publicar, e as hashtags.
- logotipos: lista do que vês nas imagens que viole a marca: a estrela da Mercedes-Benz (emblema ou grelha
  com a estrela) ou logótipos de OUTRAS marcas bem visíveis (vazio se não houver ou se não houver imagens)."""
    content = [*_image_blocks(images or []), {"type": "text", "text": text}]
    res = _ask(content, schema, max_tokens=6000, effort="low")
    out = {r["conta"]: {"caption": (r.get("caption") or "").strip(), "hashtags": r.get("hashtags") or []}
           for r in res.get("legendas") or [] if r.get("conta")}
    return {"geral": (res.get("geral") or "").strip(), "legendas": out,
            "logotipos": [x for x in res.get("logotipos") or [] if x.strip()]}


def team_rewrite(acc: Account, caption: str, action: str = "", request: str = "", brief: str = "") -> str:
    """Botões rápidos (Mais curta, Mais direta, Mais comercial, Outra versão) e «Pedir ao agente»."""
    what = TEAM_ACTIONS.get(action) or ""
    if request:
        what = (what + "\n" if what else "") + f"Pedido de quem publica: {request[:600]}"
    schema = _obj({"caption": STR})
    prompt = f"""{_account_line(acc)} {TEAM_NETWORK_RULES.get(acc.platform, '')}
{TEAM_RULES}
Conteúdo (descrição da equipa, pode estar vazia): \"\"\"{(brief or '')[:800]}\"\"\"
Legenda atual:
\"\"\"{(caption or '')[:3000]}\"\"\"
{what or 'Melhora a legenda.'}
caption: a nova legenda (com as hashtags no fim, se as usares)."""
    return (_ask(prompt, schema, max_tokens=2500, effort="low") or {}).get("caption", "").strip()


def team_rewrite_brand(accs: list[Account], base: str, action: str = "", request: str = "", brief: str = "") -> dict:
    """Botões rápidos e «Pedir ao agente» na legenda da MARCA: reescreve a legenda da marca e volta a adaptá-la a
    cada rede dessa marca, numa só chamada. Devolve {"geral": str, "legendas": {conta: legenda com hashtags}}."""
    if not accs:
        return {"geral": "", "legendas": {}}
    what = TEAM_ACTIONS.get(action) or ""
    if request:
        what = (what + "\n" if what else "") + f"Pedido de quem publica: {request[:600]}"
    item = _obj({"conta": STR, "caption": STR})
    schema = _obj({"geral": STR, "legendas": {"type": "array", "items": item}})
    lines = "\n".join(f"- {a.id}: {_account_line(a, captions=True)} {TEAM_NETWORK_RULES.get(a.platform, '')}"
                      for a in accs)
    prompt = f"""Contas desta marca (uma legenda para cada):
{lines}

{TEAM_RULES}
Conteúdo (descrição da equipa, pode estar vazia): \"\"\"{(brief or '')[:800]}\"\"\"
Legenda atual da marca:
\"\"\"{(base or '')[:3000]}\"\"\"
{what or 'Melhora a legenda.'}
Responde:
- geral: a nova legenda da marca (sem hashtags).
- legendas: uma por conta (conta = o id), a nova legenda adaptada a essa rede, com as hashtags no fim."""
    res = _ask(prompt, schema, max_tokens=5000, effort="low") or {}
    return {"geral": (res.get("geral") or "").strip(),
            "legendas": {r["conta"]: (r.get("caption") or "").strip() for r in res.get("legendas") or []
                         if r.get("conta")}}
