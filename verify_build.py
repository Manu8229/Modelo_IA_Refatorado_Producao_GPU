"""
verify_build.py

Verificação pós-build do executável PyInstaller.
Garante que todos os arquivos críticos estão empacotados corretamente
e que não há erros silenciosos no dist.

Uso:
    python verify_build.py                    # Verifica dist/InspecaoVisual
    python verify_build.py --dist-dir caminho # Verifica diretório customizado
    python verify_build.py --fix              # Tenta corrigir problemas encontrados

Exit codes:
    0 = Tudo OK
    1 = Erros encontrados (componentes faltando)
    2 = Avisos apenas (não-crítico)
"""

from __future__ import annotations

import argparse
import importlib
import os
import shutil
import sys
from pathlib import Path
from typing import List, Tuple

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# ── Cores ANSI para terminal ──────────────────────────────────────────
GREEN = "\033[92m"
YELLOW = "\033[93m"
RED = "\033[91m"
BOLD = "\033[1m"
RESET = "\033[0m"


def _ok(msg: str) -> str:
    return f"  {GREEN}✓{RESET} {msg}"


def _warn(msg: str) -> str:
    return f"  {YELLOW}⚠{RESET} {msg}"


def _fail(msg: str) -> str:
    return f"  {RED}✗{RESET} {msg}"


# ── Definição de componentes obrigatórios ─────────────────────────────

# Arquivos/pastas que DEVEM existir dentro de _internal/
REQUIRED_INTERNAL = [
    ("config.yaml", "Configuração central"),
    ("styles/dark.qss", "Tema escuro QSS"),
    ("styles/light.qss", "Tema claro QSS"),
    ("assets/icon.ico", "Ícone da janela"),
    ("models/modelo_1280_poro/weights/best.pt", "Modelo YOLO (best.pt)"),
    (".u2net/u2netp.onnx", "Modelo rembg (u2netp)"),
]

# Pastas que devem existir para dados persistentes
REQUIRED_DATA_DIRS = [
    "data",
    "data/output",
    "data/incoming",
    "data/images",
    "data/logs",
]

# Módulos Python que devem ser importáveis dentro do dist
REQUIRED_MODULES = [
    ("openpyxl", "Exportação Excel (dashboard)"),
    ("openpyxl.styles", "Estilos Excel"),
    ("openpyxl.chart", "Gráficos Excel"),
    ("et_xmlfile", "Dependência openpyxl"),
    ("rembg", "Remoção de fundo"),
    ("rembg.sessions.u2net", "Sessão u2netp"),
    ("onnxruntime", "Inferência ONNX (rembg)"),
    ("ultralytics", "YOLOv8 framework"),
    ("snap7", "Comunicação PLC Siemens"),
    ("PyQt6", "Interface gráfica"),
    ("yaml", "Leitura de config"),
    ("cv2", "OpenCV"),
    ("numpy", "NumPy"),
    ("torch", "PyTorch"),
    ("scipy", "SciPy (rembg)"),
    ("pymatting", "Pymatting (rembg)"),
    ("pooch", "Download de modelos (rembg)"),
    ("sympy", "Sympy (torch/ultralytics)"),
    ("mpmath", "Mpmath (sympy)"),
    ("html", "stdlib HTML (ultralytics)"),
    ("html.parser", "stdlib HTML parser"),
]

# DLLs nativas que devem estar presentes.
# python-snap7 3.x é implementação Python pura e não exige snap7.dll.
REQUIRED_DLLS = []


def find_dist_dir(custom_path: str | None = None) -> Path:
    """Localiza o diretório dist do executável."""
    if custom_path:
        return Path(custom_path)

    project_dir = Path(__file__).parent
    default = project_dir / "dist" / "InspecaoVisual"
    if default.exists():
        return default

    raise FileNotFoundError(
        f"Diretório dist não encontrado em: {default}\n"
        "Use --dist-dir para especificar o caminho."
    )


def check_exe(dist_dir: Path) -> Tuple[List[str], List[str]]:
    """Verifica se o executável principal existe."""
    errors: List[str] = []
    warnings: List[str] = []
    exe = dist_dir / "InspecaoVisual.exe"
    if exe.exists():
        size_mb = exe.stat().st_size / (1024 * 1024)
        print(_ok(f"InspecaoVisual.exe ({size_mb:.1f} MB)"))
    else:
        errors.append("InspecaoVisual.exe não encontrado")
        print(_fail("InspecaoVisual.exe NÃO ENCONTRADO"))
    return errors, warnings


