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
OMNIHUMAN = "fal-ai/bytedance/omnihuman/v1.5"
FABRIC = "veed/fabric-1.0"
PER_SECOND = {KLING_V3: 0.112, KLING_FALLBACK: 0.07, LIPSYNC: 0.115,
              "fal-ai/kling-video/ai-avatar/v2/standard": 0.0562,
              LIPSYNC_V2V: round(5 / 60, 5), LIPSYNC_V2V_FALLBACK: 0.05,     # 5 e 3 USD por minuto
              OMNIHUMAN: 0.16, FABRIC: 0.15}
# boca natural: menos aberta, sem exagero nos lábios (só nos modelos que aceitam instruções)
SUBTLE = ("a man talking calmly to the camera, subtle natural lip movements, mouth only slightly open, relaxed "
          "lips, no exaggerated mouth or jaw movement, natural blinking, minimal head movement")
# modelos de lip-sync comparados (decisão do David, 03/12/2026: escolhe um e passa a ser o de omissão)
LIPSYNC_MODELS = {
    "kling_avatar": {"label": "Kling AI Avatar v2 Pro", "model": LIPSYNC, "input": "image",
                     "extra": {"prompt": SUBTLE}},
    "sync_v2_pro": {"label": "Sync Lipsync 2 Pro (sync.so)", "model": LIPSYNC_V2V, "input": "video",
                    "extra": {"sync_mode": "cut_off"}},
    "omnihuman": {"label": "OmniHuman 1.5 (ByteDance)", "model": OMNIHUMAN, "input": "image",
                  "extra": {"prompt": SUBTLE, "resolution": "720p"}},
    "fabric": {"label": "VEED Fabric 1.0", "model": FABRIC, "input": "image", "extra": {"resolution": "720p"}},
}
# o Sync só recebe VÍDEO real (com uma imagem parada a boca não mexe: #108); fica fora da comparação a partir de foto
COMPARE_DEFAULT = ("kling_avatar", "omnihuman", "fabric")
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
    """Modelo do lip-sync a partir da imagem (plano parado): o escolhido pelo David, se for de imagem."""
    if os.environ.get("FAL_MODELO_LIPSYNC"):
        return os.environ["FAL_MODELO_LIPSYNC"]
    m = LIPSYNC_MODELS.get(rosto.chosen_lipsync())
    return m["model"] if m and m["input"] == "image" else LIPSYNC


def lipsync_v2v_model() -> str:
    if os.environ.get("FAL_MODELO_LIPSYNC_VIDEO"):
        return os.environ["FAL_MODELO_LIPSYNC_VIDEO"]
    m = LIPSYNC_MODELS.get(rosto.chosen_lipsync())
    return m["model"] if m and m["input"] == "video" else LIPSYNC_V2V


def parado_uses_video_model() -> bool:
    """O plano parado a partir de foto usa sempre um modelo de imagem: o Sync só trabalha sobre vídeo real."""
    return False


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
    from ..progress import stage
    stage("rosto")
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
TALK_CAP = {"parado": 15.0, "a caminhar": 10.0}    # duração máxima de cada plano (com pausas)
TALK_SPEED = 1.0                         # voz a falar para a câmara: velocidade 1,0 (o resto da afinação igual)
TALK_MOTION = {"parado": "standing still facing the camera, talking to the camera, natural hand gestures",
               "a caminhar": ("walking slowly towards the camera while talking, looking into the lens, steady "
                              "tracking shot, face and mouth clearly visible, calm pace")}


def talk_lora_scale() -> float:
    """Mesma força do LoRA em todos os planos «Eu a falar» (parecença igual)."""
    try:
        return float(os.environ.get("FAL_LORA_FORCA_FALAR", "1.0").replace(",", "."))
    except ValueError:
        return 1.0


def talk_speed_factor(narrator: str) -> float:
    """voice.speak multiplica pela velocidade aprovada da voz (1,1): para ficar a 1,0 divide-se por ela."""
    from . import voice
    approved = float(voice.narrator(narrator).get("speed", 1.0) or 1.0)
    return round(TALK_SPEED / approved, 4)


