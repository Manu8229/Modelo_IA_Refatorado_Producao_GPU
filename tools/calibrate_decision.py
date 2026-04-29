r"""Calibra o *nível de decisão* (aprovar/reprovar) para reduzir falsos positivos.

Motivação:
- No projeto, o que importa é reprovar quando há defeito.
- Confusão de classe (ex.: sujeira vs amassado) não deveria quebrar a decisão.
- Em produção, falso positivo = reprovar peça boa.

Estratégia:
- Usa o dataset anotado como referência.
  - Se não existir label (.txt) ou estiver vazio -> peça OK (GT negativa)
  - Se existir label não-vazio -> peça com defeito (GT positiva)
- Roda o modelo uma vez com conf baixo (0.01) e guarda todas as boxes.
- Varre um multiplicador global `m` aplicado nos thresholds do `config.yaml`:
  conf_min_efetiva = conf_thresholds[classe] * m
- Escolhe o menor `m` que atinge uma precisão mínima de reprovação (menos FPs)
  e depois maximiza o recall.

Uso (Windows/cmd):
  python tools\calibrate_decision.py --images dataset\train\images --labels dataset\train\labels

Exemplos:
  # Força alta precisão (menos falsos positivos)
  python tools\calibrate_decision.py --images dataset\train\images --labels dataset\train\labels --min-precision 0.99

  # Escreve thresholds escalados no config.yaml (cuidado: sobrescreve por classe)
  python tools\calibrate_decision.py --images dataset\train\images --labels dataset\train\labels --min-precision 0.99 --write
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config_loader import ConfigLoader
from detector_yolo import YOLOConfig, YOLOInspector


@dataclass
class Pred:
    cls_id: int
    cls_name: str
    conf: float
    area: float


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--images", type=str, required=True)
    p.add_argument("--labels", type=str, required=True)
    p.add_argument("--ext", type=str, default=".png")
    p.add_argument("--imgsz", type=int, default=None)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--min-precision", type=float, default=0.98)
    p.add_argument("--m-start", type=float, default=0.80)
    p.add_argument("--m-end", type=float, default=2.00)
    p.add_argument("--m-step", type=float, default=0.05)
    p.add_argument("--write", action="store_true")
    return p.parse_args()


def safe_div(a: float, b: float) -> float:
    return float(a / b) if b else 0.0


def load_is_defective(label_path: Path) -> bool:
    if not label_path.exists():
        return False
    txt = label_path.read_text(encoding="utf-8").strip()
    return bool(txt)


def main() -> None:
    args = parse_args()

    images_dir = Path(args.images)
    labels_dir = Path(args.labels)

    cfg = ConfigLoader("config.yaml")
    imgsz = int(args.imgsz or cfg.img_size)

    ycfg = YOLOConfig(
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
    inspector = YOLOInspector(ycfg)

    image_paths = sorted(images_dir.glob(f"*{args.ext}"))
    if args.limit and args.limit > 0:
        image_paths = image_paths[: args.limit]

    # Cache predições (sem aplicar conf_thresholds do config)
    gt_is_def: Dict[str, bool] = {}
    preds_by_img: Dict[str, List[Pred]] = {}

    for idx, img_path in enumerate(image_paths, 1):
        img = cv2.imread(str(img_path))
        if img is None:
            continue

        gt_is_def[img_path.name] = load_is_defective(labels_dir / (img_path.stem + ".txt"))

        results = inspector.model(
            img,
            imgsz=imgsz,
            conf=ycfg.infer_conf,
            iou=ycfg.infer_iou,
            max_det=ycfg.infer_max_det,
            verbose=False,
        )

        preds: List[Pred] = []
        if results and len(results) > 0 and results[0].boxes is not None:
            boxes = results[0].boxes
            for i in range(len(boxes)):
                cid = int(boxes.cls[i].item())
                conf = float(boxes.conf[i].item())
                x1, y1, x2, y2 = boxes.xyxy[i].tolist()
                area = max(0.0, (x2 - x1) * (y2 - y1))
                cname = cfg.class_names[cid] if 0 <= cid < len(cfg.class_names) else f"class_{cid}"
                preds.append(Pred(cls_id=cid, cls_name=cname, conf=conf, area=area))
        preds_by_img[img_path.name] = preds

        if idx % 50 == 0:
            print(f"[{idx}/{len(image_paths)}] inferidas...")

    best_m = None
    best_rec = -1.0
    best_prec = -1.0

    m = args.m_start
    while m <= args.m_end + 1e-9:
        tp = fp = tn = fn = 0
        for name, preds in preds_by_img.items():
            # regra de decisão: reprova se existe qualquer predição que passe filtros
            reject = False
            for p in preds:
                if p.cls_name not in cfg.defect_classes:
                    continue
                conf_min = cfg.conf_thresholds.get(p.cls_name, 0.5) * m
                area_min = cfg.min_areas.get(p.cls_name, 0.0)
                if p.conf >= conf_min and p.area >= area_min:
                    reject = True
                    break

            gt_def = gt_is_def.get(name, False)
            if gt_def and reject:
                tp += 1
            elif gt_def and not reject:
                fn += 1
            elif (not gt_def) and reject:
                fp += 1
            else:
                tn += 1

        prec = safe_div(tp, tp + fp)
        rec = safe_div(tp, tp + fn)

        if prec >= args.min_precision:
            if rec > best_rec or (rec == best_rec and prec > best_prec):
                best_m = m
                best_rec = rec
                best_prec = prec

        m += args.m_step

    if best_m is None:
        print("Não foi possível atingir a precisão mínima com o intervalo de m fornecido.")
        print("Tente reduzir --min-precision ou aumentar --m-end.")
        return

    print("\n=== RESULTADO ===")
    print(f"m escolhido: {best_m:.2f}")
    print(f"precisão de reprovação: {best_prec:.3f}")
    print(f"recall de reprovação: {best_rec:.3f}")

    # Gerar thresholds escalados
    scaled: Dict[str, float] = {}
    for cls_name in cfg.class_names:
        scaled[cls_name] = float(round(cfg.conf_thresholds.get(cls_name, 0.5) * best_m, 2))

    print("\nconfidence_thresholds sugeridos (por classe):")
    print(yaml.safe_dump(scaled, sort_keys=False, allow_unicode=True))

    if args.write:
        config_path = Path("config.yaml")
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        raw.setdefault("confidence_thresholds", {})
        for k, v in scaled.items():
            raw["confidence_thresholds"][k] = v
        config_path.write_text(yaml.safe_dump(raw, sort_keys=False, allow_unicode=True), encoding="utf-8")
        print("✅ `config.yaml` atualizado.")


if __name__ == "__main__":
    main()
