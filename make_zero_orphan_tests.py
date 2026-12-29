# -*- coding: utf-8 -*-
"""生成「零孤儿彻底删」游戏内验证测试档（基档 = E://YURI//SAVE0029.SAV，干净 0 悬空）。

覆盖输出到 E://YURI 根目录的 5 个 ZDEL_*.SAV（同名覆盖上一轮坏基档产物）。
基线判据卡死：母本与每个测试档的全档 Swizzle 审计「悬空槽数」必须 == 0。
"""
import os
import shutil
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'core'))
from editor_core import SaveDoc  # noqa: E402

SRC = r'E:/YURI/SAVE0029.SAV'
OUT_DIR = r'E:/YURI'


def binfo_at(doc):
    pl = doc.plain
    hs, _ = doc._bld_group()
    anim_keys = {k for _g, k in doc.anim_records(pl)}
    t2n = {k: nm for nm, k in doc.building_types().items()}
    out = []
    for idx, g in enumerate(hs):
        tkey = struct.unpack_from('<I', pl, g + 16 + 1316)[0]
        tname = t2n.get(tkey, '?')
        vals = struct.unpack_from('<21I', pl, g + 0x570) if g + 0x570 + 84 <= len(pl) else ()
        comp = [v for v in vals if v in anim_keys]
        px, py = struct.unpack_from('<II', pl, g + 16 + 600)
        cx, cy = (px - 128) // 256, (py - 128) // 256
        bkey = struct.unpack_from('<I', pl, g + 16)[0]
        out.append((idx, bkey, tname, (cx, cy), comp))
    return out


d0 = SaveDoc(SRC)
dang0, nz0, _ = d0.audit_swizzle_dangling()
assert len(dang0) == 0, '新基档本身有悬空槽，不能当基档！%r' % dang0[:5]
nb_base = len(d0._bld_group()[0])
na_base = len(d0.anim_records(d0.plain))
b0 = binfo_at(d0)
by_type = {x[2]: x for x in b0}

t1_item = by_type['GAPILE']        # 兵营 1 伴随 @ (85,73)
t2_item = by_type['GAREFN']        # 矿场 4 伴随 @ (75,81)
m_gaw = by_type['GAWEAP']          # 重工 2 伴随
multi_items = [t1_item, m_gaw, t2_item]   # 连删 3 栋：兵营(1) + 重工(2) + 矿场(4) = 共 7 个伴随

cases = [
    ('ZDEL_T0_BASE.SAV', 'T0 基线对照（SAVE0029 原样复制，1 字节未改）', 'copy', [], False),
    ('ZDEL_T1_1COMP.SAV', 'T1 零孤儿：真删 1 栋兵营 + 1 个伴随动画', 'del', [t1_item], True),
    ('ZDEL_T2_4COMP.SAV', 'T2 零孤儿：真删 1 栋矿场 + 4 个伴随动画', 'del', [t2_item], True),
    ('ZDEL_T3_MULTI.SAV', 'T3 零孤儿：连删兵营/重工/矿场 3 栋 + 7 个伴随动画', 'del', multi_items, True),
    ('ZDEL_T4_OLDKEEP.SAV', 'T4 旧法对照：删 T1 同一栋兵营，但留伴随搬到地图外', 'del', [t1_item], False),
]


def del_by_key(doc, bkey, drop_comp):
    hs_c, _ = doc._bld_group()
    ci = next(i for i, g in enumerate(hs_c)
              if struct.unpack_from('<I', doc.plain, g + 16)[0] == bkey)
    return doc.remove_building(ci, drop_companion=drop_comp, orphan_cell=None if drop_comp else 'auto')


results = []
for fn, title, mode, items, drop_comp in cases:
    out_path = os.path.join(OUT_DIR, fn)
    if mode == 'copy':
        shutil.copy2(SRC, out_path)
        os.utime(out_path, None)
        results.append((fn, title, None, out_path))
        continue
    doc = SaveDoc(SRC)          # 每次从磁盘重新加载干净基档，互不污染
    done_info = []
    for it in items:
        r = del_by_key(doc, it[1], drop_comp)
        done_info.append((it, r))
    all_del_keys = []
    for it, r in done_info:
        all_del_keys.append(it[1])
        all_del_keys.extend(r.get('companions_removed') or [])
    lft = doc.leftover_refs(all_del_keys)
    if lft:
        doc.sweep_key_refs(set(all_del_keys))
        lft = doc.leftover_refs(all_del_keys)
    assert not lft, '%s 有真指针残留未清掉: %r' % (fn, lft)
    assert getattr(doc, '_unsafe_leftover', None) in (None, {})
    # 写盘前内存审计：悬空必须 == 0
    dang_pre, nz_pre, _ = doc.audit_swizzle_dangling()
    assert len(dang_pre) == 0, '%s 写盘前内存有悬空槽: %r' % (fn, dang_pre[:5])
    doc.save(out_path, backup=False)
    results.append((fn, title, done_info, out_path))

