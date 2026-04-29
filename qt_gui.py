r"""PyQt6 modern industrial GUI for the inspection system."""

from __future__ import annotations

import os
import shutil
import sys
import logging
import threading
import time as time_module
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from collections import deque
from typing import Deque, Optional

import cv2
import numpy as np
import yaml

from PyQt6.QtCore import Qt, QObject, QThread, pyqtSignal, QSize, QTimer
from PyQt6.QtGui import QImage, QPixmap, QAction, QFont, QIcon
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QTextEdit,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from pipeline import load_pipeline
from inspection_db import InspectionDB
from dashboard_widget import DashboardWidget
from training_widget import TrainingWidget
from utils import resolve_resource_path, resolve_data_path, prefix_before_cam_token, build_normal_index, IMG_EXTS, CAM_TOKEN

log = logging.getLogger(__name__)

try:
    from plc_communicator import PLCCommunicator, PLCConfig, PLCStatus
    from network_file_watcher import NetworkFileWatcher
    from plc_logger import get_plc_logger  # Importar PLCLogger

    SIEMENS_AVAILABLE = True
except Exception:
    SIEMENS_AVAILABLE = False

try:
    from daily_exporter import _current_shift
    _SHIFT_DETECTION_AVAILABLE = True
except Exception:
    _SHIFT_DETECTION_AVAILABLE = False
    def _current_shift():
        return None






_DARK_QSS_FALLBACK = ""
_LIGHT_QSS_FALLBACK = ""

# ── Constantes de UI ──
FONT_FAMILY = 'Segoe UI'
CONFIG_FILENAME = 'config.yaml'
_LOG_FASE2_LINE1 = "⏳ FASE 2: AGUARDANDO PLC ENVIAR BIT 1.0 = TRUE"
_LOG_FASE2_LINE2 = "   O sistema só completará a inicialização quando"
_LOG_FASE2_LINE3 = "   o PLC habilitar o bit 1.0 (DBX2.1 - plc_start)"

def _load_theme(name: str) -> str:
    """Load QSS theme from styles/ directory with embedded fallback."""
    candidates = [
        resolve_resource_path(f"styles/{name}.qss"),
    ]
    if hasattr(sys, '_MEIPASS'):
        candidates.append(Path(sys._MEIPASS).parent / "styles" / f"{name}.qss")
    candidates.append(Path(sys.executable).parent / "styles" / f"{name}.qss")
    candidates.append(Path.cwd() / "styles" / f"{name}.qss")

    for qss_path in candidates:
        try:
            if qss_path.exists():
                content = qss_path.read_text(encoding="utf-8")
                if content.strip():
                    return content
        except Exception:
            continue

    if name == "dark":
        return _DARK_QSS_FALLBACK
    elif name == "light":
        return _LIGHT_QSS_FALLBACK
    return ""

def bgr_to_qpixmap(bgr: np.ndarray, max_w: int = 800, max_h: int = 600) -> QPixmap:
    h, w = bgr.shape[:2]
    scale = min(max_w / w, max_h / h, 1.0)
    nw, nh = int(w * scale), int(h * scale)
    resized = cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_AREA) if scale < 1.0 else bgr
    rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
    # Garantir contiguidade C-ordem para QImage
    if not rgb.flags["C_CONTIGUOUS"]:
        rgb = np.ascontiguousarray(rgb)
    qimg = QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format.Format_RGB888)
    # .copy() força QImage a copiar os bytes — evita uso após o numpy `rgb`
    # ser coletado pelo GC (causa de imagens corrompidas/crashes intermitentes).
    return QPixmap.fromImage(qimg.copy())


