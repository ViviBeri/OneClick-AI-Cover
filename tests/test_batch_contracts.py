import hashlib
import json
import os
from pathlib import Path
from datetime import datetime, timedelta, timezone

import pytest

from oneclick_cover import canonicalization
from oneclick_cover.batch_contracts import (
    EngineIdentityMismatch,
    ManifestParseError,
    OutputHashMismatch,
    SelfHashMismatch,
    MANIFEST_NAME,
    BatchProgressEvent,
    mark_cleanup_pending,
    read_completion_manifest,
    sweep_stale_staging,
    write_completion_manifest,
)


def test_manifest_round_trip_validates_membership_hashes_and_engine(tmp_path):
    (tmp_path / "one.wav").write_bytes(b"first audio")
    (tmp_path / "two.wav").write_bytes(b"second audio")
    written = write_completion_manifest(
        tmp_path, batch_id="batch-1", engine_identity="rvc@pinned-sha"
    )
    loaded = read_completion_manifest(
        tmp_path, expected_engine_identity="rvc@pinned-sha"
    )
    assert loaded == written
    with pytest.raises(EngineIdentityMismatch):
        read_completion_manifest(
            tmp_path, expected_engine_identity="rvc@different-sha"
        )


def test_manifest_rejects_truncation(tmp_path):
    (tmp_path / "one.wav").write_bytes(b"audio")
    write_completion_manifest(
        tmp_path, batch_id="batch-2", engine_identity="rvc@pinned-sha"
    )
    marker = tmp_path / MANIFEST_NAME
    marker.write_bytes(marker.read_bytes()[:20])
    with pytest.raises(ManifestParseError):
        read_completion_manifest(
            tmp_path, expected_engine_identity="rvc@pinned-sha"
        )


def test_manifest_rejects_output_hash_mismatch_and_extra_files(tmp_path):
    (tmp_path / "one.wav").write_bytes(b"original audio")
    write_completion_manifest(
        tmp_path, batch_id="batch-3", engine_identity="rvc@pinned-sha"
    )
    (tmp_path / "one.wav").write_bytes(b"changed audio")
    with pytest.raises(OutputHashMismatch):
        read_completion_manifest(
            tmp_path, expected_engine_identity="rvc@pinned-sha"
        )
    (tmp_path / "one.wav").write_bytes(b"original audio")
    (tmp_path / "extra.wav").write_bytes(b"unlisted audio")
    with pytest.raises(OutputHashMismatch):
        read_completion_manifest(
            tmp_path, expected_engine_identity="rvc@pinned-sha"
        )


def test_manifest_rejects_self_hash_tampering(tmp_path):
    (tmp_path / "one.wav").write_bytes(b"audio")
    write_completion_manifest(
        tmp_path, batch_id="batch-4", engine_identity="rvc@pinned-sha"
    )
    marker = tmp_path / MANIFEST_NAME
    payload = json.loads(marker.read_text(encoding="utf-8"))
    payload["batch_id"] = "tampered"
    marker.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(SelfHashMismatch):
        read_completion_manifest(
            tmp_path, expected_engine_identity="rvc@pinned-sha"
        )


def test_progress_event_schema_validates_track_and_error_contract():
    event = BatchProgressEvent(
        batch_id="batch-5",
        track_index=1,
        track_total=2,
        track_filename="song.wav",
        event="started",
        timestamp_ms=1234,
    )
    assert event.event == "started"
    with pytest.raises(ValueError, match="error code"):
        BatchProgressEvent(
            batch_id="batch-5",
            track_index=1,
            track_total=2,
            track_filename="song.wav",
            event="failed",
            timestamp_ms=1234,
        )


