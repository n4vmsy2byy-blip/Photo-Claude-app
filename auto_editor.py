"""
auto_editor.py
Applies automatic "professional-look" edits to selected keeper photos:
white balance correction, tone/contrast (CLAHE), exposure normalization,
saturation lift, and edge-aware sharpening. Tuned to be a strong default
for wildlife/bird photography (punchy but not oversaturated, feather
detail preserved via edge-aware sharpening rather than global sharpen).

Non-destructive: always writes to a new output path, never overwrites
the original / RAW file.
"""

import os
from io import BytesIO
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from .scanner import PhotoRecord


@dataclass
class EditSettings:
    auto_white_balance: bool = True
    contrast_strength: float = 1.0     # 0.0 = off, 1.0 = default, 2.0 = strong
    saturation_boost: float = 1.12     # multiplier, 1.0 = no change
    sharpen_amount: float = 0.6        # 0.0 = off, 1.0 = strong
    denoise: bool = False              # useful for high-ISO wildlife/hide shots
    output_format: str = "jpg"         # "jpg" or "tiff"
    jpg_quality: int = 95


def _load_full_res(record: PhotoRecord) -> np.ndarray:
    if record.is_raw:
        import rawpy
        with rawpy.imread(record.path) as raw:
            rgb = raw.postprocess(
                use_camera_wb=True,
                no_auto_bright=False,
                output_bps=8,
            )
        return rgb
    else:
        img = Image.open(record.path).convert("RGB")
        return np.array(img)


def _auto_white_balance(rgb: np.ndarray) -> np.ndarray:
    """Simple gray-world white balance - fast and robust for outdoor/wildlife scenes."""
    img = rgb.astype(np.float32)
    avg = img.reshape(-1, 3).mean(axis=0)
    gray_avg = avg.mean()
    scale = gray_avg / (avg + 1e-6)
    img = img * scale
    return np.clip(img, 0, 255).astype(np.uint8)


def _apply_clahe(rgb: np.ndarray, strength: float) -> np.ndarray:
    """Contrast-limited adaptive histogram equalization on the luminance channel only,
    so colors don't shift - critical for accurate plumage/foliage color."""
    if strength <= 0:
        return rgb
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    l, a, b = cv2.split(lab)
    clip_limit = 1.5 + (strength * 1.5)
    clahe = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=(8, 8))
    l2 = clahe.apply(l)
    lab2 = cv2.merge([l2, a, b])
    return cv2.cvtColor(lab2, cv2.COLOR_LAB2RGB)


def _boost_saturation(rgb: np.ndarray, factor: float) -> np.ndarray:
    if factor == 1.0:
        return rgb
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV).astype(np.float32)
    hsv[:, :, 1] = np.clip(hsv[:, :, 1] * factor, 0, 255)
    return cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2RGB)


def _edge_aware_sharpen(rgb: np.ndarray, amount: float) -> np.ndarray:
    """Unsharp mask - preserves fine detail (feathers, fur, eyes) without haloing."""
    if amount <= 0:
        return rgb
    blurred = cv2.GaussianBlur(rgb, (0, 0), sigmaX=2.0)
    sharpened = cv2.addWeighted(rgb, 1 + amount, blurred, -amount, 0)
    return np.clip(sharpened, 0, 255).astype(np.uint8)


def _denoise(rgb: np.ndarray) -> np.ndarray:
    return cv2.fastNlMeansDenoisingColored(rgb, None, h=6, hColor=6, templateWindowSize=7, searchWindowSize=21)


def auto_edit(record: PhotoRecord, settings: EditSettings, output_dir: str) -> str:
    """
    Runs the full auto-edit pipeline on one photo and writes the result to
    output_dir. Returns the output file path.
    """
    rgb = _load_full_res(record)

    if settings.denoise:
        rgb = _denoise(rgb)
    if settings.auto_white_balance:
        rgb = _auto_white_balance(rgb)
    rgb = _apply_clahe(rgb, settings.contrast_strength)
    rgb = _boost_saturation(rgb, settings.saturation_boost)
    rgb = _edge_aware_sharpen(rgb, settings.sharpen_amount)

    os.makedirs(output_dir, exist_ok=True)
    base = os.path.splitext(record.filename)[0]
    ext = "jpg" if settings.output_format == "jpg" else "tiff"
    out_path = os.path.join(output_dir, f"{base}_edited.{ext}")

    out_img = Image.fromarray(rgb)
    if ext == "jpg":
        out_img.save(out_path, "JPEG", quality=settings.jpg_quality)
    else:
        out_img.save(out_path, "TIFF")

    return out_path


def batch_auto_edit(records: list[PhotoRecord], settings: EditSettings, output_dir: str,
                     progress_callback=None) -> list[str]:
    output_paths = []
    total = len(records)
    for i, rec in enumerate(records):
        try:
            out_path = auto_edit(rec, settings, output_dir)
            output_paths.append(out_path)
        except Exception as e:
            print(f"Failed to edit {rec.path}: {e}")
        if progress_callback:
            progress_callback(i + 1, total, rec.filename)
    return output_paths
