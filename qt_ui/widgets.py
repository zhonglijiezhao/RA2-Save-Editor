# -*- coding: utf-8 -*-
"""Apple HIG 通用组件：卡片、指标卡、分段控件、开关、搜索框、表格模型与代理。"""
from PySide6.QtCore import (Qt, Signal, QRectF, QPointF, QSize, QAbstractTableModel,
                           QSortFilterProxyModel, Property, QPropertyAnimation, QEasingCurve)
from PySide6.QtGui import QPainter, QColor, QBrush, QPen, QFont
from PySide6.QtWidgets import (QFrame, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                              QLineEdit, QWidget, QGraphicsDropShadowEffect,
                              QStyledItemDelegate, QStyle, QStyleOptionViewItem, QTableView,
                              QScrollArea)

from . import theme as T
from .icons import icon as make_icon

ROW_ROLE = Qt.UserRole + 1
BADGE_ROLE = Qt.UserRole + 2
COLOR_ROLE = Qt.UserRole + 3
BOLD_ROLE = Qt.UserRole + 4
SUB_COLOR = '#6E6E73'


def clear_layout(lay):
    while lay.count():
        item = lay.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


def add_shadow(widget, blur=28, dy=3, alpha=13):
    eff = QGraphicsDropShadowEffect(widget)
    eff.setBlurRadius(blur)
    eff.setOffset(0, dy)
    eff.setColor(QColor(0, 0, 0, alpha))
    widget.setGraphicsEffect(eff)
    return eff


class Card(QFrame):
    """白底圆角 12 卡片 + 可选标题头。"""

    def __init__(self, title=None, subtitle=None, parent=None, shadow=True, margins=(18, 16, 18, 16)):
        super().__init__(parent)
        self.setObjectName('Card')
        self.setStyleSheet(f"""
            QFrame#Card {{
                background: {T.SURFACE};
                border: 1px solid {T.BORDER};
                border-radius: {T.RADIUS_LG}px;
            }}
        """)
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(*margins)
        self.root.setSpacing(10)
        if title:
            hdr = QHBoxLayout()
            hdr.setSpacing(8)
            tv = QVBoxLayout()
            tv.setSpacing(2)
            tl = QLabel(title)
            tl.setObjectName('CardTitle')
            tv.addWidget(tl)
            if subtitle:
                sl = QLabel(subtitle)
                sl.setObjectName('CardSub')
                tv.addWidget(sl)
            hdr.addLayout(tv)
            hdr.addStretch(1)
            self.header_extra = hdr
            self.root.addLayout(hdr)
        else:
            self.header_extra = None
        if shadow:
            add_shadow(self)

    def add_header_widget(self, w):
        if self.header_extra is not None:
            self.header_extra.addWidget(w)


class StatCard(QFrame):
    """iOS / macOS 仪表盘指标卡：彩色圆角图标底 + 小标题 + 大数字 + 说明。"""

    def __init__(self, title, icon_name, tint, tint_bg, parent=None):
        super().__init__(parent)
        self.setObjectName('StatCard')
        self.setStyleSheet(f"""
            QFrame#StatCard {{
                background: {T.SURFACE};
                border: 1px solid {T.BORDER};
                border-radius: {T.RADIUS_LG}px;
            }}
        """)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(8)
        badge = QLabel()
        badge.setFixedSize(32, 32)
        badge.setAlignment(Qt.AlignCenter)
        badge.setStyleSheet(f'background: {tint_bg}; border-radius: 9px; border: none;')
        badge.setPixmap(make_icon(icon_name, tint).pixmap(20, 20))
        top.addWidget(badge)
        tl = QLabel(title)
        tl.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 13px; font-weight: 600;')
        top.addWidget(tl)
        top.addStretch(1)
        lay.addLayout(top)

        self.value_lbl = QLabel('—')
        self.value_lbl.setStyleSheet(
            f'font-size: 30px; font-weight: 700; color: {T.TEXT}; letter-spacing: -0.5px;')
        lay.addWidget(self.value_lbl)

        self.sub_lbl = QLabel('')
        self.sub_lbl.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 12px;')
        self.sub_lbl.setWordWrap(True)
        lay.addWidget(self.sub_lbl)
        add_shadow(self, blur=24, dy=2, alpha=10)


