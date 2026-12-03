# Rosto do David com o fal.ai (imagem e vídeo)

Decisão do David a 03/12/2026. Código: `carretos_social/media/fal.py`, `rosto.py`, `fal_video.py`;
página «🧑 O meu rosto» (`/rosto`); comandos `rosto-treinar`, `rosto-testar`, `rosto-criar`, `carrossel-tema`.

## Ligação e custos
- Chave `FAL_KEY` em ⚙ Configurar (nunca mostrada; tirada das mensagens de erro). Chave «carretos-studio»
  com lista de IPs só com o IPv4 do servidor (2.29.177.117): todas as chamadas ao fal.ai saem **por IPv4**
  (ligação feita a partir de 0.0.0.0). Não é preciso juntar o IPv6.
- A chave restrita por IP não pode ler a faturação (api.fal.ai/v1): o **gasto do mês é contado pelo Studio**
  (tabela `fal_costs`, preços de tabela em `fal.PRICES` / `fal_video.PER_SECOND`).
- Teto `FAL_TETO_USD` (60 por omissão): aviso no Telegram aos 80 % (uma vez por mês) e bloqueio aos 100 %
  (nenhum pedido é feito se passar o teto).
- Modelos (podem mudar-se no .env sem código): `FAL_MODELO_TREINO` (fal-ai/flux-lora-portrait-trainer),
  `FAL_MODELO_IMAGEM` (fal-ai/flux-lora), `FAL_MODELO_VIDEO` (Kling 3.0 pro image-to-video; se não existir na
  conta, usa o Kling 2.5 turbo pro), `FAL_MODELO_LIPSYNC` (Kling AI Avatar v2 pro).

## Envio de ficheiros ao fal.ai (corrigido a 03/12/2026)
- O ZIP das fotos do treino e o áudio do lip-sync vão para o armazenamento do próprio fal.ai
  (`rest.alpha.fal.ai/storage/upload/initiate`, por IPv4). Se falhar, usa-se `/publico/` do Studio (que passou a
  aceitar .zip, .wav e .mp3), mas só depois de confirmar que o endereço responde.
- Antes, o treino falhava com 404 porque `/publico/` só aceitava jpg/png/mp4/mov.

## Estrela da Mercedes-Benz
- Decisão do David (03/12/2026): a estrela da Mercedes-Benz **nunca** aparece, em lado nenhum (imagens, carrosséis,
  vídeos), tal como qualquer outro logótipo. Não há opção para a ligar.

## Regras
- Por omissão só nas contas pessoais do David (ig/fb/tt/li_davidcarreto, fb_davidpagina); noutras só a pedido.
- Nunca velocidade nem condução perigosa; nada de outras pessoas reais, celebridades ou logótipos de terceiros
  (pedidos recusados antes de gastar; negative prompt nos vídeos).
- Voz: sempre a ElevenLabs aprovada da conta. O Kling é chamado com `generate_audio: false` e o som dos clipes
  é retirado com o ffmpeg. No lip-sync o som final é o áudio ElevenLabs original.
- Tudo em rascunho («Para aprovar»), com «Conteúdo gerado com IA» na legenda; no YouTube também a etiqueta
  oficial (`containsSyntheticMedia`); no TikTok o email/Telegram da legenda lembra de ativar a etiqueta na app.
- Custo estimado antes de gerar (página e agente pedem confirmação) e custo real na publicação.
