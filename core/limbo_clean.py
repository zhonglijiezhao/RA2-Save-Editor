# -*- coding: utf-8 -*-
"""清理存档里的无坐标（limbo）单位 —— 批量删除记录 + 外部引用清零 + 组计数更新。

背景（2026-12-27/28 实战定案；玩家进游戏实测通过的 4 份清理档：
  4D92→4D93、5378→5379、451C→451D、7706→770H）：
  · 无坐标单位 = ``unit_records()`` 里 ``pos_src == 'none'``（+224 格键查不到格对象、
    且 +1392/+1394 格坐标也是 (0,0) 的 limbo 孤儿；AI 漏兵 / 克隆体 Exit 失败 /
    动画 MakeInfantry 落地失败等产物）。引擎主循环每帧仍会遍历它们、照跑 AI，
    堆到几千上万个就把帧率拖垮。
  · 算法与当时验证过的实验脚本 ``_clean_noc.py`` 一致：
      ① 一趟扫出所有被删 key 的 4 字节命中（4 个字节偏移都扫）；
      ② 落在 noc 记录区间 [off, comp+comp_size) 内的随记录一起删；
         区间外**全部写 0**（不动数组长度）；
      ③ 按 UNIT_CLASSES 前缀找组 run、组计数 −被删条数；
      ④ 各记录区间一次拼接删掉、重组 plain，然后清缓存并重扫 records。
  · 实测三份真实档（SAVE4D92 / SAVE5BC2 / SAVE5378）的区间外命中 95%+ 落在
    104/108 字节等定长对象数组（存档流里字段不保证 4 字节对齐）里，是真实引用；
    孤立零散命中仅 3~53 个。本模块只做统计报告，清理行为与历史成功档完全一致。
  · ⚠ 本功能只**清存量**。如果地图漏兵源头没断（GENDEATH MakeInfantry / 复制中心 /
    小队落点不足），之后还可能慢慢再积累 —— 界面提示里会写明。
"""
import bisect
import struct
import time
from collections import Counter


def scan(doc):
    """只读统计存档里的无坐标单位，不修改 ``doc``。

    返回 dict：
      count / total_units / plain_len
      by_type:   [(type, n), ...] 降序
      by_house:  [(house, n), ...] 降序（house 可能是 None）
      class_counts: {'infantry': n, 'vehicle': n}
      team_attached: 记录 +1512（Team 指针）非 0 的条数
    """
    recs = doc.unit_records()
    noc = [r for r in recs if r.get('pos_src') == 'none']
    pl = doc.plain
    team_attached = 0
    u_team = getattr(doc, 'U_TEAM_OFF', 1512)
    for r in noc:
        if r['off'] + u_team + 4 <= len(pl):
            if struct.unpack_from('<I', pl, r['off'] + u_team)[0]:
                team_attached += 1
    return {
        'count': len(noc),
        'total_units': len(recs),
        'plain_len': len(pl),
        'by_type': Counter(r.get('type') or '?' for r in noc).most_common(),
        'by_house': Counter(r.get('house') or '(未知)' for r in noc).most_common(),
        'class_counts': dict(Counter(r.get('class') for r in noc)),
        'team_attached': team_attached,
    }


def _in_span(p, starts, ends):
    i = bisect.bisect_right(starts, p) - 1
    return i if (i >= 0 and p < ends[i]) else -1


