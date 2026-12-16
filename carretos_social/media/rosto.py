"""«🧑 O meu rosto»: LoRA de retrato do David no fal.ai e imagens/vídeos com ele (rosto a corpo inteiro).

- 15 a 25 fotos SÓ do David (data/rosto/fotos), das quais pelo menos 5 de corpo inteiro (para o corpo e a roupa
  saírem parecidos; ficam com «corpo_» no nome). O treino (fal-ai/flux-lora-portrait-trainer) devolve um ficheiro
  LoRA que fica guardado em data/rosto/estado.json (URL do fal.ai + cópia local).
- As imagens usam o LoRA (fal-ai/flux-lora) com a palavra de ativação TRIGGER.
- Por omissão só nas contas pessoais do David (PERSONAL); noutras contas só se o David pedir (explicit=True).
- Regras em todas as imagens: sem outras pessoas reais, celebridades nem logótipos de terceiros; carros sempre
  parados ou a circular devagar e em segurança (nunca velocidade nem condução perigosa).
- Custo estimado antes (fal.check_budget) e custo registado depois (fal.record).
"""
from __future__ import annotations

import io
import json
import os
import re
import zipfile
from datetime import datetime
from pathlib import Path

from . import fal

PERSONAL = ("ig_davidcarreto", "fb_davidcarreto", "tt_davidcarreto", "li_davidcarreto", "fb_davidpagina")


def _is_elevenlabs(name: str) -> bool:
    from .voice import brand, extra_voices
    cfg = {**brand().get("narrators", {}), **extra_voices()}.get(name or "") or {}
    return cfg.get("engine") == "elevenlabs"


def david_voice() -> str:
    """A voz ElevenLabs do David: a escolhida nas contas pessoais dele em Contas (senão «david_elevenlabs»)."""
    from ..config import accounts
    accs = accounts()
    for aid in PERSONAL:
        if aid in accs and _is_elevenlabs(accs[aid].narrator):
            return accs[aid].narrator
    return "david_elevenlabs"


def team_default_voice(acc) -> bool:
    """Conta da equipa (Carretos Group / AURON) sem voz ElevenLabs definida: usa-se a do David por defeito
    (decisão do David: a equipa pode usar a voz e o rosto dele). Contas pessoais nunca mudam."""
    from ..equipa import TEAM_GROUPS
    return acc.id not in PERSONAL and acc.group in TEAM_GROUPS and not _is_elevenlabs(acc.narrator)


def face_account(acc):
    """A conta com a voz que o vídeo com o rosto vai usar (a do David por defeito nas contas da equipa sem voz)."""
    if team_default_voice(acc):
        from dataclasses import replace
        return replace(acc, narrator=david_voice())
    return acc
TRIGGER = "carretodavid"
MIN_PHOTOS, MAX_PHOTOS = 15, 25
IMG_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
SAFE = ("photorealistic photo, natural light, sharp focus, he is the only person in the picture, no other people, "
        "no celebrities, no visible logos, no brand badges, no car emblems or badges on grille, wheels or steering "
        "wheel (never the Mercedes-Benz star), no text, no watermark")


def safe_text() -> str:
    """Decisão do David (03/12/2026): a estrela da Mercedes-Benz NUNCA aparece (nem outros logótipos)."""
    return SAFE
# enquadramento das imagens/vídeos (o LoRA aprende a pessoa; o enquadramento vem do pedido)
FRAMING = {
    "rosto": ("Rosto", "close-up portrait, head and shoulders"),
    "meio": ("Meio corpo", "medium shot from the waist up"),
    "americano": ("Plano americano", "medium-long shot from the knees up"),
    "corpo": ("Corpo inteiro", "wide full-length shot of the whole person from head to feet, both shoes and the "
                               "floor visible, camera 4 meters away, he fills about two thirds of the frame height, "
                               "empty background in the top quarter of the frame above his head, vertical 9:16"),
}
DEFAULT_FRAMING = "corpo"
MIN_BODY_PHOTOS = 5
BODY_PREFIX = "corpo_"
TEST_SCENES = [
    ("Oficina", "standing in a clean modern car repair workshop, arms crossed, confident smile, tools and a lifted "
                "car softly blurred in the background"),
    ("Palco", "speaking on a conference stage holding a microphone, warm stage lights, empty dark background"),
    ("Escritório", "sitting at a desk in a bright modern office, laptop open, looking at the camera"),
    ("Dentro de um Mercedes parado", "sitting in the driver's seat of a parked Mercedes-Benz car, engine off, "
                                     "car stationary in a garage, hands resting on the steering wheel, calm"),
    ("Corpo inteiro · oficina", "full body shot, entire body visible from head to toe including shoes, walking "
                                "calmly through a clean car repair workshop between parked cars"),
    ("Corpo inteiro · palco", "full body shot, entire body visible from head to toe including shoes, standing on a "
                              "conference stage holding a microphone, warm stage lights"),
]
# pedidos que nunca se geram (velocidade/condução perigosa, outras pessoas reais, celebridades, marcas de terceiros)
FORBIDDEN = re.compile(
    r"\b(velocidade|acelera\w*|corrida|racing|race|speed\w*|drift\w*|derrapa\w*|burnout|cavalinho|wheelie|"
    r"reckless|perigos\w*|ultrapassag\w*|em fuga|pursuit|chase|celebridade|celebrity|famos[oa]s?|"
    r"ronaldo|messi|elon musk|obama|trump)\b", re.I)


