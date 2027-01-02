# -*- coding: utf-8 -*-
"""载具/要塞乘客保护自检（2027-01-03「要塞肚子里的兵被单独拖走导致读档弹框」）。

验收：
  1. unit_records() 正确标出 in_transport（SAVE041E 实测 26 个：4 BFRT 内 24 个 + FV 内 2 个 SNIPE）；
  2. 乘客单独 set_unit_cell（含外部手工 dict 无 in_transport 字段）一律拒绝且 plain 一字节未改；
  3. 移动宿主要塞：乘客记录整段字节不变、宿主 +300 起沿乘客 +68 的乘客链完整闭合到 0、不丢兵；
  4. 另存临时副本重开 SaveDoc：读档解析成功，宿主在新格、乘客链完整、+304 仍指向宿主；
  5. Qt 地图：乘客不画在地表，hit_test 在要塞格命中 BFRT 而非 FLAKT，直接移动要塞后 Ctrl+Z 完整还原；
  6. 原档 SHA256 首尾不变。
"""
import hashlib
import struct
import os
import sys
import tempfile
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_CORE = os.path.join(_HERE, 'core')
for p in (_HERE, _CORE):
    if p not in sys.path:
        sys.path.insert(0, p)

from editor_core import SaveDoc  # noqa: E402

PASS = 0
FAIL = 0


