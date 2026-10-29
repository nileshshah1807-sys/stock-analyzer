# -*- mode: python ; coding: utf-8 -*-
# PyInstaller recipe for the one-file Windows app:  dist\DrNileshShah-StockAnalyzer.exe
# Build with build_exe.bat (double-click), or:
#     python -m PyInstaller --noconfirm stock_analyzer.spec
from PyInstaller.utils.hooks import collect_data_files

APP_EXE_NAME = "DrNileshShah-StockAnalyzer"

a = Analysis(
    ["stock_analyzer_pro_v3_5_1.fixed.py"],          # the launcher -> stock_analyzer.main
    pathex=["."],
    datas=collect_data_files("customtkinter"),        # CTk themes + fonts
    hiddenimports=[
        "matplotlib.backends.backend_tkagg",         # chosen at run time via matplotlib.use()
        "matplotlib.backends.backend_pdf",
        "keyring.backends.Windows",                  # API keys in Windows Credential Manager
    ],
    excludes=[
        # test / build tools are never needed inside the app
        "pytest", "_pytest", "PyInstaller", "pyflakes", "IPython",
        # retired Gemini SDK: only a fallback when google-genai is missing,
        # and it drags in grpc + protobuf (~40 MB)
        "google.generativeai", "google.ai.generativelanguage",
        # only yfinance's optional repair=True price repair uses scipy (~80 MB);
        # the app never turns that on
        "scipy",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name=APP_EXE_NAME,
    console=False,          # a normal window app - errors go to the log file
    upx=False,
    debug=False,
    strip=False,
)
