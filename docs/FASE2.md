# Fase 2: Definições

Ramo: `claude/fase2-definicoes`. Parte da versão `659725e` do ramo principal. Ainda não foi junto ao principal:
está à espera de revisão.

## Porquê

O menu do David tinha 13 entradas e 8 eram configuração. Agora tudo o que se decide uma vez está numa só página,
**Definições**, que só o David vê. No dia a dia ficam só os ecrãs de trabalho.

Esta fase é só arrumação. Não muda o comportamento das respostas automáticas, da publicação nem do espaço da
equipa. Também não apaga dados, contas, chaves, fichas nem fotos.

## O que ficou feito

### 1. Página `/definicoes` (só o dono)
- **Quem a abre:**
  - o David abre-a;
  - quem não é o dono volta a `/publicar`, mesmo que tenha «acesso total»;
  - quem não tem sessão iniciada vai para `/login`.
- **Cabeçalho:** título «Definições» e subtítulo «Tudo o que se decide uma vez. Nada disto aparece à equipa no dia
  a dia.».
- **Linhas:** cada linha mostra o nome, o **estado real lido do sistema** e um botão «Alterar» que abre o ecrã de
  sempre.
- **Cores do estado:**
  - verde: a funcionar;
  - âmbar: precisa de atenção ou funciona com limites;
  - cinzento: desligado ou por configurar.
- **Só leitura:** a página não muda nada. Se uma secção não se conseguir ler, aparece a cinzento («Não foi possível
  ler o estado») e o resto da página continua a funcionar.

As 6 secções e de onde vem o estado:

| Secção | O que mostra (lido de) | Alterar |
|---|---|---|
| 1. Contas ligadas | Cada conta, por grupo: Carretos Group, AURON, contas pessoais e Carreto Clips. Estados: «ligada», «por ligar», «TikTok · modo rascunho», «à espera da aprovação do LinkedIn · publica-se à mão», «publica-se à mão (telemóvel)», «com problemas: …» e «renovar até …». Vem das contas, da verificação automática das ligações e das datas de expiração. | /contas |
| 2. Pessoas e acessos | Cada pessoa e o seu espaço: «espaço do David · acesso total» ou «espaço da equipa». O espaço da equipa mostra o resumo dos acessos, «convite por aceitar» ou «desativada». Inclui «Convidar pessoa» (N de 5 ativas). | /equipa (e a ficha de cada pessoa) |
| 3. Respostas a comentários e mensagens | O interruptor do Facebook/Instagram. Por grupo: quantas contas respondem e em que modo (propõe e o David aprova, responde sozinho, respostas simples). A regra da mensagem privada (Poucos canais: ligada ou desligada, encaminha para o WhatsApp 211 45 46 46). A ligação para os Testes. | /mensagens, /mensagens/poucos-canais, /mensagens/testes |
| 4. Voz e rosto | A voz do David na ElevenLabs: pronta e aprovada, por aprovar ou o que falta. As outras vozes (N de M prontas). O rosto na fal.ai: **por treinar** (com quantas fotos há), **a treinar**, **treinado** (com a data) ou **com erro** (com o erro), ou «por configurar» se faltar a chave. | /vozes, /rosto |
| 5. Regras de marca | As 6 regras pedidas, cada uma «ativa» só se o sistema a aplicar de facto (ver abaixo). Inclui a Base de conhecimento: número de fichas, publicáveis e que não se publicam, por marca. | /conhecimento |
| 6. Avisos e técnico | O Telegram do David (ligado, com resumo semanal ao domingo às 09:00, ou por configurar). As falhas para quem publicou: quantas pessoas da equipa têm o Telegram ligado e se as outras recebem por email. Fica **âmbar** sempre que nem todas têm o Telegram ligado e verde só quando todas têm (correção de 13/12/2026). O bloco **Técnico**, recolhido por defeito: Configurar (N de M chaves preenchidas), Tarefas (a correr e falhadas nas últimas 24 h), Registos (falhas de publicação), Atualização (versão) e Verificação. | /configurar, /equipa, /tarefas, /configurar/registos, /configurar/atualizacao, /verificacao |

**Como se confirma cada regra de marca** (estado «ativa» só se o texto estiver mesmo no sítio onde é aplicado):
- **Estrela e logótipos:** a proibição da estrela da Mercedes-Benz nas imagens geradas e a deteção de logótipos nas
  legendas da equipa.
- **Benefício em destaque, sem AURON:** a palavra proibida «AURON» na marca Carretos Group, mais as regras «destaca
  o benefício» e «links do AURON» nas instruções da IA.