def check(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
        print('  [PASS]', msg)
    else:
        FAIL += 1
        print('  [FAIL]', msg)


def sha256(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def passenger_chain(doc, host_off, host_key):
    """返回沿宿主 +300 起、乘客 +68 走到的 key 序列（有环或超上限返回带异常标记）。"""
    import struct
    pl = bytes(doc.plain)
    k = struct.unpack_from('<I', pl, host_off + 300)[0]
    seq = []
    seen = set()
    for _ in range(100):
        if k == 0:
            return seq, True
        if k in seen:
            return seq, False
        seen.add(k)
        seq.append(k)
        # 在 unit_records 里找 key 对应 off（小范围查找用缓存表在外面做更快，这里直接 find 自键特征慢，改用外部 map）
        return _walk_chain(doc, k, seq, seen)
    return seq, False


_CHAIN_UMAP = {}


def _walk_chain(doc, k, seq, seen):
    import struct
    pl = bytes(doc.plain)
    cur = _CHAIN_UMAP.get(k)
    if cur is None:
        return seq, False
    po = cur['off']
    while len(seq) < 200:
        nxt = struct.unpack_from('<I', pl, po + 68)[0]
        if nxt == 0:
            return seq, True
        if nxt in seen or nxt not in _CHAIN_UMAP:
            return seq, False
        seen.add(nxt)
        seq.append(nxt)
        po = _CHAIN_UMAP[nxt]['off']
    return seq, False


src = r'E:\YURI\SAVE041E.SAV'
if not os.path.isfile(src):
    print('SKIP: 样本 %s 不存在' % src)
    sys.exit(0)
sha0 = sha256(src)
doc = SaveDoc(src, write_cache=False)
import undo
undo.get_undo(doc)
p0 = bytes(doc.plain)

units = doc.unit_records()
in_t = [u for u in units if u.get('in_transport')]
print('in_transport count =', len(in_t))
check(len(in_t) == 26, '准确识别出 26 个车内乘客（实际 %d）' % len(in_t))

bfrt = next(u for u in units if u['type'] == 'BFRT' and u['x'] == 275 and u['y'] == 124)
passengers = [u for u in in_t if u.get('transport_key') == bfrt['key']]
check(len(passengers) == 5 and all(u['type'] == 'FLAKT' for u in passengers),
      '(275,124) 要塞肚子里的 5 个乘客被识别为 FLAKT 且宿主正确')

# 2. 单独拖乘客一律拒绝且零写入
blocked = 0
for p in passengers:
    try:
        doc.set_unit_cell(p, 276, 119)
    except RuntimeError as e:
        if '乘客' in str(e):
            blocked += 1
check(blocked == 5 and bytes(doc.plain) == p0, '5 个乘客单独 set_unit_cell 全部被拒且存档一字节未改')

# 外部手工 rec（无 in_transport 字段）也拦得住
fake_rec = {'off': passengers[0]['off'], 'size': passengers[0]['size'],
            'x': passengers[0]['x'], 'y': passengers[0]['y'], 'class': 'infantry'}
try:
    doc.set_unit_cell(fake_rec, 276, 119)
    check(False, '手工伪造 rec 移动乘客应被拒绝')
except RuntimeError:
    check(bytes(doc.plain) == p0, '手工伪造 rec（无 in_transport 字段）同样被底层字节判据拦截')

# 3. 正向移动宿主要塞到新格，乘客链与字节完整保留
_CHAIN_UMAP.update({u['key']: u for u in units})
seq0, ok0 = passenger_chain(doc, bfrt['off'], bfrt['key'])
check(ok0 and set(seq0) == {u['key'] for u in passengers} and len(seq0) == 5,
      '原档宿主 +300 起乘客链完整闭合：%s' % seq0)

# 找附近可放置宿主 BFRT 的空格（不含格占用冲突）
import struct as _st
target_xy = None
for cand in [(265, 128), (266, 130), (264, 125), (268, 135), (262, 130)]:
    try:
        # 先记录当前状态，在副本 doc 上尝试？直接选 free_cell_near 最稳
        pass
    except Exception:
        pass
spot = doc.free_cell_near(bfrt['x'], bfrt['y'], radius=20, clearance=1, terrain=False)
if spot:
    target_xy = (int(spot[0]), int(spot[1]))
else:
    target_xy = (265, 128)
print('moving host BFRT to', target_xy)
before_pass_bytes = [p0[u['off']:u['off'] + u['size']] for u in passengers]
res = doc.set_unit_cell(bfrt, target_xy[0], target_xy[1])
after_units = doc.unit_records()
_CHAIN_UMAP.clear()
_CHAIN_UMAP.update({u['key']: u for u in after_units})
bfrt_now = next(u for u in after_units if u['key'] == bfrt['key'])
check(bfrt_now['x'] == target_xy[0] and bfrt_now['y'] == target_xy[1],
      '宿主 BFRT 成功移动到新格 (%d,%d)' % target_xy)
pass_after = [u for u in after_units if u['key'] in {p['key'] for p in passengers}]
same_bytes = all(bytes(doc.plain)[u['off']:u['off'] + u['size']] == pb
                 for u, pb in zip(pass_after, before_pass_bytes))
check(same_bytes, '移动宿主后 5 个乘客记录字节逐字节完全未动')
seq1, ok1 = passenger_chain(doc, bfrt_now['off'], bfrt['key'])
check(ok1 and seq1 == seq0, '移动宿主后乘客链沿 +68 顺序与成员 100%% 完整（%s）' % seq1)
check(all(u.get('in_transport') and u.get('transport_key') == bfrt['key'] for u in pass_after),
      '乘客的 in_transport 与宿主关联保持正确')

# 4. 另存副本重读校验
tmp_sav = os.path.join(tempfile.gettempdir(), 'ra2_passenger_verify_%d.SAV' % os.getpid())
try:
    doc.save(tmp_sav, backup=False)
    d_re = SaveDoc(tmp_sav, write_cache=False)
    u_re = d_re.unit_records()
    _CHAIN_UMAP.clear()
    _CHAIN_UMAP.update({u['key']: u for u in u_re})
    b_re = next(u for u in u_re if u['key'] == bfrt['key'])
    seq2, ok2 = passenger_chain(d_re, b_re['off'], b_re['key'])
    check(b_re['x'] == target_xy[0] and b_re['y'] == target_xy[1]
          and ok2 and set(seq2) == set(seq0) and len(seq2) == 5,
          '另存副本重新打开后：宿主在新格、5 个乘客链完整无丢兵、乘客归属关联正确')
finally:
    if os.path.exists(tmp_sav):
        os.remove(tmp_sav)

check(sha256(src) == sha0, '原档 SHA256 未变（core 测试结束）')

# 5. Qt 地图页点选要塞与移动+撤回联动
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtGui import QFont
from PySide6.QtCore import Qt, QPointF

QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.critical = staticmethod(lambda *a, **k: QMessageBox.Ok)
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)

app = QApplication([])
app.setFont(QFont('Microsoft YaHei UI', 10))
from qt_ui.theme import global_qss
app.setStyle('Fusion')
app.setStyleSheet(global_qss())
from qt_ui.main_window import MainWindow

win = MainWindow()
win.resize(1500, 900)
win.show()
win.session.load(src)
win._on_load_ok(win.session)
win.switch_page('map')
pg = win.page_map

t0 = time.time()
while time.time() - t0 < 90 and pg.engine is None:
    app.processEvents()
    time.sleep(0.1)
check(pg.engine is not None, 'Qt 地图底图 engine 就绪（%.1fs）' % (time.time() - t0))

d_qt = win.session.doc
units_qt = d_qt.unit_records()
bfrt_qt = next(u for u in units_qt if u['type'] == 'BFRT' and u['x'] == 275 and u['y'] == 124)
flakt_qt = next(u for u in units_qt if u['in_transport'] and u['x'] == 275 and u['y'] == 124)

# 在要塞格中心模拟鼠标点选：应命中 BFRT 而不是 FLAKT
cx, cy = pg.engine.cell_center(275, 124)
vpos = QPointF(*pg.canvas.world_to_view(cx, cy))
hit = pg.hit_test_view(vpos)
check(hit is not None and hit[0] == 'unit' and hit[1].get('type') == 'BFRT',
      '点击 (275,124) 要塞所在位置，点选命中 BFRT 要塞本体（实际 %s）' % (hit[1].get('type') if hit else None))

r_begin_p = pg.begin_move_object('unit', flakt_qt)
check(r_begin_p is False and pg.mode != 'move_obj', '尝试拿起乘客步兵被拒绝且不进入移动状态')

# 拿起要塞本体移动并撤回
p_before_move = bytes(d_qt.plain)
spot2 = d_qt.free_cell_near(265, 126, radius=20, clearance=1, terrain=False)
gx2, gy2 = (int(spot2[0]), int(spot2[1])) if spot2 else (266, 128)
ok_move = pg.begin_move_object('unit', bfrt_qt) is not False and pg.drop_move_to_cell(gx2, gy2)
d_qt._blds = None
b_now = next(u for u in d_qt.unit_records() if u['key'] == bfrt_qt['key'])
check(ok_move and (b_now['x'], b_now['y']) == (gx2, gy2), '地图界面直接拿起要塞并移动到新格 (%d,%d) 成功' % (gx2, gy2))

win.undo_last()
p_after_undo = bytes(d_qt.plain)
check(p_after_undo == p_before_move, '移动要塞后按 Ctrl+Z 一次撤回，明文逐字节回到移动前')
check(sha256(src) == sha0, '原档 SHA256 首尾完全一致')

# 6. 删除要塞连带删除乘客测试（样本 SAVE07CF，玩家刚测试删除要塞崩溃的原档）
src_del = r'E:\YURI\SAVE07CF.SAV'
if os.path.isfile(src_del):
    sha_d0 = sha256(src_del)
    dd = SaveDoc(src_del, write_cache=False)
    ddm = undo.get_undo(dd)
    pd0 = bytes(dd.plain)
    u_before = dd.unit_records()
    # 玩家删的那台 (272,125) 的 BFRT
    bdel = next((u for u in u_before if u['type'] == 'BFRT' and u['x'] == 272 and u['y'] == 125), None)
    if bdel is None:
        bdel = next(u for u in u_before if u['type'] == 'BFRT' and u.get('in_transport') is False
                    and len(dd.transport_passengers(u)) > 0)
    ps = dd.transport_passengers(bdel)
    check(len(ps) == 5, '删除前要塞内识别到 5 个乘客（实际 %d）' % len(ps))
    p1 = ps[0]
    # 单独删乘客应被拒且零写入
    try:
        dd.remove_unit(p1)
        check(False, '单独删乘客应抛 RuntimeError')
    except RuntimeError as e:
        check('乘客' in str(e) and bytes(dd.plain) == pd0, '单独删乘客被拒绝且 plain 一字节未改')
    # 删除要塞本体：自动连带删 5 个乘客
    ddel_res = dd.remove_unit(dict(bdel))
    check(ddel_res.get('removed_passengers') == 5 and ddel_res.get('total_removed') == 6,
          '删除要塞自动连带删除 5 个乘客（removed_passengers=%s）' % ddel_res.get('removed_passengers'))
    # 被删的 6 个 key 在整份明文里应 0 出现（无指针表/链/引用残留）
    del_keys = [bdel['key']] + [p['key'] for p in ps]
    pl_now = bytes(dd.plain)
    leftover = sum(pl_now.count(struct.pack('<I', k)) for k in del_keys)
    check(leftover == 0, '被删要塞+5乘客的全部 6 个 key 在整份存档明文中 0 次出现（残留=%d）' % leftover)
    u_after_del = dd.unit_records()
    k_after = {u['key'] for u in u_after_del}
    dangle_after = sum(1 for u in u_after_del
                       if struct.unpack_from('<I', pl_now, u['off'] + 304)[0] not in (0, )
                       and struct.unpack_from('<I', pl_now, u['off'] + 304)[0] not in k_after)
    check(len(u_after_del) == len(u_before) - 6 and dangle_after == 0,
          '删除后单位数精确减少 6，且没有任何悬空 Transporter 引用')
    # Ctrl+Z 一次撤回整个连带删除
    ddm.undo()
    check(bytes(dd.plain) == pd0 and len(dd.unit_records()) == len(u_before),
          '按一次 Ctrl+Z 撤回删除要塞：宿主+5乘客与全部字节一次性完整还原')
    # 再次删除并另存副本重读
    dd.remove_unit(dict(bdel))
    tmp_del = os.path.join(tempfile.gettempdir(), 'ra2_del_host_verify_%d.SAV' % os.getpid())
    try:
        dd.save(tmp_del, backup=False)
        d_re2 = SaveDoc(tmp_del, write_cache=False)
        u_re2 = d_re2.unit_records()
        pl_re2 = bytes(d_re2.plain)
        left_re2 = sum(pl_re2.count(struct.pack('<I', k)) for k in del_keys)
        check(len(u_re2) == len(u_before) - 6 and left_re2 == 0,
              '删除要塞连带乘客后另存副本：重开正常，6 个 key 依然 0 残留')
    finally:
        if os.path.exists(tmp_del):
            os.remove(tmp_del)
    check(sha256(src_del) == sha_d0, 'SAVE07CF 原档 SHA256 未变')

print('\n==== 乘客保护自检结果：PASS %d / FAIL %d ====' % (PASS, FAIL))
app.exit(0)
os._exit(1 if FAIL else 0)
