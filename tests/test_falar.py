"""«Eu a falar» (03/12/2026): o David diz o guião todo para a câmara, planos até 15 s com lip-sync (parado: avatar;
a caminhar: Kling sem som + lip-sync vídeo-para-vídeo), voz ElevenLabs, legendas no topo, custo antes e depois."""
import subprocess
from pathlib import Path

import pytest

from tests.test_rosto_video import (FakeFal, _download_factory, _elevenlabs, _has_audio, _trained,  # noqa: F401
                                    falenv)


def _speak(monkeypatch):
    from carretos_social.media import voice

    def speak(text, out, speed=1.0, narrator_name=None, test=False):
        secs = round(len(text.split()) / (2.6 * 1.1), 2)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency=220:duration={secs}",
                        str(out)], check=True)
        return secs
    monkeypatch.setattr(voice, "speak", speak)


def test_default_mode_personal_is_falar():
    from carretos_social.cli import default_face_mode
    assert default_face_mode("ig_davidcarreto") == "falar"
    assert default_face_mode("ig_davidcarreto", "narracao") == "narracao"
    assert default_face_mode("ig_carretosgroup") == "narracao"


def test_estimate_talking_two_planes():
    from carretos_social.media import fal_video
    est = fal_video.estimate_talking(20)
    assert est["movimentos"] == ["parado", "a caminhar"] and est["planos"] == 2
    assert est["usd_lipsync"] > 0 and est["usd_video"] > 0 and est["usd_total"] > 2
    assert fal_video.talk_movements(20, "parado") == ["parado", "parado"]


def test_talking_video_two_planes_lipsync(falenv, monkeypatch):  # noqa: F811
    from carretos_social.config import account
    from carretos_social.media import fal, fal_video
    monkeypatch.setattr("requests.get", lambda *a, **k: type("R", (), {"content": b"lora"})())
    _trained(falenv)
    _elevenlabs(monkeypatch)
    _speak(monkeypatch)
    words = " ".join(["palavra"] * 25) + "."
    script = {"title": "Risco", "caption": "Arriscar.", "hashtags": ["#x"], "cover_text": "Arrisca",
              "planos": [{"fala": "Arriscar " + words, "cena": "standing in a workshop", "movimento": "parado"},
                         {"fala": "Crescer " + words, "cena": "in a workshop", "movimento": "a caminhar"}]}
    rendered, sent = {}, []

    def render_final(src, dest, opts):
        rendered.update(src=src, subs=opts.subtitles, top=opts.extra.get("subs_top"))
        Path(dest).write_bytes(Path(src).read_bytes())
    before = fal.month_spent()
    fake = FakeFal()
    res = fal_video.talking_video(account("ig_davidcarreto"), "risco", 20, falenv / "o", script=script,
                                  session=fake, download=_download_factory(falenv),
                                  upload=lambda p: sent.append(Path(p).suffix) or f"https://x/{Path(p).name}",
                                  render_final=render_final)
    posts = [c for c in fake.calls if c[0] == "POST"]
    avatar = [c for c in posts if "ai-avatar" in c[1]]
    kling = [c for c in posts if "kling-video/v3" in c[1]]
    v2v = [c for c in posts if "sync-lipsync" in c[1]]
    assert len(avatar) == 1 and len(kling) == 1 and len(v2v) == 1
    assert kling[0][2]["generate_audio"] is False and "walking" in kling[0][2]["prompt"]
    assert v2v[0][2]["video_url"].endswith(".mp4") and v2v[0][2]["audio_url"].endswith(".wav")
    assert all("knees up" in c[2]["prompt"] for c in posts if c[1].startswith("https://fal.run/"))   # americano
    assert _has_audio(Path(rendered["src"])) and rendered["top"] is True
    assert len(rendered["subs"]) == 2 and rendered["subs"][1]["start"] > rendered["subs"][0]["end"]
    assert 18 <= res["duration"] <= 22
    spent = fal.month_spent() - before
    assert spent == pytest.approx(res["fal_cost"], abs=0.001)
    assert abs(res["fal_cost"] - res["fal_estimate"]["usd_total"]) < 0.5        # real próximo do estimado
    assert res["voice"] == account("ig_davidcarreto").narrator


def test_talking_plane_too_long_refused(falenv, monkeypatch):  # noqa: F811
    from carretos_social.config import account
    from carretos_social.media import fal_video
    monkeypatch.setattr("requests.get", lambda *a, **k: type("R", (), {"content": b"lora"})())
    _trained(falenv)
    _elevenlabs(monkeypatch)
    _speak(monkeypatch)
    script = {"planos": [{"fala": " ".join(["palavra"] * 40), "cena": "x", "movimento": "a caminhar"}]}
    with pytest.raises(fal_video.VideoGenError) as e:
        fal_video.talking_video(account("ig_davidcarreto"), "x", 10, falenv / "o", script=script, session=FakeFal(),
                                download=_download_factory(falenv), upload=lambda p: "https://x/a",
                                render_final=lambda *a: None)
    assert "Encurta" in str(e.value)


def test_phrase_split_by_sentences():
    from carretos_social.media import fal_video
    out = fal_video._split_phrase("Um. Dois. Três. Quatro.", ["parado", "a caminhar"])
    assert out == ["Um. Dois.", "Três. Quatro."]


def test_agent_proposes_falar_for_personal(monkeypatch, falenv):  # noqa: F811
    from carretos_social.media import fal, rosto
    from carretos_social.web import assistant
    monkeypatch.setattr(assistant, "_deny", lambda *a: None)
    monkeypatch.setattr(rosto, "ready", lambda: True)
    out = assistant.rosto_request("ig_davidcarreto", "video", "risco no negócio", segundos=20)
    assert "vídeos base" in out and "narração" in out and "USD" in out          # sem vídeos base: alternativas
    out = assistant.rosto_request("ig_davidcarreto", "video", "risco no negócio", segundos=20, modo="falar_foto")
    assert "Eu a falar" in out and "Custo estimado" in out
    assert fal.configured()
    assert "Eu a falar" in assistant.STUDIO or "EU A FALAR" in assistant.STUDIO