def talk_movements(seconds: int, movimento: str = "misto") -> list[str]:
    """Um movimento por plano. misto = alterna parado / a caminhar (começa parado)."""
    seconds = max(4, int(seconds or 20))
    if movimento in ("a caminhar", "caminhar"):
        return ["a caminhar"] * max(1, math.ceil(seconds / TALK_CAP["a caminhar"]))
    if movimento == "parado":
        return ["parado"] * max(1, math.ceil(seconds / 13))
    n = max(1, math.ceil(seconds / 12))
    if n == 1:
        return ["parado"]
    return ["parado" if i % 2 == 0 else "a caminhar" for i in range(n)]


def _billed(secs: float) -> int:
    return int(math.ceil(secs - 1e-6))


def _plane_cost(movement: str, secs: float) -> tuple[float, float]:
    """(custo do vídeo, custo do lip-sync) de um plano com `secs` de áudio."""
    if movement == "a caminhar":
        model = video_model()
        return clip_cost(model, clip_seconds(model, secs)), clip_cost(lipsync_v2v_model(), _billed(secs))
    m = lipsync_v2v_model() if parado_uses_video_model() else lipsync_model()
    return 0.0, clip_cost(m, _billed(secs))


def estimate_talking(seconds: int, movimento: str = "misto") -> dict:
    moves = talk_movements(seconds, movimento)
    per = min(15.0, max(MIN_SECONDS, seconds / len(moves)))
    img = rosto.image_estimate(1, 1088, 1920)          # uma só imagem para todos os planos (a mesma cara)
    vid = lip = 0.0
    for m in moves:
        a, b = _plane_cost(m, min(per, TALK_CAP[m]))
        vid, lip = vid + a, lip + b
    return {"modo": "eu a falar", "planos": len(moves), "movimentos": moves, "segundos": round(per * len(moves)),
            "usd_imagens": round(img, 3), "usd_video": round(vid, 3), "usd_lipsync": round(lip, 3),
            "modelo_lipsync": lipsync_v2v_model() if parado_uses_video_model() else lipsync_model(),
            "modelo_lipsync_video": lipsync_v2v_model(), "usd_total": round(img + vid + lip, 2)}


def _split_phrase(text: str, moves: list[str]) -> list[str]:
    """Frase/guião dado pelo David: repartido pelos planos por frases (sem cortar a meio)."""
    sentences = [x for x in re.split(r"(?<=[.!?…])\s+", text.strip()) if x]
    n = min(len(moves), len(sentences)) or 1
    out = [""] * n
    for i, sen in enumerate(sentences):
        k = min(n - 1, i * n // len(sentences))
        out[k] += (" " if out[k] else "") + sen
    return out


def run_lipsync(key_or_model: str, source_url: str, audio_url: str, session=None) -> tuple[dict, str]:
    """Chama um modelo de lip-sync (imagem+áudio ou vídeo+áudio) com as instruções de boca natural. Se o modelo
    recusar um parâmetro opcional (422), repete só com os obrigatórios; se não existir (404), usa o de reserva."""
    from ..progress import stage
    stage("rosto")
    if re.search(r"\.(jpe?g|png|webp)(\?|$)", source_url or "", re.I) and (
            "sync-lipsync" in key_or_model or (LIPSYNC_MODELS.get(key_or_model) or {}).get("input") == "video"):
        raise VideoGenError("Este modelo de lip-sync só recebe vídeo real (com uma imagem parada a boca não mexe).")
    m = LIPSYNC_MODELS.get(key_or_model) or next(
        (x for x in LIPSYNC_MODELS.values() if x["model"] == key_or_model),
        {"model": key_or_model, "input": "video" if "sync-lipsync" in key_or_model else "image", "extra": {}})
    model = key_or_model if key_or_model not in LIPSYNC_MODELS else m["model"]
    base = {"video_url" if m["input"] == "video" else "image_url": source_url, "audio_url": audio_url}
    try:
        return fal.run_queue(model, {**base, **m.get("extra", {})}, max_wait=1800, session=session), model
    except fal.FalError as exc:
        msg = str(exc)
        if "422" in msg and m.get("extra"):
            return fal.run_queue(model, base, max_wait=1800, session=session), model
        if model == LIPSYNC_V2V and ("404" in msg or "not found" in msg.lower()):
            return fal.run_queue(LIPSYNC_V2V_FALLBACK, {**base, "sync_mode": "cut_off"}, max_wait=1800,
                                 session=session), LIPSYNC_V2V_FALLBACK
        raise


def _speak_padded(text: str, tmp: Path, name: str, narrator: str, lead: float = TALK_LEAD) -> tuple[Path, float]:
    """Voz ElevenLabs da conta a 1,0 → (wav da fala, segundos de fala)."""
    from . import voice
    speech_wav = tmp / f"{name}_fala.wav"
    speech = voice.speak(text, speech_wav, talk_speed_factor(narrator), narrator)
    return speech_wav, speech


def _pad(speech_wav: Path, wav: Path, lead: float, secs: float) -> None:
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(speech_wav), "-af",
                    f"adelay={int(lead * 1000)}:all=1,apad=whole_dur={secs}", "-ar", "44100", "-ac", "1", str(wav)],
                   check=True)


