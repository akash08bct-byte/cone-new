import importlib.util
import sys
import threading
import warnings
from pathlib import Path

import cv2
import joblib
import numpy as np
import torch
import torch.nn as nn
from PIL import Image
from torchvision import models, transforms


# ================= EfficientNet-B7 Feature Model ==================
class EffB7_Feature(nn.Module):
    def __init__(self):
        super().__init__()
        m = models.efficientnet_b7(weights=models.EfficientNet_B7_Weights.IMAGENET1K_V1)
        self.backbone = m.features
        self.pool = nn.AdaptiveAvgPool2d((1, 1))
        self.eval()
        for p in self.parameters():
            p.requires_grad = False

    @torch.no_grad()
    def forward(self, x):
        x = self.backbone(x)
        x = self.pool(x)
        return torch.flatten(x, 1)  # [B, 2560]


# ============ B7 + kNN Predictor ============
class B7KnnPredictor:
    def __init__(self, artifact_path, fixed_threshold: float, use_cpu: bool = False,
                 use_compile: bool = False, warmup_iters: int = 3, use_amp: bool = False):
        self.fixed_threshold = float(fixed_threshold)

        # Device / precision
        self.use_cuda = (not use_cpu) and torch.cuda.is_available()
        self.device = torch.device("cuda" if self.use_cuda else "cpu")
        # Training extracted features in fp32; keep AMP off unless you re-tune the threshold.
        self.use_amp = bool(use_amp) and self.use_cuda
        self.amp_dtype = (torch.bfloat16 if self.use_cuda and torch.cuda.is_bf16_supported()
                          else torch.float16)

        if self.use_cuda:
            torch.backends.cudnn.benchmark = True
        try:
            torch.set_float32_matmul_precision("high")
        except Exception:
            pass

        # Load artifact once
        self.artifact = joblib.load(artifact_path)
        self.img_size = int(self.artifact["img_size"])
        self.knn = self.artifact["knn"]
        self.mean = self.artifact["embed_mean"]  # (2560,)
        self.std = self.artifact["embed_std"]    # (2560,)

        # Model
        self.model = EffB7_Feature().to(self.device)
        if self.use_cuda:
            self.model = self.model.to(memory_format=torch.channels_last)

        self._eager_model = self.model
        # torch.compile needs Triton, which is not available on Windows by default
        triton_ok = sys.platform != "win32" and importlib.util.find_spec("triton") is not None
        if self.use_cuda and use_compile and triton_ok:
            try:
                self.model = torch.compile(self.model, mode="max-autotune")
            except Exception as e:
                warnings.warn(f"torch.compile failed/unsupported: {e}")
                self.model = self._eager_model

        # Preprocessing (must match training)
        self.tf = transforms.Compose([
            transforms.Resize((self.img_size, self.img_size)),
            transforms.ToTensor(),
            transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
        ])

        # Warmup (compilation is lazy, so failures show up here -> fall back to eager)
        if self.use_cuda and warmup_iters > 0:
            dummy = torch.randn(4, 3, self.img_size, self.img_size,
                                device=self.device).to(memory_format=torch.channels_last)
            try:
                self._warmup(dummy, warmup_iters)
            except Exception as e:
                warnings.warn(f"Compiled model failed, falling back to eager: {e}")
                self.model = self._eager_model
                self._warmup(dummy, warmup_iters)

    def _warmup(self, dummy, iters):
        with torch.no_grad(), torch.amp.autocast("cuda", dtype=self.amp_dtype, enabled=self.use_amp):
            for _ in range(iters):
                self.model(dummy)
        torch.cuda.synchronize()

    def _prep_one(self, bgr: np.ndarray) -> torch.Tensor:
        if bgr.ndim == 2:
            bgr = cv2.cvtColor(bgr, cv2.COLOR_GRAY2BGR)
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        return self.tf(Image.fromarray(rgb))  # CPU float32 [3,H,W]

    @torch.no_grad()
    def predict_single_from_bgr(self, bgr_img: np.ndarray, position=None, count_name=None):
        if bgr_img is None or bgr_img.size == 0:
            raise ValueError("Empty image passed to predictor")

        x = self._prep_one(bgr_img).unsqueeze(0)  # [1,3,H,W]

        if self.use_cuda:
            x = x.to(device=self.device, non_blocking=True).to(memory_format=torch.channels_last)

        with torch.amp.autocast("cuda", dtype=self.amp_dtype, enabled=self.use_amp):
            emb = self.model(x)  # [1, 2560]

        emb_np = emb.float().cpu().numpy()
        emb_z = (emb_np - self.mean) / self.std

        dists, _ = self.knn.kneighbors(emb_z, return_distance=True)
        score = round(float(dists.mean()), 2)  # was int(...), which truncated the score
        status = "GOOD" if score <= self.fixed_threshold else "BAD"
        return status, score


# ============ Cached predictor (load model once) ============
_PREDICTORS = {}
_LOCK = threading.Lock()


def get_predictor(prediction_path, threshold, use_cpu=False, use_compile=False,
                  warmup_iters=3, use_amp=False) -> B7KnnPredictor:
    key = (str(prediction_path), bool(use_cpu), bool(use_compile), bool(use_amp))
    with _LOCK:
        pred = _PREDICTORS.get(key)
        if pred is None:
            pred = B7KnnPredictor(
                artifact_path=prediction_path,
                fixed_threshold=threshold,
                use_cpu=use_cpu,
                use_compile=use_compile,
                warmup_iters=warmup_iters,
                use_amp=use_amp,
            )
            _PREDICTORS[key] = pred
        pred.fixed_threshold = float(threshold)  # threshold may change between calls
    return pred


def prediction_process(prediction_path, threshold, bgr_img, position=None, count_name=None,
                       use_cpu=False, use_compile=False, warmup_iters=3, use_amp=False):
    pred = get_predictor(prediction_path, threshold, use_cpu, use_compile, warmup_iters, use_amp)
    return pred.predict_single_from_bgr(bgr_img, position, count_name)


if __name__ == "__main__":
    from classes.split_thread import split_thread_tip
    from classes.top_threshold import read_top_threshold

    img = cv2.imread("tip_image_20260106_120856_602.bmp")
    if img is None:
        raise FileNotFoundError("Could not read test image")

    cone, tip = split_thread_tip(img)
    prediction_path = Path("ConeI_Data/models/b7_knn_artifact.joblib")
    print(prediction_process(prediction_path, read_top_threshold(), cone))
