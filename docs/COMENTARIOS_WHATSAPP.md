# Comentários: encaminhar para o WhatsApp sem o mostrar aos concorrentes

Decisão do David, 02/12/2026. Aplica-se às contas Carretos Group, AURON e Carreto Clips (Facebook, Instagram,
LinkedIn, YouTube e TikTok). As contas pessoais do David ficam como estavam. O código está em
`carretos_social/comment_rule.py`.

| Comentário | Resposta pública | Mensagem privada |
|---|---|---|
| Pergunta no **Facebook** | curta, sem link nem número («Enviámos-lhe mensagem privada…», com variações) | resposta à pergunta + «Fale connosco no WhatsApp 211 45 46 46, tem resposta na hora 👉 link curto» + «Equipa <marca>» |
| 2.ª a 5.ª pergunta da mesma pessoa no mesmo dia | idem | sem boas-vindas e mais curta |
| 6.ª pergunta ou mais no mesmo dia | «Respondemos-lhe por mensagem privada 🙂» + aviso no Telegram | nenhuma |
| Pergunta no Instagram (até a Meta aprovar), LinkedIn, YouTube ou TikTok; comentário com mais de 7 dias; privada falhou | resposta curta + «Fale connosco no WhatsApp 211 45 46 46» (só o número) | nenhuma (se falhou: aviso no Telegram com o motivo) |
| Sem pergunta (opinião, experiência, elogio) | só agradecimento curto | nenhuma |
| Continuação no mesmo fio, só informação | «Obrigado, <nome>! Respondemos-lhe por mensagem privada 🙂» | nenhuma |
| Continuação com uma pergunta nova | como uma pergunta | nova privada (conta para o travão) |
| Smart com pergunta | como Mercedes-Benz | como Mercedes-Benz (a Carretos faz Mercedes-Benz, AMG e Smart: até 15 anos e até 400.000 km; não aceita com mais de 15 anos OU mais de 400.000 km) |
| Smart sem pergunta | «Obrigado, <nome>! Fazemos também Smart, fale connosco quando quiser 🙂» (sem link nem número) | nenhuma |
| Outra marca (BMW, Audi, VW…), com ou sem pergunta, em todas as redes | só «A Carretos é especializada em Mercedes-Benz, AMG e Smart 🙂» (variações), sem número, sem link, sem «não fazemos» | nenhuma (não conta para as 5); nas mensagens privadas, a mesma frase sem a linha do WhatsApp |
| Concorrência (ex.: MAHLE, outra máquina, outra oficina) | só «Obrigado por partilhar a sua experiência, <nome>! 🙂» (variações), nunca elogio nem comentário à qualidade | nenhuma |
| Reclamação / tema sensível | para aprovação, com o número | nenhuma |

**LinkedIn:** a resposta pública começa sempre por «Olá <nome>!» (ou «Olá!» se a API não der o nome).

**Pergunta ou não:** sem «?» nem palavras de pergunta ou de interesse no texto, nunca é pergunta (mesmo que a IA
diga que sim).

**Palavras:** «peças de qualidade original» (nunca «peças originais»); nos limites, sempre «ou» («mais de 15 anos ou mais
de 400.000 km»). Corrigido em tudo o que sai.

**Respostas fixas saem sozinhas** (modo «Responder sozinho ao simples»), mesmo com a IA na dúvida: agradecimento neutro,
«Fazemos também Smart…», «especializada em Mercedes-Benz, AMG e Smart», continuações. Continuam para aprovação:
reclamações, críticas, insultos, temas sensíveis e comparações com a concorrência.

**Boas-vindas (Carretos Group):** «…especialistas em Mercedes-Benz, AMG e Smart!».

**Regras sempre aplicadas:**
- Nenhuma resposta pública leva um link, nem as palavras «assistente», «agente», «bot», «automático», «24 horas»,
  «24/7» ou «a qualquer hora». Há uma última proteção no envio.
- Uma resposta que vai para aprovação mostra também a mensagem privada (no dashboard e no Telegram). Ao aprovar, sai
  primeiro a privada e depois a pública. Se a privada falhar, a pública passa a ter o número.
- Quando a pessoa responde à privada no Messenger, essa resposta conta como **mensagem seguinte** da regra «Poucos
  canais»: sem boas-vindas, no máximo 3 respostas da IA em 24 h, «obrigado» sem resposta.
- Sem ciclos: no máximo 6 respostas automáticas à mesma pessoa na mesma publicação por dia; a partir daí, aprovação.
- **Instagram:** as mensagens privadas a partir de comentários só ficam ativas quando a Meta aprovar
  `instagram_manage_messages`. Para as ligar: ⚙ Configurar → «Comentários do Instagram · enviar mensagem privada» = sim.
- **Registo:** cada privada fica guardada na tabela `private_replies` e na própria resposta, e chega um aviso no
  Telegram com o texto. As falhas também chegam ao Telegram.
- **Simulador** (Mensagens → Testar resposta → Comentário): mostra a resposta pública e a privada (ou o motivo para
  não haver), em todas as redes da marca, com «n.º de privadas já enviadas a esta pessoa hoje: 0/1/5».
