#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""tools/restore_missing_train_images.py

Restaura (copia) imagens faltantes em dataset/train/images para as labels existentes
em dataset/train/labels.

Motivação:
- Existem .txt (labels) sem a imagem correspondente no dataset atual.
- As imagens podem existir em pastas antigas/backup (ex: dataset_5c, temp_check, backup).

Uso:
  python tools/restore_missing_train_images.py
  python tools/restore_missing_train_images.py --dry-run

Não sobrescreve imagens já existentes.
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path


IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp")


def find_image_in_dir(images_dir: Path, stem: str) -> Path | None:
    for ext in IMAGE_EXTS:
        p = images_dir / f"{stem}{ext}"
        if p.exists():
            return p
    matches = list(images_dir.glob(f"{stem}.*"))
    return matches[0] if matches else None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    root = Path(__file__).resolve().parents[1]
    train_labels = root / "dataset" / "train" / "labels"
    train_images = root / "dataset" / "train" / "images"

    fallback_dirs = [
        root / "dataset_5c" / "train" / "images",
        root / "dataset_3c" / "train" / "images",
        root / "temp_check" / "train" / "images",
        # backups
        *(p for p in (root / "dataset").glob("_backup_*/*/images") if p.is_dir()),
    ]

    txts = sorted(train_labels.glob("*.txt"))
    if not txts:
        print("[restore] nenhum label encontrado em dataset/train/labels")
        return

    train_images.mkdir(parents=True, exist_ok=True)

    missing = 0
    restored = 0
    not_found = 0

    for txt in txts:
        stem = txt.stem
        existing = find_image_in_dir(train_images, stem)
        if existing is not None:
            continue

        missing += 1
        found: Path | None = None
        for d in fallback_dirs:
            if not d.exists():
                continue
            candidate = find_image_in_dir(d, stem)
            if candidate is not None:
                found = candidate
                break

        if found is None:
            not_found += 1
            continue

        dst = train_images / found.name
        if dst.exists():
            continue

        print(f"[restore] {'COPIAR' if not args.dry_run else 'DRY'}: {found} -> {dst}")
        if not args.dry_run:
            shutil.copy2(found, dst)
        restored += 1

    print(f"[restore] labels total: {len(txts)}")
    print(f"[restore] labels sem imagem no dataset atual: {missing}")
    print(f"[restore] imagens restauradas: {restored}")
    print(f"[restore] imagens não encontradas: {not_found}")


if __name__ == "__main__":
    main()
