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
import re
import os
import subprocess
from datetime import datetime
from pathlib import Path

from . import fal, rosto

KLING_V3 = "fal-ai/kling-video/v3/pro/image-to-video"
KLING_FALLBACK = "fal-ai/kling-video/v2.5-turbo/pro/image-to-video"
LIPSYNC = "fal-ai/kling-video/ai-avatar/v2/pro"
# USD por segundo (preços de tabela do fal.ai sem áudio; estimativas — o custo registado usa os segundos pedidos)
# lip-sync vídeo-para-vídeo (falar em movimento): sync.so lipsync-2-pro (qualquer língua, incl. português)
LIPSYNC_V2V = "fal-ai/sync-lipsync/v2/pro"
LIPSYNC_V2V_FALLBACK = "fal-ai/sync-lipsync/v2"
PER_SECOND = {KLING_V3: 0.112, KLING_FALLBACK: 0.07, LIPSYNC: 0.115,
              "fal-ai/kling-video/ai-avatar/v2/standard": 0.0562,
              LIPSYNC_V2V: round(5 / 60, 5), LIPSYNC_V2V_FALLBACK: 0.05}     # 5 e 3 USD por minuto
NEGATIVE = ("speeding, fast driving, racing, drifting, motion blur from speed, reckless driving, other people, crowd, "
            "celebrity, logos, brand badges, car emblems, Mercedes-Benz star emblem, text, watermark, distorted face, extra fingers, low quality")
