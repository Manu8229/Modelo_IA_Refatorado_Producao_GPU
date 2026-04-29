r"""tools/prepare_dataset_from_labelme.py

Monta um dataset YOLO (imagens + labels TXT) a partir de anotações LabelMe (JSON).

Padrão do projeto: 3 classes
  0 poro
  1 risco_profundo  (inclui risco_superficial)
  2 outro_defeito

Uso típico (PowerShell):
    .\.venv\Scripts\python.exe tools\prepare_dataset_from_labelme.py --json-dir labelme_annotations --out-dir dataset_5c --train-ratio 0.8 --seed 1337
"""

from __future__ import annotations

import argparse
import base64
import json
import random
import shutil
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import unicodedata


IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff")


def _normalize_label(raw: str) -> str:
    s = (raw or "").strip().lower()
    s = "".join(
        ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch)
    )
    s = s.replace("-", "_").replace(" ", "_")
    while "__" in s:
        s = s.replace("__", "_")
    return s


def _label_to_class_id(label: str) -> Optional[int]:
    # Normaliza e aplica aliases comuns (português)
    key = _normalize_label(label)

    aliases: Dict[str, str] = {
        "porosidade": "poro",
        "poro": "poro",
        "poros": "poro",
        "risco": "risco_profundo",
        "risco_profundo": "risco_profundo",
        "risco_profund": "risco_profundo",
        "risco_superficial": "risco_profundo",  # fusão
        "risc_superficial": "risco_profundo",
        "riscos": "risco_profundo",
        "falha_no_material": "risco_profundo",
        "falta_de_material": "risco_profundo",
        "outro_defeito": "outro_defeito",
        "outro": "outro_defeito",
        "plastico": "outro_defeito",
        "defeito": "outro_defeito",  # fallback comum em anotações genéricas
    }

    canonical = aliases.get(key)
    if canonical is None:
        return None

    class_map = {
        "poro": 0,
        "risco_profundo": 1,
        "outro_defeito": 2,
    }
    return class_map[canonical]


def _bbox_from_points(points: List[List[float]]) -> Optional[Tuple[float, float, float, float]]:
    if not points:
        return None
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _bbox_from_shape(shape: dict) -> Optional[Tuple[float, float, float, float]]:
    shape_type = (shape.get("shape_type") or "").lower().strip()
    points = shape.get("points") or []

    if shape_type == "rectangle" and len(points) >= 2:
        (x1, y1), (x2, y2) = points[0], points[1]
        return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)

    if shape_type == "polygon" and len(points) >= 2:
        return _bbox_from_points(points)

    if shape_type == "linestrip" and len(points) >= 2:
        # Linestrip: sequência de pontos (ex: risco desenhado como polyline)
        return _bbox_from_points(points)

    if shape_type == "mask" and len(points) >= 2:
        # Algumas exports usam shape_type=mask com 2 pontos definindo um retângulo.
        return _bbox_from_points(points)

    if shape_type == "line" and len(points) >= 2:
        # Linha (ex: risco): converte para bbox com padding mínimo
        (x1, y1), (x2, y2) = points[0], points[1]
        left, top, right, bottom = min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)
        pad = 2.0
        return left - pad, top - pad, right + pad, bottom + pad

    if shape_type == "point" and len(points) >= 1:
        # Porosidade costuma vir como point; convertemos para bbox pequeno.
        x, y = points[0]
        pad = 6.0
        return x - pad, y - pad, x + pad, y + pad

    if shape_type == "circle" and len(points) >= 2:
        # circle: [center, point_on_radius]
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

    # Clip ao canvas
    x1 = _clamp(x1, 0.0, float(img_w))
    x2 = _clamp(x2, 0.0, float(img_w))
    y1 = _clamp(y1, 0.0, float(img_h))
    y2 = _clamp(y2, 0.0, float(img_h))

    w = x2 - x1
    h = y2 - y1
    if w <= 1 or h <= 1:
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


