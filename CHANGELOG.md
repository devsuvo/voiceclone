# Changelog

All notable changes to Voice Clone. Versions follow SemVer.

## [0.4.3] - 2026-12-30

### Changed
- **Closer clone from long recordings.** The model copies the voice colour from the first 10 seconds of the reference and the speaking style from the first 6. For a recording over 30 seconds the app now checks (in the first 5 minutes) whether the start sounds like the speaker's normal voice. If it clearly does not, the most typical stretches are used instead, the best one first and with long pauses shortened. A good start is kept as before. Measured with the BanglaBox model on a voice with an untypical start, two sentences: likeness 0.886 -> 0.944 (real clips of the speaker: 0.938) and pitch 229 -> 211 Hz (the speaker's own: 207 Hz). A second voice with a typical start gained nothing from a different part, so its start is kept.
- Saving a recording of several minutes takes about half a minute longer.
- 3 tests for choosing the reference.

### Tested, not changed
- Other CFG, temperature and exaggeration values, and correcting pitch or tone after generation, did not bring the clone closer.

## [0.4.2] - 2026-12-30

### Added
- **Bangla recording script.** The Record tab of "Add voice" / "Replace clip" now has an English / Bangla switch above the text to read. Picking Bangla as a voice language shows the Bangla script by itself, and choosing a script also ticks that language on the voice.

## [0.4.1] - 2026-12-22

### Added
- **Voice packs:** move a saved voice to another computer (Windows -> Mac). `python scripts/export_voice.py --name Eva` writes `Eva.voicepack.zip` (cleaned reference clip + languages + consent record) to the Desktop. On the other computer the app imports every pack in `voice_import/` on start (the Mac launcher also picks packs up from `~/Downloads` and `~/Desktop`), keeps the consent record, adds an "imported" consent entry and skips a voice that already exists. A pack without consent is refused. Voices stay out of git (the GitHub repo is public).
- Mac launcher option `--bangla`: downloads the Bangla model without asking, so the whole Mac install can be one pasted command.
- 2 tests for voice packs.

## [0.4.0] - 2026-12-22

Includes the 0.3.4 changes below (made at the same time).

### Added
- **macOS version (Apple Silicon M1-M4).** After `git clone`, double-click **Voice Clone.app** (or `Start Voice Clone.command`). The first run installs Homebrew, Python 3.11 and ffmpeg if missing, the Python packages and the voice model (asks before the 3.3 GB Bangla model); later runs check GitHub for updates (`git pull`), reinstall packages only when `requirements.txt` changed, start the app and open the browser.
- **Windows one-click setup:** `setup_windows.bat` (Python 3.11 and ffmpeg through winget, `.venv`, CPU or NVIDIA PyTorch, models, Desktop + Start-menu shortcut "Voice Clone" with the app icon). `run_app.bat` runs it by itself on the first start or when `requirements.txt` changed.
- `scripts/download_models.py`: downloads the Chatterbox model and, with `--bangla`, the BanglaBox model into `models/` (models are not stored in git).
- App icon (`assets/icon.png`, `assets/icon.ico`, `Voice Clone.app/Contents/Resources/AppIcon.icns`), drawn by `scripts/make_icons.py`.
- `device` in `config.json`: `auto` (default: NVIDIA GPU if present, else CPU), `cpu`, `cuda`, or `mps` (Apple Silicon GPU, optional speed-up on a Mac; falls back to CPU when not available).
- 5 tests for the device choice (65 in total).

### Changed
- The built UI (`frontend/dist`) is now in git, so a Mac or a new PC does not need Node.js.
- ffmpeg error messages show the install command for Windows and Mac.
- `.gitattributes` keeps Mac scripts in LF and Windows batch files in CRLF.

### Notes
- The Mac version has not been run on a real Mac yet (built and checked on Windows). Intel Macs are not supported: PyTorch 2.6 only ships Apple Silicon builds for macOS.

## [0.3.4] - 2026-12-22

### Changed
- Faster long text: the reference clip is analysed once per voice, not again for every part.
- Cancel now stops in the middle of a part (it used to wait until the current part was finished).

## [0.3.3] - 2026-12-22

