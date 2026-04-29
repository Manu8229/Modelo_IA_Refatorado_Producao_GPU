"""Batch runner: inspect all images in a folder.

- Tries to pair each GRADIENT with a NORMAL (same prefix before '&Cam2Img.').
- If NORMAL exists and shapes match, runs the full pipeline (avaliar_par):
  - optional background removal
  - ROI mask from NORMAL (reduces background false positives)
- Otherwise, falls back to gradient-only (no ROI mask).

Outputs a CSV with one row per gradient image.

Usage (PowerShell):
  python tools/run_folder.py --gradient-dir data/images/gradient --normal-dir data/images/normal --config config.yaml
"""

from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config_loader import load_config
from detector_yolo import YOLOConfig, YOLOInspector, avaliar_par, Detection


IMG_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Run inspection on all images in a folder")
    p.add_argument("--gradient-dir", default="data/images/gradient", help="Folder with GRADIENT images")
    p.add_argument("--normal-dir", default="data/images/normal", help="Folder with NORMAL images")
    p.add_argument("--config", default="config.yaml", help="Path to config.yaml")
    p.add_argument(
        "--out-csv",
        default="data/output/batch_results.csv",
        help="CSV output path (will create parent dirs)",
    )
    return p.parse_args()


def _key_prefix_before_cam2(name: str) -> str:
    # Example:
    # 251118_144650_0000000001_&Cam2Img.GradientY.jpg
    # 251118_144650_0000000001_&Cam2Img.Normal.jpg
    token = "&Cam2Img."
    i = name.find(token)
    if i == -1:
        return Path(name).stem
    return name[:i]


def build_normal_index(normal_dir: Path) -> Dict[str, Path]:
    index: Dict[str, Path] = {}
    if not normal_dir.exists():
        return index

    for p in normal_dir.iterdir():
        if not p.is_file():
            continue
        if p.suffix.lower() not in IMG_EXTS:
            continue
        key = _key_prefix_before_cam2(p.name)
        # Prefer a file that clearly contains ".Normal" in the name
        if key in index:
            if ".Normal" in p.name and ".Normal" not in index[key].name:
                index[key] = p
        else:
            index[key] = p
    return index


def detections_to_compact(defects: List[Detection]) -> str:
    # Keep CSV human-readable.
    parts = []
    for d in defects:
        x1, y1, x2, y2 = d.bbox
        parts.append(f"{d.cls_name}:{d.conf:.2f}:{d.area:.0f}:[{x1:.0f},{y1:.0f},{x2:.0f},{y2:.0f}]")
    return " | ".join(parts)


def main() -> int:
    args = parse_args()

    gradient_dir = Path(args.gradient_dir)
    normal_dir = Path(args.normal_dir)
    out_csv = Path(args.out_csv)
    out_csv.parent.mkdir(parents=True, exist_ok=True)

    if not gradient_dir.exists():
        raise FileNotFoundError(f"gradient-dir not found: {gradient_dir}")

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

    prep = cfg.preprocessing
    remover_fundo = bool(prep.get("remover_fundo", True))
    fundo_threshold = int(prep.get("fundo_threshold", 30))
    kernel_size = int(prep.get("kernel_size", 7))
    mask_source = str(prep.get("mask_source", "gradient"))
    use_otsu = bool(prep.get("use_otsu", True))
    erode_iterations = int(prep.get("erode_iterations", 3))
    dilate_iterations = int(prep.get("dilate_iterations", 1))
    invert_gradient = bool(prep.get("invert_gradient", True))

    normal_index = build_normal_index(normal_dir)

    inspector = YOLOInspector(ycfg)

    gradient_files = sorted([p for p in gradient_dir.iterdir() if p.is_file() and p.suffix.lower() in IMG_EXTS])
    if not gradient_files:
        print(f"No images found in: {gradient_dir}")
        return 0

    rows: List[dict] = []
    approved_count = 0
    rejected_count = 0
    paired_count = 0
    fallback_count = 0

    for i, gpath in enumerate(gradient_files, 1):
        key = _key_prefix_before_cam2(gpath.name)
        npath = normal_index.get(key)

        grad = cv2.imread(str(gpath), cv2.IMREAD_GRAYSCALE)
        if grad is None:
            row = {
                "gradient": str(gpath),
                "normal": str(npath) if npath else "",
                "mode": "error",
                "approved": "",
                "score": "",
                "reason": f"Failed to read gradient",
                "defects": "",
            }
            rows.append(row)
            print(f"[{i}/{len(gradient_files)}] ERROR reading {gpath.name}")
            continue

        mode = "gradient_only"
        result = None

        if npath and npath.exists():
            normal = cv2.imread(str(npath), cv2.IMREAD_GRAYSCALE)
            if normal is not None and normal.shape[:2] == grad.shape[:2]:
                mode = "paired"
                paired_count += 1
                result = avaliar_par(
                    inspector,
                    normal,
                    grad,
                    remover_fundo=remover_fundo,
                    fundo_threshold=fundo_threshold,
                    kernel_size=kernel_size,
                    mask_source=mask_source,
                    use_otsu=use_otsu,
                    erode_iterations=erode_iterations,
                    dilate_iterations=dilate_iterations,
                    invert_gradient=invert_gradient,
                )
            else:
                mode = "gradient_only"
                fallback_count += 1
        else:
            fallback_count += 1

        if result is None:
            result = inspector.inspect(grad, roi_mask=None)

        approved = bool(result["approved"])
        if approved:
            approved_count += 1
        else:
            rejected_count += 1

        defects = result.get("defects", [])
        row = {
            "gradient": str(gpath),
            "normal": str(npath) if (npath and npath.exists()) else "",
            "mode": mode,
            "approved": approved,
            "score": f"{float(result['score']):.4f}",
            "reason": result.get("reason", ""),
            "defects": detections_to_compact(defects),
        }
        rows.append(row)

        print(
            f"[{i}/{len(gradient_files)}] {gpath.name} -> {'OK' if approved else 'REPROVADA'}"
            f" ({mode})"
        )

    with out_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["gradient", "normal", "mode", "approved", "score", "reason", "defects"],
        )
        w.writeheader()
        w.writerows(rows)

    print("=" * 60)
    print(f"Total images : {len(gradient_files)}")
    print(f"Paired       : {paired_count}")
    print(f"Gradient-only: {fallback_count}")
    print(f"Approved     : {approved_count}")
    print(f"Rejected     : {rejected_count}")
    print(f"CSV          : {out_csv}")
    print("=" * 60)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