class RostoError(RuntimeError):
    pass


# ------------------------------------------------------------------ ficheiros e estado
def base_dir() -> Path:
    from ..config import DATA_DIR
    d = DATA_DIR / "rosto"
    d.mkdir(parents=True, exist_ok=True)
    return d


def photos_dir() -> Path:
    d = base_dir() / "fotos"
    d.mkdir(parents=True, exist_ok=True)
    return d


def state() -> dict:
    p = base_dir() / "estado.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, ValueError):
        return {}


def chosen_lipsync() -> str:
    """Modelo de lip-sync escolhido pelo David na comparação (vazio = o de omissão)."""
    return state().get("lipsync_escolhido", "")


def set_lipsync(key: str) -> None:
    st = state()
    st["lipsync_escolhido"] = key
    _save(st)


def _save(st: dict) -> None:
    (base_dir() / "estado.json").write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


def photos() -> list[Path]:
    return sorted(p for p in photos_dir().iterdir() if p.suffix.lower() == ".jpg")


def body_photos() -> list[Path]:
    return [p for p in photos() if p.name.split("_", 1)[-1].startswith(BODY_PREFIX)]


def add_photos(files: list[tuple[str, bytes]], body: bool = False) -> tuple[int, list[str]]:
    """Guarda as fotos (convertidas para JPEG, lado maior 1600 px). body=True: fotos de corpo inteiro.
    Devolve (guardadas, erros)."""
    from PIL import Image, ImageOps
    try:
        import pillow_heif  # type: ignore
        pillow_heif.register_heif_opener()
    except ImportError:
        pass
    saved, errors = 0, []
    for name, data in files:
        if len(photos()) >= MAX_PHOTOS:
            errors.append(f"{name}: já há {MAX_PHOTOS} fotos (o máximo)")
            continue
        if Path(name).suffix.lower() not in IMG_EXT:
            errors.append(f"{name}: não é uma foto (JPG, PNG, WEBP ou HEIC)")
            continue
        try:
            img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
        except Exception:  # noqa: BLE001
            errors.append(f"{name}: não consegui abrir a foto")
            continue
        if min(img.size) < 512:
            errors.append(f"{name}: foto pequena demais ({img.size[0]}×{img.size[1]}; mínimo 512 px)")
            continue
        img.thumbnail((1600, 1600))
        stem = re.sub(r"[^a-z0-9]+", "_", Path(name).stem.lower())[:40] or "foto"
        out = photos_dir() / f"{datetime.now():%Y%m%d%H%M%S%f}_{BODY_PREFIX if body else ''}{stem}.jpg"
        img.save(out, "JPEG", quality=92)
        saved += 1
    return saved, errors


def delete_photo(name: str) -> bool:
    p = photos_dir() / Path(name).name
    if p.exists() and p.suffix == ".jpg":
        p.unlink()
        return True
    return False


def ready() -> bool:
    return bool(state().get("lora_url"))


def allowed_account(account_id: str, explicit: bool = False) -> bool:
    return account_id in PERSONAL or explicit


def check_request(text: str) -> None:
    """Recusa cenas proibidas antes de gastar dinheiro."""
    m = FORBIDDEN.search(text or "")
    if m:
        raise RostoError(f"Não gero isto («{m.group(0)}»): nada de velocidade nem condução perigosa, nem outras "
                         f"pessoas reais ou celebridades. Reformula a cena (ex.: carro parado, oficina, palco).")


