"""Respostas a COMENTÁRIOS nas contas da Carretos (Carretos Group, AURON, Carreto Clips): encaminhar para o WhatsApp
sem o mostrar aos concorrentes (decisão do David, 02/12/2026).

1. Nunca em comentários públicos: link do WhatsApp, «assistente», «agente», «bot», «automático», «24 horas», «24/7»,
   «a qualquer hora».
2. Comentário com PERGUNTA ou interesse:
   a) Facebook (e Instagram quando a Meta aprovar instagram_manage_messages; ⚙ POUCOS_CANAIS_IG_PRIVADAS = sim):
      pública curta sem link nem número («Enviámos-lhe mensagem privada…») + mensagem privada (Private Replies, 1 por
      comentário, até 7 dias) com a resposta à pergunta + WhatsApp com o link curto da conta + «Equipa <marca>».
      Da 2.ª privada à mesma pessoa no mesmo dia: sem boas-vindas e mais curta. Travão: 5 privadas por pessoa por dia;
      depois só a pública curta e aviso no Telegram.
   b) Instagram (até à aprovação), LinkedIn, YouTube, TikTok, ou privada impossível/falhada: pública curta com a
      resposta + «Fale connosco no WhatsApp 211 45 46 46» (só o número).
3. Sem pergunta (opinião, experiência, elogio): só agradecimento público curto.
5. Continuação no mesmo fio: pergunta nova → nova privada; só informação e já houve privada → «Respondemos-lhe por
   mensagem privada 🙂».
6. Marcas aceites: Mercedes-Benz, AMG e Smart (mesma regra: até 15 anos e até 400.000 km; decisão do David, 02/12/2026).
   Smart com pergunta → como Mercedes; sem pergunta → «Fazemos também Smart…». Outras marcas (ex.: BMW), com ou sem
   pergunta: só pública curta «A Carretos é especializada em Mercedes-Benz, AMG e Smart», sem privada nem contacto.
   Concorrência (MAHLE, outras máquinas, outras oficinas): nunca elogiar nem comentar a qualidade, só agradecimento
   neutro («Obrigado por partilhar a sua experiência…»).
7. Reclamações e temas sensíveis: continuam para aprovação (pública com o número, sem link).
Este módulo só COMPÕE os textos; enviar é do inbox.
"""
from __future__ import annotations

import os
import random
import re
from datetime import datetime, timedelta

from .config import Account

NUMBER = "211 45 46 46"
NUMBER_LINE = f"Fale connosco no WhatsApp {NUMBER}."
MAX_PRIVATE_PER_DAY = 5
PRIVATE_MAX_DAYS = 7
QUESTION_CATS = {"pergunta_simples", "duvida_tecnica", "politica_pergunta"}
SENSITIVE_CATS = {"reclamacao", "garantia_legal"}
COMMENT_PLATFORMS = ("facebook_page", "instagram", "linkedin_org", "youtube", "tiktok")

# o que nunca pode aparecer numa resposta pública (ponto 1)
FORBIDDEN = re.compile(r"assistente|\bagentes?\b|\bbots?\b|autom[áa]tic|24\s*horas|\b24\s*h\b|24/7|a qualquer hora|"
                       r"resposta na hora|91\s*030\s*34\s*08|910303408", re.I)
_LINK = re.compile(r"https?://\S+|\bwa\.me/\S+|\bm\.me/\S+|\bwww\.\S+", re.I)
_PHONE = re.compile(r"\+?\d[\d\s]{7,}\d")

PUBLIC_PRIVATE = ("Olá {nome}! Enviámos-lhe mensagem privada com os detalhes e o contacto 🙂",
                  "Olá {nome}! Já lhe enviámos mensagem privada com os detalhes e o contacto 🙂",
                  "Obrigado pela pergunta, {nome}! Enviámos-lhe os detalhes e o contacto por mensagem privada 🙂",
                  "{nome}, respondemos-lhe por mensagem privada, com os detalhes e o contacto 🙂")
PUBLIC_LIMIT = ("Respondemos-lhe por mensagem privada 🙂", "Obrigado, {nome}! Respondemos-lhe por mensagem privada 🙂",
                "{nome}, respondemos-lhe por mensagem privada 🙂")
