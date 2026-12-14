# TikTok: comentários das contas da empresa (TikTok API for Business)

O Carretos Studio passa a ler e responder aos **comentários** dos vídeos das contas TikTok da empresa
(**Carretos Group** e **Carreto Clips**), com as mesmas regras das outras redes («Responder sozinho ao simples»,
aprovação, avisos no Telegram, base de conhecimento).

- É uma **app nova e separada** da app TikTok dos rascunhos (Login Kit / Content Posting API, `docs/GUIA_TIKTOK.md`).
  A app dos rascunhos não se mexe.
- A conta **pessoal** (David Carreto, `tt_davidcarreto`) **não** passa por aqui.
- **Mensagens privadas:** a TikTok não disponibiliza a API de mensagens (Business Messaging API) às contas da UE:
  as mensagens privadas respondem-se na app TikTok. A mensagem automática de boas-vindas liga-a o David na app
  TikTok (Perfil → ☰ → Ferramentas de negócio → Mensagens automáticas).
- Código: `carretos_social/tiktok_business.py`.

## Passos (os logins são feitos pelo David)

1. **Passar as contas a «Conta de empresa»** (na app TikTok, com cada conta aberta: Perfil → ☰ → Definições e
   privacidade → Conta → Mudar para Conta de empresa). Fazer em **Carretos Group** e **Carreto Clips**.
2. **Conta de programador:** entrar em <https://business-api.tiktok.com/portal> e registar-se como programador
   (TikTok for Business). Usar a conta da empresa, não a pessoal.
3. **Criar uma app NOVA** (My Apps → Create): nome sugerido «Carretos Studio Comentários».
   Não reutilizar a app dos rascunhos.
4. **Permissões (scopes)** em «TikTok Accounts»: listar vídeos, ler comentários e responder/gerir comentários
   (no portal aparecem como algo do género `video.list`, `comment.list`, `comment.list.manage` / `comment.reply`
   e `user.info.basic`: **confirmar o nome exato no portal**). Pedir só estes.
5. **Redirect URI** (Advertiser/Authorization redirect URL):
   `https://carretosstudio.duckdns.org/contas/tiktok-business/callback`
6. **Revisão da app:** a TikTok revê a app antes de a deixar usar contas reais (descrição do uso: «ferramenta
   interna para responder aos comentários dos vídeos das nossas próprias contas»). Até ser aprovada, a autorização
   pode falhar.
7. **Chaves no Studio:** ⚙ Configurar → `TTB_APP_ID` (App ID) e `TTB_APP_SECRET` (Secret).
   Se o portal mostrar um «Authorization URL» próprio da app, colá-lo em `TTB_AUTH_URL` (opcional).
8. **Autorizar cada conta:** Contas → TikTok Carretos Group → «Ligar os comentários» (e depois o mesmo na
   Carreto Clips). Antes de carregar, ter ESSA conta aberta no TikTok.
9. Pronto: os comentários novos chegam a 💬 Mensagens de 15 em 15 minutos (`TTB_COMMENTS_MINUTES`).
   Na 1.ª leitura só contam os comentários daí para a frente.

## O que fica guardado (.env)

| Variável | O quê |
|---|---|
| `TTB_APP_ID`, `TTB_APP_SECRET` | chaves da app nova (⚙ Configurar) |
| `TTB_TT_CARRETOSGROUP_REFRESH_TOKEN`, `TTB_TT_CARRETOSGROUP_BUSINESS_ID` | autorização da Carretos Group |
| `TTB_TT_CARRETOCLIPS_REFRESH_TOKEN`, `TTB_TT_CARRETOCLIPS_BUSINESS_ID` | autorização da Carreto Clips |
| `TTB_TT_CARRETOSGROUP_LINKED_AT`, `TTB_TT_CARRETOCLIPS_LINKED_AT` | data e hora em que a conta foi ligada (desde 13/12/2026; nas ligações anteriores o Studio mostra «antes de» a data da 1.ª leitura) |
| `TTB_AUTH_URL` (opcional) | URL de autorização mostrado no portal, se for diferente do de omissão |
| `TTB_COMMENTS_MINUTES` (opcional) | intervalo de leitura (mínimo 5, omissão 15) |

O token de acesso fica só em memória e renova-se sozinho com o refresh token.

## Onde se vê o estado (13/12/2026)

