"""Tests for durable voice artifact storage and reference-event folding."""
from __future__ import annotations

import copy
import multiprocessing

import pytest

from oneclick_cover.voice_artifact_store import (
    ArtifactIntegrityError,
    ArtifactReferenceEventError,
    VoiceArtifactStore,
    fold_artifact_reference_events,
)


def event(event_id: str, kind: str, profile_id: str = "vp_profile1", timestamp: int = 100):
    return {
        "event_id": event_id,
        "event_type": kind,
        "artifact_id": "sha256:" + "a" * 64,
        "profile_id": profile_id,
        "timestamp_ms": timestamp,
    }


def test_put_bytes_returns_content_address_and_resolve_verifies_bytes(tmp_path):
    store = VoiceArtifactStore(tmp_path / "store")
    published = store.put_bytes(b"voice artifact bytes")
    assert published["artifact_id"] == "sha256:" + __import__("hashlib").sha256(
        b"voice artifact bytes"
    ).hexdigest()
    assert published["size_bytes"] == len(b"voice artifact bytes")
    assert store.resolve(published["artifact_id"]) == published


def test_put_bytes_is_idempotent_for_identical_content(tmp_path):
    store = VoiceArtifactStore(tmp_path / "store")
    first = store.put_bytes(b"same bytes")
    second = store.put_bytes(b"same bytes")
    assert second == first


def test_put_bytes_rejects_empty_and_non_bytes(tmp_path):
    store = VoiceArtifactStore(tmp_path / "store")
    with pytest.raises(ValueError, match="non-empty bytes"):
        store.put_bytes(b"")
    with pytest.raises(ValueError, match="non-empty bytes"):
        store.put_bytes("not bytes")


@pytest.mark.parametrize("failure_point", ["write", "flush"])
def test_scratch_write_or_flush_failure_does_not_publish_artifact(
    tmp_path, monkeypatch, failure_point
):
    from pathlib import Path

    store = VoiceArtifactStore(tmp_path / "store")
    original_open = Path.open

    class FailingStream:
        def __init__(self, stream):
            self.stream = stream

        def __enter__(self):
            self.stream.__enter__()
            return self

        def __exit__(self, *args):
            return self.stream.__exit__(*args)

        def write(self, payload):
            if failure_point == "write":
                raise OSError("injected write failure")
            return self.stream.write(payload)

        def flush(self):
            if failure_point == "flush":
                raise OSError("injected flush failure")
            return self.stream.flush()

        def fileno(self):
            return self.stream.fileno()

    def patched_open(path, *args, **kwargs):
        stream = original_open(path, *args, **kwargs)
        if path.suffix == ".tmp" and path.name.startswith("."):
            return FailingStream(stream)
        return stream

    monkeypatch.setattr(Path, "open", patched_open)
    with pytest.raises(OSError, match=f"injected {failure_point} failure"):
        store.put_bytes(b"must not publish")
    assert not [path for path in store.object_root.rglob("*") if path.is_file()]
    assert store.read_reference_events() == ()


def test_scratch_fsync_failure_does_not_publish_artifact_or_reference(tmp_path, monkeypatch):
    import oneclick_cover.voice_artifact_store as artifact_store

    store = VoiceArtifactStore(tmp_path / "store")

    def fail_fsync(_descriptor):
        raise OSError("injected fsync failure")

    monkeypatch.setattr(artifact_store.os, "fsync", fail_fsync)
    with pytest.raises(OSError, match="injected fsync failure"):
        store.put_bytes(b"must not publish")
    assert not [path for path in store.object_root.rglob("*") if path.is_file()]
    assert store.read_reference_events() == ()


def test_atomic_replace_failure_does_not_publish_artifact_or_reference(tmp_path, monkeypatch):
    import oneclick_cover.voice_artifact_store as artifact_store

    store = VoiceArtifactStore(tmp_path / "store")

    def fail_replace(_source, _destination):
        raise OSError("injected replace failure")

    if artifact_store.os.name == "nt":
        monkeypatch.setattr(artifact_store, "_publish_windows", fail_replace)
    else:
        monkeypatch.setattr(artifact_store.os, "replace", fail_replace)
    with pytest.raises(OSError, match="injected replace failure"):
        store.put_bytes(b"must not publish")
    assert not list(store.object_root.rglob("*"))
    assert store.read_reference_events() == ()


def test_resolve_rejects_modified_content(tmp_path):
    store = VoiceArtifactStore(tmp_path / "store")
    published = store.put_bytes(b"original")
    path = store.root / published["storage_locator"]
    path.write_bytes(b"tampered")
    with pytest.raises(ArtifactIntegrityError):
        store.resolve(published["artifact_id"])


