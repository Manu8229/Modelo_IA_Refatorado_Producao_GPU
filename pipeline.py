"""
pipeline.py

Pipeline unificada para inspeção visual, usada tanto pelo CLI (main.py)
quanto pela GUI (desktop_gui.py).

A arquitetura é:
- GRADIENT: imagem efetivamente analisada pelo YOLO
- NORMAL: opcional, apenas para visualização e overlay de boxes
"""

from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import cv2
import numpy as np

from config_loader import load_config
from detector_yolo import (
    Detection,
    YOLOConfig,
    YOLOInspector,
    avaliar_par,
    get_rembg_session,
    REMBG_AVAILABLE,
)
from utils import resolve_resource_path

log = logging.getLogger(__name__)


@dataclass
class PreprocessingConfig:
    """Configuração de pré-processamento imutável."""
    segmentation_mode: str
    rembg: Dict
    invert_gradient: bool
    rembg_session: Optional[Any] = None  # Sessão rembg pré-carregada (thread-safe)
    
    @classmethod
    def from_config(cls, cfg) -> 'PreprocessingConfig':
        """Cria configuração a partir do config.yaml carregado."""
        return cls(
            segmentation_mode=cfg.segmentation_mode,
            rembg=cfg.rembg_config,
            invert_gradient=cfg.invert_gradient,
        )


def draw_boxes(
    gray_or_bgr: Optional[np.ndarray], 
    dets: List[Detection],
) -> Optional[np.ndarray]:
    """Desenha bboxes na imagem.
    
    Args:
        gray_or_bgr: Imagem base (grayscale ou BGR)
        dets: Lista de detecções
    
    Returns:
        Imagem BGR com boxes desenhadas, ou None se entrada for None
    """
    if gray_or_bgr is None:
        return None

    vis = gray_or_bgr.copy()
    if vis.ndim == 2:
        vis = cv2.cvtColor(vis, cv2.COLOR_GRAY2BGR)

    # Desenhar detecções (vermelho para defeitos)
    for det in dets:
        x1, y1, x2, y2 = [int(coord) for coord in det.bbox]
        color = (0, 0, 255)  # vermelho para defeitos
        cv2.rectangle(vis, (x1, y1), (x2, y2), color, 2)
        
        # Label com confiança
        label = f"{det.cls_name}: {det.conf:.2f}"
        label_size = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)[0]
        cv2.rectangle(
            vis,
            (x1, y1 - label_size[1] - 10),
            (x1 + label_size[0], y1),
            color,
            -1,
        )
        cv2.putText(
            vis,
            label,
            (x1, y1 - 5),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )

    return vis


