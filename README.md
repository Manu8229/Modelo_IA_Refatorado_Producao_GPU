# Sistema de Inspeção Visual com YOLO

Sistema de detecção de defeitos em peças industriais usando YOLOv8 (Ultralytics), com interface gráfica PyQt6, integração com PLC Siemens S7 e exportação de relatórios Excel.

**Última atualização:** 13/03/2026

## Visão Geral

O sistema analisa pares de imagens capturadas por câmera industrial Keyence:
- **GRADIENT**: Imagem processada com GradientY (usada para detecção de defeitos pelo YOLO)
- **NORMAL**: Imagem original da peça (usada apenas para visualização, opcional)

### Fluxo de Dados Completo

```
Câmera Keyence → Pastas de Rede (STD/TST)
    ↓
GRADIENT + NORMAL → Remoção de Fundo (rembg/u2netp) → YOLO YOLOv8n (imgsz=1280)
    ↓
Filtragem por Classe (confiança + área mínima) → NMS → Decisão (OK/REJEITADO)
    ↓
PLC Siemens S7 (DB7000) ← Heartbeat BIT4 + Resultado BIT5/BIT6
    ↓
Dashboard + SQLite + Excel (por turno)
```

### Modelo Atual em Produção

| Configuração | Valor |
|-------------|-------|
| Modelo | `models\modelo_1280_poro\weights\best.pt` |
| Base | YOLOv8n (Ultralytics 8.3.x) |
| Resolução de inferência | **1280×1280** |
| Device | `auto` (CUDA quando disponível; CPU como fallback) |
| Pré-filtro YOLO | `infer_conf: 0.01` |

## Instalação

### 1. Criar ambiente virtual

```bash
python -m venv .venv
.venv\Scripts\activate   # Windows
```

### 2. Instalar dependências

O projeto tem dois perfis de instalação:

**CPU/local**

```powershell
.\tools\install_cpu.ps1
```

ou:

```bash
pip install -r requirements-cpu.txt
```

**CUDA/produção**

```powershell
.\tools\install_cuda.ps1 -Cuda cu128
```

Também é possível usar `cu126` ou `cu118`, conforme driver NVIDIA/CUDA disponível na máquina. O `INSTALAR_CPU.bat` e o `INSTALAR_CUDA.bat` são atalhos para esses scripts; no `.bat` CUDA, passe a versão como primeiro argumento quando precisar, por exemplo `INSTALAR_CUDA.bat cu118`.

Para CUDA, o script instala primeiro `torch`, `torchvision` e `torchaudio` pelo índice oficial da PyTorch e depois instala o restante via `requirements-cuda.txt`.

**Dependências principais:** ultralytics, PyQt6, opencv-python, torch/torchvision, rembg[cpu] ou rembg[gpu], python-snap7, openpyxl

Verifique o runtime com:

```bash
python tools/check_runtime.py
```

Na máquina dedicada com GPU, valide o ambiente completo de produção antes de gerar o executável:

```powershell
.\.venv\Scripts\python.exe tools\check_runtime.py --require-cuda --require-onnx-cuda --require-openpyxl --require-snap7 --config config.yaml.producao
```

ou execute:

```bat
VERIFICAR_GPU.bat
```

Esse check precisa mostrar `torch cuda available: True`, `CUDAExecutionProvider` em `onnxruntime providers` e `pipeline device: cuda`. Se qualquer item falhar, a máquina ainda não está pronta para produção em GPU.

Para gerar o executável:

```powershell
.\.venv\Scripts\python.exe -m PyInstaller qt_gui.spec
```

O `qt_gui.spec` inclui explicitamente `openpyxl`, `et_xmlfile`, `snap7`, `rembg`, `onnxruntime`, assets, estilos, config e modelos.

### 3. Configurar modelo YOLO

Veja instruções em `models/README.md`. O modelo treinado deve estar em `models/`.

## Configuração

Todas as configurações estão em `config.yaml`:

| Seção | Descrição |
|-------|-----------|
| `model` | Caminho do modelo, device (`auto`/`cuda`/`cpu`), `img_size` (1280), `infer_conf` |
| `classes` | Nomes e classes de defeitos (3 classes) |
| `confidence_thresholds` | Limiar de confiança por classe |
| `min_areas` | Área mínima de detecção por classe (pixels²) |
| `preprocessing` | Modo de segmentação (`rembg`/`roi_manual`/`disabled`) |
| `anti_false_positive` | Filtros adicionais (area_ratio, max_detections) |
| `bbox_display` | `allow_multiple_detections_per_class` |
| `siemens_plc` | PLC Siemens S7 (IP, bits, heartbeat, pastas de rede) |
| `visualization` | Cores de bounding box, espessura, salvamento |
| `paths` | Diretórios de imagens, logs, saída |

