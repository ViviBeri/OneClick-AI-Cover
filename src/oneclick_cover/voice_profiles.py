"""Backend-neutral, immutable VoiceProfile contract and validation helpers.

Persisted profile snapshots use RFC 8785 canonical JSON. Measured values are
represented as fixed-format decimal strings or integers; floats are rejected.
Timestamps are integer milliseconds since the Unix epoch.
"""
from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

from .canonicalization import canonicalize, hash_canonical

CURRENT_SCHEMA_VERSION = 1
MIN_SUPPORTED_SCHEMA_VERSION = 1
VOICE_PROFILE_SCHEMA_VERSION = CURRENT_SCHEMA_VERSION
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")

PROFILE_MODES = frozenset({"reference", "trained", "imported"})
PROFILE_STATUSES = frozenset({"ready", "broken", "unverified", "tombstoned"})
CONSENT_STATUSES = frozenset({"confirmed", "unverified", "revoked"})
PROVENANCE_STATUSES = frozenset({"known", "unknown"})
REFERENCE_CAPABILITY = "reference-conditioned-conversion"


class VoiceProfileValidationError(ValueError):
    """Raised when a VoiceProfile violates its persisted schema contract."""


class UnsupportedSchemaVersionError(VoiceProfileValidationError):
    """Raised when a profile schema version is missing, invalid, or unsupported."""


class VoiceProfileNotEligibleError(VoiceProfileValidationError):
    """Raised when a profile cannot be used for conversion or export."""


def _fail(message: str) -> None:
    raise VoiceProfileValidationError(message)


