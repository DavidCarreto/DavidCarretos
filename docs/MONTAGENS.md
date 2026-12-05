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
