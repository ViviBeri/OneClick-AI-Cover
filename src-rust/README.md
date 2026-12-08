# Rust application core

The Rust application shell owns the local API and durable job-history state. Demucs/PyTorch and upstream RVC inference/training remain isolated in the existing Python compatibility runtime until replacement adapters pass parity and safety tests.

## Current boundary

- **Rust:** loopback HTTP service, bearer authentication, bounded uploads, request validation, SQLite job history, job state transitions, and process orchestration.
- **Python compatibility bridge:** Demucs/PyTorch and upstream RVC inference/training dependencies.
- **Local data:** model checkpoints, uploads, generated audio, logs, and SQLite metadata remain on the user's machine.

The service binds to `127.0.0.1` by default and rejects non-loopback bind addresses. Set `ONECLICK_PORT` to change the port. Set `ONECLICK_API_TOKEN` to supply a token of at least 32 characters; otherwise a random per-process token is generated. All API routes require `Authorization: Bearer <token>`.

## Build and test

Install the stable Rust toolchain, then run:

```powershell
cargo fmt --all -- --check
cargo clippy --all-targets --all-features -- -D warnings
cargo test --all-targets
cargo run
```

## API

- `GET /health` — authenticated service health.
- `POST /jobs` — multipart cover request; accepts `song`, `profile_id`, `format`, `pitch`, `rights_confirmed`, and `trust_confirmed`. Legacy `model` filename requests are rejected.
- `GET /jobs` — authenticated job history.
- `GET /jobs/:id` — authenticated job detail.
- `POST /jobs/:id/progress` — authenticated progress update with JSON fields `progress` (0.0–1.0) and `message`; accepted only while running.
- `DELETE /jobs/:id` — cancel a queued job or request termination of an active compatibility process; terminal jobs cannot be cancelled.

`POST /jobs` returns `202 Accepted` with a persistent job ID while inference runs in a Tokio task. The worker captures process output, persists completion/failure, and removes its temporary upload. `DELETE /jobs/:id` signals an active worker and terminates the direct Python child process. This does not guarantee termination of descendant processes spawned by Python on every platform. The Python bridge emits progress lines from the pipeline; the Rust worker parses valid percentage/message records and persists them while the process runs. The progress endpoint remains available for authenticated administrative updates.

## Canonical JSON contract

The shared Rust library exposes `canonicalization::canonicalize`, `hash_canonical`, and `is_canonicalizable`. It uses RFC 8785 JCS serialization and preserves the Python application's additional ASCII-only object-key policy. The Rust tests consume the same committed fixtures as `tests/test_canonicalization.py`, including the RFC 8785 Appendix B floating-point vectors, canonicalization sample, and nested non-ASCII-key rejection case. The `serde_jcs` dependency is pinned to `0.1.0` to retain compatibility with the package's declared Rust 1.75 minimum.

## SQLite job history

The Rust service stores job metadata at `data/jobs.sqlite3` and immutable voice-profile snapshots plus append-only consent events at `data/voice_profiles.sqlite3`. SQLite `user_version` is set to schema version `1`; legacy version-0 databases are adopted without dropping the existing `jobs` table, and unknown future versions are rejected. It does not store audio or model bytes in SQLite. On startup, jobs left queued or running are marked failed with an interruption message; they are not resumed automatically. Completed jobs must point to an existing, non-empty output file.

## Voice-profile conversion gate

The conversion endpoint now requires a `profile_id`; legacy model-filename requests are rejected. Before launching inference, Rust checks the profile's readiness, provenance, latest authoritative consent event, and every managed artifact's path, size, and SHA-256. The profile must be in `imported` mode and contain exactly one `voice_checkpoint` artifact with a `.pth` extension. The explicit per-request rights and checkpoint-trust acknowledgements remain required as additional checks.

The profile database is initialized automatically, but this API revision does not yet expose profile import or consent-management endpoints. Until a trusted profile-provisioning flow is implemented, profiles must be provisioned through a trusted local integration; unknown, unverified, revoked, missing, or tampered profiles fail closed. This deliberately means legacy UI requests cannot use the Rust conversion endpoint yet.

Do not remove the Python compatibility runtime until Demucs and RVC have equivalent verified adapters and the authorized-audio acceptance workflow passes. A Rust wrapper does not make an untrusted Python or `.pth` checkpoint safe.
