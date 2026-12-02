# Regra «Poucos canais» (decisão do David, 01/12/2026)

Carretos Group, AURON e Carreto Clips: a **1.ª mensagem privada** recebe sempre uma resposta fixa que encaminha para o
**WhatsApp 24 horas** (assistente com resposta imediata e acompanhamento). Os **comentários** têm resposta curta no fio,
também com o WhatsApp. **Tudo o resto avisa no Telegram.** As contas pessoais do David (Instagram @davidcarretos, Página
«David Carreto Especialista Mercedes», Facebook, TikTok e LinkedIn pessoais) **não entram** nesta regra.

- Interruptor e levantamento: **Mensagens → «Poucos canais»** (`/mensagens/poucos-canais`). Desligada até o David a ligar.
  Ao ligar, as propostas de resposta a mensagens privadas pendentes passam a «substituído pela resposta fixa» (nada é enviado).
- Textos (um só sítio, ⚙ Configurar): `POUCOS_CANAIS_TEXTO` (1.ª mensagem; `{rede}` e `{conta}` no link),
  `POUCOS_CANAIS_COMENTARIO` (`{nome}`, `{whatsapp}`), `POUCOS_CANAIS_SAUDACAO` (Messenger, máx. 160), `INBOX_SPAM_AUTORES`.
  Vazios = textos aprovados (`carretos_social/poucos_canais.py`).
- Código: `carretos_social/poucos_canais.py` (regra, textos, levantamento), `inbox.py` (`_process_dm_rule`,
  `_no_auto_reason`, `simulate`, resumo diário), `linkedin_mail.py` (avisos das mensagens do LinkedIn),
  `tiktok_business.py` (comentários do TikTok, guia em `docs/TIKTOK_COMENTARIOS.md`).

## Mensagens privadas
| Canal | Com a regra ligada |
|---|---|
| Messenger | 1.ª mensagem da conversa, ou 24 h ou mais depois da última mensagem dessa pessoa (⚙ `POUCOS_CANAIS_HORAS`), também só com fotos/anexos/autocolante/partilha: o Studio envia o texto fixo, **sem IA e sem aprovação**, e avisa sem som. Depois: **só aviso** (toca) com nome, conta, texto/anexos e botão «Abrir a conversa». |
| Instagram Direct | A 1.ª mensagem é respondida pela **regra automática do Business Suite** (ligada desde 01/12/2026 só no Instagram, nas 3 contas). O Studio **não envia nada** (não duplicar): regista e avisa. |
| TikTok | Mensagem automática só na app (o David liga à mão). API de mensagens indisponível na UE. |
| LinkedIn | Sem resposta automática possível pela API: aviso no Telegram a partir dos emails do LinkedIn (lembrete às 24 h). |

## Comentários
Resposta curta no fio com o nome e o WhatsApp (no Instagram o número, porque os links não são clicáveis); simples sai
sozinho, sensível espera aprovação; todos avisam no Telegram. Grupos do Facebook: só aviso. Spam vazio/só autocolante das
contas em `INBOX_SPAM_AUTORES`: ignorado. Sem ciclos (resposta a uma resposta da conta → aprovação) e no máximo 1 resposta
automática por pessoa e publicação em 24 h. LinkedIn: o Studio pede ao LinkedIn o nome real do autor.

## Factos (01/12/2026)
Oficinas abertas: Cacém (sede), Lisboa, Almada, Santarém + Coimbra (franchising). Mafra: instalações prontas, abertura
prevista em março de 2027 — **nunca dizer que está aberta**. Não há oficina em Sintra. A ficha antiga «5 oficinas» do
dashboard é corrigida uma vez (`config/conhecimento.yaml → correcoes`).

## Vigilância
Às 21:35 (com a regra ligada): resumo do dia (1.ªs mensagens para o WhatsApp por conta e canal; mensagens «depois da 1.ª»
a precisar de resposta humana) e aviso dos comentários à espera de aprovação há mais de 24 h.

