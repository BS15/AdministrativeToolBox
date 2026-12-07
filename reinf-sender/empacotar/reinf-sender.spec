# -*- mode: python ; coding: utf-8 -*-
# Empacotamento do reinf-sender em um único .exe (PyInstaller).
# Rode a partir da pasta reinf-sender:  pyinstaller --clean --noconfirm empacotar/reinf-sender.spec
import os

RAIZ = os.path.abspath(os.path.join(SPECPATH, ".."))

a = Analysis(
    [os.path.join(SPECPATH, "entrada_exe.py")],
    pathex=[RAIZ],
    datas=[
        (os.path.join(RAIZ, "reinf_sender", "schemas"), "reinf_sender/schemas"),
        (os.path.join(RAIZ, "reinf_sender", "web"), "reinf_sender/web"),
    ],
    hiddenimports=["reinf_sender.interface"],
    excludes=["tkinter", "unittest", "pydoc", "test", "pytest", "signxml"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="reinf-sender",
    console=True,          # janela visível: o usuário vê o que o programa faz e fecha para encerrar
    upx=False,             # sem compressão UPX (reduz falso positivo de antivírus)
    strip=False,
    debug=False,
    version=os.path.join(SPECPATH, "versao-windows.txt"),
)
