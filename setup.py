"""
Build a double-clickable Mac .app bundle:

    pip install py2app
    python3 setup.py py2app

Output lands in dist/PhotoCull.app
"""
from setuptools import setup

APP = ["main.py"]
OPTIONS = {
    "argv_emulation": True,
    "packages": ["core"],
    "includes": ["PySide6", "cv2", "PIL", "imagehash", "piexif", "geopy", "numpy", "rawpy"],
    "plist": {
        "CFBundleName": "PhotoCull",
        "CFBundleDisplayName": "PhotoCull",
        "CFBundleIdentifier": "com.local.photocull",
        "CFBundleVersion": "0.1.0",
    },
}

setup(
    app=APP,
    name="PhotoCull",
    options={"py2app": OPTIONS},
    setup_requires=["py2app"],
)
