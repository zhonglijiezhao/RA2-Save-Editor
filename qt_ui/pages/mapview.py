# -*- coding: utf-8 -*-
"""地图视图页 · 完整工作台版（真 TMP 1x 原清晰度地图 + 全部原版选位工具 + 完整鼠标交互）。

鼠标规则（2027-01-02 玩家要求调整）：
  · 左键只负责选/放/拿：浏览模式下左键单击单位/建筑拿起（半透明模型跟随鼠标）→ 再左键点目标格放下；
    也可在对象上按住左键直接拖到目标格松开；左键空白处单击只选中该格（绝不拖动地图）。
  · 平移地图只用「右键拖动」或「中键拖动」；右键短按或 Esc 退出手持/取消移动。
  · 双击单位/建筑：弹出地编同款「单位选项 / 建筑选项」非模态窗口（自动取消本次单击拿起，避免误移动）。
  · 单元标记图层：红底绿圈黄 X（地编同款），数据与「列出标记…」同为 doc.cell_markers()。
  · 单位/建筑全走实时精灵层（底图只烘地形/矿/树）⇒ 移动/刷兵/放建筑/删除立即显示、零残影、不重烘全图。
"""
import time

from PySide6.QtCore import Qt, QPointF, QRectF, QTimer
from PySide6.QtGui import QPainter, QColor, QPen, QPixmap, QBrush, QPolygonF, QFont
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox,
                              QCheckBox, QMessageBox, QInputDialog, QDialog)

from .. import theme as T
from ..pagekit import page_header, make_button, InspectorCard
from ..widgets import Card, SegmentedControl, KeyValueRow
from ..map_engine import prepare_snapshot, TrueMapEngine, TrueMapRenderWorker
from ..map_tools import MapToolsPanel

THEATERS = [
    ('TEMPERATE', '温带 (Temperate)'),
    ('SNOW', '雪地 (Snow)'),
    ('URBAN', '城市 (Urban)'),
    ('DESERT', '沙漠 (Desert)'),
    ('NEWURBAN', '新城市 (NewUrban)'),
    ('LUNAR', '月球 (Lunar)'),
]

ZOOM_STEPS = [0.15, 0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0]


