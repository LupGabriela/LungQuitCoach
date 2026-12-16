"""Chest X-ray scores with TorchXRayVision (optional dependency).

Uses the DenseNet-121 "all" model and the preprocessing from the official
TorchXRayVision README: grayscale image normalised to [-1024, 1024], centre crop,
resize to 224x224. Outputs are model SCORES, not calibrated probabilities, and
are never shown as "% chance".
"""
from __future__ import annotations

import functools

import numpy as np

from ..schemas import NOT_NAMED

# For the "all" weights the library rescales every output so that the authors' operating
# threshold sits at 0.5 (op_norm in torchxrayvision/models.py). Still a score, not a probability.
FLAG_THRESHOLD = 0.5
# Design choice: scores this close to the threshold are "uncertain" and never named. E4 showed
# that a small brightness, contrast, JPEG or rotation change moves many scores across 0.5.
UNCERTAIN_MARGIN = 0.05


def available() -> bool:
    try:
        import torchxrayvision  # noqa: F401
        return True
    except Exception:
        return False


@functools.lru_cache(maxsize=1)
def _model():
    import torchxrayvision as xrv
    m = xrv.models.DenseNet(weights="densenet121-res224-all")
    m.eval()
    return m


def preprocess(img: np.ndarray) -> np.ndarray:
    """img: 2-D uint8 grayscale (or HxWx3) array -> 1x224x224 float32."""
    import torchvision
    import torchxrayvision as xrv
    if img.ndim == 3:
        img = img.mean(axis=2)
    x = xrv.datasets.normalize(img.astype(np.float32), 255)
    x = x[None, ...]
    tf = torchvision.transforms.Compose([xrv.datasets.XRayCenterCrop(),
                                         xrv.datasets.XRayResizer(224)])
    return tf(x)


def scores(img: np.ndarray) -> dict[str, float]:
    import torch
    m = _model()
    x = torch.from_numpy(preprocess(img))[None, ...]
    with torch.no_grad():
        out = m(x)[0].numpy()
    return {name: float(s) for name, s in zip(m.pathologies, out) if name}


def flagged(sc: dict[str, float], threshold: float = FLAG_THRESHOLD) -> tuple[list[str], list[str]]:
    """Plain split at the threshold (used by the experiments)."""
    yes = sorted(k for k, s in sc.items() if s >= threshold)
    no = sorted(k for k, s in sc.items() if s < threshold)
    return yes, no


def for_explanation(sc: dict[str, float]) -> dict:
    """What the explanation may say about the X-ray: only labels clearly above or below the
    threshold, never the NOT_NAMED ones, and whether a doctor should look at the image."""
    lo, hi = FLAG_THRESHOLD - UNCERTAIN_MARGIN, FLAG_THRESHOLD + UNCERTAIN_MARGIN
    named = {k: s for k, s in sc.items() if k not in NOT_NAMED}
    return {"provided": True,
            "flagged": sorted(k for k, s in named.items() if s >= hi),
            "not_flagged": sorted(k for k, s in named.items() if s < lo),
            "doctor_check": any(s >= lo for s in sc.values())}
