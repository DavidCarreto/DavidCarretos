# Fase 3 + 4: o agente dentro das janelas de trabalho

Ramo `claude/fase3-agente` (parte do ramo principal na versão a4d8e01). **Não está junto ao ramo principal.**

## O que foi feito

### Parte A: espaço do David

**«Criar com IA»**
- «Criar» passou a chamar-se «Criar com IA».
- No computador: o formulário à esquerda e o agente à direita, sempre aberto.
- No telemóvel: dois separadores no topo, «Criar» | «Agente».

**Tipos de criação no ecrã**
- Vídeo do zero
- Com o meu rosto (vídeo, imagem ou carrossel, fal.ai)
- Imagem com frase
- Carrossel de frases
- Só texto

«Com o meu rosto»:
- O 1.º envio mostra o custo estimado e o gasto do mês. Só entra na fila com «Sim, criar (X USD)».
- Uma conta de cada vez. Por omissão, só as contas pessoais; a caixa «noutra conta, a meu pedido» abre as outras.

**Tipos de edição**
- «Editar vídeo meu», «Juntar vídeos» e «Vídeos + fotos» saíram do ecrã.
- O código e as rotas ficam (`_inner_args`, `/montagem/plano/…`, `/tarefas`).
- O treino do rosto continua em Definições → Voz e rosto.

**O agente**
- É o mesmo do antigo «Assistente», com a mesma conversa (o histórico mantém-se).
- O separador «Assistente» saiu do menu do David; `/assistente` leva a `/criar#agente`.
- O agente **deixou de ter a ferramenta `aprovar`**. A função fica no código, mas não está na lista do agente, e o texto de instruções diz-lhe que nunca aprova nem publica.

**Cartão de progresso**
- Aparece para cada criação, seja pedida no formulário ou pelo agente.
- Etapas com barra: guião → voz → rosto (fal.ai) → montagem → pronto. Cada tipo mostra só as etapas que tem.
- As tarefas gravam a etapa atual (coluna nova `jobs.stage`; ver `carretos_social/progress.py`). A etapa só avança.
- Tempo estimado = mediana de `created_at → finished_at` das últimas tarefas do mesmo tipo que acabaram bem (o rosto distingue vídeo, imagem e carrossel). Sem histórico: «primeira vez: cerca de X min» (vídeo do zero 6, rosto em vídeo 12, rosto em imagem 3, carrossel 2 a 5, imagem 1).
- Tempo passado e tempo que falta, atualizados ao segundo; a página pergunta ao servidor de 5 em 5 s.
- No fim:
  - pré-visualização;
  - «Abrir»;
  - «Aprovar» (um clique do David, com confirmação);
  - «Outra versão» (no rosto, avisa o custo antes).
- Se falhar: a etapa onde falhou e o porquê, numa frase.
- O cartão vem da base de dados (criações das últimas 6 horas), por isso continua lá se o David sair e voltar. O ✕ esconde-o.

### Parte B: espaço da equipa

**Botão «Agente» no «Publicar»**
- No computador, abre e fecha um painel ao lado.
- No telemóvel, abre em ecrã inteiro com «Fechar».

**O que o agente da equipa vê**
- Só as contas do Carretos Group e do AURON onde a pessoa pode criar, e respeita as permissões.
- Nunca vê as contas pessoais do David nem a Carreto Clips, mesmo quando é o David a usá-lo no Publicar.
- Tem a sua própria conversa (coluna nova `chat.contexto = 'equipa'`), que nunca se mistura com a do David.

**O que o agente da equipa faz** (`carretos_social/web/agente_equipa.py`), sempre sobre o conteúdo aberto:
- Reescreve a legenda de uma marca ou de uma só rede. Usa a mesma IA dos botões rápidos, com as regras da marca aplicadas.
- «Melhores horas»: dá as horas de cada rede com o porquê, pela mesma lógica da hora «Sugerida» (últimos 30 dias). Avisa «histórico fraco» com menos de 6 publicações com métricas.
- «Agenda assim»: preenche o bloco «Quando» no ecrã. **Não publica**: falta sempre o clique em «Publicar em todas».
- Cria com a voz e o rosto do David nas contas da equipa:
  - mostra o custo e só avança com «sim»;
  - o resultado entra no bloco 1 de um conteúdo novo no «Publicar» de quem pediu, e o cartão de progresso mostra «Abrir»;
  - o rascunho fica com o estado `equipa`, por isso não aparece em «Para aprovar».
- Não tem ferramenta para publicar, aprovar nem carregar em «Publicar em todas».

