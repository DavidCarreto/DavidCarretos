# Revisão da app «Carretos Studio» na Meta — 2.º pedido (preparado a 20/12/2026)

## Porque foi recusado o 1.º pedido (29/11/2026, resposta a 18/12/2026)
A Meta aceitou o caso de uso, mas recusou 14 das 15 permissões porque o vídeo era uma montagem de capturas
paradas. Pede uma **gravação real do ecrã**, de ponta a ponta: entrada com o Facebook, autorização das
permissões e cada permissão a ser usada no Studio, com a interface em inglês, legendas e explicação dos botões.

## O que pedimos desta vez (6 em vez de 15)
O Studio já funciona em Standard Access para as contas do David. Só pedimos o que falta:

| Permissão | Para quê |
|---|---|
| instagram_manage_messages | ler os Directs de clientes e responder; resposta privada a quem comenta |
| instagram_manage_comments | ler e responder aos comentários do Instagram |
| Business Asset User Profile Access | mostrar o nome de quem comenta/escreve |
| instagram_basic | obrigatória para as duas do Instagram |
| pages_read_engagement | obrigatória para as duas do Instagram |
| pages_show_list | obrigatória para as duas do Instagram |

## Antes de gravar (checklist)
- Studio em inglês neste navegador: abrir `https://carretosstudio.duckdns.org/idioma?l=en`
  (no fim: `/idioma?l=pt`).
- Facebook em inglês (Definições → Idioma), só durante a gravação — decisão do David.
- Sessão do Facebook aberta no Chrome (o David escreve a palavra-passe se for pedida).
- Uma publicação no Instagram @carretos_group para o comentário de teste.
- Quem faz o comentário e o Direct de teste: uma conta com função na app (ex.: @davidcarretos) —
  em Standard Access a Meta só entrega ao Studio os Directs de quem tem função na app.
- Nenhuma publicação agendada para a hora da gravação.

## Guião do vídeo (≈3–4 min, 1 vídeo serve para as 6 permissões)
Legendas em inglês por cima (o Studio junta-as depois da gravação).

1. **Sign in** — `carretosstudio.duckdns.org/login`, entrar no Studio.
   Legenda: «Carretos Studio is the internal tool our team uses to manage the Facebook Pages and Instagram
   accounts of our Mercedes-Benz workshops.»
2. **Facebook Login** — Accounts → «Connect with Facebook» → janela do Facebook → «Continue as David» →
   «Edit access» → escolher as Páginas e os Instagrams → mostrar as permissões pedidas → «Save».
   Legenda: «The admin connects the business's Pages and Instagram accounts with Facebook Login and grants
   the requested permissions.»
3. **pages_show_list / instagram_basic** — de volta às Accounts: aparecem as Páginas e os Instagrams
   autorizados; escolher a Carretos Group → «Save connections».
   Legenda: «pages_show_list and instagram_basic: we list the Pages and their linked Instagram accounts so
   the admin can choose which ones the Studio manages.»
4. **instagram_manage_comments + pages_read_engagement + Business Asset User Profile Access** — comentar
   (da conta de teste) numa publicação da @carretos_group: «How much is a service for my C-Class?» → no
   Studio, Messages → o comentário aparece com o **nome de quem comentou** → abrir → resposta proposta →
   «Approve and send» → mostrar a resposta publicada no Instagram.
   Legenda: «instagram_manage_comments: the Studio reads new comments and posts the reply the team approves.
   Business Asset User Profile Access: we show the commenter's name so the team knows who they are replying
   to.»
5. **instagram_manage_messages** — (a) a resposta privada ao comentário chega ao Direct da conta de teste;
   (b) a conta de teste manda um Direct «Hi, can I book a service?» → aparece em Messages → resposta →
   enviada → mostrar no Instagram.
   Legenda: «instagram_manage_messages: the Studio reads Direct messages and private replies to comments, and
   sends the reply the team approves, pointing customers to our WhatsApp.»
6. **Fim** — Studio em português de novo; apagar o comentário de teste.

## Textos para o formulário (Permission usage), em inglês
- **instagram_manage_messages**: «Carretos Studio is an internal tool used only by our company's staff
  (Carretos Group, Mercedes-Benz workshops in Portugal) to manage our own Instagram business accounts. We use
  instagram_manage_messages to read Direct messages and private replies to comments sent to our accounts and
  to reply to customers, after a team member approves the reply. Replies point customers to our WhatsApp,
  where bookings are handled.»
- **instagram_manage_comments**: «We read new comments on our own Instagram posts and publish the reply that
  a team member approves, so no customer question is left unanswered.»
- **Business Asset User Profile Access**: «We show the name and username of the person who commented or sent a
  message, so our staff can address them correctly and see who they are replying to. We do not store or
  share this data outside the tool.»
- **instagram_basic / pages_read_engagement / pages_show_list**: «Required to list our own Pages and their
  linked Instagram accounts, and to read the comments and engagement on our own posts.»
- Nota para o revisor: «All accounts belong to our business (Business portfolios Carreto's and RibaMotor).
  The app is not offered to other businesses.»
