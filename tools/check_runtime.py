"""
Verifica rapidamente se o ambiente Python esta pronto para CPU/CUDA.

Uso:
  python tools/check_runtime.py
  python tools/check_runtime.py --config config.yaml
  python tools/check_runtime.py --require-cuda --require-onnx-cuda --config config.yaml.producao
"""

from __future__ import annotations

import argparse
import importlib
import sys
from typing import Any


def _import_optional(name: str) -> Any | None:
    try:
        return importlib.import_module(name)
    except BaseException as exc:
        if isinstance(exc, KeyboardInterrupt):
            raise
        print(f"{name}: ERRO ({exc})")
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Verifica dependencias e runtime CPU/CUDA.")
    parser.add_argument(
        "--config",
        default=None,
        help="Opcional: carrega a pipeline com este config para validar o modelo.",
    )
    parser.add_argument(
        "--require-cuda",
        action="store_true",
        help="Falha se o PyTorch nao enxergar uma GPU CUDA.",
    )
    parser.add_argument(
        "--require-onnx-cuda",
        action="store_true",
        help="Falha se o ONNX Runtime nao tiver CUDAExecutionProvider.",
    )
    parser.add_argument(
        "--require-openpyxl",
        action="store_true",
        help="Falha se openpyxl/et_xmlfile nao estiverem importaveis.",
    )
    parser.add_argument(
        "--require-snap7",
        action="store_true",
        help="Falha se snap7 nao estiver importavel.",
    )
    args = parser.parse_args()
    errors: list[str] = []

    print(f"python: {sys.executable}")

    torch = _import_optional("torch")
    if torch is not None:
        print(f"torch: {torch.__version__}")
        print(f"torch cuda build: {getattr(torch.version, 'cuda', None)}")
        cuda_available = bool(torch.cuda.is_available())
        print(f"torch cuda available: {cuda_available}")
        if cuda_available:
            print(f"torch cuda device: {torch.cuda.get_device_name(0)}")
        elif args.require_cuda:
            errors.append("PyTorch nao encontrou GPU CUDA.")
    elif args.require_cuda:
        errors.append("PyTorch nao esta importavel.")

    ultralytics = _import_optional("ultralytics")
    if ultralytics is not None:
        print(f"ultralytics: {getattr(ultralytics, '__version__', 'ok')}")

    ort = _import_optional("onnxruntime")
    if ort is not None:
        providers = ort.get_available_providers()
        print(f"onnxruntime: {getattr(ort, '__version__', 'ok')}")
        print(f"onnxruntime providers: {', '.join(providers)}")
        if args.require_onnx_cuda and "CUDAExecutionProvider" not in providers:
            errors.append("ONNX Runtime nao tem CUDAExecutionProvider.")
    elif args.require_onnx_cuda:
        errors.append("onnxruntime nao esta importavel.")

    rembg = _import_optional("rembg")
    if rembg is not None:
        print(f"rembg: {getattr(rembg, '__version__', 'ok')}")

    if args.require_openpyxl:
        for mod_name in ("openpyxl", "openpyxl.chart", "et_xmlfile"):
            if _import_optional(mod_name) is None:
                errors.append(f"{mod_name} nao esta importavel.")

    if args.require_snap7 and _import_optional("snap7") is None:
        errors.append("snap7 nao esta importavel.")

    if args.config:
        from pipeline import load_pipeline

        pipeline = load_pipeline(args.config)
        print(f"pipeline: {type(pipeline).__name__}")
        print(f"pipeline device: {pipeline.inspector.config.device}")
        print(f"pipeline segmentation: {pipeline.preprocessing.segmentation_mode}")
        if args.require_cuda and not str(pipeline.inspector.config.device).startswith("cuda"):
            errors.append(
                f"Pipeline carregou em {pipeline.inspector.config.device!r}, esperado CUDA."
            )

    if errors:
        print("\nERROS:")
        for error in errors:
            print(f"  - {error}")
        return 1

    print("\nruntime_ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
