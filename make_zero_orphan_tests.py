# -*- coding: utf-8 -*-
"""生成「零孤儿彻底删」游戏内验证测试档到 E://YURI 根目录（含双基线与旧法对照，共 6 档）。"""
import os
import shutil
import struct
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'core'))
from editor_core import SaveDoc  # noqa: E402

SRC = r'E:/YURI/QS_軍事行動：蕩平倭寇_592.SAV'
OUT_DIR = r'E:/YURI'

d0 = SaveDoc(SRC)
pl0 = d0.plain
hs0, _ = d0._bld_group()
anim_keys0 = {k for _, k in d0.anim_records(pl0)}
t2n = {k: nm for nm, k in d0.building_types().items()}

dang_base, nz_base, _ = d0.audit_swizzle_dangling()
base_dang_vals = Counter(v for _p, v in dang_base)
na_base = len(d0.anim_records(pl0))
nb_base = len(d0._bld_group()[0])

pools = {}
for idx, g in enumerate(hs0):
    tkey = struct.unpack_from('<I', pl0, g + 16 + 1316)[0]
    tname = t2n.get(tkey, '?')
    vals = struct.unpack_from('<21I', pl0, g + 0x570)
    comp = [v for v in vals if v in anim_keys0]
    px, py = struct.unpack_from('<II', pl0, g + 16 + 600)
    cx, cy = (px - 128) // 256, (py - 128) // 256
    if not (20 <= cx <= 350 and 20 <= cy <= 450):
        continue
    bkey = struct.unpack_from('<I', pl0, g + 16)[0]
    pools.setdefault(len(comp), []).append((idx, bkey, tname, (cx, cy), comp))

t1_item = next(it for it in pools[1] if it[2] == 'ATESLA')
t2_item = pools[4][0]           # NAREFN 4 伴随
m2_item = pools[2][0]           # CAOUTP 2 伴随
m3_item = pools[3][0]           # GAAIRC 3 伴随
multi_items = [t1_item, m2_item, m3_item, t2_item]

