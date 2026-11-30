# YouTube no Carretos Studio (decisão do David, 29/11/2026)

> **Estado:** ligado a 29/11/2026 20:51 (canal @carretosgroup). Teste completo a 29/11/2026: ligar ✓ · enviar Short
> privado ✓ · aviso no Telegram ✓ · apagar ✓. Falta: verificação da app e auditoria da API.

- **Projeto Google Cloud PRÓPRIO:** `carretos-studio-youtube`, na conta Google carretoshoprepair@gmail.com (dona do
  canal). **Nunca** abrir nem mudar o `carretos-reviews` (sistema de avaliações) nem outros projetos existentes
  (ex.: `carretos-redes-sociais`, `Resposta-auto-reviews-carretos`). Usar sempre URLs com
  `?project=carretos-studio-youtube`.
- **APIs:** YouTube Data API v3 (vídeos e comentários) e YouTube Analytics API (estatísticas). Sem faturação.
- **O que faz:** Shorts e vídeos longos à hora marcada; comentários do canal com as **mesmas regras das outras redes da
  Carretos** («Responder sozinho ao simples», limite 50/dia, avisos no Telegram, 🗑 Apagar resposta); métricas na Visão.
- **Até à auditoria da Google** os vídeos enviados pela API ficam **privados** (regra da Google): o Studio avisa no
  Telegram com o link do YouTube Studio para os tornar públicos. Depois da auditoria: ⚙ `YT_PUBLICO` = sim.
- **Quota grátis:** envios num limite próprio de 100/dia (1 unidade cada, segundo a Google a 30/11/2026); o resto
  (comentários, estatísticas) usa as 10 000 unidades/dia.
- **30/11/2026, resposta da Google:** os vídeos públicos podem não precisar de auditoria. Teste: ⚙ YT_PUBLICO = sim →
  "Enviar Short de teste" (vai como NÃO LISTADO e o Studio diz com que visibilidade ficou). Se ficar como pedido,
  responder "Withdraw" à Google.

## Passo 1 · Prompt para o Claude no Chrome (criar o projeto e as credenciais)

```
Objetivo: criar na Google Cloud o projeto PRÓPRIO do Carretos Studio para o YouTube e as credenciais, sem tocar em
nenhum outro projeto. Conta Google: carretoshoprepair@gmail.com (dona do canal de YouTube da Carretos Group).

REGRAS (obrigatórias)
- NUNCA abras, mudes nem uses o projeto "carretos-reviews" (é do sistema de avaliações Google), nem
  "carretos-redes-sociais", nem outro projeto que já exista. Antes de CADA passo confirma no seletor de projetos
  (topo da consola) que está escolhido "carretos-studio-youtube".
- NÃO ative faturação. NÃO submetas verificação nem auditoria nesta fase.
- NÃO escrevas o Client secret nem outros segredos na resposta: o David cola-o ele próprio no ⚙ do Studio.
- NÃO mexas no sistema de avaliações Google nem nas palavras-passe de aplicação do Gmail.

PASSO 1 · Projeto
console.cloud.google.com → seletor de projetos → "Novo projeto" → nome: carretos-studio-youtube (sem organização).
Se o ID estiver ocupado, aceita o que a Google sugerir (ex.: carretos-studio-youtube-123456) e regista-o.
Escolhe o projeto novo no seletor.

PASSO 2 · APIs (no projeto carretos-studio-youtube)
APIs e serviços → Biblioteca → ativar "YouTube Data API v3" e "YouTube Analytics API".

PASSO 3 · Ecrã de autorização (Google Auth Platform / Ecrã de consentimento OAuth)
- Tipo de utilizador: Externo.
- Nome da app: Carretos Studio · Email de apoio: carretoshoprepair@gmail.com.
- Página inicial: https://carretosstudio.duckdns.org
- Política de privacidade: https://carretosstudio.duckdns.org/privacidade
- Termos: https://carretosstudio.duckdns.org/termos
- Domínio autorizado: carretosstudio.duckdns.org
- Contacto do programador: carretoshoprepair@gmail.com
- Âmbitos (scopes): .../auth/youtube.upload · .../auth/youtube.force-ssl · .../auth/yt-analytics.readonly
- Público (Audience) → "Publicar app" → estado "Em produção" (em "Teste" a Google desliga a ligação ao fim de
  7 dias). Se avisar que a app precisa de verificação, continua: funciona sem verificação (aparece o aviso "app não
  verificada" ao ligar). NÃO submetas a verificação agora.

PASSO 4 · Credenciais
Credenciais → Criar credenciais → ID do cliente OAuth → Aplicação Web → nome "Carretos Studio".
URI de redirecionamento autorizado: https://carretosstudio.duckdns.org/contas/youtube/callback
Copia o Client ID (termina em .apps.googleusercontent.com) e cola-o no Studio: ⚙ Configurar → "YouTube · Client ID".
ESPERA PELO DAVID para colar o Client secret em "YouTube · Client secret" e guardar.

PASSO 5 · Ligar o canal
Studio → Contas → "▶ Ligar o YouTube" (na conta Carretos Group (YouTube)) → escolhe carretoshoprepair@gmail.com
e o canal da Carretos Group → "Avançado → Ir para Carretos Studio (não seguro)" se aparecer o aviso de app não
verificada → aceita as 3 autorizações. De volta ao Studio: carregar em "Testar" nessa conta.

RELATÓRIO
- ID do projeto criado e confirmação de que o carretos-reviews não foi aberto.
- APIs ativas, estado do ecrã de autorização (Em produção?), URI de retorno.
- Resultado do "Testar" (nome do canal e subscritores) e qualquer erro (mensagem exata + captura).
```

## Passo 2 · Depois de ligado
- Comentários: lidos de 15 em 15 minutos (⚙ `YT_COMMENTS_MINUTES`), com as regras das outras redes da Carretos.
- Publicar: posts de vídeo aprovados na conta «Carretos Group (YouTube)» saem à hora marcada (vertical até 3 min →
  Short; o resto → vídeo).
- Métricas: Visão → cartão do YouTube (subscritores, visualizações, gostos, comentários, partilhas).

## Passo 3 · Verificação e auditoria da Google (depois de tudo a funcionar)
1. **Verificação da app OAuth** (Google Auth Platform → Centro de verificação): política de privacidade (já tem a
   secção YouTube), vídeo de demonstração do login e do uso de cada âmbito, explicação de cada âmbito.
2. **Auditoria dos Serviços da API do YouTube** (formulário "YouTube API Services – Audit and Quota Extension"):
   tira o bloqueio dos vídeos privados (e sobe a quota se for preciso). Depois: ⚙ `YT_PUBLICO` = sim.
O Code prepara os textos e o guião do vídeo quando for a altura; quem submete é o David.