- **Caminho único WhatsApp:** «todos os caminhos vão para o WhatsApp 211 45 46 46» e a proibição de inventar preços.
- **Sem «assistente» nem «24h»:** a verificação dos comentários públicos e das legendas, mais a regra nas
  instruções da IA. Desde 13/12/2026 também: «agente», «bot», «24 horas», «a qualquer hora», «resposta na hora» e o
  91 030 34 08 (`poucos_canais.PUBLIC_FORBIDDEN`), nos textos de omissão, nos textos do ⚙ (repostos no arranque),
  nas fichas do Conhecimento (correções em `config/conhecimento.yaml`) e nas respostas da IA (nunca saem sozinhas).
- **Peças:** «peças Mercedes e peças de qualidade equivalente à original» nas regras fixas e nas das legendas.
- **Marcas:** «Mercedes-Benz, AMG e Smart» nas regras fixas.

### 2. Menu do David no dia a dia
- **Separadores de baixo (sem mudanças):** Visão, Agenda, Aprovar, Criar e Assistente.
- **Topo e menu ☰:** o nome, Espaço da equipa, Publicar à mão, ⚙ **Definições** (substitui o ⚙ Configurar) e Sair.
- **Saíram do menu:** Tarefas, Mensagens, Equipa, Contas, Conhecimento, O meu rosto e Configurar. Os endereços
  continuam todos a funcionar.

### 3. Ligação «‹ Definições» no topo dos ecrãs de configuração
- **Onde aparece:** só para o David, em /contas, /equipa (e fichas das pessoas), /mensagens (e Poucos canais, Testes
  e itens), /conhecimento, /rosto, /vozes, /configurar (e Registos, Atualização), /tarefas e /verificacao.
- **Como funciona:** está no molde comum (`base.html`), por isso não foi preciso mexer em cada ecrã.

### 4. Endereços antigos
- Nenhum endereço mudou nem foi apagado, incluindo os retornos de OAuth (`/contas/*/callback`) e os webhooks.
- O formulário de convite em /equipa ganhou só uma âncora (`id="convidar"`), para o botão «Convidar» da página
  Definições ir direto a ele.

### 5. Visual
- **Aspeto:** usa as mesmas letras, cores e cartões do resto do Studio.
- **Telemóvel:** em ecrãs pequenos, cada linha passa a ter o nome em cima e, por baixo, o estado e o botão.
  As etiquetas de estado quebram linha e nunca passam a largura do ecrã (correção de 13/12/2026, verificada a 390 px
  com 4 pessoas sem Telegram).
- **Verificado no Playwright** (iPhone 13 e computador): sem deslocamento horizontal e sem erros de JavaScript.

### 6. Testes automáticos (`tests/test_fase2_definicoes.py`, 12 testes)
- **Quem abre a página:**
  - a equipa não abre /definicoes e não a vê no menu;
  - uma pessoa com acesso total que não é o dono também não a abre;
  - sem sessão iniciada, vai para /login.
- **O que o David vê:** as 6 secções, com o estado lido do sistema e as ligações «Alterar» certas.
- **Estados:**
  - as 6 regras de marca estão ativas;
  - estados das contas: TikTok em modo rascunho, LinkedIn à espera de aprovação, com problemas, a renovar e por
    ligar;
  - estados do rosto: por treinar, a treinar, treinado e com erro.
- **Endereços:** todos os endereços antigos continuam a responder (22 endereços).
- **Menu:** o menu do David tem só as entradas do dia a dia, e os ecrãs de configuração têm «‹ Definições» (os de
  trabalho não).

Mudou também um teste antigo (`tests/test_users.py`), que esperava «📋 Conhecimento» no menu e agora espera
⚙ Definições.

### 7. Instalação no servidor: `deploy/fase2.sh`
Os comandos só usam minúsculas, números, espaços e `/ - . ;`, porque a consola da Hetzner não aceita Shift.
Correm como root, na consola da Hetzner.

**Ativar** (uma linha):
```
cd /opt/carretos; sudo -u carretos git fetch -q origin claude/fase2-definicoes; sudo -u carretos git worktree remove -f /tmp/f2; sudo -u carretos git worktree add -f /tmp/f2 origin/claude/fase2-definicoes; bash /tmp/f2/deploy/fase2.sh ativar
```
1. Guarda a versão atual em `data/VERSAO_ANTES_FASE2.txt`.
2. Faz a **cópia de segurança da base de dados** («antes-fase2»).
3. Muda para o ramo da Fase 2.
4. Reinicia e confirma.

