# -*- mode: python ; coding: utf-8 -*-
"""Spécification PyInstaller du moteur PCC (exécutable autonome)."""

import os

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

a = Analysis(
    [os.path.join(SPECPATH, "engine_entry.py")],
    pathex=[ROOT],
    binaries=[],
    datas=[],
    hiddenimports=[
        "engine",
        "engine.__main__",
        "engine.alarms",
        "engine.comms",
        "engine.config",
        "engine.demo",
        "engine.fleet",
        "engine.incidents",
        "engine.network",
        "engine.persistence",
        "engine.server",
        "engine.simulation",
        "engine.stats",
        "engine.ws",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "unittest", "pydoc", "email", "http", "xml", "pdb"],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="pcc-engine",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
