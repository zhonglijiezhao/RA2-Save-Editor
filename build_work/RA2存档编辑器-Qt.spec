# -*- mode: python ; coding: utf-8 -*-
"""RA2 存档编辑器 Qt 版打包配置（入口 qt_ui_preview.py）。

用法：D:/py/python.exe build_work/build.py --qt --ver X.Y.Z
必须走 build.py（它传了 --workpath build_work/_work 与版本资源文件）。
"""
import os

from PyInstaller.utils.hooks import collect_submodules

_ROOT = os.path.abspath(os.path.join(SPECPATH, '..'))
_CORE = os.path.join(_ROOT, 'core')


def _c(*parts):
    return os.path.join(_CORE, *parts)


_datas = [
    (_c('art_sizes.json'), '.'),
    (_c('type_signature.json'), '.'),
    (_c('swizzle_slots.json'), '.'),
    (_c('unit_comp_lib', '*.bin'), 'unit_comp_lib'),
    (_c('unit_comp_lib', 'index.json'), 'unit_comp_lib'),
    (_c('lzo_fast.dll'), '.'),
]
for _n in ('rulesmd.ini', 'artmd.ini'):
    _p = _c('ini_builtin', _n)
    if os.path.exists(_p):
        _datas.append((_p, 'ini_builtin'))

_ICON_ICO = os.path.join(_ROOT, 'icon.ico')
_ICON_PNG = os.path.join(_ROOT, 'icon.png')
for _p in (_ICON_ICO, _ICON_PNG):
    if os.path.exists(_p):
        _datas.append((_p, '.'))

_hidden = list(collect_submodules('qt_ui')) + [
    'app_version', 'diag', 'editor_core', 'cfb', 'cfb_write', 'map_render', 'map_ini',
    'game_ini', 'unit_comp_lib', 'mix', 'lzo_fast', 'ai_objects', 'mix_vfs',
    'blowfish_tables', 'game_tables', 'csf', 'fa2_tables', 'script_actions',
    'tile_render', 'vxl_render', 'obj_options', 'errormsg',
    'undo', 'limbo_clean',
]

a = Analysis(
    [os.path.join(_ROOT, 'qt_ui_preview.py')],
    pathex=[_ROOT, _CORE],
    binaries=[],
    datas=_datas,
    hiddenimports=_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # 排除 Qt 重型且本工具用不到的子模块（打包体积与时间立减）
        'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets', 'PySide6.QtWebEngineQuick',
        'PySide6.QtQml', 'PySide6.QtQuick', 'PySide6.QtQuick3D', 'PySide6.QtQuickWidgets',
        'PySide6.Qt3DCore', 'PySide6.Qt3DRender', 'PySide6.Qt3DExtras',
        'PySide6.QtMultimedia', 'PySide6.QtMultimediaWidgets', 'PySide6.QtSpatialAudio',
        'PySide6.QtCharts', 'PySide6.QtDataVisualization', 'PySide6.QtPdf', 'PySide6.QtPdfWidgets',
        'PySide6.QtBluetooth', 'PySide6.QtNfc', 'PySide6.QtPositioning', 'PySide6.QtLocation',
        'PySide6.QtSensors', 'PySide6.QtSerialPort', 'PySide6.QtSerialBus', 'PySide6.QtSql',
        # 2027-01-02 瘦身：本工具不联网、不画 2D/3D OpenGL、不用 SVG/虚拟键盘
        'PySide6.QtNetwork', 'PySide6.QtOpenGL', 'PySide6.QtSvg', 'PySide6.QtVirtualKeyboard',
    ],
    noarchive=False,
    optimize=0,
)

# ---------- Qt 瘦身：二进制/数据清单白名单过滤（2027-01-02） ----------
# ★为什么必须在这里再过滤一层：excludes 只拦 Python 模块（.pyd），拦不住 Qt hook
#   通过收集插件（imageformats/qpdf.dll 等）和 PE 链接依赖分析，把 Qt6Qml.dll / Qt6Pdf.dll
#   等以 BINARY 身份直接塞进 a.binaries。最终白名单才能彻底拦死。
# ★注意保留 Python 自带的 libcrypto-3.dll（无 -x64 后缀）：hashlib(md5/sha1/sha256) 依赖它；
#   只删 QtNetwork 经 PATH 误收的 Git 版 libcrypto-3-x64.dll / libssl-3-x64.dll。
_KEEP_QT_TOP_DLLS = {'qt6core.dll', 'qt6gui.dll', 'qt6widgets.dll'}
_KEEP_QT_TOP_PYDS = {'qtcore.pyd', 'qtgui.pyd', 'qtwidgets.pyd'}
_KEEP_QT_PLUGIN_LOW = {
    'plugins/platforms/qwindows.dll',
    'plugins/platforms/qoffscreen.dll',   # 0.1 MB，留给打包后 offscreen 自动化自检用
    'plugins/styles/qmodernwindowsstyle.dll',
    'plugins/imageformats/qico.dll',
    'plugins/imageformats/qjpeg.dll',
}
_KEEP_QT_TRANS_LOW = {'translations/qtbase_zh_cn.qm'}  # QMessageBox 等标准按钮汉化


def _keep_qt_item(entry):
    dest = entry[0].replace('\\', '/')
    low = dest.lower()
    if low in ('libcrypto-3-x64.dll', 'libssl-3-x64.dll'):
        return False
    if not low.startswith('pyside6/'):
        return True     # 基础运行时、shiboken6、UCRT 等与原版一致，不动
    rel = dest[len('PySide6/'):]
    rel_low = rel.lower()
    if '/' not in rel:
        if rel_low == 'opengl32sw.dll':
            return False
        if rel_low.startswith('qt6') and rel_low.endswith('.dll'):
            return rel_low in _KEEP_QT_TOP_DLLS
        if rel_low.startswith('qt') and rel_low.endswith('.pyd'):
            return rel_low in _KEEP_QT_TOP_PYDS
        return True     # pyside6.abi3.dll / MSVCP140*.dll / VCRUNTIME*.dll 等
    if rel_low.startswith('translations/'):
        return rel_low in _KEEP_QT_TRANS_LOW
    if rel_low.startswith('plugins/'):
        return rel_low in _KEEP_QT_PLUGIN_LOW
    return False        # PySide6 下其它子目录（如 qml/）一律不收


_n_bin0 = len(a.binaries)
_drop_bin = sorted(e[0] for e in a.binaries if not _keep_qt_item(e))
a.binaries = [e for e in a.binaries if _keep_qt_item(e)]
_n_data0 = len(a.datas)
_drop_data = sorted(e[0] for e in a.datas if not _keep_qt_item(e))
a.datas = [e for e in a.datas if _keep_qt_item(e)]
print('[Qt瘦身] binaries %d -> %d，datas %d -> %d' %
      (_n_bin0, len(a.binaries), _n_data0, len(a.datas)))
print('[Qt瘦身] 移除 binaries 示例:', _drop_bin[:40])
print('[Qt瘦身] 移除 datas 数量（主要为 .qm 翻译）:', len(_drop_data))

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='RA2存档编辑器',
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
    icon=(_ICON_ICO if os.path.exists(_ICON_ICO) else None),
    version=(os.path.join(SPECPATH, '_version_info.txt')
             if os.path.exists(os.path.join(SPECPATH, '_version_info.txt')) else None),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='RA2存档编辑器',
)