THANKS = ("Obrigado por partilhar a sua experiência, {nome}! 🙂", "Obrigado pela partilha da sua experiência, {nome}! 🙂",
          "{nome}, obrigado por partilhar a sua experiência connosco 🙂")
SMART_THANKS = ("Obrigado, {nome}! Fazemos também Smart, fale connosco quando quiser 🙂",
                "Obrigado pelo comentário, {nome}! Também trabalhamos em Smart, fale connosco quando quiser 🙂")
# elogios/comentários à qualidade de marcas e produtos (nunca sobre a concorrência)
PRAISE = re.compile(r"boa refer[êe]ncia|boa escolha|[óo]tima (marca|escolha|refer[êe]ncia|op[çc][ãa]o|m[áa]quina|produto)|"
                    r"excelente (marca|escolha|refer[êe]ncia|produto|m[áa]quina|op[çc][ãa]o)|grande marca|boa marca|"
                    r"bom produto|boa m[áa]quina|recomend|qualidade|fi[áa]vel|confian[çc]a|de topo|top de gama", re.I)
COMPETITOR = re.compile(r"\bmahle\b|\bbosch\b|\blaunch\b|\bautel\b|\btexa\b|\bdelphi\b|\bliqui ?moly\b|\bwynn'?s\b|"
                        r"\bcastrol\b|\bmotul\b|\bmobil\b|\bshell\b|\btotal\b|\brepsol\b|\bnorauto\b|\bfeu vert\b|"
                        r"\bmidas\b|\bbosch car service\b|outra oficina|noutra oficina|\bconcession[áa]ri|outra m[áa]quina",
                        re.I)
_SMART = re.compile(r"\bsmart\b|\bfortwo\b|\bforfour\b|\broadster\b(?=.*smart)", re.I)
INFO_AFTER_NUMBER = ("Obrigado, {nome}! Para confirmarmos, fale connosco no WhatsApp " + NUMBER + ".",)
# ------------------------------------------------------------------ interesse para mais tarde (decisão do David, 15/12/2026)
# Quem diz «não é para já», «quando for…», «até breve», «para o ano» ou deixa a matrícula/modelo: leva-se para
# mensagem privada e pergunta-se se quer saber JÁ o preço e deixar a marcação feita para GARANTIR a data e a hora
# que lhe dão mais jeito (escassez verdadeira). Interessados, nunca interesseiros: uma proposta, sem insistir.
# O preço e a marcação ficam com o WhatsApp/AURON (a IA nunca dá preços).
_PLATE = re.compile(r"(?<![\w-])(?:[A-Z]{2}[- ]?\d{2}[- ]?[A-Z]{2}|\d{2}[- ]?[A-Z]{2}[- ]?\d{2}|\d{2}[- ]?\d{2}[- ]?[A-Z]{2}|"
                    r"[A-Z]{2}[- ]?\d{2}[- ]?\d{2})(?![\w-])")
_LATER = re.compile(r"n[ãa]o [ée] (para )?j[áa]|ainda n[ãa]o (preciso|[ée] (a|altura))|quando (for|precisar|chegar|"
                    r"tiver de|tiver que|me tocar)|guardar o (vosso |seu )?(contacto|n[úu]mero)|vou guardar|"
                    r"(para|no) (o )?(pr[óo]ximo )?ano|pr[óo]xima revis[ãa]o|at[ée] breve|vou marcar|vou passar|"
                    r"entrarei em contacto|entro em contacto|depois (eu )?(contacto|ligo|falo)|mais para a frente|"
                    r"daqui a (uns|alguns|um|dois|tr[êe]s)|na altura (certa|da revis[ãa]o)|espero (essa|esta) (oferta|campanha)",
                    re.I)
_MODEL_YEAR = re.compile(r"\b(classe [a-z]|cla|cls|glc|gle|gla|glb|gls|[abcegs] ?\d{3}d?|e\d{3}|c\d{3}|amg|"
                         r"sprinter|vito|viano)\b[^\n]{0,25}\b(19|20)\d{2}\b", re.I)


def is_future_interest(text: str) -> bool:
    """Interesse para mais tarde ou pedido sem pergunta: matrícula, modelo+ano ou «não é para já», «até breve»…"""
    t = text or ""
    return bool(_LATER.search(t) or _PLATE.search(t.upper()) or _MODEL_YEAR.search(t))


