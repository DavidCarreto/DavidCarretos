# Telegram por pessoa (equipa)

Decisão do David a 02/12/2026: a equipa recebe os avisos das publicações sem depender do Telegram do David.

## Ligar
- Cada pessoa, em **A minha conta**, carrega em **Ligar o meu Telegram**: abre `t.me/<bot>?start=<código>`.
  O código é pessoal, vale 24 h e só funciona uma vez (na base de dados só fica o hash; nunca aparece nos registos
  nem no endereço da página). Ao carregar em **Iniciar** no Telegram, o bot guarda o chat dessa pessoa.
- Na ficha da pessoa (Equipa) quem gere a equipa vê o estado e pode **Desligar** ou **Enviar aviso de teste**
  (ligar é sempre a própria pessoa).
- Desativar ou apagar o utilizador desliga o Telegram dele.
- Quem não ligar o Telegram recebe estes avisos por email («Carretos Studio · …», conta SMTP do ⚙).

## O que recebe cada um
| Aviso | David (chat de sempre) | Quem tem «Aprovar e agendar» na conta |
|---|---|---|
| «Para aprovar» (título, conta, data, legenda curta, miniatura, «✓ Aprovar», «Abrir no Studio») | sim | sim |
| Hora de publicar à mão / Rascunho enviado para o TikTok (legenda em bloco para copiar) | sim (como antes) | sim |
| Publicado / Falhou (com o motivo) | sim (como antes) | sim |
| Mensagens e comentários de clientes, reclamações, avaliações, alertas do sistema | sim | **não** |

O «Para aprovar» sai uma vez por publicação (tabela `tg_avisos`); na 1.ª vez que o agendador corre só marca as que já
existiam, para não mandar dezenas de avisos de uma vez.

## «✓ Aprovar» pelo Telegram
1. Carregar em «✓ Aprovar» → o bot pergunta «Aprovar #N em <conta> para <data>?» (✓ Sim, aprovar / Cancelar).
2. Só aprova se: o chat é privado e está ligado a um utilizador ativo (o chat de sempre conta como o do David), a
   pessoa tem «Aprovar» nessa conta, a publicação ainda está «Para aprovar», tem data futura, a data não mudou desde a
   pergunta e não tem problemas (os mesmos do botão «Guardar e aprovar»).
3. Fica no histórico: «Aprovada por <pessoa> pelo Telegram».

## Técnica
- `carretos_social/team_telegram.py`; o bot lê as mensagens e os botões no agendador (`getUpdates`, long-poll).
- Como o agendador já lê as mensagens do bot, «⚙ → descobrir o chat» usa o último chat que escreveu ao bot.
