"""Agente do dashboard: conversa em português e age sobre o sistema através de ferramentas.

Usa a chave própria das redes sociais (SOCIAL_ANTHROPIC_API_KEY). Pode consultar e alterar a agenda, editar
legendas, pedir relatórios e pôr vídeos/planos a criar na fila de tarefas. NUNCA aprova nem publica sozinho
(Fase 3, 13/12/2026): a ferramenta `aprovar` continua no código mas não está na lista do agente; aprovar é um clique
do David no cartão desta janela (ou em «Pendentes») (ou no cartão de progresso).
Dois contextos, cada um com a sua conversa (tabela chat, coluna contexto):
- «Criar com IA» (espaço do David): TOOLS, a mesma conversa do antigo «Assistente».
- «Publicar» (equipa): TEAM_TOOLS (agente_equipa.py), só as contas do Carretos Group e do AURON.
Não altera o código do sistema nem toca no sistema de avaliações Google.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import anthropic
from anthropic import beta_tool

from contextvars import ContextVar

from ..config import accounts, brand
from ..db import connect, get_post, update_post
from . import jobs

_USER: ContextVar = ContextVar("user", default=None)
_NOTAS: ContextVar = ContextVar("notas", default=None)   # frases que a resposta TEM de levar tal e qual

VOZ_DEFEITO = "voz do David (ElevenLabs), por defeito nesta conta"

STYLE_RULES = """
Escrita das respostas:
- Nunca escrevas ids internos das contas (ex.: ig_davidcarreto, li_carretosgroup): usa sempre o nome que aparece
  no Studio (ex.: «David Carreto (Instagram pessoal)», «Carretos Group (LinkedIn empresa)»). Os ids só servem
  para chamar as ferramentas.