def clean(doc):
    """删除存档里**全部**无坐标（``pos_src == 'none'``）单位 → 返回结果 dict。

    只改 ``doc`` 的内存明文（``doc.plain`` 及随之失效的缓存），**不写盘**；
    调用方确认后走原本的「另存副本」流程。任何一步校验不过都会在修改明文**之前**抛
    ``RuntimeError``（不会留下半成品）；唯一例外是小队摘除（零长度原地写）中途失败
    也会抛错并提示重新打开原档。
    """
    t0 = time.time()
    recs = doc.unit_records()
    noc = [r for r in recs if r.get('pos_src') == 'none']
    if not noc:
        return {'removed': 0, 'hits_total': 0, 'hits_inner': 0, 'hits_cleared': 0,
                'cleared_breakdown': {}, 'isolated': [], 'group_counts': {},
                'team_detached': 0, 'warnings': [],
                'plain_before': len(doc.plain), 'plain_after': len(doc.plain),
                'by_type': [], 'by_house': [], 'class_counts': {},
                'total_units_before': len(recs), 'total_units_after': len(recs),
                'elapsed': time.time() - t0}

    pl = doc.plain
    pb = bytes(pl)
    n = len(pb)

    # ---------- 0) 删除前健全性校验（不通过就抛，尚未改任何东西） ----------
    spans = []
    for r in noc:
        off, size, comp, csize = int(r['off']), int(r['size']), int(r['comp']), int(r['comp_size'])
        if not (1000 <= size <= 5000 and 60 <= csize <= 400):
            raise RuntimeError('单位记录尺寸异常（%s key=%#x size=%d comp_size=%d），拒绝清理'
                               % (r.get('type'), r.get('key', 0), size, csize))
        if off < 0 or comp < off + size or comp + csize > n:
            raise RuntimeError('单位记录区间越界（off=%#x comp=%#x csize=%d），拒绝清理'
                               % (off, comp, csize))
        spans.append((off, comp + csize))
    spans.sort()
    for i in range(len(spans) - 1):
        if spans[i][1] > spans[i + 1][0]:
            raise RuntimeError('待删记录区间重叠（%#x..%#x 与 %#x..），拒绝清理'
                               % (spans[i][0], spans[i][1], spans[i + 1][0]))
    starts = [a for a, b in spans]
    ends = [b for a, b in spans]

    # 存活单位 / 建筑区间（只用于报告分类，不参与删/不删判断）
    keep = sorted((r for r in recs if r.get('pos_src') != 'none'), key=lambda r: r['off'])
    keep_starts = [int(r['off']) for r in keep]
    keep_ends = [int(r['comp']) + int(r['comp_size']) for r in keep]
    blds = None
    bld_starts, bld_ends = [], []
    try:
        blds = doc.buildings() or []
        for i, b in enumerate(blds):
            s = int(b['base'])
            e = int(blds[i + 1]['base']) if i + 1 < len(blds) else s + int(getattr(doc, 'BLD_SIZE', 1860))
            bld_starts.append(s)
            bld_ends.append(min(e, s + 4096))
    except Exception:
        bld_starts, bld_ends = [], []
    for s in bld_starts:
        if _in_span(s, starts, ends) >= 0:
            raise RuntimeError('待删记录区间里包含建筑对象（%#x），拒绝清理' % s)
    cell_occ = set()
    try:
        for co in (doc.cell_offsets() or {}).values():
            for po in (doc.CELL_HEAD_OFF, doc.CELL_BRIDGE_OCC_OFF, doc.CELL_JUMPJET_OFF):
                cell_occ.add(int(co) + int(po))
    except Exception:
        cell_occ = set()

    # ---------- 0b) 挂在小队上的无坐标单位：先按源码 TeamClass::Remove 摘除 ----------
    #   （零长度原地写，不改变任何偏移；实测 4D92/5BC2/5378 全为 0，其它档可能有零星）
    u_team = getattr(doc, 'U_TEAM_OFF', 1512)
    team_nz = [r for r in noc
               if r['off'] + u_team + 4 <= n
               and struct.unpack_from('<I', pl, r['off'] + u_team)[0]]
    team_detached = 0
    warnings = []
    for r in team_nz:
        try:
            res = doc.detach_unit_from_team({'off': int(r['off'])})
            team_detached += 1
            warnings.extend(res.get('warnings') or [])
        except Exception as e:
            raise RuntimeError('无坐标单位 key=%#x 仍挂在活动小队上，摘除失败：%s ⇒ 已中止（若之前'
                               '已有其它单位被摘除不影响；请重新打开原档再试）'
                               % (r.get('key', 0), e))
    if team_detached:
        pl = doc.plain
        pb = bytes(pl)
        n = len(pb)

    # ---------- 1) 一趟扫出所有被删 key 的 4 字节命中（4 个字节偏移） ----------
    keys = sorted(set(int(r['key']) for r in noc if int(r.get('key', 0))))
    keyset = set(keys)
    if not keyset:
        raise RuntimeError('无坐标单位没有有效自键，拒绝清理')
    hits = []
    mv_all = memoryview(pb)
    for sh in range(4):
        cnt = (n - sh) // 4
        if cnt <= 0:
            continue
        mv = mv_all[sh:sh + cnt * 4].cast('I')
        hits.extend(i * 4 + sh for i, v in enumerate(mv) if v in keyset)
    del mv_all
    hits.sort()

    # ---------- 2) 区间外命中写 0（与历史成功档同一做法，不改数组长度） ----------
    cleared_breakdown = Counter()
    ext_pos = []
    inner = 0
    for p in hits:
        if _in_span(p, starts, ends) >= 0:
            inner += 1
            continue
        ext_pos.append(p)
        struct.pack_into('<I', pl, p, 0)
        i = _in_span(p, keep_starts, keep_ends)
        if i >= 0:
            cleared_breakdown['存活单位记录内'] += 1
            continue
        if _in_span(p, bld_starts, bld_ends) >= 0:
            cleared_breakdown['建筑记录内'] += 1
            continue
        if p in cell_occ:
            cleared_breakdown['格占用槽'] += 1
            continue
        cleared_breakdown['外部结构/其它'] += 1

    # 孤立点（只做报告）：与相邻命中间距 <= 0x1000 且该间距在全体出现 >= 2 次才算成簇
    isolated = []
    if len(ext_pos) >= 2:
        diffs = [ext_pos[i + 1] - ext_pos[i] for i in range(len(ext_pos) - 1)]
        dcount = Counter(diffs)
        for i, p in enumerate(ext_pos):
            ok = False
            for dd in (diffs[i - 1] if i > 0 else None, diffs[i] if i < len(ext_pos) - 1 else None):
                if dd is not None and 0 < dd <= 0x1000 and dcount[dd] >= 2:
                    ok = True
                    break
            if not ok:
                isolated.append(p)
    else:
        isolated = list(ext_pos)

    # ---------- 3) 组计数（按 UNIT_CLASSES 前缀找 run，计数在首条 -4） ----------
    group_counts = {}
    removed_by_class = Counter(r.get('class') for r in noc)
    for guid, _cguid, cls in doc.UNIT_CLASSES:
        want = removed_by_class.get(cls, 0)
        if not want:
            continue
        pos, i = [], 0
        while True:
            j = pb.find(guid, i)
            if j < 0:
                break
            pos.append(j)
            i = j + 1
        # 按间距切 run（与 unit_records 一致），以"计数==段长"确认是组
        runs, cur = [], []
        for p in pos:
            if cur and p - cur[-1] > 0x8000:
                runs.append(cur)
                cur = []
            cur.append(p)
        if cur:
            runs.append(cur)
        noc_offs = set(int(r['off']) for r in noc if r.get('class') == cls)
        seen_noc = set()
        total_before = None
        for run in runs:
            hit_offs = [o for o in run if o in noc_offs]
            if not hit_offs:
                continue
            if run[0] < 4:
                raise RuntimeError('%s 组首位置异常（%#x），拒绝清理' % (cls, run[0]))
            cnt_pos = run[0] - 4
            old = struct.unpack_from('<I', pl, cnt_pos)[0]
            if old != len(run):
                raise RuntimeError('%s 组计数 %d 与段内记录数 %d 不符（组首 %#x），拒绝清理'
                                   % (cls, old, len(run), run[0]))
            if old < len(hit_offs):
                raise RuntimeError('%s 组计数 %d 小于待删条数 %d，拒绝清理'
                                   % (cls, old, len(hit_offs)))
            struct.pack_into('<I', pl, cnt_pos, old - len(hit_offs))
            total_before = (total_before or 0) + old
            seen_noc.update(hit_offs)
        missing = noc_offs - seen_noc
        if missing:
            raise RuntimeError('%s 有 %d 条待删单位不在任何标准组里（例 %#x），拒绝清理'
                               % (cls, len(missing), next(iter(missing))))
        group_counts[cls] = (total_before, total_before - len(noc_offs))

    # ---------- 4) 一次拼接删除记录区间 ----------
    total_del = sum(b - a for a, b in spans)
    segs, prev = [], 0
    for a, b in spans:
        segs.append(bytes(pl[prev:a]))
        prev = b
    segs.append(bytes(pl[prev:]))
    newpl = bytearray(b''.join(segs))
    if len(newpl) != n - total_del:
        raise RuntimeError('拼接后长度不符（%d != %d）⇒ 内部错误，未写回' % (len(newpl), n - total_del))

    # ---------- 5) 写回内存 + 失效缓存 + 重扫 records（同 remove_unit 的收尾） ----------
    doc.plain = newpl
    try:
        doc._invalidate_if_shifted()
    except Exception as e:
        warnings.append('缓存失效通知未执行（不影响清理结果）：%s' % e)
    try:
        doc.records = doc._scan_records()
    except Exception as e:
        warnings.append('重扫触发/标签记录失败：%s' % e)
    for attr in ('pending_events', 'pending_actions'):
        obj = getattr(doc, attr, None)
        if isinstance(obj, (dict, list, set)):
            obj.clear()

    after_recs = doc.unit_records()
    return {
        'removed': len(noc),
        'by_type': Counter(r.get('type') or '?' for r in noc).most_common(),
        'by_house': Counter(r.get('house') or '(未知)' for r in noc).most_common(),
        'class_counts': dict(removed_by_class),
        'total_units_before': len(recs),
        'total_units_after': len(after_recs),
        'hits_total': len(hits),
        'hits_inner': inner,
        'hits_cleared': len(ext_pos),
        'cleared_breakdown': dict(cleared_breakdown),
        'isolated': isolated,
        'group_counts': group_counts,
        'team_detached': team_detached,
        'warnings': warnings,
        'plain_before': n,
        'plain_after': len(newpl),
        'elapsed': time.time() - t0,
    }
