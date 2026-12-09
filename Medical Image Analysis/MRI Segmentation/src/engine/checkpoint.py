from __future__ import annotations

from datetime import datetime
from pathlib import Path
import shutil
from typing import Any

import torch
from torch.optim import Optimizer
from torch.optim.lr_scheduler import LRScheduler
import yaml


def create_run_dir(
    checkpoints_dir: str | Path,
    model_name: str,
    cfg: dict[str, Any],
) -> Path:
    run_dir = Path(checkpoints_dir) / model_name / datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    run_dir.mkdir(parents=True, exist_ok=True)

    # Save the in-memory config (captures CLI/notebook overrides too)
    with (run_dir / "config.yaml").open("w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, sort_keys=False)

    return run_dir


def save_checkpoint(
    run_dir: str | Path,
    epoch: int,
    model: torch.nn.Module,
    optimizer: Optimizer,
    lr_scheduler: LRScheduler | None,
    best_val_dice: float,
    cfg: dict[str, Any],
    is_best: bool = False,
) -> Path:
    run_path = Path(run_dir)
    last_path = run_path / "last.pth"
    tmp_path = run_path / "last.pth.tmp"

    checkpoint: dict[str, Any] = {
        "epoch": epoch,
        "model_state_dict": model.state_dict(),
        "optimizer_state_dict": optimizer.state_dict(),
        "scheduler_state_dict": lr_scheduler.state_dict() if lr_scheduler is not None else None,
        "best_val_dice": best_val_dice,
        "config": cfg,
    }

    # Write atomically so a crash mid-save doesn't corrupt the previous last.pth
    torch.save(checkpoint, tmp_path)
    tmp_path.replace(last_path)

    if is_best:
        shutil.copy2(last_path, run_path / "best.pth")

    return last_path


def load_checkpoint(
    checkpoint_path: str | Path,
    model: torch.nn.Module,
    optimizer: Optimizer | None = None,
    lr_scheduler: LRScheduler | None = None,
    device: torch.device | str = "cpu",
) -> dict[str, Any]:
    ckpt_path = Path(checkpoint_path)
    if not ckpt_path.exists():
        raise FileNotFoundError(f"Checkpoint not found: {ckpt_path}")

    # weights_only=False is needed on PyTorch 2.6+ to load the saved config dict
    checkpoint = torch.load(ckpt_path, map_location=device, weights_only=False)

    # Support raw state_dict files (like best_segresnet_prototype.pth) as a fallback
    if not (isinstance(checkpoint, dict) and "model_state_dict" in checkpoint):
        model.load_state_dict(checkpoint)
        return {"start_epoch": 0, "best_val_dice": -1.0, "config": None}

    model.load_state_dict(checkpoint["model_state_dict"])

    if optimizer is not None and checkpoint.get("optimizer_state_dict") is not None:
        optimizer.load_state_dict(checkpoint["optimizer_state_dict"])

    if lr_scheduler is not None and checkpoint.get("scheduler_state_dict") is not None:
        lr_scheduler.load_state_dict(checkpoint["scheduler_state_dict"])

    return {
        "start_epoch": int(checkpoint["epoch"]) + 1,
        "best_val_dice": float(checkpoint.get("best_val_dice", -1.0)),
        "config": checkpoint.get("config"),
    }
