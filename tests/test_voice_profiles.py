"""Contract tests for immutable, backend-neutral VoiceProfile snapshots."""
from __future__ import annotations

import copy
import hashlib
import json

import pytest

from oneclick_cover.voice_profiles import (
    CURRENT_SCHEMA_VERSION,
    MIN_SUPPORTED_SCHEMA_VERSION,
    UnsupportedSchemaVersionError,
    VoiceProfileNotEligibleError,
    VoiceProfileValidationError,
    assert_profile_eligible,
    deserialize_voice_profile,
    serialize_voice_profile,
    validate_voice_profile,
    voice_profile_sha256,
)


def make_profile(*, mode: str = "imported", consent_status: str = "confirmed") -> dict:
    digest = "a" * 64
    role = "voice_reference" if mode == "reference" else "voice_checkpoint"
    capabilities = ["reference-conditioned-conversion"] if mode == "reference" else []
    engine = {
        "provider": "local",
        "backend": "test-backend",
        "version": "1.0.0",
        "config_sha256": digest,
        "capabilities": capabilities,
    }
    engine["id"] = (
        f"{engine['provider']}/{engine['backend']}@{engine['version']}"
        f"+config_sha256:{engine['config_sha256']}"
    )
    consent = {
        "status": consent_status,
        "attestation_id": "consent_123" if consent_status != "unverified" else None,
        "statement_version": 1 if consent_status != "unverified" else None,
        "statement_sha256": digest if consent_status != "unverified" else None,
        "voice_subject": "self" if consent_status != "unverified" else None,
        "rights_basis": "self_recorded" if consent_status != "unverified" else None,
        "attested_by": "local-user" if consent_status != "unverified" else None,
        "attested_at": 1_795_680_000_000 if consent_status != "unverified" else None,
    }
    return {
        "schema_version": 1,
        "profile_id": "vp_01JTESTPROFILE",
        "derived_from_profile_id": None,
        "display_name": "My voice",
        "mode": mode,
        "status": "unverified" if consent_status == "unverified" else "ready",
        "engine_identity": engine,
        "artifacts": [{
            "artifact_id": f"sha256:{digest}",
            "role": role,
            "storage_locator": f"managed-artifacts/sha256/aa/{digest}",
            "media_type": "audio/wav" if role == "voice_reference" else "application/octet-stream",
            "sha256": digest,
            "size_bytes": 1234,
        }],
        "provenance": {
            "status": "unknown" if consent_status == "unverified" else "known",
            "source": None if consent_status == "unverified" else "self_recorded",
            "details": None,
        },
        "consent": consent,
        "evaluation_records": [],
        "created_at": 1_795_680_000_000,
    }


def test_valid_imported_profile_round_trips_as_canonical_json():
    profile = make_profile()
    encoded = serialize_voice_profile(profile)

    assert encoded == serialize_voice_profile(json.loads(encoded))
    assert deserialize_voice_profile(encoded) == profile
    assert hashlib.sha256(encoded).hexdigest() == voice_profile_sha256(profile)


def test_profile_hash_is_stable_and_uses_canonical_payload_only():
    profile = make_profile()
    assert voice_profile_sha256(profile) == voice_profile_sha256(copy.deepcopy(profile))


@pytest.mark.parametrize(
    ("needle", "duplicate"),
    [
        ('"schema_version": 1,', '"schema_version": 1, "schema_version": 1,'),
        ('"provider": "local",', '"provider": "local", "provider": "local",'),
    ],
)
def test_deserializer_rejects_duplicate_json_keys_at_every_depth(needle, duplicate):
    encoded = json.dumps(make_profile())
    assert needle in encoded
    with pytest.raises(VoiceProfileValidationError, match="Duplicate JSON object key"):
        deserialize_voice_profile(encoded.replace(needle, duplicate, 1))


@pytest.mark.parametrize("version", [0, 2, True, "1", None])
def test_unsupported_or_invalid_schema_versions_fail_with_typed_error(version):
    profile = make_profile()
    profile["schema_version"] = version
    with pytest.raises(UnsupportedSchemaVersionError):
        validate_voice_profile(profile)


def test_missing_schema_version_fails_with_typed_error():
    profile = make_profile()
    del profile["schema_version"]
    with pytest.raises(UnsupportedSchemaVersionError):
        validate_voice_profile(profile)


@pytest.mark.parametrize("mode", ["reference", "trained", "imported"])
def test_each_profile_mode_requires_its_own_artifact_role(mode):
    profile = make_profile(mode=mode)
    assert validate_voice_profile(profile)["mode"] == mode


def test_reference_profile_requires_reference_conditioning_capability():
    profile = make_profile(mode="reference")
    profile["engine_identity"]["capabilities"] = []
    with pytest.raises(VoiceProfileValidationError, match="reference-conditioned"):
        validate_voice_profile(profile)


def test_trained_profile_cannot_use_reference_recording_as_checkpoint():
    profile = make_profile(mode="trained")
    profile["artifacts"][0]["role"] = "voice_reference"
    with pytest.raises(VoiceProfileValidationError, match="voice_checkpoint"):
        validate_voice_profile(profile)


def test_artifact_hash_and_content_address_must_match():
    profile = make_profile()
    profile["artifacts"][0]["sha256"] = "b" * 64
    with pytest.raises(VoiceProfileValidationError, match="artifact_id"):
        validate_voice_profile(profile)