def test_resolve_rejects_missing_artifact(tmp_path):
    store = VoiceArtifactStore(tmp_path / "store")
    with pytest.raises(FileNotFoundError):
        store.resolve("sha256:" + "b" * 64)


def test_reference_fold_is_deterministic_and_idempotent(tmp_path):
    store = VoiceArtifactStore(tmp_path / "store")
    first = event("event-link", "link")
    second = event("event-unlink", "unlink", timestamp=200)
    assert fold_artifact_reference_events([first, second]) == {}
    assert fold_artifact_reference_events([second, first]) == {}
    assert fold_artifact_reference_events([first, copy.deepcopy(first)]) == {
        first["artifact_id"]: ("vp_profile1",)
    }


def test_reference_fold_counts_multiple_profiles_and_sorts_ids():
    one = event("link-z", "link", "vp_z", 1)
    two = event("link-a", "link", "vp_a", 2)
    assert fold_artifact_reference_events([one, two]) == {
        one["artifact_id"]: ("vp_a", "vp_z")
    }


@pytest.mark.parametrize("state", [
    {"tombstoned": True},
    {"pending_deletion": True},
    {"status": "withdrawn"},
])
def test_ineligible_profiles_do_not_contribute_live_references(state):
    linked = event("link-one", "link")
    assert fold_artifact_reference_events(
        [linked], profile_states={"vp_profile1": state}
    ) == {}


def test_unlink_without_link_is_rejected():
    with pytest.raises(ArtifactReferenceEventError, match="without active link"):
        fold_artifact_reference_events([event("unlink-one", "unlink")])


def test_duplicate_active_link_is_rejected():
    with pytest.raises(ArtifactReferenceEventError, match="Duplicate active link"):
        fold_artifact_reference_events([
            event("link-one", "link", timestamp=1),
            event("link-two", "link", timestamp=2),
        ])


def test_conflicting_event_id_is_rejected():
    first = event("same-id", "link")
    conflicting = event("same-id", "link", profile_id="vp_other")
    with pytest.raises(ArtifactReferenceEventError, match="Conflicting duplicate"):
        fold_artifact_reference_events([first, conflicting])


def test_event_validation_rejects_bool_timestamp_and_unknown_fields():
    invalid = event("event-1", "link")
    invalid["timestamp_ms"] = True
    with pytest.raises(ArtifactReferenceEventError, match="integer"):
        fold_artifact_reference_events([invalid])
    invalid = event("event-2", "link")
    invalid["extra"] = "not allowed"
    with pytest.raises(ArtifactReferenceEventError, match="exact schema"):
        fold_artifact_reference_events([invalid])


def test_append_reference_events_are_persisted_and_idempotent(tmp_path):
    root = tmp_path / "store"
    store = VoiceArtifactStore(root)
    linked = event("event-link", "link")
    assert store.append_reference_event(linked) == linked
    assert store.append_reference_event(linked) == linked
    assert store.read_reference_events() == (linked,)
    assert store.events_path.read_bytes().endswith(b"\n")


def test_append_rejects_conflicting_ids_and_invalid_transitions(tmp_path):
    store = VoiceArtifactStore(tmp_path / "store")
    linked = event("event-link", "link")
    store.append_reference_event(linked)
    with pytest.raises(ArtifactReferenceEventError, match="Conflicting duplicate"):
        store.append_reference_event(event("event-link", "unlink"))
    with pytest.raises(ArtifactReferenceEventError, match="without active link"):
        store.append_reference_event(event("event-unlink", "unlink", timestamp=50))


def test_incomplete_event_log_fails_closed(tmp_path):
    store = VoiceArtifactStore(tmp_path / "store")
    store.events_path.write_bytes(b'{"event_id":"partial"}')
    with pytest.raises(ArtifactReferenceEventError, match="incomplete final line"):
        store.read_reference_events()



def _append_from_child(root: str, profile_id: str) -> None:
    child_store = VoiceArtifactStore(root)
    child_store.append_reference_event(
        event(f"event-{profile_id}", "link", profile_id, 100)
    )


def test_cross_process_reference_appends_do_not_interleave_or_drop_events(tmp_path):
    root = str(tmp_path / "shared-store")
    processes = [
        multiprocessing.Process(target=_append_from_child, args=(root, "vp_first")),
        multiprocessing.Process(target=_append_from_child, args=(root, "vp_second")),
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(timeout=20)
        assert process.exitcode == 0
    events = VoiceArtifactStore(root).read_reference_events()
    assert {item["profile_id"] for item in events} == {"vp_first", "vp_second"}
    assert len(events) == 2