class InspectionPipeline:
    """Pipeline centralizada para inspeção visual."""
    
    def __init__(
        self,
        inspector: YOLOInspector,
        preprocessing: PreprocessingConfig,
    ):
        """
        Args:
            inspector: YOLOInspector já inicializado
            preprocessing: Configuração de pré-processamento
        """
        self.inspector = inspector
        self.preprocessing = preprocessing
    
    def _create_vis_gradient(self, gradient_img: np.ndarray, result: Dict[str, Any]) -> np.ndarray:
        """Cria visualização da gradient reutilizando a máscara já calculada.
        
        OTIMIZAÇÃO: Não chama rembg novamente — usa roi_mask do resultado de
        avaliar_par() que já executou a segmentação.
        """
        # Converter para BGR robusto (2D, 1-ch, ou 3-ch)
        def _to_bgr(img: np.ndarray) -> np.ndarray:
            if img.ndim == 2:
                return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
            if img.ndim == 3 and img.shape[2] == 1:
                return cv2.cvtColor(np.squeeze(img, axis=2), cv2.COLOR_GRAY2BGR)
            if img.ndim == 3 and img.shape[2] == 3:
                return img.copy()
            # RGBA ou outro — tentar converter
            return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR) if img.ndim == 2 else img.copy()

        # Reutilizar máscara rembg do resultado (evita 2ª chamada)
        seg_mask = result.get("_segmentation_mask")
        if self.preprocessing.segmentation_mode == "rembg" and seg_mask is not None:
            processed_bgr = _to_bgr(gradient_img)
            # Aplicar máscara: fundo vira preto
            for c in range(3):
                processed_bgr[:, :, c] = cv2.bitwise_and(
                    processed_bgr[:, :, c], processed_bgr[:, :, c], mask=seg_mask
                )
            return draw_boxes(processed_bgr, result["defects"])
        
        # Fallback sem máscara
        processed_bgr = _to_bgr(gradient_img)
        
        return draw_boxes(processed_bgr, result["defects"])
    
    def run(self, normal_img: Optional[np.ndarray], gradient_img: np.ndarray) -> Dict:
        """
        Executa pipeline de inspeção.
        
        Args:
            normal_img: Imagem NORMAL (opcional, só para visualização)
            gradient_img: Imagem GRADIENT (obrigatória, efetivamente analisada)
        
        Returns:
            Dicionário com:
                - approved: bool - se a peça foi aprovada
                - score: float - pontuação/confiança
                - reason: str - motivo da decisão
                - defects: List[Detection] - defeitos encontrados
                - vis_normal: np.ndarray - imagem NORMAL com boxes (BGR)
        """
        if gradient_img is None:
            raise ValueError("gradient_img não pode ser None")
        
        # Caso 1: Apenas GRADIENT disponível
        if normal_img is None:
            # Usar avaliar_par() que inclui REMBG se configurado
            result = avaliar_par(
                self.inspector,
                img_normal=None,
                img_gradient=gradient_img,
                segmentation_mode=self.preprocessing.segmentation_mode,
                rembg_config=self.preprocessing.rembg,
                invert_gradient=self.preprocessing.invert_gradient,
            )
            
            # Usar vis_gradient de avaliar_par() que já inclui círculo de exclusão
            vis_gradient = result.get("vis_gradient")
            if vis_gradient is None:
                vis_gradient = self._create_vis_gradient(gradient_img, result)
            
            return {
                "approved": result["approved"],
                "score": result["score"],
                "reason": result["reason"],
                "defects": result["defects"],
                "vis_normal": vis_gradient,  # Usar gradient processada como visualização
                "vis_gradient": vis_gradient,
            }
        
        # Caso 2: NORMAL e GRADIENT disponíveis
        else:
            # Verificar se têm mesmo tamanho
            if normal_img.shape[:2] != gradient_img.shape[:2]:
                log.warning(
                    "[pipeline] Tamanhos divergentes: NORMAL %s != GRADIENT %s — usando gradient-only.",
                    normal_img.shape[:2], gradient_img.shape[:2],
                )
                result = avaliar_par(
                    self.inspector,
                    img_normal=None,
                    img_gradient=gradient_img,
                    segmentation_mode=self.preprocessing.segmentation_mode,
                    rembg_config=self.preprocessing.rembg,
                    invert_gradient=self.preprocessing.invert_gradient,
                )
                vis_gradient = result.get("vis_gradient")
                if vis_gradient is None:
                    vis_gradient = self._create_vis_gradient(gradient_img, result)
                return {
                    "approved": result["approved"],
                    "score": result["score"],
                    "reason": result["reason"],
                    "defects": result["defects"],
                    "vis_normal": vis_gradient,
                    "vis_gradient": vis_gradient,
                }
            
            # Usar avaliar_par() que segue a arquitetura v2.0:
            # - GRADIENT é efetivamente analisada
            # - NORMAL é base da visualização
            result = avaliar_par(
                self.inspector,
                img_normal=normal_img,
                img_gradient=gradient_img,
                segmentation_mode=self.preprocessing.segmentation_mode,
                rembg_config=self.preprocessing.rembg,
                invert_gradient=self.preprocessing.invert_gradient,
            )
            
            # Gerar visualizações separadas:
            # - Normal: imagem com defeitos (de avaliar_par)
            # - Gradient: imagem com defeitos + círculo de exclusão (de avaliar_par)
            vis_normal = result.get("vis_normal")
            if vis_normal is None:
                vis_normal = cv2.cvtColor(normal_img, cv2.COLOR_GRAY2BGR) if len(normal_img.shape) == 2 else normal_img.copy()
            vis_gradient = result.get("vis_gradient")
            if vis_gradient is None:
                vis_gradient = self._create_vis_gradient(gradient_img, result)
            
            return {
                "approved": result["approved"],
                "score": result["score"],
                "reason": result["reason"],
                "defects": result["defects"],
                "vis_normal": vis_normal,
                "vis_gradient": vis_gradient,
            }


