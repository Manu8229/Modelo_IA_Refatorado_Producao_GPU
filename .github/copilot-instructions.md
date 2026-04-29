# AI Coding Instructions - YOLO Industrial Inspection System

**Last updated:** 2026-03-13

## Project Architecture

This is a **dual-image industrial defect detection system** using YOLOv8 with PLC Siemens S7 integration. The core concept:
- **GRADIENT images**: Processed images where defects are enhanced (actual detection input)
- **NORMAL images**: Original part photos (visualization only, optional)

### Core Components

| File | Responsibility |
|------|---------------|
| `detector_yolo.py` | Heart of the system (`YOLOInspector` class, `avaliar_par()` function) |
| `pipeline.py` | Orchestration layer (`InspectionPipeline`, `load_pipeline()`) |
| `qt_gui.py` | Main PyQt6 GUI (MainWindow, Worker thread, start_sim/start_rt) |
| `config.yaml` | Central configuration (thresholds, model paths, preprocessing) |
| `config_loader.py` | Configuration management with validation |
| `utils.py` | Centralized utilities (PyInstaller path resolution, image matching) |
| `plc_communicator.py` | PLC Siemens S7 communication (Snap7, HeartbeatManager, 7-step handshake) |
| `plc_logger.py` | Structured PLC logging |
| `inspection_db.py` | SQLite persistence for dashboard |
| `dashboard_widget.py` | Production dashboard with charts (pure PyQt6) |
| `daily_exporter.py` | Excel shift reports (openpyxl, 3 shifts) |
| `network_file_watcher.py` | Network folder polling for new images |
| `train_yolo.py` | YOLOv8 training script (AdamW, patience=20) |

### Data Flow Pattern

```
Keyence Camera → Network Folders (STD/TST)
    ↓
GRADIENT + NORMAL → rembg (u2netp) Background Removal → YOLOv8n (imgsz=1280)
    ↓
Per-class Threshold Filtering → Min Area → NMS → Best-per-class
    ↓
Decision (OK/REJECT) → PLC DB7000 (BIT5/BIT6 atomic write)
    ↓
SQLite + Dashboard + Excel Report
```

Key insight: Detection runs ONLY on GRADIENT images; NORMAL is optional for visualization only.

## Current Production Model

| Setting | Value |
|---------|-------|
| Model path | `models\modelo_1280_poro\weights\best.pt` |
| img_size | **1280** (critical for poro detection) |
| device | `cuda` (Quadro P2200) |
| infer_conf | `0.01` (pre-filter, per-class thresholds applied after) |
| infer_iou | `0.1` |

## 3-Class System (Current)

```yaml
0: poro           # Porosidade na superfície (conf≥0.001, area≥0.1)
1: risco_profundo # Riscos profundos (conf≥0.3, area≥30) — includes merged risco_superficial
2: amassado       # Deformações (conf≥0.6, area≥50)
```

**Poro challenge:** 92% of poro annotations are ~12×12px in original 2432×2040 images. At imgsz=1280 they become ~6×6px (borderline). SAHI planned as future improvement.

### Background Removal Modes (preprocessing.segmentation_mode)
- **`rembg`**: Deep learning segmentation via u2netp (robust to lighting, current default). Session cached globally (thread-safe).
- **`roi_manual`**: Fixed rectangular ROI from `data/roi_manual.json` (fast, production alternative)
- **`disabled`**: Analyze entire image without filtering

## Critical Developer Workflows

### Running the System
```bash
python qt_gui.py           # GUI mode (primary)
python main.py img_n img_g # CLI mode
EXECUTAR_SISTEMA.bat       # Bundled executable
```

### Model Training
```bash
python train_yolo.py --data dataset/data.yaml --epochs 100 --imgsz 1280 --batch 2 --name my_model
```
**Important:** Always use `--imgsz 1280` — at 640, poro annotations become ~3×3px (undetectable).

### Threshold Calibration
```bash
python tools\calibrate_decision.py --images dataset\train\images --labels dataset\train\labels --min-precision 0.99 --write
```

### PyInstaller Build
```bash
pyinstaller qt_gui.spec
# Then copy model to: dist\InspecaoVisual\_internal\models\<model_name>\weights\best.pt
```

## Critical Class Patterns

### YOLOConfig Dataclass
```python
YOLOConfig(
    model_path=path,
    class_names=list,      # Index→name mapping [poro, risco_profundo, amassado]
    defect_classes=list,    # Subset considered defects (all 3 are defects)
    conf_thresholds=dict,   # Per-class minimums {poro: 0.001, risco_profundo: 0.3, amassado: 0.6}
    min_areas=dict,         # Per-class area filters {poro: 0.1, risco_profundo: 30, amassado: 50}
    device="cuda"/"cpu",
    img_size=1280,          # Must match training! (1280 for poro detection)
    infer_conf=0.01,        # YOLO pre-filter (low to catch small poros)
    allow_multiple_detections_per_class=True  # From bbox_display config
)
```

