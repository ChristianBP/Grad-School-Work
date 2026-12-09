from __future__ import annotations

from src.engine.checkpoint import save_checkpoint
from src.engine.evaluator import evaluate
from monai.metrics import DiceMetric
from monai.transforms import Activations, AsDiscrete, Compose
from monai.networks.nets import SegResNet, UNet
from pathlib import Path
from torch.optim import Optimizer
from torch.optim.lr_scheduler import LRScheduler
from torch.utils.data import DataLoader
from typing import Any

import time
import torch

def train(
    model: torch.nn.Module,
    loader: DataLoader[Any],
    criterion: torch.nn.Module,
    optimizer: Optimizer,
    device: torch.device,
    lr_scheduler: LRScheduler | None = None
)-> float:
    model.train()
    epoch_len = len(loader)
    epoch_loss = 0.0

    for batch_data in loader:
        optimizer.zero_grad()

        images = batch_data["image"].to(device, non_blocking=True)
        masks = batch_data["label"].to(device, non_blocking=True)

        with torch.amp.autocast(
            device_type=device.type,
            enabled=(device.type == "cuda"),
            dtype=torch.bfloat16
        ):
            logits = model(images)
            loss = criterion(logits, masks)

        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
        optimizer.step()

        epoch_loss += loss.item()

    if lr_scheduler:
        lr_scheduler.step()

    return epoch_loss / epoch_len


def fit(
    model: torch.nn.Module,
    train_loader: DataLoader[Any],
    val_loader: DataLoader[Any],
    loss_function: torch.nn.Module,
    optimizer: Optimizer,
    device: torch.device,
    lr_scheduler: LRScheduler | None,
    run_dir: str | Path,
    start_epoch: int,
    best_val_dice: float,
    cfg: dict[str, Any],
) -> None:
    epochs = cfg["training"]["epochs"]

    post_trans = Compose([Activations(softmax=True), AsDiscrete(argmax=True, to_onehot=5)])

    dice_metric = DiceMetric(include_background=False, reduction="mean")
    dice_metric_batch = DiceMetric(include_background=False, reduction="mean_batch")

    for epoch in range(start_epoch, epochs):

        epoch_start = time.time()
        print("-" * 10)
        print(f"epoch {epoch + 1}/{epochs}")
        epoch_loss = train(model, train_loader, loss_function, optimizer, device, lr_scheduler)
        print(f"epoch {epoch + 1} average loss: {epoch_loss:.4f}")

        if (epoch + 1) % cfg["training"]["val_every_n_epochs"] == 0:
            val_dice, val_dice_netc, val_dice_snfh, val_dice_et, val_dice_rc = evaluate(
                model, val_loader, dice_metric, dice_metric_batch, post_trans, device, cfg
            )

            # Save best model
            is_best = False
            if val_dice > best_val_dice:
                best_val_dice = val_dice
                is_best = True

            save_checkpoint(
                run_dir,
                epoch,
                model,
                optimizer,
                lr_scheduler,
                best_val_dice,
                cfg,
                is_best,
            )

            print(
                f"Val Dice Scores | "
                f"Mean: {val_dice:.4f} | "
                f"NETC: {val_dice_netc:.4f} | "
                f"SNFH: {val_dice_snfh:.4f} | "
                f"ET: {val_dice_et:.4f} | "
                f"RC: {val_dice_rc:.4f}"
            )

        print(f"Epoch {epoch + 1} duration: {int((time.time() - epoch_start) / 60)} minutes {(time.time() - epoch_start) % 60:.4f} seconds")

    print("Best validation Dice:", best_val_dice)