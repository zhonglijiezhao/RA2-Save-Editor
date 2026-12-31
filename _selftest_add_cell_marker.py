# -*- coding: utf-8 -*-
"""自检：地图选位页「添加单元标记」（SaveDoc.add_cell_marker / celltag_choices）。

覆盖：
  ① celltag_choices 与 celltag_nodes 条数一致，字段可读（触发名/挂接数）
  ② 在空格上添加：CellClass +80 ← CellTag 自键、CellTag +64 +1，cell_markers 立即出现
  ③ 只改 8 字节（原地写、存档长度不变）；dry_run 不改任何字节
  ④ 拒绝：重复添加 / 目标格已被别的 CellTag 占 / 未知 CellTag 键 / 格不存在 / 0 键
  ⑤ 保存重开后标记与计数都在；删除后恢复原样（往返 bytes 不变）
缺样本时 SKIP 不 FAIL。
"""
import io
import os
import shutil
import struct
import sys
import tempfile

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'core'))

import editor_core

OK, FAIL = [], []


def ck(c, msg, extra=''):
    (OK if c else FAIL).append(msg)
    print('  [%s] %s%s' % ('PASS' if c else 'FAIL', msg,
                          ('   ' + str(extra)) if (not c and extra != '') else ''))


def find_sample():
    cands = [r'D:\YURI\SAVE057D.SAV', r'D:\YURI\SAVE0029.SAV', r'D:\YURI\ALL01UMD.sav']
    for pat in (r'D:\233\**\QS_20260716_162331.SAV',):
        import glob
        cands += sorted(glob.glob(pat, recursive=True))
    for p in cands:
        if os.path.exists(p):
            return p
    return None


def free_cell(doc):
    """找一个 +80 == 0 的空格（避开地图边缘几格）。"""
    for (x, y), off in doc.cell_offsets().items():
        if 0 <= x < 2048 and 0 <= y < 2048 and x > 5 and y > 5:
            if struct.unpack_from('<I', doc.plain, off + 80)[0] == 0:
                return (x, y)
    return None


