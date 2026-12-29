from pathlib import Path
# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    [str(Path(SPECPATH).parent / "source" / "native_driver.py")],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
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
    name='AAC Watch Driver',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch='arm64',
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='AAC Watch Driver',
)

app = BUNDLE(coll, name='AAC Watch Driver.app', bundle_identifier='org.aaccommunicator.watchinstaller.selfcontainedlocked.driver', version="0.2.2", info_plist={"LSBackgroundOnly": True})
