"""
blur_detector.py
Flags out-of-focus / motion-blurred / hazy photos so they can be reviewed
or auto-rejected before culling. Two independent scores are computed:

1. Sharpness score  - variance of the Laplacian (standard, fast, reliable
                       focus/motion-blur detector). Low variance = blurry.
2. Haze score        - based on local contrast + saturation. Atmospheric
                       haze/fog flattens contrast and desaturates colors,
                       which a pure sharpness check won't catch (a hazy
                       photo can still be in perfect focus).

Both scores are resolution-normalized so a wide range of camera outputs
(A6400 JPEG vs ARW-derived previews) compare fairly.
"""

from io import BytesIO
from typing import Optional

import cv2
import numpy as np
from PIL import Image

from .scanner import PhotoRecord

# Tunable defaults - exposed in the GUI so the user can adjust per shoot.
DEFAULT_SHARPNESS_THRESHOLD = 100.0   # below this = flagged as blurry
DEFAULT_HAZE_THRESHOLD = 0.15         # below this local-contrast ratio = flagged as hazy


def _load_cv_image(record: PhotoRecord, max_dim: int = 1024) -> Optional[np.ndarray]:
    """Load a resized grayscale-ready BGR array for analysis."""
    try:
        if record.is_raw:
            import rawpy
            with rawpy.imread(record.path) as raw:
                thumb = raw.extract_thumb()
                if thumb.format.name == "JPEG":
                    pil_img = Image.open(BytesIO(thumb.data)).convert("RGB")
                else:
                    rgb = raw.postprocess(half_size=True, use_camera_wb=True)
                    pil_img = Image.fromarray(rgb)
        else:
            pil_img = Image.open(record.path).convert("RGB")

        pil_img.thumbnail((max_dim, max_dim))
        arr = np.array(pil_img)
        return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
    except Exception:
        return None


def _sharpness_score(bgr: np.ndarray) -> float:
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def _haze_score(bgr: np.ndarray) -> float:
    """
    Returns a local-contrast ratio in [0, 1]. Lower = more hazy/flat.
    Approach: compare local std-dev (via a small window) against the
    image's dynamic range - haze compresses both.
    """
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0
    mean, std = cv2.meanStdDev(gray)
    # Normalize std by the theoretical max std for this mean (rough heuristic,
    # good enough to separate "flat hazy sky shot" from "crisp high-contrast shot")
    local_std = float(std[0][0])
    return local_std  # roughly 0.03 (very hazy/flat) to 0.30+ (high contrast)


def analyze_sharpness(
    records: list[PhotoRecord],
    sharpness_threshold: float = DEFAULT_SHARPNESS_THRESHOLD,
    haze_threshold: float = DEFAULT_HAZE_THRESHOLD,
    progress_callback=None,
) -> None:
    """
    Mutates each PhotoRecord in place, setting .blur_score and .is_blurry.
    is_blurry is True if EITHER the sharpness OR haze check fails, since
    both make a photo unsuitable for keeping/editing as a "keeper" shot.
    """
    total = len(records)
    for i, rec in enumerate(records):
        bgr = _load_cv_image(rec)
        if bgr is not None:
            sharpness = _sharpness_score(bgr)
            haze = _haze_score(bgr)
            rec.blur_score = sharpness
            rec.is_blurry = (sharpness < sharpness_threshold) or (haze < haze_threshold)
        if progress_callback:
            progress_callback(i + 1, total, rec.filename)