class Worker(QObject):
    log = pyqtSignal(str)
    status = pyqtSignal(str, bool, float, str, int, int)
    images = pyqtSignal(object, object)
    finished = pyqtSignal()

    def __init__(self, mode: str, config_path: str, gradient_dir: str, normal_dir: str, interval_s: float, limit: int, delay_ms: int, network_folders: Optional[list] = None):
        super().__init__()
        self.mode = mode
        self.config_path = config_path
        self.gradient_dir = gradient_dir
        self.normal_dir = normal_dir
        self.interval_s = interval_s
        self.limit = limit
        self.delay_ms = delay_ms
        self.network_folders = network_folders or []  # Lista de pastas de rede para monitorar
        # ATENÇÃO: Somente imagens GRADIENT e NORMAL são monitoradas/processadas. Imagens SHAPE são ignoradas em toda a pipeline.
        self._stop = threading.Event()
        self._processed: Deque[str] = deque(maxlen=10000)  # ~3h a 1 img/s
        self._approved_count = 0
        self._rejected_count = 0

    def stop(self):
        self._stop.set()

    def run(self):
        self.log.emit(f"Worker iniciado - modo: {self.mode}")
        self.log.emit(f"Config: {self.config_path}")
        self.log.emit(f"Gradient dir: {self.gradient_dir}")
        self.log.emit(f"Normal dir: {self.normal_dir}")
        try:
            self.log.emit("Carregando pipeline...")
            pipeline = load_pipeline(self.config_path)

            # Warmup já é feito dentro de YOLOInspector._load_model()
            self.log.emit("✓ Sistema pronto para produção!")
            
            gdir = Path(self.gradient_dir)
            ndir = Path(self.normal_dir)

            # Build proper normal index using the same logic as desktop_gui
            norm_index = build_normal_index(ndir)
            self.log.emit(f"Índice normal construído: {len(norm_index)} imagens mapeadas")

            def list_images(folder: Path):
                if not folder.exists():
                    self.log.emit(f"⚠️ Diretório não existe: {folder}")
                    return []
                return sorted([p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMG_EXTS])

            if self.mode == 'simulation':
                imgs = list_images(gdir)
                if not imgs:
                    self.log.emit(f"⚠️ Nenhuma imagem encontrada em: {gdir}")
                    self.log.emit("   Verifique o caminho no campo GRADIENT e coloque imagens .png/.jpg/.bmp na pasta.")
                    self.finished.emit()
                    return
                if self.limit > 0:
                    imgs = imgs[: self.limit]
                self.log.emit(f"Simulação: {len(imgs)} imagens em {gdir}")
                for idx, gpath in enumerate(imgs, 1):
                    if self._stop.is_set():
                        break
                    grad = cv2.imread(str(gpath), cv2.IMREAD_GRAYSCALE)
                    if grad is None:
                        self.log.emit(f"[{idx}/{len(imgs)}] ERRO lendo {gpath.name}")
                        continue
                    # Use proper key extraction for normal image matching
                    key = prefix_before_cam_token(gpath.name)
                    npath = norm_index.get(key)
                    if npath:
                        self.log.emit(f"Imagem normal encontrada: {npath.name} para {gpath.name}")
                    else:
                        self.log.emit(f"Imagem normal NÃO encontrada para {gpath.name} (chave: {key})")
                    normal = cv2.imread(str(npath), cv2.IMREAD_GRAYSCALE) if npath else None
                    if normal is not None and normal.shape[:2] != grad.shape[:2]:
                        normal = None
                    result = pipeline.run(normal, grad)
                    gv = result.get('vis_gradient')
                    nv = result.get('vis_normal')
                    
                    approved = bool(result['approved'])
                    if approved:
                        self._approved_count += 1
                    else:
                        self._rejected_count += 1
                    
                    self.images.emit(gv, nv)
                    self.status.emit(
                        gpath.name,
                        approved,
                        float(result['score']),
                        str(result['reason']),
                        self._approved_count,
                        self._rejected_count
                    )
                    
                    status_text = 'APROVADA' if approved else 'REPROVADA'
                    self.log.emit(f"[{idx}/{len(imgs)}] {gpath.name} => {status_text} | score={result['score']:.4f}")
                    if not approved:
                        self.log.emit(f"  └─ Motivo: {result['reason']}")
                    
                    delay_s = max(self.delay_ms / 1000.0, 0.0)
                    self._stop.wait(delay_s)
                
                self.log.emit(f"Simulação concluída: {self._approved_count} aprovadas, {self._rejected_count} reprovadas")
            else:
                # Modo tempo real - pode monitorar pastas locais ou de rede
                if self.network_folders:
                    # Monitorar pastas de rede (STD e TST)
                    self.log.emit("Tempo real - Monitorando pastas de rede:")
                    for folder in self.network_folders:
                        self.log.emit(f"  • {folder}")
                    
                    # IMPORTANTE: Marcar todas as imagens existentes como já processadas
                    # para só processar imagens novas que aparecerem
                    self.log.emit("📋 Indexando imagens existentes (serão ignoradas)...")
                    existing_count = 0
                    for folder_path in self.network_folders:
                        try:
                            with os.scandir(folder_path) as entries:
                                for entry in entries:
                                    if entry.is_file(follow_symlinks=False):
                                        ext = os.path.splitext(entry.name)[1].lower()
                                        if ext in IMG_EXTS:
                                            self._processed.add(entry.name)
                                            existing_count += 1
                        except OSError:
                            continue
                    
                    self.log.emit(f"✅ {existing_count} imagens existentes marcadas (serão ignoradas)")
                    self.log.emit("🔍 Aguardando novas imagens...")
                    
                    # Carregar configurações do config.yaml
                    pair_wait_time = 2.0  # Padrão: 2 segundos
                    enable_gradient_only = True  # Padrão: habilitar processamento gradient-only
                    
                    try:
                        cfg_path = Path(self.config_path)
                        if cfg_path.exists():
                            with open(cfg_path, 'r', encoding='utf-8') as f:
                                data = yaml.safe_load(f) or {}
                            
                            nf = data.get('siemens_plc', {}).get('network_folders', {})
                            pair_wait_time = float(nf.get('pair_wait_timeout', 2.0))
                            enable_gradient_only = bool(nf.get('enable_gradient_only', True))
                            
                            self.log.emit("⚙️  Configuração:")
                            self.log.emit(f"   • Timeout para par: {pair_wait_time}s")
                            self.log.emit(f"   • Gradient-only: {'✓ Habilitado' if enable_gradient_only else '✗ Desabilitado'}")
                    except Exception as e:
                        self.log.emit(f"⚠️  Usando configurações padrão: {e}")
                    
                    # Cache de pares detectados: {prefix: {'gradient': path, 'normal': path, 'timestamp': float}}
                    pairs_cache = {}
                    
                    def _wait_file_ready(filepath, retries: int = 5, delay: float = 0.15) -> bool:
                        """Wait until file is unlocked and size-stable (not being written)."""
                        for _ in range(retries):
                            try:
                                sz1 = os.path.getsize(filepath)
                                if sz1 == 0:
                                    time_module.sleep(delay)
                                    continue
                                with open(filepath, 'rb') as f:
                                    f.read(1)
                                time_module.sleep(0.05)
                                sz2 = os.path.getsize(filepath)
                                if sz1 == sz2:
                                    return True
                            except OSError:
                                pass
                        return False

                    def _scan_folder(folder_path: str) -> list:
                        """Scan a single folder using os.scandir (fast, no extra stat calls)."""
                        new_files = []
                        try:
                            with os.scandir(folder_path) as entries:
                                for entry in entries:
                                    if not entry.is_file(follow_symlinks=False):
                                        continue
                                    name = entry.name
                                    ext = os.path.splitext(name)[1].lower()
                                    if ext not in IMG_EXTS:
                                        continue
                                    if 'shape' in name.lower():
                                        continue
                                    if name in self._processed:
                                        continue
                                    new_files.append((name, os.path.join(folder_path, name)))
                        except OSError:
                            pass
                        return new_files

                    while not self._stop.is_set():
                        # Scan paralelo de todas as pastas de rede (STD + TST simultâneo)
                        all_new_files = []
                        with ThreadPoolExecutor(max_workers=len(self.network_folders)) as scan_pool:
                            futures = [scan_pool.submit(_scan_folder, fp) for fp in self.network_folders]
                            for fut in futures:
                                try:
                                    all_new_files.extend(fut.result(timeout=5.0))
                                except Exception:
                                    pass

                        # Processar novos arquivos detectados
                        for filename, full_path in all_new_files:
                            file_path = Path(full_path)
                            key = prefix_before_cam_token(filename)
                            if 'GradientY' in filename:
                                # Imagem gradient detectada
                                if key not in pairs_cache:
                                    pairs_cache[key] = {'timestamp': time_module.time()}
                                pairs_cache[key]['gradient'] = file_path
                                self.log.emit(f"🆕 📊 NOVA Gradient detectada: {filename}")
                                self._processed.add(filename)
                            elif 'Normal' in filename:
                                # Imagem normal detectada
                                if key not in pairs_cache:
                                    pairs_cache[key] = {'timestamp': time_module.time()}
                                pairs_cache[key]['normal'] = file_path
                                self.log.emit(f"🆕 📷 NOVA Normal detectada: {filename}")
                                self._processed.add(filename)
                        
                        # Processar pares (aguarda tempo para par completo ou timeout para gradient-only)
                        keys_to_remove = []
                        current_time = time_module.time()
                        
                        for key, pair in pairs_cache.items():
                            if self._stop.is_set():
                                break
                            
                            # Verificar se temos gradient (obrigatório)
                            if 'gradient' not in pair:
                                continue
                            
                            # Verificar tempo desde detecção
                            time_since_detection = current_time - pair.get('timestamp', current_time)
                            has_normal = 'normal' in pair
                            
                            # Processar se:
                            # 1. Tem par completo (gradient + normal) OU
                            # 2. Passou tempo de espera E gradient-only está habilitado
                            should_process = has_normal or (enable_gradient_only and time_since_detection >= pair_wait_time)
                            
                            if not should_process:
                                # TTL: remover entrada órfã após 120s sem par completo
                                if time_since_detection > 120:
                                    self.log.emit(f"⚠️ Par '{key}' expirado ({time_since_detection:.0f}s) — descartando")
                                    keys_to_remove.append(key)
                                # Ainda aguardando par completo ou gradient-only desabilitado
                                continue
                            
                            gpath = pair['gradient']
                            npath = pair.get('normal')
                            
                            # Aguardar arquivo gradient estar pronto (não locked)
                            if not _wait_file_ready(str(gpath)):
                                self.log.emit(f"⏳ Gradient ainda bloqueado, tentando no próximo ciclo: {gpath.name}")
                                continue
                            
                            # Ler imagens
                            try:
                                grad = cv2.imread(str(gpath), cv2.IMREAD_GRAYSCALE)
                            except OSError as e:
                                self.log.emit(f"⏳ Gradient locked ({e}), tentando no próximo ciclo: {gpath.name}")
                                continue
                            if grad is None:
                                self.log.emit(f"❌ Erro ao ler gradient: {gpath.name}")
                                self._processed.add(gpath.name)
                                keys_to_remove.append(key)
                                continue
                            
                            normal = None
                            if npath:
                                if _wait_file_ready(str(npath)):
                                    try:
                                        normal = cv2.imread(str(npath), cv2.IMREAD_GRAYSCALE)
                                    except OSError:
                                        normal = None
                                if normal is not None and normal.shape[:2] != grad.shape[:2]:
                                    normal = None
                                if normal is None:
                                    self.log.emit(f"⚠️ Normal não pôde ser carregado: {npath.name}")
                            
                            # Processar (com ou sem Normal)
                            if normal is not None:
                                self.log.emit(f"🔍 Processando PAR completo: {key}")
                            else:
                                self.log.emit(f"🔍 Processando GRADIENT-ONLY: {key} (Normal não disponível)")
                            result = pipeline.run(normal, grad)
                            gv = result.get('vis_gradient')
                            nv = result.get('vis_normal')
                            
                            approved = bool(result['approved'])
                            if approved:
                                self._approved_count += 1
                            else:
                                self._rejected_count += 1
                            
                            self.images.emit(gv, nv)
                            self.status.emit(
                                gpath.name,
                                approved,
                                float(result['score']),
                                str(result['reason']),
                                self._approved_count,
                                self._rejected_count
                            )
                            
                            status_text = '✅ APROVADA' if approved else '❌ REPROVADA'
                            self.log.emit(f"{gpath.name} => {status_text} | score={result['score']:.4f}")
                            if not approved:
                                self.log.emit(f"  └─ Motivo: {result['reason']}")
                            
                            # Remover do cache (já foram marcadas como processadas ao detectar)
                            keys_to_remove.append(key)
                        
                        # Limpar pares processados do cache
                        for key in keys_to_remove:
                            pairs_cache.pop(key, None)

                        # Pruning de _processed para evitar crescimento ilimitado em produção 24/7
                        if len(self._processed) > 10_000:
                            # Nomes incluem prefixo timestamp — ordenar = ordem cronológica
                            sorted_names = sorted(self._processed)
                            self._processed = set(sorted_names[-5_000:])
                            self.log.emit("🔄 _processed aparado: mantendo 5.000 entradas mais recentes")

                        # Aguardar próximo ciclo (0.3s para sincronizar com poll_interval)
                        self._stop.wait(0.3)
                else:
                    # Monitoramento local (comportamento original)
                    self.log.emit(f"Tempo real monitorando: {gdir}")
                    while not self._stop.is_set():
                        imgs = [p for p in list_images(gdir) if p.name not in self._processed]
                        if not imgs:
                            self._stop.wait(max(self.interval_s, 0.1))
                            continue
                        for gpath in imgs:
                            if self._stop.is_set():
                                break
                            grad = cv2.imread(str(gpath), cv2.IMREAD_GRAYSCALE)
                            if grad is None:
                                self._processed.add(gpath.name)
                                continue
                            # Use proper key extraction for normal image matching
                            key = prefix_before_cam_token(gpath.name)
                            npath = norm_index.get(key)
                            if npath:
                                self.log.emit(f"Imagem normal encontrada: {npath.name} para {gpath.name}")
                            normal = cv2.imread(str(npath), cv2.IMREAD_GRAYSCALE) if npath else None
                            if normal is not None and normal.shape[:2] != grad.shape[:2]:
                                normal = None
                            result = pipeline.run(normal, grad)
                            gv = result.get('vis_gradient')
                            nv = result.get('vis_normal')
                            
                            approved = bool(result['approved'])
                            if approved:
                                self._approved_count += 1
                            else:
                                self._rejected_count += 1
                            
                            self.images.emit(gv, nv)
                            self.status.emit(
                                gpath.name,
                                approved,
                                float(result['score']),
                                str(result['reason']),
                                self._approved_count,
                                self._rejected_count
                            )
                            self.log.emit(f"{gpath.name} => {'APROVADA' if approved else 'REPROVADA'} | score={result['score']:.4f}\n  {result['reason']}")
                            self._processed.add(gpath.name)
                        self._stop.wait(max(self.interval_s, 0.1))
        except Exception as e:
            import traceback
            self.log.emit(f"ERRO: {e}")
            self.log.emit(f"Traceback:\n{traceback.format_exc()}")
        finally:
            self.finished.emit()