LEAD_PUBLIC = ("Obrigado, {nome}! Enviámos-lhe mensagem privada 🙂",
               "{nome}, obrigado pelo contacto! Enviámos-lhe mensagem privada 🙂",
               "Obrigado pela confiança, {nome}! Já lhe enviámos mensagem privada 🙂")
# sem mensagem privada possível (Instagram, mais de 7 dias, limite do dia): a mesma proposta em público, com o número
LEAD_PUBLIC_BODY = ("Quando quiser, dizemos-lhe já o preço da revisão e pode deixar a marcação feita para garantir a "
                    "data e a hora que lhe dão mais jeito.")
LEAD_PRIVATE = ("Obrigado pelo interesse 🙂 Quer saber já o preço da revisão? Basta enviar-nos a matrícula. E, se "
                "preferir, pode deixar já a marcação feita para a altura em que precisar, para garantir a data e a hora "
                "que lhe dão mais jeito.")
LEAD_PRIVATE_PLATE = ("Obrigado pelo contacto 🙂 Quer que lhe digamos já o preço da revisão? E, se preferir, pode "
                      "deixar já a marcação feita, para garantir a data e a hora que lhe dão mais jeito.")


def lead_private_text(acc: Account, author: str, text: str, mode: str = "novo") -> str:
    from . import poucos_canais as pc
    name = pc.honorific(acc, pc.customer_name(author))
    who = f"Olá {name}!" if name else "Olá!"
    if mode == "volta":
        who = f"Olá {name}, que bom voltar a falar consigo!" if name else "Olá, que bom voltar a falar consigo!"
    body = LEAD_PRIVATE_PLATE if _PLATE.search((text or "").upper()) else LEAD_PRIVATE
    return f"{who} {body}\n{pc.wa_line(acc)}\n{pc.signature(acc)}"


SECOND_HEADS = ("Olá {nome}!", "{nome}, sobre esta pergunta:", "De novo olá, {nome}!")
SECOND_WA = ("WhatsApp {numero} 👉 {link}", "Fale connosco no WhatsApp {numero} 👉 {link}")

_OTHER_BRANDS = ("bmw", "audi", "volkswagen", "vw", "renault", "peugeot", "citroën", "citroen", "seat", "toyota",
                 "opel", "ford", "fiat", "nissan", "kia", "hyundai", "volvo", "porsche", "skoda", "škoda", "tesla", "mini",
                 "dacia", "honda", "mazda", "jeep", "land rover", "range rover", "lexus", "alfa romeo", "mitsubishi",
                 "suzuki", "jaguar", "cupra", "chevrolet", "dodge", "iveco", "scania", "daf", "subaru", "lancia",
                 "chrysler", "saab", "rover", "infiniti", "maserati", "ferrari", "lamborghini", "bentley", "byd", "mg",
                 "polestar", "ssangyong", "isuzu", "abarth")
# outras marcas (nada de Mercedes-Benz, AMG nem Smart): só pública curta e educada, SEM contacto (decisão do David,
# 02/12/2026): nunca «não fazemos»/«não trabalhamos com»
SPECIALIZED = ("Olá {nome}! A Carretos é especializada em Mercedes-Benz, AMG e Smart 🙂",
               "Obrigado pelo comentário, {nome}! A Carretos é especializada em Mercedes-Benz, AMG e Smart 🙂",
               "{nome}, a Carretos é especializada em Mercedes-Benz, AMG e Smart 🙂")
SPECIALIZED_AURON = ("Obrigado pelo comentário, {nome}! 🙂", "Olá {nome}! Obrigado pela mensagem 🙂")
_INTEREST_RE = re.compile(r"\bpreciso\b|\bgostaria\b|\bqueria\b|\bquero\b|\binteress|\bmarcar\b|\bme ajud|\bajuda\b|"
                          r"\bliguem\b|\bcontact", re.I)
