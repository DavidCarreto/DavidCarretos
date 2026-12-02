"""A atualização reinicia o agendador uma só vez (02/12/2026: o atualizar.sh e o arranque do dashboard reiniciavam-no)."""
import json
from datetime import datetime, timedelta

from carretos_social import config
from carretos_social.web import system


def _setup(tmp_path, monkeypatch, est):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    started = (datetime.now() - timedelta(minutes=2)).isoformat(timespec="seconds")
    (tmp_path / system.STATE).write_text(json.dumps({"started": started, "by": "teste"}), encoding="utf-8")
    (tmp_path / system.LOG).write_text("✔ Dashboard a responder", encoding="utf-8")
    if est is not None:
        est = {**est, "started": est["started"](started)}
        (tmp_path / "agendador_estado.json").write_text(json.dumps(est), encoding="utf-8")
    monkeypatch.setattr(system, "git_rev", lambda: "abc1234")
    monkeypatch.setattr(system, "STARTED_AT", datetime.now())
    monkeypatch.setattr(system, "AGENDADOR_WAIT", 0 if est is not None else 2)
    calls = []
    monkeypatch.setattr(system, "restart_agendador", lambda: calls.append(1) or True)
    return calls


def _later(s):
    return (datetime.fromisoformat(s) + timedelta(seconds=40)).isoformat(timespec="seconds")


def _earlier(s):
    return (datetime.fromisoformat(s) - timedelta(hours=1)).isoformat(timespec="seconds")


def test_agendador_ja_reiniciado_pelo_script_nao_reinicia_outra_vez(tmp_path, monkeypatch):
    calls = _setup(tmp_path, monkeypatch, {"rev": "abc1234", "pid": 1, "started": _later})
    system.finish_update()
    assert calls == []
    assert json.loads((tmp_path / system.STATE).read_text())["done"]


def test_agendador_com_codigo_antigo_e_reiniciado(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    calls = _setup(tmp_path, monkeypatch, {"rev": "0ld0000", "pid": 1, "started": _earlier})
    system.finish_update()
    assert calls == [1]


def test_sem_estado_do_agendador_reinicia(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    calls = _setup(tmp_path, monkeypatch, None)
    system.finish_update()
    assert calls == [1]


def test_espera_pelo_agendador_que_esta_a_arrancar(tmp_path, monkeypatch):
    calls = _setup(tmp_path, monkeypatch, None)
    st = json.loads((tmp_path / system.STATE).read_text())

    def sleep(_):                         # durante a espera, o agendador novo escreve o estado
        (tmp_path / "agendador_estado.json").write_text(json.dumps(
            {"rev": "abc1234", "pid": 2, "started": _later(st["started"])}), encoding="utf-8")
    monkeypatch.setattr("time.sleep", sleep)
    system.finish_update()
    assert calls == []
