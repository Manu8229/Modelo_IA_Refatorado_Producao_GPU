"""
config_loader.py

Carrega e valida configurações do arquivo config.yaml
"""

import logging
from pathlib import Path
from typing import Dict, List, Any, Optional

import yaml

_logger = logging.getLogger(__name__)


class ConfigLoader:
    """Carrega configurações do arquivo YAML."""

    def __init__(self, config_path: str = "config.yaml"):
        self.config_path = Path(config_path)
        self._config: Dict[str, Any] = {}
        self._load()

    @property
    def exclusion_zone(self) -> dict:
        """Configuração da zona de exclusão dinâmica do bore."""
        return self._config.get("exclusion_zone", {
            "enabled": False,
            "method": "dynamic_bore",
            "expected_radius": 387,
            "radius_tolerance": 30,
            "exclusion_radius": 130,
        })

    def _load(self) -> None:
        """Carrega o arquivo YAML."""
        if not self.config_path.exists():
            raise FileNotFoundError(f"Arquivo de configuração não encontrado: {self.config_path}")

        with open(self.config_path, "r", encoding="utf-8") as f:
            self._config = yaml.safe_load(f) or {}

        issues = self.validate()
        for issue in issues:
            _logger.warning("Config: %s", issue)

    # Valores críticos de produção — qualquer divergência gera WARNING no log
    _PRODUCTION_DEFAULTS = {
        "model.path": "models\\modelo_1280_poro\\weights\\best.pt",
        "model.img_size": 1280,
        "preprocessing.segmentation_mode": "rembg",
        "preprocessing.rembg.model": "u2netp",
        "preprocessing.rembg.alpha_threshold": 128,
        "preprocessing.rembg.erode_pixels": 5,
    }

    def _get_nested(self, dotted_key: str) -> Any:
        """Acessa valor aninhado via chave pontuada (ex: 'model.img_size')."""
        keys = dotted_key.split(".")
        val: Any = self._config
        for k in keys:
            if not isinstance(val, dict):
                return None
            val = val.get(k)
        return val

    def validate(self) -> List[str]:
        """Valida as configurações e retorna lista de problemas encontrados."""
        issues: List[str] = []

        model_path = Path(self._config.get("model", {}).get("path", ""))
        if model_path.name and not model_path.exists():
            issues.append(f"Modelo não encontrado: {model_path}")

        device = str(self._config.get("model", {}).get("device", "auto")).strip().lower()
        if device not in {"auto", "cpu", "cuda"} and not device.startswith("cuda:"):
            issues.append(
                f"model.device inválido: {device!r}. Use 'auto', 'cuda', 'cuda:0' ou 'cpu'."
            )

        if not self._config.get("classes", {}).get("names"):
            issues.append("Nenhuma classe definida em classes.names")

        # Validação de valores críticos de produção
        for key, expected in self._PRODUCTION_DEFAULTS.items():
            actual = self._get_nested(key)
            if actual is not None and actual != expected:
                issues.append(
                    f"ALERTA PRODUCAO: {key} = {actual!r} (esperado: {expected!r})"
                )

        return issues

    def reload(self) -> None:
        """Recarrega as configurações do arquivo."""
        self._load()

    @property
    def raw(self) -> Dict[str, Any]:
        """Retorna o dicionário de configuração completo."""
        return self._config

    # -------------------------------------------------------------------------
    # Modelo
    # -------------------------------------------------------------------------

    @property
    def model_path(self) -> str:
        """Caminho do modelo YOLO."""
        return self._config.get("model", {}).get("path", "models/yolo_defeitos.pt")

    @property
    def device(self) -> str:
        """Dispositivo de inferencia: auto, cuda, cuda:0 ou cpu."""
        return str(self._config.get("model", {}).get("device", "auto")).strip().lower()

    @property
    def img_size(self) -> int:
        """Tamanho da imagem para inferência."""
        return self._config.get("model", {}).get("img_size", 640)

    @property
    def infer_conf(self) -> float:
        """Confiança mínima para inferência do modelo YOLO."""
        return self._config.get("model", {}).get("infer_conf", 0.01)

    # -------------------------------------------------------------------------
    # Classes
    # -------------------------------------------------------------------------

    @property
    def class_names(self) -> List[str]:
        """Lista de nomes das classes."""
        return self._config.get("classes", {}).get("names", [])

    @property
    def defect_classes(self) -> List[str]:
        """Classes consideradas defeito."""
        defect = self._config.get("classes", {}).get("defect_classes", [])
        if defect == "all" or not defect:
            return self.class_names
        return defect

    # -------------------------------------------------------------------------
    # Limiares
    # -------------------------------------------------------------------------

    @property
    def conf_thresholds(self) -> Dict[str, float]:
        """Limiares de confiança por classe."""
        thresholds = self._config.get("confidence_thresholds", {})
        default = thresholds.get("default", 0.5)
        
        result = {}
        for cls in self.class_names:
            result[cls] = thresholds.get(cls, default)
        return result

    @property
    def min_areas(self) -> Dict[str, float]:
        """Áreas mínimas por classe."""
        areas = self._config.get("min_areas", {})
        default = areas.get("default", 10.0)
        
        result = {}
        for cls in self.class_names:
            result[cls] = areas.get(cls, default)
        return result

    # -------------------------------------------------------------------------
    # Caminhos
    # -------------------------------------------------------------------------

    @property
    def normal_images_path(self) -> Path:
        """Diretório de imagens normais."""
        return Path(self._config.get("paths", {}).get("normal_images", "data/images/normal"))

    @property
    def gradient_images_path(self) -> Path:
        """Diretório de imagens gradient."""
        return Path(self._config.get("paths", {}).get("gradient_images", "data/images/gradient"))

    @property
    def output_path(self) -> Path:
        """Diretório de saída."""
        return Path(self._config.get("paths", {}).get("output", "data/output"))

    @property
    def logs_path(self) -> Path:
        """Diretório de logs."""
        return Path(self._config.get("paths", {}).get("logs", "data/logs"))

    # -------------------------------------------------------------------------
    # Pré-processamento e Segmentação (Arquitetura Simplificada)
    # -------------------------------------------------------------------------

    @property
    def segmentation_mode(self) -> str:
        """Modo de segmentação: 'rembg', 'threshold' ou 'disabled'."""
        return self._config.get("preprocessing", {}).get("segmentation_mode", "rembg")
    
    @property
    def invert_gradient(self) -> bool:
        """Se True, inverte valores do gradient (peça clara, fundo escuro)."""
        return self._config.get("preprocessing", {}).get("invert_gradient", True)
    
    @property
    def rembg_config(self) -> Dict[str, Any]:
        """Configurações do modo rembg."""
        base_config = self._config.get("preprocessing", {}).get("rembg", {
            "model": "u2netp",
            "alpha_threshold": 128,
            "post_process": True,
            "kernel_size": 7,
            "erode_pixels": 5,
            "use_convex_hull": True,
        })
        
        return base_config
    
    @property
    def preprocessing(self) -> Dict[str, Any]:
        """Configurações de pré-processamento."""
        return self._config.get("preprocessing", {
            "segmentation_mode": "rembg",
            "invert_gradient": True,
            "rembg": {
                "model": "u2netp",
                "alpha_threshold": 128,
                "post_process": True,
                "kernel_size": 7,
                "erode_pixels": 5,
                "use_convex_hull": True,
            },
        })
    
    # -------------------------------------------------------------------------
    # Visualização
    # -------------------------------------------------------------------------

    @property
    def bbox_color(self) -> tuple:
        """Cor das bounding boxes (BGR)."""
        color = self._config.get("visualization", {}).get("bbox_color", [0, 0, 255])
        return tuple(color)

    @property
    def bbox_thickness(self) -> int:
        """Espessura das linhas das bboxes."""
        return self._config.get("visualization", {}).get("bbox_thickness", 2)

    @property
    def font_scale(self) -> float:
        """Escala da fonte."""
        return self._config.get("visualization", {}).get("font_scale", 0.4)

    @property
    def allow_multiple_detections_per_class(self) -> bool:
        """Permitir múltiplos bboxes por classe."""
        return self._config.get("bbox_display", {}).get("allow_multiple_detections_per_class", False)

    @property
    def show_window(self) -> bool:
        """Mostrar janela de visualização."""
        return self._config.get("visualization", {}).get("show_window", True)

    @property
    def save_results(self) -> bool:
        """Salvar resultados."""
        return self._config.get("visualization", {}).get("save_results", True)

    # -------------------------------------------------------------------------
    # Watcher
    # -------------------------------------------------------------------------

    @property
    def watcher_enabled(self) -> bool:
        """Modo watcher habilitado."""
        return self._config.get("watcher", {}).get("enabled", False)

    @property
    def watch_dir(self) -> Path:
        """Diretório a monitorar."""
        return Path(self._config.get("watcher", {}).get("watch_dir", "data/incoming"))

    @property
    def poll_interval(self) -> float:
        """Intervalo de polling em segundos."""
        return self._config.get("watcher", {}).get("poll_interval", 1.0)

    # -------------------------------------------------------------------------
    # Logging
    # -------------------------------------------------------------------------

    @property
    def log_level(self) -> str:
        """Nível de log."""
        return self._config.get("logging", {}).get("level", "INFO")

    @property
    def log_to_file(self) -> bool:
        """Salvar logs em arquivo."""
        return self._config.get("logging", {}).get("save_to_file", True)

    @property
    def log_filename(self) -> str:
        """Nome do arquivo de log."""
        return self._config.get("logging", {}).get("filename", "inspection.log")

    # -------------------------------------------------------------------------
    # Siemens PLC
    # -------------------------------------------------------------------------

    @property
    def plc_enabled(self) -> bool:
        """PLC habilitado."""
        return self._config.get("siemens_plc", {}).get("enabled", False)

    @property
    def plc_config(self) -> Dict[str, Any]:
        """Configuração completa do PLC."""
        return self._config.get("siemens_plc", {
            "enabled": False,
            "ip_address": "192.168.1.100",
            "rack": 0,
            "slot": 2,
            "db_number": 1,
            "addresses": {
                "command": 0,
                "status": 4,
                "result": 8,
                "defect_count": 10,
                "piece_counter": 14,
                "error_code": 18
            },
            "advanced": {
                "communication_cycle": 100,
                "connection_timeout": 5000,
                "auto_reconnect": True,
                "debug_logging": True
            }
        })

    @property
    def plc_ip_address(self) -> str:
        """IP do PLC."""
        return self.plc_config.get("ip_address", "192.168.1.100")

    @property
    def plc_rack(self) -> int:
        """Rack do PLC."""
        return self.plc_config.get("rack", 0)

    @property
    def plc_slot(self) -> int:
        """Slot do PLC."""
        return self.plc_config.get("slot", 2)

    @property
    def plc_db_number(self) -> int:
        """Número do Data Block."""
        return self.plc_config.get("db_number", 1)

    @property
    def plc_addresses(self) -> Dict[str, int]:
        """Endereços de memória do PLC."""
        return self.plc_config.get("addresses", {})

    @property
    def plc_advanced(self) -> Dict[str, Any]:
        """Configurações avançadas do PLC."""
        return self.plc_config.get("advanced", {})


def load_config(config_path: str = "config.yaml") -> ConfigLoader:
    """Função helper para carregar configurações."""
    return ConfigLoader(config_path)


# Teste standalone
if __name__ == "__main__":
    cfg = load_config()
    print("Configurações carregadas:")
    print(f"  Modelo: {cfg.model_path}")
    print(f"  Device: {cfg.device}")
    print(f"  Classes: {cfg.class_names}")
    print(f"  Defeitos: {cfg.defect_classes}")
    print(f"  Conf thresholds: {cfg.conf_thresholds}")
    print(f"  Min areas: {cfg.min_areas}")
