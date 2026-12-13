"""Agente do «Publicar» (espaço da equipa, Fase 3/4): trabalha sobre o conteúdo aberto no Publicar.

- Só vê as contas do Carretos Group e do AURON onde a pessoa pode criar (equipa.accounts_for); nunca as contas
  pessoais do David nem a Carreto Clips.
- Reescreve a legenda de uma marca ou de uma rede (as mesmas regras e a mesma IA dos botões rápidos).
- Diz as melhores horas de cada rede (a mesma lógica da hora «Sugerida»: últimos 30 dias) e, com «agenda assim»,
  preenche o bloco «Quando». Publicar continua a ser o clique de uma pessoa em «Publicar em todas»: o agente não tem
  ferramenta para publicar nem para aprovar.
- Cria com a voz e o rosto do David nas contas da equipa: mostra o custo (fal.ai) e só avança com «sim»; o
  resultado fica no bloco 1 do «Publicar» de quem pediu.
O que muda no ecrã volta para a página em CHANGES (a página atualiza as legendas e as horas sem recarregar).
"""
from __future__ import annotations

import json
from contextvars import ContextVar
from datetime import datetime, timedelta

from anthropic import beta_tool

from .. import equipa
from ..config import accounts, groups
from ..db import connect
from .assistant import _me, now_lisbon, rosto_request, WEEKDAYS_PT

LOTE: ContextVar = ContextVar("lote", default=None)
CHANGES: ContextVar = ContextVar("changes", default=None)

MIN_POSTS_OK = 6          # menos publicações do que isto nos últimos 30 dias = histórico fraco (aviso)


def _changes() -> dict:
    ch = CHANGES.get()
    if ch is None:
        ch = {}
        CHANGES.set(ch)
    return ch


def _mine() -> list[str]:
    me = _me()
    return equipa.accounts_for(me) if me else []


def _lote(conn):
    me, lid = _me(), LOTE.get()
    if not (me and lid):
        return None
    lote = equipa.get_lote(conn, int(lid))
    if not lote or lote["status"] != "aberto" or (lote["user_id"] != me.id and not me.is_owner):
        return None
    return lote


def _group_name(gid: str) -> str:
    g = next((g for g in groups() if g["id"] == gid), None)
    return (g.get("short") or g["name"]) if g else gid


def _brand_accounts(lote: dict, marca: str) -> list:
    accs = accounts()
    return [accs[a] for a, c in lote["contas"].items()
            if a in accs and a in _mine() and not c.get("indisponivel") and accs[a].group == marca]


@beta_tool
def ver_conteudo() -> str:
    """O conteúdo aberto no «Publicar»: tipo, descrição, legenda de cada marca e, por rede, se está marcada, a
    legenda, a hora escolhida e a sugerida."""
    with connect() as conn:
        lote = _lote(conn)
    if not lote:
        return "Não há conteúdo aberto no «Publicar»: carregue primeiro um vídeo ou imagem."
    accs = accounts()
    redes = [{"conta": a, "nome": accs[a].name, "marca": _group_name(accs[a].group), "marcada": bool(c.get("marcada")),
              "indisponivel": c.get("indisponivel") or "", "legenda": c.get("legenda") or "",
              "quando": c.get("quando") or "", "sugerida": c.get("sugerida") or "", "porque": c.get("porque") or ""}
             for a, c in lote["contas"].items() if a in accs and a in _mine()]
    return json.dumps({"tipo": lote["tipo"], "descricao": lote.get("descricao") or "",
                       "marcas": {g: (m or {}).get("legenda", "") for g, m in (lote.get("marcas") or {}).items()},
                       "redes": redes}, ensure_ascii=False)


@beta_tool
def reescrever_legenda(marca: str, pedido: str, conta: str = "") -> str:
    """Reescreve a legenda de uma MARCA (e adapta-a a cada rede dessa marca) ou só a de UMA rede. As regras da marca
    aplicam-se sempre (WhatsApp 211 45 46 46, sem preços/marcações, sem AURON nas contas Carretos, …).

    Args:
        marca: carretos | auron.
        pedido: o que mudar, nas palavras de quem pediu (ex.: «mais curta», «fala da garantia»).
        conta: opcional; o id de uma rede para mudar só essa (ex.: ig_carretosgroup).
    """
    from ..content import ai
    with connect() as conn:
        lote = _lote(conn)
        if not lote:
            return "Não há conteúdo aberto no «Publicar»."
        accs = _brand_accounts(lote, marca)
        if conta:
            accs = [a for a in accs if a.id == conta]
        if not accs:
            return "Essa marca ou rede não está neste conteúdo (ou não tem acesso a ela)."
        base = (lote["contas"][accs[0].id].get("legenda") if conta else
                ((lote.get("marcas") or {}).get(marca) or {}).get("legenda")) or ""
        res = ai.team_rewrite_brand(accs, base, "", pedido, lote.get("descricao") or "")
        if not res["geral"] and not res["legendas"]:
            return "A IA não devolveu texto. Tente outra vez."
        ch = _changes()
        if not conta:
            lote.setdefault("marcas", {})[marca] = {"legenda": res["geral"] or base}
            ch.setdefault("marcas", {})[marca] = lote["marcas"][marca]["legenda"]
        out, graves = {}, []
        for a in accs:
            text = res["legendas"].get(a.id) or res["geral"]
            if not text:
                continue
            text, _, grave = equipa.apply_rules(a.id, text)
            lote["contas"][a.id].update(legenda=text, propria=bool(conta))   # só uma rede: fica «mudada à mão»
            out[a.id] = text
            graves += [f"{a.name}: {g}" for g in grave]
        equipa.save_lote(conn, lote)
    ch.setdefault("legendas", {}).update(out)
    ch.setdefault("propria", {}).update({a: bool(conta) for a in out})
    return json.dumps({"legendas": out, "por_corrigir": graves}, ensure_ascii=False)


