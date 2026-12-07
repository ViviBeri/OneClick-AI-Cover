//! RFC 8785 canonicalization with the repository's ASCII object-key policy.

use sha2::{Digest, Sha256};
use std::{error::Error, fmt};

/// Errors raised by the canonicalization boundary.
#[derive(Debug)]
pub enum CanonicalizationError {
    /// An object key contains a non-ASCII character.
    NonAsciiObjectKey { path: String },
    /// The JCS serializer rejected a value.
    Serialization(serde_json::Error),
}

impl fmt::Display for CanonicalizationError {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::NonAsciiObjectKey { path } => write!(
                formatter,
                "JSON object key at {path} must contain ASCII characters only"
            ),
            Self::Serialization(error) => write!(formatter, "JCS serialization failed: {error}"),
        }
    }
}

impl Error for CanonicalizationError {
    fn source(&self) -> Option<&(dyn Error + 'static)> {
        match self {
            Self::NonAsciiObjectKey { .. } => None,
            Self::Serialization(error) => Some(error),
        }
    }
}

impl From<serde_json::Error> for CanonicalizationError {
    fn from(error: serde_json::Error) -> Self {
        Self::Serialization(error)
    }
}

fn validate_ascii_object_keys(
    value: &serde_json::Value,
    path: &str,
) -> Result<(), CanonicalizationError> {
    match value {
        serde_json::Value::Object(object) => {
            for (key, child) in object {
                if !key.is_ascii() {
                    return Err(CanonicalizationError::NonAsciiObjectKey {
                        path: path.to_owned(),
                    });
                }
                validate_ascii_object_keys(child, &format!("{path}.{key}"))?;
            }
        }
        serde_json::Value::Array(items) => {
            for (index, child) in items.iter().enumerate() {
                validate_ascii_object_keys(child, &format!("{path}[{index}]"))?;
            }
        }
        _ => {}
    }
    Ok(())
}

/// Return RFC 8785 canonical JSON as UTF-8 bytes without a trailing newline.
pub fn canonicalize(value: &serde_json::Value) -> Result<Vec<u8>, CanonicalizationError> {
    validate_ascii_object_keys(value, "$")?;
    Ok(serde_jcs::to_vec(value)?)
}

/// Return the lowercase SHA-256 digest of the canonical JSON bytes.
pub fn hash_canonical(value: &serde_json::Value) -> Result<String, CanonicalizationError> {
    let canonical = canonicalize(value)?;
    Ok(format!("{:x}", Sha256::digest(canonical)))
}

/// Return whether a JSON value satisfies this canonicalization boundary.
pub fn is_canonicalizable(value: &serde_json::Value) -> bool {
    canonicalize(value).is_ok()
}

#[cfg(test)]
mod tests {
    use super::{canonicalize, hash_canonical, is_canonicalizable, CanonicalizationError};
    use serde_json::{Number, Value};
    use sha2::{Digest, Sha256};

    const NUMBER_FIXTURE: &str = include_str!("../tests/fixtures/jcs/appendix_b_numbers.json");
    const SAMPLE_FIXTURE: &str = include_str!("../tests/fixtures/jcs/canonicalization_sample.json");
    const NON_ASCII_FIXTURE: &str = include_str!("../tests/fixtures/jcs/non_ascii_object_key.json");

    #[test]
    fn appendix_b_number_vectors_match_python_canonical_bytes_and_hashes() {
        let fixture: Value = serde_json::from_str(NUMBER_FIXTURE).expect("valid number fixture");
        let vectors = fixture["vectors"].as_array().expect("vectors array");

        for vector in vectors {
            let name = vector["name"].as_str().expect("vector name");
            let bits = u64::from_str_radix(vector["ieee754"].as_str().expect("IEEE-754 hex"), 16)
                .expect("valid IEEE-754 hex");
            let number = f64::from_bits(bits);
            let value = Value::Number(Number::from_f64(number).expect("finite fixture number"));
            let expected = vector["expected"]
                .as_str()
                .expect("expected canonical form");
            let expected_hash = vector["expected_sha256"]
                .as_str()
                .expect("expected SHA-256");

            assert_eq!(
                canonicalize(&value).expect(name),
                expected.as_bytes(),
                "{name}"
            );
            assert_eq!(hash_canonical(&value).expect(name), expected_hash, "{name}");
        }
    }

    #[test]
    fn section_three_sample_matches_fixed_canonical_bytes_and_hash() {
        let fixture: Value = serde_json::from_str(SAMPLE_FIXTURE).expect("valid sample fixture");
        let canonical = canonicalize(&fixture["input"]).expect("sample canonicalization");
        let expected = fixture["canonical"].as_str().expect("canonical string");
        let expected_hash = fixture["sha256"].as_str().expect("sample SHA-256");

        assert_eq!(canonical, expected.as_bytes());
        assert_eq!(format!("{:x}", Sha256::digest(&canonical)), expected_hash);
        assert_eq!(
            hash_canonical(&fixture["input"]).expect("sample hash"),
            expected_hash
        );
    }

    #[test]
    fn nested_non_ascii_object_keys_are_rejected() {
        let fixture: Value =
            serde_json::from_str(NON_ASCII_FIXTURE).expect("valid negative fixture");
        let error = canonicalize(&fixture["input"]).expect_err("non-ASCII key must fail");

        assert!(matches!(
            error,
            CanonicalizationError::NonAsciiObjectKey { .. }
        ));
        assert!(!is_canonicalizable(&fixture["input"]));
    }

    #[test]
    fn output_is_utf8_without_bom_or_trailing_newline() {
        let value = serde_json::json!({"z": "café", "a": "value"});
        let result = canonicalize(&value).expect("valid UTF-8 value");

        assert_eq!(result, "{\"a\":\"value\",\"z\":\"café\"}".as_bytes());
        assert!(!result.starts_with(b"\xef\xbb\xbf"));
        assert!(!result.ends_with(b"\n"));
    }

    #[test]
    fn keys_are_sorted_recursively_and_array_order_is_preserved() {
        let value = serde_json::json!({"z": [{"b": 2, "a": 1}, 0], "a": 3});

        assert_eq!(
            canonicalize(&value).expect("valid nested value"),
            br#"{"a":3,"z":[{"a":1,"b":2},0]}"#
        );
    }

    #[test]
    fn canonicalization_is_idempotent_after_json_round_trip() {
        let value = serde_json::json!({"z": [3, {"b": true, "a": "é"}], "a": null});
        let first = canonicalize(&value).expect("first canonicalization");
        let reparsed: Value = serde_json::from_slice(&first).expect("canonical JSON parses");

        assert_eq!(
            canonicalize(&reparsed).expect("second canonicalization"),
            first
        );
    }
}