def check_internal_files(
    internal_dir: Path,
) -> Tuple[List[str], List[str]]:
    """Verifica arquivos obrigatórios dentro de _internal."""
    errors: List[str] = []
    warnings: List[str] = []

    for rel_path, desc in REQUIRED_INTERNAL:
        full = internal_dir / rel_path
        if full.exists():
            size = full.stat().st_size
            if size == 0:
                errors.append(f"{rel_path} existe mas está vazio (0 bytes)")
                print(_fail(f"{desc}: {rel_path} (0 bytes!)"))
            else:
                size_str = (
                    f"{size / (1024*1024):.1f} MB"
                    if size > 1024 * 1024
                    else f"{size / 1024:.0f} KB"
                )
                print(_ok(f"{desc}: {rel_path} ({size_str})"))
        else:
            errors.append(f"{rel_path} não encontrado ({desc})")
            print(_fail(f"{desc}: {rel_path} NÃO ENCONTRADO"))

    return errors, warnings


def check_data_dirs(
    internal_dir: Path, fix: bool = False,
) -> Tuple[List[str], List[str]]:
    """Verifica e opcionalmente cria diretórios de dados."""
    errors: List[str] = []
    warnings: List[str] = []

    for rel_dir in REQUIRED_DATA_DIRS:
        full = internal_dir / rel_dir
        if full.exists():
            print(_ok(f"Diretório: {rel_dir}/"))
        elif fix:
            full.mkdir(parents=True, exist_ok=True)
            print(_warn(f"Diretório criado: {rel_dir}/"))
            warnings.append(f"Criado: {rel_dir}/")
        else:
            warnings.append(f"Diretório ausente: {rel_dir}/")
            print(_warn(f"Diretório ausente: {rel_dir}/ (use --fix)"))

    return errors, warnings


def check_modules(internal_dir: Path) -> Tuple[List[str], List[str]]:
    """Verifica se módulos Python estão presentes no dist.

    Busca por pastas de pacote ou arquivos .pyc no dist,
    sem tentar importar (para não carregar GPU/CUDA).
    """
    errors: List[str] = []
    warnings: List[str] = []
    project_dir = internal_dir.parent.parent.parent
    toc_text = ""
    for toc_path in [
        project_dir / "build" / "qt_gui" / "Analysis-00.toc",
        project_dir / "build" / "qt_gui" / "PYZ-00.toc",
    ]:
        if toc_path.exists():
            try:
                toc_text += toc_path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                pass

    for mod_name, desc in REQUIRED_MODULES:
        top_level = mod_name.split(".")[0]
        # Buscar como diretório de pacote
        pkg_dir = internal_dir / top_level
        # Buscar como .pyd (extensão compilada)
        pyd_candidates = list(internal_dir.glob(f"{top_level}*.pyd"))
        # Buscar dentro de base_library.zip não é prático, mas
        # módulos puros Python podem estar lá
        in_toc = f"'{mod_name}'" in toc_text or f"('{mod_name}'" in toc_text
        if in_toc:
            print(_ok(f"MÃ³dulo: {mod_name} ({desc}) [PyInstaller TOC]"))
        elif pkg_dir.is_dir():
            # Para submódulos, verificar caminho específico
            if "." in mod_name:
                sub_parts = mod_name.split(".")[1:]
                sub_path = pkg_dir / "/".join(sub_parts)
                if (
                    sub_path.is_dir()
                    or sub_path.with_suffix(".pyc").exists()
                    or sub_path.with_suffix(".py").exists()
                    or sub_path.with_suffix(".pyd").exists()
                ):
                    print(_ok(f"Módulo: {mod_name} ({desc})"))
                else:
                    # Pacote existe mas submódulo pode estar em __pycache__
                    # Considerar aviso, não erro
                    warnings.append(
                        f"Submódulo {mod_name} não encontrado "
                        f"diretamente (pode estar compilado)"
                    )
                    print(
                        _warn(
                            f"Módulo: {mod_name} (pacote {top_level}/ "
                            f"existe, submódulo não verificável)"
                        )
                    )
            else:
                print(_ok(f"Módulo: {mod_name} ({desc})"))
        elif pyd_candidates:
            print(_ok(f"Módulo: {mod_name} ({desc}) [.pyd]"))
        else:
            errors.append(f"Módulo {mod_name} ausente ({desc})")
            print(_fail(f"Módulo: {mod_name} NÃO ENCONTRADO ({desc})"))

    return errors, warnings


