# -*- coding: utf-8 -*-
"""任务/存档体检 —— 查「读档必弹框 (0x6CF3DD 除零)」的那几类伤。

用法：
    python check_mission_health.py <存档.sav> [--game E:/YURI]

来历（2026-12-02 实测，SAVE42E4 那单）：
  同环境对比三份档，唯一随游玩进度单调变坏的指标是
  **「单位自键不在存档登记表里」**的条数：
      开局        ALL01UMD.sav   1738 单位 / 缺 0 / 缺 0
      开局 +3 秒  SAVE0124.SAV   1739 单位 / 缺 1（那 1 个是无坐标的 limbo E1）
      中期必炸    SAVE42E4.SAV    473 单位 / 缺 6 / 缺 79
  读档时引擎按这些登记表归并指针，表里没有的键 = 野键 ⇒ Swizzle 的 idiv 断言。

只读，不改档。
"""
import sys
import os
import io
import struct
import argparse
from collections import Counter

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core.editor_core import SaveDoc


def key_tables(doc):
    """存档里的 `[u32 n][key×n]` 登记表 → [(first, n, set)]。"""
    pl = doc.plain
    recs = doc.unit_records()
    seen = {}
    for r in recs[:80]:
        for t in doc._key_tables(r['key']):
            if t['n'] >= 50:
                seen[(t['first'], t['n'])] = t
    out = []
    for (first, n), t in sorted(seen.items(), key=lambda kv: kv[1]['n']):
        s = set(struct.unpack_from('<I', pl, first + 4 * i)[0] for i in range(n))
        out.append((first, n, s))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('sav')
    ap.add_argument('--game', default='E:/YURI', help='游戏目录（用于查型号是否在 rules 里）')
    a = ap.parse_args()

    doc = SaveDoc(a.sav, write_cache=False)
    pl = doc.plain
    recs = doc.unit_records()
    print('存档: %s' % a.sav)
    print('  明文 %d B   单位 %d   建筑 %d   事件 %d   行为 %d'
          % (len(pl), len(recs), len(doc.buildings()), len(doc.events()), len(doc.actions())))
    print()

    bad = 0

    # ① 单位自键是否都在登记表里（★核心指标）
    tabs = key_tables(doc)
    print('① 登记表（%d 张：%s）' % (len(tabs), [t[1] for t in tabs]))
    for first, n, s in tabs:
        miss = [r for r in recs if r['key'] not in s]
        flag = 'OK' if not miss else '★ %d 个未登记' % len(miss)
        print('   表 n=%-6d %s  %s' % (n, flag,
                                     [(r['type'], r['x'], r['y']) for r in miss[:5]]))
        if miss:
            bad += 1
    if not tabs:
        print('   （本档没认出登记表 —— 结构可能不同，本项跳过）')
    print()

    # ② 无坐标 / 格键 0（limbo：生成了没落地）
    limbo = [r for r in recs if r['x'] is None or r['cell'] == 0]
    print('② 无坐标 / 格键为 0 的单位（limbo）：%d 个' % len(limbo))
    for r in limbo[:8]:
        print('     %-8s key=0x%08X cell=0x%08X' % (r['type'], r['key'], r['cell']))
    if limbo:
        bad += 1
    print()

    # ③ 坐标全 0x80（格 0,0 幽灵）：已知的 107/61 落点报废
    dead = [r for r in recs
            if struct.unpack_from('<I', pl, r['off'] + 176)[0] == 0x80
            and struct.unpack_from('<I', pl, r['off'] + 180)[0] == 0x80]
    print('③ 主坐标全 0x80 的单位：%d 个' % len(dead))
    for r in dead[:8]:
        print('     %-8s key=0x%08X 格(%s,%s)' % (r['type'], r['key'], r['x'], r['y']))
    if dead:
        bad += 1
    print()

    # ④ 叠格：同一格 >4 个单位
    stack = Counter((r['x'], r['y']) for r in recs if r['x'] is not None)
    hot = [(xy, c) for xy, c in stack.most_common(6) if c > 4]
    print('④ 叠格（同格 >4 个）：%d 处' % len(hot))
    for xy, c in hot:
        print('     格%s 上站了 %d 个单位' % (xy, c))
    print()

    # ⑤ 路径点型行为引用是否有效
    wps = doc.waypoints_save()
    acts, _evs = doc._split_tables()
    badwp = []
    for o in acts:
        if o['type'] not in doc.WAYPOINT_ACTIONS:
            continue
        w = struct.unpack_from('<I', pl, o['obj'] + 0x58)[0]
        if w and w not in wps:
            badwp.append((o['type'], w))
    tot = sum(1 for o in acts if o['type'] in doc.WAYPOINT_ACTIONS)
    print('⑤ 路径点型行为 %d 条，引用无效 %d 条 %s' % (tot, len(badwp), badwp[:5]))
    if badwp:
        bad += 1
    print()

    # ⑥ 型号是否都在本机 rules 里
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'core'))
        import game_tables as gt
        tb = gt.lists_for_dir(a.game)
        loc = set()
        for k in ('infantrytypes', 'vehicletypes', 'aircrafttypes', 'buildingtypes'):
            for _i, nm in (tb.get(k) or {}).items():
                loc.add(str(nm).upper())
        used = set(r['type'] for r in recs) | set(b['type'] for b in doc.buildings())
        miss = sorted(t for t in used if t.upper() not in loc and not t.startswith('?'))
        print('⑥ 存档用到的型号 %d 个，本机 rules 里没有的 %d 个 %s'
              % (len(used), len(miss), miss))
        if miss:
            bad += 1
    except Exception as e:
        print('⑥ 型号对比跳过（%s）' % e)
    print()

    print('结论：%s' % ('★ 有 %d 项异常，这份档读档很可能弹框' % bad if bad else '各项干净'))


if __name__ == '__main__':
    main()
