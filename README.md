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

> **Project status: active integration build (2026-12-08).** PR #61 head `da960255` passes Tests #602 on Python 3.11 and 3.12, including the cross-version canonical-byte comparison, and Windows Checks #600 on both Python versions. All five formal inline review threads are resolved; PR #61 remains open and unmerged, so these results are branch evidence, not a claim that the changes are already on `main`. The transactional publication boundary is implemented, but cancellation, per-track progress, full batch inference integration, and user-facing multi-song orchestration remain pending. A clean-machine installation and a complete real RVC conversion with an authorized checkpoint remain unverified. The 3D-style banner is decorative project artwork; the application itself is a local Gradio interface.

---

## Project progress snapshot

**Estimated roadmap completion: 29% (10 of 34 tracked checklist items).**

This is a transparent, unweighted checklist ratio—not a claim that the product is 29% release-ready. The foundation is substantial, but the defining performance-preservation work, browser workflow, and real end-to-end acceptance are not complete. The transactional publication boundary is implemented on PR #61 with green CI, but is not counted as complete until that PR is reviewed and merged.

| Workstream | Completed | Tracked | Status |
|---|---:|---:|---|
| Foundation and current integration | 10 | 14 | Core local app, model safety controls, job history and CI are in place; browser workflow and real-world verification remain |
| M1 — Performance Contract & Analyser | 0 | 9 | Not started against the documented M1 exit gate |
| M2 — Backend Integration & Preservation Validation | 0 | 6 | Blocked on M1 contracts, baseline and calibration evidence |
| Studio, companion access and release | 0 | 5 | Product UI, Android pairing and release packaging remain |
| **Total** | **10** | **34** | **29% checklist completion** |

### Current delivery status

