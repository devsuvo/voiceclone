# Voice Clone

Local voice cloning app: clone a voice from a 10-20 second clip and make it speak any
text (English, 22 other languages and Bangla), fully on your own computer.
Runs on **Windows 10/11** and **macOS (Apple Silicon M1-M4)** from the same code.

## Quick start

### macOS

```bash
git clone https://github.com/devsuvo/voiceclone.git
open voiceclone
```

In the Finder window, double-click **Voice Clone** (the app with the blue icon).
Tip: drag it to the Dock to keep the icon there (keep the `voiceclone` folder where it is).

- **First run** (20-40 min, needs internet): a Terminal window installs Homebrew, Python 3.11,
  ffmpeg, the Python packages and the voice model (about 3 GB). Your Mac password may be asked
  for Homebrew. It asks once whether to download the Bangla model (3.3 GB).
- **Every later run:** it pulls the latest version from GitHub, then opens
  http://127.0.0.1:8070 in the browser.
- Keep the Terminal window open while you use the app; close it to stop the app.
- If macOS says the app "cannot be opened", right-click it and choose **Open** once
  (this happens only if you downloaded a ZIP instead of using `git clone`).
- Optional, faster on a Mac: set `"device": "mps"` in `config.json` (Apple GPU). If generation
  then fails, set it back to `"auto"`.

#### One command (with Bangla)

Paste this into Terminal. It clones (or reuses) `~/voiceclone`, installs everything including
the Bangla model, and starts the app:

```bash
cd ~ && { [ -d voiceclone ] || git clone https://github.com/devsuvo/voiceclone.git; } && open voiceclone && ./voiceclone/"Start Voice Clone.command" --bangla
```

#### Bring your voices from Windows (voice packs)

Voices are private and are not in git. On Windows: `.venv\Scripts\python.exe scripts\export_voice.py --name Eva`
(writes `Eva.voicepack.zip` to the Desktop). Copy that zip to the Mac's **Downloads** folder
(AirDrop, Google Drive, USB). The next start of the app adds the voice by itself.

### Windows

```powershell
git clone https://github.com/devsuvo/voiceclone.git
```

Double-click **run_app.bat** in the folder. The first run calls `setup_windows.bat`, which
installs Python 3.11 and ffmpeg (winget), the packages and the model, and puts a
**Voice Clone** icon on the Desktop and in the Start menu. After that, use the icon.

### বাংলায় সংক্ষেপে

- **Mac:** `git clone` করে ফোল্ডারে **Voice Clone** অ্যাপে ডাবল-ক্লিক। প্রথমবার সব কিছু নিজে ইনস্টল হবে (সময় লাগবে), পরে প্রতিবার ক্লিক করলেই আপডেট নিয়ে অ্যাপ খুলবে। Terminal উইন্ডো খোলা রাখুন।
- **Windows:** `run_app.bat` এ ডাবল-ক্লিক, তারপর থেকে Desktop এর **Voice Clone** আইকন।
- ভয়েস, আউটপুট আর মডেল GitHub এ যায় না (প্রাইভেট); প্রতিটি কম্পিউটারে আলাদা থাকে।

## ⚠️ Safety and consent

- **Clone only your own voice, or a voice whose owner has given you clear permission.**
- Never use a cloned voice to deceive, impersonate, scam or harass anyone.
- Every output keeps the engine's built-in **audio watermark** (Chatterbox / Resemble
  Perth). The watermark is ON and must stay ON.
- The smoke test asks you to confirm consent before it runs.

## Requirements

- Windows 10/11 or macOS 11+ on Apple Silicon, **Python 3.11**, **ffmpeg** on PATH
  (the launchers install both when missing)
- ~10 GB free disk (packages + models; models download into `models/` on first run)
- NVIDIA GPU optional on Windows: CUDA is used automatically if present, otherwise CPU

## Manual setup (Windows, what setup_windows.bat does)

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
# CPU build (this PC). For an NVIDIA GPU use --index-url https://download.pytorch.org/whl/cu124
.\.venv\Scripts\python.exe -m pip install torch==2.6.0 torchaudio==2.6.0 --index-url https://download.pytorch.org/whl/cpu
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Smoke test

```powershell
# with your own reference clip (5-20 s, mp3/m4a/wav/ogg)
.\.venv\Scripts\python.exe scripts\smoke_test.py --ref data\voices\me.m4a --text "Hello, this is my cloned voice." --lang en

# no sample yet? omit --ref and it records 10 s from your microphone
.\.venv\Scripts\python.exe scripts\smoke_test.py --text "Hello, this is my cloned voice."
```

Options: `--lang` (default `en`), `--out` (file name/path; default
`data/outputs/<timestamp>_chatterbox_<lang>.wav`), `--engine`, `--device cpu|cuda`,
`--yes` (confirm consent without the prompt).

Tips for a good reference: one speaker, quiet room, no music, 10-20 s of natural speech.

## Run the app

```powershell
.\run_app.bat
```

Builds the UI on the first run (needs Node.js LTS), starts the server and opens
**http://127.0.0.1:8070** in your browser.

Pages: **Studio** (pick a voice, type text, generate), **Voices** (add by upload or
microphone, edit, replace, delete), **History** (play, download, reuse text) and
**Settings** (system status, outputs folder, display toggles).

### UI development

```powershell
.\run_backend.bat                 # terminal 1: API on port 8070
cd frontend; npm install; npm run dev   # terminal 2: UI on http://localhost:5173 (hot reload, /api is proxied)
npm run build                      # writes frontend/dist, which FastAPI serves
node scripts/screenshots.mjs       # headless Chrome screenshots at 390 / 768 / 1024 / 1440
```

