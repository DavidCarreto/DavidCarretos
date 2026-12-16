# Estilo «Escuro premium» (Instagram pessoal @davidcarretos)

Pedido do David a 08/12/2026: estilo inspirado no perfil do CEO da BRABUS, sem copiar a BRABUS.

**Contas:** só `ig_davidcarreto` e `fb_davidpagina` («David Carreto Especialista Mercedes», que partilha as publicações).
Em `config/accounts.yaml`: `style: escuro_premium`. A Carretos Group, a AURON, o Carreto Clips e o Facebook pessoal
ficam como estavam. As publicações antigas, a bio e os destaques não se mexem.

## Imagem e vídeo
- Paleta: preto, cinzento escuro, prata e luz branca dirigida. Sem cores saturadas, fundos claros nem cartazes.
- Tratamento igual em fotos e vídeos (`carretos_social/style.py`; valores afináveis em `config/brand.yaml → estilos`):
  quase sem cor (saturação 0,10), contraste 1,22, exposição baixa, tom prata ligeiro e vinheta.
- Exposição automática: uma imagem clara é escurecida; uma escura é aclarada (primeiro o brilho, depois a gama) até a
  luminância média ficar entre 40 e 92 (0–255). Se o original é escuro demais para se ler a cara, o carro ou o detalhe
  (luminância < 18), é **recusada** com o motivo em «Tarefas».
- Um só tema, muito espaço negativo, **sem texto por cima**, sem molduras nem logótipos. Fotos e carrosséis em 4:5
  (1080×1350); vídeos em 9:16 sem gancho, legendas queimadas, logótipo nem intro/outro.
- Capa do reel: um fotograma do próprio vídeo, naturalmente escuro mas nítido, tratado e **sem título**.
- «Imagem com frase» e «Carrossel de frases» nestas contas: a imagem é a fotografia carregada (ou, em falta, uma da
  biblioteca/banco de imagens) e a frase vai na legenda. Sem fotografia, a tarefa explica o que falta.
- «🧑 O meu rosto»: o pedido ao modelo leva «low key, preto e prata, um só tema, sem texto, sem cores saturadas».

## Legendas
1–2 linhas, ≤150 caracteres, tom confiante, simples, premium e humano; sem venda, preços nem descontos; ≤3 hashtags
(assinatura #Continue quando fizer sentido); ≤1 emoji. Nunca inventar local, atividade ou números ([PREENCHER] fica).
Modelos: «Sem atalhos. Só precisão.» / «O problema raramente está onde parece.» / «Segunda-feira. Mangas arregaçadas.» /
«Ninguém chega longe sozinho.» / «Comecei com uma chave na mão. Hoje, com uma equipa.» / «Desde 2014. O mesmo sonho.»
A IA recebe estas regras e, nos rascunhos novos, o Studio corta o que passar (`style.fit_caption`). A etiqueta
«Conteúdo gerado com IA» mantém-se no fim. A página da publicação mostra o que não segue o estilo antes de aprovar.

## Grelha
- Os planos alternam: automóvel → retrato do David → detalhe técnico → oficina → equipa → liderança (`grelha` no guião).
- Agenda e página da publicação: pré-visualização com as **próximas 3** (contorno tracejado; a que vai sair primeiro
  fica à direita, como no perfil) por cima das **últimas 9** publicadas (miniaturas lidas do Instagram em «Atualizar
  métricas»; até lá, as publicadas pelo Studio).

## Colaboração
Numa publicação de Instagram de outra conta (ex.: Carretos Group), «Convidar @davidcarretos como colaborador» guarda o
convite (vai na publicação; o David aceita na app). Se a imagem não segue o estilo (clara, saturada, fora de 4:5 ou com
ar de cartaz), aparece o aviso. Não bloqueia nem aprova nada.

## Regra de imagem das contas pessoais (16/12/2026, decisão do David depois do teste do Muse)

- Contas: Instagram @davidcarretos, Página «David Carreto Especialista Mercedes» e TikTok pessoal.
- Base preto, branco e cinzento; letras brancas; sem dourado; sem riscas nem padrões; sem assinatura nem nome nas
  imagens; legendas muito curtas; capas limpas; carros sem estrela nem logótipos; factos só da base de conhecimento.
- A cor não é proibida: é uma exceção intencional e elegante (tom «cor» no agente e em `--tone cor`), nunca ruído e
  nunca por omissão. Tom «claro» só a pedido.
- «Imagem com frase»: a frase vai na imagem, em letra branca. «Carrossel de frases»: cada slide com a sua frase
  (por omissão; «Texto nos slides: não» deixa-os limpos). Carrosséis com o rosto: o Studio decide pelo tema
  (informativo = texto; imagem/autoridade = limpo) e o David troca no formulário ou ao agente (`texto_slides`).
- Carretos Group e AURON: mais liberdade visual, sempre premium, claro e sem logótipos indevidos nos carros.
- Código: `config.brand()` (destaque branco, sem assinatura/logótipo), `image_gen._logo`, `style.DARK_PROMPT` /
  `COLOR_PROMPT`, `style.slide_text_choice`, `style.white_text_style`.