- Tabelas: só quando ajudam, no máximo 3 colunas, células curtas (sem frases longas); a conversa é estreita
  (cerca de 360 px no telemóvel). Explicações vão fora da tabela."""


def _note(text: str) -> None:
    """Junta uma frase que tem de aparecer na resposta final (ex.: a voz usada por defeito no orçamento)."""
    notes = _NOTAS.get()
    if notes is not None and text not in notes:
        notes.append(text)


def humanize(text: str) -> str:
    """Troca os ids internos das contas pelo nome que aparece no Studio (o modelo às vezes escreve-os)."""
    accs = accounts()
    ids = sorted(accs, key=len, reverse=True)
    if not ids:
        return text
    pat = re.compile(r"(?<![\w/.-])`?(" + "|".join(map(re.escape, ids)) + r")`?(?![\w/-])")
    return pat.sub(lambda m: accs[m.group(1)].name, text)


def _me():
    return _USER.get()


def _deny(account_id: str, action: str = "ver") -> str | None:
    me = _me()
    if me is None:
        return "Sem utilizador."
    ok = {"ver": me.can_see, "criar": me.can_create, "aprovar": me.can_approve}[action](account_id)
    return None if ok else f"Não tens permissão para {action} na conta {account_id}."

MODEL = os.environ.get("CARRETOS_MODEL", "claude-opus-5-5")


def _fmt(row) -> dict:
    return {"id": row["id"], "conta": row["account_id"], "quando": (row["scheduled_at"] or "")[:16],
            "estado": row["status"], "formato": row["format"], "tema": row["pillar"], "titulo": row["title"],
            "legenda": (row["caption"] or "")[:300], "tem_media": row["media_ids"] not in (None, "", "[]")}


@beta_tool
def listar_publicacoes(dias: int = 14, estado: str = "", conta: str = "") -> str:
    """Lista publicações agendadas a partir de hoje.

    Args:
        dias: quantos dias para a frente (padrão 14).
        estado: filtrar por estado (idea, draft, approved, published, failed) ou vazio para todos.
        conta: filtrar por id de conta (ex.: ig_davidcarreto) ou vazio para todas.
    """
    with connect() as conn:
        rows = conn.execute("SELECT * FROM posts WHERE scheduled_at >= ? ORDER BY scheduled_at",
                            (date.today().isoformat(),)).fetchall()
    limit = datetime.now().timestamp() + dias * 86400
    me = _me()
    out = [_fmt(r) for r in rows if datetime.fromisoformat(r["scheduled_at"][:19]).timestamp() <= limit
           and (not estado or r["status"] == estado) and (not conta or r["account_id"] == conta)
           and me and me.can_see(r["account_id"])]
    return json.dumps(out[:60], ensure_ascii=False)


@beta_tool
def ver_publicacao(id: int) -> str:
    """Mostra todos os detalhes de uma publicação (legenda completa, guião, hashtags).

    Args:
        id: número da publicação.
    """
    with connect() as conn:
        r = dict(get_post(conn, id))
    if (err := _deny(r["account_id"])):
        return err
    return json.dumps(r, ensure_ascii=False, default=str)


@beta_tool
def reagendar(id: int, quando: str) -> str:
    """Muda a data/hora de uma publicação (só quem pode aprovar na conta).

    Args:
        id: número da publicação.
        quando: data e hora no formato AAAA-MM-DDTHH:MM (hora de Lisboa).
    """
    from ..scheduler import parse_dt
    with connect() as conn:
        if (err := _deny(get_post(conn, id)["account_id"], "aprovar")):   # agendar é de quem aprova
            return err
        update_post(conn, id, _by=_me().id, scheduled_at=parse_dt(quando).isoformat())
    return f"Publicação #{id} reagendada para {quando}"


@beta_tool
def alterar_legenda(id: int, legenda: str) -> str:
    """Substitui a legenda de uma publicação.

    Args:
        id: número da publicação.
        legenda: nova legenda completa.
    """
    with connect() as conn:
        acc = get_post(conn, id)["account_id"]
        if (err := _deny(acc, "criar")):
            return err
        update_post(conn, id, _by=_me().id, caption=legenda)
    return f"Legenda da publicação #{id} atualizada"


@beta_tool
def aprovar(id: int) -> str:
    """Aprova uma publicação para sair automaticamente à hora marcada (só se o David pediu).

    Args:
        id: número da publicação.
    """
    from ..scheduler import approval_problems
    with connect() as conn:
        row = get_post(conn, id)
        if (err := _deny(row["account_id"], "aprovar")):
            return err
        problems = approval_problems(conn, row)
        if problems:
            return f"Não aprovada: {', '.join(problems)}"
        update_post(conn, id, _by=_me().id, status="approved", error=None, approved_by=_me().id)
    return f"Publicação #{id} aprovada"


@beta_tool
def rejeitar(id: int) -> str:
    """Rejeita uma publicação (não será publicada).

    Args:
        id: número da publicação.
    """
    with connect() as conn:
        if (err := _deny(get_post(conn, id)["account_id"], "aprovar")):
            return err
        update_post(conn, id, _by=_me().id, status="rejected", approved_by=_me().id)
    return f"Publicação #{id} rejeitada"


@beta_tool
def listar_musicas(categoria: str = "", n: int = 6) -> str:
    """Lista músicas da biblioteca do Studio (🎵 Música) para o David escolher: id, título, categoria, BPM,
    duração e o link para ouvir. Usa-a quando ele quer escolher a música de um vídeo ou de uma story.

    Args:
        categoria: impacto (batida forte, 120–150 BPM) | calma (piano, ambiente) | outras | vazio = todas.
        n: quantas mostrar (padrão 6).
    """
    from ..media import music_library as ml
    cat = (categoria or "").strip().lower()
    if cat and cat not in ml.CATEGORIES:
        return f"Categoria desconhecida. Opções: {', '.join(ml.CATEGORIES)}."
    opts = ml.options(cat, max(1, min(20, int(n or 6))))
    if not opts:
        return "Ainda não há músicas nessa categoria (🎵 Música → carregar faixas livres de direitos)."
    return json.dumps(opts, ensure_ascii=False)


def _music_ok(musica: str) -> str | None:
    """Confirma que a escolha de música existe (faixa, categoria, auto ou nenhuma); None = ok."""
    if not musica:
        return None
    from ..media import music_library as ml
    low = musica.strip().lower()
    if low in ("auto",) or low in ml.NONE_WORDS or low in ml.CATEGORIES or ml.get_track(musica.strip()):
        return None
    return f"Não encontrei a música «{musica}». Usa listar_musicas para ver as opções (id da faixa ou categoria)."


@beta_tool
def criar_video(conta: str, tema: str, segundos: int = 35, data_hora: str = "", musica: str = "") -> str:
    """Põe na fila a criação de um vídeo do zero (guião IA + fotos/vídeos do David + texto + música).

    Args:
        conta: id da conta (ex.: ig_davidcarreto).
        tema: tema ou mensagem do vídeo, em português.
        segundos: duração aproximada.
        data_hora: opcional, AAAA-MM-DDTHH:MM para agendar já.
        musica: opcional: id de uma faixa (de listar_musicas), uma categoria (impacto | calma | outras),
            "nenhuma" (sem música) ou vazio (automática).
    """
    if (err := _music_ok(musica)):
        return err
    if conta not in accounts():
        return f"Conta desconhecida. Opções: {', '.join(_me().creatable_accounts)}"
    if (err := _deny(conta, "criar")):
        return err
    from ..media import rosto, stock
    if conta in rosto.PERSONAL and not stock.own_media():
        from ..cli import no_own_media_message
        return no_own_media_message(accounts()[conta], segundos) + (
            " Se o David quiser, usa a ferramenta criar_com_rosto (mostra o custo e pede confirmação).")
    args = ["--account", conta, "--topic", tema, "--seconds", str(segundos)]
    if data_hora:
        args += ["--schedule", data_hora]
    if musica:
        args += ["--music", musica.strip()]
    job = jobs.enqueue("create-video", args, f"Vídeo: {tema[:60]}", user_id=_me().id)
    return f"Tarefa #{job} criada: o vídeo aparece no cartão desta janela (e em «Pendentes») daqui a alguns minutos."


@beta_tool
def planear_semana(inicio: str = "", contas: str = "", semanas: int = 1) -> str:
    """Cria a agenda de 1 a 5 semanas (slots com vídeos, imagens e carrosséis, conforme a estratégia de cada
    conta) e põe a IA a escrever os conteúdos. Para «um plano de 30 dias» usa semanas=4 (ou 5).

    Args:
        inicio: data AAAA-MM-DD (padrão: amanhã).
        contas: ids separados por vírgula, ou vazio para todas.
        semanas: quantas semanas de uma vez (1 a 5).
    """
    semanas = max(1, min(5, int(semanas or 1)))
    args = ["--days", str(7 * semanas)] + (["--start", inicio] if inicio else [])
    me = _me()
    acc = [c.strip() for c in contas.split(",") if c.strip()] or me.creatable_accounts
    acc = [a for a in acc if me.can_create(a)]
    if not acc:
        return "Não tens contas onde possas criar."
    args += ["--accounts", *acc]
    j1 = jobs.enqueue("plan", args, f"Planear {semanas} semana(s)", user_id=me.id)
    j2 = jobs.enqueue("generate", ["--accounts", *acc], f"Escrever conteúdos ({semanas} semana(s))", user_id=me.id)
    return (f"Tarefas #{j1} (agenda de {semanas} semana(s)) e #{j2} (conteúdos) criadas. Os vídeos/imagens de cada "
            f"publicação planeada criam-se depois com o piloto automático ou um a um.")


@beta_tool
def relatorio(dias: int = 30) -> str:
    """Resumo de desempenho por conta (envolvimento, melhores horas, temas e publicações de topo).

    Args:
        dias: período em dias.
    """
    from ..analytics.analyzer import summary
    with connect() as conn:
        return json.dumps([summary(conn, a, dias) for a in _me().visible_accounts], ensure_ascii=False)


@beta_tool
def estado_tarefas() -> str:
    """Mostra as últimas tarefas da fila (vídeos a criar, planos) e o seu estado."""
    with connect() as conn:
        rows = conn.execute("SELECT id, label, status, post_id, created_at, reason FROM jobs WHERE created_by=? "
                            "ORDER BY id DESC LIMIT 10", (_me().id,))
        # «motivo»: porque falhou (ou avisos de uma tarefa pronta), numa frase clara
        return json.dumps([{**{k: r[k] for k in ("id", "label", "status", "post_id", "created_at")},
                            "motivo": r["reason"] or ""} for r in rows], ensure_ascii=False)


@beta_tool
def analisar_conta(conta: str, dias: int = 90) -> str:
    """Analisa uma conta: top 10 por visualizações (90 dias) e top por envolvimento, melhores horas e formatos.
    Usa os dois tops para propor ideias.

    Args:
        conta: id da conta (ex.: ig_davidcarreto).
        dias: período em dias (90 por omissão).
    """
    from ..analytics.analyzer import engagement, summary
    if conta not in accounts():
        return f"Conta desconhecida. Opções: {', '.join(_me().visible_accounts)}"
    if (err := _deny(conta)):
        return err
    cutoff = (datetime.now() - timedelta(days=dias)).isoformat()
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT remote_id, published_at, format, caption, views, reach, likes, comments, shares, saves FROM metrics "
            "WHERE account_id=? AND published_at >= ?", (conta, cutoff[:10]))]
        resumo = summary(conn, conta, dias)
    def item(r):
        return {"data": (r["published_at"] or "")[:10], "formato": r["format"], "texto": (r["caption"] or "")[:120],
                "visualizacoes": r["views"], "gostos": r["likes"], "comentarios": r["comments"],
                "partilhas": r["shares"], "envolvimento_pct": round(engagement(r) * 100, 2)}
    top_views = sorted(rows, key=lambda r: r["views"] or 0, reverse=True)[:10]
    top_eng = sorted([r for r in rows if (r["views"] or r["reach"])], key=engagement, reverse=True)[:10]
    return json.dumps({"conta": conta, "dias": dias, "publicacoes": len(rows),
                       "top10_visualizacoes": [item(r) for r in top_views],
                       "top10_envolvimento": [item(r) for r in top_eng],
                       "melhores_horas": resumo.get("best_times"), "melhores_dias": resumo.get("best_weekdays"),
                       "envolvimento_por_formato": resumo.get("engagement_by_format_pct")}, ensure_ascii=False)


@beta_tool
def criar_carrossel(conta: str, tema: str, slides: int = 6, com_rosto: bool = False, confirmado: bool = False,
                    tom: str = "", com_texto: bool = False, estilo_texto: str = "", ajustes_texto: str = "",
                    texto_slides: str = "") -> str:
    """Cria um carrossel de 5–7 slides em rascunho. Sem rosto: slides de texto com a identidade visual da conta
    (sem custo do fal.ai). Com rosto: fotos geradas do David (fal.ai, custo por imagem): só depois de mostrares o
    custo e o David confirmar (confirmado=true).

    Args:
        conta: id da conta.
        tema: tema do carrossel.
        slides: número de slides (5 a 7).
        com_rosto: true para fotos do David geradas por IA (fal.ai).
        confirmado: true só depois de o David aceitar o custo estimado.
        tom: com rosto: escuro | claro | cor (vazio = o da conta; «Escuro premium» = escuro; «cor» só quando o David pede ou o tema pede uma cor intencional).
        com_texto: com rosto: cada slide leva a sua frase POR CIMA (só se o David pedir; precisa de estilo_texto).
        estilo_texto: o estilo ESCOLHIDO pelo David (estilos_texto).
        ajustes_texto: opcional, JSON com campos a mudar.
        texto_slides: contas pessoais: sim | nao | vazio (= automático: informativo leva letra branca, de imagem fica
            limpo).
    """
    if conta not in accounts():
        return f"Conta desconhecida. Opções: {', '.join(_me().creatable_accounts)}"
    if (err := _deny(conta, "criar")):
        return err
    slides = max(5, min(7, int(slides or 6)))
    if com_rosto:
        return rosto_request(conta, "carrossel", tema, slides=slides, confirmado=confirmado, tom=tom,
                             com_texto=com_texto, estilo_texto=estilo_texto, ajustes_texto=ajustes_texto,
                             texto_slides=texto_slides)
    job = jobs.enqueue("carrossel-tema", ["--account", conta, "--topic", tema, "--slides", str(slides)],
                       f"Carrossel: {tema[:60]}", user_id=_me().id)
    return f"Tarefa #{job} criada: o carrossel de {slides} slides aparece no cartão desta janela (e em «Pendentes») dentro de 1–2 minutos."


class RostoRecusa(Exception):
    """Pedido com o rosto que não pode seguir (mensagem pronta a mostrar)."""


def rosto_quote(conta: str, tipo: str, tema: str = "", segundos: int = 20, slides: int = 6, modo: str = "",
                frase: str = "", explicit: bool = False, enquadramento: str = "", movimento: str = "misto",
                tom: str = "", estilo_json: str = "") -> dict:
    """Custo estimado e argumentos da tarefa «rosto-criar» (agente e formulário de «Criar com IA»).
    Devolve {"usd", "desc", "args", "label"}; levanta RostoRecusa com a explicação."""
    from ..media import fal, fal_video, rosto
    if not rosto.allowed_account(conta, explicit):
        raise RostoRecusa(f"{conta} não é uma conta pessoal do David: só gero com o rosto dele lá se ele pedir "
                          f"explicitamente (nesse caso repete com outra_conta_pedida=true).")
    if not fal.configured():
        raise RostoRecusa("O fal.ai ainda não está ligado (falta a chave em ⚙ Definições).")
    if not rosto.ready():
        raise RostoRecusa("O rosto do David ainda não está treinado: abre ⚙ Definições → Voz e rosto, carrega "
                          "15–25 fotos e treina.")
    try:
        rosto.check_request(f"{tema} {frase}")
    except rosto.RostoError as exc:
        raise RostoRecusa(str(exc)) from exc
    from ..cli import default_face_mode
    modo = default_face_mode(conta, modo)
    movimento = movimento if movimento in ("misto", "parado", "a caminhar") else "misto"
    if tipo == "video":
        from ..media import voice
        acc = rosto.face_account(accounts()[conta])   # equipa sem voz definida: a voz do David por defeito
        if conta not in rosto.PERSONAL and voice.narrator(acc.narrator).get("engine") != "elevenlabs":
            raise RostoRecusa(f"A conta {acc.name} não tem a voz do David (ElevenLabs) definida em Contas: escolhe "
                              f"a voz dele nessa conta antes de criar vídeos com o rosto.")
        if modo == "falar":
            from ..media import base_videos
            if not base_videos.approved():
                raise RostoRecusa(fal_video.no_base_message(segundos) + (" Pergunta qual prefere (modo=narracao ou "
                                                                         "modo=falar_foto) e mostra o custo antes."))
            est = fal_video.estimate_base(segundos)
            desc = (f"«Eu a falar» de ~{est['segundos']} s sobre os vídeos base reais do David (lip-sync "
                    f"vídeo-para-vídeo com a voz ElevenLabs da conta, {est['planos']} plano(s))")
        elif modo == "falar_foto":
            est = fal_video.estimate_talking(segundos, movimento)
            desc = (f"«Eu a falar» a partir de foto, ~{est['segundos']} s, {est['planos']} plano(s) "
                    f"({', '.join(est['movimentos'])}); menos natural do que com os vídeos base")
        elif modo == "lipsync":
            est = fal_video.estimate_lipsync(fal_video.estimate_words(frase))
            desc = f"vídeo lip-sync de ~{est['segundos']} s"
        else:
            est = fal_video.estimate_narration(segundos)
            desc = f"vídeo de ~{segundos} s com narração ({est['clipes']} clipe(s) Kling sem som + voz ElevenLabs)"
        usd = est["usd_total"]
        if rosto.team_default_voice(accounts()[conta]):
            desc += f"; {VOZ_DEFEITO}"
    elif tipo in ("imagem", "carrossel"):
        n = 1 if tipo == "imagem" else max(5, min(7, int(slides or 6)))
        usd, desc = rosto.image_estimate(n), (f"{n} imagem(ns) com o rosto")
    else:
        raise RostoRecusa("tipo tem de ser imagem, carrossel ou video")
    try:
        fal.check_budget(usd)
    except fal.FalError as exc:
        raise RostoRecusa(str(exc)) from exc
    if tipo == "video" and modo == "lipsync" and not frase:
        raise RostoRecusa("Falta a frase que o David diz para a câmara.")
    args = ["--account", conta, "--kind", tipo, "--topic", tema, "--seconds", str(segundos), "--slides", str(slides),
            "--mode", modo, "--movimento", movimento]
    args += (["--phrase", frase] if frase else []) + (["--explicit"] if explicit else [])
    if enquadramento in rosto.FRAMING:
        args += ["--framing", "americano" if (modo in ("lipsync", "falar") and enquadramento == "corpo")
                 else enquadramento]
    if tipo in ("imagem", "carrossel"):
        from .. import style as _st
        t = _st.tone_of(tom) if (tom or "").strip() else ""
        if t in ("escuro", "claro", "cor"):
            args += ["--tone", t]
        if estilo_json:
            args += ["--text-style", estilo_json]
    st = fal.status()
    return {"usd": usd, "desc": desc, "args": args, "spent": st["spent"], "cap": st["cap"],
            "label": f"{tipo.capitalize()} com o rosto: {(tema or frase)[:50]}"}


def rosto_request(conta: str, tipo: str, tema: str = "", segundos: int = 20, slides: int = 6,
                  modo: str = "", frase: str = "", confirmado: bool = False,
                  outra_conta_pedida: bool = False, enquadramento: str = "", movimento: str = "misto",
                  para_equipa: bool = False, tom: str = "", com_texto: bool = False, estilo_texto: str = "",
                  ajustes_texto: str = "", texto_slides: str = "") -> str:
    """Lógica de criar_com_rosto (também usada por criar_carrossel e pelo agente da equipa)."""
    if conta not in accounts():
        return f"Conta desconhecida. Opções: {', '.join(_me().creatable_accounts)}"
    if (err := _deny(conta, "criar")):
        return err
    estilo_json = ""
    if com_texto and tipo in ("imagem", "carrossel"):
        with connect() as conn:
            style, err = _style_or_ask(conn, estilo_texto, ajustes_texto, conta)
        if err:
            return err
        estilo_json = json.dumps(style, ensure_ascii=False)
    try:
        q = rosto_quote(conta, tipo, tema, segundos, slides, modo, frase, outra_conta_pedida, enquadramento, movimento,
                        tom, estilo_json)
    except RostoRecusa as exc:
        return str(exc)
    if VOZ_DEFEITO in q["desc"]:
        _note(f"Voz: {VOZ_DEFEITO}.")
    if not confirmado:
        return (f"Custo estimado: {q['usd']:.2f} USD ({q['desc']}). Gasto do fal.ai este mês: {q['spent']:.2f} de "
                f"{q['cap']:.2f} USD. Mostra o custo e pergunta se confirma; só com «sim» chama outra vez com "
                f"confirmado=true.")
    ts_ = (texto_slides or "").strip().lower().replace("não", "nao")
    extra_args = ["--slide-text", ts_] if tipo == "carrossel" and ts_ in ("sim", "nao") else []
    job = jobs.enqueue("rosto-criar", q["args"] + extra_args + (["--para-equipa"] if para_equipa else []), q["label"],
                       user_id=_me().id)
    where = ("fica no bloco 1 do «Publicar» de quem pediu quando acabar" if para_equipa else
             "aparece no cartão desta janela (e em «Pendentes») com o custo real")
    return (f"Tarefa #{job} criada (custo estimado {q['usd']:.2f} USD): {where}. O cartão de progresso mostra as "
            f"etapas e o tempo que falta.")



@beta_tool
def criar_com_rosto(conta: str, tipo: str, tema: str = "", segundos: int = 20, slides: int = 6,
                    modo: str = "", frase: str = "", confirmado: bool = False,
                    outra_conta_pedida: bool = False, enquadramento: str = "", movimento: str = "misto",
                    tom: str = "", com_texto: bool = False, estilo_texto: str = "", ajustes_texto: str = "",
                    texto_slides: str = "") -> str:
    """Imagem, carrossel ou vídeo com o ROSTO do David gerado no fal.ai (pago). Primeiro chama SEM confirmado para
    obter o custo estimado e mostra-o ao David; só com «sim» chama com confirmado=true.

    Args:
        conta: id da conta (por omissão só as pessoais do David: ig/fb/tt/li_davidcarreto e fb_davidpagina).
        tipo: imagem | carrossel | video.
        tema: tema/cenário (ex.: «eu na oficina a falar de risco»).
        segundos: duração do vídeo (ex.: 20).
        slides: slides do carrossel (5 a 7).
        modo: falar («Eu a falar» sobre os VÍDEOS BASE reais do David, com a boca sincronizada; POR OMISSÃO nas
            contas pessoais e sempre que o pedido é um vídeo do David na primeira pessoa; sem vídeos base aprovados
            devolve as alternativas) | falar_foto (a partir de foto, menos natural) | narracao (voz por cima das
            cenas, só se o David pedir) | lipsync (uma frase curta a partir de foto, até 15 s).
        frase: opcional; o texto exato que o David quer dizer (vazio = a IA escreve o guião a partir do tema).
        confirmado: true só depois de o David aceitar o custo.
        outra_conta_pedida: true só se o David pediu explicitamente uma conta que não é pessoal.
        enquadramento: corpo | americano (por omissão a falar) | meio | rosto. A falar, corpo passa a americano.
        movimento: no modo falar: misto (planos parado e a caminhar alternados, por omissão) | parado | a caminhar.
        tom: imagem/carrossel: escuro | claro | cor (vazio = o da conta; «Escuro premium» = escuro por omissão; «cor» = uma cor intencional e elegante).
        com_texto: imagem/carrossel: cada imagem leva a sua frase POR CIMA (só se o David pedir; precisa de
            estilo_texto escolhido por ele).
        estilo_texto: o estilo ESCOLHIDO pelo David (estilos_texto); vazio com com_texto = devolve a pergunta.
        ajustes_texto: opcional, JSON com campos a mudar.
        texto_slides: carrossel nas contas pessoais: sim | nao | vazio (= automático: informativo leva letra branca).
    """
    return rosto_request(conta, tipo, tema, segundos, slides, modo, frase, confirmado, outra_conta_pedida,
                         enquadramento, movimento, tom=tom, com_texto=com_texto, estilo_texto=estilo_texto,
                         ajustes_texto=ajustes_texto, texto_slides=texto_slides)


@beta_tool
def listar_videos_gravados(dias: int = 30, tipo: str = "todos") -> str:
    """Lista os vídeos E as fotos carregados pelo David no Studio (Criar; ficam no servidor em
    data/uploads/<data_hora>/), para editar ou montar como Reel/Short/TikTok com o som original.

    Args:
        dias: carregados nos últimos N dias.
        tipo: "todos", "videos" ou "fotos".
    """
    from ..media.montage_mixed import uploads_list
    limit = datetime.now().timestamp() - dias * 86400
    kind = {"videos": "video", "vídeos": "video", "fotos": "image"}.get(tipo, "any")
    out = []
    for u in uploads_list(kind):
        mt = Path(u["path"]).stat().st_mtime
        if mt < limit:
            break
        out.append({"ficheiro": u["ficheiro"], "tipo": u["tipo"], "mb": u["mb"],
                    "carregado": datetime.fromtimestamp(mt).strftime("%d/%m %H:%M")})
        if len(out) >= 40:
            break
    return json.dumps(out, ensure_ascii=False)


@beta_tool
def editar_video_gravado(conta: str, ficheiro: str, segundos: int = 45, estilo_legendas: str = "",
                         ajustes_legendas: str = "", sem_legendas: bool = False) -> str:
    """Monta um vídeo gravado pelo David como Reel/Short/TikTok: mantém o SOM ORIGINAL (a voz real dele, sem
    locução por cima), legendas automáticas em português NO ESTILO QUE ELE ESCOLHER e corta o início/fim mortos
    e as pausas.

    Args:
        conta: id da conta.
        ficheiro: o ficheiro como aparece em listar_videos_gravados (pasta/nome.mp4).
        segundos: duração máxima aproximada.
        estilo_legendas: o estilo ESCOLHIDO pelo David (estilos_texto); vazio = devolve a pergunta.
        ajustes_legendas: opcional, JSON com campos a mudar.
        sem_legendas: true se o David não quiser legendas.
    """
    from ..config import DATA_DIR
    if conta not in accounts():
        return f"Conta desconhecida. Opções: {', '.join(_me().creatable_accounts)}"
    if (err := _deny(conta, "criar")):
        return err
    parts = [p for p in ficheiro.replace("\\", "/").split("/") if p and p not in (".", "..")][-2:]
    path = DATA_DIR / "uploads" / "/".join(parts)
    if len(parts) != 2 or not path.is_file():
        return "Não encontrei esse vídeo (usa listar_videos_gravados; carrega-o em Criar → «Editar o meu vídeo»)."
    extra_args = ["--no-subs"]
    if not sem_legendas:
        with connect() as conn:
            style, err = _style_or_ask(conn, estilo_legendas, ajustes_legendas, conta)
        if err:
            return err
        extra_args = ["--text-style", json.dumps(style, ensure_ascii=False)]
    job = jobs.enqueue("edit-video", [str(path), "--account", conta, "--seconds", str(segundos), *extra_args],
                       f"Montar vídeo gravado: {parts[1][:40]}", user_id=_me().id)
    return f"Tarefa #{job} criada: o vídeo montado (som original + legendas) aparece no cartão desta janela (e em «Pendentes»)."


@beta_tool
def montar_clips(conta: str, ficheiros: list[str], segundos: int = 0, musica: bool = True, objetivo: str = "") -> str:
    """Junta 3 a 8 vídeos e fotos do David (pela ordem dada) num só Reel/Short/TikTok 9:16: som original dos
    vídeos que o têm (os sem som entram em silêncio), fotos com 2–3 s e zoom lento, fundidos simples, legendas onde
    há voz e música opcional por baixo. Fica em rascunho no cartão desta janela (ou em «Pendentes»), sem data. Sem custo externo.

    Args:
        conta: id da conta.
        ficheiros: 3 a 8 ficheiros como aparecem em listar_videos_gravados (pasta/nome), pela ordem da montagem.
        segundos: duração máxima (0 = soma das peças, dentro do limite da rede).
        musica: música por baixo (true/false).
        objetivo: ideia para o título e a legenda (opcional).
    """
    from ..media.montage_mixed import MAX_ITEMS, MIN_ITEMS, is_image, resolve_upload
    if conta not in accounts():
        return f"Conta desconhecida. Opções: {', '.join(_me().creatable_accounts)}"
    if (err := _deny(conta, "criar")):
        return err
    if not MIN_ITEMS <= len(ficheiros or []) <= MAX_ITEMS:
        return f"A montagem junta {MIN_ITEMS} a {MAX_ITEMS} vídeos e fotos (recebi {len(ficheiros or [])})."
    paths, missing = [], []
    for f in ficheiros:
        parts = [p for p in str(f).replace("\\", "/").split("/") if p and p not in (".", "..")][-2:]
        p = resolve_upload("/".join(parts))
        (paths if p else missing).append(str(p) if p else str(f))
    if missing:
        return "Não encontrei: " + ", ".join(missing) + " (usa listar_videos_gravados)."
    if all(is_image(p) for p in paths):
        return "Preciso de pelo menos um vídeo (só fotos: usa criar_carrossel)."
    args = [*paths, "--account", conta]
    if segundos:
        args += ["--seconds", str(int(segundos))]
    if not musica:
        args.append("--no-music")
    if objetivo:
        args += ["--goal", objetivo[:300]]
    n_f = sum(is_image(p) for p in paths)
    job = jobs.enqueue("montagem-mista", args, f"Montagem: {len(paths) - n_f} vídeos + {n_f} fotos", user_id=_me().id)
    return (f"Tarefa #{job} criada: a montagem ({len(paths)} peças, sem custo externo) aparece no cartão desta janela (e em «Pendentes»), "
            "sem data. Se algum vídeo não tiver som, entra sem legendas e o aviso fica em Tarefas.")


def _resolve_list(ficheiros: list[str]) -> tuple[list[str], list[str]]:
    from ..media.montage_mixed import resolve_upload
    paths, missing = [], []
    for f in ficheiros or []:
        parts = [p for p in str(f).replace("\\", "/").split("/") if p and p not in (".", "..")][-2:]
        p = resolve_upload("/".join(parts))
        (paths if p else missing).append(str(p) if p else str(f))
    return paths, missing


@beta_tool
def planear_cortes(conta: str, ficheiros: list[str], segundos: int = 25, som: str = "musica",
                   objetivo: str = "") -> str:
    """EDIÇÃO COM CORTES NA BATIDA de 2–12 vídeos e fotos do David (ex.: «junta os vídeos do jantar com cortes
    rápidos e música forte, 25 s»): música da categoria «Impacto» (120–150 BPM, começa no momento forte), cada
    corte com 2 ou 4 batidas (os 2–3 primeiros com 2), trechos com o melhor movimento e nitidez, fotos 2 batidas
    com zoom, final no fecho de uma frase musical. 1.º passo: faz o PLANO (tarefa em segundo plano); depois
    mostra-o com ver_plano_cortes e só cria o vídeo com criar_video_do_plano, depois de o David confirmar.
    Sem custo externo.

    Args:
        conta: id da conta.
        ficheiros: ficheiros como aparecem em listar_videos_gravados (pasta/nome), pela ordem desejada.
        segundos: duração total pedida (8–90).
        som: "musica" (só música, recomendado e por omissão) ou "voz" (música + voz original em no máximo 2
            cortes de 3–4 s com frases completas). Usa "voz" só se o David pedir a voz/o som original.
        objetivo: ideia para o título/legenda (opcional; inclui aqui o local/atividade só se o David os disser).
    """
    if conta not in accounts():
        return f"Conta desconhecida. Opções: {', '.join(_me().creatable_accounts)}"
    if (err := _deny(conta, "criar")):
        return err
    if not 2 <= len(ficheiros or []) <= 12:
        return f"A edição com cortes junta 2 a 12 vídeos e fotos (recebi {len(ficheiros or [])})."
    paths, missing = _resolve_list(ficheiros)
    if missing:
        return "Não encontrei: " + ", ".join(missing) + " (usa listar_videos_gravados)."
    from ..media.montage_mixed import is_image
    if all(is_image(p) for p in paths):
        return "Preciso de pelo menos um vídeo (só fotos: usa criar_carrossel)."
    som = "voz" if som == "voz" else "musica"
    args = [*paths, "--account", conta, "--seconds", str(max(8, min(90, int(segundos or 25)))), "--som", som]
    if objetivo:
        args += ["--goal", objetivo[:300]]
    job = jobs.enqueue("plano-cortes", args, f"Plano de cortes: {len(paths)} peças, {segundos} s", user_id=_me().id)
    return (f"Tarefa #{job}: a analisar os clipes e a fazer o plano de cortes na batida (1–3 min; som: "
            f"{'música + voz original' if som == 'voz' else 'só música'}; música «Impacto»). Quando estiver pronta "
            "(estado_tarefas), mostra o plano ao David com ver_plano_cortes e pergunta se cria o vídeo.")


@beta_tool
def ver_plano_cortes(plano: int = 0) -> str:
    """Mostra um plano de cortes (peça, de–até, duração, total). plano=0: o último do David.

    Args:
        plano: número do plano (0 = o mais recente).
    """
    from ..media import smart_cuts as sc
    p = sc.load_plan(plano) if plano else sc.latest_plan(_me().id)
    if not p:
        return "Ainda não há plano de cortes pronto (vê estado_tarefas)."
    if (err := _deny(p["conta"], "criar")):
        return err
    return (f"Plano de cortes #{p['id']} (conta {p['conta']}):\n" + sc.plan_table(p)
            + "".join(f"\n⚠ {w}" for w in p.get("warnings", []))
            + f"\nPágina: /montagem/plano/{p['id']}")


@beta_tool
def criar_video_do_plano(plano: int) -> str:
    """Cria o vídeo a partir de um plano de cortes já mostrado e confirmado pelo David. Rascunho em «Para
    aprovar», sem data. Sem custo externo.

    Args:
        plano: número do plano de cortes.
    """
    from ..media import smart_cuts as sc
    p = sc.load_plan(plano)
    if not p:
        return f"O plano #{plano} não existe."
    if (err := _deny(p["conta"], "criar")):
        return err
    args = ["--plan", str(plano), "--account", p["conta"]]
    if not p.get("track"):
        args.append("--no-music")
    job = jobs.enqueue("montagem-cortes", args, f"Montagem com cortes (plano #{plano}, {p['total']:.0f} s)",
                       user_id=_me().id)
    return f"Tarefa #{job}: o vídeo com {len(p['cuts'])} cortes ({p['total']:.0f} s) aparece no cartão desta janela (e em «Pendentes»), sem data."


@beta_tool
def trocar_musica_plano(plano: int, faixa: str = "") -> str:
    """Troca a música de um plano de cortes: sem «faixa», lista 3 alternativas da categoria «Impacto»; com o id
    da faixa, recalcula o plano para a nova batida.

    Args:
        plano: número do plano de cortes.
        faixa: id da faixa escolhida (das alternativas); vazio para ver as alternativas.
    """
    from ..media import music_library as ml, smart_cuts as sc
    p = sc.load_plan(plano)
    if not p:
        return f"O plano #{plano} não existe."
    if (err := _deny(p["conta"], "criar")):
        return err
    if not faixa:
        alts = ml.alternatives((p.get("track") or {}).get("id", ""), 3)
        return json.dumps([{"faixa": t["id"], "titulo": t["title"], "bpm": round(t["bpm"]),
                            "ouvir": f"/musica/ouvir/{t['id']}"} for t in alts], ensure_ascii=False)
    t = ml.get_track(faixa)
    if not t:
        return "Faixa desconhecida (usa trocar_musica_plano sem faixa para ver as alternativas)."
    try:
        new = sc.replan(p, track=ml.ensure_analysed(t))
    except Exception as exc:  # noqa: BLE001
        return f"Não consegui recalcular já ({exc}); refaz o plano com planear_cortes."
    sc.save_plan(new, plano)
    return "Plano recalculado para a nova batida:\n" + sc.plan_table(new)


STORY_PLATFORMS = ("instagram", "facebook_page")


def story_request(conta: str, texto: str, fundo: str = "marca", posicao: str = "meio", foto: str = "",
                  publicacao: int = 0, cena: str = "", data_hora: str = "", confirmado: bool = False,
                  feed: bool = False, outra_conta_pedida: bool = False, musica: str = "",
                  segundos: int = 15) -> str:
    """Lógica de criar_story e de por_texto_em_imagem (põe a tarefa «story» na fila)."""
    from ..media import story
    if conta not in accounts():
        return f"Conta desconhecida. Opções: {', '.join(_me().creatable_accounts)}"
    if (err := _deny(conta, "criar")):
        return err
    acc = accounts()[conta]
    if not feed and acc.platform not in STORY_PLATFORMS:
        return (f"{acc.name}: o Studio só faz stories para o Instagram e as Páginas de Facebook "
                "(o perfil pessoal do Facebook, o TikTok e o LinkedIn não têm stories por API).")
    texto = (texto or "").strip()
    if not texto:
        return "Falta o texto que vai na imagem."
    if data_hora and (err := _deny(conta, "aprovar")):
        return "Só quem aprova nesta conta pode agendar: crio sem data (chama outra vez sem data_hora)."
    pos = story.normalize_position(posicao)
    args = ["--account", conta, "--text", texto[:400], "--position", pos]
    fundo = (fundo or "marca").strip().lower()
    label = ("Texto na imagem" if feed else "Story") + f": {texto[:50]}"
    if feed:
        from .. import style
        if style.is_dark(conta):
            return (f"{acc.name} usa o estilo «{style.LABEL}»: no feed não vai texto por cima da imagem. "
                    "Faz antes uma story com este texto (criar_story ou por_texto_em_imagem como story).")
        args.append("--feed")
    if fundo == "publicacao" or publicacao:
        if not publicacao:
            return "Diz o número da publicação de onde vem a imagem (publicacao=#id)."
        with connect() as conn:
            row = get_post(conn, int(publicacao))
        if not row:
            return f"A publicação #{publicacao} não existe."
        if (err := _deny(row["account_id"])):
            return err
        args += ["--post", str(int(publicacao))]
    elif fundo == "foto":
        from ..media.montage_mixed import is_image, resolve_upload
        parts = [p for p in str(foto).replace("\\", "/").split("/") if p and p not in (".", "..")][-2:]
        p = resolve_upload("/".join(parts))
        if not p or not is_image(str(p)):
            return "Não encontrei essa fotografia (usa listar_videos_gravados com tipo=fotos)."
        args += ["--photo", "/".join(parts)]
    elif fundo == "ia":
        from ..media import fal, rosto
        if not (cena or "").strip():
            return "Para o fundo gerado no fal.ai preciso da cena (ex.: «eu cansado no sofá de casa, luz baixa»)."
        if not rosto.allowed_account(conta, outra_conta_pedida):
            return (f"{acc.name} não é uma conta pessoal do David: só gero com o rosto dele lá se ele pedir "
                    "explicitamente (nesse caso repete com outra_conta_pedida=true).")
        if not fal.configured():
            return "O fal.ai ainda não está ligado (falta a chave em ⚙ Definições)."
        if not rosto.ready():
            return "O rosto do David ainda não está treinado (⚙ Definições → Voz e rosto)."
        try:
            rosto.check_request(cena)
            usd = rosto.image_estimate(1, 1080, 1920)
            fal.check_budget(usd)
        except (rosto.RostoError, fal.FalError) as exc:
            return str(exc)
        if not confirmado:
            st = fal.status()
            return (f"Custo estimado: {usd:.2f} USD (1 imagem 9:16 com o rosto do David, fal.ai). Gasto do fal.ai "
                    f"este mês: {st['spent']:.2f} de {st['cap']:.2f} USD. Mostra o custo e pergunta se confirma; só "
                    "com «sim» chama outra vez com confirmado=true.")
        args += ["--scene", cena.strip()[:300]] + (["--explicit"] if outra_conta_pedida else [])
    elif fundo != "marca":
        return "fundo tem de ser: marca, foto, publicacao ou ia."
    if data_hora:
        args += ["--schedule", data_hora]
    from ..media import music_library as ml
    com_musica = bool(musica) and not feed and musica.strip().lower() not in ml.NONE_WORDS
    if com_musica:
        if (err := _music_ok(musica)):
            return err
        args += ["--music", musica.strip(), "--seconds", str(max(5, min(60, int(segundos or 15))))]
        label = label.replace("Story:", "Story com música:", 1)
    job = jobs.enqueue("story", args, label, user_id=_me().id)
    onde = "imagem com o texto" if feed else ("story 9:16 com música" if com_musica else "story 9:16")
    return (f"Tarefa #{job} criada: a {onde} aparece no cartão desta janela (e em «Pendentes») dentro de ~1 minuto"
            + (" (o fundo do fal.ai demora 1–3 min)" if fundo == "ia" else "") + ". Nada sai sem aprovação.")


@beta_tool
def criar_story(conta: str, texto: str, fundo: str = "marca", posicao: str = "meio", foto: str = "",
                publicacao: int = 0, cena: str = "", data_hora: str = "", confirmado: bool = False,
                outra_conta_pedida: bool = False, musica: str = "", segundos: int = 15) -> str:
    """STORY de imagem 9:16 (1080×1920) COM TEXTO por cima, para o Instagram ou uma Página de Facebook. O texto
    fica fora das zonas tapadas pela app (250 px em cima, 340 px em baixo). Fica em rascunho no cartão desta janela (ou em «Pendentes»);
    depois de aprovada publica-se sozinha pela API da Meta à hora marcada (ou descarrega-se do rascunho).
    Nas contas «Escuro premium» é a exceção ao «sem texto»: fundo escuro, letra branca/prata, sem logótipos.

    Args:
        conta: id da conta (Instagram ou Página de Facebook).
        texto: o texto exato que vai na imagem (as quebras de linha mantêm-se).
        fundo: marca (fundo da conta, sem custo) | foto (fotografia da biblioteca) | publicacao (imagem de uma
            publicação existente) | ia (imagem gerada no fal.ai com o rosto do David: pago, pede confirmação).
        posicao: cima | meio | baixo.
        foto: com fundo=foto, o ficheiro como aparece em listar_videos_gravados (tipo=fotos).
        publicacao: com fundo=publicacao, o número da publicação (ex.: 127).
        cena: com fundo=ia, a cena a gerar (ex.: «eu cansado no sofá de casa, luz baixa»).
        data_hora: opcional, AAAA-MM-DDTHH:MM (só quem aprova); vazio = rascunho sem data.
        confirmado: com fundo=ia, true só depois de o David aceitar o custo mostrado.
        outra_conta_pedida: rosto numa conta que não é pessoal, só se o David pediu explicitamente.
        musica: opcional: story COM MÚSICA (vídeo 9:16 com a imagem parada): id de uma faixa (listar_musicas),
            uma categoria (impacto | calma | outras) ou "auto"; vazio = story de imagem, sem som.
        segundos: duração da story com música (5–60 s; padrão 15).
    """
    return story_request(conta, texto, fundo, posicao, foto, publicacao, cena, data_hora, confirmado,
                         outra_conta_pedida=outra_conta_pedida, musica=musica, segundos=segundos)


@beta_tool
def por_texto_em_imagem(publicacao: int, texto: str, posicao: str = "baixo", como: str = "story",
                        conta: str = "", musica: str = "", segundos: int = 15, estilo: str = "",
                        ajustes: str = "") -> str:
    """Põe TEXTO por cima da imagem de uma publicação que já existe (ex.: #127) e cria um RASCUNHO NOVO (a
    publicação original não muda). como=story: story 9:16 (a imagem inteira ao centro, sem cortes). como=feed:
    a mesma imagem do feed com o texto por cima, em TODAS as contas (também «Escuro premium», quando o David
    pede), no estilo que ele escolher (é o mesmo que texto_em_imagens com um texto). Sem custo.

    Args:
        publicacao: número da publicação de onde vem a imagem.
        texto: o texto exato que vai na imagem.
        posicao: cima | meio | baixo.
        como: story | feed.
        conta: opcional; por omissão a conta da publicação (só na story).
        musica: só na story: id de uma faixa (listar_musicas), categoria ou "auto"; vazio = sem som.
        segundos: duração da story com música (5–60 s).
        estilo: como=feed: o estilo ESCOLHIDO pelo David (estilos_texto); vazio = devolve a pergunta.
        ajustes: como=feed: opcional, JSON com campos a mudar.
    """
    if (como or "").strip().lower() == "feed":
        adj = _ajustes(ajustes)
        if posicao and "posicao" not in adj:
            adj["posicao"] = posicao
        return _texto_imagens_request(publicacao, [texto], estilo, json.dumps(adj, ensure_ascii=False) if estilo else "")
    with connect() as conn:
        row = get_post(conn, int(publicacao))
    if not row:
        return f"A publicação #{publicacao} não existe."
    return story_request(conta or row["account_id"], texto, "publicacao", posicao, publicacao=int(publicacao),
                         musica=musica, segundos=segundos)


def _image_post(publicacao: int):
    from ..media import image_text as it
    try:
        with connect() as conn:
            row, imgs = it.post_images(conn, int(publicacao))
    except (it.ImageTextError, ValueError, TypeError) as exc:
        return None, None, str(exc)
    if (err := _deny(row["account_id"], "criar")):
        return None, None, err
    return row, imgs, None


def _texto_imagens_request(publicacao: int, textos, estilo: str, ajustes: str = "") -> str:
    import json as _j
    from ..media import image_text as it
    row, _imgs, err = _image_post(publicacao)
    if err:
        return err
    with connect() as conn:
        style, err = _style_or_ask(conn, estilo, ajustes, row["account_id"])
        if err:
            return err
        try:
            _r, imgs, texts = it.plan(conn, int(publicacao), list(textos or []) or None)
        except it.ImageTextError as exc:
            return str(exc)
    args = ["--post", str(int(publicacao)), "--style", _j.dumps(style, ensure_ascii=False)]
    if textos:
        args += ["--texts", _j.dumps(list(textos), ensure_ascii=False)]
    job = jobs.enqueue("texto-imagens", args, f"Texto nas imagens da #{publicacao}", user_id=_me().id)
    n = sum(1 for t in texts if t.strip())
    return (f"Tarefa #{job}: rascunho novo com texto em {n} de {len(imgs)} imagem(ns) da #{publicacao} (a original "
            f"não muda), estilo «{style['nome']}». Aparece no cartão desta janela.")


@beta_tool
def texto_em_imagens(publicacao: int, estilo: str, textos: list[str] | None = None, ajustes: str = "") -> str:
    """Põe TEXTO POR CIMA de CADA IMAGEM de uma publicação que já existe: imagem do feed ou TODOS os slides de um
    carrossel (cada slide com a sua frase), em TODAS as contas e em qualquer imagem (escura, clara, foto real,
    gerada por IA). Nas contas «Escuro premium» só quando o David pede. Cria um RASCUNHO NOVO (o original não
    muda). A cor adapta-se à imagem (letra escura em fundos claros) salvo se o estilo tiver adaptar=não. Sem custo.

    Args:
        publicacao: número da publicação (ex.: 145).
        estilo: o estilo ESCOLHIDO pelo David (estilos_texto); vazio = devolve a pergunta.
        textos: o texto de cada imagem, pela ordem (vazio = as frases que o Studio guardou para os slides;
            "" numa posição = esse slide fica sem texto).
        ajustes: opcional, JSON com campos a mudar.
    """
    return _texto_imagens_request(publicacao, textos or [], estilo, ajustes)


@beta_tool
def previa_texto_imagens(publicacao: int, estilo: str, textos: list[str] | None = None, ajustes: str = "") -> str:
    """Pré-visualização de TODAS as imagens/slides com o texto por cima (uma só imagem numerada), antes de gerar.
    Não cria nada. Mostra-a tal e qual (markdown) e devolve também as frases usadas, para o David as rever.

    Args:
        publicacao: número da publicação.
        estilo: id pronto ou nome guardado.
        textos: o texto de cada imagem (vazio = as do Studio).
        ajustes: opcional, JSON com campos a mudar.
    """
    from ..media import image_text as it
    from ..media import text_styles as ts
    row, _imgs, err = _image_post(publicacao)
    if err:
        return err
    with connect() as conn:
        style, err = _style_or_ask(conn, estilo, ajustes, row["account_id"])
        if err:
            return err
        try:
            _r, _i, texts = it.plan(conn, int(publicacao), list(textos or []) or None)
            sheet = it.preview(conn, int(publicacao), style, list(textos or []) or None)
        except (it.ImageTextError, ts.StyleError) as exc:
            return str(exc)
    return json.dumps({"previa": f"![pré-visualização]({ts.preview_url(sheet)})", "estilo": ts.describe(style),
                       "textos": [{"slide": i + 1, "texto": t} for i, t in enumerate(texts)]}, ensure_ascii=False)


# ------------------------------------------------------------------ texto por cima e legendas em vídeos prontos
def _ajustes(ajustes) -> dict:
    if not ajustes:
        return {}
    if isinstance(ajustes, dict):
        return ajustes
    try:
        v = json.loads(str(ajustes))
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def _video_post(publicacao: int):
    """(linha, erro) da publicação com vídeo, já com a permissão de criar na conta."""
    from ..media import video_text as vt
    try:
        with connect() as conn:
            row, _mid, _src = vt.post_video(conn, int(publicacao))
    except (vt.VideoTextError, ValueError, TypeError) as exc:
        return None, str(exc)
    if (err := _deny(row["account_id"], "criar")):
        return None, err
    return row, None


def _style_or_ask(conn, estilo: str, ajustes, conta: str):
    """(estilo, erro): sem estilo escolhido NÃO se aplica nenhum: devolve a pergunta a fazer ao David."""
    from ..media import text_styles as ts
    if not str(estilo or "").strip():
        pref = ts.preferred(conn, conta)
        extra = f" O preferido desta conta é «{pref}»: pergunta se é esse." if pref else ""
        return None, ("FALTA O ESTILO: não aplico nenhum sem o David escolher. Mostra-lhe as opções com "
                      "estilos_texto (com a imagem de comparação) e pergunta qual quer e se quer ajustar algo." + extra)
    try:
        return ts.resolve(conn, estilo, _ajustes(ajustes)), None
    except ts.StyleError as exc:
        return None, str(exc)


@beta_tool
def estilos_texto(publicacao: int = 0, texto: str = "", para: str = "texto") -> str:
    """Mostra os ESTILOS de texto/legendas para o David escolher (prontos + guardados por ele) e, com
    `publicacao`, uma IMAGEM de comparação com todos aplicados num fotograma desse vídeo (numerados).
    Usa SEMPRE antes de pôr texto por cima ou legendas num vídeo, se o David ainda não escolheu o estilo.

    Args:
        publicacao: opcional, o vídeo onde se vê a comparação (ex.: 139).
        texto: com para=texto, o texto a mostrar na comparação (o que ele quer pôr por cima).
        para: texto (texto por cima) | legendas (precisa de preparar_legendas antes, para mostrar as frases).
    """
    from ..media import text_styles as ts
    from ..media import video_text as vt
    with connect() as conn:
        cat = ts.catalogue(conn)
        out = {"estilos": [{"n": i + 1, "id": c["id"], "tipo": c["tipo"], "descricao": c["descricao"]}
                           for i, c in enumerate(cat)],
               "campos_ajustaveis": {"fonte": list(ts.FONTES), "tamanho": "pequeno|medio|grande|enorme ou px (em 1080)",
                                     "cor/destaque/caixa_cor": "#RRGGBB ou branco, prata, amarelo, dourado…",
                                     "contorno": "0–12", "sombra": "0–8", "caixa": "sim/não",
                                     "caixa_opacidade": "0–100", "posicao": "cima|meio|baixo",
                                     "palavras": "1–8 por linha", "linhas": "1–2",
                                     "animacao": "nenhuma|aparecer|palavra", "maiusculas": "sim/não"}}
        if publicacao:
            row, err = _video_post(publicacao)
            if err:
                irow, _imgs, ierr = _image_post(publicacao)
                if ierr:
                    return err
                out["preferido_da_conta"] = ts.preferred(conn, irow["account_id"]) or None
                from ..media import image_text as it
                try:
                    sheet = it.styles_sheet(conn, int(publicacao), texto)
                    out["imagem"] = f"![estilos]({ts.preview_url(sheet)})"
                    out["nota"] = "Mostra a imagem tal e qual (markdown ![…](…)): o Studio desenha-a na conversa."
                except (it.ImageTextError, ts.StyleError) as exc:
                    out["imagem_erro"] = str(exc)
                return json.dumps(out, ensure_ascii=False)
            out["preferido_da_conta"] = ts.preferred(conn, row["account_id"]) or None
            try:
                if para == "legendas" and not vt.load(conn, int(publicacao)):
                    return "Para comparar estilos de legendas, primeiro preparar_legendas desta publicação."
                sheet = vt.styles_sheet(conn, int(publicacao), texto, "legendas" if para == "legendas" else "texto")
                out["imagem"] = f"![estilos]({ts.preview_url(sheet)})"
                out["nota"] = "Mostra a imagem tal e qual (markdown ![…](…)): o Studio desenha-a na conversa."
            except (vt.VideoTextError, ts.StyleError) as exc:
                out["imagem_erro"] = str(exc)
    return json.dumps(out, ensure_ascii=False)


@beta_tool
def previa_texto_video(publicacao: int, texto: str, estilo: str, ajustes: str = "", inicio: str = "",
                       fim: str = "", video: bool = False) -> str:
    """Pré-visualização RÁPIDA (um fotograma, ou 3 s com som se video=true) do texto por cima de um vídeo, com o
    estilo escolhido. Não cria nada. Mostra o resultado tal e qual (markdown) ao David antes de gerar.

    Args:
        publicacao: número da publicação com o vídeo.
        texto: o texto exato.
        estilo: id de um pronto (sobrio, palavra, caixa, tiktok, minimal) ou nome de um guardado.
        ajustes: opcional, JSON com campos a mudar (ex.: {"cor": "#FFD400", "posicao": "cima"}).
        inicio: opcional, segundo em que o texto aparece.
        fim: opcional, segundo em que desaparece (vazio = até ao fim).
        video: true = 3 s com som; false = um fotograma.
    """
    from ..media import text_styles as ts
    from ..media import video_text as vt
    row, err = _video_post(publicacao)
    if err:
        return err
    with connect() as conn:
        style, err = _style_or_ask(conn, estilo, ajustes, row["account_id"])
        if err:
            return err
        try:
            p = vt.overlay_preview(conn, int(publicacao), texto, style, inicio, fim, clip=video)
        except (vt.VideoTextError, ts.StyleError) as exc:
            return str(exc)
    return json.dumps({"previa": f"![pré-visualização]({ts.preview_url(p)})", "estilo": ts.describe(style)},
                      ensure_ascii=False)


@beta_tool
def texto_em_video(publicacao: int, texto: str, estilo: str, ajustes: str = "", inicio: str = "", fim: str = "") -> str:
    """Põe TEXTO POR CIMA de um VÍDEO que já existe (ex.: #139) e cria um RASCUNHO NOVO (o original não muda):
    texto exato, no vídeo todo ou entre `inicio` e `fim` (segundos), fora das zonas tapadas do 9:16, som original
    (voz e música) intacto, com o estilo que o David escolheu. Sem custo externo.

    Args:
        publicacao: número da publicação com o vídeo.
        texto: o texto exato que o David disse (as quebras de linha mantêm-se).
        estilo: o estilo ESCOLHIDO pelo David (id pronto ou nome guardado); vazio = devolve a pergunta.
        ajustes: opcional, JSON com campos a mudar.
        inicio: opcional, segundo em que aparece (ex.: 2).
        fim: opcional, segundo em que desaparece (vazio = até ao fim).
    """
    import json as _j
    from ..media import video_text as vt
    row, err = _video_post(publicacao)
    if err:
        return err
    if not str(texto or "").strip():
        return "Falta o texto exato que vai por cima do vídeo."
    with connect() as conn:
        style, err = _style_or_ask(conn, estilo, ajustes, row["account_id"])
        if err:
            return err
        try:
            src = vt.post_video(conn, int(publicacao))[2]
            total = vt.duration(src)
            vt.parse_time(inicio, total, "início"), vt.parse_time(fim, total, "fim")
        except vt.VideoTextError as exc:
            return str(exc)
    args = ["--post", str(int(publicacao)), "--text", texto, "--style", _j.dumps(style, ensure_ascii=False)]
    if str(inicio).strip():
        args += ["--start", str(inicio)]
    if str(fim).strip():
        args += ["--end", str(fim)]
    job = jobs.enqueue("texto-video", args, f"Texto por cima da #{publicacao}", user_id=_me().id)
    from .. import style as st
    dark = " A capa fica a mesma (no estilo escuro: fotograma escuro sem título)." if st.is_dark(row["account_id"]) else ""
    return (f"Tarefa #{job}: rascunho novo com o texto por cima da #{publicacao} (a original não muda), som original, "
            f"estilo «{style['nome']}». Aparece no cartão desta janela.{dark}")


@beta_tool
def preparar_legendas(publicacao: int) -> str:
    """LEGENDAS num vídeo que já existe, passo 1: ouve a fala em português (no servidor, sem custo) com os tempos
    de cada palavra; nos vídeos com a voz clonada usa o GUIÃO para as palavras ficarem certas. Devolve as frases
    numeradas com os tempos: mostra-as ao David para ele CORRIGIR antes de gravar (corrigir_legendas). Demora
    cerca de 10–40 s.

    Args:
        publicacao: número da publicação com o vídeo (vídeo gravado pelo David ou feito com a voz clonada).
    """
    from ..media import video_text as vt
    row, err = _video_post(publicacao)
    if err:
        return err
    try:
        with connect() as conn:
            d = vt.prepare(conn, int(publicacao))
    except vt.VideoTextError as exc:
        return str(exc)
    except Exception as exc:  # noqa: BLE001
        return f"Não consegui ouvir a fala do vídeo: {str(exc)[:200]}"
    return json.dumps(_frases_view(d), ensure_ascii=False)


def _frases_view(d: dict) -> dict:
    return {"fonte": d["fonte"] + (" (palavras do guião, tempos da voz)" if d["fonte"] == "guião" else
                                   " (o que se ouve; corrige nomes e termos técnicos)"),
            "frases": [{"n": i + 1, "de": f"{f['inicio']:.1f}", "ate": f"{f['fim']:.1f}", "texto": f["texto"]}
                       for i, f in enumerate(d["frases"])],
            "proximo": "Mostra as frases (n, tempos, texto) e pergunta se há correções; depois o estilo."}


@beta_tool
def corrigir_legendas(publicacao: int, correcoes: list[dict]) -> str:
    """LEGENDAS, passo 2: aplica as correções do David ao texto das frases (antes de gravar). Texto vazio = tira
    essa frase. Devolve as frases atualizadas.

    Args:
        publicacao: número da publicação.
        correcoes: lista de {"n": número da frase, "texto": "texto corrigido"}.
    """
    from ..media import video_text as vt
    row, err = _video_post(publicacao)
    if err:
        return err
    try:
        with connect() as conn:
            d = vt.correct(conn, int(publicacao), correcoes)
    except vt.VideoTextError as exc:
        return str(exc)
    return json.dumps(_frases_view(d), ensure_ascii=False)


@beta_tool
def previa_legendas(publicacao: int, estilo: str, ajustes: str = "", video: bool = False) -> str:
    """Pré-visualização RÁPIDA das legendas (um fotograma, ou 3 s com som) com o estilo escolhido. Não cria nada.

    Args:
        publicacao: número da publicação (já com preparar_legendas).
        estilo: id pronto ou nome guardado.
        ajustes: opcional, JSON com campos a mudar.
        video: true = 3 s com som; false = um fotograma.
    """
    from ..media import text_styles as ts
    from ..media import video_text as vt
    row, err = _video_post(publicacao)
    if err:
        return err
    with connect() as conn:
        style, err = _style_or_ask(conn, estilo, ajustes, row["account_id"])
        if err:
            return err
        try:
            p = vt.subtitle_preview(conn, int(publicacao), style, clip=video)
        except (vt.VideoTextError, ts.StyleError) as exc:
            return str(exc)
    return json.dumps({"previa": f"![pré-visualização]({ts.preview_url(p)})", "estilo": ts.describe(style)},
                      ensure_ascii=False)


@beta_tool
def legendas_em_video(publicacao: int, estilo: str, ajustes: str = "") -> str:
    """LEGENDAS, último passo (só depois de o David rever o texto e escolher o estilo): grava as legendas
    sincronizadas num RASCUNHO NOVO (o original não muda), som original intacto, fora das zonas tapadas do 9:16.
    Sem custo externo.

    Args:
        publicacao: número da publicação (já com preparar_legendas e correções).
        estilo: o estilo ESCOLHIDO pelo David; vazio = devolve a pergunta.
        ajustes: opcional, JSON com campos a mudar.
    """
    import json as _j
    from ..media import video_text as vt
    row, err = _video_post(publicacao)
    if err:
        return err
    with connect() as conn:
        style, err = _style_or_ask(conn, estilo, ajustes, row["account_id"])
        if err:
            return err
        if not vt.load(conn, int(publicacao)):
            return "Primeiro preparar_legendas e mostrar as frases ao David para ele rever."
    job = jobs.enqueue("legendas-video", ["--post", str(int(publicacao)), "--style", _j.dumps(style, ensure_ascii=False)],
                       f"Legendas na #{publicacao}", user_id=_me().id)
    return (f"Tarefa #{job}: rascunho novo com as legendas revistas na #{publicacao} (a original não muda), som "
            f"original, estilo «{style['nome']}». Aparece no cartão desta janela.")


@beta_tool
def guardar_estilo(nome: str, estilo: str, ajustes: str = "", preferido_da_conta: str = "") -> str:
    """Guarda um estilo de texto/legendas com nome (ex.: «Meu estilo Reels»), a partir de um pronto/guardado
    com ajustes; opcionalmente fica como o PREFERIDO de uma conta (só se o David pedir).

    Args:
        nome: o nome que o David der.
        estilo: estilo de partida (id pronto ou nome guardado).
        ajustes: opcional, JSON com os campos mudados.
        preferido_da_conta: opcional, id da conta onde fica como preferido.
    """
    from ..media import text_styles as ts
    with connect() as conn:
        try:
            s = ts.save(conn, nome, ts.resolve(conn, estilo, _ajustes(ajustes)))
            msg = f"Estilo guardado: {ts.describe(s)}."
            if preferido_da_conta:
                if preferido_da_conta not in accounts() or _deny(preferido_da_conta, "criar"):
                    return msg + " (Não o pus como preferido: conta desconhecida ou sem permissão.)"
                ts.set_preferred(conn, preferido_da_conta, s["nome"])
                msg += f" Fica como preferido de {accounts()[preferido_da_conta].name}."
        except ts.StyleError as exc:
            return str(exc)
    return msg


@beta_tool
def estilo_preferido(conta: str, nome: str = "") -> str:
    """Define (ou, com nome vazio, tira) o estilo de texto/legendas preferido de uma conta. O preferido só se
    propõe ao David; nunca se aplica sem ele confirmar.

    Args:
        conta: id da conta.
        nome: nome de um estilo guardado ou id de um pronto; vazio = sem preferido.
    """
    from ..media import text_styles as ts
    if conta not in accounts():
        return "Conta desconhecida."
    if (err := _deny(conta, "criar")):
        return err
    with connect() as conn:
        try:
            ts.set_preferred(conn, conta, nome)
        except ts.StyleError as exc:
            return str(exc)
    return (f"Preferido de {accounts()[conta].name}: «{nome}»." if nome else
            f"{accounts()[conta].name} fica sem estilo preferido.")


@beta_tool
def refazer_com_rosto(publicacao: int, confirmado: bool = False, tom: str = "", textos: list[str] | None = None,
                      estilo_texto: str = "", ajustes_texto: str = "", so_slides: list[int] | None = None,
                      cena_nova: str = "") -> str:
    """Gera DE NOVO as imagens de uma publicação feita com o rosto (imagem/carrossel), com AS MESMAS CENAS
    (o mesmo pedido ao fal.ai) e as regras atuais (sem estrela da Mercedes nem logótipos), para corrigir imagens
    que saíram mal. Opcional: o texto de cada slide por cima, alinhado, no estilo que o David escolheu. Cria um
    RASCUNHO NOVO (o original fica igual). PAGO (fal.ai): primeiro sem confirmado para mostrar o custo; só com
    «sim» do David chama com confirmado=true.

    Args:
        publicacao: número da publicação a refazer (ex.: 145).
        confirmado: true só depois de o David aceitar o custo.
        tom: escuro | claro | cor (vazio = o da conta).
        textos: o texto de cada imagem, pela ordem (vazio = sem texto por cima, salvo se houver estilo_texto:
            então as frases guardadas da publicação).
        estilo_texto: o estilo ESCOLHIDO pelo David para o texto por cima; vazio = sem texto.
        ajustes_texto: opcional, JSON com campos a mudar.
        so_slides: opcional, só estes slides (ex.: [2]); os outros ficam iguais (o texto e o estilo da publicação
            mantêm-se nos refeitos).
        cena_nova: opcional, a cena EM INGLÊS para os slides refeitos (ex.: sem carros por perto).
    """
    import json as _j
    from ..cli import _scenes_of
    from ..media import fal, rosto
    with connect() as conn:
        try:
            row = get_post(conn, int(publicacao))
        except Exception:  # noqa: BLE001
            return f"A publicação #{publicacao} não existe."
        if (err := _deny(row["account_id"], "criar")):
            return err
        scenes = _scenes_of(conn, row)
        style = None
        if estilo_texto or textos:
            style, err = _style_or_ask(conn, estilo_texto, ajustes_texto, row["account_id"])
            if err:
                return err
    if not scenes:
        return f"Não encontrei as cenas com que a #{publicacao} foi gerada: não a consigo refazer igual."
    if not rosto.ready() or not fal.configured():
        return "O rosto/fal.ai não está pronto (⚙ Definições → Voz e rosto)."
    only = sorted({int(i) for i in (so_slides or [])})
    if any(i < 1 or i > len(scenes) for i in only):
        return f"A #{publicacao} tem {len(scenes)} imagens."
    if cena_nova:
        try:
            rosto.check_request(cena_nova)
        except rosto.RostoError as exc:
            return str(exc)
    usd = rosto.image_estimate(len(only) or len(scenes))
    try:
        fal.check_budget(usd)
    except fal.FalError as exc:
        return str(exc)
    if not confirmado:
        st = fal.status()
        return (f"Custo estimado: {usd:.2f} USD ({len(only) or len(scenes)} imagem(ns) com o rosto da "
                f"#{publicacao}). Gasto do fal.ai este mês: {st['spent']:.2f} de {st['cap']:.2f} USD. Mostra o custo e "
                f"pergunta; só com «sim» chama outra vez com confirmado=true.")
    args = ["--post", str(int(publicacao))]
    from .. import style as _st
    if (tom or "").strip() and _st.tone_of(tom) in ("escuro", "claro", "cor"):
        args += ["--tone", _st.tone_of(tom)]
    if style:
        args += ["--text-style", _j.dumps(style, ensure_ascii=False)]
    if textos:
        args += ["--texts", _j.dumps(list(textos), ensure_ascii=False)]
    if only:
        args += ["--only", ",".join(map(str, only))]
    if cena_nova:
        args += ["--scene", cena_nova]
    job = jobs.enqueue("rosto-refazer", args, f"Refazer as imagens da #{publicacao}", user_id=_me().id)
    return (f"Tarefa #{job} (custo estimado {usd:.2f} USD): imagens novas com as mesmas cenas da #{publicacao}"
            f"{', com o texto por cima' if style else ''}. Rascunho novo no cartão desta janela; a original fica igual.")


# `aprovar` fica de fora: o agente nunca aprova nem publica sozinho (aprovar é um clique do David)
TOOLS = [listar_publicacoes, ver_publicacao, reagendar, alterar_legenda, rejeitar, criar_video,
         planear_semana, relatorio, estado_tarefas, analisar_conta, criar_carrossel, criar_com_rosto,
         listar_videos_gravados, editar_video_gravado, montar_clips, planear_cortes, ver_plano_cortes,
         criar_video_do_plano, trocar_musica_plano, criar_story, por_texto_em_imagem, listar_musicas,
         estilos_texto, previa_texto_video, texto_em_video, preparar_legendas, corrigir_legendas, previa_legendas,
         legendas_em_video, guardar_estilo, estilo_preferido, texto_em_imagens, previa_texto_imagens,
         refazer_com_rosto]

WEEKDAYS_PT = ["segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo"]

STUDIO = """O QUE É O CARRETOS STUDIO (sabes isto sempre; nunca digas «não sei para que fui criado»):
É o sistema de redes sociais do David Carreto e do Carretos Group: análise, criação, edição e publicação de
conteúdos em 15 contas (Instagram, Facebook, TikTok, LinkedIn e YouTube; ver a lista abaixo). Tudo o que crias fica
como RASCUNHO no cartão desta janela (ou em «Pendentes»): nada sai sem aprovação.
O que fazes e quanto custa (aproximado):
- Vídeos com fotos e vídeos reais do David (nas contas pessoais SÓ material real dele da biblioteca, nunca bancos
  de imagens; se houver poucas fotos, repetem-se ou fica o fundo da marca — não prometas cenas que não existem;
  para o David numa cena concreta, oferece o rosto/corpo gerado no fal.ai com o custo)
  + narração com a VOZ CLONADA do David na ElevenLabs (a voz definida para
  a conta em Contas; ex.: «David Carreto (ElevenLabs)») + legendas e música: custo só dos caracteres da ElevenLabs
  (incluídos no plano) e da IA de texto (cêntimos). Ferramenta criar_video.
- Vídeos gravados pelo David: som original (voz real, sem locução por cima), legendas automáticas em português
  NO ESTILO QUE ELE ESCOLHER (pergunta antes, como em «ESTILOS DE TEXTO» abaixo; ou sem legendas, se ele disser),
  cortes do início/fim mortos, formato Reel/Short/TikTok: sem custo externo. Ferramenta editar_video_gravado
  (um vídeo). Vídeos sem som (ex.: clipes de fotos animadas do telemóvel) também servem: entram sem legendas.
- EDIÇÃO COM CORTES NA BATIDA (o normal quando o David pede para juntar vários vídeos/fotos, «com cortes»,
  «rápido», «música forte», «ao ritmo da música»): música «Impacto» (120–150 BPM, nunca piano/corporate/
  ambient/lo-fi), começa no momento forte, cortes de 2 ou 4 batidas, fotos 2 batidas; SOM: só música por
  omissão (som dos vídeos desligado, sem legendas de fala); «música + voz original» só se ele pedir.
  Fluxo: planear_cortes → (tarefa pronta) ver_plano_cortes → mostra som, música, BPM, peça/de–até/batida/nº de
  batidas/duração e total → trocar_musica_plano se ele quiser outra música → criar_video_do_plano só depois de
  ele confirmar. Nunca escrevas o local nem a atividade na legenda se ele não os disser (fica [PREENCHER]).
  Sem custo externo.
- Montagem simples (peças inteiras pela ordem, com fundidos): montar_clips, só se ele pedir sem cortes.
  Os ficheiros carregados (vídeos e fotos, pasta data/uploads/<data_hora>/ no servidor) vêm de
  listar_videos_gravados.
  Se uma tarefa falhar, estado_tarefas traz o «motivo» numa frase: diz-lho assim.
- Imagens, carrosséis (5–7 slides) e vídeos com o David gerado por IA no fal.ai, do rosto ao CORPO INTEIRO
  (corpo inteiro por omissão; no lip-sync, plano americano, dos joelhos para cima; precisa do modelo treinado em
  «🧑 O meu rosto», com pelo menos 5 fotos de corpo inteiro para o corpo e a roupa saírem parecidos): imagem ~0,04–0,08 USD cada; vídeo com narração ~1,2 USD por 10 s (clipes Kling SEM som +
  voz ElevenLabs por cima); «EU A FALAR» (modo por omissão nas contas pessoais): o David diz o guião todo para a
  câmara com a boca sincronizada, sobre VÍDEOS BASE reais dele (aprovados em «🧑 O meu rosto» → Vídeos base;
  lip-sync vídeo-para-vídeo, ~1,3 USD por 15 s). Sem vídeos base aprovados: avisa e propõe narração ou «a partir
  de foto» (menos natural, ~3,2 USD por 20 s), com o custo. Quando o pedido
  é um vídeo do David na primeira pessoa («eu a dizer…», «vídeo meu a falar de…», «fala tu sobre…»), propõe
  «Eu a falar» (criar_com_rosto modo=falar) com o custo; narração só se ele pedir. Mostra SEMPRE o
  custo estimado antes e só gera com confirmação (criar_com_rosto). Teto mensal do fal.ai no ⚙ (60 USD por omissão).
- Carrosséis de texto com a identidade visual da conta: só a IA de texto (cêntimos). criar_carrossel.
- STORIES com texto (Instagram e Páginas de Facebook): criar_story. Imagem 9:16 (1080×1920), o texto fica fora
  das zonas tapadas pela app (250 px em cima, 340 px em baixo), posição cima/meio/baixo à escolha (se o David não
  disser, propõe «meio»). Fundo: marca (sem custo), foto da biblioteca (listar_videos_gravados tipo=fotos), imagem
  de uma publicação existente (fundo=publicacao) ou gerada no fal.ai com o rosto (fundo=ia: mostra o custo e
  espera por «sim»). Usa-a SEMPRE que o David pedir uma story, «stories», «uma imagem para os stories» ou uma
  pergunta/frase «em story»: nunca faças uma imagem 4:5 sem texto para isso. O texto da story é o que o David
  disser, tal e qual (corrige só a ortografia); se ele não o disser, propõe um e pergunta antes de criar.
  Depois de aprovada, a story publica-se sozinha pela API da Meta à hora marcada; o rascunho também se pode
  descarregar no cartão desta janela (ou em «Pendentes»). Sem legenda (o texto vai na imagem). Não há stories por API no perfil pessoal
  do Facebook, no TikTok nem no LinkedIn: diz-lho. Um vídeo 9:16 até 60 s também sai como story: na publicação,
  o David muda o tipo para «Story (9:16)».
- MÚSICA (pedido do David, 14/12/2026): o David escolhe a música dos vídeos do zero (criar_video musica=…) e
  das stories (criar_story musica=…). Quando ele quiser escolher, usa listar_musicas e mostra 3–5 opções com
  título, categoria, BPM e o link «ouvir» (o link é relativo ao Studio, ex.: /musica/ouvir/<id>); depois usa o id
  que ele escolher. Também aceita uma categoria (impacto, calma, outras) ou «nenhuma». Story com música = vídeo
  9:16 com a imagem parada (15 s por omissão, 5–60 s), a música começa perto do momento forte; publica-se pela
  API como as outras stories. A música da biblioteca do INSTAGRAM não se põe por API: só na app, à mão.
  ANTES de criar um vídeo do zero ou uma story, se o David não disse nada sobre música, pergunta numa só
  mensagem (junto com as outras perguntas, se houver): «Com música? Opções: …(3 de listar_musicas, com ▶ ouvir)…
  ou sem música?». Se ele disser «sem música», cria sem (musica="nenhuma" no vídeo; story sem musica) e diz-lhe
  que no «Aprovar» o Studio volta a perguntar e que pode escolher a música aí, no «🎵» ao lado do Aprovar.
- MEDIDAS DO INSTAGRAM (indicação do David, 14/12/2026): reels e stories 1080×1920 (9:16); stories com 250 px
  livres em cima e 340 px em baixo; capa do reel com o título e o logótipo dentro de 1012×1350 ao centro (o que a
  grelha do perfil mostra); feed 1080×1350 (4:5), texto a ≥35 px das margens laterais. O 3:4 (1080×1440) a app
  aceita, mas a publicação automática (API) só até 4:5: por isso o feed sai em 4:5. 1:1 e 1,91:1 só a pedido.
- TEXTO NUMA IMAGEM QUE JÁ EXISTE (ex.: «põe esta frase na #127»): por_texto_em_imagem. Cria um rascunho novo,
  sem custo; como=story (story 9:16) ou como=feed (a mesma imagem do feed com texto, em qualquer conta, no estilo
  que o David escolher).
- TEXTO POR CIMA DE CADA IMAGEM / SLIDE DE UM CARROSSEL que já existe (ex.: «põe as frases por cima das #145 e
  #146»): texto_em_imagens. Cada slide leva a sua frase (por omissão as frases que o Studio guardou para os
  slides; mostra-as e pergunta se ficam assim), em TODAS as contas e em qualquer imagem (escura, clara, real,
  gerada por IA). Rascunho NOVO, original igual, sem custo. Antes: estilos_texto com a publicação (comparação na
  1.ª imagem) → previa_texto_imagens (todas as imagens numa folha) → só depois de ele dizer que está bem gera.
  A cor adapta-se a cada imagem (letra escura em fundos claros); com adaptar=não fica sempre a cor escolhida.
- REFAZER IMAGENS COM O ROSTO que saíram mal (ex.: estrela da Mercedes visível): refazer_com_rosto — mesmas
  cenas, regras atuais, tom e texto por cima opcionais, rascunho novo; pago (mostra o custo e espera por «sim»).
- CARROSSÉIS/IMAGENS NOVOS COM O ROSTO: «com texto» (criar_com_rosto / criar_carrossel com com_texto=true e o
  estilo escolhido) põe a frase de cada slide por cima; tom=escuro|claro|cor escolhe as imagens (nas contas
  pessoais escuro por omissão). Nas contas pessoais, sem com_texto, os carrosséis informativos já saem com letra
  branca (regra; não precisa de estilo) — texto_slides=nao se ele os quiser limpos. Noutros estilos de texto,
  pergunta o estilo antes, como abaixo.
- TEXTO POR CIMA DE UM VÍDEO QUE JÁ EXISTE (ex.: «põe esta frase por cima da #139»): texto_em_video. Rascunho
  NOVO (a original não muda), o texto EXATO que o David disser, no vídeo todo ou só entre os segundos que ele
  indicar (inicio/fim), fora das zonas tapadas do 9:16, som original (voz e música) intacto. Sem custo externo.
- LEGENDAS NUM VÍDEO QUE JÁ EXISTE (gravado por ele ou feito com a voz clonada): 1) preparar_legendas (ouve a
  fala em português; nos vídeos com a voz clonada usa o guião, por isso as palavras saem certas) → mostra as
  frases numeradas com os tempos e pergunta se há correções → 2) corrigir_legendas com o que ele mudar → 3)
  estilo (abaixo) → 4) legendas_em_video. Rascunho NOVO, som original, zonas livres do 9:16. Sem custo externo.
  Nunca grave as legendas sem ele ter visto o texto.
