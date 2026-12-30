"""Transactional batch publication and lifecycle-lock regression tests."""

import hashlib
import os
import threading
import wave
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import soundfile as sf

from oneclick_cover import canonicalization
from oneclick_cover.batch_contracts import (
    MANIFEST_NAME,
    mark_cleanup_pending,
    read_completion_manifest,
    sweep_stale_staging,
    write_completion_manifest,
)
from oneclick_cover.batch_publication import publish_batch



def _write_valid_wav(path, duration=1.0):
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(8000)
        output.writeframes(b"\x00\x00" * int(8000 * duration))


def _publish_inputs(tmp_path, batch_id="batch-publish", duration=1.0, tolerance=0.02):
    staging = tmp_path / f".staging-{batch_id}"
    staging.mkdir()
    _write_valid_wav(staging / "track.wav", duration)
    final = tmp_path / "published"
    manifest = {
        "batch_id": batch_id,
        "engine_identity": "rvc@pinned-sha",
        "input_duration_seconds": duration,
        "duration_tolerance_seconds": tolerance,
    }
    return staging, final, manifest


def test_publish_batch_commits_with_one_rename_and_valid_manifest(tmp_path, monkeypatch):
    import oneclick_cover.batch_publication as publication

    staging, final, manifest = _publish_inputs(tmp_path)
    calls = []
    real_rename = publication.os.rename

    def record_rename(source, destination):
        calls.append((Path(source), Path(destination)))
        return real_rename(source, destination)

    monkeypatch.setattr(publication.os, "rename", record_rename)
    result = publish_batch(staging, final, manifest, threading.Lock())
    assert result.state == "PUBLISHED"
    assert calls == [(staging, final)]
    loaded = read_completion_manifest(final, expected_engine_identity="rvc@pinned-sha")
    assert loaded.batch_id == manifest["batch_id"]


