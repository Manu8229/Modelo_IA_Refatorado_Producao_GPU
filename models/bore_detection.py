"""
bore_detection.py

Detecção do bore central (furo) da peça por HoughCircles.
Extraído de utils.py para separar responsabilidades.

Usado por detector_yolo.py (exclusão dinâmica do bore central).
"""

from __future__ import annotations

import cv2
import numpy as np


def _to_gray(img: np.ndarray) -> np.ndarray:
    """Converte imagem para grayscale, lidando com diferentes formatos."""
    if len(img.shape) == 2:
        return img
    elif len(img.shape) == 3 and img.shape[2] == 1:
        return np.squeeze(img, axis=2)
    elif len(img.shape) == 3 and img.shape[2] == 3:
        return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    elif len(img.shape) == 3 and img.shape[2] == 4:
        return cv2.cvtColor(img, cv2.COLOR_BGRA2GRAY)
    else:
        return img


def centro_peca(img: np.ndarray) -> tuple[int, int] | None:
    """Detecta o centro da peça pela máscara binária (maior contorno)."""
    gray = _to_gray(img)
    _, mask = cv2.threshold(gray, 50, 255, cv2.THRESH_BINARY)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return None
    biggest = max(cnts, key=cv2.contourArea)
    M = cv2.moments(biggest)
    if M['m00'] == 0:
        return None
    return int(M['m10'] / M['m00']), int(M['m01'] / M['m00'])


def detectar_bore_v3(
    img: np.ndarray,
    expected_radius: int = 387,
    radius_tol: int = 30,
) -> tuple[int, int, int] | None:
    """Detecta o bore central por HoughCircles, retorna (x, y, raio)."""
    gray = _to_gray(img)
    blur = cv2.GaussianBlur(gray, (9, 9), 2)
    circles = cv2.HoughCircles(
        blur, cv2.HOUGH_GRADIENT, dp=1.2, minDist=300,
        param1=50, param2=30, minRadius=250, maxRadius=450,
    )
    if circles is None:
        return None
    candidates = circles[0]
    valid = [c for c in candidates if abs(int(c[2]) - expected_radius) <= radius_tol]
    if not valid:
        valid = sorted(candidates, key=lambda c: abs(int(c[2]) - expected_radius))[:1]
    pc = centro_peca(img)
    if pc is not None:
        best = min(valid, key=lambda c: (c[0] - pc[0]) ** 2 + (c[1] - pc[1]) ** 2)
    else:
        best = max(valid, key=lambda c: c[2])
    return int(best[0]), int(best[1]), int(best[2])
