# -*- coding: utf-8 -*-
"""文本与十六进制浏览页：明文搜索命中列表 + 只读十六进制浏览器（只读不改结构，安全）。"""
import re
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                              QPlainTextEdit, QLineEdit, QTableView, QSplitter,
                              QHeaderView)

from .. import theme as T
from ..pagekit import SplitPage, make_button
from ..widgets import TableModel, FuncFilterProxy, HIGTableView, HIGDelegate, clear_layout


class SearchPage(QWidget):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self._hits = []
        self._view_off = 0

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 20, 28, 20)
        root.setSpacing(14)

        e = QLabel('内存明文检索与二进制查看')
        e.setObjectName('Eyebrow')
        t = QLabel('文本与十六进制')
        t.setObjectName('PageTitle')
        self.sub = QLabel('搜索存档中的 GBK / ASCII 明文（只读浏览，不直接改字节长度以免破坏结构）')
        self.sub.setObjectName('PageSubtitle')
        root.addWidget(e)
        root.addWidget(t)
        root.addWidget(self.sub)

        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.ed_q = QLineEdit()
        self.ed_q.setPlaceholderText('输入要搜索的明文关键字，如：路径点、American、tesla…')
        self.ed_q.setFixedHeight(34)
        self.ed_q.returnPressed.connect(self.do_search)
        b_search = make_button('搜索明文', primary=True, on_click=self.do_search)

        self.ed_off = QLineEdit()
        self.ed_off.setPlaceholderText('偏移，如 0x1A2B3 或 108000')
        self.ed_off.setFixedWidth(190)
        self.ed_off.setFixedHeight(32)
        self.ed_off.returnPressed.connect(self.jump_offset)
        b_jump = make_button('跳转偏移', on_click=self.jump_offset)

        bar.addWidget(self.ed_q, 1)
        bar.addWidget(b_search)
        bar.addSpacing(12)
        bar.addWidget(self.ed_off)
        bar.addWidget(b_jump)
        root.addLayout(bar)

        from ..widgets import Card
        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(14)
        split.setChildrenCollapsible(False)
        root.addWidget(split, 1)

        lcard = Card(None, margins=(6, 6, 6, 6))
        self.model = TableModel([
            {'key': 'hex', 'title': '文件偏移 (Hex)', 'bold': True},
            {'key': 'dec', 'title': '十进制', 'color': '#6E6E73', 'align': 'right'},
        ])
        self.proxy = FuncFilterProxy(None)
        self.proxy.setSourceModel(self.model)
        self.tv = HIGTableView()
        self.tv.setModel(self.proxy)
        self.tv.setItemDelegate(HIGDelegate(self.tv))
        self.tv.verticalHeader().setVisible(False)
        self.tv.verticalHeader().setDefaultSectionSize(38)
        self.tv.setShowGrid(False)
        self.tv.setSelectionBehavior(QTableView.SelectRows)
        self.tv.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tv.selectionModel().selectionChanged.connect(self._on_hit_select)
        lcard.root.addWidget(self.tv)
        split.addWidget(lcard)

        rcard = Card(None, margins=(18, 16, 18, 16))
        rcard.setFixedWidth(520)
        rl = rcard.root
        hdr_l = QHBoxLayout()
        self.hex_title = QLabel('十六进制视图')
        self.hex_title.setStyleSheet(f'font-weight: 700; font-size: 14px; color: {T.TEXT}; border: none;')
        b_prev = make_button('← 上 256B', on_click=lambda: self.page_hex(-256))
        b_next = make_button('下 256B →', on_click=lambda: self.page_hex(256))
        hdr_l.addWidget(self.hex_title)
        hdr_l.addStretch(1)
        hdr_l.addWidget(b_prev)
        hdr_l.addWidget(b_next)
        rl.addLayout(hdr_l)

        self.hex_view = QPlainTextEdit()
        self.hex_view.setReadOnly(True)
        f = QFont('Consolas')
        f.setStyleHint(QFont.Monospace)
        f.setPixelSize(13)
        self.hex_view.setFont(f)
        self.hex_view.setStyleSheet(f'background: #1E1E24; color: #E6E6EB; border-radius: 10px;'
                                    ' border: none; padding: 12px;')
        rl.addWidget(self.hex_view, 1)
        self.hex_view.setPlainText('搜索明文后点选左侧命中行，或在右上角输入偏移跳转。\n\n十六进制区域也可查看偏移附近的 GBK 字符。')
        split.addWidget(rcard)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)

    def do_search(self):
        d = self.host.session.doc
        if d is None:
            return
        q = self.ed_q.text().strip()
        if not q:
            self.host.set_status('请输入要搜索的明文关键字')
            return
        self.host.set_status('正在搜索「{}」…'.format(q))
        try:
            hits = d.search(q, limit=500) or []
        except Exception as e:
            self.host.set_status('搜索失败：' + str(e))
            return
        self._hits = list(hits)
        rows = [{'hex': hex(o), 'dec': str(o), '_off': int(o)} for o in self._hits]
        self.model.set_rows(rows)
        self.sub.setText('关键字「{}」命中 {} 处（最多列 500 处）· 点选左侧任意命中查看上下文'.format(q, len(hits)))
        self.host.set_status('搜索完成：命中 {} 处'.format(len(hits)))
        if rows:
            self.tv.selectRow(0)

    def _on_hit_select(self, *_):
        idxs = self.tv.selectionModel().selectedRows()
        if not idxs:
            return
        r = self.model.row_dict(self.proxy.mapToSource(idxs[0]).row())
        if r:
            off = r['_off']
            self._view_off = max(0, off - 32)
            self.render_hex()

    def jump_offset(self):
        txt = self.ed_off.text().strip().lower()
        try:
            off = int(txt, 16) if txt.startswith('0x') else int(txt)
        except ValueError:
            self.host.set_status('偏移格式不对：支持十进制或 0x 前缀十六进制')
            return
        self._view_off = max(0, off)
        self.render_hex()

    def page_hex(self, delta):
        self._view_off = max(0, self._view_off + delta)
        self.render_hex()

    def render_hex(self):
        d = self.host.session.doc
        if d is None:
            return
        try:
            txt = d.hexdump(self._view_off, 512)
        except Exception as e:
            self.hex_view.setPlainText('读取偏移失败：' + str(e))
            return
        self.hex_title.setText('十六进制视图 · 0x{:08X}'.format(self._view_off))
        self.hex_view.setPlainText(txt)
