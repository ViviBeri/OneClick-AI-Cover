"""Atomic, manifest-backed publication for completed multi-track batches.

The lifecycle lock is a process-local threading.Lock. This module deliberately
does not implement cancellation; callers that add cancellation later must use
the same lock and re-check lifecycle state after acquiring it.
"""
from __future__ import annotations

import math
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from soundfile import info as audio_info

from oneclick_cover.batch_contracts import (
    MANIFEST_NAME,
    BatchManifest,
    commit_completion_manifest,
    read_completion_manifest,
    write_completion_manifest,
)


@dataclass(frozen=True)
class PublishOutcome:
    state: str
    staging_dir: Path
    final_dir: Path
    manifest: BatchManifest


def _publication_hook(point: str) -> None:
    """Private no-op seam used only by deterministic publication race tests."""


def _validate_manifest_input(manifest: Mapping[str, object]) -> tuple[str, str, float, float]:
    batch_id = manifest.get("batch_id")
    engine_identity = manifest.get("engine_identity")
    input_duration = manifest.get("input_duration_seconds")
    tolerance = manifest.get("duration_tolerance_seconds")
    if not isinstance(batch_id, str) or not batch_id or any(c in batch_id for c in "/\\"):
        raise ValueError("manifest.batch_id must be a non-empty path-safe string.")
    if not isinstance(engine_identity, str) or not engine_identity.strip():
        raise ValueError("manifest.engine_identity must be a non-empty string.")
    if isinstance(input_duration, bool) or not isinstance(input_duration, (int, float)):
        raise ValueError("manifest.input_duration_seconds must be numeric.")
    if isinstance(tolerance, bool) or not isinstance(tolerance, (int, float)):
        raise ValueError("manifest.duration_tolerance_seconds must be numeric.")
    try:
        input_duration_value = float(input_duration)
        tolerance_value = float(tolerance)
    except (OverflowError, TypeError, ValueError) as error:
        raise ValueError("Duration and tolerance must be finite numbers.") from error
    if not math.isfinite(input_duration_value) or not math.isfinite(tolerance_value):
        raise ValueError("Duration and tolerance must be finite numbers.")
    if input_duration_value <= 0 or tolerance_value < 0:
        raise ValueError("Input duration must be positive and tolerance non-negative.")
    return batch_id, engine_identity, input_duration_value, tolerance_value


def _validate_staged_wavs(
    staging_dir: Path,
    input_duration: float,
    tolerance: float,
    _fsync=os.fsync,
) -> None:
    outputs = sorted(
        path for path in staging_dir.iterdir()
        if path.is_file()
        and path.name != MANIFEST_NAME
        and not (
            path.name.startswith(".complete-")
            and path.name.endswith(".tmp")
        )
    )
    if not outputs:
        raise ValueError("A batch must contain at least one staged WAV output.")
    for output in outputs:
        if output.suffix.lower() != ".wav" or output.stat().st_size == 0:
            raise ValueError(f"Staged output is not a non-empty WAV file: {output.name}")
        try:
            details = audio_info(str(output))
        except Exception as error:
            raise ValueError(f"Staged output has an invalid WAV header: {output.name}") from error
        if details.format not in {"WAV", "WAVEX"}:
            raise ValueError(
                f"Staged output is not a WAV container: {output.name}"
            )
        if details.duration <= 0 or abs(details.duration - input_duration) > tolerance:
            raise ValueError(
                f"Staged output duration is outside tolerance: {output.name}"
            )
        # Flush audio data before the completion manifest can make it visible.
        with output.open("rb+") as stream:
            _fsync(stream.fileno())


def _sync_parent(parent: Path, _fsync=os.fsync) -> None:
    """Persist rename metadata on POSIX; Windows relies on NTFS journaling.

    Windows directory-handle FlushFileBuffers is not a supported durability
    mechanism here. The weaker Windows metadata-durability guarantee is explicit.
    """
    if os.name == "nt":
        return
    descriptor = os.open(parent, os.O_RDONLY)
    try:
        _fsync(descriptor)
    finally:
        os.close(descriptor)


