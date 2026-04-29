r"""Training tab widget for YOLO model training with real-time log monitoring."""

from __future__ import annotations

import io
import logging
import sys
import threading
from pathlib import Path
from typing import Optional

import yaml

from PyQt6.QtCore import Qt, QObject, QThread, pyqtSignal, QTimer
from PyQt6.QtGui import QFont, QTextCursor
from PyQt6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from utils import resolve_resource_path, resolve_data_path


# ── Logging handler para capturar saída do Ultralytics ────────────────
class _SignalLogHandler(logging.Handler):
    """Encaminha registros do logger para o painel de logs via sinal Qt.

    Substitui a redireção global de stdout/stderr (que era invasiva e podia
    quebrar saída de outras partes do app, como Qt e debugadores).
    """

    def __init__(self, signal: pyqtSignal):
        super().__init__()
        self._signal = signal

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record).rstrip()
            if msg:
                self._signal.emit(msg)
        except Exception:
            # Nunca propagar exceção do handler para o logger (evita loops)
            pass


class _TrainingStopRequested(Exception):
    """Levantada pelo callback de épocas para cancelar o treinamento limpo."""


# ── Training worker (runs in QThread) ─────────────────────────────────
class TrainingWorker(QObject):
    log = pyqtSignal(str)
    progress = pyqtSignal(int, int)  # (current_epoch, total_epochs)
    finished = pyqtSignal(bool, str)  # (success, message)

    def __init__(
        self,
        data_yaml: str,
        model_name: str,
        epochs: int,
        batch_size: int,
        imgsz: int,
        run_name: str,
        project_dir: str,
        device: str,
    ):
        super().__init__()
        self.data_yaml = data_yaml
        self.model_name = model_name
        self.epochs = epochs
        self.batch_size = batch_size
        self.imgsz = imgsz
        self.run_name = run_name
        self.project_dir = project_dir
        self.device = device
        self._stop = threading.Event()

    def stop(self):
        self._stop.set()

    def run(self):
        # Anexa um handler ao logger do ultralytics para capturar a saída
        # (substitui a redireção global de stdout/stderr).
        ultra_logger = logging.getLogger("ultralytics")
        previous_level = ultra_logger.level
        handler = _SignalLogHandler(self.log)
        handler.setLevel(logging.INFO)
        handler.setFormatter(logging.Formatter("%(message)s"))
        ultra_logger.addHandler(handler)
        if previous_level == logging.NOTSET or previous_level > logging.INFO:
            ultra_logger.setLevel(logging.INFO)

        try:
            import torch
            from ultralytics import YOLO

            device = self.device
            if device == "cuda" and not torch.cuda.is_available():
                device = "cpu"
                self.log.emit("⚠️ CUDA indisponível — usando CPU.")

            self.log.emit(f"🔧 Dispositivo: {device}")
            self.log.emit(f"🚀 Iniciando treinamento YOLO:")
            self.log.emit(f"   Modelo base : {self.model_name}")
            self.log.emit(f"   Dataset     : {self.data_yaml}")
            self.log.emit(f"   Épocas      : {self.epochs}")
            self.log.emit(f"   Batch       : {self.batch_size}")
            self.log.emit(f"   imgsz       : {self.imgsz}")
            self.log.emit(f"   Saída       : {self.project_dir}/{self.run_name}")

            if not Path(self.data_yaml).exists():
                self.finished.emit(False, f"Dataset não encontrado: {self.data_yaml}")
                return

            model = YOLO(self.model_name)

            # Callback para cancelamento cooperativo: ao final de cada época
            # verifica o evento _stop e, se setado, levanta exceção para
            # interromper o treinamento de forma limpa (libera GPU, salva ckpt).
            def _on_epoch_end(trainer):  # noqa: ANN001 - assinatura ditada pelo Ultralytics
                if self._stop.is_set():
                    self.log.emit("🛑 Stop solicitado — interrompendo após esta época…")
                    raise _TrainingStopRequested()

            try:
                model.add_callback("on_train_epoch_end", _on_epoch_end)
            except Exception as exc:
                # Versões antigas do Ultralytics podem não suportar add_callback.
                # Não é fatal — apenas logamos.
                self.log.emit(f"⚠️ add_callback indisponível: {exc}")

            try:
                results = model.train(
                    data=self.data_yaml,
                    epochs=self.epochs,
                    imgsz=self.imgsz,
                    batch=self.batch_size,
                    device=device,
                    project=self.project_dir,
                    name=self.run_name,
                    patience=20,
                    save=True,
                    save_period=10,
                    cache=False,
                    workers=1,
                    optimizer="AdamW",
                    lr0=0.001,
                    lrf=0.01,
                    momentum=0.937,
                    weight_decay=0.0005,
                    warmup_epochs=3,
                    warmup_momentum=0.8,
                    warmup_bias_lr=0.1,
                    box=7.5,
                    cls=0.5,
                    dfl=1.5,
                    hsv_h=0.015,
                    hsv_s=0.7,
                    hsv_v=0.4,
                    degrees=0.0,
                    translate=0.1,
                    scale=0.5,
                    shear=0.0,
                    perspective=0.0,
                    flipud=0.0,
                    fliplr=0.5,
                    mosaic=1.0,
                    mixup=0.0,
                    copy_paste=0.0,
                    plots=True,
                    verbose=True,
                    val=True,
                )
            except _TrainingStopRequested:
                self.finished.emit(False, "Treinamento cancelado pelo usuário.")
                return

            if self._stop.is_set():
                self.finished.emit(False, "Treinamento cancelado pelo usuário.")
                return

            best_pt = Path(results.save_dir) / "weights" / "best.pt"
            msg = f"✅ Treinamento concluído!\nModelo salvo em: {best_pt}"
            self.finished.emit(True, msg)

        except Exception as exc:
            self.finished.emit(False, f"❌ Erro: {exc}")
        finally:
            # Sempre remover o handler para evitar referências penduradas
            try:
                ultra_logger.removeHandler(handler)
            except Exception:
                pass


