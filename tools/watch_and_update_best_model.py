r"""tools/watch_and_update_best_model.py

Watcher simples: espera aparecer um best.pt (Ultralytics) e atualiza o config.yaml
para apontar o model.path para esse best.

Uso (recomendado em outro terminal enquanto o treino roda):
    .\.venv\Scripts\python.exe tools\watch_and_update_best_model.py --run-prefix yolo_defeitos_5c --config config.yaml

Ele procura em models/<run-prefix*>/weights/best.pt e escolhe o mais recente.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import yaml


def find_latest_best(models_dir: Path, run_prefix: str) -> Path | None:
    candidates = list(models_dir.glob(f"{run_prefix}*/weights/best.pt"))
    if not candidates:
        return None
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return candidates[0]


def update_config_model_path(config_path: Path, new_model_path: Path) -> None:
    cfg = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    cfg.setdefault("model", {})
    # Guardar path relativo ao projeto quando possível
    try:
        rel = new_model_path.relative_to(config_path.parent)
        cfg["model"]["path"] = rel.as_posix()
    except Exception:
        cfg["model"]["path"] = str(new_model_path)

    config_path.write_text(
        yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Aguarda best.pt e atualiza config.yaml")
    parser.add_argument("--run-prefix", default="yolo_defeitos_5c", help="Prefixo do run em models/")
    parser.add_argument("--models-dir", default="models", help="Diretório models (padrão: models)")
    parser.add_argument("--config", default="config.yaml", help="Config a atualizar (padrão: config.yaml)")
    parser.add_argument("--poll", type=float, default=5.0, help="Intervalo de polling em segundos")
    parser.add_argument("--timeout", type=float, default=0.0, help="Timeout em segundos (0 = sem timeout)")
    args = parser.parse_args()

    root = Path.cwd()
    models_dir = (root / args.models_dir).resolve()
    config_path = (root / args.config).resolve()
    if not models_dir.exists():
        raise SystemExit(f"models-dir não existe: {models_dir}")
    if not config_path.exists():
        raise SystemExit(f"config não existe: {config_path}")

    start = time.time()
    last_seen: Path | None = None

    while True:
        best = find_latest_best(models_dir, args.run_prefix)
        if best is not None:
            if last_seen is None or best != last_seen:
                # Atualiza config e sai
                update_config_model_path(config_path, best)
                print(f"✅ Atualizado model.path em {config_path} -> {best}")
                return 0

        if args.timeout and (time.time() - start) > args.timeout:
            print("⏱️ Timeout atingido; best.pt não apareceu.")
            return 3

        time.sleep(args.poll)


if __name__ == "__main__":
    raise SystemExit(main())