### Classes de Defeitos (3-Class System)

| ID | Classe | Confiança Mínima | Área Mínima | Descrição |
|----|--------|-----------------|-------------|-----------|
| 0 | `poro` | 0.001 | 0.1 px² | Porosidade na superfície |
| 1 | `risco_profundo` | 0.3 | 30.0 px² | Riscos profundos (inclui risco_superficial) |
| 2 | `amassado` | 0.6 | 50.0 px² | Deformações |

### Pipeline de Detecção (detector_yolo.py)

1. Inferência YOLO com `infer_conf=0.01` (pré-filtro baixo para capturar poros pequenos)
2. Filtragem de confiança por classe (thresholds acima)
3. Filtragem de área mínima por classe
4. Remoção de overlapping (NMS custom, IoU=0.3)
5. Best-per-class OU múltiplas detecções (configurável via `allow_multiple_detections_per_class`)
6. Máscara de background/ROI (rembg ou roi_manual)
7. Score final: `max(conf × log1p(area/1000))`
8. Decisão: APROVADO (sem defeitos) ou REJEITADO

### Segmentação de Fundo

| Modo | Descrição | Uso |
|------|-----------|-----|
| `rembg` | Segmentação deep learning (u2netp) — sessão ONNX cacheada thread-safe | **Padrão (produção)** |
| `roi_manual` | ROI retangular fixo definido em `data/roi_manual.json` | Alternativa rápida |
| `disabled` | Analisa imagem inteira sem filtrar background | Debugging |

## Uso

### Interface Gráfica (modo principal)

```bash
python qt_gui.py
```

A interface inclui:
- **Modo Simulação**: Processa imagens locais (PLC é desconectado automaticamente)
- **Modo Tempo Real**: Monitora pastas de rede Keyence + comunicação PLC
- Conexão automática com **PLC Siemens S7** via Snap7 (protocolo FASE 1 + FASE 2)
- **Heartbeat** em BIT 4 (toggle a cada 1s para sinal de vida)
- **Dashboard** de produção com cards de resumo, gráficos de tendência e por hora
- **Calibração de thresholds** em tempo real (dialog na GUI)
- Exportação automática de **relatórios Excel** por turno (3 turnos)
- **Temas** dark/light (QSS customizado)
- **Contadores de produção** (aprovados/rejeitados) com reset por turno

### Modos de Operação

#### Simulação
- Processa imagens de um diretório local (gradient)
- **PLC é desconectado** automaticamente (nenhum sinal enviado)
- Timers PLC são parados (`_plc_start_timer`, `_plc_start_monitor_timer`)
- Delay configurável entre imagens
- Ideal para testes e validação do modelo

#### Tempo Real
- Monitora pastas de rede STD/TST (câmera Keyence) via `os.scandir` + ThreadPoolExecutor
- Pareamento gradient+normal por prefixo (token `&Cam2Img.`)
- Suporte a gradient-only (`enable_gradient_only: true`)
- Envia resultado ao PLC via protocolo de 7 passos (handshake)
- Heartbeat contínuo via thread dedicada

### Modo CLI

```bash
python main.py imagem_normal.png imagem_gradient.png
```

### Executável Windows

```bash
EXECUTAR_SISTEMA.bat
```

O executável é gerado com PyInstaller (`qt_gui.spec`) e inclui todos os recursos em `_internal/`.

## Comunicação PLC Siemens S7

### Protocolo de Handshake (7 passos)

| Passo | Ação | Bit |
|-------|------|-----|
| 1 | Verificar BIT 4 = TRUE (sistema habilitado/heartbeat ativo) | DBX0.4 |
| 2 | Inspeção processada (resultado pronto) | — |
| 3 | Enviar resultado: APROVADO (BIT5=T, BIT6=F) ou REJEITADO (BIT5=F, BIT6=T) | DBX0.5/0.6 |
| 4 | Aguardar ACK do PLC: DBX2.0 = TRUE | DBX2.0 |
| 5 | Limpar bits de resultado: BIT5=F, BIT6=F | DBX0.5/0.6 |
| 6 | Aguardar confirmação: DBX2.0 = FALSE | DBX2.0 |
| 7 | Completo — retorna TRUE | — |

