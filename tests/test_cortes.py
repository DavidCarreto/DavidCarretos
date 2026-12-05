"""Edição com cortes ao ritmo da música (05/12/2026): melhores 1,5–4 s de cada clipe, gancho primeiro, fotos
1,5–2,5 s, «fotos com movimento» como foto, voz original com música baixa, plano antes de criar."""
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from tests.test_users import _login, _setup_admin, client  # noqa: F401  (fixture)


def _ff(*a):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *a], check=True)


def _dinner_clip(path: Path, secs: int = 6, hevc: bool = True) -> Path:
    """2 s escuros e parados no início (a cortar) + imagem a mexer, com som ambiente; HEVC 120 fps."""
    _ff("-f", "lavfi", "-i", "color=c=black:size=640x360:rate=120:duration=2", "-f", "lavfi", "-i",
        f"testsrc2=size=640x360:rate=120:duration={secs - 2}", "-f", "lavfi", "-i", f"anoisesrc=d={secs}:a=0.05",
        "-filter_complex", "[0:v][1:v]concat=n=2:v=1[v]", "-map", "[v]", "-map", "2:a",
        *(["-c:v", "libx265", "-x265-params", "log-level=error"] if hevc else ["-c:v", "libx264"]),
        "-c:a", "aac", str(path))
    return path


def _still_clip(path: Path) -> Path:                    # «foto com movimento» do Samsung: parado, sem som
    _ff("-f", "lavfi", "-i", "color=c=gray:size=360x640:rate=30:duration=19", "-c:v", "libx264", str(path))
    return path


def _photo(path: Path) -> Path:
    _ff("-f", "lavfi", "-i", "color=c=red:size=400x300", "-frames:v", "1", str(path))
    return path


def _clicks(path: Path, bpm: int = 120, secs: int = 20) -> Path:
    """Faixa com um clique por batida (para testar a deteção do ritmo)."""
    _ff("-f", "lavfi", "-i", f"sine=frequency=1000:duration={secs}", "-af",
        f"volume='if(lt(mod(t,{60 / bpm}),0.03),1,0)':eval=frame", str(path))
    return path


def _tr(p):
    return [{"start": 3.0, "end": 4.4, "text": "isto está ótimo",
             "words": [{"word": "isto", "start": 3.0, "end": 3.3}, {"word": "está", "start": 3.4, "end": 3.8},
                       {"word": "ótimo", "start": 3.9, "end": 4.4}]}]


@pytest.fixture
def jantar(tmp_data):
    d = tmp_data / "uploads" / "20261204_jantar"
    d.mkdir(parents=True)
    return d


def test_beat_grid_detects_tempo(tmp_path):
    from carretos_social.media import smart_cuts as sc
    beat, first = sc.beat_grid(_clicks(tmp_path / "m.wav", 120))
    assert beat == pytest.approx(0.5, abs=0.03)
    assert sc.beat_grid(None) == (0.5, 0.0)
    assert all(1.5 <= L <= 3.0 for L in sc.shot_lengths(0.5)) and 2.0 in sc.shot_lengths(0.5)


