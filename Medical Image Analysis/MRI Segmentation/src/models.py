from __future__ import annotations

from monai.networks.nets import SegResNet, UNet
from typing import Any

import torch

MODEL_REGISTRY: dict[str, type[torch.nn.Module]] = {
    "segresnet": SegResNet,
    "unet": UNet,
}

def build_model(cfg: dict[str, Any]) -> torch.nn.Module:
    model_cfg = cfg["model"]
    name = model_cfg["name"]
    return MODEL_REGISTRY[name](**model_cfg[name])
