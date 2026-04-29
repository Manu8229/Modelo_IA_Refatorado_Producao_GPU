#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""tools/move_poro_samples_to_val.py

Move (ou copia) amostras que possuem classe 0 (poro) de train -> val.
Move também a imagem correspondente.

Uso:
  python tools/move_poro_samples_to_val.py --count 2
  python tools/move_poro_samples_to_val.py --count 2 --copy
  python tools/move_poro_samples_to_val.py --dry-run

Observação:
- Procura imagens por stem com extensões comuns.
- Não sobrescreve arquivos existentes no destino.
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path


IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp")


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


def find_image(images_dir: Path, stem: str) -> Path | None:
    for ext in IMAGE_EXTS:
        p = images_dir / f"{stem}{ext}"
        if p.exists():
            return p
    matches = list(images_dir.glob(f"{stem}.*"))
    return matches[0] if matches else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=2, help="quantas amostras com poro mover")
    ap.add_argument("--copy", action="store_true", help="copia ao invés de mover")
    ap.add_argument("--dry-run", action="store_true", help="não altera arquivos, só imprime")
    args = ap.parse_args()

    root = Path(__file__).resolve().parents[1]
    train_labels = root / "dataset" / "train" / "labels"
    train_images = root / "dataset" / "train" / "images"
    val_labels = root / "dataset" / "val" / "labels"
    val_images = root / "dataset" / "val" / "images"

    val_labels.mkdir(parents=True, exist_ok=True)
    val_images.mkdir(parents=True, exist_ok=True)

    poro_txts = [p for p in sorted(train_labels.glob("*.txt")) if label_has_poro(p)]

    print(f"[move_poro] candidatos em train com poro: {len(poro_txts)}")
    if not poro_txts:
        return

    moved = 0
    skipped = 0
    missing_image = 0

    for txt in poro_txts:
        if moved >= args.count:
            break

        stem = txt.stem
        img = find_image(train_images, stem)
        if img is None:
            missing_image += 1
            print(f"[move_poro] sem imagem para: {txt.name}")
            continue

        dst_txt = val_labels / txt.name
        dst_img = val_images / img.name

        if dst_txt.exists() or dst_img.exists():
            skipped += 1
            print(f"[move_poro] destino já existe, pulando: {stem}")
            continue

        action = "COPIAR" if args.copy else "MOVER"
        print(f"[move_poro] {action}: {txt.name} + {img.name} -> val")

        if args.dry_run:
            moved += 1
            continue

        if args.copy:
            shutil.copy2(txt, dst_txt)
            shutil.copy2(img, dst_img)
        else:
            shutil.move(str(txt), str(dst_txt))
            shutil.move(str(img), str(dst_img))

        moved += 1

    print(
        "[move_poro] resumo: "
        f"movidos/copias={moved}, pulados={skipped}, sem_imagem={missing_image}"
    )


if __name__ == "__main__":
    main()
