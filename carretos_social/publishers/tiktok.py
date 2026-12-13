"""TikTok em modo "rascunho na app TikTok" (Content Posting API, scope video.upload).

A TikTok não aprova o Direct Post para ferramentas internas que publicam nas próprias contas, por isso o
Carretos Studio NUNCA publica em público no TikTok: envia o conteúdo para os rascunhos/caixa de entrada da
app TikTok e o David revê e publica lá.

- Vídeo: POST /post/publish/inbox/video/init/ (FILE_UPLOAD por blocos; PULL_FROM_URL se TIKTOK_PULL_FROM_URL=sim
  e o domínio estiver verificado na TikTok). Este pedido não aceita legenda nem capa: a legenda pronta é enviada
  ao David (email + Telegram + dashboard, com "Copiar legenda").
- Carrossel de fotos: POST /post/publish/content/init/ com post_mode=MEDIA_UPLOAD e media_type=PHOTO (título,
  descrição e capa vão já com o rascunho; as fotos vão por PULL_FROM_URL a partir do servidor).
- Estado: /post/publish/status/fetch/ até "SEND_TO_USER_INBOX" (rascunho entregue).
- Se a TikTok recusar o rascunho (ex.: app ainda não aprovada), o erro fica completo e o post segue em modo
  assistido (vai para o telemóvel).
"""
from __future__ import annotations

import os
import time
from pathlib import Path

from ..http import ApiError, request
from .base import PublishRequest, PublishResult, Publisher, PublishStepError

API = "https://open.tiktokapis.com/v2"
CHUNK = 10 * 1024 * 1024
DRAFT_NOTE = "Enviado para os rascunhos do TikTok – falta publicar na app"
DONE = ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE")
PRIVACY = ("Confirme a privacidade antes de publicar: a TikTok abre o rascunho com «Todos podem ver esta publicação» "
           "já escolhido.")


def _yes(env: str) -> bool:
    return os.environ.get(env, "").strip().lower() in ("1", "sim", "yes", "true")


