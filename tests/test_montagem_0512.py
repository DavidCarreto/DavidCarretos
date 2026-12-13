"""Correções de 05/12/2026: vídeos sem som (clipes do telemóvel) já não matam a montagem (#74, #75), entrada
normalizada (HEVC, 120 fps, rodados), motivo claro nas Tarefas e montagem mista de vídeos + fotos."""
import subprocess
from pathlib import Path

import pytest

from tests.test_users import _login, _setup_admin, client  # noqa: F401  (fixture)


def _ff(*args):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


def _silent_phone_clip(path: Path) -> Path:
    """Como os clipes Samsung: HEVC, 120 fps, sem faixa de som, deitado com rotação de 90°."""
    raw = path.with_name("raw_" + path.name)
    _ff("-f", "lavfi", "-i", "testsrc2=size=640x360:rate=120:duration=1.5", "-c:v", "libx265", "-x265-params",
        "log-level=error", str(raw))
    _ff("-display_rotation", "90", "-i", str(raw), "-c", "copy", str(path))
    raw.unlink()
    return path


def _clip_with_sound(path: Path, secs: float = 2.0) -> Path:
    _ff("-f", "lavfi", "-i", f"testsrc=size=360x640:rate=30:duration={secs}", "-f", "lavfi", "-i",
        f"sine=frequency=440:duration={secs}", "-shortest", "-c:v", "libx264", "-c:a", "aac", str(path))
    return path


def _photo(path: Path) -> Path:
    _ff("-f", "lavfi", "-i", "color=c=red:size=400x300", "-frames:v", "1", str(path))
    return path


@pytest.fixture
def uploads(tmp_data):
    d = tmp_data / "uploads" / "20261205_090746"
    d.mkdir(parents=True)
    return d


def test_load_audio_and_transcribe_raise_noaudio(uploads):
    from carretos_social.media import video_editor as ve
    clip = _silent_phone_clip(uploads / "130617.mp4")
    with pytest.raises(ve.NoAudio) as e:
        ve.load_audio(clip)
    assert str(e.value) == "130617.mp4 não tem som — legendas não geradas"
    with pytest.raises(ve.NoAudio):
        ve.transcribe(clip)


def test_normalize_input_hevc_120fps_rotated(uploads):
    from carretos_social.media import video_editor as ve
    clip = _silent_phone_clip(uploads / "130617.mp4")
    before = clip.read_bytes()
    out = ve.normalize_input(clip)
    info = ve.probe(out)
    assert (info.width, info.height) == (360, 640)            # rodado: fica de pé
    assert not info.has_audio
    lines = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=codec_name,r_frame_rate", "-of", "csv=p=0", str(out)],
                           capture_output=True, text=True).stdout.strip()
    assert lines == "h264,30/1"
    assert clip.read_bytes() == before                           # o original nunca é alterado
    assert ve.normalize_input(clip) == out                       # cache
    assert ve.normalized_size(3840, 2160) == (1920, 1080)


def test_edit_video_without_sound_makes_undated_draft(uploads, capsys, monkeypatch):
    from carretos_social import cli
    from carretos_social.db import connect
    clip = _silent_phone_clip(uploads / "130617.mp4")
    cli.main(["edit-video", str(clip), "--account", "ig_davidcarreto", "--seconds", "45", "--no-ai", "--no-music"])
    out = capsys.readouterr().out
    assert "AVISO: 130617.mp4 não tem som — legendas não geradas" in out
    with connect() as conn:
        row = conn.execute("SELECT status, scheduled_at FROM posts ORDER BY id DESC LIMIT 1").fetchone()
    assert row["status"] == "draft" and row["scheduled_at"] is None


