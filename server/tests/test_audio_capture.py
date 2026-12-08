"""Captura de audio del PC con un `soundcard` falso: varias salidas, mezcla y micrófonos que fallan."""

from __future__ import annotations

import asyncio
import sys
import types

import numpy as np
import pytest

from asistente.appsys import audio

RATE = 48000
FRAMES = int(RATE * audio.BLOCK_SECONDS)


class FakeRecorder:
    def __init__(self, level: float, fail_on_open: bool = False) -> None:
        self.level = level
        self.fail_on_open = fail_on_open

    def __enter__(self) -> FakeRecorder:
        if self.fail_on_open:
            raise AssertionError("")  # soundcard lanza esto con un micrófono ocupado
        return self

    def __exit__(self, *exc) -> None:
        return None

    def record(self, numframes: int):
        import time

        time.sleep(0.01)
        return np.full((numframes, 2), self.level, dtype=np.float32)


class FakeDevice:
    def __init__(self, name: str, level: float = 0.0, *, broken: bool = False) -> None:
        self.name, self.id, self.level, self.broken, self.channels = name, name, level, broken, 2

    def recorder(self, samplerate, channels, blocksize):
        return FakeRecorder(self.level, self.broken)


@pytest.fixture
def fake_sc(monkeypatch):
    module = types.SimpleNamespace()
    module.speakers = [FakeDevice("Altavoces"), FakeDevice("Monitor", 0.4)]
    module.mics = [FakeDevice("Cámara", 0.1, broken=True), FakeDevice("Micro", 0.2)]
    module.all_speakers = lambda: module.speakers
    module.get_microphone = lambda ident, include_loopback: next(s for s in module.speakers if s.id == ident)
    module.all_microphones = lambda include_loopback=False: module.mics
    module.default_microphone = lambda: module.mics[0]
    monkeypatch.setitem(sys.modules, "soundcard", module)
    return module


async def _take(source: str, device: str = "", count: int = 5) -> list:
    blocks = []
    gen = audio.pc_blocks(source, device)
    try:
        async for block in gen:
            blocks.append(block)
            if len(blocks) >= count:
                break
    finally:
        await gen.aclose()
    return blocks


def test_sin_dispositivo_se_escuchan_todas_las_salidas(fake_sc):
    # La app suena por «Monitor», que no es la salida predeterminada (la primera).
    blocks = asyncio.run(_take("pc"))
    assert len(blocks) == 5
    assert float(np.abs(blocks[-1]).max()) == pytest.approx(0.4, abs=1e-3)


def test_con_dispositivo_solo_esa_salida(fake_sc):
    blocks = asyncio.run(_take("pc", "Altavoces"))
    assert float(np.abs(blocks[-1]).max()) == 0.0


def test_las_salidas_se_suman_y_no_pasan_de_uno(fake_sc):
    fake_sc.speakers = [FakeDevice("A", 0.7), FakeDevice("B", 0.6)]
    blocks = asyncio.run(_take("pc"))
    assert float(blocks[-1].max()) == 1.0


def test_una_salida_que_no_abre_no_impide_escuchar_las_demas(fake_sc):
    fake_sc.speakers = [FakeDevice("Rota", 0.9, broken=True), FakeDevice("Buena", 0.3)]
    blocks = asyncio.run(_take("pc"))
    assert float(np.abs(blocks[-1]).max()) == pytest.approx(0.3, abs=1e-3)


def test_salida_inexistente(fake_sc):
    with pytest.raises(audio.AudioUnavailable, match="No existe la salida"):
        asyncio.run(_take("pc", "Otra"))


def test_microfono_predeterminado_ocupado_usa_otro(fake_sc):
    blocks = asyncio.run(_take("mic"))
    assert float(np.abs(blocks[-1]).max()) == pytest.approx(0.2, abs=1e-3)


def test_ningun_microfono_abre_da_un_error_legible(fake_sc):
    fake_sc.mics = [FakeDevice("Cámara", 0.1, broken=True)]
    with pytest.raises(audio.AudioUnavailable, match="Cámara: AssertionError"):
        asyncio.run(_take("mic"))