def _decode_image_data(image_data_b64: str) -> bytes:
    # LabelMe usa base64 puro (sem prefixo data:...)
    return base64.b64decode(image_data_b64)


def _resolve_image_path(json_path: Path, data: dict) -> Optional[Path]:
    raw = data.get("imagePath")
    if not raw:
        return None
    # LabelMe no Windows costuma salvar com barras invertidas
    p = Path(str(raw).replace("/", "\\"))
    if p.is_absolute() and p.exists():
        return p
    # relativo ao JSON
    candidate = (json_path.parent / p).resolve()
    if candidate.exists():
        return candidate
    return None


def _backup_existing_dataset(out_dir: Path) -> Optional[Path]:
    train_dir = out_dir / "train"
    val_dir = out_dir / "val"
    if not train_dir.exists() and not val_dir.exists():
        return None
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = out_dir / f"_backup_{ts}"
    backup_dir.mkdir(parents=True, exist_ok=True)
    # Em Windows alguns arquivos podem estar travados; preferimos copiar.
    if train_dir.exists():
        try:
            shutil.copytree(str(train_dir), str(backup_dir / "train"), dirs_exist_ok=True)
        except Exception as e:
            print(f"⚠️ Não consegui copiar train para backup: {e}")
    if val_dir.exists():
        try:
            shutil.copytree(str(val_dir), str(backup_dir / "val"), dirs_exist_ok=True)
        except Exception as e:
            print(f"⚠️ Não consegui copiar val para backup: {e}")
    return backup_dir


def _write_data_yaml(out_dir: Path) -> None:
    # Ultralytics aceita paths absolutos no Windows.
    train_images = (out_dir / "train" / "images").resolve().as_posix()
    val_images = (out_dir / "val" / "images").resolve().as_posix()
    content = (
        "# Dataset YOLO (gerado automaticamente a partir de LabelMe JSON)\n\n"
        f"train: {train_images}\n"
        f"val: {val_images}\n\n"
        "nc: 3\n\n"
        "names:\n"
        "  0: poro\n"
        "  1: risco_profundo\n"
        "  2: outro_defeito\n"
    )
    (out_dir / "data.yaml").write_text(content, encoding="utf-8")


