"""
detector_yolo.py

Núcleo de inspeção visual usando YOLO (Ultralytics) analisando
apenas a imagem GRADIENT. A imagem NORMAL é só para visualização.
Inclui função avaliar_par() para uso tanto em modo SIMULAÇÃO
quanto em modo REMOTO (mesma lógica de avaliação).
"""

from __future__ import annotations
from dataclasses import dataclass
from typing import List, Dict, Any, Tuple
import os
import logging
import threading
import warnings

log = logging.getLogger(__name__)

# --- INJECTION START: Add custom GPU DLLs path for Windows ---
# Isso garante que o onnxruntime-gpu encontre zlibwapi.dll e cudnn64_8.dll
if os.name == 'nt':
    libs_gpu_path = os.path.abspath("libs_gpu")
    if os.path.exists(libs_gpu_path):
        # Adicionar ao PATH e ao add_dll_directory para garantir
        os.environ["PATH"] = libs_gpu_path + os.pathsep + os.environ["PATH"]
        try:
            os.add_dll_directory(libs_gpu_path)
            # print(f"[YOLOInspector] DLL path added: {libs_gpu_path}")
        except AttributeError:
            pass
# --- INJECTION END ---

import numpy as np
import cv2
import torch  # Force import torch to load CUDA DLLs for onnxruntime-gpu
import utils
from bore_detection import detectar_bore_v3

try:
    from ultralytics import YOLO  # type: ignore
except ImportError as e:
    YOLO = None  # type: ignore
    log.warning("[YOLOInspector] Ultralytics não instalado: %s", e)

try:
    from rembg import remove, new_session  # type: ignore
    REMBG_AVAILABLE = True
except BaseException as e:
    if isinstance(e, KeyboardInterrupt):
        raise
    REMBG_AVAILABLE = False
    remove = None  # type: ignore[assignment]
    new_session = None  # type: ignore[assignment]
    log.warning(
        "[YOLOInspector] rembg não instalado/sem backend ONNX: %s. Modo rembg desabilitado.",
        e,
    )

_rembg_session_lock = threading.Lock()
_rembg_session_cache = None  # type: Any

# Cache para exclusion_zone config (evita recarregar config.yaml a cada frame)
_exclusion_zone_cache = None  # type: dict | None
_exclusion_zone_lock = threading.Lock()


def _get_exclusion_zone_cached() -> dict:
    """Retorna config de exclusion_zone, carregando do YAML apenas na primeira vez."""
    global _exclusion_zone_cache
    if _exclusion_zone_cache is not None:  # fast path (sem lock)
        return _exclusion_zone_cache
    with _exclusion_zone_lock:
        if _exclusion_zone_cache is None:  # double-check dentro do lock
            try:
                from config_loader import ConfigLoader
                import utils as _utils
                cfg_path = str(_utils.resolve_resource_path("config.yaml"))
                cfg = ConfigLoader(cfg_path)
                _exclusion_zone_cache = cfg.exclusion_zone
            except Exception as e:
                log.warning("[exclusion_zone] Erro ao carregar config: %s. Desabilitado.", e)
                _exclusion_zone_cache = {"enabled": False}
    return _exclusion_zone_cache


def invalidate_exclusion_zone_cache() -> None:
    """Invalida o cache da exclusion_zone (chame após salvar config.yaml no runtime)."""
    global _exclusion_zone_cache
    _exclusion_zone_cache = None
    log.info("[exclusion_zone] Cache invalidado — será recarregado na próxima inspeção")


# -----------------------------
# Estruturas de dados
# -----------------------------


@dataclass
class Detection:
    cls_id: int
    cls_name: str
    conf: float
    bbox: Tuple[float, float, float, float]  # x1, y1, x2, y2
    area: float


@dataclass
class YOLOConfig:
    model_path: str
    class_names: List[str]          # índice -> nome da classe
    defect_classes: List[str]       # classes consideradas defeito
    conf_thresholds: Dict[str, float]
    min_areas: Dict[str, float]
    device: str = "auto"            # "auto", "cuda", "cuda:0" ou "cpu"
    img_size: int = 640
    infer_conf: float = 0.01        # conf para a chamada do modelo (pré-filtro)
    infer_iou: float = 0.3          # IoU do NMS na chamada do modelo (mais agressivo)
    infer_max_det: int = 100        # máximo de detecções por imagem (reduzido)
    allow_multiple_detections_per_class: bool = False  # permitir múltiplos bboxes por classe
    area_normalization: float = 1000.0  # divisor para normalização de área no score