def framing_text(framing: str | None) -> str:
    return FRAMING.get(framing or DEFAULT_FRAMING, FRAMING[DEFAULT_FRAMING])[1]


CLOSE_WORDS = re.compile(r"\b(close[ -]?ups?|headshots?|portraits?|face|faces|selfie|waist up|knees up|"
                         r"half[ -]body|medium shot|detail)\b", re.I)


def strip_close(text: str) -> str:
    """Tira palavras de plano fechado (ex.: «engine close up»), que contrariam o corpo inteiro."""
    return re.sub(r"\s+,", ",", re.sub(r"\s{2,}", " ", CLOSE_WORDS.sub("", text))).strip(" ,")


def prompt_for(scene: str, framing: str | None = None, tone: str = "") -> str:
    check_request(scene)
    scene = scene.strip().rstrip(".")
    if (framing or DEFAULT_FRAMING) == "corpo":
        # corpo inteiro: SEMPRE o texto do enquadramento (sapatos visíveis), mesmo que a cena diga «full body»
        scene = strip_close(scene)
        frame = f"{framing_text(framing)}, "
    else:
        # cenas que já dizem o enquadramento (ex.: as de teste) não levam outro
        frame = "" if any(w in scene.lower() for w in ("full body", "close-up", "medium shot", "medium-long",
                                                       "portrait")) else f"{framing_text(framing)}, "
    # o enquadramento vem ANTES da cena (o FLUX dá mais peso ao início do pedido)
    from .. import style
    # tom à escolha do David (15/12/2026): «escuro», «claro» ou, sem pedido, o da conta («Escuro premium» = escuro)
    t = style.tone_of(tone)
    look = {"escuro": f", {style.DARK_PROMPT}", "claro": f", {style.LIGHT_PROMPT}",
            "cor": f", {style.COLOR_PROMPT}"}.get(t, "")
    # carros na cena: reforço logo a seguir à cena (o FLUX ignorava às vezes o «sem estrela» do fim do pedido)
    cars = ""
    no_cars = re.search(r"\b(no|without)\s+(cars?|vehicles?)\b|sem\s+carros", scene, re.I)
    if no_cars:      # «sem carros»: o pedido nem fala de carros (falar deles, mesmo a negar, fazia-os aparecer)
        scene = re.sub(r",?\s*\b(no|without)\s+(cars?|vehicles?)\b[^,]*|,?\s*sem\s+carros[^,]*", "", scene,
                       flags=re.I).strip(" ,")
        cars = "completely empty surroundings, bare walls and an empty floor, nothing parked around him, "
    elif re.search(r"\b(car|cars|mercedes|vehicle|vehicles|garage|workshop|grille|suv|sedan|coupe)\b", scene, re.I):
        cars = ("all cars are completely debadged with plain grilles and no emblem, star, logo or lettering "
                "anywhere, ")
    return f"{frame}photo of {TRIGGER}, a portuguese man, {scene}, {cars}{safe_text()}{look}"


# ------------------------------------------------------------------ treino
def trainer_model() -> str:
    return os.environ.get("FAL_MODELO_TREINO", "fal-ai/flux-lora-portrait-trainer")


def image_model() -> str:
    return os.environ.get("FAL_MODELO_IMAGEM", "fal-ai/flux-lora")


def train_cost() -> float:
    return fal.PRICES.get(trainer_model(), {}).get("per_run", 2.40)


def _zip_photos() -> Path:
    out = base_dir() / "fotos_treino.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in photos():
            z.write(p, p.name)
    return out


def public_url(path: Path) -> str:
    """URL que o fal.ai lê: armazenamento do próprio fal.ai (alternativa: /publico/ do Studio)."""
    return fal.upload_file(path)