## Run the backend only

```powershell
.\run_backend.bat            # or: .\.venv\Scripts\python.exe -m app.main
```

Opens the API at **http://127.0.0.1:8070** (interactive docs: `/docs`). The model
loads in the background; the API answers while it loads (`model_state` in `/api/health`).

Settings live in `config.json`:

| Key | Default | Meaning |
|---|---|---|
| `host` / `port` | `127.0.0.1` / `8070` | where the server listens |
| `data_dir` | `data` | voices, outputs, trash and the database |
| `default_engine` | `chatterbox` | engine used for generation |
| `allow_lan` | `false` | `true` listens on all network interfaces |
| `max_text_chars` | `500` | longest text for one generation |
| `device` | `auto` | `auto` (NVIDIA GPU if present, else CPU), `cpu`, `cuda`, `mps` (Apple GPU) |

## API

| Method | Path | What it does |
|---|---|---|
| GET | `/api/health` | app version, device (cuda/cpu, GPU name, VRAM), engine, model state |
| GET | `/api/engines` | engines, supported languages and setting ranges (for UI sliders) |
| POST | `/api/voices` | multipart upload: `file`, `name`, `language`, `description`, `consent_confirmed` (must be true), `consent_note`. Returns duration + warnings |
| GET | `/api/voices?q=` | list / search voices |
| GET | `/api/voices/{id}` | one voice |
| PATCH | `/api/voices/{id}` | rename / edit; send `file` + `consent_confirmed=true` to replace the clip |
| DELETE | `/api/voices/{id}` | move the voice to `data/trash/` |
| GET | `/api/voices/{id}/audio` | stream the cleaned reference clip |
| POST | `/api/generate` | JSON `{voice_id, text, language, settings}`; returns `job_id` at once |
| GET | `/api/jobs/{id}` | status (queued / running / done / failed), queue position, gen time, error |
| GET | `/api/generations?page=&page_size=&voice_id=&q=` | history, newest first |
| GET | `/api/generations/{id}` | one generation |
| GET | `/api/generations/{id}/audio?download=true` | stream / download the WAV |
| DELETE | `/api/generations/{id}` | move the output to `data/trash/` |
| POST | `/api/system/open-folder` | open the `outputs`, `data` or `logs` folder in Explorer |

Chatterbox settings: `exaggeration` 0.25-2.0 (0.5), `cfg_weight` 0-1 (0.5),
`temperature` 0.05-2.0 (0.8), `seed` (optional). One worker runs jobs one at a time.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```

Uses a FakeEngine and a temp data folder: no GPU, no model download, your data is untouched.

## Project layout

```
app/
  core/config.py         paths, model cache -> models/, device pick, consent text
  core/audio_utils.py    clean reference: mono WAV, trim silence, normalise, length warnings, mic record
  engines/base.py        VoiceEngine abstract class
  engines/chatterbox_engine.py
  engines/__init__.py    registry + get_engine(name)
  main.py                FastAPI app (entry point)
  db.py                  SQLite models: voices, generations
  api/                   voices.py, generations.py, system.py
  services/jobs.py       single background worker queue
  services/storage.py    output names, trash
config.json              host, port, data_dir, default_engine, allow_lan, max_text_chars
data/voices/<id>/        reference.wav + original upload (private, git-ignored)
data/outputs/            generated WAVs (git-ignored)
data/trash/              deleted voices / outputs (nothing is hard-deleted)
data/voiceclone.db       SQLite database
logs/app.log             rotating log
models/                  Hugging Face cache (git-ignored)
scripts/smoke_test.py
tests/                   pytest + FakeEngine
frontend/                React UI (src/, scripts/, dist/ after build)
run_app.bat              Windows: setup on first run, start + open browser
setup_windows.bat        Windows: Python, ffmpeg, packages, models, Desktop shortcut
run_backend.bat          API only
Start Voice Clone.command  macOS: setup on first run, git pull, start + open browser
Voice Clone.app/         macOS app icon that opens the .command in Terminal
scripts/download_models.py  download Chatterbox (+ --bangla) into models/
scripts/make_icons.py    draw assets/icon.* and the Mac AppIcon.icns
assets/                  app icon (png, ico)
```

## Adding another engine

1. Create `app/engines/<name>_engine.py` with a `VoiceEngine` subclass
   (`load()`, `clone()`, `supported_languages()`, `is_loaded`).
2. Add it to `_REGISTRY` in `app/engines/__init__.py`.

Nothing else changes. Planned: XTTS-v2, F5-TTS.

## Engines

| Engine | Licence | Languages | Watermark |
|---|---|---|---|
| Chatterbox Multilingual (Resemble AI) | MIT | 23 (no Bangla) | Yes (Perth) |
| BanglaBox (Bangla Chatterbox, `Banglabox/chatterbox-bangla-tts`) | MIT | Bangla | Yes (Perth) |

## Bangla

- Pick **Bangla** as the language in Studio (Bangla text selects it automatically). The app then uses the BanglaBox engine.
- The model files must be in `models/banglabox` (about 3.3 GB): `python scripts/download_models.py --bangla-only` (the launchers offer this on the first run).
- Type in Bangla script. Numbers, ৳, % and common abbreviations are expanded to words. Tags such as `[confident]` are removed.
- Only one engine is in memory at a time; switching between English and Bangla reloads a model (a few minutes on CPU).
- Text over 500 characters is generated in parts and joined. On a CPU-only PC expect about 38 s of work per 1 s of audio.
