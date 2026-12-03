"""Vídeo com o rosto do David (fal.ai) e a voz ElevenLabs da conta.

Dois modos:
  (a) narração (por omissão): imagens com o rosto → clipes Kling image-to-video SEM áudio → a voz ElevenLabs da
      conta por cima; a duração de cada cena acompanha o áudio (creator.create_video), com legendas e música.
  (b) lip-sync: imagem de frente → áudio na ElevenLabs → modelo de avatar com áudio de entrada (o David a falar
      para a câmara), clipes até 15 s, com legendas e música baixa.

Regras: NUNCA o áudio gerado pelos modelos de vídeo (generate_audio=false e, por segurança, o som dos clipes é
retirado com o ffmpeg); nada de velocidade nem condução perigosa; tudo como rascunho; custo estimado antes e
custo registado depois.
"""
from __future__ import annotations

import math
import os
import subprocess
from datetime import datetime
from pathlib import Path

from . import fal, rosto

KLING_V3 = "fal-ai/kling-video/v3/pro/image-to-video"
KLING_FALLBACK = "fal-ai/kling-video/v2.5-turbo/pro/image-to-video"
LIPSYNC = "fal-ai/kling-video/ai-avatar/v2/pro"
# USD por segundo (preços de tabela do fal.ai sem áudio; estimativas — o custo registado usa os segundos pedidos)
PER_SECOND = {KLING_V3: 0.112, KLING_FALLBACK: 0.07, LIPSYNC: 0.115,
              "fal-ai/kling-video/ai-avatar/v2/standard": 0.0562}
NEGATIVE = ("speeding, fast driving, racing, drifting, motion blur from speed, reckless driving, other people, crowd, "
            "celebrity, logos, brand badges, text, watermark, distorted face, extra fingers, low quality")
MAX_LIPSYNC = 15
TRIGGER_DESC = "The man"
LIPSYNC_FRAMINGS = ("americano", "meio", "rosto")      # corpo inteiro: a boca fica pequena e o lip-sync nota-se menos
MOTION = {"corpo": "full body visible from head to toe, natural walking and gestures",
          "americano": "visible from the knees up, natural gestures",
          "meio": "visible from the waist up, natural hand gestures",
          "rosto": "head and shoulders, subtle natural head movement"}
WORDS_PER_SECOND = 2.6 * 1.1          # ~2,6 palavras/s à velocidade 1,1 aprovada da voz do David


class VideoGenError(RuntimeError):
    pass


def video_model() -> str:
    return os.environ.get("FAL_MODELO_VIDEO", KLING_V3)


def lipsync_model() -> str:
    return os.environ.get("FAL_MODELO_LIPSYNC", LIPSYNC)


def _flexible(model: str) -> bool:
    """Kling 3.0+ aceita 3–15 s; as versões anteriores só 5 ou 10 s."""
    return any(v in model for v in ("/v3/", "/v4/", "/o3/", "/o4/"))


def clip_seconds(model: str, wanted: float) -> int:
    if _flexible(model):
        return int(min(15, max(3, math.ceil(wanted))))
    return 5 if wanted <= 5.5 else 10


def clip_cost(model: str, seconds: int) -> float:
    return round(PER_SECOND.get(model, 0.112) * seconds, 4)


def strip_audio(src: Path, dest: Path) -> Path:
    """Tira qualquer faixa de som do clipe (garantia: nunca usar o áudio do modelo de vídeo)."""
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-an", "-c:v", "copy", str(dest)], check=True)
    return dest