# ── Main widget ───────────────────────────────────────────────────────
class TrainingWidget(QWidget):
    """Third tab — YOLO model training interface."""

    def __init__(self, dark_mode: bool = True, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._dark_mode = dark_mode
        self._thread: Optional[QThread] = None
        self._worker: Optional[TrainingWorker] = None
        self._build_ui()

    # ── UI construction ───────────────────────────────────────────────

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(12)

        # Top row: dataset + output side-by-side
        top_row = QHBoxLayout()
        top_row.setSpacing(12)
        top_row.addWidget(self._build_dataset_group(), 1)
        top_row.addWidget(self._build_output_group(), 1)
        root.addLayout(top_row)

        # Middle row: hyperparameters + controls
        mid_row = QHBoxLayout()
        mid_row.setSpacing(12)
        mid_row.addWidget(self._build_params_group(), 1)
        mid_row.addWidget(self._build_controls_group())
        root.addLayout(mid_row)

        # Bottom: log + progress
        root.addWidget(self._build_log_group(), 1)

    # ── Dataset group ─────────────────────────────────────────────────

    def _build_dataset_group(self) -> QGroupBox:
        grp = QGroupBox("📂 Dataset")
        lay = QVBoxLayout(grp)
        lay.setSpacing(6)

        self.data_yaml_field, row1 = self._make_path_row(
            "data.yaml:", "dataset/data.yaml", pick_type="file"
        )
        lay.addWidget(row1)

        # Info label
        self._dataset_info = QLabel("Selecione data.yaml para verificar o dataset.")
        self._dataset_info.setWordWrap(True)
        self._dataset_info.setStyleSheet("color: #8B949E; font-size: 11px;")
        lay.addWidget(self._dataset_info)

        return grp

    # ── Output group ──────────────────────────────────────────────────

    def _build_output_group(self) -> QGroupBox:
        grp = QGroupBox("📁 Saída do Modelo")
        lay = QVBoxLayout(grp)
        lay.setSpacing(6)

        self.project_dir_field, row1 = self._make_path_row(
            "Pasta projeto:", "models", pick_type="dir"
        )
        lay.addWidget(row1)

        lbl_name = QLabel("Nome do experimento:")
        lbl_name.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        self.run_name_field = QLineEdit("yolo_defeitos_3c")
        name_row = QWidget()
        name_lay = QHBoxLayout(name_row)
        name_lay.setContentsMargins(0, 0, 0, 0)
        name_lay.addWidget(lbl_name)
        name_lay.addWidget(self.run_name_field, 1)
        lay.addWidget(name_row)

        return grp

    # ── Hyperparameters group ─────────────────────────────────────────

    def _build_params_group(self) -> QGroupBox:
        grp = QGroupBox("⚙ Hiperparâmetros")
        lay = QVBoxLayout(grp)
        lay.setSpacing(6)

        # Model base
        row_model = QHBoxLayout()
        row_model.addWidget(self._bold_label("Modelo base:"))
        self.model_combo = QComboBox()
        self.model_combo.addItems(["yolov8n.pt", "yolov8s.pt", "yolov8m.pt", "yolo11n.pt"])
        self.model_combo.setCurrentText("yolov8n.pt")
        row_model.addWidget(self.model_combo, 1)
        lay.addLayout(row_model)

        # Epochs
        row_epochs = QHBoxLayout()
        row_epochs.addWidget(self._bold_label("Épocas:"))
        self.epochs_spin = QSpinBox()
        self.epochs_spin.setRange(1, 1000)
        self.epochs_spin.setValue(100)
        row_epochs.addWidget(self.epochs_spin, 1)
        lay.addLayout(row_epochs)

        # Batch size
        row_batch = QHBoxLayout()
        row_batch.addWidget(self._bold_label("Batch size:"))
        self.batch_spin = QSpinBox()
        self.batch_spin.setRange(1, 64)
        self.batch_spin.setValue(2)
        row_batch.addWidget(self.batch_spin, 1)
        lay.addLayout(row_batch)

        # Image size
        row_imgsz = QHBoxLayout()
        row_imgsz.addWidget(self._bold_label("imgsz:"))
        self.imgsz_combo = QComboBox()
        self.imgsz_combo.addItems(["640", "1280"])
        self.imgsz_combo.setCurrentText("1280")
        row_imgsz.addWidget(self.imgsz_combo, 1)
        lay.addLayout(row_imgsz)

        # Device
        row_device = QHBoxLayout()
        row_device.addWidget(self._bold_label("Device:"))
        self.device_combo = QComboBox()
        self.device_combo.addItems(["cuda", "cpu"])
        self.device_combo.setCurrentText("cuda")
        row_device.addWidget(self.device_combo, 1)
        lay.addLayout(row_device)

        # Patience
        row_patience = QHBoxLayout()
        row_patience.addWidget(self._bold_label("Early stop (patience):"))
        self.patience_spin = QSpinBox()
        self.patience_spin.setRange(1, 200)
        self.patience_spin.setValue(20)
        row_patience.addWidget(self.patience_spin, 1)
        lay.addLayout(row_patience)

        return grp

    # ── Controls group ────────────────────────────────────────────────

    def _build_controls_group(self) -> QGroupBox:
        grp = QGroupBox("▶ Controles")
        lay = QVBoxLayout(grp)
        lay.setSpacing(10)

        self.btn_start = QPushButton("🚀 Iniciar Treinamento")
        self.btn_start.setMinimumHeight(44)
        self.btn_start.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        self.btn_start.setStyleSheet(
            "QPushButton { background-color: #238636; color: white; border-radius: 8px; }"
            "QPushButton:hover { background-color: #2EA043; }"
            "QPushButton:disabled { background-color: #21262D; color: #484F58; }"
        )
        self.btn_start.clicked.connect(self._start_training)
        lay.addWidget(self.btn_start)

        self.btn_stop = QPushButton("⏹ Parar Treinamento")
        self.btn_stop.setMinimumHeight(38)
        self.btn_stop.setEnabled(False)
        self.btn_stop.setStyleSheet(
            "QPushButton { background-color: #DA3633; color: white; border-radius: 8px; }"
            "QPushButton:hover { background-color: #F85149; }"
            "QPushButton:disabled { background-color: #21262D; color: #484F58; }"
        )
        self.btn_stop.clicked.connect(self._stop_training)
        lay.addWidget(self.btn_stop)

        lay.addStretch()

        # Status label
        self.status_label = QLabel("Pronto para treinar.")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.setStyleSheet("color: #8B949E; font-size: 12px;")
        lay.addWidget(self.status_label)

        return grp

    # ── Log + Progress group ──────────────────────────────────────────

    def _build_log_group(self) -> QGroupBox:
        grp = QGroupBox("📋 Log de Treinamento")
        lay = QVBoxLayout(grp)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("Aguardando...")
        lay.addWidget(self.progress_bar)

        self.log_area = QTextEdit()
        self.log_area.setReadOnly(True)
        self.log_area.setFont(QFont("Consolas", 9))
        self.log_area.setStyleSheet(
            "QTextEdit { background-color: #0D1117; color: #C9D1D9; "
            "border: 1px solid #30363D; border-radius: 6px; }"
        )
        lay.addWidget(self.log_area, 1)

        return grp

    # ── Helpers ────────────────────────────────────────────────────────

    @staticmethod
    def _bold_label(text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setMinimumWidth(140)
        lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        return lbl

    def _make_path_row(self, label_text: str, default: str, pick_type: str = "dir"):
        """Create a row with label, text field, and browse button."""
        row = QWidget()
        row_lay = QHBoxLayout(row)
        row_lay.setContentsMargins(0, 0, 0, 0)
        row_lay.setSpacing(4)

        lbl = QLabel(label_text)
        lbl.setMinimumWidth(140)
        lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))

        field = QLineEdit(default)

        btn = QPushButton("📁")
        btn.setMaximumWidth(40)
        if pick_type == "dir":
            btn.clicked.connect(lambda _=False, f=field: self._pick_dir(f))
        else:
            btn.clicked.connect(lambda _=False, f=field: self._pick_file(f))

        row_lay.addWidget(lbl)
        row_lay.addWidget(field, 1)
        row_lay.addWidget(btn)
        return field, row

    def _pick_dir(self, field: QLineEdit):
        path = QFileDialog.getExistingDirectory(self, "Selecionar pasta", field.text())
        if path:
            field.setText(path)

    def _pick_file(self, field: QLineEdit):
        path, _ = QFileDialog.getOpenFileName(
            self, "Selecionar arquivo", field.text(),
            "YAML (*.yaml *.yml);;Todos (*.*)"
        )
        if path:
            field.setText(path)
            self._validate_dataset(path)

    def _validate_dataset(self, yaml_path: str):
        """Quick check of the selected data.yaml."""
        try:
            p = Path(yaml_path)
            if not p.exists():
                self._dataset_info.setText("⚠️ Arquivo não encontrado.")
                return
            with open(p, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            nc = data.get("nc", "?")
            names = data.get("names", [])
            train_path = (p.parent / data.get("train", "train/images"))
            val_path = (p.parent / data.get("val", "val/images"))
            train_count = len(list(train_path.glob("*"))) if train_path.exists() else 0
            val_count = len(list(val_path.glob("*"))) if val_path.exists() else 0
            self._dataset_info.setText(
                f"✅ {nc} classes: {names}\n"
                f"   Train: {train_count} imgs | Val: {val_count} imgs"
            )
        except Exception as e:
            self._dataset_info.setText(f"⚠️ Erro ao ler: {e}")

    # ── Training actions ──────────────────────────────────────────────

    def _start_training(self):
        if self._thread is not None:
            QMessageBox.warning(self, "Atenção", "Treinamento já em execução.")
            return

        data_yaml = self.data_yaml_field.text().strip()
        if not data_yaml:
            QMessageBox.warning(self, "Atenção", "Selecione o data.yaml do dataset.")
            return

        self.log_area.clear()
        self.progress_bar.setValue(0)
        self.progress_bar.setFormat("Iniciando treinamento...")

        self._thread = QThread()
        self._worker = TrainingWorker(
            data_yaml=data_yaml,
            model_name=self.model_combo.currentText(),
            epochs=self.epochs_spin.value(),
            batch_size=self.batch_spin.value(),
            imgsz=int(self.imgsz_combo.currentText()),
            run_name=self.run_name_field.text().strip() or "yolo_defeitos_3c",
            project_dir=self.project_dir_field.text().strip() or "models",
            device=self.device_combo.currentText(),
        )
        self._worker.moveToThread(self._thread)

        self._thread.started.connect(self._worker.run)
        self._worker.log.connect(self._on_log)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished.connect(self._on_finished)

        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.status_label.setText("⏳ Treinamento em andamento...")
        self.status_label.setStyleSheet("color: #D29922; font-size: 12px;")

        self._thread.start()

    def _stop_training(self):
        if self._worker is not None:
            self._worker.stop()
            self._on_log("⏸️ Solicitação de parada enviada...")

    def _on_log(self, text: str):
        self.log_area.append(text)
        # Auto-scroll to bottom
        cursor = self.log_area.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.log_area.setTextCursor(cursor)

        # Try to parse epoch progress from YOLO output
        # Typical format: "      3/100 ..."
        self._parse_epoch_from_line(text)

    def _parse_epoch_from_line(self, line: str):
        """Best-effort parsing of epoch progress from ultralytics output."""
        stripped = line.strip()
        # Pattern: "     12/100  ..." at start of line
        parts = stripped.split()
        if parts:
            token = parts[0]
            if "/" in token:
                try:
                    current_s, total_s = token.split("/")
                    current = int(current_s)
                    total = int(total_s)
                    if 0 < total <= 2000 and 0 < current <= total:
                        pct = int(current / total * 100)
                        self.progress_bar.setValue(pct)
                        self.progress_bar.setFormat(
                            f"Época {current}/{total} ({pct}%)"
                        )
                except (ValueError, ZeroDivisionError):
                    pass

    def _on_progress(self, current: int, total: int):
        if total > 0:
            pct = int(current / total * 100)
            self.progress_bar.setValue(pct)
            self.progress_bar.setFormat(f"Época {current}/{total} ({pct}%)")

    def _on_finished(self, success: bool, message: str):
        self._on_log(message)
        self.progress_bar.setValue(100 if success else 0)
        self.progress_bar.setFormat("Concluído!" if success else "Falhou")

        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)

        if success:
            self.status_label.setText("✅ Treinamento concluído com sucesso!")
            self.status_label.setStyleSheet("color: #7EE787; font-size: 12px;")
        else:
            self.status_label.setText("❌ Treinamento falhou — verifique o log.")
            self.status_label.setStyleSheet("color: #FF7B72; font-size: 12px;")

        self._cleanup_thread()

    def _cleanup_thread(self):
        if self._worker is not None:
            try:
                self._worker.log.disconnect(self._on_log)
            except (TypeError, RuntimeError):
                pass
            try:
                self._worker.progress.disconnect(self._on_progress)
            except (TypeError, RuntimeError):
                pass
            try:
                self._worker.finished.disconnect(self._on_finished)
            except (TypeError, RuntimeError):
                pass
        if self._thread is not None:
            self._thread.quit()
            if not self._thread.wait(5000):
                self._thread.terminate()
                self._thread.wait()
        self._worker = None
        self._thread = None

    # ── Theme support ─────────────────────────────────────────────────

    def set_dark_mode(self, dark: bool):
        self._dark_mode = dark
