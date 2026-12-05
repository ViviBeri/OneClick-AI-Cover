from pathlib import Path
from types import SimpleNamespace

import pytest

from oneclick_cover import dataset


def test_conversion_failure_preserves_existing_manifest(monkeypatch, tmp_path):
    source = tmp_path / "voice.wav"
    source.write_bytes(b"input")
    target = tmp_path / "datasets" / "MyVoice"
    target.mkdir(parents=True)
    previous = target / "recording_001.wav"
    previous.write_bytes(b"previous recording")
    manifest = target / "training_manifest.json"
    manifest.write_text('{"sha256":"previous"}', encoding="utf-8")

    monkeypatch.setattr(dataset, "_ffmpeg_path", lambda: "/tools/ffmpeg.exe")
    monkeypatch.setattr(
        dataset.subprocess,
        "run",
        lambda command, **kwargs: SimpleNamespace(
            returncode=1, stderr="conversion failed", stdout=""
        ),
    )

    with pytest.raises(RuntimeError, match="conversion failed"):
        dataset.prepare_recordings([source], "MyVoice", tmp_path / "datasets")

    assert previous.read_bytes() == b"previous recording"
    assert manifest.read_text(encoding="utf-8") == '{"sha256":"previous"}'


def test_partial_replacement_invalidates_previous_manifest(monkeypatch, tmp_path):
    first = tmp_path / "first.wav"
    second = tmp_path / "second.wav"
    first.write_bytes(b"first input")
    second.write_bytes(b"second input")
    target = tmp_path / "datasets" / "MyVoice"
    target.mkdir(parents=True)
    previous = target / "recording_001.wav"
    previous.write_bytes(b"previous recording")
    manifest = target / "training_manifest.json"
    manifest.write_text('{"sha256":"previous"}', encoding="utf-8")

    monkeypatch.setattr(dataset, "_ffmpeg_path", lambda: "/tools/ffmpeg.exe")

    def fake_run(command, **kwargs):
        Path(command[-1]).write_bytes(b"converted recording")
        return SimpleNamespace(returncode=0, stderr="", stdout="")

    monkeypatch.setattr(dataset.subprocess, "run", fake_run)
    original_move = dataset.shutil.move
    move_count = 0

    def fail_second_move(source_path, destination_path):
        nonlocal move_count
        move_count += 1
        if move_count == 2:
            raise OSError("simulated replacement failure")
        return original_move(source_path, destination_path)

    monkeypatch.setattr(dataset.shutil, "move", fail_second_move)

    with pytest.raises(OSError, match="simulated replacement failure"):
        dataset.prepare_recordings(
            [first, second], "MyVoice", tmp_path / "datasets"
        )

    assert move_count == 2
    assert not manifest.exists()
