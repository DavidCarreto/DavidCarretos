"""Montagens com cortes NA BATIDA (05/12/2026, depois do #117/#118): só música por omissão, música «Impacto»
analisada (BPM, batidas, drop), cortes de 2/4 batidas a cair na batida (±40 ms), voz só em ≤2 cortes com frase
completa, trocar música, voz de criança, legendas sem local/atividade inventados."""
import json
import subprocess
from pathlib import Path

import numpy as np
import pytest

from tests.test_users import _login, _setup_admin, client  # noqa: F401  (fixture)


def _ff(*a):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *a], check=True)


@pytest.fixture(scope="session")
def impact_files(tmp_path_factory):
    from carretos_social.media import music_library as ml
    d = tmp_path_factory.mktemp("impacto")
    return [ml.generate_impact(d / "imp128.mp3", 128, 55.0, (0, -4, 3, -2), 1),
            ml.generate_impact(d / "imp140.mp3", 140, 49.0, (0, 3, -2, -4), 2)]


@pytest.fixture
def library(impact_files, monkeypatch):
    from carretos_social.media import music_library as ml
    monkeypatch.setattr(ml, "IMPACT_SET", [])               # nos testes não gera as 10 faixas
    tracks = [ml.add_track(f, f"Teste {f.stem}", "impacto", "teste (gerada)", ml.LICENSE_OWN) for f in impact_files]
    monkeypatch.setattr(ml, "ensure_impact", lambda min_tracks=8: ml.by_category("impacto"))
    return tracks


def _clip(path: Path, secs: int = 8, tone: int = 3000, dark: float = 1.0, hevc: bool = False) -> Path:
    """Início escuro (a cortar) + imagem a mudar de cor depressa (cada corte é visível) + tom no som."""
    _ff("-f", "lavfi", "-i", f"color=c=black:size=320x568:rate=30:duration={dark}", "-f", "lavfi", "-i",
        f"testsrc2=size=320x568:rate=30:duration={secs - dark},hue=H=2*PI*t*0.7:s=3", "-f", "lavfi", "-i",
        f"sine=frequency={tone}:duration={secs}", "-filter_complex", "[0:v][1:v]concat=n=2:v=1[v]", "-map", "[v]",
        "-map", "2:a", *(["-c:v", "libx265", "-x265-params", "log-level=error"] if hevc else ["-c:v", "libx264"]),
        "-c:a", "aac", str(path))
    return path


def _photo(path: Path, color: str = "red") -> Path:
    _ff("-f", "lavfi", "-i", f"color=c={color}:size=400x300", "-frames:v", "1", str(path))
    return path


def _no_voice(p):
    return []


def _band_ratio(video: Path, freq: float, t0: float = 0, t1: float | None = None) -> float:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-ac", "1", "-ar", "16000", "-f", "s16le",
                          "-"], capture_output=True).stdout
    y = np.frombuffer(raw, np.int16).astype(float) / 32768
    y = y[int(t0 * 16000): int(t1 * 16000) if t1 else None]
    sp = np.abs(np.fft.rfft(y))
    f = np.fft.rfftfreq(len(y), 1 / 16000)
    return float(sp[(f > freq - 4) & (f < freq + 4)].max() / np.median(sp[(f > freq - 200) & (f < freq + 200)]))


@pytest.fixture
def jantar(tmp_data):
    d = tmp_data / "uploads" / "20261204_jantar"
    d.mkdir(parents=True)
    return d


# ------------------------------------------------------------------ música
def test_impact_track_analysis(impact_files):
    from carretos_social.media import music_library as ml
    a = ml.analyse(impact_files[0])
    beat = 60 / 128
    assert a["bpm"] == pytest.approx(128, abs=0.2)
    assert max(abs(b - round(b / beat) * beat) for b in a["beats"]) < 0.03          # batidas certas
    assert a["drop"] == pytest.approx(16 * beat, abs=0.06)                          # drop no 5.º compasso
    assert a["energy_start"] <= 2.0                                                 # energia logo no início


def test_library_categories_and_default_never_calm(library, tmp_path, monkeypatch, impact_files):
    from carretos_social.media import music_library as ml, smart_cuts as sc
    calm = ml.add_track(impact_files[0], "Inspiring Piano Corporate", "", "x", "y")
    assert calm["category"] == "calma"
    picks = {sc.default_track(25, seed=str(i))["id"] for i in range(8)}
    assert picks <= {t["id"] for t in library} and calm["id"] not in picks
    t = ml.get_track(library[0]["id"])
    assert t["source"] and t["license"] and t["beats"] and t["drop"] > 0
    with pytest.raises(ValueError):
        ml.add_track(impact_files[0], "x", "impacto", "", "")                       # fonte e licença obrigatórias


