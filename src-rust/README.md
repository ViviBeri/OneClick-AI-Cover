# Rust migration: application core

The Rust application shell is now the target host for OneClick AI Cover. The existing Python/Demucs/RVC runtime is retained only as a compatibility bridge until native or independently packaged inference backends replace it.

## Current boundary

- **Rust:** local loopback HTTP service, authentication, upload validation, path confinement, output contract, and process orchestration.
- **Python compatibility bridge:** existing Demucs/PyTorch and upstream RVC inference/training dependencies.
- **Models and user data:** remain local under `models/`, `uploads/`, and `outputs/`.

The Rust service binds to `127.0.0.1` by default and rejects non-loopback bind addresses. Set `ONECLICK_PORT` to change the port. Set `ONECLICK_API_TOKEN` to supply a token of at least 32 characters; otherwise a per-process random token is generated.

## Build

Install the stable Rust toolchain, then run:

```powershell
cargo check
cargo test
cargo run
```

The service exposes authenticated `GET /health` and `POST /jobs`. The job route accepts multipart fields `song`, `model`, `format`, `pitch`, `rights_confirmed`, and `trust_confirmed`. This first migration slice is an integration foundation, not yet a feature-complete replacement for the Gradio UI, training workflow, or existing SQLite job-history API.

## Migration phases

1. **Rust host and contracts:** service lifecycle, request validation, local paths, authentication, process supervision.
2. **Rust domain core:** job state machine, SQLite persistence, voice profiles, consent/provenance policy, canonical JSON contracts.
3. **Native audio services:** audio probing/resampling/mixing and format conversion; preserve fixture-based numerical behavior.
4. **Inference adapters:** retain Python only where upstream model runtimes require it; replace adapters only after parity tests.
5. **Studio UI and packaging:** responsive desktop UI, updater/signing, offline install and clean-machine verification.

Do not remove the Python compatibility runtime until Demucs and RVC have equivalent verified adapters and the real authorized-audio acceptance workflow passes.
