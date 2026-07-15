"""
scanner.py
Recursively scans a folder for photos (JPEG/PNG/TIFF + RAW formats) and
extracts metadata needed by the rest of the pipeline: capture date,
GPS coordinates, camera/lens model.
"""

import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from PIL import Image, ExifTags
import piexif

# Extensions we treat as RAW (opened via rawpy) vs standard (opened via PIL)
RAW_EXTENSIONS = {".arw", ".cr2", ".cr3", ".nef", ".raf", ".rw2", ".dng", ".orf"}
STANDARD_EXTENSIONS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".heic", ".heif"}
ALL_EXTENSIONS = RAW_EXTENSIONS | STANDARD_EXTENSIONS


@dataclass
class PhotoRecord:
    path: str
    filename: str
    is_raw: bool
    capture_date: Optional[datetime] = None
    gps: Optional[tuple] = None            # (lat, lon)
    camera_model: Optional[str] = None
    lens_model: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None
    file_size: int = 0

    # Populated by later pipeline stages
    is_duplicate_of: Optional[str] = None  # path of the "kept" original
    blur_score: Optional[float] = None
    is_blurry: bool = False
    location_name: Optional[str] = None
    species: Optional[str] = None          # filled in later by a classifier plugin


def _convert_gps(gps_info: dict) -> Optional[tuple]:
    """Convert EXIF GPS IFD dict to (lat, lon) decimal degrees."""
    try:
        def to_deg(value, ref):
            d, m, s = value
            deg = d[0] / d[1] + (m[0] / m[1]) / 60 + (s[0] / s[1]) / 3600
            if ref in (b"S", b"W", "S", "W"):
                deg = -deg
            return deg

        lat = to_deg(gps_info[piexif.GPSIFD.GPSLatitude], gps_info[piexif.GPSIFD.GPSLatitudeRef])
        lon = to_deg(gps_info[piexif.GPSIFD.GPSLongitude], gps_info[piexif.GPSIFD.GPSLongitudeRef])
        return (lat, lon)
    except Exception:
        return None


def _read_exif_standard(path: str) -> dict:
    """Read EXIF from a JPEG/TIFF/HEIC file via piexif (falls back gracefully)."""
    result = {"capture_date": None, "gps": None, "camera_model": None, "lens_model": None,
              "width": None, "height": None}
    try:
        with Image.open(path) as img:
            result["width"], result["height"] = img.size
    except Exception:
        pass

    try:
        exif_dict = piexif.load(path)
    except Exception:
        return result

    try:
        dt_bytes = exif_dict["0th"].get(piexif.ImageIFD.DateTime) or \
                   exif_dict["Exif"].get(piexif.ExifIFD.DateTimeOriginal)
        if dt_bytes:
            dt_str = dt_bytes.decode() if isinstance(dt_bytes, bytes) else dt_bytes
            result["capture_date"] = datetime.strptime(dt_str, "%Y:%m:%d %H:%M:%S")
    except Exception:
        pass

    try:
        make = exif_dict["0th"].get(piexif.ImageIFD.Make, b"").decode(errors="ignore").strip()
        model = exif_dict["0th"].get(piexif.ImageIFD.Model, b"").decode(errors="ignore").strip()
        result["camera_model"] = f"{make} {model}".strip() or None
    except Exception:
        pass

    try:
        lens = exif_dict["Exif"].get(piexif.ExifIFD.LensModel, b"").decode(errors="ignore").strip()
        result["lens_model"] = lens or None
    except Exception:
        pass

    try:
        if exif_dict.get("GPS"):
            result["gps"] = _convert_gps(exif_dict["GPS"])
    except Exception:
        pass

    return result


def _read_exif_raw(path: str) -> dict:
    """
    Read metadata from a RAW file. RAW files (ARW etc.) still carry a standard
    EXIF block readable by piexif in almost all cases (Sony, Canon, Nikon, Fuji).
    We use that instead of decoding the full RAW image (which is slow) unless
    a thumbnail is specifically needed elsewhere.
    """
    result = _read_exif_standard(path)
    # rawpy gives us accurate pixel dimensions cheaply via the embedded thumbnail
    if result["width"] is None:
        try:
            import rawpy
            with rawpy.imread(path) as raw:
                thumb = raw.extract_thumb()
                if thumb.format.name == "JPEG":
                    from io import BytesIO
                    with Image.open(BytesIO(thumb.data)) as im:
                        result["width"], result["height"] = im.size
        except Exception:
            pass
    return result


def scan_folder(root_folder: str, recursive: bool = True, progress_callback=None) -> list[PhotoRecord]:
    """
    Walk root_folder and return a PhotoRecord for every supported image found.
    progress_callback(current_index, total, current_filename) is called if provided.
    """
    file_paths = []
    if recursive:
        for dirpath, _dirnames, filenames in os.walk(root_folder):
            for fn in filenames:
                ext = os.path.splitext(fn)[1].lower()
                if ext in ALL_EXTENSIONS:
                    file_paths.append(os.path.join(dirpath, fn))
    else:
        for fn in os.listdir(root_folder):
            ext = os.path.splitext(fn)[1].lower()
            if ext in ALL_EXTENSIONS:
                file_paths.append(os.path.join(root_folder, fn))

    records = []
    total = len(file_paths)
    for i, path in enumerate(file_paths):
        ext = os.path.splitext(path)[1].lower()
        is_raw = ext in RAW_EXTENSIONS
        meta = _read_exif_raw(path) if is_raw else _read_exif_standard(path)

        try:
            file_size = os.path.getsize(path)
        except OSError:
            file_size = 0

        record = PhotoRecord(
            path=path,
            filename=os.path.basename(path),
            is_raw=is_raw,
            capture_date=meta["capture_date"],
            gps=meta["gps"],
            camera_model=meta["camera_model"],
            lens_model=meta["lens_model"],
            width=meta["width"],
            height=meta["height"],
            file_size=file_size,
        )
        records.append(record)

        if progress_callback:
            progress_callback(i + 1, total, record.filename)

    return records
