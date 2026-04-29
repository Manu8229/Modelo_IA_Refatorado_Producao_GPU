#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""tools/resize_poro_boxes.py

Ajusta o tamanho das bboxes da classe 0 (poro) nos labels YOLO, mantendo o centro.

Por que isso é necessário:
- Poro foi anotado como point e convertido para bbox pequena.
- Ao treinar com imgsz=640, bboxes muito pequenas viram poucos pixels e o modelo
  praticamente não aprende.

O script:
- Para cada label .txt que contenha classe 0 (poro), abre a imagem correspondente
  para obter (w, h).
- Reescreve somente as linhas da classe 0, mantendo (xc, yc) e substituindo
  (w, h) normalizados para corresponder a um tamanho fixo em pixels no original.

Uso:
  python tools/resize_poro_boxes.py --pad 20
  python tools/resize_poro_boxes.py --pad 20 --dry-run

pad = metade do tamanho em pixels (bbox final = 2*pad).
"""

from __future__ import annotations

import argparse
from pathlib import Path

import cv2


IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp")
PORO_CLASS_ID = "0"


def find_image(images_dir: Path, stem: str) -> Path | None:
    for ext in IMAGE_EXTS:
        p = images_dir / f"{stem}{ext}"
        if p.exists():
            return p
    matches = list(images_dir.glob(f"{stem}.*"))
    return matches[0] if matches else None


def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def process_split(root: Path, split: str, pad_px: float, dry_run: bool) -> tuple[int, int, int]:
    labels_dir = root / "dataset" / split / "labels"
    images_dir = root / "dataset" / split / "images"

    if not labels_dir.exists() or not images_dir.exists():
        return (0, 0, 0)

    total_with_poro = 0
    changed_files = 0
    skipped_no_image = 0

    for txt_path in sorted(labels_dir.glob("*.txt")):
        lines = [ln.strip() for ln in txt_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if not any(ln.split()[0] == PORO_CLASS_ID for ln in lines if ln.split()):
            continue

        img_path = find_image(images_dir, txt_path.stem)
        if not img_path:
            skipped_no_image += 1
            continue

        img = cv2.imread(str(img_path))
        if img is None:
            skipped_no_image += 1
            continue

        h, w = img.shape[:2]
        if w <= 1 or h <= 1:
            skipped_no_image += 1
            continue

        target_w = clamp((2.0 * pad_px) / float(w), 0.001, 1.0)
        target_h = clamp((2.0 * pad_px) / float(h), 0.001, 1.0)

        new_lines: list[str] = []
        changed = False

        for ln in lines:
            parts = ln.split()
            if len(parts) != 5:
                new_lines.append(ln)
                continue

            cls, xc, yc, bw, bh = parts
            if cls != PORO_CLASS_ID:
                new_lines.append(ln)
                continue

            try:
                xcf = float(xc)
                ycf = float(yc)
            except ValueError:
                new_lines.append(ln)
                continue

            # manter centro e trocar tamanho
            xcf = clamp(xcf, 0.0, 1.0)
            ycf = clamp(ycf, 0.0, 1.0)
            repl = f"{PORO_CLASS_ID} {xcf:.6f} {ycf:.6f} {target_w:.6f} {target_h:.6f}"
            new_lines.append(repl)
            if repl != ln:
                changed = True

        total_with_poro += 1
        if changed:
            changed_files += 1
            if not dry_run:
                txt_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")

    return (total_with_poro, changed_files, skipped_no_image)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pad", type=float, default=20.0, help="metade do tamanho da bbox em pixels (bbox=2*pad)")
    ap.add_argument("--dry-run", action="store_true", help="não escreve, só reporta")
    args = ap.parse_args()

    root = Path(__file__).resolve().parents[1]

    tr = process_split(root, "train", pad_px=float(args.pad), dry_run=args.dry_run)
    va = process_split(root, "val", pad_px=float(args.pad), dry_run=args.dry_run)

    mode = "DRY-RUN" if args.dry_run else "WRITE"
    print(f"[resize_poro_boxes] mode={mode} pad={args.pad}")
    print(f"[resize_poro_boxes] train: files_with_poro={tr[0]} changed={tr[1]} skipped_no_image={tr[2]}")
    print(f"[resize_poro_boxes] val:   files_with_poro={va[0]} changed={va[1]} skipped_no_image={va[2]}")


if __name__ == "__main__":
    main()
