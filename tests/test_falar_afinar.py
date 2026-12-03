"""Afinação do «Eu a falar» (03/12/2026, depois do 7751724): comparação de modelos de lip-sync com boca natural,
voz a 1,0, duração pedida, mesma cara em todos os planos, rótulo «eu a falar», custos e factos confirmados."""
import json
import subprocess
from pathlib import Path

import pytest

from tests.test_rosto_video import (FakeFal, _Resp, _download_factory, _elevenlabs, _trained,  # noqa: F401
                                    falenv)
from tests.test_users import _login, _setup_admin, client  # noqa: F401  (fixture)


def _speak(monkeypatch, record=None):
    from carretos_social.media import voice

    def speak(text, out, speed=1.0, narrator_name=None, test=False):
        if record is not None:
            record.append(speed)
        secs = round(len(text.split()) / 2.6 / speed, 2)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency=220:duration={secs}",
                        str(out)], check=True)
        return secs
    monkeypatch.setattr(voice, "speak", speak)


def _env(falenv, monkeypatch):
    monkeypatch.setattr("requests.get", lambda *a, **k: type("R", (), {"content": b"lora"})())
    _trained(falenv)
    from carretos_social.media import voice
    monkeypatch.setattr(voice, "narrator", lambda name, test=False: {"engine": "elevenlabs", "voice_id": "x",
                                                                     "speed": 1.1})


def test_compare_three_image_models_same_image_and_audio(falenv, monkeypatch):  # noqa: F811
    from carretos_social.config import account
    from carretos_social.media import fal_video
    _env(falenv, monkeypatch)
    speeds = []
    _speak(monkeypatch, speeds)
    fake = FakeFal()
    res = fal_video.compare_lipsync(account("ig_davidcarreto"), "Arriscar faz parte de crescer. " * 3, falenv / "o",
                                    session=fake, download=_download_factory(falenv),
                                    upload=lambda p: f"https://x/{Path(p).name}",
                                    render_final=lambda s, d, o: Path(d).write_bytes(Path(s).read_bytes()))
    posts = [c for c in fake.calls if c[0] == "POST"]
    assert len([c for c in posts if c[1].startswith("https://fal.run/")]) == 1         # a mesma imagem
    assert not [c for c in posts if "sync-lipsync" in c[1]]                          # o Sync só recebe vídeo real
    avatar = [c[2] for c in posts if "ai-avatar" in c[1]][0]
    omni = [c[2] for c in posts if "omnihuman" in c[1]][0]
    fabric = [c[2] for c in posts if "fabric" in c[1]][0]
    assert avatar["audio_url"] == omni["audio_url"] == fabric["audio_url"]
    assert "subtle natural lip movements" in avatar["prompt"] and "mouth only slightly open" in omni["prompt"]
    assert [r["key"] for r in res["results"]] == ["kling_avatar", "omnihuman", "fabric"]
    assert speeds[0] == pytest.approx(1 / 1.1, abs=0.001) and speeds[1] == 1.0
    assert res["speech_10"] > res["speech_11"]


def test_optional_params_retried_without_on_422(monkeypatch):
    from carretos_social.media import fal, fal_video
    calls = []

    def run_queue(model, payload, **kw):
        calls.append(payload)
        if "prompt" in payload:
            raise fal.FalError("422 Unprocessable: prompt not permitted")
        return {"video": {"url": "https://x/v.mp4"}}
    monkeypatch.setattr(fal, "run_queue", run_queue)
    res, model = fal_video.run_lipsync("omnihuman", "https://x/i.jpg", "https://x/a.wav")
    assert model == fal_video.OMNIHUMAN and len(calls) == 2 and "prompt" not in calls[1]


def test_chosen_model_becomes_default(falenv, monkeypatch):  # noqa: F811
    from carretos_social.media import fal_video, rosto
    assert fal_video.lipsync_model() == fal_video.LIPSYNC and not fal_video.parado_uses_video_model()
    rosto.set_lipsync("omnihuman")
    assert fal_video.lipsync_model() == fal_video.OMNIHUMAN
    assert fal_video.lipsync_v2v_model() == fal_video.LIPSYNC_V2V        # a caminhar precisa de vídeo-para-vídeo
    rosto.set_lipsync("sync_v2_pro")
    assert not fal_video.parado_uses_video_model()                         # foto parada nunca vai para o Sync


def test_sync_refuses_still_image():
    from carretos_social.media import fal_video
    with pytest.raises(fal_video.VideoGenError):
        fal_video.run_lipsync("sync_v2_pro", "https://x/foto.jpg", "https://x/a.wav")


def test_talking_uses_speed_1_one_image_same_lora_and_duration(falenv, monkeypatch):  # noqa: F811
    from carretos_social.config import account
    from carretos_social.media import fal_video
    _env(falenv, monkeypatch)
    speeds = []
    _speak(monkeypatch, speeds)
    script = {"title": "t", "caption": "c", "hashtags": [], "cover_text": "",
              "planos": [{"fala": " ".join(["palavra"] * 19) + ".", "cena": "full body in a workshop",
                          "movimento": "parado"},
                         {"fala": " ".join(["palavra"] * 19) + ".", "cena": "office", "movimento": "a caminhar"}]}
    fake = FakeFal()
    res = fal_video.talking_video(account("ig_davidcarreto"), "x", 20, falenv / "o", script=script, session=fake,
                                  download=_download_factory(falenv), upload=lambda p: f"https://x/{Path(p).name}",
                                  render_final=lambda s, d, o: Path(d).write_bytes(Path(s).read_bytes()))
    imgs = [c[2] for c in fake.calls if c[0] == "POST" and c[1].startswith("https://fal.run/")]
    assert len(imgs) == 1 and imgs[0]["loras"][0]["scale"] == 1.0           # uma imagem, mesma força do LoRA
    assert all(s == pytest.approx(1 / 1.1, abs=0.001) for s in speeds)        # voz a 1,0
    assert 18 <= res["duration"] <= 22                                        # 20 s pedidos (±2 s)
    avatar = [c[2] for c in fake.calls if c[0] == "POST" and "ai-avatar" in c[1]][0]
    assert "subtle natural lip movements" in avatar["prompt"]


