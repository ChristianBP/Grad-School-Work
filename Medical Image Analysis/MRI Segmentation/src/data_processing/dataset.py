"""Subject discovery, train/val/test splitting, and MONAI data-dict helpers."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
import json
from pathlib import Path
import random
from typing import Any

DataDict = dict[str, Any]


def _extract_patient_id(subject_id: str) -> str:
    """Return the patient prefix for BraTS IDs like ``BraTS-GLI-00005-100``."""
    head, sep, tail = subject_id.rpartition("-")
    if sep and tail.isdigit():
        return head
    return subject_id


def discover_processed_subjects(
    data_dir: str | Path,
    require_seg: bool = True,
) -> list[Path]:
    """Return sorted subject directories under ``data_dir`` containing cached ``.npy`` files."""
    root = Path(data_dir)
    if not root.exists():
        raise FileNotFoundError(f"Data directory does not exist: {root}")

    subjects: list[Path] = []
    for child in sorted(root.iterdir()):
        if not child.is_dir():
            continue
        has_image = (child / "image.npy").exists()
        has_seg = (child / "seg.npy").exists()
        if has_image and (has_seg or not require_seg):
            subjects.append(child)
    return subjects


def build_data_dicts(
    subjects: Sequence[str | Path],
    include_seg: bool = True,
) -> list[DataDict]:
    """Build MONAI-compatible ``[{"image": ..., "label": ...}, ...]`` dictionaries.

    Pass the returned list directly into ``monai.data.Dataset(data=..., transform=...)``
    or ``monai.data.CacheDataset(...)`` starting with
    ``LoadImaged(keys=["image", "label"])``.
    """
    data_dicts: list[DataDict] = []
    for subject in subjects:
        subject_dir = Path(subject)
        image_path = subject_dir / "image.npy"
        if not image_path.exists():
            raise FileNotFoundError(f"Missing image file: {image_path}")

        item: DataDict = {
            "image": str(image_path),
            "subject_id": subject_dir.name,
        }
        if include_seg:
            seg_path = subject_dir / "seg.npy"
            if not seg_path.exists():
                raise FileNotFoundError(f"Missing segmentation file: {seg_path}")
            item["label"] = str(seg_path)

        data_dicts.append(item)
    return data_dicts
