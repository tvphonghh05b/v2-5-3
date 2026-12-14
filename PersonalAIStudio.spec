# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules

hidden_mods = [
    'pypdf',
    'pdfplumber',
    'pdfminer',
    'pdfminer.high_level',
    'pdfminer.layout',
    'docx',
    'openpyxl',
    'reportlab',
    'PIL',
    'sqlite3',
    'win32com.client',
    'pythoncom',
    'pywintypes',
    'portage_bill_studio',
    'portage_bill_studio.studio_app',
    'portage_bill_studio.workbook_manager',
    'portage_bill_studio.formula_engine',
    'portage_bill_studio.pdf_importer',
    'maritime_lop_studio',
    'core.ai_data_sync',
    'core.ai_providers',
    'core.app_updater',
    'core.dictionary_data',
    'core.dictionary_engine',
    'core.doc_tools',
    'core.markdown_renderer',
    'core.ollama_manager',
    'core.project_parser',
    'core.rag_kb',
    'core.storage',
    'ui.code_highlighter',
    'ui.compare_panel',
    'ui.dictionary_panel',
    'ui.kb_panel',
    'ui.main_window',
    'ui.ollama_panel',
    'ui.settings_dialog',
    'ui.update_dialog',
]

for m in collect_submodules('maritime_lop_studio'):
    if m not in hidden_mods:
        hidden_mods.append(m)

a = Analysis(
    ['app.py'],
    pathex=['.', 'portage_bill_studio', 'maritime_lop_studio'],
    binaries=[],
    datas=[
        ('assets/app_icon.ico', 'assets'),
        ('assets/app_icon.png', 'assets'),
        ('portage_bill_studio/PORTAGE_BILL_AND_SALARY_SLIP_MV_QUEEN_BAY_NOV_2026_V6.xlsx', 'portage_bill_studio'),
        ('portage_bill_studio/app_icon.ico', 'portage_bill_studio'),
        ('maritime_lop_studio/templates', 'maritime_lop_studio/templates'),
    ],
    hiddenimports=hidden_mods,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'matplotlib', 'numpy', 'pandas', 'scipy'],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='PersonalAIStudio',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    icon='assets/app_icon.ico',
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    name='PersonalAIStudio',
)
