# Material de voz do David (inventário)

Os ficheiros de áudio ficam em `assets/voz/` (fora do Git, por serem dados pessoais). Este ficheiro
regista o que existe e para que serve.

| Ficheiro | Origem | Fala do David | Qualidade | Uso |
|---|---|---|---|---|
| `elevenlabs/voz_david_youtube_35min.m4a` | YouTube "David Carreto em 2020 e como nasceu a Carreto's" | 34,6 min (semelhança ≥0,80) | Uma só gravação, som constante | **Principal** para o clone profissional (ElevenLabs) |
| `elevenlabs/voz_david_telemovel_10min.m4a` | Gravação no telemóvel (16/11/2026): a história da Carretos desde 1998 | 10,3 min (8,5 min ≥0,80); semelhança 0,84 com o YouTube | Sem saturação; ruído de fundo moderado (−37 dB); outro microfone | **Complemento**: só se o clone com o YouTube não chegar |
| `dataset/*.wav` | Trechos verificados dos 45 vídeos partilhados | 17,5 min | Microfones e sítios variados | Reserva e referência de semelhança |
| YouTube "POLÉMICA!! Como ganhar +€'s…" | Drive | 14,5 min | Por confirmar | Reserva |
| YouTube "Pacotes de Revisão Carreto's" | Drive | 19,7 min (tem convidados e música) | Misturado | Reserva (pior) |

## ⛔ Regra sobre o CONTEÚDO das gravações
- As gravações servem **apenas para a voz**: timbre, ritmo, entoação e forma de falar do David.
- O que é dito nelas (datas, história, acontecimentos) **não é verdade confirmada** e **não pode ser usado**:
  não extrair factos, não acrescentar a `config/factos.yaml`, não usar em guiões nem legendas.
- Factos sobre o David só vêm de `config/factos.yaml`, confirmados por ele.

## ⛔ Regra sobre o USO dos áudios e vídeos de voz (pedido do David, 16/11/2026)
Aplica-se aos vídeos do YouTube (2020/2021, com datas desatualizadas) e à gravação do telemóvel:
- **Não usar** o áudio nem a voz destes ficheiros para criar vídeos, cortes, narrações ou vozes
  **sem autorização explícita do David**.
- É permitido **propor** um uso ("este trecho podia dar um vídeo sobre X"); só se avança depois de ele aprovar.
- O uso para treinar o clone profissional na ElevenLabs também precisa de aprovação dele, e o David
  faz esse passo por si.
- **Autorizado (16/11/2026):** `voz_david_youtube_35min.m4a` pode ser usado **só para treinar o timbre**
  do clone na ElevenLabs (o clone não reproduz o conteúdo do vídeo).
- **A mesma regra aplica-se aos 45 vídeos curtos** partilhados (`videos_david_partilhados.csv`): não se
  usam em novos conteúdos sem perguntar primeiro.

Testes gratuitos (Chatterbox e Piper com conversão): o timbre não ficou parecido e os L e os R saíram fracos,
por isso estão abandonados. Solução escolhida: o clone profissional da ElevenLabs.

## Vozes no Studio (decisão do David, 30/11/2026)
- A voz do David **não é a única**: há a dele (clone na ElevenLabs, `david_elevenlabs`), outras vozes da ElevenLabs
  (⚙ «Outras vozes da ElevenLabs»: `Nome = Voice ID; …`) e a voz genérica gratuita.
- Cada conta tem a sua voz para os vídeos gerados por IA (Contas → «🎙 Voz dos vídeos gerados por IA»); no editor
  («🎙 Locução») escolhe-se a voz de cada locução (por omissão a da conta).
- **A voz do David ainda NÃO está aprovada (30/11/2026):** o clone não ficou como ele pretende. Nenhuma voz da
  ElevenLabs entra nos vídeos (gerados por IA ou no editor) sem o David a testar e aprovar em **Contas → 🎙 Vozes**
  (afinação: modelo, estabilidade, semelhança, estilo e velocidade; testes guardados para comparar). Até lá os vídeos
  usam a voz genérica. A aprovação pode ser retirada.
- **Afinação aprovada fixa (01/12/2026):** ao aprovar, guarda-se a afinação do teste aprovado (modelo, estabilidade,
  semelhança, estilo, velocidade); os vídeos usam SEMPRE essa. Gerar testes novos não a muda. Para mudar a voz dos
  vídeos: gerar um teste e carregar em «✓ Aprovar para os vídeos» nesse teste. Testes podem ser apagados (um a um ou
  todos os não aprovados); o aprovado não. Estado migrado: «David Carreto (ElevenLabs)» aprovada a 01/12/2026 00:43 com
  o teste das 00:41 (Multilingual v2 · estab. 0.5 · semelh. 0.75 · estilo 0.05 · vel. 1.1); os outros testes dessa voz
  foram apagados uma vez, a pedido do David.

## Vídeos base para o «Eu a falar» (autorização do David, 03/12/2026)
- **Autorizados** como vídeos base (só a IMAGEM; o som é retirado e a voz vem da ElevenLabs): os 2 vídeos verticais
  1080×1920 do David a falar para a câmara no carro (21 s e 43 s, os do treino na HeyGen).
- **Não usar** o vídeo de 2020 do YouTube (aparência antiga e logótipos na camisola).
- Outros vídeos só entram como vídeos base se o próprio David os carregar/escolher e aprovar os segmentos.
