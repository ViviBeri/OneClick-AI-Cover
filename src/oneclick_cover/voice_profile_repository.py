"""Transactional local persistence for immutable VoiceProfile snapshots.

SQLite is the authoritative profile and consent-event store. Snapshot payloads
are canonical RFC 8785 bytes; mutable display metadata is intentionally absent.
"""
from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Mapping

from .canonicalization import canonicalize
from .voice_consent import (
    VoiceConsentEventError,
    fold_consent_events,
    validate_consent_event,
)
from .voice_profiles import (
    CURRENT_SCHEMA_VERSION,
    VoiceProfileNotEligibleError,
    assert_profile_eligible,
    deserialize_voice_profile,
    serialize_voice_profile,
    validate_voice_profile,
)

STORE_SCHEMA_VERSION = 1
MINIMUM_READER_VERSION = 1


class VoiceProfileRepositoryError(RuntimeError):
    """Base error for durable VoiceProfile repository operations."""


class ProfileNotFoundError(VoiceProfileRepositoryError):
    """Raised when a requested profile does not exist."""


class ProfileIdentityConflictError(VoiceProfileRepositoryError):
    """Raised when an immutable profile ID is reused for different content."""


class ProfileLineageError(VoiceProfileRepositoryError):
    """Raised when a new profile references a missing or invalid predecessor."""


class RepositorySchemaError(VoiceProfileRepositoryError):
    """Raised when a store requires a newer reader or migration."""


