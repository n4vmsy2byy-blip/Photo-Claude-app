"""
organizer.py
Builds a browsable folder structure from scanned/culled/edited photos:

  <output_root>/By Date/2026/2026-06-14/
  <output_root>/By Location/Kaziranga National Park/
  <output_root>/By Species/Asian Paradise Flycatcher/   (if species tagging is enabled)

Photos are hardlinked (not copied) by default so this costs near-zero disk
space and stays in sync with the originals - falls back to copy on
filesystems that don't support hardlinks (e.g. across drives).
"""

import os
import shutil
from functools import lru_cache
from typing import Optional

from geopy.geocoders import Nominatim
from geopy.exc import GeocoderServiceError

from .scanner import PhotoRecord

_geolocator = Nominatim(user_agent="photocull-app")


@lru_cache(maxsize=2048)
def _reverse_geocode(lat: float, lon: float) -> Optional[str]:
    """
    Reverse geocode GPS coords to a human place name, e.g. 'Kaziranga National Park'.
    Cached because burst shots from the same spot share coordinates.
    Requires internet access on the machine running the app.
    """
    try:
        location = _geolocator.reverse((lat, lon), language="en", exactly_one=True, timeout=10)
        if location is None:
            return None
        addr = location.raw.get("address", {})
        # Prefer specific named places (park, attraction, suburb) over raw admin boundaries
        for key in ("national_park", "nature_reserve", "attraction", "tourism",
                    "suburb", "village", "town", "city", "county"):
            if key in addr:
                return addr[key]
        return location.address.split(",")[0]
    except (GeocoderServiceError, Exception):
        return None


def _link_or_copy(src: str, dst: str):
    if os.path.exists(dst):
        return
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def organize_by_date(records: list[PhotoRecord], output_root: str, skip_duplicates=True, skip_blurry=True):
    """Creates output_root/By Date/YYYY/YYYY-MM-DD/<file>"""
    for rec in records:
        if skip_duplicates and rec.is_duplicate_of:
            continue
        if skip_blurry and rec.is_blurry:
            continue
        if rec.capture_date is None:
            date_folder = "Unknown Date"
            year_folder = "Unknown Date"
        else:
            year_folder = str(rec.capture_date.year)
            date_folder = rec.capture_date.strftime("%Y-%m-%d")
        dest = os.path.join(output_root, "By Date", year_folder, date_folder, rec.filename)
        _link_or_copy(rec.path, dest)


def organize_by_location(records: list[PhotoRecord], output_root: str, skip_duplicates=True, skip_blurry=True,
                          progress_callback=None):
    """Creates output_root/By Location/<Place Name>/<file>. Requires internet for geocoding."""
    eligible = [r for r in records
                if r.gps and not (skip_duplicates and r.is_duplicate_of) and not (skip_blurry and r.is_blurry)]
    total = len(eligible)
    for i, rec in enumerate(eligible):
        place = _reverse_geocode(*rec.gps) or "Unknown Location"
        rec.location_name = place
        dest = os.path.join(output_root, "By Location", place, rec.filename)
        _link_or_copy(rec.path, dest)
        if progress_callback:
            progress_callback(i + 1, total, rec.filename)


def organize_by_species(records: list[PhotoRecord], output_root: str, skip_duplicates=True, skip_blurry=True):
    """
    Creates output_root/By Species/<Species Name>/<file>.
    Requires rec.species to already be populated by a species classifier
    plugin (see core/species_id.py) - this function only does the filing.
    """
    for rec in records:
        if skip_duplicates and rec.is_duplicate_of:
            continue
        if skip_blurry and rec.is_blurry:
            continue
        if not rec.species:
            continue
        dest = os.path.join(output_root, "By Species", rec.species, rec.filename)
        _link_or_copy(rec.path, dest)
