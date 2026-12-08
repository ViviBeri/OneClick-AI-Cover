//! Transactional, append-only storage for voice profiles and consent history.
//!
//! Profile snapshots are immutable. Changes create a new profile ID and may
//! reference an existing parent snapshot. Consent changes are append-only events;
//! conversion eligibility always uses the latest stored event, not the snapshot.

use anyhow::{anyhow, bail, Context, Result};
use rusqlite::{params, Connection, OptionalExtension, TransactionBehavior};
use serde::{Deserialize, Serialize};
use std::{path::Path, sync::Mutex};

use crate::contracts::{
    ConsentAttestation, ConsentStatus, ProvenanceStatus, VoiceProfile, VoiceProfileStatus,
};

const STORE_SCHEMA_VERSION: i64 = 1;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ConsentEvent {
    pub profile_id: String,
    pub attestation: ConsentAttestation,
}

pub struct VoiceProfileStore {
    connection: Mutex<Connection>,
}

impl VoiceProfileStore {
    /// Open a persistent voice-profile database.
    pub fn open(path: impl AsRef<Path>) -> Result<Self> {
        let path = path.as_ref();
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent).with_context(|| {
                format!(
                    "Cannot create voice-profile database directory: {}",
                    parent.display()
                )
            })?;
        }
        let connection = Connection::open(path)
            .with_context(|| format!("Cannot open voice-profile database: {}", path.display()))?;
        Self::initialize(connection)
    }

    /// Create an isolated in-memory store for tests.
    #[cfg(test)]
    pub fn in_memory() -> Result<Self> {
        Self::initialize(Connection::open_in_memory()?)
    }

    fn initialize(connection: Connection) -> Result<Self> {
        connection.execute_batch(
            "PRAGMA foreign_keys = ON;
             CREATE TABLE IF NOT EXISTS voice_store_meta (
                 singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                 schema_version INTEGER NOT NULL
             );
             INSERT OR IGNORE INTO voice_store_meta(singleton, schema_version)
             VALUES (1, 1);
             CREATE TABLE IF NOT EXISTS voice_profiles (
                 profile_id TEXT PRIMARY KEY,
                 parent_profile_id TEXT REFERENCES voice_profiles(profile_id),
                 snapshot_json TEXT NOT NULL,
                 created_at TEXT NOT NULL
             );
             CREATE INDEX IF NOT EXISTS idx_voice_profiles_parent
                 ON voice_profiles(parent_profile_id);
             CREATE TABLE IF NOT EXISTS consent_events (
                 sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                 attestation_id TEXT NOT NULL UNIQUE,
                 profile_id TEXT NOT NULL REFERENCES voice_profiles(profile_id),
                 status TEXT NOT NULL CHECK (status IN ('confirmed', 'unverified', 'revoked')),
                 statement_version INTEGER NOT NULL CHECK (statement_version > 0),
                 statement_sha256 TEXT NOT NULL,
                 voice_subject TEXT NOT NULL,
                 rights_basis TEXT NOT NULL,
                 attested_by TEXT NOT NULL,
                 attested_at TEXT NOT NULL
             );
             CREATE INDEX IF NOT EXISTS idx_consent_events_profile
                 ON consent_events(profile_id, sequence);
             CREATE TRIGGER IF NOT EXISTS consent_events_no_update
             BEFORE UPDATE ON consent_events
             BEGIN SELECT RAISE(ABORT, 'consent events are append-only'); END;
             CREATE TRIGGER IF NOT EXISTS consent_events_no_delete
             BEFORE DELETE ON consent_events
             BEGIN SELECT RAISE(ABORT, 'consent events are append-only'); END;",
        )?;
        let version: i64 = connection.query_row(
            "SELECT schema_version FROM voice_store_meta WHERE singleton = 1",
            [],
            |row| row.get(0),
        )?;
        if version != STORE_SCHEMA_VERSION {
            bail!("Unsupported voice store schema version: {version}");
        }
        Ok(Self {
            connection: Mutex::new(connection),
        })
    }

    /// Insert an immutable profile snapshot and its initial consent event atomically.
    /// A derived profile must reference a snapshot that already exists.
    pub fn insert_profile(&self, profile: &VoiceProfile) -> Result<()> {
        profile.validate()?;
        let snapshot = serde_json::to_string(profile)?;
        let mut connection = self.lock()?;
        let transaction = connection.transaction_with_behavior(TransactionBehavior::Immediate)?;

        if let Some(parent_id) = &profile.derived_from_profile_id {
            let parent_exists: bool = transaction.query_row(
                "SELECT EXISTS(SELECT 1 FROM voice_profiles WHERE profile_id = ?1)",
                [parent_id],
                |row| row.get(0),
            )?;
            if !parent_exists {
                bail!("Parent voice profile does not exist: {parent_id}");
            }
        }

        transaction.execute(
            "INSERT INTO voice_profiles(profile_id, parent_profile_id, snapshot_json, created_at)
             VALUES (?1, ?2, ?3, ?4)",
            params![
                profile.profile_id,
                profile.derived_from_profile_id,
                snapshot,
                profile.created_at.to_rfc3339()
            ],
        )?;
        insert_consent_event(&transaction, &profile.profile_id, &profile.consent)?;
        transaction.commit()?;
        Ok(())
    }

    /// Append a new consent/revocation event. Existing events cannot be modified.
    pub fn append_consent_event(
        &self,
        profile_id: &str,
        attestation: &ConsentAttestation,
    ) -> Result<()> {
        validate_attestation(attestation)?;
        let connection = self.lock()?;
        insert_consent_event(&connection, profile_id, attestation)
    }

    pub fn get_profile(&self, profile_id: &str) -> Result<Option<VoiceProfile>> {
        let connection = self.lock()?;
        let snapshot: Option<String> = connection
            .query_row(
                "SELECT snapshot_json FROM voice_profiles WHERE profile_id = ?1",
                [profile_id],
                |row| row.get(0),
            )
            .optional()?;
        snapshot
            .map(|json| serde_json::from_str(&json).context("Stored voice profile is invalid"))
            .transpose()
    }

    /// Verify every managed artifact as well as the latest consent event.
    /// Call this gate immediately before conversion and again before export/share.
    pub fn eligible_for_conversion_with_artifacts(
        &self,
        profile_id: &str,
        managed_root: impl AsRef<Path>,
    ) -> Result<VoiceProfile> {
        let profile = self.eligible_for_conversion(profile_id)?;
        for artifact in &profile.artifacts {
            crate::artifacts::verify_managed_artifact(&managed_root, artifact)?;
        }
        Ok(profile)
    }

    /// Check structural state and the latest authoritative consent event.
    pub fn eligible_for_conversion(&self, profile_id: &str) -> Result<VoiceProfile> {
        let connection = self.lock()?;
        let snapshot: String = connection
            .query_row(
                "SELECT snapshot_json FROM voice_profiles WHERE profile_id = ?1",
                [profile_id],
                |row| row.get(0),
            )
            .optional()?
            .ok_or_else(|| anyhow!("Unknown voice profile: {profile_id}"))?;
        let profile: VoiceProfile =
            serde_json::from_str(&snapshot).context("Stored voice profile is invalid")?;
        profile.validate()?;

        if profile.status != VoiceProfileStatus::Ready {
            bail!("Voice profile is not ready for conversion.");
        }
        if profile.provenance.status != ProvenanceStatus::Known {
            bail!("Voice profile provenance is unknown.");
        }

        let latest_status: Option<String> = connection
            .query_row(
                "SELECT status FROM consent_events
                 WHERE profile_id = ?1 ORDER BY sequence DESC LIMIT 1",
                [profile_id],
                |row| row.get(0),
            )
            .optional()?;
        if latest_status.as_deref() != Some("confirmed") {
            bail!("Latest authoritative consent event is not confirmed.");
        }
        Ok(profile)
    }

    fn lock(&self) -> Result<std::sync::MutexGuard<'_, Connection>> {
        self.connection
            .lock()
            .map_err(|_| anyhow!("Voice-profile database lock was poisoned"))
    }
}

