#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""tools/check_poro_in_model.py

Checa se o modelo atual está realmente detectando PORO nas imagens que possuem
anotação de PORO (classe 0) no dataset.

Isso ajuda a responder a pergunta: "o sistema não detecta poros".
- Se o modelo não retornar praticamente nenhuma detecção de poro mesmo com conf baixo,
  a causa é: modelo foi treinado sem poro (ou sem labels de poro no TXT).

Uso:
  python tools/check_poro_in_model.py --max 50
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def label_has_poro(txt_path: Path) -> bool:
    if not txt_path.exists():
        return False
    for line in txt_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        if line.split()[0] == "0":
            return True
    return False


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=200, help="máximo de imagens com poro para testar")
    ap.add_argument("--raw-conf", type=float, default=0.05, help="conf mínima para contar poros nas detecções brutas")
    ap.add_argument(
        "--infer-conf",
        type=float,
        default=None,
        help="override do conf do YOLO na inferência (pré-filtro). Se omitido, usa config.yaml.",
    )
    args = ap.parse_args()

    labels_dir = PROJECT_ROOT / "dataset" / "train" / "labels"
    images_dir = PROJECT_ROOT / "dataset" / "train" / "images"

    poro_txts = [p for p in labels_dir.glob("*.txt") if label_has_poro(p)]
    poro_txts = poro_txts[: args.max]

    print(f"[check_poro] arquivos com poro (train): {len(poro_txts)}")
    if not poro_txts:
        return

    # Imports pesados (ultralytics/torch) só depois de sabermos que vale a pena rodar.
    import cv2
    from config_loader import ConfigLoader
    from detector_yolo import YOLOConfig, YOLOInspector

    cfg = ConfigLoader()
    ycfg = YOLOConfig(
        model_path=cfg.model_path,
        class_names=cfg.class_names,
        defect_classes=cfg.defect_classes,
        conf_thresholds=cfg.conf_thresholds,
        min_areas=cfg.min_areas,
        device=cfg.device,
        img_size=cfg.img_size,
        infer_conf=cfg.infer_conf if args.infer_conf is None else float(args.infer_conf),
    )

    if args.raw_conf < ycfg.infer_conf:
        print(
            f"[check_poro] AVISO: --raw-conf ({args.raw_conf}) < infer_conf ({ycfg.infer_conf}). "
            "O YOLO já filtra abaixo de infer_conf.",
        )
    inspector = YOLOInspector(ycfg)
    model_names = getattr(inspector.model, "names", None)
    if model_names is not None:
        print(f"[check_poro] model.names: {model_names}")

    total = 0
    any_poro_raw = 0
    any_poro_defect = 0
    max_raw_conf_seen = 0.0
    raw_class_counts: dict[str, int] = {}

    def find_image_path(stem: str) -> Path | None:
        candidates = []
        for ext in (".png", ".jpg", ".jpeg", ".bmp"):
            p = images_dir / f"{stem}{ext}"
            if p.exists():
                candidates.append(p)
        if candidates:
            return candidates[0]

        # fallback: qualquer extensão
        any_match = list(images_dir.glob(f"{stem}.*"))
        return any_match[0] if any_match else None

    for txt in poro_txts:
        img_path = find_image_path(txt.stem)
        if not img_path:
            continue

        img = cv2.imread(str(img_path))
        if img is None:
            continue

        total += 1
        res = inspector.inspect(img)

        # Detecções brutas (pré-filtro por classe/área/thresholds)
        raw_over = [d for d in res["detections"] if d.conf >= args.raw_conf]
        for d in raw_over:
            raw_class_counts[d.cls_name] = raw_class_counts.get(d.cls_name, 0) + 1

        raw = [d for d in raw_over if d.cls_name == "poro"]
        if raw:
            any_poro_raw += 1
            max_raw_conf_seen = max(max_raw_conf_seen, max(d.conf for d in raw))

        # Defeitos finais (pós-filtro)
        defects = [d for d in res["defects"] if d.cls_name == "poro"]
        if defects:
            any_poro_defect += 1

    print(f"[check_poro] imagens testadas: {total}")
    print(f"[check_poro] com poro nas detecções BRUTAS (conf>={args.raw_conf}): {any_poro_raw}/{total}")
    print(f"[check_poro] com poro nos DEFEITOS finais: {any_poro_defect}/{total}")
    print(f"[check_poro] maior conf raw de poro visto: {max_raw_conf_seen:.3f}")
    if raw_class_counts:
        top = sorted(raw_class_counts.items(), key=lambda kv: kv[1], reverse=True)[:10]
        print(f"[check_poro] top classes raw (conf>={args.raw_conf}): {top}")


if __name__ == "__main__":
    main()
