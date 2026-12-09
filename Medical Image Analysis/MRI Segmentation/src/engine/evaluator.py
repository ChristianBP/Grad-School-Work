from monai.inferers import sliding_window_inference
from monai.transforms import AsDiscrete, Compose
from monai.metrics import DiceMetric
from torch.utils.data import DataLoader
from typing import Any, cast

import torch

@torch.no_grad()
def evaluate(
    model: torch.nn.Module,
    loader: DataLoader[dict[str, torch.Tensor]],
    dice_metric: DiceMetric,
    dice_metric_batch: DiceMetric,
    post_trans: Compose,
    device: torch.device,
    cfg: dict[str, Any],
) -> tuple[float, float, float, float, float]:

    model.eval()
    post_label = AsDiscrete(to_onehot=5)

    for batch_data in loader:

        images: torch.Tensor = batch_data["image"].to(device, non_blocking=True)
        masks: torch.Tensor = batch_data["label"].to(device, non_blocking=True)

        with torch.amp.autocast(
            device_type=device.type,
            enabled=(device.type == "cuda"),
            dtype=torch.bfloat16
        ):
            logits = sliding_window_inference(
                inputs=images,
                predictor=model,
                **cfg["inference"]
            )

        assert isinstance(logits, torch.Tensor)
        labels = [cast(torch.Tensor, post_label(m)) for m in masks]
        outputs = [cast(torch.Tensor, post_trans(o)) for o in logits]

        dice_metric(y_pred=outputs, y=labels)
        dice_metric_batch(y_pred=outputs, y=labels)

    metric_tensor = dice_metric.aggregate()
    assert isinstance(metric_tensor, torch.Tensor)
    metric = float(metric_tensor.item())

    metric_batch = dice_metric_batch.aggregate()
    assert isinstance(metric_batch, torch.Tensor)
    metric_netc = float(metric_batch[0].item())
    metric_snfh = float(metric_batch[1].item())
    metric_et = float(metric_batch[2].item())
    metric_rc = float(metric_batch[3].item())

    dice_metric.reset()
    dice_metric_batch.reset()

    return (metric, metric_netc, metric_snfh, metric_et, metric_rc)