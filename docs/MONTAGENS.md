# Montagens de vídeos gravados (05/12/2026)

## Onde ficam os ficheiros carregados
- Servidor: `/opt/carretos/data/uploads/<data_hora>/` (uma pasta por envio em **Criar**). Os originais nunca são
  alterados nem apagados pelo Studio.
- Cópias convertidas (H.264, 30 fps, máx. 1080, áudio AAC ou sem áudio, já rodadas): `data/cache/normalizados/`.
- No Studio: **Criar → Editar / Juntar / 🎞 Vídeos + fotos → «Ou escolher ficheiros já carregados»** (vídeos e
  fotos). No Assistente: `listar_videos_gravados` (vídeos e fotos).

## Vídeos sem som (#74, #75)
Os clipes de «fotos animadas» do telemóvel Samsung (ex.: 130617.mp4) não têm faixa de som. Antes, a transcrição
chamava o ffmpeg, que saía com o código 234, e essa exceção não era apanhada: a tarefa falhava sempre.
Agora o som é verificado com ffprobe antes de transcrever. Sem som, o Studio salta a transcrição, as legendas e
os cortes por voz, usa o vídeo inteiro e continua. O aviso «130617.mp4 não tem som — legendas não geradas»
aparece em **Tarefas**.

## Motivo das falhas
Cada comando escreve `MOTIVO: …` quando falha e `AVISO: …` para os avisos. A tarefa guarda essa frase (coluna
`jobs.reason`). Aparece em **Tarefas** (✕ vermelho ou ⚠ amarelo) e no campo «motivo» de `estado_tarefas`, além
do registo técnico.

## Montagem mista (vídeos + fotos)
`python -m carretos_social montagem-mista <3–8 ficheiros pela ordem> --account <conta> [--seconds N]
[--clip-max S] [--photo-seconds 2.5] [--no-music] [--no-subs] [--no-ai] [--goal "…"]`

- Os vídeos entram com o som original. Os que não têm som entram em silêncio. Quando há voz, cortam-se os
  tempos mortos do início e do fim.
- As fotos ficam 2–3 s no ecrã, com um zoom lento (alterna entre aproximar e afastar).
- Entre peças há fundidos de 0,3 s. Há legendas onde há voz e música opcional por baixo.
- O resultado é um rascunho em «Para aprovar», sem data (a não ser que se use `--schedule`).
- Custo externo: 0 USD (ffmpeg e whisper no servidor). Só a legenda usa a IA de texto (cêntimos); com
  `--no-ai` não usa nada.
- Assistente: `montar_clips(conta, ficheiros, segundos, musica, objetivo)`.

## Edição com cortes NA BATIDA (05/12/2026, 2.ª versão depois do #117/#118)
Os separadores «⧉ Juntar vídeos (cortes)» e «🎞 Vídeos + fotos» de Criar (2 a 12 peças) e o Assistente
fazem a edição com cortes (`media/smart_cuts.py`).

**Som**
- Por omissão é **só música**: o som original dos vídeos fica desligado e não há legendas de fala.
- Com «Música + voz original» (opção em Criar, no plano e no Assistente):
  - a voz entra no máximo em 2 cortes de 3–4 s, cada um com uma frase completa (alinhada pela transcrição,
    nunca a meio de uma palavra);
  - a música baixa para −18 dB nesses cortes;
  - há legendas só nessas frases.
- Vozes de criança (frequência fundamental mediana > 285 Hz) dão o aviso «⚠ voz de criança no vídeo X — som
  desligado» e esse vídeo nunca entra com som.

**Música** (`media/music_library.py`, 🎵 Música em `/musica`, ficheiros em `data/musica/`)
- Categorias:
  - **Impacto**: 120–150 BPM, por omissão nas montagens com cortes;
  - **Calma**: piano, corporate, ambient, lo-fi, cinemático; nunca é escolhida por omissão;
  - **Outras**.
- **10 faixas «Impacto» originais**, geradas pelo próprio Studio (122–150 BPM): bombo desde o 1.º segundo, subida, drop
  no 5.º compasso, 2.º drop e final no fecho da frase. Licença: original, sem direitos de terceiros, livre para
  redes sociais.
  A Pixabay Music não estava acessível a partir do ambiente de desenvolvimento. As faixas da Pixabay (ou de
  outra fonte livre) juntam-se em 🎵 Música → «Juntar uma faixa», com o link da fonte e a licença (obrigatórios).
- **Análise automática** de cada faixa, guardada em `data/musica/biblioteca.json`. É feita com numpy, sem
  librosa, para não pesar no servidor:
  - BPM (autocorrelação e depois filtro em pente sobre os ataques dos graves);
  - batidas (grelha exata quando o tempo é fixo; senão, programação dinâmica);
  - 1.º tempo de cada compasso;
  - início da energia;
  - momento forte (drop): a maior subida de energia nos graves.
  Nas faixas geradas, o erro das batidas é ≤ 25 ms.

**Cortes**
- A música começa no **drop** e o 1.º corte cai nele. Se depois do drop não houver música suficiente, começa
  onde a energia arranca.
- Cada corte dura um **número exato de batidas**:
  - os 3 primeiros têm 2 batidas;
  - depois alternam 4 e 2;
  - as fotos (e as «fotos com movimento» do Samsung) têm 2 batidas, com zoom suave.
- Cada mudança de imagem fica no frame mais próximo da batida (erro ≤ 17 ms; o limite pedido é ±40 ms).
- Os trechos escolhidos são os de melhor movimento e nitidez:
  - nunca partes escuras, tremidas ou desfocadas;
  - nunca o mesmo trecho duas vezes;
  - num mesmo clipe, seguem a ordem do vídeo.
- O plano mais forte abre o vídeo (gancho).
- A duração total fecha numa frase musical (múltiplo de 16 ou de 8 batidas), com fade final de 0,3 s.
- Depois de criar, o vídeo é medido (diferença entre frames) e o rascunho mostra quantas mudanças de imagem
  foram medidas e o erro máximo à batida.

**Plano** (`/montagem/plano/N`)
- Mostra:
  - o som e a música, com um leitor que começa no ponto de entrada;
  - a fonte e a licença da música;
  - para cada corte: peça, de–até, batida de entrada, nº de batidas, duração e porquê;
  - o total em segundos e em batidas.
- Botões:
  - «🎵 Trocar música»: 3 alternativas «Impacto», e o plano é recalculado logo para a nova batida (com as
    análises dos clipes em cache);
  - «Recalcular com este som»;
  - «Refazer» com outra duração;
  - «Criar o vídeo».
- O rascunho fica sem data e lista os cortes, a música e a licença.

**Legendas da publicação**
- A IA não vê as imagens e nunca escreve o local nem a atividade (cozinhar, jantar, restaurante, casa, …) se
  não estiverem no objetivo do David ou no que se diz nos clipes.
- O que escrever disso fica `[PREENCHER: confirmar «…»]` (bloqueia a aprovação). Sai do texto do ecrã e das
  hashtags.

**Assistente**
- `planear_cortes(…, som="musica")` → `ver_plano_cortes` → `trocar_musica_plano` (opcional) →
  `criar_video_do_plano`.

**CLI**
- `plano-cortes <ficheiros> --account X --seconds 25 [--som voz] [--music <id>]`
- `montagem-cortes --plan N --account X`
- `musica-impacto`

Custo externo: 0 USD.