Da primeira vez aparece «fatal: '/tmp/f2' is not a working tree». É normal: quer só dizer que ainda não havia cópia
temporária para limpar.

**Voltar atrás:**
```
bash /opt/carretos/deploy/fase2.sh voltar
```
Faz a cópia de segurança («antes-voltar-fase2»), volta ao ramo principal, reinicia e confirma. Na versão anterior
`/definicoes` dá 404, e isso é normal. Também se volta pelo dashboard: ⚙ «Atualizar o Carretos Studio» repõe o
ramo principal.

**Só confirmar:** `bash /opt/carretos/deploy/fase2.sh estado`

No fim, o script mostra «Ramo: …», «versão …», «Login: 200 · /definicoes: 303» e «RESULTADO: OK» (ou «FALHOU», com
as últimas linhas do registo).

O script foi testado localmente, numa simulação do servidor (utilizador `carretos`, clone em /opt/carretos e
serviços simulados). Correu ativar, estado, voltar e ativar outra vez: tudo OK, com a cópia de segurança feita antes
de cada mudança. Não foi testado no servidor verdadeiro.

## Atualização de 13/12/2026 («fechar tudo o que falta» e Fase 5, arrumação)
- **Poucos canais / Mensagens:** a pré-visualização e o envio da 1.ª mensagem usam sempre o texto do ⚙ (havia
  processos do servidor que ficavam com o texto antigo em memória). Introdução: «encaminha para o WhatsApp
  211 45 46 46». Saudação do Messenger proposta: «Olá {{user_first_name}}! Para tratarmos do seu pedido, fale
  connosco no WhatsApp 211 45 46 46.»
- **Erro «messenger_profile falhou: None»:** o pedido à Meta nunca chegava a sair (0 tentativas). Corrigido, e os
  erros da Meta passam a vir explicados (token expirado, falta de permissão, limites).
- **TikTok e YouTube:** estado real dos comentários em Contas, Mensagens e Poucos canais (ver
  `docs/TIKTOK_COMENTARIOS.md`).
- **Telegram:** o registo de avisos diz o chat (últimos 4 dígitos); comandos `telegram-destino` e `aviso-teste`
  (ver `docs/NOTIFICACOES.md`).
- **Fase 5:** saiu o editor IMG.LY (ver `docs/DECISOES.md`). O editor de vídeo próprio do Studio fica.

## O que não ficou feito (e porquê)
- **Revisão contra a maquete «Definições»:** a tela «Carretos Studio — espaço da equipa» não está acessível a
  partir desta sessão (tal como na Fase 1). A página segue o texto do pedido: título, subtítulo, 6 secções, estado
  com cor e «Alterar». Convém comparar com a maquete na revisão; ajustes de aspeto são só no
  `templates/definicoes.html`.
- **Mudanças dentro dos ecrãs atuais:** os ecrãs atuais não foram reorganizados por dentro. Por exemplo, os
  interruptores das respostas continuam em /mensagens e a regra Poucos canais em /mensagens/poucos-canais.
  O pedido era só arrumar a entrada, sem mudar comportamento.
- **Verificação de publicações repetidas:** não corre ao abrir as Definições, porque é pesada. A linha diz «abre
  para verificar» (cinzento).
- **Resumo semanal:** a linha do Telegram do David diz que está ligado e quando sai o resumo (domingo às 09:00),
  mas não confirma se o último foi entregue. O Studio não guarda isso de forma simples.

## Como testar
1. **Automático:** `python -m pytest -q tests/test_fase2_definicoes.py`. Para a bateria completa, correr ficheiro a
   ficheiro (tudo de uma vez pode esgotar a memória).
2. **No servidor**, depois de ativar:
   - **Como David:**
     - o menu tem só Visão, Agenda, Aprovar, Criar e Assistente, mais Espaço da equipa, Publicar à mão e ⚙ Definições;
     - em ⚙ Definições estão as 6 secções, cada uma com o estado e o botão «Alterar»;
     - em Avisos e técnico, carregar em «Técnico» abre o bloco recolhido;
     - abrir /contas, /mensagens, /rosto e confirmar que no topo aparece «‹ Definições» e que voltam à página;
     - abrir um favorito antigo (por exemplo /configurar/registos): continua a abrir.
   - **Como alguém da equipa:**
     - /definicoes volta a /publicar;
     - o menu continua com Publicar, Calendário e Resultados.
