"""Vídeos base do David (03/12/2026): segmentos de 5–15 s (só ele, de frente, luz, a falar, sem cortes, sem
logótipos), 9:16, aprovação, e «Eu a falar» com lip-sync vídeo-para-vídeo sobre eles."""
import json
import subprocess
from pathlib import Path

import pytest

from tests.test_rosto_video import FakeFal, _download_factory, _elevenlabs, falenv  # noqa: F401
from tests.test_users import _login, _setup_admin, client  # noqa: F401  (fixture)


def _video(dest: Path, parts=(("gray", 10), ("blue", 6)), size="1080x1920", audio=True):
    inputs, filt = [], []
    for i, (c, d) in enumerate(parts):
        inputs += ["-f", "lavfi", "-i", f"color=c={c}:s={size}:d={d}:r=30"]
        filt.append(f"[{i}:v]")
    total = sum(d for _, d in parts)
    cmd = ["ffmpeg", "-y", "-v", "error", *inputs]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=300:duration={total}"]
    cmd += ["-filter_complex", "".join(filt) + f"concat=n={len(parts)}:v=1:a=0[v]", "-map", "[v]"]
    if audio:
        cmd += ["-map", f"{len(parts)}:a"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(dest)]
    subprocess.run(cmd, check=True)
    return dest


def _good_faces(monkeypatch):
    from carretos_social.media import base_videos
    monkeypatch.setattr(base_videos, "frame_quality", lambda p: {"faces": 1, "size": 0.3, "face_brightness": 120,
                                                                 "sharpness": 100, "cx": 0.5, "cy": 0.4})


def _ok(seg, secs):
    return {"pessoas": 1, "rosto_de_frente": True, "logotipos_terceiros": False, "logotipos": "", "luz_boa": True,
            "a_falar": True, "nota": "bom"}


def test_segments_split_at_camera_cut_and_9x16(falenv, monkeypatch, tmp_path):  # noqa: F811
    from carretos_social.media import base_videos
    _good_faces(monkeypatch)
    v = base_videos.add_video(_video(tmp_path / "carro.mp4"), "carro.mp4")
    res = base_videos.analyze(v["id"], check=_ok)
    durs = sorted(round(s["duration"]) for s in res["segments"])
    assert durs == [6, 10] or durs == [5, 10] or durs == [5, 9] or durs == [6, 9]     # cortado no corte de câmara
    assert all(5 <= s["duration"] <= 15 and s["status"] == "pendente" for s in res["segments"])
    seg = base_videos.base_dir() / "segmentos" / res["segments"][0]["file"]
    info = base_videos.probe(seg)
    assert (info["width"], info["height"]) == (1080, 1920) and not info["has_audio"]   # 9:16 e sem som


def test_horizontal_cropped_to_face_and_low_res_refused(falenv, monkeypatch, tmp_path):  # noqa: F811
    from carretos_social.media import base_videos
    _good_faces(monkeypatch)
    v = base_videos.add_video(_video(tmp_path / "h.mp4", (("gray", 7),), size="1280x720"), "h.mp4")
    assert v["orientation"] == "horizontal"
    res = base_videos.analyze(v["id"], check=_ok)
    seg = base_videos.base_dir() / "segmentos" / res["segments"][0]["file"]
    assert base_videos.probe(seg)["width"] == 1080
    assert "crop=404:720:" in base_videos.crop_filter({"width": 1280, "height": 720}, 0.5)
    low = base_videos.add_video(_video(tmp_path / "l.mp4", (("gray", 6),), size="640x360"), "l.mp4")
    assert low["status"] == "recusado" and "720p" in low["nota"]


def test_logos_excluded_and_cannot_be_approved(falenv, monkeypatch, tmp_path):  # noqa: F811
    from carretos_social.media import base_videos
    _good_faces(monkeypatch)
    v = base_videos.add_video(_video(tmp_path / "yt.mp4", (("gray", 8),)), "yt.mp4")
    res = base_videos.analyze(v["id"], check=lambda s, t: {**_ok(s, t), "logotipos_terceiros": True,
                                                            "logotipos": "marca na camisola"})
    seg = res["segments"][0]
    assert seg["status"] == "excluido" and "logótipos" in seg["nota"]
    with pytest.raises(base_videos.BaseVideoError):
        base_videos.set_status(seg["id"], "aprovado")


def test_no_face_or_no_speech_gives_no_segments(falenv, monkeypatch, tmp_path):  # noqa: F811
    from carretos_social.media import base_videos
    monkeypatch.setattr(base_videos, "frame_quality", lambda p: {"faces": 0})
    v = base_videos.add_video(_video(tmp_path / "x.mp4", (("gray", 8),)), "x.mp4")
    assert base_videos.analyze(v["id"], check=_ok)["segments"] == []
    _good_faces(monkeypatch)
    v2 = base_videos.add_video(_video(tmp_path / "m.mp4", (("gray", 8),), audio=False), "m.mp4")
    assert base_videos.analyze(v2["id"], check=_ok)["segments"] == []
    assert "não tem som" in next(x for x in base_videos.index()["videos"] if x["id"] == v2["id"])["nota"]