- **Contas → TikTok:** ao lado de cada botão «Ligar os comentários» (passa a «Religar» quando já está ligada):
  ✅ ligada desde quando e a última leitura (com quantos comentários novos), ⚠ se a última leitura deu erro
  (com o erro), ⭕ se ainda não está ligada.
- **💬 Mensagens:** as contas TikTok e YouTube mostram o estado da própria rede (TikTok for Business / API do
  YouTube, última leitura). Já não aparece «ainda não ativado na Meta» nem o botão «Ativar na Meta» nessas contas
  (esse botão é só para Instagram e Páginas de Facebook).
- **Poucos canais → TikTok · Comentários:** o mesmo estado real em vez de «Ainda não lidos pelo Studio».
- O estado vem do `.env` e de `data/tiktok_comentarios.json` (última leitura por conta): abrir as páginas não
  chama a API da TikTok.

## O que se lê e porquê (correção de 14/12/2026)

O comentário do David de 13/12/2026, 23:50 («como posso saber o preço da revisão?») não entrou: todas as leituras
diziam «0 novo(s)». No código havia três filtros que o podiam deixar de fora; foram os três corrigidos:

1. **Vídeos:** só se liam os vídeos publicados nos últimos 14 dias. Agora lêem-se sempre os **20 mais recentes**,
   sejam de quando forem (comentários novos em vídeos antigos também entram).
2. **Comentários de cada vídeo:** só a 1.ª página (30) na ordem por omissão da TikTok. Agora pede-se
   `sort_field=create_time`, `sort_order=desc` e `include_replies=true` (os mais recentes primeiro) e lêem-se até 2
   páginas. Se a TikTok recusar estes parâmetros, repete-se sem eles.
3. **Início da contagem:** na 1.ª leitura o Studio só contava daí para a frente; o que foi escrito entre a ligação
   da conta e essa leitura ficava de fora. Agora conta desde a **data da ligação** (`TTB_…_LINKED_AT`) ou, sem ela,
   **24 h antes** da 1.ª leitura. O estado antigo (`data/tiktok_comentarios.json`) é corrigido uma vez.

**Segurança:** um comentário lido com mais de 2 h de atraso (como este) entra com a nota «lido com atraso» e
**nunca tem resposta automática**: avisa no Telegram e fica à espera de aprovação.

Cada leitura fica no registo do agendador com o detalhe: «N comentário(s) novo(s) · X vídeo(s), Y comentário(s)
lidos; de fora: … (escrito pela própria conta / anterior ao início da leitura)» e os erros da API por vídeo.
Comentários de outra conta do mesmo dono (ex.: o TikTok pessoal do David) **não** ficam de fora: entram com a nota
«comentário de outra conta ligada ao Carretos Studio» (em «Responder sozinho» total não se responde a contas nossas).

Diagnóstico na consola (só lê, não entrega ao Studio, não responde):
`sudo -u carretos .venv/bin/carretos tiktok-diagnostico como posso saber o preço` → vídeos lidos e quantos
comentários cada um devolve, campos da API, o que fica de fora e porquê, e onde está o comentário procurado.

## Por confirmar no portal

- URL de autorização das contas TikTok (account holder), como o portal da app «Carretos Studio Comentarios» mostra
  (13/12/2026): `https://www.tiktok.com/v2/auth/authorize?client_key=<TTB_APP_ID>&scope=user.info.basic,user.info.username,
  user.info.stats,user.info.profile,user.account.type,user.insights,comment.list,comment.list.manage,video.list,video.insights
  &response_type=code&state=…&redirect_uri=…/contas/tiktok-business/callback`. O regresso traz `code` (aceita-se também
  `auth_code`). Para trocar o endereço sem mexer no código: `TTB_AUTH_URL` (só a base ou o URL inteiro do portal; o
  `state` e o `redirect_uri` são sempre os do pedido).
- Troca do código: `POST /open_api/v1.3/tt_user/oauth2/token/` com `client_id`, `client_secret`, `grant_type`,
  `auth_code`, `redirect_uri`; renovação em `/tt_user/oauth2/refresh_token/`. O código aceita o token dentro de
  `data` ou no topo da resposta e usa `open_id` como `business_id`.
- Campos dos comentários (`comment_id`, `user_id`, `username`/`display_name`, `text`, `create_time`,
  `parent_comment_id`, `reply_list`, `owner`/`is_owner`): o código aceita estas variantes.
- Apagar respostas (`POST /business/comment/delete/`): só as nossas.