NEGATIVE_BODY = ", cropped feet, feet out of frame, cut-off legs, close-up, zoom in, camera push-in, walking towards camera"
MAX_LIPSYNC = 15
TRIGGER_DESC = "The man"
LIPSYNC_FRAMINGS = ("americano", "meio", "rosto")      # corpo inteiro: a boca fica pequena e o lip-sync nota-se menos
MOTION = {"corpo": ("static locked-off camera, wide full-length shot, full body visible from head to toe in every "
                    "frame, both shoes and the floor always visible, he stays in place at the same distance from the "
                    "camera, small natural gestures, no walking towards the camera, no zoom, no camera movement"),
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


def lipsync_v2v_model() -> str:
    return os.environ.get("FAL_MODELO_LIPSYNC_VIDEO", LIPSYNC_V2V)


def _flexible(model: str) -> bool:
    """Kling 3.0+ aceita 3–15 s; as versões anteriores só 5 ou 10 s."""
    return any(v in model for v in ("/v3/", "/v4/", "/o3/", "/o4/"))


def clip_seconds(model: str, wanted: float) -> int:
    if _flexible(model):
        return int(min(15, max(3, math.ceil(wanted - 1e-6))))
    return 5 if wanted <= 5.5 else 10


def clip_cost(model: str, seconds: int) -> float:
    return round(PER_SECOND.get(model, 0.112) * seconds, 4)


def strip_audio(src: Path, dest: Path) -> Path:
    """Tira qualquer faixa de som do clipe (garantia: nunca usar o áudio do modelo de vídeo)."""
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-an", "-c:v", "copy", str(dest)], check=True)
    return dest


def clip(image_url: str, prompt: str, seconds: float, out: Path, *, session=None, download=None,
         ref: str = "", negative: str = NEGATIVE) -> tuple[Path, float, str]:
    """Clipe image-to-video sem áudio. Devolve (ficheiro, custo, modelo)."""
    rosto.check_request(prompt)
    model = video_model()
    secs = clip_seconds(model, seconds)
    est = clip_cost(model, secs)
    fal.check_budget(est)
    payload = {"prompt": f"{prompt.strip().rstrip('.')}. Calm, natural movement, realistic, stable camera.",
               "image_url": image_url, "start_image_url": image_url, "duration": str(secs), "aspect_ratio": "9:16",
               "negative_prompt": negative,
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
def standing(visual: str) -> str:
    """Corpo inteiro: de pé, sem nada à frente das pernas (secretária, volante), para os sapatos se verem."""
    v = re.sub(r"\bin the driver'?s seat of\b|\bbehind the wheel of\b|\binside\b", "beside", visual, flags=re.I)
    v = re.sub(r"\bat (a|the) desk\b", r"beside \1 desk", v, flags=re.I)
    v = re.sub(r"\b(sitting|seated|sits)\b", "standing", v, flags=re.I)
    return re.sub(r"\bhands resting on the steering wheel\b", "one hand resting on the car roof", v, flags=re.I)


def narration_plan(seconds: int) -> tuple[int, int]:
    """(n.º de clipes, segundos por clipe): os mesmos na estimativa e na geração (o custo real bate certo)."""
    n = max(1, math.ceil(seconds / 6))
    per = clip_seconds(video_model(), seconds / n + 1)          # +1 s de folga para a voz
    return n, per


def estimate_narration(seconds: int) -> dict:
    n, per = narration_plan(seconds)
    model = video_model()
    img = rosto.image_estimate(n, 1088, 1920)
    vid = clip_cost(model, per) * n
    return {"modo": "narração", "imagens": n, "clipes": n, "segundos_por_clipe": per, "modelo_video": model,
            "usd_imagens": round(img, 3), "usd_video": round(vid, 3), "usd_total": round(img + vid, 2)}


MIN_SECONDS = 3.5          # nenhum vídeo para Reels/Shorts abaixo de 3 s (com folga)


def lipsync_seconds(speech: float) -> float:
    """Duração do áudio enviado: a fala + pausa no início (respiração) e no fim, nunca abaixo de MIN_SECONDS."""
    return round(max(MIN_SECONDS, speech + 1.0), 2)


def estimate_lipsync(seconds: float) -> dict:
    secs = int(min(MAX_LIPSYNC, math.ceil(lipsync_seconds(seconds))))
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
    n, per = narration_plan(seconds)
    scenes = sb["scenes"]
    if framing == "corpo":
        # corpo inteiro: o texto não tapa o corpo (sem caixas de texto a meio; legendas no topo)
        for sc in scenes:
            sc["type"], sc["title"] = "media", ""
    # n clipes para o vídeo todo: cada clipe serve as cenas seguidas que lhe calham (a voz decide a duração)
    groups = [scenes[i * len(scenes) // n:(i + 1) * len(scenes) // n] or scenes[-1:] for i in range(n)]
    tmp = out_dir / f"fal_{datetime.now():%Y%m%d%H%M%S}"
    tmp.mkdir(parents=True, exist_ok=True)
    cost, steps = 0.0, []
    for gi, group in enumerate(groups):
        visual = next((s.get("fal_scene") or s.get("visual") for s in group if s.get("fal_scene") or s.get("visual")),
                      topic)
        if framing == "corpo":
            visual = standing(visual)            # sentado (secretária, volante) esconde as pernas e os pés
        scene_txt = (f"he stands in a car repair workshop, {visual}" if "workshop" not in visual
                     and "office" not in visual and "stage" not in visual else visual)
        imgs, urls, c1 = rosto.generate([scene_txt], tmp, width=1088, height=1920, kind="imagem do vídeo",
                                        session=session, download=download, framing=framing)
        motion_txt = rosto.strip_close(scene_txt) if framing == "corpo" else scene_txt
        path, c2, model = clip(urls[0], f"{MOTION.get(framing, MOTION['corpo'])}, {TRIGGER_DESC} {motion_txt}",
                               per, tmp / f"clipe_{gi + 1}.mp4", session=session, download=download,
                               negative=NEGATIVE + (NEGATIVE_BODY if framing == "corpo" else ""))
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
                                       narrator=acc.narrator, music="auto", subs_top=framing == "corpo",
                                       max_seconds=strategy()["render"].get(acc.platform, {}).get("max_seconds"))
    res.update(fal_cost=round(cost, 4), fal_estimate=est, fal_steps=steps, storyboard=sb, framing=framing,
               voice=acc.narrator)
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
    speech_wav = out_dir / f"lipsync_{stamp}_fala.wav"
    speech = voice.speak(phrase, speech_wav, 1.0, acc.narrator)          # voz ElevenLabs aprovada da conta
    secs = lipsync_seconds(speech)
    if secs > MAX_LIPSYNC:
        raise VideoGenError(f"A frase dá {speech:.1f} s de áudio: no lip-sync o máximo é {MAX_LIPSYNC} s. Encurta-a.")
    lead = 0.5 if speech + 1.0 >= MIN_SECONDS else min(0.8, (secs - speech) / 2)
    # pausa (respiração) antes e depois da frase: o vídeo nunca fica abaixo de 3 s e o David não começa a falar
    # no primeiro fotograma
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(speech_wav), "-af",
                    f"adelay={int(lead * 1000)}:all=1,apad=whole_dur={secs}", "-ar", "44100", str(wav)], check=True)
    est = estimate_lipsync(speech)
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
                    note=f"{secs:.1f} s ({speech:.1f} s de fala), voz ElevenLabs")
    raw = out_dir / f"lipsync_{stamp}_raw.mp4"
    (download or rosto._download)(url, raw)
    # o som do vídeo final é o áudio ElevenLabs original (não o que o modelo devolve)
    synced = out_dir / f"lipsync_{stamp}_voz.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-i", str(wav), "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "copy", "-c:a", "aac", "-shortest", str(synced)], check=True)
    words = phrase.split()
    subs = [{"start": lead, "end": lead + speech, "text": phrase,
             "words": [{"start": lead + i * speech / len(words), "end": lead + (i + 1) * speech / len(words),
                        "word": w} for i, w in enumerate(words)]}] if words else None
    final = out_dir / f"lipsync_{stamp}_1080x1920.mp4"
    (render_final or render)(synced, final, EditOptions(width=1080, height=1920, fill="crop", subtitles=subs,
                                                        music="auto", music_volume=0.08))
    return {"video": str(final), "cover_frame": str(imgs[0]), "duration": round(secs, 2),
            "fal_cost": round(c1 + c2, 4), "fal_estimate": est, "phrase": phrase, "framing": framing,
            "voice": acc.narrator}


