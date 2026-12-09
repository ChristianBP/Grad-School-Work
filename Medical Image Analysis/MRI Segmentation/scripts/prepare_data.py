"""Offline preprocessing for BraTS NIfTI volumes.

Loads multi-modal MRI scans, crops each subject to its nonzero brain
bounding box (lossless background removal), applies channel-wise z-score
normalization over nonzero voxels in float32, and caches the resulting
4-channel volume as float16 ``.npy`` alongside a uint8 segmentation mask
and a JSON metadata manifest for reconstructing original volume shapes.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
import os
from pathlib import Path
from typing import Any

import nibabel as nib
import numpy as np

MODALITIES = ("t1c", "t1n", "t2f", "t2w")


def discover_subjects(input_dir: Path) -> list[Path]:
    """Find BraTS subject directories under ``input_dir``.

    Supports passing either a single subject directory (e.g.
    ``data/BraTS-GLI-00005-100``) or a parent directory containing multiple
    subject folders (e.g. ``data`` or ``data/raw``).
    """
    if not input_dir.exists():
        raise FileNotFoundError(f"Input directory does not exist: {input_dir}")

    if any(input_dir.glob(f"*-{MODALITIES[0]}.nii*")):
        return [input_dir]

    subjects: list[Path] = []
    for child in sorted(input_dir.iterdir()):
        if not child.is_dir():
            continue
        if any(child.glob(f"*-{MODALITIES[0]}.nii*")):
            subjects.append(child)
    return subjects


def find_modality_file(subject_dir: Path, suffix: str) -> Path | None:
    """Locate a ``.nii.gz`` or ``.nii`` file matching ``*-<suffix>.nii*``."""
    matches = sorted(subject_dir.glob(f"*-{suffix}.nii.gz"))
    if not matches:
        matches = sorted(subject_dir.glob(f"*-{suffix}.nii"))
    if not matches:
        return None
    if len(matches) > 1:
        raise ValueError(f"Multiple files matched *-{suffix}.nii* in {subject_dir}: {matches}")
    return matches[0]


def compute_foreground_bbox(
    volumes: np.ndarray, margin: int = 0
) -> tuple[tuple[int, int], tuple[int, int], tuple[int, int]]:
    """Compute the tight nonzero bounding box across all channels of (C, X, Y, Z)."""
    fg_mask = np.any(volumes != 0, axis=0)
    coords = np.nonzero(fg_mask)
    if coords[0].size == 0:
        raise ValueError("Volume contains only zeros; cannot compute foreground bounding box.")

    shape = fg_mask.shape
    bounds = []
    for axis, axis_coords in enumerate(coords):
        start = max(0, int(axis_coords.min()) - margin)
        stop = min(shape[axis], int(axis_coords.max()) + 1 + margin)
        bounds.append((start, stop))
    return bounds[0], bounds[1], bounds[2]


def normalize_nonzero_channelwise(volumes: np.ndarray) -> np.ndarray:
    """Z-score normalize each modality over its nonzero voxels in float32."""
    out = np.zeros_like(volumes, dtype=np.float32)
    for c in range(volumes.shape[0]):
        vol = volumes[c]
        mask = vol != 0
        if not np.any(mask):
            continue
        vals = vol[mask]
        mean = float(vals.mean())
        std = float(vals.std())
        if std < 1e-8:
            std = 1.0
        out[c, mask] = (vals - mean) / std
    return out


def process_subject(
    subject_dir: Path,
    output_dir: Path,
    margin: int = 0,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Preprocess one BraTS subject and return its metadata record."""
    subject_id = subject_dir.name
    subj_out_dir = output_dir / subject_id
    image_out_path = subj_out_dir / "image.npy"
    seg_out_path = subj_out_dir / "seg.npy"
    meta_out_path = subj_out_dir / "meta.json"

    if not overwrite and image_out_path.exists() and meta_out_path.exists():
        with meta_out_path.open("r", encoding="utf-8") as f:
            record = json.load(f)
        record["status"] = "skipped"
        return record

    modality_paths: list[Path] = []
    for mod in MODALITIES:
        path = find_modality_file(subject_dir, mod)
        if path is None:
            raise FileNotFoundError(f"Missing modality '{mod}' in {subject_dir}")
        modality_paths.append(path)

    loaded_imgs = [nib.load(str(p)) for p in modality_paths]
    affine = loaded_imgs[0].affine
    original_shape = tuple(int(s) for s in loaded_imgs[0].shape)

    volumes = np.stack(
        [img.get_fdata(dtype=np.float32) for img in loaded_imgs],
        axis=0,
    )

    (x0, x1), (y0, y1), (z0, z1) = compute_foreground_bbox(volumes, margin=margin)
    cropped_volumes = volumes[:, x0:x1, y0:y1, z0:z1]
    normalized_volumes = normalize_nonzero_channelwise(cropped_volumes).astype(np.float16)

    subj_out_dir.mkdir(parents=True, exist_ok=True)
    np.save(image_out_path, normalized_volumes)

    seg_path = find_modality_file(subject_dir, "seg")
    has_seg = seg_path is not None
    if has_seg:
        seg_img = nib.load(str(seg_path))
        seg_data = seg_img.get_fdata(dtype=np.float32)
        cropped_seg = np.rint(seg_data[x0:x1, y0:y1, z0:z1]).astype(np.uint8)
        np.save(seg_out_path, cropped_seg)

    record: dict[str, Any] = {
        "subject_id": subject_id,
        "modalities": list(MODALITIES),
        "original_shape": list(original_shape),
        "cropped_shape": [int(s) for s in normalized_volumes.shape[1:]],
        "bbox": [[x0, x1], [y0, y1], [z0, z1]],
        "affine": affine.tolist(),
        "image_path": str(image_out_path),
        "seg_path": str(seg_out_path) if has_seg else None,
        "status": "processed",
    }
    with meta_out_path.open("w", encoding="utf-8") as f:
        json.dump(record, f, indent=2)
    return record


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Crop and normalize BraTS MRI volumes into float16 .npy files."
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=Path("data"),
        help="Path to a single subject directory or a parent directory of subjects.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/processed"),
        help="Directory to write preprocessed .npy files and metadata.json.",
    )
    parser.add_argument(
        "--margin",
        type=int,
        default=0,
        help="Optional voxel padding around the tight foreground bounding box.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=max(1, min(8, os.cpu_count() or 1)),
        help="Number of parallel worker processes.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Reprocess subjects even if cached outputs already exist.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    subjects = discover_subjects(args.input_dir)
    if not subjects:
        raise SystemExit(f"No BraTS subjects found under: {args.input_dir}")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    workers = min(max(1, args.workers), len(subjects))

    records: list[dict[str, Any]] = []
    failures: list[tuple[str, str]] = []

    if workers == 1:
        for idx, subj in enumerate(subjects, start=1):
            try:
                rec = process_subject(
                    subj, args.output_dir, margin=args.margin, overwrite=args.overwrite
                )
                records.append(rec)
                print(
                    f"[{idx}/{len(subjects)}] {rec['subject_id']} ({rec['status']}): "
                    f"{tuple(rec['original_shape'])} -> {tuple(rec['cropped_shape'])}"
                )
            except Exception as exc:
                failures.append((subj.name, str(exc)))
                print(f"[{idx}/{len(subjects)}] {subj.name} FAILED: {exc}")
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            future_to_subj = {
                pool.submit(
                    process_subject,
                    subj,
                    args.output_dir,
                    args.margin,
                    args.overwrite,
                ): subj
                for subj in subjects
            }
            for idx, future in enumerate(as_completed(future_to_subj), start=1):
                subj = future_to_subj[future]
                try:
                    rec = future.result()
                    records.append(rec)
                    print(
                        f"[{idx}/{len(subjects)}] {rec['subject_id']} ({rec['status']}): "
                        f"{tuple(rec['original_shape'])} -> {tuple(rec['cropped_shape'])}"
                    )
                except Exception as exc:
                    failures.append((subj.name, str(exc)))
                    print(f"[{idx}/{len(subjects)}] {subj.name} FAILED: {exc}")

    records.sort(key=lambda r: r["subject_id"])
    manifest_path = args.output_dir / "metadata.json"
    with manifest_path.open("w", encoding="utf-8") as f:
        json.dump(records, f, indent=2)

    print(
        f"\nDone: {len(records)} succeeded, {len(failures)} failed. "
        f"Manifest written to {manifest_path}"
    )
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