# -----------------------------
# Pré-processamento
# -----------------------------


def get_rembg_session(model_name: str = "u2netp"):
    """Retorna sessão rembg cached (thread-safe, cria apenas uma vez)."""
    global _rembg_session_cache
    if _rembg_session_cache is not None:
        return _rembg_session_cache
    with _rembg_session_lock:
        if _rembg_session_cache is None and REMBG_AVAILABLE and new_session is not None:
            log.info("[rembg] Criando sessão ONNX '%s' (será reutilizada)", model_name)
            _rembg_session_cache = new_session(model_name)
            log.info("[rembg] Sessão '%s' pronta", model_name)
    return _rembg_session_cache


def gerar_mascara_rembg(
    img: np.ndarray,
    alpha_threshold: int = 128,
    post_process: bool = True,
    kernel_size: int = 7,
    session=None,
    debug_save: bool = False,
    erode_pixels: int = 5,
    use_convex_hull: bool = True,
) -> np.ndarray:
    """Gera máscara binária usando rembg.
    
    Args:
        img: Imagem de entrada (grayscale ou BGR)
        alpha_threshold: Threshold para binarizar canal alpha (128 = 50% confiança)
        post_process: Se True, aplica morfologia
        kernel_size: Tamanho do kernel morfológico
        session: Sessão rembg pré-carregada (evita recriar ONNX a cada chamada)
        debug_save: Se True, grava PNGs de debug em debug_rembg/
        erode_pixels: Pixels para erodir a borda da máscara (elimina halo de fundo)
        use_convex_hull: Se True, preenche a máscara com convex hull (elimina buracos internos)
        
    Returns:
        Mascara binária (uint8, 0 ou 255)
    """
    if not REMBG_AVAILABLE:
        raise ImportError(
            "rembg não está instalado ou está sem backend ONNX. "
            "Instale com: pip install 'rembg[cpu]' ou pip install 'rembg[gpu]'"
        )
    
    if img is None:
        raise ValueError("img não pode ser None")
    
    # Usar sessão fornecida ou cache global
    sess = session or get_rembg_session()
    
    # Converter para BGR se necessário (rembg espera BGR/RGB)
    if len(img.shape) == 2:
        img_bgr = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    elif len(img.shape) == 3 and img.shape[2] == 1:
        img_gray = np.squeeze(img, axis=2)
        img_bgr = cv2.cvtColor(img_gray, cv2.COLOR_GRAY2BGR)
    else:
        img_bgr = img
    
    # Aplicar rembg - retorna imagem RGBA
    try:
        output = remove(img_bgr, session=sess, post_process_mask=True)
    except Exception as e:
        raise RuntimeError(f"Erro ao executar rembg: {e}")
    
    if output.shape[2] != 4:
        raise ValueError("rembg não retornou imagem RGBA")
    
    alpha_channel = output[:, :, 3]
    
    # Suavizar canal alpha antes de binarizar (reduz ruído nas bordas)
    alpha_smooth = cv2.GaussianBlur(alpha_channel, (5, 5), 0)
    
    # Binarizar máscara
    _, mask_binary = cv2.threshold(alpha_smooth, alpha_threshold, 255, cv2.THRESH_BINARY)
    
    log.debug("[rembg] Canal alpha: min=%d, max=%d, média=%.1f",
              alpha_channel.min(), alpha_channel.max(), alpha_channel.mean())
    
    # Validar qualidade da máscara
    total_pixels = mask_binary.shape[0] * mask_binary.shape[1]
    foreground_pixels = np.count_nonzero(mask_binary)
    coverage = foreground_pixels / total_pixels
    
    log.debug("[rembg] Cobertura da máscara: %.1f%% (%d/%d pixels)",
              coverage * 100, foreground_pixels, total_pixels)
    
    # Salvar imagens de debug apenas se solicitado
    if debug_save:
        debug_dir = "debug_rembg"
        os.makedirs(debug_dir, exist_ok=True)
        cv2.imwrite(f"{debug_dir}/01_input_for_mask.png", img_bgr)
        cv2.imwrite(f"{debug_dir}/03_alpha_channel.png", alpha_channel)
        cv2.imwrite(f"{debug_dir}/03b_alpha_smooth.png", alpha_smooth)
        cv2.imwrite(f"{debug_dir}/04_mask_binary.png", mask_binary)
    
    if coverage < 0.02:
        log.warning("[rembg] Máscara muito pequena (%.1f%%)", coverage * 100)
    
    # Post-processamento morfológico
    if post_process and kernel_size > 0:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kernel_size, kernel_size))
        mask_binary = cv2.morphologyEx(mask_binary, cv2.MORPH_CLOSE, kernel)
        mask_binary = cv2.morphologyEx(mask_binary, cv2.MORPH_OPEN, kernel)
        
        # Maior componente conectado
        num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(
            mask_binary, connectivity=8
        )
        if num_labels > 1:
            areas = stats[1:, cv2.CC_STAT_AREA]
            largest_idx = int(np.argmax(areas)) + 1
            mask_binary = (labels == largest_idx).astype(np.uint8) * 255
    
    # Convex hull: preenche buracos internos (peças industriais são tipicamente convexas)
    if use_convex_hull:
        contours, _ = cv2.findContours(mask_binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if contours:
            largest_contour = max(contours, key=cv2.contourArea)
            hull = cv2.convexHull(largest_contour)
            mask_binary = np.zeros_like(mask_binary)
            cv2.drawContours(mask_binary, [hull], -1, 255, -1)
    
    # Erosão: encolhe a borda da máscara para eliminar halo de fundo
    if erode_pixels > 0:
        erode_kernel = cv2.getStructuringElement(
            cv2.MORPH_ELLIPSE, (erode_pixels * 2 + 1, erode_pixels * 2 + 1)
        )
        mask_binary = cv2.erode(mask_binary, erode_kernel, iterations=1)
    
    if debug_save:
        cv2.imwrite(f"{debug_dir}/05_mask_final.png", mask_binary)
            
    return mask_binary


def remover_fundo_rembg(
    img_gradient: np.ndarray,
    alpha_threshold: int = 128,
    post_process: bool = True,
    kernel_size: int = 7,
    session=None,
    debug_save: bool = False,
    erode_pixels: int = 5,
    use_convex_hull: bool = True,
) -> Tuple[np.ndarray, np.ndarray]:
    """Wrapper para manter compatibilidade. Calcula máscara e aplica ao gradient."""
    
    mask_binary = gerar_mascara_rembg(
        img_gradient, 
        alpha_threshold=alpha_threshold,
        post_process=post_process,
        kernel_size=kernel_size,
        session=session,
        debug_save=debug_save,
        erode_pixels=erode_pixels,
        use_convex_hull=use_convex_hull,
    )

    # Garantir que gradient está em grayscale para aplicar a máscara
    if len(img_gradient.shape) == 2:
        gradient_gray = img_gradient
    elif len(img_gradient.shape) == 3 and img_gradient.shape[2] == 1:
        gradient_gray = np.squeeze(img_gradient, axis=2)
    elif len(img_gradient.shape) == 3 and img_gradient.shape[2] == 3:
        gradient_gray = cv2.cvtColor(img_gradient, cv2.COLOR_BGR2GRAY)
    else:
        gradient_gray = img_gradient
    
    # Aplicar máscara (fundo vira preto)
    gradient_clean = cv2.bitwise_and(gradient_gray, gradient_gray, mask=mask_binary)
    
    return gradient_clean, mask_binary


def preprocess_for_yolo(gradient_img: np.ndarray, img_size: int = 640) -> np.ndarray:
    """Prepara GRADIENT para YOLO: uint8, 3 canais.

    Nota: não faz resize aqui. O resize/letterbox deve ser feito pelo Ultralytics
    via parâmetro `imgsz` na chamada do modelo.
    """
    if gradient_img is None:
        raise ValueError("gradient_img é None")

    img = gradient_img
    if img.dtype != np.uint8:
        img = np.clip(img, 0, 255).astype(np.uint8)

    if len(img.shape) == 2 or (img.ndim == 3 and img.shape[2] == 1):
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)

    return img


