"""Tests for the user-supplied local end-to-end cover command."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from scripts.run_local_cover import run_local_cover


def _inputs(tmp_path: Path) -> tuple[Path, Path, Path]:
    song = tmp_path / "song.wav"
    model = tmp_path / "authorized-model.pth"
    output_dir = tmp_path / "outputs"
    sf.write(song, np.full((44100, 2), 0.04, dtype=np.float32), 44100)
    model.write_bytes(b"m" * 2048)
    return song, model, output_dir


def _fake_pipeline(output_dir: Path):
    def execute(song, model, pitch, vocal_gain, instrumental_gain, output_format, destination, **kwargs):
        assert song.is_file()
        assert model.is_file()
        assert destination == output_dir.resolve()
        assert kwargs["demucs_device"] == "cpu"
        result_dir = destination / "cover_test"
        result_dir.mkdir(parents=True)
        output = result_dir / ("cover.wav" if output_format == "WAV" else "cover.mp3")
        if output_format == "WAV":
            sf.write(output, np.full((44100, 2), 0.05, dtype=np.float32), 44100)
        else:
            # The verification path requires decodable audio, so this fake MP3
            # case is intentionally not used by the unit suite.
            output.write_bytes(b"fake mp3")
        return output

    return execute


def test_local_runner_executes_pipeline_and_verifies_audio(tmp_path):
    song, model, output_dir = _inputs(tmp_path)
    output, report = run_local_cover(
        song,
        model,
        output_dir,
        rights_confirmed=True,
        model_trust_confirmed=True,
        pipeline=_fake_pipeline(output_dir),
    )

    assert output.is_file()
    assert report["result"] == "passed"
    assert report["workflow"] == "demucs-rvc-mix"
    assert report["verification"]["duration_seconds"] == 1.0


@pytest.mark.parametrize(
    ("rights_confirmed", "model_trust_confirmed", "message"),
    [
        (False, True, "Confirm that you own"),
        (True, False, "Model trust acknowledgement"),
    ],
)
def test_local_runner_requires_rights_and_checkpoint_trust_before_processing(
    tmp_path, rights_confirmed, model_trust_confirmed, message
):
    song, model, output_dir = _inputs(tmp_path)

    def unexpected_pipeline(*args, **kwargs):
        raise AssertionError("Pipeline must not run before both acknowledgements.")

    with pytest.raises(ValueError, match=message):
        run_local_cover(
            song,
            model,
            output_dir,
            rights_confirmed=rights_confirmed,
            model_trust_confirmed=model_trust_confirmed,
            pipeline=unexpected_pipeline,
        )

    assert not output_dir.exists()


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"pitch": 25}, "Pitch shift"),
        ({"vocal_gain": 2.1}, "Vocal gain"),
        ({"instrumental_gain": -0.1}, "Instrumental gain"),
        ({"demucs_segment": 8.0}, "Demucs segment"),
    ],
)
def test_local_runner_rejects_out_of_range_processing_settings(tmp_path, kwargs, message):
    song, model, output_dir = _inputs(tmp_path)
    with pytest.raises(ValueError, match=message):
        run_local_cover(
            song,
            model,
            output_dir,
            rights_confirmed=True,
            model_trust_confirmed=True,
            pipeline=_fake_pipeline(output_dir),
            **kwargs,
        )


def test_local_runner_rejects_output_outside_selected_directory(tmp_path):
    song, model, output_dir = _inputs(tmp_path)
    outside = tmp_path / "outside.wav"
    sf.write(outside, np.full((44100, 2), 0.05, dtype=np.float32), 44100)

    def escape_pipeline(*args, **kwargs):
        return outside

    with pytest.raises(RuntimeError, match="escaped"):
        run_local_cover(
            song,
            model,
            output_dir,
            rights_confirmed=True,
            model_trust_confirmed=True,
            pipeline=escape_pipeline,
        )


def test_local_runner_rejects_silent_output(tmp_path):
    song, model, output_dir = _inputs(tmp_path)

    def silent_pipeline(*args, **kwargs):
        result_dir = output_dir / "cover_silent"
        result_dir.mkdir(parents=True)
        output = result_dir / "cover.wav"
        sf.write(output, np.zeros((44100, 2), dtype=np.float32), 44100)
        return output

    with pytest.raises(RuntimeError, match="effectively silent"):
        run_local_cover(
            song,
            model,
            output_dir,
            rights_confirmed=True,
            model_trust_confirmed=True,
            pipeline=silent_pipeline,
        )
