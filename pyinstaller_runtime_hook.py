"""
Runtime hook para PyInstaller.
Configura variáveis de ambiente para que rembg encontre os modelos .onnx
empacotados junto com o executável.
"""

import os
import sys


def _setup_paths():
    """Ajusta paths para ambiente PyInstaller."""
    if hasattr(sys, '_MEIPASS'):
        base = sys._MEIPASS
        # rembg procura modelos em U2NET_HOME (~/.u2net por padrao)
        u2net_bundled = os.path.join(base, '.u2net')
        if os.path.exists(u2net_bundled):
            os.environ['U2NET_HOME'] = u2net_bundled
        # libs_gpu (DLLs CUDA)
        if os.name == 'nt':
            os.environ['PATH'] = base + os.pathsep + os.environ.get('PATH', '')


_setup_paths()
