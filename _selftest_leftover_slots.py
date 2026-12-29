# -*- coding: utf-8 -*-
"""自检：源码级残留检测（只查真会被 Swizzle 的指针槽位与向量表）2026-12-29。

覆盖：
  A. 原「误报残留卡死保存」案例（ALL01UMD 档删带伴随建筑 CAMSC06）现在 leftover 为空、可直接 save()、重开正常；
  B. 非 Swizzle 字段写入目标键值不误报；
  C. 真 Swizzle 空指针槽写入目标键值必被精确抓到，sweep_key_refs 原地清 0 后除该 4 字节外整份明文不变、长度不变；
  D. 向量表条目残留能被识别，sweep_key_refs 删条目且表头 count −1、其余元素顺序不变；
  E. drop_companion=True（连伴随动画一起删）配合新自动清理后无真残留、可保存重开、伴随对象与建筑均已消失。

跑：D:/py/python.exe _selftest_leftover_slots.py
"""
import os
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'core'))
from editor_core import SaveDoc  # noqa: E402

OK = FAIL = 0


def chk(cond, msg, extra=None):
    global OK, FAIL
    if cond:
        OK += 1
        print('  [PASS] %s' % msg)
    else:
        FAIL += 1
        print('  [FAIL] %s%s' % (msg, '' if extra is None else ('  -> %r' % (extra,))))


def pick_sample():
    import glob
    cands = [r'E:\YURI\SAVE0029.SAV', r'E:\YURI\ALL01UMD_放AMRADR.SAV', r'E:\YURI\ALL01UMD.sav']
    cands += sorted(glob.glob(r'E:\YURI\*.SAV'))
    cands += sorted(glob.glob(r'E:\YURI\*\*.SAV')) + sorted(glob.glob(r'E:\YURI\*\*\*.SAV'))
    cands += sorted(glob.glob(os.path.join(HERE, '_exp', '*.SAV')))
    for p in cands:
        if os.path.isfile(p):
            d = SaveDoc(p)
            if len(d._bld_group()[0]) >= 7:
                return p
    return None


SAMPLE = pick_sample()
if not SAMPLE:
    print('SKIP: 缺少测试存档样本')
    sys.exit(0)

print('== A. 原误报残留案例：可直接保存 + 重开 ==')
d = SaveDoc(SAMPLE)
pl = d.plain
hs, _ = d._bld_group()
idx_target = None
for idx, g in enumerate(hs):
    cks = [struct.unpack_from('<I', pl, g + 16 + off)[0] for off in (1388, 1392, 1396, 1400)]
    if any(cks) and len(cks) >= 0:
        idx_target = idx
        break
assert idx_target is not None
bkey = struct.unpack_from('<I', pl, hs[idx_target] + 16)[0]
nb0 = len(d._bld_group()[0])
r = d.remove_building(idx_target)
chk(r['leftover_refs'] == {}, '删除后真残留 left_refs 为 {}（旧版此处误报 2 处）', r['leftover_refs'])
chk(getattr(d, '_unsafe_leftover', None) is None, '_unsafe_leftover 已清空')
chk(len(r.get('companions_removed') or []) > 0 and not r.get('companions_moved'),
    '默认已是零孤儿彻底删：实删伴随 %d 个、搬走孤儿 0 个' % len(r.get('companions_removed') or []))

tmp_a = os.path.join(tempfile.gettempdir(), 'ra2_slot_test_a.sav')
try:
    d.save(tmp_a, backup=False)
    chk(True, 'save() 未被安全闸误拦，成功写盘')
    d_re = SaveDoc(tmp_a)
    chk(len(d_re._bld_group()[0]) == nb0 - 1, '重开后建筑数 %d → %d' % (nb0, len(d_re._bld_group()[0])))
    chk(d_re.leftover_refs([bkey]) == {}, '重开后被删建筑键真残留仍为 0')
finally:
    if os.path.exists(tmp_a):
        os.remove(tmp_a)

print('== B. 非 Swizzle 字段写键值 → 不误报 ==')
d = SaveDoc(SAMPLE)
# 挑一栋建筑：Anims 数组在 this+0x55c（Bld offs 内），挑一个 this+0x60（确认不在 Bld offs 内的普通字段）
bdefs = next(v for v in d._swizzle_defs() if v[1] == 1824)
offs = set(bdefs[2])
non_off = None
for cand in range(0x60, 0x200, 4):
    if cand not in offs:
        non_off = cand
        break
chk(non_off is not None, '找到非 Swizzle 字段偏移 this+0x%X' % non_off)
# 找一条主 vtable 匹配的建筑记录
raw_b = next(v[0] for v in d._swizzle_defs() if v[1] == 1824)
pl = d.plain
bpos = pl.find(raw_b)
pos_non = bpos + 20 + non_off
fake_key = 0x5A7E9B31
old_bytes = bytes(pl[pos_non:pos_non + 4])
before_b = bytes(pl)
struct.pack_into('<I', pl, pos_non, fake_key)
chk(d.pointer_refs([fake_key]) == {}, '非 Swizzle 字段里的 4 字节巧合不报残留（leftover_refs 也为空：%s）'
    % (d.leftover_refs([fake_key]) == {}))
# 复原这 4 字节（内存复原）
pl[pos_non:pos_non + 4] = old_bytes
chk(bytes(pl) == before_b, '测试后非指针字段已复原')

