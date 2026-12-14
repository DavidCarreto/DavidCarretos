"""Rosto do David (fal.ai), vídeo com narração/lip-sync e agente de criação (03/12/2026)."""
import json
import subprocess
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from tests.test_users import _login, _setup_admin, client  # noqa: F401  (fixture)


class _Resp:
    def __init__(self, data, status=200):
        self._d, self.status_code, self.text = data, status, json.dumps(data)

    def json(self):
        return self._d


class FakeFal:
    """Simula o fal.ai: guarda os pedidos (para ver o generate_audio) e responde a imagens, treino e vídeos."""

    def __init__(self):
        self.calls = []

    def request(self, method, url, headers=None, json=None, timeout=None):
        self.calls.append((method, url, json))
        if method == "POST" and url.startswith("https://fal.run/"):
            return _Resp({"images": [{"url": "https://v3.fal.media/img.jpg"}]})
        if method == "POST":                                   # fila
            return _Resp({"request_id": "r1", "status_url": url + "/requests/r1/status",
                          "response_url": url + "/requests/r1"})
        if url.endswith("/status"):
            return _Resp({"status": "COMPLETED"})
        if "trainer" in url:
            return _Resp({"diffusers_lora_file": {"url": "https://v3.fal.media/lora.safetensors"},
                          "config_file": {"url": "https://v3.fal.media/config.json"}})
        return _Resp({"video": {"url": "https://v3.fal.media/clip.mp4"}})

    def get(self, url, timeout=None):
        return _Resp({})


def _jpg(path: Path, size=(800, 1000)):
    from PIL import Image
    Image.new("RGB", size, (120, 90, 60)).save(path, "JPEG")
    return path.read_bytes()


def _video_with_audio(dest: Path, seconds=2):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=gray:s=320x568:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-shortest",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(dest)], check=True)


def _has_audio(path: Path) -> bool:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout
    return bool(out.strip())


@pytest.fixture
def falenv(monkeypatch, tmp_path):
    monkeypatch.setenv("FAL_KEY", "abcd1234-ef56:0123456789abcdef0123")
    monkeypatch.setattr("carretos_social.notify.send", lambda *a, **k: None)
    return tmp_path


def _download_factory(tmp_path):
    def dl(url, dest):
        if url.endswith(".mp4"):
            _video_with_audio(dest)
        else:
            _jpg(dest)
    return dl


def _trained(falenv):
    from carretos_social.media import rosto
    for i in range(15):
        rosto.add_photos([(f"foto{i}.jpg", _jpg(falenv / f"src{i}.jpg"))])
    fake = FakeFal()
    rosto.train(session=fake, upload=lambda p: "https://carretosstudio.duckdns.org/publico/x.zip")
    return fake


# ------------------------------------------------------------------ rosto
def test_photos_need_15_and_training_saves_lora(falenv, monkeypatch):
    from carretos_social.media import fal, rosto
    n, errors = rosto.add_photos([("a.jpg", _jpg(falenv / "a.jpg")), ("b.txt", b"x"),
                                  ("pequena.jpg", _jpg(falenv / "p.jpg", (200, 200)))])
    assert n == 1 and len(errors) == 2
    with pytest.raises(rosto.RostoError):
        rosto.train(session=FakeFal(), upload=lambda p: "u")
    monkeypatch.setattr("requests.get", lambda *a, **k: type("R", (), {"content": b"lora"})())
    for i in range(14):
        rosto.add_photos([(f"f{i}.jpg", _jpg(falenv / f"s{i}.jpg"))])
    fake = FakeFal()
    st = rosto.train(session=fake, upload=lambda p: "https://x/publico/fotos.zip")
    assert st["status"] == "pronto" and st["lora_url"].endswith("lora.safetensors") and st["photos"] == 15
    sub = fake.calls[0]
    assert sub[1] == "https://queue.fal.run/fal-ai/flux-lora-portrait-trainer"
    assert sub[2]["images_data_url"] == "https://x/publico/fotos.zip" and sub[2]["trigger_phrase"] == rosto.TRIGGER
    assert fal.month_spent() == rosto.train_cost()


