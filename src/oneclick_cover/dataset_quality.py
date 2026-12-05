"""Local audio quality report for prepared RVC training datasets.

The report is advisory: it measures file properties, not speaker identity,
voice activity, recording rights, or whether a model will train successfully.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

CLIP_THRESHOLD = 0.999
QUIET_RMS_DBFS = -45.0
MIN_RECORDING_SECONDS = 3.0
MIN_DATASET_SECONDS = 300.0


def _dbfs(amplitude: float) -> float:
    if amplitude <= 0.0:
        return -120.0
    return 20.0 * float(np.log10(amplitude))


def analyze_recording(path: Path) -> dict[str, object]:
    """Measure duration, loudness, peak and clipping without loading whole files."""
    source = Path(path)
    if not source.is_file() or source.suffix.lower() != ".wav":
        raise ValueError(f"Expected an existing WAV recording: {source.name}")

    with sf.SoundFile(source) as audio:
        sample_rate = int(audio.samplerate)
        channels = int(audio.channels)
        frames = int(audio.frames)
        if sample_rate <= 0 or channels <= 0 or frames <= 0:
            raise ValueError(f"Recording has invalid audio metadata: {source.name}")

        square_sum = 0.0
        sample_count = 0
        peak = 0.0
        clipped_count = 0
        while True:
            block = audio.read(262144, dtype="float32", always_2d=True)
            if block.size == 0:
                break
            absolute = np.abs(block)
            square_sum += float(np.sum(np.square(block, dtype=np.float64)))
            sample_count += int(block.size)
            peak = max(peak, float(np.max(absolute)))
            clipped_count += int(np.count_nonzero(absolute >= CLIP_THRESHOLD))

    duration = frames / sample_rate
    rms = float(np.sqrt(square_sum / sample_count)) if sample_count else 0.0
    clipping_ratio = clipped_count / sample_count if sample_count else 0.0
    warnings: list[str] = []
    if duration < MIN_RECORDING_SECONDS:
        warnings.append("Recording is shorter than 3 seconds.")
    if _dbfs(rms) < QUIET_RMS_DBFS:
        warnings.append("Recording is very quiet or silent.")
    if clipping_ratio > 0.001:
        warnings.append("More than 0.1% of samples are at or near digital clipping.")
    if sample_rate != 44100:
        warnings.append(f"Expected 44100 Hz prepared audio; found {sample_rate} Hz.")
    if channels != 1:
        warnings.append(f"Expected mono prepared audio; found {channels} channels.")

    return {
        "file": source.name,
        "duration_seconds": round(duration, 2),
        "sample_rate": sample_rate,
        "channels": channels,
        "rms_dbfs": round(_dbfs(rms), 1),
        "peak_dbfs": round(_dbfs(peak), 1),
        "clipped_percent": round(clipping_ratio * 100.0, 4),
        "warnings": warnings,
    }


def format_dataset_quality_report(dataset_path: Path) -> str:
    """Return a concise, human-readable pre-training quality report."""
    folder = Path(dataset_path).resolve()
    if not folder.is_dir():
        raise ValueError("Prepared dataset folder does not exist.")

    recordings = sorted(folder.glob("recording_*.wav"))
    if not recordings:
        raise ValueError("No prepared recording_*.wav files were found.")

    results = [analyze_recording(path) for path in recordings]
    total_seconds = sum(float(item["duration_seconds"]) for item in results)
    warnings = [warning for item in results for warning in item["warnings"]]
    if total_seconds < MIN_DATASET_SECONDS:
        warnings.append("Dataset is under 5 minutes. More clean, varied singing data is usually needed for a useful RVC model.")

    lines = [
        f"Dataset quality: {'REVIEW REQUIRED' if warnings else 'BASIC CHECKS PASSED'}",
        f"Files: {len(results)} | Total audio: {total_seconds / 60:.1f} minutes",
        "Measurements are advisory; they do not prove voice activity, speaker consistency, consent, or training success.",
    ]
    for item in results:
        lines.append(
            f"- {item['file']}: {float(item['duration_seconds']):.1f}s, "
            f"RMS {item['rms_dbfs']} dBFS, peak {item['peak_dbfs']} dBFS, "
            f"clipped {item['clipped_percent']}%"
        )
        lines.extend(f"  WARNING: {warning}" for warning in item["warnings"])
    if total_seconds < MIN_DATASET_SECONDS:
        lines.append("WARNING: Dataset is under 5 minutes; aim for at least 10 minutes of clean, varied singing as a starting point.")
    if not warnings:
        lines.append("No basic duration, loudness, clipping, sample-rate, or channel warnings were detected.")
    return "\n".join(lines)