lines = [
    '基档：%s（你确认能正常玩的档）' % SRC,
    '基档建筑数 %d，伴随动画对象（AnimClass）记录数 %d' % (nb_base, na_base),
    '基档 Swizzle 审计：非零指针槽 %d 个，悬空引用 = 0（完全干净）' % nz0,
    '',
]
for idx_t, (fn, title, done_info, out_path) in enumerate(results):
    dr = SaveDoc(out_path)
    dang, nz, _ = dr.audit_swizzle_dangling()
    nb_now = len(dr._bld_group()[0])
    na_now = len(dr.anim_records(dr.plain))
    assert len(dang) == 0, '%s 磁盘重开后有悬空槽: %r' % (fn, dang[:5])
    lines.append('=== %s（同名覆盖旧的坏档）===' % fn)
    lines.append('说明：%s' % title)
    lines.append('建筑数：%d（基档 %d）；AnimClass 记录数：%d（基档 %d）' % (nb_now, nb_base, na_now, na_base))
    lines.append('Swizzle 指针槽审计：非零槽 %d 个，悬空引用 = %d（必须为 0）' % (nz, len(dang)))
    if done_info:
        for it, r in done_info:
            keys_to_check = [it[1]] + (r.get('companions_removed') or [])
            raw_occ = dr.raw_key_occurrences(keys_to_check, limit=20)
            lines.append('  删除目标：%s @ 格 (%d,%d)，原伴随 %d 个，实删伴随 %d 个，搬走孤儿 %d 个' % (
                r['type'], r['cell'][0], r['cell'][1], len(it[4]),
                len(r.get('companions_removed') or []), len(r.get('companions_moved') or [])))
            lines.append('    被删建筑键+伴随键全文剩余出现次数：%s' % ('0 次（彻底干净）' if not raw_occ else repr(raw_occ)))
            assert not raw_occ
    lines.append('')

txt = ('零孤儿彻底删建筑 —— 第 2 轮进游戏验证说明（基档 SAVE0029.SAV，2026-12-29 深夜）\r\n'
       '==========================================\r\n'
       '【上一轮全弹框的原因】\r\n'
       '上一轮基档（QS_蕩平倭寇_592）本身就是个读档弹框的档：纯复制、1 字节未改的 T0 也弹框；\r\n'
       'except.txt 显示崩溃在 0x6CF3DD（除法除零指令 idiv），即 Swizzle 指针归位对账失败。\r\n'
       '审计复查发现旧基档未修改前就有 4 处悬空引用，是选基档失误，与删建筑新代码无关。\r\n'
       '现已全部删除/同名覆盖，改用你提供的 SAVE0029.SAV（审计确认 0 悬空，能正常玩的档）。\r\n\r\n'
       '【这 5 个新档在 E://YURI 根目录（同名覆盖了旧的 5 个）】\r\n'
       '游戏列表里描述名可能一样，请按「修改时间」找最新的 5 个（修改时间 22:4x 之后），\r\n'
       '也可以进图后按下面坐标看少了哪栋楼确认：\r\n'
       '  ZDEL_T0_BASE.SAV      T0 基线：SAVE0029 纯复制，1 字节未改 —— 先测它，必须能进！\r\n'
       '  ZDEL_T1_1COMP.SAV     T1：真删 GAPILE 兵营 @ (85,73) + 它的 1 个伴随\r\n'
       '  ZDEL_T2_4COMP.SAV     T2：真删 GAREFN 矿场 @ (75,81) + 它的 4 个伴随\r\n'
       '  ZDEL_T3_MULTI.SAV     T3：连删兵营(85,73) + 重工(61,94) + 矿场(75,81) + 共 7 个伴随\r\n'
       '  ZDEL_T4_OLDKEEP.SAV   T4 对照：删 T1 同一栋兵营(85,73)，但保留伴随搬到地图外\r\n\r\n'
       '【测试纪律】\r\n'
       '1. 用平时玩这份 SAVE0029 的方式启动游戏（如果平时用平台/RunAres 能玩，就用同一个启动方式）。\r\n'
       '2. ★每测完一个档，必须【完全退出游戏进程，再重新启动游戏】再测下一个！\r\n'
       '3. 顺序：T0 → T1 → T2 → T3 → T4（T0 这次肯定能进；万一 T0 还弹，立刻停下告诉我）。\r\n\r\n'
       '【每个档进游戏看 4 点】\r\n'
       ' ① 能否正常读档进图（不弹 Internal error）；\r\n'
       ' ② 被删建筑是否消失、原地有没有残影（按上面坐标看）；\r\n'
       ' ③ 剩下没删的建筑、单位、电力是否正常，打几下/操作几下看崩不崩；\r\n'
       ' ④ 玩 1 分钟后「保存游戏」存成一个新档，退回主菜单重新读取这个新档（检验游戏重存后还能读）。\r\n\r\n'
       '【回报格式】\r\n'
       '直接回我类似：T0 进OK / T1 进OK无残影重存OK / T2 弹框(附新 except.txt) … 逐条一句即可。\r\n'
       '（再弹框的话，麻烦把弹框后最新的 E://YURI//except.txt 直接发我，好确认是不是同一个 EIP。）\r\n\r\n'
       '========== 逐档磁盘重开离线自证报告 ==========\r\n'
       + '\r\n'.join(lines))

for p_txt in (os.path.join(OUT_DIR, '零孤儿测试说明.txt'),
              os.path.join(HERE, 'docs', '零孤儿删建筑测试说明-20261229.txt')):
    with open(p_txt, 'wb') as f:
        f.write(txt.encode('utf-8-sig'))
print('OK: 5 fresh ZDEL test saves from SAVE0029 generated; baseline and all cases have dangling == 0.')