class MapCanvas(QWidget):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.setMinimumSize(460, 360)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.zoom = 1.0
        self.offset = QPointF(40, 40)
        self.hover_cell = None
        self.mouse_view = QPointF(0, 0)
        self.mouse_inside = False

        self._pan_btn = None
        self._pan_start = None
        self._pan_off0 = None
        self._pan_moved = False
        self._move_started_on_press = False
        self._last_paint_t = 0.0
        self._last_paint_cell = None
        # ★长按拖动（2027-01-03 玩家要求：单击太容易误操作，改成左键按住一定时间才能拖动）：
        #   普通单击只选中不粘鼠标；按住左键 ≥250ms 不松手才拿起，拖动跟随，松开直接放下。
        self._lp_timer = QTimer(self)
        self._lp_timer.setSingleShot(True)
        self._lp_timer.timeout.connect(self._on_lp_timeout)
        self._lp_pending = None      # (kind, obj) 按住待激活对象
        self._lp_active = False      # 长按已激活拖动中
        self.LP_HOLD_MS = 250

    def cancel_long_press(self):
        self._lp_timer.stop()
        self._lp_pending = None
        self._lp_active = False

    def _on_lp_timeout(self):
        if self._lp_pending is None:
            return
        kind, obj = self._lp_pending
        self._lp_pending = None
        # _lp_pending 非空即说明松开事件尚未到达（松开时会调 cancel_long_press 清空 pending）
        p = self.page
        if p.mode != 'browse':
            return
        p.begin_move_object(kind, obj, self)
        if p.mode == 'move_obj':
            self._lp_active = True
            self._move_started_on_press = True
            self._pan_moved = False
            p.host.set_status('已拿起 {}：拖到目标格松开左键即放下（原地松手不移动；右键取消）'.format(obj.get('type')))
            self.update()

    # ---------- 坐标换算 ----------
    def view_to_world(self, vx, vy):
        return ((vx - self.offset.x()) / self.zoom, (vy - self.offset.y()) / self.zoom)

    def world_to_view(self, wx, wy):
        return (wx * self.zoom + self.offset.x(), wy * self.zoom + self.offset.y())

    def fit_map(self):
        p = self.page
        if p.engine is None or self.width() <= 50:
            return
        self.zoom = max(0.02, min((self.width() - 36) / p.engine.full_w, (self.height() - 36) / p.engine.full_h))
        self.offset = QPointF((self.width() - p.engine.full_w * self.zoom) / 2,
                              (self.height() - p.engine.full_h * self.zoom) / 2)
        p._user_zoomed = True
        self.update()
        p._update_zoom_lbl()

    def center_visible_area(self, reset_zoom=False):
        p = self.page
        if p.engine is None:
            return
        if reset_zoom or not p._user_zoomed:
            self.zoom = 1.0     # 原图 1x 点对点最清晰！
        cx, cy = p.visible_center_cell
        wx, wy = p.engine.cell_center(cx, cy)
        self.offset = QPointF(self.width() / 2.0 - wx * self.zoom,
                              self.height() / 2.0 - wy * self.zoom)
        p._user_zoomed = True
        self.update()
        p._update_zoom_lbl()

    def set_zoom_level(self, z):
        z = max(0.05, min(4.0, float(z)))
        wpt = self.view_to_world(self.width() / 2.0, self.height() / 2.0)
        self.zoom = z
        self.offset = QPointF(self.width() / 2.0 - wpt[0] * z, self.height() / 2.0 - wpt[1] * z)
        self.page._user_zoomed = True
        self.page._update_zoom_lbl()
        self.update()

    def zoom_at(self, factor, center_view=None):
        old_z = self.zoom
        new_z = max(0.05, min(4.0, old_z * factor))
        mp = center_view if center_view is not None else QPointF(self.width() / 2, self.height() / 2)
        wpt = self.view_to_world(mp.x(), mp.y())
        self.zoom = new_z
        self.offset = QPointF(mp.x() - wpt[0] * new_z, mp.y() - wpt[1] * new_z)
        self.page._user_zoomed = True
        self.page._update_zoom_lbl()
        self.update()

    def wheelEvent(self, ev):
        # 滚轮按档位跳：小图缩略可用 0.15~0.75，放大时 1.0/1.5/2.0 像素级清晰
        delta = ev.angleDelta().y()
        z = self.zoom
        nxt = ZOOM_STEPS[-1]
        if delta > 0:
            for s in ZOOM_STEPS:
                if s > z * 1.04:
                    nxt = s
                    break
        else:
            nxt = ZOOM_STEPS[0]
            for s in reversed(ZOOM_STEPS):
                if s < z * 0.96:
                    nxt = s
                    break
        self.set_zoom_at_exact(nxt, ev.position())

    def set_zoom_at_exact(self, new_z, mp):
        wpt = self.view_to_world(mp.x(), mp.y())
        self.zoom = new_z
        self.offset = QPointF(mp.x() - wpt[0] * new_z, mp.y() - wpt[1] * new_z)
        self.page._user_zoomed = True
        self.page._update_zoom_lbl()
        self.update()

    # ---------- 鼠标事件 ----------
    def mousePressEvent(self, ev):
        self.setFocus()
        pos = ev.position()
        p = self.page
        btn = ev.button()

        if btn == Qt.MiddleButton or btn == Qt.RightButton:
            self._start_pan(btn, pos)
            return

        if btn != Qt.LeftButton:
            return

        m = p.mode
        if m == 'browse':
            # 兼容外部代码直接调 begin_move_object 后进入的手持态：点一下放下
            if p._move_target is not None and not self._lp_active:
                self._move_started_on_press = False
                p.drop_move_at_view(pos)
                return
            hit = p.hit_test_view(pos)
            if hit is not None:
                kind, obj = hit
                # 单击只选中不粘鼠标；启动长按计时，≥250ms 仍按住才进入拖动
                p.select_object(kind, obj)
                self.cancel_long_press()
                self._lp_pending = (kind, obj)
                self._pan_btn = None
                self._pan_start = pos
                self._pan_off0 = QPointF(self.offset)
                self._pan_moved = False
                self._lp_timer.start(self.LP_HOLD_MS)
            else:
                self.cancel_long_press()
                # 左键不拖图，只记录按下点用于空白处选中格；平移仅右键/中键
                self._pan_btn = None
                self._pan_start = pos
                self._pan_off0 = QPointF(self.offset)
                self._pan_moved = False
            return

        if m == 'move_obj':
            # 第二次左键按下 = 放下对象
            self._move_started_on_press = False
            p.drop_move_at_view(pos)
            return

        # 各种放置笔刷模式：按下立即贴预览并入队写档，按住拖动可连做（单位/建筑走零阻塞队列）
        self._paint_once_at(pos)
        self._last_paint_t = time.time()

    def _paint_once_at(self, pos):
        p = self.page
        if p.engine is None:
            return
        wx, wy = self.view_to_world(pos.x(), pos.y())
        cell = p.engine.pick_cell(wx, wy)
        if cell is None:
            p.host.set_status('鼠标位置不在地图有效格内')
            return
        if p.mode in ('brush_unit', 'arm_bld'):
            p.enqueue_paint_at_mode(cell[0], cell[1])
        else:
            p.do_paint_at_mode(cell[0], cell[1])
        self._last_paint_cell = cell

    def _start_pan(self, btn, pos):
        self._pan_btn = btn
        self._pan_start = pos
        self._pan_off0 = QPointF(self.offset)
        self._pan_moved = False

    def mouseMoveEvent(self, ev):
        pos = ev.position()
        self.mouse_view = pos
        self.mouse_inside = True
        p = self.page
        if p.engine is not None:
            wx, wy = self.view_to_world(pos.x(), pos.y())
            self.hover_cell = p.engine.pick_cell(wx, wy)
        else:
            self.hover_cell = None

        # 按住拖动平移
        if self._pan_btn is not None and (ev.buttons() & self._pan_btn):
            d = pos - self._pan_start
            if abs(d.x()) + abs(d.y()) > 5:
                self._pan_moved = True
                self.offset = self._pan_off0 + d
                self.update()
                return

        # 浏览模式下单击拿起后按住拖动 >6px ⇒ 继续跟随（松开放下）
        if p.mode == 'move_obj' and self._move_started_on_press:
            d = pos - self._pan_start
            if abs(d.x()) + abs(d.y()) > 6:
                self._pan_moved = True

        # 按住左键连续涂刷（单位/建筑走队列：先贴图再排队写档，拖动不被底层写盘卡住）
        if (p.mode in ('brush_unit', 'arm_bld', 'arm_ovl', 'arm_tree')
                and (ev.buttons() & Qt.LeftButton)):
            if self.hover_cell is not None and self.hover_cell != self._last_paint_cell:
                if (time.time() - self._last_paint_t) >= 0.075:
                    self._last_paint_t = time.time()
                    self._last_paint_cell = self.hover_cell
                    if p.mode in ('brush_unit', 'arm_bld'):
                        p.enqueue_paint_at_mode(self.hover_cell[0], self.hover_cell[1])
                    else:
                        p.do_paint_at_mode(self.hover_cell[0], self.hover_cell[1])
        self.update()

    def mouseReleaseEvent(self, ev):
        btn = ev.button()
        p = self.page
        if self._pan_btn is not None and btn == self._pan_btn:
            was_moved = self._pan_moved
            self._pan_btn = None
            if not was_moved and btn == Qt.RightButton:
                p.handle_right_click_short()
            self.update()
            return

        if btn == Qt.LeftButton:
            if self._lp_active:
                # 长按拖动结束：松手直接放下（原地没挪动则取消不移动，避免无意义写入）
                self._lp_active = False
                self._move_started_on_press = False
                d_lp = (ev.position() - self._pan_start) if self._pan_start is not None else QPointF(0, 0)
                if abs(d_lp.x()) + abs(d_lp.y()) < 5:
                    p.cancel_move(silent=True)
                    p.host.set_status('已取消移动（原地松手，位置未变）')
                else:
                    p.drop_move_at_view(ev.position())
                self.update()
                return
            had_pending = self._lp_pending is not None
            self.cancel_long_press()
            if p.mode == 'move_obj' and self._move_started_on_press:
                was_moved = self._pan_moved
                self._move_started_on_press = False
                if was_moved:
                    p.drop_move_at_view(ev.position())
                else:
                    p.host.set_status('已拿起 %s：移动到目标格再点一下左键放下（右键/Esc 取消）' % p.move_target_name())
                self.update()
            else:
                # 空白处普通左键单击：记录选中格（点在对象上的短按已在 press 时选中对象，不重复改格）
                if not had_pending and p.mode == 'browse' and not self._pan_moved and self.hover_cell is not None:
                    p.on_cell_selected(self.hover_cell[0], self.hover_cell[1])
            return

    def mouseDoubleClickEvent(self, ev):
        # 双击单位/建筑：弹属性窗口（自动取消刚拿起的移动状态）
        ev.accept()
        self.page.handle_double_click(ev.position())

    def leaveEvent(self, ev):
        self.mouse_inside = False
        self.hover_cell = None
        self.update()
        super().leaveEvent(ev)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            self.page.handle_escape()
            ev.accept()
            return
        super().keyPressEvent(ev)

    # ---------- 绘制 ----------
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        # 像素贴图不做平滑插值，1x 点对点与整数倍缩放刀锋锐利（对齐原版 PhotoImage.zoom）
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        p.fillRect(self.rect(), QColor('#22242C'))
        page = self.page
        eng = page.engine

        if eng is None:
            p.setPen(QColor('#D2D2D7'))
            p.setFont(QFont('Microsoft YaHei UI', 11))
            p.drawText(self.rect(), Qt.AlignCenter, page.loading_text)
            p.end()
            return

        # ── 1) 世界层：1x 原尺寸真地图底图（只含地形/矿/树）+ 实时建筑与单位精灵层 ──
        p.save()
        p.translate(self.offset)
        p.scale(self.zoom, self.zoom)
        p.drawPixmap(QRectF(0, 0, eng.full_w, eng.full_h), eng.pm, QRectF(eng.pm.rect()))
        page._draw_live_entities(p, self)
        p.restore()

        # ── 2) 屏幕层：路径点蓝色编号小牌（与原版一致） ──
        if page.chk_wp.isChecked():
            f_wp = QFont('Microsoft YaHei UI')
            f_wp.setPixelSize(10)
            f_wp.setBold(True)
            p.setFont(f_wp)
            for n, (gx, gy) in page.wp_points.items():
                cx, cy = eng.cell_center(gx, gy)
                sx, sy = self.world_to_view(cx, cy)
                r = QRectF(sx - 11, sy - 24, 22, 15)
                p.setPen(QPen(QColor('#003A8C'), 1))
                p.setBrush(QBrush(QColor('#1677FF')))
                p.drawRoundedRect(r, 2, 2)
                p.setPen(QColor('#FFFFFF'))
                p.drawText(r, Qt.AlignCenter, str(n))

        # ── 3) 屏幕层：成功反馈绿圈与胶囊标签 ──
        now = time.time()
        alive = []
        for gx, gy, text, t0 in page.feedback_marks:
            age = now - t0
            if age > 2.0:
                continue
            alive.append((gx, gy, text, t0))
            cx, cy = eng.cell_center(gx, gy)
            sx, sy = self.world_to_view(cx, cy)
            if age < 0.8:
                k = age / 0.8
                r = 6 + 22 * k
                p.setPen(QPen(QColor(52, 199, 89, int(230 * (1 - k))), 2.5))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(QPointF(sx, sy), r, max(3.0, r * 0.55))
            if age < 2.0:
                al = 255 if age < 1.1 else int(255 * max(0.0, (2.0 - age) / 0.9))
                lift = min(14.0, age * 16)
                self._draw_pill(p, sx, sy - 24 - lift, text, (35, 150, 75, al), (255, 255, 255, al))
        page.feedback_marks = alive

        # ── 4) 选中对象高亮（移动拿起期间不画原位蓝框蓝牌，避免挡住占地预览/误以为没拿起来）──
        sel_xy = None
        sel_txt = None
        if page._move_target is None:
            if page.selected_unit is not None:
                u = page.selected_unit
                sel_xy = (u.get('x'), u.get('y'))
                sel_txt = '{} ({}, {})'.format(u.get('type'), u.get('x'), u.get('y'))
            elif page.selected_bld is not None:
                b = page.selected_bld
                sel_xy = (b.get('x'), b.get('y'))
                sel_txt = '{} ({}, {})'.format(b.get('type'), b.get('x'), b.get('y'))
        if sel_xy is not None and sel_xy[0] is not None:
            cx, cy = eng.cell_center(sel_xy[0], sel_xy[1])
            sx, sy = self.world_to_view(cx, cy)
            self._draw_diamond(p, sx, sy, max(self.zoom, 0.3), QColor('#007AFF'), 2.5, QColor(0, 122, 255, 35))
            self._draw_pill(p, sx, sy - 28, sel_txt, (0, 122, 255, 235), (255, 255, 255, 255))

        # ── 5) 鼠标移动跟随（拿起移动幽灵 / 笔刷幽灵 / 格框） ──
        if page.mode == 'move_obj' and page._move_target is not None and self.mouse_inside:
            self._draw_move_ghost(p)
        elif page.mode != 'browse' and self.mouse_inside and self.hover_cell is not None:
            self._draw_brush_ghost(p)
        elif self.mouse_inside and self.hover_cell is not None:
            wx, wy = eng.cell_center(*self.hover_cell)
            sx, sy = self.world_to_view(wx, wy)
            self._draw_diamond(p, sx, sy, max(self.zoom, 0.25), QColor(255, 255, 255, 120), 1.2, None)

        # ── 6) 单元标记图层（地编同款：红底 #AF3516 + 绿圈 #37BF1E + 黄 X #F0E020）──
        if page.chk_marks.isChecked():
            self._draw_cell_marks(p)

        p.end()

    def _draw_cell_marks(self, p):
        """画单元标记并返回画出的个数（只画视野内的，2090 格全图遍历裁剪后 <1ms）。"""
        eng = self.page.engine
        marks = self.page._marks_cache or []
        if not marks:
            return 0
        z = self.zoom
        rx = max(4.5, min(15.0 * z, 24.0))
        ry = max(2.8, min(8.6 * z, 14.0))
        lw = max(1.2, min(2.2, 1.5 * z))
        vw, vh = self.width(), self.height()
        drawn = 0
        ring_pen = QPen(QColor('#37BF1E'), lw)
        ring_pen.setJoinStyle(Qt.RoundJoin)
        fill_brush = QBrush(QColor('#AF3516'))
        cross_pen = QPen(QColor('#F0E020'), max(1.2, lw * 0.85))
        cross_pen.setCapStyle(Qt.RoundCap)
        ex, ey = rx * 0.72, ry * 0.72
        p.setBrush(fill_brush)
        for m in marks:
            cx, cy = eng.cell_center(m['x'], m['y'])
            sx, sy = self.world_to_view(cx, cy)
            if sx < -rx or sy < -ry - 10 or sx > vw + rx or sy > vh + ry + 10:
                continue
            p.setPen(ring_pen)
            p.setBrush(fill_brush)
            p.drawEllipse(QRectF(sx - rx, sy - ry, 2 * rx, 2 * ry))
            p.setPen(cross_pen)
            p.drawLine(QPointF(sx - ex, sy - ey), QPointF(sx + ex, sy + ey))
            p.drawLine(QPointF(sx - ex, sy + ey), QPointF(sx + ex, sy - ey))
            drawn += 1
        # 鼠标悬停在有标记的格上时，提示是哪条触发的标记（避免满屏文字糊住）
        if self.mouse_inside and self.hover_cell is not None and self.page.mode == 'browse':
            hmarks = self.page.marks_at(*self.hover_cell)
            if hmarks:
                m0 = hmarks[0]
                tname = m0.get('trigger_name') or m0.get('trigger') or '（未关联触发）'
                more = ' 等 %d 个标记' % len(hmarks) if len(hmarks) > 1 else ''
                self._draw_tip_card(p, self.mouse_view.x() + 20, self.mouse_view.y() + 18,
                                    '单元标记：' + str(tname) + more,
                                    '标签 {} · CellTag {:08X}'.format(m0.get('tagid') or '?', int(m0.get('cell_key') or 0)),
                                    True)
        return drawn

    def _draw_footprint(self, p, hx, hy, fw, fh):
        """按地基 (fw, fh) 逐格画占地菱形（可放绿 / 被占红），返回整块是否可放。"""
        ok_all = True
        for dx in range(int(fw)):
            for dy in range(int(fh)):
                gx, gy = int(hx) + dx, int(hy) + dy
                ok = self.page.cell_available(gx, gy)
                if not ok:
                    ok_all = False
                cx, cy = self.page.engine.cell_center(gx, gy)
                sx, sy = self.world_to_view(cx, cy)
                if ok:
                    self._draw_diamond(p, sx, sy, self.zoom, QColor('#1FD655'), 2.2, QColor(52, 214, 85, 52))
                else:
                    self._draw_diamond(p, sx, sy, self.zoom, QColor('#FF3B30'), 2.2, QColor(255, 59, 48, 85))
        return ok_all

    def _draw_sprite_at(self, p, gx, gy, tname, house, cls='', facing=0, alpha=0.6, kind='unit'):
        sp = self.page.engine.sprite(tname, house, cls=cls, facing=facing, alpha=alpha, kind=kind)
        cx, cy = self.page.engine.cell_center(gx, gy)
        sx, sy = self.world_to_view(cx, cy)
        if sp is not None:
            pm, dx, dy = sp
            p.drawPixmap(QRectF(sx + dx * self.zoom, sy + dy * self.zoom,
                                pm.width() * self.zoom, pm.height() * self.zoom), pm, QRectF(pm.rect()))
            return True
        return False

    def _draw_move_ghost(self, p):
        page = self.page
        gx, gy = self.hover_cell if self.hover_cell is not None else (0, 0)
        kind, obj = page._move_target
        if kind in ('bld', 'building'):
            tname = str(obj.get('type') or '')
            fw, fh = page.foundation(tname)
            house = page._bld_house_short(obj)
            self._draw_sprite_at(p, gx, gy, tname, house, kind='building', alpha=0.55)
            # 绿格画在贴图之后（最上层），菱形轮廓完整浮在贴图与地面之上不被遮盖
            ok = self._draw_footprint(p, gx, gy, fw, fh)
            self._draw_tip_card(p, self.mouse_view.x() + 20, self.mouse_view.y() - 52,
                                '移动 {} · 占地 {}×{}（{}格）'.format(page.type_label_cn(tname), fw, fh, fw * fh),
                                '放下到 ({}, {}) · {} · 右键取消'.format(gx, gy, '可放置' if ok else '部分格被占用/不可放'), ok)
            return
        sx, sy = self.world_to_view(*page.engine.cell_center(gx, gy))
        p.save()
        p.setOpacity(0.85)
        drawn = self._draw_sprite_at(p, gx, gy, obj.get('type'), obj.get('house'),
                                     cls=str(obj.get('class') or ''), facing=obj.get('facing') or 0, alpha=0.6)
        p.restore()
        if not drawn:
            self._draw_diamond(p, sx, sy, max(self.zoom, 0.4), QColor('#007AFF'), 2, QColor(0, 122, 255, 60))
        self._draw_diamond(p, sx, sy, max(self.zoom, 0.35), QColor('#007AFF'), 1.6, None)
        self._draw_tip_card(p, self.mouse_view.x() + 20, self.mouse_view.y() - 52,
                            '移动 ' + page.type_label_cn(obj.get('type')),
                            '放下到 ({}, {}) · 右键取消'.format(gx, gy), True)

    def _draw_brush_ghost(self, p):
        page = self.page
        eng = page.engine
        hx, hy = self.hover_cell
        cx, cy = eng.cell_center(hx, hy)
        sx, sy = self.world_to_view(cx, cy)
        m = page.mode

        if m in ('brush_unit', 'arm_unit_once'):
            tname = page.tools.unit_type()
            house = page.tools.cb_u_house.currentData() or (page.host.session.doc.player_house() or 'Americans')
            sp = eng.sprite(tname, house, alpha=0.55)
            ok = page.cell_available(hx, hy)
            stroke = QColor('#34C759') if ok else QColor('#FF9500')
            self._draw_diamond(p, sx, sy, max(self.zoom, 0.4), stroke, 2, QColor(52, 199, 89, 45) if ok else QColor(255, 149, 0, 45))
            if sp is not None:
                pm, dx, dy = sp
                p.drawPixmap(QRectF(sx + dx * self.zoom, sy + dy * self.zoom,
                                    pm.width() * self.zoom, pm.height() * self.zoom), pm, QRectF(pm.rect()))
            n = int(page.tools.sp_n.value()) if m == 'brush_unit' else 1
            self._draw_tip_card(p, self.mouse_view.x() + 20, self.mouse_view.y() - 52,
                                '{} × {}'.format(page.type_label_cn(tname), n),
                                '格 ({}, {}) · {}'.format(hx, hy, '可放置' if ok else '该格占用/不可放'), ok)
        elif m == 'arm_bld':
            tname = page.tools.bld_type()
            fw, fh = page.foundation(tname)
            house = page.tools.cb_b_house.currentData() or (page.host.session.doc.player_house() or 'Americans')
            self._draw_sprite_at(p, hx, hy, tname, house, kind='building', alpha=0.55)
            ok = self._draw_footprint(p, hx, hy, fw, fh)
            self._draw_tip_card(p, self.mouse_view.x() + 20, self.mouse_view.y() - 52,
                                '放置 {} · 占地 {}×{}（{}格）'.format(page.type_label_cn(tname), fw, fh, fw * fh),
                                '落点 ({}, {}) · {} · 右键退出'.format(hx, hy, '可放置' if ok else '部分格被占用/不可放'), ok)
        elif m == 'arm_ovl':
            self._draw_diamond(p, sx, sy, max(self.zoom, 0.4), QColor('#34C759'), 2, QColor(52, 199, 89, 50))
            self._draw_tip_card(p, self.mouse_view.x() + 20, self.mouse_view.y() - 52,
                                '覆盖物 ' + page.tools.cb_ovl.currentText()[:20],
                                '铺到 ({}, {}) · 右键退出'.format(hx, hy), True)
        elif m == 'arm_tree':
            self._draw_diamond(p, sx, sy, max(self.zoom, 0.4), QColor('#34C759'), 2, QColor(52, 199, 89, 50))
            self._draw_tip_card(p, self.mouse_view.x() + 20, self.mouse_view.y() - 52,
                                '地形对象 ' + page.tools.cb_tree.currentText(),
                                '放到 ({}, {}) · 右键退出'.format(hx, hy), True)

    def _draw_diamond(self, p, sx, sy, scale, stroke, width, fill=None):
        k = scale
        pts = [(sx, sy - 15 * k), (sx + 30 * k, sy), (sx, sy + 15 * k), (sx - 30 * k, sy)]
        poly = QPolygonF([QPointF(x, y) for x, y in pts])
        pen = QPen(stroke, max(1.2, width))
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        if fill is not None:
            p.setBrush(QBrush(fill))
        else:
            p.setBrush(Qt.NoBrush)
        p.drawPolygon(poly)
        p.setBrush(Qt.NoBrush)

    def _draw_pill(self, p, cx, top_y, text, bg, fg):
        f = QFont('Microsoft YaHei UI')
        f.setPixelSize(12)
        f.setBold(True)
        p.setFont(f)
        fm = p.fontMetrics()
        tw = fm.horizontalAdvance(text) + 20
        r = QRectF(cx - tw / 2, top_y - 21, tw, 22)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor(*bg)))
        p.drawRoundedRect(r, 11, 11)
        p.setPen(QPen(QColor(*fg)))
        p.drawText(r, Qt.AlignCenter, text)

    def _draw_tip_card(self, p, x, y, line1, line2, ok=True):
        f1 = QFont('Microsoft YaHei UI')
        f1.setPixelSize(13)
        f1.setBold(True)
        f2 = QFont('Microsoft YaHei UI')
        f2.setPixelSize(11)
        p.setFont(f1)
        w1 = p.fontMetrics().horizontalAdvance(line1)
        p.setFont(f2)
        w2 = p.fontMetrics().horizontalAdvance(line2)
        bw = max(w1, w2) + 26
        r = QRectF(x, y, bw, 50)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.setBrush(QBrush(QColor(28, 28, 34, 230)))
        p.drawRoundedRect(r, 9, 9)
        p.setFont(f1)
        p.setPen(QColor('#FFFFFF'))
        p.drawText(QRectF(x + 13, y + 5, bw - 20, 20), Qt.AlignLeft, line1)
        p.setFont(f2)
        p.setPen(QColor('#B5F5C8') if ok else QColor('#FFD59E'))
        p.drawText(QRectF(x + 13, y + 25, bw - 20, 18), Qt.AlignLeft, line2)


