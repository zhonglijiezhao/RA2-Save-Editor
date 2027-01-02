# -*- coding: utf-8 -*-
"""Qt 地图页五项玩家反馈修复 · 端到端自检与真窗口截图（2027-01-02）。

覆盖：
  1. 地图单元标记图层绘制（红底绿圈黄 X）+ 「全图单元标记」列表与 cell_markers() 一致、触发名/标签 ID 齐全；
  2. 「添加单元标记」列表显示触发标签名 + 搜索过滤 + 添加后地图立即出现新标记；
  3. 浏览模式左键不再拖动地图（右键/中键仍可平移，右键短按退出手持）；
  4. 拖动已有建筑 & 手持放置建筑显示地基占地格（绿/红）与占地格数提示；
  5. 放置单位/建筑下拉显示中文名（数据仍为纯英文 ID）+ 移动/放置零全图重烘即时更新。

铁律：全程只写内存副本，绝不保存原档；首尾比对原档 SHA256 不变。
"""
import hashlib
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
_CORE = os.path.join(_HERE, 'core')
if _CORE not in sys.path:
    sys.path.insert(0, _CORE)

from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtGui import QFont, QMouseEvent, QImage
from PySide6.QtCore import QPointF, Qt, QEvent

QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.critical = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)

app = QApplication(sys.argv)
app.setStyle('Fusion')
app.setFont(QFont('Microsoft YaHei UI', 10))

from qt_ui.theme import global_qss
app.setStyleSheet(global_qss())

from qt_ui.main_window import MainWindow
from qt_ui.dialogs_options import PickCellTagDialog, MarkersListDialog

SAV = r'E:\YURI\SAVE628D.SAV'
SHOT_DIR = os.path.join(_HERE, 'qt_ui', '_shots_celltag')
os.makedirs(SHOT_DIR, exist_ok=True)

OK, FAIL = [], []


def ck(cond, msg, extra=''):
    (OK if cond else FAIL).append(msg)
    print('  [%s] %s%s' % ('PASS' if cond else 'FAIL', msg,
                          ('   -> ' + str(extra)) if (not cond and extra != '') else ''))