- **PR #61 — transactional batch publication:** implementation, retry regression coverage, and all five formal inline review-thread resolutions are committed; Tests #602 and Windows Checks #600 pass on Python 3.11/3.12. Awaiting maintainer approval and merge. It does not implement cancellation runtime, per-track progress, full batch inference integration, or multi-song UI.
- **PR #55 / Issue #54 — browser broker:** still draft. Broker primitives exist on that branch, but Gradio's Windows Python 3.11 browser smoke test still fails with the UI stuck on `Loading...`. Browser upload and UI wiring are not complete.
- **Issue #60 — canonicalizer identity:** application configuration-hash integration remains pending.
- **Manual acceptance:** clean Windows installation (Issue #1) and a real authorized end-to-end RVC conversion (Issue #3) remain open. Managed FFmpeg MP3 verification (Issue #2) is closed.
- **Release gate:** no verified clean-machine install, no recorded real RVC conversion evidence, and no versioned release installer/checksum yet.

### Next execution order

1. Review and merge PR #61 after maintainer approval.
2. Resolve PR #55's Windows Gradio/browser startup failure; then connect safe browser upload, job submission, polling, cancellation, and result download.
3. Complete Issue #60 when the profile/configuration persistence work is implemented.
4. Close the manual Windows installation and real end-to-end conversion evidence issues.
5. Deliver M1 contracts, analyser, fixed evaluation set, identity baseline and repeatability report.
6. Proceed to M2 backend integration and preservation validation; then complete Android/PWA, remote-training, performance and release work.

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
- **Dual voice input:** beginners can provide a short voice reference when a compatible reference-conditioned backend is available; advanced users can train or import a dedicated compatible voice model. Standard RVC inference still requires a trained checkpoint.\n- **Performance analysis:** analyse the original vocal's pitch, timing, vibrato, bends, dynamics, and phrasing where supported; use these measurements for conversion guidance and output checks.\n- **Voice conversion:** convert the original vocal performance into the selected target voice. Exact preservation depends on backend capability and must be validated.
- **Audio mixing:** converted vocals are sample-rate matched and mixed with the instrumental.
- **Export:** WAV output, with optional MP3 export through FFmpeg.
- **Voice utilities:** import an inference-ready `.pth` model, optionally import its matching RVC `.index` retrieval file, configure index strength, and prepare voice recordings as mono WAV files. Model import and generation are guarded by explicit checkpoint-trust confirmation.
- **Experimental training access:** prepare personal recordings locally, receive a basic duration/loudness/clipping report and a private WAV hash/metadata manifest, then launch the upstream RVC training interface. Training orchestration is not yet one-click. Follow the [personal voice training guide](docs/VOICE_TRAINING_QUICKSTART.md) and [voice input/performance-preservation specification](docs/VOICE_PERFORMANCE_PRESERVATION.md).

## Quick start (Windows)

1. Download the repository as a ZIP and extract it to a folder you can write to.
2. Connect to the internet and run `install.bat`.
3. Wait for the installer to set up the managed Python runtimes, pinned CPU PyTorch/Demucs dependencies, pinned RVC backend, and required HuBERT/RMVPE inference assets. The installer verifies the downloaded asset sizes and checksums. This can take a while and uses several GB of disk space.
4. Run `run.bat` to open the local Gradio interface.
5. Add an inference-ready RVC voice model you are authorized to use under `models/voices/`.
6. Select an input song and model, choose WAV or MP3, and click **Generate cover**.

Python does not need to be installed manually. Keep the complete terminal output if installation fails; see [Troubleshooting](docs/troubleshooting.md).

## Produce your first real cover

Follow the [first real local cover guide](docs/FIRST_REAL_COVER.md) for the exact Windows application workflow, required authorized voice checkpoint, output checks, and troubleshooting evidence. The repository does not bundle a target voice model; a short recording is not a standard RVC checkpoint.

## Architecture

The original song supplies the performance reference; the user's voice recording or dedicated model supplies the target voice identity. The app separates the original vocal and instrumental, analyses the vocal performance, converts the vocal with a compatible backend, validates the result, and mixes it with the original instrumental. Both voice-input modes share one target-voice contract.

See the [local-first architecture](docs/WEB_HYBRID_ARCHITECTURE.md) and [voice performance specification](docs/VOICE_PERFORMANCE_PRESERVATION.md).

The main interface is in `app.py`. Application modules live in `src/oneclick_cover/`; the RVC adapter and Demucs runner are under `scripts/`. Automated regression tests are in `tests/`. The animated README artwork is built from `readme-hero.svg` and `readme-pipeline-3d.svg`. Both are lightweight SVG assets and are **not runtime dependencies**. The app itself remains a Gradio interface; the 3D artwork is documentation only, not a 3D application UI.

## Verification status

| Area | Current status | Evidence / next step |
|---|---|---|
| Source checks and automated regression tests | **Passed on PR #61 head** | [Tests run #47028045005](https://github.com/ViviBeri/OneClick-AI-Cover/actions/runs/47028045005) — Python 3.11 and 3.12; 221 tests passed per version. The run also records 23 named batch-contract tests per version. |
| Windows dependency/import and startup checks | **Passed on PR #61 head** | [Windows Checks run #47028044995](https://github.com/ViviBeri/OneClick-AI-Cover/actions/runs/47028044995) — Python 3.11 and 3.12. |
| Pinned HuBERT/RMVPE downloads and checksum verification | **Passed on Windows CI (Python 3.11)** | All four assets passed size and SHA-256 verification in [Windows Checks run #42493399061](https://github.com/ViviBeri/OneClick-AI-Cover/actions/runs/42493399061); the current Windows workflow runs this download once to avoid duplicate downloads. |
| Static model preflight, quarantine, and trust-acknowledgement regression tests | **Passed on current main** | Included in [Tests run #42655809246](https://github.com/ViviBeri/OneClick-AI-Cover/actions/runs/42655809246). |
| Clean Windows 10/11 x64 installation | **Pending manual verification** | [Issue #1](https://github.com/ViviBeri/OneClick-AI-Cover/issues/1) |
| Managed FFmpeg MP3 import/export on Windows | **Verification issue closed** | [Issue #2](https://github.com/ViviBeri/OneClick-AI-Cover/issues/2) — closed as completed; retain the attached verification evidence as the acceptance record. |
| Full authorized-audio conversion (Demucs → RVC → mix → export) | **Pending manual verification** | [Issue #3](https://github.com/ViviBeri/OneClick-AI-Cover/issues/3) |
| Clean uninstall / app-managed file removal | **Pending** | [Verification plan](docs/verification.md#section-6-uninstall-verification) |
| Signed release installer and official SHA-256 | **Not published** | No versioned release artifact is available yet |

Automated tests cover sample-rate matching, mono-vocal mixing, stale or invalid RVC output rejection, mocked success/failure paths for Demucs/RVC/MP3 export, stale-file cleanup after FFmpeg failures, partial job-folder cleanup, model quarantine, static checkpoint preflight, checkpoint-trust guards, UI-independent pipeline execution, and local job-state transitions. The local authenticated HTTP API starts and stops with the desktop app. A same-origin broker implementation is under review in draft PR #55, but the Windows Python 3.11 Gradio browser smoke test still fails; browser upload and UI integration are not complete. Windows CI additionally runs real Demucs inference and a Gradio browser callback smoke test. **Mocked RVC pipeline tests do not prove real RVC inference, sound quality, or end-to-end conversion.** A green CI run is not a substitute for a clean-machine installation test.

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

**Current status:** PR #61 implements the transactional publication boundary, JCS manifest v2 with JCS-era v1 compatibility, retry-safe publication, lifecycle-lock contract, and regression/race/durability tests. Tests #602 and Windows Checks #600 pass on Python 3.11/3.12, and all five formal inline review threads are resolved. PR #61 remains open pending maintainer approval and merge. This closes only the publication-boundary foundation—not cancellation, per-track progress, full batch inference, or user-facing multi-song orchestration.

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


**Last automated maintenance:** <!-- DAILY_MAINTENANCE_TIMESTAMP -->2026-12-30 15:10:28 IST<!-- /DAILY_MAINTENANCE_TIMESTAMP -->