class SegmentedControl(QWidget):
    """macOS 风格分段控件（灰底圆角槽 + 白色选中滑块）。"""

    currentChanged = Signal(int)

    def __init__(self, items, parent=None):
        super().__init__(parent)
        self._btns = []
        self._index = 0
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(2)
        self.setLayout(lay)
        self.setObjectName('SegRoot')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            QWidget#SegRoot {{
                background: {T.TRACK};
                border-radius: 9px;
            }}
        """)
        for i, text in enumerate(items):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setFlat(True)
            b.setStyleSheet(self._btn_qss(False))
            b.clicked.connect(lambda _=False, idx=i: self.set_current(idx))
            lay.addWidget(b)
            self._btns.append(b)
        if self._btns:
            self._btns[0].setChecked(True)
            self._btns[0].setStyleSheet(self._btn_qss(True))

    def _btn_qss(self, active):
        if active:
            return f"""
                QPushButton {{
                    background: #FFFFFF;
                    color: {T.TEXT};
                    font-weight: 600;
                    font-size: 12px;
                    border: 1px solid #DADADF;
                    border-radius: 7px;
                    padding: 4px 13px;
                }}
            """
        return f"""
            QPushButton {{
                background: transparent;
                color: {T.TEXT};
                font-weight: 400;
                font-size: 12px;
                border: 1px solid transparent;
                border-radius: 7px;
                padding: 4px 13px;
            }}
            QPushButton:hover {{ background: rgba(255,255,255,110); }}
        """

    def set_items(self, items):
        """动态更新文案（保留分段数量不变）。"""
        for b, t in zip(self._btns, items):
            b.setText(t)

    def set_current(self, idx, emit=True):
        if not (0 <= idx < len(self._btns)):
            return
        changed = (idx != self._index)
        self._index = idx
        for i, b in enumerate(self._btns):
            b.setChecked(i == idx)
            b.setStyleSheet(self._btn_qss(i == idx))
        if emit and (changed or True):
            self.currentChanged.emit(idx)


class Switch(QWidget):
    """iOS 风格滑动开关（绿轨道 #34C759）。"""

    toggled = Signal(bool)

    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        self.setFixedSize(44, 26)
        self.setCursor(Qt.PointingHandCursor)
        self._checked = bool(checked)
        self._pos = 1.0 if self._checked else 0.0
        self._anim = QPropertyAnimation(self, b'sliderPos', self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.setEnabled(False)

    def _get_pos(self):
        return self._pos

    def _set_pos(self, v):
        self._pos = float(v)
        self.update()

    sliderPos = Property(float, _get_pos, _set_pos)

    def isChecked(self):
        return self._checked

    def setChecked(self, on, animate=True):
        on = bool(on)
        if on == self._checked and self._pos in (0.0, 1.0):
            self.update()
            return
        self._checked = on
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if on else 0.0)
        if animate:
            self._anim.start()
        else:
            self._set_pos(1.0 if on else 0.0)

    def mouseReleaseEvent(self, ev):
        if self.isEnabled() and ev.button() == Qt.LeftButton:
            self.setChecked(not self._checked)
            self.toggled.emit(self._checked)
        super().mouseReleaseEvent(ev)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = self.rect()
        if not self.isEnabled():
            track = QColor('#D8D8DE') if self._checked else QColor('#EDEDF1')
        else:
            track = QColor(T.GREEN) if self._checked else QColor('#E9E9EB')
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(track))
        p.drawRoundedRect(QRectF(r), 13, 13)

        # 滑块阴影
        d = 22.0
        x = 2.0 + self._pos * (self.width() - 4.0 - d)
        p.setBrush(QBrush(QColor(0, 0, 0, 28)))
        p.drawEllipse(QRectF(x, 3.2, d, d))
        p.setBrush(QBrush(QColor('#FFFFFF')))
        p.drawEllipse(QRectF(x, 2.0, d, d))
        p.end()


class BadgeLabel(QLabel):
    def __init__(self, text, fg=T.ACCENT_SOFT_TEXT, bg=T.ACCENT_SOFT, parent=None):
        super().__init__(text, parent)
        self.setStyleSheet(f"""
            background: {bg}; color: {fg};
            border-radius: 9px; padding: 2px 9px;
            font-size: 11px; font-weight: 600;
        """)


