# Prompt para o Claude no Chrome · Fornecedor de Tecnologia + Advanced Access (NÃO submeter)

Decisão do David a 29/11/2026: aceitar ser Fornecedor de Tecnologia (irreversível) para pedir o Advanced Access.
Pedido mínimo: só o que hoje não funciona em Standard Access (Directs do Instagram e nome de quem escreve).

```
Objetivo: na app da Meta "Carretos Studio", aceitar ser Fornecedor de Tecnologia e preencher o pedido de Revisão
da App (Advanced Access) para os Directs do Instagram e para o nome de quem comenta/escreve, SEM SUBMETER.
O David autoriza EXPRESSAMENTE: aceitar o estatuto de Fornecedor de Tecnologia (sabe que é irreversível) e
adicionar à revisão as permissões/funcionalidades indicadas abaixo. Tudo o resto continua proibido.

REGRAS (obrigatórias)
- NÃO carregues em "Submeter para revisão" / "Submit for review" nem aceites os termos FINAIS de submissão.
- NÃO mudes o modo da app (fica Publicada/Live). NÃO alteres webhooks, definições básicas, funções da app nem tokens.
- NÃO publiques, NÃO aproves, NÃO ignores e NÃO apagues comentários ou mensagens.
- NÃO escrevas palavras-passe, tokens nem segredos na resposta nem em campos (a palavra-passe do meta-review é o
  David que a escreve).
- NÃO mexas no sistema de avaliações Google.
- Responde sempre com a verdade. Se o formulário perguntar algo que não está aqui (ex.: dados da empresa que não
  sabes, número de clientes, contratos), PÁRA e pergunta ao David.
- Se algo falhar, copia a mensagem exata e tira uma captura de ecrã.

PASSO 1 · Fornecedor de Tecnologia
developers.facebook.com → app "Carretos Studio" → Casos de uso → Gerir Páginas (ou o caso de uso do Instagram) →
Personalizar → instagram_manage_messages → Ações → "Adicionar à revisão da app".
Na janela "torne-o um fornecedor de tecnologia": copia o texto completo para o relatório e aceita.
Se pedir dados da empresa: ANTÓNIO DAVID GROU CARRETO, UNIPESSOAL, LDA (verificação da empresa já feita, portefólio
"Carreto's"). Contacto: davidcarreto@carretos.pt. Para o resto, pergunta ao David.

PASSO 2 · Adicionar à revisão (só estas)
- instagram_manage_messages (Directs do Instagram de clientes)
- Funcionalidade "Business Asset User Profile Access" (nome de quem comenta / envia mensagem)
- As dependências que a Meta exigir automaticamente para estas duas (ex.: instagram_basic, pages_show_list,
  pages_manage_metadata, business_management, pages_messaging). Regista quais a Meta adicionou sozinha.
NÃO adiciones outras: os comentários e o Messenger já funcionam em Standard Access.
Depois carrega em "Continuar o pedido".

PASSO 3 · Perguntas de dados
- Data processors/service providers with access to Platform Data: none besides our own server host (Hetzner, EU).
- Responsible entity: ANTÓNIO DAVID GROU CARRETO, UNIPESSOAL, LDA (Portugal).
- Requests from public authorities in the last 12 months: none.
- Policies for such requests: we only disclose data when legally required, after review by the company owner.

PASSO 4 · Acesso dos revisores
- "Os utilizadores podem entrar com o Facebook?": Sim.
- Instruções (colar):
> URL: https://carretosstudio.duckdns.org — log in with the reviewer user provided in the credentials field. The reviewer user has access only to the Carreto Clips accounts. Messages (top menu) shows comments and messages awaiting approval with the author's name; open one, edit if needed, click "Approve and send" and confirm. Nothing is ever sent without clicking "Approve and send". Privacy policy and data deletion: https://carretosstudio.duckdns.org/privacidade (English section and #data-deletion).
- Credenciais: utilizador "meta-review". ESPERA PELO DAVID: ele escreve a palavra-passe.

PASSO 5 · Textos e vídeos (pasta Transferências; se não conseguires escolher o ficheiro, ESPERA PELO DAVID)
Descrição geral da app (se pedir):
> Carretos Studio is the internal social media tool of Carretos Group, a network of five Mercedes-Benz repair workshops in Portugal. It is used only by our own team to manage our own Facebook Pages and Instagram professional accounts (Carretos Group, Carreto Clips and AURON). It publishes our posts after internal approval and helps the team answer customer comments and messages: for each new comment or message the AI suggests a reply, and the reply is only sent after a team member explicitly approves it in the dashboard. Nothing is ever published or sent without human approval.

instagram_manage_messages · vídeo 06_instagram.mp4
> Customers send Instagram Direct messages to our own business accounts (Carreto Clips, Carretos Group, AURON) asking about prices, quotes and appointments. Carretos Studio shows each message to our team with a suggested answer and sends it only after a team member approves it, so the team manages the Instagram inbox in one place together with Facebook comments and Messenger. Customer-initiated conversations only, within the standard messaging window. Reviewer: send a Direct message to @carretoclips, approve the suggested answer in Messages and see it arrive in the Instagram inbox.

Business Asset User Profile Access · vídeos 03_comentario_facebook.mp4 (e 06_instagram.mp4 se aceitar 2)
> When a person comments on or sends a message to our own Pages and Instagram accounts, we read their name (or username) so the team sees who wrote, the suggested reply can greet them by name, and the team can recognise returning customers. We only read the name/username of people who interact with our own business assets; we do not read profile pictures or other fields, we do not use the data for advertising and we delete comments and messages after at most 12 months. Reviewer: open Messages; each comment and message shows the author's name.

Dependências que a Meta adicionar (se pedir texto/vídeo), usar:
- pages_show_list / business_management / instagram_basic → 01_ligacao.mp4
- pages_manage_metadata → 02_webhooks.mp4
- pages_messaging → 05_messenger.mp4
(com os textos do ficheiro docs/meta/PROMPT_CHROME_COMPLETO.md que o David já usou; se não os tiveres, pede-os.)

PASSO 6 · Parar antes de submeter
NÃO submetas. Capturas de ecrã de cada item preenchido e escreve: "Formulário preenchido. Reveja e carregue em
Submeter quando quiser."

RELATÓRIO
- Texto da janela de Fornecedor de Tecnologia e o que foi aceite.
- Itens na revisão (os pedidos + as dependências que a Meta adicionou sozinha).
- Campos preenchidos e vídeos carregados por item; perguntas a que não soubeste responder.
- Erros: mensagem exata + captura.
```
