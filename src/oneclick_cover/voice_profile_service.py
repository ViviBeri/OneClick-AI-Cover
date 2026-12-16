"""Service-layer lifecycle operations for imported RVC voice checkpoints.

Checkpoint adoption is explicit: the user must authorize copying the exact
checkpoint bytes into the managed content-addressed store. Imported profiles
remain unverified until a separate rights/provenance attestation is submitted.
"""
from __future__ import annotations

import hashlib
import mimetypes
import time
import uuid
from pathlib import Path
from typing import Any

from .canonicalization import canonicalize
from .voice_artifact_store import ArtifactStoreError, VoiceArtifactStore
from .voice_profile_repository import VoiceProfileRepository
from .voice_profiles import VoiceProfileNotEligibleError

CONSENT_STATEMENT_VERSION = 1
CONSENT_STATEMENT = (
    "I confirm that I am the voice subject or have explicit, documented "
    "authorization to use this voice for local AI voice conversion, and that "
    "the provenance information supplied for this profile is accurate."
)
CONSENT_STATEMENT_SHA256 = hashlib.sha256(
    canonicalize({"statement": CONSENT_STATEMENT, "version": CONSENT_STATEMENT_VERSION})
).hexdigest()
_ENGINE_CONFIG = b"oneclick-cover:rvc-local-cli:rmvpe:wav:v1"
_ENGINE_CONFIG_SHA256 = hashlib.sha256(_ENGINE_CONFIG).hexdigest()


class VoiceProfileService:
    """Coordinates checkpoint adoption, immutable profiles, and consent."""

    def __init__(self, database_path: str | Path, artifact_root: str | Path) -> None:
        self.repository = VoiceProfileRepository(database_path)
        self.artifacts = VoiceArtifactStore(artifact_root)

    @staticmethod
    def _engine_identity() -> dict[str, Any]:
        return {
            "id": f"local/rvc-cli@1.0.0+config_sha256:{_ENGINE_CONFIG_SHA256}",
            "provider": "local",
            "backend": "rvc-cli",
            "version": "1.0.0",
            "config_sha256": _ENGINE_CONFIG_SHA256,
            "capabilities": [],
        }

    def register_checkpoint(
        self,
        checkpoint_path: str | Path,
        *,
        adopt_confirmed: bool,
    ) -> dict[str, Any]:
        """Explicitly adopt checkpoint bytes and register an unverified snapshot."""
        if not adopt_confirmed:
            raise ValueError("Explicit managed-store adoption confirmation is required.")
        path = Path(checkpoint_path).expanduser().resolve()
        if not path.is_file() or path.suffix.lower() != ".pth":
            raise ValueError("A readable RVC .pth checkpoint is required.")
        artifact = self.artifacts.put_bytes(path.read_bytes())
        digest = artifact["sha256"]
        profile = {
            "schema_version": 1,
            "profile_id": f"vp_import_{digest[:32]}",
            "derived_from_profile_id": None,
            "display_name": path.stem[:128] or "Imported RVC voice",
            "mode": "imported",
            "status": "unverified",
            "engine_identity": self._engine_identity(),
            "artifacts": [{
                "artifact_id": artifact["artifact_id"],
                "role": "voice_checkpoint",
                "storage_locator": artifact["storage_locator"],
                "media_type": mimetypes.guess_type(path.name)[0] or "application/octet-stream",
                "sha256": artifact["sha256"],
                "size_bytes": artifact["size_bytes"],
            }],
            "provenance": {"status": "unknown", "source": None, "details": None},
            "consent": {
                "status": "unverified",
                "attestation_id": None,
                "statement_version": None,
                "statement_sha256": None,
                "voice_subject": None,
                "rights_basis": None,
                "attested_by": None,
                "attested_at": None,
            },
            "evaluation_records": [],
            "created_at": max(1, time.time_ns() // 1_000_000),
        }
        result = self.repository.create_profile(profile)
        return self.repository.get_profile(result["profile_id"])

    def attest_checkpoint(
        self,
        checkpoint_path: str | Path,
        *,
        voice_subject: str,
        rights_basis: str,
        provenance_source: str,
        provenance_details: str,
        attested_by: str,
        adopt_confirmed: bool,
        confirmed: bool,
    ) -> dict[str, Any]:
        """Adopt bytes and create an immutable consent-attested child profile."""
        if not adopt_confirmed:
            raise ValueError("Explicit managed-store adoption confirmation is required.")
        if not confirmed:
            raise ValueError("Explicit voice-rights attestation is required.")
        fields = {
            "voice_subject": voice_subject,
            "rights_basis": rights_basis,
            "provenance_source": provenance_source,
            "attested_by": attested_by,
        }
        if any(not isinstance(value, str) or not value.strip() for value in fields.values()):
            raise ValueError("Voice subject, rights basis, provenance source, and attester are required.")
        base = self.register_checkpoint(checkpoint_path, adopt_confirmed=True)
        if base["status"] != "unverified":
            raise ValueError("Only an unverified imported checkpoint can be attested.")
        timestamp = max(1, time.time_ns() // 1_000_000)
        derived = dict(base)
        derived.update({
            "profile_id": f"vp_attest_{uuid.uuid4().hex}",
            "derived_from_profile_id": base["profile_id"],
            "status": "ready",
            "provenance": {
                "status": "known",
                "source": provenance_source.strip(),
                "details": provenance_details.strip() or None,
            },
            "consent": {
                "status": "confirmed",
                "attestation_id": f"consent_{uuid.uuid4().hex}",
                "statement_version": CONSENT_STATEMENT_VERSION,
                "statement_sha256": CONSENT_STATEMENT_SHA256,
                "voice_subject": voice_subject.strip(),
                "rights_basis": rights_basis.strip(),
                "attested_by": attested_by.strip(),
                "attested_at": timestamp,
            },
            "created_at": timestamp,
        })
        result = self.repository.create_profile(derived)
        return self.repository.assert_eligible(result["profile_id"])

    def assert_eligible_for_checkpoint(self, checkpoint_path: str | Path) -> dict[str, Any]:
        """Authorize a selected checkpoint only when a matching profile is currently eligible."""
        path = Path(checkpoint_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError("Selected RVC checkpoint is missing.")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        matches = [
            profile for profile in self.repository.list_profiles()
            if any(item["sha256"] == digest for item in profile["artifacts"])
        ]
        if not matches:
            raise VoiceProfileNotEligibleError(
                "This checkpoint has not been adopted into the managed store and attested."
            )
        failures: list[str] = []
        for profile in reversed(matches):
            try:
                eligible = self.repository.assert_eligible(profile["profile_id"])
                artifact = next(
                    item for item in eligible["artifacts"] if item["sha256"] == digest
                )
                stored = self.artifacts.resolve(artifact["artifact_id"])
                if (
                    stored["storage_locator"] != artifact["storage_locator"]
                    or stored["size_bytes"] != artifact["size_bytes"]
                ):
                    raise VoiceProfileNotEligibleError(
                        "Managed checkpoint metadata does not match the immutable profile."
                    )
                return eligible
            except (VoiceProfileNotEligibleError, ArtifactStoreError, FileNotFoundError) as exc:
                failures.append(str(exc))
        raise VoiceProfileNotEligibleError(
            "No currently eligible VoiceProfile exists for this checkpoint. "
            + "; ".join(failures)
        )