class TikTokPublisher(Publisher):
    """Envia para os rascunhos da app TikTok (nunca publica em público)."""

    def publish(self, req: PublishRequest) -> PublishResult:
        from ..tiktok_connect import ensure_fresh, wrong_account
        if wrong_account(req.account):
            raise PublishStepError("preparar", RuntimeError(
                f"{req.account.name} está ligada à conta errada do TikTok — volte a ligá-la em Contas (nada enviado)"))
        try:
            token = ensure_fresh(req.account)          # o token da TikTok dura 24 h: renova-se sozinho
            self.h = {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}
            videos = [m for m in req.media if m.lower().endswith((".mp4", ".mov"))]
            if videos:
                publish_id = self._video(Path(videos[0]))
                kind = "video"
            else:
                images = [m for m in req.media if m.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))]
                if not images:
                    raise ApiError("O TikTok só aceita um vídeo ou fotos.")
                publish_id = self._photos(images, req)
                kind = "photo"
            self._wait(publish_id)
        except Exception as exc:  # noqa: BLE001 — a TikTok recusou: segue em modo assistido
            from .assist import AssistPublisher
            res = AssistPublisher().publish(req)
            return PublishResult(remote_id=res.remote_id, status="assist_sent",
                                 note=f"A TikTok recusou o rascunho: {exc} → enviado para o telemóvel (modo assistido).")
        if kind == "video":
            sent = "; ".join(_send_caption(req))
            note = (f"{DRAFT_NOTE}. Legenda e capa a definir na app TikTok (abra a notificação da TikTok para continuar). "
                    f"{PRIVACY} {sent}")
        else:
            note = f"{DRAFT_NOTE}. Abra a notificação da TikTok para rever e publicar. {PRIVACY}"
        return PublishResult(remote_id=publish_id, status="tiktok_draft", note=note)

    # ---------------------------------------------------------------- vídeo (sem legenda nem capa)
    def _video(self, video: Path) -> str:
        if _yes("TIKTOK_PULL_FROM_URL"):
            from .media_host import public_url
            source = {"source": "PULL_FROM_URL", "video_url": public_url(video)}
            return request("POST", f"{API}/post/publish/inbox/video/init/", headers=self.h,
                           json={"source_info": source}).json()["data"]["publish_id"]
        size = video.stat().st_size
        chunk = size if size <= CHUNK else CHUNK
        count = max(1, size // chunk)
        init = request("POST", f"{API}/post/publish/inbox/video/init/", headers=self.h, json={
            "source_info": {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": chunk,
                            "total_chunk_count": count}}).json()["data"]
        data = video.read_bytes()
        for i in range(count):
            start = i * chunk
            end = size - 1 if i == count - 1 else start + chunk - 1   # o último bloco leva o resto
            request("PUT", init["upload_url"], headers={
                "Content-Type": "video/mp4", "Content-Range": f"bytes {start}-{end}/{size}",
                "Content-Length": str(end - start + 1)}, data=data[start:end + 1], timeout=900)
        return init["publish_id"]

    # ---------------------------------------------------------------- carrossel de fotos (com legenda)
    def _photos(self, images: list[str], req: PublishRequest) -> str:
        from .media_host import public_url
        urls = [public_url(p) for p in images[:35]]
        title = (req.title or req.caption.split("\n", 1)[0])[:90]
        body = {"post_info": {"title": title, "description": req.caption[:4000]},
                "source_info": {"source": "PULL_FROM_URL", "photo_cover_index": 0, "photo_images": urls},
                "post_mode": "MEDIA_UPLOAD", "media_type": "PHOTO"}
        return request("POST", f"{API}/post/publish/content/init/", headers=self.h, json=body).json()["data"]["publish_id"]

    def _wait(self, publish_id: str, timeout: int = 600) -> dict:
        """Espera pelo estado final da TikTok (só então é "enviado"). Devolve o último estado."""
        start, seen = time.time(), []
        while time.time() - start < timeout:
            st = request("POST", f"{API}/post/publish/status/fetch/", headers=self.h,
                         json={"publish_id": publish_id}).json().get("data", {})
            status = st.get("status") or "?"
            if not seen or seen[-1] != status:
                seen.append(status)
            if status in DONE:
                return {**st, "publish_id": publish_id, "trace": seen}
            if status == "FAILED":
                raise ApiError(f"TikTok recusou (publish_id {publish_id}, estados: {' → '.join(seen)}): "
                               f"{st.get('fail_reason') or st}")
            time.sleep(5)
        raise ApiError(f"A TikTok não confirmou em 10 minutos (publish_id {publish_id}, estados: {' → '.join(seen)}).")


def _send_caption(req: PublishRequest, test: bool = False) -> list[str]:
    """O rascunho de vídeo não leva legenda: envia-a pronta ao David (email e Telegram).
    Devolve o resultado de cada envio ("✔ Email da legenda enviado para …" ou o erro completo)."""
    from .. import notify
    text = (f"Legenda para o TikTok ({req.account.name} · @{req.account.handle}).\n"
            "O vídeo já está nos rascunhos da app TikTok: abra a notificação da TikTok, cole esta legenda, "
            f"escolha a capa e publique.\n{PRIVACY}\n"
            + ("⚠ Conteúdo gerado com IA: em «Mais opções», ative «Conteúdo gerado por IA» antes de publicar.\n"
               if req.ai_generated else "") + f"\n{req.caption}")
    from ..routine import dashboard_url
    text_tg = text + f"\n\nDepois marque \"Já publiquei\" em {dashboard_url('/manual')}"
    out = []
    if getattr(req, "notify_user", None) is not None:
        # espaço da equipa: a legenda vai para o Telegram de quem publicou (não para o email do David), à hora
        # escolhida (é o lembrete para terminar na app)
        import html as _html
        from ..equipa import tell
        where = tell(req.notify_user,
                     f"♪ <b>Hora de terminar no TikTok</b> · {_html.escape(req.account.name)}\nO vídeo já está nos "
                     f"rascunhos da app TikTok: abra a notificação da TikTok, cole esta legenda e publique.\n"
                     f"<pre>{_html.escape(req.caption[:3000])}</pre>",
                     f"Hora de terminar no TikTok · {req.account.name}", text)
        return [f"✔ Legenda enviada a quem publicou ({where})"]
    try:
        from ..web import mailer
        to = os.environ.get("TIKTOK_CAPTION_EMAIL") or _admin_emails()
        if not to:
            out.append("✘ Email da legenda: não há email definido (⚙ Configurar → TikTok · email para as legendas)")
        elif not mailer.configured():
            out.append("✘ Email da legenda: o envio de email (SMTP) não está configurado em ⚙ Configurar")
        else:
            mailer.send(to, f"Legenda TikTok – @{req.account.handle}" + (" – [TESTE]" if test else ""), text)
            out.append(f"✔ Email da legenda enviado para {to}")
    except Exception as exc:  # noqa: BLE001
        out.append(f"✘ Email da legenda: {type(exc).__name__}: {exc}")
    try:
        if notify.enabled():
            notify.send(text_tg)                   # o notify já põe "📣 Carretos Studio · "
            out.append("✔ Legenda enviada pelo Telegram")
    except Exception as exc:  # noqa: BLE001
        out.append(f"✘ Telegram: {exc}")
    return out


def _admin_emails() -> str:
    from ..db import connect
    with connect() as conn:
        rows = conn.execute("SELECT email FROM users WHERE is_admin=1 AND active=1 AND email IS NOT NULL").fetchall()
    return ",".join(r["email"] for r in rows if r["email"])
