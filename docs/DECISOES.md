# Decisões do David (28/11/2026)

| Tema | Decisão |
|---|---|
| ManyChat | Remover a integração do Facebook e cancelar a subscrição PRO (automações e contactos ficam no ManyChat). |
| Integrações antigas do perfil de Facebook | Remover só as que têm permissões expiradas; as ativas decidem-se uma a uma. |
| Cadência Carretos Group | Instagram 4 · Facebook 3 · TikTok 3 por semana (config/strategy.yaml). |
| Instagram pessoal @davidcarretos | Ligar só para avisos: comentários com proposta neutra; mensagens privadas só aviso no Telegram. Nada sai sem aprovação. |
| Regra do Hotmail | Regra 1: De contém messages-noreply@linkedin.com E Assunto inclui "mensagem" ou "message". Regra 2: De contém inmail-hit-reply@linkedin.com. Acertar depois com o remetente das mensagens da página. |
| Meta | Verificação da Empresa primeiro (feita pelo David no Gestor de Negócios); a Revisão da App depois, revista em conjunto antes de submeter (docs/META_REVISAO.md). |
| LinkedIn Standard | Preparar o pedido; submeter só quando o David disser (docs/LINKEDIN_STANDARD.md). |
| Conta de email do Studio | É a mesma do sistema de avaliações (carretoshoprepair@gmail.com). Manter por agora, com palavras-passe de aplicação PRÓPRIAS do Studio (nunca a "carretos-avaliacoes"); mudar para conta própria mais tarde. |
| Integrações AURON / Carreto Clips / @carretos_group | Ver e só relatar (sem remover nada). |
| Política de privacidade | Aprovada (PT + EN), com eliminação a pedido por email e guarda máxima de 12 meses (limpeza automática diária). |

## 29/11/2026 · App da Meta em Live com Standard Access (sem revisão, sem Fornecedor de Tecnologia)
- Testado com uma pessoa sem função na app: chegam os comentários do Facebook e do Instagram (Carreto Clips e AURON) e
  o Messenger. NÃO chegam os Directs do Instagram (nem com o pedido aceite): exigem Advanced Access.
- Directs do Instagram: responder na app do Instagram / Meta Business Suite, com resposta instantânea para o WhatsApp.
- O David não quer ser Fornecedor de Tecnologia (irreversível). Interruptor geral em Mensagens para desligar o
  Facebook/Instagram no Studio.

## 29/11/2026 · Respostas automáticas ligadas («Responder sozinho ao simples»)
- As 9 contas estão no modo novo, com limite de 50 por dia: as 7 da Carretos (Carretos Group IG/FB/LinkedIn,
  AURON IG/FB, Carreto Clips IG/FB) e as 2 pessoais do David (Instagram @davidcarretos e Página «David Carreto
  Especialista Mercedes»). Ativadas pelo David a 29/11/2026.
- Mensagens privadas das redes pessoais: só aviso no Telegram, sem resposta (em qualquer modo).
- Resumo diário das respostas automáticas no Telegram às 21:30 nos 2 primeiros dias (29 e 30/11/2026).
- Oficinas: 5 (Almada, Cacém, Lisboa, Mafra, Santarém) + Coimbra em franchising. Sem lista de nomes da equipa.
- Ofensas/spam: sem resposta, registadas e com aviso no Telegram.

## 29/11/2026 · YouTube ligado
- Projeto Google Cloud próprio «carretos-studio-youtube» (conta carretoshoprepair@gmail.com, sem faturação, ecrã de
  autorização «Em produção», nada submetido). APIs: YouTube Data v3 e YouTube Analytics.
- Canal Carretos Group (@carretosgroup, 2590 subscritores) ligado às 20:51. Comentários com as mesmas regras das
  outras redes da Carretos («Responder sozinho ao simples», limite 50/dia).
- Até à verificação/auditoria da Google os vídeos saem privados (aviso no Telegram para os tornar públicos).
- Projetos existentes que NÃO se tocam: carretos-reviews, carretos-redes-sociais, Resposta-auto-reviews-carretos.

## 29/11/2026 · YouTube: auditoria da API enviada
- Vídeo de demonstração Não listado: https://youtu.be/90VWztApzR8. Auditoria «YouTube API Services» enviada pelo David
  (sem quota extra). Verificação OAuth não submetida (uso interno, ≤100 utilizadores): a app funciona em produção com o
  aviso «app não verificada» no login.
- Quando a Google aprovar a auditoria: ⚙ YT_PUBLICO = sim (os vídeos passam a sair públicos).

