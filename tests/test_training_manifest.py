import json
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from oneclick_cover.training_manifest import create_training_manifest


def test_manifest_records_prepared_audio_metadata_and_hashes(tmp_path: Path):
    root = tmp_path / "datasets"
    folder = root / "MyVoice"
    folder.mkdir(parents=True)
    audio = folder / "recording_001.wav"
    sf.write(audio, np.full(44100 * 3, 0.1, dtype=np.float32), 44100)
    # Unrelated WAV files must not enter the training inventory.
    sf.write(folder / "reference.wav", np.full(44100, 0.2, dtype=np.float32), 44100)

    result = create_training_manifest(folder, root, rights_confirmed=True)
    payload = json.loads(result.read_text(encoding="utf-8"))

    assert result.name == "training_manifest.json"
    assert payload["schema_version"] == 1
    assert payload["rights_confirmed"] is True
    assert payload["recording_count"] == 1
    assert [item["filename"] for item in payload["recordings"]] == [audio.name]
    assert len(payload["recordings"][0]["sha256"]) == 64
    assert payload["recordings"][0]["sample_rate"] == 44100
    assert payload["recordings"][0]["channels"] == 1
    assert payload["recordings"][0]["duration_seconds"] == 3.0


def test_manifest_requires_explicit_rights_confirmation(tmp_path: Path):
    root = tmp_path / "datasets"
    folder = root / "MyVoice"
    folder.mkdir(parents=True)
    sf.write(folder / "recording_001.wav", np.zeros(44100), 44100)

    with pytest.raises(ValueError, match="Confirm"):
        create_training_manifest(folder, root, rights_confirmed=False)


def test_manifest_rejects_dataset_outside_managed_root(tmp_path: Path):
    root = tmp_path / "datasets"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()

    with pytest.raises(ValueError, match="direct child"):
        create_training_manifest(outside, root, rights_confirmed=True)


def test_manifest_rejects_empty_prepared_dataset(tmp_path: Path):
    root = tmp_path / "datasets"
    folder = root / "Empty"
    folder.mkdir(parents=True)
    sf.write(folder / "reference.wav", np.zeros(44100), 44100)

    with pytest.raises(ValueError, match="prepared recording"):
        create_training_manifest(folder, root, rights_confirmed=True)
