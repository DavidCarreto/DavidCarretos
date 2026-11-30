# Editor de vídeo e imagem (prova de conceito) · IMG.LY CE.SDK

## O que é
Botão **«✂ Editar»** em cada imagem/vídeo das publicações (página da publicação e «Para aprovar»). Abre
`/editor/<id da media>?post=<id da publicação>` com o ficheiro já carregado no editor (tipo CapCut).

- **Vídeo:** linha do tempo com faixas (vídeo, áudio, texto), cortar, dividir, velocidade, transições, música e texto
  (ferramentas do CE.SDK); botões do Studio: formato (9:16 · 1:1 · 4:5 · 16:9, 1080p), logótipo, abertura, fecho,
  **legendas automáticas** e **locução com a voz do David**.
- **Imagem:** cortar, texto, logótipo, fundos e formatos das redes (ferramentas do CE.SDK).
- **Guardar** («💾 Guardar como nova versão», com confirmação dentro da página): exporta no navegador e envia ao
  servidor, que grava uma **NOVA VERSÃO** (o original fica guardado e no histórico, pode ser reposto) e a publicação
  volta a **«Para aprovar»**. Se a publicação já tiver saído, cria uma publicação nova «Para aprovar». **O editor nunca
  publica.**

## Arquitetura (adaptador, para trocar de motor)
- `carretos_social/editor/__init__.py` — motor ativo (`EDITOR_MOTOR`, por omissão `imgly`), quem pode usar
  (`EDITOR_ATIVO`), configuração enviada ao navegador e `save_version()` (gravar a nova versão).
- `carretos_social/web/static/editor/studio-editor.js` — a página do Studio (botões, voz, legendas, guardar). Fala só
  com `window.EditorAdapter`.
- `carretos_social/web/static/editor/imgly-starterkit.js` — configuração da interface (linha do tempo, painel de
  ferramentas, inspetor, biblioteca de recursos) adaptada do **Video Editor Starter Kit oficial 1.87.0** da IMG.LY (MIT).
  A partir da 1.84 o CE.SDK abre só a tela sem esta configuração.
- `carretos_social/web/static/editor/imgly.js` — o adaptador IMG.LY (`supports`, `open`, `setFormat`, `addImage`,
  `addAudio`, `addText`, `addCaptions`, `exportFile`).
- Trocar para **OpenCut** ou **Twick**: criar `static/editor/opencut.js` com a mesma interface e uma entrada em
  `ENGINES`; o resto do Studio não muda.