def plane_seconds(speeches: list[float], moves: list[str], target: float | None) -> list[float]:
    """Duração de cada plano: fala + pausas; se o total ficar mais de 1 s abaixo do pedido, as pausas finais
    crescem (até 1,5 s por plano, sem passar o máximo do plano)."""
    secs = [max(2.0, sp + TALK_LEAD + TALK_TAIL) for sp in speeches]
    if len(secs) == 1:
        secs[0] = max(secs[0], MIN_SECONDS)
    if target and target - sum(secs) > 1.0:
        missing = target - sum(secs)
        room = [max(0.0, min(1.5, TALK_CAP[m] - s)) for s, m in zip(secs, moves)]
        free = sum(room)
        if free > 0:
            secs = [s + r / free * min(missing, free) for s, r in zip(secs, room)]
    return [round(min(s, TALK_CAP[m]), 2) for s, m in zip(secs, moves)]


def talking_video(acc, topic: str, seconds: int, out_dir: Path, *, movimento: str = "misto", phrase: str = "",
                  script: dict | None = None, framing: str = "americano", session=None, download=None, upload=None,
                  render_final=None) -> dict:
    """O David a falar para a câmara o guião todo: planos ≤ 15 s com lip-sync (parado: modelo de imagem escolhido;
    a caminhar: clipe Kling sem som + lip-sync vídeo-para-vídeo), juntos num vídeo com a voz ElevenLabs da conta
    (velocidade 1,0) e legendas no topo. Uma só imagem do David para todos os planos (a mesma cara)."""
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
    for p in planos:
        p["movimento"] = p.get("movimento") if p.get("movimento") in TALK_MAX else "parado"
        rosto.check_request(f"{p.get('fala', '')} {p.get('cena', '')}")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    tmp = out_dir / f"falar_{stamp}"
    tmp.mkdir(parents=True, exist_ok=True)
    send = upload or rosto.public_url
    # 1) a voz de todos os planos primeiro (para acertar a duração pedida antes de gastar no fal.ai)
    spoken = [_speak_padded(p["fala"], tmp, f"p{i}", acc.narrator) for i, p in enumerate(planos, 1)]
    for i, (p, (_, speech)) in enumerate(zip(planos, spoken), 1):
        if speech > TALK_MAX[p["movimento"]] + 1.0:
            raise VideoGenError(f"A fala do plano {i} dá {speech:.1f} s: no plano «{p['movimento']}» o máximo é "
                                f"{TALK_MAX[p['movimento']]:.0f} s. Encurta-a ou divide-a.")
    secs_list = plane_seconds([sp for _, sp in spoken], [p["movimento"] for p in planos], seconds)
    # 2) UMA imagem do David (mesma cara e mesma força do LoRA em todos os planos)
    scene = f"{planos[0].get('cena') or topic}, facing the camera, looking into the lens, talking, mouth relaxed"
    imgs, urls, cost = rosto.generate([scene], tmp, width=1088, height=1920, kind="imagem do «Eu a falar»",
                                      session=session, download=download, framing=framing, scale=talk_lora_scale())
    image, image_url = imgs[0], urls[0]
    steps, parts, subs, offset = [], [], [], 0.0
    for i, (p, (speech_wav, speech), secs) in enumerate(zip(planos, spoken, secs_list), 1):
        mov = p["movimento"]
        wav = tmp / f"p{i}.wav"
        _pad(speech_wav, wav, TALK_LEAD, secs)
        audio_url = send(wav)
        c2 = 0.0
        if mov == "a caminhar":
            where = p.get("cena") or topic
            clip_path, c2, vmodel = clip(image_url, f"{TRIGGER_DESC} {TALK_MOTION[mov]}, {where}, {MOTION[framing]}",
                                         secs, tmp / f"p{i}_clipe.mp4", session=session, download=download)
            res, lmodel = run_lipsync(lipsync_v2v_model(), send(clip_path), audio_url, session=session)
            steps.append(f"plano {i} (a caminhar): Kling {clip_seconds(vmodel, secs)} s + {lmodel} {_billed(secs)} s")
        else:
            res, lmodel = run_lipsync(lipsync_model(), image_url, audio_url, session=session)
            steps.append(f"plano {i} (parado): {lmodel} {_billed(secs)} s")
        c3 = fal.record("lip-sync", lmodel, clip_cost(lmodel, _billed(secs)), estimate=_plane_cost(mov, secs)[1],
                        note=f"plano {i}: {secs:.1f} s {mov}")
        url = (res.get("video") or {}).get("url")
        if not url:
            raise VideoGenError(f"o fal.ai respondeu sem vídeo no plano {i}")
        cost += c2 + c3
        raw = tmp / f"p{i}_raw.mp4"
        (download or rosto._download)(url, raw)
        part = tmp / f"p{i}_final.mp4"
        _mux(raw, wav, secs, part)
        parts.append(part)
        subs.append(_subtitle(p["fala"], offset + TALK_LEAD, speech))
        offset += secs
    final = out_dir / f"falar_{stamp}_1080x1920.mp4"
    _join(parts, tmp, final, subs, render_final or render, EditOptions)
    return {"video": str(final), "cover_frame": str(image), "duration": round(offset, 2),
            "fal_cost": round(cost, 4), "fal_estimate": est, "fal_steps": steps, "framing": framing,
            "voice": acc.narrator, "title": script.get("title") or topic[:80], "caption": script.get("caption") or "",
            "hashtags": script.get("hashtags") or [], "cover_text": script.get("cover_text"), "planos": planos}