def test_plane_seconds_reach_requested_duration():
    from carretos_social.media import fal_video
    secs = fal_video.plane_seconds([7.5, 7.0], ["parado", "a caminhar"], 20)
    assert abs(sum(secs) - 20) <= 2 and secs[1] <= 10
    assert fal_video.plane_seconds([9.0, 9.0], ["parado", "parado"], 20) == [9.8, 9.8]


def test_talking_script_retries_for_length_and_removes_unconfirmed_facts(monkeypatch):
    from carretos_social.config import account
    from carretos_social.content import ai
    monkeypatch.setattr(ai, "verified_facts", lambda *a, **k: ["[Empresa] Oficinas especializadas em Mercedes."])
    short = {"title": "t", "caption": "Desde 2014 temos 4 oficinas em Cacém e Lisboa.", "hashtags": [],
             "cover_text": "", "planos": [{"fala": "Desde 2014 que arrisco. Temos 4 oficinas.", "cena": "x",
                                           "movimento": "parado"},
                                          {"fala": "Mafra abre em março de 2027.", "cena": "y",
                                           "movimento": "a caminhar"}]}
    good = json.loads(json.dumps(short))
    good["planos"][0]["fala"] = " ".join(["arriscar"] * 23) + ". Temos 4 oficinas."
    good["planos"][1]["fala"] = " ".join(["crescer"] * 23) + "."
    prompts = []

    def ask(prompt, schema, **kw):
        prompts.append(prompt)
        return json.loads(json.dumps(short if len(prompts) == 1 else good))
    monkeypatch.setattr(ai, "_ask", ask)
    data = ai.talking_script(account("ig_davidcarreto"), "risco", ["parado", "a caminhar"], 20)
    assert len(prompts) == 2 and "2014" in prompts[1] and "Mafra" in prompts[1]
    assert "oficinas" not in data["planos"][0]["fala"]                      # frase por confirmar não é dita
    assert "[PREENCHER: confirmar «2014»]" in data["caption"]
    assert "[PREENCHER: confirmar «4 oficinas»]" in data["caption"] and "[PREENCHER: confirmar «Cacém»]" in data["caption"]


def test_claims_allowed_when_in_knowledge():
    from carretos_social.content import ai
    facts = ["[Empresa] A Carretos Group tem 4 oficinas abertas: Cacém (sede), Lisboa, Almada e Santarém.",
             "[Empresa] Em 2014 o David Carreto abriu o seu próprio negócio."]
    assert ai.unverified_claims("Desde 2014, 4 oficinas: Cacém, Lisboa, Almada e Santarém.", facts) == []
    assert ai.unverified_claims("Mafra abre em 2027.", facts) == ["2027", "Mafra"]


def test_post_label_and_page_costs(client, falenv):  # noqa: F811
    tpl = Path("carretos_social/web/templates/post.html").read_text(encoding="utf-8")
    assert "'eu a falar' if extra.fal.mode == 'falar'" in tpl
    _setup_admin(client)
    _login(client, "david", "segredo123")
    page = client.get("/rosto").text
    import re
    assert re.search(r"Sempre a caminhar \(~\d+\.\d\d USD", page)
    assert "Comparação de lip-sync" in page and "Comparar 3 modelos" in page


def test_compare_command_creates_three_undated_drafts(client, falenv, monkeypatch, tmp_path):  # noqa: F811
    from carretos_social import cli
    from carretos_social.db import connect, get_post
    from carretos_social.media import fal_video, image_gen, rosto
    vids = []
    for k in fal_video.COMPARE_DEFAULT:
        v = tmp_path / f"{k}.mp4"
        v.write_bytes(b"x")
        vids.append(v)
    img = tmp_path / "i.jpg"
    img.write_bytes(b"x")
    monkeypatch.setattr(rosto, "allowed_account", lambda *a: True)
    monkeypatch.setattr(image_gen, "cover", lambda src, text, dest, size=None: Path(dest).write_bytes(b"c") or dest)
    monkeypatch.setattr(fal_video, "compare_lipsync", lambda acc, phrase, out, keys=None: {
        "results": [{"key": k, "label": fal_video.LIPSYNC_MODELS[k]["label"], "model": fal_video.LIPSYNC_MODELS[k]["model"],
                     "video": str(v), "cost": 0.9, "estimate": 0.92} for k, v in zip(fal_video.COMPARE_DEFAULT, vids)],
        "image": str(img), "image_cost": 0.06, "seconds": 8.6, "estimate": {}, "audio_10": str(tmp_path / "a.wav"),
        "audio_11": str(tmp_path / "b.wav"), "speech_10": 8.0, "speech_11": 7.3})
    made = cli.cmd_rosto_comparar(type("A", (), {"account": "ig_davidcarreto", "phrase": "", "models": None})())
    assert len(made) == 3
    with connect() as conn:
        for m in made:
            row = get_post(conn, m["post_id"])
            assert row["status"] == "draft" and row["scheduled_at"] is None and row["title"].startswith("[TESTE]")
            assert json.loads(row["script"])["fal"]["mode"] == "comparar"
    assert [p["key"] for p in rosto.state()["comparacao"]["posts"]] == list(fal_video.COMPARE_DEFAULT)
