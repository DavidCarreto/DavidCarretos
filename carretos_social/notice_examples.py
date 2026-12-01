"""Exemplos do formato novo dos avisos do Telegram (pedido do David, 29/11/2026). Só para ver como ficam:
os avisos verdadeiros não mudam até o David aprovar. Os botões abrem uma página a dizer que é um exemplo."""
from __future__ import annotations

EXAMPLES = [
    ("aprovar", "✋ Aprovar (toca)", False,
     "[EXEMPLO]\n✋ <b>APROVAR</b> · <b>Carretos Group</b> · <b>Facebook</b>\n<b>Comentário a uma publicação</b>\n👤 Pedro Gil\n"
     "💬 «Nunca tive problemas, mas carros a diesel por essa e outras quantas razões, não obrigado!»\n"
     "🏷 Polémica / debate\n✍️ <b>Proposta:</b> Olá Pedro! Obrigado pela partilha. Cada motor tem as suas vantagens "
     "e, seja diesel ou gasolina, estamos cá para cuidar do seu Mercedes.",
     [("✓ Aprovar", "aprovar"), ("✎ Editar", "editar"), ("✕ Ignorar", "ignorar"), ("🔗 Ver publicação", "ver")]),
    ("auto", "🤖 Respondido sozinho (sem som)", True,
     "[EXEMPLO]\n🤖 <b>Respondido sozinho</b> · <b>AURON</b> · <b>Instagram</b>\n<b>Comentário a uma publicação</b>\n👤 @ana.costa\n💬 «🔥🔥»\n"
     "↩️ Obrigado, Ana! 🔥",
     [("🗑 Apagar resposta", "apagar"), ("🔗 Ver", "ver")]),
    ("elogio", "👏 Elogio à equipa (sem som)", True,
     "[EXEMPLO]\n👏 <b>Elogio a Ricardo</b> · <b>Carreto Clips</b> · <b>Facebook</b> · respondido sozinho\n<b>Comentário a uma publicação</b>\n👤 Rui Costa\n"
     "💬 «O Ricardo foi impecável!»\n↩️ Olá Rui! Obrigado, vamos passar a mensagem ao Ricardo, ele vai gostar de saber 🙌",
     [("🗑 Apagar resposta", "apagar"), ("🔗 Ver comentário", "ver")]),
    ("reclamacao", "⚠️ Reclamação (toca)", False,
     "[EXEMPLO]\n⚠️ <b>Reclamação</b> · <b>Carretos Group</b> · <b>Facebook</b> · já respondido com o WhatsApp\n<b>Mensagem privada (Messenger)</b>\n👤 Joana Lopes\n"
     "💬 «Fiz a revisão e o carro ficou pior, quero falar com alguém.»\n"
     "↩️ Olá Joana! Lamentamos o sucedido. Fale connosco no WhatsApp com a matrícula e a oficina, para tratarmos "
     "disto já: https://wa.me/message/DZWX5EZATYSWF1\n👀 <b>Convém ver pessoalmente.</b>",
     [("🔗 Abrir no Studio", "ver")]),
    ("convite", "📨 Convite pessoal (sem som)", True,
     "[EXEMPLO]\n📨 <b>Convite</b> · <b>David Carreto</b> · <b>Instagram</b> · respondido sozinho\n<b>Comentário a uma publicação</b>\n👤 @radio.auto\n"
     "💬 «Olá David, gostava de te convidar para uma entrevista na rádio.»\n"
     "↩️ Obrigado pelo convite! Envia-me mensagem por Direct e falamos 👊",
     [("🗑 Apagar resposta", "apagar"), ("🔗 Ver", "ver")]),
    ("dm", "✉️ Mensagem privada pessoal (toca)", False,
     "[EXEMPLO]\n✉️ <b>Mensagem privada</b> · <b>David Carreto</b> · <b>Instagram</b> · sem resposta automática\n<b>Mensagem privada (Direct)</b>\n👤 @amigo\n"
     "💬 «Olá David, podemos falar amanhã?»\nResponde na app.",
     [("🔗 Abrir no Studio", "ver")]),
    ("spam", "🚫 Spam (sem som)", True,
     "[EXEMPLO]\n🚫 <b>Spam / ofensa</b> · <b>Carretos Group</b> · <b>Instagram</b> · sem resposta\n<b>Comentário a uma publicação</b>\n👤 @ganhe.dinheiro\n"
     "💬 «Ganhe 5000€ por semana a partir de casa, clique aqui»\nSe quiser, apague ou oculte na rede.",
     [("🔗 Ver", "ver")]),
    ("resumo", "📊 Resumo do dia (sem som)", True,
     "[EXEMPLO]\n📊 <b>Resumo de hoje</b> · respostas automáticas\n"
     "🤖 Enviadas sozinhas: <b>14</b> · ✋ à espera de aprovação: <b>3</b> · recebidos: 19\n"
     "Por conta: Carretos Group 6 · AURON 4 · Carreto Clips 3 · David Carreto 1\n"
     "Por categoria: elogios 7 · perguntas simples 4 · dúvidas técnicas 2 · emojis 1",
     [("🔗 Ver as automáticas", "ver")]),
]


def send_example(key: str) -> str:
    """Envia UM exemplo. Devolve o nome do exemplo enviado."""
    from . import notify
    from .routine import dashboard_url
    for k, label, silent, text, buttons in EXAMPLES:
        if k == key:
            notify.send(text, buttons=[(t, dashboard_url(f"/exemplo-aviso?botao={b}")) for t, b in buttons],
                        html=True, silent=silent, per_row=2)
            return label
    raise ValueError("Esse exemplo não existe.")
