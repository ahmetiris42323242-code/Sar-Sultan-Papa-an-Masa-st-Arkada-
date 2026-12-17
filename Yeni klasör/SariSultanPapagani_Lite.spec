# -*- mode: python ; coding: utf-8 -*-

block_cipher = None

a = Analysis(
    ['sultan_papagani.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'PyQt6.QtNetwork', 'PyQt6.QtSql', 'PyQt6.QtTest', 'PyQt6.QtXml',
        'PyQt6.QtSvg', 'PyQt6.QtOpenGL', 'PyQt6.QtOpenGLWidgets',
        'PyQt6.QtPrintSupport', 'PyQt6.QtDBus', 'PyQt6.QtMultimedia',
        'PyQt6.QtMultimediaWidgets', 'PyQt6.QtQml', 'PyQt6.QtQuick',
        'PyQt6.QtQuickWidgets', 'PyQt6.QtWebChannel', 'PyQt6.QtWebSockets',
        'PyQt6.QtBluetooth', 'PyQt6.QtNfc', 'PyQt6.QtPositioning',
        'PyQt6.QtSensors', 'PyQt6.QtSerialPort', 'PyQt6.QtTextToSpeech',
        'unittest', 'email', 'http', 'urllib', 'xml', 'pydoc', 'tkinter',
        'multiprocessing', 'sqlite3', 'ssl', 'bz2', 'lzma'
    ],
    noarchive=False,
    optimize=2,
)

# Kullanılmayan ağır DLL'leri ve çeviri dosyalarını kesin olarak çıkar
drop_bins = (
    'opengl32sw', 'd3dcompiler', 'qt6quick', 'qt6qml', 'qt6pdf',
    'qt6svg', 'qt6network', 'qt6sql', 'qt6test', 'qt6xml',
    'qt6printsupport', 'qt6multimedia', 'qt6opengl', 'qt6dbus',
    'libssl', 'libcrypto', 'qjpeg', 'qwebp', 'qtiff', 'qgif', 'qsvg'
)
a.binaries = [b for b in a.binaries if not any(x in b[0].lower() for x in drop_bins)]
a.datas = [d for d in a.datas if 'translations' not in d[0].lower()]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='SariSultanPapagani_Lite',
    debug=False,
    bootloader_ignore_signals=False,
    strip=True,
    upx=True,
    upx_exclude=['vcruntime140.dll', 'vcruntime140_1.dll', 'python313.dll'],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='sultan_papagani.ico',
)