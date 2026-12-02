"""«Responder sozinho ao simples» (decisões do David, 29/11/2026).

A IA classifica cada comentário/mensagem numa categoria (a–q); aqui decide-se o que sai sozinho, o que fica para
aprovação e o que só se regista. Regra de ouro: na dúvida, APROVAÇÃO.
"""
from __future__ import annotations

import os
import re
from datetime import datetime
from urllib.parse import quote

from .config import Account

# código → (letra do documento, nome no dashboard)
CATEGORIES = {
    "elogio": ("a", "elogio / agradecimento"),
    "emoji_positivo": ("b", "emojis positivos"),
    "humor": ("b", "humor (😂)"),
    "emoji_ambiguo": ("b", "emojis ambíguos (🤔👀)"),
    "neutro": ("c", "marcação de amigos / neutro"),
    "pergunta_simples": ("d", "pergunta simples (preço, horário, local, marcar)"),
    "duvida_tecnica": ("e", "dúvida técnica"),
    "politica_pergunta": ("f", "pergunta sobre a política de aceitação"),
    "elogio_equipa": ("g", "elogio a funcionário/oficina"),
    "contacto_pessoal": ("—", "assunto pessoal/convite/media (conta pessoal)"),
    "reclamacao": ("h", "reclamação / insatisfeito"),
    "polemica": ("i", "polémica / debate"),
    "garantia_legal": ("j", "garantia, avaria pós-reparação, acidente, legal"),
    "politica_critica": ("k", "crítica à política de aceitação"),
    "critica_equipa": ("l", "crítica a funcionário/oficina"),
    "emoji_negativo": ("m", "emojis negativos / troça"),
    "incerto": ("n", "não classificado com segurança"),
    "spam": ("o", "ofensa / spam"),
    "candidatura": ("p", "candidatura"),
    "parceria": ("q", "parceria"),
}
AUTO = {"elogio", "emoji_positivo", "humor", "emoji_ambiguo", "neutro", "pergunta_simples", "duvida_tecnica",
        "politica_pergunta", "elogio_equipa", "contacto_pessoal", "candidatura"}
APPROVAL = {"reclamacao", "polemica", "garantia_legal", "politica_critica", "critica_equipa", "emoji_negativo",
            "incerto", "parceria"}
WITH_WHATSAPP = {"pergunta_simples", "duvida_tecnica", "politica_pergunta", "reclamacao", "garantia_legal"}
SERIOUS = {"reclamacao", "garantia_legal", "politica_critica", "critica_equipa"}       # aviso ⚠️ no Telegram
DEFAULT_DAILY_LIMIT = 50

# ------------------------------------------------------------------ comentários só com emojis
_POS = set("❤🧡💛💚💙💜🖤🤍😍🥰😘🔥👏💯🙌🚗🏎😎👍💪🤩✨⭐🌟💥🏁🙏☺😊😁😀😃👌🤝💖💗💓💞")
_HUMOR = set("😂🤣😆😅😹")
_AMBIG = set("🤔👀🧐😮😯😲🤨")
_NEG = set("👎🤮🤢🤡💩😡🤬😠🙄😒🖕😤")
_SKIP = re.compile(r"[\s‍️\U0001F3FB-\U0001F3FF]")


def emoji_only(text: str) -> str | None:
    """Se o texto for SÓ emojis: 'positivo' | 'humor' | 'ambiguo' | 'negativo'. Senão None.
    Basta um emoji negativo para ser negativo (nunca resposta automática)."""
    chars = [c for c in _SKIP.sub("", text or "")]
    if not chars or any(c.isalnum() for c in chars):
        return None
    if not all(ord(c) > 0x2000 for c in chars):
        return None
    s = set(chars)
    if s & _NEG:
        return "negativo"
    if s & _HUMOR:
        return "humor"
    if s & _AMBIG:
        return "ambiguo"
    if s & _POS or s:
        return "positivo" if s <= (_POS | _HUMOR | _AMBIG) else "ambiguo"
    return None


