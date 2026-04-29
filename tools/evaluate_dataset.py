r"""Avalia falsos positivos/negativos no dataset anotado (formato YOLO).

Uso (Windows/cmd):
  python tools\evaluate_dataset.py --images dataset\train\images --labels dataset\train\labels

Por padrão:
- Se não existir arquivo .txt para uma imagem, assume GT vazio (peça OK).
- Usa o pipeline atual (`YOLOInspector.inspect`) para medir o que o sistema de fato reprova.

Saída:
- Métricas por classe (TP/FP/FN, precisão, recall)
- Métrica de decisão (aprova/reprova) vs GT (tem defeito?)
- Top imagens com mais FP
"""

from __future__ import annotations

import sys

import argparse
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Tuple, Optional

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config_loader import ConfigLoader
from detector_yolo import YOLOConfig, YOLOInspector


@dataclass
class Box:
    cls_id: int
    conf: float
    xyxy: Tuple[float, float, float, float]


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--images", type=str, required=True)
    p.add_argument("--labels", type=str, required=True)
    p.add_argument("--imgsz", type=int, default=None, help="Sobrescreve model.img_size")
    p.add_argument("--limit", type=int, default=0, help="0 = sem limite")
    p.add_argument("--iou", type=float, default=0.5)
    p.add_argument("--ext", type=str, default=".png", help="Extensão principal (ex.: .png)")
    p.add_argument("--use-bgr", action="store_true", help="Carregar em BGR (default: grayscale)")
    return p.parse_args()


def yolo_txt_to_xyxy(line: str, w: int, h: int) -> Tuple[int, Tuple[float, float, float, float]]:
    parts = line.strip().split()
    cls_id = int(float(parts[0]))
    xc = float(parts[1]) * w
    yc = float(parts[2]) * h
    bw = float(parts[3]) * w
    bh = float(parts[4]) * h
    x1 = xc - bw / 2.0
    y1 = yc - bh / 2.0
    x2 = xc + bw / 2.0
    y2 = yc + bh / 2.0
    return cls_id, (x1, y1, x2, y2)


def iou_xyxy(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float]) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b

    ix1 = max(ax1, bx1)
    iy1 = max(ay1, by1)
    ix2 = min(ax2, bx2)
    iy2 = min(ay2, by2)

    iw = max(0.0, ix2 - ix1)
    ih = max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0

    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    denom = area_a + area_b - inter
    return float(inter / denom) if denom > 0 else 0.0


def load_gt(label_path: Path, w: int, h: int) -> List[Box]:
    if not label_path.exists():
        return []
    out: List[Box] = []
    for line in label_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        cls_id, xyxy = yolo_txt_to_xyxy(line, w, h)
        out.append(Box(cls_id=cls_id, conf=1.0, xyxy=xyxy))
    return out


def match_and_count(pred: List[Box], gt: List[Box], iou_thr: float) -> Tuple[int, int, int]:
    # Greedy matching per class
    tp = 0
    fp = 0
    fn = 0

    gt_used = [False] * len(gt)

    for p in pred:
        best_iou = 0.0
        best_j: Optional[int] = None
        for j, g in enumerate(gt):
            if gt_used[j]:
                continue
            if g.cls_id != p.cls_id:
                continue
            v = iou_xyxy(p.xyxy, g.xyxy)
            if v > best_iou:
                best_iou = v
                best_j = j
        if best_j is not None and best_iou >= iou_thr:
            tp += 1
            gt_used[best_j] = True
        else:
            fp += 1

    for j, used in enumerate(gt_used):
        if not used:
            fn += 1

    return tp, fp, fn


def safe_div(a: float, b: float) -> float:
    return float(a / b) if b else 0.0


