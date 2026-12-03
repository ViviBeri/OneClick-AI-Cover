# First real local cover

This guide explains what is required to produce an actual audio file with the current application. It does not claim that a model checkpoint is included in the repository.

## Required inputs

- A source song in MP3, WAV, or FLAC format that you own or have permission to process.
- An inference-ready RVC `.pth` checkpoint for a target voice you own or are explicitly authorized to use.
- The Windows runtime installed by `install.bat`. Installation downloads the pinned RVC inference code and its HuBERT/RMVPE assets; it does not download or create a target voice checkpoint.

**A short voice recording is not an RVC checkpoint.** Standard RVC inference cannot turn a short reference recording into a voice model. The experimental training tab is a separate workflow and still requires a suitable dataset, training time, and checkpoint validation.

## Run from the Windows application

1. Download or update the repository and extract it to a writable folder.
2. Run `install.bat` and wait for the installer to finish successfully. The managed installation uses several GB of disk space.
3. Run `run.bat`.
4. Open **Import Voice Model** and select your authorized inference-ready `.pth` file. Review the publisher and checkpoint before accepting the trust warning. A `.pth` file may contain pickle payloads; the trust checkbox is not a sandbox.
5. Open **Generate Cover**.
6. Select the source song and imported voice model.
7. Keep pitch shift at `0` for the first test, select WAV output, and keep the default vocal/instrumental gains.
8. Confirm that you have rights to the song and target voice, and acknowledge that you personally trust the checkpoint.
9. Click **Generate cover** and wait for Demucs separation, RVC conversion, sample-rate matching, mixing, and output validation to finish.
10. Play the resulting WAV file. The application reports the saved output path; generated files are stored under `outputs/`.

If generation fails, keep the complete error text and the log at `logs/oneclick-cover.log`. Do not share private songs, voice recordings, or model files in a public issue.

## Direct local runner (advanced)

The repository also provides `scripts/run_local_cover.py`, which calls the same production pipeline without downloading a song or model. Run it from the repository root in the installed application environment:

```powershell
.\.venv\Scripts\python.exe scripts\run_local_cover.py --song "C:\Audio\source.wav" --model "C:\Voices\authorized-model.pth" --confirm-rights --trust-model
```

Optional settings include `--format MP3`, `--pitch 2`, `--demucs-device cpu`, and `--output-dir "C:\Audio\Covers"`. The default output format is WAV and the default separator is Demucs.

The command verifies that the final audio can be decoded, contains finite samples, is not effectively silent, and has a plausible duration when the input duration can be read. These checks do not prove that the target voice sounds like the intended person or that the original performance is perfectly preserved. Listen to the complete output.

## What is not included yet

- No target voice checkpoint is bundled with the repository.
- A short-reference/few-shot conversion backend is not yet integrated.
- The RVC checkpoint must be supplied and reviewed by the user.
- One successful real conversion on a supported Windows machine, with a sanitized report and listening review, is still required before the project can claim a verified working model.
