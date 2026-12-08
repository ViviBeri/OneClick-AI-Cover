"""Pure, deterministic lineage operations for VoiceProfile snapshots.

A snapshot has at most one parent, represented by derived_from_profile_id.
The supplied collection may be a partial view of the full lineage: erased
ancestors can remain as audit edges without retaining their profile payload.
"""
from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

from .canonicalization import canonicalize

_PROFILE_ID_RE = re.compile(r"^vp_[A-Za-z0-9_-]{1,124}$")


class VoiceLineageError(ValueError):
    """Raised when a supplied VoiceProfile lineage is ambiguous or cyclic."""


def _profile_id(value: Any, context: str) -> str:
    if not isinstance(value, str) or _PROFILE_ID_RE.fullmatch(value) is None:
        raise VoiceLineageError(f"{context} must be a valid VoiceProfile identifier.")
    return value


def validate_lineage(profiles: Iterable[Mapping[str, Any]]) -> tuple[str, ...]:
    """Validate the supplied parent-pointer graph and return deterministic order.

    The returned order is parent-before-child. Parent IDs absent from the
    supplied collection are treated as external/erased ancestors, not errors.
    Duplicate profile IDs and cycles among supplied profiles are rejected.
    """
    parents: dict[str, str | None] = {}
    for index, profile in enumerate(profiles):
        if not isinstance(profile, Mapping):
            raise VoiceLineageError(f"profiles[{index}] must be an object.")
        profile_id = _profile_id(profile.get("profile_id"), f"profiles[{index}].profile_id")
        if profile_id in parents:
            raise VoiceLineageError(f"Duplicate profile_id: {profile_id}.")
        parent = profile.get("derived_from_profile_id")
        if parent is not None:
            parent = _profile_id(parent, f"{profile_id}.derived_from_profile_id")
            if parent == profile_id:
                raise VoiceLineageError(f"Profile {profile_id} cannot derive from itself.")
        parents[profile_id] = parent

    children: dict[str, list[str]] = defaultdict(list)
    indegree = {profile_id: 0 for profile_id in parents}
    for child, parent in parents.items():
        if parent in parents:
            children[parent].append(child)
            indegree[child] += 1

    ready = sorted(profile_id for profile_id, degree in indegree.items() if degree == 0)
    ordered: list[str] = []
    while ready:
        current = ready.pop(0)
        ordered.append(current)
        for child in sorted(children[current]):
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
                ready.sort()

    if len(ordered) != len(parents):
        cyclic = sorted(profile_id for profile_id, degree in indegree.items() if degree)
        raise VoiceLineageError(f"Lineage contains a cycle involving: {', '.join(cyclic)}.")
    return tuple(ordered)


def find_duplicate_profiles(profiles: Iterable[Mapping[str, Any]]) -> tuple[tuple[str, ...], ...]:
    """Return deterministic duplicate groups without mutating or merging profiles.

    Duplicate identity is defined by the same sorted artifact SHA-256 set,
    canonical engine identity, and consent statement SHA-256. Groups contain
    sorted profile IDs and are sorted by their first ID. Missing identity
    fields fail closed.
    """
    groups: dict[bytes, list[str]] = defaultdict(list)
    seen_ids: set[str] = set()
    for index, profile in enumerate(profiles):
        if not isinstance(profile, Mapping):
            raise VoiceLineageError(f"profiles[{index}] must be an object.")
        profile_id = _profile_id(profile.get("profile_id"), f"profiles[{index}].profile_id")
        if profile_id in seen_ids:
            raise VoiceLineageError(f"Duplicate profile_id: {profile_id}.")
        seen_ids.add(profile_id)

        engine = profile.get("engine_identity")
        consent = profile.get("consent")
        artifacts = profile.get("artifacts")
        if not isinstance(engine, Mapping) or not isinstance(consent, Mapping):
            raise VoiceLineageError(f"{profile_id} is missing engine or consent identity.")
        if not isinstance(artifacts, list) or not artifacts:
            raise VoiceLineageError(f"{profile_id} must contain artifact identities.")
        statement_hash = consent.get("statement_sha256")
        if not isinstance(statement_hash, str) or not statement_hash:
            raise VoiceLineageError(f"{profile_id} is missing consent statement identity.")
        artifact_hashes: list[str] = []
        for artifact in artifacts:
            if not isinstance(artifact, Mapping):
                raise VoiceLineageError(f"{profile_id} contains an invalid artifact record.")
            digest = artifact.get("sha256")
            if not isinstance(digest, str) or not digest:
                raise VoiceLineageError(f"{profile_id} contains an artifact without a SHA-256.")
            artifact_hashes.append(digest)
        identity = {
            "artifact_sha256": sorted(artifact_hashes),
            "engine_identity": dict(engine),
            "consent_statement_sha256": statement_hash,
        }
        groups[canonicalize(identity)].append(profile_id)

    duplicates = [tuple(sorted(ids)) for ids in groups.values() if len(ids) > 1]
    return tuple(sorted(duplicates, key=lambda group: group[0]))