def test_montage_survives_silent_clip(uploads, monkeypatch):
    from carretos_social.media import montage as m
    monkeypatch.setattr(m, "transcribe", lambda f: (_ for _ in ()).throw(RuntimeError("whisper partiu")))
    a = _silent_phone_clip(uploads / "130617.mp4")
    b = _clip_with_sound(uploads / "b.mp4")
    res = m.montage([a, b], uploads.parent.parent / "out", use_ai=False, broll=False, music=None,
                    width=360, height=640)
    assert Path(res["video"]).exists()
    assert "130617.mp4 não tem som — legendas não geradas" in res["warnings"]
    assert any("b.mp4: legendas não geradas" in w for w in res["warnings"])


def test_reason_from_log():
    from carretos_social.errors import explain, reason_from_log
    from carretos_social.media.video_editor import NoAudio
    assert reason_from_log("", "Traceback…\nMOTIVO: 130617.mp4 não tem som\n", 1) == "130617.mp4 não tem som"
    assert reason_from_log("AVISO: x.mp4 não tem som — legendas não geradas\nPublicação #3", "", 0) == \
        "x.mp4 não tem som — legendas não geradas"
    assert reason_from_log("", "boom\nValueError: valor mau", 1) == "valor mau"
    assert reason_from_log("ok", "", 0) == ""
    err = subprocess.CalledProcessError(234, ["ffmpeg", "-i", "/opt/x/130617.mp4", "-f", "s16le", "-"])
    assert explain(err).startswith("130617.mp4 não tem som")
    assert explain(NoAudio("/a/b.mp4")) == "b.mp4 não tem som — legendas não geradas"


def test_cli_prints_reason_on_failure(capsys):
    from carretos_social import cli
    with pytest.raises(SystemExit):
        cli.main(["montagem-mista", "a.jpg", "b.jpg", "c.mp4", "--account", "ig_davidcarreto", "--no-ai"])
    assert "MOTIVO: Ficheiro não encontrado: a.jpg" in capsys.readouterr().err


def test_job_stores_reason(monkeypatch, tmp_data):
    from carretos_social.db import connect
    from carretos_social.web import jobs
    monkeypatch.setenv("CARRETOS_DATA_DIR", str(tmp_data))      # a tarefa (subprocesso) usa a pasta do teste
    jid = jobs.enqueue("montagem-mista", ["nao_existe.mp4", "a.jpg", "b.jpg", "--account", "ig_davidcarreto"],
                       "Montagem teste")
    with connect() as conn:
        job = conn.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
    jobs._run(job)
    with connect() as conn:
        job = conn.execute("SELECT status, reason FROM jobs WHERE id=?", (jid,)).fetchone()
    assert job["status"] == "failed" and job["reason"] == "Ficheiro não encontrado: nao_existe.mp4"


def test_mixed_montage_3_videos_2_photos(uploads):
    from carretos_social.media import montage_mixed as mm
    v = [_clip_with_sound(uploads / f"v{i}.mp4") for i in range(3)]
    f = [_photo(uploads / "f1.jpg"), _photo(uploads / "f2.png")]
    seen = []

    def fake_transcribe(p):
        seen.append(p)
        return [{"start": 0.2, "end": 1.6, "text": "olá malta",
                 "words": [{"word": "olá", "start": 0.2, "end": 0.8}, {"word": "malta", "start": 0.9, "end": 1.6}]}]
    res = mm.montage_mixed([v[0], f[0], v[1], f[1], v[2]], uploads.parent.parent / "out", width=360, height=640,
                           music=None, transcriber=fake_transcribe)
    assert [i["tipo"] for i in res["items"]] == ["vídeo", "foto", "vídeo", "foto", "vídeo"]
    assert all(2.0 <= i["segundos"] <= 3.0 for i in res["items"] if i["tipo"] == "foto")
    assert len(seen) == 3 and res["subtitles"] == 3
    info = mm.probe(res["video"])
    assert info.has_audio and (info.width, info.height) == (360, 640)
    total = sum(i["segundos"] for i in res["items"]) - 4 * mm.TRANSITION
    assert abs(info.duration - total) < 0.6
    with pytest.raises(mm.VideoError):
        mm.montage_mixed(v[:2], uploads)                        # menos de 3 peças