_QUESTION_RE = re.compile(r"\?|\bquanto\b|\bpre[çc]o|\bcusta|or[çc]amento|\bmarca[rç]|\bmarcação|\bfazem\b|\bfaz\b|"
                          r"\bt[êe]m\b|\bintervalo|de quantos em quantos|com quantos|\bavaria|\bdiagn[óo]stic|"
                          r"\bhor[áa]rio|\bonde ficam|\bmorada|\bconseguem|\bpodem\b|\bposso\b|\bgostava de saber|"
                          r"\bqueria saber|\binformações|\binfo\b", re.I)


# ------------------------------------------------------------------ peças
def ig_private_enabled() -> bool:
    """Instagram: Private Replies só quando a Meta aprovar instagram_manage_messages (⚙ POUCOS_CANAIS_IG_PRIVADAS)."""
    return (os.environ.get("POUCOS_CANAIS_IG_PRIVADAS", "") or "").strip().lower() in ("sim", "1", "true", "yes", "on")


def private_possible(acc: Account, age_days: float = 0, private_setting: bool = True) -> tuple[bool, str]:
    """(pode enviar mensagem privada a partir deste comentário?, porquê não)."""
    if acc.platform == "facebook_page":
        pass
    elif acc.platform == "instagram":
        if not ig_private_enabled():
            return False, "Instagram: as mensagens privadas a partir de comentários esperam pela aprovação da Meta " \
                          "(instagram_manage_messages)"
    else:
        name = {"linkedin_org": "LinkedIn", "youtube": "YouTube", "tiktok": "TikTok"}.get(acc.platform, acc.platform)
        return False, f"{name}: não há mensagens privadas a partir de comentários"
    if not private_setting:
        return False, "mensagens privadas desligadas nesta conta (Mensagens → conta)"
    if age_days > PRIVATE_MAX_DAYS:
        return False, f"o comentário tem mais de {PRIVATE_MAX_DAYS} dias (a Meta só deixa até 7 dias)"
    return True, ""


def public_name(acc: Account, author: str) -> tuple[str, str]:
    """(prefixo @, primeiro nome) para a resposta pública: Instagram/TikTok/YouTube com @ → «@x»; Facebook/YouTube → o
    primeiro nome; LinkedIn → o primeiro nome quando se sabe (a API nem sempre o dá)."""
    a = (author or "").strip()
    if not a:
        return "", ""
    if acc.platform in ("instagram", "tiktok") or (acc.platform == "youtube" and a.startswith("@")):
        handle = a.lstrip("@").split()[0] if a.lstrip("@") else ""
        return (f"@{handle}" if handle else ""), ""
    from .inbox import first_name
    from .poucos_canais import honorific
    return "", honorific(acc, first_name(a))


def _fill(template: str, name: str) -> str:
    if name:
        t = template.replace("{nome}", name)
    else:
        t = template.replace(", {nome}", "").replace(" {nome}", "").replace("{nome}, ", "").replace("{nome}", "")
    t = t.strip()
    return t[:1].upper() + t[1:]


def _norm(s: str) -> str:
    return re.sub(r"\W+", " ", (s or "").lower()).strip()


def _pick(options, name: str, at: str, avoid=(), rnd=None, linkedin: bool = False) -> str:
    """Escolhe uma das formas (variar), evitando as já usadas nesta publicação; com @ à frente no Instagram; no
    LinkedIn começa sempre por «Olá <nome>!»."""
    rnd = rnd or random

    def make(o):
        if linkedin:
            body = re.sub(r"^Olá!\s*", "", _fill(o, ""))
            return f"Olá {name}! {body}" if name else f"Olá! {body}"
        return _fill(o, name)
    choices = [o for o in options if _norm(make(o)) not in {_norm(a) for a in avoid}] or list(options)
    text = make(rnd.choice(choices))
    if at:
        text = re.sub(r"^Olá!\s*", "", text)
        text = f"{at} {text[:1].upper() + text[1:]}"
    return text


def clean_public(text: str) -> str:
    """Tira de um texto público links, números de telefone e frases com palavras proibidas (ponto 1)."""
    if not text:
        return ""
    t = re.sub(r"\(?\s*diga que vem do [^).]*\)?", "", text, flags=re.I)
    t = _LINK.sub("", t)
    t = _PHONE.sub("", t)
    parts = re.split(r"(?<=[.!?…])\s+", t.strip())
    keep = [p for p in parts if re.search(r"[^\W\d_]", p) and not FORBIDDEN.search(p)]
    out = " ".join(keep)
    out = re.sub(r"\s+([.,!?])", r"\1", out)
    out = re.sub(r"[:\-–—]\s*$", "", out.strip()).strip()
    return re.sub(r"\s{2,}", " ", out)