@beta_tool
def melhores_horas(conta: str = "") -> str:
    """Melhores horas para publicar em cada rede marcada (ou numa só), com o porquê: as horas com melhor envolvimento
    médio nos últimos 30 dias (a mesma lógica da hora «Sugerida»). Avisa quando o histórico é fraco.

    Args:
        conta: opcional; o id de uma rede.
    """
    from ..analytics.analyzer import _local
    with connect() as conn:
        lote = _lote(conn)
        ids = ([a for a, c in lote["contas"].items() if c.get("marcada")] if lote else []) or _mine()
        ids = [a for a in ids if a in _mine() and (not conta or a == conta)]
        if not ids:
            return "Essa rede não está entre as suas contas da equipa."
        sug = equipa.suggest_times(conn, ids)
        cutoff = datetime.now(equipa._tz()) - timedelta(days=30)
        out = []
        for a in ids:
            n = sum(1 for r in conn.execute("SELECT published_at FROM metrics WHERE account_id=?", (a,))
                    if (d := _local(r["published_at"] or "")) and d >= cutoff)
            hours = equipa.best_hours(conn, a)
            out.append({"conta": a, "nome": accounts()[a].name, "melhores_horas": hours,
                        "proxima_sugerida": sug.get(a, {}).get("quando", ""), "porque": sug.get(a, {}).get("porque", ""),
                        "publicacoes_30_dias": n,
                        "aviso": "" if n >= MIN_POSTS_OK else
                        f"Histórico fraco: só {n} publicação(ões) com métricas nos últimos 30 dias; a sugestão é "
                        f"pouco fiável."})
    return json.dumps(out, ensure_ascii=False)


@beta_tool
def agendar_quando(horas: dict[str, str] | None = None) -> str:
    """«Agenda assim»: preenche o bloco «Quando» do «Publicar». NÃO publica: quem publica ainda tem de carregar em
    «Publicar em todas». Sem horas, usa a hora sugerida de cada rede marcada.

    Args:
        horas: opcional; {id da conta: "AAAA-MM-DDTHH:MM"} (hora de Lisboa). Vazio = as sugeridas.
    """
    with connect() as conn:
        lote = _lote(conn)
        if not lote:
            return "Não há conteúdo aberto no «Publicar»."
        marked = [a for a, c in lote["contas"].items() if c.get("marcada") and a in _mine()]
        wanted = dict(horas or {}) or {a: lote["contas"][a].get("sugerida") or "" for a in marked}
        now = now_lisbon().replace(tzinfo=None)
        done, bad = {}, []
        for a, v in wanted.items():
            if a not in marked:
                bad.append(f"{a}: não está marcada neste conteúdo")
                continue
            try:
                d = datetime.fromisoformat(str(v)[:16])
            except ValueError:
                bad.append(f"{a}: hora inválida «{v}»")
                continue
            if d < now + timedelta(minutes=10):
                bad.append(f"{a}: {d:%d/%m %H:%M} já passou ou é daqui a menos de 10 minutos")
                continue
            lote["contas"][a]["quando"] = f"{d:%Y-%m-%dT%H:%M}"
            done[a] = lote["contas"][a]["quando"]
        equipa.save_lote(conn, lote)
    _changes().setdefault("quando", {}).update(done)
    txt = ", ".join(f"{accounts()[a].name} {WEEKDAYS_PT[datetime.fromisoformat(v).weekday()][:3]} "
                    f"{datetime.fromisoformat(v):%d/%m %H:%M}" for a, v in done.items())
    return (f"Bloco «Quando» preenchido: {txt or 'nada'}." + (f" Não preenchi: {'; '.join(bad)}." if bad else "") +
            " Ainda NÃO está publicado: falta carregar em «Publicar em todas».")