## Rotas
| Rota | O quê |
|---|---|
| `GET /editor/<media>?post=<id>` | página do editor |
| `POST /editor/<media>/guardar` | recebe o ficheiro exportado e grava a nova versão |
| `POST /editor/voz` | locução ElevenLabs (o navegador pede ao Studio; **a chave nunca sai do servidor**) |
| `GET /editor/legendas/<media>` | transcrição para legendas (faster-whisper local, **gratuito**; em cache) |
| `GET /editor/marca/logo.png?conta=` | logótipo da marca da conta (CARRETO'S GROUP, AURON) |

## Configuração (⚙ Configurar)
- `EDITOR_ATIVO` = `admin` (por omissão: só acesso total, fase de teste) · `todos` (segue as permissões «Criar» dos
  grupos) · `nao` (desligado).
- `IMGLY_LICENSE` — licença da IMG.LY. **Sem ela: modo de avaliação** (aviso no editor e marca de água nos ficheiros).
  É uma chave de *cliente* (o SDK precisa dela no navegador); nunca vai para o repositório.
- `IMGLY_VERSION` — por omissão `1.87.0` (carregada de `cdn.img.ly`). `EDITOR_MOTOR` — `imgly`.

## Plugins da IMG.LY (painéis Texto, Imagens, Formas, Autocolantes)
Os plugins (`<CDN>/plugins/index.js`) importam `@cesdk/cesdk-js` pelo nome: `editor.html` tem um `<script type="importmap">`
que aponta esse nome para o mesmo ficheiro do CDN (mesma versão).

## Atalhos e formatos
- Barra do Studio numa só linha (a locução abre com «🎙 Locução») e botão **«⛶ Ecrã inteiro»** (Esc para sair).
  Os avisos da IMG.LY estão desligados (os erros aparecem na barra do Studio). Textos/formas novos vão primeiro
  para o terço de cima, depois o de baixo, num lugar livre (o centro costuma ter o texto do próprio vídeo).
- ⚠ **Arrumação automática dos elementos da biblioteca DESLIGADA** (`AUTO_ARRANGE = false` em `imgly.js`, 30/11/2026):
  nos testes amontoava elementos e tirava-os da página. Os elementos da biblioteca ficam onde a IMG.LY os põe e a
  pessoa arrasta-os; o Studio só garante que ficam dentro da página (também ao mudar de formato). Logótipo, abertura,
  fecho e legendas continuam arrumados pelo Studio. Descrição do que estava ligado:
- Arrumação automática **de uma vez**: os elementos da biblioteca são arrumados todos juntos (do maior para o menor,
  esquerda/centro/direita), sem tocarem uns nos outros, nos do Studio nem no texto do original; volta a arrumar ao
  acrescentar logótipo/abertura/legendas e ao mudar de formato (o mesmo formato dá sempre a mesma disposição). Um
  elemento arrastado pela pessoa deixa de ser arrumado.
- Ao abrir, o Studio analisa o original (2 imagens do vídeo, ou a imagem) e marca as faixas com texto (título,
  subtítulo); os textos/formas novos evitam essas faixas, a abertura, o logótipo e as legendas. Sem lugar livre:
  empilham no terço de baixo, por cima das legendas. Filmagens com muito detalhe não são analisadas.
- Linha do tempo com altura máxima (30% da janela, máx. 240 px) e scroll só nas faixas.
- Ecrã inteiro: se o navegador recusar, ocupa a janela inteira (Esc ou ✕ para sair).
- O editor ajusta-se à janela: botões do Studio logo abaixo do cabeçalho e o editor a acabar no fundo da janela.
- Elementos da biblioteca: nomes em português (ou o próprio texto), posições diferentes (não ficam empilhados),
  textos medidos para não partir palavras, e mantêm a posição relativa ao mudar de formato. 16:9: logótipo no canto
  de cima à esquerda e abertura/fecho no canto de cima à direita. Repetição desligada por omissão.
- Linha do tempo com **todas as faixas** à vista (o kit oficial mostrava só a do elemento selecionado). O editor
  ocupa a janela menos as barras do Studio (a página desce sozinha até aos botões ao abrir).
- Textos da biblioteca: tamanho relativo à página, encolhem até caber (≤22% da altura, sem partir palavras); texto
  simples preto passa a branco. Abertura em 16:9 no terço de baixo (o topo costuma ter o título do vídeo).
- Depois de «Dividir clip» fica selecionada a parte nova (o Delete funciona logo). Textos da biblioteca entram com
  tamanho legível (≈6% da página); formas e textos novos nunca passam do fim do vídeo; ao mudar de formato a página
  volta a caber toda no ecrã.
- **Delete/Backspace** apaga o elemento selecionado (nunca a página, nem enquanto se escreve num campo ou texto).
- Ao mudar de formato (9:16, 1:1, 4:5, 16:9), logótipo, abertura/fecho e legendas voltam a ser arrumados dentro da página.
- Transcrição: nomes próprios corrigidos em `config/brand.yaml → transcription_fixes` (Carretos Studio, AURON…).

## Abertura e fecho
Texto da marca numa faixa no topo do vídeo com fundo escuro (não fica por cima do texto do vídeo); pode ser movido e
editado no editor.

## IA
- **Não** se usa o AI Gateway da IMG.LY (pago à parte).
- **Locução:** voz do David na ElevenLabs através do servidor (`ELEVENLABS_API_KEY` só no servidor).
- **Legendas automáticas:** o Studio já tinha transcrição local (faster-whisper) → entram como texto editável na linha
  do tempo, sem custo.

## Navegador
Exportar vídeo usa **WebCodecs** (Chrome/Edge atuais no computador). Sem suporte, o editor mostra a mensagem e não
deixa guardar vídeo.

## Por confirmar com a licença de teste da IMG.LY (falta)
1. A documentação da IMG.LY não estava acessível no ambiente de desenvolvimento: as chamadas usadas (`create`,
   `createFromVideo/Image`, `exportVideo`, `export`, blocos de texto/áudio/imagem) seguem a API do CE.SDK conhecida e
   têm alternativas para versões diferentes, mas **têm de ser testadas** no browser com a versão 1.87.0.
2. ~~Tradução completa~~ ✓ `static/editor/pt.json` tem as 2267 chaves oficiais da 1.87.0 em português de Portugal
   (ao subir de versão, comparar com `assets/i18n/en.json` do pacote e traduzir as chaves novas).
3. **Kit de marca completo** (tipos de letra da Carretos, paletas, modelos de abertura/fecho desenhados): hoje há os
   botões de logótipo, abertura e fecho (texto); falta carregar os tipos de letra e criar modelos visuais.
4. **Sem marca IMG.LY visível**: depende da licença (white-label) e de ajustar o tema (cores já em preto e dourado).
5. Para produção, servir os ficheiros do SDK a partir do nosso servidor em vez do CDN da IMG.LY (o CDN é para testes).
