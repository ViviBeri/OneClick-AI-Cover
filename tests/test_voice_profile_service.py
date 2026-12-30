"""Tests for explicit checkpoint adoption and consent gating."""
from __future__ import annotations

import pytest

from oneclick_cover.voice_profiles import VoiceProfileNotEligibleError
from oneclick_cover.voice_profile_service import VoiceProfileService


def make_service(tmp_path):
    return VoiceProfileService(
        tmp_path / "voice-profiles.sqlite3",
        tmp_path / "voice-artifacts",
    )


def test_imported_checkpoint_is_registered_but_not_eligible(tmp_path):
    checkpoint = tmp_path / "model.pth"
    checkpoint.write_bytes(b"trusted test checkpoint bytes")
    service = make_service(tmp_path)

    profile = service.register_checkpoint(checkpoint, adopt_confirmed=True)

    assert profile["mode"] == "imported"
    assert profile["status"] == "unverified"
    assert profile["consent"]["status"] == "unverified"
    assert profile["provenance"]["status"] == "unknown"
    with pytest.raises(VoiceProfileNotEligibleError, match="No currently eligible"):
        service.assert_eligible_for_checkpoint(checkpoint)


def test_adoption_requires_explicit_confirmation(tmp_path):
    checkpoint = tmp_path / "model.pth"
    checkpoint.write_bytes(b"unadopted checkpoint")
    service = make_service(tmp_path)

    with pytest.raises(ValueError, match="adoption confirmation"):
        service.register_checkpoint(checkpoint, adopt_confirmed=False)
    assert service.repository.list_profiles() == ()


def test_attestation_creates_eligible_derived_snapshot(tmp_path):
    checkpoint = tmp_path / "model.pth"
    checkpoint.write_bytes(b"authorized test checkpoint bytes")
    service = make_service(tmp_path)
    base = service.register_checkpoint(checkpoint, adopt_confirmed=True)

    ready = service.attest_checkpoint(
        checkpoint,
        voice_subject="My own voice",
        rights_basis="I am the voice subject",
        provenance_source="Self-recorded and self-trained",
        provenance_details="Created locally from my recordings.",
        attested_by="local-user",
        adopt_confirmed=True,
        confirmed=True,
    )

    assert ready["status"] == "ready"
    assert ready["derived_from_profile_id"] == base["profile_id"]
    assert ready["consent"]["status"] == "confirmed"
    assert ready["provenance"]["status"] == "known"
    assert service.assert_eligible_for_checkpoint(checkpoint)["profile_id"] == ready["profile_id"]


def test_attestation_requires_explicit_confirmation(tmp_path):
    checkpoint = tmp_path / "model.pth"
    checkpoint.write_bytes(b"unconfirmed checkpoint")
    service = make_service(tmp_path)

    with pytest.raises(ValueError, match="voice-rights attestation"):
        service.attest_checkpoint(
            checkpoint,
            voice_subject="My voice",
            rights_basis="Self",
            provenance_source="Self-recorded",
            provenance_details="",
            attested_by="local-user",
            adopt_confirmed=True,
            confirmed=False,
        )


def test_attestation_requires_complete_provenance_and_subject(tmp_path):
    checkpoint = tmp_path / "model.pth"
    checkpoint.write_bytes(b"missing provenance checkpoint")
    service = make_service(tmp_path)

    with pytest.raises(ValueError, match="are required"):
        service.attest_checkpoint(
            checkpoint,
            voice_subject="",
            rights_basis="Self",
            provenance_source="Self-recorded",
            provenance_details="",
            attested_by="local-user",
            adopt_confirmed=True,
            confirmed=True,
        )


def test_checkpoint_content_change_invalidates_profile_match(tmp_path):
    checkpoint = tmp_path / "model.pth"
    checkpoint.write_bytes(b"original checkpoint")
    service = make_service(tmp_path)
    service.register_checkpoint(checkpoint, adopt_confirmed=True)
    checkpoint.write_bytes(b"replaced checkpoint")

    with pytest.raises(VoiceProfileNotEligibleError, match="not been adopted"):
        service.assert_eligible_for_checkpoint(checkpoint)



def test_managed_artifact_integrity_is_rechecked_before_authorization(tmp_path):
    checkpoint = tmp_path / "model.pth"
    checkpoint.write_bytes(b"checkpoint bytes")
    service = make_service(tmp_path)
    ready = service.attest_checkpoint(
        checkpoint,
        voice_subject="My own voice",
        rights_basis="I am the voice subject",
        provenance_source="Self-recorded",
        provenance_details="",
        attested_by="local-user",
        adopt_confirmed=True,
        confirmed=True,
    )
    artifact = ready["artifacts"][0]
    stored_path = service.artifacts.root / artifact["storage_locator"]
    stored_path.write_bytes(b"tampered managed artifact")

    with pytest.raises(VoiceProfileNotEligibleError, match="No currently eligible"):
        service.assert_eligible_for_checkpoint(checkpoint)


def test_consent_statement_hash_uses_canonical_versioned_document():
    import hashlib

    from oneclick_cover.canonicalization import canonicalize
    from oneclick_cover.voice_profile_service import (
        CONSENT_STATEMENT,
        CONSENT_STATEMENT_SHA256,
        CONSENT_STATEMENT_VERSION,
    )

    expected = hashlib.sha256(
        canonicalize({
            "statement": CONSENT_STATEMENT,
            "version": CONSENT_STATEMENT_VERSION,
        })
    ).hexdigest()
    assert CONSENT_STATEMENT_SHA256 == expected