def test_cleanup_pending_staging_is_removed_only_after_24_hours(tmp_path):
    staging = tmp_path / ".staging-abandoned"
    staging.mkdir()
    (staging / "partial.wav").write_bytes(b"partial")
    mark_cleanup_pending(staging)
    old = datetime.now(timezone.utc) - timedelta(hours=25)
    os.utime(staging, (old.timestamp(), old.timestamp()))
    removed = sweep_stale_staging(
        tmp_path, older_than=datetime.now(timezone.utc) - timedelta(hours=24)
    )
    assert removed == (staging,)
    assert not staging.exists()


def test_staging_sweep_preserves_recent_unmarked_and_completed_directories(tmp_path):
    recent = tmp_path / ".staging-recent"
    recent.mkdir()
    mark_cleanup_pending(recent)

    future = tmp_path / ".staging-future"
    future.mkdir()
    mark_cleanup_pending(future)
    future_time = datetime.now(timezone.utc) + timedelta(hours=2)
    os.utime(future, (future_time.timestamp(), future_time.timestamp()))

    unmarked = tmp_path / ".staging-unmarked"
    unmarked.mkdir()
    (unmarked / "partial.wav").write_bytes(b"partial")

    completed = tmp_path / ".staging-completed"
    completed.mkdir()
    (completed / "track.wav").write_bytes(b"audio")
    write_completion_manifest(
        completed, batch_id="done", engine_identity="rvc@pinned-sha"
    )
    mark_cleanup_pending(completed)
    completed_time = datetime.now(timezone.utc) - timedelta(hours=48)
    os.utime(completed, (completed_time.timestamp(), completed_time.timestamp()))

    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    removed = sweep_stale_staging(tmp_path, older_than=cutoff)

    assert removed == ()
    assert recent.exists()
    assert future.exists()
    assert unmarked.exists()
    assert completed.exists()
    assert read_completion_manifest(
        completed, expected_engine_identity="rvc@pinned-sha"
    ) is not None



def test_staging_sweep_removes_corrupt_completion_marker(tmp_path):
    staging = tmp_path / ".staging-corrupt"
    staging.mkdir()
    (staging / "partial.wav").write_bytes(b"partial")
    (staging / MANIFEST_NAME).write_text("{broken", encoding="utf-8")
    mark_cleanup_pending(staging)
    old = datetime.now(timezone.utc) - timedelta(hours=25)
    os.utime(staging, (old.timestamp(), old.timestamp()))
    removed = sweep_stale_staging(
        tmp_path, older_than=datetime.now(timezone.utc) - timedelta(hours=24)
    )
    assert removed == (staging,)
    assert not staging.exists()



def test_manifest_rejects_forged_canonicalization_identifier(tmp_path):
    (tmp_path / "one.wav").write_bytes(b"audio")
    write_completion_manifest(
        tmp_path, batch_id="forged-id", engine_identity="rvc@pinned-sha"
    )
    marker = tmp_path / MANIFEST_NAME
    payload = json.loads(marker.read_text(encoding="utf-8"))
    payload["canonicalization"] = "json.dumps"
    marker.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ManifestParseError, match="RFC 8785"):
        read_completion_manifest(
            tmp_path, expected_engine_identity="rvc@pinned-sha"
        )

def test_legacy_json_dumps_manifest_is_rejected_by_jcs_reader(tmp_path):
    (tmp_path / "legacy.wav").write_bytes(b"legacy audio")
    payload = {
        "version": 1,
        "batch_id": "legacy",
        "engine_identity": "rvc@pinned-sha",
        "files": [
            {
                "name": "legacy.wav",
                "sha256": hashlib.sha256(b"legacy audio").hexdigest(),
            }
        ],
    }
    payload["self_sha256"] = __import__("hashlib").sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    (tmp_path / MANIFEST_NAME).write_text(
        json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ),
        encoding="utf-8",
    )
    with pytest.raises(ManifestParseError, match="RFC 8785"):
        read_completion_manifest(
            tmp_path, expected_engine_identity="rvc@pinned-sha"
        )


