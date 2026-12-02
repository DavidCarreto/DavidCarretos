#!/usr/bin/env bash
# Proteção do dashboard (02/12/2026). Correr UMA vez como root, na consola da Hetzner:
#   bash /opt/carretos/deploy/proteger_dashboard.sh
# - o systemd volta sempre a tentar arrancar os serviços, mesmo depois de várias falhas seguidas
#   (sem o limite StartLimitBurst que o deixava parado);
# - ao reiniciar, não fica mais de 20 s à espera de pedidos presos.
# Não mexe em publicações, chaves nem dados. Pode correr-se outra vez sem problema.
set -euo pipefail
for svc in carretos-web carretos-agendador; do
  mkdir -p "/etc/systemd/system/$svc.service.d"
  cat > "/etc/systemd/system/$svc.service.d/protecao.conf" <<UNIT
[Unit]
StartLimitIntervalSec=0
[Service]
Restart=always
RestartSec=3
TimeoutStopSec=20
UNIT
done
systemctl daemon-reload
echo "✔ Proteção instalada:"
systemctl show carretos-web -p Restart -p RestartUSec -p StartLimitIntervalUSec -p TimeoutStopUSec
systemctl show carretos-agendador -p Restart -p StartLimitIntervalUSec
