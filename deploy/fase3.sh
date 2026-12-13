#!/usr/bin/env bash
# Fase 3 + 4 («Criar com IA» com o agente e o agente do «Publicar») no servidor, SEM juntar ao ramo principal.
# A consola da Hetzner não aceita Shift: os comandos só usam minúsculas, números, espaços, / - . e ;
#
# ATIVAR (como root, na consola da Hetzner; uma linha):
#   cd /opt/carretos; sudo -u carretos git fetch -q origin claude/fase3-agente; sudo -u carretos git worktree remove -f /tmp/f3; sudo -u carretos git worktree add -f /tmp/f3 origin/claude/fase3-agente; bash /tmp/f3/deploy/fase3.sh ativar
#   → cópia da base de dados, muda para o ramo da Fase 3, reinicia e confirma
# VOLTAR ATRÁS (o ramo da Fase 3 já tem este ficheiro em /opt/carretos/deploy):
#   bash /opt/carretos/deploy/fase3.sh voltar
#   → cópia da base de dados, volta ao ramo principal (a versão anterior), reinicia e confirma
#     (as colunas novas jobs.stage e chat.contexto ficam na base de dados; a versão anterior ignora-as)
# PRINCIPAL (depois de a Fase 3 estar junta ao ramo principal; uma linha):
#   cd /opt/carretos; sudo -u carretos git fetch -q origin claude/social-media-management-system-goj30w; sudo -u carretos git worktree remove -f /tmp/f3; sudo -u carretos git worktree add -f /tmp/f3 origin/claude/social-media-management-system-goj30w; bash /tmp/f3/deploy/fase3.sh principal
#   → cópia da base de dados, põe o servidor no ramo principal, reinicia e confirma (/criar tem de dar 303)
# ESTADO:
#   bash /opt/carretos/deploy/fase3.sh estado
# (Voltar também se faz no dashboard: ⚙ → «Atualizar o Carretos Studio» repõe o ramo principal.)
set -euo pipefail

APP=/opt/carretos
APP_USER=carretos
PRINCIPAL="claude/social-media-management-system-goj30w"
FASE3="claude/fase3-agente"

main() {
if [ "$(id -u)" != "0" ]; then
  echo "Correr como root (na consola da Hetzner)."; exit 1
fi
run() { sudo -u "$APP_USER" -H bash -c "cd $APP && $*"; }

check() {
  sleep 6
  code=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/login || true)
  pub=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/criar || true)
  echo "Ramo: $(run 'git rev-parse --abbrev-ref HEAD') · versão $(run 'git rev-parse --short HEAD')"
  echo "Login: $code · /criar: $pub (303 = pede login, está certo)"
  if [ "$code" = "200" ] && [ "$pub" = "303" ]; then
    echo "RESULTADO: OK, o Studio arrancou"
  else
    echo "RESULTADO: FALHOU, o Studio não respondeu. Últimas linhas do registo:"
    journalctl -u carretos-web -n 30 --no-pager || true
  fi
}

restart() {
  systemctl restart carretos-agendador
  systemctl restart carretos-web
}

stash_local() {
  if ! run "git diff --quiet && git diff --cached --quiet"; then
    echo "Alterações locais no servidor guardadas com git stash (não se perdem)."
    run "git stash push --quiet -m alteracoes-locais-\$(date +%Y%m%d-%H%M%S)"
  fi
}

case "${1:-estado}" in
  ativar)
    echo "==> 1/4 Versão atual: $(run 'git rev-parse --short HEAD') (guardada em data/VERSAO_ANTES_FASE3.txt)"
    run "git rev-parse --short HEAD > data/VERSAO_ANTES_FASE3.txt"
    echo "==> 2/4 Cópia de segurança da base de dados"
    run ".venv/bin/carretos backup antes-fase3"
    echo "==> 3/4 Ramo da Fase 3"
    stash_local
    run "git fetch --quiet origin $FASE3:refs/remotes/origin/$FASE3"
    run "git checkout --quiet -B $FASE3 origin/$FASE3"
    run ".venv/bin/pip install --quiet -e ."
    echo "==> 4/4 Reiniciar e confirmar"
    restart
    check
    echo "Para voltar atrás: bash /opt/carretos/deploy/fase3.sh voltar"
    ;;
  voltar)
    echo "==> 1/3 Cópia de segurança da base de dados"
    run ".venv/bin/carretos backup antes-voltar-fase3"
    echo "==> 2/3 Voltar ao ramo principal"
    stash_local
    run "git fetch --quiet origin $PRINCIPAL"
    run "git checkout --quiet $PRINCIPAL"
    run "git pull --ff-only --quiet origin $PRINCIPAL"
    run ".venv/bin/pip install --quiet -e ."
    run "git worktree remove -f /tmp/f3 2>/dev/null; git worktree prune" || true
    echo "==> 3/3 Reiniciar e confirmar"
    restart
    check
    ;;
  principal)
    echo "==> 1/4 Versão atual: $(run 'git rev-parse --abbrev-ref HEAD') · $(run 'git rev-parse --short HEAD')"
    echo "==> 2/4 Cópia de segurança da base de dados"
    run ".venv/bin/carretos backup antes-juntar-fase3"
    echo "==> 3/4 Ramo principal"
    stash_local
    run "git fetch --quiet origin $PRINCIPAL"
    run "git checkout --quiet $PRINCIPAL"
    run "git pull --ff-only --quiet origin $PRINCIPAL"
    run ".venv/bin/pip install --quiet -e ."
    run "git worktree remove -f /tmp/f3 2>/dev/null; git worktree prune" || true
    echo "==> 4/4 Reiniciar e confirmar"
    restart
    check
    ;;
  estado)
    check
    ;;
  *)
    echo "Uso: bash deploy/fase3.sh ativar | voltar | principal | estado"; exit 1
    ;;
esac
}
main "$@"
exit