class VoiceProfileRepository:
    """SQLite-backed immutable snapshots and append-only consent history."""

    def __init__(self, database_path: str | Path) -> None:
        self.database_path = Path(database_path).expanduser().resolve()
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self.database_path,
            timeout=30.0,
            isolation_level=None,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 30000")
        return connection

    def _initialize(self) -> None:
        with closing(self._connect()) as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.execute(
                    """CREATE TABLE IF NOT EXISTS repository_meta (
                        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                        schema_version INTEGER NOT NULL,
                        minimum_reader_version INTEGER NOT NULL
                    )"""
                )
                row = connection.execute(
                    "SELECT schema_version, minimum_reader_version "
                    "FROM repository_meta WHERE singleton = 1"
                ).fetchone()
                if row is None:
                    connection.execute(
                        "INSERT INTO repository_meta VALUES (1, ?, ?)",
                        (STORE_SCHEMA_VERSION, MINIMUM_READER_VERSION),
                    )
                else:
                    schema_version = int(row["schema_version"])
                    minimum_reader = int(row["minimum_reader_version"])
                    if schema_version > STORE_SCHEMA_VERSION or minimum_reader > STORE_SCHEMA_VERSION:
                        raise RepositorySchemaError(
                            "VoiceProfile store requires a newer application version."
                        )
                    if schema_version < STORE_SCHEMA_VERSION:
                        raise RepositorySchemaError(
                            "VoiceProfile store requires an explicit forward migration."
                        )
                connection.execute(
                    """CREATE TABLE IF NOT EXISTS profiles (
                        profile_id TEXT PRIMARY KEY,
                        identity_sha256 TEXT NOT NULL UNIQUE,
                        snapshot BLOB NOT NULL,
                        parent_profile_id TEXT NULL REFERENCES profiles(profile_id),
                        created_at INTEGER NOT NULL
                    )"""
                )
                connection.execute(
                    """CREATE TABLE IF NOT EXISTS consent_events (
                        event_id TEXT PRIMARY KEY,
                        profile_id TEXT NOT NULL REFERENCES profiles(profile_id),
                        timestamp_ms INTEGER NOT NULL,
                        payload BLOB NOT NULL
                    )"""
                )
                connection.execute(
                    """CREATE TRIGGER IF NOT EXISTS profiles_no_update
                    BEFORE UPDATE ON profiles BEGIN
                        SELECT RAISE(ABORT, 'VoiceProfile snapshots are immutable');
                    END"""
                )
                connection.execute(
                    """CREATE TRIGGER IF NOT EXISTS profiles_no_delete
                    BEFORE DELETE ON profiles BEGIN
                        SELECT RAISE(ABORT, 'VoiceProfile snapshots require tombstones');
                    END"""
                )
                connection.execute(
                    """CREATE TRIGGER IF NOT EXISTS consent_events_no_update
                    BEFORE UPDATE ON consent_events BEGIN
                        SELECT RAISE(ABORT, 'Consent events are append-only');
                    END"""
                )
                connection.execute(
                    """CREATE TRIGGER IF NOT EXISTS consent_events_no_delete
                    BEFORE DELETE ON consent_events BEGIN
                        SELECT RAISE(ABORT, 'Consent events are append-only');
                    END"""
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    @staticmethod
    def _identity_digest(profile: Mapping[str, Any]) -> str:
        consent = profile["consent"]
        identity = {
            "mode": profile["mode"],
            "artifact_sha256": sorted(item["sha256"] for item in profile["artifacts"]),
            "engine_identity": profile["engine_identity"],
            "consent_statement_sha256": consent["statement_sha256"],
            "provenance": profile["provenance"],
        }
        return hashlib.sha256(canonicalize(identity)).hexdigest()

    def create_profile(self, profile: Any) -> dict[str, Any]:
        """Persist a validated immutable snapshot or return its identity duplicate."""
        payload = validate_voice_profile(profile)
        snapshot = serialize_voice_profile(payload)
        identity = self._identity_digest(payload)
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                duplicate = connection.execute(
                    "SELECT profile_id FROM profiles WHERE identity_sha256 = ?",
                    (identity,),
                ).fetchone()
                if duplicate is not None:
                    connection.commit()
                    return {"profile_id": duplicate["profile_id"], "deduplicated": True}

                existing_id = connection.execute(
                    "SELECT identity_sha256 FROM profiles WHERE profile_id = ?",
                    (payload["profile_id"],),
                ).fetchone()
                if existing_id is not None:
                    raise ProfileIdentityConflictError(
                        f"Profile ID is already bound to another immutable snapshot: "
                        f"{payload['profile_id']}."
                    )

                parent_id = payload["derived_from_profile_id"]
                if parent_id is not None and connection.execute(
                    "SELECT 1 FROM profiles WHERE profile_id = ?", (parent_id,)
                ).fetchone() is None:
                    raise ProfileLineageError(
                        f"Predecessor profile does not exist: {parent_id}."
                    )

                connection.execute(
                    "INSERT INTO profiles VALUES (?, ?, ?, ?, ?)",
                    (
                        payload["profile_id"], identity, snapshot, parent_id,
                        payload["created_at"],
                    ),
                )
                consent = payload["consent"]
                if consent["status"] == "confirmed":
                    event = {
                        "schema_version": 1,
                        "event_id": consent["attestation_id"],
                        "profile_id": payload["profile_id"],
                        "event_type": "consent_attested",
                        "timestamp_ms": consent["attested_at"],
                        "actor": consent["attested_by"],
                        "reason_code": "initial_profile_attestation",
                        "statement_version": consent["statement_version"],
                        "statement_sha256": consent["statement_sha256"],
                    }
                    event = validate_consent_event(event)
                    connection.execute(
                        "INSERT INTO consent_events VALUES (?, ?, ?, ?)",
                        (
                            event["event_id"], event["profile_id"],
                            event["timestamp_ms"], canonicalize(event),
                        ),
                    )
                elif consent["status"] == "revoked":
                    event = {
                        "schema_version": 1,
                        "event_id": f"initial-revocation-{payload['profile_id']}",
                        "profile_id": payload["profile_id"],
                        "event_type": "use_revoked",
                        "timestamp_ms": max(1, payload["created_at"]),
                        "actor": consent["attested_by"],
                        "reason_code": "profile_imported_as_revoked",
                        "statement_version": None,
                        "statement_sha256": None,
                    }
                    event = validate_consent_event(event)
                    connection.execute(
                        "INSERT INTO consent_events VALUES (?, ?, ?, ?)",
                        (
                            event["event_id"], event["profile_id"],
                            event["timestamp_ms"], canonicalize(event),
                        ),
                    )
                connection.commit()
                return {"profile_id": payload["profile_id"], "deduplicated": False}
            except Exception:
                connection.rollback()
                raise

    def get_profile(self, profile_id: str) -> dict[str, Any]:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT snapshot FROM profiles WHERE profile_id = ?", (profile_id,)
            ).fetchone()
        if row is None:
            raise ProfileNotFoundError(f"VoiceProfile not found: {profile_id}.")
        return deserialize_voice_profile(bytes(row["snapshot"]))

    def list_profiles(self) -> tuple[dict[str, Any], ...]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT snapshot FROM profiles ORDER BY created_at, profile_id"
            ).fetchall()
        return tuple(deserialize_voice_profile(bytes(row["snapshot"])) for row in rows)

    def append_consent_event(self, event: Mapping[str, Any]) -> dict[str, Any]:
        """Append a validated consent transition atomically and idempotently."""
        payload = validate_consent_event(event)
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                if connection.execute(
                    "SELECT 1 FROM profiles WHERE profile_id = ?",
                    (payload["profile_id"],),
                ).fetchone() is None:
                    raise ProfileNotFoundError(
                        f"VoiceProfile not found: {payload['profile_id']}."
                    )
                prior = connection.execute(
                    "SELECT payload FROM consent_events WHERE event_id = ?",
                    (payload["event_id"],),
                ).fetchone()
                encoded = canonicalize(payload)
                if prior is not None:
                    if bytes(prior["payload"]) != encoded:
                        raise VoiceConsentEventError(
                            f"Conflicting duplicate event_id: {payload['event_id']}."
                        )
                    connection.commit()
                    return payload
                rows = connection.execute(
                    "SELECT payload FROM consent_events WHERE profile_id = ?",
                    (payload["profile_id"],),
                ).fetchall()
                events = [deserialize_event(bytes(row["payload"])) for row in rows]
                fold_consent_events([*events, payload])
                connection.execute(
                    "INSERT INTO consent_events VALUES (?, ?, ?, ?)",
                    (
                        payload["event_id"], payload["profile_id"],
                        payload["timestamp_ms"], encoded,
                    ),
                )
                connection.commit()
                return payload
            except Exception:
                connection.rollback()
                raise

    def list_consent_events(self, profile_id: str) -> tuple[dict[str, Any], ...]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT payload FROM consent_events WHERE profile_id = ? "
                "ORDER BY timestamp_ms, event_id",
                (profile_id,),
            ).fetchall()
        return tuple(deserialize_event(bytes(row["payload"])) for row in rows)

    def consent_state(self, profile_id: str) -> dict[str, Any]:
        if not self._profile_exists(profile_id):
            raise ProfileNotFoundError(f"VoiceProfile not found: {profile_id}.")
        return fold_consent_events(self.list_consent_events(profile_id)).get(
            profile_id,
            {
                "profile_id": profile_id,
                "status": "unverified",
                "blocks_new_conversions": True,
                "blocks_new_exports": True,
                "locks_existing_outputs": False,
                "erasure_started": False,
            },
        )

    def assert_eligible(self, profile_id: str) -> dict[str, Any]:
        """Re-read the snapshot and append-only consent state at the authorization point."""
        profile = self.get_profile(profile_id)
        state = self.consent_state(profile_id)
        if state["status"] != "confirmed":
            raise VoiceProfileNotEligibleError(
                f"VoiceProfile consent state is {state['status']}."
            )
        return assert_profile_eligible(profile)

    def _profile_exists(self, profile_id: str) -> bool:
        with closing(self._connect()) as connection:
            return connection.execute(
                "SELECT 1 FROM profiles WHERE profile_id = ?", (profile_id,)
            ).fetchone() is not None


def deserialize_event(data: bytes) -> dict[str, Any]:
    """Decode a stored consent event through its strict validator."""
    import json

    return validate_consent_event(json.loads(data))
