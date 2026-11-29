# YouTube · Verificação da app (Google) e auditoria da API do YouTube

> **Estado (29/11/2026):** vídeo de demonstração https://youtu.be/90VWztApzR8 (Não listado), ligado em "Acesso a
> dados". **Verificação OAuth NÃO submetida:** questionário da Google = uso pessoal/interno (≤100 utilizadores), por
> isso a app fica em produção sem revisão, com o aviso "app não verificada" só no login da equipa. **Auditoria da API
> do YouTube ENVIADA** pelo David (manter a quota de 10 000, sem quota extra; contacto davidcarreto@carretos.pt).
> Depois da aprovação: ⚙ "YouTube · os vídeos saem públicos?" = sim.

Projeto Google Cloud: **carretos-studio-youtube** (conta carretoshoprepair@gmail.com). Nunca o carretos-reviews,
o carretos-redes-sociais nem o Resposta-auto-reviews-carretos. Usar sempre URLs com `?project=carretos-studio-youtube`.

Ordem: **1** domínio na Search Console → **2** página inicial pública → **3** vídeo de demonstração → **4** pedido de
verificação da app (OAuth) → **5** formulário de auditoria da API do YouTube. Quem SUBMETE (4 e 5) é o David.

## 1 · Domínio (Google Search Console)
A Google exige que o dono do projeto prove que o domínio `carretosstudio.duckdns.org` é nosso.
- search.google.com/search-console (conta carretoshoprepair@gmail.com) → Adicionar propriedade → **Prefixo do URL**:
  `https://carretosstudio.duckdns.org/` → método **Ficheiro HTML** → copiar só o NOME do ficheiro
  (ex.: `google1a2b3c4d5e6f7a8b.html`; não é preciso descarregá-lo).
- Studio → ⚙ Configurar → "Google Search Console · nome do ficheiro de verificação" → colar o nome → Guardar.
- Voltar à Search Console → **Verificar**. (O Studio responde sozinho nesse endereço.)

## 2 · Página inicial pública
Google Auth Platform → Branding (Imagem da marca) → Página inicial da aplicação:
`https://carretosstudio.duckdns.org/sobre` (pública, sem login, explica a app e liga à privacidade e aos termos).
Política de privacidade: `https://carretosstudio.duckdns.org/privacidade` (tem a secção YouTube, PT e EN).
Termos: `https://carretosstudio.duckdns.org/termos`.

## 3 · Vídeo de demonstração (exigido nos passos 4 e 5)
Um só vídeo, em **inglês** (legendas), carregado no YouTube como **Não listado** (a Google pede o link). Cenas:
1. `https://carretosstudio.duckdns.org/sobre` (página pública) e o login da equipa.
2. Contas → "▶ Ligar o YouTube" → **ecrã de autorização da Google em inglês** (abrir com a conta Google em inglês ou
   acrescentar `&hl=en` ao endereço), com o **nome da app «Carretos Studio»**, o **endereço com o client_id visível** e
   as 3 autorizações → Permitir → de volta ao Studio: "Ligada".
3. **youtube.upload:** Contas → "▶ Enviar Short de teste (privado)" → Tarefas "Pronto" → o Short aparece no YouTube
   Studio como privado → "🗑 Apagar o Short de teste".
4. **youtube.force-ssl:** um comentário de teste num vídeo do canal → aparece em Mensagens com a resposta proposta →
   (aprovar) → a resposta aparece no YouTube por baixo do comentário → "🗑 Apagar a resposta".
5. **yt-analytics.readonly:** Visão → cartão "Carretos Group (YouTube)" com subscritores e visualizações.
6. Política de privacidade (secção YouTube) e como retirar o acesso (security.google.com/settings/security/permissions).

Como fazer: o Claude no Chrome grava as cenas em GIF (como na Meta) → Drive → o Code converte para MP4 1080p com as
legendas em inglês → o David carrega no YouTube Studio como **Não listado** e dá o link.

## 4 · Verificação da app (Google Auth Platform → Centro de verificação) — textos em inglês

**App description**
> Carretos Studio is the internal social media tool of Carretos Group, a network of Mercedes-Benz specialist workshops in Portugal. It is used only by our own team (up to 5 people) to manage our own accounts. For YouTube it is connected only to our own channel (Carretos Group, @carretosgroup): it publishes videos and Shorts that a team member approved, lets the team reply to comments on our channel and shows our channel statistics. It is not offered to other businesses or the public.

**https://www.googleapis.com/auth/youtube.upload**
> Used to upload the videos and Shorts that a team member has approved in Carretos Studio to our own YouTube channel, at the scheduled time. Without it we would have to upload each video manually. Demo: scene 3 of the video (upload of a test Short, shown in YouTube Studio).

