# -*- coding: utf-8 -*-
"""页面公共骨架：HIG 页头、筛选栏、表格构建、右侧 Inspector 容器。

所有页面遵循统一的视觉与交互模板：
  页头（eyebrow + 28pt 大标题 + 副标题） → 筛选/操作栏 → 左表格 + 右 Inspector。
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                              QTableView, QSplitter, QHeaderView, QFrame, QPushButton,
                              QScrollArea)

from . import theme as T
from .widgets import (Card, SegmentedControl, SearchField, TableModel, FuncFilterProxy,
                      HIGDelegate, HIGTableView, clear_layout)
from .icons import icon as make_icon


def page_header(eyebrow, title, subtitle=''):
    left = QVBoxLayout()
    left.setSpacing(3)
    e = QLabel(eyebrow)
    e.setObjectName('Eyebrow')
    t = QLabel(title)
    t.setObjectName('PageTitle')
    s = QLabel(subtitle)
    s.setObjectName('PageSubtitle')
    s.setWordWrap(False)
    left.addWidget(e)
    left.addWidget(t)
    left.addWidget(s)
    return left, s


def make_button(text, primary=False, on_click=None):
    b = QPushButton(text)
    if primary:
        b.setObjectName('PrimaryButton')
    if on_click is not None:
        b.clicked.connect(on_click)
    return b


def build_table(columns, accept_pred=None, row_height=42):
    """返回 (table_view, model, proxy)。调用方连接 selectionModel().selectionChanged。"""
    model = TableModel(columns)
    proxy = FuncFilterProxy(accept_pred)
    proxy.setSourceModel(model)
    tv = HIGTableView()
    tv.setModel(proxy)
    tv.setItemDelegate(HIGDelegate(tv))
    tv.verticalHeader().setVisible(False)
    tv.verticalHeader().setDefaultSectionSize(row_height)
    tv.horizontalHeader().setSectionResizeMode(QHeaderView.Fixed)
    if len(columns) > 1:
        tv.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
    else:
        tv.horizontalHeader().setStretchLastSection(True)
    tv.horizontalHeader().setFixedHeight(36)
    tv.setSelectionBehavior(QTableView.SelectRows)
    tv.setSelectionMode(QTableView.SingleSelection)
    tv.setShowGrid(False)
    tv.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    return tv, model, proxy


def select_model_row(tv, model, proxy, src_row):
    idx_p = proxy.mapFromSource(model.index(src_row, 0))
    if idx_p.isValid():
        tv.selectRow(idx_p.row())


class InspectorCard(Card):
    """右栏 Inspector：内置滚动区，每次 set_body(w) 立即替换内容且超高可滚动。"""

    def __init__(self, host=None, width=340, parent=None):
        super().__init__(None, parent=parent, margins=(18, 14, 18, 14))
        self.setFixedWidth(width)
        self.root.setContentsMargins(0, 0, 0, 0)
        self._sa = QScrollArea()
        self._sa.setObjectName('InspScroll')
        self._sa.setWidgetResizable(True)
        self._sa.setStyleSheet('QScrollArea#InspScroll { background: transparent; border: none; }')
        self._sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.root.addWidget(self._sa, 1)
        self._body = None

    def set_body(self, widget):
        if self._body is not None:
            old = self._sa.takeWidget()
            if old is not None:
                old.hide()
                old.setParent(None)
                old.deleteLater()
        self._body = widget
        if widget.layout() is not None:
            widget.layout().setContentsMargins(16, 14, 14, 16)
        self._sa.setWidget(widget)

    def show_empty(self, text='在左侧列表中选择一项查看详情', icon_name='objects'):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 40, 0, 40)
        lay.setSpacing(10)
        ic = QLabel()
        ic.setAlignment(Qt.AlignCenter)
        ic.setPixmap(make_icon(icon_name, '#C7C7CC').pixmap(44, 44))
        t = QLabel(text)
        t.setAlignment(Qt.AlignCenter)
        t.setWordWrap(True)
        t.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 13px;')
        lay.addWidget(ic)
        lay.addWidget(t)
        self.set_body(w)


class SplitPage(QWidget):
    """标准左列表 + 右 Inspector 的页面基类。子类实现 _build_rows / _render_detail。"""

    def __init__(self, host, eyebrow, title, icon_name='objects', inspector_width=340):
        super().__init__(host)
        self.host = host
        self._icon_name = icon_name
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 20, 28, 20)
        root.setSpacing(14)

        self.header_lay, self.sub_lbl = page_header(eyebrow, title)
        root.addLayout(self.header_lay)

        self.bar_lay = QHBoxLayout()
        self.bar_lay.setSpacing(10)
        root.addLayout(self.bar_lay)

        self.split = QSplitter(Qt.Horizontal)
        self.split.setHandleWidth(14)
        self.split.setChildrenCollapsible(False)
        root.addWidget(self.split, 1)

        self.lcard = Card(None, margins=(6, 6, 6, 6))
        self.split.addWidget(self.lcard)
        self.insp = InspectorCard(host, width=inspector_width)
        self.split.addWidget(self.insp)
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 0)

        self._rows = []
        self._accept_pred = None
        self.insp.show_empty()

    def attach_table(self, columns, row_height=42):
        self.tv, self.model, self.proxy = build_table(columns, self._accept, row_height)
        self.lcard.root.addWidget(self.tv)
        self.tv.selectionModel().selectionChanged.connect(self._on_select)
        return self.tv

    def _accept(self, r):
        if self._accept_pred and not self._accept_pred(r):
            return False
        return True

    def set_rows(self, rows, sub_text=None, auto_select=True):
        self._rows = rows
        self.model.set_rows(rows)
        self.proxy.refresh()
        if sub_text is not None:
            self.sub_lbl.setText(sub_text)
        if auto_select and self.proxy.rowCount() > 0:
            self.tv.selectRow(0)

    def selected_row(self):
        idxs = self.tv.selectionModel().selectedRows()
        if not idxs:
            return None
        src = self.proxy.mapToSource(idxs[0])
        return self.model.row_dict(src.row())

    def _on_select(self, *_):
        r = self.selected_row()
        if r is not None:
            self._render_detail(r)

    def _render_detail(self, r):
        self.insp.show_empty()

    def make_kv_box(self, pairs):
        from .widgets import KeyValueRow
        w = QWidget()
        l = QVBoxLayout(w)
        l.setContentsMargins(0, 6, 0, 0)
        l.setSpacing(0)
        for i, (k, v) in enumerate(pairs):
            l.addWidget(KeyValueRow(k, v, last=(i == len(pairs) - 1)))
        return w

    def detail_header(self, w_lay, eyebrow, title, badge=None):
        eb = QLabel(eyebrow)
        eb.setObjectName('Eyebrow')
        t = QLabel(title)
        t.setWordWrap(True)
        t.setStyleSheet(f'font-size: 21px; font-weight: 700; color: {T.TEXT};')
        w_lay.addWidget(eb)
        w_lay.addWidget(t)
        if badge is not None:
            bw = QWidget()
            bl = QHBoxLayout(bw)
            bl.setContentsMargins(0, 2, 0, 0)
            if isinstance(badge, list):
                for b in badge:
                    bl.addWidget(b)
            else:
                bl.addWidget(badge)
            bl.addStretch(1)
            w_lay.addWidget(bw)

    def make_card_box(self, title=None):
        """详情栏内的浅灰分组盒，返回 (box_widget, inner_layout)。"""
        box = QFrame()
        box.setObjectName('SubBox')
        box.setStyleSheet(f'QFrame#SubBox {{ background: #F7F7FA; border: 1px solid {T.BORDER};'
                          ' border-radius: 10px; }}')
        lay = QVBoxLayout(box)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        if title:
            t = QLabel(title)
            t.setStyleSheet(f'font-size: 12px; font-weight: 700; color: {T.TEXT_SEC}; border: none;')
            lay.addWidget(t)
        return box, lay