def test_test_face_generates_4_scenes_with_cost(falenv, monkeypatch):
    from carretos_social.media import fal, rosto
    monkeypatch.setattr("requests.get", lambda *a, **k: type("R", (), {"content": b"lora"})())
    _trained(falenv)
    fake = FakeFal()
    t = rosto.test_face(session=fake, download=_download_factory(falenv))
    assert len(t["files"]) == 6 and t["labels"][3] == "Dentro de um Mercedes parado" and t["cost"] > 0
    assert t["labels"][4:] == ["Corpo inteiro · oficina", "Corpo inteiro · palco"]
    prompts = [c[2]["prompt"] for c in fake.calls]
    assert all(rosto.TRIGGER in p and "no other people" in p and "no visible logos" in p for p in prompts)
    assert "parked" in prompts[3] and "stationary" in prompts[3]
    assert all("from the knees up" in p for p in prompts[:4])                  # plano americano
    assert all("head to toe" in p and "knees up" not in p for p in prompts[4:])  # corpo inteiro
    assert all(c[2]["loras"][0]["path"].endswith("lora.safetensors") for c in fake.calls)


def test_forbidden_scenes_are_refused_before_spending(falenv):
    from carretos_social.media import fal, rosto
    for bad in ("o David a conduzir em alta velocidade", "drifting on a race track", "ao lado do Cristiano Ronaldo"):
        with pytest.raises(rosto.RostoError):
            rosto.check_request(bad)
    assert fal.month_spent() == 0


def test_only_personal_accounts_by_default():
    from carretos_social.media import rosto
    assert rosto.allowed_account("ig_davidcarreto") and rosto.allowed_account("fb_davidpagina")
    assert not rosto.allowed_account("ig_carretosgroup")
    assert rosto.allowed_account("ig_carretosgroup", explicit=True)


def test_framing_in_prompts_and_body_photos(falenv):
    from carretos_social.media import rosto
    assert "head to feet" in rosto.prompt_for("walking in a workshop")              # corpo inteiro por omissão
    assert "waist up" in rosto.prompt_for("at a desk", "meio")
    assert "head and shoulders" in rosto.prompt_for("smiling", "rosto")
    assert rosto.prompt_for("full body shot, on stage", "rosto").count("head and shoulders") == 0
    rosto.add_photos([("a.jpg", _jpg(falenv / "a.jpg"))])
    rosto.add_photos([("b.jpg", _jpg(falenv / "b.jpg")), ("c.jpg", _jpg(falenv / "c.jpg"))], body=True)
    assert len(rosto.photos()) == 3 and len(rosto.body_photos()) == 2


# ------------------------------------------------------------------ vídeo
def test_kling_clip_never_uses_generated_audio(falenv):
    from carretos_social.media import fal, fal_video
    fake = FakeFal()
    out, cost, model = fal_video.clip("https://v3.fal.media/img.jpg", "the man walking calmly in a workshop", 10,
                                      falenv / "c.mp4", session=fake, download=_download_factory(falenv))
    payload = fake.calls[0][2]
    assert payload["generate_audio"] is False and "speeding" in payload["negative_prompt"]
    assert model == fal_video.KLING_V3 and payload["duration"] == "10"
    assert not _has_audio(out)                                    # o som do clipe é retirado
    assert cost == round(0.112 * 10, 4) and fal.month_spent() == cost