### Heartbeat (HeartbeatManager)

- Toggle BIT 4 a cada 1 segundo (TRUE→FALSE→TRUE→...)
- Monitora se o bit está mudando (comunicação ativa) ou travado (falha)
- Estados: STOPPED → RUNNING → WARNING → TIMEOUT → RECOVERING
- Pause/Resume thread-safe durante handshake (evita race condition)
- Lock compartilhado (`_plc_write_lock`) serializa escritas heartbeat ↔ resultado

### Escrita Atômica com Validação (Opção 5+4)

- Escreve BIT5/BIT6 de forma atômica (lê byte 0, modifica, escreve byte 0)
- Validação: lê de volta após 10ms para confirmar escrita
- Retry automático: até 3 tentativas com delay de 50ms

### Mapeamento de Bits (DB7000)

| Bit | Endereço | Nome | Direção |
|-----|----------|------|---------|
| 4 | DBX0.4 | `sistema_habilitado` | Python → PLC |
| 5 | DBX0.5 | `peca_aprovada` | Python → PLC |
| 6 | DBX0.6 | `peca_rejeitada` | Python → PLC |
| 16 | DBX2.0 | `plc_pronto` | PLC → Python |
| 17 | DBX2.1 | `plc_start` | PLC → Python |

### Inicialização Automática (2 fases)

- **FASE 1**: Conectar ao PLC + iniciar heartbeat BIT 4
- **FASE 2**: Polling de BIT 1.0 (DBX2.1 = plc_start) a cada 500ms até PLC autorizar

## Dashboard de Produção

- **Cards de resumo**: Total inspecionadas, aprovadas, rejeitadas, taxa de aprovação
- **Gráfico de tendência**: Últimos 14 dias
- **Tabela de histórico**: Registros com timestamp, resultado, defeito, confiança
- **Gráfico de defeitos**: Barras por tipo de defeito
- **Painel de alertas**: Notificações de anomalias
- **Suporte a turnos**: Turno 1 (07:15–16:15), Turno 2 (16:15–00:50), Turno 3 (00:50–07:15)
- **Persistência**: SQLite via `inspection_db.py`

## Exportação de Relatórios Excel

Gerados automaticamente ao final de cada turno via `daily_exporter.py`:
- **Destino**: `%USERPROFILE%\Desktop\dashboard\YYYY-MM-DD_TurnoN.xlsx`
- **Planilha "Resumo"**: KPIs — total, OK, rejeitadas, taxa, defeito mais frequente
- **Planilha "Registros"**: Todos os registros com cores (verde=OK, vermelho=REJ)
- **Planilha "Por Hora"**: Contagem OK/REJ por hora com gráfico de barras

## Treinamento de Modelos

```bash
python train_yolo.py --data dataset/data.yaml --epochs 100 --imgsz 1280 --batch 2 --name meu_modelo
```

| Parâmetro | Padrão | Descrição |
|-----------|--------|-----------|
| `--data` | `dataset/data.yaml` | Caminho do dataset YOLO |
| `--model` | `yolov8n.pt` | Base model |
| `--epochs` | `100` | Épocas de treinamento |
| `--batch` | `4` | Tamanho do batch |
| `--imgsz` | `640` | Resolução (usar 1280 para poros) |
| `--name` | `yolo_defeitos_5c` | Nome do experimento |

**Otimizações**: AdamW, patience=20 (early stopping), save_period=10, workers=1

### Calibração de Thresholds

```bash
python tools\calibrate_decision.py --images dataset\train\images --labels dataset\train\labels --min-precision 0.99 --write
```

## Estrutura do Projeto