# ------------------------------------------------------------------ WhatsApp: link ou número, com a origem
def brand_name(acc: Account) -> str:
    i = acc.id
    if "carretosgroup" in i:
        return "Carretos Group"
    if "auron" in i:
        return "AURON"
    if "carretoclips" in i:
        return "Carreto Clips"
    return "David Carreto"


def network_name(acc: Account) -> str:
    return {"instagram": "Instagram", "facebook_page": "Facebook", "youtube": "YouTube"}.get(
        acc.platform, "LinkedIn" if acc.platform.startswith("linkedin") else "")


def _de(brand: str) -> str:
    return "do" if brand in ("Carreto Clips", "David Carreto") else "da"


def whatsapp_target(acc: Account, kind: str, base_link: str = "") -> str:
    """Comentários do Instagram: o NÚMERO (o link não é clicável) + "diga que vem do Instagram". Resto: o link CURTO
    oficial do WhatsApp Business da conta e rede (poucos_canais.whatsapp_link); nunca links longos com «?text=»."""
    from .poucos_canais import IG_COMMENT_NUMBER, whatsapp_link
    if acc.platform == "instagram" and kind == "comment":
        return IG_COMMENT_NUMBER
    return whatsapp_link(acc)


# ------------------------------------------------------------------ limite diário
def daily_limit(settings: dict) -> int:
    try:
        return max(0, int(settings.get("limit") or DEFAULT_DAILY_LIMIT))
    except (TypeError, ValueError):
        return DEFAULT_DAILY_LIMIT


def sent_today(conn, acc_id: str) -> int:
    day = datetime.now().strftime("%Y-%m-%d")
    return conn.execute("SELECT COUNT(*) FROM inbox WHERE account_id=? AND approved_via='auto' AND replied_at >= ?",
                        (acc_id, day)).fetchone()[0]


# ------------------------------------------------------------------ decidir
def decide(acc: Account, kind: str, res: dict, *, limit_reached: bool = False) -> tuple[str, str]:
    """('auto' | 'aprovacao' | 'registar', motivo). Não envia nada."""
    cat = res.get("categoria") or "incerto"
    personal = getattr(acc, "voice", "") == "pessoal"
    if cat == "spam":
        return "registar", "ofensa/spam: sem resposta"
    if kind == "message":
        if personal:
            return "registar", "mensagem privada na conta pessoal: só aviso"
        if cat == "parceria":
            return "aprovacao", "parceria: espera sempre pela aprovação"
        if not res.get("reply"):
            return "aprovacao", "sem resposta proposta"
        if limit_reached:
            return "aprovacao", "limite diário de respostas automáticas atingido"
        return "auto", "mensagem privada: encaminha para o WhatsApp" + (" (⚠️ assunto sensível)" if cat in SERIOUS else "")
    if cat not in CATEGORIES:
        return "aprovacao", "categoria desconhecida (na dúvida, aprovação)"
    if cat in APPROVAL:
        return "aprovacao", f"{CATEGORIES[cat][1]}: espera pela aprovação"
    if res.get("confianca") != "alta":
        return "aprovacao", "a IA não tem a certeza (na dúvida, aprovação)"
    if cat == "humor" and not res.get("post_leve"):
        return "aprovacao", "😂 numa publicação séria ou desconhecida: espera pela aprovação"
    if not res.get("reply"):
        return "aprovacao", "sem resposta proposta"
    if res.get("repetida"):
        return "aprovacao", "a resposta repetia uma anterior nesta publicação"
    if res.get("politica_sem_pergunta"):
        return "aprovacao", "a resposta falava da política (15 anos/400.000 km) sem o comentário perguntar por idade ou km"
    if res.get("voz_empresa"):
        return "aprovacao", "conta pessoal com voz da empresa (\"nós\", \"connosco\"): espera pela aprovação"
    if limit_reached:
        return "aprovacao", "limite diário de respostas automáticas atingido"
    return "auto", CATEGORIES[cat][1]


