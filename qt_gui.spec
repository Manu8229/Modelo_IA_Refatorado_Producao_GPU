# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules


project_dir = Path(SPECPATH)


def add_file(rel_path: str, dest: str = "."):
    path = project_dir / rel_path
    return [(str(path), dest)] if path.exists() else []


def add_tree(rel_path: str):
    path = project_dir / rel_path
    return [(str(path), rel_path)] if path.exists() else []


datas = []
datas += add_file("config.yaml")
datas += add_file("config.yaml.producao")
datas += add_tree("assets")
datas += add_tree("styles")
datas += add_tree("models")
datas += add_tree(".u2net")
datas += collect_data_files("ultralytics")
datas += collect_data_files("rembg")

hiddenimports = [
    "et_xmlfile",
    "openpyxl",
    "openpyxl.chart",
    "openpyxl.styles",
    "snap7",
    "snap7.client",
    "snap7.util",
]

for package in ("et_xmlfile", "openpyxl", "snap7", "rembg", "onnxruntime"):
    hiddenimports += collect_submodules(package)

icon_path = project_dir / "assets" / "icon.ico"

a = Analysis(
    ["qt_gui.py"],
    pathex=[str(project_dir)],
    binaries=[],
    datas=datas,
    hiddenimports=sorted(set(hiddenimports)),
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[str(project_dir / "pyinstaller_runtime_hook.py")],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="InspecaoVisual",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(icon_path) if icon_path.exists() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="InspecaoVisual",
)
