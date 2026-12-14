"""Apagar publicações DE VEZ (decisão do David: sem volta; «Rejeitar» continua a existir e guarda a publicação).

Regras:
- antes de apagar, cópia de segurança da base de dados («antes-apagar-publicacoes»);
- só se apagam publicações que NUNCA saíram numa rede (estados em APAGAVEIS e sem estatísticas de uma rede);
- apaga a publicação e o que é só dela: ficheiros de vídeo/imagem/capa, histórico de alterações, avisos e tarefas;
- nunca apaga ficheiros usados por outra publicação (ou por outro registo de media, ou pelo «Publicar» da equipa)
  nem nada da pasta do rosto (fotos de «O meu rosto», vídeos base).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import config
from .config import ROOT

APAGAVEIS = {
    "idea": "Ideia", "draft": "Para aprovar", "approved": "Aprovado", "failed": "Falhou", "rejected": "Rejeitado",
    "assist_sent": "Enviado p/ telemóvel", "tiktok_draft": "Rascunho do TikTok", "withdrawn": "Retirada",
}
NOMES = {"published": "Publicado", "publishing": "A publicar"}


def parse_ids(text: str) -> list[int]:
    """«89,90,91,97-120» → [89, 90, 91, 97, …, 120] (sem repetidos, por ordem). Erro claro se algo não for número."""
    out: list[int] = []
    for part in re.split(r"[,\s;]+", (text or "").strip()):
        if not part:
            continue
        m = re.fullmatch(r"#?(\d+)(?:-#?(\d+))?", part)
        if not m:
            raise ValueError(f"«{part}» não é um número nem um intervalo (ex.: 89,90,97-120)")
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if b < a:
            a, b = b, a
        if b - a > 5000:
            raise ValueError(f"intervalo grande demais: {part}")
        out += [i for i in range(a, b + 1) if i not in out]
    return out


def _media_ids(row) -> set[int]:
    try:
        ids = {int(x) for x in json.loads(row["media_ids"] or "[]") if str(x).isdigit()}
    except (ValueError, TypeError):
        ids = set()
    if row["cover_id"]:
        ids.add(int(row["cover_id"]))
    return ids


def _abs(path: str) -> Path:
    p = Path(path)
    return p if p.is_absolute() else ROOT / p


def _protected(path: Path) -> bool:
    """Pasta do rosto (fotos de «O meu rosto», vídeos base): nunca se apaga nada lá dentro."""
    try:
        path.resolve().relative_to((config.DATA_DIR / "rosto").resolve())
        return True
    except ValueError:
        return False


def why_not(conn, row) -> str | None:
    """Motivo para NÃO apagar (None = pode apagar)."""
    st = row["status"]
    if st in NOMES:
        return (f"está «{NOMES[st]}»: já saiu numa rede" if st == "published"
                else f"está «{NOMES[st]}»: está a sair numa rede neste momento")
    if st not in APAGAVEIS:
        return f"estado «{st}» não está na lista dos que se podem apagar"
    if conn.execute("SELECT 1 FROM metrics WHERE post_id=? LIMIT 1", (row["id"],)).fetchone():
        return "tem estatísticas de uma rede (foi publicada)"
    return None


def _delete_one(conn, row) -> int:
    """Apaga uma publicação (já verificada) e o que é só dela. Devolve o n.º de ficheiros apagados."""
    pid = row["id"]
    mine = _media_ids(row)
    used_elsewhere: set[int] = set()
    for r in conn.execute("SELECT media_ids, cover_id FROM posts WHERE id != ?", (pid,)):
        used_elsewhere |= _media_ids(r)
    files = 0
    for mid in sorted(mine - used_elsewhere):
        m = conn.execute("SELECT id, path FROM media WHERE id=?", (mid,)).fetchone()
        if not m:
            continue
        conn.execute("DELETE FROM media WHERE id=?", (mid,))
        path = m["path"] or ""
        if not path:
            continue
        shared = conn.execute("SELECT 1 FROM media WHERE path=? LIMIT 1", (path,)).fetchone() or \
            conn.execute("SELECT 1 FROM lotes WHERE data LIKE ? LIMIT 1", (f"%{Path(path).name}%",)).fetchone()
        f = _abs(path)
        if shared or _protected(f) or not f.is_file():
            continue
        try:
            f.unlink()
            files += 1
        except OSError:
            pass
    conn.execute("DELETE FROM post_history WHERE post_id=?", (pid,))
    conn.execute("DELETE FROM tg_avisos WHERE post_id=?", (pid,))
    conn.execute("DELETE FROM jobs WHERE post_id=?", (pid,))
    conn.execute("DELETE FROM posts WHERE id=?", (pid,))
    return files


def delete_posts(ids: list[int], allowed=None, backup: bool = True) -> dict:
    """Apaga de vez as publicações `ids` que cumprem as regras. `allowed(row) -> str|None` restringe mais
    (ex.: o que a pessoa vê). Devolve {"apagadas": [...], "nao": [(id, motivo)], "ficheiros": n, "copia": path}."""
    from .db import backup as db_backup, connect
    res = {"apagadas": [], "nao": [], "ficheiros": 0, "copia": None}
    with connect() as conn:
        rows = {r["id"]: r for r in conn.execute(
            f"SELECT * FROM posts WHERE id IN ({','.join('?' * len(ids))})", ids)} if ids else {}
        ok = []
        for pid in ids:
            row = rows.get(pid)
            reason = "não existe" if row is None else (allowed(row) if allowed else None) or why_not(conn, row)
            (res["nao"].append((pid, reason)) if reason else ok.append(row))
    if not ok:
        return res
    if backup:
        res["copia"] = str(db_backup("antes-apagar-publicacoes") or "")
    with connect() as conn:
        for row in ok:
            row = conn.execute("SELECT * FROM posts WHERE id=?", (row["id"],)).fetchone()
            reason = "não existe" if row is None else why_not(conn, row)   # pode ter mudado entretanto
            if reason:
                res["nao"].append((row["id"] if row else 0, reason))
                continue
            res["ficheiros"] += _delete_one(conn, row)
            res["apagadas"].append(row["id"])
    return res


def summary(res: dict) -> str:
    lines = [f"Apagadas de vez ({len(res['apagadas'])}): " + (", ".join(f"#{i}" for i in res["apagadas"]) or "nenhuma")]
    if res["apagadas"]:
        lines.append(f"Ficheiros apagados: {res['ficheiros']}")
    lines.append(f"Não apagadas ({len(res['nao'])}): " + ("nenhuma" if not res["nao"] else ""))
    lines += [f"  #{i}: {motivo}" for i, motivo in res["nao"]]
    if res.get("copia"):
        lines.append(f"Cópia de segurança da base de dados: {res['copia']}")
    return "\n".join(lines)