def test_publish_batch_rejects_existing_destination_without_overwrite(tmp_path):
    staging, final, manifest = _publish_inputs(tmp_path)
    final.mkdir()
    (final / "keep.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(FileExistsError):
        publish_batch(staging, final, manifest, threading.Lock())
    assert (final / "keep.txt").read_text(encoding="utf-8") == "keep"
    assert staging.exists()


def test_publish_batch_rejects_invalid_wav_header(tmp_path):
    staging, final, manifest = _publish_inputs(tmp_path)
    (staging / "track.wav").write_bytes(b"not a wav")
    with pytest.raises(ValueError, match="invalid WAV header"):
        publish_batch(staging, final, manifest, threading.Lock())


def test_publish_batch_rejects_duration_outside_tolerance(tmp_path):
    staging, final, manifest = _publish_inputs(tmp_path, duration=1.0, tolerance=0.01)
    _write_valid_wav(staging / "track.wav", duration=1.5)
    with pytest.raises(ValueError, match="duration"):
        publish_batch(staging, final, manifest, threading.Lock())


def test_manifest_batch_name_is_bound_to_containing_directory(tmp_path):
    original = tmp_path / "original"
    original.mkdir()
    (original / "track.wav").write_bytes(b"audio")
    write_completion_manifest(original, batch_id="bound", engine_identity="rvc@pinned-sha")
    moved = tmp_path / "renamed"
    original.rename(moved)
    with pytest.raises(Exception, match="batch_name"):
        read_completion_manifest(moved, expected_engine_identity="rvc@pinned-sha")


def test_publish_batch_rejects_non_sibling_staging_and_final_paths(tmp_path):
    staging, final, manifest = _publish_inputs(tmp_path)
    other = tmp_path / "elsewhere"
    other.mkdir()
    with pytest.raises(ValueError, match="siblings"):
        publish_batch(staging, other / "published", manifest, threading.Lock())


def _assert_cancel_waits_at_hook(monkeypatch, tmp_path, hook_point):
    import oneclick_cover.batch_publication as publication

    staging, final, manifest = _publish_inputs(tmp_path, batch_id=f"race-{hook_point}")
    lifecycle_lock = threading.Lock()
    entered = threading.Event()
    release = threading.Event()
    cancel_result = []
    cancel_attempted = threading.Event()
    cancel_acquired = threading.Event()

    def hook(point):
        if point == hook_point:
            entered.set()
            assert release.wait(timeout=5)

    publisher = threading.Thread(
        target=lambda: publish_batch(
            staging, final, manifest, lifecycle_lock, _publication_hook=hook
        ),
        daemon=True,
    )
    publisher.start()
    assert entered.wait(timeout=5)

    def cancel_protocol_probe():
        cancel_attempted.set()
        with lifecycle_lock:
            cancel_result.append("already_completed" if final.exists() else "not_published")
            cancel_acquired.set()

    canceller = threading.Thread(target=cancel_protocol_probe, daemon=True)
    canceller.start()
    assert cancel_attempted.wait(timeout=5)
    # Positive bounded observation: B attempted acquisition but cannot acquire
    # while A is held at the deterministic hook barrier.
    assert not cancel_acquired.wait(timeout=0.1)
    assert canceller.is_alive()
    release.set()
    publisher.join(timeout=5)
    canceller.join(timeout=5)
    assert not publisher.is_alive()
    assert not canceller.is_alive()
    assert cancel_result == ["already_completed"]
    assert read_completion_manifest(final, expected_engine_identity="rvc@pinned-sha")


def test_publication_lock_blocks_cancel_probe_before_and_during_manifest_write(monkeypatch, tmp_path):
    _assert_cancel_waits_at_hook(monkeypatch, tmp_path, "before_manifest_write")
    # The second invocation gets a fresh tmp_path child and rebinds the hook.
    nested = tmp_path / "during"
    nested.mkdir()
    _assert_cancel_waits_at_hook(monkeypatch, nested, "during_manifest_write")


def test_publication_lock_blocks_cancel_probe_after_rename_before_published(monkeypatch, tmp_path):
    _assert_cancel_waits_at_hook(
        monkeypatch, tmp_path, "after_rename_before_published"
    )



def test_publish_batch_retries_after_destination_appears_during_manifest_preparation(tmp_path):
    staging, final, manifest = _publish_inputs(tmp_path, batch_id="retry-after-collision")

    def introduce_collision(point):
        if point == "before_manifest_write":
            final.mkdir()

    with pytest.raises(FileExistsError, match="destination already exists"):
        publish_batch(
            staging, final, manifest, threading.Lock(),
            _publication_hook=introduce_collision,
        )

    pending = staging / ".complete-pending.tmp"
    assert pending.is_file()
    final.rmdir()
    result = publish_batch(
        staging, final, manifest, threading.Lock(),
        _publication_hook=lambda _point: None,
    )
    assert result.state == "PUBLISHED"
    assert (final / MANIFEST_NAME).is_file()
    assert not (final / ".complete-pending.tmp").exists()
    assert read_completion_manifest(final, expected_engine_identity="rvc@pinned-sha")


def test_v1_jcs_manifest_is_valid_and_protects_staging_from_sweeper(tmp_path):
    staging = tmp_path / ".staging-v1-jcs"
    staging.mkdir()
    audio = b"legacy JCS-era output"
    (staging / "track.wav").write_bytes(audio)
    payload = {
        "version": 1,
        "canonicalization": "RFC8785",
        "batch_id": "v1-jcs",
        "engine_identity": "rvc@pinned-sha",
        "files": [{
            "name": "track.wav",
            "sha256": hashlib.sha256(audio).hexdigest(),
        }],
    }
    payload["self_sha256"] = hashlib.sha256(
        canonicalization.canonicalize(payload)
    ).hexdigest()
    (staging / MANIFEST_NAME).write_bytes(
        canonicalization.canonicalize(payload) + bytes([10])
    )
    assert read_completion_manifest(
        staging, expected_engine_identity="rvc@pinned-sha"
    ).batch_id == "v1-jcs"

    mark_cleanup_pending(staging)
    old = datetime.now(timezone.utc) - timedelta(hours=25)
    os.utime(staging, (old.timestamp(), old.timestamp()))
    removed = sweep_stale_staging(
        tmp_path, older_than=datetime.now(timezone.utc) - timedelta(hours=24)
    )
    assert removed == ()
    assert staging.exists()




def test_publication_durability_precedes_published_transition(tmp_path, monkeypatch):
    import oneclick_cover.batch_publication as publication

    staging, final, manifest = _publish_inputs(tmp_path, batch_id="ordered")
    events = []
    real_rename = publication.os.rename
    fsync_count = 0

    def record_fsync(descriptor):
        nonlocal fsync_count
        fsync_count += 1
        labels = {
            1: "fsync_staged_wav",
            2: "fsync_manifest",
            3: "fsync_staging_directory",
            4: "fsync_parent",
        }
        events.append(labels[fsync_count])

    def record_rename(source, destination):
        events.append("rename_staging_to_final")
        return real_rename(source, destination)

    monkeypatch.setattr(publication.os, "rename", record_rename)
    result = publish_batch(
        staging, final, manifest, threading.Lock(), _fsync=record_fsync
    )
    events.append(result.state)

    expected = ["fsync_staged_wav", "fsync_manifest"]
    if os.name != "nt":
        expected.append("fsync_staging_directory")
    expected.append("rename_staging_to_final")
    if os.name != "nt":
        expected.append("fsync_parent")
    expected.append("PUBLISHED")
    assert events == expected
    assert read_completion_manifest(final, expected_engine_identity="rvc@pinned-sha")


@pytest.mark.skipif(os.name == "nt", reason="POSIX parent-directory fsync is unsupported on Windows")
def test_parent_directory_sync_invokes_injected_fsync(tmp_path):
    import oneclick_cover.batch_publication as publication

    calls = []
    publication._sync_parent(tmp_path, lambda descriptor: calls.append(descriptor))
    assert len(calls) == 1



def test_publication_recovers_orphaned_manifest_temp_and_retries(tmp_path):
    staging, final, manifest = _publish_inputs(tmp_path, batch_id="orphan-temp")
    (staging / ".complete-interrupted.tmp").write_bytes(b"partial manifest")
    result = publish_batch(staging, final, manifest, threading.Lock())
    assert result.state == "PUBLISHED"
    assert not list(final.glob(".complete-*.tmp"))
    assert read_completion_manifest(final, expected_engine_identity="rvc@pinned-sha")


def test_publication_removes_orphan_temp_before_validating_committed_marker(tmp_path):
    staging, final, manifest = _publish_inputs(tmp_path, batch_id="committed-orphan")
    write_completion_manifest(
        staging,
        batch_id=manifest["batch_id"],
        engine_identity=manifest["engine_identity"],
        batch_name="previous-name",
    )
    (staging / ".complete-interrupted.tmp").write_bytes(b"partial manifest")

    result = publish_batch(staging, final, manifest, threading.Lock())

    assert result.state == "PUBLISHED"
    assert not list(final.glob(".complete-*.tmp"))
    assert read_completion_manifest(
        final,
        expected_engine_identity="rvc@pinned-sha",
        expected_batch_name="published",
    )


def test_publication_rebinds_valid_committed_manifest_for_new_destination(tmp_path):
    staging, first_final, manifest = _publish_inputs(tmp_path, batch_id="rebind")
    first_final.mkdir()
    # Simulate a valid committed v2 marker left in staging by a failed rename.
    first_final.rmdir()
    write_completion_manifest(
        staging,
        batch_id=manifest["batch_id"],
        engine_identity=manifest["engine_identity"],
        batch_name="previous-name",
    )
    second_final = tmp_path / "new-destination"
    result = publish_batch(staging, second_final, manifest, threading.Lock())
    assert result.state == "PUBLISHED"
    assert read_completion_manifest(
        second_final,
        expected_engine_identity="rvc@pinned-sha",
        expected_batch_name="new-destination",
    )


def test_commit_completion_manifest_syncs_staging_directory(tmp_path, monkeypatch):
    import oneclick_cover.batch_contracts as contracts

    staging = tmp_path / ".staging-sync"
    staging.mkdir()
    (staging / "track.wav").write_bytes(b"audio")
    write_completion_manifest(
        staging,
        batch_id="sync",
        engine_identity="rvc@pinned-sha",
        _defer_commit=True,
    )
    synced = []
    monkeypatch.setattr(contracts, "_fsync_directory", lambda directory, _fsync=os.fsync: synced.append(directory))
    contracts.commit_completion_manifest(staging)
    assert synced == [staging]



@pytest.mark.parametrize(
    ("duration", "tolerance"),
    [
        (float("nan"), 0.02),
        (float("inf"), 0.02),
        (-float("inf"), 0.02),
        (1.0, float("nan")),
        (1.0, float("inf")),
    ],
)
def test_publish_batch_rejects_non_finite_duration_values(
    tmp_path, duration, tolerance
):
    staging, final, manifest = _publish_inputs(
        tmp_path, batch_id="non-finite", duration=1.0, tolerance=0.02
    )
    manifest["input_duration_seconds"] = duration
    manifest["duration_tolerance_seconds"] = tolerance

    with pytest.raises(ValueError, match="finite"):
        publish_batch(staging, final, manifest, threading.Lock())

    assert staging.is_dir()
    assert not final.exists()


def test_publish_batch_rejects_flac_container_with_wav_extension(tmp_path):
    staging, final, manifest = _publish_inputs(tmp_path, batch_id="flac-disguised")
    sf.write(str(staging / "track.wav"), [0.0] * 8000, 8000, format="FLAC")

    with pytest.raises(ValueError, match="not a WAV container"):
        publish_batch(staging, final, manifest, threading.Lock())

    assert staging.is_dir()
    assert not final.exists()


def test_publish_batch_accepts_wave_format_extensible(tmp_path):
    staging, final, manifest = _publish_inputs(tmp_path, batch_id="wavex")
    sf.write(
        str(staging / "track.wav"),
        [0.0] * 8000,
        8000,
        format="WAVEX",
        subtype="PCM_16",
    )

    result = publish_batch(staging, final, manifest, threading.Lock())

    assert result.state == "PUBLISHED"
    loaded = read_completion_manifest(final, expected_engine_identity="rvc@pinned-sha")
    assert {name for name, _digest in loaded.files} == {"track.wav"}


def test_publish_batch_includes_completion_prefixed_wav_outputs(tmp_path):
    staging, final, manifest = _publish_inputs(tmp_path, batch_id="complete-prefixed")
    _write_valid_wav(staging / ".complete-mix.wav")

    result = publish_batch(staging, final, manifest, threading.Lock())

    assert result.state == "PUBLISHED"
    loaded = read_completion_manifest(final, expected_engine_identity="rvc@pinned-sha")
    assert {name for name, _digest in loaded.files} == {
        "track.wav",
        ".complete-mix.wav",
    }
