"""Editor de vídeo e imagem dentro do Studio (prova de conceito).

O Studio fala com o editor através deste ADAPTADOR: aqui ficam o motor ativo (IMG.LY CE.SDK por omissão; no futuro
OpenCut ou Twick), quem pode usar o editor e como se grava o resultado. Do lado do navegador, cada motor tem um
ficheiro em web/static/editor/<motor>.js com a mesma interface (window.EditorAdapter). Trocar de motor = novo ficheiro
JS + uma entrada em ENGINES, sem mexer no resto do Studio.

Regras: o editor NUNCA publica. Ao guardar, o ficheiro editado fica como NOVA VERSÃO (o original continua guardado e
no histórico) e a publicação volta a «Para aprovar».
"""
from __future__ import annotations

import json
import os
import shutil
from datetime import datetime
from pathlib import Path

ENGINES = {
    "imgly": {"name": "IMG.LY CreativeEditor SDK", "script": "/static/editor/imgly.js",
              "default_version": "1.84.0"},
}
VIDEO_EXT = (".mp4", ".mov", ".webm", ".m4v")
FORMATS = [("9:16", 1080, 1920, "Reels · TikTok · Shorts"), ("1:1", 1080, 1080, "Quadrado"),
           ("4:5", 1080, 1350, "Feed Instagram/Facebook"), ("16:9", 1920, 1080, "YouTube")]


def engine() -> str:
    e = os.environ.get("EDITOR_MOTOR", "imgly").strip().lower()
    return e if e in ENGINES else "imgly"


def mode() -> str:
    """nao = desligado · admin = só quem tem acesso total (por omissão, fase de teste) · todos = segue as permissões
    «Criar» de cada conta (grupos)."""
    m = os.environ.get("EDITOR_ATIVO", "admin").strip().lower()
    return {"não": "nao", "sim": "todos"}.get(m, m) if m in ("nao", "não", "admin", "todos", "sim") else "admin"


def allowed(user, account_id: str) -> bool:
    if not user:
        return False
    m = mode()
    if m == "nao":
        return False
    if m == "admin":
        return bool(user.is_admin)
    return bool(user.is_admin or user.can_create(account_id))


def client_config() -> dict:
    """O que o navegador recebe. A licença da IMG.LY é uma chave de cliente (vai para o navegador, como exige o SDK);
    as chaves da IA (ElevenLabs) NUNCA saem do servidor."""
    e = engine()
    lic = os.environ.get("IMGLY_LICENSE", "").strip()
    return {"engine": e, "script": ENGINES[e]["script"],
            "version": os.environ.get("IMGLY_VERSION", "").strip() or ENGINES[e]["default_version"],
            "license": lic, "evaluation": not lic,
            "formats": [{"id": f, "w": w, "h": h, "label": lbl} for f, w, h, lbl in FORMATS]}


def editor_dir(*parts) -> Path:
    from ..config import DATA_DIR
    p = DATA_DIR.joinpath("editor", *parts)
    p.mkdir(parents=True, exist_ok=True)
    return p


def save_version(conn, post_id: int, orig_media_id: int, src_file: Path, user_id: int | None,
                 filename: str = "") -> tuple[int, int, bool]:
    """Grava o ficheiro exportado como NOVA VERSÃO da media da publicação. Devolve (id da publicação, id da media
    nova, criou_publicação_nova). Publicação ainda por publicar: troca a media (o original fica no histórico e pode
    ser reposto) e volta a «Para aprovar». Já publicada: cria uma publicação nova «Para aprovar» com a versão editada."""
    from ..db import add_media, add_post, get_post, update_post
    row = get_post(conn, post_id)
    if not row:
        raise ValueError("Essa publicação já não existe.")
    ext = Path(filename or src_file.name).suffix.lower() or ".mp4"
    kind = "video" if ext in VIDEO_EXT else "image"
    dest = editor_dir(str(post_id)) / f"{datetime.now():%Y%m%d_%H%M%S}_editado{ext}"
    shutil.move(str(src_file), dest)
    new_mid = add_media(conn, kind, str(dest), source_id=orig_media_id,
                        meta={"editor": engine(), "from_media": orig_media_id, "by": user_id})
    ids = json.loads(row["media_ids"] or "[]")
    ids = [new_mid if i == orig_media_id else i for i in ids] if orig_media_id in ids else [new_mid, *ids]
    if row["status"] in ("published", "assist_sent", "tiktok_draft"):
        pid = add_post(conn, account_id=row["account_id"], format=row["format"], pillar=row["pillar"],
                       title=((row["title"] or "") + " (editado)").strip(), hook=row["hook"], caption=row["caption"],
                       script=row["script"], hashtags=row["hashtags"] or "[]", media_ids=ids,
                       cover_id=row["cover_id"], status="draft")
        return pid, new_mid, True
    update_post(conn, post_id, _by=user_id, media_ids=ids, status="draft", error=None,
                _note=f"nova versão feita no editor (a anterior, media #{orig_media_id}, fica no histórico)")
    return post_id, new_mid, False
