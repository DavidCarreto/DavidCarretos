# Formatos de publicação por rede (verificação "Formato para publicar")

Validados a 16/11/2026 nas páginas oficiais e na documentação das APIs (a publicação automática passa
pela API, que às vezes é mais restrita do que a app). Código: `carretos_social/media/formats.py`.
Ajustes sem mexer no código: `config/strategy.yaml` → `formatos`.

| Rede | Tipo | Recomendado | Proporção | Duração / outros | N.º |
|---|---|---|---|---|---|
| Instagram | Imagem | 1080×1350 (4:5) | 4:5 a 1,91:1 (a app aceita 3:4, a API só 4:5) | | 1 |
| Instagram | Carrossel | 1080×1350 (4:5) | idem; a 1.ª imagem define o corte das outras | | 2 a 10 (API permite 20: subir depois de testar) |
| Instagram | Reel | 1080×1920 (9:16) | API aceita 0,01:1 a 10:1; fora de 1:2–1,91:1 é só "⚠" | 3 s–15 min (rec. 90 s), 23–60 fps, largura ≤1920 px, ≤300 MB | |
| Facebook página | Imagem / várias fotos | 1080×1350 (4:5) | 4:5 a 1,91:1 | | 1 / 2 a 10 |
| Facebook página | Reel | 1080×1920 (9:16) | 1:2 a 1,91:1 | **3–90 s** (60 s se story), mín. 540×960, 24–60 fps. As 4 h são só para vídeo normal de página | |
| Facebook perfil pessoal | qualquer | como a página | | A API não publica em perfis (desde 2018): vai **sempre** para "Enviado p/ telemóvel" | |
| TikTok | Vídeo | 1080×1920 (9:16) | 1:2 a 1,91:1 | 3 s até ao máximo da conta (3/5/10 min, pedido à API `creator_info` antes de publicar), 360–4096 px por lado, 23–60 fps | |
| LinkedIn | Imagem / várias | 1200×1500 (4:5) | 3:4 a 1,91:1 **só recomendação** ("⚠", não bloqueia) | | 1 / 2 a 20 |
| LinkedIn | Vídeo | 1080×1350 (4:5) | 1:2,4 a 2,4:1 | 3 s–30 min, 75 KB–500 MB, MP4 | |
| YouTube | Short | 1080×1920 (9:16) | vertical ou quadrado | até 3 min (sem mínimo). Mais de 3 min ou horizontal sai como vídeo normal | |

Notas: a API do TikTok também aceita posts de fotos (até 35); não está ativo.

## Veredictos
- ✓ proporção a ±3% da recomendada e resolução ≥90% da recomendada.
- ⚠ aceite mas não ideal (proporção, resolução, duração acima da recomendada). Pode publicar.
- ✕ fora dos limites (proporção, tamanho, duração, fps, ficheiro, n.º de imagens, tipo errado).
  Bloqueia "Aprovar" e a publicação automática. O botão "Ajustar ao formato" resolve proporção,
  resolução e fps (fundo desfocado, nada é cortado); a duração tem de ser editada.

## Medidas do Instagram indicadas pelo David (14/12/2026)

| Formato | Tamanho | Zona segura / nota | No Studio |
|---|---|---|---|
| Reels e Stories | 1080×1920 (9:16) | Stories: ~250 px livres em cima e ~340 px em baixo (a app tapa) | `media/story.py` (SAFE_TOP/SAFE_BOTTOM) |
| Capa do Reel | 1080×1920 | Título e logótipo dentro de 1012×1350 (3:4) ao centro: é o que a grelha do perfil mostra | `image_gen.cover` (`_cover_safe_box`) |
| Feed / Carrossel | 1080×1350 (4:5) | Grelha em 3:4 corta ~34 px de cada lado: texto a ≥35 px das margens (o Studio usa ≥70 px) | `image_gen`, `story.render_feed` |
| Feed 3:4 | 1080×1440 | A app aceita, mas a API só publica até 4:5: o Studio continua em 4:5 | — |
| Quadrado | 1080×1080 (1:1) | Foto de perfil; no feed caiu em desuso | aceite, sem recomendação |
| Horizontal | 1080×566 (1,91:1) | Só panorâmicas | aceite, sem recomendação |

Stories (tipo «Story (9:16)», sem legenda): Instagram por `media_type=STORIES` (imagem ou vídeo) e Páginas de
Facebook por `/photo_stories` e `/video_stories`. Vídeo de story: até 60 s. O perfil pessoal do Facebook, o TikTok
e o LinkedIn não têm stories por API.

## Texto por cima e legendas em vídeos que já existem (15/12/2026)

- Agente: `texto_em_video` (texto exato, vídeo todo ou entre dois segundos) e `preparar_legendas` →
  `corrigir_legendas` → `legendas_em_video` (fala em português com tempos por palavra; nos vídeos com a voz
  clonada usa o guião). Criam sempre um rascunho novo; o som original é copiado; zonas livres 250/340 px.
- Estilos (media/text_styles.py): Sóbrio, Palavra a palavra, Caixa de fundo, Grande TikTok, Minimalista, e os
  guardados com nome; preferido por conta. O agente mostra a comparação (`estilos_texto`) e a pré-visualização
  (fotograma ou 3 s) e nunca aplica um estilo sem o David escolher.
- «Escuro premium»: sem texto no feed por omissão; com texto/legendas só quando o David pede, no estilo dele;
  a capa fica a original (fotograma escuro sem título).
- Letras com licença livre em assets/fonts (Anton, Archivo Black, Poppins); a Inter vem do sistema.

## Texto por cima das imagens e dos slides; tom escuro ou claro (15/12/2026)

- Agente: `texto_em_imagens` (cada imagem/slide com a sua frase; por omissão as frases guardadas dos slides),
  `previa_texto_imagens` (todas as imagens numa folha) e `por_texto_em_imagem como=feed` — em TODAS as contas,
  também «Escuro premium» quando o David pede. Rascunho novo; original igual; sem custo.
- A cor adapta-se a cada imagem (campo «adaptar», ligado por omissão): letra escura com contorno claro em fundos
  claros, medido na zona do texto. Feed 4:5: ≥70 px dos lados e 80 px em cima/em baixo.
- Criar com o rosto: `tom` escuro/claro (escuro por omissão nas contas «Escuro premium») e `com_texto` + estilo
  para as frases por cima de cada slide (rosto-criar --tone / --text-style).