def train(session=None, upload=public_url) -> dict:
    n = len(photos())
    if n < MIN_PHOTOS:
        raise RostoError(f"Faltam fotos: há {n}, são precisas pelo menos {MIN_PHOTOS} (só do David).")
    est = train_cost()
    fal.check_budget(est)
    st = state()
    st.update(status="a treinar", started=datetime.now().isoformat(timespec="seconds"), photos=n, error="")
    _save(st)
    try:
        url = upload(_zip_photos())
        out = fal.run_queue(trainer_model(), {"images_data_url": url, "trigger_phrase": TRIGGER,
                                              "multiresolution_training": True, "subject_crop": True,
                                              "create_masks": True}, max_wait=3600, session=session)
    except Exception as exc:
        st.update(status="erro", error=str(exc)[:300])
        _save(st)
        raise
    lora = ((out.get("diffusers_lora_file") or {}).get("url")) or ""
    if not lora:
        st.update(status="erro", error="o treino terminou sem ficheiro LoRA")
        _save(st)
        raise RostoError("O treino terminou sem ficheiro LoRA.")
    usd = fal.record("treino do rosto", trainer_model(), est, estimate=est, note=f"{n} fotos")
    local = ""
    try:
        import requests
        data = requests.get(lora, timeout=300).content
        (base_dir() / "rosto_lora.safetensors").write_bytes(data)
        local = str(base_dir() / "rosto_lora.safetensors")
    except Exception:  # noqa: BLE001 — a cópia local é só uma salvaguarda
        pass
    st.update(status="pronto", lora_url=lora, lora_local=local, trained=datetime.now().isoformat(timespec="seconds"),
              train_cost=usd, config_url=(out.get("config_file") or {}).get("url", ""))
    _save(st)
    return st


# ------------------------------------------------------------------ imagens
def image_estimate(n: int, width: int = 1080, height: int = 1350) -> float:
    return fal.image_cost(image_model(), width, height, n)


def generate(scenes: list[str], out_dir: Path, *, width: int = 1080, height: int = 1350, kind: str = "imagem",
             ref: str = "", session=None, download=None, framing: str | None = None,
             scale: float | None = None, tone: str = "") -> tuple[list[Path], list[str], float]:
    """Gera uma imagem por cena com o rosto do David. Devolve (ficheiros, URLs do fal.ai, custo).
    tone: «escuro» | «claro» | "" (o da conta)."""
    from ..progress import stage
    stage("rosto")
    st = state()
    if not st.get("lora_url"):
        raise RostoError("O rosto ainda não está treinado: abre «🧑 O meu rosto», carrega as fotos e treina.")
    prompts = [prompt_for(s, framing, tone) for s in scenes]
    # o FLUX trabalha em múltiplos de 16
    w, h = (width // 16) * 16, (height // 16) * 16
    est = image_estimate(len(prompts), w, h)
    fal.check_budget(est)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths, urls, total = [], [], 0.0
    for i, p in enumerate(prompts):
        # o LoRA de retrato puxa o plano para a cara: no corpo inteiro pesa um pouco menos
        sc = scale if scale is not None else (
            0.85 if ((framing or DEFAULT_FRAMING) == "corpo" or "full body" in scenes[i].lower()) else 1.0)
        out = fal.run_sync(image_model(), {"prompt": p, "loras": [{"path": st["lora_url"], "scale": sc}],
                                           "image_size": {"width": w, "height": h}, "num_images": 1,
                                           "num_inference_steps": 28, "guidance_scale": 3.5,
                                           "output_format": "jpeg", "enable_safety_checker": True},
                           timeout=300, session=session)
        img = (out.get("images") or [{}])[0]
        if not img.get("url"):
            raise RostoError("o fal.ai respondeu sem imagem")
        cost = fal.record(kind, image_model(), fal.image_cost(image_model(), w, h), estimate=est / len(prompts),
                          ref=ref, note=scenes[i][:120])
        total += cost
        dest = out_dir / f"{kind.replace(' ', '_')}_{datetime.now():%H%M%S%f}_{i + 1}.jpg"
        (download or _download)(img["url"], dest)
        paths.append(dest)
        urls.append(img["url"])
    return paths, urls, round(total, 4)


def _download(url: str, dest: Path) -> None:
    import requests
    r = requests.get(url, timeout=300)
    r.raise_for_status()
    dest.write_bytes(r.content)


def test_face(session=None, download=None) -> dict:
    """«Testar o meu rosto»: 6 imagens (oficina, palco, escritório, dentro de um Mercedes parado e 2 de corpo
    inteiro: oficina e palco)."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = base_dir() / "testes" / stamp
    # as 4 primeiras em plano americano; as 2 de corpo inteiro já dizem o enquadramento
    paths, urls, cost = generate([s for _, s in TEST_SCENES], out_dir, width=1024, height=1280, kind="teste do rosto",
                                 session=session, download=download, framing="americano")
    st = state()
    st.setdefault("tests", []).insert(0, {"stamp": stamp, "cost": cost, "files": [p.name for p in paths],
                                          "labels": [lbl for lbl, _ in TEST_SCENES]})
    st["tests"] = st["tests"][:10]
    _save(st)
    return st["tests"][0]