### Added
- Bangla voice cloning: new engine **BanglaBox** (`app/engines/banglabox_engine.py`, model in `models/banglabox`, MIT). Watermark stays on; the engine refuses to run without it.
- Studio: Bangla in the Language list, engine picked automatically from the language, and Bangla text switches the language to Bangla by itself. A warning shows when text and language do not match.
- Studio: long text (over 500 characters, up to 20,000) is generated in parts and joined, with "Generating part 3 / 12" progress and a Cancel button.
- Stage tags such as `[confident]` are removed before the Bangla engine speaks.
- The app starts with the engine that was used last (`data/last_engine.txt`), so Bangla users do not wait for a second model load.

### Fixed
- Sentences were cut off (Bangla and English): Chatterbox ended a clip as soon as the same speech token came twice in a row. A clip is now ended only after 20 identical tokens (`relax_repetition_stop` in `app/engines/base.py`).
- Bangla is generated about one sentence at a time (`chunk_chars = 70`), and a clip that is too short for its text is generated once more (the longer take is kept).

### Notes
- CPU only on this PC: 1 s of Bangla audio takes roughly 15-40 s of work, more when other heavy programs are running.

## [0.3.2] - 2026-12-22

### Added
- A voice can have several languages (for example English + Bangla). The Add / Edit voice dialogs use language chips instead of one dropdown; Bangla can be picked even before its engine is installed. Studio starts with the first language of the voice that an installed engine can speak.

### Fixed
- A very long upload (for example a 55 minute recording) was stored whole as the reference clip, which made saving slow and the file huge. Now only the start of the file is decoded and the first 30 s of speech is kept, with a clear note. Upload limit raised to 200 MB.

## [0.3.1] - 2026-12-22

Backend groundwork for Step 4. API and tests only: the UI for these features is NOT built yet,
and the Bangla engine is not registered yet (its engine file is waiting for approval).

### Added
- Long text: `long_mode` on `POST /api/generate` (safety cap `long_text_max_chars`, default 20,000). Text is split into sentence-aware chunks, generated one by one with ONE seed, and joined with a short crossfade plus a pause (`sentence_pause_ms`, default 250). Job status reports `chunks_done` / `chunks_total`.
- Real cancel: `POST /api/jobs/{id}/cancel` (at once while waiting, after the current chunk while running). New status `cancelled`.
- Engine manager: only one engine in memory at a time; switching unloads the old one. `/api/health` reports `switching`. `engine` field on generate, picked from the language when omitted.
- Export: `POST /api/generations/{id}/export` (WAV / MP3 192 kbps / OGG, sample rate, -16 LUFS normalise, silence trim) returns the file size before download; `GET /api/export/options`.
- Batch mode API: `POST /api/batches` with a `.txt` (one line = one clip) or `.srt`; `.srt` builds one full-length track aligned to the timestamps (padded silence; clips too long for their slot are sped up, max 1.15x, and flagged), plus separate clips, all in one zip.
- Presets (`/api/presets`), favourite voices (listed first) and a default preset per voice.
- Consent log per voice (who / when / note) for create, clip replace and note changes.
- "AI-generated (Voice Clone app)" metadata tag written into every output and export.
- Bangla text normalisation (`app/core/text_bn.py`): Bangla / English digits to Bangla words, taka, percent, phone numbers, common abbreviations, split on । ? !; mixed Bangla + English never crashes.
- Database migration that adds new columns to an existing `voiceclone.db`.
- 40 new tests (53 in total): chunking, Bangla normalisation, SRT parsing / alignment, export formats, long mode, cancel, presets, favourites, consent log, batch.

### Changed
- Job errors shown to the user are short and friendly; stack traces go to `logs/app.log`.
- On shutdown the worker is stopped and the model is unloaded.

## [0.3.0] - 2026-12-22