def _mux(raw: Path, wav: Path, secs: float, part: Path) -> None:
    """Som = o áudio ElevenLabs original (nunca o do modelo); imagem normalizada para juntar os planos."""
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-i", str(wav), "-map", "0:v:0", "-map", "1:a:0",
                    "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,setsar=1,"
                           "tpad=stop_mode=clone:stop_duration=3",
                    "-t", f"{secs:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt",
                    "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2", str(part)], check=True)


def _subtitle(text: str, start: float, speech: float) -> dict:
    words = text.split()
    return {"start": start, "end": start + speech, "text": text,
            "words": [{"start": start + k * speech / len(words), "end": start + (k + 1) * speech / len(words),
                       "word": w} for k, w in enumerate(words)]}


def _join(parts: list[Path], tmp: Path, final: Path, subs: list[dict], render_fn, EditOptions) -> None:
    from ..progress import stage
    stage("montagem")
    lst = tmp / "lista.txt"
    lst.write_text("".join(f"file '{x.as_posix()}'\n" for x in parts))
    joined = tmp / "juntos.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy",
                    str(joined)], check=True)
    render_fn(joined, final, EditOptions(width=1080, height=1920, fill="crop", subtitles=subs, music="auto",
                                         music_volume=0.08, extra={"subs_top": True}))


# ------------------------------------------------------------------ comparação de modelos de lip-sync
def estimate_compare(phrase: str, keys=COMPARE_DEFAULT) -> dict:
    keys = [k for k in keys if LIPSYNC_MODELS[k]["input"] == "image"]
    secs = max(MIN_SECONDS, estimate_words(phrase) * 1.1 + TALK_LEAD + TALK_TAIL)
    per = {k: clip_cost(LIPSYNC_MODELS[k]["model"], _billed(secs)) for k in keys}
    img = rosto.image_estimate(1, 1088, 1920)
    return {"segundos": round(secs, 1), "por_modelo": per, "usd_imagens": round(img, 3),
            "usd_total": round(img + sum(per.values()), 2)}