def _write_classes_txt(out_dir: Path) -> None:
    (out_dir / "classes.txt").write_text(
        "poro\nrisco_profundo\noutro_defeito\n",
        encoding="utf-8",
    )


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Prepara dataset YOLO a partir de LabelMe JSON (3 classes)."
    )
    parser.add_argument(
        "--json-dir",
        type=str,
        required=True,
        help="Pasta contendo os .json do LabelMe",
    )
    parser.add_argument(
        "--out-dir",
        type=str,
        default="dataset",
        help="Pasta dataset de saída (padrão: dataset)",
    )
    parser.add_argument(
        "--train-ratio",
        type=float,
        default=0.8,
        help="Proporção para train (padrão: 0.8)",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=1337,
        help="Seed para embaralhar/split (padrão: 1337)",
    )
    parser.add_argument(
        "--backup",
        action="store_true",
        help="Move dataset/train e dataset/val existentes para um backup com timestamp",
    )
    parser.add_argument(
        "--clear",
        action="store_true",
        help="Apaga o diretório de saída antes de gerar (cuidado)",
    )
    args = parser.parse_args(argv)

    json_dir = Path(args.json_dir)
    out_dir = Path(args.out_dir)
    if not json_dir.exists():
        print(f"❌ json-dir não existe: {json_dir}")
        return 2

    json_files = sorted(json_dir.glob("*.json"))
    if not json_files:
        print(f"❌ Nenhum JSON encontrado em: {json_dir}")
        return 2

    if args.clear and out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.backup:
        backup_dir = _backup_existing_dataset(out_dir)
        if backup_dir:
            print(f"📦 Backup criado em: {backup_dir}")

    # Estrutura YOLO
    train_images = out_dir / "train" / "images"
    train_labels = out_dir / "train" / "labels"
    val_images = out_dir / "val" / "images"
    val_labels = out_dir / "val" / "labels"
    for p in (train_images, train_labels, val_images, val_labels):
        p.mkdir(parents=True, exist_ok=True)

    # Split
    rnd = random.Random(args.seed)
    rnd.shuffle(json_files)
    split_idx = int(len(json_files) * float(args.train_ratio))
    train_set = set(json_files[:split_idx])

    counts = {0: 0, 1: 0, 2: 0, 3: 0, 4: 0}
    unknown_labels: Dict[str, int] = {}
    unsupported_shapes: Dict[str, int] = {}
    total_shapes = 0

    for jp in json_files:
        try:
            data = json.loads(jp.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"⚠️ Falha lendo {jp.name}: {e}")
            continue

        img_w = data.get("imageWidth")
        img_h = data.get("imageHeight")
        if not img_w or not img_h:
            print(f"⚠️ Sem imageWidth/imageHeight em {jp.name}")
            continue

        is_train = jp in train_set
        out_img_dir = train_images if is_train else val_images
        out_lbl_dir = train_labels if is_train else val_labels

        # Nome base = stem do JSON
        base = jp.stem
        out_img_path = out_img_dir / f"{base}.png"

        # Imagem: preferir imageData (auto-contido)
        img_data_b64 = data.get("imageData")
        if img_data_b64:
            try:
                out_img_path.write_bytes(_decode_image_data(img_data_b64))
            except Exception as e:
                print(f"⚠️ Falha salvando imageData em {jp.name}: {e}")
                continue
        else:
            src_img = _resolve_image_path(jp, data)
            if src_img is None:
                # tenta achar arquivo com mesmo stem ao lado do JSON
                found = None
                for ext in IMAGE_EXTS:
                    cand = jp.with_suffix(ext)
                    if cand.exists():
                        found = cand
                        break
                src_img = found
            if src_img is None:
                print(f"⚠️ Sem imagem para {jp.name} (sem imageData e imagePath inválido)")
                continue
            shutil.copyfile(str(src_img), str(out_img_path))

        lines: List[str] = []
        for shape in data.get("shapes", []):
            total_shapes += 1
            raw_label = shape.get("label", "")
            class_id = _label_to_class_id(raw_label)
            if class_id is None:
                k = _normalize_label(raw_label)
                unknown_labels[k] = unknown_labels.get(k, 0) + 1
                continue

            bbox = _bbox_from_shape(shape)
            if bbox is None:
                st = (shape.get("shape_type") or "").strip().lower() or "<empty>"
                unsupported_shapes[st] = unsupported_shapes.get(st, 0) + 1
                continue

            yolo_line = _yolo_line_from_bbox(class_id, bbox, int(img_w), int(img_h))
            if yolo_line is None:
                continue
            lines.append(yolo_line)
            counts[class_id] += 1

        (out_lbl_dir / f"{base}.txt").write_text("\n".join(lines), encoding="utf-8")

    _write_classes_txt(out_dir)
    _write_data_yaml(out_dir)

    print("\n✅ Dataset preparado")
    print(f"- JSONs: {len(json_files)} | train: {len(train_set)} | val: {len(json_files) - len(train_set)}")
    print(f"- Total shapes: {total_shapes}")
    print("- Boxes por classe:")
    print(f"  0 poro: {counts[0]}")
    print(f"  1 risco_profundo: {counts[1]}")
    print(f"  2 outro_defeito: {counts[2]}")
    if unknown_labels:
        top = sorted(unknown_labels.items(), key=lambda kv: kv[1], reverse=True)[:15]
        print("\n⚠️ Labels não mapeados (top 15):")
        for k, n in top:
            print(f"  - {k}: {n}")
        print("Dica: padronize labels no LabelMe ou ajuste aliases no script.")

    if unsupported_shapes:
        top_s = sorted(unsupported_shapes.items(), key=lambda kv: kv[1], reverse=True)[:15]
        print("\n⚠️ shape_type não suportado (top 15):")
        for st, n in top_s:
            print(f"  - {st}: {n}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
