# -*- mode: python ; coding: utf-8 -*-
"""폐쇄망 PC로 복사해 쓰는 일괄처리기 (설치 불필요)."""
# [수정] 일괄처리기에 새 라이브러리를 쓰면 아래 name 목록이나 hiddenimports 에 추가
import os
from PyInstaller.utils.hooks import collect_all

if not os.path.exists('models/ner/model.onnx'):
    raise SystemExit('models/ner/model.onnx 가 없습니다. 이름 인식 모델을 넣고 빌드하세요.')

datas, binaries, hidden = [('models/ner', 'models/ner')], [], []
for name in ('cryptography', 'pdfplumber', 'pdfminer', 'pypdfium2', 'pypdfium2_raw', 'onnxruntime', 'tokenizers'):
    d, b, h = collect_all(name)
    datas += d
    binaries += b
    hidden += [m for m in h if not m.startswith(('onnxruntime.tools', 'onnxruntime.quantization',
                                                 'onnxruntime.transformers', 'onnxruntime.training'))]

a = Analysis(['batch.py'], pathex=['.'], binaries=binaries, datas=datas,
             hiddenimports=hidden + ['_cffi_backend', 'redact', 'ner', 'numpy', 'lxml.etree', 'olefile'],
             excludes=['customtkinter', 'tkinter', 'torch', 'transformers', 'onnx', 'matplotlib',
                       'scipy', 'pandas', 'IPython'])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='renamekor-batch', console=True, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name='renamekor-batch', upx=False)
