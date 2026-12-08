"""Tests for deterministic, in-memory VoiceProfile consent event folding."""
from __future__ import annotations

import copy

import pytest

from oneclick_cover.voice_consent import (
    VoiceConsentEventError,
    fold_consent_events,
    validate_consent_event,
)


def event(
    event_id: str,
    event_type: str,
    timestamp_ms: int,
    *,
    profile_id: str = "vp_consent_test",
    statement_version: int | None = None,
    statement_sha256: str | None = None,
) -> dict:
    return {
        "schema_version": 1,
        "event_id": event_id,
        "profile_id": profile_id,
        "event_type": event_type,
        "timestamp_ms": timestamp_ms,
        "actor": "local-user",
        "reason_code": "user_action",
        "statement_version": statement_version,
        "statement_sha256": statement_sha256,
    }


def attested(event_id: str = "evt_attest", timestamp_ms: int = 100) -> dict:
    return event(
        event_id,
        "consent_attested",
        timestamp_ms,
        statement_version=1,
        statement_sha256="a" * 64,
    )


def test_attestation_confirms_consent_and_unblocks_new_work():
    state = fold_consent_events([attested()])["vp_consent_test"]

    assert state["status"] == "confirmed"
    assert state["blocks_new_conversions"] is False
    assert state["blocks_new_exports"] is False
    assert state["statement_version"] == 1
    assert state["statement_sha256"] == "a" * 64


def test_use_revoked_blocks_new_work_without_locking_outputs_or_erasure():
    events = [attested(), event("evt_revoke", "use_revoked", 200)]
    state = fold_consent_events(events)["vp_consent_test"]

    assert state["status"] == "revoked"
    assert state["blocks_new_conversions"] is True
    assert state["blocks_new_exports"] is True
    assert state["locks_existing_outputs"] is False
    assert state["erasure_started"] is False


def test_consent_withdrawn_blocks_work_locks_outputs_and_starts_erasure():
    events = [attested(), event("evt_withdraw", "consent_withdrawn", 200)]
    state = fold_consent_events(events)["vp_consent_test"]

    assert state["status"] == "withdrawn"
    assert state["blocks_new_conversions"] is True
    assert state["blocks_new_exports"] is True
    assert state["locks_existing_outputs"] is True
    assert state["erasure_started"] is True


def test_consent_withdrawn_can_follow_narrow_use_revocation():
    events = [
        attested(),
        event("evt_revoke", "use_revoked", 200),
        event("evt_withdraw", "consent_withdrawn", 300),
    ]
    state = fold_consent_events(events)["vp_consent_test"]
    assert state["status"] == "withdrawn"
    assert state["erasure_started"] is True


def test_event_input_order_does_not_change_fold_result():
    events = [
        event("evt_revoke", "use_revoked", 200),
        attested(),
    ]
    assert fold_consent_events(events) == fold_consent_events(reversed(events))


def test_identical_duplicate_event_ids_are_idempotent():
    first = attested()
    assert fold_consent_events([first, copy.deepcopy(first)]) == fold_consent_events([first])


def test_conflicting_duplicate_event_ids_are_rejected():
    first = attested()
    conflicting = copy.deepcopy(first)
    conflicting["timestamp_ms"] = 101
    with pytest.raises(VoiceConsentEventError, match="Conflicting duplicate event_id"):
        fold_consent_events([first, conflicting])


def test_attestation_after_revocation_is_rejected():
    with pytest.raises(VoiceConsentEventError, match="cannot be attested"):
        fold_consent_events([
            event("evt_revoke", "use_revoked", 100),
            attested(timestamp_ms=200),
        ])


def test_narrow_revocation_after_withdrawal_is_rejected():
    with pytest.raises(VoiceConsentEventError, match="cannot follow"):
        fold_consent_events([
            attested(),
            event("evt_withdraw", "consent_withdrawn", 200),
            event("evt_revoke", "use_revoked", 300),
        ])


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("timestamp_ms", True),
        ("timestamp_ms", 1.5),
        ("statement_version", True),
        ("statement_sha256", "A" * 64),
    ],
)
def test_invalid_event_values_fail_closed(field, value):
    candidate = attested()
    candidate[field] = value
    with pytest.raises(VoiceConsentEventError):
        validate_consent_event(candidate)


def test_revocation_events_cannot_smuggle_statement_material():
    candidate = event("evt_revoke", "use_revoked", 100)
    candidate["statement_sha256"] = "a" * 64
    with pytest.raises(VoiceConsentEventError, match="must not carry"):
        validate_consent_event(candidate)


def test_unknown_event_fields_are_rejected():
    candidate = attested()
    candidate["freeform_statement"] = "not retained"
    with pytest.raises(VoiceConsentEventError, match="exact schema"):
        validate_consent_event(candidate)


def test_profiles_fold_independently_and_output_order_is_stable():
    first = event("evt_b", "use_revoked", 100, profile_id="vp_b")
    second = event("evt_a", "consent_withdrawn", 100, profile_id="vp_a")
    assert tuple(fold_consent_events([first, second])) == ("vp_a", "vp_b")
