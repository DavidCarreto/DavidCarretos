"""Regra «POUCOS CANAIS» da Carretos (decisão do David, 01/12/2026).

Contas da Carretos Group, AURON e Carreto Clips:
- 1.ª mensagem privada de cada conversa → resposta FIXA que encaminha para o WhatsApp 211 45 46 46, sem IA e
  sem aprovação. No Messenger envia o Studio; no Instagram já responde a Meta (regra automática do Business Suite), por
  isso o Studio não envia nada (não duplicar). Tudo o que chega DEPOIS da 1.ª mensagem → só aviso no Telegram.
- Comentários públicos → ver comment_rule (02/12/2026): pública sem link (+ mensagem privada no Facebook) ou com o
  número; sem pergunta, só agradecimento.
As contas pessoais do David NÃO entram nesta regra.

Os textos estão num só sítio, editáveis em ⚙ Configurar (POUCOS_CANAIS_TEXTO, POUCOS_CANAIS_COMENTARIO,
POUCOS_CANAIS_SAUDACAO). O interruptor da regra está em Mensagens → «Poucos canais».
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta
from urllib.parse import quote

from . import config as _cfg
from .config import Account

WHATSAPP_NUMBER = "351211454646"
# texto aprovado pelo David (01/12/2026; frase do meio mudada a 13/12/2026: sem «na hora, a qualquer hora») ({link} = link do WhatsApp da conta e canal; {marca} = CARRETOS GROUP, AURON
# ou CARRETO CLIPS, para a AURON nunca assinar como Carretos Group)
DEFAULT_TEXT = ("Olá! Obrigado pela mensagem 🙂\n\n"
                "Para tratarmos do seu pedido, fale connosco no WhatsApp 211 45 46 46 👉 {link}\n\n"
                "É por lá que acompanhamos tudo.\n"
                "{marca}")
# versões anteriores do texto aprovado (se o ⚙ tiver guardado uma delas tal e qual, passa ao texto atual)
PREVIOUS_TEXTS = (
    ("Olá! Obrigado pela mensagem 🙂\n\n"
     "Para saber o preço da revisão, pedir orçamento ou marcar, fale connosco no WhatsApp 211 45 46 46. "
     "Tem resposta na hora, a qualquer hora ⚡\n\n"
     "👉 {link}\n\n"
     "É por lá que tratamos e acompanhamos o seu pedido.\n"
     "{marca}"),
)
# Links curtos oficiais do WhatsApp Business (wa.me/message/…), um por conta e canal, criados no WhatsApp Manager com a
# mensagem pré-escrita «Olá! Venho do <Rede> da <Conta>»: o cliente vê um link limpo e o WhatsApp sabe de onde vem.
# Enquanto não estiverem no ⚙, usa-se o link wa.me com a mensagem pré-escrita no próprio endereço.
LINK_ACCOUNTS = ["fb_carretosgroup", "ig_carretosgroup", "tt_carretosgroup", "yt_carretosgroup", "fb_auron", "ig_auron",
                 "fb_carretoclips", "ig_carretoclips", "tt_carretoclips"]
# links curtos oficiais (criados no WhatsApp Manager, 01/12/2026). O ⚙ (WA_LINK_…) pode trocá-los; NUNCA se usam links
# longos com «?text=». Contas sem link próprio (LinkedIn, contas pessoais) → o da Carretos Group · Facebook.
DEFAULT_LINKS = {
    "fb_carretosgroup": "https://wa.me/message/DZWX5EZATYSWF1",
    "ig_carretosgroup": "https://wa.me/message/X6VMXCYAK4XAF1",
    "tt_carretosgroup": "https://wa.me/message/ZCWJ3PUVU2PAN1",
    "yt_carretosgroup": "https://wa.me/message/DQUIMMUGJIDIG1",
    "fb_auron": "https://wa.me/message/NGDIGOBTYOLQC1",
    "ig_auron": "https://wa.me/message/UBJQHBPV3Y4IC1",
    "fb_carretoclips": "https://wa.me/message/SIWCQMV2LKOAN1",
    "ig_carretoclips": "https://wa.me/message/J6DKZLR6QFKCP1",
    "tt_carretoclips": "https://wa.me/message/N54DFQ6ITB5ZL1",
}
IG_COMMENT_NUMBER = "211 45 46 46 (diga que vem do Instagram)"
# comentários públicos: nunca link, «assistente» nem «24 horas» (decisão do David, 02/12/2026; ver comment_rule)
DEFAULT_COMMENT = "{nome}, obrigado pelo comentário! Para preço e marcações, fale connosco no WhatsApp 211 45 46 46."
# saudação do Messenger (máx. 160 caracteres; {{user_first_name}} é trocado pela Meta pelo nome de quem abre a conversa)
DEFAULT_GREETING = "Olá {{user_first_name}}! Para tratarmos do seu pedido, fale connosco no WhatsApp 211 45 46 46."
DEFAULT_REPEAT_HOURS = 24   # a resposta fixa repete-se a quem volta a escrever 24 h (⚙) depois da última mensagem


def repeat_hours() -> int:
    """Horas sem mensagens dessa pessoa até a resposta fixa voltar a sair (⚙ POUCOS_CANAIS_HORAS; omissão 24)."""
    try:
        return max(1, int(float(os.environ.get("POUCOS_CANAIS_HORAS", "") or DEFAULT_REPEAT_HOURS)))
    except ValueError:
        return DEFAULT_REPEAT_HOURS


def repeat_label() -> str:
    h = repeat_hours()
    return f"{h} h" if h % 24 else ("24 h" if h == 24 else f"{h // 24} dias")


# ------------------------------------------------------------------ que contas entram
def in_rule(acc: Account | None) -> bool:
    """Carretos Group, AURON e Carreto Clips (nunca as contas pessoais do David)."""
    if not acc or getattr(acc, "voice", "") == "pessoal":
        return False
    return acc.group in ("carretos", "auron") or "carretoclips" in acc.id


def brand(acc: Account) -> str:
    if "carretoclips" in acc.id:
        return "Carreto Clips"
    if acc.group == "auron" or "auron" in acc.id:
        return "AURON"
    return "Carretos Group"


def network(acc: Account) -> str:
    return {"facebook_page": "Facebook", "instagram": "Instagram", "tiktok": "TikTok", "youtube": "YouTube"}.get(
        acc.platform, "LinkedIn" if acc.platform.startswith("linkedin") else acc.platform)


# ------------------------------------------------------------------ interruptor
def _state_path():
    return _cfg.DATA_DIR / "poucos_canais.json"


def state() -> dict:
    try:
        data = json.loads(_state_path().read_text(encoding="utf-8")) if _state_path().exists() else {}
    except (OSError, ValueError):
        data = {}
    return {"on": False, "since": "", "by": "", **data}


def enabled() -> bool:
    return bool(state()["on"])


def set_enabled(on: bool, by: str = "") -> int:
    """Liga/desliga a regra. Ao ligar, as propostas de resposta a mensagens privadas que estavam à espera passam a
    «substituído pela resposta fixa» (sem enviar nada). Devolve quantas foram substituídas."""
    from .db import now
    data = {**state(), "on": bool(on), "by": by, "changed_at": now()}
    if on:
        data["since"] = now()
    _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _state_path().write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return replace_pending_dm_proposals() if on else 0


def replace_pending_dm_proposals() -> int:
    from .config import accounts
    from .db import connect
    ids = [a.id for a in accounts().values() if in_rule(a)]
    if not ids:
        return 0
    with connect() as conn:
        q = ",".join("?" * len(ids))
        return conn.execute(f"UPDATE inbox SET status='substituido', note='substituído pela resposta fixa (Poucos "
                            f"canais): nada enviado' WHERE kind='message' AND status IN ('proposta','erro') "
                            f"AND account_id IN ({q})", ids).rowcount


# ------------------------------------------------------------------ textos (⚙ Configurar)
MULTILINE = ("POUCOS_CANAIS_TEXTO", "POUCOS_CANAIS_COMENTARIO", "POUCOS_CANAIS_IA_INSTRUCOES", "POUCOS_CANAIS_LEMBRETE")


def _template(env: str, default: str) -> str:
    """Texto do ⚙ (as quebras de linha ficam guardadas no .env como «\\n» e voltam a ser quebras aqui).
    Relê o .env se mudou noutro processo: o texto enviado é sempre o que está no ⚙."""
    try:
        from .envfile import refresh_if_changed
        refresh_if_changed()
    except Exception:  # noqa: BLE001
        pass
    return (os.environ.get(env, "") or "").strip().replace("\\n", "\n") or default


def link_env(acc_id: str) -> str:
    return f"WA_LINK_{acc_id.upper()}"


def prefilled_message(acc: Account) -> str:
    return f"Olá! Venho do {network(acc)} da {brand(acc)}"


def _short(acc_id: str) -> str:
    v = (os.environ.get(link_env(acc_id), "") or "").strip()
    return v if v.startswith("https://wa.me/message/") else DEFAULT_LINKS.get(acc_id, "")


def whatsapp_link(acc: Account | None) -> str:
    """Link curto do WhatsApp Business desta conta e canal (⚙ WA_LINK_… ou o oficial); contas sem link próprio
    (LinkedIn, contas pessoais…) usam o da Carretos Group · Facebook. Nunca um link longo com «?text=»."""
    return (_short(acc.id) if acc else "") or _short("fb_carretosgroup")


_LONG = re.compile(r"https?://(?:wa\.me/351211454646|api\.whatsapp\.com/send)[^\s)\]]*", re.I)


def fix_links(acc: Account | None, text: str, kind: str = "") -> str:
    """Troca qualquer link longo do WhatsApp (wa.me/351211454646…, com ou sem «?text=») pelo link curto da conta e
    rede. Nos comentários do Instagram (links não clicáveis) fica o número."""
    if not text or not _LONG.search(text):
        return text
    repl = IG_COMMENT_NUMBER if (acc and acc.platform == "instagram" and kind == "comment") else whatsapp_link(acc)
    return _LONG.sub(repl, text)


def first_message_text(acc: Account) -> str:
    """Texto fixo da 1.ª mensagem privada desta conta, com o link do WhatsApp desta conta e canal."""
    t = _template("POUCOS_CANAIS_TEXTO", DEFAULT_TEXT)
    t = t.replace("{marca}", brand(acc).upper())
    if "{link}" in t:
        return t.replace("{link}", whatsapp_link(acc))
    return t.replace("{rede}", quote(network(acc))).replace("{conta}", quote(brand(acc)))   # textos antigos no ⚙


def whatsapp_for_comment(acc: Account) -> str:
    """Instagram: o número (os links não são clicáveis nos comentários) + «diga que vem do Instagram»; resto: o link
    wa.me com a origem («Olá! Venho do Facebook da Carretos Group»)."""
    if acc.platform == "instagram":
        return IG_COMMENT_NUMBER
    return whatsapp_link(acc)


def comment_text(acc: Account, name: str = "") -> str:
    first = (name or "").lstrip("@").split()[0] if (name or "").strip() else ""
    t = _template("POUCOS_CANAIS_COMENTARIO", DEFAULT_COMMENT).replace("{whatsapp}", whatsapp_for_comment(acc))
    t = t.replace("{nome}", first) if first else t.replace("{nome}, ", "").replace("{nome}", "")
    return t[:1].upper() + t[1:]


def has_whatsapp(text: str) -> bool:
    t = text or ""
    return "wa.me/" in t or re.sub(r"\D", "", t).find("211454646") >= 0


def ensure_whatsapp(acc: Account, reply: str) -> str:
    """Comentários: a resposta leva sempre o WhatsApp (acrescenta uma frase curta se a IA não o pôs)."""
    if not reply or has_whatsapp(reply):
        return reply
    return f"{reply.rstrip()} Fale connosco no WhatsApp 211 45 46 46."


def greeting_text() -> str:
    return _template("POUCOS_CANAIS_SAUDACAO", DEFAULT_GREETING)[:160]


# ------------------------------------------------------------------ 1.ª mensagem de uma conversa
def is_first_message(conn, acc_id: str, author_id: str, item_id: int) -> bool:
    """1.ª mensagem da conversa, ou passaram 24 h (⚙) ou mais desde a última mensagem desta pessoa a esta conta →
    a resposta fixa sai outra vez. Mensagens seguidas dentro desse tempo → só aviso."""
    if not author_id:
        return False
    since = (datetime.now() - timedelta(hours=repeat_hours())).isoformat(timespec="seconds")
    from .comment_rule import private_recipient_since
    if private_recipient_since(conn, acc_id, author_id, since):
        return False          # respondeu à nossa mensagem privada (vinda de um comentário): é mensagem SEGUINTE
    return not conn.execute("SELECT 1 FROM inbox WHERE account_id=? AND author_id=? AND kind='message' AND id<>? "
                            "AND created_at >= ? AND id < ?", (acc_id, author_id, item_id, since, item_id)).fetchone()


# ------------------------------------------------------------------ comentários: spam vazio e ciclos
def spam_authors() -> list[str]:
    raw = os.environ.get("INBOX_SPAM_AUTORES", "").strip() or "autodistribution,pièces auto center,pieces auto center"
    return [x.strip().lower() for x in raw.split(",") if x.strip()]


def empty_text(text: str) -> bool:
    """Sem palavras (vazio, só autocolante/foto, só pontuação). Emojis contam como vazio aqui."""
    t = re.sub(r"\[[^\]]*\]", "", text or "")        # «[📷 foto]», «[autocolante]» dos anexos
    return not any(ch.isalnum() for ch in t)


def is_empty_spam(author: str, text: str) -> bool:
    a = (author or "").strip().lower()
    return empty_text(text) and any(s in a for s in spam_authors())


# ------------------------------------------------------------------ levantamento (Mensagens → «Poucos canais»)
ORDER = ["fb_carretosgroup", "ig_carretosgroup", "li_carretosgroup", "tt_carretosgroup", "yt_carretosgroup",
         "fb_auron", "ig_auron", "fb_carretoclips", "ig_carretoclips", "tt_carretoclips"]


def _read_profile(acc: Account) -> str:
    """O que a Meta diz que está configurado (Messenger Profile / ice breakers do Instagram). Só leitura."""
    from .http import request
    from .meta_connect import graph
    token = acc.secret("access_token_env")
    if not token:
        return "conta por ligar no Studio (sem token): não deu para ler"
    params = {"access_token": token}
    if acc.platform == "instagram":
        params.update(platform="instagram", fields="ice_breakers")
    else:
        params.update(fields="greeting,get_started,ice_breakers")
    try:
        data = (request("GET", f"{graph()}/me/messenger_profile", params=params, retries=0).json() or {}).get("data") or []
    except Exception as exc:  # noqa: BLE001
        return "não deu para ler: " + meta_error_text(exc)
    d = data[0] if data else {}
    parts = []
    for g in d.get("greeting") or []:
        parts.append(f"saudação ({g.get('locale', 'default')}): «{g.get('text', '')}»")
    if d.get("get_started"):
        parts.append("botão «Começar»: ligado")
    for ib in d.get("ice_breakers") or []:
        qs = ib.get("call_to_actions") or ([ib] if ib.get("question") else [])
        parts.append("perguntas rápidas: " + "; ".join(f"«{q.get('question', '')}»" for q in qs))
    return " · ".join(parts) or "nada configurado (sem saudação, sem botão «Começar», sem perguntas rápidas)"


def meta_error_text(exc) -> str:
    """Erro da Meta numa frase que se perceba (sem tokens): o motivo, o código e o que fazer."""
    import json as _json
    from .redact import redact
    raw = getattr(getattr(exc, "response", None), "text", "") or str(exc)
    m = re.search(r"\{.*\}", raw, re.S)
    err = {}
    if m:
        try:
            err = (_json.loads(m.group(0)) or {}).get("error") or {}
        except ValueError:
            err = {}
    if not err:
        if re.search(r"timed? ?out|Max retries|Connection|NameResolution", raw, re.I):
            return "a Meta não respondeu (rede ou tempo esgotado); tente outra vez daqui a pouco"
        return redact(raw)[:200] or "erro desconhecido"
    code, msg = err.get("code"), redact(str(err.get("message") or ""))[:160]
    hint = {190: "o acesso da Página expirou: volte a ligá-la em Contas",
            10: "falta a permissão de mensagens da Página (pages_messaging): volte a ligar a Página em Contas",
            200: "falta uma permissão da Página: volte a ligá-la em Contas",
            100: "pedido recusado pela Meta (campo ou Página inválidos)",
            4: "limite de pedidos da Meta: tente mais tarde", 17: "limite de pedidos da Meta: tente mais tarde",
            32: "limite de pedidos da Página: tente mais tarde"}.get(code, "")
    return (hint + " · " if hint else "") + f"a Meta respondeu: «{msg}» (código {code})"


def survey(read_api: bool = True) -> list[dict]:
    """Tabela «conta · canal · o que existe · o que vai ficar» para as contas da regra."""
    from .config import accounts
    from .inbox import account_settings
    accs = accounts()
    rows = []
    modes = {"simples": "«Responder sozinho ao simples»", "auto": "«Responder sozinho»", "propor": "«Propor e eu aprovo»"}
    for aid in ORDER:
        acc = accs.get(aid)
        if not acc:
            continue
        mode = modes.get(account_settings(aid).get("mode", "propor"), "?")
        comments_next = ("resposta curta no fio com o nome e o WhatsApp; simples sai sozinho, sensível espera aprovação; "
                         "todos avisam no Telegram")
        if acc.platform == "facebook_page":
            api = _read_profile(acc) if read_api else "(leitura da API não feita)"
            rows.append({"acc": acc, "canal": "Messenger", "existe":
                         f"Meta (lido pela API): {api}. Business Suite → regras automáticas: desligadas no Messenger. "
                         f"Studio: respostas por IA ({mode}).",
                         "fica": f"1.ª mensagem da conversa, ou {repeat_label()} ou mais depois da última mensagem dessa pessoa (também só com fotos/anexos/autocolante): "
                                 "texto fixo enviado pelo Studio, sem IA nem aprovação. Depois: só aviso no Telegram. "
                                 f"Saudação proposta: «{greeting_text()}» (aplicar só com o seu OK).",
                         "texto": first_message_text(acc), "greeting": True})
            rows.append({"acc": acc, "canal": "Comentários", "existe": f"Studio: {mode}.", "fica": comments_next})
        elif acc.platform == "instagram":
            api = _read_profile(acc) if read_api else "(leitura da API não feita)"
            rows.append({"acc": acc, "canal": "Direct", "existe":
                         f"Meta (lido pela API): {api}. Business Suite → regra automática: LIGADA desde 01/12/2026 só no "
                         "Instagram, com o texto aprovado (a API não a lê). Studio: respostas por IA ({0}).".format(mode),
                         "fica": "1.ª mensagem: respondida pela regra da Meta. O Studio NÃO envia nada (não duplicar): "
                                 "só regista e avisa. Depois da 1.ª: só aviso no Telegram.",
                         "texto": first_message_text(acc)})
            rows.append({"acc": acc, "canal": "Comentários", "existe": f"Studio: {mode}.",
                         "fica": comments_next + " (no Instagram vai o número, porque os links não são clicáveis)"})
        elif acc.platform.startswith("linkedin"):
            rows.append({"acc": acc, "canal": "Mensagens privadas", "existe": "Sem resposta automática possível pela API.",
                         "fica": "Só aviso no Telegram (lido dos emails do LinkedIn), com lembrete às 24 h."})
            rows.append({"acc": acc, "canal": "Comentários", "existe": f"Studio: {mode}.",
                         "fica": comments_next + "; com o nome real do autor"})
        elif acc.platform == "tiktok":
            rows.append({"acc": acc, "canal": "Mensagens privadas", "existe":
                         "Mensagem automática só na app do TikTok (o David liga à mão). API de mensagens indisponível na UE.",
                         "fica": "Mensagem automática na app com o texto aprovado (rede TikTok); sem leitura no Studio.",
                         "texto": first_message_text(acc)})
            from . import tiktok_business as _ttb
            _st = _ttb.status(acc)
            rows.append({"acc": acc, "canal": "Comentários",
                         "existe": f"TikTok for Business: {_st['text']}" + (f" Studio: {mode}." if _st["linked"] else ""),
                         "fica": comments_next if _st["linked"] else comments_next + " (depois de ligar a conta)"})
        elif acc.platform == "youtube":
            rows.append({"acc": acc, "canal": "Comentários", "existe": f"Studio: {mode}.", "fica": comments_next})
    return rows


def apply_greeting(acc: Account) -> str:
    """Põe a saudação no Messenger desta Página (só quando o David carrega no botão)."""
    from .http import request
    from .meta_connect import graph
    if acc.platform != "facebook_page" or not in_rule(acc):
        raise ValueError("só para as Páginas de Facebook da Carretos Group, AURON e Carreto Clips")
    token = acc.secret("access_token_env")
    if not token:
        raise ValueError("Página por ligar no Studio")
    request("POST", f"{graph()}/me/messenger_profile", params={"access_token": token},
            json={"greeting": [{"locale": "default", "text": greeting_text()}]}, retries=0)
    return greeting_text()


OLD_TEXT_MARKERS = ("Se for outro assunto", "responde de imediato às suas questões", "o nosso assistente no WhatsApp responde 24 horas")


def migrate_old_text(root=None) -> bool:
    """O ⚙ tinha guardado um texto antigo da 1.ª mensagem (um bloco só): passa ao texto aprovado (01/12/2026).
    Só mexe se o texto guardado for uma das versões antigas (sem quebras de linha e com uma das frases antigas)."""
    cur = (os.environ.get("POUCOS_CANAIS_TEXTO", "") or "").strip()
    if cur and cur.replace("\\n", "\n") in PREVIOUS_TEXTS:       # o texto aprovado anterior, guardado tal e qual
        pass
    elif not cur or "\\n" in cur or "\n" in cur or not any(m in cur for m in OLD_TEXT_MARKERS):
        return False
    from . import envfile
    envfile.set_env({"POUCOS_CANAIS_TEXTO": DEFAULT_TEXT.replace("\n", "\\n")}, root=root)
    return True


# Regras de marca (13/12/2026): nunca em textos públicos. O 91 030 34 08 nunca; só o WhatsApp 211 45 46 46.
PUBLIC_FORBIDDEN = re.compile(r"assistente|\bagentes?\b|\bbots?\b|\bchatbot|24\s*/\s*7|\b24\s*h\b|24\s*horas|"
                              r"a qualquer hora|resposta na hora|91\s*030\s*34\s*08|910303408", re.I)
_PUBLIC_TEXTS = {"POUCOS_CANAIS_TEXTO": lambda: DEFAULT_TEXT, "POUCOS_CANAIS_SAUDACAO": lambda: DEFAULT_GREETING,
                 "POUCOS_CANAIS_LEMBRETE": lambda: DEFAULT_REMINDER, "POUCOS_CANAIS_COMENTARIO": lambda: DEFAULT_COMMENT}


def migrate_forbidden_texts(root=None) -> list[str]:
    """Textos públicos guardados no ⚙ com palavras proibidas («assistente», «24 horas», «a qualquer hora», «resposta na
    hora», …) passam ao texto aprovado. Devolve as chaves trocadas (ficam no registo)."""
    changed = {}
    for key, default in _PUBLIC_TEXTS.items():
        cur = (os.environ.get(key, "") or "").strip()
        if cur and PUBLIC_FORBIDDEN.search(cur.replace("\\n", "\n")):
            changed[key] = default().replace("\n", "\\n")
    if changed:
        from . import envfile
        envfile.set_env(changed, root=root)
    return sorted(changed)


OLD_PARTS_LINE = "Peças: diz sempre «peças de qualidade original», nunca «peças originais»."
NEW_PARTS_LINE = ("Peças: trabalhamos com DOIS tipos, diz sempre os dois: «peças Mercedes e peças de qualidade "
                  "equivalente à original» (nunca só um deles). No preço/orçamento da revisão, a 1.ª escolha são peças "
                  "de qualidade equivalente à original e o cliente pode pedir o orçamento com peças Mercedes.")


def migrate_parts_rule(root=None) -> bool:
    """Instruções da IA guardadas no ⚙ com a regra antiga das peças (02/12/2026) → regra nova (13/12/2026: os dois
    tipos). Só troca essa frase exata; o resto do texto guardado fica como está."""
    cur = os.environ.get("POUCOS_CANAIS_IA_INSTRUCOES", "") or ""
    if OLD_PARTS_LINE not in cur:
        return False
    from . import envfile
    envfile.set_env({"POUCOS_CANAIS_IA_INSTRUCOES": cur.replace(OLD_PARTS_LINE, NEW_PARTS_LINE)}, root=root)
    return True


def fix_pending_links() -> int:
    """Propostas à espera de aprovação com links longos do WhatsApp → link curto da conta e rede (uma vez por arranque)."""
    from .config import accounts
    from .db import connect
    accs, n = accounts(), 0
    with connect() as conn:
        for r in conn.execute("SELECT id, account_id, kind, reply, private_reply FROM inbox WHERE status IN "
                              "('proposta','erro','novo') AND (reply LIKE '%wa.me/351211454646%' OR "
                              "private_reply LIKE '%wa.me/351211454646%')").fetchall():
            acc = accs.get(r["account_id"])
            conn.execute("UPDATE inbox SET reply=?, private_reply=? WHERE id=?",
                         (fix_links(acc, r["reply"], r["kind"]), fix_links(acc, r["private_reply"], "message"), r["id"]))
            n += 1
    return n



# ------------------------------------------------------------------ mensagens SEGUINTES à 1.ª: resposta da IA (02/12/2026)
AI_MAX_PER_WINDOW = 3
AI_TIMEOUT = 15
DEFAULT_AI_INSTRUCTIONS = (
    "Escreve UMA frase curta (no máximo 2) em português de Portugal sobre o que o cliente escreveu: simples, educada e "
    "direta, com atenção à pessoa. Trata por «você» ou sem pronome.\n"
    "Se o cliente disser o modelo do carro, repete-o (ex.: «o seu C220»).\n"
    "Objetivo: mostrar que lemos o pedido e que a resposta concreta está no WhatsApp (a frase seguinte, posta pelo "
    "Studio, tem o número e o link).\n"
    "Perguntas técnicas (preço, garantia, correia, caixa automática, avarias): acolhe o tema e diz que depende do carro "
    "e que, pelo WhatsApp, vemos isso com os dados dele. NUNCA dês preços, prazos, quilometragens, diagnósticos, moradas nem "
    "promessas; sobre garantia nunca digas sim ou não.\n"
    "Só podes afirmar factos da lista de FACTOS CONFIRMADOS (ex.: onde são as oficinas).\n"
    "Trabalhamos em Mercedes-Benz, AMG e Smart (aceitamos viaturas até 15 anos e até 400.000 km; não aceitamos se tiver "
    "mais de 15 anos OU mais de 400.000 km: basta uma das condições); só fales de Smart se o cliente falar de Smart.\n"
    "Peças: trabalhamos com DOIS tipos, diz sempre os dois: «peças Mercedes e peças de qualidade equivalente à "
    "original» (nunca só um deles). No preço/orçamento da revisão, a 1.ª escolha são peças de qualidade equivalente "
    "à original e o cliente pode pedir o orçamento com peças Mercedes.\n"
    "Nunca elogies nem comentes a qualidade de marcas, produtos ou oficinas da concorrência.\n"
    "Reclamação ou urgência: só lamenta a situação e encaminha para o WhatsApp (ex.: «Lamentamos a situação e, para "
    "vermos o seu caso, fale connosco pelo WhatsApp.»), sem comprometer prazos nem ações: nada de «pessoalmente», "
    "«garantimos», «vamos tratar», «vamos acompanhar», «vamos ver isso consigo». NUNCA peças "
    "desculpa nem assumas culpa ou responsabilidade (nada de «pedimos desculpa», «as nossas desculpas», «foi um erro "
    "nosso»).\n"
    "NUNCA prometas prazos nem ações: nada de «já a seguir», «de imediato», «na hora», «hoje», «vamos resolver», "
    "«calculamos o valor exato», «sem surpresas». A rapidez só é referida pelo Studio, na frase seguinte.\n"
    "Não uses a palavra «quilometragem»: diz «com os dados do carro».\n"
    "Não dês a entender que há um bot, agente ou sistema automático. Sem emojis.")
DEFAULT_REMINDER = "Para tratarmos do seu pedido, fale connosco no WhatsApp 211 45 46 46 👉 {link} {marca}"
_TRIVIAL = re.compile(r"^\s*(obrigad[oa]s?|muito obrigad[oa]|ok+|okay|okey|certo|está bem|ta bem|tá bem|"
                      r"combinado|perfeito|top|fixe|👍|🙏|❤️?)\s*[!.👍🙏😊🙂❤️]*\s*$", re.I)


def ai_instructions() -> str:
    return _template("POUCOS_CANAIS_IA_INSTRUCOES", DEFAULT_AI_INSTRUCTIONS)


def reminder_text(acc: Account) -> str:
    return _template("POUCOS_CANAIS_LEMBRETE", DEFAULT_REMINDER).replace("{link}", whatsapp_link(acc)).replace(
        "{marca}", brand(acc).upper())


def is_trivial(text: str) -> bool:
    """Só «obrigado», «ok», emoji, gosto ou autocolante: não leva resposta."""
    t = re.sub(r"\[(autocolante|👍[^\]]*)\]", "", text or "").strip()
    return not t or _TRIVIAL.match(t) is not None or empty_text(t) and "[" not in t


def window_start(conn, acc_id: str, author_id: str):
    """Início da janela atual: a última 1.ª mensagem (resposta fixa / regra da Meta) desta pessoa a esta conta."""
    r = conn.execute("SELECT created_at FROM inbox WHERE account_id=? AND author_id=? AND kind='message' AND category "
                     "IN ('primeira_mensagem','primeira_mensagem_ig') ORDER BY id DESC LIMIT 1", (acc_id, author_id)).fetchone()
    first = r["created_at"] if r else None
    # ou a última mensagem privada enviada a partir de um comentário (Private Reply), se for mais recente
    from .comment_rule import private_recipient_since
    since = (datetime.now() - timedelta(hours=repeat_hours())).isoformat(timespec="seconds")
    priv = private_recipient_since(conn, acc_id, author_id, since)
    return max(x for x in (first, priv) if x) if (first or priv) else None


def ai_replies_in_window(conn, acc_id: str, author_id: str) -> int:
    start = window_start(conn, acc_id, author_id)
    if not start:
        return 0
    return conn.execute("SELECT COUNT(*) FROM inbox WHERE account_id=? AND author_id=? AND kind='message' AND "
                        "category='seguinte_ia' AND status='respondido' AND created_at >= ?",
                        (acc_id, author_id, start)).fetchone()[0]


def previous_replies(conn, acc_id: str, author_id: str) -> list[str]:
    start = window_start(conn, acc_id, author_id) or ""
    return [r["reply"] for r in conn.execute(
        "SELECT reply FROM inbox WHERE account_id=? AND author_id=? AND kind='message' AND status='respondido' AND "
        "reply IS NOT NULL AND created_at >= ? ORDER BY id", (acc_id, author_id, start))]


_EURO = re.compile(r"€|\b\d+([.,]\d+)?\s*(euros?|eur)\b", re.I)


def check_ai_reply(acc: Account, reply: str) -> str:
    """Motivo para NÃO enviar a resposta da IA ("" = pode sair)."""
    if not reply or not reply.strip():
        return "resposta vazia"
    if ADMITS.search(reply):
        return "pede desculpa ou assume culpa"
    if whatsapp_link(acc) not in reply:
        return "sem o link curto certo"
    if len(reply) > 400:
        return "mais de 400 caracteres"
    if _EURO.search(reply):
        return "tem valores em €"
    if _LONG.search(reply):
        return "tem um link longo do WhatsApp"
    return ""


def ai_followup(acc: Account, text: str, previous: list[str]) -> dict:
    """{reply, via: 'ia'|'lembrete', why, urgente, ai_error}. A IA tem 15 s; se falhar, ou a resposta não passar na
    proteção, sai o lembrete fixo."""
    from concurrent.futures import ThreadPoolExecutor, TimeoutError as Timeout
    from .content.ai import dm_followup
    link, marca = whatsapp_link(acc), brand(acc).upper()
    ex = ThreadPoolExecutor(max_workers=1)
    try:
        fut = ex.submit(dm_followup, acc, text, ai_instructions(), link, marca, previous)
        res = fut.result(timeout=AI_TIMEOUT) or {}
    except Timeout:
        return {"reply": reminder_text(acc), "via": "lembrete", "why": "a IA demorou mais de 15 s", "urgente": False,
                "ai_error": ""}
    except Exception as exc:  # noqa: BLE001
        return {"reply": reminder_text(acc), "via": "lembrete", "why": f"a IA falhou ({str(exc)[:120]})",
                "urgente": False, "ai_error": str(exc)}
    finally:
        ex.shutdown(wait=False)
    reply = (res.get("reply") or "").strip()
    bad = check_ai_reply(acc, reply)
    if bad:
        return {"reply": reminder_text(acc), "via": "lembrete", "why": f"resposta da IA recusada: {bad}",
                "urgente": bool(res.get("urgente")), "ai_error": ""}
    return {"reply": reply, "via": "ia", "why": "", "urgente": bool(res.get("urgente")), "ai_error": ""}


def ai_key_problem(err: str) -> bool:
    t = (err or "").lower()
    return any(k in t for k in ("credit", "billing", "authentication", "api key", "api_key", "x-api-key", "401",
                                "permission_error", "expired", "invalid_request_error: your credit"))


def notify_ai_key_problem(err: str) -> bool:
    """Aviso no Telegram quando a chave da IA falha (sem créditos/expirada): no máximo uma vez por dia."""
    import json
    from datetime import date
    from .redact import redact
    path = _cfg.DATA_DIR / "ia_aviso_chave.json"
    try:
        last = json.loads(path.read_text(encoding="utf-8")).get("day") if path.exists() else ""
    except (OSError, ValueError):
        last = ""
    today = date.today().isoformat()
    if last == today:
        return False
    try:
        from . import notify
        notify.send("⚠️ <b>Carretos Studio · a chave da IA falhou</b>\nAs mensagens privadas seguintes estão a receber o "
                    "lembrete fixo em vez da resposta da IA. Veja a chave/créditos em ⚙ Configurar.\n"
                    f"<i>{redact(err)[:200]}</i>", html=True)
    except Exception:  # noqa: BLE001
        return False
    _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"day": today}), encoding="utf-8")
    return True



# ------------------------------------------------------------------ mensagem em 3 partes (decisão do David, 02/12/2026)
# 1) saudação com o nome (+ boas-vindas no 1.º contacto ou passados 6 meses) + frase da IA sobre o pedido;
# 2) «Fale connosco no WhatsApp 211 45 46 46 👉 <link curto>» (sem «resposta na hora» desde 13/12/2026); 3) «Equipa <Marca>».
WA_LINE = "Fale connosco no WhatsApp 211 45 46 46 👉 {link}"
DEFAULT_WELCOME_MONTHS = 6
_BUSINESS_WORDS = ("lda", "unipessoal", " s.a", "auto", "center", "centre", "peças", "pieces", "pièces", "group", "grupo",
                   "shop", "loja", "oficina", "garage", "garagem", "distribution", "motor", "cars", "rent", "stand",
                   "comércio", "service", "store", "official", "oficial")
_MASC_A = {"luca", "joshua", "nikita", "andrea", "garcia", "costa", "sasha", "elia", "mustafa", "jonah"}


def welcome_months() -> int:
    try:
        return max(1, int(float(os.environ.get("POUCOS_CANAIS_MESES_BOAS_VINDAS", "") or DEFAULT_WELCOME_MONTHS)))
    except ValueError:
        return DEFAULT_WELCOME_MONTHS


def customer_name(author: str) -> str:
    """Primeiro nome do cliente; "" se não houver ou se parecer uma empresa/Página."""
    a = (author or "").strip().lstrip("@")
    low = f" {a.lower()} "
    if not a or any(w in low for w in _BUSINESS_WORDS) or re.search(r"\d", a) or len(a.split()) > 4:
        return ""
    first = re.split(r"[\s._]+", a)[0]
    if not first.isalpha() or len(first) < 2:
        return ""
    return first[:1].upper() + first[1:].lower()


def honorific(acc: Account, name: str) -> str:
    """Contas das marcas (Carretos Group, AURON, Carreto Clips): os seguidores são tratados por «Sr./Sra.» + primeiro
    nome (decisão do David, 15/12/2026). Nome a acabar em «a» → «Sra.» (o David aceita errar o género). As contas
    pessoais do David tratam por «tu»: fica só o primeiro nome."""
    n = (name or "").strip()
    if not n or getattr(acc, "voice", "") == "pessoal" or n.lower().startswith(("sr.", "sra.")):
        return n
    low = n.lower()
    return f"Sra. {n}" if low.endswith("a") and low not in _MASC_A else f"Sr. {n}"


def welcome_word(name: str) -> str:
    """«bem-vinda» se o nome parecer feminino (acaba em «a»), senão «bem-vindo» (o David aceita errar o género)."""
    n = re.sub(r"^sra?\.\s*", "", (name or "").lower())
    return "bem-vinda" if n.endswith("a") and n not in _MASC_A else "bem-vindo"


def returning_mode(conn, acc_id: str, author_id: str, item_id: int) -> str:
    """«novo» (1.º contacto de sempre, ou passados 6 meses ⚙ desde a última mensagem) ou «volta»."""
    r = conn.execute("SELECT created_at FROM inbox WHERE account_id=? AND author_id=? AND kind='message' AND id<? "
                     "ORDER BY id DESC LIMIT 1", (acc_id, author_id or "", item_id)).fetchone()
    if not r or not author_id:
        return "novo"
    limit = (datetime.now() - timedelta(days=30 * welcome_months())).isoformat(timespec="seconds")
    return "novo" if r["created_at"] < limit else "volta"


def greeting(acc: Account, name: str, mode: str, urgent: bool = False) -> str:
    who = f"Olá {name}" if name else "Olá"
    if urgent or mode == "seguinte":
        return f"{who}!"
    if mode == "volta":
        return f"{who}, que bom voltar a falar consigo!"
    b = brand(acc)
    if b == "Carreto Clips":
        return f"{who}, obrigado por acompanhar o Carreto Clips!"
    if b == "AURON":
        return f"{who}, {welcome_word(name)} à AURON, a plataforma tecnológica do ramo automóvel!"
    return f"{who}, {welcome_word(name)} à Carretos Group, especialistas em Mercedes-Benz, AMG e Smart!"


def signature(acc: Account) -> str:
    return f"Equipa {brand(acc)}"


def wa_line(acc: Account) -> str:
    return WA_LINE.replace("{link}", whatsapp_link(acc))


def _bad_line(line: str) -> str:
    if not line or not line.strip():
        return "frase vazia"
    if len(line) > 240:
        return "frase com mais de 240 caracteres"
    if _EURO.search(line):
        return "tem valores em €"
    if re.search(r"https?://|wa\.me|www\.|\b\d{3}\s?\d{2,3}\s?\d{2}\s?\d{2}\b", line, re.I):
        return "tem links ou números de telefone"
    if ADMITS.search(line):
        return "pede desculpa ou assume culpa (decisão do David: só lamentar)"
    return ""


# promessas de prazo ou de ação e palavras a evitar (decisão do David, 02/12/2026): geram de novo uma vez; se repetir,
# sai o texto fixo. A única referência a rapidez é a frase fixa «tem resposta na hora» da 2.ª linha.
PROMISES = re.compile(r"já a seguir|de imediato|imediatamente|\bna hora\b|\bhoje\b|ainda hoje|vamos resolver|resolvemos já|"
                      r"vamos tratar já|calcul\w* o valor|valor exato|sem surpresas|em breve|dentro de|até amanhã|"
                      r"\bamanhã\b|garantimos|prometemos|quilometragem|pessoalmente|vamos tratar|vamos acompanhar|"
                      r"vamos ver (isso|o seu|a sua)|vamos analisar|vamos verificar|iremos tratar|iremos resolver|"
                      r"tratamos (já|disso)|acompanharemos|resolveremos|vamos garantir", re.I)
_COMPLAINT = re.compile(r"insatisfeit|reclam|inadmiss|vergonha|ninguém (me )?respond|péssim|horrível|burla|indign|"
                        r"lament[áa]vel|abus|furios|revoltad", re.I)


def looks_like_complaint(text: str) -> bool:
    return bool(_COMPLAINT.search(text or ""))


# a IA nunca pede desculpa nem assume nada (decisão do David, 02/12/2026): só lamenta e dá seguimento
ADMITS = re.compile(r"desculp|perdão|perdoe|lapso nosso|erro nosso|culpa (é )?nossa|a nossa culpa|assumimos|"
                    r"responsabilizamo|foi falha nossa|falha da nossa parte", re.I)


def _ai_line(acc: Account, text: str, previous: list[str]) -> dict:
    """{line, urgente, why, error}: a frase da IA (15 s) ou o motivo para não a usar."""
    from concurrent.futures import ThreadPoolExecutor, TimeoutError as Timeout
    from .config import facts_brand
    from .content.ai import dm_line, verified_facts
    try:
        facts = verified_facts(facts_brand(acc.id), acc.id)
    except Exception:  # noqa: BLE001
        facts = []
    complaint = looks_like_complaint(text)
    instr = ai_instructions()
    for attempt in (1, 2):               # com promessas de prazo/ação: gera de novo uma vez
        ex = ThreadPoolExecutor(max_workers=1)
        try:
            res = ex.submit(dm_line, acc, text, instr, facts, previous).result(timeout=AI_TIMEOUT) or {}
        except Timeout:
            return {"line": "", "urgente": complaint, "why": "a IA demorou mais de 15 s", "error": ""}
        except Exception as exc:  # noqa: BLE001
            return {"line": "", "urgente": complaint, "why": f"a IA falhou ({str(exc)[:120]})", "error": str(exc)}
        finally:
            ex.shutdown(wait=False)
        line = re.sub(r"^\s*(olá|ola)[^!.,]*[!.,]\s*", "", (res.get("line") or "").strip(), flags=re.I)
        urgent = bool(res.get("urgente")) or complaint
        bad = _bad_line(line)
        promise = PROMISES.search(line or "")
        if not bad and not promise:
            return {"line": line, "urgente": urgent, "why": "", "error": ""}
        if bad:
            return {"line": "", "urgente": urgent, "why": f"frase da IA recusada: {bad}", "error": ""}
        if attempt == 1:
            instr = instr + f"\n\nATENÇÃO: a frase anterior tinha «{promise.group(0)}». Escreve outra SEM prazos, promessas nem essa expressão."
    return {"line": "", "urgente": urgent, "why": f"frase da IA recusada duas vezes: promessa de prazo/ação («{promise.group(0)}»)",
            "error": ""}


def _assemble(acc: Account, head: str, line: str) -> str:
    first = f"{head} {line}".strip() if line else head
    return fix_wording(f"{first}\n{wa_line(acc)}\n{signature(acc)}")


# palavras certas em tudo o que sai (decisões do David, 02/12/2026 e 13/12/2026: peças = os dois tipos)
_WORDING = ((re.compile(r"(mais de 15 anos) e (mais de 400[.\s]?000 ?km)", re.I), r"\1 ou \2"),)


def fix_wording(text: str) -> str:
    from .content.guard import fix_parts
    for rx, new in _WORDING:
        text = rx.sub(new, text or "")
    return fix_parts(text)


SPECIALIZED_DM = "A Carretos é especializada em Mercedes-Benz, AMG e Smart 🙂"


def other_brand_dm(acc: Account, text: str, author: str) -> dict | None:
    """Mensagem privada a perguntar por outra marca (não Mercedes-Benz, AMG nem Smart): só «A Carretos é especializada
    em Mercedes-Benz, AMG e Smart 🙂», sem a linha do WhatsApp nem link (decisão do David, 02/12/2026)."""
    from .comment_rule import other_brand
    b = other_brand(text)
    if not b or brand(acc) == "AURON":
        return None
    name = honorific(acc, customer_name(author))
    return {"reply": f"{'Olá ' + name if name else 'Olá'}! {SPECIALIZED_DM}\n{signature(acc)}", "via": "outra_marca",
            "why": f"outra marca ({b}): sem WhatsApp nem link", "urgente": False, "ai_error": "", "outra_marca": b}


def compose_first(acc: Account, text: str, author: str, mode: str) -> dict:
    """1.ª mensagem (Messenger): {reply, via: ia|simples|fixa, why, urgente, ai_error}. Sem pergunta (só «olá», foto,
    autocolante): saudação + «Obrigado pela mensagem 🙂». Se a IA falhar → a resposta fixa de sempre."""
    ob = other_brand_dm(acc, text, author)
    if ob:
        return ob
    name = honorific(acc, customer_name(author))
    if is_trivial(text) or empty_text(re.sub(r"\b(ol[áa]|bom dia|boa tarde|boa noite|boas)\b", "", text or "", flags=re.I)):
        return {"reply": _assemble(acc, greeting(acc, name, mode), "Obrigado pela mensagem 🙂"), "via": "simples",
                "why": "mensagem sem pergunta", "urgente": False, "ai_error": ""}
    r = _ai_line(acc, text, [])
    if not r["line"]:
        return {"reply": first_message_text(acc), "via": "fixa", "why": r["why"], "urgente": r["urgente"], "ai_error": r["error"]}
    return {"reply": _assemble(acc, greeting(acc, name, mode, urgent=r["urgente"]), r["line"]), "via": "ia", "why": "",
            "urgente": r["urgente"], "ai_error": ""}


def compose_followup(acc: Account, text: str, author: str, previous: list[str]) -> dict:
    """Mensagem seguinte: «Olá <Nome>!» + frase da IA + WhatsApp + assinatura. Se a IA falhar → lembrete fixo."""
    ob = other_brand_dm(acc, text, author)
    if ob:
        return ob
    r = _ai_line(acc, text, previous)
    if not r["line"]:
        return {"reply": reminder_text(acc), "via": "lembrete", "why": r["why"], "urgente": r["urgente"], "ai_error": r["error"]}
    return {"reply": _assemble(acc, greeting(acc, honorific(acc, customer_name(author)), "seguinte"), r["line"]), "via": "ia", "why": "",
            "urgente": r["urgente"], "ai_error": ""}
