"""Pure, deterministic consent event validation and state folding.

This module deliberately implements in-memory semantics only. It does not
persist events, append to files, acquire locks, or perform artifact deletion.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from .canonicalization import canonicalize

_EVENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_PROFILE_ID_RE = re.compile(r"^vp_[A-Za-z0-9_-]{1,124}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_EVENT_TYPES = frozenset({"consent_attested", "use_revoked", "consent_withdrawn"})


class VoiceConsentEventError(ValueError):
    """Raised when consent events are invalid, conflicting, or out of order."""


def _string(value: Any, field: str, pattern: re.Pattern[str] | None = None) -> str:
    if not isinstance(value, str) or not value.strip():
        raise VoiceConsentEventError(f"{field} must be a non-empty string.")
    if pattern is not None and pattern.fullmatch(value) is None:
        raise VoiceConsentEventError(f"{field} has an invalid format.")
    return value


def validate_consent_event(event: Any) -> dict[str, Any]:
    """Validate one canonical consent event without normalizing its values."""
    if not isinstance(event, Mapping):
        raise VoiceConsentEventError("Consent event must be an object.")
    required = {
        "schema_version", "event_id", "profile_id", "event_type",
        "timestamp_ms", "actor", "reason_code", "statement_version",
        "statement_sha256",
    }
    if set(event) != required or any(not isinstance(key, str) or not key.isascii() for key in event):
        raise VoiceConsentEventError("Consent event fields do not match the exact schema.")
    version = event["schema_version"]
    if isinstance(version, bool) or not isinstance(version, int) or version != 1:
        raise VoiceConsentEventError("Consent event schema_version must be integer 1.")
    _string(event["event_id"], "event_id", _EVENT_ID_RE)
    _string(event["profile_id"], "profile_id", _PROFILE_ID_RE)
    event_type = event["event_type"]
    if not isinstance(event_type, str) or event_type not in _EVENT_TYPES:
        raise VoiceConsentEventError("event_type is not supported.")
    timestamp = event["timestamp_ms"]
    if isinstance(timestamp, bool) or not isinstance(timestamp, int) or timestamp < 1:
        raise VoiceConsentEventError("timestamp_ms must be a positive integer epoch-millisecond value.")
    _string(event["actor"], "actor")
    _string(event["reason_code"], "reason_code")
    statement_version = event["statement_version"]
    statement_hash = event["statement_sha256"]
    if event_type == "consent_attested":
        if isinstance(statement_version, bool) or not isinstance(statement_version, int) or statement_version < 1:
            raise VoiceConsentEventError("consent_attested requires a positive integer statement_version.")
        _string(statement_hash, "statement_sha256", _SHA256_RE)
    elif statement_version is not None or statement_hash is not None:
        raise VoiceConsentEventError("Revocation events must not carry consent statement material.")
    payload = dict(event)
    canonicalize(payload)
    return payload


def fold_consent_events(events: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Fold a complete event stream into deterministic per-profile consent state.

    Events are ordered by (timestamp_ms, event_id). Repeated identical event IDs
    are idempotent; reuse of an ID for different content is rejected.
    """
    unique: dict[str, dict[str, Any]] = {}
    for index, raw in enumerate(events):
        try:
            event = validate_consent_event(raw)
        except VoiceConsentEventError as exc:
            raise VoiceConsentEventError(f"events[{index}]: {exc}") from exc
        event_id = event["event_id"]
        previous = unique.get(event_id)
        if previous is not None and canonicalize(previous) != canonicalize(event):
            raise VoiceConsentEventError(f"Conflicting duplicate event_id: {event_id}.")
        unique[event_id] = event

    ordered = sorted(unique.values(), key=lambda item: (item["timestamp_ms"], item["event_id"]))
    states: dict[str, dict[str, Any]] = {}
    for event in ordered:
        profile_id = event["profile_id"]
        state = states.setdefault(profile_id, {
            "profile_id": profile_id,
            "status": "unverified",
            "blocks_new_conversions": True,
            "blocks_new_exports": True,
            "locks_existing_outputs": False,
            "erasure_started": False,
            "statement_version": None,
            "statement_sha256": None,
            "last_event_id": None,
            "last_timestamp_ms": None,
        })
        if state["last_timestamp_ms"] is not None and event["timestamp_ms"] < state["last_timestamp_ms"]:
            raise VoiceConsentEventError(f"Events for {profile_id} are not in timestamp order.")
        kind = event["event_type"]
        if kind == "consent_attested":
            if state["status"] != "unverified":
                raise VoiceConsentEventError(f"Consent cannot be attested after state {state['status']}.")
            state.update({
                "status": "confirmed",
                "blocks_new_conversions": False,
                "blocks_new_exports": False,
                "statement_version": event["statement_version"],
                "statement_sha256": event["statement_sha256"],
            })
        elif kind == "use_revoked":
            if state["status"] == "withdrawn":
                raise VoiceConsentEventError("use_revoked cannot follow consent_withdrawn.")
            state.update({
                "status": "revoked",
                "blocks_new_conversions": True,
                "blocks_new_exports": True,
            })
        else:
            state.update({
                "status": "withdrawn",
                "blocks_new_conversions": True,
                "blocks_new_exports": True,
                "locks_existing_outputs": True,
                "erasure_started": True,
            })
        state["last_event_id"] = event["event_id"]
        state["last_timestamp_ms"] = event["timestamp_ms"]

    return {key: states[key] for key in sorted(states)}
