# -*- coding: utf-8 -*-
"""核心自检：单元标记移动（move_cell_marker / check_cell_marker_move）与删除交互。

样本动态从 E:\\YURI 找「带 >=2 个单元标记」的 .sav（铁律：不依赖固定档名；找不到则 SKIP 不 FAIL）。
只读原档、只在内存 `d.plain` 上改。

跑：D:/py/python.exe _selftest_cellmark_move_core.py
"""
import glob
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'core'))
from editor_core import SaveDoc, CELL_COUNT_OFF  # noqa: E402

OK = FAIL = 0


def chk(cond, msg, extra=None):
    global OK, FAIL
    if cond:
        OK += 1
        print('  [PASS] %s' % msg)
    else:
        FAIL += 1
        print('  [FAIL] %s%s' % (msg, '' if extra is None else ('  -> %r' % (extra,))))


d = None
sample = None
for p in sorted(set(glob.glob(r'E:\YURI\*.SAV') + glob.glob(r'E:\YURI\*.sav'))):
    try:
        dd = SaveDoc(p)
        ms = dd.cell_markers()
    except Exception:
        continue
    if len(ms) >= 2:
        d, sample = dd, p
        break

if d is None:
    print('SKIP: E:\\YURI 下未找到带 >=2 个单元标记的样本')
    sys.exit(0)

print('样本: %s' % sample)
pl = d.plain
n0 = len(pl)
ms = d.cell_markers()
m0, m1 = ms[0], ms[1]
ckey = m0['cell_key']
cnt0 = m0['count']
coff = d.cell_offsets()

# 找一个 +80==0 的目标空格（且 +88 故意也覆盖非 ffffffff 的格）
dst_free = None
dst_nonff = None
for (x, y), obj in sorted(coff.items()):
    i = obj + SaveDoc.CELL_TAGLINK_OFF
    if struct.unpack_from('<I', pl, i)[0] == 0 and (x, y) != (m0['x'], m0['y']):
        if dst_free is None:
            dst_free = (x, y)
        if pl[i + 8:i + 12] != SaveDoc.CELL_MARK_TAIL and dst_nonff is None:
            dst_nonff = (x, y)
    if dst_free and dst_nonff:
        break

print('== 1. 基本移动（含挂接总数不变、只改 8 字节）==')
before = bytes(pl)
info = d.move_cell_marker(m0, *dst_free, dry_run=True)
chk(info['dry_run'] and bytes(pl) == before, 'dry_run 一个字节不改')
ok, _ = d.check_cell_marker_move(m0, *dst_free)
chk(ok, '目标空格 check 通过')
info = d.move_cell_marker(m0, *dst_free)
after = bytes(pl)
chk(len(d.plain) == n0, '明文长度不变')
diffs = [i for i in range(n0) if after[i] != before[i]]
allowed = set(range(info['src_link'], info['src_link'] + 4)) | set(
    range(info['dst_link'], info['dst_link'] + 4))
chk(set(diffs).issubset(allowed) and len(diffs) <= 8,
    '改动字节全部落在源/目标 CellClass +80 的 8 字节内（实际 %d 字节）' % len(diffs))
ms_after = d.cell_markers()
chk(d.cell_markers_at(*dst_free) and any(
    m['cell_key'] == ckey for m in d.cell_markers_at(*dst_free)),
    '新位置能扫到该 CellTag 的单元标记')
chk(not any(m['cell_key'] == ckey for m in d.cell_markers_at(m0['x'], m0['y'])),
    '原位置不再挂该 CellTag')
cnt1 = struct.unpack_from('<I', pl, m0['cell_off'] + CELL_COUNT_OFF)[0]
chk(cnt1 == cnt0, 'CellTag 挂接总数不变（%d == %d）' % (cnt1, cnt0))
other_pos_before = [(m['x'], m['y'], m['cell_key']) for m in ms
                    if m['cell_key'] != ckey]
other_pos_after = [(m['x'], m['y'], m['cell_key']) for m in ms_after
                   if m['cell_key'] != ckey]
chk(other_pos_before == other_pos_after, '其它 CellTag 的标记完全未动')

print('== 2. 移回原位 ⇒ 明文逐字节复原 ==')
m_moved = [m for m in d.cell_markers_at(*dst_free) if m['cell_key'] == ckey][0]
d.move_cell_marker(m_moved, m0['x'], m0['y'])
chk(bytes(d.plain) == before, '移回后整份明文与最初逐字节一致')

print('== 3. 目标格已挂同一条 CellTag 的标记 ⇒ 拒绝 ==')
same_pos = next(((x, y) for (x, y), obj in coff.items()
                 if struct.unpack_from('<I', pl, obj + 80)[0] == ckey
                 and (x, y) != (m0['x'], m0['y'])), None)
if same_pos:
    ok, why = d.check_cell_marker_move(m0, *same_pos)
    chk(not ok, '同 CellTag 目标格被拒绝：%s' % why)
    b = bytes(pl)
    try:
        d.move_cell_marker(m0, *same_pos)
        chk(False, '不应执行成功')
    except ValueError:
        chk(bytes(pl) == b, '抛 ValueError 且明文不变')

print('== 4. 目标格挂别的 CellTag ⇒ 拒绝 ==')
ok, why = d.check_cell_marker_move(m0, m1['x'], m1['y'])
if m1['cell_key'] != ckey:
    chk(not ok, '其它 CellTag 目标格被拒绝：%s' % why)
else:
    chk(True, '(前两个标记同属一个 CellTag，跳过异键分支)')

print('== 5. 目标格 +88 非 ffffffff 的格子也能正常挪入并被索引 ==')
if dst_nonff is not None:
    d.move_cell_marker(m0, *dst_nonff)
    found = any(mm['cell_key'] == ckey for mm in d.cell_markers_at(*dst_nonff))
    chk(found, '挪到 +88=%s 的格子后仍能被 cell_markers() 索引到' % '非ffffffff')
    m_b = [mm for mm in d.cell_markers_at(*dst_nonff) if mm['cell_key'] == ckey][0]
    d.move_cell_marker(m_b, m0['x'], m0['y'])
    chk(bytes(d.plain) == before, '复原后逐字节一致')
else:
    chk(True, '(样本没有 +88 非 ffffffff 的空格，跳过)')

print('== 6. 挪走后再删源格标记：防误删 ==')
d.move_cell_marker(m0, *dst_free)
try:
    d.clear_cell_marker(m0)   # m0 是旧的 link_off（源格），现在 +80 已经是 0
    chk(False, '旧 dict 指向已清空的源格应抛错')
except ValueError:
    chk(True, '旧 dict 对已清空的源格删除被拒绝（不误伤新位置）')
chk(d.cell_markers_at(*dst_free), '新位置的标记安然无恙')

print('\n==== 核心自检：PASS %d / FAIL %d ====' % (OK, FAIL))
sys.exit(1 if FAIL else 0)
