"""Correções de 03/12/2026 (depois do 1aaeff5): lip-sync nunca abaixo de 3 s, corpo inteiro sem texto a tapar e
custo real = estimado, locução nos vídeos com o rosto, contas pessoais só com material do David, rascunhos sem
data, legendas sem 24/7 nem números inventados, teto com 2 casas decimais."""
import subprocess
from pathlib import Path

import pytest

from tests.test_rosto_video import (FakeFal, _download_factory, _elevenlabs, _has_audio, _trained,  # noqa: F401
                                    falenv)
from tests.test_users import _login, _setup_admin, client  # noqa: F401  (fixture)


def _duration(path: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True).stdout
    return float(out.strip())


def test_lipsync_short_phrase_never_below_3s(falenv, monkeypatch):  # noqa: F811
    from carretos_social.config import account
    from carretos_social.media import fal_video, voice
    monkeypatch.setattr("requests.get", lambda *a, **k: type("R", (), {"content": b"lora"})())
    _trained(falenv)
    _elevenlabs(monkeypatch)

    def speak(text, out, speed=1.0, narrator_name=None, test=False):
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=1.5",
                        str(out)], check=True)
        return 1.5
    monkeypatch.setattr(voice, "speak", speak)
    sent, rendered = {}, {}

    def upload(p):
        sent["wav"] = Path(p)
        return "https://x/publico/voz.wav"

    def render_final(src, dest, opts):
        rendered.update(subs=opts.subtitles)
        Path(dest).write_bytes(Path(src).read_bytes())
    res = fal_video.lipsync_video(account("ig_davidcarreto"), "Arrisca.", falenv / "o", session=FakeFal(),
                                  download=_download_factory(falenv), upload=upload, render_final=render_final)
    assert res["duration"] >= 3.5
    assert _duration(sent["wav"]) >= 3.4                       # áudio com pausa antes e depois (respiração)
    sub = rendered["subs"][0]
    assert sub["start"] > 0.3 and sub["end"] == pytest.approx(sub["start"] + 1.5)
    assert fal_video.estimate_lipsync(1.5)["segundos"] >= 4      # a estimativa conta com a pausa


def test_full_body_no_text_over_body_and_cost_matches_estimate(falenv, monkeypatch):  # noqa: F811
    from carretos_social.config import account
    from carretos_social.media import fal, fal_video
    monkeypatch.setattr("requests.get", lambda *a, **k: type("R", (), {"content": b"lora"})())
    _trained(falenv)
    _elevenlabs(monkeypatch)
    acc = account("ig_davidcarreto")
    sb = {"title": "R", "caption": "c", "hashtags": [], "scenes": [
        {"type": "hook", "title": "Arriscar", "voiceover": "Arriscar faz parte do caminho todo.", "visual": "x"},
        {"type": "stat", "title": "1164", "value": "1164", "voiceover": "Muitos clientes.", "visual": "y"},
        {"type": "cta", "title": "Segue", "voiceover": "Segue para mais.", "visual": "z"}]}
    seen = {}

    def make_video(storyboard, out_dir, **kw):
        seen.update(kw, scenes=storyboard["scenes"])
        return {"video": str(falenv / "final.mp4"), "cover_frame": None, "duration": 12.0}
    before = fal.month_spent()
    fake = FakeFal()
    res = fal_video.narration_video(acc, "risco", 12, falenv / "out", storyboard=sb, session=fake,
                                    download=_download_factory(falenv), make_video=make_video, framing="corpo")
    est = res["fal_estimate"]
    assert all(s["type"] == "media" and s["title"] == "" for s in seen["scenes"]) and seen["subs_top"] is True
    kling = [c[2] for c in fake.calls if c[0] == "POST" and "kling" in c[1]]
    assert len(kling) == est["clipes"]
    assert all(k["aspect_ratio"] == "9:16" and k["duration"] == str(est["segundos_por_clipe"]) for k in kling)
    assert round(fal.month_spent() - before, 2) == pytest.approx(est["usd_total"], abs=0.01)   # real = estimado
    assert res["voice"] == acc.narrator