def load_pipeline(
    config_path: str,
    model_override: Optional[str] = None,
    device_override: Optional[str] = None
) -> InspectionPipeline:
    """
    Carrega pipeline de inspeção a partir do arquivo de configuração.
    
    Args:
        config_path: Caminho para config.yaml
        model_override: Sobrescrever model_path do config (opcional)
        device_override: Sobrescrever device do config (opcional)
    
    Returns:
        InspectionPipeline configurada
    
    Raises:
        FileNotFoundError: Se config não existir
        ValueError: Se configuração for inválida
    """
    # Resolver caminho do config (se não absoluto, considerar relativo ao script)
    config_file = Path(config_path)
    if not config_file.is_absolute():
        # Em modo PyInstaller, resolver via sys._MEIPASS
        if hasattr(sys, '_MEIPASS'):
            config_file = Path(sys._MEIPASS) / config_file
        else:
            script_dir = Path(__file__).parent
            config_file = script_dir / config_file
    
    if not config_file.exists():
        raise FileNotFoundError(f"Arquivo de configuração não encontrado: {config_file}")
    
    # Carregar configuração
    cfg = load_config(str(config_file))
    
    # Preparar YOLOConfig
    model_path = model_override or cfg.model_path
    device = device_override or cfg.device
    
    model_path_resolved = Path(model_path)
    if not model_path_resolved.is_absolute():
        model_path_resolved = resolve_resource_path(model_path)
    
    if not model_path_resolved.exists():
        raise FileNotFoundError(
            f"Modelo YOLO não encontrado: {model_path_resolved}\n"
            f"Path original: {model_path}\n"
            f"PyInstaller mode: {hasattr(sys, '_MEIPASS')}"
        )
    
    yolo_config = YOLOConfig(
        model_path=str(model_path_resolved),  # Usar caminho resolvido
        class_names=cfg.class_names,
        defect_classes=cfg.defect_classes,
        conf_thresholds=cfg.conf_thresholds,
        min_areas=cfg.min_areas,
        device=device,
        img_size=cfg.img_size,
        infer_conf=cfg.infer_conf,
        allow_multiple_detections_per_class=cfg.allow_multiple_detections_per_class,
    )
    
    # Criar YOLOInspector
    inspector = YOLOInspector(yolo_config)
    
    # Preparar configurações de pré-processamento
    preprocessing = PreprocessingConfig.from_config(cfg)
    
    # Pré-carregar sessão rembg se modo ativo (evita criar ONNX session a cada frame)
    if preprocessing.segmentation_mode == "rembg" and REMBG_AVAILABLE:
        rembg_model = preprocessing.rembg.get("model", "u2netp")
        log.info("[Pipeline] Pré-carregando sessão rembg '%s'...", rembg_model)
        sess = get_rembg_session(rembg_model)
        preprocessing.rembg_session = sess
        preprocessing.rembg["_session"] = sess  # backward compat para avaliar_par()
        log.info("[Pipeline] Sessão rembg pronta (sessão cached)")
    
    return InspectionPipeline(
        inspector=inspector,
        preprocessing=preprocessing,
    )