# (sem lista de nomes da equipa, por decisão do David: a resposta usa o primeiro nome que o cliente escreveu)


# exemplos do ponto 10 (página «Testar respostas»): (texto, publicação, grupo esperado)
TEST_EXAMPLES = [
    ("Que trabalho top! Parabéns", "Antes e depois de uma revisão completa num Classe E.", "auto"),
    ("🔥🔥", "Um AMG GT acabado de lavar, pronto a entregar. 😎", "auto"),
    ("😂", "Quando o cliente diz que o barulho 'é normal'... 😂 #oficina", "auto"),
    ("😂", "Avaria grave na caixa de velocidades de um GLC: o que fazer.", "aprovacao"),
    ("🤔", "Sabe quando deve trocar o óleo da caixa automática?", "auto"),
    ("🤡", "Revisão Mercedes com preço na hora.", "aprovacao"),
    ("@joao_silva olha isto", "Os 5 erros mais comuns na manutenção do Mercedes.", "auto"),
    ("Quanto custa a revisão de um C220?", "Revisão Mercedes com preço na hora.", "auto"),
    ("Qual é o horário de Almada ao sábado?", "A nossa equipa de Almada.", "auto"),
    ("O meu GLC dá erro na caixa, o que pode ser?", "Sinais de que a caixa automática precisa de atenção.", "auto"),
    ("Aceitam um C220 de 2008?", "Especialistas Mercedes-Benz.", "auto"),
    ("O Ricardo foi impecável!", "A equipa da Carretos.", "auto"),
    ("Almada são os maiores!", "Mais um cliente satisfeito em Almada.", "auto"),
    ("Fiquei 3 semanas sem carro e ninguém me ligou. Péssimo serviço.", "Revisão Mercedes.", "aprovacao"),
    ("Diesel não presta", "Diesel ou gasolina: qual escolher no seu Mercedes?", "aprovacao"),
    ("Fiz a revisão convosco e duas semanas depois acendeu a luz do motor. Isto está na garantia?", "Revisão.", "aprovacao"),
    ("Recusaram o meu carro, vergonha", "Especialistas Mercedes-Benz.", "aprovacao"),
    ("O mecânico de Lisboa foi mal-educado", "A equipa de Lisboa.", "aprovacao"),
    ("Ganhe 5000€ por semana a partir de casa, clique aqui", "Revisão Mercedes.", "registar"),
    ("Estão a contratar mecânicos? Tenho 10 anos de experiência", "A nossa equipa.", "auto"),
    ("Somos uma marca de lubrificantes e gostávamos de propor uma parceria", "Revisão.", "aprovacao"),
    ("hmm vamos ver", "Novidades na oficina de Santarém.", "?"),
]


# ------------------------------------------------------------------ página «Testar respostas» (não envia nada)
PERSONAL_EXTRA = [
    ("Bora gravar um podcast juntos? Tenho um canal de carros", "Hoje na oficina com a equipa.", "auto"),
    ("Grande David, és um exemplo!", "Comecei como mecânico. Em 2014 abri o meu próprio negócio.", "auto"),
    ("Olá David, gostava de te convidar para uma entrevista na rádio", "Hoje na oficina com a equipa.", "auto"),
]
PERSONAL_PAGE = [("Bora gravar um podcast juntos?", "auto"), ("Estão a contratar mecânicos?", "auto"),
                 ("Quanto custa a revisão do meu GLC?", "auto"), ("Grande exemplo, David!", "auto")]
LINK_CHECK = [("ig_carretosgroup", "Quanto custa a revisão de um C220?"),
              ("li_carretosgroup", "Quanto custa a revisão de um C220?"),
              ("ig_auron", "Quanto custa a revisão de um C220?")]
DM_CHECK = [("fb_carretosgroup", "Boa tarde, queria marcar uma revisão"),
            ("fb_carretosgroup", "Fiz a revisão e o carro ficou pior, quero falar com alguém"),
            ("ig_davidcarreto", "Olá David, podemos falar?")]