def test_full_body_prompt_has_no_close_up_words():
    from carretos_social.media import rosto
    p = rosto.prompt_for("close-up of hands on a mercedes engine", "corpo")
    assert p.startswith("wide full-length shot") and "close-up" not in p and "head to feet" in p


def test_face_video_draft_shows_voice_line():
    import inspect
    from carretos_social import cli
    src = inspect.getsource(cli.create_face_post)
    assert 'extra["locucao"] = _voice_used(acc.narrator)' in src


def test_new_drafts_have_no_date_unless_asked():
    from carretos_social import cli
    assert cli._when(None, "ig_davidcarreto", None) is None
    assert cli._when(None, "ig_davidcarreto", "2030-01-01T10:00").startswith("2030-01-01T10:00")


def test_own_media_includes_real_face_photos(monkeypatch, tmp_path):
    from carretos_social.media import stock
    lib, fotos = tmp_path / "lib", tmp_path / "rosto" / "fotos"
    lib.mkdir()
    fotos.mkdir(parents=True)
    (fotos / "foto_01.jpg").write_bytes(b"x")
    monkeypatch.setattr(stock, "own_dirs", lambda: [lib, fotos])
    assert [p.name for p in stock.own_media()] == ["foto_01.jpg"]


def test_personal_video_without_own_media_offers_face_ai(monkeypatch):
    from carretos_social import cli
    from carretos_social.config import account
    from carretos_social.media import stock
    monkeypatch.setattr(stock, "own_media", lambda kind="any": [])
    with pytest.raises(SystemExit) as e:
        cli._require_own_media(account("ig_davidcarreto"), 35)
    msg = str(e.value)
    assert "Não criei o vídeo" in msg and "rosto do David por IA" in msg and "USD" in msg


def test_agent_create_video_checks_own_media(monkeypatch):
    from carretos_social.media import stock
    from carretos_social.web import assistant
    monkeypatch.setattr(stock, "own_media", lambda kind="any": [])
    monkeypatch.setattr(assistant, "_deny", lambda *a: None)
    called = []
    monkeypatch.setattr(assistant.jobs, "enqueue", lambda *a, **k: called.append(a) or 1)
    out = assistant.criar_video.call({"conta": "ig_davidcarreto", "tema": "risco"})
    assert "criar_com_rosto" in out and called == []


def test_captions_never_suggest_24_7():
    from carretos_social.content import ai
    out = ai.scrub_always_open({"caption": "Especialistas em Mercedes. Marcas sem esperas, a qualquer hora.\nMarca já.",
                                "scenes": [{"voiceover": "Atendemos 24/7."}, {"voiceover": "Diagnóstico rápido."}]})
    assert out["caption"] == "Especialistas em Mercedes.\nMarca já."
    assert out["scenes"][0]["voiceover"] == "" and out["scenes"][1]["voiceover"] == "Diagnóstico rápido."
    assert "24/7" in ai.FIXED_RULES or "24/7" in ai._system()


def test_no_invented_numbers():
    from carretos_social.content import ai
    sb = {"caption": "Já reparámos 1164 carros desde 2010. Revisão do C 220 a cada 15 000 km. Temos 3 oficinas.",
          "cover_text": "1164 carros",
          "scenes": [{"type": "stat", "value": "1164", "title": "1164 carros"},
                     {"type": "stat", "value": "3", "title": "oficinas"}]}
    out = ai.guard_numbers(sb, ["A Carretos Group tem 3 oficinas."])
    assert out["scenes"][0]["type"] == "text" and out["scenes"][0]["value"] == "" and "1164" not in out["scenes"][0]["title"]
    assert out["scenes"][1]["type"] == "stat" and out["scenes"][1]["value"] == "3"        # confirmado
    assert "[PREENCHER: confirmar «1164»]" in out["caption"] and "[PREENCHER: confirmar «2010»]" in out["caption"]
    assert "C 220" in out["caption"] and "15 000 km" in out["caption"] and "1164" not in out["cover_text"]