def test_manifest_writer_and_reader_use_shared_canonicalizer(monkeypatch, tmp_path):
    (tmp_path / "one.wav").write_bytes(b"audio")
    canonical_calls = []
    original = canonicalization.canonicalize

    def recording_canonicalize(value):
        encoded = original(value)
        canonical_calls.append(encoded)
        return encoded

    monkeypatch.setattr(canonicalization, "canonicalize", recording_canonicalize)
    write_completion_manifest(
        tmp_path, batch_id="shared", engine_identity="rvc@pinned-sha"
    )

    marker_bytes = (tmp_path / MANIFEST_NAME).read_bytes()
    assert marker_bytes.endswith(bytes([10]))
    written_payload_bytes = marker_bytes[:-1]
    parsed = json.loads(written_payload_bytes.decode("utf-8"))
    original_self_hash = parsed.pop("self_sha256")

    # Reader call 3 rebuilds the payload after parsing and removing
    # self_sha256; run it before asserting the recorded canonicalizer calls.
    loaded = read_completion_manifest(
        tmp_path, expected_engine_identity="rvc@pinned-sha"
    )
    assert loaded.batch_id == "shared"

    # Writer call 1 hashes the payload before self_sha256 is inserted.
    # Writer call 2 serializes the complete payload. Reader call 3 rebuilds
    # the payload after parsing and removing self_sha256.
    assert len(canonical_calls) == 3
    assert canonical_calls[1] == written_payload_bytes
    assert canonical_calls[0] == canonical_calls[2]
    assert hashlib.sha256(canonical_calls[2]).hexdigest() == original_self_hash


# M2.2a transactional publication regression coverage.
import threading
import time
import wave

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

    monkeypatch.setattr(publication, "_publication_hook", hook)
    publisher = threading.Thread(
        target=lambda: publish_batch(staging, final, manifest, lifecycle_lock),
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



def test_publish_batch_retries_after_destination_appears_during_manifest_preparation(tmp_path, monkeypatch):
    import oneclick_cover.batch_publication as publication

    staging, final, manifest = _publish_inputs(tmp_path, batch_id="retry-after-collision")

    def introduce_collision(point):
        if point == "before_manifest_write":
            final.mkdir()

    monkeypatch.setattr(publication, "_publication_hook", introduce_collision)
    with pytest.raises(FileExistsError, match="destination already exists"):
        publish_batch(staging, final, manifest, threading.Lock())

    pending = staging / ".complete-pending.tmp"
    assert pending.is_file()
    final.rmdir()
    monkeypatch.setattr(publication, "_publication_hook", lambda _point: None)

    result = publish_batch(staging, final, manifest, threading.Lock())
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


def test_publish_batch_retries_after_destination_appears_during_manifest_preparation(tmp_path, monkeypatch):
    import oneclick_cover.batch_publication as publication

    staging, final, manifest = _publish_inputs(tmp_path, batch_id="retry-after-collision")

    def introduce_collision(point):
        if point == "before_manifest_write":
            final.mkdir()

    monkeypatch.setattr(publication, "_publication_hook", introduce_collision)
    with pytest.raises(FileExistsError, match="destination already exists"):
        publish_batch(staging, final, manifest, threading.Lock())

    assert (staging / ".complete-pending.tmp").is_file()
    final.rmdir()
    monkeypatch.setattr(publication, "_publication_hook", lambda _point: None)

    result = publish_batch(staging, final, manifest, threading.Lock())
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
        events.append("fsync_manifest" if fsync_count == 1 else "fsync_parent")

    def record_rename(source, destination):
        events.append("rename_staging_to_final")
        return real_rename(source, destination)

    monkeypatch.setattr(publication.os, "rename", record_rename)
    result = publish_batch(
        staging, final, manifest, threading.Lock(), _fsync=record_fsync
    )
    events.append(result.state)

    expected = ["fsync_manifest", "rename_staging_to_final"]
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