# comparações com a concorrência: continuam para aprovação (decisão do David, 02/12/2026)
_COMPARISON = re.compile(r"\bmelhor\b|\bpior\b|mais barat|mais car[oa]|do que|que voc[êe]s|comparad|em vez de|"
                         r"prefiro|preferi|lá é|l[áa] fazem|cobram", re.I)
_SAFE_CATS = {"elogio", "emoji_positivo", "emoji_ambiguo", "neutro", "pergunta_simples", "duvida_tecnica",
              "politica_pergunta", "incerto", "elogio_equipa"}


def looks_complaint(text: str) -> bool:
    from .poucos_canais import looks_like_complaint
    return bool(looks_like_complaint(text or ""))


def adjust_for_auto(res: dict, p: dict, text: str) -> None:
    """Respostas FIXAS e seguras (agradecimento neutro, «Fazemos também Smart», «especializada em…», continuação) saem
    sozinhas no modo «Responder sozinho ao simples»: a dúvida da IA não as trava. Continuam a pedir aprovação:
    reclamações, críticas, insultos, temas sensíveis e comparações com a concorrência."""
    from .poucos_canais import looks_like_complaint
    if not p.get("fixed") or not p.get("public"):
        return
    cat = res.get("categoria") or "incerto"
    if cat not in _SAFE_CATS or res.get("alert") or looks_like_complaint(text):
        return
    if COMPETITOR.search(text or "") and _COMPARISON.search(text or ""):
        return
    res["categoria"] = "neutro" if cat in ("incerto", "pergunta_simples", "duvida_tecnica", "politica_pergunta") else cat
    res["confianca"] = "alta"
    res["resposta_fixa"] = True


def pc_brand(acc: Account) -> str:
    from .poucos_canais import brand
    return brand(acc)


def public_ok(text: str) -> bool:
    return not (text and (FORBIDDEN.search(text) or _LINK.search(text)))


def answer_from(acc: Account, reply: str, author: str = "") -> str:
    """A resposta da IA sem saudação, sem @/nome, sem links/números, sem frases proibidas e sem «WhatsApp»."""
    from .inbox import _GREETING
    t = (reply or "").strip()
    a = (author or "").strip().lstrip("@")
    if a:
        t = re.sub(rf"^\s*@{re.escape(a)}\b[\s,:]*", "", t, flags=re.I)
    t = re.sub(r"^\s*@\S+\s*", "", t)
    t = _GREETING.sub("", t, count=1)
    t = clean_public(t)
    parts = [p for p in re.split(r"(?<=[.!?…])\s+", t) if p.strip() and "whatsapp" not in p.lower()]
    t = " ".join(parts).strip()
    return t[:1].upper() + t[1:]


def is_smart(text: str) -> bool:
    return bool(_SMART.search(text or ""))


def other_brand(text: str, ai_value: str = "") -> str:
    """Marca de carro que não é Mercedes-Benz nem Smart (ex.: BMW), dita pela IA ou encontrada no texto."""
    v = (ai_value or "").strip()
    low = f" {(text or '').lower()} "
    if "mercedes" in low or "classe " in low or re.search(r"\bamg\b|\bmerc\b|\bbenz\b", low) or is_smart(low):
        return ""
    if v and not re.search(r"mercedes|\bamg\b|\bbenz\b", v, re.I) and not is_smart(v):
        return v
    for b in _OTHER_BRANDS:
        if re.search(rf"(?<![\w-]){re.escape(b)}(?![\w-])", low):
            return b.upper() if len(b) <= 3 else b.title()
    return ""


def looks_like_question(text: str) -> bool:
    """Há no texto um «?», uma palavra de pergunta ou de interesse? (sem isto nunca é pergunta, diga a IA o que disser)"""
    return bool(_QUESTION_RE.search(text or "") or _INTEREST_RE.search(text or ""))