def test_config_cap_two_decimals(client, monkeypatch):  # noqa: F811
    monkeypatch.setenv("FAL_TETO_USD", "4,65")
    _setup_admin(client)
    _login(client, "david", "segredo123")
    page = client.get("/configurar").text
    assert "4.65 USD" in page and "Teto mensal: <b>5 USD" not in page


# ------------------------------------------------------------------ afinações depois do 67c3490
def test_full_body_every_clip_keeps_feet(falenv, monkeypatch):  # noqa: F811
    from carretos_social.config import account
    from carretos_social.media import fal_video
    monkeypatch.setattr("requests.get", lambda *a, **k: type("R", (), {"content": b"lora"})())
    _trained(falenv)
    _elevenlabs(monkeypatch)
    sb = {"title": "R", "caption": "c", "hashtags": [], "scenes": [
        {"type": "hook", "title": "A", "voiceover": "Arriscar faz parte do caminho.", "visual": "full body walking"},
        {"type": "text", "title": "B", "voiceover": "O medo não paga contas.",
         "visual": "sitting at a desk, close-up of hands"},
        {"type": "cta", "title": "C", "voiceover": "Segue para mais.", "visual": "sitting in the driver's seat of a car"}]}
    fake = FakeFal()
    fal_video.narration_video(account("ig_davidcarreto"), "risco", 18, falenv / "out", storyboard=sb, session=fake,
                              download=_download_factory(falenv), framing="corpo",
                              make_video=lambda sb, out, **kw: {"video": "v.mp4", "cover_frame": None})
    imgs = [c[2]["prompt"] for c in fake.calls if c[0] == "POST" and "flux-lora" in c[1] and "trainer" not in c[1]]
    kling = [c[2] for c in fake.calls if c[0] == "POST" and "kling" in c[1]]
    assert len(imgs) == len(kling) == 3
    assert all(p.startswith("wide full-length shot") and "shoes" in p for p in imgs)       # todos, também o 2.º
    assert all("sitting" not in p and "close-up" not in p for p in imgs)
    assert all("no camera movement" in k["prompt"] and "cropped feet" in k["negative_prompt"] for k in kling)


def test_requested_duration_padding():
    from carretos_social.media.creator import pad_durations
    d = pad_durations([3.0] * 7, 30)                  # 21 s de voz para 30 s pedidos
    assert abs(sum(d) - 30) <= 2
    assert pad_durations([5.0] * 6, 30) == [5.0] * 6   # já certo: não mexe
    assert pad_durations([3.0], None) == [3.0]


def test_storyboard_retries_when_too_short(monkeypatch):
    from carretos_social.config import account
    from carretos_social.content import ai
    short = {"title": "t", "caption": "c", "hashtags": [], "cover_text": "x",
             "scenes": [{"type": "hook", "voiceover": " ".join(["palavra"] * 50)}]}
    right = {**short, "scenes": [{"type": "hook", "voiceover": " ".join(["palavra"] * ai.target_words(30))}]}
    prompts = []

    def ask(prompt, schema, **kw):
        prompts.append(prompt)
        return json_copy(short if len(prompts) == 1 else right)
    monkeypatch.setattr(ai, "_ask", ask)
    sb = ai.storyboard(account("ig_davidcarreto"), "liderança", 30)
    assert len(prompts) == 2 and f"{ai.target_words(30)} palavras" in prompts[0]
    assert ai.voiceover_words(sb) == ai.target_words(30)


def json_copy(d):
    import json
    return json.loads(json.dumps(d))


def test_create_for_passes_requested_duration():
    import inspect
    from carretos_social import cli
    assert "target_seconds=seconds" in inspect.getsource(cli._create_for)