def test_plan_cuts_best_parts_beat_and_hook(jantar, tmp_path):
    from carretos_social.media import smart_cuts as sc
    clips = [_dinner_clip(jantar / f"jantar{i}.mp4", 6 + 2 * i) for i in range(4)]
    still = _still_clip(jantar / "130699.mp4")
    f1, f2 = _photo(jantar / "f1.jpg"), _photo(jantar / "f2.jpg")
    music = _clicks(tmp_path / "m.wav", 120, 40)
    plan = sc.plan_cuts([clips[0], f1, clips[1], clips[2], still, clips[3], f2], 25, music, transcriber=_tr)
    cuts = plan["cuts"]
    assert abs(plan["total"] - 25) <= plan["beat"] * 1.5 + 0.01
    beat = plan["beat"]
    for c in cuts:
        assert abs(c["dur"] / beat - round(c["dur"] / beat)) < 0.02          # cada plano em batidas inteiras
        if c["tipo"] == "vídeo":
            assert 1.5 - 1e-6 <= c["dur"] <= 4.0 + 1e-6
            assert c["de"] >= 1.8                                            # 2 s escuros cortados
        else:
            assert 1.5 - 1e-6 <= c["dur"] <= 2.5 + 1e-6
    still_cut = [c for c in cuts if c["ficheiro"] == "130699.mp4"]
    assert len(still_cut) == 1 and still_cut[0]["tipo"] == "foto com movimento"   # nunca 19 s de vídeo
    assert any("130699.mp4" in w and "foto" in w for w in plan["warnings"])
    assert cuts[0].get("gancho") and cuts[0]["tipo"] == "vídeo"
    assert {c["ficheiro"] for c in cuts} == {p.name for p in [*clips, still, f1, f2]}   # todas entram
    assert sum(c["ficheiro"] == "jantar3.mp4" for c in cuts) >= 2              # clipe longo: vários cortes
    voice = [c for c in cuts if c["voz"]]
    assert voice and all(c["de"] <= 3.0 and c["ate"] >= 4.4 for c in voice)    # não corta palavras a meio
    rest = [c for c in cuts[1:]]
    assert [c["item"] for c in rest] == sorted(c["item"] for c in rest)        # resto pela ordem do David
    assert "Total:" in sc.plan_table(plan)


def test_render_plan_voice_ducks_music(jantar, tmp_path):
    from carretos_social.media import smart_cuts as sc
    clips = [_dinner_clip(jantar / f"j{i}.mp4", 7, hevc=False) for i in range(2)]
    music = _clicks(tmp_path / "m.wav", 120, 40)
    plan = sc.plan_cuts([clips[0], _photo(jantar / "f.jpg"), clips[1]], 12, music, transcriber=_tr)
    res = sc.render_plan(plan, tmp_path / "out", width=360, height=640, transcriber=_tr)
    info = sc.probe(res["video"])
    assert info.has_audio and (info.width, info.height) == (360, 640)
    assert abs(info.duration - plan["total"]) < 0.25
    assert res["voice_spans"] and res["subtitles"] >= 1 and res["music"] == "m.wav"


def test_cli_plan_then_create_draft_without_date(jantar, capsys, monkeypatch):
    from carretos_social import cli
    from carretos_social.db import connect
    from carretos_social.media import smart_cuts as sc
    monkeypatch.setattr(sc, "transcribe", _tr)
    monkeypatch.setattr(sc, "pick_music", lambda: None)
    for i in range(3):
        _dinner_clip(jantar / f"jantar{i}.mp4", 6, hevc=False)
    _photo(jantar / "f1.jpg")
    cli.main(["plano-cortes", "20261204_jantar/jantar0.mp4", "20261204_jantar/f1.jpg", "20261204_jantar/jantar1.mp4",
              "20261204_jantar/jantar2.mp4", "--account", "ig_davidcarreto", "--seconds", "12"])
    out = capsys.readouterr().out
    assert "Plano de cortes #1" in out and "Total:" in out
    with connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0] == 0           # ainda não cria
    cli.main(["montagem-cortes", "--plan", "1", "--account", "ig_davidcarreto", "--no-ai"])
    out = capsys.readouterr().out
    assert "Custo externo: 0 USD" in out and "Publicação #" in out
    with connect() as conn:
        row = conn.execute("SELECT status, scheduled_at, script FROM posts").fetchone()
    assert row["status"] == "draft" and row["scheduled_at"] is None
    extra = json.loads(row["script"])
    assert len(extra["cortes"]) >= 4 and {"de", "ate", "dur", "ficheiro"} <= set(extra["cortes"][0])