def main():
    src = os.environ.get('ADD_MARK_SAV') or find_sample()
    if not src:
        print('SKIP：找不到样本存档')
        return 0
    tmpd = tempfile.mkdtemp(prefix='sel_addmark_')
    tmp = os.path.join(tmpd, 'sample.SAV')
    shutil.copy2(src, tmp)
    try:
        d = editor_core.SaveDoc(tmp, write_cache=False)
        raw0 = bytes(d.plain)
        n0 = len(raw0)
        print('样本 %s  %d 字节' % (os.path.basename(src), n0))

        print('① celltag_choices')
        ch = d.celltag_choices()
        nds = d.celltag_nodes() or []
        ck(len(ch) == len(nds) and len(ch) > 0, 'celltag_choices 条数 == celltag_nodes', (len(ch), len(nds)))
        ck(all(c.get('cell_key') and c.get('tag_key') for c in ch), '每条都有 cell_key/tag_key')
        named = [c for c in ch if c.get('trigger')]
        ck(len(named) >= 1, '至少一条 CellTag 能解析出所属触发', len(named))
        print('    首个：', {k: ch[0][k] for k in ('trigger', 'trigger_name', 'count', 'cell_key')})

        print('② 添加单元标记')
        tgt = free_cell(d)
        ck(tgt is not None, '找到空格 CellClass', tgt)
        c = ch[0]
        m_before = len(d.cell_markers())
        info = d.add_cell_marker(tgt[0], tgt[1], c['cell_key'])
        ck(info['count_before'] == c['count'], 'count_before == 原挂接数', (info['count_before'], c['count']))
        ck(info['count_after'] == c['count'] + 1, 'count_after == 原 + 1')
        off = d.cell_offsets()[tgt]
        ck(struct.unpack_from('<I', d.plain, off + 80)[0] == c['cell_key'], '+80 已写 CellTag 自键')
        ck(struct.unpack_from('<I', d.plain, info['count_pos'])[0] == c['count'] + 1, '+64 已 +1')
        at = d.cell_markers_at(tgt[0], tgt[1])
        ck(len(at) == 1 and at[0]['cell_key'] == c['cell_key'], 'cell_markers_at 立刻看到新标记', at)
        ck(at and at[0]['count'] == info['count_after'], 'marker.count 已是新值', at)
        ck(at and at[0]['trigger'] == c['trigger'], 'marker.trigger 对上', at)
        ck(len(d.cell_markers()) == m_before + 1, 'cell_markers 总数 +1')
        # 只改 8 字节
        diff = [i for i in range(n0) if d.plain[i] != raw0[i]]
        ck(len(d.plain) == n0, '存档长度不变')
        ck(diff and all(i in (off + 80, off + 81, off + 82, off + 83,
                              info['count_pos'], info['count_pos'] + 1,
                              info['count_pos'] + 2, info['count_pos'] + 3) for i in diff),
           '只改了 +80 与 +64 两处 4 字节', diff[:8])
        # 其它缓存跟随
        d.celltag_choices()
        c2 = next(q for q in d.celltag_choices() if q['cell_key'] == c['cell_key'])
        ck(c2['count'] == info['count_after'], 'celltag_choices 里的 count 同步刷新', c2['count'])
        # 复核 celltag_nodes 缓存也刷新了
        n2 = next(n for n in d.celltag_nodes() if int(n['x']) == c['cell_key'])
        ck(int(n2['count']) == info['count_after'], 'celltag_nodes 缓存 count 刷新', n2['count'])

        print('③ dry_run 不改字节')
        tgt2 = free_cell(d)
        snap = bytes(d.plain)
        inf2 = d.add_cell_marker(tgt2[0], tgt2[1], c['cell_key'], dry_run=True)
        ck(inf2['count_after'] == info['count_after'] + 1, 'dry_run 预告计数 +1')
        ck(bytes(d.plain) == snap, 'dry_run 没改任何字节')
        ck(not d.cell_markers_at(tgt2[0], tgt2[1]), 'dry_run 没写进 cell_markers')

        print('④ 拒绝路径')
        ok, why = d.check_cell_marker_add(tgt[0], tgt[1], c['cell_key'])
        ck(not ok and '已经有' in why, '重复添加被拒', why)
        try:
            d.add_cell_marker(tgt[0], tgt[1], c['cell_key'])
            ck(False, '重复添加应抛 ValueError')
        except ValueError:
            ck(True, '重复添加应抛 ValueError')
        other = next((q for q in ch if q['cell_key'] != c['cell_key']), None)
        if other:
            ok2, why2 = d.check_cell_marker_add(tgt[0], tgt[1], other['cell_key'])
            ck(not ok2 and '另一条' in why2, '已挂别的 CellTag 的格被拒', why2)
        ok3, why3 = d.check_cell_marker_add(tgt2[0], tgt2[1], 0x12345678)
        ck(not ok3 and '不是本档' in why3, '未知 CellTag 键被拒', why3)
        ok4, why4 = d.check_cell_marker_add(99999, 99999, c['cell_key'])
        ck(not ok4, '越界坐标被拒', why4)
        ok5, why5 = d.check_cell_marker_add(tgt2[0], tgt2[1], 0)
        ck(not ok5, 'CellTag 键 0 被拒', why5)

        print('⑤ 保存重开 + 删除往返')
        out = os.path.join(tmpd, 'out.SAV')
        d.save(out, backup=False)
        d2 = editor_core.SaveDoc(out, write_cache=False)
        at2 = d2.cell_markers_at(tgt[0], tgt[1])
        ck(len(at2) == 1 and at2[0]['cell_key'] == c['cell_key'], '写盘重开后新标记还在', at2)
        ck(at2 and at2[0]['count'] == info['count_after'], '写盘重开后挂接数是新值', at2)
        m2 = d2.clear_cell_marker(at2[0])
        ck(m2['count_after'] == c['count'], '删除后挂接数回到原值', m2)
        ck(not d2.cell_markers_at(tgt[0], tgt[1]), '删除后该格无标记')
        ck(len(d2.cell_markers()) == m_before, '删除后 cell_markers 总数恢复', len(d2.cell_markers()))
        # 往返回原字节
        raw_back = bytes(d2.plain)
        ck(raw_back == raw0, '添加再删除后与原存档逐字节一致', len(raw_back))
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)

    print('RESULT: PASS=%d FAIL=%d' % (len(OK), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
