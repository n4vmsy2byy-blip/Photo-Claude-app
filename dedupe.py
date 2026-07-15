"""
dedupe.py
Finds duplicate and near-duplicate photos using perceptual hashing (pHash).
This catches: exact duplicates, burst-mode near-identical frames, and
minor re-exports/re-crops of the same shot - which is exactly what
wildlife/bird burst shooting produces in bulk.
"""

from io import BytesIO
from typing import Optional

import imagehash
from PIL import Image

from .scanner import PhotoRecord

# Hamming distance thresholds for the 64-bit perceptual hash.
# 0     = pixel-identical (exact duplicate)
# <=5   = near-duplicate (burst frames, tiny exposure/composition diffs)
# <=10  = loosely similar (same scene, different moment) - NOT auto-grouped by default
EXACT_THRESHOLD = 2
NEAR_DUP_THRESHOLD = 8


def _load_thumbnail(record: PhotoRecord, max_size: int = 512) -> Optional[Image.Image]:
    """Load a small preview image for hashing. Uses RAW embedded thumbnail when possible."""
    try:
        if record.is_raw:
            import rawpy
            with rawpy.imread(record.path) as raw:
                thumb = raw.extract_thumb()
                if thumb.format.name == "JPEG":
                    img = Image.open(BytesIO(thumb.data))
                else:
                    rgb = raw.postprocess(half_size=True, use_camera_wb=True)
                    img = Image.fromarray(rgb)
        else:
            img = Image.open(record.path)

        img = img.convert("RGB")
        img.thumbnail((max_size, max_size))
        return img
    except Exception:
        return None


def compute_hashes(records: list[PhotoRecord], progress_callback=None) -> dict[str, imagehash.ImageHash]:
    """Compute a perceptual hash for every record. Returns {path: hash}."""
    hashes = {}
    total = len(records)
    for i, rec in enumerate(records):
        img = _load_thumbnail(rec)
        if img is not None:
            hashes[rec.path] = imagehash.phash(img, hash_size=8)
        if progress_callback:
            progress_callback(i + 1, total, rec.filename)
    return hashes


def group_duplicates(
    records: list[PhotoRecord],
    hashes: dict[str, imagehash.ImageHash],
    keep_strategy: str = "largest_file",
) -> list[list[PhotoRecord]]:
    """
    Groups records into duplicate clusters based on hash distance.
    Within each group, marks all-but-one record's `is_duplicate_of` field
    (the "kept" one is chosen by keep_strategy).

    keep_strategy:
      "largest_file"  - keep the biggest file (usually highest quality/RAW)
      "raw_preferred" - prefer RAW over JPEG, then largest file
      "highest_res"   - keep the highest pixel dimensions
    """
    by_path = {r.path: r for r in records}
    unvisited = set(hashes.keys())
    groups = []

    paths = list(hashes.keys())
    for i, path_a in enumerate(paths):
        if path_a not in unvisited:
            continue
        cluster = [path_a]
        unvisited.discard(path_a)
        hash_a = hashes[path_a]
        for path_b in paths[i + 1:]:
            if path_b not in unvisited:
                continue
            if hash_a - hashes[path_b] <= NEAR_DUP_THRESHOLD:
                cluster.append(path_b)
                unvisited.discard(path_b)

        if len(cluster) > 1:
            cluster_records = [by_path[p] for p in cluster]
            keeper = _choose_keeper(cluster_records, keep_strategy)
            for r in cluster_records:
                if r.path != keeper.path:
                    r.is_duplicate_of = keeper.path
            groups.append(cluster_records)

    return groups


def _choose_keeper(cluster: list[PhotoRecord], strategy: str) -> PhotoRecord:
    if strategy == "raw_preferred":
        raws = [r for r in cluster if r.is_raw]
        pool = raws if raws else cluster
        return max(pool, key=lambda r: r.file_size)
    if strategy == "highest_res":
        def res(r):
            return (r.width or 0) * (r.height or 0)
        return max(cluster, key=res)
    # default: largest_file
    return max(cluster, key=lambda r: r.file_size)