class MapViewPage(QWidget):
    def __init__(self, host):
        super().__init__(host)
        self.host = host
        self.engine = None
        self.theater = 'TEMPERATE'
        self._theater_inferred = False
        self._render_key = None
        self._gen = 0
        self._worker = None
        self._pending_snap = None
        self.loading_text = '正在后台渲染 1x 原清晰度真地图（TMP 贴图 + 矿树 + 单位/建筑精灵）…'
        self._user_zoomed = False

        # 模式状态：browse / brush_unit / arm_unit_once / arm_bld / arm_ovl / arm_tree / move_obj
        self.mode = 'browse'
        self.sel_cell = None
        self.target_cell = None
        self.selected_unit = None
        self.selected_bld = None
        self._move_target = None       # ('unit', rec) 或 ('bld', b)
        self._move_preview_pos = None  # (gx, gy) 仅绘制用的乐观预览坐标，绝不写进共享 dict
        self._user_zoomed = False

        self.brush_session_count = 0
        self.placed_sprites = []       # [(gx, gy, tname, house, cls)]（仅作本次刷兵记录供自检；绘制走实时精灵层）
        self.feedback_marks = []       # [(gx, gy, text, t0)]
        self.last_brush_error = ''
        self.wp_points = {}
        # 实时精灵层与单元标记缓存（底图不烘实体 ⇒ 移动/放置/删除零重烘、零残影）
        self._ents_units = []          # unit_records() 快照列表
        self._ents_blds = []           # buildings() 快照列表
        self._marks_cache = []         # doc.cell_markers() 快照列表
        self._marks_index = {}         # (x,y) → [marker dict...]（悬停提示 O(1) 查）
        self._fp_cache = {}            # type_upper → (fw, fh)
        self._cn_cache = {}            # type_upper → 中文（ID）
        self._house_rev = None         # int house_key → short 名
        self._rebake_pending = False
        self._markers_dlg = None
        self._last_ov_place = None     # 覆盖物手持最近配置缓存

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(60)
        self._anim_timer.timeout.connect(self._on_anim_tick)

        # 放置任务队列（2027-01-02 玩家反馈：地编放置/删除几乎零延迟）：
        # 鼠标点击瞬间先在画布贴上实色精灵（0ms 视觉反馈），底层写档由 QTimer 每次 1 件在主线程串行执行，
        # 不阻塞鼠标事件流；保存前 flush_pending_writes() 自动把队列全部写完再落盘。
        self._op_queue = []
        self._op_doc = None
        self._op_seq = 0
        self._preview_units = []       # [(token, gx, gy, tname, house, cls)]
        self._preview_blds = []        # [(token, gx, gy, tname, house)]
        self._op_timer = QTimer(self)
        self._op_timer.setInterval(10)
        self._op_timer.timeout.connect(self._process_op_queue)
        self._ents_align_timer = QTimer(self)
        self._ents_align_timer.setSingleShot(True)
        self._ents_align_timer.setInterval(700)
        self._ents_align_timer.timeout.connect(self._on_deferred_ent_align)

        self._bake_timer = QTimer(self)
        self._bake_timer.setSingleShot(True)
        self._bake_timer.setInterval(900)     # 连刷/连续修改停手 0.9 秒后自动重烘底图真贴图
        self._bake_timer.timeout.connect(self._auto_rebake)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 16, 24, 16)
        root.setSpacing(10)
        hl, self.sub = page_header('真地图工作台 · 1x 原清晰度', '地图视图',
                                   '正在准备真地图渲染…')
        root.addLayout(hl)

        # 图 1 工具面板（5 组任务页签）
        self.tools = MapToolsPanel(self)
        root.addWidget(self.tools)

        # 视图行：剧场 / 缩放档位 / 路径点开关 / 图层 / 重烘
        vbar = QHBoxLayout()
        vbar.setSpacing(8)
        self.cb_theater = QComboBox()
        for code, label in THEATERS:
            self.cb_theater.addItem(label, code)
        self.cb_theater.setFixedHeight(30)
        vbar.addWidget(self.cb_theater)

        b_fit = make_button('适应全图', on_click=lambda: self.canvas.fit_map())
        b_cen = make_button('定位选中格/基地', on_click=self.center_sel)
        b_z1 = make_button('1x 原图', on_click=lambda: self.canvas.set_zoom_level(1.0))
        b_z2 = make_button('2x 放大', on_click=lambda: self.canvas.set_zoom_level(2.0))
        self.zoom_lbl = QLabel('1.00x')
        self.zoom_lbl.setStyleSheet(f'color: {T.ACCENT_SOFT_TEXT}; font-weight: 700; font-size: 12px; min-width: 44px;')
        for w in (b_fit, b_cen, b_z1, b_z2, self.zoom_lbl):
            vbar.addWidget(w)

        self.chk_wp = QCheckBox('路径点')
        self.chk_wp.setChecked(True)
        self.chk_wp.toggled.connect(lambda _c: self.canvas.update())
        self.chk_marks = QCheckBox('单元标记')
        self.chk_marks.setChecked(True)
        self.chk_marks.setToolTip('在地图上画出 CellTag 单元标记（红底绿圈黄 X）；悬停标记可查看所属触发')
        self.chk_marks.toggled.connect(lambda _c: self.canvas.update())
        self.chk_ovl_tree = QCheckBox('矿/树')
        self.chk_ovl_tree.setChecked(True)
        self.chk_ovl_tree.toggled.connect(lambda _c: self.render_base(force=True))
        for cb in (self.chk_wp, self.chk_marks):
            vbar.addWidget(cb)
        vbar.addWidget(self.chk_ovl_tree)
        vbar.addWidget(make_button('重烘底图', on_click=lambda: self.render_base(force=True)))
        vbar.addStretch(1)
        self.lbl_zoom_hint = QLabel('')
        self.lbl_zoom_hint.setStyleSheet(f'color: {T.TEXT_SEC}; font-size: 12px;')
        vbar.addWidget(self.lbl_zoom_hint)
        root.addLayout(vbar)

        # 主体：画布 + 右栏 Inspector
        body = QHBoxLayout()
        body.setSpacing(12)
        root.addLayout(body, 1)
        cwrap = Card(None, margins=(6, 6, 6, 6))
        self.canvas = MapCanvas(self)
        cwrap.root.addWidget(self.canvas)
        body.addWidget(cwrap, 1)

        self.insp = InspectorCard(self, width=330)
        body.addWidget(self.insp)
        self.insp.show_empty('双击建筑/单位弹出选项窗口；\n单击单位/建筑可移动位置。', 'map')

        # 兼容旧自检的属性别名
        self.cb_brush_type = self.tools.cb_u_type
        self.cb_brush_house = self.tools.cb_u_house
        self.cb_brush_vet = self.tools.cb_u_vet
        self.sp_brush_n = self.tools.sp_n

    def _update_zoom_lbl(self):
        self.zoom_lbl.setText('{:.2f}x'.format(self.canvas.zoom))
        if self.engine:
            self.lbl_zoom_hint.setText('原图 {}×{}'.format(self.engine.full_w, self.engine.full_h))

    # ------------------------------------------------------------------
    # 模式管理
    def is_brush_mode(self):
        return self.mode == 'brush_unit'

    def set_brush_mode(self, on):
        self.set_mode('brush_unit' if on else 'browse')

    def toggle_brush_unit(self):
        self.set_mode('browse' if self.mode == 'brush_unit' else 'brush_unit')

    def arm_unit_once(self):
        self.set_mode('arm_unit_once')

    def place_units_handheld(self):
        """默认连续放置单位（玩家 2027-01-02：放置默认连刷，去掉单独连刷按钮）。"""
        self.brush_session_count = 0
        self.set_mode('brush_unit')

    def arm_building(self):
        self.set_mode('arm_bld')

    def arm_overlay(self):
        self.set_mode('arm_ovl')

    def arm_tree(self):
        self.set_mode('arm_tree')

    def set_mode(self, m):
        self.mode = m
        if m != 'move_obj':
            self._move_target = None
        brush_on = (m in ('brush_unit', 'arm_unit_once', 'arm_bld', 'arm_ovl', 'arm_tree', 'move_obj'))
        self.canvas.setCursor(Qt.CrossCursor if m != 'browse' and m != 'move_obj' else (Qt.SizeAllCursor if m == 'move_obj' else Qt.ArrowCursor))

        if m != 'browse':
            try:
                self.canvas.cancel_long_press()
            except Exception as e:
                err = str(e)
        chips = {
            'browse': ('浏览模式 · 单击选中 / 长按拖动', False),
            'brush_unit': ('连续放置单位中 · 已放 {} 个'.format(self.brush_session_count), True),
            'arm_unit_once': ('手持放单位：左键放一次收回', True),
            'arm_bld': ('手持放建筑：左键连续放', True),
            'arm_ovl': ('手持铺覆盖物：左键连续铺', True),
            'arm_tree': ('手持种树/放石：左键连续放', True),
            'move_obj': ('移动对象中：点目标格放下', True),
        }
        txt, act = chips.get(m, ('浏览模式', False))
        self.tools.set_status_chip(txt, act)
        if m == 'browse':
            self.sub.setText('浏览模式：左键单击只选中（不粘鼠标），左键按住约 0.25 秒后拖动、松手放下；双击改属性；右键/中键平移，滚轮缩放')
        elif m == 'brush_unit':
            self.sub.setText('连续放置单位：左键点哪放哪、按住拖动换格连刷；右键单击或 Esc 收回')
        else:
            self.sub.setText('手持放置模式：在地图上左键点放，右键或 Esc 收回（仅写内存）')
        self.canvas.update()

    def select_object(self, kind, obj):
        """左键单击：只选中对象并显示右侧详情卡，绝不进入移动/粘鼠标状态。"""
        self.mode = 'browse'
        self._move_target = None
        if kind in ('bld', 'building'):
            self.selected_bld = obj
            self.selected_unit = None
        else:
            self.selected_unit = obj
            self.selected_bld = None
        try:
            if obj.get('x') is not None and obj.get('y') is not None:
                self.sel_cell = (int(obj['x']), int(obj['y']))
                self.tools.ed_x.setText(str(int(obj['x'])))
                self.tools.ed_y.setText(str(int(obj['y'])))
        except Exception as e:
            err = str(e)
        if kind in ('bld', 'building'):
            self.show_bld_quick_inspector(obj)
            name_s = self.type_label_cn(obj.get('type'))
        else:
            house_cn = self.host.session._house_cn(obj.get('house'))
            self.show_unit_inspector(obj, house_cn)
            name_s = self.type_label_cn(obj.get('type'))
        self.tools.set_status_chip('浏览模式 · 单击选中 / 长按拖动', False)
        self.host.set_status('已选中 {}（位置 {}，{}）：按住左键约 0.25 秒后拖动松手可移动，双击改属性，点工具栏删除可删此对象'.format(
            name_s, obj.get('x'), obj.get('y')))
        self.canvas.update()

    def handle_escape(self):
        try:
            self.canvas.cancel_long_press()
        except Exception as e:
            err = str(e)
        if self._move_target is not None:
            self.cancel_move()
        elif self.mode != 'browse':
            self.set_mode('browse')

    def handle_right_click_short(self):
        self.handle_escape()

    # ------------------------------------------------------------------
    # 数据与底图
    def refresh(self):
        d = self.host.session.doc
        if d is None:
            return
        # 换档时丢弃属于旧档的待写队列与临时预览，防止写进新档
        if self._op_doc is not None and self._op_doc is not d:
            self._op_timer.stop()
            self._op_queue.clear()
            self._preview_units.clear()
            self._preview_blds.clear()
        self.tools.refresh_choices()

        try:
            wps = d.waypoints_save() or {}
            self.wp_points = {int(n): (int(xy[0]), int(xy[1])) for n, xy in wps.items()
                              if isinstance(xy, (list, tuple)) and len(xy) >= 2}
        except Exception:
            self.wp_points = {}

        try:
            sz = (d.visible_area() or {}).get('size') or (200, 200)
            # RA2 菱形域几何中心在 (W, H) 附近（如 200×200 时中心 (200,200)）
            self.visible_center_cell = (int(sz[0]), int(sz[1]))
        except Exception:
            self.visible_center_cell = (200, 200)

        if not self._theater_inferred:
            self._theater_inferred = True
            try:
                import tile_render as tr
                mp0 = d.terrain_from_save() or {}
                tiles = {v[0] for v in (mp0.get('terrain') or {}).values()
                         if isinstance(v, (list, tuple)) and v}
                name, _ = tr.infer_theater(self.host.session.game_dir, tiles)
                if name:
                    self.theater = name
            except Exception:
                pass
            idx = self.cb_theater.findData(self.theater)
            if idx >= 0:
                self.cb_theater.blockSignals(True)
                self.cb_theater.setCurrentIndex(idx)
                self.cb_theater.blockSignals(False)

        self._reload_marks()
        self._reload_entities()

        want_key = (d.path, self.cb_theater.currentData(),
                    self.chk_ovl_tree.isChecked(), 'noent_v2')
        if self.engine is None or self._render_key != want_key:
            self.render_base(force=True)
        else:
            self.canvas.update()
            if self.mode == 'browse':
                self.sub.setText('真地图就绪（1x 原清晰度）· 左键单击选中 / 长按约0.25s拖动 · 右键或中键拖动平移')

    def render_base(self, force=False):
        d = self.host.session.doc
        if d is None:
            return
        if self._worker is not None and self._worker.isRunning():
            self.loading_text = '上一帧真地图仍在后台渲染中，马上完成…'
            self.canvas.update()
            self._rebake_pending = True
            return
        self.theater = self.cb_theater.currentData() or 'TEMPERATE'
        self._gen += 1
        if self.engine is None:
            self.canvas.update()
        self.host.set_status('正在后台渲染 1x 原清晰度真地图 {} …'.format(self.theater))
        try:
            snap = prepare_snapshot(d, self.theater)
            w0, h0 = (d.visible_area() or {}).get('size') or (0, 0)
            snap['decl_size'] = (int(w0), int(h0))
        except Exception as e:
            QMessageBox.critical(self, '准备地图数据失败', str(e))
            return
        self._pending_snap = snap
        # 底图只烘地形/覆盖物/矿/树：单位与建筑由主线程精灵层实时绘制 ⇒ 移动/刷兵/放建筑不再重烘底图！
        opts = {'draw_overlays': True, 'draw_trees': self.chk_ovl_tree.isChecked(),
                'draw_entities': False, 'half': False}
        w = TrueMapRenderWorker(snap, self.host.session.game_dir, opts, self._gen, self)
        self._worker = w
        w.done.connect(self._on_base_ready)
        w.failed.connect(self._on_base_failed)
        w.start()

    def schedule_rebake(self, delay_ms=900):
        """防抖自动重烘底图：连刷/连续移动停手后再重烘一次，把新贴图烘进真地图。"""
        self._bake_timer.start(max(100, int(delay_ms)))

    def _auto_rebake(self):
        if self.isVisible() or True:
            self.render_base(force=True)

    def _on_base_ready(self, payload):
        gen, res = payload
        if gen != self._gen:
            return
        qimg, fw, fh, meta, vfs, tdef = res[:6]
        pre = res[6] if len(res) > 6 else None
        snap = self._pending_snap
        self.engine = TrueMapEngine(qimg, fw, fh, meta, snap['mp'],
                                    vfs, tdef, self.host.session.game_dir, snap.get('house_colors', {}),
                                    decl_size=snap.get('decl_size', (0, 0)), pre_sprites=pre)
        d = self.host.session.doc
        self._render_key = (d.path, self.theater,
                            self.chk_ovl_tree.isChecked(), 'noent_v2')
        # 实时实体层：底图不含单位/建筑 ⇒ 绝不清空成空白，按主线程最新 doc 同步实时精灵列表
        self._reload_entities()
        self._reload_marks()
        if self.canvas.zoom <= 0.36 and not self._user_zoomed:
            self.canvas.center_visible_area(reset_zoom=True)
        self.sub.setText('真地图就绪 · 剧场 {} · 1x 原分辨率 {}×{} · 左键移动对象免重烘即时生效'.format(self.theater, fw, fh))
        self._update_zoom_lbl()
        self.host.set_status('真地图渲染完成（{} × {}）'.format(fw, fh))
        self.canvas.update()
        # 若上一轮 worker 运行期间又有覆盖物/树改动被合并挂起，补一次重烘（修复旧版漏烘）
        if self._rebake_pending:
            self._rebake_pending = False
            self.schedule_rebake(150)

    def _on_base_failed(self, msg):
        self.loading_text = '真地图渲染失败：' + msg
        self.canvas.update()
        self.host.set_status('真地图渲染失败：' + msg)

    # ------------------------------------------------------------------
    # 命中检测、选择与移动
    def hit_test_view(self, pos):
        """返回 ('unit', rec) / ('bld', b) 或 None（优先离鼠标屏幕位置最近的单位，再建筑）。"""
        d = self.host.session.doc
        eng = self.engine
        if d is None or eng is None:
            return None
        vx, vy = pos.x(), pos.y()
        best_u = None
        best_d = 16.0   # 屏幕像素容差 16px
        try:
            for u in (self._ents_units or d.unit_records() or []):
                if u.get('in_transport'):
                    continue  # 要塞/载具肚子里的乘客不独立参与点选，点到要塞应选中要塞本体
                ux, uy = u.get('x'), u.get('y')
                if ux is None or uy is None:
                    continue
                cx, cy = eng.cell_center(ux, uy)
                sx, sy = self.canvas.world_to_view(cx, cy)
                # 单位身体在格心上方，命中点略上移 8px
                dist = ((sx - vx) ** 2 + (sy - 8 - vy) ** 2) ** 0.5
                if dist < best_d:
                    best_d = dist
                    best_u = u
        except Exception:
            pass
        if best_u is not None:
            return ('unit', best_u)

        # 按格查建筑（含真实地基多格占地：用 foundation_of，不再误用默认 2×2）
        wx, wy = self.canvas.view_to_world(vx, vy)
        cell = eng.pick_cell(wx, wy)
        if cell is not None:
            gx, gy = cell
            for b in (self._ents_blds or d.buildings() or []):
                fw, fh = self.foundation(b.get('type'))
                if b.get('x') <= gx < b.get('x') + fw and b.get('y') <= gy < b.get('y') + fh:
                    return ('bld', b)
        return None

    # ------------------------------------------------------------------
    # 实时精灵层 / 地基占地 / 中文名 / 单元标记 辅助
    def foundation(self, tname):
        t = str(tname or '').upper()
        if t in self._fp_cache:
            return self._fp_cache[t]
        fw, fh = 1, 1
        try:
            r = self.host.session.doc.foundation_of(t)
            if r and len(r) >= 2:
                fw, fh = max(1, int(r[0])), max(1, int(r[1]))
        except Exception:
            pass
        self._fp_cache[t] = (fw, fh)
        return (fw, fh)

    def _game_types(self):
        d = self.host.session.doc
        return self.tools._game_types(d) if d is not None else None

    def type_cn(self, tid):
        t = str(tid or '').strip()
        if not t:
            return ''
        if t in self._cn_cache:
            return self._cn_cache[t]
        gt = self._game_types()
        cn = ''
        if gt is not None:
            try:
                cn = (gt.label_cn(t) or '').strip()
            except Exception:
                cn = ''
        out = cn or t
        self._cn_cache[t] = out
        return out

    def type_label_cn(self, tid):
        t = str(tid or '').strip()
        cn = self.type_cn(t)
        if cn and cn.upper() != t.upper():
            return '{}（{}）'.format(cn, t)
        return t

    def _bld_house_short(self, b):
        h = b.get('house')
        if h is None:
            return ''
        if isinstance(h, int) or (isinstance(h, str) and h.isdigit()):
            if self._house_rev is None:
                try:
                    self._house_rev = {v: k for k, v in (self.host.session.doc.house_keys() or {}).items()}
                except Exception:
                    self._house_rev = {}
            return str(self._house_rev.get(int(h), str(h)))
        return str(h)

    def _reload_entities(self):
        """从当前 doc 重新拉取单位/建筑快照供实时精灵层绘制（仅内存列表，不烘底图）。"""
        d = self.host.session.doc
        if d is None:
            self._ents_units, self._ents_blds = [], []
            return
        try:
            self._ents_units = list(d.unit_records() or [])
        except Exception:
            self._ents_units = []
        try:
            self._ents_blds = list(d.buildings() or [])
        except Exception:
            self._ents_blds = []

    def _reload_marks(self):
        d = self.host.session.doc
        try:
            ms = list(d.cell_markers() or []) if d is not None else []
        except Exception:
            ms = []
        self._marks_cache = ms
        idx = {}
        for m in ms:
            idx.setdefault((int(m['x']), int(m['y'])), []).append(m)
        self._marks_index = idx

    def marks_at(self, x, y):
        return self._marks_index.get((int(x), int(y)), [])

    def _draw_live_entities(self, p, canvas):
        """在世界变换（translate+scale）内画视野内的建筑与单位精灵（跳过正在拿起的那个对象）。"""
        eng = self.engine
        if eng is None:
            return
        # 当前视野在世界 1x 逻辑画布里的范围
        wx0 = -canvas.offset.x() / canvas.zoom - 120
        wy0 = -canvas.offset.y() / canvas.zoom - 160
        wx1 = wx0 + canvas.width() / canvas.zoom + 240
        wy1 = wy0 + canvas.height() / canvas.zoom + 280
        mt = self._move_target

        def _draw(kind_s, row, house, tname):
            gx, gy = row.get('x'), row.get('y')
            if gx is None or gy is None:
                return
            cx, cy = eng.cell_center(gx, gy)
            if cx < wx0 or cx > wx1 or cy < wy0 or cy > wy1:
                return
            sp = eng.sprite(tname, house,
                            cls=('' if kind_s == 'building' else str(row.get('class') or '')),
                            facing=(row.get('facing') or 0) if kind_s == 'unit' else 0,
                            alpha=1.0, kind=kind_s)
            if sp is None:
                # 未预热到的罕见组合：退化成占位小菱形，保证位置可见
                canvas._draw_diamond(p, cx, cy, max(0.5, 1.0), QColor('#34C759'), 1.2, QColor(52, 199, 89, 90))
                return
            pm, dx, dy = sp
            p.drawPixmap(int(cx + dx), int(cy + dy), pm)

        pv = self._move_preview_pos
        for b in self._ents_blds:
            is_moving = (mt is not None and mt[0] in ('bld', 'building')
                         and mt[1].get('base') == b.get('base'))
            if is_moving and pv is None:
                continue
            row = dict(b, x=pv[0], y=pv[1]) if (is_moving and pv is not None) else b
            _draw('building', row, self._bld_house_short(b), b.get('type'))
        for u in self._ents_units:
            if u.get('in_transport'):
                continue  # 车内乘客不画在地图表面（只显示宿主载具/要塞）
            is_moving = (mt is not None and mt[0] == 'unit' and (
                (mt[1].get('off') is not None and mt[1].get('off') == u.get('off'))
                or mt[1] is u))
            if is_moving and pv is None:
                continue
            row = dict(u, x=pv[0], y=pv[1]) if (is_moving and pv is not None) else u
            _draw('unit', row, u.get('house'), u.get('type'))

        # 已点击确认、尚在排队落字节的预览精灵（与正式层同贴图绘制 ⇒ 落盘并入正式层时同位置无缝衔接）
        for (_tk, gx, gy, tname, house) in self._preview_blds:
            _draw('building', {'x': gx, 'y': gy}, house, tname)
        for (_tk, gx, gy, tname, house, cls) in self._preview_units:
            _draw('unit', {'x': gx, 'y': gy, 'class': cls}, house, tname)

    def move_target_name(self):
        if not self._move_target:
            return ''
        kind, obj = self._move_target
        return self.type_label_cn(obj.get('type'))

    def begin_move_object(self, kind, obj, canvas=None):
        if kind == 'unit' and obj.get('in_transport'):
            self.host.set_status('这是要塞/载具肚子里的乘客，请直接移动装它的那台要塞/载具')
            QMessageBox.information(self, '车内乘客不可单独移动',
                                    '这个单位（%s）装在一台要塞/载具里面。\n\n'
                                    '请在地图上点击那台要塞/载具本体来移动它，车里的兵会随车一起移动。\n'
                                    '（不允许单独拖动乘客，否则会导致存档读档崩溃）' % (obj.get('type'),))
            return False
        self._move_target = (kind, obj)
        self.mode = 'move_obj'
        self.selected_unit = obj if kind == 'unit' else None
        self.selected_bld = obj if kind == 'bld' else None
        # ★同步选中格：左键点对象直接进拿起模式，若不写 sel_cell 则「删除」等按格工具找不到刚点的对象
        try:
            if obj.get('x') is not None and obj.get('y') is not None:
                self.sel_cell = (int(obj['x']), int(obj['y']))
                self.tools.ed_x.setText(str(int(obj['x'])))
                self.tools.ed_y.setText(str(int(obj['y'])))
        except Exception:
            pass
        self.tools.set_status_chip('移动对象中：点目标格放下', True)
        if kind == 'unit':
            house_cn = self.host.session._house_cn(obj.get('house'))
            self.show_unit_inspector(obj, house_cn)
        else:
            self.show_bld_quick_inspector(obj)
        self.canvas.setCursor(Qt.SizeAllCursor)
        self.host.set_status('拿起 {}：移到目标位置点左键放下（或按住拖到目标松开），双击可看属性'.format(obj.get('type')))
        self.canvas.update()

    def cancel_move(self, silent=False):
        self._move_target = None
        self._move_preview_pos = None
        self.canvas._move_started_on_press = False
        if self.mode == 'move_obj':
            self.set_mode('browse')
        if not silent:
            self.host.set_status('已取消移动，对象保持在原位')
        self.canvas.update()

    def drop_move_at_view(self, pos):
        if self._move_target is None or self.engine is None:
            return False
        wx, wy = self.canvas.view_to_world(pos.x(), pos.y())
        cell = self.engine.pick_cell(wx, wy)
        if cell is None:
            self.host.set_status('目标位置不在地图有效格内，未移动')
            return False
        return self.drop_move_to_cell(cell[0], cell[1])

    def drop_move_to_cell(self, gx, gy):
        if self._move_target is None:
            return False
        kind, obj = self._move_target
        d = self.host.session.doc
        gx, gy = int(gx), int(gy)
        # ★零迟滞两段式：先让目标位置画面立刻出现（乐观更新本地精灵快照 + 立即重绘），
        #   再执行底层字节写入（约 0.2~0.5s），完成后按真实 doc 重新对齐。全程不重烘全图、无残影。
        src_x, src_y = obj.get('x'), obj.get('y')
        old_lv_src = self.engine.level_of(src_x, src_y) if (self.engine and src_x is not None) else 0
        # 注意：obj / _ents_blds 元素与 doc.buildings() 缓存共享 dict，绝不能提前改它们的 x,y！
        # 只设绘制层的 _move_preview_pos 并立即重绘一帧，底层 move_building_to 才能读到真实原坐标 ox,oy。
        self._move_preview_pos = (gx, gy)
        self.canvas.repaint()
        try:
            if kind == 'unit':
                d.set_unit_cell(obj, gx, gy)
            else:
                new_lv = self.engine.level_of(gx, gy) if self.engine else 0
                d.move_building_to(obj['base'], gx, gy, lv_delta=(new_lv - old_lv_src))
            # 底层落点完成后再解除预览并同步真实 doc（若底层微调落点也能反映出来）
            self._move_preview_pos = None
            self._reload_entities()
            self._reload_marks()             # 单元标记若挂在该格附近，引用与坐标一并刷新
            self.mark_dirty_safe()
            self.host.set_status('✓ 已将 {} 移到 ({}, {})（仅内存，另存副本生效）'.format(
                obj.get('type'), gx, gy))
            self.feedback_marks.append((gx, gy, '✓ 移动完成', time.time()))
            self._anim_timer.start()
            self._move_target = None
            self.canvas._move_started_on_press = False
            self.set_mode('browse')
            if kind == 'unit':
                u_now = next((u for u in self._ents_units
                              if obj.get('off') is not None and u.get('off') == obj.get('off')), obj)
                self.selected_unit = u_now
                self.selected_bld = None
                self.show_unit_inspector(u_now, self.host.session._house_cn(u_now.get('house')))
            elif kind == 'bld':
                b_now = next((b for b in self._ents_blds if b.get('base') == obj.get('base')), obj)
                self.selected_bld = b_now
                self.selected_unit = None
                self.show_bld_quick_inspector(b_now)
            self.canvas.update()
            return True
        except Exception as e:
            self._move_preview_pos = None
            self._reload_entities()
            self._reload_marks()
            self.host.set_status('移动失败（未生效）：' + str(e))
            QMessageBox.critical(self, '移动失败', str(e))
            self.cancel_move(silent=True)
            return False

    def handle_double_click(self, pos):
        # 取消因双击第一下点击引起的拿起状态，避免误移动
        if self.mode == 'move_obj' and self._move_target is not None:
            self.cancel_move(silent=True)
        hit = self.hit_test_view(pos)
        if hit is None:
            return
        kind, obj = hit
        if kind == 'building' or kind == 'bld':
            self.host.open_object_options('building', obj['base'])
        else:
            self.host.open_object_options('unit', obj['off'])

    def on_cell_selected(self, gx, gy):
        self.sel_cell = (int(gx), int(gy))
        self.target_cell = (int(gx), int(gy))
        self.tools.ed_x.setText(str(int(gx)))
        self.tools.ed_y.setText(str(int(gy)))
        if self.engine is not None and self.mode == 'browse':
            pos = QPointF(*self.canvas.world_to_view(*self.engine.cell_center(gx, gy)))
            hit = self.hit_test_view(pos)
            if hit is not None:
                kind, obj = hit
                if kind == 'unit':
                    self.selected_unit = obj
                    self.selected_bld = None
                    self.show_unit_inspector(obj, self.host.session._house_cn(obj.get('house')))
                else:
                    self.selected_bld = obj
                    self.selected_unit = None
                    self.show_bld_quick_inspector(obj)
                self.canvas.update()
                return
        self.selected_unit = None
        self.selected_bld = None
        self.canvas.update()

    # ------------------------------------------------------------------
    # 笔刷与放置（全部仅写内存，不挪平地）
    def cell_available(self, gx, gy):
        try:
            return not bool(self.host.session.doc.cell_taken(int(gx), int(gy)))
        except Exception:
            return True

    # ------------------------------------------------------------------
    # 放置队列（零鼠标阻塞）：点击即贴预览 → QTimer 单线程逐件落字节 → 停手对齐真实记录
    def enqueue_paint_at_mode(self, gx, gy):
        d = self.host.session.doc
        if d is None or self.engine is None:
            return
        if self._op_doc is not d:
            self._op_doc = d
        gx, gy = int(gx), int(gy)
        m = self.mode
        self._op_seq += 1
        tk = self._op_seq
        if m == 'brush_unit':
            tname = self.tools.unit_type()
            house = (self.tools.cb_u_house.currentData() or (d.player_house() or 'Americans'))
            vet = int(self.tools.cb_u_vet.currentData() or 0)
            n = max(1, int(self.tools.sp_n.value()))
            ucls = 'infantry' if (d.unit_type_index().get(tname.upper(), {}).get('class') == 'infantry') else 'vehicle'
            for _ in range(n):
                self._preview_units.append((tk, gx, gy, tname, house, ucls))
            self._op_queue.append(('unit', (tname, house, vet, gx, gy, n), tk))
        elif m == 'arm_bld':
            tname = self.tools.bld_type()
            house = self.tools.cb_b_house.currentData()
            h_short = house or (d.player_house() or 'Americans')
            self._preview_blds.append((tk, gx, gy, tname, h_short))
            self._op_queue.append(('bld', (tname, gx, gy, house), tk))
        else:
            self.do_paint_at_mode(gx, gy)
            return
        self.canvas.update()            # 立即把预览贴图上屏（0ms 视觉反馈）
        if not self._op_timer.isActive():
            self._op_timer.start()

    def _run_one_op(self, item):
        """同步执行队列中的一个任务（在调用线程主线程运行，保证 SaveDoc 串行访问）。"""
        kind, payload, tk = item
        d = self.host.session.doc
        ok, err, placed = False, '', []
        if kind == 'unit':
            tname, house, vet, gx, gy, n = payload
            ok_cnt, err, placed = self.host.session.spawn_units(
                tname, house, vet, gx, gy, n=n, auto_nudge=False)
            ok = ok_cnt > 0
            self._preview_units = [p for p in self._preview_units if p[0] != tk]
            if ok:
                self.brush_session_count += ok_cnt
                now = time.time()
                for p in placed:
                    px, py = int(p['x']), int(p['y'])
                    self.placed_sprites.append((px, py, p['type'], p.get('house') or house, p.get('class', '')))
                    self.feedback_marks.append((px, py, '✓ ' + str(p['type']), now))
                    self._ents_units.append({'x': px, 'y': py, 'type': p.get('type') or tname,
                                             'house': p.get('house') or house,
                                             'class': p.get('class') or '', 'facing': 0, 'off': None})
                if not self._anim_timer.isActive():
                    self._anim_timer.start()
                self.host.set_status('✓ 已放置 {} × {} → 落点 ({}, {})（累计 {} 个）· 仅内存未落盘'.format(
                    tname, len(placed), placed[-1]['x'], placed[-1]['y'], self.brush_session_count))
            else:
                self.host.set_status('⚠ 未放置 {} @({}, {})：{}'.format(tname, gx, gy, err or '放不下'))
        elif kind == 'bld':
            tname, gx, gy, house = payload
            self._preview_blds = [p for p in self._preview_blds if p[0] != tk]
            try:
                info = d.add_placed_building(tname, gx, gy, house=house)
                px, py = info.get('cell', (gx, gy)) if isinstance(info, dict) else (gx, gy)
                self._reload_blds_only()
                self.feedback_marks.append((int(px), int(py), '✓ ' + str(tname), time.time()))
                if not self._anim_timer.isActive():
                    self._anim_timer.start()
                self.host.set_status('✓ 已放置建筑 {} @({}, {})（仅内存）'.format(self.type_label_cn(tname), px, py))
                ok = True
            except Exception as e:
                err = str(e)
                self.host.set_status('⚠ 放置建筑 {} 失败：{}'.format(tname, str(e)[:120]))
        if ok:
            self.mark_dirty_safe()
        self.canvas.update()
        return ok, err

    def _process_op_queue(self):
        if self._op_doc is not None and self._op_doc is not self.host.session.doc:
            self._op_queue.clear()
            self._preview_units.clear()
            self._preview_blds.clear()
            self._op_timer.stop()
            return
        if not self._op_queue:
            self._op_timer.stop()
            self._ents_align_timer.start()   # 停手 0.7s 后统一对齐真实 off/朝向/型号字段
            return
        self._run_one_op(self._op_queue.pop(0))

    def _on_deferred_ent_align(self):
        if self._op_queue:
            self._ents_align_timer.start()
            return
        self._reload_entities()
        self.canvas.update()

    def flush_pending_writes(self):
        """保存前调用：把队列里已确认放置的单位/建筑全部写进内存并清临时预览（不丢单）。"""
        self._op_timer.stop()
        while self._op_queue:
            self._run_one_op(self._op_queue.pop(0))
        self._preview_units.clear()
        self._preview_blds.clear()
        self._ents_align_timer.stop()
        self._reload_entities()
        self.canvas.update()

    def _reload_blds_only(self):
        """只重拉建筑列表（~0.05s），不动单位列表，用于放/删建筑后即时同步显示。"""
        d = self.host.session.doc
        if d is None:
            self._ents_blds = []
            return
        try:
            d._blds = None
            self._ents_blds = list(d.buildings() or [])
        except Exception:
            pass

    def _place_unit_core(self, tname, house, vet, gx, gy, n=1, auto_nudge=False):
        d = self.host.session.doc
        if d is None:
            return 0
        ok, err, placed = self.host.session.spawn_units(tname, house, vet, gx, gy,
                                                        n=n, auto_nudge=auto_nudge)
        now = time.time()
        if ok > 0:
            for p in placed:
                px, py = int(p['x']), int(p['y'])
                self.placed_sprites.append((px, py, p['type'], p.get('house') or house, p.get('class', '')))
                self.feedback_marks.append((px, py, '✓ ' + str(p['type']), now))
                # 增量并入实时单位精灵列表（不整表重拉、不重烘底图 ⇒ 连刷零迟滞）
                self._ents_units.append({'x': px, 'y': py, 'type': p.get('type') or tname,
                                         'house': p.get('house') or house,
                                         'class': p.get('class', ''), 'facing': p.get('facing') or 0,
                                         'off': p.get('off')})
            self.brush_session_count += ok
            self.tools.chip.setText('连刷笔刷中 · 本次 {} 个'.format(self.brush_session_count) if self.mode == 'brush_unit'
                                    else '本次已放 {} 个'.format(self.brush_session_count))
            self.last_brush_error = ''
            self.mark_dirty_safe()
            self.host.set_status('✓ 已放置 {} × {} → 落点 ({}, {})（累计 {} 个）· 仅内存未落盘'.format(
                tname, len(placed), placed[-1]['x'], placed[-1]['y'], self.brush_session_count))
            if not self._anim_timer.isActive():
                self._anim_timer.start()
            self.canvas.update()
            return ok
        else:
            self.last_brush_error = err or '该格放不下'
            self.host.set_status('⚠ 未放置 {} @({}, {})：{}（落点被占或地形受限，请点其它格）'.format(
                tname, gx, gy, self.last_brush_error))
            return 0

    def place_brush_at(self, gx, gy):
        """连续刷兵笔刷单次入口（严格落点不挪平地，除非界面无此选项按原版默认 auto_nudge=False）。"""
        tname = self.tools.unit_type()
        house = self.tools.cb_u_house.currentData() or (self.host.session.doc.player_house() or 'Americans')
        vet = int(self.tools.cb_u_vet.currentData() or 0)
        n = int(self.tools.sp_n.value())
        return self._place_unit_core(tname, house, vet, gx, gy, n=n, auto_nudge=False)

    def do_paint_at_mode(self, gx, gy):
        """画布左键/拖动对当前手持模式的单次执行。"""
        m = self.mode
        if m == 'brush_unit':
            self.place_brush_at(gx, gy)
        elif m == 'arm_unit_once':
            ok = self._place_unit_core(self.tools.unit_type(),
                                       self.tools.cb_u_house.currentData() or (self.host.session.doc.player_house() or 'Americans'),
                                       int(self.tools.cb_u_vet.currentData() or 0), gx, gy, n=1, auto_nudge=False)
            if ok:
                self.set_mode('browse')   # 放一次自动收回（原版行为）
        elif m == 'arm_bld':
            self._do_place_building(gx, gy, quiet=True)
        elif m == 'arm_ovl':
            self._do_place_overlay(gx, gy, quiet=True)
        elif m == 'arm_tree':
            self._do_place_tree(gx, gy, quiet=True)

    # ---------- 单位行 ----------
    def _sel_or_mouse_cell(self):
        if self.sel_cell is not None:
            return self.sel_cell
        if self.canvas.hover_cell is not None:
            return self.canvas.hover_cell
        return None

    def place_unit_to_sel(self):
        cell = self._sel_or_mouse_cell()
        if cell is None:
            self.host.set_status('请先点选一个格子再点「放选中格」')
            return
        tname = self.tools.unit_type()
        house = self.tools.cb_u_house.currentData() or (self.host.session.doc.player_house() or 'Americans')
        vet = int(self.tools.cb_u_vet.currentData() or 0)
        self._place_unit_core(tname, house, vet, cell[0], cell[1], n=int(self.tools.sp_n.value()), auto_nudge=False)

    def delete_units_at_sel(self):
        """删除单位：优先删「手里正拿着的 / 当前选中的」那一台；无选中时按鼠标悬停格或选中格删地面单位。"""
        d = self.host.session.doc
        if d is None:
            self.host.set_status('请先打开一个存档')
            return False
        fresh_units = list(d.unit_records() or [])
        by_key = {u['key']: u for u in fresh_units}
        us = []
        single_picked = False
        # ① 当前手里拿着的对象（左键刚点过要塞/单位时处于此态）
        if self._move_target is not None and self._move_target[0] == 'unit':
            cand = self._move_target[1]
            cur = by_key.get(cand.get('key'))
            if cur is not None and not cur.get('in_transport'):
                us = [cur]
        # ② 当前选中的单位（Inspector 正在显示的那台）
        if not us and self.selected_unit is not None:
            cand = self.selected_unit
            cur = by_key.get(cand.get('key'))
            if cur is not None and not cur.get('in_transport'):
                us = [cur]
        single_picked = bool(us)
        # ③ 鼠标悬停格上的地面单位
        if not us and self.canvas.hover_cell is not None:
            hx, hy = self.canvas.hover_cell
            us = [u for u in fresh_units
                  if u.get('x') == hx and u.get('y') == hy and not u.get('in_transport')]
        # ④ 选中格上的地面单位
        if not us and self.sel_cell is not None:
            gx, gy = self.sel_cell
            us = [u for u in fresh_units
                  if u.get('x') == gx and u.get('y') == gy and not u.get('in_transport')]
        if not us:
            self.host.set_status('没有可删除的选中单位，请先左键点选一台地面单位/载具（或选中它所在的格子）')
            return False
        gx, gy = int(us[0].get('x') or 0), int(us[0].get('y') or 0)
        names = '、'.join(sorted({str(u.get('type')) for u in us})[:6])
        # 统计目标载具肚子里的乘客，提示将连带删除（底层 remove_unit 已自动连带安全删除）
        pass_types = []
        for u in us:
            try:
                pass_types.extend(p.get('type') for p in d.transport_passengers(u))
            except Exception:
                pass_types = list(pass_types)  # 统计失败时沿用已收集结果，不影响删除确认
        extra_note = ''
        if pass_types:
            from collections import Counter
            pc_txt = '、'.join('%s×%d' % (t, n) for t, n in Counter(pass_types).most_common(6))
            extra_note = ('\n\n⚠ 所选载具内还装着 %d 个乘客（%s），将连同载具一起删除，'
                          '不会把乘客留在原地。' % (len(pass_types), pc_txt))
        if single_picked:
            msg = '确定删除选中的单位 {} @({}, {}) 吗？{}\n仅改内存，另存副本后生效。'.format(names, gx, gy, extra_note)
        else:
            msg = '确定删除 ({}, {}) 上的 {} 个地面单位（{}）吗？{}{}\n仅改内存，另存副本后生效。'.format(gx, gy, len(us), names, extra_note)
        if QMessageBox.question(self, '删除单位', msg) != QMessageBox.Yes:
            return False

        # 乐观从画面移除，再按 key 从最新记录逐个删除（每次删后字节偏移会漂，按 key 重定位最稳）
        drop_keys = {u['key'] for u in us}
        self._ents_units = [u for u in self._ents_units if u.get('key') not in drop_keys]
        if single_picked:
            self.placed_sprites = [p for p in self.placed_sprites if not (p[0] == gx and p[1] == gy)]
        self.canvas.repaint()
        ok = 0
        err = ''
        for u in us:
            try:
                cur = next((x for x in d.unit_records() if x['key'] == u['key']), None)
                if cur is None:
                    ok += 1  # 已随载具连带删除
                    continue
                d.remove_unit(cur)
                ok += 1
            except Exception as e:
                err = str(e)
        # 若正在手持被删对象，退出粘鼠标状态避免留下幽灵手持
        if self.mode == 'move_obj':
            self.cancel_move(silent=True)
        if self.selected_unit is not None and self.selected_unit.get('key') in drop_keys:
            self.selected_unit = None
        self._ents_blds = list(d.buildings() or self._ents_blds)
        self.mark_dirty_safe()
        self.host.set_status('已删除 %d 个单位（仅内存，另存副本后生效）%s' % (ok, ('：' + err) if err else ''))
        self.feedback_marks.append((gx, gy, '✓ 已删 %d 个' % ok, time.time()))
        self._anim_timer.start()
        self._reload_entities()
        self.canvas.update()
        return ok > 0

    # ---------- 建筑行 ----------
    def _do_place_building(self, gx, gy, quiet=True):
        d = self.host.session.doc
        tname = self.tools.bld_type()
        house = self.tools.cb_b_house.currentData()
        try:
            info = d.add_placed_building(tname, gx, gy, house=house)
            px, py = info.get('cell', (gx, gy)) if isinstance(info, dict) else (gx, gy)
            self.mark_dirty_safe()
            self.host.set_status('✓ 已放置建筑 {} @({}, {})（仅内存）'.format(self.type_label_cn(tname), px, py))
            self.feedback_marks.append((int(px), int(py), '✓ ' + tname, time.time()))
            self._anim_timer.start()
            # 只刷建筑精灵列表（不动单位列表），立即显示新楼且不重烘全图
            self._reload_blds_only()
            self.canvas.update()
            return True
        except Exception as e:
            if quiet:
                self.host.set_status('⚠ 放置建筑 {} 失败：{}'.format(tname, str(e)[:120]))
            else:
                QMessageBox.warning(self, '放置建筑失败', str(e))
            return False

    def place_building_to_sel(self):
        cell = self._sel_or_mouse_cell()
        if cell is None:
            self.host.set_status('请先点选目标格')
            return
        self._do_place_building(cell[0], cell[1], quiet=False)

    def delete_bld_at_sel(self):
        """删除建筑：优先删手里/当前选中的建筑，其次鼠标悬停格或选中格上的建筑。"""
        d = self.host.session.doc
        if d is None:
            return False
        fresh_blds = list(d.buildings() or [])
        hit = None
        if self._move_target is not None and self._move_target[0] in ('bld', 'building'):
            cand = self._move_target[1]
            hit = next((b for b in fresh_blds if b.get('base') == cand.get('base')), None)
        if hit is None and self.selected_bld is not None:
            cand = self.selected_bld
            hit = next((b for b in fresh_blds if b.get('base') == cand.get('base')), None)
        cell = self.canvas.hover_cell or self.sel_cell
        if hit is None and cell is not None:
            gx, gy = cell
            for b in fresh_blds:
                fw, fh = self.foundation(b.get('type'))
                if b.get('x') <= gx < b.get('x') + fw and b.get('y') <= gy < b.get('y') + fh:
                    hit = b
                    break
        if hit is None:
            self.host.set_status('没有可删除的选中建筑，请先左键点选一栋建筑（或选中它所在的格子）')
            return False
        gx, gy = int(hit['x']), int(hit['y'])
        # ★在删除前定位建筑组序号（bld_group_index 按 base 匹配内存建筑列表，需与 d.buildings() 缓存同步）
        d._blds = None
        idx = self.host.session.bld_group_index(hit)
        if idx is None:
            QMessageBox.critical(self, '定位失败', '找不到该建筑在建筑组里的序号，已中止。')
            return False
        if QMessageBox.question(self, '删除建筑', '彻底删除 {} @({}, {})？（含伴随动画与格占用清理，仅内存）'.format(
                hit['type'], gx, gy)) != QMessageBox.Yes:
            return False
        hb = hit.get('base')
        self._ents_blds = [b for b in self._ents_blds if b.get('base') != hb]
        self.canvas.repaint()
        try:
            d.remove_building(idx)
            if self.mode == 'move_obj':
                self.cancel_move(silent=True)
            if self.selected_bld is not None and self.selected_bld.get('base') == hb:
                self.selected_bld = None
            self.mark_dirty_safe()
            self.host.set_status('已删除建筑 {}（仅内存）'.format(hit['type']))
            self.feedback_marks.append((gx, gy, '✓ 已拆建筑', time.time()))
            self._anim_timer.start()
            self._reload_blds_only()
            self.canvas.update()
            return True
        except Exception as e:
            self._reload_blds_only()
            self.canvas.update()
            QMessageBox.critical(self, '删除建筑失败', str(e))
            return False

    def set_bld_owner_at_sel(self):
        cell = self._sel_or_mouse_cell()
        d = self.host.session.doc
        if cell is None or d is None:
            self.host.set_status('请先点选建筑所在格')
            return
        gx, gy = cell
        hit = None
        for b in (d.buildings() or []):
            fw, fh = (b.get('fp') or (2, 2))[0], (b.get('fp') or (2, 2))[1]
            if b.get('x') <= gx < b.get('x') + fw and b.get('y') <= gy < b.get('y') + fh:
                hit = b
                break
        if hit is None:
            self.host.set_status('({},{}) 上没有建筑，请先点选建筑'.format(gx, gy))
            return
        short = self.tools.cb_b_house.currentData()
        idx = self.host.session.bld_group_index(hit)
        try:
            d.set_building_owner(short, idx=idx)
            self.mark_dirty_safe()
            self.host.set_status('已将 {} 所属方改为 {}（仅内存）'.format(hit['type'], short))
            self._reload_entities()
            self.canvas.update()
        except Exception as e:
            QMessageBox.critical(self, '改所属方失败', str(e))

    # ---------- 覆盖物行 ----------
    def _do_place_overlay(self, gx, gy, quiet=False):
        d = self.host.session.doc
        idx, data, overwrite, err = self.tools.ovl_spec()
        if err:
            if not quiet:
                QMessageBox.warning(self, '不能放置覆盖物', err)
            self.host.set_status('⚠ ' + err)
            return False
        try:
            d.add_overlay(gx, gy, idx, data=data, overwrite=overwrite)
            self.mark_dirty_safe()
            self.host.set_status('✓ 已放覆盖物 #{} @({}, {})（仅内存）'.format(idx, gx, gy))
            self.feedback_marks.append((gx, gy, '✓ 覆盖物', time.time()))
            self._anim_timer.start()
            self.schedule_rebake(800)
            return True
        except Exception as e:
            if quiet:
                self.host.set_status('⚠ 覆盖物未放：{}'.format(str(e)[:100]))
            else:
                QMessageBox.warning(self, '不能放置', str(e))
            return False

    def place_overlay_to_sel(self):
        cell = self._sel_or_mouse_cell()
        if cell:
            self._do_place_overlay(cell[0], cell[1], quiet=False)

    def delete_overlay_at_sel(self):
        cell = self._sel_or_mouse_cell()
        d = self.host.session.doc
        if not cell or d is None:
            return
        try:
            r = d.remove_overlay(cell[0], cell[1])
            self.mark_dirty_safe()
            self.host.set_status('已删 ({},{}) 覆盖物（仅内存）'.format(cell[0], cell[1]))
            self.feedback_marks.append((cell[0], cell[1], '✓ 已删覆盖物', time.time()))
            self._anim_timer.start()
            self.schedule_rebake(700)
        except Exception as e:
            QMessageBox.warning(self, '删除覆盖物失败', str(e))

    def delete_smudge_at_sel(self):
        cell = self._sel_or_mouse_cell()
        d = self.host.session.doc
        if not cell or d is None:
            self.host.set_status('请先点选弹坑所在格')
            return
        sm = None
        try:
            sm = d.smudge_at_save(cell[0], cell[1])
        except Exception:
            sm = None
        if not sm:
            self.host.set_status('格子 ({},{}) 上没有弹坑'.format(cell[0], cell[1]))
            return
        try:
            d.remove_smudge_at(cell[0], cell[1])
            self.mark_dirty_safe()
            self.host.set_status('已删除 ({},{}) 弹坑（仅内存）'.format(cell[0], cell[1]))
            self.schedule_rebake(600)
        except Exception as e:
            QMessageBox.critical(self, '删弹坑失败', str(e))

    def clear_all_smudges(self):
        d = self.host.session.doc
        if d is None:
            return
        if QMessageBox.question(self, '全图清净坑', '确定清除整张地图上的全部弹坑/污染痕迹吗？（只改内存，不碰原文件）') != QMessageBox.Yes:
            return
        try:
            d.clear_all_smudges()
            self.mark_dirty_safe()
            self.host.set_status('已全图清净弹坑（仅内存）')
            self.schedule_rebake(300)
            QMessageBox.information(self, '完成', '已清除全图弹坑（内存）。正在自动重烘真地图底图。')
        except Exception as e:
            QMessageBox.critical(self, '清弹坑失败', str(e))

    # ---------- 树/石行 ----------
    def _do_place_tree(self, gx, gy, quiet=True):
        d = self.host.session.doc
        nm = self.tools.cb_tree.currentText().strip()
        try:
            r = d.add_terrain_object(nm, gx, gy)
            self.mark_dirty_safe()
            self.host.set_status('✓ 已放置 {} @({}, {})（HP {}，仅内存）'.format(r.get('type'), gx, gy, r.get('hp')))
            self.feedback_marks.append((gx, gy, '✓ ' + nm, time.time()))
            self._anim_timer.start()
            self.schedule_rebake(800)
            return True
        except Exception as e:
            if quiet:
                self.host.set_status('⚠ {} 未放置：{}'.format(nm, str(e)[:100]))
            else:
                QMessageBox.warning(self, '种树/放石失败', str(e))
            return False

    def place_tree_to_sel(self):
        cell = self._sel_or_mouse_cell()
        if cell:
            self._do_place_tree(cell[0], cell[1], quiet=False)

    def delete_tree_at_sel(self):
        cell = self._sel_or_mouse_cell()
        d = self.host.session.doc
        if not cell or d is None:
            return
        gx, gy = cell
        targets = [t for t in (d.terrain_objects() or []) if t.get('x') == gx and t.get('y') == gy]
        if not targets:
            self.host.set_status('({},{}) 上没有树/石头等地形对象'.format(gx, gy))
            return
        try:
            d.remove_terrain_objects(targets)
            self.mark_dirty_safe()
            self.host.set_status('已删除 ({},{}) 的 {} 个地形对象（仅内存）'.format(gx, gy, len(targets)))
            self.schedule_rebake(700)
        except Exception as e:
            QMessageBox.critical(self, '删树/石失败', str(e))

    # ---------- 路径点与标记行 ----------
    def _xy_from_inputs(self):
        tx, ty = self.tools.ed_x.text().strip(), self.tools.ed_y.text().strip()
        if tx or ty:
            try:
                return int(tx), int(ty)
            except ValueError:
                return None
        return self.sel_cell

    def goto_xy(self):
        xy = self._xy_from_inputs()
        if xy is None:
            self.host.set_status('X 和 Y 请填整数')
            return
        self.jump_to_cell(xy[0], xy[1])

    def jump_to_cell(self, gx, gy):
        gx, gy = int(gx), int(gy)
        if self.engine is not None:
            wx, wy = self.engine.cell_center(gx, gy)
            self.canvas.offset = QPointF(self.canvas.width() / 2.0 - wx * self.canvas.zoom,
                                         self.canvas.height() / 2.0 - wy * self.canvas.zoom)
        self.on_cell_selected(gx, gy)
        self.canvas.update()
        self.host.set_status('已跳到并选中格 ({}, {})'.format(gx, gy))

    def goto_wp(self):
        txt = self.tools.cb_wp.currentText().strip()
        try:
            n = int(txt.split()[0])
        except Exception:
            self.host.set_status('路径点号请填数字')
            return
        pos = self.host.session.doc.waypoint_cell(n)
        if not pos:
            self.host.set_status('存档里没有 {} 号路径点'.format(n))
            return
        self.tools.ed_x.setText(str(int(pos[0])))
        self.tools.ed_y.setText(str(int(pos[1])))
        self.jump_to_cell(pos[0], pos[1])
        self.feedback_marks.append((int(pos[0]), int(pos[1]), '路径点 ' + str(n), time.time()))
        self._anim_timer.start()

    def set_wp_xy(self):
        txt = self.tools.cb_wp.currentText().strip()
        try:
            n = int(txt.split()[0])
        except Exception:
            QMessageBox.information(self, '先选路径点号', '请在「路径点」框填号（或从下拉选），再点「写到X/Y」。')
            return
        xy = self._xy_from_inputs()
        if xy is None:
            QMessageBox.warning(self, '坐标无效', 'X / Y 请填整数。')
            return
        try:
            old = self.host.session.doc.waypoint_cell(n)
            self.host.session.doc.set_waypoint(n, xy[0], xy[1])
            self.wp_points[n] = (xy[0], xy[1])
            self.mark_dirty_safe()
            self.host.set_status('路径点 {} 已从 {} 改到 ({}, {})（仅写存档，未保存）'.format(n, old, xy[0], xy[1]))
            self.canvas.update()
        except Exception as e:
            QMessageBox.critical(self, '写路径点失败', str(e))

    def new_wp(self):
        d = self.host.session.doc
        xy = self._xy_from_inputs()
        if xy is None:
            self.host.set_status('请先点选格子或填 X/Y')
            return
        x, y = xy
        try:
            wps = d.waypoints_save() or {}
        except Exception:
            wps = {}
        same = [n for n, c in wps.items() if tuple(c) == (x, y)]
        if same:
            n = sorted(same)[0]
            self.tools.cb_wp.setCurrentText(str(n))
            self.host.set_status('({}, {}) 已有路径点 {} 号，未重复新建'.format(x, y, n))
            return
        txt = self.tools.cb_wp.currentText().strip()
        prefer = None
        try:
            prefer = int(txt.split()[0]) if txt else None
        except Exception:
            prefer = None
        n = None
        if prefer is not None and prefer not in wps:
            n = prefer
        else:
            try:
                n = d.ensure_waypoint_at(x, y)
            except Exception:
                n = None
            if n is None:
                used = set(wps.keys())
                cand = (max(used) + 1) if used else 0
                n = next((k for k in [cand] + list(range(0, 702)) if k not in used), None)
        if n is None:
            QMessageBox.warning(self, '无可用路径点号', '路径点号已用满，无法新建。')
            return
        try:
            # ensure_waypoint_at 已经在 (x,y) 写入路径点时直接用它返回的号；
            # 若该号不在 (x,y) 则用 set_waypoint 写指定号。
            got = d.set_waypoint(n, x, y)
            self.tools.cb_wp.setCurrentText(str(n))
            self.wp_points[int(n)] = (x, y)
            self.mark_dirty_safe()
            self.canvas.update()
            self.host.set_status('✓ 已在 ({}, {}) 新建路径点 {} 号（仅写存档内存）'.format(x, y, n))
        except Exception as e:
            QMessageBox.critical(self, '新建路径点失败', str(e))

    def center_sel(self):
        if self.sel_cell is not None:
            self.jump_to_cell(self.sel_cell[0], self.sel_cell[1])
            if self.canvas.zoom < 0.8:
                self.canvas.set_zoom_level(1.0)
        else:
            self.canvas.center_visible_area(reset_zoom=False)

    def add_marker_at_sel(self):
        cell = self._sel_or_mouse_cell()
        if cell is None:
            self.host.set_status('请先点一格再点「+ 添加标记」')
            return
        x, y = cell
        d = self.host.session.doc
        try:
            choices = d.celltag_choices() or []
        except Exception as e:
            QMessageBox.critical(self, '读不到 CellTag', str(e))
            return
        if not choices:
            QMessageBox.information(self, '本档没有 CellTag', '本档触发集群里没有 CellTag 节点，请先在「触发器」页建触发。')
            return
        from ..dialogs_options import PickCellTagDialog
        dlg = PickCellTagDialog(x, y, choices, parent=self)
        if int(dlg.exec()) != int(QDialog.DialogCode.Accepted):
            return
        ck = dlg.chosen_cell_key()
        if ck is None:
            return
        try:
            info = d.add_cell_marker(x, y, ck)
            self.mark_dirty_safe()
            self.sel_cell = (x, y)
            self._reload_marks()
            self.feedback_marks.append((x, y, '✓ 已加标记', time.time()))
            self._anim_timer.start()
            self.canvas.update()            # 立即在地图上画出刚添加的标记
            cname = (info.get('trigger_name') or info.get('trigger') or ('CellTag %08X' % ck))
            self.host.set_status('已在 ({},{}) 添加单元标记：{}（挂接 %d → %d，仅内存）' % (
                x, y, cname, info.get('count_before', 0), info.get('count_after', 0)))
        except Exception as e:
            QMessageBox.warning(self, '添加标记失败', str(e))

    def delete_markers_at_sel(self):
        cell = self._sel_or_mouse_cell()
        if cell is None:
            self.host.set_status('请先点选要删标记的格子')
            return
        x, y = cell
        d = self.host.session.doc
        try:
            ms = d.cell_markers_at(x, y) or []
        except Exception as e:
            QMessageBox.critical(self, '读标记失败', str(e))
            return
        if not ms:
            self.host.set_status('({}, {}) 上没有单元标记'.format(x, y))
            return
        if QMessageBox.question(self, '删该格标记', '删除 ({}, {}) 上的 {} 个单元标记（解挂 + 挂接数 -1，不删标签本身）？'.format(x, y, len(ms))) != QMessageBox.Yes:
            return
        try:
            for i, m in enumerate(ms):
                d.clear_cell_marker(m, rescan=(i == len(ms) - 1))
            self.mark_dirty_safe()
            self._reload_marks()
            self.canvas.update()
            self.host.set_status('已删除 ({},{}) 的 {} 个单元标记（仅内存）'.format(x, y, len(ms)))
        except Exception as e:
            QMessageBox.critical(self, '删除标记失败', str(e))

    def list_markers(self):
        from ..dialogs_options import MarkersListDialog
        if self._markers_dlg is not None:
            try:
                self._markers_dlg.reload()
                self._markers_dlg.show()
                self._markers_dlg.raise_()
                self._markers_dlg.activateWindow()
                return
            except RuntimeError:
                self._markers_dlg = None
        dlg = MarkersListDialog(self.host, on_jump=self._on_marker_jump, on_changed=self._after_marker_changed, parent=self)
        self._markers_dlg = dlg
        dlg.show()

    def _on_marker_jump(self, x, y):
        self.jump_to_cell(x, y)
        self.canvas.set_zoom_level(max(1.0, self.canvas.zoom))

    def _after_marker_changed(self):
        self.mark_dirty_safe()
        self._reload_marks()
        self.canvas.update()

    # ------------------------------------------------------------------
    # 双击选项后回调与 Inspector
    def on_options_applied(self, opt):
        self.mark_dirty_safe()
        # 所属方/朝向/生命值只影响实时精灵（key 含 house/facing），直接重拉精灵快照即可，无需重烘地形
        self._reload_entities()
        self.canvas.update()

    def on_undo_restored(self):
        """撤回/重做恢复存档明文后：清临时预览与手持移动、重拉实体/标记/路径点并后台重烘底图。"""
        self._op_timer.stop()
        self._op_queue.clear()
        self._preview_units.clear()
        self._preview_blds.clear()
        self.placed_sprites.clear()
        self._move_target = None
        self._move_preview_pos = None
        self.canvas._move_started_on_press = False
        if self.mode == 'move_obj':
            self.set_mode('browse')
        self._reload_entities()
        self._reload_marks()
        d = self.host.session.doc
        try:
            wps = d.waypoints_save() or {} if d is not None else {}
            self.wp_points = {int(n): (int(xy[0]), int(xy[1])) for n, xy in wps.items()
                              if isinstance(xy, (list, tuple)) and len(xy) >= 2}
        except Exception:
            pass
        self.canvas.update()
        # 覆盖物/矿/树等已烘进底图的图层在后台重烘一次（单位/建筑走实时层已立即刷新）
        try:
            self.schedule_rebake(150)
        except Exception:
            pass

    def invalidate_entities(self):
        pass

    def mark_dirty_safe(self):
        self.host.mark_dirty()

    def show_unit_inspector(self, u, house_cn):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        eb = QLabel('选中单位 · 移动中或已选中')
        eb.setStyleSheet(f'font-size: 12px; font-weight: 700; color: {T.TEXT_SEC};')
        t = QLabel(self.type_label_cn(u.get('type')))
        t.setStyleSheet(f'font-size: 24px; font-weight: 700; color: {T.TEXT};')
        lay.addWidget(eb)
        lay.addWidget(t)

        if self.engine is not None:
            sp = self.engine.sprite(u.get('type'), u.get('house'), cls=str(u.get('class') or ''), facing=u.get('facing') or 0)
            if sp is not None:
                pm = sp[0]
                lbl = QLabel()
                lbl.setFixedHeight(130)
                lbl.setAlignment(Qt.AlignCenter)
                lbl.setPixmap(pm.scaled(pm.width() * 2, pm.height() * 2, Qt.KeepAspectRatio, Qt.FastTransformation))
                lbl.setStyleSheet('background: #262832; border-radius: 10px;')
                lay.addWidget(lbl)

        lay.addWidget(self._kv_list([
            ('所属方', house_cn), ('当前位置', '({}, {})'.format(u.get('x'), u.get('y'))),
            ('生命值', str(self._safe_unit_hp(u))),
        ]))
        b_opt = make_button('打开「单位选项」（双击也可打开）', primary=True,
                            on_click=lambda: self.host.open_object_options('unit', u['off']))
        lay.addWidget(b_opt)
        lay.addWidget(make_button('以此型号作连刷笔刷',
                                  on_click=lambda: self.set_brush_from_unit(u)))
        if self._move_target is not None:
            lay.addWidget(make_button('取消移动（保持原位）', on_click=lambda: self.cancel_move()))
        lay.addStretch(1)
        self.insp.set_body(w)

    def _safe_unit_hp(self, u):
        try:
            from .. import obj_options_helper as _h  # 可选，不存在走 obj_options
        except Exception:
            pass
        try:
            import obj_options as oo
            o = oo.get_unit_options(self.host.session.doc, u.get('off'))
            return '{} / {}'.format(o.get('hp'), o.get('max_hp'))
        except Exception:
            return '—'

    def show_bld_quick_inspector(self, b):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        eb = QLabel('选中建筑')
        eb.setStyleSheet(f'font-size: 12px; font-weight: 700; color: {T.TEXT_SEC};')
        t = QLabel(self.type_label_cn(b.get('type')))
        t.setStyleSheet(f'font-size: 20px; font-weight: 700; color: {T.TEXT};')
        lay.addWidget(eb)
        lay.addWidget(t)
        fw, fh = self.foundation(b.get('type'))
        lay.addWidget(self._kv_list([
            ('左上角坐标', '({}, {})'.format(b.get('x'), b.get('y'))),
            ('占地格数', '{}×{}（{} 格）'.format(fw, fh, fw * fh)),
            ('生命值', str(b.get('hp'))),
        ]))
        lay.addWidget(make_button('打开「建筑选项」（双击也可打开）', primary=True,
                                  on_click=lambda: self.host.open_object_options('building', b['base'])))
        if self._move_target is not None:
            lay.addWidget(make_button('取消移动（保持原位）', on_click=lambda: self.cancel_move()))
        lay.addStretch(1)
        self.insp.set_body(w)

    def set_brush_from_unit(self, u):
        self.tools.set_unit_type(str(u.get('type') or ''))
        idx = self.tools.cb_u_house.findData(str(u.get('house') or ''))
        if idx >= 0:
            self.tools.cb_u_house.setCurrentIndex(idx)
        vet = int(u.get('veterancy') or 0)
        vidx = self.tools.cb_u_vet.findData(min(2, max(0, vet)))
        if vidx >= 0:
            self.tools.cb_u_vet.setCurrentIndex(vidx)
        self.set_mode('brush_unit')

    def _kv_list(self, pairs):
        w = QWidget()
        l = QVBoxLayout(w)
        l.setContentsMargins(0, 0, 0, 0)
        l.setSpacing(0)
        for i, (k, v) in enumerate(pairs):
            l.addWidget(KeyValueRow(k, str(v), last=(i == len(pairs) - 1)))
        return w

    def _on_anim_tick(self):
        now = time.time()
        self.feedback_marks = [m for m in self.feedback_marks if now - m[3] <= 2.0]
        self.canvas.update()
        if not self.feedback_marks:
            self._anim_timer.stop()