def compare_lipsync(acc, phrase: str, out_dir: Path, *, keys=COMPARE_DEFAULT, scene: str = "", session=None,
                    download=None, upload=None, render_final=None) -> dict:
    """O mesmo áudio (voz a 1,0) e a mesma imagem em vários modelos de lip-sync, para o David escolher.
    Também guarda a mesma frase a 1,1 (a afinação antiga) para ouvir a diferença."""
    from .video_editor import EditOptions, render
    _require_elevenlabs(acc)
    rosto.check_request(f"{phrase} {scene}")
    est = estimate_compare(phrase, keys)
    fal.check_budget(est["usd_total"])
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    tmp = out_dir / f"comparar_{stamp}"
    tmp.mkdir(parents=True, exist_ok=True)
    from . import voice
    speech_wav, speech = _speak_padded(phrase, tmp, "frase", acc.narrator)
    old_wav = tmp / "frase_1.1.wav"
    old_speech = voice.speak(phrase, old_wav, 1.0, acc.narrator)          # afinação aprovada (1,1), para comparar
    secs = round(max(MIN_SECONDS, speech + TALK_LEAD + TALK_TAIL), 2)
    wav = tmp / "frase_1.0.wav"
    _pad(speech_wav, wav, TALK_LEAD, secs)
    audio_url = (upload or rosto.public_url)(wav)
    sc = f"{scene or 'standing in a clean car repair workshop'}, facing the camera, looking into the lens, mouth relaxed"
    imgs, urls, img_cost = rosto.generate([sc], tmp, width=1088, height=1920, kind="imagem da comparação",
                                          session=session, download=download, framing="americano",
                                          scale=talk_lora_scale())
    results = []
    keys = [k for k in keys if LIPSYNC_MODELS[k]["input"] == "image"]     # a partir de foto: só modelos de imagem
    for k in keys:
        m = LIPSYNC_MODELS[k]
        try:
            res, model = run_lipsync(k, urls[0], audio_url, session=session)
            url = (res.get("video") or {}).get("url")
            if not url:
                raise VideoGenError("o fal.ai respondeu sem vídeo")
        except (fal.FalError, VideoGenError) as exc:
            results.append({"key": k, "label": m["label"], "error": str(exc)[:300]})
            continue
        c = fal.record("comparação de lip-sync", model, clip_cost(model, _billed(secs)),
                       estimate=est["por_modelo"][k], note=f"{m['label']}: {secs:.1f} s")
        raw = tmp / f"{k}_raw.mp4"
        (download or rosto._download)(url, raw)
        part = tmp / f"{k}_som.mp4"
        _mux(raw, wav, secs, part)
        final = out_dir / f"comparar_{stamp}_{k}_1080x1920.mp4"
        (render_final or render)(part, final, EditOptions(width=1080, height=1920, fill="crop",
                                                          subtitles=[_subtitle(phrase, TALK_LEAD, speech)],
                                                          music=None, extra={"subs_top": True}))
        results.append({"key": k, "label": m["label"], "model": model, "video": str(final), "cost": c,
                        "estimate": est["por_modelo"][k]})
    return {"results": results, "image": str(imgs[0]), "image_cost": img_cost, "seconds": secs, "estimate": est,
            "audio_10": str(wav), "audio_11": str(old_wav), "speech_10": round(speech, 2),
            "speech_11": round(old_speech, 2)}


# ------------------------------------------------------------------ (d) «Eu a falar» sobre VÍDEOS BASE reais do David
def base_lipsync_model() -> str:
    """Lip-sync vídeo-para-vídeo (Sync Lipsync 2 Pro por omissão; FAL_MODELO_LIPSYNC_VIDEO para mudar)."""
    return os.environ.get("FAL_MODELO_LIPSYNC_VIDEO", LIPSYNC_V2V)


def base_planes(seconds: int) -> int:
    return max(1, math.ceil(seconds / 13))


def estimate_base(seconds: int) -> dict:
    """Só o lip-sync (não há imagens nem clipes gerados): segundos de áudio × preço do modelo."""
    n = base_planes(seconds)
    per = max(MIN_SECONDS, seconds / n)
    lip = sum(clip_cost(base_lipsync_model(), _billed(per)) for _ in range(n))
    return {"modo": "eu a falar (vídeo base)", "planos": n, "segundos": round(per * n), "usd_imagens": 0.0,
            "usd_video": 0.0, "usd_lipsync": round(lip, 3), "modelo_lipsync_video": base_lipsync_model(),
            "usd_total": round(lip, 2)}


def no_base_message(seconds: int = 15) -> str:
    """Sem vídeos base aprovados: avisar e propor as alternativas com o custo."""
    narr = estimate_narration(seconds)["usd_total"]
    foto = estimate_talking(seconds, "parado")["usd_total"]
    return (f"Ainda não há vídeos base aprovados («🧑 O meu rosto» → Vídeos base): carrega vídeos teus a falar para a "
            f"câmara e aprova os segmentos. Alternativas: narração por cima das cenas (~{narr:.2f} USD para "
            f"{seconds} s) ou «Eu a falar» a partir de foto (~{foto:.2f} USD; menos natural).")


