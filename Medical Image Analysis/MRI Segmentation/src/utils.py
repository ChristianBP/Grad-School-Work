"""Shared project paths, configuration, and visualization utilities."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
import yaml
import torch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "configs/default.yaml"


def load_config(path: str | Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    """Load a YAML config file into a dictionary.

    Relative paths are resolved against the current working directory first,
    then against ``PROJECT_ROOT`` if not found locally.
    """
    config_path = Path(path)
    if not config_path.is_absolute() and not config_path.exists():
        config_path = PROJECT_ROOT / config_path

    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")

    with config_path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    if not isinstance(data, dict):
        raise ValueError(
            f"Expected YAML mapping in {config_path}, got {type(data).__name__}."
        )

    return data


def _prepare_alpha_mask(
    alpha: np.ndarray | torch.Tensor,
    spatial_shape: tuple[int, int, int],
    axis: int,
    spatial_axes: list[int],
) -> np.ndarray:
    """Normalize an optional alpha array to a transposed ``(T, H, W)`` boolean mask."""
    alpha_arr = alpha.detach().cpu().numpy() if hasattr(alpha, "detach") and isinstance(alpha, torch.Tensor) else np.asarray(alpha)
    if alpha_arr.ndim == 3:
        alpha_arr = alpha_arr[np.newaxis, ...]
    elif alpha_arr.ndim != 4 or alpha_arr.shape[0] != 1:
        raise ValueError(
            f"Expected alpha shape {spatial_shape} or (1, *spatial_shape), got {alpha_arr.shape}."
        )

    if alpha_arr.shape[1:] != spatial_shape:
        raise ValueError(
            f"alpha spatial shape {alpha_arr.shape[1:]} does not match volume {spatial_shape}."
        )

    alpha_arr = np.transpose(alpha_arr, (axis, spatial_axes[0], spatial_axes[1], 0))
    return alpha_arr[..., 0] > 0


def save_volume_gif(
    volume: np.ndarray | torch.Tensor,
    output_path: str | Path,
    frame_dim: int = -1,
    duration: int = 60,
    loop: int = 0,
    rescale: bool | None = None,
    alpha: np.ndarray | torch.Tensor | None = None,
) -> Path:
    """Save a 3D volume or blended RGB/RGBA volume as an animated GIF.

    Args:
        volume: Array or tensor with shape ``(H, W, D)``, ``(1, H, W, D)``,
            ``(3, H, W, D)``, or ``(4, H, W, D)`` (RGBA).
        output_path: Destination ``.gif`` file path.
        frame_dim: Spatial axis to slice along for animation frames.
        duration: Frame duration in milliseconds.
        loop: Number of GIF loops (``0`` loops indefinitely).
        rescale: Whether to min-max rescale intensity values to ``[0, 1]`` before
            saving. When ``None`` (default), values already in ``[0, 1]`` are
            preserved and values outside ``[0, 1]`` are min-max rescaled.
        alpha: Optional foreground opacity mask of shape ``(H, W, D)`` or
            ``(1, H, W, D)``. Pixels with ``alpha > 0`` are opaque and ``<= 0``
            are transparent in the output GIF. Cannot be combined with a
            4-channel RGBA ``volume``.
    """
    arr = volume.detach().cpu().numpy() if hasattr(volume, "detach") and isinstance(volume, torch.Tensor) else np.asarray(volume)

    if arr.ndim == 3:
        arr = arr[np.newaxis, ...]
        if frame_dim >= 0:
            frame_dim += 1
    elif arr.ndim != 4:
        raise ValueError(f"Expected a 3D or 4D volume, got shape {arr.shape}.")

    if arr.size == 0:
        raise ValueError("Cannot save a GIF from an empty volume.")

    axis = frame_dim if frame_dim >= 0 else arr.ndim + frame_dim
    if axis not in (1, 2, 3):
        raise ValueError(
            f"frame_dim must refer to a spatial axis (1..3 after channel dim), got {frame_dim}."
        )

    spatial_shape = (int(arr.shape[1]), int(arr.shape[2]), int(arr.shape[3]))
    spatial_axes = [i for i in (1, 2, 3) if i != axis]
    arr = np.transpose(arr, (axis, spatial_axes[0], spatial_axes[1], 0))

    fg_mask: np.ndarray | None = None
    if arr.shape[-1] == 1:
        arr = arr[..., 0]
    elif arr.shape[-1] == 4:
        if alpha is not None:
            raise ValueError("Cannot provide both a 4-channel RGBA volume and 'alpha'.")
        fg_mask = arr[..., 3] > 0
        arr = arr[..., :3]
    elif arr.shape[-1] != 3:
        raise ValueError(
            f"Expected 1 grayscale, 3 RGB, or 4 RGBA channels, got {arr.shape[-1]}."
        )

    if alpha is not None:
        fg_mask = _prepare_alpha_mask(alpha, spatial_shape, axis, spatial_axes)

    arr = arr.astype(np.float32, copy=False)
    should_rescale = bool(arr.min() < 0.0 or arr.max() > 1.0) if rescale is None else rescale
    if should_rescale:
        if fg_mask is not None and fg_mask.any():
            fg_vals = arr[fg_mask]
            vmin = float(fg_vals.min())
            vmax = float(fg_vals.max())
            arr = (arr - vmin) / (vmax - vmin) if vmax > vmin else np.zeros_like(arr)
            arr[~fg_mask] = 0.0
        else:
            vmin = float(arr.min())
            vmax = float(arr.max())
            arr = (arr - vmin) / (vmax - vmin) if vmax > vmin else np.zeros_like(arr)
    else:
        arr = np.clip(arr, 0.0, 1.0)

    frames_uint8 = (arr * 255.0).round().astype(np.uint8)
    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if fg_mask is None:
        frames = [Image.fromarray(frame) for frame in frames_uint8]
        frames[0].save(
            out_path,
            save_all=True,
            append_images=frames[1:],
            duration=duration,
            loop=loop,
        )
        return out_path

    frames_rgb = (
        np.repeat(frames_uint8[..., np.newaxis], 3, axis=-1)
        if frames_uint8.ndim == 3
        else frames_uint8
    )
    transparent_idx = 255
    frames: list[Image.Image] = []
    for rgb_frame, fg_frame in zip(frames_rgb, fg_mask):
        quantized = Image.fromarray(rgb_frame, mode="RGB").quantize(colors=255)
        palette = quantized.getpalette() or []
        if len(palette) < 768:
            palette.extend([0] * (768 - len(palette)))
        palette[transparent_idx * 3 : transparent_idx * 3 + 3] = [0, 0, 0]

        indices = np.asarray(quantized, dtype=np.uint8).copy()
        indices[~fg_frame] = transparent_idx

        p_frame = Image.fromarray(indices, mode="P")
        p_frame.putpalette(palette)
        p_frame.info["transparency"] = transparent_idx
        frames.append(p_frame)

    frames[0].save(
        out_path,
        save_all=True,
        append_images=frames[1:],
        duration=duration,
        loop=loop,
        transparency=transparent_idx,
        disposal=2,
    )
    return out_path


def save_side_by_side_gif(
    volumes: tuple[np.ndarray | torch.Tensor, np.ndarray | torch.Tensor],
    output_path: str | Path,
    frame_dim: int = -1,
    duration: int = 60,
    loop: int = 0,
    rescale: bool | None = None,
    alpha: np.ndarray | torch.Tensor | None = None,
) -> Path:
    """Save a 3D volume and blended RGB volume side by side as an animated GIF.

    Args:
        volumes: A pair of array or tensor images with shapes ``(H, W, D)`` (or
            ``(1, H, W, D)``) and ``(3, H, W, D)``.
        output_path: Destination ``.gif`` file path.
        frame_dim: Spatial axis to slice along for animation frames.
        duration: Frame duration in milliseconds.
        loop: Number of GIF loops (``0`` loops indefinitely).
        rescale: Whether to min-max rescale values to ``[0, 1]`` before saving.
            When ``None`` (default), values already in ``[0, 1]`` are preserved
            and values outside ``[0, 1]`` are min-max rescaled.
        alpha: Optional foreground opacity mask matching either a single volume
            ``(H, W, D)`` / ``(1, H, W, D)`` (applied to both panels) or the
            concatenated side-by-side spatial shape.
    """
    orig = torch.as_tensor(volumes[0]).detach().cpu().float()
    if orig.ndim == 3:
        orig = orig.unsqueeze(0)

    blended = torch.as_tensor(volumes[1]).detach().cpu().float()

    alpha_side_by_side: torch.Tensor | None = None
    if alpha is not None:
        alpha_t = torch.as_tensor(alpha).detach().cpu()
        if alpha_t.ndim == 3:
            alpha_t = alpha_t.unsqueeze(0)
        if alpha_t.shape[1:] == orig.shape[1:]:
            fg = alpha_t > 0
            if fg.any():
                fg_vals = orig[fg]
                orig = (orig - fg_vals.min()) / (fg_vals.max() - fg_vals.min()).clamp(min=1e-8)
                orig = torch.where(fg, orig, torch.zeros_like(orig))
            else:
                orig = torch.zeros_like(orig)
            alpha_side_by_side = torch.cat([alpha_t, alpha_t], dim=2)
        else:
            orig = (orig - orig.min()) / (orig.max() - orig.min()).clamp(min=1e-8)
            alpha_side_by_side = alpha_t
    else:
        orig = (orig - orig.min()) / (orig.max() - orig.min()).clamp(min=1e-8)

    orig_rgb = orig.expand(3, -1, -1, -1)
    side_by_side = torch.cat([orig_rgb, blended], dim=2)

    return save_volume_gif(
        side_by_side,
        output_path=output_path,
        frame_dim=frame_dim,
        duration=duration,
        loop=loop,
        rescale=rescale,
        alpha=alpha_side_by_side,
    )


def get_device(device: str = "cuda") -> torch.device:
    """Returns the device for Torch to use. Defaults to CUDA if available, otherwise CPU.

    Args:
        device: Preferred device type.
    """

    if not torch.cuda.is_available():
        device = "cpu"

    return torch.device(device)


def blend_discrete_mask(
    mri_vol: torch.Tensor,
    mask: torch.Tensor,
    class_colors: dict[int, tuple[str, tuple[int, int, int]]],
    alpha: float = 0.5,
) -> torch.Tensor:
    """Alpha-blend a (1, H, W, D) MRI with a (1, H, W, D) label mask using fixed RGB colors."""
    mri = mri_vol.float().cpu()
    mri = (mri - mri.min()) / (mri.max() - mri.min()).clamp(min=1e-8)
    mri_rgb = mri.expand(3, -1, -1, -1).clone()

    mask_3d = mask.squeeze(0).cpu()
    label_rgb = torch.zeros_like(mri_rgb)
    for cls_id, (_, rgb) in class_colors.items():
        cls_mask = mask_3d == cls_id
        if cls_mask.any():
            color = torch.tensor(rgb, dtype=torch.float32).view(3, 1) / 255.0
            label_rgb[:, cls_mask] = color

    fg = (mask_3d > 0).unsqueeze(0)
    return torch.where(fg, (1.0 - alpha) * mri_rgb + alpha * label_rgb, mri_rgb)