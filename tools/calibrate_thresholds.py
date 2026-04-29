r"""Calibra thresholds de confiança por classe para reduzir falsos positivos.

Estratégia:
- Roda o modelo uma única vez no dataset com conf bem baixo (`infer_conf`),
  guardando todas as predições.
- Para cada classe, varre thresholds (0.05..0.95) e calcula (precisão/recall/F1)
  por IoU.
- Escolhe o threshold por objetivo:
  - f1 (default): maximiza F1
  - precision: maximiza precisão com recall >= --min-recall

Uso (Windows/cmd):
  python tools\calibrate_thresholds.py --images dataset\train\images --labels dataset\train\labels --write

Isso NÃO altera pesos do modelo; apenas sugere/atualiza `confidence_thresholds`.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Tuple, Optional

import cv2
import yaml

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
    p.add_argument("--ext", type=str, default=".png")
    p.add_argument("--imgsz", type=int, default=None)
    p.add_argument("--iou", type=float, default=0.5)
    p.add_argument("--objective", choices=["f1", "precision"], default="f1")
    p.add_argument("--min-recall", type=float, default=0.80)
    p.add_argument("--step", type=float, default=0.05)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--write", action="store_true", help="Escreve thresholds sugeridos no config.yaml")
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


def greedy_match(pred: List[Box], gt: List[Box], iou_thr: float) -> Tuple[int, int, int]:
    tp = 0
    fp = 0
    fn = 0
    gt_used = [False] * len(gt)

    for p in sorted(pred, key=lambda b: b.conf, reverse=True):
        best_iou = 0.0
        best_j: Optional[int] = None
        for j, g in enumerate(gt):
            if gt_used[j] or g.cls_id != p.cls_id:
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

    for used in gt_used:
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

    # Rodar com conf baixo para capturar tudo; thresholds finais ficam por conta do sweep.
    yolo_config = YOLOConfig(
        model_path=cfg.model_path,
        class_names=cfg.class_names,
        defect_classes=cfg.defect_classes,
        conf_thresholds=cfg.conf_thresholds,
        min_areas=cfg.min_areas,
        device=cfg.device,
        img_size=imgsz,
        infer_conf=0.01,
        infer_iou=0.7,
        infer_max_det=300,
    )
    inspector = YOLOInspector(yolo_config)

    image_paths = sorted([p for p in images_dir.glob(f"*{args.ext}")])
    if args.limit and args.limit > 0:
        image_paths = image_paths[: args.limit]

    # Cache predições brutas (sem filtro por conf_thresholds)
    all_preds_by_img: Dict[str, List[Box]] = {}
    all_gt_by_img: Dict[str, List[Box]] = {}

    for idx, img_path in enumerate(image_paths, 1):
        img = cv2.imread(str(img_path), cv2.IMREAD_COLOR)
        if img is None:
            continue
        h, w = img.shape[:2]
        gt = load_gt(labels_dir / (img_path.stem + ".txt"), w, h)
        all_gt_by_img[img_path.name] = gt

        # Predição bruta via ultralytics (sem filtro final)
        results = inspector.model(
            img,
            imgsz=imgsz,
            conf=yolo_config.infer_conf,
            iou=yolo_config.infer_iou,
            max_det=yolo_config.infer_max_det,
            verbose=False,
        )
        preds: List[Box] = []
        if results and len(results) > 0 and results[0].boxes is not None:
            boxes = results[0].boxes
            for i in range(len(boxes)):
                cls_id = int(boxes.cls[i].item())
                conf = float(boxes.conf[i].item())
                x1, y1, x2, y2 = boxes.xyxy[i].tolist()
                preds.append(Box(cls_id=cls_id, conf=conf, xyxy=(x1, y1, x2, y2)))
        all_preds_by_img[img_path.name] = preds

        if idx % 25 == 0:
            print(f"[{idx}/{len(image_paths)}] inferidas...")

    thresholds_out: Dict[str, float] = {}

    print("\n=== CALIBRAÇÃO POR CLASSE (IoU>=%.2f) ===" % args.iou)

    for cid, cls_name in enumerate(cfg.class_names):
        # Construir listas por classe
        preds_all: List[Box] = []
        gt_all: List[Box] = []
        for name in all_preds_by_img.keys():
            preds_all.extend([b for b in all_preds_by_img[name] if b.cls_id == cid])
            gt_all.extend([b for b in all_gt_by_img.get(name, []) if b.cls_id == cid])

        if not preds_all and not gt_all:
            continue

        best_thr = cfg.conf_thresholds.get(cls_name, 0.5)
        best_score = -1.0
        best_prec = 0.0
        best_rec = 0.0

        thr = 0.05
        while thr <= 0.95 + 1e-9:
            # Filtrar por threshold e manter por imagem para matching correto
            tp = fp = fn = 0
            for name in all_preds_by_img.keys():
                pred_img = [b for b in all_preds_by_img[name] if b.cls_id == cid and b.conf >= thr]
                gt_img = [b for b in all_gt_by_img.get(name, []) if b.cls_id == cid]
                tpi, fpi, fni = greedy_match(pred_img, gt_img, args.iou)
                tp += tpi
                fp += fpi
                fn += fni

            prec = safe_div(tp, tp + fp)
            rec = safe_div(tp, tp + fn)
            f1 = safe_div(2 * prec * rec, prec + rec)

            if args.objective == "f1":
                score = f1
                ok = True
            else:
                # objective == precision
                ok = rec >= args.min_recall
                score = prec if ok else -1.0

            if ok and score > best_score:
                best_score = score
                best_thr = thr
                best_prec = prec
                best_rec = rec

            thr += args.step

        thresholds_out[cls_name] = float(round(best_thr, 2))
        metric_name = "F1" if args.objective == "f1" else "prec"
        print(f"- {cls_name}: thr={best_thr:.2f}  prec={best_prec:.3f} rec={best_rec:.3f}  ({metric_name}={best_score:.3f})")

    if args.write:
        # Atualizar config.yaml mantendo demais chaves
        config_path = Path("config.yaml")
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        raw.setdefault("confidence_thresholds", {})

        # Mantém o default atual e sobrescreve por classe
        for k, v in thresholds_out.items():
            raw["confidence_thresholds"][k] = v

        config_path.write_text(yaml.safe_dump(raw, sort_keys=False, allow_unicode=True), encoding="utf-8")
        print("\n✅ `config.yaml` atualizado com thresholds sugeridos em `confidence_thresholds`.\n")
    else:
        print("\nSugestão (cole em config.yaml -> confidence_thresholds):")
        print(yaml.safe_dump(thresholds_out, sort_keys=False, allow_unicode=True))


if __name__ == "__main__":
    main()
