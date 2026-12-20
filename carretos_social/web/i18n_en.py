"""Modo inglês do Studio (20/12/2026): só para gravar os vídeos da revisão da app na Meta, que pede a interface
em inglês. Liga-se em /idioma?l=en e desliga-se em /idioma?l=pt (fica num cookie só nesse navegador).

Não traduz o Studio inteiro: só as páginas que entram na gravação (entrar, Contas, Mensagens e um comentário).
O que não estiver na lista fica em português. Os textos dos clientes e as respostas não são traduzidos.
"""
from __future__ import annotations

import re

# português → inglês (texto que aparece no ecrã). Os mais compridos são substituídos primeiro.
EN: dict[str, str] = {
    # menu e base
    "Espaço da equipa": "Team space",
    "Publicar à mão": "Publish by hand",
    "Definições": "Settings",
    "Sair": "Sign out",
    "Visão": "Overview",
    "Agenda": "Calendar",
    "Criar e aprovar": "Create and approve",
    "‹ Mensagens": "‹ Messages",
    # entrar
    "Entrar · Carretos Studio": "Sign in · Carretos Studio",
    "Redes do David Carreto e da Carretos Group": "Social networks of David Carreto and Carretos Group",
    "Utilizador ou email": "Username or email",
    "Palavra-passe": "Password",
    "Esqueci-me da palavra-passe": "I forgot my password",
    ">Entrar<": ">Sign in<",
    # contas
    ">Contas<": ">Accounts<",
    "ⓕ Facebook e Instagram (Meta)": "ⓕ Facebook and Instagram (Meta)",
    "Ligar com o Facebook": "Connect with Facebook",
    "Autorizado por": "Authorized by",
    "Confirme abaixo a que conta corresponde cada uma.": "Confirm below which account each one belongs to.",
    "Página(s) e": "Page(s) and",
    "Instagram(s).": "Instagram account(s).",
    "Endereço de retorno:": "Redirect URL:",
    "🩺 Verificar todas as ligações agora": "🩺 Check all connections now",
    "Também é feito sozinho uma vez por dia; se alguma deixar de funcionar, avisa aqui, por email e pelo Telegram.":
        "It also runs by itself once a day; if a connection stops working, it warns here, by email and on Telegram.",
    "Por ligar": "Not connected",
    "✓ Ligada": "✓ Connected",
    "Voltar a ligar": "Reconnect",
    "Desligar": "Disconnect",
    "Testar": "Test",
    "Guardar vozes": "Save voices",
    "Modo assistido": "Assisted mode",
    "Rascunhos no TikTok": "TikTok drafts",
    "Página de Facebook": "Facebook Page",
    "(Página de": "(Page on",
    "Instagram pessoal": "personal Instagram",
    "Facebook pessoal": "personal Facebook",
    "TikTok pessoal": "personal TikTok",
    "LinkedIn pessoal": "personal LinkedIn",
    "LinkedIn empresa": "LinkedIn company",
    "Autorize as Páginas e os Instagrams": "Authorize the Pages and Instagram accounts",
    "de todos os portefólios": "from all business portfolios",
    "(Carreto's e RibaMotor; na janela do Facebook use \"Editar acesso\" e marque tudo). Os Instagrams sem Página também aparecem.":
        "(Carreto's and RibaMotor; in the Facebook window use \"Edit access\" and select all). Instagram accounts without a Page also appear.",
    "Última autorização:": "Last authorization:",
    "sem Página": "without a Page",
    "portefólios:": "portfolios:",
    "· desde": "· since",
    "volte a ligar antes de": "reconnect before",
    "· verificada": "· checked",
    "— escolher —": "— choose —",
    "Nenhum Instagram profissional autorizado com este nome.": "No professional Instagram account authorized with this name.",
    "Nenhuma Página autorizada.": "No Page authorized.",
    "Ligadas:": "Connected:",
    "Deixa de publicar automaticamente.": "It stops publishing automatically.",
    "Guardar ligações (Facebook/Instagram)": "Save connections (Facebook/Instagram)",
    "Só liga as contas onde escolheu uma Página/Instagram.": "Only connects the accounts where you chose a Page/Instagram.",
    "Associar": "Link",
    "✓ Já respondi": "✓ Already replied",
    "De: <b>": "From: <b>",
    "↳ resposta no fio do comentário:": "↳ reply in the comment thread:",
    "↳ resposta privada:": "↳ private reply:",
    ">Abrir<": ">Open<",
    "LinkedIn · mensagens": "LinkedIn · messages",
    "perfil do David": "David's profile",
    "Direct do Instagram": "Instagram Direct",
    "· alterado": "· changed",
    "Página de Facebook": "Facebook Page",
    "comentário": "comment",
    "mensagem": "message",
    "Guardar": "Save",
    # mensagens
    "Mensagens e comentários": "Messages and comments",
    "Respostas no Instagram, nas Páginas de Facebook e na página LinkedIn Carretos Group: a IA responde em poucas palavras, no tom da marca, e encaminha sempre para o":
        "Replies on Instagram, Facebook Pages and the Carretos Group LinkedIn page: the AI replies in a few words, in the brand's tone, and always points to",
    ". Nunca inventa preços nem factos; spam não é respondido; reclamações e urgências chegam também ao Telegram.":
        ". It never makes up prices or facts; spam gets no reply; complaints and urgent cases also go to Telegram.",
    "Facebook e Instagram:": "Facebook and Instagram:",
    "LIGADO": "ON",
    "O Studio lê os comentários e as mensagens, avisa no Telegram e envia as respostas que aprovar.":
        "The Studio reads comments and messages, alerts on Telegram and sends the replies you approve.",
    "⏸ Desligar": "⏸ Turn off",
    "Testar resposta": "Test a reply",
    "(não envia nada)": "(sends nothing)",
    ">Conta<": ">Account<",
    ">Tipo<": ">Type<",
    "Mensagem privada": "Private message",
    "Quem comentou": "Who commented",
    "Texto recebido": "Received text",
    "Situação": "Situation",
    "Comentário normal": "Regular comment",
    "Ver a resposta": "See the reply",
    "Últimos comentários e mensagens": "Latest comments and messages",
    "Mostrar:": "Show:",
    "todas as contas": "all accounts",
    "só automáticas": "automatic only",
    "Filtrar": "Filter",
    "🧪 Testar respostas automáticas": "🧪 Test automatic replies",
    "resposta(s) à espera de aprovação.": "reply(ies) waiting for approval.",
    "comentário de": "comment by",
    "mensagem privada de": "private message from",
    "por responder": "waiting for reply",
    ">respondido<": ">replied<",
    ">respondida<": ">replied<",
    ">ignorado<": ">ignored<",
    "Aprovar / Editar / Ignorar": "Approve / Edit / Ignore",
    "↳ proposta:": "↳ proposed reply:",
    "↳ resposta:": "↳ reply:",
    "Avisos recebidos da Meta": "Notifications received from Meta",
    "Diagnóstico da Meta (Facebook e Instagram)": "Meta diagnostics (Facebook and Instagram)",
    "Verificar agora (só leitura)": "Check now (read only)",
    "Ainda não verificado.": "Not checked yet.",
    "Configuração do webhook na app da Meta": "Webhook setup in the Meta app",
    "URL de retorno:": "Callback URL:",
    "Token de verificação:": "Verify token:",
    "(escondido)": "(hidden)",
    "📋 Copiar o token": "📋 Copy the token",
    "Objetos e campos:": "Objects and fields:",
    "📋 Copiar": "📋 Copy",
    # um comentário
    "Comentário #": "Comment #",
    "ver a publicação": "see the post",
    "categoria:": "category:",
    "Categoria:": "Category:",
    ">De:<": ">From:<",
    "à espera de aprovação": "waiting for approval",
    "Resposta proposta": "Proposed reply",
    "✉️ Mensagem privada que sai antes": "✉️ Private message sent first",
    "(Private Reply; se falhar, a resposta pública passa a ter o número )":
        "(Private Reply; if it fails, the public reply includes the phone number)",
    "Pode editar o texto antes de enviar. Sai no fio do comentário.":
        "You can edit the text before sending. It is posted in the comment thread.",
    "Enviar esta resposta agora? Fica publicada no comentário.":
        "Send this reply now? It will be posted on the comment.",
    "✓ Aprovar e enviar": "✓ Approve and send",
    "Ignorar este comentário (não responde)?": "Ignore this comment (no reply)?",
    "✕ Ignorar": "✕ Ignore",
    "Já respondido": "Already replied",
    "Já ignorado": "Already ignored",
    ">pergunta<": ">question<",
    ">proposta<": ">proposed<",
    "Comentário": "Comment",
}

_KEYS = sorted(EN, key=len, reverse=True)
# os espaços do texto podem ter quebras de linha no HTML: casa qualquer sequência de espaços
_RX = re.compile("|".join(re.escape(k).replace(r"\ ", r"\s+") for k in _KEYS))
_NORM = {" ".join(k.split()): v for k, v in EN.items()}
_SCRIPT = re.compile(r"(<script\b.*?</script>|<style\b.*?</style>)", re.S | re.I)
# Na gravação só interessa o essencial: os parágrafos de ajuda (em português) ficam escondidos.
_HIDE_HELP = "<style>p.muted,.help-pt{display:none!important}</style>"


def translate(html: str) -> str:
    """Troca os textos conhecidos por inglês, fora de <script>/<style>, e marca a página como inglesa."""
    parts = _SCRIPT.split(html)
    for i in range(0, len(parts), 2):                # as partes ímpares são <script>/<style>: ficam iguais
        parts[i] = _RX.sub(lambda m: _NORM.get(" ".join(m.group(0).split()), m.group(0)), parts[i])
    out = "".join(parts).replace('<html lang="pt-PT">', '<html lang="en">', 1)
    return out.replace("</head>", _HIDE_HELP + "</head>", 1)