cases = [
    ('ZDEL_T0_BASE.SAV', 'T0 母本原样复制（字节 1 个不改，纯复制）', 'copy', [], False),
    ('ZDEL_T1_1COMP.SAV', 'T1 零孤儿彻底删 1 栋单伴随楼', 'del', [t1_item], True),
    ('ZDEL_T2_4COMP.SAV', 'T2 零孤儿彻底删 1 栋四伴随楼', 'del', [t2_item], True),
    ('ZDEL_T3_MULTI.SAV', 'T3 零孤儿连删多栋混合伴随楼', 'del', multi_items, True),
    ('ZDEL_T4_OLDKEEP.SAV', 'T4 旧法对照（删 T1 同一栋楼，留伴随搬到地图外）', 'del', [t1_item], False),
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
        results.append((fn, title, None, out_path))
        continue
    doc = SaveDoc(SRC)
    done_info = []
    for it in items:
        r = del_by_key(doc, it[1], drop_comp)
        done_info.append((it, r))
    all_del_keys = []
    for it, r in done_info:
        all_del_keys.append(it[1])
        all_del_keys.extend(r.get('companions_removed') or [])
    if all_del_keys:
        lft = doc.leftover_refs(all_del_keys)
        if lft:
            doc.sweep_key_refs(set(all_del_keys))
            assert not doc.leftover_refs(all_del_keys), '仍有真残留: %r' % lft
    assert getattr(doc, '_unsafe_leftover', None) in (None, {})
    doc.save(out_path, backup=False)
    results.append((fn, title, done_info if done_info else None, out_path))

lines = [
    '母本：%s' % SRC,
    '母本建筑数 %d，伴随动画对象（AnimClass）记录数 %d' % (nb_base, na_base),
    '母本 Swizzle 非零槽 %d 个，原生固有特殊悬空槽 %d 个（测试档须与之一致，零新增）' % (nz_base, len(dang_base)),
    '',
]
for idx_t, (fn, title, done_info, out_path) in enumerate(results):
    dr = SaveDoc(out_path)
    dang, nz, _ = dr.audit_swizzle_dangling()
    same_dang = (Counter(v for _p, v in dang) == base_dang_vals)
    nb_now = len(dr._bld_group()[0])
    na_now = len(dr.anim_records(dr.plain))
    lines.append('=== %s（第 %d 个生成）===' % (fn, idx_t + 1))
    lines.append('说明：%s' % title)
    lines.append('建筑数：%d（母本 %d）；AnimClass 记录数：%d（母本 %d）' % (nb_now, nb_base, na_now, na_base))
    lines.append('Swizzle 指针槽审计：非零槽 %d 个，悬空值集合与原生母本完全一致 = %s' % (nz, same_dang))
    assert same_dang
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

txt = ('零孤儿彻底删建筑 —— 进游戏验证说明（2026-12-29）\r\n'
       '==========================================\r\n'
       '【这 6 个档在 E://YURI 根目录（原版「读取游戏」只扫游戏根目录 *.SAV）】\r\n'
       '列表里描述名都一样，请按「修改时间」找最新的这 6 个（或按文件名在文件夹里核对）：\r\n'
       '  ZDEL_T0_BASE.SAV      基线①：母本纯复制，1 字节未改 —— 最先测它\r\n'
       
       '  ZDEL_T1_1COMP.SAV     T1：真删 1 栋光棱塔 ATESLA + 它的 1 个伴随动画\r\n'
       '  ZDEL_T2_4COMP.SAV     T2：真删 1 栋矿场 NAREFN + 它的 4 个伴随动画\r\n'
       '  ZDEL_T3_MULTI.SAV     T3：连删 4 栋（光棱塔/前哨站/空指部/矿场）+ 共 10 个伴随动画\r\n'
       '  ZDEL_T4_OLDKEEP.SAV   T4 对照：删与 T1 同一栋光棱塔，但保留伴随并搬到地图外\r\n\r\n'
       '【测试纪律（很重要）】\r\n'
       '1. 用平时玩 E://YURI 的方式启动游戏（RunAres.bat / Syringe Ares 等）。\r\n'
       '2. ★每测完一个档，必须【完全退出游戏进程，再重新启动游戏】再测下一个！\r\n'
       '3. 建议测试顺序：T0 → T1 → T2 → T3 → T4（T0 能进再往下测；T4 留到最后做对照）。\r\n\r\n'
       '【每个档进游戏看 4 点】\r\n'
       ' ① 能否正常读档进图（不弹 Internal error、不卡死）；\r\n'
       ' ② 对应位置的建筑是否消失、原地有没有残影/幽灵图像（坐标见下方自证报告）；\r\n'
       ' ③ 附近其它建筑/单位/电力是否正常，操作几下、让单位开两炮看看崩不崩；\r\n'
       ' ④ 玩 1 分钟后「保存游戏」存成一个新档，退回主菜单再读取这个新档：\r\n'
       '    检验「游戏自己再写一遍存档后还能不能读」（最严的一关）。\r\n\r\n'
       '【回报格式】\r\n'
       '直接回我类似：T0 进OK / T1 进OK无残影重存OK / T2 弹框… 这样逐条一句即可。\r\n'
       '判读逻辑：\r\n'
       ' · T0 进不去 → 母本或当前启动环境问题，测试作废重来；\r\n'
       ' · T1~T3 有问题但 T4 正常 → 问题特定于「彻底删伴随对象」（T4 同样经工具保存、同样删楼剔表清格，唯一差别是伴随删 vs 留）；\r\n'
       ' · T4 也进不去 → 与伴随无关，可能是删建筑记录或重打包因素，把弹框截图发我；\r\n'
       ' · T1~T3 全部正常 → 「零孤儿彻底删」成立，可以把工具默认删建筑升级为零残留版。\r\n\r\n'
       '========== 逐档磁盘重开离线自证报告 ==========\r\n'
       + '\r\n'.join(lines))

for p_txt in (os.path.join(OUT_DIR, '零孤儿测试说明.txt'),
              os.path.join(HERE, 'docs', '零孤儿删建筑测试说明-20261229.txt')):
    with open(p_txt, 'wb') as f:
        f.write(txt.encode('utf-8-sig'))
print('6 test SAVs + instruction txt generated and verified.')
