"""Visualiza o resultado da remoção de fundo da GRADIENT.

Gera imagens lado-a-lado:
- Original
- Máscara
- Resultado (fundo preto)

Uso (PowerShell):
  python tools/visualizar_remocao_fundo.py data/images/gradient/IMAGEM.png
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config_loader import load_config
from detector_yolo import criar_mascara_peca_gradient


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Visualiza remoção de fundo da GRADIENT")
    p.add_argument("gradient_path", help="Caminho para imagem GRADIENT")
    p.add_argument("--config", default="config.yaml", help="Config YAML")
    p.add_argument("--output", "-o", help="Pasta de saída (default: data/output)")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    gradient_path = Path(args.gradient_path)
    
    if not gradient_path.exists():
        print(f"Erro: {gradient_path} não encontrado")
        return 1
    
    cfg = load_config(args.config)
    prep = cfg.preprocessing
    
    gradient = cv2.imread(str(gradient_path), cv2.IMREAD_GRAYSCALE)
    if gradient is None:
        print(f"Erro ao ler: {gradient_path}")
        return 1
    
    # Garante 2D
    if gradient.ndim == 3:
        gradient = gradient[:, :, 0]
    
    print(f"Imagem: {gradient_path.name}")
    print(f"  Shape: {gradient.shape}")
    print(f"  Min/Max original: {gradient.min()}/{gradient.max()}")
    
    # Cria máscara
    mascara = criar_mascara_peca_gradient(
        gradient,
        use_otsu=prep.get("use_otsu", True),
        threshold=prep.get("fundo_threshold", 30),
        kernel_size=prep.get("kernel_size", 7),
        erode_iterations=prep.get("erode_iterations", 3),
        dilate_iterations=prep.get("dilate_iterations", 1),
    )
    
    print(f"\nMáscara:")
    print(f"  Pixels peça: {np.sum(mascara > 0)}")
    print(f"  Pixels fundo: {np.sum(mascara == 0)}")
    print(f"  % peça: {100.0 * np.sum(mascara > 0) / mascara.size:.1f}%")
    
    # Aplica máscara
    resultado = cv2.bitwise_and(gradient, gradient, mask=mascara)
    
    print(f"\nGradient processada:")
    print(f"  Min/Max: {resultado.min()}/{resultado.max()}")
    print(f"  Pixels não-zero: {np.sum(resultado > 0)}")
    print(f"  % ativa: {100.0 * np.sum(resultado > 0) / resultado.size:.1f}%")
    
    # Monta visualização lado-a-lado
    h, w = gradient.shape[:2]
    vis = np.zeros((h, w * 3), dtype=np.uint8)
    vis[:, 0:w] = gradient
    vis[:, w:2*w] = mascara
    vis[:, 2*w:3*w] = resultado
    
    # Adiciona labels
    vis_bgr = cv2.cvtColor(vis, cv2.COLOR_GRAY2BGR)
    cv2.putText(vis_bgr, "ORIGINAL", (10, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 255, 0), 2)
    cv2.putText(vis_bgr, "MASCARA", (w+10, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 255, 0), 2)
    cv2.putText(vis_bgr, "SEM FUNDO", (2*w+10, 40), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 255, 0), 2)
    
    # Salva
    out_dir = Path(args.output) if args.output else Path("data/output")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"remocao_fundo_{gradient_path.stem}.png"
    cv2.imwrite(str(out_path), vis_bgr)
    
    print(f"\n✓ Salvo: {out_path}")
    print("\nComparação esperada:")
    print("  - ORIGINAL: imagem raw")
    print("  - MASCARA: peça em branco, fundo em preto")
    print("  - SEM FUNDO: peça destacada, resto totalmente preto")
    
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