**https://www.googleapis.com/auth/youtube.force-ssl**
> Used to read the comments posted on the videos of our own channel, show them to our team with a suggested reply, post the reply as our channel in the comment thread, check whether the channel already replied, and delete a reply we posted if a team member decides to remove it. We only access comments on our own channel. Demo: scene 4 of the video.

**https://www.googleapis.com/auth/yt-analytics.readonly**
> Used to read aggregated statistics of our own channel and videos (views, likes, comments, shares, subscribers) and show them in the team dashboard to plan content. Demo: scene 5 of the video.

**Why narrower scopes are not enough**
> youtube.readonly cannot post replies or delete our own replies; youtube.upload alone cannot read comments. We request only these three scopes, all limited to our own channel.

## 5 · Auditoria dos Serviços da API do YouTube (formulário "YouTube API Services – Audit and Quota Extension")
- **Organização:** ANTÓNIO DAVID GROU CARRETO, UNIPESSOAL, LDA (Carretos Group), Portugal · contacto davidcarreto@carretos.pt
- **Projeto:** carretos-studio-youtube · **API client:** Carretos Studio (web) · **Site:** https://carretosstudio.duckdns.org/sobre
- **Utilizadores:** só a nossa equipa interna (até 5) · **Canais:** só o nosso (@carretosgroup) · **Sem publicidade, sem
  venda de dados, sem acesso público.**
- **Use case (EN):**
> Internal content management for our own YouTube channel: scheduled uploads of approved videos and Shorts, replying to comments on our own videos (each reply suggested by AI and either approved by a team member or sent automatically only for simple cases such as thanks, with every automatic reply notified to the team and removable), and channel statistics in an internal dashboard.
- **Data storage (EN):**
> Comments obtained through the API (commenter channel name, channel ID, text, date) are stored on our server (Hetzner, EU) and deleted automatically after 30 days. Channel statistics are our own authorized data. Access tokens are stored only on our server; revoking access at security.google.com/settings/security/permissions or disconnecting in Carretos Studio deletes the tokens, and all API data is deleted within 30 days of revocation or upon request.
- **Display of YouTube data:** only inside the internal dashboard (team members with login); each comment links back to YouTube.
- **Quota:** a quota grátis (10 000/dia) chega; pedir só o fim da restrição de vídeos privados.
- **Screencast:** o link Não listado do passo 3.

## Prompt para o Claude no Chrome (passos 1, 2, 4 e 5 — SEM SUBMETER)
```
Objetivo: preparar a verificação da app «Carretos Studio» na Google e a auditoria da API do YouTube, SEM SUBMETER.
Conta: carretoshoprepair@gmail.com. Projeto: carretos-studio-youtube.

REGRAS (obrigatórias)
- NUNCA abras nem mudes carretos-reviews, carretos-redes-sociais, Resposta-auto-reviews-carretos ou outro projeto.
  Usa sempre URLs com ?project=carretos-studio-youtube e confirma o seletor antes de cada passo.
- NÃO carregues em "Submeter"/"Submit"/"Enviar para verificação" nem envies o formulário de auditoria: o David submete.
- NÃO ative faturação. NÃO escrevas segredos na resposta. NÃO mexas no sistema de avaliações Google.

PASSO 0: Studio → ⚙ → Manutenção → Atualizar (versão com /sobre). Confirma que https://carretosstudio.duckdns.org/sobre
abre sem login.
PASSO 1: Search Console → propriedade "Prefixo do URL" https://carretosstudio.duckdns.org/ → método "Ficheiro HTML" →
copia o NOME do ficheiro → Studio ⚙ "Google Search Console · nome do ficheiro de verificação" → Guardar → Search
Console → Verificar. Regista o resultado.
PASSO 2: Google Auth Platform (projeto carretos-studio-youtube) → Branding → Página inicial =
https://carretosstudio.duckdns.org/sobre (privacidade e termos já estão) → Guardar.
PASSO 4: Centro de verificação → preencher a descrição e a justificação de cada âmbito com os textos de
docs/youtube/VERIFICACAO.md (secção 4; o David cola-os se não os tiveres). No campo do vídeo: ESPERA PELO DAVID
(link Não listado). NÃO submetas.
PASSO 5: abre o formulário "YouTube API Services – Audit and Quota Extension" e preenche com a secção 5. NÃO envies.
RELATÓRIO: resultado da Search Console, página inicial gravada, campos preenchidos em 4 e 5, o que falta (vídeo),
e qualquer erro (mensagem exata + captura).
```
