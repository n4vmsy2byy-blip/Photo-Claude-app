#!/bin/bash
# Optional: builds a real double-clickable PhotoCull.app you can drag into
# /Applications. Run install.command first. This step can take a while and,
# since it wasn't tested on an actual Mac before you got this, may need a
# retry or two if a library doesn't package cleanly the first time.

cd "$(dirname "$0")/.."

if [ ! -d "venv" ]; then
    echo "Run install.command first."
    read -p "Press Enter to close..."
    exit 1
fi

source venv/bin/activate
pip install py2app

echo "Building PhotoCull.app ..."
rm -rf build dist
python3 setup.py py2app

if [ -d "dist/PhotoCull.app" ]; then
    echo ""
    echo "=== Success! ==="
    echo "dist/PhotoCull.app is ready — drag it into /Applications."
    open dist
else
    echo ""
    echo "Build didn't produce an app bundle — check the errors above."
    echo "Common fix: if it complains about a specific package, try adding"
    echo "it to the 'includes' list in setup.py and run this again."
fi
read -p "Press Enter to close..."