@pytest.mark.parametrize("locator", ["../outside/model.pth", "/absolute/model.pth", "C:/model.pth", "a//b", r"managed\model.pth"])
def test_artifact_locator_cannot_escape_or_leave_managed_store(locator):
    profile = make_profile()
    profile["artifacts"][0]["storage_locator"] = locator
    with pytest.raises(VoiceProfileValidationError, match="storage_locator"):
        validate_voice_profile(profile)


def test_artifacts_must_be_sorted_and_unique_by_content_identity():
    profile = make_profile()
    second = copy.deepcopy(profile["artifacts"][0])
    second["artifact_id"] = "sha256:" + "b" * 64
    second["sha256"] = "b" * 64
    profile["artifacts"] = [second, profile["artifacts"][0]]
    with pytest.raises(VoiceProfileValidationError, match="sorted"):
        validate_voice_profile(profile)


@pytest.mark.parametrize("value", [True, 1.5, "1795680000000"])
def test_timestamps_reject_bool_float_and_string(value):
    profile = make_profile()
    profile["created_at"] = value
    with pytest.raises(VoiceProfileValidationError, match="integer"):
        validate_voice_profile(profile)


def test_measured_float_values_are_rejected_recursively():
    profile = make_profile()
    profile["evaluation_records"] = [{"metrics": {"pitch_correlation": 0.98}}]
    with pytest.raises(VoiceProfileValidationError, match="floating-point"):
        validate_voice_profile(profile)


def test_unknown_fields_are_rejected_instead_of_silently_ignored():
    profile = make_profile()
    profile["legacy_alias"] = "value"
    with pytest.raises(VoiceProfileValidationError, match="unsupported fields"):
        validate_voice_profile(profile)


def test_engine_identity_must_bind_config_hash():
    profile = make_profile()
    profile["engine_identity"]["id"] = "local/test-backend@1.0.0"
    with pytest.raises(VoiceProfileValidationError, match="engine_identity.id"):
        validate_voice_profile(profile)


def test_unverified_legacy_profile_is_valid_but_not_eligible():
    profile = make_profile(consent_status="unverified")
    assert validate_voice_profile(profile)["status"] == "unverified"
    with pytest.raises(VoiceProfileNotEligibleError, match="consent is not confirmed"):
        assert_profile_eligible(profile)



def test_lifecycle_unverified_state_is_independent_of_confirmed_consent():
    profile = make_profile()
    profile["status"] = "unverified"
    profile["provenance"] = {"status": "unknown", "source": None, "details": None}
    assert validate_voice_profile(profile)["consent"]["status"] == "confirmed"

def test_ready_profile_requires_known_provenance():
    profile = make_profile()
    profile["provenance"] = {"status": "unknown", "source": None, "details": None}
    with pytest.raises(VoiceProfileValidationError, match="known provenance"):
        validate_voice_profile(profile)


def test_self_derivation_is_rejected():
    profile = make_profile()
    profile["derived_from_profile_id"] = profile["profile_id"]
    with pytest.raises(VoiceProfileValidationError, match="derive from itself"):
        validate_voice_profile(profile)


def test_confirmed_profile_is_eligible():
    profile = make_profile()
    assert assert_profile_eligible(profile)["profile_id"] == profile["profile_id"]


def test_revoked_consent_blocks_eligibility():
    profile = make_profile(consent_status="revoked")
    profile["status"] = "broken"
    with pytest.raises(VoiceProfileNotEligibleError, match="consent is not confirmed"):
        assert_profile_eligible(profile)


def test_deserializer_rejects_newer_schema_before_decoding_other_fields():
    payload = '{"schema_version": 2, "untrusted": {"nested": [not valid JSON]}}'
    with pytest.raises(UnsupportedSchemaVersionError, match="supported range"):
        deserialize_voice_profile(payload)


@pytest.mark.parametrize("version", [0, -1, True, 1.0, "1", None])
def test_deserializer_schema_probe_rejects_invalid_versions(version):
    payload = json.dumps({"schema_version": version})
    with pytest.raises(UnsupportedSchemaVersionError):
        deserialize_voice_profile(payload)


def test_deserializer_rejects_missing_schema_version_before_full_validation():
    payload = '{"profile_id": "vp_missing", "untrusted": [not valid JSON]}'
    with pytest.raises(UnsupportedSchemaVersionError, match="missing"):
        deserialize_voice_profile(payload)


def test_current_schema_snapshot_round_trips_byte_identically():
    assert MIN_SUPPORTED_SCHEMA_VERSION == CURRENT_SCHEMA_VERSION == 1
    original = serialize_voice_profile(make_profile())
    loaded = deserialize_voice_profile(original)
    assert serialize_voice_profile(loaded) == original


def test_rejected_snapshot_input_bytes_remain_unchanged():
    original = b'{"schema_version": 99, "profile_id": "vp_future"}'
    before = bytes(original)
    with pytest.raises(UnsupportedSchemaVersionError):
        deserialize_voice_profile(original)
    assert original == before


def test_deserializer_rejects_duplicate_schema_version_during_probe():
    payload = '{"schema_version": 1, "schema_version": 1}'
    with pytest.raises(VoiceProfileValidationError, match="Duplicate JSON object key"):
        deserialize_voice_profile(payload)
