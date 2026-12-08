# Rust migration plan

## Objective

Move application orchestration, domain logic, local API, persistence, and user-facing desktop experience to Rust while preserving the local-first workflow and the established voice-performance, consent, provenance, and model-safety contracts.

This is a staged migration. The current production inference stack is Python-based: Demucs/PyTorch and the upstream RVC inference and training tools require Python runtimes. Replacing Python with Rust in the repository metadata alone would not replace those engines. The Python runtime must remain isolated until equivalent adapters pass the same acceptance tests.

## Current baseline

- The existing application entry point is `app.py` and uses Gradio.
- The existing domain and pipeline implementation lives in `src/oneclick_cover/`.
- Demucs runs through Python/PyTorch.
- RVC is invoked through the pinned upstream Python backend and its Python 3.12 environment.
- The authenticated loopback API currently uses FastAPI/Uvicorn.
- SQLite job history is implemented in Python.
- Windows setup provisions separate managed Python environments for the application and RVC.

## Migration boundary introduced on `migration/rust-core-foundation`

- `Cargo.toml`: Rust workspace/package manifest.
- `src-rust/main.rs`: Axum service with loopback-only binding, bearer authentication, bounded multipart uploads, input validation, a compatibility process bridge, authenticated job-history endpoints, background inference execution, and direct-child cancellation.
- `src-rust/jobs.rs`: SQLite-backed Rust job state machine with persistent history, validated transitions, output-file checks, and interrupted-job recovery.
- `src-rust/README.md`: build and migration notes.
- `.github/workflows/rust-core.yml`: formatting, Clippy, and Cargo test checks.
- `run-rust.bat`: Rust service launcher after release build.

The Rust service is an integration foundation, not a feature-complete replacement for Gradio or the existing SQLite job-history and training interfaces. The process bridge currently expects the pre-existing Python application environment and `scripts/run_local_cover.py`. Cover requests return a persistent job ID immediately; inference runs in a Tokio background task. Running-job cancellation terminates the direct Python child process, but descendant-process termination is not yet guaranteed on every platform. The Rust worker parses the bridge's percentage/message progress lines and persists live job progress. Platform-specific process-tree termination remains a separate acceptance task.

## Phased plan

### R0 — Rust host and contract foundation

- [x] Add a Rust package and Axum application entry point.
- [x] Restrict the service to loopback addresses.
- [x] Require a per-process bearer token with a minimum length.
- [x] Bound multipart request sizes and validate audio/model names.
- [x] Keep the inference engine behind an explicit compatibility bridge.
- [x] Compile and test on Linux and Windows CI; resolve all compiler/linter failures.
- [ ] Add Rust unit/integration tests for authentication, path traversal, upload limits, and request validation.
- [x] Return an asynchronous job response and pollable state instead of blocking the HTTP request during inference.
- [x] Support cancellation of the direct Python compatibility child process for running jobs.
- [ ] Add platform-specific process-tree termination and integration tests for cancellation races.
- [x] Parse structured percentage/message output from the compatibility bridge and persist live job progress.

### R1 — Rust domain and persistence

- [ ] Port versioned VoiceProfile and VocalPerformanceDescriptor contracts.
- [ ] Implement consent/provenance checks at job creation and immediately before export/share.
- [x] Port the job state machine and SQLite storage baseline with persistent history, validated transitions, output checks, and interrupted-job recovery.
- [x] Add SQLite `user_version` tracking, accept the legacy version-0 jobs table, and reject unsupported future versions.
- [ ] Add explicit forward-only migrations when a schema change is introduced.
- [x] Preserve JCS canonicalization byte-for-byte against the current conformance fixtures using the committed RFC 8785 vectors and Python-compatible SHA-256 outputs.
- [ ] Port path confinement, artifact hashes, model quarantine, and fail-closed model preflight semantics.
- [x] Add Rust unit tests for job persistence, transitions, invalid progress, output validation, and interrupted-job recovery.
- [x] Add Rust tests using the current JCS JSON fixtures, including IEEE-754 Appendix B vectors and nested non-ASCII-key rejection.
- [ ] Add Rust migration/rollback cases for the remaining versioned domain contracts.

### R2 — Native audio services

- [ ] Port audio metadata inspection and validation.
- [ ] Port resampling and mixing with fixture-based numerical comparisons.
- [ ] Add WAV/MP3 export using maintained native libraries or a managed FFmpeg process.
- [ ] Verify clipping, silence, duration, channel, sample-rate, and output-integrity behavior.

### R3 — Inference adapters

- [ ] Keep Demucs and RVC behind explicit provider-neutral interfaces.
- [ ] Evaluate ONNX or other supported runtimes only when the model architecture and operators are verified.
- [ ] Do not assume Rust can directly load arbitrary PyTorch/RVC `.pth` checkpoints.
- [ ] Replace each Python adapter only after authorized real-audio parity tests, model-security review, and CPU/GPU compatibility tests.
- [ ] Keep upstream RVC training as an isolated optional bridge until a supported alternative is validated.

### R4 — Product UI and packaging

- [ ] Replace Gradio with a Rust-hosted desktop UI (for example, Tauri with a Rust backend) after the API and job contracts stabilize.
- [ ] Implement job progress, cancellation, upload, result retrieval, preview, and history.
- [ ] Build a signed/reproducible Windows installer.
- [ ] Verify clean Windows 10/11 install, upgrade, rollback, and uninstall.
- [ ] Retire Python application dependencies only after all required features have native equivalents and acceptance evidence.

## Non-negotiable safeguards

- Local-first processing remains the default. Do not upload songs, voice references, checkpoints, or generated audio without explicit user action.
- Bind local services to loopback only. Do not expose the service to a LAN or public internet as a shortcut.
- Keep rights confirmation separate from checkpoint trust acknowledgement.
- Treat RVC `.pth` checkpoints as potentially executable pickle content. Rust wrapping does not make an untrusted checkpoint safe.
- Preserve quarantine and explicit trust gates. Do not silently activate downloaded models.
- Preserve model provenance and consent as unverified unless independently evidenced.
- Keep the original instrumental and source vocal non-destructive.
- Do not claim performance preservation or end-to-end inference parity without measured and listening-based evidence.

## Completion criteria

Python can be removed from the application layer only when the Rust application builds and passes tests on supported Windows versions, all domain/persistence/security contracts have parity coverage, native or independently packaged inference adapters run the real Demucs/RVC workflow, and a clean-machine authorized-audio conversion has been recorded and reviewed. Upstream components that still require Python may remain isolated as separately managed processes; the goal is to remove Python from the product-facing application, not to misrepresent upstream model runtimes as Rust.
