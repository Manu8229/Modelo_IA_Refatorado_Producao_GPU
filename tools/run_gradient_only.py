"""Run a single GRADIENT image without a real NORMAL reference.

This is useful when you only have a GRADIENT frame available.
It loads config.yaml, runs YOLO with the configured imgsz/conf/iou/max_det,
then applies the same post-filters (conf_thresholds/min_areas/defect_classes).

By default, this runner does NOT apply ROI masking (because without NORMAL
there is no reliable part mask).

Usage (PowerShell):
  python tools/run_gradient_only.py --gradient "path/to/GradientY.png" --config config.yaml

Optional:
  --apply-roi-mask  Uses a mask derived from the GRADIENT itself (not recommended).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config_loader import load_config
from detector_yolo import YOLOConfig, YOLOInspector, criar_mascara_peca


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Run inspection on a single GRADIENT image")
    p.add_argument("--gradient", required=True, help="Path to GRADIENT image")
    p.add_argument("--config", default="config.yaml", help="Path to config.yaml")
    p.add_argument(
        "--apply-roi-mask",
        action="store_true",
        help="Apply ROI mask derived from the image itself (fallback; not recommended)",
    )
    p.add_argument("--mask-threshold", type=int, default=30, help="Threshold for ROI mask")
    p.add_argument("--kernel-size", type=int, default=7, help="Kernel size for ROI mask")
    return p.parse_args()


def main() -> int:
    args = parse_args()

    grad_path = Path(args.gradient)
    if not grad_path.exists():
        raise FileNotFoundError(f"Gradient not found: {grad_path}")

    cfg = load_config(args.config)
    ycfg = YOLOConfig(
        model_path=cfg.model_path,
        class_names=cfg.class_names,
        defect_classes=cfg.defect_classes,
        conf_thresholds=cfg.conf_thresholds,
        min_areas=cfg.min_areas,
        device=cfg.device,
        img_size=cfg.img_size,
    )

    grad = cv2.imread(str(grad_path), cv2.IMREAD_GRAYSCALE)
    if grad is None:
        raise RuntimeError(f"Failed to read gradient: {grad_path}")

    roi_mask = None
    if args.apply_roi_mask:
        # Fallback only: derive a mask from the gradient (less reliable than NORMAL).
        roi_mask = criar_mascara_peca(grad, threshold=args.mask_threshold, kernel_size=args.kernel_size)

    inspector = YOLOInspector(ycfg)
    result = inspector.inspect(grad, roi_mask=roi_mask)

    print("=" * 60)
    print("GRADIENT :", str(grad_path))
    print("IMG_SIZE :", ycfg.img_size)
    print("ROI_MASK :", bool(args.apply_roi_mask))
    print("APROVADA :", result["approved"])
    print("SCORE    :", f"{result['score']:.4f}")
    print("MOTIVO   :", result["reason"])
    print("DEFEITOS :")
    for d in result["defects"]:
        print(f"  - {d.cls_name} conf={d.conf:.2f} area={d.area:.0f} bbox={d.bbox}")
    print("=" * 60)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
