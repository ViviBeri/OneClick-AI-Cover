# Prepare a personal RVC training dataset

This workflow is for a voice you own or have explicit permission to train. Keep recordings and checkpoints local. Do not upload private recordings, model weights, or generated audio to GitHub.

## Recording plan

- Record one speaker only, preferably the same microphone and room throughout.
- Aim for at least 10 minutes of clean singing as a starting point; more varied, clean material can improve coverage. This is a practical starting point, not a guarantee of model quality.
- Include different notes, vowels, consonants, registers, dynamics, and phrasing that reflect the intended singing use.
- Avoid instrumental backing, reverb, echo, noise reduction artefacts, clipping, other speakers, and long silent sections.
- Do not use copyrighted songs or another person's voice unless you have the necessary rights and permission.
- Keep a clean, unprocessed original copy of every recording.

## Prepare and inspect

1. Open the local OneClick AI Cover application.
2. Select **Prepare Voice Recordings** and upload your recordings.
3. Use a simple dataset name such as `MyVoice`, then click **Prepare recordings**.
4. Confirm that you own or have explicit permission to train on every selected voice recording. The application converts inputs to mono 44.1 kHz WAV files in the local `datasets/<name>/` folder and writes a private `training_manifest.json` inventory.
5. Review the quality report. Replace clipped, very quiet, silent, unusually short, or incorrectly formatted recordings before training.
6. Do not treat a green/basic report as proof that the recordings contain clean singing or one consistent speaker. Listen to them.

The report measures duration, RMS level, peak level, clipping, sample rate, and channel count. The manifest records each prepared WAV filename, size, SHA-256, duration, sample rate, channel count, and subtype. It contains no audio bytes or original absolute paths and remains in the local dataset folder. It does not perform reliable voice-activity detection, identify speakers, validate rights, or predict training quality.

## Train using the upstream RVC interface

1. Open **Train My Voice (Experimental)** and click **Open RVC Training UI**.
2. In the RVC UI, select the prepared dataset path shown by OneClick.
3. Follow the upstream RVC workflow for preprocessing, feature extraction, training, and index generation. Use the RVC version installed by this repository; do not mix arbitrary backend versions or copy random scripts into the managed environment.
4. Start conservatively. CPU-only training can take many hours or days and may exceed the memory available on a low-end PC. Training is substantially heavier than inference.
5. Export the inference-ready checkpoint and its matching retrieval index, if created.
6. Return to OneClick, inspect the checkpoint with **Model Preflight**, then import it only after reviewing its source and trusting the file. RVC `.pth` files can use pickle deserialization; the trust checkbox is not a sandbox.
7. Run a short test cover first, listen to the result, then evaluate longer material.

## Current limitations

- Dataset preparation, basic signal-quality reporting, and a local reproducibility manifest are automated.
- Training itself still runs in the upstream RVC interface; OneClick does not yet orchestrate training jobs, resume checkpoints, or validate the resulting model's singing quality.
- A short voice reference is not a standard RVC checkpoint.
- A successful training run does not establish that the model is suitable for inference until its checkpoint passes preflight and a real conversion is listened to.
