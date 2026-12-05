from pathlib import Path

import numpy as np
import soundfile as sf

from oneclick_cover.dataset_quality import analyze_recording, format_dataset_quality_report


def test_analyze_recording_reports_clean_mono_wav(tmp_path: Path):
    path = tmp_path / "recording_001.wav"
    samples = np.full(44100 * 4, 0.1, dtype=np.float32)
    sf.write(path, samples, 44100)

    result = analyze_recording(path)

    assert result["duration_seconds"] == 4.0
    assert result["sample_rate"] == 44100
    assert result["channels"] == 1
    assert result["warnings"] == []


def test_analyze_recording_detects_silence_and_short_duration(tmp_path: Path):
    path = tmp_path / "recording_001.wav"
    sf.write(path, np.zeros(44100, dtype=np.float32), 44100)

    result = analyze_recording(path)

    assert any("shorter than 3 seconds" in item for item in result["warnings"])
    assert any("quiet or silent" in item for item in result["warnings"])


def test_analyze_recording_detects_clipping(tmp_path: Path):
    path = tmp_path / "recording_001.wav"
    samples = np.full(44100 * 4, 0.5, dtype=np.float32)
    samples[:1000] = 1.0
    sf.write(path, samples, 44100, subtype="FLOAT")

    result = analyze_recording(path)

    assert result["clipped_percent"] > 0.1
    assert any("clipping" in item for item in result["warnings"])


def test_dataset_report_warns_when_total_duration_is_too_short(tmp_path: Path):
    sf.write(tmp_path / "recording_001.wav", np.full(44100 * 10, 0.1), 44100)

    report = format_dataset_quality_report(tmp_path)

    assert "REVIEW REQUIRED" in report
    assert "under 5 minutes" in report
    assert "aim for at least 10 minutes" in report


def test_dataset_report_flags_sample_rate_mismatch_at_five_minutes(tmp_path: Path):
    # Low sample rate keeps this fixture small; the report must flag that mismatch.
    sf.write(tmp_path / "recording_001.wav", np.full(300 * 1000, 0.1), 1000)

    report = format_dataset_quality_report(tmp_path)

    assert "5.0 minutes" in report
    assert "44100 Hz" in report
    assert "BASIC CHECKS PASSED" not in report


def test_analyze_recording_rejects_missing_or_non_wav_files(tmp_path: Path):
    import pytest

    with pytest.raises(ValueError, match="existing WAV"):
        analyze_recording(tmp_path / "missing.wav")