class StatusCard(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameStyle(QFrame.Shape.StyledPanel)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        
        self.status_label = QLabel('AGUARDANDO')
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font = QFont(FONT_FAMILY, 28, QFont.Weight.Bold)
        self.status_label.setFont(font)
        
        self.score_label = QLabel('Score: --')
        self.score_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        score_font = QFont(FONT_FAMILY, 14)
        self.score_label.setFont(score_font)
        
        self.file_label = QLabel('')
        self.file_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.file_label.setWordWrap(True)
        
        self.reason_label = QLabel('')
        self.reason_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.reason_label.setWordWrap(True)
        self.reason_label.setFont(QFont(FONT_FAMILY, 9))
        
        layout.addWidget(self.status_label)
        layout.addWidget(self.score_label)
        layout.addWidget(self.file_label)
        layout.addWidget(self.reason_label)
        layout.addStretch()
        
        self._update_style('waiting')
    
    def update_status(self, filename: str, approved: bool, score: float, reason: str):
        if approved:
            self.status_label.setText('✓ APROVADA')
            self._update_style('approved')
        else:
            self.status_label.setText('✗ REPROVADA')
            self._update_style('rejected')
        
        self.score_label.setText(f'Score: {score:.4f}')
        self.file_label.setText(filename)
        self.reason_label.setText(reason)
    
    def _update_style(self, state: str):
        if state == 'approved':
            self.setStyleSheet("""
                StatusCard {
                    background-color: #1A472A;
                    border: 2px solid #2DA44E;
                    border-radius: 12px;
                }
                QLabel {
                    color: #7EE787;
                }
            """)
        elif state == 'rejected':
            self.setStyleSheet("""
                StatusCard {
                    background-color: #4C1E1E;
                    border: 2px solid #DA3633;
                    border-radius: 12px;
                }
                QLabel {
                    color: #FF7B72;
                }
            """)
        else:
            self.setStyleSheet("""
                StatusCard {
                    background-color: #161B22;
                    border: 2px solid #30363D;
                    border-radius: 12px;
                }
                QLabel {
                    color: #8B949E;
                }
            """)


class CounterWidget(QWidget):
    def __init__(self, label: str, color: str, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        
        self.count_label = QLabel('0')
        self.count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font = QFont(FONT_FAMILY, 32, QFont.Weight.Bold)
        self.count_label.setFont(font)
        self.count_label.setStyleSheet(f"color: {color};")
        
        text_label = QLabel(label)
        text_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        text_label.setFont(QFont(FONT_FAMILY, 11))
        
        layout.addWidget(self.count_label)
        layout.addWidget(text_label)
    
    def set_count(self, count: int):
        self.count_label.setText(str(count))


class MainWindow(QMainWindow):
    _plc_start_ready = pyqtSignal()      # Emitido quando BIT 1.0 = TRUE
    _sig_plc_start_bit = pyqtSignal(bool)  # Resultado da leitura assíncrona do BIT 1.0

    def __init__(self):
        super().__init__()
        self.setWindowTitle('Sistema de Inspeção Visual - YOLO')
        
        # Adaptar tamanho da janela ao monitor
        self._adapt_to_screen()
        
        # Configurar ícone da janela
        self._set_window_icon()
        
        # Centralizar janela na tela
        self._center_on_screen()

        self._thread: Optional[QThread] = None
        self._worker: Optional[Worker] = None
        self._dark_mode = True
        self._file_watcher: Optional[NetworkFileWatcher] = None
        self._auto_init_done = False
        self._plc_start_received = False
        self._plc_config_data = {}
        self._pending_rt_start = False  # Flag: start_rt() aguardando BIT 1.0
        self._saved_counters_for_restart = None  # (approved, rejected) preservados entre restarts

        # ── Detecção de mudança de turno para zerar contadores ────────
        current = _current_shift()
        self._current_shift_label = current["label"] if current else None

        self._build_ui()
        self._apply_theme()

        # Conectar sinal de BIT 1.0 ao slot de conclusão (thread-safe)
        self._plc_start_ready.connect(self._complete_system_startup)
        self._sig_plc_start_bit.connect(self._on_plc_start_bit_read)

        # Timer que verifica mudança de turno a cada 30 segundos
        self._shift_check_timer = QTimer(self)
        self._shift_check_timer.timeout.connect(self._check_shift_change)
        self._shift_check_timer.start(30_000)
    
    def _adapt_to_screen(self):
        """Adapta o tamanho da janela ao monitor disponível."""
        try:
            screen = QApplication.primaryScreen()
            if screen:
                available = screen.availableGeometry()
                sw, sh = available.width(), available.height()
                # Usa 90% da área disponível, limitando ao máximo ideal
                w = min(int(sw * 0.90), 1600)
                h = min(int(sh * 0.90), 1000)
                # Garante tamanho mínimo usável
                w = max(w, 1024)
                h = max(h, 700)
                self.resize(w, h)
            else:
                self.resize(1600, 1000)
        except Exception:
            self.resize(1600, 1000)

    def _set_window_icon(self):
        """Configura o ícone da janela (mesma imagem do executável)."""
        try:
            # Procura o ícone em múltiplos locais (executável ou desenvolvimento)
            icon_paths = [
                resolve_resource_path('assets/icon.ico'),  # Quando empacotado
                Path('assets/icon.ico'),  # Desenvolvimento
                Path(__file__).parent / 'assets' / 'icon.ico',  # Relativo ao script
            ]
            
            for icon_path in icon_paths:
                if icon_path.exists():
                    self.setWindowIcon(QIcon(str(icon_path)))
                    return
        except Exception:
            pass  # Falha silenciosa - ícone não é crítico
    
    def _center_on_screen(self):
        """Centraliza a janela na tela principal."""
        try:
            screen = QApplication.primaryScreen()
            if screen:
                screen_geometry = screen.availableGeometry()
                x = (screen_geometry.width() - self.width()) // 2
                y = (screen_geometry.height() - self.height()) // 2
                self.move(x, y)
        except Exception:
            pass  # Falha silenciosa - não é crítico

    def _build_ui(self):
        self._build_toolbar()

        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # ── Tab widget ────────────────────────────────────────────
        self._tabs = QTabWidget()
        main_layout.addWidget(self._tabs, 1)

        # Tab 1: Inspeção (conteúdo original)
        insp_widget = QWidget()
        insp_layout = QVBoxLayout(insp_widget)
        insp_layout.setContentsMargins(0, 0, 0, 0)
        insp_layout.setSpacing(0)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        insp_layout.addWidget(splitter, 1)

        left_panel = self._build_left_panel()
        right_panel = self._build_right_panel()

        splitter.addWidget(left_panel)
        splitter.addWidget(right_panel)
        splitter.setStretchFactor(0, 7)
        splitter.setStretchFactor(1, 3)

        log_panel = self._build_log_panel()
        insp_layout.addWidget(log_panel)

        self._tabs.addTab(insp_widget, "🔍 Inspeção")

        # Tab 2: Dashboard
        self._db = InspectionDB()
        self._dashboard = DashboardWidget(self._db, dark_mode=self._dark_mode)
        self._tabs.addTab(self._dashboard, "📊 Dashboard")

        # Tab 3: Treinamento
        self._training_widget = TrainingWidget(dark_mode=self._dark_mode)
        self._tabs.addTab(self._training_widget, "🏋 Treinamento")

    def _build_toolbar(self):
        toolbar = QToolBar('Main Toolbar')
        toolbar.setIconSize(QSize(20, 20))
        toolbar.setMovable(False)
        self.addToolBar(toolbar)
        
        self.action_theme = QAction('☀ Tema Claro', self)
        self.action_theme.triggered.connect(self._toggle_theme)
        toolbar.addAction(self.action_theme)
        
        toolbar.addSeparator()
        
        self.action_start_sim = QAction('▶ Simulação', self)
        self.action_start_sim.triggered.connect(self.start_sim)
        toolbar.addAction(self.action_start_sim)
        
        self.action_start_rt = QAction('▶ Tempo Real', self)
        self.action_start_rt.triggered.connect(self.start_rt)
        toolbar.addAction(self.action_start_rt)
        
        self.action_stop = QAction('⏹ Parar', self)
        self.action_stop.triggered.connect(self.stop_worker)
        toolbar.addAction(self.action_stop)
        
        toolbar.addSeparator()
        
        self.action_config = QAction('⚙ Calibrar Thresholds', self)
        self.action_config.triggered.connect(self._open_threshold_config)
        toolbar.addAction(self.action_config)
        
        if SIEMENS_AVAILABLE:
            toolbar.addSeparator()
            self.action_plc = QAction('🔌 Conectar PLC', self)
            self.action_plc.triggered.connect(self._toggle_plc)
            toolbar.addAction(self.action_plc)

        toolbar.addSeparator()
        self.action_dirs = QAction('📂 Diretórios', self)
        self.action_dirs.triggered.connect(self._open_directories_dialog)
        toolbar.addAction(self.action_dirs)

        # ── Spacer para empurrar logo para a direita ──
        from PyQt6.QtWidgets import QSizePolicy
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        toolbar.addWidget(spacer)

        # ── Logo no canto superior direito ──
        logo_path = resolve_resource_path('assets/Logo_Scania.jpg')
        if logo_path.exists():
            logo_lbl = QLabel()
            logo_pix = QPixmap(str(logo_path))
            logo_lbl.setPixmap(logo_pix.scaledToHeight(32, Qt.TransformationMode.SmoothTransformation))
            logo_lbl.setStyleSheet("border: none; background: transparent; padding-right: 8px;")
            toolbar.addWidget(logo_lbl)

    def _build_left_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 8, 4, 8)
        
        images_widget = QWidget()
        images_layout = QHBoxLayout(images_widget)
        images_layout.setSpacing(8)
        
        grad_container = self._create_image_container('GRADIENT (processada)')
        self.grad_view = grad_container.findChild(QLabel, 'image_view')
        
        norm_container = self._create_image_container('NORMAL (referência)')
        self.norm_view = norm_container.findChild(QLabel, 'image_view')
        
        images_layout.addWidget(grad_container)
        images_layout.addWidget(norm_container)
        
        layout.addWidget(images_widget)
        
        return panel

    def _create_image_container(self, title: str) -> QGroupBox:
        container = QGroupBox(title)
        layout = QVBoxLayout(container)
        
        view = QLabel()
        view.setObjectName('image_view')
        view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        view.setMinimumSize(200, 150)
        view.setScaledContents(False)
        view.setStyleSheet("""
            QLabel {
                background-color: #0D1117;
                border: 2px solid #30363D;
                border-radius: 8px;
            }
        """)
        
        layout.addWidget(view)
        return container

    def _build_right_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(4, 8, 8, 8)
        layout.setSpacing(12)
        
        self.status_card = StatusCard()
        layout.addWidget(self.status_card)
        
        counters_widget = QWidget()
        counters_layout = QHBoxLayout(counters_widget)
        counters_layout.setSpacing(8)
        
        self.approved_counter = CounterWidget('Aprovadas', '#7EE787')
        self.rejected_counter = CounterWidget('Reprovadas', '#FF7B72')
        
        counters_layout.addWidget(self.approved_counter)
        counters_layout.addWidget(self.rejected_counter)
        
        layout.addWidget(counters_widget)
        
        layout.addWidget(self._build_config_group())
        
        if SIEMENS_AVAILABLE:
            layout.addWidget(self._build_plc_group())
        
        layout.addStretch()
        
        return panel

    def _build_config_group(self) -> QGroupBox:
        group = QGroupBox('Configuração')
        group_layout = QVBoxLayout(group)
        group_layout.setContentsMargins(4, 4, 4, 4)
        group_layout.setSpacing(4)

        # Widgets de diretórios internos (usados pelo Worker/pipeline)
        self.config_path = QLineEdit(CONFIG_FILENAME)
        default_grad = resolve_data_path('data/images/gradient')
        default_norm = resolve_data_path('data/images/normal')
        default_grad.mkdir(parents=True, exist_ok=True)
        default_norm.mkdir(parents=True, exist_ok=True)
        self.gradient_dir = QLineEdit(str(default_grad))
        self.normal_dir = QLineEdit(str(default_norm))
        # Estes widgets ficam ocultos — editáveis via botão 📂 Diretórios na toolbar
        self.config_path.setVisible(False)
        self.gradient_dir.setVisible(False)
        self.normal_dir.setVisible(False)
        group_layout.addWidget(self.config_path)
        group_layout.addWidget(self.gradient_dir)
        group_layout.addWidget(self.normal_dir)

        # ── Parâmetros ────────────────────────────────────────────────
        par_layout = QGridLayout()
        par_layout.setSpacing(8)

        self.sim_limit = QLineEdit('0')
        self.sim_delay = QLineEdit('2000')
        self.rt_interval = QLineEdit('2.0')

        r = 0
        par_layout.addWidget(QLabel('Sim Limite:'), r, 0)
        par_layout.addWidget(self.sim_limit, r, 1)
        r += 1

        par_layout.addWidget(QLabel('Sim Delay (ms):'), r, 0)
        par_layout.addWidget(self.sim_delay, r, 1)
        r += 1

        par_layout.addWidget(QLabel('RT Intervalo (s):'), r, 0)
        par_layout.addWidget(self.rt_interval, r, 1)

        group_layout.addLayout(par_layout)

        return group

    def _build_plc_group(self) -> QGroupBox:
        group = QGroupBox('PLC Siemens S7')
        layout = QVBoxLayout(group)
        
        self.plc_status_label = QLabel('Status: Desconectado')
        self.plc_auto_send = QCheckBox('Enviar resultados automaticamente')
        
        layout.addWidget(self.plc_status_label)
        layout.addWidget(self.plc_auto_send)
        
        self._plc = None
        self._plc_logger_connected = False
        self._plc_result_seq = 0
        
        self._plc_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="PLC-Thread")
        
        if SIEMENS_AVAILABLE:
            self._init_plc_from_config()
            self._connect_plc_logger()  # Conectar aos logs do PLC
        
        return group

    def _build_log_panel(self) -> QGroupBox:
        group = QGroupBox('Console de Logs')
        layout = QVBoxLayout(group)
        
        self.log_box = QTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumHeight(200)
        
        layout.addWidget(self.log_box)
        
        return group

    def _pick_config(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Selecionar config.yaml', '', 'YAML (*.yaml *.yml);;Todos (*.*)')
        if path:
            self.config_path.setText(path)
            if SIEMENS_AVAILABLE:
                self._init_plc_from_config()

    def _pick_gradient(self):
        path = QFileDialog.getExistingDirectory(self, 'Selecionar pasta GRADIENT')
        if path:
            self.gradient_dir.setText(path)

    def _pick_normal(self):
        path = QFileDialog.getExistingDirectory(self, 'Selecionar pasta NORMAL')
        if path:
            self.normal_dir.setText(path)

    # ── Diálogo de Diretórios (todos os caminhos do sistema) ──────
    def _open_directories_dialog(self):
        """Abre diálogo com todos os diretórios configuráveis do sistema."""

        dlg = QDialog(self)
        dlg.setWindowTitle('📂 Configuração de Diretórios')
        dlg.setMinimumWidth(700)
        dlg.setMinimumHeight(520)

        main_layout = QVBoxLayout(dlg)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll_content = QWidget()
        form_layout = QVBoxLayout(scroll_content)
        form_layout.setSpacing(12)

        # Carregar valores atuais do config.yaml
        cfg_data = {}
        try:
            cfg_path_input = self.config_path.text().strip() or CONFIG_FILENAME
            cfg_path = resolve_resource_path(cfg_path_input)
            if cfg_path.exists():
                with open(cfg_path, 'r', encoding='utf-8') as f:
                    cfg_data = yaml.safe_load(f) or {}
        except Exception:
            pass

        paths_cfg = cfg_data.get('paths', {})
        model_cfg = cfg_data.get('model', {})
        plc_cfg = cfg_data.get('siemens_plc', {})
        nf_cfg = plc_cfg.get('network_folders', {})

        def _make_row(label_text, value, pick_type='dir'):
            """Cria linha com label, campo de texto e botão de seleção."""
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(4)
            lbl = QLabel(label_text)
            lbl.setMinimumWidth(160)
            lbl.setFont(QFont(FONT_FAMILY, 9, QFont.Weight.Bold))
            field = QLineEdit(str(value))
            btn = QPushButton('📁')
            btn.setMaximumWidth(40)
            if pick_type == 'dir':
                btn.clicked.connect(lambda checked, f=field: self._dir_dlg_pick_dir(f))
            elif pick_type == 'file':
                btn.clicked.connect(lambda checked, f=field: self._dir_dlg_pick_file(f))
            else:
                btn.setVisible(False)
            row_layout.addWidget(lbl)
            row_layout.addWidget(field, 1)
            row_layout.addWidget(btn)
            return row, field

        # ── Grupo: Caminhos Principais ──
        grp1 = QGroupBox('Caminhos Principais')
        g1 = QVBoxLayout(grp1)
        row, self._dlg_config_path = _make_row(
            'Config YAML:', self.config_path.text(), 'file')
        g1.addWidget(row)
        row, self._dlg_gradient_dir = _make_row(
            'Imagens GRADIENT:', self.gradient_dir.text())
        g1.addWidget(row)
        row, self._dlg_normal_dir = _make_row(
            'Imagens NORMAL:', self.normal_dir.text())
        g1.addWidget(row)
        form_layout.addWidget(grp1)

        # ── Grupo: Modelo e Saída ──
        grp2 = QGroupBox('Modelo e Saída')
        g2 = QVBoxLayout(grp2)
        row, self._dlg_model_path = _make_row(
            'Modelo YOLO (.pt):', model_cfg.get('path', 'models/yolo_defeitos_balanced_poros/weights/best.pt'), 'file')
        g2.addWidget(row)
        row, self._dlg_logs_dir = _make_row(
            'Pasta de Logs:', paths_cfg.get('logs', 'data/logs'))
        g2.addWidget(row)
        row, self._dlg_output_dir = _make_row(
            'Pasta de Saída:', paths_cfg.get('output', 'data/output'))
        g2.addWidget(row)
        form_layout.addWidget(grp2)

        # ── Grupo: Rede / Câmera Keyence ──
        grp3 = QGroupBox('Pastas de Rede (Câmera Keyence)')
        g3 = QVBoxLayout(grp3)
        row, self._dlg_std_folder = _make_row(
            'STD Folder:', nf_cfg.get('std_folder', ''))
        g3.addWidget(row)
        row, self._dlg_tst_folder = _make_row(
            'TST Folder:', nf_cfg.get('tst_folder', ''))
        g3.addWidget(row)
        form_layout.addWidget(grp3)

        # ── Grupo: PLC Siemens ──
        grp4 = QGroupBox('PLC Siemens S7')
        g4 = QVBoxLayout(grp4)
        row, self._dlg_plc_ip = _make_row(
            'Endereço IP:', plc_cfg.get('ip_address', ''), 'none')
        g4.addWidget(row)
        row, self._dlg_plc_rack = _make_row(
            'Rack:', str(plc_cfg.get('rack', 0)), 'none')
        g4.addWidget(row)
        row, self._dlg_plc_slot = _make_row(
            'Slot:', str(plc_cfg.get('slot', 1)), 'none')
        g4.addWidget(row)
        row, self._dlg_plc_db = _make_row(
            'DB Number:', str(plc_cfg.get('db_number', 7000)), 'none')
        g4.addWidget(row)
        form_layout.addWidget(grp4)

        # ── Grupo: Watch Dir ──
        grp5 = QGroupBox('Monitoramento Local')
        g5 = QVBoxLayout(grp5)
        row, self._dlg_watch_dir = _make_row(
            'Watch Dir:', nf_cfg.get('watch_dir', plc_cfg.get('watch_dir', 'data/incoming')))
        g5.addWidget(row)
        form_layout.addWidget(grp5)

        form_layout.addStretch()
        scroll.setWidget(scroll_content)
        main_layout.addWidget(scroll)

        # ── Botões ──
        btn_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        btn_box.accepted.connect(lambda: self._save_directories(dlg))
        btn_box.rejected.connect(dlg.reject)
        main_layout.addWidget(btn_box)

        dlg.exec()

    def _dir_dlg_pick_dir(self, field: QLineEdit):
        start = field.text().strip()
        if start and not os.path.isabs(start):
            start = str(resolve_data_path(start))
        if not start or not os.path.isdir(start):
            start = str(resolve_data_path(''))
        path = QFileDialog.getExistingDirectory(self, 'Selecionar pasta', start)
        if path:
            field.setText(path)

    def _dir_dlg_pick_file(self, field: QLineEdit):
        start = field.text().strip()
        if start and not os.path.isabs(start):
            start = str(resolve_data_path(start))
        if not start or not os.path.exists(start):
            start = str(resolve_data_path(''))
        path, _ = QFileDialog.getOpenFileName(self, 'Selecionar arquivo', start)
        if path:
            field.setText(path)

    def _save_directories(self, dlg):
        """Salva diretórios editados no config.yaml e atualiza widgets internos."""
        # Atualizar widgets internos usados pelo Worker
        self.config_path.setText(self._dlg_config_path.text().strip())
        self.gradient_dir.setText(self._dlg_gradient_dir.text().strip())
        self.normal_dir.setText(self._dlg_normal_dir.text().strip())

        # Ler config atual
        try:
            cfg_path_input = self.config_path.text().strip() or CONFIG_FILENAME
            cfg_path = resolve_resource_path(cfg_path_input)
            if cfg_path.exists():
                with open(cfg_path, 'r', encoding='utf-8') as f:
                    cfg_data = yaml.safe_load(f) or {}
            else:
                cfg_data = {}

            # Atualizar paths
            if 'paths' not in cfg_data:
                cfg_data['paths'] = {}
            cfg_data['paths']['gradient_images'] = self._dlg_gradient_dir.text().strip()
            cfg_data['paths']['normal_images'] = self._dlg_normal_dir.text().strip()
            cfg_data['paths']['logs'] = self._dlg_logs_dir.text().strip()
            cfg_data['paths']['output'] = self._dlg_output_dir.text().strip()

            # Atualizar modelo
            if 'model' not in cfg_data:
                cfg_data['model'] = {}
            cfg_data['model']['path'] = self._dlg_model_path.text().strip()

            # Atualizar PLC
            if 'siemens_plc' not in cfg_data:
                cfg_data['siemens_plc'] = {}
            cfg_data['siemens_plc']['ip_address'] = self._dlg_plc_ip.text().strip()
            cfg_data['siemens_plc']['rack'] = int(self._dlg_plc_rack.text().strip() or '0')
            cfg_data['siemens_plc']['slot'] = int(self._dlg_plc_slot.text().strip() or '1')
            cfg_data['siemens_plc']['db_number'] = int(self._dlg_plc_db.text().strip() or '7000')

            # Atualizar network folders
            if 'network_folders' not in cfg_data['siemens_plc']:
                cfg_data['siemens_plc']['network_folders'] = {}
            cfg_data['siemens_plc']['network_folders']['std_folder'] = self._dlg_std_folder.text().strip()
            cfg_data['siemens_plc']['network_folders']['tst_folder'] = self._dlg_tst_folder.text().strip()
            cfg_data['siemens_plc']['network_folders']['watch_dir'] = self._dlg_watch_dir.text().strip()

            # Salvar (com backup preventivo + escrita atômica via .tmp + os.replace)
            backup_path = str(cfg_path) + '.bak'
            if cfg_path.exists():
                shutil.copy2(str(cfg_path), backup_path)
            tmp_path = str(cfg_path) + '.tmp'
            with open(tmp_path, 'w', encoding='utf-8') as f:
                yaml.dump(cfg_data, f, default_flow_style=False, allow_unicode=True, sort_keys=False)
                f.flush()
                try:
                    os.fsync(f.fileno())
                except (OSError, AttributeError):
                    pass  # fsync indisponível em alguns FS — backup já protege
            # os.replace é atômico em POSIX e Windows (NTFS), evita config truncado
            os.replace(tmp_path, str(cfg_path))

            self._append_log('✅ Diretórios salvos no config.yaml com sucesso.')

            # Invalidar cache de exclusion_zone para refletir novo config imediatamente
            try:
                from detector_yolo import invalidate_exclusion_zone_cache
                invalidate_exclusion_zone_cache()
            except Exception:
                pass

            # Reinicializar PLC se os dados mudaram
            if SIEMENS_AVAILABLE:
                self._init_plc_from_config()

        except Exception as e:
            self._append_log(f'❌ Erro ao salvar diretórios: {e}')
            QMessageBox.critical(self, 'Erro', f'Erro ao salvar diretórios:\n{e}')
            return

        dlg.accept()

    def _toggle_theme(self):
        self._dark_mode = not self._dark_mode
        self._apply_theme()

    def _apply_theme(self):
        if self._dark_mode:
            QApplication.instance().setStyleSheet(_load_theme("dark"))
            self.action_theme.setText('☀ Tema Claro')
        else:
            QApplication.instance().setStyleSheet(_load_theme("light"))
            self.action_theme.setText('🌙 Tema Escuro')
        # Propagar tema ao dashboard e treinamento
        if hasattr(self, '_dashboard'):
            self._dashboard.set_dark_mode(self._dark_mode)
        if hasattr(self, '_training_widget'):
            self._training_widget.set_dark_mode(self._dark_mode)

    def _auto_initialize(self):
        """Inicialização automática em duas fases:
        FASE 1: Conectar PLC + iniciar heartbeat (BIT 4)
        FASE 2: Aguardar PLC enviar BIT 1.0 = TRUE para completar sistema
        """
        
        try:
            cfg_path_input = self.config_path.text().strip() or CONFIG_FILENAME
            cfg_path = resolve_resource_path(cfg_path_input)
            
            if not cfg_path.exists():
                self._append_log(f"⚠️ Arquivo de configuração não encontrado: {cfg_path}")
                return

            with open(cfg_path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f) or {}

            s = data.get('siemens_plc') or {}
            self._plc_config_data = s
            
            advanced = s.get('advanced', {})
            auto_connect = advanced.get('auto_connect_startup', False)
            plc_enabled = s.get('enabled', False)
            
            self._append_log("")
            self._append_log("="*60)
            self._append_log("🔍 DIAGNÓSTICO AUTO-CONEXÃO PLC")
            self._append_log(f"   SIEMENS_AVAILABLE: {SIEMENS_AVAILABLE}")
            self._append_log(f"   PLC Habilitado: {plc_enabled}")
            self._append_log(f"   Auto-connect startup: {auto_connect}")
            self._append_log("="*60)
            
            if not SIEMENS_AVAILABLE:
                self._append_log("❌ Módulos Siemens PLC não disponíveis (verificar importação)")
                return
            
            if not plc_enabled:
                self._append_log("⚠️ PLC desabilitado no config.yaml")
                return
                
            self._init_plc_from_config()
            
            if not self._plc:
                self._append_log("❌ Falha ao inicializar objeto PLC (verificar config.yaml)")
                return
            
            self._append_log(f"✅ PLC inicializado: {self._plc.config.ip_address}")
            
            # ── FASE 1: Conectar + Heartbeat ──
            if auto_connect:
                self._append_log("")
                self._append_log("="*60)
                self._append_log("🔄 FASE 1: CONEXÃO PLC + HEARTBEAT")
                self._append_log(f"📡 Endereço: {self._plc.config.ip_address}")
                self._append_log(f"🔧 Rack: {self._plc.config.rack}, Slot: {self._plc.config.slot}")
                self._append_log("="*60)
                
                if self._plc.connect():
                    self._append_log("✅ CONECTADO AO PLC COM SUCESSO!")
                    self._append_log(f"📊 Status: {self._plc.status}")
                    self._update_plc_status()
                    
                    if hasattr(self, 'plc_auto_send'):
                        self.plc_auto_send.setChecked(True)
                        self._append_log("✅ Envio automático ao PLC HABILITADO")
                    
                    self._append_log("💓 Heartbeat gerenciando BIT 4 (sinal de vida)")
                    self._update_plc_status()
                    
                    # ── FASE 2: Aguardar BIT 1.0 do PLC para completar ──
                    self._append_log("")
                    self._append_log("="*60)
                    self._append_log(_LOG_FASE2_LINE1)
                    self._append_log(_LOG_FASE2_LINE2)
                    self._append_log(_LOG_FASE2_LINE3)
                    self._append_log("="*60)
                    
                    self._plc_start_received = False
                    self._plc_start_timer = QTimer(self)
                    self._plc_start_timer.timeout.connect(self._poll_plc_start_bit)
                    self._plc_start_timer.start(500)
                else:
                    self._append_log("❌ Falha na conexão automática com PLC")
            else:
                self._append_log("⚠️ Auto-conexão desabilitada (auto_connect_startup: false)")
        
        except Exception as e:
            self._append_log(f"⚠️ Erro na inicialização automática: {e}")

    def _poll_plc_start_bit(self):
        """Dispara leitura assíncrona do BIT 1.0 via _plc_executor — não bloqueia UI."""
        if self._plc_start_received:
            return
        try:
            self._plc_executor.submit(self._read_plc_start_async)
        except Exception as e:
            log.warning("Erro ao submeter leitura BIT 1.0: %s", e)

    def _read_plc_start_async(self):
        """Executa no _plc_executor (max_workers=1) — não bloqueia UI."""
        try:
            if self._plc and self._plc.status == PLCStatus.CONNECTED:
                bit = self._plc.read_bit_plc_start()
                self._sig_plc_start_bit.emit(bool(bit))
        except Exception as e:
            log.warning("Erro ao ler BIT 1.0: %s", e)

    def _on_plc_start_bit_read(self, bit_value: bool):
        """Slot chamado no UI thread quando _plc_executor completa a leitura."""
        if self._plc_start_received:
            return
        if bit_value:
            self._plc_start_received = True
            if hasattr(self, '_plc_start_timer'):
                self._plc_start_timer.stop()
            self._append_log("")
            self._append_log("="*60)
            self._append_log("✅ BIT 1.0 = TRUE RECEBIDO DO PLC!")
            self._append_log("🚀 COMPLETANDO INICIALIZAÇÃO DO SISTEMA...")
            self._append_log("="*60)
            self._plc_start_ready.emit()

    def _complete_system_startup(self):
        """Fase 2 da inicialização: ativada somente após BIT 1.0 = TRUE do PLC.

        Dois cenários possíveis:
        1. Início automático (auto_start_realtime): ativa RT pelo config
        2. Início manual (_pending_rt_start): usuário clicou ▶ Tempo Real
        Em ambos os casos, o worker só é iniciado após BIT 1.0 = TRUE.
        """
        try:
            s = self._plc_config_data
            advanced = s.get('advanced', {})

            # Cenário 1: Usuário clicou ▶ Tempo Real (após simulação, etc.)
            if self._pending_rt_start:
                self._pending_rt_start = False
                self._append_log("")
                self._append_log("▶ Modo Tempo Real ativando (BIT 1.0 recebido)...")
                QTimer.singleShot(500, self._launch_rt_worker)
            else:
                # Cenário 2: Início automático via config
                auto_start_rt = advanced.get('auto_start_realtime', False)
                if auto_start_rt:
                    self._append_log("")
                    self._append_log("▶ AUTO-INÍCIO: Modo Tempo Real ativando...")
                    QTimer.singleShot(500, self._launch_rt_worker)

            network_folders = s.get('network_folders', {})
            if network_folders.get('auto_start_monitoring', False):
                std_folder = network_folders.get('std_folder', '')
                tst_folder = network_folders.get('tst_folder', '')
                poll_interval = network_folders.get('poll_interval', 1.0)

                if std_folder and tst_folder:
                    self._append_log("🔄 Iniciando monitoramento de arquivos...")
                    self._append_log(f"   STD: {std_folder}")
                    self._append_log(f"   TST: {tst_folder}")

                    self._file_watcher = NetworkFileWatcher(
                        std_folder=std_folder,
                        tst_folder=tst_folder,
                        poll_interval=poll_interval
                    )

                    self._file_watcher.set_on_new_file_callback(self._on_network_file_detected)
                    self._file_watcher.start_monitoring()
                    self._append_log("✅ Monitoramento de arquivos iniciado")

            self._append_log("")
            self._append_log("=" * 60)
            self._append_log("✅ SISTEMA TOTALMENTE INICIALIZADO")
            self._append_log("=" * 60)

            # Iniciar monitoramento contínuo do plc_start:
            # Se o PLC for desabilitado (bit 1.0 = FALSE), o sistema para
            # e retorna ao estado de espera (FASE 2).
            self._start_plc_start_monitor()

        except Exception as e:
            self._append_log(f"⚠️ Erro ao completar inicialização: {e}")

    def _start_plc_start_monitor(self):
        """Inicia monitoramento contínuo do BIT 1.0 (plc_start)."""
        if not hasattr(self, '_plc_start_monitor_timer'):
            self._plc_start_monitor_timer = QTimer(self)
            self._plc_start_monitor_timer.timeout.connect(self._monitor_plc_start_bit)
        if not self._plc_start_monitor_timer.isActive():
            self._plc_start_monitor_timer.start(500)

    def _monitor_plc_start_bit(self):
        """Monitora continuamente o BIT 1.0 (plc_start) após inicialização.
        Se o PLC for desabilitado (bit = FALSE ou conexão perdida),
        para o sistema e volta ao estado de FASE 2 aguardando."""
        try:
            if not self._plc or self._plc.status != PLCStatus.CONNECTED:
                # Conexão perdida — parar sistema e aguardar reconexão
                self._plc_start_monitor_timer.stop()
                self._on_plc_start_lost(reason="conexão PLC perdida")
                return

            bit_start = self._plc.read_bit_plc_start()

            if not bit_start:
                # PLC desabilitou o bit 1.0 — parar sistema
                self._plc_start_monitor_timer.stop()
                self._on_plc_start_lost(reason="PLC desabilitou BIT 1.0 (DBX2.1)")

        except Exception:
            # Erro de leitura — considerar como perda de conexão
            self._plc_start_monitor_timer.stop()
            self._on_plc_start_lost(reason="erro ao ler BIT 1.0")

    def _on_plc_start_lost(self, reason: str = ""):
        """Executado quando o PLC desabilita ou perde conexão.
        Para o modo tempo real e reinicia a espera pelo BIT 1.0."""
        self._append_log("")
        self._append_log("="*60)
        self._append_log("⛔ CONEXÃO COM PLC INTERROMPIDA")
        if reason:
            self._append_log(f"   Motivo: {reason}")
        self._append_log("   Sistema parado. Aguardando PLC habilitar BIT 1.0...")
        self._append_log("="*60)

        # Parar modo tempo real se estiver rodando
        if self._thread is not None:
            self._append_log("⏹ Parando Modo Tempo Real...")
            self.stop_worker()

        # Reiniciar estado de espera pelo plc_start
        self._plc_start_received = False

        # Aguardar 2s e reiniciar polling do plc_start
        QTimer.singleShot(2000, self._restart_plc_start_polling)

    def _restart_plc_start_polling(self):
        """Reinicia o polling do BIT 1.0 após perda de conexão."""
        # Verificar se PLC ainda está conectado (pode ter reconectado)
        if not self._plc or self._plc.status != PLCStatus.CONNECTED:
            # Forçar disconnect para limpar estado antes de reconectar
            self._append_log("🔄 Tentando reconectar ao PLC...")
            try:
                if self._plc:
                    try:
                        self._plc.disconnect()
                    except Exception:
                        pass
                if self._plc and self._plc.connect():
                    self._append_log("✅ Reconectado ao PLC!")
                else:
                    self._append_log("❌ Falha na reconexão — nova tentativa em 5s")
                    QTimer.singleShot(5000, self._restart_plc_start_polling)
                    return
            except Exception as e:
                self._append_log(f"❌ Erro ao reconectar: {e} — nova tentativa em 5s")
                QTimer.singleShot(5000, self._restart_plc_start_polling)
                return

        self._append_log("")
        self._append_log("="*60)
        self._append_log(_LOG_FASE2_LINE1)
        self._append_log(_LOG_FASE2_LINE2)
        self._append_log(_LOG_FASE2_LINE3)
        self._append_log("="*60)

        if not hasattr(self, '_plc_start_timer') or self._plc_start_timer is None:
            self._plc_start_timer = QTimer(self)
            self._plc_start_timer.timeout.connect(self._poll_plc_start_bit)

        self._plc_start_received = False
        self._plc_start_timer.start(500)

    def _on_network_file_detected(self, file_path: Path, folder_type: str):
        """Callback quando nova imagem é detectada na rede.
        Apenas imagens GRADIENT e NORMAL são consideradas. Imagens SHAPE são ignoradas."""
        if 'shape' in file_path.name.lower():
            return
        self._append_log(f"📁 Nova imagem detectada [{folder_type}]: {file_path.name}")
        # Nenhum processamento de imagem shape ocorre aqui.

    def _init_plc_from_config(self):
        try:

            # Resolver caminho do config considerando PyInstaller
            cfg_path_input = self.config_path.text().strip() or CONFIG_FILENAME
            cfg_path = resolve_resource_path(cfg_path_input)
            
            if not cfg_path.exists():
                return

            with open(cfg_path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f) or {}

            s = (data.get('siemens_plc') or {})
            if not s.get('enabled', False):
                return

            adv = s.get('advanced', {})
            ip_address = s.get('ip_address')
            if not ip_address:
                # Sem IP configurado — não inicializar PLC (evita conexão silenciosa
                # a um IP padrão hard-coded que pode ser de outra máquina/rede)
                self._append_log("⚠️ PLC ip_address não configurado em config.yaml — "
                                 "PLC não inicializado.")
                self._plc = None
                return
            plc_cfg = PLCConfig(
                ip_address=ip_address,
                rack=s.get('rack', 0),
                slot=s.get('slot', 1),
                db_number=s.get('db_number', 7000),
                db_size=s.get('db_size', 3),
                heartbeat_config=s.get('heartbeat', {}),
                acknowledge_timeout=adv.get('acknowledge_timeout', 10000),
                communication_cycle=adv.get('communication_cycle', 100),
                connection_timeout=adv.get('connection_timeout', 5000),
                result_hold_time=adv.get('result_hold_time', 300),
                auto_reconnect=adv.get('auto_reconnect', True),
                auto_reconnect_interval=adv.get('auto_reconnect_interval', 5),
                auto_reconnect_max_retries=adv.get('auto_reconnect_max_retries', 0),
            )
            bm = s.get('bit_mapping', {})
            plc_cfg.bit_sistema_habilitado = bm.get('sistema_habilitado', 4)
            plc_cfg.bit_peca_aprovada = bm.get('peca_aprovada', 5)
            plc_cfg.bit_peca_rejeitada = bm.get('peca_rejeitada', 6)
            plc_cfg.bit_plc_pronto = bm.get('plc_pronto', 16)
            plc_cfg.bit_plc_start = bm.get('plc_start', 17)

            self._plc = PLCCommunicator(plc_cfg)
        except Exception as e:
            self._append_log(f"❌ Erro ao inicializar PLC: {e}")
            self._plc = None

    def _toggle_plc(self):
        if not self._plc:
            QMessageBox.information(self, 'Info', 'PLC não inicializado/indisponível')
            return

        def work():
            try:
                if self._plc.status == PLCStatus.CONNECTED:
                    ok = self._plc.disconnect()
                else:
                    ok = self._plc.connect()
                    if ok:
                        # BIT 4 gerenciado pelo Heartbeat (toggle automático)
                        pass
                self._update_plc_status()
            except Exception:
                self._update_plc_status()

        threading.Thread(target=work, daemon=True).start()

    def _update_plc_status(self):
        if not self._plc:
            return
        connected = self._plc.status == PLCStatus.CONNECTED
        self.plc_status_label.setText('Status: Conectado' if connected else 'Status: Desconectado')
        if hasattr(self, 'action_plc'):
            self.action_plc.setText('🔌 Desconectar PLC' if connected else '🔌 Conectar PLC')

    def _append_log(self, text: str):
        """Adiciona log ao console da GUI e imprime no terminal (thread-safe)"""
        # Imprimir no terminal imediatamente
        print(text)
        
        # Adicionar ao console da GUI de forma thread-safe
        if hasattr(self, 'log_box'):
            # Se já estamos na thread principal, adicionar diretamente
            if threading.current_thread() is threading.main_thread():
                self.log_box.append(text)
            else:
                # Se estamos em outra thread, agendar para thread principal
                QTimer.singleShot(0, lambda msg=text: self.log_box.append(msg))
    
    def _connect_plc_logger(self):
        """Conecta callback do PLCLogger para receber logs em tempo real"""
        if not SIEMENS_AVAILABLE:
            return
            
        if self._plc_logger_connected:
            return
        
        try:
            plc_logger = get_plc_logger()
            
            # Registrar callback para receber logs do PLC na GUI
            plc_logger.add_gui_callback(self._append_log)
            
            self._plc_logger_connected = True
            
            # Log de confirmação no terminal
            print("[Qt GUI] ✅ Conectado ao sistema de logs do PLC")
            print("[Qt GUI] 📡 Logs do PLC aparecerão automaticamente no console da interface")
            
        except Exception as e:
            print(f"[Qt GUI] ⚠️ Aviso: Não foi possível conectar ao PLCLogger: {e}")
            import traceback
            traceback.print_exc()
    
    def _disconnect_plc_logger(self):
        """Desconecta callback do PLCLogger"""
        if not SIEMENS_AVAILABLE or not self._plc_logger_connected:
            return
        
        try:
            plc_logger = get_plc_logger()
            plc_logger.remove_gui_callback(self._append_log)
            self._plc_logger_connected = False
            print("[Qt GUI] Desconectado do sistema de logs do PLC")
        except Exception as e:
            print(f"[Qt GUI] ⚠️ Aviso: Erro ao desconectar PLCLogger: {e}")

    def _check_shift_change(self):
        """Verifica periodicamente se houve mudança de turno e zera contadores."""
        current = _current_shift()
        new_label = current["label"] if current else None

        if new_label == self._current_shift_label:
            return  # Mesmo turno, nada a fazer

        old_label = self._current_shift_label or "Fora de turno"
        self._current_shift_label = new_label

        if new_label is None:
            return  # Entrou em período fora de turno, não zera

        # Turno mudou → zerar contadores
        self._append_log(f"🔄 Mudança de turno detectada: {old_label} → {new_label}")
        self._append_log("📊 Contadores de produção zerados para o novo turno.")

        # Zerar no Worker (se existir)
        if self._worker is not None:
            self._worker._approved_count = 0
            self._worker._rejected_count = 0

        # Zerar contadores visuais
        self.approved_counter.set_count(0)
        self.rejected_counter.set_count(0)

        # Limpar contadores salvos para que restart também comece zerado
        self._saved_counters_for_restart = (0, 0)

    def _on_status(self, filename: str, approved: bool, score: float, reason: str, approved_count: int, rejected_count: int):
        """Atualiza status e envia resultado ao PLC se habilitado"""
        self.status_card.update_status(filename, approved, score, reason)
        self.approved_counter.set_count(approved_count)
        self.rejected_counter.set_count(rejected_count)

        if hasattr(self, '_db'):
            try:
                self._db.save_result(filename, approved, score, reason)
            except Exception:
                pass

        if not SIEMENS_AVAILABLE or not self.plc_auto_send.isChecked() or not self._plc:
            return

        # Bloquear envio ao PLC no modo simulação (segurança extra)
        if hasattr(self, '_worker') and self._worker and hasattr(self._worker, 'mode') and self._worker.mode == 'simulation':
            return

        from plc_communicator import PLCStatus
        plc_conectado = self._plc.status in (PLCStatus.CONNECTED, PLCStatus.SYSTEM_DISABLED)
        if plc_conectado:
            self._plc_result_seq += 1
            seq = self._plc_result_seq
            self._plc_executor.submit(self._send_to_plc_async, filename, approved, seq)

    def _send_to_plc_async(self, filename: str, approved: bool, seq: int):
        """Envia resultado ao PLC em thread separada (não bloqueia GUI).
        Se um resultado mais recente já existe na fila (seq diverge),
        este resultado é descartado para evitar enviar dados defasados."""
        try:
            if seq != self._plc_result_seq:
                self._append_log(
                    f"[PLC] {'APROVADO' if approved else 'REJEITADO'} DESCARTADO "
                    f"(resultado mais recente disponível) | {filename}"
                )
                return

            status_msg = "APROVADO" if approved else "REJEITADO"
            self._append_log(f"[PLC] {status_msg} enviando ao PLC... | {filename}")

            is_stale = lambda: seq != self._plc_result_seq
            success = self._plc.send_inspection_result(approved, is_stale_fn=is_stale)

            if is_stale():
                self._append_log(f"[PLC] {status_msg} abortado (resultado superado) | {filename}")
            elif success:
                self._append_log(f"[PLC] {status_msg} enviado ao PLC com sucesso | {filename}")
            else:
                self._append_log(f"[PLC] {status_msg} falhou (sem confirmação PLC) | {filename}")
        except Exception as e:
            self._append_log(f"[PLC] Erro ao enviar ao PLC: {e}")

    def _on_images(self, grad_vis, norm_vis):
        if grad_vis is not None:
            self.grad_view.setPixmap(bgr_to_qpixmap(grad_vis, 800, 600))
        if norm_vis is not None:
            self.norm_view.setPixmap(bgr_to_qpixmap(norm_vis, 800, 600))

    def start_sim(self):
        # Se já existe um worker rodando, parar antes de iniciar simulação
        if self._thread is not None:
            self._append_log("⏹ Parando modo anterior para iniciar simulação...")
            self.stop_worker()

        # Validar diretório de imagens antes de iniciar
        grad_path = Path(self.gradient_dir.text().strip())
        if not grad_path.exists():
            self._append_log(
                f"⚠️ Diretório GRADIENT não existe: {grad_path}\n"
                f"   Crie a pasta e coloque imagens GRADIENT nela."
            )
            QMessageBox.warning(
                self, 'Diretório não encontrado',
                f'O diretório GRADIENT não existe:\n\n{grad_path}\n\n'
                f'Crie a pasta e coloque imagens GRADIENT (.png/.jpg/.bmp) nela,\n'
                f'ou use o botão 📁 para selecionar outra pasta.'
            )
            return

        # Verificar se há imagens no diretório
        img_count = sum(
            1 for p in grad_path.iterdir()
            if p.is_file() and p.suffix.lower() in IMG_EXTS
        )
        if img_count == 0:
            self._append_log(
                f"⚠️ Diretório GRADIENT vazio (sem imagens): {grad_path}\n"
                f"   Coloque imagens .png/.jpg/.bmp na pasta para simular."
            )
            QMessageBox.warning(
                self, 'Nenhuma imagem encontrada',
                f'O diretório GRADIENT não contém imagens:\n\n{grad_path}\n\n'
                f'Coloque imagens .png/.jpg/.bmp na pasta para iniciar a simulação.'
            )
            return

        self._append_log(f"Iniciando simulação com {img_count} imagens...")

        # Modo simulação: parar timers PLC e desconectar (nenhum sinal deve ser enviado)
        if hasattr(self, '_plc_start_timer') and self._plc_start_timer.isActive():
            self._plc_start_timer.stop()
        if hasattr(self, '_plc_start_monitor_timer') and self._plc_start_monitor_timer.isActive():
            self._plc_start_monitor_timer.stop()
        self._pending_rt_start = False
        if self._plc and self._plc.status == PLCStatus.CONNECTED:
            self._append_log("[SIMULAÇÃO] Desconectando PLC (nenhum sinal deve ser enviado em simulação)")
            self._plc.disconnect()
            self._update_plc_status()

        # Modo simulação: desabilitar envio ao PLC automaticamente
        if self.plc_auto_send.isChecked():
            self.plc_auto_send.setChecked(False)
            self._append_log("[SIMULAÇÃO] Envio ao PLC desabilitado automaticamente (modo simulação)")
        self._start_worker(
            mode='simulation',
            limit=int(self.sim_limit.text() or '0'),
            delay_ms=int(self.sim_delay.text() or '2000'),
            interval_s=1.0,
        )

    def start_rt(self):
        """Inicia modo Tempo Real.

        Se o PLC estiver habilitado no config, o sistema primeiro
        passa pelo fluxo de auto-conexão (FASE 1 + FASE 2):
        conecta ao PLC, aguarda BIT 1.0 = TRUE, e só então inicia
        o worker em modo realtime. Isso garante que o mesmo protocolo
        de handshake seja seguido tanto na inicialização do executável
        quanto ao alternar de Simulação para Tempo Real.

        Se o PLC não estiver disponível/habilitado, inicia direto.
        """
        # Se já existe worker rodando, não iniciar outro
        if self._thread is not None:
            self._append_log("⚠️ Worker já em execução. Pare antes de iniciar novo.")
            return

        # Verificar se PLC está habilitado e deve passar pelo fluxo de handshake
        if SIEMENS_AVAILABLE and self._should_use_plc_handshake():
            self._pending_rt_start = True
            self._initiate_plc_connection_for_rt()
            return

        # PLC não disponível/habilitado — iniciar direto
        self._launch_rt_worker()

    def _should_use_plc_handshake(self) -> bool:
        """Verifica se o PLC está habilitado e o handshake deve ser usado."""
        try:
            cfg_path_input = self.config_path.text().strip() or CONFIG_FILENAME
            cfg_path = resolve_resource_path(cfg_path_input)
            if not cfg_path.exists():
                return False
            with open(cfg_path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f) or {}
            s = data.get('siemens_plc') or {}
            return bool(s.get('enabled', False))
        except Exception:
            return False

    def _initiate_plc_connection_for_rt(self):
        """Fluxo de conexão PLC antes de iniciar Tempo Real.

        Reproduz o mesmo protocolo da inicialização automática:
        FASE 1: Conectar + heartbeat
        FASE 2: Aguardar BIT 1.0 = TRUE do PLC
        """
        try:
            cfg_path_input = self.config_path.text().strip() or CONFIG_FILENAME
            cfg_path = resolve_resource_path(cfg_path_input)
            with open(cfg_path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f) or {}
            s = data.get('siemens_plc') or {}
            self._plc_config_data = s

            # Inicializar PLC se necessário
            if not self._plc:
                self._init_plc_from_config()
            if not self._plc:
                self._append_log("❌ Falha ao inicializar PLC — iniciando Tempo Real sem PLC")
                self._pending_rt_start = False
                self._launch_rt_worker()
                return

            # FASE 1: Conectar se não estiver conectado
            if self._plc.status != PLCStatus.CONNECTED:
                self._append_log("")
                self._append_log("=" * 60)
                self._append_log("🔄 FASE 1: CONEXÃO PLC + HEARTBEAT")
                self._append_log(f"📡 Endereço: {self._plc.config.ip_address}")
                self._append_log("=" * 60)

                if not self._plc.connect():
                    self._append_log("❌ Falha na conexão ao PLC — iniciando Tempo Real sem PLC")
                    self._pending_rt_start = False
                    self._launch_rt_worker()
                    return

                self._append_log("✅ CONECTADO AO PLC COM SUCESSO!")
                self._update_plc_status()

            # Habilitar envio automático ao PLC
            if hasattr(self, 'plc_auto_send'):
                self.plc_auto_send.setChecked(True)
                self._append_log("✅ Envio automático ao PLC HABILITADO")

            # Se BIT 1.0 já foi recebido previamente e ainda está ativo, pular espera
            try:
                bit_start = self._plc.read_bit_plc_start()
                if bit_start:
                    self._append_log("✅ BIT 1.0 já está TRUE — iniciando Tempo Real")
                    self._plc_start_received = True
                    self._pending_rt_start = False
                    self._launch_rt_worker()
                    # Reiniciar monitoramento contínuo do bit 1.0
                    self._start_plc_start_monitor()
                    return
            except Exception:
                pass

            # FASE 2: Aguardar BIT 1.0 do PLC
            self._append_log("")
            self._append_log("=" * 60)
            self._append_log(_LOG_FASE2_LINE1)
            self._append_log(_LOG_FASE2_LINE2)
            self._append_log(_LOG_FASE2_LINE3)
            self._append_log("=" * 60)

            self._plc_start_received = False
            if not hasattr(self, '_plc_start_timer') or self._plc_start_timer is None:
                self._plc_start_timer = QTimer(self)
                self._plc_start_timer.timeout.connect(self._poll_plc_start_bit)
            self._plc_start_timer.start(500)

        except Exception as e:
            self._append_log(f"⚠️ Erro no fluxo PLC: {e} — iniciando Tempo Real sem PLC")
            self._pending_rt_start = False
            self._launch_rt_worker()

    def _launch_rt_worker(self):
        """Efetivamente inicia o worker em modo Tempo Real.

        Chamado diretamente (sem PLC) ou após recebimento do BIT 1.0.
        """
        network_folders = []
        try:
            cfg_path_input = self.config_path.text().strip() or CONFIG_FILENAME
            cfg_path = resolve_resource_path(cfg_path_input)
            if cfg_path.exists():
                with open(cfg_path, 'r', encoding='utf-8') as f:
                    data = yaml.safe_load(f) or {}
                s = data.get('siemens_plc') or {}
                nf = s.get('network_folders', {})
                std_folder = nf.get('std_folder', '')
                tst_folder = nf.get('tst_folder', '')
                if std_folder:
                    network_folders.append(std_folder)
                if tst_folder:
                    network_folders.append(tst_folder)
        except Exception as e:
            self._append_log(f"⚠️ Erro ao carregar pastas de rede: {e}")

        self._start_worker(
            mode='realtime',
            limit=0,
            delay_ms=0,
            interval_s=float(self.rt_interval.text() or '2.0'),
            network_folders=network_folders,
        )

    def _start_worker(self, *, mode: str, limit: int, delay_ms: int, interval_s: float, network_folders: Optional[list] = None):
        if self._thread is not None:
            self._append_log("⚠️ Worker já em execução — pare o modo atual antes de iniciar outro.")
            return

        self._thread = QThread()
        # Resolver caminho do config considerando PyInstaller
        cfg_path_input = self.config_path.text().strip() or CONFIG_FILENAME
        cfg_path_resolved = str(resolve_resource_path(cfg_path_input))
        
        self._worker = Worker(
            mode=mode,
            config_path=cfg_path_resolved,
            gradient_dir=self.gradient_dir.text().strip(),
            normal_dir=self.normal_dir.text().strip(),
            interval_s=interval_s,
            limit=limit,
            delay_ms=delay_ms,
            network_folders=network_folders,
        )
        self._worker.moveToThread(self._thread)

        self._thread.started.connect(self._worker.run)
        self._worker.log.connect(self._append_log)
        self._worker.status.connect(self._on_status)
        self._worker.images.connect(self._on_images)
        self._worker.finished.connect(self.stop_worker)

        # ── Restaurar contadores preservados (PLC reconexão, calibração, etc.) ──
        pending = getattr(self, '_saved_counters_for_restart', None)
        if pending is not None:
            self._worker._approved_count = pending[0]
            self._worker._rejected_count = pending[1]
            self.approved_counter.set_count(pending[0])
            self.rejected_counter.set_count(pending[1])
            self._saved_counters_for_restart = None
            self._append_log(
                f"📊 Contadores restaurados: {pending[0]} aprovadas, "
                f"{pending[1]} reprovadas"
            )

        self._thread.start()

    def stop_worker(self):
        if self._worker is not None:
            # Salvar contadores antes de destruir o worker (preservar entre restarts)
            self._saved_counters_for_restart = (
                self._worker._approved_count,
                self._worker._rejected_count,
            )
            self._worker.stop()
            # Desconectar sinais do worker antigo para evitar que o
            # sinal 'finished' pendente (cross-thread queued) mate
            # um worker novo criado logo depois.
            try:
                self._worker.finished.disconnect(self.stop_worker)
            except (TypeError, RuntimeError):
                pass
            try:
                self._worker.log.disconnect(self._append_log)
            except (TypeError, RuntimeError):
                pass
            try:
                self._worker.status.disconnect(self._on_status)
            except (TypeError, RuntimeError):
                pass
            try:
                self._worker.images.disconnect(self._on_images)
            except (TypeError, RuntimeError):
                pass
        if self._thread is not None:
            self._thread.quit()
            if not self._thread.wait(3000):  # Aguarda 3s
                self._thread.terminate()  # Força término se não responder
                self._thread.wait()  # Aguarda término forçado
        self._worker = None
        self._thread = None

    def showEvent(self, event):
        """Executado quando a janela é mostrada - inicialização automática"""
        super().showEvent(event)
        if not self._auto_init_done:
            self._auto_init_done = True
            self._auto_initialize()

    def _restart_after_calibration(self):
        """Reinicia o Worker após calibração de thresholds.

        Chamado via QTimer.singleShot para dar tempo ao thread antigo
        de finalizar completamente antes de iniciar um novo.
        Contadores são preservados automaticamente por stop_worker().
        """
        self._append_log("▶ Reiniciando modo Tempo Real...")

        # Garantir que o worker antigo foi totalmente limpo
        if self._thread is not None:
            self._append_log(
                "⚠️ Thread anterior ainda ativa, forçando parada..."
            )
            self.stop_worker()

        # Reiniciar modo tempo real (cria novo Worker com config atualizado)
        # _start_worker restaurará os contadores salvos por stop_worker
        try:
            self.start_rt()

            self._append_log(
                "✅ Pipeline reiniciado com novos thresholds! "
                "Contadores de produção mantidos."
            )
        except Exception as e:
            self._saved_counters_for_restart = None
            self._append_log(
                f"❌ Erro ao reiniciar pipeline: {e}"
            )
            QMessageBox.critical(
                self, 'Erro',
                f'Erro ao reiniciar pipeline:\n{e}\n\n'
                'Clique em "▶ Tempo Real" manualmente.'
            )

    def closeEvent(self, event):
        """Garantir que threads sejam finalizadas antes de fechar a aplicação."""
        if self._thread is not None and self._thread.isRunning():
            self.stop_worker()
        
        # Parar polling de BIT 1.0 se ativo
        if hasattr(self, '_plc_start_timer') and self._plc_start_timer.isActive():
            self._plc_start_timer.stop()

        # Parar monitoramento contínuo do plc_start
        if hasattr(self, '_plc_start_monitor_timer') and self._plc_start_monitor_timer.isActive():
            self._plc_start_monitor_timer.stop()
        
        # Parar timer de refresh do dashboard
        if hasattr(self, '_dashboard') and hasattr(self._dashboard, '_timer'):
            self._dashboard._timer.stop()

        # Parar monitoramento de arquivos
        if self._file_watcher is not None:
            self._file_watcher.stop_monitoring()
            self._file_watcher = None
        
        # Flush pendentes do DB antes de fechar
        if hasattr(self, '_db'):
            try:
                self._db._flush_pending()
            except Exception:
                pass

        # Desconectar PLC
        if hasattr(self, '_plc') and self._plc:
            self._plc.disconnect()
        
        # Finalizar thread pool do PLC (cancel_futures para não esperar)
        if hasattr(self, '_plc_executor'):
            self._plc_executor.shutdown(wait=False, cancel_futures=True)
        
        event.accept()
        # Forçar encerramento do processo (threads não-daemon do executor)
        QApplication.instance().quit()

    def _open_threshold_config(self):
        """Abre janela de calibração de thresholds.

        Lê valores diretamente do config.yaml (sem carregar modelo YOLO).
        Após salvar, reinicia o Worker automaticamente para aplicar
        os novos thresholds em tempo real.
        """
        try:

            # Resolver caminho do config considerando PyInstaller
            cfg_path_input = self.config_path.text().strip() or CONFIG_FILENAME
            config_path = resolve_resource_path(cfg_path_input)

            self._append_log(f"📂 Abrindo calibração - config: {config_path}")

            if not config_path.exists():
                msg = f"Arquivo de configuração não encontrado: {config_path}"
                self._append_log(f"❌ {msg}")
                QMessageBox.critical(self, 'Erro', msg)
                return

            # Ler valores atuais diretamente do YAML (leve, sem carregar modelo)
            with open(config_path, 'r', encoding='utf-8') as f:
                config_data = yaml.safe_load(f) or {}

            current_thresholds = config_data.get('confidence_thresholds', {})
            current_areas = config_data.get('min_areas', {})

            # Obter lista de classes dinamicamente do config
            cls_section = config_data.get('classes', {})
            classes = cls_section.get('names', []) or cls_section.get(
                'defect_classes', ['poro', 'risco_profundo', 'amassado']
            )

            if not classes:
                msg = "Nenhuma classe encontrada em config.yaml (classes.names)"
                self._append_log(f"❌ {msg}")
                QMessageBox.critical(self, 'Erro', msg)
                return

            self._append_log(
                f"📋 Classes: {classes} | "
                f"Thresholds atuais: {current_thresholds} | "
                f"Áreas atuais: {current_areas}"
            )

            dialog = QDialog(self)
            dialog.setWindowTitle('⚙ Calibração de Thresholds')
            dialog.resize(500, 400)

            layout = QVBoxLayout(dialog)

            title = QLabel(
                'Configuração de Thresholds e Áreas Mínimas'
            )
            title.setFont(QFont(FONT_FAMILY, 14, QFont.Weight.Bold))
            title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(title)

            # --- Thresholds de Confiança ---
            conf_group = QGroupBox('Thresholds de Confiança')
            conf_layout = QGridLayout(conf_group)

            conf_spinboxes = {}

            for i, cls in enumerate(classes):
                label = QLabel(f'{cls}:')
                spinbox = QDoubleSpinBox()
                spinbox.setRange(0.001, 0.999)
                spinbox.setDecimals(3)
                spinbox.setSingleStep(0.01)
                spinbox.setValue(
                    current_thresholds.get(cls, 0.5)
                )
                conf_spinboxes[cls] = spinbox

                conf_layout.addWidget(label, i, 0)
                conf_layout.addWidget(spinbox, i, 1)

            layout.addWidget(conf_group)

            # --- Áreas Mínimas ---
            area_group = QGroupBox('Áreas Mínimas (pixels²)')
            area_layout = QGridLayout(area_group)

            area_spinboxes = {}

            for i, cls in enumerate(classes):
                label = QLabel(f'{cls}:')
                spinbox = QDoubleSpinBox()
                spinbox.setRange(0.0, 5000.0)
                spinbox.setDecimals(1)
                spinbox.setSingleStep(1.0)
                spinbox.setValue(
                    current_areas.get(cls, 20.0)
                )
                area_spinboxes[cls] = spinbox

                area_layout.addWidget(label, i, 0)
                area_layout.addWidget(spinbox, i, 1)

            layout.addWidget(area_group)

            worker_running = self._thread is not None
            if worker_running:
                info_text = (
                    '💾 As alterações serão salvas e o sistema '
                    'será reiniciado automaticamente'
                )
            else:
                info_text = (
                    '💾 As alterações serão salvas no config.yaml'
                )
            info_label = QLabel(info_text)
            info_label.setStyleSheet(
                'color: #7EE787; font-style: italic;'
            )
            layout.addWidget(info_label)

            buttons = QDialogButtonBox(
                QDialogButtonBox.StandardButton.Ok
                | QDialogButtonBox.StandardButton.Cancel
            )
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)

            if dialog.exec() == QDialog.DialogCode.Accepted:
                # Coletar novos valores dos spinboxes
                new_thresholds = {}
                new_areas = {}

                if 'confidence_thresholds' not in config_data:
                    config_data['confidence_thresholds'] = {}
                for cls, spinbox in conf_spinboxes.items():
                    val = round(spinbox.value(), 3)
                    config_data['confidence_thresholds'][cls] = val
                    new_thresholds[cls] = val

                if 'min_areas' not in config_data:
                    config_data['min_areas'] = {}
                for cls, spinbox in area_spinboxes.items():
                    val = round(spinbox.value(), 1)
                    config_data['min_areas'][cls] = val
                    new_areas[cls] = val

                # Logar alterações
                self._append_log("")
                self._append_log("=" * 50)
                self._append_log("💾 SALVANDO NOVOS THRESHOLDS:")
                for cls in classes:
                    old_conf = current_thresholds.get(cls, 0.5)
                    new_conf = new_thresholds.get(cls, old_conf)
                    old_area = current_areas.get(cls, 20.0)
                    new_area = new_areas.get(cls, old_area)
                    changed = (old_conf != new_conf) or (old_area != new_area)
                    marker = " ← ALTERADO" if changed else ""
                    self._append_log(
                        f"  {cls}: conf {old_conf:.3f} → {new_conf:.3f} | "
                        f"área {old_area:.1f} → {new_area:.1f}{marker}"
                    )

                # Salvar config.yaml
                try:
                    with open(config_path, 'w', encoding='utf-8') as f:
                        yaml.dump(
                            config_data, f,
                            default_flow_style=False,
                            allow_unicode=True,
                            sort_keys=False,
                        )
                except PermissionError:
                    msg = (
                        f"Sem permissão para escrever em:\n{config_path}\n\n"
                        "Execute o programa como administrador ou "
                        "verifique as permissões do arquivo."
                    )
                    self._append_log(f"❌ {msg}")
                    QMessageBox.critical(self, 'Erro de Permissão', msg)
                    return
                except Exception as e:
                    msg = f"Erro ao salvar config.yaml: {e}"
                    self._append_log(f"❌ {msg}")
                    QMessageBox.critical(self, 'Erro', msg)
                    return

                # Verificar se o arquivo foi salvo corretamente (re-leitura)
                try:
                    with open(config_path, 'r', encoding='utf-8') as f:
                        verify_data = yaml.safe_load(f) or {}
                    verify_ct = verify_data.get('confidence_thresholds', {})

                    # Conferir se ao menos um valor bate
                    sample_cls = classes[0]
                    if verify_ct.get(sample_cls) != new_thresholds.get(sample_cls):
                        raise ValueError(
                            f"Verificação falhou: {sample_cls} threshold "
                            f"esperado={new_thresholds[sample_cls]}, "
                            f"lido={verify_ct.get(sample_cls)}"
                        )
                    self._append_log(
                        f"✅ Thresholds salvos e verificados em {config_path}"
                    )
                except Exception as e:
                    self._append_log(
                        f"⚠️ Aviso na verificação: {e}"
                    )
                self._append_log("=" * 50)

                # Reiniciar Worker para aplicar novos thresholds
                if worker_running:
                    self._append_log(
                        "🔄 Reiniciando pipeline com novos "
                        "thresholds..."
                    )
                    # stop_worker() salva os contadores automaticamente
                    self.stop_worker()
                    # Atraso para garantir thread encerrada e sinais limpos
                    QTimer.singleShot(800, self._restart_after_calibration)
                    QMessageBox.information(
                        self, 'Sucesso',
                        'Thresholds salvos!\n'
                        'O sistema está reiniciando com os novos valores...'
                    )
                else:
                    QMessageBox.information(
                        self, 'Sucesso',
                        f'Configurações salvas em {config_path}!\n'
                        'Serão aplicadas ao iniciar Tempo Real.'
                    )
            else:
                self._append_log("ℹ️ Calibração cancelada pelo usuário")

        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            self._append_log(
                f"❌ Erro na calibração: {e}\n{tb}"
            )
            QMessageBox.critical(
                self, 'Erro',
                f'Erro ao abrir configuração:\n{e}'
            )


