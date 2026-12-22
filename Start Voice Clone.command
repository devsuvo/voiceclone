#!/bin/bash
# Voice Clone for macOS (Apple Silicon).
# Double-click this file, or the "Voice Clone" app next to it.
# First run: installs Homebrew / Python 3.11 / ffmpeg if missing, the Python packages
# and the AI model (takes a while). Later runs: checks for updates and starts the app.
# Keep this Terminal window open while you use the app; close it (or press Ctrl+C) to stop.
#
# Option: --bangla  download the Bangla model without asking (for a one-command install).
# Voices from another computer: put <Name>.voicepack.zip in ~/Downloads or voice_import/.

cd "$(dirname "$0")" || exit 1
ROOT="$(pwd)"
WANT_BANGLA=0
for arg in "$@"; do [ "$arg" = "--bangla" ] && WANT_BANGLA=1; done

say()  { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m%s\033[0m\n' "$*"; }
fail() {
    printf '\n\033[1;31mERROR: %s\033[0m\n' "$*"
    echo "Press Enter to close this window."
    read -r _
    exit 1
}

printf '\033]0;Voice Clone\007'
echo "Voice Clone $(cat VERSION 2>/dev/null) - macOS"
echo "Folder: $ROOT"

[ "$(uname -s)" = "Darwin" ] || fail "This launcher is for macOS. On Windows use run_app.bat."
if [ "$(uname -m)" != "arm64" ]; then
    fail "This Mac has an Intel processor. PyTorch 2.6 (used by the voice model) only supports Apple Silicon Macs (M1 / M2 / M3 / M4)."
fi

PORT="$(sed -n 's/.*"port"[^0-9]*\([0-9][0-9]*\).*/\1/p' config.json 2>/dev/null | head -n 1)"
PORT="${PORT:-8070}"
URL="http://127.0.0.1:$PORT"

# Already running (for example from another window)? Just open the browser.
if curl -fs "$URL/api/health" >/dev/null 2>&1; then
    say "Voice Clone is already running. Opening $URL"
    open "$URL"
    sleep 2
    exit 0
fi

# --- Homebrew on PATH (Apple Silicon and older locations) ---------------------
load_brew() {
    for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do
        if [ -x "$b" ]; then eval "$("$b" shellenv)"; return 0; fi
    done
    return 1
}
need_brew() {
    command -v brew >/dev/null 2>&1 && return 0
    load_brew && return 0
    say "Installing Homebrew (the Mac package installer). Your Mac login password will be asked."
    /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" \
        || fail "Homebrew could not be installed. See https://brew.sh and run this again."
    load_brew || fail "Homebrew was installed but not found. Close this window and double-click again."
}
load_brew >/dev/null 2>&1

# --- Updates (git pull) --------------------------------------------------------
if [ -d .git ] && command -v git >/dev/null 2>&1; then
    say "Checking for updates..."
    if git pull --ff-only --quiet 2>/dev/null; then
        echo "Up to date: version $(cat VERSION 2>/dev/null)"
    else
        warn "Could not update (offline, or files were changed on this Mac). Starting the current version."
    fi
fi

# --- ffmpeg ----------------------------------------------------------------------
if ! command -v ffmpeg >/dev/null 2>&1; then
    need_brew
    say "Installing ffmpeg (audio converter)..."
    brew install ffmpeg || fail "ffmpeg could not be installed (brew install ffmpeg)."
fi

# --- Python 3.11 + virtual environment -----------------------------------------
find_python() {
    for c in python3.11 /opt/homebrew/bin/python3.11 /usr/local/bin/python3.11 \
             /Library/Frameworks/Python.framework/Versions/3.11/bin/python3.11; do
        if command -v "$c" >/dev/null 2>&1; then command -v "$c"; return 0; fi
    done
    return 1
}
if [ ! -x .venv/bin/python ]; then
    PY="$(find_python)"
    if [ -z "$PY" ]; then
        need_brew
        say "Installing Python 3.11..."
        brew install python@3.11 || fail "Python 3.11 could not be installed (brew install python@3.11)."
        PY="$(find_python)" || fail "Python 3.11 not found after installing it."
    fi
    say "Creating the Python environment (.venv)..."
    "$PY" -m venv .venv || fail "Could not create .venv"
fi

# Install packages on the first run, and again whenever requirements.txt changes (after an update).
if ! cmp -s requirements.txt .venv/requirements.installed; then
    say "Installing Python packages. First time: about 5-15 minutes, depending on the internet..."
    .venv/bin/python -m pip install --upgrade pip || fail "pip upgrade failed (check the internet)."
    .venv/bin/python -m pip install -r requirements.txt || fail "Package install failed. Scroll up for the reason."
    cp requirements.txt .venv/requirements.installed
fi

# --- AI models (not stored in git) ----------------------------------------------
mkdir -p data
if [ ! -d models/huggingface/hub/models--ResembleAI--chatterbox ]; then
    say "Downloading the voice model (about 3 GB, first run only)..."
    .venv/bin/python scripts/download_models.py || fail "Model download failed. Double-click again to resume."
fi
BANGLA_READY=0
[ -f models/banglabox/checkpoint/NEW_VOCAB_SIZE.txt ] && BANGLA_READY=1
if [ "$BANGLA_READY" = 0 ] && [ "$WANT_BANGLA" = 1 ]; then
    say "Downloading the Bangla voice model (about 3.3 GB, first run only)..."
    .venv/bin/python scripts/download_models.py --bangla-only \
        || fail "Bangla model download failed. Run the same command again to resume."
elif [ "$BANGLA_READY" = 0 ] && [ ! -f data/.bangla-asked ]; then
    echo
    read -r -p "Download the Bangla voice model too (about 3.3 GB)? [y/N] " answer
    touch data/.bangla-asked
    case "$answer" in
        y|Y|yes|YES)
            .venv/bin/python scripts/download_models.py --bangla-only \
                || warn "Bangla download failed. Later run: .venv/bin/python scripts/download_models.py --bangla-only"
            ;;
        *) echo "Skipped. Later run: .venv/bin/python scripts/download_models.py --bangla-only" ;;
    esac
fi

# --- Voices copied from another computer (voice packs) -------------------------
mkdir -p voice_import
for pack in "$HOME"/Downloads/*.voicepack.zip "$HOME"/Desktop/*.voicepack.zip; do
    [ -f "$pack" ] || continue
    say "Found voice pack: $(basename "$pack") - it will be added to Voices."
    mv -f "$pack" voice_import/
done

# --- User interface (built copy is in git; rebuild only if it is missing) --------
if [ ! -f frontend/dist/index.html ]; then
    if ! command -v npm >/dev/null 2>&1; then need_brew; brew install node || fail "Node.js could not be installed."; fi
    say "Building the user interface..."
    (cd frontend && npm install && npm run build) || fail "The UI build failed."
fi

# --- Start ------------------------------------------------------------------------
say "Starting Voice Clone at $URL"
echo "Keep this window open while you use the app. Close it or press Ctrl+C to stop."
(
    for _ in $(seq 1 90); do
        if curl -fs "$URL/api/health" >/dev/null 2>&1; then open "$URL"; exit 0; fi
        sleep 1
    done
) &
.venv/bin/python -m app.main || fail "The app stopped with an error. Details: logs/app.log"
