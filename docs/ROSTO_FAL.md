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

## Correções de 03/12/2026 (depois dos testes ao 1aaeff5)
- **Lip-sync nunca abaixo de 3 s**: o áudio ElevenLabs leva uma pausa (respiração) antes e depois da frase, até
  pelo menos 3,5 s; a frase nunca se repete. As legendas começam quando a voz começa. A estimativa já conta a pausa.
- **Corpo inteiro**: prompt começa pelo enquadramento (da cabeça aos pés, sapatos e chão visíveis, espaço livre por
  cima da cabeça); palavras de grande plano são retiradas; Kling com `aspect_ratio: 9:16`; nenhuma caixa de texto a
  meio do vídeo (legendas no topo).
- **Custo real = estimado**: o n.º de clipes e os segundos por clipe são os mesmos na estimativa e na geração.
- **Locução**: os vídeos com o rosto mostram «🎙 Locução: …» na publicação.
- **Contas pessoais**: os vídeos «do zero» usam só fotos/vídeos reais do David (biblioteca `assets/library/david` e
  as fotos reais de «🧑 O meu rosto»). Sem nenhuma, o vídeo não é criado e o Studio/agente propõe o rosto por IA
  com o custo estimado (pede confirmação).
- **Rascunhos sem data**, salvo pedido explícito de data.
- **Legendas**: nunca 24/7, «a qualquer hora», «sem esperas» (frases retiradas automaticamente); números que não
  estejam nos FACTOS CONFIRMADOS saem do ecrã e ficam `[PREENCHER: confirmar «…»]` na legenda (bloqueia a aprovação).
- ⚙: teto mensal com 2 casas decimais.
- (afinação) **Corpo inteiro em todos os planos**: o texto do enquadramento (sapatos e chão visíveis) vai sempre no
  início de cada imagem, mesmo quando a cena já diz «full body»; cenas sentadas (secretária, volante) passam a «de pé
  ao lado»; o Kling recebe câmara fixa, sem zoom, sem andar para a câmara, e negativo «pés cortados».
- (afinação) **Duração pedida (±2 s)**: o guião pede o n.º de palavras certo para a duração e é refeito uma vez se
  ficar curto/longo; se a voz ainda ficar curta, as cenas ganham pausas (até 1,5 s cada).

## «Eu a falar» (decisão do David, 03/12/2026)
- Nas contas pessoais, o modo por omissão dos vídeos com o rosto é **«Eu a falar»**: o David diz o guião todo para
  a câmara, com a boca sincronizada com a voz ElevenLabs da conta. «Narração» fica como opção.
- O guião (IA, ou o texto do David no campo «o que digo») é dividido em **planos até 15 s**: parado ≤ 13 s de fala,
  a caminhar ≤ 9 s; cada fala leva 0,3 s de respiração antes e 0,5 s de pausa depois.
- **Parado**: imagem com o rosto (plano americano) → Kling AI Avatar v2 pro com o áudio (lip-sync a partir da imagem).
- **A caminhar**: imagem → clipe Kling image-to-video sem som → **lip-sync vídeo-para-vídeo** `fal-ai/sync-lipsync/v2/pro`
  (sync.so lipsync-2-pro, funciona em qualquer língua, incl. português; 5 USD/min; se não existir na conta usa o
  `v2`, 3 USD/min). Pode mudar-se com `FAL_MODELO_LIPSYNC_VIDEO`.
- Os planos são juntos num só vídeo 1080×1920, com o áudio ElevenLabs original (nunca o dos modelos), legendas no
  topo e música baixa. Custo estimado antes (página e Assistente) e custo real por plano na publicação.
- Movimento: misto (parado / a caminhar alternados, por omissão), sempre parado, ou sempre a caminhar.
- O Assistente propõe «Eu a falar» quando o pedido é um vídeo do David na primeira pessoa.

