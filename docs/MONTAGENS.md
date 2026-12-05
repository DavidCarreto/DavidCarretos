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

## Edição com cortes ao ritmo da música (05/12/2026, pedido do David)
Os separadores «⧉ Juntar vídeos (cortes)» e «🎞 Vídeos + fotos» em Criar (com 2 a 12 peças) passam a fazer
**edição com cortes**. Já não juntam as peças inteiras.

1. **Análise de cada clipe** (`media/smart_cuts.py`, 5 imagens por segundo). Mede o movimento, o rosto (OpenCV),
   a voz (palavras do whisper, com filtro de voz), a nitidez, a luz e o tremido.
   - Contam a favor: ação, rosto e voz.
   - Descontam: partes escuras, desfocadas, tremidas e mudanças bruscas.
   - Uma janela com mais de 20 % de partes escuras nunca entra.
2. **Batida** da música escolhida, detetada por autocorrelação das subidas de energia (70–180 BPM).
   - Cada plano dura um número inteiro de batidas: 1,5–3 s, ou até 4 s com voz (sem cortar palavras a meio).
   - As fotos ficam 1,5–2,5 s.
   - A música arranca na 1.ª batida.
3. **Plano**:
   - cada peça entra pelo menos uma vez;
   - os clipes longos e bons dão vários cortes;
   - o plano mais forte (de preferência com voz ou rosto) abre o vídeo, como gancho;
   - o resto segue a ordem do David;
   - a duração é acertada à pedida (±1,5 batidas).
   As «fotos com movimento» do Samsung (sem som e quase paradas) entram como foto, com o frame do meio e zoom.
4. **Som**: nos planos com voz, o som original fica com legendas e a música baixa para 18 %. Nos outros planos, a
   música fica a 90 % e o som do clipe sai.
5. **Fluxo**: a tarefa «Plano de cortes» mostra o link «✂ Ver o plano de cortes #N» em Tarefas. A página
   `/montagem/plano/N` mostra a peça, o de–até, a duração, quando entra e o total. Tem os botões «Criar o vídeo»
   e «Refazer o plano» (com outra duração).
   O vídeo fica em rascunho, sem data (salvo hora escolhida em Criar). O rascunho lista os cortes usados
   («✂ N cortes usados»).
6. **Assistente**: `planear_cortes` → `ver_plano_cortes` → `criar_video_do_plano` (só depois de o David
   confirmar).
7. **CLI**:
   - `plano-cortes <ficheiros> --account X --seconds 25`;
   - `montagem-cortes --plan N --account X`;
   - ou `montagem-cortes <ficheiros> --account X --seconds 25` para planear e criar logo.

Custo externo: 0 USD.
