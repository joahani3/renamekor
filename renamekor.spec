# -*- mode: python ; coding: utf-8 -*-
import os
from pathlib import Path

block_cipher = None

import customtkinter
CTK_PATH = Path(customtkinter.__file__).parent

import pdfplumber
PDF_PATH = Path(pdfplumber.__file__).parent

import pdfminer
PDM_PATH = Path(pdfminer.__file__).parent

# datas 목록 동적 구성
datas = [(str(CTK_PATH), 'customtkinter')]

for sub in ['cmap', 'pdfdocument']:
    p = PDF_PATH / sub
    if p.exists():
        datas.append((str(p), f'pdfplumber/{sub}'))

for sub in ['cmap']:
    p = PDM_PATH / sub
    if p.exists():
        datas.append((str(p), f'pdfminer/{sub}'))

a = Analysis(
    ['main.py'],
    pathex=['C:\\coding\\renamekor'],
    binaries=[],
    datas=datas,
    hiddenimports=[
        'customtkinter',
        'pdfplumber',
        'pdfminer',
        'pdfminer.high_level',
        'pdfminer.layout',
        'pdfminer.pdfpage',
        'pdfminer.pdfdevice',
        'pdfminer.converter',
        'pdfminer.pdfdocument',
        'pdfminer.pdfparser',
        'pdfminer.pdftypes',
        'pdfminer.pdfinterp',
        'pdfminer.cmapdb',
        'pdfminer.encodingdb',
        'pdfminer.fontmetrics',
        'pdfminer.glyphlist',
        'pdfminer.latin_enc',
        'pdfminer.cmap',
        'pdfminer.image',
        'pdfminer.lzw',
        'pdfminer.rijndael',
        'pdfminer.runlength',
        'pdfminer.ascii85',
        'pdfminer.asciihex',
        'pdfminer.ccitt',
        'pdfminer.flate',
        'pdfminer.struct_parser',
        'lxml',
        'lxml.etree',
        'lxml._elementpath',
        'regex',
        'PIL',
        'PIL.Image',
        'PIL.ImageTk',
        'cryptography',
        'charset_normalizer',
        'olefile',
        'hwp5',
        'hwp5.hwp5file',
        'tkinter',
        'tkinter.ttk',
        'tkinter.filedialog',
        'tkinter.messagebox',
        'sqlite3',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['matplotlib', 'numpy', 'scipy', 'pandas', 'jupyter', 'IPython'],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='renamekor',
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
    icon='icon.ico' if os.path.exists('icon.ico') else None,
    version='version_info.txt',
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='renamekor',
)
