# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置

说明：本程序只需要 Pillow / numpy / rawpy / imagehash 四个第三方库，
但打包环境里 matplotlib、scipy、pandas 等重型库会被 PyInstaller 顺手收进来，
导致 exe 从 ~40MB 膨胀到 ~95MB。这里显式排除，既减体积也减启动时间。
datas=[] 表示不往 exe 里塞任何数据文件（保证下载者拿不到作者的个人数据）。
"""

a = Analysis(
    ['reminder_app.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'matplotlib',
        'scipy',
        'pandas',
        'PyQt5',
        'PyQt6',
        'PySide2',
        'PySide6',
        'IPython',
        'notebook',
        'jupyter',
        'pytest',
        'sphinx',
        'sqlite3',
    ],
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
    name='图片查看器',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