def check_dlls(
    dist_dir: Path, internal_dir: Path,
) -> Tuple[List[str], List[str]]:
    """Verifica DLLs nativas."""
    errors: List[str] = []
    warnings: List[str] = []

    for dll_name, desc in REQUIRED_DLLS:
        found = False
        for search_dir in [dist_dir, internal_dir]:
            if (search_dir / dll_name).exists():
                found = True
                print(_ok(f"DLL: {dll_name} ({desc})"))
                break
        if not found:
            errors.append(f"DLL {dll_name} ausente ({desc})")
            print(_fail(f"DLL: {dll_name} NÃO ENCONTRADO ({desc})"))

    return errors, warnings


def check_config_consistency(
    source_config: Path, dist_config: Path,
) -> Tuple[List[str], List[str]]:
    """Compara seções críticas entre config source e dist."""
    warnings: List[str] = []

    if not source_config.exists() or not dist_config.exists():
        if not dist_config.exists():
            return [f"Config dist ausente: {dist_config}"], warnings
        return [], warnings

    try:
        import yaml

        with open(source_config, encoding="utf-8") as f:
            src = yaml.safe_load(f) or {}
        with open(dist_config, encoding="utf-8") as f:
            dst = yaml.safe_load(f) or {}

        # Verificar seções críticas
        src_rembg = src.get("preprocessing", {}).get("rembg", {})
        dst_rembg = dst.get("preprocessing", {}).get("rembg", {})

        if src_rembg.get("model") != dst_rembg.get("model"):
            warnings.append(
                f"rembg.model diverge: source={src_rembg.get('model')} "
                f"vs dist={dst_rembg.get('model')}"
            )
            print(
                _warn(
                    f"Config rembg.model: source="
                    f"{src_rembg.get('model')} ≠ dist="
                    f"{dst_rembg.get('model')}"
                )
            )

        # Verificar classes
        src_classes = src.get("classes", {}).get("names", [])
        dst_classes = dst.get("classes", {}).get("names", [])
        if src_classes != dst_classes:
            warnings.append(
                f"classes.names diverge: source={src_classes} "
                f"vs dist={dst_classes}"
            )
            print(
                _warn(
                    f"Config classes: source={src_classes} "
                    f"≠ dist={dst_classes}"
                )
            )

        if not warnings:
            print(_ok("Config source ↔ dist: seções críticas OK"))

    except Exception as exc:
        warnings.append(f"Não foi possível comparar configs: {exc}")
        print(_warn(f"Comparação de configs falhou: {exc}"))

    return [], warnings


def try_fix_missing_module(
    mod_name: str, internal_dir: Path, venv_dir: Path,
) -> bool:
    """Tenta copiar módulo faltante do venv ou stdlib para dist."""
    top_level = mod_name.split(".")[0]
    src = venv_dir / "Lib" / "site-packages" / top_level

    if not src.is_dir():
        # Tentar como .pyd em site-packages
        pyd = list(
            (venv_dir / "Lib" / "site-packages").glob(f"{top_level}*.pyd")
        )
        if pyd:
            dest = internal_dir / pyd[0].name
            shutil.copy2(pyd[0], dest)
            print(f"    → Copiado {pyd[0].name}")
            return True

        # Tentar como módulo stdlib (ex: html, http, email)
        try:
            import importlib.util
            spec = importlib.util.find_spec(top_level)
            if spec and spec.origin:
                stdlib_path = Path(spec.origin).parent
                if stdlib_path.is_dir() and top_level in stdlib_path.name:
                    dest = internal_dir / top_level
                    if dest.exists():
                        shutil.rmtree(dest)
                    shutil.copytree(stdlib_path, dest)
                    print(f"    → Copiado {top_level}/ da stdlib")
                    return True
        except Exception:
            pass
        return False

    dest = internal_dir / top_level
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest)
    print(f"    → Copiado {top_level}/ do venv")
    return True