def test_kling_fallback_to_older_model_when_v3_missing(falenv):
    from carretos_social.media import fal_video

    class Fake404(FakeFal):
        def request(self, method, url, headers=None, json=None, timeout=None):
            if "/v3/" in url and method == "POST":
                self.calls.append((method, url, json))
                return _Resp({"detail": "Application not found"}, 404)
            return super().request(method, url, headers, json, timeout)
    fake = Fake404()
    _, cost, model = fal_video.clip("https://x/img.jpg", "calm portrait", 7, falenv / "c.mp4", session=fake,
                                    download=_download_factory(falenv))
    assert model == fal_video.KLING_FALLBACK and cost == round(0.07 * 10, 4)
    assert fake.calls[-4][2]["duration"] == "10" and fake.calls[-4][2]["generate_audio"] is False


def test_speeding_clip_refused(falenv):
    from carretos_social.media import fal_video, rosto
    with pytest.raises(rosto.RostoError):
        fal_video.clip("https://x/i.jpg", "car racing at high speed on a highway", 5, falenv / "c.mp4",
                       session=FakeFal())


def test_estimates_shown_before():
    from carretos_social.media import fal_video
    a = fal_video.estimate_narration(10)
    assert a["clipes"] == 2 and a["usd_total"] > 1
    b = fal_video.estimate_lipsync(10)
    assert b["segundos"] == 11 and b["usd_total"] > 1
    assert fal_video.estimate_lipsync(40)["segundos"] == 15


def _elevenlabs(monkeypatch):
    from carretos_social.media import voice
    monkeypatch.setattr(voice, "narrator", lambda name, test=False: {"engine": "elevenlabs", "voice_id": "x"})


def test_narration_video_uses_account_voice_and_silent_clips(falenv, monkeypatch):
    from carretos_social.config import account
    from carretos_social.media import fal_video, rosto
    monkeypatch.setattr("requests.get", lambda *a, **k: type("R", (), {"content": b"lora"})())
    _trained(falenv)
    _elevenlabs(monkeypatch)
    acc = account("ig_davidcarreto")
    sb = {"title": "Risco", "caption": "c", "hashtags": [], "scenes": [
        {"type": "hook", "title": "Arriscar", "voiceover": "Arriscar faz parte.", "visual": "standing in a workshop"},
        {"type": "text", "title": "Medo", "voiceover": "O medo não paga contas.", "visual": "office desk"},
        {"type": "cta", "title": "Segue", "voiceover": "Segue para mais.", "visual": "on stage"}]}
    seen = {}

    def make_video(storyboard, out_dir, **kw):
        seen.update(kw, scenes=storyboard["scenes"])
        return {"video": str(falenv / "final.mp4"), "cover_frame": None, "duration": 10.0, "title": "Risco"}
    fake = FakeFal()
    res = fal_video.narration_video(acc, "risco no negócio", 10, falenv / "out", storyboard=sb, session=fake,
                                    download=_download_factory(falenv), make_video=make_video)
    assert seen["narration"] is True and seen["narrator"] == acc.narrator
    assert all(Path(s["media_path"]).exists() and not _has_audio(Path(s["media_path"])) for s in seen["scenes"])
    kling = [c for c in fake.calls if c[0] == "POST" and "kling" in c[1]]
    assert len(kling) == 2 and all(c[2]["generate_audio"] is False for c in kling)
    assert all("head to toe" in c[2]["prompt"] for c in kling)                  # corpo inteiro por omissão
    imgs = [c for c in fake.calls if c[0] == "POST" and "flux-lora" in c[1] and "trainer" not in c[1]]
    assert all("head to feet" in c[2]["prompt"] for c in imgs) and res["framing"] == "corpo"
    assert res["fal_cost"] > 0


def test_narration_refused_without_elevenlabs_voice(falenv, monkeypatch):
    from carretos_social.config import account
    from carretos_social.media import fal_video, voice
    monkeypatch.setattr(voice, "narrator", lambda name, test=False: {"engine": "piper"})
    with pytest.raises(fal_video.VideoGenError) as e:
        fal_video.narration_video(account("ig_davidcarreto"), "x", 10, falenv, storyboard={"scenes": []})
    assert "ElevenLabs" in str(e.value)


