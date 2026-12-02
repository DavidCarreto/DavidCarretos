# Incidente 02/12/2026: dashboard em baixo (502) das 13:22 às 18:52

## Causa
`db.get_post` lançava `SystemExit("Publicação N não existe.")` quando se pedia uma publicação que não existe (código
pensado para a linha de comando). Dentro do dashboard, um único pedido a `/post/<id>` de uma publicação inexistente
fazia sair o servidor web inteiro com «status=1/FAILURE» (última linha do registo: «Publicação 105 não existe»).
Reproduzido: um pedido a /post/99999 terminava o processo e o /login deixava de responder.
- Saídas de 28/11 09:08:20 e 09:08:27, 02/12 12:22:59 e 13:22:11: o mesmo erro (pedidos a publicações inexistentes).
  Não há tarefa periódica no dashboard nem no agendador a essas horas; a hora certa entre 12:22 e 13:22 é coincidência
  (confirmar com: `journalctl -u carretos-web | grep -B3 "não existe"`).
- Às 13:22:48, logo depois de reiniciar, ~110 pedidos simultâneos (incluindo publicações inexistentes) fizeram o
  `SystemExit` rebentar a meio dos middlewares (BaseHTTPMiddleware: «No response returned», «athrow()…», CancelledError):
  o processo ficou vivo mas sem responder, e o systemd não o reiniciou porque não morreu.
- Não houve falta de memória. O agendador continuou a trabalhar.

## Correções (versão com este ficheiro)
1. `get_post` e `config.account` lançam erros normais (`PostNotFound`, `UnknownAccount`); no dashboard dão 404 rápido.
   A linha de comando mostra a mesma mensagem curta de antes.
2. Rede de segurança: qualquer `SystemExit`/`KeyboardInterrupt` dentro de uma página passa a erro 500 nessa página.
3. Limite de pedidos em middleware ASGI simples (sem BaseHTTPMiddleware): 4 por sessão, 12 ao todo por processo,
   espera até 20 s e depois «ocupado» (503). Um pedido cancelado liberta sempre a vaga.
4. 2 processos do dashboard (`WEB_WORKERS`); só um («líder», ficheiro trancado) corre a fila de tarefas e o trabalho de
   arranque, para nada sair em dobro.
5. Painel «⧉ Copiar para outras contas» só é calculado quando se abre.
6. Vigilância no agendador (`web_watchdog.py`): /login a cada minuto; 3 falhas → reinicia o carretos-web e avisa
   «Studio em baixo — reiniciado às HH:MM»; 5 min depois ainda em baixo → aviso a pedir intervenção; aviso quando volta.
7. `deploy/proteger_dashboard.sh` (root, uma vez): systemd sem limite de reinícios (StartLimitIntervalSec=0),
   Restart=always, TimeoutStopSec=20.

## Provas (locais)
- 100 pedidos simultâneos a /post/<id> (50 existentes, 50 inexistentes) → 50×200 e 50×404 em 3,3 s; /login sempre 200;
  sem erros no registo.
- Bloqueio simulado (servidor que aceita a ligação e não responde) → a vigilância reinicia à 3.ª falha e avisa.

## Como verificar no servidor
- Workers: `ps -ef | grep -c "[c]arretos web"` dá 1 (o processo principal); os 2 workers aparecem como
  «multiprocessing.spawn … --multiprocessing-fork» (contar com `pgrep -fc multiprocessing-fork` → 2).
- Como root, os comandos git em /opt/carretos dão «dubious ownership»: usar `sudo -u carretos git -C /opt/carretos log --oneline -1`.