def main() -> int:
    """Executa todas as verificações."""
    parser = argparse.ArgumentParser(
        description="Verifica build do executável PyInstaller",
    )
    parser.add_argument(
        "--dist-dir",
        help="Caminho do diretório dist (padrão: dist/InspecaoVisual)",
    )
    parser.add_argument(
        "--fix",
        action="store_true",
        help="Tentar corrigir problemas encontrados",
    )
    args = parser.parse_args()

    try:
        dist_dir = find_dist_dir(args.dist_dir)
    except FileNotFoundError as e:
        print(f"\n{RED}ERRO:{RESET} {e}")
        return 1

    internal_dir = dist_dir / "_internal"
    if not internal_dir.exists():
        print(f"\n{RED}ERRO:{RESET} _internal/ não encontrado em {dist_dir}")
        return 1

    project_dir = Path(__file__).parent
    venv_dir = project_dir / ".venv"

    all_errors: List[str] = []
    all_warnings: List[str] = []

    # ── 1. Executável ──
    print(f"\n{BOLD}═══ Verificação do Build — {dist_dir} ═══{RESET}\n")
    print(f"{BOLD}[1/6] Executável{RESET}")
    e, w = check_exe(dist_dir)
    all_errors.extend(e)
    all_warnings.extend(w)

    # ── 2. Arquivos internos ──
    print(f"\n{BOLD}[2/6] Arquivos obrigatórios (_internal/){RESET}")
    e, w = check_internal_files(internal_dir)
    all_errors.extend(e)
    all_warnings.extend(w)

    # ── 3. Diretórios de dados ──
    print(f"\n{BOLD}[3/6] Diretórios de dados{RESET}")
    e, w = check_data_dirs(internal_dir, fix=args.fix)
    all_errors.extend(e)
    all_warnings.extend(w)

    # ── 4. Módulos Python ──
    print(f"\n{BOLD}[4/6] Módulos Python empacotados{RESET}")
    e, w = check_modules(internal_dir)
    mod_errors = list(e)  # Guardar para fix
    all_errors.extend(e)
    all_warnings.extend(w)

    # Tentar corrigir módulos faltantes
    if args.fix and mod_errors and venv_dir.exists():
        print(f"\n  {BOLD}Tentando corrigir módulos faltantes...{RESET}")
        fixed: List[str] = []
        already_copied: set = set()
        for err_msg in mod_errors:
            # "Módulo <name> ausente (<desc>)" → extrair <name>
            parts = err_msg.split(" ")
            if len(parts) < 2:
                continue
            mod = parts[1]
            top = mod.split(".")[0]
            if top in already_copied:
                # Pacote pai já copiado, submódulo incluído
                fixed.append(mod)
                try:
                    all_errors.remove(err_msg)
                except ValueError:
                    pass
                continue
            if try_fix_missing_module(mod, internal_dir, venv_dir):
                fixed.append(mod)
                already_copied.add(top)
                try:
                    all_errors.remove(err_msg)
                except ValueError:
                    pass
        if fixed:
            print(
                f"  {GREEN}Corrigidos: {', '.join(fixed)}{RESET}"
            )

    # ── 5. DLLs nativas ──
    print(f"\n{BOLD}[5/6] DLLs nativas{RESET}")
    e, w = check_dlls(dist_dir, internal_dir)
    all_errors.extend(e)
    all_warnings.extend(w)

    # ── 6. Consistência de config ──
    print(f"\n{BOLD}[6/6] Consistência config.yaml{RESET}")
    source_cfg = project_dir / "config.yaml"
    dist_cfg = internal_dir / "config.yaml"
    e, w = check_config_consistency(source_cfg, dist_cfg)
    all_errors.extend(e)
    all_warnings.extend(w)

    # ── Resumo ──
    print(f"\n{BOLD}{'═' * 50}{RESET}")
    if all_errors:
        print(
            f"{RED}{BOLD}FALHOU:{RESET} "
            f"{len(all_errors)} erro(s), "
            f"{len(all_warnings)} aviso(s)\n"
        )
        for err in all_errors:
            print(f"  {RED}✗{RESET} {err}")
        for warn in all_warnings:
            print(f"  {YELLOW}⚠{RESET} {warn}")
        if not args.fix:
            print(
                f"\n  Dica: execute com {BOLD}--fix{RESET} para "
                f"tentar corrigir automaticamente."
            )
        return 1
    elif all_warnings:
        print(
            f"{YELLOW}{BOLD}OK com avisos:{RESET} "
            f"{len(all_warnings)} aviso(s)\n"
        )
        for warn in all_warnings:
            print(f"  {YELLOW}⚠{RESET} {warn}")
        return 2
    else:
        print(
            f"{GREEN}{BOLD}TUDO OK:{RESET} "
            f"Build verificado com sucesso! ✓\n"
        )
        return 0


if __name__ == "__main__":
    sys.exit(main())