def _require_object(value: Any, context: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        _fail(f"{context} must be an object.")
    return value


def _require_exact_keys(
    value: Mapping[str, Any],
    required: set[str],
    context: str,
) -> None:
    if any(not isinstance(key, str) or not key.isascii() for key in value):
        _fail(f"{context} contains a non-ASCII or non-string field name.")
    actual = set(value)
    missing = required - actual
    unknown = actual - required
    if missing:
        _fail(f"{context} is missing required fields: {', '.join(sorted(missing))}.")
    if unknown:
        _fail(f"{context} contains unsupported fields: {', '.join(sorted(unknown))}.")


def _require_string(value: Any, context: str, *, pattern: re.Pattern[str] | None = None) -> str:
    if not isinstance(value, str) or not value.strip():
        _fail(f"{context} must be a non-empty string.")
    if pattern is not None and pattern.fullmatch(value) is None:
        _fail(f"{context} has an invalid format.")
    return value


def _require_int(value: Any, context: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        _fail(f"{context} must be an integer greater than or equal to {minimum}.")
    return value


def _require_sha256(value: Any, context: str) -> str:
    return _require_string(value, context, pattern=_SHA256_RE)


def _reject_floats(value: Any, path: str = "$") -> None:
    """Reject floats anywhere in an identity-bearing profile payload."""
    if isinstance(value, float):
        _fail(f"{path} must not contain floating-point values; use a decimal string or integer.")
    if isinstance(value, Mapping):
        for key, child in value.items():
            if not isinstance(key, str) or not key.isascii():
                _fail(f"{path} contains a non-ASCII or non-string object key.")
            _reject_floats(child, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            _reject_floats(child, f"{path}[{index}]")


def _validate_engine_identity(value: Any) -> Mapping[str, Any]:
    engine = _require_object(value, "engine_identity")
    _require_exact_keys(
        engine,
        {"id", "provider", "backend", "version", "config_sha256", "capabilities"},
        "engine_identity",
    )
    provider = _require_string(engine["provider"], "engine_identity.provider", pattern=_NAME_RE)
    backend = _require_string(engine["backend"], "engine_identity.backend", pattern=_NAME_RE)
    version = _require_string(engine["version"], "engine_identity.version", pattern=_NAME_RE)
    config_hash = _require_sha256(engine["config_sha256"], "engine_identity.config_sha256")
    expected_id = f"{provider}/{backend}@{version}+config_sha256:{config_hash}"
    if engine["id"] != expected_id:
        _fail("engine_identity.id must match provider/backend/version/config_sha256.")
    capabilities = engine["capabilities"]
    if not isinstance(capabilities, list) or any(
        not isinstance(item, str) or not item.strip() for item in capabilities
    ):
        _fail("engine_identity.capabilities must be an array of non-empty strings.")
    if capabilities != sorted(set(capabilities)):
        _fail("engine_identity.capabilities must be unique and sorted.")
    return engine


def _validate_artifacts(value: Any, mode: str) -> list[Mapping[str, Any]]:
    if not isinstance(value, list) or not value:
        _fail("artifacts must be a non-empty array.")
    artifacts: list[Mapping[str, Any]] = []
    artifact_ids: list[str] = []
    for index, raw in enumerate(value):
        context = f"artifacts[{index}]"
        artifact = _require_object(raw, context)
        _require_exact_keys(
            artifact,
            {"artifact_id", "role", "storage_locator", "media_type", "sha256", "size_bytes"},
            context,
        )
        digest = _require_sha256(artifact["sha256"], f"{context}.sha256")
        if artifact["artifact_id"] != f"sha256:{digest}":
            _fail(f"{context}.artifact_id must be sha256:<sha256>.")
        role = _require_string(artifact["role"], f"{context}.role")
        locator = _require_string(artifact["storage_locator"], f"{context}.storage_locator")
        backslash = chr(92)
        if locator.startswith(("/", backslash)) or backslash in locator:
            _fail(f"{context}.storage_locator must be a relative POSIX managed-store path.")
        parts = locator.split("/")
        if any(part in {"", ".", ".."} for part in parts) or ":" in parts[0]:
            _fail(f"{context}.storage_locator must not escape the managed store.")
        _require_string(artifact["media_type"], f"{context}.media_type")
        _require_int(artifact["size_bytes"], f"{context}.size_bytes", minimum=1)
        artifact_ids.append(artifact["artifact_id"])
        artifacts.append(artifact)
    if artifact_ids != sorted(set(artifact_ids)):
        _fail("artifacts must be unique and sorted by artifact_id.")
    roles = {item["role"] for item in artifacts}
    if mode == "reference":
        if "voice_reference" not in roles:
            _fail("reference profiles require a voice_reference artifact.")
        if "voice_checkpoint" in roles:
            _fail("reference profiles must not contain a voice_checkpoint.")
    elif mode in {"trained", "imported"}:
        if "voice_checkpoint" not in roles:
            _fail(f"{mode} profiles require a voice_checkpoint artifact.")
        if "voice_reference" in roles:
            _fail(f"{mode} profiles must not contain a voice_reference artifact.")
    allowed_roles = {"voice_reference", "voice_checkpoint", "retrieval_index"}
    if not roles.issubset(allowed_roles):
        _fail("artifacts contains an unsupported role.")
    if "retrieval_index" in roles and "voice_checkpoint" not in roles:
        _fail("retrieval_index requires a voice_checkpoint artifact.")
    return artifacts


def _validate_provenance(value: Any) -> Mapping[str, Any]:
    provenance = _require_object(value, "provenance")
    _require_exact_keys(provenance, {"status", "source", "details"}, "provenance")
    status = provenance["status"]
    if not isinstance(status, str) or status not in PROVENANCE_STATUSES:
        _fail("provenance.status must be known or unknown.")
    if status == "known":
        _require_string(provenance["source"], "provenance.source")
        if provenance["details"] is not None and not isinstance(provenance["details"], str):
            _fail("provenance.details must be a string or null.")
    elif provenance["source"] is not None or provenance["details"] is not None:
        _fail("unknown provenance must not claim a source or details.")
    return provenance


def _validate_consent(value: Any) -> Mapping[str, Any]:
    consent = _require_object(value, "consent")
    _require_exact_keys(
        consent,
        {
            "status", "attestation_id", "statement_version", "statement_sha256",
            "voice_subject", "rights_basis", "attested_by", "attested_at",
        },
        "consent",
    )
    status = consent["status"]
    if not isinstance(status, str) or status not in CONSENT_STATUSES:
        _fail("consent.status must be confirmed, unverified, or revoked.")
    metadata = (
        "attestation_id", "statement_version", "statement_sha256",
        "voice_subject", "rights_basis", "attested_by", "attested_at",
    )
    if status == "unverified":
        if any(consent[field] is not None for field in metadata):
            _fail("unverified consent must not contain inferred attestation metadata.")
        return consent
    _require_string(consent["attestation_id"], "consent.attestation_id", pattern=_ID_RE)
    _require_int(consent["statement_version"], "consent.statement_version", minimum=1)
    _require_sha256(consent["statement_sha256"], "consent.statement_sha256")
    _require_string(consent["voice_subject"], "consent.voice_subject")
    _require_string(consent["rights_basis"], "consent.rights_basis")
    _require_string(consent["attested_by"], "consent.attested_by")
    _require_int(consent["attested_at"], "consent.attested_at", minimum=1)
    return consent


def validate_voice_profile(profile: Any) -> dict[str, Any]:
    """Validate and return a VoiceProfile mapping without silently normalizing it."""
    payload = _require_object(profile, "VoiceProfile")
    if "schema_version" not in payload:
        raise UnsupportedSchemaVersionError("VoiceProfile schema_version is missing.")
    version = payload["schema_version"]
    if isinstance(version, bool) or not isinstance(version, int) or version != VOICE_PROFILE_SCHEMA_VERSION:
        raise UnsupportedSchemaVersionError(
            f"Unsupported VoiceProfile schema_version: {version!r}; supported version is "
            f"{VOICE_PROFILE_SCHEMA_VERSION}."
        )
    _require_exact_keys(
        payload,
        {
            "schema_version", "profile_id", "derived_from_profile_id", "display_name",
            "mode", "status", "engine_identity", "artifacts", "provenance",
            "consent", "evaluation_records", "created_at",
        },
        "VoiceProfile",
    )
    _require_string(payload["profile_id"], "profile_id", pattern=re.compile(r"^vp_[A-Za-z0-9_-]{1,124}$"))
    parent_id = payload["derived_from_profile_id"]
    if parent_id is not None:
        _require_string(parent_id, "derived_from_profile_id", pattern=re.compile(r"^vp_[A-Za-z0-9_-]{1,124}$"))
        if parent_id == payload["profile_id"]:
            _fail("A VoiceProfile cannot derive from itself.")
    _require_string(payload["display_name"], "display_name")
    mode = payload["mode"]
    if not isinstance(mode, str) or mode not in PROFILE_MODES:
        _fail("mode must be reference, trained, or imported.")
    status = payload["status"]
    if not isinstance(status, str) or status not in PROFILE_STATUSES:
        _fail("status is not supported.")
    engine = _validate_engine_identity(payload["engine_identity"])
    _validate_artifacts(payload["artifacts"], mode)
    if mode == "reference" and REFERENCE_CAPABILITY not in engine["capabilities"]:
        _fail("reference profiles require a reference-conditioned engine capability.")
    provenance = _validate_provenance(payload["provenance"])
    consent = _validate_consent(payload["consent"])
    if status == "ready" and consent["status"] != "confirmed":
        _fail("A ready profile requires confirmed consent.")
    if status == "ready" and provenance["status"] != "known":
        _fail("A ready profile requires known provenance.")
    if not isinstance(payload["evaluation_records"], list):
        _fail("evaluation_records must be an array.")
    _require_int(payload["created_at"], "created_at", minimum=1)
    _reject_floats(payload)
    # This also enforces JSON/I-JSON validity and the repository's ASCII-key policy.
    canonicalize(payload)
    return dict(payload)


def serialize_voice_profile(profile: Any) -> bytes:
    """Return canonical RFC 8785 bytes for a validated VoiceProfile snapshot."""
    return canonicalize(validate_voice_profile(profile))


def voice_profile_sha256(profile: Any) -> str:
    """Return the lowercase SHA-256 digest of the canonical profile snapshot."""
    return hash_canonical(validate_voice_profile(profile))


class _DuplicateJSONKeyError(ValueError):
    """Raised when persisted JSON contains an ambiguous duplicate object key."""


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Build a JSON object while rejecting duplicate keys at every nesting level."""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateJSONKeyError(f"Duplicate JSON object key: {key!r}.")
        result[key] = value
    return result


def _skip_json_value(source: str, start: int) -> int:
    """Skip one JSON value lexically without constructing its Python object."""
    index = start
    while index < len(source) and source[index].isspace():
        index += 1
    if index >= len(source):
        raise json.JSONDecodeError("Expected JSON value", source, index)
    if source[index] == '"':
        _, end = json.JSONDecoder().raw_decode(source, index)
        return end
    if source[index] in "[{":
        opening = source[index]
        closing = "]" if opening == "[" else "}"
        stack = [closing]
        index += 1
        in_string = False
        escaped = False
        while index < len(source) and stack:
            char = source[index]
            if in_string:
                if escaped:
                    escaped = False
                elif char == "\\\\":
                    escaped = True
                elif char == '"':
                    in_string = False
            elif char == '"':
                in_string = True
            elif char == "[":
                stack.append("]")
            elif char == "{":
                stack.append("}")
            elif char in "]}":
                if not stack or char != stack[-1]:
                    raise json.JSONDecodeError("Mismatched JSON delimiter", source, index)
                stack.pop()
            index += 1
        if stack or in_string:
            raise json.JSONDecodeError("Unterminated JSON value", source, index)
        return index
    while index < len(source) and source[index] not in ",}":
        index += 1
    return index


def _probe_schema_version(source: str) -> int:
    """Read only the top-level schema_version before decoding the full record."""
    decoder = json.JSONDecoder()
    index = 0
    while index < len(source) and source[index].isspace():
        index += 1
    if index >= len(source) or source[index] != "{":
        raise VoiceProfileValidationError("VoiceProfile JSON root must be an object.")
    index += 1
    found = False
    version: Any = None
    while index < len(source):
        while index < len(source) and (source[index].isspace() or source[index] == ","):
            index += 1
        if index < len(source) and source[index] == "}":
            break
        try:
            key, key_end = decoder.raw_decode(source, index)
        except json.JSONDecodeError as exc:
            raise VoiceProfileValidationError(f"VoiceProfile JSON is invalid: {exc}") from exc
        if not isinstance(key, str):
            raise VoiceProfileValidationError("VoiceProfile JSON object keys must be strings.")
        index = key_end
        while index < len(source) and source[index].isspace():
            index += 1
        if index >= len(source) or source[index] != ":":
            raise VoiceProfileValidationError("VoiceProfile JSON is missing a field separator.")
        index += 1
        while index < len(source) and source[index].isspace():
            index += 1
        if key == "schema_version":
            if found:
                raise VoiceProfileValidationError("VoiceProfile JSON contains duplicate schema_version fields.")
            found = True
            try:
                version, index = decoder.raw_decode(source, index)
            except json.JSONDecodeError as exc:
                raise UnsupportedSchemaVersionError("VoiceProfile schema_version is invalid.") from exc
        else:
            try:
                index = _skip_json_value(source, index)
            except json.JSONDecodeError as exc:
                raise VoiceProfileValidationError(f"VoiceProfile JSON is invalid: {exc}") from exc
        while index < len(source) and source[index].isspace():
            index += 1
        if index < len(source) and source[index] not in ",}":
            raise VoiceProfileValidationError("VoiceProfile JSON has an invalid field separator.")

    if not found:
        raise UnsupportedSchemaVersionError("VoiceProfile schema_version is missing.")
    if isinstance(version, bool) or not isinstance(version, int):
        raise UnsupportedSchemaVersionError("VoiceProfile schema_version must be a genuine integer.")
    if version < MIN_SUPPORTED_SCHEMA_VERSION or version > CURRENT_SCHEMA_VERSION:
        raise UnsupportedSchemaVersionError(
            f"Unsupported VoiceProfile schema_version: {version}; supported range is "
            f"{MIN_SUPPORTED_SCHEMA_VERSION}..{CURRENT_SCHEMA_VERSION}."
        )
    return version


def deserialize_voice_profile(data: bytes | str) -> dict[str, Any]:
    """Probe schema version first, then parse and validate a persisted snapshot."""
    if not isinstance(data, (bytes, str)):
        raise VoiceProfileValidationError("VoiceProfile JSON input must be bytes or a string.")
    try:
        decoded = data.decode("utf-8") if isinstance(data, bytes) else data
    except UnicodeDecodeError as exc:
        raise VoiceProfileValidationError(f"VoiceProfile JSON is not UTF-8: {exc}") from exc
    _probe_schema_version(decoded)
    try:
        parsed = json.loads(decoded, object_pairs_hook=_unique_object)
    except (json.JSONDecodeError, _DuplicateJSONKeyError) as exc:
        raise VoiceProfileValidationError(f"VoiceProfile JSON is invalid: {exc}") from exc
    return validate_voice_profile(parsed)


def assert_profile_eligible(profile: Any) -> dict[str, Any]:
    """Fail closed unless the immutable snapshot has known provenance and confirmed consent."""
    payload = validate_voice_profile(profile)
    if payload["consent"]["status"] != "confirmed":
        raise VoiceProfileNotEligibleError("VoiceProfile consent is not confirmed.")
    if payload["provenance"]["status"] != "known":
        raise VoiceProfileNotEligibleError("VoiceProfile provenance is unverified.")
    if payload["status"] != "ready":
        raise VoiceProfileNotEligibleError("VoiceProfile status is not ready.")
    return payload
