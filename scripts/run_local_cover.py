"""Run a complete local Demucs -> RVC -> mix cover using user-supplied files.

The command never downloads a song or voice checkpoint. RVC checkpoints are
pickle-backed and can execute code when loaded: use only a publisher and file
you personally trust, and pass --trust-model only after that review.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Callable

from oneclick_cover.audio_utils import probe_audio
from oneclick_cover.pipeline import run_cover_pipeline
from oneclick_cover.settings import OUTPUT_DIR
from oneclick_cover.validation import validate_audio_file, validate_voice_model
from oneclick_cover.verify_output import verify_cover_audio


def run_local_cover(
    song_path: Path,
    model_path: Path,
    output_dir: Path,
    *,
    rights_confirmed: bool,
    model_trust_confirmed: bool,
    output_format: str = "WAV",
    pitch: int = 0,
    vocal_gain: float = 1.0,
    instrumental_gain: float = 0.85,
    demucs_device: str = "cpu",
    demucs_segment: float = 5.0,
    pipeline: Callable[..., Path] | None = None,
) -> tuple[Path, dict[str, object]]:
    """Run and verify one real local cover; fail before processing without consent."""
    if not rights_confirmed:
        raise ValueError("Confirm that you own or have permission to use the source song and target voice.")
    if not model_trust_confirmed:
        raise ValueError(
            "Model trust acknowledgement is required. RVC may deserialize pickle payloads; "
            "this command does not sandbox checkpoints."
        )

    song = Path(song_path).expanduser().resolve()
    model = Path(model_path).expanduser().resolve()
    destination = Path(output_dir).expanduser().resolve()
    validate_audio_file(song)
    validate_voice_model(model)
    destination.mkdir(parents=True, exist_ok=True)

    normalized_format = str(output_format).upper()
    if normalized_format not in {"WAV", "MP3"}:
        raise ValueError("Output format must be WAV or MP3.")
    if not -24 <= int(pitch) <= 24:
        raise ValueError("Pitch shift must be between -24 and +24 semitones.")
    if not 0.0 <= float(vocal_gain) <= 2.0:
        raise ValueError("Vocal gain must be between 0 and 2.")
    if not 0.0 <= float(instrumental_gain) <= 2.0:
        raise ValueError("Instrumental gain must be between 0 and 2.")
    if not 1.0 <= float(demucs_segment) <= 7.8:
        raise ValueError("Demucs segment must be between 1.0 and 7.8 seconds.")

    source_info = probe_audio(song)
    expected_duration = float(source_info["duration"] or 0.0)
    execute = pipeline or run_cover_pipeline

    output = Path(
        execute(
            song,
            model,
            int(pitch),
            float(vocal_gain),
            float(instrumental_gain),
            normalized_format,
            destination,
            demucs_device=demucs_device,
            demucs_segment=float(demucs_segment),
            progress=lambda fraction, message: print(
                f"[{max(0.0, min(1.0, float(fraction))):5.1%}] {message}",
                flush=True,
            ),
        )
    ).resolve()
    if output.parent == destination or destination not in output.parents:
        raise RuntimeError("Pipeline output escaped the selected output directory.")
    if output.suffix.lower() != (".wav" if normalized_format == "WAV" else ".mp3"):
        raise RuntimeError("Pipeline returned an output with an unexpected file extension.")

    verification = verify_cover_audio(output, expected_duration=expected_duration)
    report: dict[str, object] = {
        "result": "passed",
        "workflow": "demucs-rvc-mix",
        "output_format": normalized_format,
        "input_duration_seconds": round(expected_duration, 3) if expected_duration else None,
        "output": str(output),
        "verification": verification,
        "limitations": [
            "Audio sanity checks do not establish voice similarity or naturalness.",
            "Listen to the complete output before treating the conversion as successful.",
            "Performance preservation depends on the selected RVC checkpoint and settings.",
        ],
    }
    return output, report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--song", required=True, type=Path, help="Local MP3, WAV, or FLAC source song.")
    parser.add_argument("--model", required=True, type=Path, help="Local authorized RVC inference .pth checkpoint.")
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    parser.add_argument("--format", choices=("WAV", "MP3"), default="WAV")
    parser.add_argument("--pitch", type=int, default=0, help="Pitch shift in semitones (-24 to +24).")
    parser.add_argument("--vocal-gain", type=float, default=1.0)
    parser.add_argument("--instrumental-gain", type=float, default=0.85)
    parser.add_argument("--demucs-device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--demucs-segment", type=float, default=5.0)
    parser.add_argument(
        "--confirm-rights",
        action="store_true",
        help="Confirm permission to use both the source audio and target voice.",
    )
    parser.add_argument(
        "--trust-model",
        action="store_true",
        help="Confirm that you personally trust the .pth publisher and checkpoint.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        output, report = run_local_cover(
            args.song,
            args.model,
            args.output_dir,
            rights_confirmed=args.confirm_rights,
            model_trust_confirmed=args.trust_model,
            output_format=args.format,
            pitch=args.pitch,
            vocal_gain=args.vocal_gain,
            instrumental_gain=args.instrumental_gain,
            demucs_device=args.demucs_device,
            demucs_segment=args.demucs_segment,
        )
    except Exception as exc:
        print(f"FAILED: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(report, indent=2, sort_keys=True))
    print(f"Cover created: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