```
├── config.yaml                # Configurações centrais do sistema
├── config_loader.py           # Carregador de config com validação
├── detector_yolo.py           # Motor de detecção YOLO + rembg (YOLOInspector)
├── pipeline.py                # Orquestração (InspectionPipeline, load_pipeline)
├── qt_gui.py                  # Interface gráfica PyQt6 (MainWindow, Worker)
├── main.py                    # CLI entry point
├── utils.py                   # Utilitários (resolve_resource_path, build_normal_index)
├── plc_communicator.py        # PLC Siemens S7 (PLCCommunicator, HeartbeatManager)
├── plc_logger.py              # Logging estruturado do PLC
├── network_file_watcher.py    # Monitor de pastas de rede (polling)
├── inspection_db.py           # Persistência SQLite para dashboard
├── dashboard_widget.py        # Dashboard de produção com gráficos
├── daily_exporter.py          # Relatórios Excel por turno (openpyxl)
├── train_yolo.py              # Script de treinamento YOLOv8
├── requirements.txt           # Dependências Python
├── qt_gui.spec                # Configuração PyInstaller
├── EXECUTAR_SISTEMA.bat       # Iniciar executável
├── ATUALIZAR_EXECUTAVEL.bat   # Rebuild executável
├── styles/                    # Temas QSS (dark.qss, light.qss)
├── tools/                     # Ferramentas auxiliares (16 scripts)
│   ├── calibrate_decision.py  # Calibração de thresholds por classe
│   ├── definir_roi_manual.py  # Definição interativa de ROI
│   ├── evaluate_dataset.py    # Avaliação do modelo no dataset
│   ├── resize_poro_boxes.py   # Redimensionar boxes de poro
│   ├── run_folder.py          # Detecção em pasta inteira
│   └── ...                    # Visualização, monitoramento, sync
├── tests/                     # Scripts de diagnóstico PLC (22 scripts)
│   ├── test_handshake_7steps.py
│   ├── diag_plc_completo.py
│   ├── test_bit6_*.py
│   └── ...
├── models/                    # Modelos YOLO treinados
│   ├── modelo_1280_poro/      # ← Modelo atual (imgsz=1280)
│   ├── yolo_defeitos_balanced_poros/
│   └── ...
├── data/                      # Dados de operação
│   ├── roi_manual.json        # ROI médio (5 amostras)
│   ├── roi_products.json      # ROI por produto (4 produtos)
│   ├── images/                # Imagens gradient/normal
│   └── logs/                  # Logs de inspeção
└── dataset/                   # Dataset de treinamento (114 train, 24 val)
    ├── data.yaml
    ├── train/
    └── val/
```

## Plano de Manutenção

### Tarefas Diárias
- Verificar relatórios Excel gerados automaticamente em `Desktop\dashboard\`
- Monitorar taxa de aprovação no Dashboard (alerta se < 80% ou > 99%)
- Verificar logs de heartbeat no terminal (💓 indica sistema vivo)

### Tarefas Semanais
- Revisar imagens rejeitadas para falsos positivos (imagens salvas em `data/output/`)
- Verificar conexão PLC estável (sem TIMEOUT no heartbeat)
- Backup do banco SQLite (`data/logs/inspection.db`)

### Tarefas Mensais
- Avaliar métricas do modelo com `tools/evaluate_dataset.py` no dataset atualizado
- Coletar novas imagens de defeitos para enriquecer o dataset (especialmente poros)
- Recalibrar thresholds com `tools/calibrate_decision.py` se taxa de falsos positivos mudar
- Verificar espaço em disco (imagens + logs + relatórios Excel)

### Tarefas Trimestrais
- Retreinar modelo com imagens novas coletadas em produção
- Atualizar dependências Python (`pip install -r requirements.txt --upgrade`)
- Validar ROI manual com `tools/definir_roi_manual.py` se câmera for reposicionada
- Testar protocolo PLC completo com `tests/test_handshake_7steps.py`

### Troubleshooting

| Problema | Causa Provável | Solução |
|----------|---------------|---------|
| Poros não detectados | Poros muito pequenos (~12px no original) | Usar `imgsz: 1280`, considerar SAHI |
| Falsos positivos em poro | Threshold muito baixo | Aumentar `confidence_thresholds.poro` |
| Heartbeat TIMEOUT | Rede instável/PLC offline | Verificar rede, reiniciar PLC |
| BIT5/BIT6 invertidos | Race condition heartbeat | Lock compartilhado já implementado (Opção 5+4) |
| Modelo lento | GPU sem CUDA | Verificar `device: cuda` e drivers NVIDIA |
| Executável não acha modelo | Modelo não copiado para `_internal/` | Copiar para `dist\InspecaoVisual\_internal\models\` |
| Config não persiste | Buffer do VS Code divergente | Editar via PowerShell `Set-Content` |
| Heartbeat na simulação | PLC não desconectado ao mudar modo | Corrigido: `start_sim()` agora desconecta PLC |

## Licença

Uso interno — sistema proprietário de inspeção industrial.
