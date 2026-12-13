# Fase 1: espaço da equipa

Ramo: `claude/fase1-espaco-equipa` (ainda não foi juntado ao principal; falta a revisão contra a maquete).

Objetivo: a equipa (Filipe Costa, Marta Gonçalves) publica sozinha, depressa, em todas as redes da Carretos Group e
do AURON, a partir de um só ecrã. Carrega o conteúdo JÁ EDITADO (CapCut ou outra ferramenta), escolhe as horas e
publica. Não há aprovação: quem publica decide.

## O que ficou feito

### 1. Contas visíveis
- **Dono** = o 1.º utilizador criado (o David). Quem não é dono está em «modo equipa».
- Em modo equipa só existem as contas dos grupos `carretos` e `auron`:
  - Carretos Group: Instagram, Facebook, TikTok, LinkedIn e YouTube;
  - AURON: Instagram e Facebook.
- As contas pessoais do David e a Carreto Clips ficam **sempre** com nível «nenhum», mesmo que tenham sido dadas
  antes em Equipa.
- As permissões gravadas não são apagadas: só deixam de contar. Basta voltar atrás no código para repor tudo.
- A regra vive em `User.level()` (`web/users.py`). Por isso todos os ecrãs existentes filtram sozinhos (Aprovar,
  publicação, ficheiros, respostas, etc.).
- Dentro do espaço da equipa, cada pessoa publica nas contas onde tem nível «criar» ou mais. Esse nível dá-se uma
  vez em Equipa (configuração do David).

### 2. Menu da equipa
- Três entradas: **Publicar**, **Calendário** e **Resultados**.
- Em cima ficam só o nome (Conta, para ligar o Telegram e mudar a palavra-passe) e Sair.
- Não há configuração à vista: Contas, Conhecimento, O meu rosto, ⚙, Equipa, Tarefas e Publicar à mão não aparecem.
- Os avisos de administração (ligações a renovar, reinícios) também não aparecem.
- «/» abre logo «Publicar».
- **O David continua com todos os ecrãs atuais** e tem mais uma ligação em cima: «Espaço da equipa».

### 3. Ecrã Publicar (`/publicar`), em 4 blocos
**a) Conteúdo**
- Carrega-se um vídeo, uma imagem ou várias imagens (carrossel). Máximo de 2 GB por ficheiro.
- O conteúdo sai **tal como está**. Se uma rede pedir outro tamanho, o Studio encaixa-o sozinho com fundo
  desfocado, sem cortar.
- Nos vídeos, a capa é escolhida automaticamente (o fotograma mais nítido e bem exposto). Há mais 3 fotogramas
  para trocar com um toque.

**b) Onde publicar**
- Todas as contas da pessoa vêm marcadas e desmarca-se com um toque.
- O YouTube só aparece disponível para vídeo; com uma imagem fica desativado e explica porquê.

**c) Legendas** (correção de 13/12/2026: uma legenda por marca)
- Aparece **uma legenda por marca**: uma para a Carretos Group e outra para o AURON. A IA escreve-as ao abrir o
  ecrã e, por trás, adapta cada uma a cada rede dessa marca (o tamanho e as hashtags de cada rede).
- Carretos Group e AURON são pedidos em separado, para nunca misturar factos.
- Os botões rápidos (Mais curta, Mais direta, Mais comercial, Outra versão) e o «Pedir ao agente» ficam na legenda
  da marca. Aplicam-se a **todas as redes dessa marca**: a IA reescreve a legenda da marca e volta a adaptá-la a
  cada rede, numa só chamada.
- **«Ver por rede»** (fechado por defeito) mostra a legenda de cada rede, para mudar só uma em particular. A rede
  mudada à mão fica marcada «mudada à mão».
- Escrever à mão na legenda da marca põe esse texto igual em todas as redes da marca que não foram mudadas à mão.
  Os botões rápidos voltam a adaptá-lo a cada rede.
- Os avisos ⛔ aparecem junto da legenda de cada rede e, resumidos com o nome da rede, por baixo da legenda da
  marca.

**d) Quando**
- Cada conta recebe uma hora com a etiqueta «Sugerida»: a melhor hora dos últimos 30 dias (com pelo menos 3
  publicações medidas) ou, sem dados suficientes, a hora habitual da conta.
- A sugestão fica a pelo menos 90 minutos de outra publicação da mesma conta e nunca a menos de 1 hora de agora.
- Há um botão «Mudar» por conta e o botão «Aceitar todas as sugeridas».
- O botão principal **«Publicar em todas (N)»** só ativa quando todas as contas marcadas têm hora escolhida.
  **Nada sai sem quem publica escolher.**