def clip(image_url: str, prompt: str, seconds: float, out: Path, *, session=None, download=None,
         ref: str = "") -> tuple[Path, float, str]:
    """Clipe image-to-video sem áudio. Devolve (ficheiro, custo, modelo)."""
    rosto.check_request(prompt)
    model = video_model()
    secs = clip_seconds(model, seconds)
    est = clip_cost(model, secs)
    fal.check_budget(est)
    payload = {"prompt": f"{prompt.strip().rstrip('.')}. Calm, natural movement, realistic, stable camera.",
               "image_url": image_url, "start_image_url": image_url, "duration": str(secs),
               "negative_prompt": (NEGATIVE.replace("logos, brand badges", "logos other than the Mercedes-Benz star")
                                   if rosto.star_allowed() else NEGATIVE),
               "cfg_scale": 0.5, "generate_audio": False}
    try:
        res = fal.run_queue(model, payload, max_wait=1800, session=session)
    except fal.FalError as exc:
        # modelo ainda não disponível nesta conta/versão: usa o Kling anterior (5 ou 10 s)
        if model != KLING_FALLBACK and ("404" in str(exc) or "422" in str(exc) or "not found" in str(exc).lower()):
            model = KLING_FALLBACK
            secs = clip_seconds(model, seconds)
            est = clip_cost(model, secs)
            fal.check_budget(est)
            payload["duration"] = str(secs)
            res = fal.run_queue(model, payload, max_wait=1800, session=session)
        else:
            raise
    url = (res.get("video") or {}).get("url")
    if not url:
        raise VideoGenError("o fal.ai respondeu sem vídeo")
    cost = fal.record("clipe de vídeo", model, clip_cost(model, secs), estimate=est, ref=ref, note=f"{secs} s, sem áudio")
    raw = out.with_name(out.stem + "_raw.mp4")
    (download or rosto._download)(url, raw)
    strip_audio(raw, out)
    raw.unlink(missing_ok=True)
    return out, cost, model


def estimate_words(text: str) -> float:
    return len((text or "").split()) / WORDS_PER_SECOND


# ------------------------------------------------------------------ estimativas (mostradas antes de gerar)
def estimate_narration(seconds: int) -> dict:
    n = max(1, round(seconds / 5))
    model = video_model()
    per = clip_seconds(model, seconds / n)
    img = rosto.image_estimate(n, 1080, 1920)
    vid = clip_cost(model, per) * n
    return {"modo": "narração", "imagens": n, "clipes": n, "segundos_por_clipe": per, "modelo_video": model,
            "usd_imagens": round(img, 3), "usd_video": round(vid, 3), "usd_total": round(img + vid, 2)}


def estimate_lipsync(seconds: float) -> dict:
    secs = int(min(MAX_LIPSYNC, max(3, math.ceil(seconds))))
    img = rosto.image_estimate(1, 1080, 1920)
    vid = clip_cost(lipsync_model(), secs)
    return {"modo": "lip-sync", "segundos": secs, "modelo_video": lipsync_model(), "usd_imagens": round(img, 3),
            "usd_video": round(vid, 3), "usd_total": round(img + vid, 2)}


def _require_elevenlabs(acc) -> None:
    from . import voice
    if voice.narrator(acc.narrator).get("engine") != "elevenlabs":
        raise VideoGenError(f"A conta {acc.name} não tem uma voz ElevenLabs aprovada (Contas → voz dos vídeos): "
                            f"não faço vídeos com o rosto do David com outra voz.")