## 30/11/2026 · Visual claro (pedido do David)
- Fundo branco, cantos retos em tudo, botões preenchidos sem contorno (altura ~36 px). Botão principal com degradê
  violeta → índigo → azul; os tons foram escurecidos (#7C4DEB → #5B5BD6 → #3A6FD8) para o texto branco ter contraste
  ≥ 4.5:1 em todo o degradê (com #8B5CF6/#6366F1/#4F8AE6 o fim azul só dava 3.4:1).
- Tokens num só sítio (`static/style.css`, `:root`); white-label: `<body data-tenant="x">` + bloco `[data-tenant="x"]`.
- «Rejeitar», «Ajustar», «Atualizar» e dar acessos passam a botões secundários; perigo (vermelho) só para apagar,
  desligar e desativar. (O editor IMG.LY saiu a 13/12/2026: ver abaixo.)
- Tipos de letra (30/11/2026, pedido do David: mais modernos e finos): **Manrope** no texto e **Outfit** (fino, 200/300)
  no nome «Carretos Studio» e nos títulos; alojados no próprio Studio (`static/fonts`, licença OFL), sem pedidos à Google.
- Nomes das redes no nome de cada conta (ex.: «Carretos Group (Instagram)»): a palavra da rede nas cores do logótipo
  real e num tipo de letra parecido (decisão do David, sem ícone à parte): Instagram em letra manuscrita (Grand Hotel)
  com o degradê, Facebook azul (Montserrat), TikTok preto com ciano/rosa (TikTok Sans, o oficial), LinkedIn azul
  (Source Sans 3), YouTube vermelho (Roboto Condensed). Todos OFL e alojados no Studio (`web/netbrand.py`, `static/fonts`).

## 01/12/2026 · Poucos canais
Carretos Group, AURON e Carreto Clips: 1.ª mensagem privada → resposta fixa com o WhatsApp 24 h (Messenger pelo Studio;
Instagram pela regra automática da Meta); depois só aviso; sem IA nas mensagens privadas. Comentários: resposta curta com o
WhatsApp. Contas pessoais do David fora da regra. Mafra ainda não abriu (março de 2027). Ver `docs/POUCOS_CANAIS.md`.

## 08/12/2026 · Estilo «Escuro premium» no Instagram pessoal
Só `ig_davidcarreto` e a Página «David Carreto Especialista Mercedes»: imagens escuras e limpas (sem texto, 4:5; vídeos
9:16; capa = fotograma escuro sem título), legendas ≤150 caracteres e ≤3 hashtags, grelha alternada com
pré-visualização na Agenda, aviso nas colaborações. Restantes contas sem alterações. Ver `docs/ESTILO_ESCURO_PREMIUM.md`.

## 13/12/2026 · Fase 5 (arrumação): saiu o editor IMG.LY
- O editor de vídeo e imagem IMG.LY CE.SDK (prova de conceito) foi retirado: pacote `carretos_social/editor`, rotas
  `/editor/…`, página `editor.html`, `static/editor/`, botões «✂ Editar» nas publicações, botão das publicações de
  teste do editor, comando `editor-teste`, chaves ⚙ `EDITOR_ATIVO`, `EDITOR_MOTOR`, `IMGLY_LICENSE`, `IMGLY_VERSION`
  e `docs/editor/`. As versões já gravadas pelo editor continuam nas publicações (nada se apagou da base de dados).
- O **editor de vídeo próprio do Studio** (`carretos_social/media/video_editor.py`: cortes, legendas, montagens) fica.
- As chaves antigas que ainda estejam no `.env` do servidor deixam de ser lidas (não fazem nada).

## 14/12/2026 · «Publicar à mão»: botão «✕ Retirar»
- Cada publicação em «Publicar à mão» (/manual) tem «✕ Retirar» ao lado de «✓ Já publiquei», com confirmação
  («Retirar esta publicação da lista? Não foi publicada.»). Só aparece a quem tem «Aprovar» nessa conta.
- Retirar = estado novo **«retirada»** (`withdrawn`): sai da lista, não conta como publicada (métricas, resumo semanal,
  calendário da equipa, histórico), não se aprova nem rejeita outra vez e **não apaga ficheiros** (pode apagar-se
  depois com `apagar-publicacoes`, se o David quiser).
- Diagnóstico na consola (só lê): `carretos manual-lista 11 12 13`.

## 16/12/2026 — Teste operacional do Muse: segurança ao aprovar e regra de imagem
- «TESTE», «teste interno» e «não publicar» (título, legenda ou texto da story) bloqueiam aprovar e publicar.
- Data no passado bloqueia APROVAR (as já aprovadas cuja hora chega continuam a sair).
- «Aprovar todas / as selecionadas» mostra primeiro um resumo (rede, conta, data, o que fica de fora e porquê);
  só aprova as que lá estavam.
- Cada cartão de «Pendentes» diz a rede por extenso (ex.: «David Carreto (TikTok pessoal)») e marca 🧪 teste e
  ⏰ data no passado.
- «Só texto» avisa as contas que ficaram de fora.
- Regra de imagem das contas pessoais: ver docs/ESTILO_ESCURO_PREMIUM.md (TikTok pessoal incluído).
- A equipa é autónoma nas contas da Carretos Group e da AURON; o David pode publicar em todas; o Telegram não serve
  para aprovar publicações da equipa.
