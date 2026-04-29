#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""tools/sync_poros_from_labelme_json.py

Sincroniza anotações de PORO (LabelMe JSON) para labels YOLO TXT existentes.

Problema que resolve:
- Muitas anotações de poro foram feitas como `shape_type: point` no LabelMe.
- Os arquivos YOLO `.txt` correspondentes ficaram vazios (por falta de conversão).

Este script:
- Lê `dataset/**/labels/*.json`
- Extrai somente shapes cujo label é poro (aceita "Poro", "poro", "porosidade", etc.)
- Converte point -> bbox pequeno (pad_px)
- Acrescenta as linhas classe 0 no `.txt` correspondente sem apagar as outras classes.
- Evita duplicar poros já presentes no `.txt` (comparando centro).

Uso:
    python tools/sync_poros_from_labelme_json.py

Opcional:
    python tools/sync_poros_from_labelme_json.py --pad 8
"""

from __future__ import annotations

import argparse
import json
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Tuple


PORO_CLASS_ID = 0


def _normalize_label(raw: str) -> str:
    s = (raw or "").strip().lower()
    s = "".join(
        ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch)
    )
    s = s.replace("-", "_").replace(" ", "_")
    while "__" in s:
        s = s.replace("__", "_")
    return s


def _is_poro_label(raw: str) -> bool:
    key = _normalize_label(raw)
    return key in {"poro", "poros", "porosidade"}


def _bbox_from_shape(shape: dict, pad_px: float) -> Optional[Tuple[float, float, float, float]]:
    shape_type = (shape.get("shape_type") or "").strip().lower()
    points = shape.get("points") or []

    if shape_type == "point" and len(points) >= 1:
        x, y = points[0]
        return x - pad_px, y - pad_px, x + pad_px, y + pad_px

    if shape_type == "rectangle" and len(points) >= 2:
        (x1, y1), (x2, y2) = points[0], points[1]
        return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)

    if shape_type in {"polygon", "linestrip"} and len(points) >= 2:
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        return min(xs), min(ys), max(xs), max(ys)

    if shape_type == "circle" and len(points) >= 2:
        (cx, cy), (px, py) = points[0], points[1]
        r = ((cx - px) ** 2 + (cy - py) ** 2) ** 0.5
        return cx - r, cy - r, cx + r, cy + r

    return None


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _yolo_line_from_bbox(
    class_id: int,
    bbox: Tuple[float, float, float, float],
    img_w: int,
    img_h: int,
) -> Optional[str]:
    x1, y1, x2, y2 = bbox
    x1, x2 = min(x1, x2), max(x1, x2)
    y1, y2 = min(y1, y2), max(y1, y2)

    x1 = _clamp(x1, 0.0, float(img_w))
    x2 = _clamp(x2, 0.0, float(img_w))
    y1 = _clamp(y1, 0.0, float(img_h))
    y2 = _clamp(y2, 0.0, float(img_h))

    w = x2 - x1
    h = y2 - y1
    if w <= 1.0 or h <= 1.0:
        return None

    x_center = ((x1 + x2) / 2.0) / img_w
    y_center = ((y1 + y2) / 2.0) / img_h
    width = w / img_w
    height = h / img_h

    x_center = _clamp(x_center, 0.0, 1.0)
    y_center = _clamp(y_center, 0.0, 1.0)
    width = _clamp(width, 0.0, 1.0)
    height = _clamp(height, 0.0, 1.0)

    return f"{class_id} {x_center:.6f} {y_center:.6f} {width:.6f} {height:.6f}"


@dataclass
class Stats:
    json_files: int = 0
    poro_shapes: int = 0
    poro_lines_added: int = 0
    txt_files_written: int = 0


def _parse_existing_poro_centers(lines: List[str]) -> List[Tuple[float, float]]:
    centers: List[Tuple[float, float]] = []
    for line in lines:
        parts = line.strip().split()
        if len(parts) != 5:
            continue
        if parts[0] != str(PORO_CLASS_ID):
            continue
        try:
            xc = float(parts[1])
            yc = float(parts[2])
        except ValueError:
            continue
        centers.append((xc, yc))
    return centers


def _is_duplicate_center(existing: List[Tuple[float, float]], cand: Tuple[float, float], eps: float) -> bool:
    cx, cy = cand
    for ex, ey in existing:
        if abs(ex - cx) <= eps and abs(ey - cy) <= eps:
            return True
    return False


def sync_dir(labels_dir: Path, pad_px: float, eps: float) -> Stats:
    stats = Stats()
    if not labels_dir.exists():
        return stats

    for json_path in labels_dir.glob("*.json"):
        stats.json_files += 1
        try:
            data = json.loads(json_path.read_text(encoding="utf-8"))
        except Exception:
            continue

        img_w = data.get("imageWidth")
        img_h = data.get("imageHeight")
        if not img_w or not img_h:
            # Não temos dimensão: não converte para evitar TXT errado.
            continue

        poro_lines: List[str] = []
        for shape in data.get("shapes", []):
            label = shape.get("label", "")
            if not _is_poro_label(label):
                continue
            stats.poro_shapes += 1

            bbox = _bbox_from_shape(shape, pad_px=pad_px)
            if bbox is None:
                continue

            line = _yolo_line_from_bbox(PORO_CLASS_ID, bbox, int(img_w), int(img_h))
            if line:
                poro_lines.append(line)

        if not poro_lines:
            continue

        txt_path = labels_dir / f"{json_path.stem}.txt"
        existing_lines: List[str] = []
        if txt_path.exists():
            existing_lines = [ln for ln in txt_path.read_text(encoding="utf-8").splitlines() if ln.strip()]

        existing_centers = _parse_existing_poro_centers(existing_lines)

        added = 0
        for line in poro_lines:
            parts = line.split()
            cx, cy = float(parts[1]), float(parts[2])
            if _is_duplicate_center(existing_centers, (cx, cy), eps=eps):
                continue
            existing_lines.append(line)
            existing_centers.append((cx, cy))
            added += 1

        if added > 0:
            txt_path.write_text("\n".join(existing_lines) + "\n", encoding="utf-8")
            stats.poro_lines_added += added
            stats.txt_files_written += 1

    return stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pad", type=float, default=6.0, help="Padding (px) ao redor do point para virar bbox")
    ap.add_argument("--eps", type=float, default=0.002, help="Tolerância para evitar duplicatas (no espaço normalizado)")
    args = ap.parse_args()

    root = Path(__file__).resolve().parents[1]
    train_labels = root / "dataset" / "train" / "labels"
    val_labels = root / "dataset" / "val" / "labels"

    st_train = sync_dir(train_labels, pad_px=args.pad, eps=args.eps)
    st_val = sync_dir(val_labels, pad_px=args.pad, eps=args.eps)

    print("[sync_poros] Concluído")
    print(f"  Train JSON: {st_train.json_files} | poro_shapes: {st_train.poro_shapes} | poro_lines_added: {st_train.poro_lines_added} | txt_written: {st_train.txt_files_written}")
    print(f"  Val   JSON: {st_val.json_files} | poro_shapes: {st_val.poro_shapes} | poro_lines_added: {st_val.poro_lines_added} | txt_written: {st_val.txt_files_written}")


if __name__ == "__main__":
    main()