# ------------------------------------------------------------------ (c) «Eu a falar»: o guião todo dito pelo David
TALK_LEAD, TALK_TAIL = 0.3, 0.5          # respiração antes e pausa depois de cada fala
TALK_MAX = {"parado": 13.0, "a caminhar": 9.0}     # segundos de fala por plano (+ pausas ≤ 15 s; a caminhar ≤ 10 s)
TALK_MOTION = {"parado": "standing still facing the camera, talking to the camera, natural hand gestures",
               "a caminhar": ("walking slowly towards the camera while talking, looking into the lens, steady "
                              "tracking shot, face and mouth clearly visible, calm pace")}


def talk_movements(seconds: int, movimento: str = "misto") -> list[str]:
    """Um movimento por plano. misto = alterna parado / a caminhar (começa parado)."""
    seconds = max(4, int(seconds or 20))
    if movimento in ("a caminhar", "caminhar"):
        return ["a caminhar"] * max(1, math.ceil(seconds / (TALK_MAX["a caminhar"] + 1)))
    if movimento == "parado":
        return ["parado"] * max(1, math.ceil(seconds / (TALK_MAX["parado"] + 1)))
    n = max(1, math.ceil(seconds / 12))
    if n == 1:
        return ["parado"]
    return ["parado" if i % 2 == 0 else "a caminhar" for i in range(n)]


def _plane_cost(movement: str, secs: float) -> tuple[float, float]:
    """(custo do vídeo, custo do lip-sync) de um plano com `secs` de áudio."""
    s = int(math.ceil(secs - 1e-6))
    if movement == "a caminhar":
        model = video_model()
        return clip_cost(model, clip_seconds(model, secs)), clip_cost(lipsync_v2v_model(), s)
    return 0.0, clip_cost(lipsync_model(), s)


