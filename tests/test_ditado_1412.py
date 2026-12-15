"""Ditado escrito enquanto se fala: as frases acabadas ficam guardadas e, ao parar, só se ouve o fim."""
import numpy as np

from carretos_social import dictation

SR = dictation.SR


class FakeWhisper:
    """Finge o whisper: frases de 2 s com 0,5 s de pausa; regista quanto áudio teve de ouvir de cada vez."""
    def __init__(self):
        self.heard = []

    def __call__(self, audio):
        dur = len(audio) / SR
        self.heard.append(round(dur, 2))
        out, t, n = [], 0.0, 0
        while t + 0.3 < dur:
            end = min(t + 2.0, dur)
            out.append((t, end, f"f{n}"))
            n += 1
            t = end + 0.5
        return out


def test_frases_acabadas_nao_se_voltam_a_ouvir():
    w = FakeWhisper()
    audio = np.zeros(30 * SR, np.float32)
    for sec in range(3, 30, 3):                               # pré-visualização a cada 3 s, 30 s de conversa
        r = dictation.step("sessaoteste1", audio[: sec * SR], False, w)
        assert not r["final"] and r["texto"]
    r = dictation.step("sessaoteste1", audio, True, w)
    assert r["final"]
    assert max(w.heard) < 8                                   # nunca volta a ouvir a gravação toda
    assert w.heard[-1] < 6                                    # ao parar: só os últimos segundos


def test_sem_sessao_valida():
    assert not dictation.valid_id("../x")
    assert dictation.valid_id("a1b2c3d4e5f6")


def test_final_sem_previsualizacao():
    w = FakeWhisper()
    r = dictation.step("sessaoteste2", np.zeros(5 * SR, np.float32), True, w)
    assert r["final"] and r["texto"] == "f0 f1"