def is_question(res: dict, text: str) -> bool:
    cat = res.get("categoria") or ""
    if "pergunta" in res and isinstance(res.get("pergunta"), bool):
        # «Na próxima revisão do Smart 453 vamos experimentar essa máquina» não é pergunta: a IA às vezes diz que sim
        return res["pergunta"] and cat not in ("spam", "candidatura", "parceria") and looks_like_question(text)
    if cat in QUESTION_CATS:
        return True
    return cat in ("incerto", "") and bool(_QUESTION_RE.search(text or ""))


# ------------------------------------------------------------------ mensagem privada
def private_text(acc: Account, author: str, answer: str, nth: int, mode: str = "novo", rnd=None) -> str:
    """nth = n.º desta privada à pessoa hoje (1 = a primeira: com boas-vindas; seguintes: mais curtas)."""
    from . import poucos_canais as pc
    rnd = rnd or random
    name = pc.honorific(acc, pc.customer_name(author))
    line = answer.strip() or "Obrigado pela sua pergunta 🙂"
    if nth <= 1:
        head = pc.greeting(acc, name, mode)
        return f"{head} {line}\n{pc.wa_line(acc)}\n{pc.signature(acc)}"
    head = _fill(rnd.choice(SECOND_HEADS), name) if name else "Olá!"
    wa = rnd.choice(SECOND_WA).replace("{numero}", NUMBER).replace("{link}", pc.whatsapp_link(acc))
    return f"{head} {line}\n{wa}\n{pc.signature(acc)}"


def _safe_line(line: str) -> str:
    """A frase que vai na privada: sem €, links, números, desculpas nem promessas (como nas mensagens privadas)."""
    from . import poucos_canais as pc
    if not line:
        return ""
    if pc._bad_line(line) or pc.PROMISES.search(line):
        return ""
    return line


# ------------------------------------------------------------------ plano
def plan(acc: Account, res: dict, **kw) -> dict:
    """O que sai para um comentário (ver _plan), com as palavras certas (as peças: Mercedes e de qualidade equivalente à original; «ou»)."""
    from .poucos_canais import fix_wording
    out = _plan(acc, res, **kw)
    for k in ("public", "private", "fallback"):
        out[k] = fix_wording(out.get(k) or "")
    return out


