from pathlib import Path
import random

from monai.data import Dataset
from monai.inferers import sliding_window_inference
from monai.metrics import DiceMetric
from monai.transforms import Activations, AsDiscrete, Compose
from torch.utils.data import DataLoader
from typing import Any
import torch

from src.data_processing.dataset import build_data_dicts, discover_processed_subjects
from src.data_processing.transforms import get_val_transforms
from src.engine.checkpoint import load_checkpoint
from src.engine.evaluator import evaluate
from src.models import build_model
from src.utils import PROJECT_ROOT, get_device, load_config

def load_model_for_eval(checkpoint_path: Path | None = None):
    device = get_device()

    run_cfg_path = None

    if checkpoint_path is None:
        checkpoints_root = PROJECT_ROOT / "outputs/checkpoints"
        run_bests = sorted(checkpoints_root.glob("*/*/best.pth"))
        if run_bests:
            checkpoint_path = run_bests[-1]
            run_cfg_path = checkpoint_path.parent / "config.yaml"
    else:
        run_cfg_path = checkpoint_path.parent / "config.yaml"

    cfg = load_config(run_cfg_path) if run_cfg_path is not None and run_cfg_path.exists() else load_config()

    model = build_model(cfg).to(device)

    ckpt_state = load_checkpoint(checkpoint_path, model, device=device) if checkpoint_path else {
            "start_epoch": 0,
            "best_val_dice": -1.0,
            "config": cfg,
        }
    model.eval()

    print(f"Loaded checkpoint: {checkpoint_path}")
    print(
        f"Model: {cfg['model']['name']} | "
        f"Epochs trained: {ckpt_state['start_epoch']} | "
        f"Best Val Dice: {ckpt_state['best_val_dice']:.4f}"
    )

    val_test_data_dir = PROJECT_ROOT / cfg["paths"]["val_test_data_dir"]
    val_test_subj_dirs = discover_processed_subjects(val_test_data_dir)

    return model, val_test_subj_dirs, cfg

def eval_random(
        model: torch.nn.Module,
        val_test_subj_dirs: list[Path],
        cfg: dict[str, Any],
        device: torch.device,
    ):
    # Pick a random subject from val_test_data (pass random.Random(seed).choice(...) for repeatability)
    sample_dir = random.choice(val_test_subj_dirs)
    print(f"Selected subject: {sample_dir.name} (out of {len(val_test_subj_dirs)} subjects)")

    val_transform = get_val_transforms(cfg["inference"]["roi_size"])
    sample_ds = Dataset(build_data_dicts([sample_dir]), transform=val_transform)
    sample = sample_ds[0]

    image = sample["image"]   # (4, H, W, D)
    gt_mask = sample["label"] # (1, H, W, D)
    print(f"Image shape: {tuple(image.shape)}, GT mask shape: {tuple(gt_mask.shape)}")

    inputs = image.unsqueeze(0).to(device)  # (1, 4, H, W, D)

    with torch.inference_mode():
        with torch.amp.autocast(
            device_type=device.type,
            enabled=(device.type == "cuda"),
            dtype=torch.bfloat16,
        ):
            logits = sliding_window_inference(
                inputs=inputs,
                predictor=model,
                **cfg["inference"],
            )

    num_classes = cfg["data"]["num_classes"]
    post_pred = Compose([Activations(softmax=True), AsDiscrete(argmax=True, to_onehot=num_classes)])
    post_label = AsDiscrete(to_onehot=num_classes)

    dice_metric = DiceMetric(include_background=False, reduction="mean")
    dice_metric(y_pred=[post_pred(logits.squeeze(0))], y=[post_label(gt_mask.to(device))])
    sample_dice = float(dice_metric.aggregate().item())
    dice_metric.reset()

    pred_mask = logits.argmax(dim=1).cpu()  # (1, H, W, D)
    print(f"GT labels present:   {torch.unique(gt_mask).tolist()}")
    print(f"Pred labels present: {torch.unique(pred_mask).tolist()}")
    print(f"Sample Mean Dice: {sample_dice:.4f}")

    return image, pred_mask, gt_mask, sample_dir

def eval_all(model, val_test_subj_dirs, cfg, device):
    val_dataset = Dataset(build_data_dicts(val_test_subj_dirs), get_val_transforms(cfg["inference"]["roi_size"])) # pyright: ignore[reportArgumentType]
    val_loader = DataLoader(
        val_dataset,
        batch_size=1,
        shuffle=False
    )

    dice_metric = DiceMetric(include_background=False, reduction="mean")
    dice_metric_batch = DiceMetric(include_background=False, reduction="mean_batch")
    num_classes = cfg["data"]["num_classes"]
    post_pred = Compose([Activations(softmax=True), AsDiscrete(argmax=True, to_onehot=num_classes)])

    val_dice, val_dice_netc, val_dice_snfh, val_dice_et, val_dice_rc = evaluate(
        model,
        val_loader,
        dice_metric,
        dice_metric_batch,
        post_pred,
        device,
        cfg,
    )

    print(
        f"Val Dice Scores | "
        f"Mean: {val_dice:.4f} | "
        f"NETC: {val_dice_netc:.4f} | "
        f"SNFH: {val_dice_snfh:.4f} | "
        f"ET: {val_dice_et:.4f} | "
        f"RC: {val_dice_rc:.4f}"
    )