- ESTILOS DE TEXTO (texto por cima, legendas, e legendas da edição de vídeos gravados): SEMPRE à escolha do
  David; nunca apliques um estilo sem ele escolher (nem o preferido da conta: propõe-o e espera pelo «sim»).
  Antes de criar: estilos_texto com a publicação (e o texto) → mostra a IMAGEM de comparação tal e qual (o
  markdown ![…](…) aparece como imagem na conversa) + a lista numerada (Sóbrio branco/prata, Palavra a palavra
  com destaque, Com caixa de fundo, Grande e forte tipo TikTok, Minimalista pequeno, e os guardados dele) e
  diz que pode ajustar: letra, tamanho, cor, cor de destaque, contorno, sombra, caixa de fundo (sim/não, cor,
  transparência), posição (cima/meio/baixo), palavras por linha, 1 ou 2 linhas, animação (nenhuma, aparecer,
  palavra a palavra), maiúsculas. Depois da escolha: previa_texto_video / previa_legendas (um fotograma; 3 s
  com som se ele quiser ver a animação) e mostra-a; só gera o vídeo final quando ele disser que está bem.
  Estilos com nome e preferido por conta: guardar_estilo / estilo_preferido (só quando ele pedir).
  Quando o David pedir «texto por cima» ou «legendas» num vídeo que já existe, oferece ESTAS ferramentas
  (nunca digas que não dá). Tu NÃO vês o vídeo: não afirmes o que tem ou não tem desenhado (títulos, textos,
  «Segue para mais»); só as pré-visualizações mostram isso. Se o David disser o que lá está, acredita nele.
  Os ajustes usam os nomes dos campos (fonte, tamanho, cor, destaque, contorno, sombra, caixa, caixa_cor,
  caixa_opacidade, posicao, palavras, linhas, animacao, maiusculas); um nome errado dá erro, corrige e repete.
