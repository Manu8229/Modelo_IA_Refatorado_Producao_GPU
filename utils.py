"""
utils.py

Utilitários centralizados do sistema de inspeção visual.
Inclui resolução de caminhos para PyInstaller, constantes compartilhadas,
e funções auxiliares usadas em múltiplos módulos.
"""

from __future__ import annotations

import sys
from pathlib import Path


IMG_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}
CAM_TOKEN = "&Cam2Img."


def resolve_resource_path(relative_path: str) -> Path:
    """Resolve caminho considerando PyInstaller bundled resources.

    Quando executando como executável, PyInstaller extrai arquivos em
    sys._MEIPASS. Em modo desenvolvimento, usa o diretório do projeto.
    """
    if hasattr(sys, "_MEIPASS"):
        base_path = Path(sys._MEIPASS)
    else:
        base_path = Path(__file__).parent
    return base_path / relative_path


def resolve_data_path(relative_path: str) -> Path:
    """Resolve caminho para dados de USUÁRIO (imagens, output, logs).

    Diferente de resolve_resource_path (que aponta para recursos
    empacotados em _MEIPASS), esta função resolve caminhos relativos
    ao diretório do executável. Isso garante que pastas de dados
    criadas pelo usuário sejam encontradas corretamente tanto em
    modo desenvolvimento quanto em modo PyInstaller (onedir/onefile).

    Args:
        relative_path: Caminho relativo (ex: 'data/images/gradient')

    Returns:
        Path absoluto resolvido ao lado do executável ou do projeto.
    """
    if hasattr(sys, "_MEIPASS"):
        # PyInstaller: dados ficam ao lado do .exe, NÃO dentro de _MEIPASS
        base_path = Path(sys.executable).parent
    else:
        base_path = Path(__file__).parent
    return base_path / relative_path


def prefix_before_cam_token(filename: str) -> str:
    """Extrai chave identificadora do filename antes do token de câmera."""
    i = filename.find(CAM_TOKEN)
    if i == -1:
        return Path(filename).stem
    return filename[:i]


def build_normal_index(normal_dir: Path) -> dict[str, Path]:
    """Indexa imagens normais mapeando prefixo -> caminho.

    Usado para emparelhar rapidamente imagens gradient com suas
    correspondentes normais.

    Faz busca recursiva (compatível com layouts em subpastas), mas
    protegida com try/except em cada subdiretório para tolerar pastas
    inacessíveis (ex.: pasta de rede momentaneamente offline) sem
    travar o processo.
    """
    index: dict[str, Path] = {}
    if not normal_dir.exists():
        return index

    def _scan(folder: Path) -> None:
        try:
            entries = list(folder.iterdir())
        except (OSError, PermissionError):
            # Pasta inacessível — pular sem abortar a busca total
            return
        for p in entries:
            try:
                if p.is_file():
                    if p.suffix.lower() in IMG_EXTS:
                        key = prefix_before_cam_token(p.name)
                        if key not in index:
                            index[key] = p
                        elif ".Normal" in p.name and ".Normal" not in index[key].name:
                            index[key] = p
                elif p.is_dir():
                    _scan(p)
            except (OSError, PermissionError):
                continue

    _scan(normal_dir)
    return index

# --- Exclusão dinâmica do bore central ---
# As funções foram movidas para bore_detection.py.
# Re-exportadas aqui para manter compatibilidade com código existente.
from bore_detection import _to_gray, centro_peca, detectar_bore_v3  # noqa: F401
