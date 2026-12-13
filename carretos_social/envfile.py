"""Escrever chaves no .env do servidor (valores nunca mostrados) e aplicá-las já ao processo atual."""
from __future__ import annotations

import os

from .config import ROOT


def set_env(updates: dict[str, str], root=None) -> None:
    env = (root or ROOT) / ".env"
    lines = env.read_text(encoding="utf-8").splitlines() if env.exists() else []
    for key, value in updates.items():
        os.environ[key] = value
        for i, line in enumerate(lines):
            if line.split("=", 1)[0].strip() == key and not line.startswith("#"):
                lines[i] = f"{key}={value}"
                break
        else:
            lines.append(f"{key}={value}")
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")
    env.chmod(0o600)
    try:
        _SEEN[str(env)] = env.stat().st_mtime        # este processo já tem os valores novos
    except (OSError, NameError):
        pass


def reload_env(root=None) -> None:
    """Relê o .env (ex.: o agendador apanha contas ligadas no dashboard sem reiniciar)."""
    env = (root or ROOT) / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip()
            if not k:
                continue
            if v:
                os.environ[k] = v
            else:
                os.environ.pop(k, None)          # chave apagada (ex.: conta desligada)


_SEEN: dict[str, float] = {}


def refresh_if_changed(root=None) -> bool:
    """Relê o .env se mudou desde a última vez NESTE processo (o dashboard corre em vários processos: quem guarda
    no ⚙ só atualiza o seu; os outros apanham a mudança no pedido seguinte). Devolve True se releu."""
    env = (root or ROOT) / ".env"
    try:
        mtime = env.stat().st_mtime
    except OSError:
        return False
    key = str(env)
    # 1.º pedido deste processo: relê SEMPRE. Ao arrancar, outro processo (o «líder») pode ter mudado o .env depois de
    # este o ter lido (ex.: o texto da 1.ª mensagem migrado no arranque): guardar só a data deixava o valor antigo
    # em memória até ao reinício seguinte (13/12/2026: a pré-visualização e os envios mostravam o texto antigo).
    if key in _SEEN and _SEEN[key] == mtime:
        return False
    _SEEN[key] = mtime
    reload_env(root)
    return True
