"""YouTube (canal da Carretos Group): Shorts e vídeos longos pela YouTube Data API v3 (envio "resumable").

- Short: vídeo vertical (9:16) até 3 minutos (o YouTube decide sozinho; o título leva #Shorts para ajudar).
- Vídeo longo: horizontal ou com mais de 3 minutos.
- Até a Google auditar a app, os vídeos enviados pela API ficam PRIVADOS (regra da Google): o Studio envia-os como
  privados e avisa no Telegram com o link do YouTube Studio para os tornar públicos com 1 toque.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from .. import http as _http
from .base import PublishRequest, PublishResult, Publisher, PublishStepError

CATEGORY_AUTOS = "2"          # «Autos & Vehicles»


def _title(req: PublishRequest, short: bool) -> str:
    base = (req.title or "").strip() or next((ln.strip() for ln in (req.caption or "").splitlines() if ln.strip()), "")
    base = re.sub(r"\s+#\S+", "", base).strip() or "Carretos Group"
    tag = " #Shorts" if short and "#shorts" not in base.lower() else ""
    return (base[: 100 - len(tag)].rstrip() + tag)[:100]


def _is_short(path: str) -> bool:
    """Vertical e até 3 minutos (lê com ffprobe; se não der, segue o formato do post)."""
    import subprocess
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "stream=width,height:format=duration", "-of", "json", path],
                             capture_output=True, text=True, timeout=30).stdout
        d = json.loads(out or "{}")
        st = (d.get("streams") or [{}])[0]
        dur = float((d.get("format") or {}).get("duration") or 0)
        return int(st.get("height", 0)) >= int(st.get("width", 1)) and 0 < dur <= 180
    except Exception:  # noqa: BLE001
        return False


class YouTubePublisher(Publisher):
    def publish(self, req: PublishRequest) -> PublishResult:
        from ..youtube_connect import UPLOAD, headers, public_uploads
        acc = req.account
        videos = [m for m in req.media if Path(m).suffix.lower() in (".mp4", ".mov", ".m4v", ".webm")]
        if not videos:
            raise PublishStepError("preparar", RuntimeError("o YouTube só aceita vídeo (este post não tem vídeo)"))
        path = videos[0]
        short = req.format == "reel" or _is_short(path)
        privacy = ("private" if req.private else "unlisted" if req.unlisted
                   else "public" if public_uploads() else "private")
        meta = {"snippet": {"title": _title(req, short), "description": (req.caption or "")[:4900],
                            "categoryId": CATEGORY_AUTOS, "defaultLanguage": "pt-PT", "defaultAudioLanguage": "pt-PT",
                            "tags": [t.lstrip("#") for t in re.findall(r"#\w+", req.caption or "")][:15]},
                "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False, "embeddable": True}}
        if req.ai_generated:                 # etiqueta oficial do YouTube: «conteúdo alterado ou sintético»
            meta["status"]["containsSyntheticMedia"] = True
        size = os.path.getsize(path)
        try:
            init = _http.request("POST", UPLOAD, params={"uploadType": "resumable", "part": "snippet,status"},
                           headers={**headers(acc), "Content-Type": "application/json; charset=UTF-8",
                                    "X-Upload-Content-Type": "video/*", "X-Upload-Content-Length": str(size)},
                           data=json.dumps(meta))
            location = init.headers.get("Location") or init.headers.get("location")
            if not location:
                raise RuntimeError("o YouTube não devolveu o endereço de envio")
        except Exception as exc:  # noqa: BLE001
            raise PublishStepError("iniciar o envio", exc) from exc
        try:
            with open(path, "rb") as fh:
                done = _http.request("PUT", location, headers={**headers(acc), "Content-Type": "video/*",
                                                         "Content-Length": str(size)}, data=fh, timeout=1800,
                               retries=1).json()
        except Exception as exc:  # noqa: BLE001
            raise PublishStepError("enviar o vídeo", exc) from exc
        vid = done.get("id") or ""
        if not vid:
            raise PublishStepError("confirmar", RuntimeError(f"resposta sem id: {str(done)[:300]}"))
        url = f"https://youtube.com/shorts/{vid}" if short else f"https://youtu.be/{vid}"
        if privacy == "private" and not req.private and not req.unlisted:
            _notify_private(acc, vid, short, meta["snippet"]["title"])
        return PublishResult(remote_id=vid, url=url,
                             note=("Short" if short else "Vídeo") + (" enviado como PRIVADO (falta a auditoria da "
                                                                    "Google): torne-o público no YouTube Studio"
                                                                    if privacy == "private" else " publicado"))


def _notify_private(acc, vid: str, short: bool, title: str) -> None:
    from .. import notify
    import html
    try:
        notify.send(f"▶️ <b>Falta tornar público</b> · <b>{html.escape(acc.name.split('(')[0].strip())}</b> · <b>YouTube</b>\n"
                    f"<b>{'Short' if short else 'Vídeo'} enviado como privado</b>\n«{html.escape(title)}»\n"
                    "Até a Google auditar a app, os vídeos enviados pelo Studio ficam privados. Abra o YouTube Studio → "
                    "Visibilidade → Público.",
                    buttons=[("▶️ Abrir no YouTube Studio", f"https://studio.youtube.com/video/{vid}/edit")], html=True)
    except Exception:  # noqa: BLE001
        pass
