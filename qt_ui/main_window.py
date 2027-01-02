# -*- coding: utf-8 -*-
"""主窗口：NavigationSplitView 骨架（侧栏源列表 + 顶栏工具条 + 页面栈 + 状态栏）。"""
import glob
import os

from PySide6.QtCore import Qt, Signal, QUrl, QTimer, QEvent
from PySide6.QtGui import QIcon, QPixmap, QDesktopServices

try:
    from app_version import REPO as GH_REPO, version_text as _app_ver_text
except Exception:
    GH_REPO = 'https://github.com/zhonglijiezhao/RA2-Save-Editor'

    def _app_ver_text():
        return 'v2.0.4'
from PySide6.QtWidgets import (QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
                               QLabel, QPushButton, QStackedWidget, QFrame,
                               QFileDialog, QMessageBox, QButtonGroup, QApplication,
                               QAbstractButton, QLineEdit, QTextEdit, QPlainTextEdit,
                               QAbstractSpinBox)

from . import theme as T
from .icons import icon as make_icon
from .session import SaveSession, LoadWorker, _HERE
from .pages import OverviewPage, ObjectsPage, TriggersPage
from .pages.houses import HousesPage
from .pages.attach import AttachPage
from .pages.vars import VarsPage
from .pages.weapons import WeaponsPage
from .pages.ai import AiPage
from .pages.gift import GiftPage
from .pages.search import SearchPage
from .pages.mapview import MapViewPage