def main() -> None:
    args = parse_args()

    images_dir = Path(args.images)
    labels_dir = Path(args.labels)

    cfg = ConfigLoader("config.yaml")
    imgsz = int(args.imgsz or cfg.img_size)

    yolo_config = YOLOConfig(
        model_path=cfg.model_path,
        class_names=cfg.class_names,
        defect_classes=cfg.defect_classes,
        conf_thresholds=cfg.conf_thresholds,
        min_areas=cfg.min_areas,
        device=cfg.device,
        img_size=imgsz,
    )
    inspector = YOLOInspector(yolo_config)

    image_paths = sorted([p for p in images_dir.glob(f"*{args.ext}")])
    if args.limit and args.limit > 0:
        image_paths = image_paths[: args.limit]

    # Metrics
    per_class: Dict[int, Dict[str, int]] = {}
    decision = {"tp": 0, "fp": 0, "tn": 0, "fn": 0}
    fp_images: List[Tuple[str, int]] = []

    for idx, img_path in enumerate(image_paths, 1):
        img = cv2.imread(str(img_path), cv2.IMREAD_COLOR if args.use_bgr else cv2.IMREAD_GRAYSCALE)
        if img is None:
            continue
        h, w = img.shape[:2]
        label_path = labels_dir / (img_path.stem + ".txt")
        gt = load_gt(label_path, w, h)

        result = inspector.inspect(img)
        preds_det = result.get("defects", [])

        pred_boxes: List[Box] = []
        for d in preds_det:
            # `Detection` do sistema
            pred_boxes.append(Box(cls_id=int(d.cls_id), conf=float(d.conf), xyxy=tuple(d.bbox)))

        # Match and accumulate per class
        # (contagem por classe com base no TP/FP/FN daquela classe)
        all_cls = set([b.cls_id for b in pred_boxes] + [b.cls_id for b in gt])
        total_fp_this_img = 0
        for cid in all_cls:
            pred_c = [b for b in pred_boxes if b.cls_id == cid]
            gt_c = [b for b in gt if b.cls_id == cid]
            tp, fp, fn = match_and_count(pred_c, gt_c, args.iou)
            total_fp_this_img += fp
            m = per_class.setdefault(cid, {"tp": 0, "fp": 0, "fn": 0})
            m["tp"] += tp
            m["fp"] += fp
            m["fn"] += fn

        if total_fp_this_img > 0:
            fp_images.append((img_path.name, total_fp_this_img))

        # Decision metric (aprovar = GT vazio)
        gt_has_defect = len(gt) > 0
        pred_reject = bool(result.get("approved") is False)
        if gt_has_defect and pred_reject:
            decision["tp"] += 1
        elif gt_has_defect and not pred_reject:
            decision["fn"] += 1
        elif (not gt_has_defect) and pred_reject:
            decision["fp"] += 1
        else:
            decision["tn"] += 1

        if idx % 25 == 0:
            print(f"[{idx}/{len(image_paths)}] avaliadas...")

    print("\n=== MÉTRICAS POR CLASSE (IoU>=%.2f) ===" % args.iou)
    for cid, m in sorted(per_class.items()):
        name = cfg.class_names[cid] if 0 <= cid < len(cfg.class_names) else str(cid)
        tp = m["tp"]
        fp = m["fp"]
        fn = m["fn"]
        prec = safe_div(tp, tp + fp)
        rec = safe_div(tp, tp + fn)
        print(f"- {cid}:{name}: TP={tp} FP={fp} FN={fn}  prec={prec:.3f} rec={rec:.3f}")

    print("\n=== MÉTRICA DE DECISÃO (reprovar se há defeito) ===")
    tp = decision["tp"]
    fp = decision["fp"]
    tn = decision["tn"]
    fn = decision["fn"]
    prec = safe_div(tp, tp + fp)  # precisão de reprovação
    rec = safe_div(tp, tp + fn)   # recall de reprovação
    acc = safe_div(tp + tn, tp + tn + fp + fn)
    print(f"TP={tp} FP={fp} TN={tn} FN={fn}  prec={prec:.3f} rec={rec:.3f} acc={acc:.3f}")

    fp_images.sort(key=lambda x: x[1], reverse=True)
    print("\n=== TOP 20 IMAGENS COM MAIS FPs ===")
    for name, nfp in fp_images[:20]:
        print(f"- {name}: FP={nfp}")


if __name__ == "__main__":
    main()
