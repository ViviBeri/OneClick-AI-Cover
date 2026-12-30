"""Durable content-addressed voice artifact storage and reference-event folding.

The store publishes raw artifacts by SHA-256. Reference counts are derived only
from the append-only JSONL event log; no mutable counter file is maintained.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping

from oneclick_cover.canonicalization import canonicalize

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_EVENT_TYPES = {"link", "unlink"}
_EVENT_FIELDS = {"event_id", "event_type", "artifact_id", "profile_id", "timestamp_ms"}


class ArtifactStoreError(RuntimeError):
    """Base class for content-addressed store failures."""


class ArtifactIntegrityError(ArtifactStoreError):
    """Raised when stored bytes do not match their content address."""


class ArtifactReferenceEventError(ArtifactStoreError):
    """Raised for invalid or contradictory reference events."""


class ArtifactDurabilityError(ArtifactStoreError):
    """Raised when the platform cannot complete the required durable publish."""


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _digest_path(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_all(descriptor: int, payload: bytes) -> None:
    view = memoryview(payload)
    while view:
        written = os.write(descriptor, view)
        if written <= 0:
            raise ArtifactDurabilityError("Reference event append made no forward progress.")
        view = view[written:]


def _artifact_digest(artifact_id: Any) -> str:
    if not isinstance(artifact_id, str) or not artifact_id.startswith("sha256:"):
        raise ArtifactReferenceEventError("artifact_id must use sha256:<lowercase-hex>.")
    digest = artifact_id.removeprefix("sha256:")
    if not _SHA256_RE.fullmatch(digest):
        raise ArtifactReferenceEventError("artifact_id must contain a lowercase SHA-256 digest.")
    return digest


def _fsync_directory(path: Path) -> None:
    if os.name == "nt":
        # MoveFileExW(MOVEFILE_WRITE_THROUGH) is used for publication on Windows.
        return
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _flush_windows_file(path: Path) -> None:
    """Flush a published file through the Windows file-system cache."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel32.CreateFileW
    create_file.argtypes = [
        ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32,
        ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
    ]
    create_file.restype = ctypes.c_void_p
    flush = kernel32.FlushFileBuffers
    flush.argtypes = [ctypes.c_void_p]
    flush.restype = ctypes.c_int
    close = kernel32.CloseHandle
    close.argtypes = [ctypes.c_void_p]
    close.restype = ctypes.c_int
    # GENERIC_READ | GENERIC_WRITE; share read/write/delete; OPEN_EXISTING.
    handle = create_file(str(path), 0x80000000 | 0x40000000, 0x1 | 0x2 | 0x4,
                         None, 3, 0x80, None)
    invalid = ctypes.c_void_p(-1).value
    if handle == invalid:
        error = ctypes.get_last_error()
        raise ArtifactDurabilityError(f"Windows artifact open for flush failed: WinError {error}.")
    try:
        if not flush(handle):
            error = ctypes.get_last_error()
            raise ArtifactDurabilityError(f"Windows artifact flush failed: WinError {error}.")
    finally:
        close(handle)


def _publish_windows(source: Path, destination: Path) -> None:
    move_file = ctypes.WinDLL("kernel32", use_last_error=True).MoveFileExW
    move_file.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint]
    move_file.restype = ctypes.c_int
    flags = 0x1 | 0x8  # MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH
    if not move_file(str(source), str(destination), flags):
        error = ctypes.get_last_error()
        raise ArtifactDurabilityError(f"Windows durable publication failed: WinError {error}.")
    _flush_windows_file(destination)


