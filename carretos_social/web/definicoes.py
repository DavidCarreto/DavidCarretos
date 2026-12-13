"""Fase 2: «Definições» (só o dono, o David).

Tudo o que se decide uma vez fica numa só página, arrumado em 6 secções. Cada linha mostra o ESTADO REAL lido do
sistema (contas, pessoas, respostas, voz e rosto, regras de marca, avisos) e um botão «Alterar» que abre o ecrã de
sempre. Esta página só LÊ: não muda nada. Os endereços antigos (/contas, /equipa, /mensagens, …) continuam iguais.

Cores: "ok" = verde (a funcionar), "aviso" = âmbar (precisa de atenção ou funciona com limites), "off" = cinzento
(desligado / por configurar).
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta

from fastapi import Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..config import accounts, groups
from ..db import connect
from . import users
from .app import CONFIG_PREFIXES, _render, app, is_config_path  # noqa: F401

# grupos pela ordem da página (Carretos Group, AURON, contas pessoais e Carreto Clips)
GROUP_ORDER = ("carretos", "auron", "david")
GROUP_LABEL = {"david": "Contas pessoais e Carreto Clips"}


def _row(nome: str, estado: str, cor: str, href: str = "", detalhe: str = "", botao: str = "Alterar") -> dict:
    return {"nome": nome, "estado": estado, "cor": cor, "href": href, "detalhe": detalhe, "botao": botao}


def _safe(fn, *args):
    """Uma secção que não se consegue ler não parte a página: mostra a linha a cinzento."""
    try:
        return fn(*args)
    except Exception as exc:  # noqa: BLE001
        return [_row("Não foi possível ler o estado", str(exc)[:120], "off")]


# ------------------------------------------------------------------ a) contas ligadas
def account_state(a, health: dict, expiring: dict) -> tuple[str, str]:
    h = health.get(a.id) or {}
    e = expiring.get(a.id)
    if a.status == "por_ligar":
        return "por ligar", "off"
    if a.platform == "tiktok" and not a.has_credentials:
        return "por ligar · os posts vão para o telemóvel", "off"
    if h and not h.get("ok"):
        return "com problemas: " + str(h.get("text") or "")[:90], "aviso"
    if e:
        return (f"expirou a {e['until']}" if e["days"] < 0 else f"renovar até {e['until']}"), "aviso"
    if a.mode == "draft":
        return "TikTok · modo rascunho", "ok"
    if a.platform == "linkedin_org" and a.assist_reason:
        return "à espera da aprovação do LinkedIn · publica-se à mão", "aviso"
    if a.mode == "assist":
        return "publica-se à mão (telemóvel)", "aviso"
    if not a.has_credentials:
        return "por ligar", "off"
    return "ligada", "ok"


def sec_contas() -> list[dict]:
    from .. import health
    from ..expiry import expiring
    hres = health.results()
    exp: dict = {}
    for e in expiring():
        if e["account"] not in exp or e["days"] < exp[e["account"]]["days"]:
            exp[e["account"]] = e
    by_id = {g["id"]: g for g in groups()}
    out = []
    for gid in [g for g in GROUP_ORDER if g in by_id] + [g for g in by_id if g not in GROUP_ORDER]:
        accs = [a for a in accounts().values() if a.group == gid]
        if not accs:
            continue
        rows = []
        for a in accs:
            estado, cor = account_state(a, hres, exp)
            rows.append(_row(a.name, estado, cor, "/contas"))
        out.append({"titulo": GROUP_LABEL.get(gid) or by_id[gid].get("short") or by_id[gid]["name"], "linhas": rows})
    return out


# ------------------------------------------------------------------ b) pessoas e acessos
def sec_pessoas() -> list[dict]:
    owner = users.owner_id()
    with connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT id, name, username, active, must_change FROM users "
                                              "ORDER BY active DESC, name")]
    out = []
    for r in rows:
        if r["id"] == owner:
            out.append(_row(r["name"], "espaço do David · acesso total", "ok", "/equipa"))
            continue
        if not r["active"]:
            out.append(_row(r["name"], "desativada", "off", "/equipa"))
            continue
        u = users.load(r["id"])
        resumo = users.summary(u) if u else ""
        if r["must_change"]:
            out.append(_row(r["name"], "espaço da equipa · convite por aceitar", "aviso", f"/equipa/{r['id']}/acessos",
                            resumo))
        else:
            out.append(_row(r["name"], "espaço da equipa", "ok", f"/equipa/{r['id']}/acessos", resumo))
    ativos = sum(1 for r in rows if r["active"])
    out.append(_row("Convidar pessoa", f"{ativos} de {users.MAX_USERS} pessoas ativas",
                    "ok" if ativos < users.MAX_USERS else "aviso", "/equipa#convidar", botao="Convidar"))
    return out


# ------------------------------------------------------------------ c) respostas a comentários e mensagens
MODE_LABEL = {"propor": "propõe e o David aprova", "auto": "responde sozinho", "simples": "respostas simples"}


def sec_respostas() -> list[dict]:
    from .. import inbox
    from .. import poucos_canais as pc
    out = []
    sw = inbox.meta_switch()
    out.append(_row("Facebook e Instagram (ler comentários e mensagens)", "ligado" if sw["on"] else "desligado",
                    "ok" if sw["on"] else "off", "/mensagens"))
    elig = {a.id for a in inbox.eligible_accounts()}
    by_id = {g["id"]: g for g in groups()}
    for gid in [g for g in GROUP_ORDER if g in by_id]:
        accs = [a for a in accounts().values() if a.group == gid and a.id in elig]
        name = GROUP_LABEL.get(gid) or by_id[gid].get("short") or by_id[gid]["name"]
        if not accs:
            out.append(_row(name, "nenhuma conta ligada para responder", "off", "/mensagens"))
            continue
        sets = [inbox.account_settings(a.id) for a in accs]
        on = [s for s in sets if s.get("enabled")]
        modes = sorted({MODE_LABEL.get(s.get("mode", ""), s.get("mode", "")) for s in on})
        estado = f"{len(on)} de {len(accs)} contas a responder" + (" · " + ", ".join(modes) if modes else "")
        out.append(_row(name, estado, "ok" if on else "off", "/mensagens"))
    st = pc.state()
    if st.get("on"):
        out.append(_row("Mensagem privada (Poucos canais)",
                        f"ligada: encaminha para o WhatsApp {pc_number()}", "ok", "/mensagens/poucos-canais",
                        "Carretos Group, AURON e Carreto Clips: a 1.ª mensagem privada recebe a resposta fixa; "
                        "as contas pessoais do David não entram."))
    else:
        out.append(_row("Mensagem privada (Poucos canais)", "desligada", "off", "/mensagens/poucos-canais",
                        f"Quando ligada, encaminha para o WhatsApp {pc_number()}."))
    out.append(_row("Testar respostas automáticas", "só leitura: nada é enviado", "off", "/mensagens/testes",
                    botao="Abrir"))
    return out


def pc_number() -> str:
    from ..comment_rule import NUMBER
    return NUMBER


# ------------------------------------------------------------------ d) voz e rosto
ROSTO_STATE = {"pronto": ("treinado", "ok"), "a treinar": ("a treinar", "aviso"), "erro": ("com erro", "aviso")}


def sec_voz_rosto() -> list[dict]:
    from ..media import fal, rosto, voice
    out = []
    ch = voice.choices()
    david = next((c for c in ch if c["id"] == "david_elevenlabs"), None)
    if david:
        if david["ready"]:
            out.append(_row("Voz do David (ElevenLabs)", "pronta e aprovada", "ok", "/vozes"))
        elif david["configured"]:
            out.append(_row("Voz do David (ElevenLabs)", "por aprovar", "aviso", "/vozes"))
        else:
            out.append(_row("Voz do David (ElevenLabs)", david["why"] or "por configurar", "off", "/vozes"))
    extra = [c for c in ch if c["id"] not in ("david_elevenlabs", "generica")]
    if extra:
        ready = sum(1 for c in extra if c["ready"])
        out.append(_row("Outras vozes (ElevenLabs)", f"{ready} de {len(extra)} prontas",
                        "ok" if ready == len(extra) else "aviso" if ready else "off", "/vozes"))
    st = rosto.state()
    status = st.get("status", "")
    n = len(rosto.photos())
    if not fal.status().get("configured"):
        out.append(_row("Rosto do David (fal.ai)", "por configurar (falta a chave da fal.ai)", "off", "/rosto"))
    elif status in ROSTO_STATE:
        estado, cor = ROSTO_STATE[status]
        detalhe = ("Treinado a " + st["trained"][:10]) if status == "pronto" and st.get("trained") else \
            (str(st.get("error") or "")[:160] if status == "erro" else "")
        out.append(_row("Rosto do David (fal.ai)", estado, cor, "/rosto", detalhe))
    else:
        out.append(_row("Rosto do David (fal.ai)", "por treinar", "off", "/rosto",
                        f"{n} foto(s) carregada(s); são precisas pelo menos {rosto.MIN_PHOTOS}."))
    return out


# ------------------------------------------------------------------ e) regras de marca
def brand_rules() -> list[tuple[str, bool]]:
    """(regra, ativa?): cada regra é procurada onde o sistema a aplica de facto (instruções da IA, verificações)."""
    from .. import equipa, knowledge
    from ..comment_rule import FORBIDDEN
    from ..content import ai, guard
    from ..media import rosto
    from inspect import getsource
    with connect() as conn:
        geral_words = [w.lower() for w in knowledge.forbidden_words(conn, "geral")]
    team = ai.TEAM_RULES
    no_assistant = bool(FORBIDDEN.search("assistente 24 horas")) and bool(equipa._ASSISTANT.search("assistente")) \
        and "«assistente»" in team
    return [
        ("Carros sem a estrela da Mercedes-Benz nem outros logótipos",
         "never the Mercedes-Benz star" in rosto.SAFE and "estrela da Mercedes-Benz" in getsource(ai.team_captions)),
        ("Contas Carretos Group: o benefício em destaque, nunca o nome AURON nem links do AURON",
         "auron" in geral_words and "destaca o benefício" in team and "links do AURON" in team),
        ("Contas Carretos Group: caminho único = WhatsApp 211 45 46 46 (a IA não dá preços, não marca, não agenda)",
         "todos os caminhos vão para o WhatsApp 211 45 46 46" in team and "preços" in team),
        ("Sem «assistente», «agente», «bot» nem «24h» em textos públicos", no_assistant),
        ("Peças: «peças Mercedes e peças de qualidade equivalente à original» (sempre as duas)",
         guard.PARTS_BOTH in ai.FIXED_RULES and guard.PARTS_BOTH in team),
        ("Mercedes-Benz, AMG e Smart", "Mercedes-Benz, AMG e Smart" in ai.FIXED_RULES),
    ]


def sec_regras() -> list[dict]:
    out = [_row(nome, "ativa" if ok else "não encontrada nas instruções", "ok" if ok else "aviso", "/conhecimento")
           for nome, ok in brand_rules()]
    with connect() as conn:
        rows = conn.execute("SELECT brand, status, COUNT(*) n FROM knowledge GROUP BY brand, status").fetchall()
    count: dict = {}
    for r in rows:
        count.setdefault(r["brand"], {})[r["status"]] = r["n"]
    parts = []
    for b, label in (("geral", "Carretos Group"), ("auron", "AURON")):
        c = count.get(b, {})
        parts.append(f"{label}: {c.get('publicavel', 0)} publicáveis, "
                     f"{c.get('interno', 0) + c.get('desenvolvimento', 0)} que não se publicam")
    total = sum(sum(c.values()) for c in count.values())
    out.append(_row("Base de conhecimento", f"{total} fichas" if total else "vazia", "ok" if total else "off",
                    "/conhecimento", " · ".join(parts)))
    return out


# ------------------------------------------------------------------ f) avisos e técnico
def sec_avisos() -> list[dict]:
    from .. import notify
    from . import mailer
    owner = users.owner_id()
    out = []
    on = notify.enabled()
    out.append(_row("Telegram do David", "ligado · resumo semanal ao domingo às 09:00" if on else "por configurar",
                    "ok" if on else "off", "/configurar"))
    out.append(_row("Comentários das contas da equipa (Telegram do David)",
                    "todos: Carretos Group (Instagram, Facebook, TikTok, LinkedIn, YouTube) e AURON (Instagram, "
                    "Facebook) · conta, quem comentou, o texto e o que aconteceu (respondido sozinho com a resposta, "
                    "à espera de aprovação, ou ignorado e porquê)" if on else "por configurar (falta o Telegram do David)",
                    "ok" if on else "off", "/mensagens"))
    with connect() as conn:
        ids = [r["id"] for r in conn.execute("SELECT id FROM users WHERE active=1") if r["id"] != owner]
    team = [u for u in (users.load(i) for i in ids) if u]
    linked = sum(1 for u in team if (u.telegram_chat or "").strip())
    if not team:
        out.append(_row("Falhas para quem publicou", "sem pessoas na equipa", "off", "/equipa"))
    else:
        resto = len(team) - linked
        estado = f"{linked} de {len(team)} pessoas com o Telegram ligado"
        if resto:
            estado += " · as outras recebem por email" if mailer.configured() else " · as outras ficam sem aviso"
        out.append(_row("Falhas para quem publicou", estado, "aviso" if resto else "ok", "/equipa"))  # verde só se todas
    return out


def sec_tecnico() -> list[dict]:
    from ..scheduler import failures
    from . import system
    from .app import CONFIG_FIELDS
    secrets_ = [k for k, _, secret in CONFIG_FIELDS if secret]
    filled = sum(1 for k in secrets_ if os.environ.get(k))
    with connect() as conn:
        busy = conn.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running')").fetchone()[0]
        since = (datetime.now() - timedelta(days=1)).isoformat(timespec="seconds")
        failed = conn.execute("SELECT COUNT(*) FROM jobs WHERE status='failed' AND "
                              "COALESCE(finished_at, created_at) >= ?", (since,)).fetchone()[0]
    nf = len(failures(limit=20))
    return [
        _row("Configurar (chaves)", f"{filled} de {len(secrets_)} chaves preenchidas", "ok" if filled else "off",
             "/configurar"),
        _row("Tarefas", (f"{busy} a correr ou em fila" if busy else "nenhuma a correr") +
             (f" · {failed} falhada(s) nas últimas 24 h" if failed else ""), "aviso" if failed else "ok", "/tarefas",
             botao="Abrir"),
        _row("Registos", f"{nf} falha(s) de publicação registada(s)" if nf else "sem falhas de publicação",
             "aviso" if nf else "ok", "/configurar/registos", botao="Abrir"),
        _row("Atualização", f"versão {system.git_rev()}", "ok", "/configurar/atualizacao", botao="Abrir"),
        _row("Verificação (publicações repetidas)", "abre para verificar", "off", "/verificacao", botao="Abrir"),
    ]


def overview() -> list[dict]:
    """As 6 secções da página, por ordem."""
    return [
        {"id": "contas", "titulo": "Contas ligadas", "grupos": _safe(sec_contas), "alterar": [("Alterar", "/contas")]},
        {"id": "pessoas", "titulo": "Pessoas e acessos", "linhas": _safe(sec_pessoas),
         "alterar": [("Alterar", "/equipa")]},
        {"id": "respostas", "titulo": "Respostas a comentários e mensagens", "linhas": _safe(sec_respostas),
         "alterar": [("Alterar", "/mensagens")]},
        {"id": "voz", "titulo": "Voz e rosto", "linhas": _safe(sec_voz_rosto),
         "alterar": [("Vozes", "/vozes"), ("Rosto", "/rosto")]},
        {"id": "regras", "titulo": "Regras de marca", "linhas": _safe(sec_regras),
         "alterar": [("Alterar", "/conhecimento")]},
        {"id": "avisos", "titulo": "Avisos e técnico", "linhas": _safe(sec_avisos), "tecnico": _safe(sec_tecnico),
         "alterar": []},
    ]


@app.get("/definicoes", response_class=HTMLResponse)
def definicoes_page(request: Request):
    me = request.state.user
    if not me.is_owner:                       # só o David; a equipa volta ao seu espaço
        return RedirectResponse("/publicar", 303)
    return _render(request, "definicoes.html", {"secoes": overview(), "page": "definicoes"})