def test_plan_page_and_create(client, monkeypatch):  # noqa: F811
    from carretos_social.media import smart_cuts as sc
    from carretos_social.web import app as app_mod
    _setup_admin(client)
    _login(client, "david", "segredo123")
    plan = {"cuts": [{"n": 1, "item": 0, "ficheiro": "a.mp4", "tipo": "vídeo", "de": 2.0, "ate": 4.0, "dur": 2.0,
                      "voz": True, "motivo": "voz + rosto", "gancho": True, "inicio": 0.0},
                     {"n": 2, "item": 1, "ficheiro": "f.jpg", "tipo": "foto", "de": 0, "ate": 2, "dur": 2.0,
                      "voz": False, "motivo": "foto", "inicio": 2.0}],
            "total": 4.0, "target": 25, "beat": 0.5, "bpm": 120, "music": "/x/musica.mp3", "items": ["/a", "/b"],
            "warnings": ["130699.mp4: quase parado"], "conta": "ig_davidcarreto", "contas": ["ig_davidcarreto"],
            "quando": {"ig_davidcarreto": ""}}
    pid = sc.save_plan(plan)
    page = client.get(f"/montagem/plano/{pid}").text
    assert "Total: 4.0 s" in page and "GANCHO" in page and "2.0–4.0 s" in page and "sem data" in page
    got = []
    monkeypatch.setattr(app_mod.jobs, "enqueue", lambda kind, args, label, **k: got.append((kind, args)) or 1)
    r = client.post(f"/montagem/plano/{pid}/criar", data={}, follow_redirects=False)
    assert r.status_code == 303 and got[0] == ("montagem-cortes", ["--plan", str(pid), "--account", "ig_davidcarreto"])
    assert client.get("/montagem/plano/999").status_code == 404


def test_tarefas_links_plan(client, monkeypatch):  # noqa: F811
    from carretos_social.db import connect
    _setup_admin(client)
    _login(client, "david", "segredo123")
    with connect() as conn:
        conn.execute("INSERT INTO jobs(kind, args, label, status, log, created_at) VALUES "
                     "('plano-cortes','[]','Plano','done','Plano de cortes #7 — vê','2026-12-05')")
    assert "/montagem/plano/7" in client.get("/tarefas").text


def test_assistant_cut_tools(jantar, monkeypatch):
    from carretos_social.media import smart_cuts as sc
    from carretos_social.web import assistant
    _dinner_clip(jantar / "a.mp4", 4, hevc=False)
    _dinner_clip(jantar / "b.mp4", 4, hevc=False)
    monkeypatch.setattr(assistant, "_deny", lambda *a: None)
    monkeypatch.setattr(assistant, "_me", lambda: type("U", (), {"id": 1, "creatable_accounts": []})())
    got = []
    monkeypatch.setattr(assistant.jobs, "enqueue", lambda kind, args, label, **k: got.append((kind, args)) or 5)
    out = assistant.planear_cortes.call({"conta": "ig_davidcarreto", "segundos": 25,
                                         "ficheiros": ["20261204_jantar/a.mp4", "20261204_jantar/b.mp4"]})
    assert "#5" in out and got[0][0] == "plano-cortes" and "25" in got[0][1]
    pid = sc.save_plan({"cuts": [{"n": 1, "ficheiro": "a.mp4", "tipo": "vídeo", "de": 1, "ate": 3, "dur": 2,
                                  "motivo": "movimento", "gancho": True}], "total": 2.0, "target": 25, "bpm": 120,
                        "conta": "ig_davidcarreto", "warnings": [], "user_id": 1})
    assert "Plano de cortes #" in assistant.ver_plano_cortes.call({}) and "1.0–3.0 s" in assistant.ver_plano_cortes.call({"plano": pid})
    out = assistant.criar_video_do_plano.call({"plano": pid})
    assert got[-1] == ("montagem-cortes", ["--plan", str(pid), "--account", "ig_davidcarreto"]) and "sem data" in out
    names = [t.name for t in assistant.TOOLS]
    assert {"planear_cortes", "ver_plano_cortes", "criar_video_do_plano"} <= set(names)