@contextmanager
def _process_lock(lock_path: Path) -> Iterator[None]:
    """Acquire an OS-level exclusive lock shared by processes on this machine."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt

            # Avoid reading a lock file while another process may hold its
            # byte-range lock; Windows can deny that read before lock acquisition.
            if lock_path.stat().st_size == 0:
                stream.seek(0)
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def validate_artifact_reference_event(event: Any) -> dict[str, Any]:
    if not isinstance(event, Mapping) or set(event) != _EVENT_FIELDS:
        raise ArtifactReferenceEventError("Reference event fields do not match the exact schema.")
    event_id = event["event_id"]
    profile_id = event["profile_id"]
    kind = event["event_type"]
    timestamp = event["timestamp_ms"]
    if not isinstance(event_id, str) or not event_id.strip():
        raise ArtifactReferenceEventError("event_id must be a non-empty string.")
    if not isinstance(profile_id, str) or not re.fullmatch(r"vp_[A-Za-z0-9_-]{1,124}", profile_id):
        raise ArtifactReferenceEventError("profile_id is invalid.")
    if not isinstance(kind, str) or kind not in _EVENT_TYPES:
        raise ArtifactReferenceEventError("event_type must be link or unlink.")
    if isinstance(timestamp, bool) or not isinstance(timestamp, int) or timestamp < 0:
        raise ArtifactReferenceEventError("timestamp_ms must be a non-negative integer.")
    _artifact_digest(event["artifact_id"])
    payload = dict(event)
    canonicalize(payload)
    return payload


def fold_artifact_reference_events(
    events: Iterable[Mapping[str, Any]],
    *,
    profile_states: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, tuple[str, ...]]:
    """Return artifact IDs mapped to sorted live profile IDs.

    A final profile state marked tombstoned, withdrawn or pending deletion does
    not contribute a live reference. Events are folded before this eligibility
    filter so a historical unlink remains valid after profile tombstoning.
    """
    unique: dict[str, dict[str, Any]] = {}
    for index, raw in enumerate(events):
        try:
            event = validate_artifact_reference_event(raw)
        except ArtifactReferenceEventError as exc:
            raise ArtifactReferenceEventError(f"events[{index}]: {exc}") from exc
        previous = unique.get(event["event_id"])
        if previous is not None and canonicalize(previous) != canonicalize(event):
            raise ArtifactReferenceEventError(
                f"Conflicting duplicate event_id: {event['event_id']}."
            )
        unique[event["event_id"]] = event

    active: dict[str, set[str]] = {}
    ordered = sorted(unique.values(), key=lambda item: (item["timestamp_ms"], item["event_id"]))
    for event in ordered:
        artifact_id = event["artifact_id"]
        profile_id = event["profile_id"]
        references = active.setdefault(artifact_id, set())
        if event["event_type"] == "link":
            if profile_id in references:
                raise ArtifactReferenceEventError(
                    f"Duplicate active link for {artifact_id} and {profile_id}."
                )
            references.add(profile_id)
        else:
            if profile_id not in references:
                raise ArtifactReferenceEventError(
                    f"Unlink without active link for {artifact_id} and {profile_id}."
                )
            references.remove(profile_id)

    states = profile_states or {}
    if not isinstance(states, Mapping):
        raise ArtifactReferenceEventError("profile_states must be a mapping.")
    result: dict[str, tuple[str, ...]] = {}
    for artifact_id in sorted(active):
        live = []
        for profile_id in sorted(active[artifact_id]):
            state = states.get(profile_id, {})
            if not isinstance(state, Mapping):
                raise ArtifactReferenceEventError(
                    f"profile_states[{profile_id!r}] must be a mapping."
                )
            if (
                state.get("tombstoned") is True
                or state.get("pending_deletion") is True
                or state.get("status") == "withdrawn"
            ):
                continue
            live.append(profile_id)
        if live:
            result[artifact_id] = tuple(live)
    return result


class VoiceArtifactStore:
    """Content-addressed store with durable publication and append-only refs."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()
        self.object_root = self.root / "objects" / "sha256"
        self.object_root.mkdir(parents=True, exist_ok=True)
        self.events_path = self.root / "artifact-reference-events.jsonl"
        self.lock_path = self.root / ".artifact-reference-events.lock"

    def _object_path(self, digest: str) -> Path:
        return self.object_root / digest[:2] / digest

    def put_bytes(self, data: bytes) -> dict[str, Any]:
        """Publish and verify immutable raw bytes before returning their address."""
        if not isinstance(data, bytes) or not data:
            raise ValueError("Artifact data must be non-empty bytes.")
        digest = _digest(data)
        destination = self._object_path(digest)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            return self.resolve(f"sha256:{digest}")

        scratch = destination.with_name(f".{digest}.{uuid.uuid4().hex}.tmp")
        try:
            with scratch.open("xb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            if scratch.stat().st_dev != destination.parent.stat().st_dev:
                raise ArtifactDurabilityError("Scratch and destination are on different volumes.")
            if os.name == "nt":
                _publish_windows(scratch, destination)
            else:
                os.replace(scratch, destination)
                _fsync_directory(destination.parent)
            actual_size = destination.stat().st_size
            actual_digest = _digest_path(destination)
            if actual_size != len(data) or actual_digest != digest:
                raise ArtifactIntegrityError("Published artifact failed post-publication verification.")
            return {
                "artifact_id": f"sha256:{digest}",
                "sha256": digest,
                "size_bytes": actual_size,
                "storage_locator": destination.relative_to(self.root).as_posix(),
            }
        finally:
            try:
                scratch.unlink()
            except FileNotFoundError:
                pass
            # Remove the digest-prefix directory when publication failed before
            # creating the destination. Ignore non-empty/raced directories.
            if not destination.exists():
                try:
                    destination.parent.rmdir()
                except OSError:
                    pass

    def resolve(self, artifact_id: str) -> dict[str, Any]:
        digest = _artifact_digest(artifact_id)
        path = self._object_path(digest)
        if not path.is_file():
            raise FileNotFoundError(f"Managed artifact is missing: {artifact_id}")
        size = path.stat().st_size
        actual = _digest(path.read_bytes())
        if actual != digest:
            raise ArtifactIntegrityError(f"Managed artifact integrity check failed: {artifact_id}")
        return {
            "artifact_id": artifact_id,
            "sha256": digest,
            "size_bytes": size,
            "storage_locator": path.relative_to(self.root).as_posix(),
        }

    def append_reference_event(self, event: Mapping[str, Any]) -> dict[str, Any]:
        """Append one validated event under a cross-process lock and fsync it."""
        payload = validate_artifact_reference_event(event)
        line = canonicalize(payload) + b"\n"
        with _process_lock(self.lock_path):
            existing = self.read_reference_events()
            for prior in existing:
                if prior["event_id"] == payload["event_id"]:
                    if canonicalize(prior) == canonicalize(payload):
                        return payload
                    raise ArtifactReferenceEventError(
                        f"Conflicting duplicate event_id: {payload['event_id']}."
                    )
            # Validate the prospective complete stream before committing bytes.
            fold_artifact_reference_events([*existing, payload])
            descriptor = os.open(self.events_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                _write_all(descriptor, line)
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            return payload

    def read_reference_events(self) -> tuple[dict[str, Any], ...]:
        if not self.events_path.exists():
            return ()
        events: list[dict[str, Any]] = []
        with self.events_path.open("rb") as stream:
            for number, raw in enumerate(stream, start=1):
                if not raw.endswith(b"\n"):
                    raise ArtifactReferenceEventError(
                        f"Reference event log has an incomplete final line at {number}."
                    )
                try:
                    event = json.loads(raw, object_pairs_hook=_unique_object)
                except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
                    raise ArtifactReferenceEventError(
                        f"Reference event log line {number} is invalid: {exc}"
                    ) from exc
                events.append(validate_artifact_reference_event(event))
        return tuple(events)


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON object key: {key!r}.")
        result[key] = value
    return result