## Afinação do «Eu a falar» (03/12/2026, depois do 7751724)
- **Comparação de lip-sync** («🧑 O meu rosto» → 5, ou `carretos rosto-comparar-lipsync`): a mesma imagem e o
  mesmo áudio (~8 s, voz a 1,0) em 3 modelos: Kling AI Avatar v2 Pro e OmniHuman 1.5 (com instrução de boca subtil:
  menos aberta, lábios relaxados, sem exagero) e Sync Lipsync 2 Pro (a partir da imagem parada; não aceita
  instruções). Cria 3 rascunhos «[TESTE] Lip-sync · …» sem data, com o custo de cada um, e guarda a mesma frase a
  1,1 para ouvir a diferença. «Escolher este» torna o modelo o de omissão: modelo de imagem → plano parado (o plano a
  caminhar continua com o Sync, porque precisa de vídeo-para-vídeo); Sync → os dois tipos de plano.
  Se um modelo recusar um parâmetro opcional (422), repete só com os obrigatórios. Modelos e preços (USD/s):
  Kling Avatar 0,115; Sync 2 Pro 0,083; OmniHuman 1.5 0,16; VEED Fabric 0,15 (opcional).
- **Voz a 1,0** nos vídeos «Eu a falar» (resto da afinação aprovada igual).
- **Duração pedida (±2 s)**: o guião é refeito uma vez se tiver palavras a menos/a mais; as pausas finais de cada
  plano crescem até 1,5 s se ainda faltar.
- **Parecença**: uma só imagem do David para todos os planos (o plano a caminhar parte dela), com a mesma força do
  LoRA (`FAL_LORA_FORCA_FALAR`, 1,0 por omissão).
- **Factos**: anos, locais (Cacém, Lisboa, Mafra…), quantidades (n.º de oficinas…) e franchising só se estiverem
  nas fichas publicáveis DESSA conta. Na legenda ficam `[PREENCHER: confirmar «…»]`; nas falas, a frase sai (não se
  diz [PREENCHER] em voz alta) e a IA é chamada uma vez a corrigir.

## «Eu a falar» sobre vídeos base reais (decisão do David, 03/12/2026)
O lip-sync a partir de foto não ficou natural (#107, #108, #109 rejeitados). Novo caminho:
- **Vídeos base** («🧑 O meu rosto» → Vídeos base; código `media/base_videos.py`): o David carrega vídeos seus a
  falar para a câmara ou escolhe vídeos da biblioteca do Studio. Mínimo 720p; horizontais e verticais.
- **Análise automática** (`carretos rosto-base-analisar`): fotogramas a 2/s com OpenCV (1 rosto de frente, tamanho,
  luz da cara, nitidez), cortes de câmara (ffmpeg `scene`), fala (silêncios do som); segmentos contínuos de 5–15 s,
  recortados a 9:16 centrados no rosto, 1080×1920, **sem som**. Três fotogramas de cada segmento vão à IA (chave das
  redes sociais) para confirmar: só uma pessoa, rosto de frente, luz, a falar e **logótipos de terceiros** (roupa ou
  cenário). Com logótipos o segmento é excluído e não pode ser aprovado. Sem chave da IA, o segmento fica «por
  aprovar» com aviso para o David confirmar.
- O David **aprova ou exclui** cada segmento (miniatura, duração, vídeo).
- **Geração**: o guião (ou a frase do David) é dividido em planos ≤ 14 s de fala; para cada plano, segmentos
  aprovados cortados à duração do áudio (vários seguidos se for preciso, nunca o mesmo duas vezes seguidas, nem a
  seguir ao do plano anterior) + **lip-sync vídeo-para-vídeo** `fal-ai/sync-lipsync/v2/pro` (5 USD/min; muda-se com
  `FAL_MODELO_LIPSYNC_VIDEO`) com a voz ElevenLabs da conta a 1,0. Legendas no topo, «🎙 Locução», rótulo
  «eu a falar (vídeo base)», sem data. Custo estimado antes (só o lip-sync: ~1,3 USD por 15 s) e real depois, no teto.
- Sem vídeos base aprovados: aviso com as alternativas (narração ou «a partir de foto», com custo).
- **Correção**: o Sync Lipsync só recebe vídeo real (com uma imagem parada a boca não mexia, #108); saiu da
  comparação a partir de foto (agora Kling Avatar, OmniHuman 1.5 e VEED Fabric).
