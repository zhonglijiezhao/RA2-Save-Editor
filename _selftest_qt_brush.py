# -*- coding: utf-8 -*-
"""真地图 + 连续刷兵笔刷 · 端到端自检与真窗口截图。

用真实 windows 平台运行（中文字体与玩家一致），合成鼠标事件走完整画布交互链路。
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
from PySide6.QtGui import QFont, QMouseEvent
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

from qt_ui.main_window import MainWindow, pick_default_sample
from core.editor_core import SaveDoc

SHOT_DIR = os.path.join(_HERE, 'qt_ui', '_shots_brush')
os.makedirs(SHOT_DIR, exist_ok=True)


def md5(p):
    h = hashlib.md5()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def pump(ms=100):
    end = time.time() + ms / 1000.0
    while time.time() < end:
        app.processEvents()
        time.sleep(0.008)


src = pick_default_sample()
md5_0 = md5(src)
win = MainWindow()
win.resize(1440, 900)
win.show()
win.session.load(src)
win.switch_page('map')
win.page_map.render_base(force=True)
pump(100)

# 等后台真地图渲染完成（最多 90 秒）
t_end = time.time() + 90
while win.page_map.engine is None and time.time() < t_end:
    pump(150)
assert win.page_map.engine is not None, '真地图后台渲染超时未完成'
pump(300)
print('[1] 真地图后台渲染完成，底图尺寸：', win.page_map.engine.pm.width(), '×', win.page_map.engine.pm.height())

page = win.page_map
canvas = page.canvas
eng = page.engine
d = win.session.doc

# [2] 点选精度：确定性全局参考解对照（验证 ±10 邻域无漏格、无随机漂移），并验证平地腹地必中本格
def ref_global(px, py):
    u, v = px + eng.ox, py + eng.oy
    s = (v - 30) / 15.0
    d = u / 30.0
    rx0 = int(round((s + d) / 2.0))
    ry0 = int(round((s - d) / 2.0))
    valid = []
    for rx in range(rx0 - 24, rx0 + 25):
        for ry in range(ry0 - 24, ry0 + 25):
            if eng.W and not (eng.W < rx + ry <= eng.W + 2 * eng.H and abs(rx - ry) < eng.W):
                continue
            lv = eng.level_of(rx, ry)
            dx = 30 * (rx - ry) - u
            dy = 15 * (rx + ry) + 30 - 15 * lv - v
            m = abs(dx) / 30.0 + abs(dy) / 15.0
            valid.append(((round(m, 5), -lv, abs(dx) + abs(dy)), (rx, ry), m))
    valid.sort(key=lambda x: (x[0], x[1]))
    return valid[0][1], valid[0][2]

diff_cnt = 0
core_miss = 0
for i in range(800):
    px = 6000 + (i * 37 % 3000) - 1500
    py = 1200 + (i * 53 % 3600)
    c = eng.pick_cell(px, py)
    g, min_dd = ref_global(px, py)
    if c != g:
        diff_cnt += 1
    # 若存在一个格把该点包在很靠中心的位置（min_dd < 0.7），选出的格也必须在某格菱形内（dd < 1.0）
    if min_dd < 0.7 and c is not None:
        lv = eng.level_of(c[0], c[1])
        dd_c = abs(30 * (c[0] - c[1]) - (px + eng.ox)) / 30.0 + abs(15 * (c[0] + c[1]) + 30 - 15 * lv - (py + eng.oy)) / 15.0
        if dd_c >= 1.0:
            core_miss += 1
assert diff_cnt == 0, ('与全局参考解不一致点数：', diff_cnt)
assert core_miss == 0, ('腹地点未命中格内：', core_miss)
print('[2] 800 个随机像素点选与全局最优参考解 100% 一致，平地腹地零偏离 OK')

# 找一块可靠的平地群（可见区中心附近的地形格心）
va = d.visible_area() or {}
loc = va.get('local') or (3, 5, 194, 189)
# 玩家某个建筑附近作为刷兵区域（确保是有效陆地格）
pb = next((b for b in (d.buildings() or []) if b.get('type') == 'GAPOWR'), (d.buildings() or [{}])[0])
cx0, cy0 = int(pb.get('x') or 150), int(pb.get('y') or 150)
spots = []
for ring in range(2, 20):
    for dx in range(-ring, ring + 1):
        for dy in range(-ring, ring + 1):
            gx, gy = cx0 + dx, cy0 + dy
            if (gx, gy) in [(s[0], s[1]) for s in spots]:
                continue
            # 反推屏幕像素后再拾取必须指回自己（确保点击该格心不会偏格）
            ccx, ccy = eng.cell_center(gx, gy)
            pc = eng.pick_cell(ccx, ccy)
            if pc == (gx, gy) and page.cell_available(gx, gy):
                spots.append((gx, gy))
            if len(spots) >= 40:
                break
        if len(spots) >= 40:
            break
    if len(spots) >= 40:
        break
assert len(spots) >= 20, ('可用刷兵格不足', len(spots))
print('[3] 找到 {} 个精确可落点测试格，区域中心约为 ({}, {})'.format(len(spots), cx0, cy0))

# [4] 模拟真实鼠标点击连续刷兵（直接走画布 mousePressEvent 入口）
page.set_brush_mode(True)
page.cb_brush_type.setCurrentText('GGI')
page.cb_brush_house.setCurrentIndex(max(0, page.cb_brush_house.findData(d.player_house() or 'Americans')))
page.cb_brush_vet.setCurrentIndex(0)
page.sp_brush_n.setValue(2)
# 视野居中到刷兵区域并放大到单位清晰可辨（zoom 0.85）
ccx, ccy = eng.cell_center(cx0, cy0)
canvas.zoom = 0.85
canvas.offset = QPointF(canvas.width() / 2.0 - ccx * canvas.zoom,
                        canvas.height() / 2.0 - ccy * canvas.zoom)
canvas.update()
pump(50)

n_before_units = len(d.unit_records() or [])
for i in range(10):
    gx, gy = spots[i * 2]
    wcx, wcy = eng.cell_center(gx, gy)
    sx, sy = canvas.world_to_view(wcx, wcy)
    # 鼠标移动过去 → 点左键（用真实 mousePressEvent）
    pos = QPointF(sx, sy)
    mv = QMouseEvent(QEvent.MouseMove, pos, QPointF(0,0), Qt.NoButton, Qt.NoButton, Qt.NoModifier)
    canvas.mouseMoveEvent(mv)
    mp_ev = QMouseEvent(QEvent.MouseButtonPress, pos, QPointF(0,0), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    canvas.mousePressEvent(mp_ev)
    mr_ev = QMouseEvent(QEvent.MouseButtonRelease, pos, QPointF(0,0), Qt.LeftButton, Qt.NoButton, Qt.NoModifier)
    canvas.mouseReleaseEvent(mr_ev)
    pump(20)

# 队列化放置：点完统一排空待写队列再核对落盘计数与增量
assert len(page._preview_units) > 0 or page.brush_session_count > 0, '点击后无即时预览贴图也无落盘结果'
page.flush_pending_writes()
assert page.brush_session_count >= 18, ('连刷计数不符', page.brush_session_count)
n_after_units = len(d.unit_records() or [])
assert n_after_units == n_before_units + page.brush_session_count, (
    '单位记录增量与计数不符', n_before_units, n_after_units, page.brush_session_count)
print('[4] 真实鼠标点击 10 次连续刷兵 OK：每次 2 个，累计 {} 个，单位记录 {} -> {}'.format(
    page.brush_session_count, n_before_units, n_after_units))
assert len(page.placed_sprites) == page.brush_session_count
assert len(page.feedback_marks) > 0, '成功反馈标记为空'

# [5] 测试按住拖动连刷：同一格重复 move 不重复刷，换格才刷
cnt_before_drag = page.brush_session_count
gx0, gy0 = spots[30]
ccx0, ccy0 = eng.cell_center(gx0, gy0)
pos_a = QPointF(*canvas.world_to_view(ccx0, ccy0))
canvas.mousePressEvent(QMouseEvent(QEvent.MouseButtonPress, pos_a, QPointF(0,0), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
page.flush_pending_writes()
n_after_press = page.brush_session_count
assert n_after_press > cnt_before_drag, '按下未触发刷兵'
# 同格再 move 两次（不应刷）
canvas.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, pos_a, QPointF(0,0), Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
canvas.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, pos_a, QPointF(0,0), Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
assert page.brush_session_count == n_after_press, '同一格重复 move 导致重复刷兵'
# 移到邻近格并超过 80ms 间隔 → 应继续刷
time.sleep(0.12)
gx1, gy1 = spots[32]
pos_b = QPointF(*canvas.world_to_view(*eng.cell_center(gx1, gy1)))
canvas.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, pos_b, QPointF(0,0), Qt.NoButton, Qt.LeftButton, Qt.NoModifier))
page.flush_pending_writes()
assert page.brush_session_count > n_after_press, '拖动换格未继续连刷'
canvas.mouseReleaseEvent(QMouseEvent(QEvent.MouseButtonRelease, pos_b, QPointF(0,0), Qt.LeftButton, Qt.NoButton, Qt.NoModifier))
print('[5] 按住拖动连刷 + 同格去重 OK（累计已刷 {} 个）'.format(page.brush_session_count))

# 再刷一队天启坦克让画面更丰富（用于视觉验收）
page.cb_brush_type.setCurrentText('HTNK')
page.sp_brush_n.setValue(1)
for i in range(5):
    gx, gy = spots[i * 3 + 1]
    wcx, wcy = eng.cell_center(gx, gy)
    pos = QPointF(*canvas.world_to_view(wcx, wcy))
    canvas.mouseMoveEvent(QMouseEvent(QEvent.MouseMove, pos, QPointF(0,0), Qt.NoButton, Qt.NoButton, Qt.NoModifier))
    canvas.mousePressEvent(QMouseEvent(QEvent.MouseButtonPress, pos, QPointF(0,0), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
    pump(15)

# 把鼠标悬停在刚刷过的某个落点附近制造幽灵预览画面，立刻截图
hx, hy = spots[1]
hcx, hcy = eng.cell_center(hx, hy)
hsx, hsy = canvas.world_to_view(hcx, hcy)
canvas.mouse_inside = True
canvas.mouse_view = QPointF(hsx, hsy)
canvas.hover_cell = (hx, hy)
pump(60)   # 保证绿圈/标签处于显示窗口期
canvas.update()
win.repaint()
app.processEvents()
fp1 = os.path.join(SHOT_DIR, '01_brush_live.png')
win.grab().save(fp1)
print('[截图] 笔刷模式实时预览与成功反馈：', fp1)

# [6] 右键短按退出笔刷
p_r = QPointF(300, 300)
canvas.mousePressEvent(QMouseEvent(QEvent.MouseButtonPress, p_r, QPointF(0,0), Qt.RightButton, Qt.RightButton, Qt.NoModifier))
canvas.mouseReleaseEvent(QMouseEvent(QEvent.MouseButtonRelease, p_r, QPointF(0,0), Qt.RightButton, Qt.NoButton, Qt.NoModifier))
assert not page.is_brush_mode(), '右键短按未退出笔刷模式'
print('[6] 右键短按退出笔刷模式 OK')

# [7] 浏览模式点选刚刷的单位 + Esc 退出测试
# 挑第一个 placed_sprites 的落点来点选
px0, py0, t0n, h0n, c0n = page.placed_sprites[0]
sx0, sy0 = canvas.world_to_view(*eng.cell_center(px0, py0))
canvas.mouse_inside = False
page.on_cell_selected(px0, py0)
pump(60)
win.repaint()
fp2 = os.path.join(SHOT_DIR, '02_browse_inspector.png')
win.grab().save(fp2)
print('[截图] 浏览模式点选 Inspector：', fp2)

page.set_brush_mode(True)
# 用 QKeyEvent 测 Esc
from PySide6.QtGui import QKeyEvent
canvas.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
assert not page.is_brush_mode(), 'Esc 未退出笔刷'
print('[7] Esc 退出笔刷 + 选中单位 Inspector OK')

# [8] 另存副本重读确认全部落盘，原档 md5 不变
out = os.path.join(os.environ['TEMP'], 'qt_brush_verify.sav')
if os.path.exists(out):
    os.remove(out)
n_mem_final = len(d.unit_records() or [])
win.session.save_copy(out)
d2 = SaveDoc(out)
us2_all = d2.unit_records() or []
us2 = [r for r in us2_all if r.get('x') is not None]
# unit_records 含少量 x=None 的未部署模板记录，原档重读后仍保留，因此比全量条数再比带坐标落点
assert len(us2_all) == n_mem_final, ('副本单位总条数与内存最终值不对', n_mem_final, len(us2_all))
# 检查每个新刷落点在副本里真有对应型号与坐标的单位
missing = 0
for gx, gy, tname, house, cls in page.placed_sprites:
    if not any(int(u.get('x')) == gx and int(u.get('y')) == gy and str(u.get('type')) == tname for u in us2):
        missing += 1
assert missing == 0, ('副本中缺少落点单位数：', missing)
print('[8] 另存副本重读校验 OK：{} 个刷出单位全部按真实落点写入副本；原档 md5 未变：{}'.format(
    len(page.placed_sprites), md5(src) == md5_0))
assert md5(src) == md5_0

os.remove(out)
print('\n==== TRUE MAP + CONTINUOUS BRUSH E2E CHECKS PASSED ====')
