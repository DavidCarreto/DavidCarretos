# Métricas na Visão (02/12/2026)

Recolha de 6 em 6 horas (agendador → `analytics.analyzer.sync`) e botão «Atualizar agora» por conta na Visão
(«Comparação entre redes»). A última recolha de cada conta fica em `data/metricas_estado.json`; contas sem métricas
mostram o motivo.

| Rede | Conector | O que precisa |
|---|---|---|
| Instagram | `fetch_instagram` | já a funcionar |
| YouTube | `fetch_youtube` | já a funcionar |
| LinkedIn (empresa) | `fetch_linkedin` | já a funcionar |
| **Páginas de Facebook** | `fetch_facebook_page` | token de Página com `pages_read_engagement` e `read_insights`. Alcance = `post_total_media_view_unique` (só a linha «lifetime»), visualizações = `post_media_view`; vídeos/reels: `blue_reels_play_count` em `video_insights`. As de impressões dão «(#100) not a valid insights metric» (diagnóstico de 02/12/2026, v24/v27) e não se pedem. Sem alcance: «n/d (Meta)». Seguidores: `followers_count` → `fan_count` → `page_follows`. |
| **TikTok** | `fetch_tiktok` (Display API v2, paginado até ~60 vídeos dos últimos 12 meses) | autorizações `user.info.stats` e `video.list` aprovadas na app do Studio em developers.tiktok.com e a conta voltar a ser ligada |

## TikTok · passos do David
1. developers.tiktok.com → Manage apps → app do Carretos Studio (a dos rascunhos).
2. Products/Scopes: acrescentar **user.info.stats**, **video.list** e **user.info.profile** (manter user.info.basic e
   video.upload; NÃO video.publish).
3. Submeter para revisão com as justificações: user.info.stats e video.list — «Mostrar ao dono da conta as métricas dos
   seus próprios vídeos num painel interno»; user.info.profile — «Confirmar, ao ligar a conta, que o @ autorizado é a
   conta pretendida (evitar ligar a conta errada quando o navegador tem outra sessão aberta)».
4. Depois de aprovado: Studio → Contas → TikTok Carretos Group → voltar a ligar.
Até à aprovação, se for preciso voltar a ligar o TikTok (rascunhos), pôr ⚙ `TIKTOK_SEM_METRICAS` = sim.

Taxa de interação (todas as redes): (gostos/reações + comentários + partilhas + guardados) ÷ alcance; sem alcance, ÷ seguidores. A tabela indica a base usada.
