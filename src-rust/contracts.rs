//! Versioned, backend-neutral voice and performance contracts.
//!
//! These types validate serialized domain data. They do not load model artifacts,
//! grant rights, or replace the authoritative consent policy service.

use anyhow::{bail, Result};
use chrono::{DateTime, Utc};
use serde::{Deserialize, Serialize};

pub const CONTRACT_SCHEMA_VERSION: u32 = 1;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum VoiceProfileMode {
    Reference,
    Trained,
    Imported,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum VoiceProfileStatus {
    Ready,
    Broken,
    Unverified,
    Tombstoned,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ProvenanceStatus {
    Known,
    Unknown,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ConsentStatus {
    Confirmed,
    Unverified,
    Revoked,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct EngineIdentity {
    pub id: String,
    pub provider: String,
    pub backend: String,
    pub version: String,
    pub config_sha256: String,
    #[serde(default)]
    pub capabilities: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ArtifactReference {
    pub artifact_id: String,
    pub role: String,
    pub storage_locator: String,
    pub media_type: String,
    pub sha256: String,
    pub size_bytes: u64,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Provenance {
    pub status: ProvenanceStatus,
    pub source: Option<String>,
    pub details: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ConsentAttestation {
    pub status: ConsentStatus,
    pub attestation_id: String,
    pub statement_version: u32,
    pub statement_sha256: String,
    pub voice_subject: String,
    pub rights_basis: String,
    pub attested_by: String,
    pub attested_at: DateTime<Utc>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct VoiceProfile {
    pub schema_version: u32,
    pub profile_id: String,
    pub derived_from_profile_id: Option<String>,
    pub display_name: String,
    pub mode: VoiceProfileMode,
    pub status: VoiceProfileStatus,
    pub engine_identity: EngineIdentity,
    pub artifacts: Vec<ArtifactReference>,
    pub provenance: Provenance,
    pub consent: ConsentAttestation,
    #[serde(default)]
    pub evaluation_records: Vec<serde_json::Value>,
    pub created_at: DateTime<Utc>,
}

impl VoiceProfile {
    /// Validate structural invariants. Lineage DAG, artifact bytes, and current
    /// consent must also be checked by the transactional store/policy service.
    pub fn validate(&self) -> Result<()> {
        if self.schema_version != CONTRACT_SCHEMA_VERSION {
            bail!(
                "Unsupported VoiceProfile schema version: {}",
                self.schema_version
            );
        }
        require_text("profile_id", &self.profile_id)?;
        require_text("display_name", &self.display_name)?;
        if self.derived_from_profile_id.as_deref() == Some(self.profile_id.as_str()) {
            bail!("A VoiceProfile cannot derive from itself.");
        }
        validate_engine_identity(&self.engine_identity)?;
        if self.artifacts.is_empty() {
            bail!("A VoiceProfile must reference at least one content-addressed artifact.");
        }
        for artifact in &self.artifacts {
            validate_artifact(artifact)?;
        }
        let required_role = match self.mode {
            VoiceProfileMode::Reference => "voice_reference",
            VoiceProfileMode::Trained | VoiceProfileMode::Imported => "voice_checkpoint",
        };
        if !self.artifacts.iter().any(|item| item.role == required_role) {
            bail!("Profile mode requires an artifact with role {required_role}.");
        }
        require_text("consent.attestation_id", &self.consent.attestation_id)?;
        require_text("consent.voice_subject", &self.consent.voice_subject)?;
        require_text("consent.rights_basis", &self.consent.rights_basis)?;
        require_text("consent.attested_by", &self.consent.attested_by)?;
        if self.consent.statement_version == 0 {
            bail!("Consent statement_version must be positive.");
        }
        validate_sha256(&self.consent.statement_sha256)?;
        Ok(())
    }

    /// Conservative eligibility check for a new conversion. The caller must
    /// additionally resolve and hash-verify every artifact and recheck policy.
    pub fn eligible_for_conversion(&self) -> Result<()> {
        self.validate()?;
        if self.status != VoiceProfileStatus::Ready {
            bail!("VoiceProfile is not ready for conversion.");
        }
        if self.provenance.status != ProvenanceStatus::Known {
            bail!("VoiceProfile provenance is unknown.");
        }
        if self.consent.status != ConsentStatus::Confirmed {
            bail!("VoiceProfile consent is not confirmed.");
        }
        Ok(())
    }
}

fn validate_engine_identity(identity: &EngineIdentity) -> Result<()> {
    for (field, value) in [
        ("engine_identity.id", identity.id.as_str()),
        ("engine_identity.provider", identity.provider.as_str()),
        ("engine_identity.backend", identity.backend.as_str()),
        ("engine_identity.version", identity.version.as_str()),
    ] {
        require_text(field, value)?;
    }
    validate_sha256(&identity.config_sha256)?;
    let expected = format!(
        "{}/{}@{}+config_sha256:{}",
        identity.provider, identity.backend, identity.version, identity.config_sha256
    );
    if identity.id != expected {
        bail!("Engine identity id does not match its provider/backend/version/config hash.");
    }
    Ok(())
}

fn validate_artifact(artifact: &ArtifactReference) -> Result<()> {
    require_text("artifact.role", &artifact.role)?;
    require_text("artifact.storage_locator", &artifact.storage_locator)?;
    require_text("artifact.media_type", &artifact.media_type)?;
    validate_sha256(&artifact.sha256)?;
    if artifact.artifact_id != format!("sha256:{}", artifact.sha256) {
        bail!("Artifact ID must be derived from its SHA-256 digest.");
    }
    if artifact.size_bytes == 0 {
        bail!("Artifact size_bytes must be greater than zero.");
    }
    Ok(())
}

fn validate_sha256(value: &str) -> Result<()> {
    if value.len() != 64 || !value.bytes().all(|byte| byte.is_ascii_hexdigit()) {
        bail!("Expected a 64-character hexadecimal SHA-256 digest.");
    }
    Ok(())
}

fn require_text(field: &str, value: &str) -> Result<()> {
    if value.trim().is_empty() {
        bail!("{field} must not be empty.");
    }
    Ok(())
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum AnalysisStatus {
    Available,
    Unavailable,
    Failed,
    LowConfidence,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct AnalysisComponent<T> {
    pub status: AnalysisStatus,
    pub reason: Option<String>,
    pub confidence: Option<f64>,
    pub data: Option<T>,
}

impl<T> AnalysisComponent<T> {
    fn validate(&self, field: &str) -> Result<()> {
        if let Some(confidence) = self.confidence {
            if !confidence.is_finite() || !(0.0..=1.0).contains(&confidence) {
                bail!("{field} confidence must be between 0.0 and 1.0.");
            }
        }
        match self.status {
            AnalysisStatus::Available if self.data.is_none() => {
                bail!("{field} is available but has no data.")
            }
            AnalysisStatus::Unavailable
            | AnalysisStatus::Failed
            | AnalysisStatus::LowConfidence
                if self.reason.as_deref().unwrap_or("").trim().is_empty() =>
            {
                bail!("{field} requires a reason when it is not available.")
            }
            _ => {}
        }
        Ok(())
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct FrameGrid {
    pub hop_samples: u32,
    pub window_samples: u32,
    pub frame_origin: String,
    pub n_frames: usize,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct F0Frames {
    pub raw_hz: Vec<Option<f64>>,
    pub corrected_hz: Vec<Option<f64>>,
    pub voiced_mask: Vec<bool>,
    pub voicing_confidence: Vec<f64>,
    pub octave_error_flags: Vec<bool>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct RmsFrames {
    pub values: Vec<f64>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct OnsetFrames {
    pub times_seconds: Vec<f64>,
    pub confidence: Vec<f64>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct VibratoSegment {
    pub start_seconds: f64,
    pub end_seconds: f64,
    pub rate_hz: f64,
    pub depth_cents_peak: f64,
    pub confidence: f64,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct VibratoAnalysis {
    pub minimum_sustain_seconds: f64,
    pub analysis_window_seconds: f64,
    pub segments: Vec<VibratoSegment>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct PauseInterval {
    pub start_seconds: f64,
    pub end_seconds: f64,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct PauseMap {
    pub intervals: Vec<PauseInterval>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum AlignmentUnit {
    Syllable,
    Phoneme,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct AlignmentSegment {
    pub token: String,
    pub start_seconds: f64,
    pub end_seconds: f64,
    pub confidence: f64,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct AlignmentData {
    pub unit: AlignmentUnit,
    pub segments: Vec<AlignmentSegment>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct SeparationMetadata {
    pub engine_identity: String,
    pub quality_gate: String,
    pub review_status: String,
    pub quality_metrics: serde_json::Value,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct VocalPerformanceDescriptor {
    pub schema_version: u32,
    pub descriptor_id: String,
    pub source_audio_artifact_id: String,
    pub separated_vocal_artifact_id: String,
    pub analyser_version: String,
    pub analyser_config_sha256: String,
    pub separation: SeparationMetadata,
    pub sample_rate_hz: u32,
    pub channels: u16,
    pub duration_seconds: f64,
    pub frame_grid: FrameGrid,
    pub f0: AnalysisComponent<F0Frames>,
    pub onsets: AnalysisComponent<OnsetFrames>,
    pub vibrato: AnalysisComponent<VibratoAnalysis>,
    pub rms: AnalysisComponent<RmsFrames>,
    pub pause_map: AnalysisComponent<PauseMap>,
    pub alignment: AnalysisComponent<AlignmentData>,
    pub created_at: DateTime<Utc>,
}

impl VocalPerformanceDescriptor {
    /// Enforce the canonical frame grid and array lengths; never pad or truncate.
    pub fn validate(&self) -> Result<()> {
        if self.schema_version != CONTRACT_SCHEMA_VERSION {
            bail!(
                "Unsupported VocalPerformanceDescriptor schema version: {}",
                self.schema_version
            );
        }
        require_text("descriptor_id", &self.descriptor_id)?;
        validate_artifact_id(&self.source_audio_artifact_id)?;
        validate_artifact_id(&self.separated_vocal_artifact_id)?;
        require_text("analyser_version", &self.analyser_version)?;
        validate_sha256(&self.analyser_config_sha256)?;
        if self.sample_rate_hz == 0 || self.channels == 0 {
            bail!("Audio sample rate and channel count must be positive.");
        }
        if !self.duration_seconds.is_finite() || self.duration_seconds <= 0.0 {
            bail!("Audio duration must be finite and positive.");
        }
        if self.frame_grid.hop_samples == 0
            || self.frame_grid.window_samples == 0
            || self.frame_grid.n_frames == 0
            || self.frame_grid.frame_origin != "centered"
        {
            bail!("Frame grid must use positive dimensions and centered frame origin.");
        }
        let expected_frames = ((self.duration_seconds * f64::from(self.sample_rate_hz))
            / f64::from(self.frame_grid.hop_samples))
        .floor() as usize
            + 1;
        if self.frame_grid.n_frames != expected_frames {
            bail!("Frame count does not match duration and canonical frame grid.");
        }
        require_text(
            "separation.engine_identity",
            &self.separation.engine_identity,
        )?;
        if self.separation.quality_gate != "passed" {
            bail!("Source separation quality gate has not passed.");
        }
        require_text("separation.review_status", &self.separation.review_status)?;
        self.f0.validate("f0")?;
        self.onsets.validate("onsets")?;
        self.vibrato.validate("vibrato")?;
        self.rms.validate("rms")?;
        self.pause_map.validate("pause_map")?;
        self.alignment.validate("alignment")?;
        if let Some(data) = &self.f0.data {
            let n = self.frame_grid.n_frames;
            if data.raw_hz.len() != n
                || data.corrected_hz.len() != n
                || data.voiced_mask.len() != n
                || data.voicing_confidence.len() != n
                || data.octave_error_flags.len() != n
            {
                bail!("Every F0 frame array must contain exactly n_frames entries.");
            }
            for (index, confidence) in data.voicing_confidence.iter().enumerate() {
                if !confidence.is_finite() || !(0.0..=1.0).contains(confidence) {
                    bail!("F0 voicing confidence at frame {index} is outside [0, 1].");
                }
            }
            for (index, hz) in data.raw_hz.iter().chain(&data.corrected_hz).enumerate() {
                if hz.is_some_and(|value| !value.is_finite() || value <= 0.0) {
                    bail!("F0 frequency at array position {index} must be positive and finite.");
                }
            }
        }
        if let Some(data) = &self.onsets.data {
            if data.times_seconds.len() != data.confidence.len() {
                bail!("Onset times and confidence arrays must have equal lengths.");
            }
            let mut previous = -1.0_f64;
            for (index, (time, confidence)) in
                data.times_seconds.iter().zip(&data.confidence).enumerate()
            {
                if !time.is_finite()
                    || *time < 0.0
                    || *time > self.duration_seconds
                    || *time < previous
                {
                    bail!("Onset time at index {index} is invalid or unsorted.");
                }
                if !confidence.is_finite() || !(0.0..=1.0).contains(confidence) {
                    bail!("Onset confidence at index {index} is outside [0, 1].");
                }
                previous = *time;
            }
        }
        if let Some(data) = &self.vibrato.data {
            if !data.minimum_sustain_seconds.is_finite()
                || data.minimum_sustain_seconds <= 0.0
                || !data.analysis_window_seconds.is_finite()
                || data.analysis_window_seconds <= 0.0
            {
                bail!("Vibrato analysis window and minimum sustain must be positive.");
            }
            let mut previous_end = 0.0_f64;
            for (index, segment) in data.segments.iter().enumerate() {
                if !segment.start_seconds.is_finite()
                    || !segment.end_seconds.is_finite()
                    || segment.start_seconds < previous_end
                    || segment.end_seconds <= segment.start_seconds
                    || segment.end_seconds > self.duration_seconds
                    || !segment.rate_hz.is_finite()
                    || segment.rate_hz <= 0.0
                    || !segment.depth_cents_peak.is_finite()
                    || segment.depth_cents_peak < 0.0
                    || !segment.confidence.is_finite()
                    || !(0.0..=1.0).contains(&segment.confidence)
                {
                    bail!(
                        "Vibrato segment at index {index} is invalid or overlaps a prior segment."
                    );
                }
                previous_end = segment.end_seconds;
            }
        }
        if let Some(data) = &self.pause_map.data {
            let mut previous_end = 0.0_f64;
            for (index, interval) in data.intervals.iter().enumerate() {
                if !interval.start_seconds.is_finite()
                    || !interval.end_seconds.is_finite()
                    || interval.start_seconds < previous_end
                    || interval.end_seconds <= interval.start_seconds
                    || interval.end_seconds > self.duration_seconds
                {
                    bail!("Pause interval at index {index} is invalid, overlapping, or unsorted.");
                }
                previous_end = interval.end_seconds;
            }
        }
        if let Some(data) = &self.alignment.data {
            let mut previous_end = 0.0_f64;
            for (index, segment) in data.segments.iter().enumerate() {
                if segment.token.trim().is_empty()
                    || !segment.start_seconds.is_finite()
                    || !segment.end_seconds.is_finite()
                    || segment.start_seconds < previous_end
                    || segment.end_seconds <= segment.start_seconds
                    || segment.end_seconds > self.duration_seconds
                    || !segment.confidence.is_finite()
                    || !(0.0..=1.0).contains(&segment.confidence)
                {
                    bail!("Alignment segment at index {index} is invalid or unsorted.");
                }
                previous_end = segment.end_seconds;
            }
        }
        if let Some(data) = &self.rms.data {
            if data.values.len() != self.frame_grid.n_frames {
                bail!("RMS frame array must contain exactly n_frames entries.");
            }
            if data
                .values
                .iter()
                .any(|value| !value.is_finite() || *value < 0.0)
            {
                bail!("RMS values must be finite and non-negative.");
            }
        }
        Ok(())
    }
}

fn validate_artifact_id(value: &str) -> Result<()> {
    let digest = value.strip_prefix("sha256:").unwrap_or("");
    validate_sha256(digest)
}

#[cfg(test)]
mod tests {
    use super::*;
    use chrono::TimeZone;

    fn timestamp() -> DateTime<Utc> {
        Utc.with_ymd_and_hms(2026, 12, 8, 0, 0, 0).unwrap()
    }

    fn profile() -> VoiceProfile {
        let digest = "a".repeat(64);
        let engine = EngineIdentity {
            id: format!("local/rvc@1.0.0+config_sha256:{digest}"),
            provider: "local".into(),
            backend: "rvc".into(),
            version: "1.0.0".into(),
            config_sha256: digest.clone(),
            capabilities: vec!["trained-checkpoint-conversion".into()],
        };
        VoiceProfile {
            schema_version: CONTRACT_SCHEMA_VERSION,
            profile_id: "vp_test".into(),
            derived_from_profile_id: None,
            display_name: "Test voice".into(),
            mode: VoiceProfileMode::Imported,
            status: VoiceProfileStatus::Ready,
            engine_identity: engine,
            artifacts: vec![ArtifactReference {
                artifact_id: format!("sha256:{digest}"),
                role: "voice_checkpoint".into(),
                storage_locator: "managed-artifacts/test.pth".into(),
                media_type: "application/x-pytorch".into(),
                sha256: digest.clone(),
                size_bytes: 42,
            }],
            provenance: Provenance {
                status: ProvenanceStatus::Known,
                source: Some("user_attested".into()),
                details: None,
            },
            consent: ConsentAttestation {
                status: ConsentStatus::Confirmed,
                attestation_id: "consent_test".into(),
                statement_version: 1,
                statement_sha256: digest,
                voice_subject: "self".into(),
                rights_basis: "self_recorded".into(),
                attested_by: "local-user".into(),
                attested_at: timestamp(),
            },
            evaluation_records: vec![],
            created_at: timestamp(),
        }
    }

    #[test]
    fn validates_profile_and_blocks_unverified_imports() {
        let mut value = profile();
        value.validate().unwrap();
        value.eligible_for_conversion().unwrap();
        value.provenance.status = ProvenanceStatus::Unknown;
        assert!(value.eligible_for_conversion().is_err());
        value.provenance.status = ProvenanceStatus::Known;
        value.consent.status = ConsentStatus::Unverified;
        assert!(value.eligible_for_conversion().is_err());
    }

    #[test]
    fn rejects_mismatched_engine_and_artifact_identity() {
        let mut value = profile();
        value.engine_identity.id = "friendly-name-only".into();
        assert!(value.validate().is_err());
        let mut value = profile();
        value.artifacts[0].artifact_id = "sha256:wrong".into();
        assert!(value.validate().is_err());
    }

    #[test]
    fn rejects_profile_self_lineage_and_wrong_mode_artifact() {
        let mut value = profile();
        value.derived_from_profile_id = Some(value.profile_id.clone());
        assert!(value.validate().is_err());
        let mut value = profile();
        value.mode = VoiceProfileMode::Reference;
        assert!(value.validate().is_err());
    }

    fn descriptor() -> VocalPerformanceDescriptor {
        let digest = "b".repeat(64);
        VocalPerformanceDescriptor {
            schema_version: CONTRACT_SCHEMA_VERSION,
            descriptor_id: "vpd_test".into(),
            source_audio_artifact_id: format!("sha256:{digest}"),
            separated_vocal_artifact_id: format!("sha256:{digest}"),
            analyser_version: "vocal-analyser/0.1.0".into(),
            analyser_config_sha256: digest,
            separation: SeparationMetadata {
                engine_identity: "demucs@4.0.1+config_sha256:placeholder".into(),
                quality_gate: "passed".into(),
                review_status: "listening_reviewed".into(),
                quality_metrics: serde_json::json!({}),
            },
            sample_rate_hz: 1000,
            channels: 1,
            duration_seconds: 0.03,
            frame_grid: FrameGrid {
                hop_samples: 10,
                window_samples: 40,
                frame_origin: "centered".into(),
                n_frames: 4,
            },
            f0: AnalysisComponent {
                status: AnalysisStatus::Available,
                reason: None,
                confidence: None,
                data: Some(F0Frames {
                    raw_hz: vec![None, Some(220.0), Some(221.0), None],
                    corrected_hz: vec![None, Some(220.0), Some(221.0), None],
                    voiced_mask: vec![false, true, true, false],
                    voicing_confidence: vec![0.0, 0.9, 0.9, 0.0],
                    octave_error_flags: vec![false; 4],
                }),
            },
            onsets: AnalysisComponent {
                status: AnalysisStatus::Available,
                reason: None,
                confidence: None,
                data: Some(OnsetFrames {
                    times_seconds: vec![0.01, 0.02],
                    confidence: vec![0.9, 0.95],
                }),
            },
            vibrato: AnalysisComponent {
                status: AnalysisStatus::Available,
                reason: None,
                confidence: None,
                data: Some(VibratoAnalysis {
                    minimum_sustain_seconds: 0.5,
                    analysis_window_seconds: 0.8,
                    segments: vec![],
                }),
            },
            rms: AnalysisComponent {
                status: AnalysisStatus::Available,
                reason: None,
                confidence: None,
                data: Some(RmsFrames {
                    values: vec![0.0, 0.1, 0.2, 0.0],
                }),
            },
            pause_map: AnalysisComponent {
                status: AnalysisStatus::Available,
                reason: None,
                confidence: None,
                data: Some(PauseMap { intervals: vec![] }),
            },
            alignment: AnalysisComponent {
                status: AnalysisStatus::Unavailable,
                reason: Some("no_reference_transcript_or_aligner".into()),
                confidence: None,
                data: None,
            },
            created_at: timestamp(),
        }
    }

    #[test]
    fn validates_descriptor_canonical_frame_arrays() {
        descriptor().validate().unwrap();
        let mut value = descriptor();
        value.f0.data.as_mut().unwrap().voiced_mask.pop();
        assert!(value.validate().is_err());
        let mut value = descriptor();
        value.rms.data.as_mut().unwrap().values.push(0.0);
        assert!(value.validate().is_err());
    }

    #[test]
    fn rejects_unsorted_onsets_and_invalid_vibrato_segments() {
        let mut value = descriptor();
        value.onsets.data.as_mut().unwrap().times_seconds = vec![0.02, 0.01];
        assert!(value.validate().is_err());

        let mut value = descriptor();
        value.vibrato.data.as_mut().unwrap().segments = vec![VibratoSegment {
            start_seconds: 0.01,
            end_seconds: 0.02,
            rate_hz: 5.0,
            depth_cents_peak: 20.0,
            confidence: 1.1,
        }];
        assert!(value.validate().is_err());
    }

    #[test]
    fn rejects_failed_separation_gate_and_overlapping_pauses() {
        let mut value = descriptor();
        value.separation.quality_gate = "failed".into();
        assert!(value.validate().is_err());

        let mut value = descriptor();
        value.pause_map.data.as_mut().unwrap().intervals = vec![
            PauseInterval {
                start_seconds: 0.0,
                end_seconds: 0.02,
            },
            PauseInterval {
                start_seconds: 0.01,
                end_seconds: 0.03,
            },
        ];
        assert!(value.validate().is_err());
    }

    #[test]
    fn rejects_invalid_f0_confidence_and_noncentered_grid() {
        let mut value = descriptor();
        value.f0.data.as_mut().unwrap().voicing_confidence[1] = 1.2;
        assert!(value.validate().is_err());
        let mut value = descriptor();
        value.frame_grid.frame_origin = "left".into();
        assert!(value.validate().is_err());
    }
}