def test_lipsync_uses_elevenlabs_audio_track(falenv, monkeypatch):
    from carretos_social.config import account
    from carretos_social.media import fal_video, voice
    monkeypatch.setattr("requests.get", lambda *a, **k: type("R", (), {"content": b"lora"})())
    _trained(falenv)
    _elevenlabs(monkeypatch)

    def speak(text, out, speed=1.0, narrator_name=None, test=False):
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=3",
                        str(out)], check=True)
        return 3.0
    monkeypatch.setattr(voice, "speak", speak)
    rendered = {}

    def render_final(src, dest, opts):
        rendered.update(src=src, subs=opts.subtitles)
        Path(dest).write_bytes(Path(src).read_bytes())
    fake = FakeFal()
    res = fal_video.lipsync_video(account("ig_davidcarreto"), "Arriscar é parte do caminho.", falenv / "o",
                                  session=fake, download=_download_factory(falenv),
                                  upload=lambda p: "https://x/publico/voz.wav", render_final=render_final,
                                  framing="corpo")          # corpo inteiro no lip-sync passa a plano americano
    sub = [c for c in fake.calls if c[0] == "POST" and "ai-avatar" in c[1]][0]
    assert sub[2]["audio_url"] == "https://x/publico/voz.wav"
    img = [c for c in fake.calls if c[0] == "POST" and c[1].startswith("https://fal.run/")][0]
    assert "knees up" in img[2]["prompt"] and res["framing"] == "americano"
    assert _has_audio(Path(rendered["src"])) and rendered["subs"][0]["text"].startswith("Arriscar")
    assert res["fal_cost"] > 0 and res["duration"] == 4.0


def test_lipsync_max_15_seconds(falenv, monkeypatch):
    from carretos_social.config import account
    from carretos_social.media import fal_video, voice
    _elevenlabs(monkeypatch)

    def speak(text, out, speed=1.0, narrator_name=None, test=False):
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=22050:cl=mono", "-t", "16",
                        str(out)], check=True)
        return 16.0
    monkeypatch.setattr(voice, "speak", speak)
    with pytest.raises(fal_video.VideoGenError):
        fal_video.lipsync_video(account("ig_davidcarreto"), "frase longa", falenv / "o", session=FakeFal())


def test_budget_blocks_generation_with_clear_message(falenv, monkeypatch):
    from carretos_social.media import fal, fal_video
    monkeypatch.setenv("FAL_TETO_USD", "60")
    fal.record("simulação", "fal-ai/flux-lora", 60)
    with pytest.raises(fal.BudgetError) as e:
        fal_video.clip("https://x/i.jpg", "calm portrait", 5, falenv / "c.mp4", session=FakeFal())
    assert "Geração bloqueada" in str(e.value) and "teto" in str(e.value)


def test_ai_label_on_youtube_and_caption(monkeypatch):
    from carretos_social.cli import _with_ai_label
    assert _with_ai_label("Olá").endswith("Conteúdo gerado com IA")
    assert _with_ai_label("Olá\n\nConteúdo gerado com IA").count("Conteúdo gerado com IA") == 1


# ------------------------------------------------------------------ página
def test_rosto_page(client, falenv):  # noqa: F811
    _setup_admin(client)
    _login(client, "david", "segredo123")
    page = client.get("/rosto").text
    assert "O meu rosto" in page and "0 de 15–25" in page and "Testar o meu rosto" in page
    assert "Enquadramento" in page and "Corpo inteiro" in page and "fotos de corpo inteiro" in page
    files = [("fotos", (f"f{i}.jpg", _jpg(falenv / f"u{i}.jpg"), "image/jpeg")) for i in range(3)]
    r = client.post("/rosto/fotos", files=files, follow_redirects=False)
    assert r.status_code == 303 and "3+foto" in r.headers["location"].replace("%20", "+")
    assert "3 de 15–25 · 0 de corpo inteiro" in client.get("/rosto").text
    files = [("fotos", ("corpo.jpg", _jpg(falenv / "corpo.jpg"), "image/jpeg"))]
    client.post("/rosto/fotos", files=files, data={"tipo": "corpo"}, follow_redirects=False)
    assert "4 de 15–25 · 1 de corpo inteiro" in client.get("/rosto").text
    r = client.post("/rosto/treinar", follow_redirects=False)
    assert "erro=" in r.headers["location"]                       # faltam fotos


