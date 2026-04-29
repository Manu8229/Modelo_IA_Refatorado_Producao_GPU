# Modelos YOLO

Esta pasta contém os modelos YOLO treinados para detecção de defeitos industriais.

**Última atualização:** 13/03/2026

## Modelo Atual em Produção

| Item | Valor |
|------|-------|
| **Modelo** | `modelo_1280_poro/weights/best.pt` |
| **Base** | YOLOv8n (ultralytics) |
| **Resolução** | `imgsz=1280` |
| **3 Classes** | poro, risco_profundo, amassado |
| **Dataset** | 114 train, 24 val images |
| **Épocas** | 100 (batch=2) |
| **GPU** | Quadro P2200 (CUDA) |

### Métricas de Validação (modelo_1280_poro)

| Classe | Precision | Recall | mAP50 |
|--------|-----------|--------|-------|
| poro | 0.734 | 0.077 | 0.106 |
| risco_profundo | 0.441 | 0.616 | 0.579 |
| amassado | 0.600 | 0.777 | 0.780 |

> **Nota sobre poro:** Recall baixo (7.7%) porque 92% das anotações de poro são ~12×12 pixels
> na imagem original (2432×2040). Mesmo a 1280, ficam ~6×6px. SAHI (Slicing Aided Hyper Inference)
> está planejado como próxima melhoria.

## Modelos Disponíveis

| Modelo | imgsz | Descrição | Status |
|--------|-------|-----------|--------|
| `modelo_1280_poro` | 1280 | **Produção** — melhor para poros pequenos | ✅ Ativo |
| `yolo_defeitos_balanced_poros` | 640 | Modelo anterior balanceado para poros | Substituído |
| `novo_modelo_v2` | 640 | Treinamento com 27 novas imagens (poro Recall=0) | Descartado |
| `yolo_defeitos_3c` | 640 | 3 classes — versão inicial | Legado |
| `yolo_defeitos_5c*` | 640 | 5 classes (schema antigo com sujeira/outro) | Legado |

## Como Treinar um Novo Modelo

### 1. Preparar dataset

```
dataset/
├── data.yaml          # Configuração do dataset
├── train/
│   ├── images/        # Imagens de treinamento
│   └── labels/        # Anotações YOLO (txt)
└── val/
    ├── images/        # Imagens de validação
    └── labels/        # Anotações YOLO (txt)
```

### 2. Configurar `data.yaml`

```yaml
train: dataset/train/images
val: dataset/val/images

nc: 3
names:
  - poro
  - risco_profundo
  - amassado
```

### 3. Treinar

```bash
python train_yolo.py --data dataset/data.yaml --epochs 100 --imgsz 1280 --batch 2 --name meu_modelo
```

> **Importante:** Usar `--imgsz 1280` para detectar poros pequenos. Com `--imgsz 640`, poros ficam ~3×3px (indetectáveis).

### 4. Ativar o novo modelo

Editar `config.yaml`:
```yaml
model:
  path: models\meu_modelo\weights\best.pt
  img_size: 1280
```

### 5. Atualizar executável

Copiar o modelo para o executável:
```bash
copy models\meu_modelo\weights\best.pt dist\InspecaoVisual\_internal\models\meu_modelo\weights\best.pt
```

## Calibração de Thresholds

Após treinar, calibrar thresholds por classe:

```bash
python tools\calibrate_decision.py --images dataset\train\images --labels dataset\train\labels --min-precision 0.99 --write
```

## Verificar o Modelo

```bash
python -c "from ultralytics import YOLO; m = YOLO('models/modelo_1280_poro/weights/best.pt'); print(m.names)"
```

Resultado esperado: `{0: 'poro', 1: 'risco_profundo', 2: 'amassado'}`

## Manutenção de Modelos

### Quando Retreinar
- Taxa de falsos positivos aumentou consistentemente
- Novos tipos de defeitos identificados
- Câmera ou iluminação alterada significativamente
- Novas peças/produtos adicionados à linha

### Boas Práticas
- Sempre usar `imgsz=1280` para manter capacidade de detectar poros
- Verificar balanceamento de classes no dataset (poros subrepresentados historicamente)
- Manter dataset de validação separado e representativo
- Comparar métricas do novo modelo com o anterior antes de ativar
- Testar em modo Simulação antes de ativar em Tempo Real
