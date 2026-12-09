"""MONAI dictionary transforms for preprocessed BraTS-GLI MRI volumes."""

from __future__ import annotations

from collections.abc import Sequence

from monai.transforms import (
    Compose,
    EnsureChannelFirstd,
    EnsureTyped,
    LoadImaged,
    RandCropByPosNegLabeld,
    RandFlipd,
    RandScaleIntensityd,
    RandShiftIntensityd,
    RandSpatialCropd,
    SpatialPadd,
)
import torch


def get_train_transforms(patch_size: Sequence[int] = (96, 96, 96)) -> Compose:
    """Return training transforms for cached BraTS ``.npy`` files.

    Expects dicts from :func:`build_data_dicts` where ``image.npy`` has shape
    ``(4, H, W, D)`` in ``float16`` and ``seg.npy`` has shape ``(H, W, D)`` in
    ``uint8``.
    """
    roi_size = tuple(patch_size)
    keys = ["image", "label"]
    return Compose(
        [
            LoadImaged(keys=keys, image_only=True),
            EnsureChannelFirstd(keys=["label"], channel_dim="no_channel"),
            SpatialPadd(keys=keys, spatial_size=roi_size),
            RandCropByPosNegLabeld(
                keys=keys,
                label_key="label",
                spatial_size=roi_size,
                pos=4, neg=1,
            ),
            RandFlipd(keys, spatial_axis=0, prob=0.5),
            RandFlipd(keys, spatial_axis=1, prob=0.5),
            RandFlipd(keys, spatial_axis=2, prob=0.5),
            EnsureTyped(keys=["image"], dtype=torch.float32),
            EnsureTyped(keys=["label"], dtype=torch.long),
            RandScaleIntensityd(keys=["image"], factors=0.1, prob=0.5),
            RandShiftIntensityd(keys=["image"], offsets=0.1, prob=0.5),
        ]
    )


def get_val_transforms(
    roi_size: Sequence[int] = (96, 96, 96),
) -> Compose:
    """Return validation/inference transforms for cached BraTS ``.npy`` files.

    Uses ``allow_missing_keys=True`` on ``"label"`` so the same pipeline works
    on both labeled validation splits and unlabeled inference data.
    """
    min_size = tuple(roi_size)
    return Compose(
        [
            LoadImaged(
                keys=["image", "label"],
                image_only=True,
                allow_missing_keys=True,
            ),
            EnsureChannelFirstd(
                keys=["label"],
                channel_dim="no_channel",
                allow_missing_keys=True,
            ),
            SpatialPadd(
                keys=["image", "label"],
                spatial_size=min_size,
                mode="constant",
                allow_missing_keys=True,
            ),
            EnsureTyped(keys=["image"], dtype=torch.float32),
            EnsureTyped(keys=["label"], dtype=torch.long, allow_missing_keys=True),
        ]
    )