def test_sequence_never_repeats_consecutively():
    from carretos_social.media import base_videos
    segs = [{"id": "a", "duration": 6}, {"id": "b", "duration": 5}, {"id": "c", "duration": 7}]
    seq = base_videos.pick_sequence(16, "c", segs)
    ids = ["c"] + [s["id"] for s in seq]
    assert all(x != y for x, y in zip(ids, ids[1:])) and sum(s["duration"] for s in seq) >= 16
    with pytest.raises(base_videos.BaseVideoError):
        base_videos.pick_sequence(9, None, [{"id": "a", "duration": 6}])


def test_base_talking_video_lipsync_on_real_video(falenv, monkeypatch, tmp_path):  # noqa: F811
    from carretos_social.config import account
    from carretos_social.media import base_videos, fal, fal_video, voice
    _good_faces(monkeypatch)
    _elevenlabs(monkeypatch)
    v = base_videos.add_video(_video(tmp_path / "carro.mp4", (("gray", 9), ("blue", 8))), "carro.mp4")
    for s in base_videos.analyze(v["id"], check=_ok)["segments"]:
        base_videos.set_status(s["id"], "aprovado")
    speeds = []

    def speak(text, out, speed=1.0, narrator_name=None, test=False):
        speeds.append(speed)
        secs = round(len(text.split()) / 2.6, 2)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency=220:duration={secs}",
                        str(out)], check=True)
        return secs
    monkeypatch.setattr(voice, "speak", speak)
    rendered = {}

    def render_final(src, dest, opts):
        rendered.update(subs=opts.subtitles, top=opts.extra.get("subs_top"))
        Path(dest).write_bytes(Path(src).read_bytes())
    phrase = ("Arriscar faz parte de crescer. Quem nunca arrisca fica sempre no mesmo sítio. "
              "E tu, estás à espera de quê para dar o primeiro passo?")
    before = fal.month_spent()
    fake = FakeFal()
    res = fal_video.base_talking_video(account("ig_davidcarreto"), "", 15, falenv / "o", phrase=phrase, session=fake,
                                       download=_download_factory(falenv), upload=lambda p: f"https://x/{Path(p).name}",
                                       render_final=render_final)
    posts = [c for c in fake.calls if c[0] == "POST"]
    assert not [c for c in posts if c[1].startswith("https://fal.run/")]          # nenhuma imagem gerada
    sync = [c[2] for c in posts if "sync-lipsync" in c[1]]
    assert len(sync) == 2 and all(x["video_url"].endswith(".mp4") and x["audio_url"].endswith(".wav") for x in sync)
    assert rendered["top"] is True and " ".join(s["text"] for s in rendered["subs"]) == phrase
    assert fal.month_spent() - before == pytest.approx(res["fal_cost"], abs=0.001)
    assert abs(res["fal_cost"] - res["fal_estimate"]["usd_total"]) <= 0.35
    assert res["framing"] == "vídeo base" and all(s == 1.0 for s in speeds)      # voz a 1,0


def test_falar_without_base_proposes_alternatives(falenv):  # noqa: F811
    from carretos_social import cli
    from carretos_social.config import account
    from carretos_social.db import connect
    with connect() as conn, pytest.raises(SystemExit) as e:
        cli.create_face_post(conn, account("ig_davidcarreto"), "video", "risco", seconds=15)
    assert "vídeos base" in str(e.value) and "narração" in str(e.value) and "a partir de foto" in str(e.value)


def test_page_has_base_section_and_label(client, falenv):  # noqa: F811
    _setup_admin(client)
    _login(client, "david", "segredo123")
    page = client.get("/rosto").text
    assert "Vídeos base (eu a falar)" in page and "Carregar e analisar" in page and "Aprovados: 0" in page
    tpl = Path("carretos_social/web/templates/post.html").read_text(encoding="utf-8")
    assert "eu a falar (vídeo base)" in tpl


def test_upload_route_queues_analysis(client, falenv, tmp_path, monkeypatch):  # noqa: F811
    from carretos_social.web import jobs
    _setup_admin(client)
    _login(client, "david", "segredo123")
    queued = []
    monkeypatch.setattr(jobs, "enqueue", lambda *a, **k: queued.append(a) or 7)
    data = _video(tmp_path / "v.mp4", (("gray", 6),)).read_bytes()
    r = client.post("/rosto/base/carregar", files=[("videos", ("carro.mp4", data, "video/mp4"))],
                    follow_redirects=False)
    assert r.status_code == 303 and queued and queued[0][0] == "rosto-base-analisar"