@beta_tool
def criar_com_rosto(conta: str, tipo: str, tema: str = "", segundos: int = 20, slides: int = 6, modo: str = "",
                    frase: str = "", confirmado: bool = False) -> str:
    """Imagem, carrossel ou vídeo com a VOZ e o ROSTO do David para uma conta da equipa (fal.ai, pago). Primeiro
    chama SEM confirmado para obter o custo e mostra-o; só depois de um «sim» claro chama com confirmado=true.
    O resultado fica no bloco 1 do «Publicar» de quem pediu (com legendas e horas por rever).

    Args:
        conta: id de uma conta da equipa (Carretos Group ou AURON) onde a pessoa pode criar.
        tipo: imagem | carrossel | video.
        tema: tema/cenário (ex.: «o David na oficina a explicar a revisão»).
        segundos: duração do vídeo.
        slides: slides do carrossel (5 a 7).
        modo: vídeo: falar (sobre os vídeos base reais) | falar_foto | narracao | lipsync.
        frase: opcional; o texto exato que o David diz.
        confirmado: true só depois do «sim» ao custo.
    """
    if conta not in _mine():
        return "Essa conta não é uma conta da equipa onde possa criar."
    return rosto_request(conta, tipo, tema, segundos, slides, modo, frase, confirmado, outra_conta_pedida=True,
                         para_equipa=True)


@beta_tool
def estado_tarefas() -> str:
    """As últimas criações desta pessoa nas contas da equipa e o seu estado (e porque falharam)."""
    mine = set(_mine())
    out = []
    with connect() as conn:
        for r in conn.execute("SELECT id, label, status, args, stage, reason, created_at FROM jobs WHERE created_by=? "
                              "ORDER BY id DESC LIMIT 30", (_me().id,)):
            args = json.loads(r["args"] or "[]")
            if "--account" in args and args.index("--account") + 1 < len(args) and \
                    args[args.index("--account") + 1] in mine:
                out.append({"id": r["id"], "label": r["label"], "estado": r["status"], "etapa": r["stage"] or "",
                            "motivo": r["reason"] or "", "criada": r["created_at"]})
    return json.dumps(out[:10], ensure_ascii=False)


# Sem publicar nem aprovar: «Publicar em todas» é sempre o clique de uma pessoa.
TEAM_TOOLS = [ver_conteudo, reescrever_legenda, melhores_horas, agendar_quando, criar_com_rosto, estado_tarefas]

RULES = """REGRAS DA MARCA (em tudo o que escreves para publicar):
- Carretos Group: o único contacto é o WhatsApp 211 45 46 46. Sem preços, sem marcações nem agendamentos (todos os
  caminhos vão para o WhatsApp). Nunca o nome nem links do AURON nas contas do Carretos Group.
- Em todas as contas: nunca «assistente», «agente», «bot» nem «24h»/«24 horas» em textos públicos.
- Peças: «peças Mercedes e peças de qualidade equivalente à original».
- Marcas trabalhadas: Mercedes-Benz, AMG e Smart. Nunca a estrela da Mercedes nem outros logótipos.
- AURON e Carretos Group são marcas separadas: nunca mistures os factos de uma com a outra.
- Não inventes factos: só o que está na descrição do conteúdo ou nas legendas atuais."""


def system(me, lote_id: int | None) -> str:
    now = now_lisbon()
    accs = accounts()
    lines = "\n".join(f"- {a}: {accs[a].name} [{_group_name(accs[a].group)}]" for a in equipa.accounts_for(me))
    return f"""És o agente do «Publicar» do Carretos Studio, a ajudar {me.name} (equipa) a preparar UM conteúdo para
as redes do Carretos Group e do AURON. AGORA: {WEEKDAYS_PT[now.weekday()]}, {now:%d/%m/%Y}, {now:%H:%M} (Lisboa).
Responde em português de Portugal, curto e direto; trata a pessoa por «você».

Contas da equipa onde esta pessoa pode trabalhar (as ÚNICAS de que falas; não existem outras para ti):
{lines or '- (nenhuma)'}
Conteúdo aberto: #{lote_id or '—'} (usa ver_conteudo para o ler).

O que fazes:
- Reescrever a legenda de uma marca ou de uma rede (reescrever_legenda).
- «Melhores horas»: melhores_horas, com o porquê de cada rede; se houver aviso de histórico fraco, diz-o.
- «Agenda assim»: agendar_quando preenche o bloco «Quando». Depois lembra que falta carregar em
  «Publicar em todas».
- Criar com a voz e o rosto do David (criar_com_rosto): mostra SEMPRE o custo e só avança com «sim».
O que NUNCA fazes: publicar, aprovar ou carregar em «Publicar em todas» (não tens essas ferramentas; é sempre a
pessoa). Nunca fales de outras contas além das da lista (nem contas pessoais, nem outras marcas).

{RULES}"""