# ------------------------------------------------------------------ T1/T2: só música, cortes na batida
def test_t1_plan_music_only_beats(library, jantar):
    from carretos_social.media import smart_cuts as sc
    clips = [_clip(jantar / f"jantar{i}.mp4", 7 + i, 2500 + 200 * i, hevc=(i == 0)) for i in range(5)]
    f1, f2 = _photo(jantar / "f1.jpg"), _photo(jantar / "f2.jpg", "blue")
    tr = sc.default_track(25, seed="t1")
    plan = sc.plan_cuts([clips[0], clips[1], f1, clips[2], clips[3], clips[4], f2], 25, tr, transcriber=_no_voice)
    assert plan["som"] == "musica" and plan["track"]["category"] == "impacto" and plan["bpm"] >= 120
    assert plan["music_start_where"].startswith("no momento forte")
    cuts = plan["cuts"]
    assert all(c["batidas"] in (2, 4) for c in cuts)
    assert [c["batidas"] for c in cuts[:3]] == [2, 2, 2]
    assert all(c["batidas"] == 2 for c in cuts if c["tipo"] != "vídeo")
    grid = plan["grid"]
    b = 0
    for c in cuts:                                                   # cortes encadeados, cada um numa batida
        assert c["batida"] - 1 == b and c["dur"] == pytest.approx(grid[b + c["batidas"]] - grid[b], abs=1e-3)
        b += c["batidas"]
    assert plan["n_beats"] == b and plan["n_beats"] % 8 == 0
    assert abs(plan["total"] - 25) < 5
    for i in range(5):                                               # nunca o mesmo trecho duas vezes
        w = sorted((c["de"], c["ate"]) for c in cuts if c["item"] == i and c["tipo"] == "vídeo")
        assert all(w[k][1] <= w[k + 1][0] + 1e-6 for k in range(len(w) - 1))
        assert all(de >= 0.9 for de, _ in w)                         # o início escuro nunca entra
    assert not any(c["voz"] for c in cuts)
    table = sc.plan_table(plan)
    assert "Som: Só música" in table and "batida" in table


def test_t2_render_cuts_on_beat_and_no_voice(library, jantar, tmp_path):
    from carretos_social.media import smart_cuts as sc
    clips = [_clip(jantar / f"j{i}.mp4", 7, 3000) for i in range(3)]
    tr = sc.default_track(12, seed="t2")
    plan = sc.plan_cuts([clips[0], _photo(jantar / "f.jpg"), clips[1], clips[2]], 12, tr, transcriber=_no_voice)
    res = sc.render_plan(plan, tmp_path / "out", width=320, height=568)
    info = sc.probe(res["video"])
    assert abs(info.duration - plan["total"]) < 0.1
    check = sc.verify_cuts(res["video"], plan)
    assert check["detetados"] >= 0.6 * check["planeados"] and check["erro_max_ms"] <= 40
    assert _band_ratio(Path(res["video"]), 3000) < 12                 # o tom dos clipes não está no áudio
    assert res["subtitles"] == 0


# ------------------------------------------------------------------ T3: música + voz
def _sentences(p):
    return [{"start": 3.0, "end": 5.4, "text": "isto está mesmo ótimo hoje",
             "words": [{"word": w, "start": 3.0 + 0.5 * k, "end": 3.4 + 0.5 * k}
                       for k, w in enumerate(["isto", "está", "mesmo", "ótimo", "hoje"])]}]


def test_t3_voice_mode_max_two_complete_sentences(library, jantar, tmp_path, monkeypatch):
    from carretos_social.media import smart_cuts as sc
    monkeypatch.setattr(sc, "child_voice", lambda src, segs: False)
    clips = [_clip(jantar / f"v{i}.mp4", 9, 3000) for i in range(3)]
    tr = sc.default_track(16, seed="t3")
    plan = sc.plan_cuts([*clips, _photo(jantar / "f.jpg")], 16, tr, som="voz", transcriber=_sentences)
    voice = [c for c in plan["cuts"] if c["voz"]]
    assert 1 <= len(voice) <= 2
    for c in voice:
        assert 3.0 - 0.01 <= c["dur"] <= 4.3 and c["de"] <= 3.0 and c["ate"] >= 5.4       # frase inteira
        assert c["voz_de"] <= 3.0 and c["voz_ate"] >= 5.4 and c["frase"].startswith("isto")
    res = sc.render_plan(plan, tmp_path / "out", width=320, height=568)
    a, b = res["voice_spans"][0]
    assert _band_ratio(Path(res["video"]), 3000, a + 0.4, b - 0.4) > 20                  # voz presente
    assert res["subtitles"] == len(voice)