def publish_batch(
    staging_dir: Path,
    final_dir: Path,
    manifest: Mapping[str, object],
    lifecycle_lock: threading.Lock,
    *,
    _fsync=os.fsync,
    _publication_hook=_publication_hook,
) -> PublishOutcome:
    """Validate, manifest, atomically rename, sync, then mark PUBLISHED.

    The lock is held continuously across manifest creation, the single directory
    rename, parent-directory sync, and the PUBLISHED outcome transition. The
    caller owns a lifecycle lock that outlives every publication operation for
    this batch and must pass the same lock to any future cancellation protocol.
    Hold it only for this publication call. The private _fsync and
    _publication_hook parameters are deterministic test seams, not production
    caller options. The destination is checked immediately before rename. A narrow external-process
    race remains between that check and os.rename; the supported runner is
    single-process and coordinates its lifecycle with this in-process lock.
    """
    staging = Path(staging_dir)
    final = Path(final_dir)
    batch_id, engine_identity, input_duration, tolerance = _validate_manifest_input(manifest)
    if final.name in {"", ".", ".."} or not final.name:
        raise ValueError("final_dir must name a batch directory.")
    if staging.name != f".staging-{batch_id}":
        raise ValueError("staging_dir must be the sibling .staging-{batch_id} directory.")
    if staging.parent.resolve() != final.parent.resolve():
        raise ValueError("Staging and final directories must be siblings.")
    if not staging.is_dir() or not final.parent.is_dir():
        raise FileNotFoundError("Staging and destination parent directories must exist.")
    if staging.stat().st_dev != final.parent.stat().st_dev:
        raise OSError("Staging and final directories must be on the same filesystem.")

    with lifecycle_lock:
        _validate_staged_wavs(staging, input_duration, tolerance, _fsync)
        if final.exists():
            raise FileExistsError(f"Batch destination already exists: {final}")
        _publication_hook("before_manifest_write")
        # This hook is deliberately inside the manifest-writing interval: it
        # lets tests hold the publisher while the manifest has not yet committed.
        marker = staging / MANIFEST_NAME
        # Remove only publisher-owned temporary artifacts before validating
        # the committed marker; otherwise the reader counts an orphan temp file
        # as an unexpected output and rejects an otherwise recoverable retry.
        recovered_metadata = False
        for temporary in staging.glob(".complete-*.tmp"):
            temporary.unlink(missing_ok=True)
            recovered_metadata = True
        pending = staging / ".complete-pending.tmp"
        if pending.exists():
            pending.unlink()
            recovered_metadata = True
        if marker.exists():
            # Preserve typed manifest-validation errors while allowing a valid
            # marker from a previous destination name to be rebound on retry.
            read_completion_manifest(
                staging,
                expected_engine_identity=engine_identity,
                allow_batch_name_mismatch=True,
            )
            marker.unlink()
            recovered_metadata = True
        # Persist directory-entry cleanup before preparing a replacement marker.
        if recovered_metadata and os.name != "nt":
            from oneclick_cover.batch_contracts import _fsync_directory
            _fsync_directory(staging, _fsync)

        written = write_completion_manifest(
            staging,
            batch_id=batch_id,
            engine_identity=engine_identity,
            batch_name=final.name,
            _publication_hook=_publication_hook,
            _fsync=_fsync,
            _defer_commit=True,
        )
        if final.exists():
            raise FileExistsError(f"Batch destination already exists: {final}")
        commit_completion_manifest(staging, _fsync)
        # Exactly one rename is the publication commit point. Do not replace it
        # with mkdir-claim plus moving individual files.
        os.rename(staging, final)
        _publication_hook("after_rename_before_published")
        _sync_parent(final.parent, _fsync)
        outcome = PublishOutcome(
            state="PUBLISHED",
            staging_dir=staging,
            final_dir=final,
            manifest=written,
        )
        return outcome
