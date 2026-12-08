//! Managed artifact resolution with fail-closed path and content verification.

use anyhow::{bail, Context, Result};
use sha2::{Digest, Sha256};
use std::{
    fs::File,
    io::{BufReader, Read},
    path::{Component, Path, PathBuf},
};

use crate::contracts::ArtifactReference;

/// Resolve an artifact strictly beneath the managed root and verify its size and
/// SHA-256 digest before returning its canonical path.
///
/// Absolute paths, parent/current-directory components, missing files, directories,
/// symlink escapes, and content mismatches are rejected.
pub fn verify_managed_artifact(
    managed_root: impl AsRef<Path>,
    artifact: &ArtifactReference,
) -> Result<PathBuf> {
    validate_digest(&artifact.sha256)?;
    if artifact.artifact_id != format!("sha256:{}", artifact.sha256) {
        bail!("Artifact ID does not match its SHA-256 digest.");
    }

    let locator = Path::new(&artifact.storage_locator);
    if locator.as_os_str().is_empty()
        || locator.is_absolute()
        || locator.components().any(|component| !matches!(component, Component::Normal(_)))
    {
        bail!("Artifact storage locator must be a normalized relative path.");
    }

    let root = managed_root
        .as_ref()
        .canonicalize()
        .context("Managed artifact root does not exist or is inaccessible")?;
    if !root.is_dir() {
        bail!("Managed artifact root must be a directory.");
    }

    let resolved = root
        .join(locator)
        .canonicalize()
        .context("Managed artifact does not exist or cannot be resolved")?;
    if !resolved.starts_with(&root) {
        bail!("Artifact path resolves outside the managed artifact root.");
    }

    let metadata = resolved.metadata()?;
    if !metadata.is_file() || metadata.len() != artifact.size_bytes || metadata.len() == 0 {
        bail!("Artifact file type or byte size does not match its manifest.");
    }

    let file = File::open(&resolved)?;
    let mut reader = BufReader::new(file);
    let mut hasher = Sha256::new();
    let mut buffer = [0_u8; 64 * 1024];
    loop {
        let read = reader.read(&mut buffer)?;
        if read == 0 {
            break;
        }
        hasher.update(&buffer[..read]);
    }
    let actual = format!("{:x}", hasher.finalize());
    if actual != artifact.sha256.to_ascii_lowercase() {
        bail!("Artifact content SHA-256 does not match its manifest.");
    }

    Ok(resolved)
}

fn validate_digest(value: &str) -> Result<()> {
    if value.len() != 64 || !value.bytes().all(|byte| byte.is_ascii_hexdigit()) {
        bail!("Artifact SHA-256 must be 64 hexadecimal characters.");
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::verify_managed_artifact;
    use crate::contracts::ArtifactReference;
    use sha2::{Digest, Sha256};
    use std::{fs, path::Path};
    use tempfile::tempdir;

    fn artifact(locator: &str, bytes: &[u8]) -> ArtifactReference {
        let digest = format!("{:x}", Sha256::digest(bytes));
        ArtifactReference {
            artifact_id: format!("sha256:{digest}"),
            role: "voice_checkpoint".into(),
            storage_locator: locator.into(),
            media_type: "application/octet-stream".into(),
            sha256: digest,
            size_bytes: bytes.len() as u64,
        }
    }

    #[test]
    fn verifies_file_within_managed_root() {
        let directory = tempdir().unwrap();
        let root = directory.path().join("artifacts");
        fs::create_dir_all(root.join("voices")).unwrap();
        fs::write(root.join("voices/model.bin"), b"model-bytes").unwrap();

        let resolved = verify_managed_artifact(
            &root,
            &artifact("voices/model.bin", b"model-bytes"),
        )
        .unwrap();
        assert_eq!(resolved, root.canonicalize().unwrap().join("voices/model.bin"));
    }

    #[test]
    fn rejects_parent_traversal_and_absolute_locators() {
        let directory = tempdir().unwrap();
        let root = directory.path().join("artifacts");
        fs::create_dir_all(&root).unwrap();
        let parent = artifact("../outside.bin", b"x");
        assert!(verify_managed_artifact(&root, &parent).is_err());

        let absolute = artifact(
            &root.join("model.bin").to_string_lossy(),
            b"x",
        );
        assert!(verify_managed_artifact(&root, &absolute).is_err());
    }

    #[test]
    fn rejects_size_and_digest_mismatches() {
        let directory = tempdir().unwrap();
        let root = directory.path().join("artifacts");
        fs::create_dir_all(&root).unwrap();
        fs::write(root.join("model.bin"), b"actual-bytes").unwrap();

        let mut wrong_size = artifact("model.bin", b"actual-bytes");
        wrong_size.size_bytes += 1;
        assert!(verify_managed_artifact(&root, &wrong_size).is_err());

        let wrong_digest = artifact("model.bin", b"different-bytes");
        assert!(verify_managed_artifact(&root, &wrong_digest).is_err());
    }

    #[cfg(unix)]
    #[test]
    fn rejects_symlink_escape_from_managed_root() {
        use std::os::unix::fs::symlink;

        let directory = tempdir().unwrap();
        let root = directory.path().join("artifacts");
        fs::create_dir_all(&root).unwrap();
        let outside = directory.path().join("outside.bin");
        fs::write(&outside, b"secret").unwrap();
        symlink(&outside, root.join("escape.bin")).unwrap();

        assert!(verify_managed_artifact(&root, &artifact("escape.bin", b"secret")).is_err());
    }

    #[test]
    fn rejects_non_file_artifacts() {
        let directory = tempdir().unwrap();
        let root = directory.path().join("artifacts");
        fs::create_dir_all(root.join("folder")).unwrap();
        let value = artifact("folder", b"placeholder");
        assert!(verify_managed_artifact(&root, &value).is_err());
    }

    #[test]
    fn accepts_nested_relative_locator_without_normalization_shortcuts() {
        let directory = tempdir().unwrap();
        let root = directory.path().join("artifacts");
        fs::create_dir_all(root.join("a/b")).unwrap();
        fs::write(root.join("a/b/model.bin"), b"nested").unwrap();
        assert!(verify_managed_artifact(&root, &artifact("a/b/model.bin", b"nested")).is_ok());
        assert!(!Path::new("a/b/model.bin").is_absolute());
    }
}