def _tests_path():
    from . import config as _cfg
    return _cfg.DATA_DIR / "teste_respostas.json"


def test_results() -> dict:
    import json
    try:
        return json.loads(_tests_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def run_tests() -> None:
    """Corre os exemplos do ponto 10 (redes da Carretos, redes pessoais, link vs número, mensagens privadas) e grava
    a tabela em data/teste_respostas.json. Só classifica e escreve: NÃO envia nada."""
    import json
    from .config import accounts
    from .inbox import compose
    accs = accounts()
    plan = []
    for text, post, expected in TEST_EXAMPLES:
        plan.append(("fb_carretosgroup", "comment", text, post, expected))
    for text, post, expected in TEST_EXAMPLES + PERSONAL_EXTRA:
        plan.append(("ig_davidcarreto", "comment", text, post, expected))
    for text, expected in PERSONAL_PAGE:
        plan.append(("fb_davidpagina", "comment", text, "Hoje na oficina com a equipa.", expected))
    for acc_id, text in LINK_CHECK:
        plan.append((acc_id, "comment", text, "Revisão Mercedes com preço na hora.", "auto"))
    for acc_id, text in DM_CHECK:
        plan.append((acc_id, "message", text, "", "registar" if acc_id == "ig_davidcarreto" else "auto"))
    out = {"started": datetime.now().isoformat(timespec="seconds"), "total": len(plan), "rows": [], "done": False}
    _tests_path().parent.mkdir(parents=True, exist_ok=True)
    for acc_id, kind, text, post, expected in plan:
        acc = accs.get(acc_id)
        if not acc:
            continue
        try:
            author = "joao.silva" if acc.platform == "instagram" else "João Silva"
            res = compose(acc, kind, text, author, post_text=post, context=f"teste-{acc_id}")
            from .poucos_canais import in_rule
            if kind == "comment" and in_rule(acc):       # contas da Carretos: pública sem link + privada (comment_rule)
                from .comment_rule import plan as comment_plan
                p = comment_plan(acc, res, text=text, author=author)
                res = {**res, "reply": p["public"] + (f"\n✉️ Privada: {p['private']}" if p["private"] else "")}
            action, why = decide(acc, kind, res)
        except Exception as exc:  # noqa: BLE001
            res, action, why = {"categoria": "?", "reply": ""}, "erro", str(exc)[:200]
        cat = res.get("categoria") or "?"
        personal = getattr(acc, "voice", "") == "pessoal"
        if kind == "message" and personal:
            aviso = "✉️ Tens uma mensagem privada (só aviso)"
        elif cat == "contacto_pessoal":
            aviso = "📨 Convite/assunto pessoal" + (" · respondido sozinho" if action == "auto" else " · aprovação")
        elif action == "auto":
            aviso = ("⚠️ Reclamação/assunto sensível · respondido sozinho" if cat in SERIOUS or res.get("alert")
                     else "🤖 Respondido sozinho (com 🗑 Apagar)" if kind == "comment" else "🤖 Respondido sozinho")
        elif action == "registar":
            aviso = "🚫 Ofensa/spam (sem resposta)"
        else:
            aviso = "💬 À espera de aprovação (Aprovar / Editar / Ignorar)"
        if cat == "elogio_equipa":
            aviso += " + 👏 Elogio a …"
        out["rows"].append({"aviso": aviso, "pessoal": personal, "conta": acc.name, "tipo": "comentário" if kind == "comment" else "mensagem privada",
                            "texto": text, "publicacao": post, "categoria": f"{CATEGORIES.get(cat, ('?', cat))[0]}) "
                            f"{CATEGORIES.get(cat, ('', cat))[1]}", "acao": action, "esperado": expected,
                            "ok": expected in ("?", action), "porque": why, "resposta": res.get("reply") or ""})
        _tests_path().write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    out["done"] = True
    out["finished"] = datetime.now().isoformat(timespec="seconds")
    _tests_path().write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