class SidebarButton(QPushButton):
    def __init__(self, text, icon_name, group, key, parent=None):
        super().__init__(text, parent)
        self.icon_name = icon_name
        self.key = key
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(33)
        self.setIconSize(__import__('PySide6.QtCore', fromlist=['QSize']).QSize(17, 17))
        self._refresh_style(False)
        self.toggled.connect(self._refresh_style)

    def _refresh_style(self, on):
        self.setIcon(make_icon(self.icon_name, '#FFFFFF' if on else '#4E4E56'))
        if on:
            self.setStyleSheet(f"""
                QPushButton {{
                    background: {T.ACCENT};
                    color: #FFFFFF;
                    font-weight: 600;
                    border: none;
                    border-radius: 7px;
                    text-align: left;
                    padding-left: 10px;
                    font-size: 13px;
                }}
            """)
        else:
            self.setStyleSheet(f"""
                QPushButton {{
                    background: transparent;
                    color: #1D1D1F;
                    font-weight: 400;
                    border: none;
                    border-radius: 7px;
                    text-align: left;
                    padding-left: 10px;
                    font-size: 13px;
                }}
                QPushButton:hover {{
                    background: rgba(0, 0, 0, 16);
                }}
            """)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.session = SaveSession()
        self._worker = None
        # 撤销/重做状态
        self._undo_hooked_doc = None
        self._btn_grp_pending = 0
        self._in_undo_redo = False
        self._nav_buttons = {}
        self._pages = {}
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)

        self.setWindowTitle('RA2 存档编辑器 ' + _app_ver_text())
        ico = os.path.join(_HERE, 'icon.png')
        if os.path.exists(ico):
            self.setWindowIcon(QIcon(ico))
        self.resize(1380, 880)
        self.setMinimumSize(1160, 740)

        central = QWidget()
        central.setObjectName('Root')
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---------------- 左侧 Sidebar ----------------
        sb = QFrame()
        sb.setObjectName('Sidebar')
        sb.setFixedWidth(232)
        sb.setStyleSheet(f'QFrame#Sidebar {{ background: {T.SIDEBAR_BG}; border-right: 1px solid #DCDCE2; }}')
        sb_lay = QVBoxLayout(sb)
        sb_lay.setContentsMargins(12, 14, 12, 14)
        sb_lay.setSpacing(4)

        brand = QHBoxLayout()
        brand.setContentsMargins(6, 0, 6, 6)
        if os.path.exists(ico):
            bl = QLabel()
            bl.setPixmap(QPixmap(ico).scaled(24, 24, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            brand.addWidget(bl)
        bt = QLabel('RA2 存档编辑器')
        bt.setStyleSheet(f'font-size: 14px; font-weight: 700; color: {T.TEXT};')
        brand.addWidget(bt)
        brand.addStretch(1)
        sb_lay.addLayout(brand)

        nav_spec = [
            ('存档', [
                ('overview', '概览', 'overview'),
                ('objects', '单位与建筑', 'objects'),
                ('map', '地图视图', 'map'),
                ('houses', '阵营详情', 'houses'),
            ]),
            ('触发与逻辑', [
                ('triggers', '触发器', 'triggers'),
                ('events', '事件与行为编辑', 'actions'),
                ('attach', '挂接与标签', 'attach'),
                ('vars', '局部变量', 'events'),
            ]),
            ('作战与资源', [
                ('squads', '作战小队', 'ai'),
                ('ai', 'AI 与小队', 'ai'),
                ('gift', '赠送与刷兵', 'gift'),
                ('weapon', '武器表', 'weapon'),
                ('search', '文本与十六进制', 'search'),
            ]),
        ]

        for sec_title, items in nav_spec:
            sec = QLabel(sec_title)
            sec.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 11px; font-weight: 700;'
                              ' padding-left: 10px; padding-top: 10px; padding-bottom: 4px;')
            sb_lay.addWidget(sec)
            for key, label, icon_name in items:
                btn = SidebarButton(label, icon_name, self._nav_group, key)
                btn.setProperty('key', key)
                btn.clicked.connect(lambda _=False, k=key: self.switch_page(k))
                self._nav_group.addButton(btn)
                sb_lay.addWidget(btn)
                self._nav_buttons[key] = btn

        # 左侧栏快捷修复工具：不进 _nav_group、不可选中，避免抢当前页签的导航高亮
        sec_tool = QLabel('存档修复')
        sec_tool.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 11px; font-weight: 700;'
                               ' padding-left: 10px; padding-top: 10px; padding-bottom: 4px;')
        sb_lay.addWidget(sec_tool)
        self.b_airwall = QPushButton('清除空气墙')
        self.b_airwall.setIcon(make_icon('shield', '#C93400'))
        from PySide6.QtCore import QSize
        self.b_airwall.setIconSize(QSize(17, 17))
        self.b_airwall.setCursor(Qt.PointingHandCursor)
        self.b_airwall.setFixedHeight(33)
        self.b_airwall.setCheckable(False)
        self.b_airwall.setToolTip('扫描并清除无主占用标记（+0x138）造成的隐形墙。\n只写内存，需另存副本后重新读档生效。')
        self.b_airwall.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                color: {T.TEXT};
                font-weight: 600;
                border: none;
                border-radius: 7px;
                text-align: left;
                padding-left: 10px;
                font-size: 13px;
            }}
            QPushButton:hover {{ background: rgba(0, 0, 0, 16); }}
            QPushButton:pressed {{ background: rgba(0, 0, 0, 28); }}
        """)
        self.b_airwall.clicked.connect(lambda _=False: self.clear_air_walls_action())
        sb_lay.addWidget(self.b_airwall)

        self.b_limbo = QPushButton('清除无坐标单位')
        self.b_limbo.setIcon(make_icon('shield', '#7B4BC4'))
        self.b_limbo.setIconSize(QSize(17, 17))
        self.b_limbo.setCursor(Qt.PointingHandCursor)
        self.b_limbo.setFixedHeight(33)
        self.b_limbo.setCheckable(False)
        self.b_limbo.setToolTip('删除存档里没有坐标（limbo）的单位并清零指向它们的引用。\n'
                                '这些单位每帧仍被引擎遍历，堆到几千上万个会拖慢游戏。\n'
                                '只写内存，需另存副本后重新读档生效。')
        self.b_limbo.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                color: {T.TEXT};
                font-weight: 600;
                border: none;
                border-radius: 7px;
                text-align: left;
                padding-left: 10px;
                font-size: 13px;
            }}
            QPushButton:hover {{ background: rgba(0, 0, 0, 16); }}
            QPushButton:pressed {{ background: rgba(0, 0, 0, 28); }}
        """)
        self.b_limbo.clicked.connect(lambda _=False: self.clear_limbo_units_action())
        sb_lay.addWidget(self.b_limbo)

        sb_lay.addStretch(1)

        # 当前文件小卡
        self.file_card = QFrame()
        self.file_card.setObjectName('FileCard')
        self.file_card.setStyleSheet(f'QFrame#FileCard {{ background: rgba(255,255,255,150); border-radius: 9px;'
                                     ' border: 1px solid #DFDFE5; }}')
        fc_l = QVBoxLayout(self.file_card)
        fc_l.setContentsMargins(10, 8, 10, 8)
        fc_l.setSpacing(2)
        self.file_name_lbl = QLabel('尚未打开存档')
        self.file_name_lbl.setWordWrap(True)
        self.file_name_lbl.setStyleSheet(f'font-size: 12px; font-weight: 600; color: {T.TEXT}; border: none;')
        self.file_meta_lbl = QLabel('点击「打开存档…」选择 .SAV')
        self.file_meta_lbl.setWordWrap(True)
        self.file_meta_lbl.setStyleSheet(f'font-size: 11px; color: {T.TEXT_SEC}; border: none;')
        fc_l.addWidget(self.file_name_lbl)
        fc_l.addWidget(self.file_meta_lbl)
        sb_lay.addWidget(self.file_card)

        b_open_sb = QPushButton('  打开存档…')
        b_open_sb.setIcon(make_icon('folder', '#3A3A3C'))
        b_open_sb.setFixedHeight(34)
        b_open_sb.clicked.connect(self.open_save_dialog)
        sb_lay.addWidget(b_open_sb)
        root.addWidget(sb)

        # ---------------- 右侧：顶栏 + 页面栈 + 状态栏 ----------------
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)

        tb = QFrame()
        tb.setObjectName('Toolbar')
        tb.setFixedHeight(56)
        tb.setStyleSheet(f'QFrame#Toolbar {{ background: {T.BG}; border-bottom: 1px solid {T.BORDER}; }}')
        tbl = QHBoxLayout(tb)
        tbl.setContentsMargins(26, 0, 26, 0)
        tbl.setSpacing(10)

        self.pill_lbl = QLabel('● 未加载')
        self.pill_lbl.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 12px; font-weight: 600;'
                                    ' padding: 4px 10px; background: #EBEBF0; border-radius: 10px;')
        tbl.addWidget(self.pill_lbl)
        self.tb_path_lbl = QLabel('打开一个存档开始编辑')
        self.tb_path_lbl.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 12px;')
        tbl.addWidget(self.tb_path_lbl)
        tbl.addStretch(1)

        self.b_undo = QPushButton('↶ 撤回')
        self.b_redo = QPushButton('↷ 重做')
        for b in (self.b_undo, self.b_redo):
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(32)
            b.setEnabled(False)
        self.b_undo.setToolTip('撤回上一次修改（快捷键 Ctrl+Z；文本框内打字时优先撤回文字）')
        self.b_redo.setToolTip('重做被撤回的操作（快捷键 Ctrl+Y 或 Ctrl+Shift+Z）')
        self.b_undo.clicked.connect(lambda _=False: self.undo_last())
        self.b_redo.clicked.connect(lambda _=False: self.redo_last())
        tbl.addWidget(self.b_undo)
        tbl.addWidget(self.b_redo)

        b_github = QPushButton('GitHub ↗')
        b_github.setCursor(Qt.PointingHandCursor)
        b_github.setFixedHeight(32)
        b_github.setToolTip('打开我们的 GitHub 主页：' + GH_REPO)
        b_github.setStyleSheet(f"""
            QPushButton {{
                background: {T.ACCENT_SOFT}; color: {T.ACCENT_SOFT_TEXT};
                border: 1px solid #C7DBFF; border-radius: 8px;
                padding: 4px 12px; font-weight: 700; font-size: 13px;
            }}
            QPushButton:hover {{ background: #D6E6FF; }}
        """)
        b_github.clicked.connect(self._open_github)
        tbl.addWidget(b_github)

        self.ver_lbl = QLabel(_app_ver_text())
        self.ver_lbl.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 12px; font-weight: 600;')
        tbl.addWidget(self.ver_lbl)

        b_open = QPushButton('打开存档…')
        b_open.clicked.connect(self.open_save_dialog)
        self.b_save_tb = QPushButton('另存副本…')
        self.b_save_tb.setObjectName('PrimaryButton')
        self.b_save_tb.setEnabled(False)
        self.b_save_tb.clicked.connect(self.save_copy_as)
        tbl.addWidget(b_open)
        tbl.addWidget(self.b_save_tb)
        rl.addWidget(tb)

        self.stack = QStackedWidget()
        self.stack.setObjectName('ContentStack')

        self.page_overview = OverviewPage(self)
        self.page_overview.moneyEdited.connect(self.mark_dirty)
        self.page_triggers = TriggersPage(self)
        self.page_objects = ObjectsPage(self)

        # 全部页面均为真实数据页（核心逻辑走 SaveDoc 高层接口）
        self.page_map = MapViewPage(self)
        self.page_houses = HousesPage(self)
        self.page_attach = AttachPage(self)
        self.page_vars = VarsPage(self)
        self.page_squads = AiPage(self, map_only=True)
        self.page_ai = AiPage(self, map_only=False)
        self.page_gift = GiftPage(self)
        self.page_weapons = WeaponsPage(self)
        self.page_search = SearchPage(self)
        self._add_page('overview', self.page_overview)
        self._add_page('triggers', self.page_triggers)
        self._add_page('objects', self.page_objects)
        self._add_page('map', self.page_map)
        self._add_page('houses', self.page_houses)
        self._add_page('attach', self.page_attach)
        self._add_page('vars', self.page_vars)
        self._add_page('squads', self.page_squads)
        self._add_page('ai', self.page_ai)
        self._add_page('gift', self.page_gift)
        self._add_page('weapon', self.page_weapons)
        self._add_page('search', self.page_search)

        rl.addWidget(self.stack, 1)

        # 底部状态栏
        st = QFrame()
        st.setObjectName('StatusBar')
        st.setFixedHeight(30)
        st.setStyleSheet(f'QFrame#StatusBar {{ background: {T.BG}; border-top: 1px solid {T.BORDER}; }}')
        stl = QHBoxLayout(st)
        stl.setContentsMargins(26, 0, 20, 0)
        self.status_lbl = QLabel('就绪')
        self.status_lbl.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 12px;')
        right_note = QLabel('Apple HIG 视觉原型 · Qt 6 (PySide6) · 保存仅另存新副本，不覆盖原档')
        right_note.setStyleSheet(f'color: {T.TEXT_TER}; font-size: 11px;')
        stl.addWidget(self.status_lbl)
        stl.addStretch(1)
        stl.addWidget(right_note)
        rl.addWidget(st)
        root.addWidget(right, 1)

        self.switch_page('overview')
        try:
            QApplication.instance().installEventFilter(self)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # 撤回 / 重做（Ctrl+Z / Ctrl+Y）
    # ------------------------------------------------------------------
    def _ensure_undo(self):
        """取当前 doc 的 UndoManager，挂好 dirty 回调与历史变化通知。"""
        doc = self.session.doc
        if doc is None:
            return None
        try:
            import undo
        except Exception:
            try:
                from core import undo
            except Exception:
                return None
        mgr = undo.get_undo(doc)
        if self._undo_hooked_doc is not doc:
            self._undo_hooked_doc = doc
            try:
                mgr.set_dirty_hooks(lambda: bool(self.session.dirty), self._set_undo_dirty)
            except Exception:
                pass
            mgr.on_change = self._refresh_undo_buttons
        self._refresh_undo_buttons()
        return mgr

    def _set_undo_dirty(self, val):
        self.session.dirty = bool(val)

    def _refresh_undo_buttons(self):
        b_u, b_r = getattr(self, 'b_undo', None), getattr(self, 'b_redo', None)
        if b_u is None or b_r is None:
            return
        doc = self.session.doc
        mgr = getattr(doc, 'undo_mgr', None) if doc is not None else None
        can_u = bool(mgr is not None and mgr.can_undo())
        can_r = bool(mgr is not None and mgr.can_redo())
        b_u.setEnabled(can_u)
        b_r.setEnabled(can_r)
        if can_u:
            b_u.setToolTip('撤回：%s（Ctrl+Z）' % mgr.undo_label())
            b_u.setText('↶ 撤回')
        else:
            b_u.setToolTip('暂无可撤回的操作（Ctrl+Z）')
            b_u.setText('↶ 撤回')
        if can_r:
            b_r.setToolTip('重做：%s（Ctrl+Y）' % mgr.redo_label())
        else:
            b_r.setToolTip('暂无可重做的操作（Ctrl+Y）')

    @staticmethod
    def _is_text_input(fw):
        if fw is None:
            return False
        if isinstance(fw, (QLineEdit, QTextEdit, QPlainTextEdit)):
            return True
        # SpinBox / 可编辑下拉框内部的输入框交给控件自己撤销
        pw = fw.parentWidget()
        if pw is not None and isinstance(pw, (QAbstractSpinBox,)) and isinstance(fw, QLineEdit):
            return True
        return False

    def eventFilter(self, obj, ev):
        try:
            et = ev.type()
            # 1) Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z 键盘快捷键
            if et == QEvent.KeyPress:
                key = ev.key()
                mods = ev.modifiers()
                if (mods & Qt.ControlModifier) and key in (Qt.Key_Z, Qt.Key_Y):
                    is_undo = (key == Qt.Key_Z and not (mods & Qt.ShiftModifier))
                    is_redo = (key == Qt.Key_Y) or (key == Qt.Key_Z and (mods & Qt.ShiftModifier))
                    # 焦点在文本输入框：Ctrl+Z/Ctrl+Y 优先留给输入框撤回文字，绝不误撤存档
                    if self._is_text_input(QApplication.focusWidget()):
                        return False
                    # 有模态对话框打开时：不撤背后主窗口的存档，提示先关弹窗
                    modal = QApplication.activeModalWidget()
                    if modal is not None and modal is not self:
                        if is_undo or is_redo:
                            self.set_status('请先关闭当前对话框，再使用 Ctrl+Z 撤回存档修改')
                            return True
                    if is_undo:
                        self.undo_last()
                        return True
                    if is_redo:
                        self.redo_last()
                        return True
            # 2) 按钮左键点击自动成组：一次点击里的多步 doc 写入合并为一条历史
            elif (et == QEvent.MouseButtonRelease and isinstance(obj, QAbstractButton)
                  and ev.button() == Qt.LeftButton):
                # 跳过纯导航、打开文件、撤回/重做按钮本身（否则按「撤回」按钮会被记进新组）
                skip = (obj is self.b_undo or obj is self.b_redo
                        or isinstance(obj, SidebarButton))
                doc = self.session.doc
                if doc is not None and not skip and not self._in_undo_redo:
                    mgr = self._ensure_undo()
                    if mgr is not None and not mgr._restoring:
                        lbl = obj.text().strip() or None
                        try:
                            mgr.begin_group(lbl)
                            self._btn_grp_pending += 1
                            QTimer.singleShot(0, self._end_btn_group_once)
                        except Exception:
                            pass
        except Exception:
            pass
        return False

    def _end_btn_group_once(self):
        if self._btn_grp_pending <= 0:
            return
        self._btn_grp_pending -= 1
        doc = self.session.doc
        mgr = getattr(doc, 'undo_mgr', None) if doc is not None else None
        if mgr is not None:
            try:
                mgr.end_group()
            except Exception:
                pass

    def undo_last(self):
        return self._do_undo_redo(False)

    def redo_last(self):
        return self._do_undo_redo(True)

    def _sync_dirty_pill(self):
        if self.session.dirty:
            self.mark_dirty()
        else:
            self.pill_lbl.setText('● 已加载')
            self.pill_lbl.setStyleSheet(
                f'color: {T.GREEN_TEXT}; font-size: 12px; font-weight: 600;'
                ' padding: 4px 10px; background: #E4F7E9; border-radius: 10px;')

    def _do_undo_redo(self, is_redo=False):
        if self._in_undo_redo:
            return False
        doc = self.session.doc
        if doc is None:
            self.set_status('请先打开一个存档，再使用撤回功能')
            return False
        mgr = self._ensure_undo()
        if mgr is None:
            return False

        pg = self.page_map if hasattr(self, 'page_map') else None
        # 地图上有未落盘的排队放置：先成组落盘，再一并撤回（玩家按 Ctrl+Z 即撤回刚点的这批）
        if not is_redo and pg is not None and getattr(pg, '_op_queue', None):
            try:
                import undo as _u
            except Exception:
                from core import undo as _u
            with _u.undo_group(doc, '地图批量放置'):
                pg.flush_pending_writes()

        if is_redo and not mgr.can_redo():
            self.set_status('没有可重做的操作（只有先撤回过，才能重做）')
            return False
        if (not is_redo) and not mgr.can_undo():
            self.set_status('没有可撤回的操作（打开存档后的修改才会记入历史）')
            return False

        # 收尾：取消手持移动、隐藏非模态对象选项窗口（防旧偏移引用误写）
        if pg is not None and getattr(pg, '_move_target', None) is not None:
            try:
                pg.cancel_move(silent=True)
            except Exception:
                pass
        dlg = getattr(self, '_obj_opt_dlg', None)
        if dlg is not None:
            try:
                dlg.hide()
            except Exception:
                pass

        self._in_undo_redo = True
        QApplication.setOverrideCursor(Qt.WaitCursor)
        QApplication.processEvents()
        try:
            label = mgr.redo() if is_redo else mgr.undo()
            if label is None:
                return False
            # 重建 session 缓存（触发列表、对象列表、阵营表），保证各页签读到的都是最新数据
            self.session._obj_cache_stale = False
            self.session._build_caches()
            if pg is not None and hasattr(pg, 'on_undo_restored'):
                try:
                    pg.on_undo_restored()
                except Exception:
                    pass
            self.refresh_pages_quiet()
            self._sync_dirty_pill()
            self.b_save_tb.setEnabled(True)
            self._refresh_undo_buttons()
            if is_redo:
                self.set_status('已重做：%s（可继续 Ctrl+Z 撤回）' % label)
            else:
                self.set_status('已撤回：%s（还可 Ctrl+Z 撤回 %d 步）' % (label, mgr.undo_count()))
            return True
        except Exception as e:
            self.set_status('撤回/重做失败：%s' % e)
            QMessageBox.critical(self, '撤回失败', '执行撤回/重做时出错：\n%s\n\n当前内存数据可能处于中间状态，'
                                                   '建议先「另存副本」或重新打开原档。' % e)
            return False
        finally:
            QApplication.restoreOverrideCursor()
            self._in_undo_redo = False

    def _add_page(self, key, w):
        self._pages[key] = w
        self.stack.addWidget(w)

    def switch_page(self, key):
        if key == 'events':
            # 事件与行为编辑统一并入触发器工作台（弹当前选中触发的编辑器）
            self.switch_page('triggers')
            self.page_triggers.open_current_editor()
            return
        if key not in self._pages:
            return
        self.stack.setCurrentWidget(self._pages[key])
        if self.stack.currentWidget() is not self._pages[key]:
            raise RuntimeError('页面栈未切换到目标页：' + key)
        b = self._nav_buttons.get(key)
        if b:
            b.setChecked(True)
        w = self._pages[key]
        if hasattr(w, 'refresh'):
            try:
                w.refresh()
            except Exception as e:
                self.set_status('页面刷新出错：' + str(e))

    def open_object_options(self, kind, ref):
        """双击地图对象：弹出/复用非模态「建筑选项 / 单位选项」窗口。"""
        from .dialogs_options import ObjectOptionsDialogQt
        if getattr(self, '_obj_opt_dlg', None) is None:
            self._obj_opt_dlg = ObjectOptionsDialogQt(self, on_applied=self._on_obj_opt_applied)
        self._obj_opt_dlg.open_target(kind, ref)

    def _on_obj_opt_applied(self, opt):
        self.mark_dirty()
        pg = self._pages.get('map')
        if pg is not None:
            try:
                pg.on_options_applied(opt)
            except Exception:
                pass
        if self.stack.currentWidget() is self.page_objects:
            try:
                self.page_objects.refresh()
            except Exception:
                pass

    def jump_to_trigger(self, sid):
        self.switch_page('triggers')
        if not self.page_triggers.focus_sid(sid):
            self.page_triggers.search.setText(sid)
            self.page_triggers.focus_sid(sid)

    def refresh_pages_quiet(self):
        cur = self.stack.currentWidget()
        if cur is not None and hasattr(cur, 'refresh'):
            try:
                cur.refresh()
            except Exception:
                pass

    def _open_github(self):
        try:
            QDesktopServices.openUrl(QUrl(GH_REPO))
        except Exception as e:
            self.set_status('打开 GitHub 失败：' + str(e) + ' · 地址：' + GH_REPO)

    def set_status(self, text):
        self.status_lbl.setText(text)

    def mark_dirty(self):
        self.session.dirty = True
        self.pill_lbl.setText('● 有未保存修改')
        self.pill_lbl.setStyleSheet(f'color: {T.ORANGE_TEXT}; font-size: 12px; font-weight: 600;'
                                    ' padding: 4px 10px; background: #FFF0E0; border-radius: 10px;')

    def clear_air_walls_action(self):
        """左侧栏「清除空气墙」：先扫描并预览坐标 → 用户确认后清内存（不写原档）。"""
        doc = self.session.doc
        if doc is None:
            QMessageBox.information(self, '清除空气墙', '请先打开一个存档。')
            return False
        try:
            n, cells = doc.air_wall_cells()
        except Exception as e:
            QMessageBox.critical(self, '清除空气墙', '扫描失败：%s' % e)
            return False
        if n == 0:
            self.set_status('空气墙检查：找不到格子表，未做改动')
            QMessageBox.information(self, '清除空气墙', '这个档里找不到格子表，无法检查。')
            return False
        if not cells:
            self.set_status('空气墙检查：干净（共 %d 个格槽，0 处异常）' % n)
            QMessageBox.information(self, '清除空气墙',
                                    '这个档很干净：%d 个格槽全部正常，没有发现空气墙。' % n)
            return False
        preview = '、'.join('(%d,%d)' % (c['x'], c['y'])
                           for c in sorted(cells, key=lambda c: (c['y'], c['x']))[:16])
        more = ' …' if len(cells) > 16 else ''
        ans = QMessageBox.question(
            self, '清除空气墙',
            '发现 %d 处空气墙（共检查 %d 个格槽）：\n\n%s%s\n\n'
            '是否全部清除？\n'
            '（只清「格子有占用标记但没有占用者」的那 1 个字节，不动正常建筑/单位占位；\n'
            '先写内存，另存副本后进游戏重新读档生效）'
            % (len(cells), n, preview, more),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if ans != QMessageBox.Yes:
            self.set_status('空气墙清除已取消（未做改动）')
            return False
        try:
            _n2, cleared = doc.clear_air_walls()
        except Exception as e:
            QMessageBox.critical(self, '清除空气墙', '清除失败：%s' % e)
            return False
        cnt = len(cleared)
        self.mark_dirty()
        self.set_status('已清除 %d 处空气墙（仅内存，另存副本后生效）' % cnt)
        QMessageBox.information(
            self, '已清除空气墙',
            '已清除 %d 处空气墙。\n\n'
            '接下来：点右上角「另存副本…」保存 → 进游戏读取新副本，空气墙就没了。\n'
            '（通行状态是读档那一刻按标记重建的，游戏运行中直接改无效）' % cnt)
        return True

    def clear_limbo_units_action(self):
        """左侧栏「清除无坐标单位」：先扫描预览 → 用户确认后删内存（不写原档）。"""
        doc = self.session.doc
        if doc is None:
            QMessageBox.information(self, '清除无坐标单位', '请先打开一个存档。')
            return False
        from core import limbo_clean
        self.set_status('正在扫描无坐标单位…')
        QApplication.setOverrideCursor(Qt.WaitCursor)
        QApplication.processEvents()
        try:
            info = limbo_clean.scan(doc)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, '清除无坐标单位', '扫描失败：%s' % e)
            return False
        QApplication.restoreOverrideCursor()
        n = info['count']
        if n == 0:
            self.set_status('无坐标单位检查：干净（共 %d 个单位，0 个无坐标）' % info['total_units'])
            QMessageBox.information(
                self, '清除无坐标单位',
                '这个档很干净：共 %d 个单位，没有发现无坐标（limbo）单位。' % info['total_units'])
            return False
        tshown = '、'.join('%s %d' % (t, c) for t, c in info['by_type'][:6])
        hshown = '、'.join('%s %d' % (h, c) for h, c in info['by_house'][:4])
        pct = 100.0 * n / max(1, info['total_units'])
        extra = ''
        if info.get('team_attached'):
            extra = ('\n其中 %d 个还挂在活动小队上（清理时会先按源码规则从小队摘除）。'
                     % info['team_attached'])
        ans = QMessageBox.question(
            self, '清除无坐标单位',
            '发现 %d 个无坐标单位（占全部 %d 个单位的 %.1f%%）：\n\n'
            '兵种：%s\n所属方：%s%s\n\n'
            '这些是生成了但没落到地图上的「limbo」单位，引擎每帧仍会遍历它们，堆多了会拖慢游戏。\n'
            '是否全部清除？\n'
            '（将删除这些单位记录、清零指向它们的外部引用；不动有坐标的正常单位、建筑和触发。\n'
            '只清已经堆在存档里的存量——若地图漏兵源头没断，之后可能还会慢慢再积累。\n'
            '只写内存，另存副本后进游戏重新读档生效）'
            % (n, info['total_units'], pct, tshown, hshown, extra),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if ans != QMessageBox.Yes:
            self.set_status('无坐标单位清理已取消（未做改动）')
            return False
        self.set_status('正在清除 %d 个无坐标单位…' % n)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        QApplication.processEvents()
        try:
            res = limbo_clean.clean(doc)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, '清除无坐标单位', '清理失败：%s' % e)
            return False
        QApplication.restoreOverrideCursor()
        self.refresh_all()
        self.mark_dirty()
        self.set_status('已清除 %d 个无坐标单位（仅内存，另存副本后生效）' % res['removed'])
        gc = res.get('group_counts') or {}
        gc_txt = '、'.join('%s %d→%d' % (k, v[0], v[1]) for k, v in gc.items()) or '—'
        msg = (
            '已清除 %d 个无坐标单位。\n\n'
            '兵种：%s\n'
            '清理外部引用：%d 处；删除记录：%d 个（步兵 %d / 车辆 %d）\n'
            '单位组计数：%s\n'
            '明文大小：%.1f MB → %.1f MB\n\n'
            '接下来：点右上角「另存副本…」保存 → 进游戏读取新副本。\n'
            '提示：本功能清的是已经堆在存档里的存量；如果地图漏兵源头没断，'
            '玩久了之后可能还会慢慢再积累。'
            % (res['removed'],
               '、'.join('%s %d' % (t, c) for t, c in res['by_type'][:6]),
               res['hits_cleared'], res['removed'],
               res['class_counts'].get('infantry', 0), res['class_counts'].get('vehicle', 0),
               gc_txt,
               res['plain_before'] / 1048576.0, res['plain_after'] / 1048576.0))
        QMessageBox.information(self, '已清除无坐标单位', msg)
        return True

    def refresh_all(self):
        s = self.session
        self.refresh_pages_quiet()
        info = s.summary()
        self.file_name_lbl.setText(info['file_name'])
        self.file_meta_lbl.setText('{:.1f} MB · {}'.format(info['size_bytes'] / 1024 / 1024,
                                                           info['map_name']))
        self.tb_path_lbl.setText(os.path.basename(s.path))
        self.pill_lbl.setText('● 已加载')
        self.pill_lbl.setStyleSheet(f'color: {T.GREEN_TEXT}; font-size: 12px; font-weight: 600;'
                                    ' padding: 4px 10px; background: #E4F7E9; border-radius: 10px;')
        self.b_save_tb.setEnabled(True)
        self.set_status('已加载 {}（{} 个单位、{} 个建筑、{} 个触发）'.format(
            info['file_name'], info['units'], info['blds'], info['trigs']))

    # ------------------------------------------------------------------
    def load_path(self, path, game_dir=''):
        if self._worker is not None and self._worker.isRunning():
            self.set_status('正在加载中，请稍候…')
            return
        self.set_status('正在读取并解析存档 {} …'.format(os.path.basename(path)))
        self.b_save_tb.setEnabled(False)
        self.pill_lbl.setText('● 加载中…')
        w = LoadWorker(self.session, path, game_dir, self)
        self._worker = w
        w.ok.connect(self._on_load_ok)
        w.failed.connect(self._on_load_fail)
        w.start()

    def _on_load_ok(self, session):
        self._undo_hooked_doc = None
        mgr = self._ensure_undo()
        if mgr is not None:
            mgr.clear()
        self._refresh_undo_buttons()
        self.refresh_all()

    def _on_load_fail(self, msg):
        self.b_save_tb.setEnabled(self.session.doc is not None)
        self.pill_lbl.setText('● 加载失败')
        self.set_status('存档加载失败：' + msg)
        QMessageBox.critical(self, '无法打开存档', msg)

    def open_save_dialog(self):
        start = os.path.dirname(self.session.path) if self.session.path else (self.session.game_dir or r'E:\YURI')
        path, _ = QFileDialog.getOpenFileName(
            self, '打开存档', start, '红警存档 (*.sav *.SAV *.bin);;所有文件 (*)')
        if path:
            self.load_path(path)

    def save_copy_as(self):
        if self.session.doc is None:
            return
        base, ext = os.path.splitext(os.path.basename(self.session.path))
        desktop = os.path.join(os.path.expanduser('~'), 'Desktop')
        default_dir = desktop if os.path.isdir(desktop) else os.path.dirname(self.session.path)
        default_name = os.path.join(default_dir, '{}_HIG修改{}'.format(base, ext or '.SAV'))
        out, _ = QFileDialog.getSaveFileName(
            self, '另存为新存档（不覆盖原档）', default_name, '红警存档 (*.sav *.SAV)')
        if not out:
            return
        try:
            # 保存前把地图上排队落字节的放置任务全部写完，避免刚刷的兵/刚放的楼漏存
            if hasattr(self.page_map, 'flush_pending_writes'):
                self.page_map.flush_pending_writes()
            saved = self.session.save_copy(out)
        except Exception as e:
            QMessageBox.critical(self, '保存失败', str(e))
            self.set_status('保存失败：' + str(e))
            return
        self.pill_lbl.setText('● 已保存副本')
        self.pill_lbl.setStyleSheet(f'color: {T.GREEN_TEXT}; font-size: 12px; font-weight: 600;'
                                    ' padding: 4px 10px; background: #E4F7E9; border-radius: 10px;')
        self.set_status('副本已保存到：' + saved)
        QMessageBox.information(self, '已生成新存档', '新存档已保存：\n{}\n\n原始存档未被改动，可进游戏读取此副本验证。'.format(saved))


def pick_default_sample():
    """挑一份触发/单位/建筑数据都丰富的真实存档做默认演示。"""
    for cand in (r'E:\YURI\SAVE628D.SAV', r'E:\YURI\SAVE041E.SAV'):
        if os.path.isfile(cand):
            return cand
    saves = sorted(glob.glob(r'E:\YURI\*.SAV') + glob.glob(r'E:\YURI\*.sav'),
                   key=lambda p: os.path.getsize(p), reverse=True)
    return saves[0] if saves else ''
