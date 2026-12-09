from __future__ import annotations

from src.data_processing.dataset import build_data_dicts, discover_processed_subjects
from src.data_processing.transforms import get_train_transforms, get_val_transforms
from src.engine.evaluator import evaluate
from src.engine.checkpoint import create_run_dir, load_checkpoint
from src.engine.trainer import fit
from src.models import build_model
from src.utils import DEFAULT_CONFIG_PATH, PROJECT_ROOT, get_device, load_config
from monai.data import Dataset, list_data_collate
from monai.losses import DiceCELoss, DiceFocalLoss
from pathlib import Path
from torch.utils.data import DataLoader, random_split

import argparse
import time
import torch


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Train a segmentation model on BraTS GLI volumes"
    )

    checkpoint_group = parser.add_mutually_exclusive_group()
    checkpoint_group.add_argument(
        "--resume-dir",
        type=Path,
        default=None,
        help="Checkpoint directory to resume from.",
    )
    checkpoint_group.add_argument(
        "--fork-dir",
        type=Path,
        default=None,
        help="Checkpoint directory to fork from.",
    )
    parser.add_argument(
        "--epochs",
        type=int,
        default=None,
        help="Number of epochs. (Optional: only necessary if running more epochs than the config file is set for.)",
    )
    return parser.parse_args()


def main() -> None:
    run_start = time.time()
    device = get_device()
    args = parse_args()

    run_dir = args.resume_dir
    fork_dir = args.fork_dir
    cfg = load_config(run_dir / "config.yaml" if run_dir is not None else DEFAULT_CONFIG_PATH)

    if args.epochs:
        cfg["training"]["epochs"] = args.epochs

    model = build_model(cfg).to(device)
    optimizer = torch.optim.AdamW(
        model.parameters(),
        lr=cfg["optimizer"]["lr"],
        weight_decay=cfg["optimizer"]["weight_decay"]
    )
    lr_scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(
        optimizer, T_max=cfg["training"]["epochs"], eta_min=cfg["scheduler"]["eta_min"]
    )

    # Resume from checkpoint
    if run_dir is not None:
        state = load_checkpoint(
            run_dir / "last.pth", model, optimizer, lr_scheduler, device=device
        )
        start_epoch = int(state["start_epoch"])
        best_val_dice = float(state["best_val_dice"])
    else:
        if fork_dir is not None:
            load_checkpoint(
                fork_dir / "best.pth", model, None, None, device=device
            )
            cfg["fork_from"] = str(fork_dir)

        run_dir = create_run_dir(
            PROJECT_ROOT / cfg["paths"]["checkpoints_dir"], cfg["model"]["name"], cfg
        )
        start_epoch = 0
        best_val_dice = -1.0

    # Load training data
    processed_data_dir = PROJECT_ROOT / cfg["paths"]["processed_data_dir"]
    subj_dirs = discover_processed_subjects(processed_data_dir)
    train_dataset = Dataset(build_data_dicts(subj_dirs), get_train_transforms(cfg["data"]["patch_size"]))
    train_loader = DataLoader(
        train_dataset,
        batch_size=cfg["data"]["batch_size"],
        shuffle=True,
        num_workers=cfg["data"]["num_workers"],
        pin_memory=cfg["data"]["pin_memory"],
        collate_fn=list_data_collate,
    )

    loss_name = cfg["loss"]["name"]
    loss_class = DiceFocalLoss if loss_name == "dice_focal_loss" else DiceCELoss
    loss_function = loss_class(**cfg["loss"][loss_name])

    if isinstance(loss_function, DiceFocalLoss):
        loss_function.focal.include_background = True


    # Load validation and testing data
    val_test_data_dir = PROJECT_ROOT / cfg["paths"]["val_test_data_dir"]
    val_test_subj_dirs = discover_processed_subjects(val_test_data_dir)

    # Split into val and test sets
    val_subj_dirs, test_subj_dirs = random_split(
        val_test_subj_dirs, [cfg["data"]["val_split"], cfg["data"]["test_split"]], # pyright: ignore[reportArgumentType]
        generator=torch.Generator().manual_seed(42)
    )
    val_dataset = Dataset(build_data_dicts(val_subj_dirs), get_val_transforms(cfg["inference"]["roi_size"])) # pyright: ignore[reportArgumentType]
    val_loader = DataLoader(
        val_dataset,
        batch_size=1,
        shuffle=False
    )

    fit(
        model,
        train_loader,
        val_loader,
        loss_function,
        optimizer,
        device,
        lr_scheduler,
        run_dir,
        start_epoch,
        best_val_dice,
        cfg,
    )

    print(f"Run duration: {(time.time() - run_start) / 3600:.4f} hours")


if __name__ == "__main__":
    main()