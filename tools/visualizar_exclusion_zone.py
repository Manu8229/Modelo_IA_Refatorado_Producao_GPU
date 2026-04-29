"""
Visualiza zonas de exclusão sobre imagens gradient de exemplo.

Carrega múltiplas imagens e desenha a zona de exclusão circular
proposta para a região da garra no bore central.
Salva resultado em data/output/exclusion_zone_preview.png
"""

import cv2
import numpy as np
from pathlib import Path
import sys

# ── Diretórios ──────────────────────────────────────────────
ROOT = Path(__file__).resolve().parent.parent
EXAMPLES_DIR = ROOT / "data" / "examples"
OUTPUT_DIR = ROOT / "data" / "output"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# ── Zona de exclusão proposta (coordenadas na imagem 2432×2040) ──
# Centro estimado do ponto da garra no bore central
ZONE_CENTER_X = 1280
ZONE_CENTER_Y = 1100
ZONE_RADIUS = 130  # raio generoso para cobrir variação


def desenhar_zona(img: np.ndarray, label: str = "") -> np.ndarray:
    """Desenha a zona de exclusão circular sobre a imagem."""
    vis = img.copy()
    if len(vis.shape) == 2:
        vis = cv2.cvtColor(vis, cv2.COLOR_GRAY2BGR)

    # Círculo vermelho semi-transparente (overlay)
    overlay = vis.copy()
    cv2.circle(
        overlay,
        (ZONE_CENTER_X, ZONE_CENTER_Y),
        ZONE_RADIUS,
        (0, 0, 255),  # vermelho BGR
        -1,  # preenchido
    )
    # Blending: 25% opacidade para zona preenchida
    cv2.addWeighted(overlay, 0.25, vis, 0.75, 0, vis)

    # Contorno sólido
    cv2.circle(
        vis,
        (ZONE_CENTER_X, ZONE_CENTER_Y),
        ZONE_RADIUS,
        (0, 0, 255),
        3,
    )

    # Centro com cruz
    cv2.drawMarker(
        vis,
        (ZONE_CENTER_X, ZONE_CENTER_Y),
        (0, 255, 255),  # amarelo
        cv2.MARKER_CROSS,
        markerSize=20,
        thickness=2,
    )

    # Label
    cv2.putText(
        vis,
        f"EXCLUSION ZONE (r={ZONE_RADIUS}px)",
        (ZONE_CENTER_X - 200, ZONE_CENTER_Y - ZONE_RADIUS - 20),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.9,
        (0, 0, 255),
        2,
    )

    if label:
        cv2.putText(
            vis,
            label,
            (30, 60),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.2,
            (0, 255, 0),
            2,
        )

    return vis


def main() -> None:
    """Gera preview da zona de exclusão em múltiplas imagens."""
    # Pegar até 4 imagens de exemplo
    images = sorted(EXAMPLES_DIR.glob("*.png"))[:4]

    if not images:
        print(f"[ERRO] Nenhuma imagem encontrada em {EXAMPLES_DIR}")
        sys.exit(1)

    print(f"[INFO] Encontradas {len(images)} imagens de exemplo")
    print(f"[INFO] Zona de exclusão: centro=({ZONE_CENTER_X}, "
          f"{ZONE_CENTER_Y}), raio={ZONE_RADIUS}px")

    results = []
    for i, img_path in enumerate(images):
        img = cv2.imread(str(img_path))
        if img is None:
            print(f"  [SKIP] Não conseguiu ler: {img_path.name}")
            continue

        h, w = img.shape[:2]
        print(f"  [{i+1}] {img_path.name} ({w}x{h})")

        vis = desenhar_zona(img, label=f"Img {i+1}: {img_path.stem[:40]}")

        # Reduzir para caber no mosaico
        scale = 800 / max(w, h)
        vis_small = cv2.resize(
            vis, (int(w * scale), int(h * scale)),
            interpolation=cv2.INTER_AREA,
        )
        results.append(vis_small)

    if not results:
        print("[ERRO] Nenhuma imagem processada.")
        sys.exit(1)

    # Montar mosaico 2x2 (ou menos)
    target_h = max(r.shape[0] for r in results)
    target_w = max(r.shape[1] for r in results)

    # Pad todas para mesmo tamanho
    padded = []
    for r in results:
        canvas = np.zeros((target_h, target_w, 3), dtype=np.uint8)
        canvas[:r.shape[0], :r.shape[1]] = r
        padded.append(canvas)

    # Organizar em grid
    while len(padded) < 4:
        padded.append(np.zeros((target_h, target_w, 3), dtype=np.uint8))

    row1 = np.hstack([padded[0], padded[1]])
    row2 = np.hstack([padded[2], padded[3]])
    mosaic = np.vstack([row1, row2])

    # Adicionar texto informativo
    info_text = (
        f"Exclusion Zone: center=({ZONE_CENTER_X},{ZONE_CENTER_Y}) "
        f"radius={ZONE_RADIUS}px | Image: 2432x2040"
    )
    cv2.putText(
        mosaic, info_text,
        (20, mosaic.shape[0] - 20),
        cv2.FONT_HERSHEY_SIMPLEX, 0.7,
        (255, 255, 255), 2,
    )

    # Salvar
    out_single = OUTPUT_DIR / "exclusion_zone_single.png"
    out_mosaic = OUTPUT_DIR / "exclusion_zone_mosaic.png"

    # Salvar primeira imagem individual em resolução original
    img_full = cv2.imread(str(images[0]))
    if img_full is not None:
        vis_full = desenhar_zona(img_full)
        cv2.imwrite(str(out_single), vis_full)
        print(f"\n[OK] Imagem individual: {out_single}")

    cv2.imwrite(str(out_mosaic), mosaic)
    print(f"[OK] Mosaico 2x2: {out_mosaic}")


if __name__ == "__main__":
    main()
