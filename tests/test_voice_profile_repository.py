"""Tests for transactional immutable VoiceProfile persistence."""
from __future__ import annotations

import copy
import multiprocessing
import sqlite3

import pytest

from oneclick_cover.voice_consent import VoiceConsentEventError
from oneclick_cover.voice_profiles import VoiceProfileNotEligibleError
from oneclick_cover.voice_profile_repository import (
    ProfileIdentityConflictError,
    ProfileLineageError,
    RepositorySchemaError,
    VoiceProfileRepository,
)
from test_voice_profiles import make_profile


def _append_event(database_path: str, event_id: str) -> None:
    repository = VoiceProfileRepository(database_path)
    repository.append_consent_event({
        "schema_version": 1,
        "event_id": event_id,
        "profile_id": "vp_repository_test",
        "event_type": "use_revoked",
        "timestamp_ms": 1_795_680_000_001,
        "actor": "local-user",
        "reason_code": "concurrent_test",
        "statement_version": None,
        "statement_sha256": None,
    })


def test_create_and_reopen_preserves_canonical_snapshot(tmp_path):
    path = tmp_path / "profiles.sqlite3"
    profile = make_profile()
    repository = VoiceProfileRepository(path)
    assert repository.create_profile(profile) == {
        "profile_id": profile["profile_id"], "deduplicated": False
    }
    reopened = VoiceProfileRepository(path)
    assert reopened.get_profile(profile["profile_id"]) == profile
    assert reopened.list_profiles() == (profile,)


def test_duplicate_identity_returns_original_profile_id(tmp_path):
    repository = VoiceProfileRepository(tmp_path / "profiles.sqlite3")
    first = make_profile()
    assert repository.create_profile(first)["deduplicated"] is False
    duplicate = copy.deepcopy(first)
    duplicate["profile_id"] = "vp_another_id"
    duplicate["display_name"] = "Renamed display"
    duplicate["created_at"] += 10
    result = repository.create_profile(duplicate)
    assert result == {"profile_id": first["profile_id"], "deduplicated": True}
    assert len(repository.list_profiles()) == 1


def test_profile_id_cannot_be_reused_for_different_identity(tmp_path):
    repository = VoiceProfileRepository(tmp_path / "profiles.sqlite3")
    first = make_profile()
    repository.create_profile(first)
    changed = copy.deepcopy(first)
    changed["artifacts"][0]["sha256"] = "b" * 64
    changed["artifacts"][0]["artifact_id"] = "sha256:" + "b" * 64
    with pytest.raises(ProfileIdentityConflictError):
        repository.create_profile(changed)


def test_parent_must_exist_and_lineage_is_parent_first(tmp_path):
    repository = VoiceProfileRepository(tmp_path / "profiles.sqlite3")
    child = make_profile()
    child["profile_id"] = "vp_child"
    child["derived_from_profile_id"] = "vp_missing"
    with pytest.raises(ProfileLineageError):
        repository.create_profile(child)
    parent = make_profile()
    repository.create_profile(parent)
    child["derived_from_profile_id"] = parent["profile_id"]
    child["artifacts"][0]["sha256"] = "b" * 64
    child["artifacts"][0]["artifact_id"] = "sha256:" + "b" * 64
    child["consent"]["statement_sha256"] = "b" * 64
    child["consent"]["attestation_id"] = "consent_child"
    assert repository.create_profile(child)["deduplicated"] is False


def test_unverified_import_is_visible_but_not_eligible(tmp_path):
    repository = VoiceProfileRepository(tmp_path / "profiles.sqlite3")
    profile = make_profile(consent_status="unverified")
    repository.create_profile(profile)
    assert repository.get_profile(profile["profile_id"])["status"] == "unverified"
    with pytest.raises(VoiceProfileNotEligibleError):
        repository.assert_eligible(profile["profile_id"])


def test_confirmed_profile_is_eligible_until_revoked(tmp_path):
    repository = VoiceProfileRepository(tmp_path / "profiles.sqlite3")
    profile = make_profile()
    repository.create_profile(profile)
    assert repository.assert_eligible(profile["profile_id"]) == profile
    repository.append_consent_event({
        "schema_version": 1,
        "event_id": "evt_revoke",
        "profile_id": profile["profile_id"],
        "event_type": "use_revoked",
        "timestamp_ms": profile["consent"]["attested_at"] + 1,
        "actor": "local-user",
        "reason_code": "user_requested",
        "statement_version": None,
        "statement_sha256": None,
    })
    with pytest.raises(VoiceProfileNotEligibleError):
        repository.assert_eligible(profile["profile_id"])


def test_consent_events_are_append_only_and_idempotent(tmp_path):
    path = tmp_path / "profiles.sqlite3"
    repository = VoiceProfileRepository(path)
    profile = make_profile()
    repository.create_profile(profile)
    event = {
        "schema_version": 1,
        "event_id": "evt_revoke",
        "profile_id": profile["profile_id"],
        "event_type": "use_revoked",
        "timestamp_ms": profile["consent"]["attested_at"] + 1,
        "actor": "local-user",
        "reason_code": "user_requested",
        "statement_version": None,
        "statement_sha256": None,
    }
    assert repository.append_consent_event(event) == event
    assert repository.append_consent_event(event) == event
    with sqlite3.connect(path) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM consent_events")


def test_newer_store_schema_is_rejected(tmp_path):
    path = tmp_path / "profiles.sqlite3"
    repository = VoiceProfileRepository(path)
    del repository
    with sqlite3.connect(path) as connection:
        connection.execute(
            "UPDATE repository_meta SET schema_version = 999, minimum_reader_version = 999"
        )
    with pytest.raises(RepositorySchemaError):
        VoiceProfileRepository(path)


def test_concurrent_consent_appends_are_serialized(tmp_path):
    path = str(tmp_path / "profiles.sqlite3")
    repository = VoiceProfileRepository(path)
    profile = make_profile()
    profile["profile_id"] = "vp_repository_test"
    repository.create_profile(profile)
    processes = [
        multiprocessing.Process(target=_append_event, args=(path, f"evt_{index}"))
        for index in range(2)
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(timeout=30)
        assert process.exitcode == 0
    assert len(repository.list_consent_events("vp_repository_test")) == 3