def test_mixed_montage_cli_draft_without_date(uploads, capsys):
    from carretos_social import cli
    from carretos_social.db import connect
    from carretos_social.media import montage_mixed as mm
    _silent_phone_clip(uploads / "130617.mp4")
    _clip_with_sound(uploads / "v1.mp4")
    _photo(uploads / "f1.jpg")
    mm_list = [u["ficheiro"] for u in mm.uploads_list()]
    assert "20261205_090746/f1.jpg" in mm_list                  # as fotos também aparecem
    cli.main(["montagem-mista", "20261205_090746/130617.mp4", "20261205_090746/f1.jpg", "v1.mp4",
              "--account", "ig_davidcarreto", "--no-ai", "--no-music", "--no-subs"])
    out = capsys.readouterr().out
    assert "AVISO: 130617.mp4 não tem som" in out and "Custo externo: 0 USD" in out
    with connect() as conn:
        row = conn.execute("SELECT status, scheduled_at FROM posts ORDER BY id DESC LIMIT 1").fetchone()
    assert row["status"] == "draft" and row["scheduled_at"] is None


def test_resolve_upload_stays_inside_uploads(uploads, tmp_data):
    from carretos_social.media.montage_mixed import resolve_upload
    (tmp_data / "segredo.txt").write_text("x")
    _photo(uploads / "f1.jpg")
    assert resolve_upload("20261205_090746/f1.jpg") == (uploads / "f1.jpg").resolve()
    assert resolve_upload("../segredo.txt") is None
    assert resolve_upload(str(tmp_data / "segredo.txt")) is None


def test_criar_accepts_images_and_existing_uploads(client, monkeypatch, tmp_path):  # noqa: F811
    import carretos_social.config as cfg
    from carretos_social.web import app as app_mod
    _setup_admin(client)
    _login(client, "david", "segredo123")
    d = cfg.DATA_DIR / "uploads" / "20261205_090746"
    d.mkdir(parents=True, exist_ok=True)
    _clip_with_sound(d / "v1.mp4")
    _photo(d / "f1.jpg")
    page = client.get("/criar").text
    # Fase 3: no ecrã ficam só as fotos (imagem e carrossel); a montagem com vídeos saiu do ecrã mas a rota fica
    assert 'accept="image/*"' in page and "20261205_090746/f1.jpg" in page and "20261205_090746/v1.mp4" not in page
    got = []
    monkeypatch.setattr(app_mod.jobs, "enqueue", lambda kind, args, label, **k: got.append((kind, args, label)) or 1)
    r = client.post("/criar", data={"tipo": "mista", "contas": "ig_davidcarreto", "segundos": "30",
                                    "ordem": "20261205_090746/f1.jpg\n20261205_090746/v1.mp4",
                                    "existentes": ["20261205_090746/v1.mp4", "20261205_090746/f1.jpg"]},
                    files={"ficheiros": ("nova.jpg", (d / "f1.jpg").read_bytes(), "image/jpeg")},
                    follow_redirects=False)
    assert r.status_code == 303, r.text[:500]
    kind, args, label = got[0]
    assert kind == "plano-cortes" and "Plano de cortes" in label           # edição com cortes: plano primeiro
    files = [a for a in args if a.endswith((".jpg", ".mp4"))]
    assert [Path(x).name for x in files] == ["f1.jpg", "v1.mp4", "nova.jpg"]       # ordem escolhida
    r = client.post("/criar", data={"tipo": "mista", "contas": "ig_davidcarreto",
                                    "existentes": ["20261205_090746/f1.jpg"]}, follow_redirects=False)
    assert "2 a 12" in r.text