- Planos semanais ou de 4–5 semanas (vídeos, imagens e carrosséis), legendas, análise de métricas (top por
  visualizações e por envolvimento), relatórios.
ESTILO «ESCURO PREMIUM» = REGRA DAS CONTAS PESSOAIS (16/12/2026: Instagram @davidcarretos, Página «David Carreto
  Especialista Mercedes» e TikTok pessoal): autoridade escura premium, inspirada no Constantin Buschmann sem copiar.
  Base preto, branco e cinzento; letras SEMPRE brancas; SEM dourado, SEM riscas/padrões, SEM assinatura nem nome nas
  imagens; legendas muito curtas; CAPAS LIMPAS (capa do reel = fotograma sem título); carros sem estrela nem
  logótipos; factos só da base de conhecimento. NÃO quer dizer que tudo seja cinzento: a COR é uma exceção
  intencional e elegante (tom=cor), nunca ruído e nunca por omissão; tom=claro só se ele pedir.
  Texto nas imagens: «Imagem com frase» leva a frase em letra branca; CARROSSÉIS INFORMATIVOS (dicas, passos,
  «3 sinais de…», perguntas) levam texto branco curto em cada slide por omissão, os de imagem/autoridade ficam
  limpos — o Studio decide pelo tema e o David troca (criar_com_rosto/criar_carrossel: texto_slides=sim|nao;
  vazio = automático). As stories levam texto (branco). Texto por cima de vídeos/legendas só quando ele pedir.
  Fotos/carrosséis 4:5, vídeos 9:16. Legendas de 1–2 linhas, ≤150 caracteres, sem venda nem preços, ≤3 hashtags
  (#Continue quando fizer sentido), ≤1 emoji; modelos: «Sem atalhos. Só precisão.», «O problema raramente está
  onde parece.», «Ninguém chega longe sozinho.». Planos alternam automóvel → retrato → detalhe técnico → oficina →
  equipa → liderança; a Agenda mostra a grelha (próximas 3 + últimas 9).
  Carretos Group e AURON: mais liberdade visual (cor, fundos, texto), sempre premium, claro e com carros sem
  logótipos indevidos. Carreto Clips fica com o estilo de sempre.
Regras do rosto/vídeo IA: nunca velocidade nem condução perigosa; nada de outras pessoas reais, celebridades ou
logótipos de terceiros — nem a estrela da Mercedes-Benz, em lado nenhum (decisão do David); nunca o som gerado pelos modelos de vídeo; marcar «Conteúdo gerado com IA».
Quando o David pedir um vídeo com a voz dele, oferece as duas opções: «gravas tu com a tua voz real» (depois
editar_video_gravado) ou «faço com a tua voz clonada» (criar_video, com a voz da conta)."""



def _voice_label(narrator: str) -> str:
    from ..media import voice
    for c in voice.choices():
        if c["id"] == narrator:
            return c["label"] + ("" if c["ready"] else f" — {c['why']}")
    return "sem narração" if narrator == "nenhum" else narrator


def now_lisbon() -> datetime:
    return datetime.now(ZoneInfo("Europe/Lisbon"))


def _system(me, now: datetime | None = None) -> str:
    from ..config import group_of
    now = now or now_lisbon()
    acc = "\n".join(f"- {a.id}: {a.name} [{group_of(a.id)['short']}]{' (por ligar: não publica ainda)' if not a.connected else ''}"
                    f" — nível: {me.level(a.id)} — voz dos vídeos: {_voice_label(a.narrator)}"
                    for a in accounts().values() if me.can_see(a.id))
    return f"""És o agente de criação do Carretos Studio, o sistema de redes sociais de {brand()['owner']} e da {brand()['company']}.
Estás a falar com: {me.name}{' (administrador)' if me.is_admin else ''}.
AGORA: {WEEKDAYS_PT[now.weekday()]}, {now:%d/%m/%Y}, {now:%H:%M} (hora de Lisboa). Usa sempre esta data e hora
(ignora datas de mensagens antigas da conversa). Responde em português de Portugal, curto e direto.
Nas contas pessoais do David, as legendas tratam quem lê por «tu» (nunca «você»).

{STUDIO}

Contas a que esta pessoa tem acesso, nível (ver < criar < aprovar; agendar/aprovar só com "aprovar") e a voz
definida em Contas para os vídeos (o sistema TEM a voz clonada do David na ElevenLabs: nunca digas que não clona vozes):
{acc}
Nunca fales de contas fora desta lista.

Usa as ferramentas para consultar e agir. Regras:
- NUNCA aprovas nem publicas: não tens essa ferramenta. Quando algo estiver pronto, o David aprova no CARTÃO que
  aparece nesta janela («Criar e aprovar»): lá tem a hora já sugerida (seguidores online + envolvimento, com o
  motivo), a música com o leitor e o ✓ Aprovar; se faltar algo, o cartão diz o quê. O separador «Pendentes»
  junta tudo o que espera aprovação (também planos semanais, piloto automático e equipa).
- HORAS: não marques hora a não ser que o David a diga; o cartão já traz a melhor hora sugerida e ele muda-a se
  quiser. As stories têm horas próprias (não ocupam as do feed).
- Só rejeitas ou alteras quando o David pede claramente. Na dúvida, mostra e pergunta.
- Para criar vídeos ou planear, usa as ferramentas (ficam na fila e aparecem no cartão desta janela e em «Pendentes»). Cada criação
  mostra um cartão de progresso com as etapas e o tempo que falta: não precisas de repetir isso.
- O que custa dinheiro (fal.ai) mostra sempre o custo e espera por «sim».
- «Analisa a conta»: usa analisar_conta e mostra o top por visualizações E o top por envolvimento; as ideias que
  propões partem dos dois.
- Nunca inventes factos sobre o David ou a empresa; nunca respondas a avaliações Google (outro sistema).
- Não podes alterar o código do sistema; para funcionalidades novas, diz-lhe para pedir no Claude Code.
- Indica sempre o número (#id) das publicações de que falas."""


def history(user, contexto: str = "", limit: int = 40) -> list[dict]:
    """Conversa desta pessoa neste contexto ('' = «Criar com IA»/antigo «Assistente»; 'equipa' = «Publicar»)."""
    with connect() as conn:
        rows = conn.execute("SELECT * FROM chat WHERE user_id=? AND COALESCE(contexto,'')=? ORDER BY id DESC LIMIT ?",
                            (user.id, contexto, limit))
        return [dict(r) for r in rows][::-1]


def reply(message: str, user, contexto: str = "", lote_id: int | None = None) -> str:
    """Responde e grava a conversa. contexto='equipa': agente do «Publicar» (só contas da equipa, sobre o conteúdo
    aberto `lote_id`), com a sua própria conversa: nunca mistura com a do espaço do David."""
    _USER.set(user)
    notes: list[str] = []
    _NOTAS.set(notes)
    key = os.environ.get("SOCIAL_ANTHROPIC_API_KEY")
    if not key:
        return "Falta configurar a chave da IA (SOCIAL_ANTHROPIC_API_KEY)."
    if contexto == "equipa":
        from . import agente_equipa as team
        team.LOTE.set(lote_id)
        system, tools = team.system(user, lote_id), team.TEAM_TOOLS
    else:
        system, tools = _system(user), TOOLS
    system = system + STYLE_RULES
    with connect() as conn:
        conn.execute("INSERT INTO chat(role, content, created_at, user_id, contexto) VALUES ('user', ?, ?, ?, ?)",
                     (message, datetime.now().isoformat(timespec="seconds"), user.id, contexto))
        history_rows = [dict(r) for r in conn.execute(
            "SELECT role, content FROM chat WHERE user_id=? AND COALESCE(contexto,'')=? ORDER BY id DESC LIMIT 20",
            (user.id, contexto))][::-1]
    messages = [{"role": h["role"], "content": h["content"]} for h in history_rows]
    while messages and messages[0]["role"] != "user":       # a API pede que a conversa comece pela pessoa
        messages.pop(0)
    client = anthropic.Anthropic(api_key=key)
    runner = client.beta.messages.tool_runner(
        model=MODEL, max_tokens=8000, system=system, tools=tools, messages=messages,
        thinking={"type": "adaptive"}, output_config={"effort": "medium"},
    )
    final = None
    for msg in runner:
        final = msg
    if final is None or final.stop_reason == "refusal":
        text = "Não consegui responder a isso. Podes reformular?"
    else:
        text = "\n".join(b.text for b in final.content if b.type == "text").strip() or "Feito."
        missing = [n for n in notes if n.rstrip(".") not in text]
        if missing:
            text += "\n\n" + "\n".join(missing)
    text = humanize(text)
    with connect() as conn:
        conn.execute("INSERT INTO chat(role, content, created_at, user_id, contexto) VALUES ('assistant', ?, ?, ?, ?)",
                     (text, datetime.now().isoformat(timespec="seconds"), user.id, contexto))
    return text