def _plan(acc: Account, res: dict, *, text: str, author: str = "", private_today: int = 0, continuation: bool = False,
         thread_private: bool = False, thread_number: bool = False, age_days: float = 0, private_setting: bool = True,
         avoid=(), mode: str = "novo", rnd=None) -> dict:
    """O que sai para um comentário: {public, private, private_why, kind, limit_hit, fallback, other_brand}.
    kind: pergunta_privada | pergunta_numero | limite | agradecimento | continuacao | sensivel | sem_resposta."""
    cat = res.get("categoria") or "incerto"
    at, name = public_name(acc, author)
    li = acc.platform.startswith("linkedin")
    out = {"public": "", "private": "", "private_why": "", "kind": "sem_resposta", "limit_hit": False, "fallback": "",
           "other_brand": other_brand(text, res.get("outra_marca") or "")}
    if res.get("intent") == "spam" or cat == "spam" or not (res.get("reply") or "").strip():
        out["private_why"] = "sem resposta"
        return out
    if res.get("intent") in ("candidatura", "parceria"):
        out.update(public=clean_public(res["reply"]) or res["reply"], kind=res["intent"],
                   private_why="candidatura/parceria: resposta fixa, sem mensagem privada")
        return out
    answer = answer_from(acc, res.get("reply") or "", author)
    brand_other = out["other_brand"]
    question = is_question(res, text)
    if brand_other and cat not in SENSITIVE_CATS:
        # outra marca, com ou sem pergunta, em todas as redes: só pública curta, sem privada nem contacto
        opts = SPECIALIZED_AURON if pc_brand(acc) == "AURON" else SPECIALIZED
        out.update(fixed=True, kind="outra_marca", public=_pick(opts, name, at, avoid, rnd, li),
                   private_why=f"outra marca ({brand_other}): só resposta pública, sem mensagem privada nem contacto")
        return out
    if cat not in SENSITIVE_CATS and not li and not is_smart(text) and is_future_interest(text) \
            and not looks_complaint(text):
        can, why = private_possible(acc, age_days, private_setting)
        public_number = _join_public(at, name, LEAD_PUBLIC_BODY, number=True)
        if can and private_today < MAX_PRIVATE_PER_DAY:
            out.update(fixed=True, kind="interesse", public=_pick(LEAD_PUBLIC, name, at, avoid, rnd, li),
                       private=lead_private_text(acc, author, text, mode), fallback=public_number,
                       private_why="interesse para mais tarde/matrícula: proposta em privado (preço já e marcação "
                                   "para garantir a data)")
        else:
            out.update(fixed=True, kind="interesse", public=public_number,
                       private_why=f"interesse para mais tarde: proposta em público com o número ({why or 'limite do dia'})")
        return out
    if cat in SENSITIVE_CATS:
        body = answer or "Lamentamos a situação."
        out.update(kind="sensivel", public=_join_public(at, name, body, number=True, linkedin=li),
                   private_why="reclamação/tema sensível: vai para aprovação, sem mensagem privada")
        return out
    if not question:
        if continuation and thread_private:
            out.update(fixed=True, kind="continuacao", public=_pick(PUBLIC_LIMIT[1:], name, at, avoid, rnd, li),
                       private_why="continuação no mesmo fio, só informação: já houve mensagem privada")
        elif continuation and thread_number:
            out.update(fixed=True, kind="continuacao", public=_pick(INFO_AFTER_NUMBER, name, at, avoid, rnd, li),
                       private_why="continuação no mesmo fio, só informação")
        elif is_smart(text) and not brand_other:
            # AURON: nunca os factos da Carretos («fazemos Smart») — só agradecimento
            opts = SPECIALIZED_AURON if pc_brand(acc) == "AURON" else SMART_THANKS
            out.update(fixed=True, kind="agradecimento", public=_pick(opts, name, at, avoid, rnd, li),
                       private_why="comentário sem pergunta sobre Smart: agradecimento (fazemos Smart)")
        elif cat in QUESTION_CATS or brand_other or cat in ("incerto",) or res.get("concorrencia") is True \
                or COMPETITOR.search(text or ""):
            out.update(fixed=True, kind="agradecimento", public=_pick(THANKS, name, at, avoid, rnd, li),
                       private_why="comentário sem pergunta: só agradecimento neutro")
        else:
            body = clean_public(answer_from(acc, res.get("reply") or "", author))
            if not body or (PRAISE.search(body) and cat not in ("elogio", "elogio_equipa", "emoji_positivo", "humor")):
                out.update(fixed=True, kind="agradecimento", public=_pick(THANKS, name, at, avoid, rnd, li),
                           private_why="comentário sem pergunta: só agradecimento neutro")
            else:
                out.update(kind="agradecimento", public=_join_public(at, name, body, number=False, linkedin=li),
                           private_why="comentário sem pergunta: só agradecimento")
        return out
    # com pergunta
    can, why = private_possible(acc, age_days, private_setting)
    fallback = _join_public(at, name, answer or "Obrigado pela pergunta!", number=True, linkedin=li)
    out["fallback"] = fallback
    if not can:
        out.update(kind="pergunta_numero", public=fallback, private_why=why)
        return out
    if private_today >= MAX_PRIVATE_PER_DAY:
        out.update(kind="limite", public=_pick(PUBLIC_LIMIT, name, at, avoid, rnd, li), limit_hit=True,
                   private_why=f"já foram {private_today} mensagens privadas a esta pessoa hoje (máximo "
                               f"{MAX_PRIVATE_PER_DAY}): só resposta pública e aviso no Telegram")
        return out
    line = answer if brand_other else _safe_line(answer)
    out.update(kind="pergunta_privada", public=_pick(PUBLIC_PRIVATE, name, at, avoid, rnd, li),
               private=private_text(acc, author, line, private_today + 1, mode, rnd),
               private_why=f"{private_today + 1}.ª mensagem privada a esta pessoa hoje")
    return out


def _join_public(at: str, name: str, body: str, number: bool, linkedin: bool = False) -> str:
    body = clean_public(body).strip()
    if body and body[-1] not in ".!?…🙂":
        body += "."
    head = at or (f"Olá {name}!" if name else "Olá!" if linkedin else "")
    text = " ".join(x for x in (head, body, NUMBER_LINE if number else "") if x)
    return text.strip()