## Mensagens seguintes à 1.ª (02/12/2026)
Dentro da janela de 24 h (depois da 1.ª mensagem), a IA responde no máximo **3 vezes por conversa** para encaminhar
para o WhatsApp (instruções em ⚙ `POUCOS_CANAIS_IA_INSTRUCOES`; sempre com o link curto e a assinatura da marca; nunca
preços, prazos, diagnósticos, moradas ou promessas). Proteção: sem o link curto certo, mais de 400 caracteres, valores
em €, link longo, ou IA a falhar/demorar mais de 15 s → sai o lembrete fixo (⚙ `POUCOS_CANAIS_LEMBRETE`). Não responde a
«obrigado»/«ok»/emoji/gosto/autocolante nem quando alguém da equipa já respondeu na conversa. Reclamações/urgências:
resposta com desculpa e aviso com som. Depois das 3: só aviso. Cada resposta regista «IA n/3 nesta janela». Se a chave da
IA falhar (créditos/expirada), aviso no Telegram uma vez por dia.

## Mensagem em 3 partes, personalizada (decisões do David, 02/12/2026)
1. **Saudação + frase da IA:** «Olá <primeiro nome>» (sem nome, ou nome de empresa/Página → «Olá»).
   - 1.º contacto de sempre, ou passados **6 meses** (⚙ `POUCOS_CANAIS_MESES_BOAS_VINDAS`): boas-vindas —
     Carretos Group: «bem-vindo/bem-vinda à Carretos Group, especialistas em Mercedes-Benz, AMG e Smart!» (o género pelo nome; o
     David aceita errar); AURON: «bem-vindo/bem-vinda à AURON, a plataforma tecnológica do ramo automóvel!»;
     Carreto Clips: «obrigado por acompanhar o Carreto Clips!».
   - Volta antes dos 6 meses: «que bom voltar a falar consigo!». Mensagens seguintes e reclamações: só «Olá <Nome>!». Em reclamações a IA **lamenta a situação e dá seguimento; nunca pede desculpa nem assume culpa** (decisão do David): uma frase com «desculpa», «erro nosso», etc. é recusada e sai o texto fixo; nos comentários vai para aprovação. A IA também **não promete ações** (nada de «pessoalmente», «garantimos», «vamos tratar», «vamos acompanhar», «vamos ver isso consigo»): só lamenta e encaminha (ex.: «Lamentamos a situação e, para vermos o seu caso, fale connosco pelo WhatsApp.»). Se a IA escrever uma dessas promessas, tenta uma vez de novo; se repetir, sai o texto fixo.
   - A IA escreve só a frase sobre o pedido (repete o modelo do carro; nunca preços, prazos, diagnósticos, moradas,
     promessas; sobre garantia nunca sim/não). Sem pergunta (só «olá», foto, autocolante): «Obrigado pela mensagem 🙂».
2. «Fale connosco no WhatsApp 211 45 46 46, tem resposta na hora 👉 <link curto>».
3. «Equipa Carretos Group» / «Equipa AURON» / «Equipa Carreto Clips».
Se a IA falhar (ou a frase tiver €, links, números ou mais de 240 caracteres): 1.ª mensagem → a resposta fixa de sempre;
seguintes → o lembrete fixo. Lançamento: todas as conversas do Messenger (opção A).

**Sem promessas (02/12/2026):** a frase da IA não pode prometer prazos nem ações («já a seguir», «de imediato», «na hora»,
«hoje», «vamos resolver», «calculamos o valor exato», «sem surpresas»…) nem usar «quilometragem» («com os dados do
carro»). Se tiver, a IA gera de novo uma vez; se repetir, sai o texto fixo. A única referência a rapidez é a frase fixa
«tem resposta na hora». Reclamação/urgência na 1.ª mensagem: aviso no Telegram com som.
