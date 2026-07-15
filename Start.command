#!/bin/bash
# Double-click this ONE file. That's the whole instruction.
# First time: sets everything up (few minutes). Every time after: just opens the app.

cd "$(dirname "$0")"
clear
echo "Starting PhotoCull..."
echo ""

# --- Check for Python ---
if ! command -v python3 &> /dev/null; then
    echo "----------------------------------------------------------"
    echo "Python isn't installed on this Mac."
    echo "Go to https://www.python.org/downloads/ , download and"
    echo "install it, then double-click this file again."
    echo "----------------------------------------------------------"
    read -p "Press Enter to close..."
    exit 1
fi

# --- One-time setup (only runs if not done already) ---
if [ ! -d "venv" ]; then
    echo "First time setup — this takes a few minutes, please wait..."
    echo "(you'll see progress messages the whole way through — if it"
    echo " ever goes silent for more than a minute, keep reading below)"
    echo ""

    echo "[1/3] Creating a private Python environment..."
    python3 -m venv venv
    source venv/bin/activate
    pip install --upgrade pip

    echo ""
    echo "[2/3] Installing photo libraries (this is the slow part, ~2-5 min)..."
    if ! pip install -r requirements.txt; then
        echo ""
        echo "That hit a snag — one library (for reading Sony RAW files) needs"
        echo "a helper tool called Homebrew. Fixing that now..."
        echo ""
        if command -v brew &> /dev/null; then
            brew install libraw
        else
            echo "------------------------------------------------------------"
            echo "IMPORTANT: Installing Homebrew now. It will likely ask for"
            echo "your Mac LOGIN PASSWORD right here in this window."
            echo "Type it and press Enter — nothing will appear on screen as"
            echo "you type, that's completely normal for Terminal, not a freeze."
            echo "------------------------------------------------------------"
            /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
            eval "$(/opt/homebrew/bin/brew shellenv 2>/dev/null || /usr/local/bin/brew shellenv 2>/dev/null)"
            brew install libraw
        fi
        echo ""
        echo "Retrying the photo library install..."
        pip install -r requirements.txt
    fi

    echo ""
    echo "[3/3] Setup complete!"
    echo ""
fi

# --- Launch the app ---
source venv/bin/activate
python3 main.py

if [ $? -ne 0 ]; then
    echo ""
    echo "----------------------------------------------------------"
    echo "Something went wrong (error message is above this line)."
    echo "Copy everything above and send it back for a fix."
    echo "----------------------------------------------------------"
    read -p "Press Enter to close..."
fi
