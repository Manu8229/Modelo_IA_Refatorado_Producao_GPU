#!/usr/bin/env python3
"""
Script de treinamento YOLO otimizado com 100 épocas
Inclui configurações específicas para o projeto de detecção de defeitos
"""

import argparse
from ultralytics import YOLO
import torch
import os
from pathlib import Path

def train_yolo_model(
    data_yaml: str,
    model_name: str,
    epochs: int,
    batch_size: int,
    imgsz: int,
    run_name: str,
    project_dir: str,
):
    """Treina modelo YOLO com configurações otimizadas"""
    
    # Configurações conservadoras para CPU
    data_yaml = data_yaml
    model_name = model_name
    epochs = int(epochs)
    batch_size = int(batch_size)
    imgsz = int(imgsz)
    
    # Verificar se GPU está disponível
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    print(f"🔧 Usando dispositivo: {device}")
    
    # Verificar se dataset existe
    if not os.path.exists(data_yaml):
        print(f"❌ Arquivo de dataset não encontrado: {data_yaml}")
        return
    
    print(f"🚀 Iniciando treinamento YOLO:")
    print(f"   - Modelo base: {model_name}")
    print(f"   - Dataset: {data_yaml}")
    print(f"   - Épocas: {epochs}")
    print(f"   - Batch size: {batch_size}")
    print(f"   - Tamanho imagem: {imgsz}")
    
    try:
        # Carregar modelo
        model = YOLO(model_name)
        
        # Iniciar treinamento
        results = model.train(
            data=data_yaml,
            epochs=epochs,
            imgsz=imgsz,
            batch=batch_size,
            device=device,
            project=project_dir,
            name=run_name,
            patience=20,  # Early stopping após 20 épocas sem melhoria
            save=True,
            save_period=10,  # Salvar checkpoint a cada 10 épocas
            cache=False,  # Não usar cache para economizar RAM
            workers=1,  # Apenas 1 worker para evitar problemas de memória
            optimizer='AdamW',
            lr0=0.001,  # Learning rate inicial
            lrf=0.01,   # Learning rate final
            momentum=0.937,
            weight_decay=0.0005,
            warmup_epochs=3,
            warmup_momentum=0.8,
            warmup_bias_lr=0.1,
            box=7.5,    # Box loss gain
            cls=0.5,    # Class loss gain  
            dfl=1.5,    # Distribution focal loss gain
            pose=12.0,  # Pose loss gain
            kobj=1.0,   # Keypoint obj loss gain
            hsv_h=0.015,  # Hue augmentation
            hsv_s=0.7,    # Saturation augmentation
            hsv_v=0.4,    # Value augmentation
            degrees=0.0,  # Rotation augmentation
            translate=0.1,  # Translation augmentation
            scale=0.5,    # Scale augmentation
            shear=0.0,    # Shear augmentation
            perspective=0.0,  # Perspective augmentation
            flipud=0.0,   # Vertical flip augmentation
            fliplr=0.5,   # Horizontal flip augmentation
            mosaic=1.0,   # Mosaic augmentation
            mixup=0.0,    # Mixup augmentation
            copy_paste=0.0,  # Copy paste augmentation
            plots=True,   # Salvar plots de treinamento
            verbose=True,
            val=True,     # Validação durante treinamento
            split='val',  # Split de validação
            freeze=None,  # Layers para congelar
        )
        
        print("✅ Treinamento concluído com sucesso!")
        print(f"📁 Resultados salvos em: {results.save_dir}")
        
        # Informações sobre os melhores resultados
        if hasattr(results, 'best_fitness'):
            print(f"🏆 Melhor fitness: {results.best_fitness:.4f}")
        
        # Localização do melhor modelo
        best_model_path = Path(results.save_dir) / "weights" / "best.pt"
        if best_model_path.exists():
            print(f"🥇 Melhor modelo salvo em: {best_model_path}")
        
        last_model_path = Path(results.save_dir) / "weights" / "last.pt"
        if last_model_path.exists():
            print(f"📝 Último modelo salvo em: {last_model_path}")
            
        return results
        
    except KeyboardInterrupt:
        print("\n⏸️ Treinamento interrompido pelo usuário")
        return None
    except Exception as e:
        print(f"❌ Erro durante treinamento: {e}")
        return None

if __name__ == "__main__":
    print("🎯 Sistema de Treinamento YOLO - Detecção de Defeitos")
    print("=" * 60)
    parser = argparse.ArgumentParser(description="Treino YOLO (Ultralytics) para defeitos")
    parser.add_argument("--data", default="dataset/data.yaml", help="Caminho para data.yaml")
    parser.add_argument("--model", default="yolov8n.pt", help="Peso base (ex: yolov8n.pt)")
    parser.add_argument("--epochs", type=int, default=100)
    parser.add_argument("--batch", type=int, default=4)
    parser.add_argument("--imgsz", type=int, default=1280)
    parser.add_argument("--name", default="yolo_defeitos_3c", help="Nome do run")
    parser.add_argument("--project", default="models", help="Pasta do projeto/saída")
    args = parser.parse_args()

    train_yolo_model(
        data_yaml=args.data,
        model_name=args.model,
        epochs=args.epochs,
        batch_size=args.batch,
        imgsz=args.imgsz,
        run_name=args.name,
        project_dir=args.project,
    )