def test_assistant_lists_photos_and_mounts_clips(uploads, monkeypatch):
    import json
    from carretos_social.web import assistant
    _clip_with_sound(uploads / "v1.mp4")
    _photo(uploads / "f1.jpg")
    _photo(uploads / "f2.jpg")
    listed = json.loads(assistant.listar_videos_gravados.call({"dias": 30}))
    assert {x["tipo"] for x in listed} == {"foto", "vídeo"}
    monkeypatch.setattr(assistant, "_deny", lambda *a: None)
    got = []
    monkeypatch.setattr(assistant.jobs, "enqueue", lambda kind, args, label, **k: got.append((kind, args)) or 7)
    monkeypatch.setattr(assistant, "_me", lambda: type("U", (), {"id": 1, "creatable_accounts": []})())
    out = assistant.montar_clips.call({"conta": "ig_davidcarreto", "ficheiros": [
        "20261205_090746/v1.mp4", "20261205_090746/f1.jpg", "20261205_090746/f2.jpg"], "musica": False})
    assert "#7" in out and "sem data" in out
    assert got[0][0] == "montagem-mista" and "--no-music" in got[0][1] and "--schedule" not in got[0][1]
    assert "montar_clips" in [t.name for t in assistant.TOOLS]


@pytest.mark.parametrize("tipo,extra", [
    ("zero", {"tema": "liderança"}), ("editar", {}), ("montagem", {}), ("mista", {}),
    ("imagem", {"tema": "Arrisca."}), ("carrossel", {"tema": "Frase um.\nFrase dois."}), ("texto", {"texto": "Olá"})])
def test_criar_empty_time_means_no_date(client, monkeypatch, tipo, extra):  # noqa: F811
    """Hora apagada em «Hora de cada rede» (campo enviado vazio) → rascunho sem data, em todos os separadores."""
    import json
    import carretos_social.config as cfg
    from carretos_social import multi
    from carretos_social.db import connect
    from carretos_social.web import app as app_mod
    _setup_admin(client)
    _login(client, "david", "segredo123")
    monkeypatch.setattr(multi, "suggest", lambda ids, dia="": {c: "2026-12-07T06:00" for c in ids})
    d = cfg.DATA_DIR / "uploads" / "20261205_090746"
    d.mkdir(parents=True, exist_ok=True)
    for n in ("v1.mp4", "v2.mp4"):
        _clip_with_sound(d / n, 1.0)
    _photo(d / "f1.jpg")
    files = {"editar": ["v1.mp4"], "montagem": ["v1.mp4", "v2.mp4"], "mista": ["v1.mp4", "f1.jpg", "v2.mp4"]}
    got = []
    monkeypatch.setattr(app_mod.jobs, "enqueue", lambda kind, args, label, **k: got.append(args) or 1)
    conta = "li_davidcarreto" if tipo == "texto" else "ig_davidcarreto"
    data = {"tipo": tipo, "contas": conta, "segundos": "30", f"quando_{conta}": "", **extra,
            "existentes": [f"20261205_090746/{n}" for n in files.get(tipo, [])]}
    r = client.post("/criar", data=data, follow_redirects=False)
    assert r.status_code == 303, r.text[:300]
    if tipo == "texto":
        with connect() as conn:
            assert conn.execute("SELECT scheduled_at FROM posts ORDER BY id DESC").fetchone()[0] is None
        return
    args = got[0]
    assert "--schedule" not in args and "2026-12-07T06:00" not in args
    if "--when" in args:
        assert all(not v for v in json.loads(args[args.index("--when") + 1]).values())


def test_criar_absent_time_field_still_suggests(client, monkeypatch):  # noqa: F811
    from carretos_social import multi
    from carretos_social.web import app as app_mod
    _setup_admin(client)
    _login(client, "david", "segredo123")
    monkeypatch.setattr(multi, "suggest", lambda ids, dia="": {c: "2026-12-07T06:00" for c in ids})
    got = []
    monkeypatch.setattr(app_mod.jobs, "enqueue", lambda kind, args, label, **k: got.append(args) or 1)
    client.post("/criar", data={"tipo": "zero", "contas": "ig_davidcarreto", "tema": "x"}, follow_redirects=False)
    assert got[0][-2:] == ["--schedule", "2026-12-07T06:00"]
