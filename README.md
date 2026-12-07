<p align="center">
  <img src="readme-hero.svg" alt="OneClick AI Cover animated 3D audio workstation banner" width="100%" />
</p>

<h1 align="center">OneClick-AI-Cover</h1>
<p align="center"><strong>A local-first, Windows-first AI singing-cover workstation.</strong><br/>Analyse the original performance · Replace the vocal with your voice · Preserve the instrumental · Export</p>

<p align="center">
  <a href="https://github.com/ViviBeri/OneClick-AI-Cover/actions/workflows/windows-checks.yml"><img src="https://github.com/ViviBeri/OneClick-AI-Cover/actions/workflows/windows-checks.yml/badge.svg" alt="Windows Checks"/></a>
  <a href="https://github.com/ViviBeri/OneClick-AI-Cover/actions/workflows/tests.yml"><img src="https://github.com/ViviBeri/OneClick-AI-Cover/actions/workflows/tests.yml/badge.svg" alt="Tests"/></a>
  <img src="https://img.shields.io/badge/platform-Windows%20x64-6478ff" alt="Windows x64"/>
  <img src="https://img.shields.io/badge/processing-local--first-06b6d4" alt="Local-first processing"/>
  <img src="https://img.shields.io/badge/license-MIT-22c55e" alt="MIT License"/>
</p>

