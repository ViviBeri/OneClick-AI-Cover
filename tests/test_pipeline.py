from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

import app


def _prepare_fake_pipeline(monkeypatch, tmp_path):
    output_dir = tmp_path / "outputs"
    voice_dir = tmp_path / "voices"
    output_dir.mkdir()
    voice_dir.mkdir()
    source = tmp_path / "input.wav"
    source.write_bytes(b"fixture input")
    model = voice_dir / "test-model.pth"
    model.write_bytes(b"x" * 2048)

    monkeypatch.setattr(app, "OUTPUT_DIR", output_dir)
    monkeypatch.setattr(app, "VOICE_DIR", voice_dir)
    monkeypatch.setattr(app.VOICE_PROFILE_SERVICE, "assert_eligible_for_checkpoint", lambda path: {})
    monkeypatch.setattr(app, "validate_audio_file", lambda path: None)
    monkeypatch.setattr(app, "validate_voice_model", lambda path: None)

    def write_audio(path, rate=44100, channels=2):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        audio = np.full((rate // 2, channels), 0.05, dtype=np.float32)
        sf.write(str(path), audio, rate)
        return path

    def fake_transcode(source_path, destination):
        write_audio(destination)
    
    def fake_separate(input_wav, job_dir, **kwargs):
        return write_audio(job_dir / "vocals.wav"), write_audio(job_dir / "instrumental.wav")

    def fake_convert(input_vocal, output_vocal, model_path, pitch=0):
        write_audio(output_vocal)

    monkeypatch.setattr(app, "transcode_to_wav", fake_transcode)
    monkeypatch.setattr(app, "separate_vocals", fake_separate)
    monkeypatch.setattr(app, "convert_voice", fake_convert)
    return source, model


def test_generate_runs_pipeline_and_produces_readable_wav(monkeypatch, tmp_path):
    source, model = _prepare_fake_pipeline(monkeypatch, tmp_path)

    output, status = app.generate(
        str(source), model.name, 0, 1.0, 0.85, "WAV", trust_confirmed=True, rights_confirmed=True
    )

    output_path = Path(output)
    assert output_path.is_file() and output_path.stat().st_size > 0
    audio, sample_rate = sf.read(str(output_path), dtype="float32", always_2d=True)
    assert sample_rate == 44100
    assert audio.shape == (22050, 2)
    assert "Saved:" in status


def test_generate_exports_mp3_when_requested(monkeypatch, tmp_path):
    from oneclick_cover.audio_utils import _ffmpeg_path

    if not _ffmpeg_path():
        pytest.skip("FFmpeg not available")

    source, model = _prepare_fake_pipeline(monkeypatch, tmp_path)

    output, status = app.generate(
        str(source), model.name, 0, 1.0, 0.85, "MP3", trust_confirmed=True, rights_confirmed=True
    )

    output_path = Path(output)
    assert output_path.suffix.lower() == ".mp3"
    assert output_path.is_file() and output_path.stat().st_size > 0
    assert "Saved:" in status


def test_generate_resamples_48k_rvc_output_before_mixing(monkeypatch, tmp_path):
    from oneclick_cover.audio_utils import _ffmpeg_path

    if not _ffmpeg_path():
        pytest.skip("FFmpeg not available")

    source, model = _prepare_fake_pipeline(monkeypatch, tmp_path)

    def fake_convert_48k(input_vocal, output_vocal, model_path, pitch=0):
        output_vocal = Path(output_vocal)
        output_vocal.parent.mkdir(parents=True, exist_ok=True)
        sf.write(
            str(output_vocal),
            np.full((24000, 2), 0.05, dtype=np.float32),
            48000,
        )

    monkeypatch.setattr(app, "convert_voice", fake_convert_48k)

    output, status = app.generate(
        str(source), model.name, 0, 1.0, 0.85, "WAV", trust_confirmed=True, rights_confirmed=True
    )

    audio, sample_rate = sf.read(output, dtype="float32", always_2d=True)
    assert sample_rate == 44100
    assert audio.shape == (22050, 2)
    assert "Saved:" in status

def test_generate_reports_rvc_failure_without_claiming_success(monkeypatch, tmp_path):
    import gradio as gr

    source, model = _prepare_fake_pipeline(monkeypatch, tmp_path)

    def fail_conversion(input_vocal, output_vocal, model_path, pitch=0):
        raise RuntimeError("RVC inference failed: test failure")

    monkeypatch.setattr(app, "convert_voice", fail_conversion)

    with pytest.raises(gr.Error, match="RVC inference failed: test failure"):
        app.generate(str(source), model.name, 0, 1.0, 0.85, "WAV", trust_confirmed=True, rights_confirmed=True)

    # A failed conversion must not leave a plausible finished cover behind.
    assert not list(Path(app.OUTPUT_DIR).glob("cover_*"))

def test_generate_reports_mp3_export_failure(monkeypatch, tmp_path):
    import gradio as gr
    from oneclick_cover import audio_utils

    source, model = _prepare_fake_pipeline(monkeypatch, tmp_path)

    def fail_export(source_path, destination):
        raise RuntimeError("MP3 export failed: test failure")

    monkeypatch.setattr(audio_utils, "export_mp3", fail_export)

    with pytest.raises(gr.Error, match="MP3 export failed: test failure"):
        app.generate(str(source), model.name, 0, 1.0, 0.85, "MP3", trust_confirmed=True, rights_confirmed=True)

    assert not list(Path(app.OUTPUT_DIR).glob("cover_*"))

def test_generate_reports_demucs_failure_without_claiming_success(monkeypatch, tmp_path):
    import gradio as gr

    source, model = _prepare_fake_pipeline(monkeypatch, tmp_path)

    def fail_separation(input_wav, job_dir, **kwargs):
        raise RuntimeError("Demucs separation failed: test failure")

    monkeypatch.setattr(app, "separate_vocals", fail_separation)

    with pytest.raises(gr.Error, match="Demucs separation failed: test failure"):
        app.generate(str(source), model.name, 0, 1.0, 0.85, "WAV", trust_confirmed=True, rights_confirmed=True)

    assert not list(Path(app.OUTPUT_DIR).glob("cover_*/cover.wav"))




def test_generate_requires_explicit_source_and_voice_rights_confirmation(monkeypatch, tmp_path):
    import gradio as gr

    source, model = _prepare_fake_pipeline(monkeypatch, tmp_path)

    def unexpected_conversion(*args, **kwargs):
        raise AssertionError("Pipeline must not run before rights confirmation")

    monkeypatch.setattr(app, "convert_voice", unexpected_conversion)
    with pytest.raises(gr.Error, match="Rights confirmation required"):
        app.generate(
            str(source), model.name, 0, 1.0, 0.85, "WAV",
            trust_confirmed=True,
            rights_confirmed=False,
        )
    assert not list(Path(app.OUTPUT_DIR).glob("cover_*"))

def test_generate_requires_explicit_model_trust_before_running_pipeline(monkeypatch, tmp_path):
    import gradio as gr

    source, model = _prepare_fake_pipeline(monkeypatch, tmp_path)

    def unexpected_conversion(*args, **kwargs):
        raise AssertionError("Conversion must not run before trust acknowledgement")

    monkeypatch.setattr(app, "convert_voice", unexpected_conversion)

    with pytest.raises(gr.Error, match="Trust acknowledgement required"):
        app.generate(
            str(source), model.name, 0, 1.0, 0.85, "WAV",
            trust_confirmed=False, rights_confirmed=True,
        )

    assert not list(Path(app.OUTPUT_DIR).glob("cover_*"))



def test_generate_rechecks_profile_before_conversion(monkeypatch, tmp_path):
    import gradio as gr
    from oneclick_cover.voice_profiles import VoiceProfileNotEligibleError

    source, model = _prepare_fake_pipeline(monkeypatch, tmp_path)

    def revoked_profile(path):
        raise VoiceProfileNotEligibleError("consent is revoked")

    def unexpected_conversion(*args, **kwargs):
        raise AssertionError("RVC conversion must not run after consent revocation")

    monkeypatch.setattr(app.VOICE_PROFILE_SERVICE, "assert_eligible_for_checkpoint", revoked_profile)
    monkeypatch.setattr(app, "convert_voice", unexpected_conversion)

    with pytest.raises(gr.Error, match="consent is revoked"):
        app.generate(
            str(source), model.name, 0, 1.0, 0.85, "WAV",
            trust_confirmed=True, rights_confirmed=True,
        )


def test_generate_rechecks_profile_at_conversion_and_export_boundaries(monkeypatch, tmp_path):
    source, model = _prepare_fake_pipeline(monkeypatch, tmp_path)
    checks = []

    def record_authorization(path):
        checks.append(Path(path))
        return {}

    monkeypatch.setattr(app.VOICE_PROFILE_SERVICE, "assert_eligible_for_checkpoint", record_authorization)
    output, status = app.generate(
        str(source), model.name, 0, 1.0, 0.85, "WAV",
        trust_confirmed=True, rights_confirmed=True,
    )

    assert Path(output).is_file()
    assert "Saved:" in status
    assert len(checks) >= 4