class SearchField(QLineEdit):
    """macOS 浅灰圆角搜索框（带放大镜图标）。"""

    def __init__(self, placeholder='搜索', width=240, parent=None):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setClearButtonEnabled(True)
        self.setFixedWidth(width)
        self.setFixedHeight(32)
        self.addAction(make_icon('search', '#8E8E93'), QLineEdit.LeadingPosition)
        self.setStyleSheet(f"""
            QLineEdit {{
                background: #E9E9EE;
                border: 1px solid transparent;
                border-radius: 8px;
                padding: 4px 10px 4px 6px;
                font-size: 13px;
                color: {T.TEXT};
            }}
            QLineEdit:focus {{
                background: #FFFFFF;
                border: 1px solid {T.ACCENT};
            }}
        """)


class KeyValueRow(QWidget):
    """左灰标签 + 右侧深色的设置项行（底部 1px 分隔线）。"""

    def __init__(self, key, value, parent=None, mono=False, last=False):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 9, 0, 9)
        lay.setSpacing(12)
        k = QLabel(key)
        k.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 13px;')
        v = QLabel(str(value))
        v.setStyleSheet(f'color: {T.TEXT}; font-size: 13px; font-weight: 500;'
                        + (f' font-family: {T.MONO_FAMILY};' if mono else ''))
        v.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lay.addWidget(k)
        lay.addStretch(1)
        lay.addWidget(v)
        self.key_lbl, self.val_lbl = k, v
        self.setObjectName('KVRow')
        if not last:
            self.setStyleSheet(f'QWidget#KVRow {{ border-bottom: 1px solid {T.SEPARATOR}; }}')
            for lb in (k, v):
                lb.setStyleSheet(lb.styleSheet() + ' border-bottom: none;')


class TableModel(QAbstractTableModel):
    """基于 list[dict] 的通用模型。

    columns: list of dict {key, title, align('left'|'right'|'center'), color, bold}
    行数据里若含 '_badge' = {col_key: (text, fg, bg)}，则该列绘制胶囊徽章。
    """

    def __init__(self, columns, rows=None, parent=None):
        super().__init__(parent)
        self.columns = columns
        self.rows = rows or []

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = rows or []
        self.endResetModel()

    def row_dict(self, row):
        if 0 <= row < len(self.rows):
            return self.rows[row]
        return None

    def rowCount(self, parent=None):
        if parent is not None and parent.isValid():
            return 0
        return len(self.rows)

    def columnCount(self, parent=None):
        return len(self.columns)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        r = self.rows[index.row()]
        c = self.columns[index.column()]
        key = c['key']
        if role == Qt.DisplayRole:
            val = r.get(key, '')
            return '' if val is None else str(val)
        if role == Qt.TextAlignmentRole:
            a = c.get('align', 'left')
            if a == 'right':
                return int(Qt.AlignRight | Qt.AlignVCenter)
            if a == 'center':
                return int(Qt.AlignCenter)
            return int(Qt.AlignLeft | Qt.AlignVCenter)
        if role == ROW_ROLE:
            return r
        if role == BADGE_ROLE:
            b = r.get('_badge')
            return b.get(key) if isinstance(b, dict) else None
        if role == COLOR_ROLE:
            if c.get('color'):
                return QColor(c['color'])
            return QColor(T.TEXT if c.get('bold') else '#3A3A3C')
        if role == BOLD_ROLE:
            return bool(c.get('bold'))
        return None

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self.columns[section]['title']
        return None


class FuncFilterProxy(QSortFilterProxyModel):
    """支持谓词过滤的代理（配合分段控件 + 搜索框）。"""

    def __init__(self, predicate, parent=None):
        super().__init__(parent)
        self._pred = predicate
        self._text = ''
        self.setDynamicSortFilter(True)

    def set_text(self, text):
        self._text = (text or '').strip().lower()
        self.invalidateFilter()

    def set_predicate(self, predicate):
        self._pred = predicate
        self.invalidateFilter()

    def refresh(self):
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row, source_parent):
        # 防御重入：某些异常路径下 Qt 会在过滤中再次触发过滤
        if getattr(self, '_in_filter', False):
            return False
        self._in_filter = True
        try:
            model = self.sourceModel()
            if model is None or not hasattr(model, 'row_dict'):
                return False
            r = model.row_dict(source_row)
            if r is None:
                return False
            if self._pred and not self._pred(r):
                return False
            if self._text:
                hay = ' '.join(str(v) for v in r.values() if isinstance(v, (str, int))).lower()
                if self._text not in hay:
                    return False
            return True
        finally:
            self._in_filter = False