**Regras da marca**
- No texto de instruções do agente.
- Em cada legenda que escreve (`equipa.apply_rules`), com os mesmos avisos ⛔ do ecrã.

### Parte C
- Mesmo estilo do resto do Studio.
- Verificado a 390 px (Criar, Agente, Com o meu rosto, Publicar e o agente do Publicar): sem deslocamento horizontal.
- Testes em `tests/test_fase3_agente.py` (18). Cobrem:
  - a equipa não vê as contas pessoais;
  - o agente nunca publica nem aprova;
  - a estimativa usa o histórico;
  - o cartão mostra as etapas e o fim, e continua lá ao voltar;
  - `/assistente` reencaminha para «Criar com IA»;
  - o menu do David já não tem «Assistente»;
  - os tipos de edição não aparecem no ecrã;
  - o custo do rosto espera pelo «sim»;
  - «Agenda assim» só preenche o «Quando»;
  - a criação da equipa vai para o «Publicar».

## O que não foi feito, e porquê

**O agente da equipa só cria com o rosto (e a voz do David nesses vídeos).**
- Não cria «vídeo do zero» nem imagens com frase para a equipa: o pedido falava de voz e rosto, e a equipa carrega conteúdo já editado.
- Numa conta da equipa (Carretos Group ou AURON) sem voz ElevenLabs definida em Contas, o vídeo com rosto usa por defeito a voz do David (decisão do David). O custo aparece na mesma e espera pelo «sim». As contas pessoais não mudam.

**O que o agente cria para a equipa abre um conteúdo novo no «Publicar».**
- O conteúdo que estava aberto fica guardado e não é substituído.

**As etapas dentro de um vídeo com o rosto alternam (voz e rosto, plano a plano).**
- O cartão mostra a etapa mais avançada.

**O tempo estimado conta desde que a criação entrou na fila.**
- Se houver outra criação à frente, o primeiro cartão mostra «Na fila».

**«Voltar atrás»**
- As colunas novas (`jobs.stage`, `chat.contexto`) ficam na base de dados; a versão anterior ignora-as.
- Na versão anterior, o «Assistente» do David mostraria também as mensagens que ele tenha escrito no agente do Publicar.

## Instalar no servidor (consola da Hetzner, como root, uma linha)

```
cd /opt/carretos; sudo -u carretos git fetch -q origin claude/fase3-agente; sudo -u carretos git worktree remove -f /tmp/f3; sudo -u carretos git worktree add -f /tmp/f3 origin/claude/fase3-agente; bash /tmp/f3/deploy/fase3.sh ativar
```

Na primeira vez aparece «fatal: '/tmp/f3' is not a working tree». É normal.

**O que o script faz:**
1. Faz a cópia de segurança da base de dados («antes-fase3»).
2. Guarda a versão anterior em `data/VERSAO_ANTES_FASE3.txt`.
3. Muda para o ramo e reinicia.

Tem de mostrar «Ramo», «versão», «Login: 200 · /criar: 303» e «RESULTADO: OK».

- Voltar atrás: `bash /opt/carretos/deploy/fase3.sh voltar`
- Estado: `bash /opt/carretos/deploy/fase3.sh estado`

## Como testar

**1. «Criar com IA» (David)**
- O menu tem «Criar com IA» e já não tem «Assistente»; `/assistente` abre «Criar com IA» no agente.
- A conversa antiga aparece à direita. No telemóvel, ver os separadores «Criar» | «Agente».

**2. Formulário**
- Só aparecem os 5 tipos.
- «Vídeo do zero» numa conta: o cartão aparece em cima com as etapas e o tempo. Sair, voltar, e o cartão continua lá.
- No fim, usar «Abrir», «Aprovar» e «Outra versão».

**3. «Com o meu rosto»**
- Tem de mostrar o custo e só criar com «Sim, criar».

**4. Agente do David**
- Pedir «faz um vídeo de 30 s sobre disciplina para o Instagram»: aparece o cartão.
- Pedir «aprova a #N»: tem de dizer que não aprova e mandar para «Para aprovar».

**5. Equipa (outra pessoa)**
- Carregar um conteúdo no «Publicar» e abrir «✦ Agente».
- Pedir:
  - «mais curta na Carretos»: a legenda muda no ecrã, com WhatsApp 211 45 46 46;
  - «melhores horas»: dá horas e porquê, e avisa se o histórico for fraco;
  - «agenda assim»: o bloco «Quando» fica preenchido e nada é publicado sem o clique;
  - falar das contas pessoais: o agente não as conhece.
- No telemóvel, o agente abre em ecrã inteiro com «Fechar».