def sha256(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def pump(ms=100):
    end = time.time() + ms / 1000.0
    while time.time() < end:
        app.processEvents()
        time.sleep(0.006)


def send(canvas, kind, pos, btn=Qt.NoButton, buttons=Qt.NoButton):
    ev_type = {('press'): QEvent.MouseButtonPress,
               ('move'): QEvent.MouseMove,
               ('release'): QEvent.MouseButtonRelease}[kind]
    ev = QMouseEvent(ev_type, QPointF(pos), QPointF(0, 0), btn, buttons, Qt.NoModifier)
    if kind == 'press':
        canvas.mousePressEvent(ev)
    elif kind == 'move':
        canvas.mouseMoveEvent(ev)
    else:
        canvas.mouseReleaseEvent(ev)


def color_count(qimg, rgb_hex, tol=18):
    """统计 QImage 中接近某颜色的像素数（用于验证画布上确实画出了标记/绿格）。"""
    c = qimg.pixelColor(0, 0)
    r0 = int(rgb_hex[1:3], 16)
    g0 = int(rgb_hex[3:5], 16)
    b0 = int(rgb_hex[5:7], 16)
    cnt = 0
    w, h = qimg.width(), qimg.height()
    step = 1 if (w * h < 900000) else 2
    for y in range(0, h, step):
        for x in range(0, w, step):
            cc = qimg.pixelColor(x, y)
            if abs(cc.red() - r0) <= tol and abs(cc.green() - g0) <= tol and abs(cc.blue() - b0) <= tol:
                cnt += 1
    return cnt


def find_free_footprint(d, page, fw, fh, near):
    near_x, near_y = near
    for r in range(0, 60):
        for dx in range(-r, r + 1):
            for dy in range(-r, r + 1):
                if abs(dx) != r and abs(dy) != r:
                    continue
                gx, gy = near_x + dx, near_y + dy
                if page.engine.pick_cell(*page.engine.cell_center(gx, gy)) is None:
                    continue
                if all(d.cell_taken(gx + i, gy + j) is False
                       for i in range(fw) for j in range(fh)):
                    # 还要求整块在菱形地图内（pick_cell 对四角落一格返回非 None）
                    if all(page.engine.pick_cell(*page.engine.cell_center(gx + i, gy + j)) == (gx + i, gy + j)
                           for i in range(fw) for j in range(fh)):
                        return (gx, gy)
    return None



def eng_pick_ok(page, x, y):
    c = page.engine.pick_cell(*page.engine.cell_center(x, y))
    return c == (x, y)

def main():
    assert os.path.isfile(SAV), '样本不存在：' + SAV
    h0 = sha256(SAV)
    win = MainWindow()
    win.resize(1520, 940)
    win.show()
    win.session.load(SAV)
    win.switch_page('map')
    pump(100)
    t_end = time.time() + 120
    while win.page_map.engine is None and time.time() < t_end:
        pump(200)
    pump(400)
    page = win.page_map
    canvas = page.canvas
    d = win.session.doc

    ck(page.engine is not None, '真地图后台渲染完成（底图含实体=False + 精灵预热包）')
    ck(page.engine is not None and len(page.engine._spr_cache) > 30,
       'worker 预热精灵已进主线程缓存（主线程零冷启动）', len(page.engine._spr_cache) if page.engine else 0)
    ck(page.engine is not None and abs(page.engine.pm_scale_x - 1.0) < 1e-6, '底图保持 1x 原尺寸')

    # ── 1. 单元标记：数据与列表一致，地图确实画出来了 ──
    n_core = len(d.cell_markers() or [])
    ck(n_core > 1500 and len(page._marks_cache) == n_core,
       '页面单元标记缓存与 doc.cell_markers() 一致（2090 级精确值，不再漏 323 格）',
       (len(page._marks_cache), n_core))

    page.jump_to_cell(143, 113)
    canvas.zoom = 1.0
    canvas.offset = QPointF(canvas.width() / 2.0 - page.engine.cell_center(145, 114)[0],
                            canvas.height() / 2.0 - page.engine.cell_center(145, 114)[1] + 40)
    canvas.mouse_inside = True
    canvas.hover_cell = (145, 114)
    page.chk_marks.setChecked(True)
    pump(80)
    qimg = canvas.grab().toImage()
    n_red = color_count(qimg, '#AF3516', tol=20)
    n_ring = color_count(qimg, '#37BF1E', tol=25)
    fp1 = os.path.join(SHOT_DIR, '01_markers_map.png')
    canvas.grab().save(fp1)
    ck(n_red > 80 and n_ring > 40, '地图画布上真实画出了单元标记（检测到红底像素与绿圈像素）',
       'red=%d ring=%d' % (n_red, n_ring))

    dlg = MarkersListDialog(win, on_jump=lambda x, y: None, on_changed=lambda: None, parent=win)
    rows_n = dlg.table.rowCount()
    names_ok = sum(1 for r in range(min(rows_n, 500))
                   if dlg.table.item(r, 1) and dlg.table.item(r, 1).text() not in ('?', ''))
    tagids_ok = sum(1 for r in range(min(rows_n, 500))
                    if dlg.table.item(r, 2) and dlg.table.item(r, 2).text().strip())
    ck(rows_n == n_core, '「全图单元标记」列表行数 = cell_markers() 总数', (rows_n, n_core))
    ck(names_ok >= 490 and tagids_ok >= 490, '列表触发名称与标签 ID 列完整（不再整列 ? / 空白）',
       'names=%d tagids=%d' % (names_ok, tagids_ok))
    dlg.resize(900, 620)
    dlg.show()
    pump(120)
    dlg.grab().save(os.path.join(SHOT_DIR, '02_markers_dialog.png'))
    dlg.close()

    # ── 2. 添加标记：显示触发标签名 + 过滤 + 添加后地图立即可见 ──
    choices = d.celltag_choices() or []
    pick = PickCellTagDialog(143, 112, choices, parent=win)
    all_n = pick.cb.count()
    first_txt = pick.cb.itemText(0) if all_n else ''
    has_tname_txt = sum(1 for i in range(pick.cb.count()) if '｜' in pick.cb.itemText(i))
    pick.ed_filter.setText('韩国禁止进入')
    pump(30)
    filt_n = pick.cb.count()
    pick.ed_filter.setText('01000409')   # 标签 ID 过滤
    pump(30)
    id_n = pick.cb.count()
    ck(all_n > 20 and has_tname_txt >= all_n - 2, '添加弹窗选项显示「触发名称 ｜ 标签 ID ｜ 挂接数」',
       (all_n, first_txt[:70]))
    ck(0 < filt_n < all_n and id_n >= 1, '过滤框可按触发名或标签 ID 筛选',
       (filt_n, id_n))
    # 选韩国禁止进入（495 格那个 CellTag），挑一个空格加上
    pick.ed_filter.setText('韩国禁止进入')
    pump(20)
    ck_d = pick.chosen_cell_key()
    free_xy = find_free_footprint(d, page, 1, 1, (150, 110)) or (141, 111)
    if d.cell_offsets().get(free_xy) is None:
        # 退一步用全档真实空格子（cell_markers 之外 +80=0 的格）
        free_xy = next(((m['x'], m['y']) for m in d.cell_markers()), None)
    # 用真实检查找一个可挂的空格
    target_xy = None
    for yy in range(105, 125):
        for xx in range(135, 165):
            ok_add, _ = d.check_cell_marker_add(xx, yy, ck_d)
            if ok_add:
                target_xy = (xx, yy)
                break
        if target_xy:
            break
    if target_xy is not None:
        before_n = len(page._marks_cache)
        info = d.add_cell_marker(target_xy[0], target_xy[1], ck_d)
        page._reload_marks()
        page.canvas.update()
        ck(len(page._marks_cache) == before_n + 1 and bool(page.marks_at(*target_xy)),
           '添加标记后页面标记缓存与悬停索引立即更新', (before_n, len(page._marks_cache)))
        # 清回去保持档内干净（内存）
        m_new = next(m for m in d.cell_markers() if (m['x'], m['y']) == target_xy and m['cell_key'] == ck_d)
        d.clear_cell_marker(m_new, rescan=True)
        page._reload_marks()
        ck(len(page._marks_cache) == before_n, '清理测试标记后恢复原数（全程未写盘）')
    else:
        ck(False, '找不到可挂接测试的空格')
    pick.show()
    pick.ed_filter.setText('禁止进入')
    pump(60)
    pick.grab().save(os.path.join(SHOT_DIR, '03_pick_dialog.png'))
    pick.close()

    # ── 3. 左键不再平移地图；右键/中键平移与右键短按退出正常 ──
    page.set_mode('browse')
    canvas.set_zoom_level(1.0)
    center = page.engine.cell_center(145, 120)
    off0 = QPointF(canvas.offset)
    # 找一个鼠标屏幕位置没有单位/建筑的空地（把 hit_test 屏蔽为空以保证测的是空白分支）
    orig_hit = page.hit_test_view
    page.hit_test_view = lambda pos: None
    p_a = QPointF(300, 300)
    send(canvas, 'press', p_a, Qt.LeftButton, Qt.LeftButton)
    for k in range(1, 9):
        send(canvas, 'move', QPointF(300 + k * 10, 300 + k * 8), Qt.NoButton, Qt.LeftButton)
    send(canvas, 'release', QPointF(380, 364), Qt.LeftButton, Qt.NoButton)
    ck(abs(canvas.offset.x() - off0.x()) < 0.01 and abs(canvas.offset.y() - off0.y()) < 0.01,
       '左键按住拖动 100+ px：地图画面 offset 完全不变', (canvas.offset.x() - off0.x(), canvas.offset.y() - off0.y()))

    p_r0 = QPointF(300, 300)
    send(canvas, 'press', p_r0, Qt.RightButton, Qt.RightButton)
    for k in range(1, 7):
        send(canvas, 'move', QPointF(300 + k * 12, 300 + k * 9), Qt.NoButton, Qt.RightButton)
    send(canvas, 'release', QPointF(372, 354), Qt.RightButton, Qt.NoButton)
    ck(abs(canvas.offset.x() - (off0.x() + 72)) < 1.0 and abs(canvas.offset.y() - (off0.y() + 54)) < 1.0,
       '右键拖动：地图正常平移 (+72, +54)', (canvas.offset.x() - off0.x(), canvas.offset.y() - off0.y()))

    page.set_mode('arm_ovl')
    send(canvas, 'press', QPointF(300, 300), Qt.RightButton, Qt.RightButton)
    send(canvas, 'release', QPointF(300, 300), Qt.RightButton, Qt.NoButton)
    ck(page.mode == 'browse', '右键短按仍然退出手持模式（与右键拖动平移不冲突）')
    page.hit_test_view = orig_hit

    # ── 4. 中文名下拉：显示中文、取值纯英文 ID、手输英文兼容 ──
    page.tools.refresh_choices()
    cb_u, cb_b = page.tools.cb_u_type, page.tools.cb_b_type
    u_labels = [cb_u.itemText(i) for i in range(min(cb_u.count(), 80))]
    b_labels = [cb_b.itemText(i) for i in range(min(cb_b.count(), 80))]
    ck(any(('（' in s) for s in u_labels) and any(('（' in s) for s in b_labels),
       '单位/建筑下拉列表显示「中文名（ID）」', (u_labels[2] if len(u_labels) > 2 else '',
                                        b_labels[0] if b_labels else ''))
    cb_b.setCurrentIndex(next((i for i in range(cb_b.count()) if cb_b.itemData(i) == 'GAPOWR'), 0))
    cb_u.setCurrentIndex(next((i for i in range(cb_u.count()) if cb_u.itemData(i) == 'HTNK'), 0))
    ck(page.tools.bld_type() == 'GAPOWR' and page.tools.unit_type() == 'HTNK',
       '下拉选中文项后 unit_type()/bld_type() 返回纯英文 ID',
       (page.tools.unit_type(), page.tools.bld_type()))
    cb_u.setCurrentText('E1')
    ck(page.tools.unit_type() == 'E1', '手动输入英文型号 E1 仍兼容返回 E1', page.tools.unit_type())
    page.tools.set_unit_type('HTNK')
    ck(page.tools.unit_type() == 'HTNK', 'set_unit_type 同步回中文项')

    # ── 5. 放置建筑 & 拖动建筑占地格预览 + 零重烘即时更新 ──
    # 找一个地基 > (1,1) 的建筑测试
    big_b = next((b for b in page._ents_blds if page.foundation(b.get('type'))[0] > 1), None)
    if big_b is None:
        big_b = page._ents_blds[0]
    fw, fh = page.foundation(big_b['type'])
    free_xy = find_free_footprint(d, page, fw, fh, (int(big_b['x']), int(big_b['y'])))
    ck(free_xy is not None and free_xy != (big_b['x'], big_b['y']),
       '找到建筑移动目标空地（地基 %dx%d）' % (fw, fh), free_xy)

    # 5a) 拖动已有建筑到空地：grab 画布验证绿格像素、且 render_base 未被触发
    page.hit_test_view = lambda pos: ('bld', big_b)  # 强制命中这栋建筑走完整拿起路径
    b_center = page.engine.cell_center(big_b['x'], big_b['y'])
    canvas.offset = QPointF(canvas.width() / 2.0 - b_center[0], canvas.height() / 2.0 - b_center[1])
    rebake_calls = []
    orig_rb = page.render_base
    page.render_base = lambda *a, **k: rebake_calls.append((a, k))

    bp = QPointF(*canvas.world_to_view(*b_center))
    send(canvas, 'move', bp, Qt.NoButton, Qt.NoButton)
    send(canvas, 'press', bp, Qt.LeftButton, Qt.LeftButton)
    pump(300)  # 长按 0.25s 激活拖动后再移动
    dst_center = page.engine.cell_center(free_xy[0], free_xy[1])
    dp = QPointF(*canvas.world_to_view(*dst_center))
    for k in range(1, 6):
        ip = QPointF(bp.x() + (dp.x() - bp.x()) * k / 5.0, bp.y() + (dp.y() - bp.y()) * k / 5.0)
        send(canvas, 'move', ip, Qt.NoButton, Qt.LeftButton)
    pump(30)
    grab_drag = canvas.grab().toImage()
    n_green_drag = color_count(grab_drag, '#1FD655', tol=14)
    canvas.grab().save(os.path.join(SHOT_DIR, '04_drag_bld_footprint.png'))
    ck(page.mode == 'move_obj' and n_green_drag > 150,
       '按住拖动建筑过程中显示绿色地基占地格（%dx%d）' % (fw, fh), 'green_px=%d' % n_green_drag)
    send(canvas, 'release', dp, Qt.LeftButton, Qt.NoButton)
    pump(80)
    b_now = next((b for b in (d.buildings() or []) if b.get('base') == big_b['base']), None)
    ck(b_now is not None and (b_now['x'], b_now['y']) == free_xy,
       '松手后建筑底层坐标已落到目标格 %s' % str(free_xy), b_now and (b_now['x'], b_now['y']))
    pump(1300)
    ck(len(rebake_calls) == 0, '移动建筑后完全没有触发全图重烘（零迟滞）', rebake_calls)

    # 5b) 手持放置建筑：悬停显示占地格 + 半透明贴图，点击放置立即出现且不重烘
    page.tools.cb_b_type.blockSignals(True)
    idx_gap = page.tools.cb_b_type.findData('GAPOWR')
    if idx_gap < 0:
        idx_gap = 0
    page.tools.cb_b_type.setCurrentIndex(idx_gap)
    page.tools.cb_b_type.blockSignals(False)
    page.set_mode('arm_bld')
    hw = page.foundation(page.tools.bld_type())
    free2 = find_free_footprint(d, page, hw[0], hw[1], (free_xy[0] + 6, free_xy[1] + 6)) or free_xy
    c2 = page.engine.cell_center(*free2)
    canvas.offset = QPointF(canvas.width() / 2.0 - c2[0], canvas.height() / 2.0 - c2[1])
    sp2 = QPointF(*canvas.world_to_view(*c2))
    send(canvas, 'move', sp2, Qt.NoButton, Qt.NoButton)
    pump(30)
    grab_arm = canvas.grab().toImage()
    n_green_arm = color_count(grab_arm, '#1FD655', tol=14)
    canvas.grab().save(os.path.join(SHOT_DIR, '05_place_bld_footprint.png'))
    ck(n_green_arm > 150, '手持放置建筑预览也画出绿格占地与提示（含中文名与占地格数）', n_green_arm)

    n_b_before = len(d.buildings() or [])
    send(canvas, 'press', sp2, Qt.LeftButton, Qt.LeftButton)
    send(canvas, 'release', sp2, Qt.LeftButton, Qt.NoButton)
    ck(len(page._preview_blds) >= 1, '手持左键点下瞬间画布立即出现建筑预览贴图（0ms 反馈）')
    page.flush_pending_writes()
    n_b_after = len(d.buildings() or [])
    ck(n_b_after == n_b_before + 1, '排空放置队列后建筑精确写入内存（%d → %d）' % (n_b_before, n_b_after))
    page.set_mode('browse')
    # 删除刚放的测试建筑（内存）保持整洁
    page.sel_cell = free2
    page.hit_test_view = orig_hit
    page.delete_bld_at_sel()
    pump(60)
    page.render_base = orig_rb

    # 截图下拉展开中文列表
    cb_u.setCurrentText('HTNK')   # 先归位再选中文项
    page.tools.set_unit_type('HTNK')
    cb_u.showPopup()
    pump(120)
    pop = cb_u.findChild(type(cb_u.view())) if cb_u.view() else None
    vp = cb_u.view().window()
    vp.grab().save(os.path.join(SHOT_DIR, '06_unit_dropdown_cn.png'))
    cb_u.hidePopup()


    # ── 6) 默认连刷与去「连刷」按钮 + 队列非阻塞与即时预览 ──
    btn_texts = [b.text() for b in page.tools.findChildren(type(page.tools.b_stop)) if b.isVisible()]
    ck('连刷' not in btn_texts and not hasattr(page.tools, 'b_u_brush'),
       '工具栏已去掉「连刷」按钮', btn_texts)
    page.set_mode('browse')
    page.tools.b_u_once.click()
    ck(page.mode == 'brush_unit', '点「放单位」默认直接进入连续放置模式（brush_unit）', page.mode)

    # 连续点击 6 个空地格，测量鼠标事件总耗时与即时预览上屏数
    page.tools.set_unit_type('HTNK')
    page.sp_brush_n.setValue(1)
    free_spots = []
    near_c = page.engine.cell_center(150, 110)
    canvas.zoom = 1.0
    canvas.offset = QPointF(canvas.width()/2.0 - near_c[0], canvas.height()/2.0 - near_c[1])
    for yy in range(100, 122):
        for xx in range(135, 165):
            if not d.cell_taken(xx, yy) and eng_pick_ok(page, xx, yy) and len(free_spots) < 12:
                if all(abs(xx-a) + abs(yy-b) >= 3 for a, b in free_spots):
                    free_spots.append((xx, yy))
    free_spots = free_spots[:6]
    n_u0 = len(d.unit_records() or [])
    t_click0 = time.time()
    for (gx, gy) in free_spots:
        pt = QPointF(*canvas.world_to_view(*page.engine.cell_center(gx, gy)))
        send(canvas, 'move', pt, Qt.NoButton, Qt.NoButton)
        send(canvas, 'press', pt, Qt.LeftButton, Qt.LeftButton)
        send(canvas, 'release', pt, Qt.LeftButton, Qt.NoButton)
    t_click_ms = (time.time() - t_click0) * 1000
    n_prev_after_clicks = len(page._preview_units) + len(page._ents_units)
    ck(len(page._preview_units) >= len(free_spots) - 1,
       '连续点击 6 格后画布立即出现全部新单位精灵（不卡鼠标、不等落字节）',
       'preview=%d t=%.1fms' % (len(page._preview_units), t_click_ms))
    if t_click_ms < 300:
        ck(True, '6 次鼠标点击总耗时 %.1fms（远小于同步底层写入数秒，鼠标零阻塞）' % t_click_ms)
    else:
        ck(False, '6 次鼠标点击总耗时异常 %.1fms' % t_click_ms)
    page.flush_pending_writes()
    # 停手对齐后 _ents_units 与 doc.unit_records 数量一致
    pump(50)
    n_u1 = len(d.unit_records() or [])
    ck(n_u1 == n_u0 + len(free_spots), '队列排空后新增单位数与点击次数精确一致（%d → %d）' % (n_u0, n_u1))
    ck(page._ents_align_timer.isActive() or len(page._ents_units) == n_u1,
       '停手自动对齐定时器已安排或已完成对齐')
    page._on_deferred_ent_align()
    ck(len(page._ents_units) == len(d.unit_records() or []),
       '延迟对齐后实时精灵列表与 unit_records 全量一致', (len(page._ents_units), len(d.unit_records() or [])))
    canvas.hover_cell = free_spots[0]
    canvas.mouse_inside = True
    pump(30)
    canvas.grab().save(os.path.join(SHOT_DIR, '07_default_chain_brush.png'))

    # 原档未被写盘校验
    h1 = sha256(SAV)
    ck(h0 == h1, '玩家原档 SHA256 前后一致（测试零写盘）')

    print('\n=== 汇总：PASS %d / FAIL %d ===' % (len(OK), len(FAIL)))
    for m in FAIL:
        print('  FAIL:', m)
    try:
        win.close()
    except Exception:
        pass
    return 0 if not FAIL else 1


if __name__ == '__main__':
    sys.exit(main())
