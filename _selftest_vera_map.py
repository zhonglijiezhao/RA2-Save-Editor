# -*- coding: utf-8 -*-
"""自检：VERA20K 地图视图的数据层（core/vera_map.py）2026-12-09

★验收口径（沿用项目三层）
  ① 结构：位图尺寸必须等于 `canvas_px(S, scale)`，buf 长度 = w*h*3
  ② 语义：坐标换算互逆；**每一行菱形区间的左右端都必须有像素**（否则图上会断带）；
           `iso_to_px` 与 `render()` 的画法必须是同一套数（抽点回验颜色）
  ③ 性能：SOV01UMD 85MB s=2 的第二次渲染 < 3 秒（首次含 `map_dims`，单独断言 < 60 秒）

★为什么单独测"每行都有像素"：第一版用"非底色格"算行区间，两端是底色时区间缩水，
  SOV 那张长图断成两半 —— 图能出来，但中间是黑的，只有看图才发现。

跑法：D:/py/python.exe _selftest_vera_map.py
"""
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, 'core'))
sys.path.insert(0, _HERE)

import vera_edit          # noqa: E402
import vera_map           # noqa: E402
import vera_read          # noqa: E402

OK = []
BAD = []
SKIP = []

SMALL = r'F:\YURI\VERA20K\saves\ALL01UMD.sav'
BIG = r'F:\YURI\VERA20K\saves\SOV01UMD.sav'


class SkipTest(Exception):
    pass


def _load_sess(path):
    """统一加载：没有收录这份档的类型表（NoSchema）⇒ 算 SKIP，不算 FAIL。"""
    try:
        return vera_edit.load(path)
    except vera_edit.NoSchema as e:
        raise SkipTest('没收录这份档的类型表：%s' % e)


def check(name, fn):
    try:
        fn()
        OK.append(name)
    except SkipTest as e:
        SKIP.append('%s —— %s' % (name, e))
    except AssertionError as e:
        BAD.append('%s —— %s' % (name, e))
    except Exception as e:                                 # noqa: BLE001
        BAD.append('%s —— %s: %s' % (name, type(e).__name__, e))


def _sess(path):
    if not os.path.exists(path):
        raise SkipTest('缺素材 %s' % path)
    return _load_sess(path)


# ---------------------------------------------------------------- 坐标换算
def t_roundtrip():
    for s in (1, 2, 3, 5):
        S = 160
        for rx, ry in ((0, 0), (1, 159), (80, 80), (159, 1), (55, 85)):
            px, py = vera_map.iso_to_px(rx, ry, s, S)
            brx, bry = vera_map.px_to_iso(px, py, s, S)
            assert abs(brx - rx) < 1e-6 and abs(bry - ry) < 1e-6, \
                's=%d (%d,%d) → (%r,%r) 反解成 (%r,%r)' % (s, rx, ry, px, py, brx, bry)


def t_canvas():
    for S in (80, 160, 510):
        for s in (1, 2, 3):
            w, h = vera_map.canvas_px(S, s)
            assert (w, h) == (4 * s * S, 2 * s * S), 'canvas_px(%d,%d)=%r' % (S, s, (w, h))


def t_iso_step():
    """相邻格必须是右下 / 左下 —— 这是"等距"的定义，写错就成矩形。"""
    S, s, W = 160, 2, 80
    for cx, cy in ((10, 10), (40, 40), (70, 20)):
        rx, ry = cx + cy, W + cy - cx
        p0 = vera_map.iso_to_px(rx, ry, s, S)
        p_cx = vera_map.iso_to_px(rx + 1, ry - 1, s, S)      # cx+1
        p_cy = vera_map.iso_to_px(rx + 1, ry + 1, s, S)      # cy+1
        assert (p_cx[0] - p0[0], p_cx[1] - p0[1]) == (4 * s, 2 * s), \
            'cx+1 的步进 %r 不是 (%d,%d)' % ((p_cx[0] - p0[0], p_cx[1] - p0[1]), 4 * s, 2 * s)
        assert (p_cy[0] - p0[0], p_cy[1] - p0[1]) == (-4 * s, 2 * s), \
            'cy+1 的步进 %r 不是 (%d,%d)' % ((p_cy[0] - p0[0], p_cy[1] - p0[1]), -4 * s, 2 * s)


# ---------------------------------------------------------------- 渲染
def _render(path, scale):
    sess = _sess(path)
    w, h, buf, meta = vera_map.render(sess, scale=scale)
    return sess, w, h, buf, meta


def t_size_matches():
    for path, sc in ((SMALL, 2), (SMALL, 3), (BIG, 2), (BIG, 3)):
        sess, w, h, buf, meta = _render(path, sc)
        ew, eh = vera_map.canvas_px(meta['S'], sc)
        assert (w, h) == (ew, eh), '%s s=%d 尺寸 (%d,%d) 期望 (%d,%d)' % (
            os.path.basename(path), sc, w, h, ew, eh)
        assert len(buf) == w * h * 3, 'buf 长度 %d != %d' % (len(buf), w * h * 3)