> **Project status: integration build; Rust migration in draft.** The supported launch path remains the local Windows Gradio/Python application. A separate Rust application core is under development in [draft PR #68](https://github.com/ViviBeri/OneClick-AI-Cover/pull/68). Rust formatting, Clippy, and unit tests have passed on Linux and Windows for the migration branch; the existing Windows smoke workflow also passed on the latest checked migration commit. A clean-machine installation and complete real RVC conversion with an authorized checkpoint remain unverified. The 3D banner is documentation artwork, not the application interface.

---

## Zero-budget commitment

**The core application is intended to remain free to use.** The default workflow runs on your own Windows PC and does not require a subscription, paid API key, hosted inference service, or cloud GPU.

- **No paid AI API:** Demucs and the RVC inference backend run locally; the app does not call a metered commercial AI endpoint.
- **No cloud backend dependency:** accounts, cloud databases, and hosted processing are not required.
- **No required paid hosting:** the desktop application and its local API run on your computer.
- **Free model discovery:** public Hugging Face model search is optional and uses public model-card metadata; availability and downloads remain subject to the provider's policies and rate limits.
- **Open-source components:** the project uses third-party software and model assets with their own licenses and terms. See [third-party licenses](docs/THIRD_PARTY.md).

The project does not promise that every way of using it has zero real-world cost. You provide the computer, electricity, internet connection, storage, and any voice model you choose. We will not add a paid API, cloud GPU, or mandatory subscription to the core local workflow.

## Support this project

If this project is useful to you, consider [sponsoring my open-source work](https://github.com/sponsors/ViviBeri). Your support helps fund ongoing maintenance, testing, documentation, and future improvements.


## What it does

OneClick-AI-Cover is designed to replace the singer's vocal identity while preserving the original song's melody, timing, vibrato, pitch bends, dynamics, and phrasing as closely as the selected conversion backend allows. Users can provide either a short voice reference supported by a compatible few-shot backend or a dedicated trained voice model. Both modes feed the same local conversion workflow:

<p align="center">
  <img src="readme-pipeline-3d.svg" alt="Animated 3D isometric workflow: prepare audio, separate vocals, convert with RVC, mix, and export" width="100%" />
</p>

<p align="center"><sub>The animated 3D workflow is README artwork. It is not a live application preview or a claim that end-to-end conversion has been verified.</sub></p>

| Stage | What happens |
|---|---|
| **01 · Prepare** | Validate the original MP3, WAV, or FLAC song. |
| **02 · Separate** | Demucs separates the original vocal and instrumental. |
| **03 · Analyse** | Analyse the original vocal's pitch contour, timing, vibrato, bends, dynamics, and phrasing where supported. |
| **04 · Select voice** | Use a supported short voice reference or a dedicated trained voice model. |
| **05 · Convert** | Recreate the source vocal performance in the selected target voice. |
| **06 · Validate** | Check timing, pitch, dynamics, clipping, silence, and conversion artefacts. |
| **07 · Mix and export** | Mix the converted vocal with the original instrumental and export WAV or MP3. |

### Free public model browser

The **Free Model Browser** tab optionally searches public Hugging Face model-card metadata and downloads a user-selected public `.pth` file. No Hub token or paid inference endpoint is required. Public Hub access remains subject to Hugging Face's current rate limits, bandwidth policies, and repository terms. Review the model card, license, and voice permissions before downloading. Downloads are quarantined under `models/unverified/` and do not become selectable until separately imported. The **Model Preflight** tab scans selected `.pth` ZIP metadata without calling `pickle.load()` or `torch.load()`. It reports common RVC marker strings only; it cannot validate tensor dimensions, certify compatibility, or make a model safe. Import and generation require a separate explicit trust acknowledgement. That acknowledgement is not a sandbox: the RVC backend may deserialize pickle payloads while loading a checkpoint. Use only files from publishers you personally trust. Local manual model import remains available.

See the [local job history guide](docs/LOCAL_JOB_HISTORY.md) for SQLite persistence and restart behavior. See the [RVC retrieval index guide](docs/RVC_INDEXES.md) for optional index import and tuning. See [free-tier architecture](docs/FREE_TIER_ARCHITECTURE.md) for the privacy, licensing, and model-safety boundaries. See the [web-first, local-first hybrid architecture](docs/WEB_HYBRID_ARCHITECTURE.md) for the deployment decision and future remote-processing requirements.

See the [VoiceProfile and VocalPerformanceDescriptor contracts](docs/ENGINE_CONTRACTS.md) for the versioned domain schemas, evaluation harness, migration requirements, and M1 exit criteria.

### Highlights

- **Local-first processing:** the app runs on your machine; it does not automatically upload your song or recordings to a cloud service.
- **Persistent job history:** cover generations started in the Gradio studio are recorded in SQLite at `data/jobs.sqlite3`. The Job History tab shows the latest 100 jobs, including status, progress, timestamp, output filename, and failure details. Interrupted jobs are marked failed on restart rather than silently resumed.
- **Local job API:** the authenticated loopback API exposes job creation, status, queued cancellation, and result retrieval for trusted local integrations. A separate browser client is not connected yet.
- **Audio input:** MP3, WAV and FLAC are supported by the input flow.
- **Vocal separation:** Demucs is used to create vocal and instrumental tracks.
- **Dual voice input:** beginners can provide a short voice reference when a compatible reference-conditioned backend is available; advanced users can train or import a dedicated compatible voice model. Standard RVC inference still requires a trained checkpoint.
- **Performance analysis:** analyse the original vocal's pitch, timing, vibrato, bends, dynamics, and phrasing where supported; use these measurements for conversion guidance and output checks.
- **Voice conversion:** convert the original vocal performance into the selected target voice. Exact preservation depends on backend capability and must be validated.
- **Audio mixing:** converted vocals are sample-rate matched and mixed with the instrumental.
- **Export:** WAV output, with optional MP3 export through FFmpeg.
- **Voice utilities:** import an inference-ready `.pth` model, optionally import its matching RVC `.index` retrieval file, configure index strength, and prepare voice recordings as mono WAV files. Model import and generation are guarded by explicit checkpoint-trust confirmation.
- **Experimental training access:** prepare personal recordings locally, receive a basic duration/loudness/clipping report and a private WAV hash/metadata manifest, then launch the upstream RVC training interface. Training orchestration is not yet one-click. Follow the [personal voice training guide](docs/VOICE_TRAINING_QUICKSTART.md) and [voice input/performance-preservation specification](docs/VOICE_PERFORMANCE_PRESERVATION.md).

## Quick start (Windows — current Gradio application)

1. Download the repository as a ZIP and extract it to a folder you can write to.
2. Connect to the internet and run `install.bat`.
3. Wait for the installer to set up the managed Python runtimes, pinned CPU PyTorch/Demucs dependencies, pinned RVC backend, and required HuBERT/RMVPE inference assets. The installer verifies the downloaded asset sizes and checksums. This can take a while and uses several GB of disk space.
4. Run `run.bat` to open the local Gradio interface.
5. Add an inference-ready RVC voice model you are authorized to use under `models/voices/`.
6. Select an input song and model, choose WAV or MP3, and click **Generate cover**.

Python does not need to be installed manually for the standard installer: it provisions managed environments. The Rust migration does not remove this requirement yet. Keep the complete terminal output if installation fails; see [Troubleshooting](docs/troubleshooting.md).

## Produce your first real cover

Follow the [first real local cover guide](docs/FIRST_REAL_COVER.md) for the exact Windows application workflow, required authorized voice checkpoint, output checks, and troubleshooting evidence. The repository does not bundle a target voice model; a short recording is not a standard RVC checkpoint.

## Architecture

The original song supplies the performance reference; the user's voice recording or dedicated model supplies the target voice identity. The app separates the original vocal and instrumental, analyses the vocal performance, converts the vocal with a compatible backend, validates the result, and mixes it with the original instrumental. Both voice-input modes share one target-voice contract.

See the [local-first architecture](docs/WEB_HYBRID_ARCHITECTURE.md) and [voice performance specification](docs/VOICE_PERFORMANCE_PRESERVATION.md).

The current studio interface is in `app.py`. Python application modules live in `src/oneclick_cover/`; the RVC adapter and Demucs runner are under `scripts/`. The experimental Rust API host lives in `src-rust/main.rs`, its SQLite state machine in `src-rust/jobs.rs`, and the shared RFC 8785 library in `src-rust/canonicalization.rs`. Automated regression tests are in `tests/` and Rust module tests. The animated README artwork is built from `readme-hero.svg` and `readme-pipeline-3d.svg`. Both are lightweight SVG assets and are **not runtime dependencies**. The app itself remains a Gradio interface; the 3D artwork is documentation only, not a 3D application UI.

## Verification status

| Area | Current status | Evidence / next step |
|---|---|---|
| Source checks and automated regression tests | **Previously passed on main** | [Tests run #42655809246](https://github.com/ViviBeri/OneClick-AI-Cover/actions/runs/42655809246) — historical Python 3.11 and 3.12 evidence; check [current Actions](https://github.com/ViviBeri/OneClick-AI-Cover/actions) for the latest result. |
| Windows dependency/import and startup checks | **Previously passed on main** | [Windows Checks run #42655809194](https://github.com/ViviBeri/OneClick-AI-Cover/actions/runs/42655809194) — historical Python 3.11 and 3.12 evidence. |
| Pinned HuBERT/RMVPE downloads and checksum verification | **Passed on Windows CI (Python 3.11)** | All four assets passed size and SHA-256 verification in [Windows Checks run #42493399061](https://github.com/ViviBeri/OneClick-AI-Cover/actions/runs/42493399061); the current Windows workflow runs this download once to avoid duplicate downloads. |
| Static model preflight, quarantine, and trust-acknowledgement regression tests | **Previously passed on main** | Included in historical [Tests run #42655809246](https://github.com/ViviBeri/OneClick-AI-Cover/actions/runs/42655809246). |
| Clean Windows 10/11 x64 installation | **Pending manual verification** | [Issue #1](https://github.com/ViviBeri/OneClick-AI-Cover/issues/1) |
| Managed FFmpeg MP3 import/export on Windows | **Pending manual verification** | [Issue #2](https://github.com/ViviBeri/OneClick-AI-Cover/issues/2) |
| Full authorized-audio conversion (Demucs → RVC → mix → export) | **Pending manual verification** | [Issue #3](https://github.com/ViviBeri/OneClick-AI-Cover/issues/3) |
| Clean uninstall / app-managed file removal | **Pending** | [Verification plan](docs/verification.md#section-6-uninstall-verification) |
| Signed release installer and official SHA-256 | **Not published** | No versioned release artifact is available yet |

Automated tests cover sample-rate matching, mono-vocal mixing, stale or invalid RVC output rejection, mocked success/failure paths for Demucs/RVC/MP3 export, stale-file cleanup after FFmpeg failures, partial job-folder cleanup, model quarantine, static checkpoint preflight, checkpoint-trust guards, UI-independent pipeline execution, and local job-state transitions. The local authenticated HTTP API now starts and stops with the desktop app. Browser-to-API integration, upload handling, and UI polling/cancellation remain pending. Windows CI additionally runs real Demucs inference and a Gradio browser callback smoke test. **Mocked RVC pipeline tests do not prove real RVC inference, sound quality, or end-to-end conversion.** A green CI run is not a substitute for a clean-machine installation test.

See the [verification plan](docs/verification.md) and [evidence template](verification-results/TEMPLATE.md). Do not mark a manual verification item complete until the acceptance criteria and evidence are recorded.

## Hardware expectations

- **Minimum starting point:** Windows 10/11 x64 and 8 GB RAM; this is not a guarantee that inference will run smoothly.
- **Recommended:** 16 GB RAM or more and a compatible NVIDIA GPU for practical inference speed.
- **CPU-only / older hardware:** separation and conversion may be very slow or may run out of memory.
- **Voice training:** substantially more demanding than using an existing model. The training tab launches the upstream RVC interface; dataset preparation and training are not fully automated here.

The installer and inference backend use separate managed Python environments. Installation downloads large third-party dependencies, so use a stable internet connection and allow several GB of free disk space. Windows 10 version 1903 is old; use a supported, updated operating system where possible.

## Prepare or train a voice

1. Open **Prepare Voice Recordings** to convert supported recordings into mono WAV files in a local dataset folder.
2. Open **Train My Voice (Experimental)** to launch the upstream RVC training interface.
3. Follow the upstream RVC preprocessing, feature extraction, training, and index workflow.
4. Export an inference-ready model and import the `.pth` file into OneClick-AI-Cover.

This remains an advanced, partly manual workflow. The [voice-training guide](docs/voice-training.md), [remote-training guide](docs/remote-training.md), and [Kaggle preflight notebook](notebooks/kaggle_rvc_training_preflight.ipynb) explain the current scope. The notebook is a backend/environment preflight, **not** a complete hosted training pipeline. Free GPU availability is limited.

## Project documentation

<details>
<summary><strong>Setup, verification, and troubleshooting</strong></summary>

- [Installation and troubleshooting](docs/troubleshooting.md)
- [Verification checklist](docs/verification.md)
- [Performance measurement and benchmarking](docs/PERFORMANCE.md)

</details>

<details>
<summary><strong>Voice models and training</strong></summary>

- [Voice training](docs/voice-training.md)
- [Remote training options](docs/remote-training.md)

</details>

<details>
<summary><strong>Safety, licenses, and contributions</strong></summary>

- [Legal and ethical use](docs/ETHICS_AND_LEGAL.md)
- [Third-party dependencies and licenses](docs/THIRD_PARTY.md)
- [Community guidelines](docs/COMMUNITY.md)
- [Contributing](CONTRIBUTING.md)
- [Security policy](SECURITY.md)

</details>


## Rust migration (experimental)

The application layer is being migrated incrementally to Rust. **The standard Windows installation still launches Gradio and Python**; the Rust service is a separate developer-facing integration path on branch `migration/rust-core-foundation`, tracked in [draft PR #68](https://github.com/ViviBeri/OneClick-AI-Cover/pull/68). Do not use `run-rust.bat` as a replacement for `run.bat` yet.

| Component | Current implementation | Migration state |
|---|---|---|
| Windows studio UI | Python / Gradio | Active; Rust UI not implemented |
| Local HTTP API | Python / FastAPI for the current studio; Rust / Axum on the migration branch | Rust loopback host and bearer authentication implemented |
| Job history | Python SQLite for the current studio; separate Rust SQLite implementation | Rust persistence, transitions, interrupted-job recovery, and history endpoints implemented |
| Canonical JSON | Python RFC 8785 | Rust RFC 8785 port implemented and checked against shared committed fixtures |
| Vocal separation and conversion | Python / Demucs, PyTorch, and upstream RVC | Still uses the Python compatibility process; no native inference parity claim |
| Voice contracts, safety, and consent | Existing Python contracts and guards | Rust ports and parity verification pending |
| Native audio processing and packaging | Existing Python/FFmpeg workflow | Rust replacement and clean-machine acceptance pending |

The Rust service currently provides authenticated `GET /health`, `GET /jobs`, `GET /jobs/:id`, `POST /jobs/:id/progress`, and `DELETE /jobs/:id`, plus multipart `POST /jobs`. **`POST /jobs` is synchronous**: it waits for the Python compatibility process before returning. Progress is not streamed from inference, and cancellation only works while a job is queued; an active inference process cannot be cancelled through this API. All API endpoints require a bearer token and the service binds to loopback only.

### Rust validation

- [Rust Core CI](https://github.com/ViviBeri/OneClick-AI-Cover/actions/workflows/rust-core.yml): Linux and Windows `cargo fmt`, `cargo clippy`, and `cargo test` passed for commit [`1773262`](https://github.com/ViviBeri/OneClick-AI-Cover/commit/177326241e9fd3c2a45d583b7032d3ac4e957a14).
- [Windows Checks run #47884286998](https://github.com/ViviBeri/OneClick-AI-Cover/actions/runs/47884286998): passed on the same migration commit.
- [Python Tests run #47884286769](https://github.com/ViviBeri/OneClick-AI-Cover/actions/runs/47884286769): check the live result; it was still running when this README was updated.
- Rust canonicalization tests reuse the repository's RFC 8785 Appendix B numeric vectors, fixed canonical bytes and SHA-256 hashes, and negative non-ASCII object-key fixture.

### Migration documentation

- [Rust migration plan and acceptance gates](docs/RUST_MIGRATION.md)
- [Rust core build, API, and SQLite behavior](src-rust/README.md)
- [Versioned voice and performance contracts](docs/ENGINE_CONTRACTS.md)
- [Security and model-trust policy](SECURITY.md)

**Do not remove Python dependencies, merge the migration PR, or claim full Rust inference solely because CI passes.** First implement the background worker, safe running-process cancellation, voice-contract parity, native audio/inference adapters, and authorized-audio acceptance tests.

## Engineering build log

- [Build Log 01 — Designing a Local-First AI Audio Workflow](docs/BUILD_LOG_01_LOCAL_AI_AUDIO_WORKFLOW.md): pipeline architecture, model handling boundaries, failure checks, CI scope, and remaining real-world verification.

## Roadmap

### Foundation and current integration

- [x] Local Gradio starter UI and audio-processing modules
- [x] Managed Python setup script and pinned RVC backend
- [x] Audio input preparation and optional FFmpeg MP3 export
- [x] Voice-model import and recording preparation tools
- [x] Windows CI checks and automated regression tests
- [x] Failure handling and stale output cleanup
- [x] Public model download quarantine and regression tests
- [x] Static non-deserializing RVC checkpoint preflight and regression tests
- [x] Explicit trust acknowledgement before checkpoint import and generation
- [x] Persist cover-generation jobs in local SQLite and display recent jobs in the Gradio history tab ([PR #52](https://github.com/ViviBeri/OneClick-AI-Cover/pull/52))
- [ ] Complete secure browser upload, job submission, polling, cancellation, and result retrieval
- [ ] Record one real end-to-end conversion with an authorized song and compatible dedicated RVC model
- [ ] Verify installer on a clean Windows machine
- [ ] Benchmark memory, CPU and GPU performance and define low-resource profiles

### M1 — Performance Contract & Analyser (backend-independent)

- [ ] Define and validate the versioned VoiceProfile schema for reference, trained, and imported modes
- [ ] Define the serializable VocalPerformanceDescriptor schema and analyser output contract
- [ ] Implement VoiceProfile persistence, consent/ownership metadata, artifact references, and quality-score provenance
- [ ] Add an idempotent migration from existing imported RVC .pth models to mode=imported profiles, with rollback
- [ ] Validate source-separation quality on a fixed, rights-cleared evaluation set before accepting analyser measurements
- [ ] Implement F0 contour with voicing mask, note/onset alignment, vibrato estimates, RMS/dynamics envelope, pause map, and optional syllable/phoneme alignment
- [ ] Add descriptor schema validation and serialization round-trip tests
- [ ] Build the evaluation harness for F0 correlation, onset timing error, vibrato rate/depth delta, loudness-envelope correlation, and syllable/phoneme alignment
- [ ] Run the harness on the identity-conversion baseline and record metric coverage and repeatability

**M1 exit gate:** fixed evaluation songs pass the separation-quality gate; descriptors round-trip; schema and migration tests pass; the identity baseline produces a complete, interpretable metric report. No conversion backend decision is required to close M1.

### M2 — Backend Integration & Preservation Validation

**M2.2a — RVC batch inference foundation:** reuse one pinned RVC model load across an explicit batch of vocal tracks. This is a sub-milestone of M2, not a parallel R1 track. User-facing multi-song orchestration is gated on transactional publication (same-filesystem staging and a final completion manifest), no-overwrite behavior, stale-stage cleanup, per-track progress, process-tree cancellation, and real multi-song Windows listening review.

- [ ] Evaluate short-reference conversion candidates against the M1 harness using the same fixed source set and metrics
- [ ] Wire standard RVC inference through VoiceProfile(mode=trained|imported)
- [ ] Set preservation acceptance thresholds from M1 identity-baseline and repeatability results
- [ ] Validate converted vocal timing, pitch, vibrato, dynamics, and available syllable/phoneme alignment
- [ ] Mix the accepted converted vocal with the original instrumental and validate loudness/timing match
- [ ] Record listening-test evidence alongside objective metric reports

### Studio, companion access, and release

- [ ] Redesign the responsive browser UI around original-song upload, voice selection, performance analysis, preview, and export while retaining local processing
- [ ] Add secure same-network Android/PWA pairing
- [ ] Evaluate optional remote inference only after privacy, security, consent, and cost requirements are met
- [ ] Complete and verify remote training/checkpoint export workflow
- [ ] Package a reproducible Windows release and publish its checksum

## Responsible use

Use only audio and voices you own or have explicit permission to use. Do not create deceptive impersonations or abusive/non-consensual audio. Disclose synthetic audio when people could mistake it for a real performance or statement. Local processing does not remove copyright or consent obligations.

No voice models or copyrighted songs are bundled. Third-party dependencies and model weights have their own license terms. The MIT license applies to the project's original code; see [LICENSE](LICENSE).

---

<p align="center"><sub>Built as an evolving local AI audio project · Feedback and reproducible bug reports are welcome.</sub></p>