def base_talking_video(acc, topic: str, seconds: int, out_dir: Path, *, phrase: str = "", script: dict | None = None,
                       session=None, download=None, upload=None, render_final=None, segs: list[dict] | None = None
                       ) -> dict:
    """O David a falar sobre os seus VÍDEOS BASE: para cada plano (≤ 15 s), segmentos aprovados cortados à duração
    do áudio (vários seguidos se for preciso, nunca o mesmo duas vezes seguidas) + lip-sync vídeo-para-vídeo com a
    voz ElevenLabs da conta (velocidade 1,0). O som dos vídeos base nunca é usado."""
    from . import base_videos
    from .video_editor import EditOptions, render
    _require_elevenlabs(acc)
    rosto.check_request(f"{topic} {phrase}")
    segs = segs if segs is not None else base_videos.approved()
    if not segs:
        raise VideoGenError(no_base_message(seconds))
    est = estimate_base(seconds)
    fal.check_budget(est["usd_total"])
    moves = ["parado"] * base_planes(seconds)
    if script is None:
        if phrase:
            script = {"title": topic[:80] or phrase[:80], "caption": phrase, "hashtags": [], "cover_text": "",
                      "planos": [{"fala": f, "movimento": "parado"} for f in _split_phrase(phrase, moves)]}
        else:
            from ..content.ai import talking_script
            script = talking_script(acc, topic, moves, seconds)
    planos = [p for p in script.get("planos") or [] if (p.get("fala") or "").strip()]
    if not planos:
        raise VideoGenError("o guião ficou sem falas")
    for p in planos:
        rosto.check_request(p["fala"])
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    tmp = out_dir / f"falar_base_{stamp}"
    tmp.mkdir(parents=True, exist_ok=True)
    send = upload or rosto.public_url
    spoken = [_speak_padded(p["fala"], tmp, f"p{i}", acc.narrator) for i, p in enumerate(planos, 1)]
    for i, (_, speech) in enumerate(spoken, 1):
        if speech > 14.0:
            raise VideoGenError(f"A fala do plano {i} dá {speech:.1f} s: o máximo por plano é 14 s. Encurta-a.")
    secs_list = plane_seconds([sp for _, sp in spoken], ["parado"] * len(planos), seconds)
    cost, steps, parts, subs, offset, last, cover = 0.0, [], [], [], 0.0, None, None
    model = base_lipsync_model()
    for i, (p, (speech_wav, speech), secs) in enumerate(zip(planos, spoken, secs_list), 1):
        wav = tmp / f"p{i}.wav"
        _pad(speech_wav, wav, TALK_LEAD, secs)
        seq = base_videos.pick_sequence(secs, last, segs, offset=i - 1)
        last = seq[-1]["id"]
        src = base_videos.build_source(seq, secs, tmp / f"p{i}_base.mp4")
        cover = cover or (base_videos.base_dir() / "segmentos" / seq[0]["thumb"])
        res, used = run_lipsync(model, send(src), send(wav), session=session)
        c = fal.record("lip-sync (vídeo base)", used, clip_cost(used, _billed(secs)),
                       estimate=clip_cost(model, _billed(secs)), note=f"plano {i}: {secs:.1f} s, "
                       f"segmentos {', '.join(s['id'] for s in seq)}")
        url = (res.get("video") or {}).get("url")
        if not url:
            raise VideoGenError(f"o fal.ai respondeu sem vídeo no plano {i}")
        cost += c
        steps.append(f"plano {i}: {used} {_billed(secs)} s sobre {len(seq)} segmento(s) de vídeo base")
        raw = tmp / f"p{i}_raw.mp4"
        (download or rosto._download)(url, raw)
        part = tmp / f"p{i}_final.mp4"
        _mux(raw, wav, secs, part)
        parts.append(part)
        subs.append(_subtitle(p["fala"], offset + TALK_LEAD, speech))
        offset += secs
    final = out_dir / f"falar_base_{stamp}_1080x1920.mp4"
    _join(parts, tmp, final, subs, render_final or render, EditOptions)
    return {"video": str(final), "cover_frame": str(cover) if cover else None, "duration": round(offset, 2),
            "fal_cost": round(cost, 4), "fal_estimate": est, "fal_steps": steps, "framing": "vídeo base",
            "voice": acc.narrator, "title": script.get("title") or topic[:80], "caption": script.get("caption") or "",
            "hashtags": script.get("hashtags") or [], "cover_text": script.get("cover_text"), "planos": planos}
