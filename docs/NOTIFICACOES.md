# Mensagens do Carretos Studio (Telegram @carretos_studio_bot e email)

Todas as mensagens do Telegram começam por "📣 Carretos Studio · ". Os emails têm assunto "Carretos Studio · …".
As rotinas a horas fixas usam a hora de Lisboa e nunca se repetem no mesmo dia (mesmo que o agendador reinicie).

| Mensagem | Quando | Canal |
|---|---|---|
| 📲 Hora de publicar em … (legenda + ficheiros + link "Publicar à mão") | À hora marcada, para contas em modo assistido: Facebook pessoal, página LinkedIn (até à aprovação) e o que a TikTok recusar | Telegram |
| Legenda para o TikTok (+ link "Publicar à mão") | À hora marcada, quando um vídeo vai para os rascunhos da app TikTok | Telegram + email |
| ♪ Rascunho enviado para o TikTok | À hora marcada, quando um carrossel/foto vai para os rascunhos (já leva a legenda) | Telegram |
| ✅ Publicado em … (com link) | Quando uma publicação sai sozinha (Instagram, Facebook Página, LinkedIn) | Telegram |
| ⚠️ Falhou a publicação #… | Na hora, quando uma publicação falha | Telegram |
| Ligações com problemas | 08:30, verificação diária; só quando uma ligação passa a falhar (uma vez) | Telegram + email + aviso no dashboard |
| 📝 Por aprovar nas próximas 24h | 09:00, só se houver publicações com data nas próximas 24 h por aprovar | Telegram |
| Ligações a renovar | 09:00, a 14, 7, 3 e 1 dia(s) antes e no dia em que expira (depois: todos os dias) | Telegram + aviso no dashboard |
| 🗓 Resumo semanal | Domingo às 09:00 (últimos 7 dias; até 13/12/2026 era à segunda) | Telegram |
| 💬 Comentários e mensagens (à espera de aprovação, respondidos sozinhos, só aviso) | Na hora, por cada um (ver `docs/MENSAGENS.md` e 💬 Mensagens) | Telegram |
| 🙈 Ignorado (só nas contas da equipa: grupos Carretos Group e AURON) | Na hora, sem som, para os comentários que o Studio ignora logo à entrada, com «Porquê: …» (decisão do David a 13/12/2026) | Telegram |

Tudo o que é para publicar à mão também fica no dashboard → **Publicar à mão** (legenda para copiar, ficheiros,
"Já publiquei"), mesmo sem Telegram.

## Para que chat vão

- **Telegram do David** = `TELEGRAM_CHAT_ID` (⚙ Configurar). Vão para lá **todas** as mensagens desta tabela:
  os avisos de comentários e mensagens (`inbox._tg` → `notify.send`) e o resumo semanal (`routine.weekly_summary` →
  `notify.send`) usam o mesmo envio e o mesmo chat.
- **Membros da equipa** com o Telegram ligado recebem só os pedidos de aprovação das publicações deles, no chat de
  cada um (`team_telegram`); quem não ligou recebe por email.
- Desde 13/12/2026 cada linha do registo de avisos (⚙ Configurar → Registos, `data/avisos_comentarios.jsonl`) diz
  «enviado para o chat …1234» (só os últimos 4 dígitos).
- Diagnóstico na consola (só lê, não envia nada):
  `sudo -u carretos .venv/bin/carretos telegram-destino --item 491` → nome do chat, últimos 4 dígitos e a linha do
  registo desse comentário.
- Ver como fica um aviso «🙈 Ignorado» de um comentário simulado (não envia nem grava):
  `sudo -u carretos .venv/bin/carretos aviso-teste`; com `--enviar` manda-o ao Telegram do David marcado «🧪 TESTE».

## Textos públicos (13/12/2026)

As mensagens automáticas, os comentários e as saudações só encaminham para o **WhatsApp 211 45 46 46**; nunca dão
preços nem marcam. Nunca levam «assistente», «agente», «bot», «24h», «24 horas», «a qualquer hora», «resposta na
hora», nem o 91 030 34 08. Os textos do ⚙ com essas palavras voltam ao texto de omissão no arranque do servidor
(fica no registo), e uma resposta da IA que as tenha nunca sai sozinha: fica à espera de aprovação.
