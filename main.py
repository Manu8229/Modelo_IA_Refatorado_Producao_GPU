"""
main.py

Sistema simples de inspeção visual com YOLO:
- Carrega modelo treinado
- Lê imagem NORMAL e GRADIENT
- Analisa só a GRADIENT
- Mostra resultado no terminal e janela com bboxes sobre a NORMAL

Uso:
  python main.py img_normal.png img_gradient.png [--config config.yaml]
"""

import sys
import argparse
from pathlib import Path

import cv2
import numpy as np

from pipeline import load_pipeline


def parse_args():
    """Parse argumentos de linha de comando."""
    parser = argparse.ArgumentParser(
        description="Sistema de Inspeção Visual com YOLO",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "normal_image",
        help="Caminho para a imagem NORMAL",
    )
    parser.add_argument(
        "gradient_image",
        help="Caminho para a imagem GRADIENT",
    )
    parser.add_argument(
        "--config", "-c",
        default="config.yaml",
        help="Caminho para o arquivo de configuração (default: config.yaml)",
    )
    parser.add_argument(
        "--model", "-m",
        default=None,
        help="Caminho para o modelo YOLO (sobrescreve config)",
    )
    parser.add_argument(
        "--device", "-d",
        default=None,
        choices=["auto", "cuda", "cpu"],
        help="Dispositivo de inferência (sobrescreve config)",
    )
    parser.add_argument(
        "--no-display",
        action="store_true",
        help="Não mostrar janela de visualização",
    )
    parser.add_argument(
        "--save", "-s",
        default=None,
        help="Salvar imagem resultado em caminho especificado",
    )
    return parser.parse_args()


def main():
    args = parse_args()

    # Carregar imagens
    normal_img = cv2.imread(args.normal_image, cv2.IMREAD_GRAYSCALE)
    gradient_img = cv2.imread(args.gradient_image, cv2.IMREAD_GRAYSCALE)

    if normal_img is None:
        print(f"Falha ao carregar NORMAL: {args.normal_image}")
        sys.exit(1)
    if gradient_img is None:
        print(f"Falha ao carregar GRADIENT: {args.gradient_image}")
        sys.exit(1)

    if normal_img.shape != gradient_img.shape:
        print("Erro: NORMAL e GRADIENT têm tamanhos diferentes; devem estar alinhadas.")
        sys.exit(1)

    # Carregar pipeline
    try:
        pipeline = load_pipeline(
            config_path=args.config,
            model_override=args.model,
            device_override=args.device
        )
        print(f"[main] Pipeline carregada de: {args.config}")
    except FileNotFoundError as e:
        print(f"[main] Erro: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"[main] Erro ao carregar pipeline: {e}")
        sys.exit(1)

    # Executar inspeção
    try:
        result = pipeline.run(normal_img, gradient_img)
    except Exception as e:
        print(f"[main] Erro durante inspeção: {e}")
        sys.exit(1)

    # Exibir resultados
    print("=" * 60)
    print("APROVADA :", result["approved"])
    print("SCORE    :", f"{result['score']:.4f}")
    print("MOTIVO   :", result["reason"])
    print("MODO     :", pipeline.preprocessing.segmentation_mode)
    if pipeline.preprocessing.segmentation_mode == "rembg":
        rembg_cfg = pipeline.preprocessing.rembg
        print("REMBG    :", f"threshold={rembg_cfg.get('alpha_threshold', 200)}")
    print("DEFEITOS :")
    for d in result["defects"]:
        print(f"  - {d.cls_name} conf={d.conf:.2f} area={d.area:.0f} bbox={d.bbox}")
    print("=" * 60)

    # Resultado visual (gradient com círculo de exclusão)
    vis = result.get("vis_gradient", result["vis_normal"])

    # Salvar se solicitado
    if args.save:
        cv2.imwrite(args.save, vis)
        print(f"[main] Resultado salvo em: {args.save}")

    # Mostrar janela se não desabilitado
    if not args.no_display:
        cv2.imshow("GRADIENT + defeitos + exclusao", vis)
        cv2.waitKey(0)
        cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