- **Enquanto houver um ⛔ numa conta marcada, o botão fica desativado** (correção de 13/12/2026), mesmo depois de
  «Aceitar todas as sugeridas». Conta como ⛔: AURON numa conta Carretos Group, legenda vazia, partes por
  preencher, palavras internas e o logótipo por confirmar. Por baixo do botão aparece onde está o problema, por
  exemplo «Corrija a legenda de Carretos Group (Instagram).». As legendas são verificadas enquanto se escreve e,
  quando o ⛔ desaparece, o botão volta a ativar sozinho, sem recarregar a página.

### 4. Sem aprovação
- «Publicar em todas» cria uma publicação por conta, já agendada (estado aprovado, com quem publicou como autor).
  O agendador publica-as à hora.
- O conteúdo carregado fica guardado à parte (tabela `lotes`) até se carregar no botão. Por isso, nada aparece no
  «Aprovar» do David.

### 5. Regras da marca (`equipa.apply_rules`)
**Corrigidas sozinhas (só um aviso, não travam a publicação):**
- o WhatsApp é escrito sempre como **211 45 46 46** (ex.: 211454646, +351 211 454 646);
- o número **91 030 34 08** é trocado pelo WhatsApp.

**Travam a publicação, com um aviso claro (erros graves):**
- legenda vazia;
- partes por preencher (`[PREENCHER: …]`);
- o nome **AURON** numa conta Carretos Group (fora de links). Neste caso o aviso pede para destacar o benefício;
- palavras das fichas «interno» ou «em desenvolvimento» da base de conhecimento.
- (13/12/2026) em **todas** as contas: «assistente», «agente», «bot», «chatbot», «inteligência artificial»,
  «24 horas», «24h» ou «24/7». Aviso: «Não mencione assistente nem atendimento 24 horas: fale como a Carretos»
  (nas contas AURON: «… fale como o AURON»).
  Nenhum texto público dá a entender que há um assistente ou uma IA a responder; a Carretos fala só como empresa
  (ex.: «Fale connosco pelo WhatsApp 211 45 46 46: dizemos-lhe o preço da revisão e tratamos da marcação.»);
- (13/12/2026) um link do AURON (auron.carretos.pt ou outro) numa conta Carretos Group. Aviso: «Nas contas
  Carretos Group o caminho é o WhatsApp 211 45 46 46». Nas contas AURON o link continua permitido.

**Estrela da Mercedes-Benz e outros logótipos:**
- A IA olha para a imagem ou para os fotogramas quando escreve as legendas.
- Se vir a estrela ou outro logótipo, a publicação fica travada até corrigir o conteúdo, ou até marcar «Confirmo
  que não há estrela nem logótipos» (para o caso de a IA se enganar).

As instruções da IA (escrever, Mais curta, Mais direta, Mais comercial, Outra versão e Pedir ao agente) também
levam estas regras.

### 6. TikTok e LinkedIn
- **TikTok:** continua em modo rascunho. À hora escolhida, o vídeo vai para os rascunhos da app e a legenda vai
  para o **Telegram de quem publicou**. Serve de lembrete para terminar na app. Já não vai para o email do David.
- **LinkedIn da página Carretos Group:** a publicação fica pronta. À hora escolhida, quem publicou recebe no
  Telegram a legenda e o ficheiro para publicar à mão.
- Sem Telegram ligado, o aviso vai por email para essa pessoa. Sem email, vai para o chat de sempre do Studio.

### 7. Falhas
- Uma publicação da equipa que falhe volta a ser tentada sozinha 10 minutos depois.
- Se falhar outra vez, fica «Falhou» e quem publicou recebe o aviso no Telegram, com o motivo.
- O David não recebe estes avisos.

### 8. Calendário (`/semana`)
- Mostra a semana (segunda a domingo, com setas para mudar de semana) com todas as publicações das contas da
  equipa, em todas as contas.
- Estados possíveis: **Agendado**, **Publicado**, **Falta terminar na app** e Falhou.
- No telemóvel os dias aparecem em lista.

### 9. Resultados (`/resultados`)
- Últimos 30 dias por conta: publicações, visualizações, seguidores, gostos, comentários, partilhas e a melhor
  publicação.

### 10. Visual
- Fundo branco, cantos retos e o degradê só no botão principal.
- Foi testado no telemóvel (iPhone 13 no simulador do Chrome).

## O que não ficou feito, e porquê
- **Letra «Inter»:** o Studio atual usa Manrope e Outfit (não Inter). Mantive as letras atuais para o espaço da
  equipa ficar igual ao resto. Se a maquete pedir Inter, muda-se num só sítio (`static/style.css`).
