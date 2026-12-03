from __future__ import annotations

import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import soundfile as sf


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def create_training_manifest(
    dataset_folder: Path,
    dataset_root: Path,
    rights_confirmed: bool,
) -> Path:
    """Write a private inventory for prepared RVC recordings only."""
    if not rights_confirmed:
        raise ValueError(
            "Confirm that you own or are explicitly authorized to train on every voice recording."
        )

    root = dataset_root.resolve()
    folder = dataset_folder.resolve()
    if folder.parent != root or not folder.is_dir():
        raise ValueError("Dataset folder must be an existing direct child of the managed dataset folder.")

    # Match the exact naming contract produced by prepare_recordings() and
    # inspected by dataset_quality.py; ignore unrelated WAVs in the folder.
    recordings = sorted(folder.glob("recording_*.wav"), key=lambda item: item.name.casefold())
    if not recordings:
        raise ValueError("The dataset contains no prepared recording_*.wav files.")

    entries = []
    for path in recordings:
        resolved = path.resolve()
        if resolved.parent != folder or not resolved.is_file():
            raise ValueError(f"Invalid recording path: {path.name}")
        info = sf.info(str(resolved))
        if info.frames <= 0 or info.samplerate <= 0 or info.channels <= 0:
            raise ValueError(f"Recording has invalid audio metadata: {path.name}")
        entries.append(
            {
                "filename": path.name,
                "size_bytes": resolved.stat().st_size,
                "sha256": _sha256_file(resolved),
                "duration_seconds": round(info.duration, 6),
                "sample_rate": info.samplerate,
                "channels": info.channels,
                "subtype": info.subtype,
            }
        )

    payload = {
        "schema_version": 1,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "dataset_name": folder.name,
        "rights_confirmed": True,
        "recording_count": len(entries),
        "recordings": entries,
    }
    destination = folder / "training_manifest.json"
    fd, temporary_name = tempfile.mkstemp(
        prefix=".training-manifest-", suffix=".tmp", dir=folder
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_name, destination)
    except Exception:
        try:
            os.unlink(temporary_name)
        except FileNotFoundError:
            pass
        raise
    return destination