def _validate_runtime_deps() -> None:
    """Valida módulos críticos no startup. Loga avisos em vez de falhar."""
    import logging
    log = logging.getLogger("startup")
    _optional_modules = [
        ("openpyxl", "Exportação Excel desabilitada"),
        ("openpyxl.chart", "Gráficos Excel desabilitados"),
        ("et_xmlfile", "Dependência openpyxl ausente"),
    ]
    for mod_name, impact in _optional_modules:
        try:
            __import__(mod_name)
        except ImportError:
            log.warning(
                "[STARTUP] Módulo '%s' não encontrado — %s. "
                "Rebuild com: .venv\\Scripts\\python.exe -m PyInstaller qt_gui.spec",
                mod_name, impact,
            )


def main():
    # Obrigatório para PyInstaller no Windows (torch/ultralytics usam multiprocessing)
    from multiprocessing import freeze_support
    freeze_support()

    _validate_runtime_deps()

    try:
        app = QApplication(sys.argv)
        
        # Criar e mostrar janela principal
        w = MainWindow()
        w.show()
        
        # Garantir que a janela apareça em primeiro plano (importante para .exe)
        w.raise_()
        w.activateWindow()
        
        sys.exit(app.exec())
        
    except Exception as e:
        # Capturar e mostrar erros críticos de inicialização
        app = QApplication.instance() or QApplication(sys.argv)
        QMessageBox.critical(
            None,
            'Erro Fatal',
            f'Erro ao inicializar aplicação:\n\n{type(e).__name__}: {e}\n\nVerifique os logs.'
        )
        sys.exit(1)


if __name__ == '__main__':
    main()