- **LinkedIn da página em publicação automática:** depende da aprovação da API do LinkedIn (`LINKEDIN_ORG_API`).
  Até lá fica em «pronto a publicar» com aviso no Telegram, como pedido.
- **«Já publiquei» do TikTok e do LinkedIn:** os avisos levam a ligação para «Publicar à mão», que continua a
  funcionar para a equipa (só com as contas da equipa). Não pus essa página no menu, para manter 3 entradas.
- **Mensagens e comentários:** não mexi nas respostas automáticas. A página Mensagens continua a existir, mas saiu
  do menu da equipa. Em modo equipa, essa página só mostra as contas da equipa.
- **Utilizadores com acesso total que não são o David:** ficam também em modo equipa. Os ecrãs de configuração
  continuam a abrir se alguém escrever o endereço à mão, mas não aparecem no menu. Fechar o acesso por endereço é
  trabalho da Fase 2.
- **Deteção da estrela pela IA:** é uma ajuda, não uma garantia. Quem publica continua responsável pelo conteúdo.
- **Sugestões de hora sem métricas:** contas com menos de 3 publicações medidas nos últimos 30 dias usam a hora
  habitual da conta.

## Ficheiros
- **Novos:**
  - `carretos_social/equipa.py`: contas, regras, lotes, horas, formatos, publicar, avisos, novas tentativas,
    semana e resultados;
  - `carretos_social/web/equipa_routes.py`: as rotas;
  - templates `publicar.html`, `semana.html` e `resultados.html`;
  - `tests/test_fase1_equipa.py`.
- **Alterados:**
  - `web/users.py`: dono e modo equipa;
  - `db.py`: tabela `lotes`;
  - `content/ai.py`: legendas da equipa;
  - `scheduler.py`: avisos e nova tentativa;
  - `publishers/tiktok.py`, `publishers/assist.py` e `publishers/base.py`: avisos a quem publicou;
  - `cli.py`: tarefa `publicar-lote`;
  - `web/app.py` e `templates/base.html`: menu e encaminhamento.
- **Testes antigos ajustados à nova regra** (quem não é dono deixa de ver as contas pessoais):
  `test_users.py`, `test_copy_post.py` e `test_routes_missing_ids.py`.

## Como testar com uma conta de equipa
1. **Atualizar.** Depois de atualizar o Studio para este ramo, entrar como David.
2. **Dar acesso ao Filipe.** Em Equipa, dar ao Filipe (ou criar «teste-equipa») o nível **criar** nas contas
   Carretos Group e AURON. Opcional: dar-lhe também a Carreto Clips, para confirmar que não aparece.
3. **Entrar como Filipe**, por exemplo numa janela privada ou no telemóvel. Deve abrir logo **Publicar**, com só 3
   entradas no menu e nenhuma configuração.
4. **Ligar o Telegram.** Em Conta → «Ligar o meu Telegram», para receber os avisos.
5. **Carregar o conteúdo.** Carregar um vídeo curto já editado. Confirmar que:
   - a capa vem escolhida e dá para trocar;
   - todas as contas vêm marcadas;
   - as legendas aparecem sozinhas.
6. **Testar as legendas:**
   - experimentar «Mais curta» e «Pedir ao agente»;
   - escrever «AURON» numa legenda Carretos Group: aparece ⛔;
   - escrever «211454646»: aparece corrigido como 211 45 46 46 ao publicar.
7. **Escolher as horas.** O botão está desativado até carregar «Aceitar todas as sugeridas» ou mudar as horas.
   Mudar uma hora para daqui a uns minutos.
8. **Publicar.** Desmarcar uma conta e carregar «Publicar em todas (N)». Abre o Calendário com as publicações em
   «Agendado».
9. **Confirmar à hora escolhida:**
   - Instagram e Facebook passam a «Publicado»;
   - TikTok e LinkedIn passam a «Falta terminar na app»;
   - o Filipe recebe a legenda no Telegram.
10. **Confirmar que o David continua igual.** Entrar como David: os ecrãs atuais estão todos lá, com a ligação
    «Espaço da equipa».

⚠ Os passos 8 e 9 publicam a sério nas redes. Para um teste sem publicar, usar uma hora longe no futuro e não
esperar por ela.


## Fecho da Fase 1 (13/12/2026): peças e marcas