class HIGTableView(QTableView):
    """macOS 风格表格：选中与悬停画贯穿整行的连续圆角背景条（而非分格色块）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._hover_row = -1
        self.setMouseTracking(True)

    def mouseMoveEvent(self, ev):
        idx = self.indexAt(ev.position().toPoint() if hasattr(ev, 'position') else ev.pos())
        r = idx.row() if idx.isValid() else -1
        if r != self._hover_row:
            self._hover_row = r
            self.viewport().update()
        super().mouseMoveEvent(ev)

    def leaveEvent(self, ev):
        self._hover_row = -1
        self.viewport().update()
        super().leaveEvent(ev)

    def paintEvent(self, ev):
        m = self.model()
        if m is not None and self.isVisible():
            p = QPainter(self.viewport())
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setPen(Qt.NoPen)
            sel_rows = {i.row() for i in self.selectionModel().selectedRows()} if self.selectionModel() else set()
            for r in range(m.rowCount()):
                if r not in sel_rows and r != self._hover_row:
                    continue
                r0 = self.visualRect(m.index(r, 0))
                if not r0.isValid():
                    continue
                p.setBrush(QBrush(QColor(T.ACCENT_SOFT if r in sel_rows else '#F5F5F9')))
                p.drawRoundedRect(QRectF(4, r0.top() + 2, self.viewport().width() - 8, r0.height() - 4), 7, 7)
            p.end()
        super().paintEvent(ev)


class HIGDelegate(QStyledItemDelegate):
    """细分隔线 + 胶囊徽章 + 省略文字绘制（行选中背景由 HIGTableView 统一绘制）。"""

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(option.rect)

        # 底部细分隔线（选中行不画内部分隔线，保持整块干净）
        if not (option.state & QStyle.State_Selected):
            painter.setPen(QPen(QColor(T.SEPARATOR), 1))
            painter.drawLine(QPointF(rect.left() + 12, rect.bottom() - 0.5),
                             QPointF(rect.right() - 4, rect.bottom() - 0.5))

        # 胶囊徽章
        badge = index.data(BADGE_ROLE)
        if badge:
            text, fg, bg = badge
            f = QFont(painter.font())
            f.setPixelSize(11)
            f.setBold(True)
            painter.setFont(f)
            fm = painter.fontMetrics()
            tw = fm.horizontalAdvance(text) + 16
            align = index.data(Qt.TextAlignmentRole) or Qt.AlignLeft
            if align & Qt.AlignHCenter:
                bx = rect.center().x() - tw / 2
            elif align & Qt.AlignRight:
                bx = rect.right() - 10 - tw
            else:
                bx = rect.left() + 12
            br = QRectF(bx, rect.center().y() - 10, tw, 20)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(QColor(bg)))
            painter.drawRoundedRect(br, 10, 10)
            painter.setPen(QPen(QColor(fg)))
            painter.drawText(br, Qt.AlignCenter, text)
            painter.restore()
            return

        # 普通文字
        text = str(index.data(Qt.DisplayRole) or '')
        color = index.data(COLOR_ROLE) or QColor(T.TEXT)
        if option.state & QStyle.State_Selected:
            pass
        f = QFont(painter.font())
        f.setPixelSize(13)
        if index.data(BOLD_ROLE):
            f.setWeight(QFont.DemiBold)
        painter.setFont(f)
        painter.setPen(QPen(color))
        align = index.data(Qt.TextAlignmentRole) or Qt.AlignLeft
        pad_rect = rect.adjusted(12, 0, -10, -1)
        elided = painter.fontMetrics().elidedText(text, Qt.ElideRight, int(pad_rect.width()))
        painter.drawText(pad_rect, align, elided)
        painter.restore()