### Added
- User interface (Step 3 of 5): Vite + React + TypeScript in `frontend/`, built to `frontend/dist` and served by FastAPI at `http://127.0.0.1:8070`. TanStack Query, React Router, lucide-react icons, wavesurfer.js players.
- Studio: voice picker with play buttons, text box with live character counter, language dropdown, collapsed "Advanced" panel built from `/api/engines` (sliders + seed, "Reset to default"), Generate with Ctrl+Enter, queue / running progress, result card with waveform player, Download WAV and "Generate again".
- Voices: card grid with play / edit / replace clip / delete (confirm dialog, moves to trash). "Add voice" dialog with Upload (drag and drop) and Record (MediaRecorder, live level meter, timer, auto-stop at 20 s, sample paragraph, playback and re-record). Required consent checkbox; Save stays disabled until ticked. Backend warnings shown after saving.
- History: newest first, search, voice filter, pagination, inline player, download, delete, "Use this text again".
- Settings: device, engine, model state, version, data folder, "Open outputs folder", and display toggles saved in localStorage (recording animation, waveform players, motion).
- Model-loading banner, Generate disabled until the model is ready, toasts, empty states, skeleton loaders.
- Left sidebar on desktop, icon rail on tablets, bottom tab bar on phones. Flat colours only (blue #0915AA accent, red only for delete / recording / errors).
- `run_app.bat` (builds the UI if `dist` is missing, starts the app, opens the browser).
- `frontend/scripts/screenshots.mjs` (every page at 390 / 768 / 1024 / 1440 with an overflow check) and `frontend/scripts/ui_flow.mjs` (real add voice -> generate -> play -> history flow) using headless Chrome.

### Changed (backend)
- New endpoint `POST /api/system/open-folder` (`outputs` | `data` | `logs` only) for the "Open outputs folder" button.
- Generation time no longer counts waiting for the model to load.

## [0.2.0] - 2026-12-22

### Added
- FastAPI backend (Step 2 of 5): `app/main.py`, default `http://127.0.0.1:8070`, interactive docs at `/docs`. Serves `frontend/dist` at `/` when it exists.
- `config.json` (host, port, data_dir, default_engine, allow_lan, max_text_chars) read by `app/core/config.py`; CORS for the Vite dev server; rotating log `logs/app.log`.
- SQLite database `data/voiceclone.db` (SQLModel): `voices` and `generations` tables.
- Voice library API: upload with required consent, clean + store at `data/voices/<id>/reference.wav`, list/search, get, edit / replace clip, stream audio, delete to `data/trash/`.
- Generation API: `POST /api/generate` returns a job id at once; ONE background worker runs jobs one at a time; job status with queue position; paginated history with filters; audio stream / download; delete to trash.
- System API: `/api/health` (version, device, engine, model state) and `/api/engines` (languages + setting ranges for UI sliders). Model loads in the background at startup.
- Engine settings validation with clear English errors (exaggeration 0.25-2.0, cfg_weight 0-1, temperature 0.05-2.0, optional seed), `max_text_chars` limit.
- "Too quiet" warning for reference clips, next to too short / too long.
- `tests/` with a FakeEngine (12 pytest tests, no GPU or model needed), `run_backend.bat`.

### Changed
- `VoiceEngine`: lazy device detection, thread-safe `ensure_loaded()` with a `state` (idle / loading / ready / error), `setting_specs()` + `validate_settings()`, `describe()`.
- Chatterbox engine: optional `seed` setting.

## [0.1.0] - 2026-12-22

### Added
- Project foundation (Step 1 of 5): Python 3.11 `.venv`, CPU PyTorch build (no NVIDIA GPU on this PC; CUDA is picked automatically when one exists).
- Pluggable engine layer: `app/engines/base.py` (`VoiceEngine`), registry with `get_engine()` / `register_engine()` in `app/engines/__init__.py`.
- Chatterbox TTS engine (Resemble AI, MIT) - multilingual model, zero-shot cloning, built-in Perth watermark always ON. Model loads lazily once and is reused.
- `app/core/config.py` - paths, model cache redirected to `models/`, auto device pick, consent notice.
- `app/core/audio_utils.py` - any format to mono WAV at engine sample rate, silence trim, loudness normalise, length warnings (<5 s / >30 s), microphone recording.
- `scripts/smoke_test.py` - CLI clone test with consent prompt, timings and output path; records 10 s from the mic when no `--ref` is given.
- README with safety rules, pinned `requirements.txt`, `.gitignore`.