def test_child_voice_detection(tmp_path):
    from carretos_social.media import smart_cuts as sc
    words = [{"start": 0.2, "end": 2.8, "words": [{"word": "olá", "start": 0.2, "end": 2.8}]}]
    for f0, expected in ((330, True), (130, False)):
        p = tmp_path / f"v{f0}.mp4"
        _ff("-f", "lavfi", "-i", "color=c=gray:size=64x64:duration=3", "-f", "lavfi", "-i",
            f"aevalsrc='0.3*sin(2*PI*{f0}*t)+0.15*sin(4*PI*{f0}*t)+0.08*sin(6*PI*{f0}*t)':d=3",
            "-c:v", "libx264", "-c:a", "aac", "-shortest", str(p))
        assert sc.child_voice(p, words) is expected


def test_child_voice_warning_and_sound_off(library, jantar, monkeypatch):
    from carretos_social.media import smart_cuts as sc
    monkeypatch.setattr(sc, "child_voice", lambda src, segs: True)
    clips = [_clip(jantar / f"c{i}.mp4", 7, 3000) for i in range(2)]
    plan = sc.plan_cuts(clips, 10, sc.default_track(10, "x"), som="voz", transcriber=_sentences)
    assert any(w.startswith("⚠ voz de criança no vídeo c0.mp4 — som desligado") for w in plan["warnings"])
    assert not any(c["voz"] for c in plan["cuts"])


# ------------------------------------------------------------------ T4: trocar música
def test_t4_replan_with_other_track(library, jantar, monkeypatch):
    from carretos_social.media import smart_cuts as sc
    clips = [_clip(jantar / f"r{i}.mp4", 8, 3000) for i in range(3)]
    t128 = next(t for t in library if "128" in t["file"])
    t140 = next(t for t in library if "140" in t["file"])
    plan = sc.plan_cuts(clips, 15, t128, transcriber=_no_voice)
    pid = sc.save_plan({**plan, "conta": "ig_davidcarreto", "contas": ["ig_davidcarreto"]})
    new = sc.replan(sc.load_plan(pid), track=t140)
    assert new["track"]["id"] == t140["id"] and new["bpm"] == pytest.approx(140, abs=0.5)
    assert all(c["batidas"] in (2, 4) for c in new["cuts"]) and new["id"] == pid


