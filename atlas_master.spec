# -*- mode: python ; coding: utf-8 -*-
# Empaquetado de ATLAS·MÁSTER con PyInstaller (carpeta, sin consola).
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

datas = [("ui", "ui"), ("recursos/atlas.ico", "recursos")]
datas += collect_data_files("playwright")          # trae el driver (node + paquete)
hiddenimports = collect_submodules("playwright") + ["pypdf"]

a = Analysis(
    ["app.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "numpy", "PyQt5", "PyQt6", "PySide2", "PySide6"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="AtlasMaster",
    icon="recursos/atlas.ico",
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="AtlasMaster")
