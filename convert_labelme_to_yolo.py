"""
convert_labelme_to_yolo.py

Converte anotações do LabelMe (JSON) para formato YOLO (TXT)
"""

import json
import os
from pathlib import Path

# Mapeamento de classes para IDs (3 classes)
# Regra: risco_superficial é fundido em risco_profundo
CLASS_MAP = {
    "poro": 0,
    "risco_superficial": 1,
    "risco_profundo": 1,
    "outro_defeito": 2,
}


def convert_labelme_to_yolo(json_path: Path, output_dir: Path) -> bool:
    """
    Converte um arquivo JSON do LabelMe para formato YOLO TXT.
    
    Retorna True se converteu com sucesso, False caso contrário.
    """
    try:
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        print(f"Erro ao ler {json_path}: {e}")
        return False

    img_width = data.get("imageWidth")
    img_height = data.get("imageHeight")
    
    if not img_width or not img_height:
        print(f"Dimensões da imagem não encontradas em {json_path}")
        return False

    shapes = data.get("shapes", [])
    
    # Nome do arquivo de saída (mesmo nome, extensão .txt)
    txt_name = json_path.stem + ".txt"
    txt_path = output_dir / txt_name
    
    lines = []
    for shape in shapes:
        label = shape.get("label", "").lower().strip()
        shape_type = shape.get("shape_type", "")
        points = shape.get("points", [])
        
        # Mapear label para class_id
        class_id = CLASS_MAP.get(label)
        if class_id is None:
            print(f"  Aviso: classe '{label}' não reconhecida em {json_path.name}")
            continue
        
        # Converter pontos para bbox YOLO
        if shape_type == "rectangle" and len(points) >= 2:
            # LabelMe rectangle: [[x1, y1], [x2, y2]]
            x1, y1 = points[0]
            x2, y2 = points[1]
        elif shape_type == "polygon" and len(points) >= 2:
            # Para polígonos, pegar bounding box
            xs = [p[0] for p in points]
            ys = [p[1] for p in points]
            x1, y1 = min(xs), min(ys)
            x2, y2 = max(xs), max(ys)
        else:
            print(f"  Aviso: shape_type '{shape_type}' não suportado em {json_path.name}")
            continue
        
        # Garantir ordem correta
        x1, x2 = min(x1, x2), max(x1, x2)
        y1, y2 = min(y1, y2), max(y1, y2)
        
        # Converter para formato YOLO (centro x, centro y, largura, altura) normalizado
        x_center = ((x1 + x2) / 2) / img_width
        y_center = ((y1 + y2) / 2) / img_height
        width = (x2 - x1) / img_width
        height = (y2 - y1) / img_height
        
        # Limitar valores entre 0 e 1
        x_center = max(0, min(1, x_center))
        y_center = max(0, min(1, y_center))
        width = max(0, min(1, width))
        height = max(0, min(1, height))
        
        lines.append(f"{class_id} {x_center:.6f} {y_center:.6f} {width:.6f} {height:.6f}")
    
    # Salvar arquivo TXT
    with open(txt_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    
    return True


def main():
    # Diretórios
    train_labels_dir = Path("dataset/train/labels")
    val_labels_dir = Path("dataset/val/labels")
    
    # Processar treino
    print("=" * 60)
    print("Convertendo anotações de TREINO...")
    print("=" * 60)
    
    json_files = list(train_labels_dir.glob("*.json"))
    print(f"Encontrados {len(json_files)} arquivos JSON")
    
    success = 0
    for json_file in json_files:
        if convert_labelme_to_yolo(json_file, train_labels_dir):
            success += 1
            print(f"  ✓ {json_file.name}")
    
    print(f"\nConvertidos: {success}/{len(json_files)} arquivos")
    
    # Processar validação (se existir)
    json_files_val = list(val_labels_dir.glob("*.json"))
    if json_files_val:
        print("\n" + "=" * 60)
        print("Convertendo anotações de VALIDAÇÃO...")
        print("=" * 60)
        
        print(f"Encontrados {len(json_files_val)} arquivos JSON")
        
        success_val = 0
        for json_file in json_files_val:
            if convert_labelme_to_yolo(json_file, val_labels_dir):
                success_val += 1
                print(f"  ✓ {json_file.name}")
        
        print(f"\nConvertidos: {success_val}/{len(json_files_val)} arquivos")
    
    # Resumo
    print("\n" + "=" * 60)
    print("RESUMO")
    print("=" * 60)
    
    txt_train = list(train_labels_dir.glob("*.txt"))
    txt_val = list(val_labels_dir.glob("*.txt"))
    
    print(f"Arquivos YOLO (TXT) em train/labels: {len(txt_train)}")
    print(f"Arquivos YOLO (TXT) em val/labels: {len(txt_val)}")
    print("\n✅ Conversão concluída!")


if __name__ == "__main__":
    main()