def estimate_talking(seconds: int, movimento: str = "misto") -> dict:
    moves = talk_movements(seconds, movimento)
    per = min(15.0, max(MIN_SECONDS, seconds / len(moves)))
    img = rosto.image_estimate(len(moves), 1088, 1920)
    vid = lip = 0.0
    for m in moves:
        a, b = _plane_cost(m, per)
        vid, lip = vid + a, lip + b
    return {"modo": "eu a falar", "planos": len(moves), "movimentos": moves, "segundos": round(per * len(moves)),
            "usd_imagens": round(img, 3), "usd_video": round(vid, 3), "usd_lipsync": round(lip, 3),
            "modelo_lipsync": lipsync_model(), "modelo_lipsync_video": lipsync_v2v_model(),
            "usd_total": round(img + vid + lip, 2)}


def _split_phrase(text: str, moves: list[str]) -> list[str]:
    """Frase/guião dado pelo David: repartido pelos planos por frases (sem cortar a meio)."""
    sentences = [x for x in re.split(r"(?<=[.!?…])\s+", text.strip()) if x]
    n = min(len(moves), len(sentences)) or 1
    out = [""] * n
    for i, sen in enumerate(sentences):
        out[min(n - 1, i * n // len(sentences))] += (" " if out[min(n - 1, i * n // len(sentences))] else "") + sen
    return out


def _v2v_lipsync(video_url: str, audio_url: str, session=None) -> tuple[dict, str]:
    model = lipsync_v2v_model()
    payload = {"video_url": video_url, "audio_url": audio_url, "sync_mode": "cut_off"}
    try:
        return fal.run_queue(model, payload, max_wait=1800, session=session), model
    except fal.FalError as exc:
        if model != LIPSYNC_V2V_FALLBACK and ("404" in str(exc) or "422" in str(exc) or "not found" in str(exc).lower()):
            return fal.run_queue(LIPSYNC_V2V_FALLBACK, payload, max_wait=1800, session=session), LIPSYNC_V2V_FALLBACK
        raise


def talking_video(acc, topic: str, seconds: int, out_dir: Path, *, movimento: str = "misto", phrase: str = "",
                  script: dict | None = None, framing: str = "americano", session=None, download=None, upload=None,
                  render_final=None) -> dict:
    """O David a falar para a câmara o guião todo: planos ≤ 15 s, cada um com lip-sync (parado: avatar a partir da
    imagem; a caminhar: clipe Kling sem som + lip-sync vídeo-para-vídeo), juntos num vídeo com a voz ElevenLabs da
    conta e legendas no topo."""
    from . import voice
    from .video_editor import EditOptions, render
    _require_elevenlabs(acc)
    rosto.check_request(f"{topic} {phrase}")
    if framing not in LIPSYNC_FRAMINGS:
        framing = "americano"            # de longe a boca fica pequena e a sincronização nota-se menos
    moves = talk_movements(seconds, movimento)
    est = estimate_talking(seconds, movimento)
    fal.check_budget(est["usd_total"])
    if script is None:
        if phrase:
            script = {"title": topic[:80] or phrase[:80], "caption": phrase, "hashtags": [], "cover_text": "",
                      "planos": [{"fala": f, "cena": topic or "in a car repair workshop", "movimento": moves[i]}
                                 for i, f in enumerate(_split_phrase(phrase, moves))]}
        else:
            from ..content.ai import talking_script
            script = talking_script(acc, topic, moves, seconds)
    planos = [p for p in script.get("planos") or [] if (p.get("fala") or "").strip()]
    if not planos:
        raise VideoGenError("o guião ficou sem falas")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    tmp = out_dir / f"falar_{stamp}"
    tmp.mkdir(parents=True, exist_ok=True)
    send = upload or rosto.public_url
    cost, steps, parts, subs, offset, cover = 0.0, [], [], [], 0.0, None
    for i, p in enumerate(planos, 1):
        mov = p.get("movimento") if p.get("movimento") in TALK_MAX else "parado"
        rosto.check_request(f"{p.get('fala', '')} {p.get('cena', '')}")
        speech_wav, wav = tmp / f"p{i}_fala.wav", tmp / f"p{i}.wav"
        speech = voice.speak(p["fala"], speech_wav, 1.0, acc.narrator)        # voz ElevenLabs aprovada da conta
        if speech > TALK_MAX[mov] + 1.0:
            raise VideoGenError(f"A fala do plano {i} dá {speech:.1f} s: no plano «{mov}» o máximo é "
                                f"{TALK_MAX[mov]:.0f} s. Encurta-a ou divide-a.")
        secs = round(max(MIN_SECONDS if len(planos) == 1 else 2.0, speech + TALK_LEAD + TALK_TAIL), 2)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(speech_wav), "-af",
                        f"adelay={int(TALK_LEAD * 1000)}:all=1,apad=whole_dur={secs}", "-ar", "44100", "-ac", "1",
                        str(wav)], check=True)
        scene = f"{p.get('cena') or topic}, {TALK_MOTION[mov]}"
        imgs, urls, c1 = rosto.generate([scene], tmp, width=1088, height=1920, kind=f"imagem do plano {i}",
                                        session=session, download=download, framing=framing)
        cover = cover or imgs[0]
        audio_url = send(wav)
        if mov == "a caminhar":
            clip_path, c2, vmodel = clip(urls[0], f"{TRIGGER_DESC} {scene}, {MOTION[framing]}", secs,
                                         tmp / f"p{i}_clipe.mp4", session=session, download=download)
            res, lmodel = _v2v_lipsync(send(clip_path), audio_url, session=session)
            billed = int(math.ceil(secs - 1e-6))
            c3 = fal.record("lip-sync (vídeo)", lmodel, clip_cost(lmodel, billed),
                            estimate=_plane_cost(mov, secs)[1], note=f"plano {i}: {secs:.1f} s a caminhar")
            steps.append(f"plano {i} (a caminhar): Kling {clip_seconds(vmodel, secs)} s + lip-sync vídeo {billed} s")
        else:
            res = fal.run_queue(lipsync_model(), {"image_url": urls[0], "audio_url": audio_url,
                                                  "prompt": f"a man talking calmly to the camera, {MOTION[framing]}"},
                                max_wait=1800, session=session)
            c2, billed = 0.0, int(math.ceil(secs - 1e-6))
            c3 = fal.record("lip-sync", lipsync_model(), clip_cost(lipsync_model(), billed),
                            estimate=_plane_cost(mov, secs)[1], note=f"plano {i}: {secs:.1f} s parado")
            steps.append(f"plano {i} (parado): lip-sync {billed} s")
        url = (res.get("video") or {}).get("url")
        if not url:
            raise VideoGenError(f"o fal.ai respondeu sem vídeo no plano {i}")
        cost += c1 + c2 + c3
        raw = tmp / f"p{i}_raw.mp4"
        (download or rosto._download)(url, raw)
        part = tmp / f"p{i}_final.mp4"
        # som = o áudio ElevenLabs original (nunca o do modelo); imagem normalizada para juntar os planos
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-i", str(wav), "-map", "0:v:0", "-map", "1:a:0",
                        "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,setsar=1,"
                               "tpad=stop_mode=clone:stop_duration=3",
                        "-t", f"{secs:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt",
                        "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2", str(part)], check=True)
        parts.append(part)
        words = p["fala"].split()
        start = offset + TALK_LEAD
        subs.append({"start": start, "end": start + speech, "text": p["fala"],
                     "words": [{"start": start + k * speech / len(words), "end": start + (k + 1) * speech / len(words),
                                "word": w} for k, w in enumerate(words)]})
        offset += secs
    lst = tmp / "lista.txt"
    lst.write_text("".join(f"file '{x.as_posix()}'\n" for x in parts))
    joined = tmp / "juntos.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy",
                    str(joined)], check=True)
    final = out_dir / f"falar_{stamp}_1080x1920.mp4"
    (render_final or render)(joined, final, EditOptions(width=1080, height=1920, fill="crop", subtitles=subs,
                                                        music="auto", music_volume=0.08, extra={"subs_top": True}))
    return {"video": str(final), "cover_frame": str(cover) if cover else None, "duration": round(offset, 2),
            "fal_cost": round(cost, 4), "fal_estimate": est, "fal_steps": steps, "framing": framing,
            "voice": acc.narrator, "title": script.get("title") or topic[:80], "caption": script.get("caption") or "",
            "hashtags": script.get("hashtags") or [], "cover_text": script.get("cover_text"), "planos": planos}