# ------------------------------------------------------------------ registo (base de dados)
def private_count_today(conn, acc_id: str, author_id: str) -> int:
    if not author_id:
        return 0
    day = datetime.now().strftime("%Y-%m-%d")
    return conn.execute("SELECT COUNT(*) FROM private_replies WHERE account_id=? AND author_id=? AND ok=1 AND sent_at>=?",
                        (acc_id, author_id, day)).fetchone()[0]


def had_private_before(conn, acc_id: str, author_id: str) -> bool:
    if not author_id:
        return False
    from . import poucos_canais as pc
    limit = (datetime.now() - timedelta(days=30 * pc.welcome_months())).isoformat(timespec="seconds")
    return bool(conn.execute("SELECT 1 FROM private_replies WHERE account_id=? AND author_id=? AND ok=1 AND sent_at>=?",
                             (acc_id, author_id, limit)).fetchone())


def thread_state(conn, acc_id: str, row) -> tuple[bool, bool, bool]:
    """(continuação no mesmo fio?, já houve privada nesse fio?, já houve resposta com o número?)"""
    parent = row["parent_id"] if "parent_id" in row.keys() else None
    if not parent:
        return False, False, False
    prior = conn.execute("SELECT id, reply FROM inbox WHERE account_id=? AND kind='comment' AND id<? AND status='respondido' "
                         "AND (external_id=? OR parent_id=?) AND (author_id=? OR ?='')",
                         (acc_id, row["id"], parent, parent, row["author_id"] or "", row["author_id"] or "")).fetchall()
    if not prior:
        return False, False, False
    ids = [r["id"] for r in prior]
    priv = conn.execute(f"SELECT 1 FROM private_replies WHERE ok=1 AND inbox_id IN ({','.join('?' * len(ids))})",
                        ids).fetchone()
    number = any(re.sub(r"\D", "", r["reply"] or "").find("211454646") >= 0 for r in prior)
    return True, bool(priv), number


def record_private(conn, acc_id: str, item_id: int, author_id: str, recipient_id: str, text: str, ok: bool,
                   error: str = "") -> None:
    conn.execute("INSERT INTO private_replies (account_id, inbox_id, author_id, recipient_id, text, ok, error, sent_at) "
                 "VALUES (?,?,?,?,?,?,?,?)", (acc_id, item_id, author_id or "", recipient_id or "", text, 1 if ok else 0,
                                             error[:500], datetime.now().isoformat(timespec="seconds")))


def private_recipient_since(conn, acc_id: str, recipient_id: str, since: str) -> str | None:
    """Última privada (Private Reply) enviada a esta pessoa no Messenger desde `since` (para a regra «Poucos canais»)."""
    if not recipient_id:
        return None
    r = conn.execute("SELECT sent_at FROM private_replies WHERE account_id=? AND recipient_id=? AND ok=1 AND sent_at>=? "
                     "ORDER BY id DESC LIMIT 1", (acc_id, recipient_id, since)).fetchone()
    return r["sent_at"] if r else None


def private_texts_to(conn, acc_id: str, recipient_id: str) -> list[str]:
    if not recipient_id:
        return []
    return [r["text"] for r in conn.execute("SELECT text FROM private_replies WHERE account_id=? AND recipient_id=? AND ok=1",
                                            (acc_id, recipient_id))]


def age_days(created_at: str) -> float:
    try:
        return (datetime.now() - datetime.fromisoformat(created_at[:19])).total_seconds() / 86400
    except (TypeError, ValueError):
        return 0.0


def plan_for_row(conn, acc: Account, row, res: dict, avoid=()) -> dict:
    from .inbox import account_settings
    author_id = row["author_id"] or ""
    cont, tpriv, tnum = thread_state(conn, acc.id, row)
    n = private_count_today(conn, acc.id, author_id)
    mode = "volta" if had_private_before(conn, acc.id, author_id) else "novo"
    p = plan(acc, res, text=row["text"] or "", author=row["author"] or "", private_today=n, continuation=cont,
             thread_private=tpriv, thread_number=tnum, age_days=age_days(row["created_at"] or ""),
             private_setting=bool(account_settings(acc.id).get("private", True)), avoid=avoid, mode=mode)
    p["continuation"] = cont
    return p