# ------------------------------------------------------------------ (a) narração por cima das cenas
def narration_video(acc, topic: str, seconds: int, out_dir: Path, *, storyboard: dict | None = None,
                    session=None, download=None, make_video=None, framing: str = "corpo") -> dict:
    from ..content.ai import storyboard as ai_storyboard
    from .creator import create_video
    _require_elevenlabs(acc)
    rosto.check_request(topic)
    sb = storyboard or ai_storyboard(acc, topic, seconds, "", None, None)
    est = estimate_narration(seconds)
    fal.check_budget(est["usd_total"])
    n = est["clipes"]
    scenes = sb["scenes"]
    # n clipes para o vídeo todo: cada clipe serve as cenas seguidas que lhe calham (a voz decide a duração)
    groups = [scenes[i * len(scenes) // n:(i + 1) * len(scenes) // n] or scenes[-1:] for i in range(n)]
    tmp = out_dir / f"fal_{datetime.now():%Y%m%d%H%M%S}"
    tmp.mkdir(parents=True, exist_ok=True)
    cost, steps = 0.0, []
    for gi, group in enumerate(groups):
        visual = next((s.get("fal_scene") or s.get("visual") for s in group if s.get("fal_scene") or s.get("visual")),
                      topic)
        scene_txt = (f"{visual}, in a car repair workshop" if "workshop" not in visual and "office" not in visual
                     and "stage" not in visual else visual)
        imgs, urls, c1 = rosto.generate([scene_txt], tmp, width=1088, height=1920, kind="imagem do vídeo",
                                        session=session, download=download, framing=framing)
        speech = sum(estimate_words(s.get("voiceover", "")) for s in group) + 0.4 * len(group)
        path, c2, model = clip(urls[0], f"{TRIGGER_DESC} {scene_txt}, {MOTION.get(framing, MOTION['corpo'])}",
                               max(speech, 3), tmp / f"clipe_{gi + 1}.mp4", session=session, download=download)
        cost += c1 + c2
        steps.append(f"clipe {gi + 1}: {model.split('/')[-3] if model.count('/') >= 3 else model}, cena «{scene_txt[:60]}»")
        start = 0.0
        for s in group:
            s["media_path"] = str(path)
            s["media_start"] = start            # cenas seguidas continuam o mesmo clipe
            start += estimate_words(s.get("voiceover", "")) + 0.4
    from ..config import strategy
    w, h = (1080, 1920)
    res = (make_video or create_video)(sb, out_dir, size=(w, h), handle=acc.handle, narration=True,
                                       narrator=acc.narrator, music="auto",
                                       max_seconds=strategy()["render"].get(acc.platform, {}).get("max_seconds"))
    res.update(fal_cost=round(cost, 4), fal_estimate=est, fal_steps=steps, storyboard=sb, framing=framing)
    return res


# ------------------------------------------------------------------ (b) o David a falar para a câmara (lip-sync)
def lipsync_video(acc, phrase: str, out_dir: Path, *, session=None, download=None, upload=None,
                  render_final=None, framing: str = "americano") -> dict:
    from . import voice
    from .video_editor import EditOptions, render
    _require_elevenlabs(acc)
    rosto.check_request(phrase)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    wav = out_dir / f"lipsync_{stamp}.wav"
    secs = voice.speak(phrase, wav, 1.0, acc.narrator)          # voz ElevenLabs aprovada da conta
    if secs > MAX_LIPSYNC:
        raise VideoGenError(f"A frase dá {secs:.1f} s de áudio: no lip-sync o máximo é {MAX_LIPSYNC} s. Encurta-a.")
    est = estimate_lipsync(secs)
    fal.check_budget(est["usd_total"])
    if framing not in LIPSYNC_FRAMINGS:
        framing = "americano"            # corpo inteiro não serve para falar para a câmara
    imgs, urls, c1 = rosto.generate(["facing the camera, looking straight into the lens, neutral expression, "
                                     "mouth closed, plain softly lit workshop background"],
                                    out_dir, width=1088, height=1920, kind="imagem do lip-sync", session=session,
                                    download=download, framing=framing)
    audio_url = (upload or rosto.public_url)(wav)
    model = lipsync_model()
    res = fal.run_queue(model, {"image_url": urls[0], "audio_url": audio_url,
                                "prompt": f"a man talking calmly to the camera, {MOTION[framing]}"},
                        max_wait=1800, session=session)
    url = (res.get("video") or {}).get("url")
    if not url:
        raise VideoGenError("o fal.ai respondeu sem vídeo")
    c2 = fal.record("lip-sync", model, clip_cost(model, int(math.ceil(secs))), estimate=est["usd_video"],
                    note=f"{secs:.1f} s, voz ElevenLabs")
    raw = out_dir / f"lipsync_{stamp}_raw.mp4"
    (download or rosto._download)(url, raw)
    # o som do vídeo final é o áudio ElevenLabs original (não o que o modelo devolve)
    synced = out_dir / f"lipsync_{stamp}_voz.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-i", str(wav), "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "copy", "-c:a", "aac", "-shortest", str(synced)], check=True)
    words = phrase.split()
    subs = [{"start": 0.1, "end": secs, "text": phrase,
             "words": [{"start": 0.1 + i * (secs - 0.1) / len(words), "end": 0.1 + (i + 1) * (secs - 0.1) / len(words),
                        "word": w} for i, w in enumerate(words)]}] if words else None
    final = out_dir / f"lipsync_{stamp}_1080x1920.mp4"
    (render_final or render)(synced, final, EditOptions(width=1080, height=1920, fill="crop", subtitles=subs,
                                                        music="auto", music_volume=0.08))
    return {"video": str(final), "cover_frame": str(imgs[0]), "duration": round(secs, 2),
            "fal_cost": round(c1 + c2, 4), "fal_estimate": est, "phrase": phrase, "framing": framing}