# ------------------------------------------------------------------ agente
def test_agent_system_prompt_has_date_voice_and_studio(client):  # noqa: F811
    from carretos_social.web import assistant, users
    _setup_admin(client)
    me = users.load(1)
    text = assistant._system(me, datetime(2026, 12, 2, 15, 30, tzinfo=ZoneInfo("Europe/Lisbon")))
    assert "quarta-feira, 02/12/2026, 15:30 (hora de Lisboa)" in text
    assert "voz clonada" in text and "nunca digas que não clona vozes" in text
    assert "não sei para que fui criado" in text and "fal.ai" in text and "Pendentes" in text   # 14/12: criar e aprovar juntos
    assert "ig_davidcarreto" in text and "voz dos vídeos:" in text


def test_agent_tools_cover_requests():
    from carretos_social.web import assistant
    names = {t.name for t in assistant.TOOLS}
    assert {"analisar_conta", "criar_carrossel", "criar_com_rosto", "editar_video_gravado", "criar_video",
            "planear_semana"} <= names


def test_analisar_conta_top_views_and_engagement(client):  # noqa: F811
    from carretos_social.db import connect, upsert_metric
    from carretos_social.web import assistant, users
    _setup_admin(client)
    assistant._USER.set(users.load(1))
    day = datetime.now().strftime("%Y-%m-%d")
    with connect() as conn:
        for i in range(12):
            upsert_metric(conn, **{"account_id": "ig_davidcarreto", "remote_id": f"m{i}", "published_at": day + "T10:00:00",
                                                     "format": "reel", "caption": f"post {i}", "views": i * 100,
                                                     "reach": i * 100 or 1, "likes": 12 - i, "comments": 0,
                                                     "shares": 0, "saves": 0})
    out = json.loads(assistant.analisar_conta.call({"conta": "ig_davidcarreto"}))
    assert len(out["top10_visualizacoes"]) == 10 and out["top10_visualizacoes"][0]["visualizacoes"] == 1100
    assert out["top10_envolvimento"][0]["texto"] != out["top10_visualizacoes"][0]["texto"]


def test_rosto_tool_shows_estimate_before(client, falenv, monkeypatch):  # noqa: F811
    from carretos_social.web import assistant, users
    monkeypatch.setattr("requests.get", lambda *a, **k: type("R", (), {"content": b"lora"})())
    _trained(falenv)
    _setup_admin(client)
    assistant._USER.set(users.load(1))
    out = assistant.rosto_request("ig_davidcarreto", "carrossel", "delegar", slides=6)
    assert out.startswith("Custo estimado:") and "confirmado=true" in out
    out = assistant.rosto_request("ig_carretosgroup", "imagem", "oficina")
    assert "não é uma conta pessoal" in out
    from carretos_social.db import connect
    with connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0
    out = assistant.rosto_request("ig_davidcarreto", "carrossel", "delegar", slides=6, confirmado=True)
    assert "Tarefa #" in out


def test_planear_ate_5_semanas(client):  # noqa: F811
    from carretos_social.db import connect
    from carretos_social.web import assistant, users
    _setup_admin(client)
    assistant._USER.set(users.load(1))
    out = assistant.planear_semana.call({"semanas": 5, "contas": "ig_davidcarreto"})
    assert "5 semana(s)" in out
    with connect() as conn:
        args = json.loads(conn.execute("SELECT args FROM jobs WHERE kind='plan'").fetchone()[0])
    assert args[:2] == ["--days", "35"]