**Peças.** A Carretos Group trabalha com dois tipos de peças: as **peças Mercedes** (as peças da marca) e as
**peças de qualidade equivalente à original** (aftermarket, feitas pelos mesmos fabricantes que fornecem a
Mercedes-Benz). São os mesmos nomes que o agente do WhatsApp usa. Diz-se sempre as duas, por exemplo «trabalhamos
com peças Mercedes e peças de qualidade equivalente à original». Esta regra substitui a de 02/12/2026, que mandava
dizer só «peças de qualidade original».
- **Instruções da IA:**
  - as regras fixas valem para todos os pedidos à IA (legendas, agente e assistente);
  - as legendas da equipa;
  - as respostas a comentários e mensagens.
- **Correção automática** de tudo o que sai:
  - os nomes antigos passam aos novos: «peças originais [Mercedes-Benz]», «peças Mercedes-Benz», «peças de origem»
    e «peças genuínas» → «peças Mercedes»; «peças de qualidade original» e «peças aftermarket» → «peças de
    qualidade equivalente à original»;
  - um texto que diga só um dos tipos passa a dizer os dois.

  Aplica-se às legendas do ecrã Publicar (aviso ✓, não bloqueia) e às respostas. «Peças equivalentes» (sem
  «de qualidade … à original») continua bloqueada e não é trocada.
- **Ficha «t-pecas»** («Escolha entre peças equivalentes e originais», em desenvolvimento): a escolha entre os dois
  tipos já existe (ficha «g-pecas-orcamento»). Por isso a ficha passa a **interna**, uma vez, se o texto ainda
  estiver tal e qual, e o texto passa a «A expressão «peças equivalentes» (nome antigo e incompleto das peças
  aftermarket).». Nada se apaga. Continua a bloquear «peças equivalentes», agora com o aviso «Informação interna
  que não se publica». O nome novo «peças de qualidade equivalente à original» não fica bloqueado.
- **Instruções guardadas no ⚙:** se o texto das respostas guardado no ⚙ ainda tiver a frase antiga das peças, essa
  frase é trocada sozinha pela nova ao arrancar. O resto do texto fica como está.

**Preço da revisão.** Nos preços de revisão, a 1.ª escolha são peças de qualidade equivalente à original; o cliente
pode escolher e pedir o orçamento da revisão com peças Mercedes. Está nas instruções da IA (legendas, agente e
respostas) e numa ficha nova da base de conhecimento («g-pecas-orcamento», que entra sozinha uma vez).

**Sem «assistente» nem «24 horas».** Nos textos públicos (legendas e respostas) fala só a empresa. O tom da
Carretos Group dizia «assistente disponível 24 horas que dá o preço da revisão…» e empurrava a IA para o erro.
Passou a «fale connosco pelo WhatsApp: dizemos-lhe o preço da revisão, explicamos o orçamento e os serviços e
tratamos da marcação». No tom que já está no dashboard, essa frase é trocada uma vez (ajuste
«geral-sem-assistente-2026-12-13»), só se ainda lá estiver tal e qual. As fichas «g-assistente-wa» e «g-whatsapp»
também deixam de falar de «assistente 24 horas». Nas respostas a **comentários públicos** das contas sem a regra
dos comentários, as instruções da IA diziam «fale com o assistente no WhatsApp» (dúvidas técnicas e perguntas sobre
que carros aceitamos). Passaram a «fale connosco pelo WhatsApp» e a IA tem a regra de, em comentários públicos, nunca
escrever «assistente», «agente», «bot», «24 horas», «24h» nem «24/7». As **mensagens privadas** e a saudação do
Messenger ficam como estavam (decisão do David). A apresentação do agente do WhatsApp («És o Carreto, assistente
24h/7 da Carretos Group») é do próprio agente e não foi mexida.

**Marcas.** A Carretos Group é especialista em Mercedes-Benz, AMG e Smart. Isto está nas regras fixas da IA, nas
legendas da equipa e na base de conhecimento.

**Base de conhecimento.** O que vale é o dashboard; as correções são aplicadas uma vez:
- ficha «g-pecas-originais»: «As oficinas trabalham com peças Mercedes (as peças da marca) e peças de qualidade
  equivalente à original (aftermarket, feitas pelos mesmos fabricantes que fornecem a Mercedes-Benz).»;
- fichas «g-assistente-wa» e «g-whatsapp»: sem «assistente 24 horas»;
- ficha «g-mercedes»: «As oficinas são especializadas em reparação e manutenção de Mercedes-Benz, AMG e Smart.».

Se alguém já tiver mudado à mão o texto destas fichas no dashboard, a correção não lhe toca, para não apagar o que
foi escrito. Nesse caso convém rever as fichas em Conhecimento.