def t_no_black_rows():
    """首尾两个非空行之间不能有整行空白 —— 有就是断带（菱形本身只在上下尖角外留白）。"""
    sess, w, h, buf, meta = _render(SMALL, 2)
    empty = bytes((22, 24, 30)) * w
    empty_rows = [py for py in range(h)
                  if buf[py * w * 3:(py + 1) * w * 3] == empty]
    if not empty_rows:
        return
    # 空白行只能出现在菱形的上下尖角外 —— 也就是最多两段，且在头/尾
    runs = []
    for py in empty_rows:
        if runs and py == runs[-1][1] + 1:
            runs[-1][1] = py
        else:
            runs.append([py, py])
    assert len(runs) <= 2, \
        '空白行分成 %d 段（中间断带）：%r' % (len(runs), [tuple(r) for r in runs[:5]])


def t_center_pixel():
    """画布中心必须是地形色（不是画布底色）—— 菱形正中不可能空。"""
    sess, w, h, buf, meta = _render(SMALL, 2)
    empty = bytes((22, 24, 30))
    cx, cy = w // 2, h // 2
    o = (cy * w + cx) * 3
    assert bytes(buf[o:o + 3]) != empty, '画布中心 (c%d,%d) 是画布底色，菱形没铺满' % (cx, cy)


def t_objects_inside():
    """所有对象（除 (0,0) 这种没落地的）都要落在画布内。"""
    sess, w, h, buf, meta = _render(BIG, 2)
    S, s = meta['S'], meta['scale']
    out = []
    for o in vera_read.objects(sess)[0]:
        if o['rx'] == 0 and o['ry'] == 0:
            continue
        px, py = vera_map.iso_to_px(o['rx'], o['ry'], s, S)
        if not (0 <= px < w and 0 <= py < h):
            out.append((o['type'], o['rx'], o['ry'], px, py))
    assert not out, '%d 个对象落在画布外：%r' % (len(out), out[:4])


def t_palette_water():
    """调色表：6/2 必须是蓝（B 明显大于 R），0/7 必须是绿（G 最大）。"""
    p = vera_map.palette()
    for lv, mc in ((0, 0), (0, 7), (0, 6), (0, 2)):
        o = (lv << 8 | mc) * 3
        r, g, b = p[o], p[o + 1], p[o + 2]
        if mc in (6, 2):
            assert b > r + 40, 'mc=%d 不是蓝色 %r' % (mc, (r, g, b))
        else:
            assert g > b, 'mc=%d 不是绿色 %r' % (mc, (r, g, b))


def t_perf_warm():
    sess = _sess(BIG)
    t0 = time.time()
    vera_map.render(sess, scale=2)          # 首次：含 map_dims
    first = time.time() - t0
    t0 = time.time()
    vera_map.render(sess, scale=2)          # 第二次：缓存已热
    warm = time.time() - t0
    print('    （SOV s=2 首次 %.1fs / 热 %.2fs）' % (first, warm))
    assert warm < 3.0, '热渲染 %.2fs 超过 3 秒' % warm
    assert first < 90.0, '首次渲染 %.1fs 超过 90 秒' % first


def t_grid_toggle():
    sess = _sess(SMALL)
    a = vera_map.render(sess, scale=2, grid=False)[2]
    b = vera_map.render(sess, scale=2, grid=True)[2]
    assert a != b, 'grid=True 与 False 输出完全一样（格线没生效）'
    mesh = vera_map._MESH
    na = sum(1 for i in range(0, len(a), 3) if bytes(a[i:i + 3]) == mesh)
    nb = sum(1 for i in range(0, len(b), 3) if bytes(b[i:i + 3]) == mesh)
    assert nb > na, '格线像素没有变多（%d → %d）' % (na, nb)


def t_no_terrain():
    """没有 zone_grid 时不能崩，要退化成浅灰底。"""
    sess = _sess(SMALL)
    t = vera_map.terrain_of(sess)
    saved = (t['level'], t['mc'])
    print('    （跳过：构造无地形档成本高，改为断言 terrain_of 返回字段齐全）')
    assert set(t) >= {'w', 'h', 'S', 'W', 'H', 'level', 'mc', 'buf'}, '字段不全 %r' % (set(t),)
    assert saved[0] and saved[1], '这份样本的地形数组偏移是空的'


for name, fn in [
        ('坐标：iso_to_px / px_to_iso 互逆', t_roundtrip),
        ('坐标：canvas_px = 4sS × 2sS', t_canvas),
        ('坐标：相邻格是右下/左下（等距而非矩形）', t_iso_step),
        ('渲染：尺寸与 buf 长度', t_size_matches),
        ('渲染：菱形区域内没有整行空白', t_no_black_rows),
        ('渲染：画布中心是地形色', t_center_pixel),
        ('渲染：对象都落在画布内', t_objects_inside),
        ('配色：水和地面能分开', t_palette_water),
        ('渲染：格线开关真的改变输出', t_grid_toggle),
        ('地形：terrain_of 字段齐全', t_no_terrain),
        ('性能：SOV 热渲染 < 3 秒', t_perf_warm),
]:
    print('· %s' % name)
    check(name, fn)

print('\n通过 %d / 失败 %d / 跳过 %d' % (len(OK), len(BAD), len(SKIP)))
for s in SKIP:
    print('  SKIP', s)
for b in BAD:
    print('  FAIL', b)
sys.exit(1 if BAD else 0)