# -----------------------------
# Inspetor YOLO
# -----------------------------


class YOLOInspector:
    """Inspetor de defeitos baseado em YOLO, operando sobre imagens gradient."""

    def __init__(self, config: YOLOConfig):
        if YOLO is None:
            raise ImportError("Instale 'ultralytics' (pip install ultralytics).")

        self.config = config
        self.model = self._load_model()

    def _resolve_device(self, torch_module) -> str:
        requested = str(self.config.device or "auto").strip().lower()
        if requested == "gpu":
            requested = "cuda"

        cuda_available = bool(torch_module.cuda.is_available())

        if requested == "auto":
            if cuda_available:
                try:
                    gpu_name = torch_module.cuda.get_device_name(0)
                except Exception:
                    gpu_name = "CUDA"
                log.info(
                    "[YOLOInspector] Device auto: usando CUDA (%s, torch CUDA %s)",
                    gpu_name,
                    getattr(torch_module.version, "cuda", None),
                )
                return "cuda"
            log.info("[YOLOInspector] Device auto: CUDA indisponível, usando CPU")
            return "cpu"

        if requested.startswith("cuda"):
            if cuda_available:
                return requested
            log.warning(
                "[YOLOInspector] CUDA solicitado (%s), mas indisponível. Mudando para CPU.",
                requested,
            )
            return "cpu"

        if requested == "cpu":
            return "cpu"

        log.warning("[YOLOInspector] Device inválido %r. Usando seleção automática.", requested)
        self.config.device = "auto"
        return self._resolve_device(torch_module)

    def _load_model(self):
        import torch
        import time

        self.config.device = self._resolve_device(torch)
        
        try:
            model = YOLO(self.config.model_path)  # type: ignore[misc]
            if hasattr(model, "to"):
                model.to(self.config.device)
            log.info("[YOLOInspector] Modelo carregado: %s (device: %s)", self.config.model_path, self.config.device)
            
            # Warmup: primeira inferência YOLO é lenta (inicializa kernels/cache)
            # Fazer warmup com imagem dummy para que imagens reais sejam rápidas
            try:
                import numpy as np
                t0 = time.perf_counter()
                dummy = np.zeros((self.config.img_size, self.config.img_size, 3), dtype=np.uint8)
                model.predict(
                    dummy,
                    verbose=False,
                    conf=0.5,
                    imgsz=self.config.img_size,
                    device=self.config.device,
                )
                elapsed = time.perf_counter() - t0
                log.info("[YOLOInspector] Warmup concluído em %.2fs", elapsed)
            except Exception as we:
                log.warning("[YOLOInspector] Aviso: warmup falhou (%s), primeira inferência será mais lenta", we)
            
            return model
        except Exception as e:
            raise RuntimeError(f"Falha ao carregar modelo YOLO: {e}")

    def _postprocess(self, yolo_result) -> List[Detection]:
        """Converte resultado Ultralytics -> lista de Detection.

        O Ultralytics já devolve `boxes.xyxy` nas coordenadas do frame de entrada
        (antes do letterbox), então não precisamos reescalar manualmente.
        """
        dets: List[Detection] = []

        if not yolo_result:
            return dets

        r0 = yolo_result[0]
        if r0.boxes is None or len(r0.boxes) == 0:
            return dets

        boxes = r0.boxes.xyxy.cpu().numpy()
        confs = r0.boxes.conf.cpu().numpy()
        cls_ids = r0.boxes.cls.cpu().numpy().astype(int)

        for box, conf, cid in zip(boxes, confs, cls_ids):
            x1, y1, x2, y2 = box
            w_box = max(0.0, x2 - x1)
            h_box = max(0.0, y2 - y1)
            area = w_box * h_box

            cls_name = (
                self.config.class_names[cid]
                if 0 <= cid < len(self.config.class_names)
                else f"class_{cid}"
            )

            dets.append(
                Detection(
                    cls_id=cid,
                    cls_name=cls_name,
                    conf=float(conf),
                    bbox=(float(x1), float(y1), float(x2), float(y2)),
                    area=float(area),
                )
            )
        return dets

    def _filter_defects(self, detections: List[Detection]) -> List[Detection]:
        """Aplica filtros por classe, confiança e área mínima + remove sobreposições."""
        # Primeiro filtro: classe, confiança, área
        filtered: List[Detection] = []
        for d in detections:
            if d.cls_name not in self.config.defect_classes:
                continue
            conf_min = self.config.conf_thresholds.get(d.cls_name, 0.5)
            if d.conf < conf_min:
                continue
            area_min = self.config.min_areas.get(d.cls_name, 0.0)
            if d.area < area_min:
                continue
            filtered.append(d)
        
        # Segundo filtro: remover sobreposições (NMS adicional)
        filtered = self._remove_overlapping_detections(filtered)
        out = self._keep_best_per_class(filtered)
        return out
    
    def _remove_overlapping_detections(self, detections: List[Detection], iou_threshold: float = 0.3) -> List[Detection]:
        """Remove detecções sobrepostas mantendo a de maior confiança."""
        if len(detections) <= 1:
            return detections
        
        # Ordenar por confiança decrescente
        sorted_dets = sorted(detections, key=lambda x: x.conf, reverse=True)
        kept = []
        
        for det in sorted_dets:
            # Verificar se sobrepõe com alguma detecção já mantida
            overlaps = False
            for kept_det in kept:
                iou = self._calculate_iou(det.bbox, kept_det.bbox)
                if iou > iou_threshold:
                    overlaps = True
                    break
            
            if not overlaps:
                kept.append(det)
        
        return kept

    def _keep_best_per_class(self, detections: List[Detection]) -> List[Detection]:
        """Mantém apenas a detecção de maior confiança por classe.
        
        Apenas se allow_multiple_detections_per_class=False.
        """
        if self.config.allow_multiple_detections_per_class or len(detections) <= 1:
            return detections

        by_class: dict[str, list[Detection]] = {}
        for det in detections:
            by_class.setdefault(det.cls_name, []).append(det)

        return [max(dets, key=lambda d: d.conf) for dets in by_class.values()]

    def _calculate_iou(self, bbox1: tuple, bbox2: tuple) -> float:
        """Calcula Intersection over Union entre duas bboxes."""
        x1_1, y1_1, x2_1, y2_1 = bbox1
        x1_2, y1_2, x2_2, y2_2 = bbox2
        
        # Interseção
        x1_inter = max(x1_1, x1_2)
        y1_inter = max(y1_1, y1_2)
        x2_inter = min(x2_1, x2_2)
        y2_inter = min(y2_1, y2_2)
        
        if x2_inter <= x1_inter or y2_inter <= y1_inter:
            return 0.0
        
        inter_area = (x2_inter - x1_inter) * (y2_inter - y1_inter)
        
        # União
        area1 = (x2_1 - x1_1) * (y2_1 - y1_1)
        area2 = (x2_2 - x1_2) * (y2_2 - y1_2)
        union_area = area1 + area2 - inter_area
        
        if union_area <= 0:
            return 0.0
        
        return inter_area / union_area

    def _compute_score(self, defects: List[Detection]) -> float:
        """Score global da peça combinando confiança e área."""
        if not defects:
            return 0.0
        norm = self.config.area_normalization
        scores = [d.conf * np.log1p(d.area / norm) for d in defects]
        return float(max(scores))

    def inspect(
        self, 
        gradient_img: np.ndarray, 
        segmentation_mask: np.ndarray | None = None,
        original_gradient: np.ndarray | None = None,
        exclusion_zone: dict | None = None,
    ) -> Dict[str, Any]:
        """
        Analisa a imagem gradient e devolve:
        {
            "approved": bool,
            "score": float,
            "detections": [Detection...],
            "defects": [Detection...],
            "reason": str,
            "bore_info": dict | None
        }
        
        Args:
            gradient_img: Imagem gradient para análise (pode ser pós-rembg)
            segmentation_mask: Máscara binária do rembg para filtrar detecções fora da peça
            original_gradient: Imagem gradient ORIGINAL (antes do rembg) para detecção do bore
            exclusion_zone: Configuração da zona de exclusão (evita recarregar config.yaml)
        """
        if gradient_img is None:
            raise ValueError("gradient_img é None")

        img_in = preprocess_for_yolo(gradient_img, self.config.img_size)
        results = self.model(
            img_in,
            imgsz=self.config.img_size,
            conf=self.config.infer_conf,
            iou=self.config.infer_iou,
            max_det=self.config.infer_max_det,
            agnostic_nms=True,  # NMS cross-class para evitar duplicatas
            verbose=False,
        )
        all_dets = self._postprocess(results)


        # Filtro por máscara de segmentação (rembg).
        # Evita considerar bboxes que caem majoritariamente no fundo removido.
        if segmentation_mask is not None:
            if segmentation_mask.dtype != np.uint8:
                segmentation_mask = segmentation_mask.astype(np.uint8)
            h_m, w_m = segmentation_mask.shape[:2]
            kept: List[Detection] = []
            for d in all_dets:
                x1, y1, x2, y2 = d.bbox
                ix1 = int(max(0, min(w_m, round(x1))))
                iy1 = int(max(0, min(h_m, round(y1))))
                ix2 = int(max(0, min(w_m, round(x2))))
                iy2 = int(max(0, min(h_m, round(y2))))

                if ix2 <= ix1 or iy2 <= iy1:
                    continue

                crop = segmentation_mask[iy1:iy2, ix1:ix2]
                if crop.size == 0:
                    continue

                # Exigir que pelo menos metade da bbox esteja sobre a peça
                coverage = float(np.mean(crop > 0))
                if coverage >= 0.50:
                    kept.append(d)
            all_dets = kept

        # --- Filtro de exclusão dinâmica do bore central ---
        exclusion = exclusion_zone or {}
        bore_info = None  # Para visualização posterior
        if exclusion.get("enabled", False) and exclusion.get("method", "") == "dynamic_bore":
            expected_radius = exclusion.get("expected_radius", 387)
            radius_tol = exclusion.get("radius_tolerance", 30)
            exclusion_radius = exclusion.get("exclusion_radius", 130)
            # Detectar bore na imagem ORIGINAL (antes do rembg) para melhor detecção
            img_for_bore = original_gradient if original_gradient is not None else gradient_img
            bore = detectar_bore_v3(img_for_bore, expected_radius, radius_tol)
            if bore:
                bx, by, br = bore
                bore_info = {"x": bx, "y": by, "radius": br, "exclusion_radius": exclusion_radius}
                filtered = []
                for d in all_dets:
                    # Centro da bbox
                    x1, y1, x2, y2 = d.bbox
                    cx = (x1 + x2) / 2
                    cy = (y1 + y2) / 2
                    dist = ((cx - bx) ** 2 + (cy - by) ** 2) ** 0.5
                    # Se centro da bbox está dentro do círculo de exclusão, descarta
                    if dist < exclusion_radius:
                        continue
                    filtered.append(d)
                all_dets = filtered

        # Aplicar bbox único por classe a TODAS as detecções (não só defeitos)
        all_dets = self._keep_best_per_class(all_dets)
        
        defects = self._filter_defects(all_dets)
        score = self._compute_score(defects)

        approved = len(defects) == 0
        if approved:
            reason = "Sem defeitos acima dos limites configurados"
        else:
            worst = max(defects, key=lambda d: d.conf)
            reason = (
                f"Defeitos detectados. Pior: {worst.cls_name} "
                f"(conf={worst.conf:.2f}, area={worst.area:.0f})"
            )

        return {
            "approved": approved,
            "bore_info": bore_info,  # Dados do bore para visualização
            "score": score,
            "detections": all_dets,
            "defects": defects,
            "reason": reason,
        }

    @staticmethod
    def draw_on_normal(
        normal_img: np.ndarray,
        detections: List[Detection],
        color: Tuple[int, int, int] = (0, 0, 255),
    ) -> np.ndarray:
        """Desenha bboxes em cima da imagem NORMAL para visualização.
        
        Args:
            normal_img: Imagem base
            detections: Lista de detecções para desenhar
            color: Cor das bboxes dos defeitos
        """
        if normal_img is None:
            raise ValueError("normal_img é None")

        vis = normal_img.copy()
        # Converter para BGR se necessário
        if len(vis.shape) == 2:
            vis = cv2.cvtColor(vis, cv2.COLOR_GRAY2BGR)
        elif len(vis.shape) == 3 and vis.shape[2] == 1:
            vis = cv2.cvtColor(np.squeeze(vis, axis=2), cv2.COLOR_GRAY2BGR)

        # Desenhar detecções
        for d in detections:
            x1, y1, x2, y2 = map(int, d.bbox)
            cv2.rectangle(vis, (x1, y1), (x2, y2), color, 2)
            label = f"{d.cls_name} {d.conf:.2f}"
            cv2.putText(
                vis,
                label,
                (x1, max(0, y1 - 5)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.4,
                color,
                1,
                cv2.LINE_AA,
            )
        return vis


# -----------------------------
# Função única de avaliação
# (usada em SIMULAÇÃO e REMOTO)
# -----------------------------


def avaliar_par(
    inspector: YOLOInspector,
    img_normal: np.ndarray | None,
    img_gradient: np.ndarray,
    segmentation_mode: str = "rembg",
    rembg_config: Dict[str, Any] | None = None,
    invert_gradient: bool = True,
    # Parâmetros deprecados mantidos por compatibilidade
    remover_fundo: bool | None = None,
    fundo_threshold: int = 30,
    kernel_size: int = 7,
    roi_mode: str = "peca",
    mask_source: str = "gradient",
    use_otsu: bool = True,
    erode_iterations: int = 3,
    dilate_iterations: int = 1,
) -> Dict[str, Any]:
    """Avalia uma imagem GRADIENT com arquitetura simplificada.

    **Modos de segmentação:**
    - "rembg": Segmentação automática com deep learning (robusto a iluminação)
    - "threshold": Segmentação por Otsu threshold (robusto para fundo escuro)
    - "disabled": Analisa imagem inteira sem filtro

    Args:
        inspector: Instância do YOLOInspector configurado
        img_normal: Imagem normal (para visualização; pode ser None)
        img_gradient: Imagem gradient (usada para detecção)
        segmentation_mode: Modo de segmentação ("rembg" | "threshold" | "disabled")
        rembg_config: Dict com configurações rembg (model, alpha_threshold, etc.)
        invert_gradient: Se True, inverte valores do gradient
        
        Parâmetros deprecados (ignorados): remover_fundo, fundo_threshold, kernel_size,
        roi_mode, mask_source, use_otsu, erode_iterations, dilate_iterations

    Retorno:
        {
            "approved": bool,
            "score": float,
            "reason": str,
            "detections": [Detection...],   # todas as detecções
            "defects": [Detection...],      # após filtros
            "vis_normal": np.ndarray        # normal com bboxes desenhadas
        }
    """
    if img_gradient is None:
        raise ValueError("img_gradient é None")

    # 1. Inverter gradient se configurado
    if invert_gradient:
        # Inversão já produz uma cópia implícita (novo array)
        if img_gradient.dtype == np.uint8:
            gradient_processed = (255 - img_gradient).astype(np.uint8)
        else:
            gradient_processed = (img_gradient.max() - img_gradient).astype(np.uint8)
    else:
        # Sem inversão: reutilizar array original (sem cópia desnecessária)
        gradient_processed = img_gradient

    # Guardar imagem original (pré-rembg) para detecção do bore
    gradient_original = gradient_processed.copy()

    # 2. Aplicar segmentação conforme modo
    segmentation_mask = None
    
    if segmentation_mode == "rembg":
        # Modo rembg: Segmentação automática com deep learning aplicada na GRADIENT
        if rembg_config is None:
            rembg_config = {
                "alpha_threshold": 128,
                "post_process": True,
                "kernel_size": 7,
                "erode_pixels": 5,
                "use_convex_hull": True,
            }
        
        try:
            # Usar sessão rembg fornecida via rembg_config ou cache global
            rembg_sess = rembg_config.get("_session") if rembg_config else None
            gradient_clean, segmentation_mask = remover_fundo_rembg(
                gradient_processed,
                alpha_threshold=rembg_config.get("alpha_threshold", 128),
                post_process=rembg_config.get("post_process", True),
                kernel_size=rembg_config.get("kernel_size", 7),
                session=rembg_sess,
                debug_save=rembg_config.get("debug_save", False),
                erode_pixels=rembg_config.get("erode_pixels", 5),
                use_convex_hull=rembg_config.get("use_convex_hull", True),
            )
            gradient_processed = gradient_clean
            log.debug("[avaliar_par] rembg aplicado com sucesso na GRADIENT")

        except Exception as e:
            log.warning("[avaliar_par] Erro em rembg (%s). Usando imagem sem segmentação.", e)
            segmentation_mask = None
    
    # Modo "disabled": não aplica filtro

    # 3. Obter config de exclusão (cache no módulo para evitar I/O a cada frame)
    _exclusion_zone = _get_exclusion_zone_cached()

    # 4. Executar inspeção
    result = inspector.inspect(
        gradient_processed,
        segmentation_mask=segmentation_mask if segmentation_mode == "rembg" else None,
        original_gradient=gradient_original,
        exclusion_zone=_exclusion_zone,
    )

    # 4. Visualização GRADIENT: desenhar defeitos + círculo de exclusão
    # Usar gradient com fundo removido (se rembg ativo) para visualização fiel
    if segmentation_mask is not None:
        vis_base = gradient_original.copy()
        # Aplicar máscara rembg: fundo vira preto
        if vis_base.ndim == 2:
            vis_base = cv2.bitwise_and(vis_base, vis_base, mask=segmentation_mask)
        elif vis_base.ndim == 3 and vis_base.shape[2] == 1:
            vis_base = cv2.bitwise_and(vis_base, vis_base, mask=segmentation_mask)
        else:
            for c in range(vis_base.shape[2]):
                vis_base[:, :, c] = cv2.bitwise_and(
                    vis_base[:, :, c], vis_base[:, :, c], mask=segmentation_mask
                )
    else:
        vis_base = gradient_original
    vis_gradient = YOLOInspector.draw_on_normal(
        vis_base, 
        result["defects"],
    )

    # 5. Desenhar círculo de exclusão do bore na GRADIENT (coordenadas são da gradient)
    bore_info = result.get("bore_info")
    if bore_info:
        bx, by = bore_info["x"], bore_info["y"]
        br = bore_info["radius"]
        excl_r = bore_info["exclusion_radius"]
        # Círculo verde: bore detectado
        cv2.circle(vis_gradient, (bx, by), br, (0, 255, 0), 2)
        # Círculo vermelho: zona de exclusão
        cv2.circle(vis_gradient, (bx, by), excl_r, (0, 0, 255), 3)
        # Marcador central
        cv2.drawMarker(vis_gradient, (bx, by), (0, 255, 255), cv2.MARKER_CROSS, 30, 2)
        # Label
        cv2.putText(vis_gradient, f"EXCLUSAO r={excl_r}", (bx - 80, by - excl_r - 10),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)

    # 6. Visualização NORMAL: imagem limpa (sem bboxes)
    if img_normal is not None:
        vis_normal = img_normal.copy()
        if len(vis_normal.shape) == 2:
            vis_normal = cv2.cvtColor(vis_normal, cv2.COLOR_GRAY2BGR)
        elif len(vis_normal.shape) == 3 and vis_normal.shape[2] == 1:
            vis_normal = cv2.cvtColor(np.squeeze(vis_normal, axis=2), cv2.COLOR_GRAY2BGR)
    else:
        vis_normal = vis_gradient.copy()

    result["vis_normal"] = vis_normal
    result["vis_gradient"] = vis_gradient
    # Propagar máscara rembg para evitar 2ª chamada na visualização
    if segmentation_mask is not None:
        result["_segmentation_mask"] = segmentation_mask
    return result


# -----------------------------
# Execução standalone de teste
# -----------------------------


if __name__ == "__main__":
    import sys
    from pathlib import Path

    if len(sys.argv) < 4:
        print("Uso:")
        print("  python detector_yolo.py models/yolo_defeitos.pt img_normal.png img_gradient.png")
        sys.exit(1)

    model_path = sys.argv[1]
    normal_path = sys.argv[2]
    gradient_path = sys.argv[3]

    if not Path(model_path).exists():
        print(f"Modelo não encontrado: {model_path}")
        sys.exit(1)

    img_normal = cv2.imread(normal_path, cv2.IMREAD_GRAYSCALE)
    img_gradient = cv2.imread(gradient_path, cv2.IMREAD_GRAYSCALE)

    if img_normal is None:
        print(f"Falha ao carregar NORMAL: {normal_path}")
        sys.exit(1)
    if img_gradient is None:
        print(f"Falha ao carregar GRADIENT: {gradient_path}")
        sys.exit(1)

    # Ajustar para as classes/limiares do seu dataset
    class_names = [
        "poro",
        "risco_superficial",
        "risco_profundo",
        "amassado",
        "sujeira",
        "outro_defeito",
    ]

    cfg = YOLOConfig(
        model_path=model_path,
        class_names=class_names,
        defect_classes=class_names,
        conf_thresholds={
            "poro": 0.4,
            "risco_superficial": 0.45,
            "risco_profundo": 0.4,
            "amassado": 0.4,
            "sujeira": 0.45,
            "outro_defeito": 0.4,
        },
        min_areas={
            "poro": 10.0,
            "risco_superficial": 20.0,
            "risco_profundo": 20.0,
            "amassado": 30.0,
            "sujeira": 20.0,
            "outro_defeito": 15.0,
        },
        device="cuda",
        img_size=640,
    )

    inspector = YOLOInspector(cfg)
    result = avaliar_par(inspector, img_normal, img_gradient)

    print("=" * 60)
    print("APROVADA :", result["approved"])
    print("SCORE    :", result["score"])
    print("MOTIVO   :", result["reason"])
    print("DEFEITOS :")
    for d in result["defects"]:
        print(f" - {d.cls_name} conf={d.conf:.2f} area={d.area:.0f} bbox={d.bbox}")
    print("=" * 60)

    cv2.imshow("NORMAL + defeitos", result["vis_normal"])
    cv2.waitKey(0)
    cv2.destroyAllWindows()