def test_t4_change_music_page(client, library, jantar, monkeypatch):  # noqa: F811
    from carretos_social.media import music_library as ml, smart_cuts as sc
    _setup_admin(client)
    _login(client, "david", "segredo123")
    extra = [ml.add_track(library[0]["file"], f"Extra {i}", "impacto", "x", "y") for i in range(1)]
    assert extra
    clips = [_clip(jantar / f"m{i}.mp4", 8, 3000) for i in range(2)]
    t128 = next(t for t in library if "128" in t["file"])
    plan = sc.plan_cuts(clips, 10, t128, transcriber=_no_voice)
    pid = sc.save_plan({**plan, "conta": "ig_davidcarreto", "contas": ["ig_davidcarreto"], "quando": {}})
    page = client.get(f"/montagem/plano/{pid}").text
    assert "Som:</b> Só música" in page and "Trocar música" in page and f"/musica/ouvir/{t128['id']}" in page
    assert "Batida de entrada" in page and "Nº de batidas" in page
    alts = client.get(f"/montagem/plano/{pid}/musica").text
    assert alts.count("Usar esta") >= 1 and t128["title"] not in alts.split("Alternativas")[1]
    other = next(t for t in ml.by_category("impacto") if t["id"] != t128["id"] and "140" in t["file"])
    r = client.post(f"/montagem/plano/{pid}/musica", data={"faixa": other["id"]}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/montagem/plano/{pid}"
    assert sc.load_plan(pid)["track"]["id"] == other["id"]
    assert client.get(f"/musica/ouvir/{other['id']}").status_code == 200
    r = client.post(f"/montagem/plano/{pid}/som", data={"som": "voz"}, follow_redirects=False)
    assert sc.load_plan(pid)["som"] == "voz"
    assert "Impacto" in client.get("/musica").text


# ------------------------------------------------------------------ CLI de ponta a ponta + legendas
def test_cli_plan_then_create_draft(library, jantar, capsys, monkeypatch):
    from carretos_social import cli
    from carretos_social.db import connect
    from carretos_social.media import smart_cuts as sc
    monkeypatch.setattr(sc, "transcribe", _no_voice)
    for i in range(3):
        _clip(jantar / f"jantar{i}.mp4", 7, 3000)
    _photo(jantar / "f1.jpg")
    cli.main(["plano-cortes", "20261204_jantar/jantar0.mp4", "20261204_jantar/f1.jpg", "20261204_jantar/jantar1.mp4",
              "20261204_jantar/jantar2.mp4", "--account", "ig_davidcarreto", "--seconds", "12"])
    out = capsys.readouterr().out
    assert "Plano de cortes #1" in out and "Som: Só música" in out
    cli.main(["montagem-cortes", "--plan", "1", "--account", "ig_davidcarreto", "--no-ai"])
    out = capsys.readouterr().out
    assert "Custo externo: 0 USD" in out and "Verificação:" in out
    with connect() as conn:
        row = conn.execute("SELECT status, scheduled_at, script FROM posts").fetchone()
    assert row["status"] == "draft" and row["scheduled_at"] is None
    extra = json.loads(row["script"])
    assert extra["cortes_som"] == "musica" and extra["cortes_licenca"] and extra["cortes"][0]["batidas"] == 2
    assert extra["cortes_verificacao"]["erro_max_ms"] <= 40


def test_caption_never_invents_place_or_activity(monkeypatch):
    from carretos_social.config import account
    from carretos_social.content import ai
    seen = {}

    def ask(prompt, schema, **kw):
        seen["prompt"] = prompt
        return {"title": "A cozinhar", "hook_text": "Noite a cozinhar", "cover_text": "Em casa",
                "caption": "Noite a cozinhar com a família no restaurante 🔥", "hashtags": ["#cozinhar", "#família"]}
    monkeypatch.setattr(ai, "_ask", ask)
    out = ai.montage_caption(account("ig_davidcarreto"), [{"ficheiro": "a.mp4", "tipo": "vídeo"}], "")
    assert "NÃO SABES onde foi" in seen["prompt"]
    assert "[PREENCHER: confirmar «cozinhar»]" in out["caption"] and "[PREENCHER: confirmar «restaurante»]" in out["caption"]
    assert out["cover_text"] == "" and out["hook_text"] == "" and out["hashtags"] == ["#família"]
    ok = ai.montage_caption(account("ig_davidcarreto"), [], "Jantar no restaurante com a equipa")
    assert "«restaurante»" not in ok["caption"] and "«cozinhar»" in ok["caption"]   # só o que o David disse vale


def test_criar_and_assistant_default_music_only(client, monkeypatch, jantar):  # noqa: F811
    from carretos_social.web import app as app_mod, assistant
    _setup_admin(client)
    _login(client, "david", "segredo123")
    for n in ("a.mp4", "b.mp4"):
        _clip(jantar / n, 3, 3000)
    got = []
    monkeypatch.setattr(app_mod.jobs, "enqueue", lambda kind, args, label, **k: got.append((kind, args)) or 1)
    page = client.get("/criar").text            # Fase 3: a montagem saiu do ecrã «Criar com IA» (a rota fica)
    assert "Só música (recomendado)" not in page and 'value="montagem"' not in page
    client.post("/criar", data={"tipo": "montagem", "contas": "ig_davidcarreto", "segundos": "25",
                                "quando_ig_davidcarreto": "",
                                "existentes": ["20261204_jantar/a.mp4", "20261204_jantar/b.mp4"]})
    kind, args = got[-1]
    assert kind == "plano-cortes" and args[args.index("--som") + 1] == "musica"
    monkeypatch.setattr(assistant, "_deny", lambda *a: None)
    monkeypatch.setattr(assistant, "_me", lambda: type("U", (), {"id": 1, "creatable_accounts": []})())
    monkeypatch.setattr(assistant.jobs, "enqueue", lambda kind, args, label, **k: got.append((kind, args)) or 9)
    out = assistant.planear_cortes.call({"conta": "ig_davidcarreto", "segundos": 25,
                                         "ficheiros": ["20261204_jantar/a.mp4", "20261204_jantar/b.mp4"]})
    kind, args = got[-1]
    assert "#9" in out and "só música" in out and args[args.index("--som") + 1] == "musica"
    assert {"planear_cortes", "ver_plano_cortes", "criar_video_do_plano", "trocar_musica_plano"} <= \
        {t.name for t in assistant.TOOLS}


def test_tarefas_links_plan(client):  # noqa: F811
    from carretos_social.db import connect
    _setup_admin(client)
    _login(client, "david", "segredo123")
    with connect() as conn:
        conn.execute("INSERT INTO jobs(kind, args, label, status, log, created_at) VALUES "
                     "('plano-cortes','[]','Plano','done','Plano de cortes #7 — vê','2026-12-05')")
    assert "/montagem/plano/7" in client.get("/tarefas").text