fn validate_attestation(attestation: &ConsentAttestation) -> Result<()> {
    if attestation.attestation_id.trim().is_empty()
        || attestation.voice_subject.trim().is_empty()
        || attestation.rights_basis.trim().is_empty()
        || attestation.attested_by.trim().is_empty()
        || attestation.statement_version == 0
        || attestation.statement_sha256.len() != 64
        || !attestation
            .statement_sha256
            .bytes()
            .all(|byte| byte.is_ascii_hexdigit())
    {
        bail!("Consent attestation is incomplete or has an invalid statement digest.");
    }
    Ok(())
}

fn insert_consent_event(
    connection: &Connection,
    profile_id: &str,
    attestation: &ConsentAttestation,
) -> Result<()> {
    validate_attestation(attestation)?;
    let status = match attestation.status {
        ConsentStatus::Confirmed => "confirmed",
        ConsentStatus::Unverified => "unverified",
        ConsentStatus::Revoked => "revoked",
    };
    connection.execute(
        "INSERT INTO consent_events(
             attestation_id, profile_id, status, statement_version,
             statement_sha256, voice_subject, rights_basis, attested_by, attested_at
         ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9)",
        params![
            attestation.attestation_id,
            profile_id,
            status,
            attestation.statement_version,
            attestation.statement_sha256,
            attestation.voice_subject,
            attestation.rights_basis,
            attestation.attested_by,
            attestation.attested_at.to_rfc3339()
        ],
    )?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::VoiceProfileStore;
    use crate::contracts::{ConsentStatus, VoiceProfile};
    use chrono::{TimeZone, Utc};

    fn profile() -> VoiceProfile {
        let digest = "b".repeat(64);
        VoiceProfile {
            schema_version: 1,
            profile_id: "vp_store_test".into(),
            derived_from_profile_id: None,
            display_name: "Store test".into(),
            mode: crate::contracts::VoiceProfileMode::Imported,
            status: crate::contracts::VoiceProfileStatus::Ready,
            engine_identity: crate::contracts::EngineIdentity {
                id: format!("local/rvc@1.0.0+config_sha256:{digest}"),
                provider: "local".into(),
                backend: "rvc".into(),
                version: "1.0.0".into(),
                config_sha256: digest.clone(),
                capabilities: vec![],
            },
            artifacts: vec![crate::contracts::ArtifactReference {
                artifact_id: format!("sha256:{digest}"),
                role: "voice_checkpoint".into(),
                storage_locator: "managed/test.pth".into(),
                media_type: "application/x-pytorch".into(),
                sha256: digest.clone(),
                size_bytes: 8,
            }],
            provenance: crate::contracts::Provenance {
                status: crate::contracts::ProvenanceStatus::Known,
                source: Some("user_attested".into()),
                details: None,
            },
            consent: crate::contracts::ConsentAttestation {
                status: ConsentStatus::Confirmed,
                attestation_id: "consent_initial".into(),
                statement_version: 1,
                statement_sha256: digest,
                voice_subject: "self".into(),
                rights_basis: "self_recorded".into(),
                attested_by: "local-user".into(),
                attested_at: Utc.with_ymd_and_hms(2026, 12, 8, 0, 0, 0).unwrap(),
            },
            evaluation_records: vec![],
            created_at: Utc.with_ymd_and_hms(2026, 12, 8, 0, 0, 0).unwrap(),
        }
    }

    #[test]
    fn stores_immutable_snapshots_and_rechecks_latest_consent() {
        let store = VoiceProfileStore::in_memory().unwrap();
        let profile = profile();
        store.insert_profile(&profile).unwrap();
        assert!(store.eligible_for_conversion(&profile.profile_id).is_ok());

        let mut revoked = profile.consent.clone();
        revoked.status = ConsentStatus::Revoked;
        revoked.attestation_id = "consent_revoked".into();
        revoked.attested_at = Utc.with_ymd_and_hms(2026, 12, 8, 1, 0, 0).unwrap();
        store
            .append_consent_event(&profile.profile_id, &revoked)
            .unwrap();

        assert!(store.eligible_for_conversion(&profile.profile_id).is_err());
        assert_eq!(
            store.get_profile(&profile.profile_id).unwrap(),
            Some(profile)
        );
    }

    #[test]
    fn unverified_imports_are_never_conversion_eligible() {
        let store = VoiceProfileStore::in_memory().unwrap();
        let mut imported = profile();
        imported.profile_id = "vp_unverified_import".into();
        imported.status = crate::contracts::VoiceProfileStatus::Unverified;
        imported.provenance.status = crate::contracts::ProvenanceStatus::Unknown;
        imported.provenance.source = Some("unverified_upload".into());
        imported.consent.status = ConsentStatus::Unverified;
        imported.consent.attestation_id = "consent_pending_import".into();

        store.insert_profile(&imported).unwrap();
        assert!(store.eligible_for_conversion(&imported.profile_id).is_err());

        let mut ready_without_provenance = imported.clone();
        ready_without_provenance.profile_id = "vp_unknown_provenance".into();
        ready_without_provenance.status = crate::contracts::VoiceProfileStatus::Ready;
        ready_without_provenance.consent.status = ConsentStatus::Confirmed;
        ready_without_provenance.consent.attestation_id = "consent_confirmed_unknown".into();
        store.insert_profile(&ready_without_provenance).unwrap();
        assert!(store
            .eligible_for_conversion(&ready_without_provenance.profile_id)
            .is_err());
    }

    #[test]
    fn rejects_missing_parent_and_duplicate_snapshot() {
        let store = VoiceProfileStore::in_memory().unwrap();
        let mut derived = profile();
        derived.profile_id = "vp_derived".into();
        derived.derived_from_profile_id = Some("vp_missing".into());
        assert!(store.insert_profile(&derived).is_err());

        let original = profile();
        store.insert_profile(&original).unwrap();
        assert!(store.insert_profile(&original).is_err());
    }

    #[test]
    fn consent_events_are_append_only() {
        let store = VoiceProfileStore::in_memory().unwrap();
        let profile = profile();
        store.insert_profile(&profile).unwrap();
        let connection = store.lock().unwrap();
        assert!(connection
            .execute(
                "DELETE FROM consent_events WHERE attestation_id = 'consent_initial'",
                []
            )
            .is_err());
    }
}