print('== C. 真 Swizzle 空槽写键值 → 必抓 + 原地清 0 只改 4 字节 ==')
# 找一个当前值为 0 的真 Swizzle 槽（如该建筑 Anims 空槽）
pos_slot = None
for o in sorted(offs):
    if 0x55C <= o < 0x5B0:   # Anims 区间
        sp = bpos + 20 + o
        if struct.unpack_from('<I', pl, sp)[0] == 0:
            pos_slot = sp
            break
if pos_slot is None:
    # 任一当前为 0 的槽
    for o in sorted(offs):
        sp = bpos + 20 + o
        if struct.unpack_from('<I', pl, sp)[0] == 0:
            pos_slot = sp
            break
chk(pos_slot is not None, '找到值为 0 的真 Swizzle 指针槽 @%#x' % (pos_slot or 0))
before_c = bytes(pl)
len_c = len(pl)
struct.pack_into('<I', pl, pos_slot, fake_key)
pr = d.pointer_refs([fake_key])
chk(pr == {fake_key: [pos_slot]}, 'pointer_refs 精确报出该槽位置', pr)
n_clean = d.sweep_key_refs([fake_key])
after_c = bytes(pl)
diffs = [i for i in range(min(len_c, len(after_c))) if after_c[i] != before_c[i]]
chk(d.pointer_refs([fake_key]) == {} and struct.unpack_from('<I', pl, pos_slot)[0] == 0,
    'sweep 后残留为 0 且槽已清 0（清理计数 %d）' % n_clean)
chk(len(pl) == len_c and diffs == [], '除被清 0 的槽外其余字节零改动（diff 字节数 %d，长度变化 %d）'
    % (len(diffs), len(pl) - len_c))

print('== D. 向量表条目残留：识别 + 删条目减计数 ==')
# 找一张真实的键表（>=4 项）
d = SaveDoc(SAMPLE)
tkey = struct.unpack_from('<I', d.plain, d._bld_group()[0][0] + 16)[0]
tables = d._key_tables(tkey)
tb = next((t for t in tables if t['n'] >= 4), None)
chk(tb is not None, '找到测试键向量表（%d 项）' % (tb['n'] if tb else 0))
if tb:
    ent0 = struct.unpack_from('<I', d.plain, tb['first'])[0]
    orig_first = bytes(d.plain[tb['first']:tb['first'] + 8])
    # 把第一个元素临时改成 fake_key（表头 count 不变）
    struct.pack_into('<I', d.plain, tb['first'], fake_key)
    pr_d = d.pointer_refs([fake_key])
    chk(fake_key in pr_d and tb['first'] in pr_d[fake_key], '向量表里的 fake_key 被识别为残留：%s' % pr_d)
    before_d_len = len(d.plain)
    cnt_before = struct.unpack_from('<I', d.plain, tb['count_pos'])[0]
    d.sweep_key_refs([fake_key])
    cnt_after = struct.unpack_from('<I', d.plain, tb['count_pos'])[0]
    chk(d.pointer_refs([fake_key]) == {} and cnt_after == cnt_before - 1 and len(d.plain) == before_d_len - 4,
        '向量表残留被删条目：count %d→%d、长度 −4、无残留' % (cnt_before, cnt_after))

print('== E. drop_companion=True（真删伴随对象）+ 新自动清理 → 存盘重开 ==')
for path in [SAMPLE, r'E:\YURI\ALL01UMD.sav']:
    if not os.path.isfile(path):
        continue
    d = SaveDoc(path)
    hs, _ = d._bld_group()
    done = 0
    for idx in range(min(40, len(hs))):
        pl = d.plain
        # 重新定位 idx 对应的记录（删过前一栋后组偏移已变，这里只测未删前的首次）
        cks = [struct.unpack_from('<I', pl, hs[idx] + 16 + off)[0] for off in (1388, 1392, 1396, 1400)]
        if any(cks):
            ckey = cks[0]
            r = d.remove_building(idx, drop_companion=True, orphan_cell=None)
            lft = r['leftover_refs']
            print('  %s 删 idx %d (%s)：伴随 %s，剩真残留 %s' %
                  (os.path.basename(path), idx, r['type'],
                   len(r['companions_removed']), {('%08X' % k): len(v) for k, v in lft.items()}))
            chk(r['companions_removed'] and not lft, '伴随对象已删且无真引用残留（有则已自动清干净）')
            if not lft:
                tmp_e = os.path.join(tempfile.gettempdir(), 'ra2_slot_test_e.sav')
                try:
                    d.save(tmp_e, backup=False)
                    d_re = SaveDoc(tmp_e)
                    c_left = d_re.raw_key_occurrences([ckey], limit=20)
                    chk(d_re.leftover_refs([r['key'], ckey]) == {},
                        '重开后建筑键与伴随键均无真 Swizzle/向量残留（全文原始字节出现：%s）'
                        % {('%08X' % k): len(v) for k, v in c_left.items()})
                finally:
                    if os.path.exists(tmp_e):
                        os.remove(tmp_e)
            done = 1
            break
    if done:
        break

print('\n==== 自检汇总：PASS %d / FAIL %d ====' % (OK, FAIL))
sys.exit(1 if FAIL else 0)
