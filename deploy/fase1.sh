#!/usr/bin/env bash
# Fase 1 (espaço da equipa) no servidor, SEM juntar ao ramo principal.
# Uso (como root, na consola da Hetzner):
#   bash /tmp/f1.sh ativar   → cópia da base de dados, muda para o ramo da Fase 1, reinicia e confirma
#   bash /tmp/f1.sh voltar   → volta ao ramo principal (a versão anterior), reinicia e confirma
#   bash /tmp/f1.sh estado   → só confirma se o Studio responde e em que versão está
# (Voltar também se faz no dashboard: ⚙ → «Atualizar o Carretos Studio» repõe o ramo principal.)
set -euo pipefail

APP=/opt/carretos
APP_USER=carretos
PRINCIPAL="claude/social-media-management-system-goj30w"
FASE1="claude/fase1-espaco-equipa"

main() {
if [ "$(id -u)" != "0" ]; then
  echo "Correr como root (na consola da Hetzner)."; exit 1
fi
run() { sudo -u "$APP_USER" -H bash -c "cd $APP && $*"; }

check() {
  sleep 6
  code=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/login || true)
  pub=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8000/publicar || true)
  echo "Ramo: $(run 'git rev-parse --abbrev-ref HEAD') · versão $(run 'git rev-parse --short HEAD')"
  echo "Login: $code · /publicar: $pub (303 = pede login, está certo)"
  if [ "$code" = "200" ]; then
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
    echo "==> 1/4 Versão atual: $(run 'git rev-parse --short HEAD') (guardada em data/VERSAO_ANTES_FASE1.txt)"
    run "git rev-parse --short HEAD > data/VERSAO_ANTES_FASE1.txt"
    echo "==> 2/4 Cópia de segurança da base de dados"
    run ".venv/bin/carretos backup antes-fase1"
    echo "==> 3/4 Ramo da Fase 1"
    stash_local
    run "git fetch --quiet origin $FASE1:refs/remotes/origin/$FASE1"
    run "git checkout --quiet -B $FASE1 origin/$FASE1"
    run ".venv/bin/pip install --quiet -e ."
    echo "==> 4/4 Reiniciar e confirmar"
    restart
    check
    ;;
  voltar)
    echo "==> Voltar ao ramo principal"
    stash_local
    run "git fetch --quiet origin $PRINCIPAL"
    run "git checkout --quiet $PRINCIPAL"
    run "git pull --ff-only --quiet origin $PRINCIPAL"
    run ".venv/bin/pip install --quiet -e ."
    restart
    check
    ;;
  estado)
    check
    ;;
  *)
    echo "Uso: bash /tmp/f1.sh ativar | voltar | estado"; exit 1
    ;;
esac
}
main "$@"
exit
