"""
Preview da zona de exclusão DINÂMICA baseada em detecção do bore.

Detecta o furo central (bore) via HoughCircles e posiciona a zona
de exclusão automaticamente no centro, independente da posição da peça.
"""

import cv2
import numpy as np
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES_DIR = ROOT / "data" / "examples"
OUTPUT_DIR = ROOT / "data" / "output"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# ── Parâmetros de detecção do bore ──────────────────────────
BORE_MIN_RADIUS = 250
BORE_MAX_RADIUS = 450
HOUGH_PARAM1 = 50
HOUGH_PARAM2 = 30

# ── Zona de exclusão relativa ao centro do bore ─────────────
EXCLUSION_OFFSET_X = 0
EXCLUSION_OFFSET_Y = 0
EXCLUSION_RADIUS = 130


def detectar_bore(img: np.ndarray) -> tuple:
    """
    Detecta o furo central (bore) via HoughCircles.

    Retorna (cx, cy, raio) ou None se não encontrar.
    """
    gray = img if len(img.shape) == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blurred = cv2.GaussianBlur(gray, (9, 9), 2)

    circles = cv2.HoughCircles(
        blurred,
        cv2.HOUGH_GRADIENT,
        dp=1.2,
        minDist=300,
        param1=HOUGH_PARAM1,
        param2=HOUGH_PARAM2,
        minRadius=BORE_MIN_RADIUS,
        maxRadius=BORE_MAX_RADIUS,
    )

    if circles is None:
        return None

    # Pegar o círculo com maior raio (bore é o maior furo)
    circles = np.round(circles[0]).astype(int)
    best = max(circles, key=lambda c: c[2])
    return int(best[0]), int(best[1]), int(best[2])


def desenhar_preview(img: np.ndarray, label: str = "") -> np.ndarray:
    """Desenha bore detectado + zona de exclusão dinâmica."""
    vis = img.copy()
    if len(vis.shape) == 2:
        vis = cv2.cvtColor(vis, cv2.COLOR_GRAY2BGR)

    bore = detectar_bore(img)

    if bore is None:
        cv2.putText(
            vis, "BORE NAO DETECTADO",
            (50, 100), cv2.FONT_HERSHEY_SIMPLEX, 2.0,
            (0, 0, 255), 4,
        )
        return vis

    bx, by, br = bore

    # ── Desenhar bore detectado (verde) ──
    cv2.circle(vis, (bx, by), br, (0, 255, 0), 2)
    cv2.drawMarker(
        vis, (bx, by), (0, 255, 0),
        cv2.MARKER_CROSS, markerSize=30, thickness=2,
    )
    cv2.putText(
        vis,
        f"BORE: ({bx},{by}) r={br}",
        (bx - 200, by - br - 40),
        cv2.FONT_HERSHEY_SIMPLEX, 0.8,
        (0, 255, 0), 2,
    )

    # ── Zona de exclusão dinâmica (vermelho) ──
    ex = bx + EXCLUSION_OFFSET_X
    ey = by + EXCLUSION_OFFSET_Y

    overlay = vis.copy()
    cv2.circle(overlay, (ex, ey), EXCLUSION_RADIUS, (0, 0, 255), -1)
    cv2.addWeighted(overlay, 0.25, vis, 0.75, 0, vis)
    cv2.circle(vis, (ex, ey), EXCLUSION_RADIUS, (0, 0, 255), 3)
    cv2.drawMarker(
        vis, (ex, ey), (0, 255, 255),
        cv2.MARKER_CROSS, markerSize=20, thickness=2,
    )
    cv2.putText(
        vis,
        f"EXCLUSION: ({ex},{ey}) r={EXCLUSION_RADIUS}",
        (ex - 220, ey + EXCLUSION_RADIUS + 40),
        cv2.FONT_HERSHEY_SIMPLEX, 0.8,
        (0, 0, 255), 2,
    )

    if label:
        cv2.putText(
            vis, label, (30, 60),
            cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 0), 2,
        )

    return vis


def main() -> None:
    """Gera mosaico com bore detection + exclusion zone dinâmica."""
    images = sorted(EXAMPLES_DIR.glob("*.png"))[:4]

    if not images:
        print(f"[ERRO] Nenhuma imagem em {EXAMPLES_DIR}")
        sys.exit(1)

    print(f"[INFO] Processando {len(images)} imagens...")
    print(f"[INFO] Bore: raio=[{BORE_MIN_RADIUS}-{BORE_MAX_RADIUS}]px")
    print(f"[INFO] Exclusion: offset=({EXCLUSION_OFFSET_X},"
          f"{EXCLUSION_OFFSET_Y}), raio={EXCLUSION_RADIUS}px\n")

    results = []
    for i, img_path in enumerate(images):
        img = cv2.imread(str(img_path))
        if img is None:
            continue

        h, w = img.shape[:2]
        bore = detectar_bore(img)
        status = (f"bore=({bore[0]},{bore[1]}) r={bore[2]}"
                  if bore else "FALHOU")
        print(f"  [{i+1}] {img_path.name[:50]}... -> {status}")

        vis = desenhar_preview(img, label=f"Img {i+1}")

        scale = 800 / max(w, h)
        vis_small = cv2.resize(
            vis, (int(w * scale), int(h * scale)),
            interpolation=cv2.INTER_AREA,
        )
        results.append(vis_small)

    if not results:
        print("[ERRO] Nenhuma imagem processada.")
        sys.exit(1)

    # Mosaico 2x2
    th = max(r.shape[0] for r in results)
    tw = max(r.shape[1] for r in results)

    padded = []
    for r in results:
        canvas = np.zeros((th, tw, 3), dtype=np.uint8)
        canvas[:r.shape[0], :r.shape[1]] = r
        padded.append(canvas)

    while len(padded) < 4:
        padded.append(np.zeros((th, tw, 3), dtype=np.uint8))

    row1 = np.hstack([padded[0], padded[1]])
    row2 = np.hstack([padded[2], padded[3]])
    mosaic = np.vstack([row1, row2])

    # Salvar individual (resolução original)
    out_single = OUTPUT_DIR / "exclusion_dynamic_single.png"
    img_full = cv2.imread(str(images[0]))
    if img_full is not None:
        vis_full = desenhar_preview(img_full)
        cv2.imwrite(str(out_single), vis_full)
        print(f"\n[OK] Individual: {out_single}")

    out_mosaic = OUTPUT_DIR / "exclusion_dynamic_mosaic.png"
    cv2.imwrite(str(out_mosaic), mosaic)
    print(f"[OK] Mosaico: {out_mosaic}")


if __name__ == "__main__":
    main()