### Detection Processing Pipeline
1. YOLO inference at low confidence (0.01) with `agnostic_nms=True`
2. ROI rect filtering (90% overlap tolerance)
3. ROI mask filtering (50% coverage threshold)
4. Per-class confidence threshold filtering
5. Minimum area filtering
6. NMS overlap removal (IoU=0.3)
7. Best-per-class OR multiple detections (configurable)
8. Background/ROI masking (rembg or roi_manual)
9. Score: `max(conf × log1p(area/1000))`
10. Final decision: APPROVED (no defects) or REJECTED

### PLC Communication Protocol (7-step handshake)
1. Verify BIT 4 = TRUE (sistema_habilitado / heartbeat alive)
2. Inspection already processed
3. Send result: APPROVED (BIT5=T, BIT6=F) OR REJECTED (BIT5=F, BIT6=T) — atomic write
4. Wait PLC ACK: DBX2.0 (plc_pronto) = TRUE (polling 50ms)
5. Clear result bits: BIT5=F, BIT6=F (atomic)
6. Wait PLC confirmation: DBX2.0 = FALSE (polling 50ms)
7. Complete — return TRUE

### HeartbeatManager
- Toggles BIT 4 every 1 second (TRUE→FALSE→TRUE...)
- States: STOPPED → RUNNING → WARNING → TIMEOUT → RECOVERING
- pause()/resume() for safe handshake (prevents race condition with result write)
- Shared `_plc_write_lock` serializes heartbeat vs result writes

### Atomic Write with Validation (Option 5+4)
- Reads byte 0, modifies BIT5+BIT6, writes byte 0 only (never touches byte 2 = PLC-controlled)
- Read-back validation after 10ms delay
- Auto-retry up to 3 times with 50ms delay

### Simulation vs Real-Time Modes
- **start_sim()**: Stops PLC timers, disconnects PLC (no signals in simulation), unchecks plc_auto_send, processes local images
- **start_rt()**: FASE 1 (connect + heartbeat) → FASE 2 (poll BIT 1.0 from PLC) → launch worker with network folders
- **_auto_initialize()**: On startup with auto_connect_startup=true: connect PLC + heartbeat, poll BIT 1.0

### PLC Bit Mapping (DB7000)
| Bit | Address | Name | Direction |
|-----|---------|------|-----------|
| 4 | DBX0.4 | sistema_habilitado | Python → PLC |
| 5 | DBX0.5 | peca_aprovada | Python → PLC |
| 6 | DBX0.6 | peca_rejeitada | Python → PLC |
| 16 | DBX2.0 | plc_pronto | PLC → Python |
| 17 | DBX2.1 | plc_start | PLC → Python |

### PyInstaller Path Resolution
- `utils.resolve_resource_path()` for bundled resources (uses `sys._MEIPASS`)
- `utils.resolve_data_path()` for user data (uses executable parent, not `_MEIPASS`)

### Image Pairing
- `utils.prefix_before_cam_token(filename)` extracts prefix before `&Cam2Img.` token
- `utils.build_normal_index(normal_dir)` indexes normals by prefix for fast matching
- Supports `enable_gradient_only: true` for gradient-only processing

## Dashboard & Reports
- **Dashboard**: SQLite-backed, cards (total/OK/REJ/rate), trend chart (14 days), history table, defect bars, alert panel
- **Excel Export**: Auto-generated per shift via `daily_exporter.py`
  - 3 shifts: Turno 1 (07:15–16:15), Turno 2 (16:15–00:50), Turno 3 (00:50–07:15)
  - 3 sheets: Resumo (KPIs), Registros (color-coded), Por Hora (bar chart)
  - Output: `%USERPROFILE%\Desktop\dashboard\YYYY-MM-DD_TurnoN.xlsx`

## Config.yaml Caveat
VS Code buffer can diverge from disk. For reliable config edits, use PowerShell:
```powershell
(Get-Content config.yaml) -replace 'old_value', 'new_value' | Set-Content config.yaml
```

## Performance Tuning
- False positives: Increase confidence thresholds via GUI calibration dialog
- False negatives: Decrease thresholds, check min_areas settings
- Poro detection: Use `img_size: 1280` (mandatory), consider SAHI for future improvement
- Speed: `img_size: 640` faster but loses poro detection capability
- rembg session is cached globally (thread-safe) to avoid ONNX reload per frame
- GPU warmup: dummy image processed on startup to initialize CUDA/ONNX
