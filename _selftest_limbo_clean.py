# -*- coding: utf-8 -*-
"""无坐标(limbo)单位清理核心自检（2027-01-02）

在真实含大量无坐标单位的存档上验证 core/limbo_clean.py：
  1. scan() 只读、不修改明文，数量/兵种/阵营与 unit_records() 口径一致；
  2. clean() 后：无坐标单位归零、保留的有坐标单位 key 集合不变、建筑数/事件数/动作数/
     触发记录数不变、组计数减少量正确；
  3. 被删 key 在清理后的整个明文里 4 个字节偏移都扫不到任何残留命中；
  4. 落盘副本重读一致；原档 MD5 始终不变；
  5. 没有无坐标单位的档：scan=0、clean 不改明文。
缺样本时 SKIP（不 FAIL）。运行：D:\\py\\python.exe _selftest_limbo_clean.py
"""
import hashlib
import os
import struct
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

from core.editor_core import SaveDoc
from core import limbo_clean


def _md5(path):
    h = hashlib.md5()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _all_hits(pl, keyset):
    pb = bytes(pl)
    n = len(pb)
    hits = []
    mv_all = memoryview(pb)
    for sh in range(4):
        cnt = (n - sh) // 4
        if cnt <= 0:
            continue
        mv = mv_all[sh:sh + cnt * 4].cast('I')
        hits.extend(i * 4 + sh for i, v in enumerate(mv) if v in keyset)
    return hits


def _snapshot(d):
    """统计清理前各维度基数。"""
    recs = d.unit_records()
    noc = [r for r in recs if r.get('pos_src') == 'none']
    keep = [r for r in recs if r.get('pos_src') != 'none']
    snap = {
        'recs': recs, 'noc': noc, 'keep': keep,
        'blds': len(d.buildings()),
        'events': len(d.events()),
        'actions': len(d.actions()),
        'records': len(d.records) if hasattr(d, 'records') and d.records is not None else None,
        'plain_len': len(d.plain),
    }
    try:
        snap['triggers'] = len(d.trigger_tag_pairs()) if hasattr(d, 'trigger_tag_pairs') else None
    except Exception:
        snap['triggers'] = None
    return snap


def test_one(path, expect_clean=False):
    name = os.path.basename(path)
    m0 = _md5(path)
    d = SaveDoc(path, write_cache=False)
    snap = _snapshot(d)
    noc = snap['noc']
    keep_keys = sorted(int(r['key']) for r in snap['keep'])
    plain_before = bytes(d.plain)
    print('  %s: plain=%d units=%d noc=%d keep=%d blds=%d ev=%d ac=%d recs=%s'
          % (name, snap['plain_len'], len(snap['recs']), len(noc), len(snap['keep']),
             snap['blds'], snap['events'], snap['actions'], snap['records']))

    # 1) scan 只读
    info = limbo_clean.scan(d)
    assert info['count'] == len(noc), (info['count'], len(noc))
    assert info['total_units'] == len(snap['recs'])
    if info['by_type']:
        assert info['by_type'][0][1] == max(n for _t, n in info['by_type']), 'by_type 未按数量降序'
    assert sum(n for _t, n in info['by_type']) == len(noc)
    assert bytes(d.plain) == plain_before, 'scan() 不应修改明文'

    if not noc:
        # 5) 干净档：clean 不修改明文
        assert expect_clean
        r = limbo_clean.clean(d)
        assert r['removed'] == 0 and r['hits_total'] == 0, r
        assert bytes(d.plain) == plain_before, '干净档 clean() 不应修改明文'
        print('  %s: 干净档 OK（scan=0，clean 不改明文）' % name)
        return

    # 2) clean
    res = limbo_clean.clean(d)
    assert res['removed'] == len(noc), (res['removed'], len(noc))
    assert res['total_units_before'] == len(snap['recs'])
    assert res['total_units_after'] == len(snap['keep']), (res['total_units_after'], len(snap['keep']))
    assert res['hits_inner'] + res['hits_cleared'] == res['hits_total'], res
    assert res['plain_after'] == res['plain_before'] - (res['plain_before'] - len(d.plain)), res
    assert res['plain_after'] == len(d.plain)
    print('  %s: clean removed=%d inner_hits=%d cleared=%d breakdown=%s'
          % (name, res['removed'], res['hits_inner'], res['hits_cleared'], res['cleared_breakdown']))
    print('  %s: group_counts=%s team_detached=%d isolated=%d elapsed=%.1fs'
          % (name, res['group_counts'], res['team_detached'], len(res['isolated']), res['elapsed']))

    # 重读内存
    recs2 = d.unit_records()
    noc2 = [r for r in recs2 if r.get('pos_src') == 'none']
    assert len(noc2) == 0, '清理后仍有 %d 个无坐标单位' % len(noc2)
    keep_keys2 = sorted(int(r['key']) for r in recs2)
    assert keep_keys2 == keep_keys, '保留的有坐标单位集合变了（%d vs %d）' % (len(keep_keys2), len(keep_keys))
    assert len(d.buildings()) == snap['blds'], '建筑数变了'
    assert len(d.events()) == snap['events'], '事件数变了'
    assert len(d.actions()) == snap['actions'], '动作数变了'
    if snap['records'] is not None:
        assert len(d.records) == snap['records'], '触发/标签记录数变了（%d -> %d）' % (snap['records'], len(d.records))
    if snap['triggers'] is not None:
        assert len(d.trigger_tag_pairs()) == snap['triggers'], '触发-标签配对数变了'
    # 组计数减少量
    for cls, (before, after) in res['group_counts'].items():
        n_removed = (res['class_counts'] or {}).get(cls, 0)
        assert after == before - n_removed, (cls, before, after, n_removed)

    # 3) 被删 key 零残留
    keyset = set(int(r['key']) for r in noc)
    left = _all_hits(d.plain, keyset)
    assert not left, '被删 key 在清理后仍有 %d 处 4 字节命中（例 %s）' % (len(left), ['%#x' % p for p in left[:5]])

    # 二次 clean 是空操作
    pl_mid = bytes(d.plain)
    r2 = limbo_clean.clean(d)
    assert r2['removed'] == 0 and bytes(d.plain) == pl_mid, '二次 clean 应为空操作'

    # 4) 落盘副本重读一致
    out = os.path.join(tempfile.gettempdir(), 'limbo_clean_selftest_%s.SAV' % name.replace('.SAV', ''))
    if os.path.exists(out):
        os.remove(out)
    try:
        res_save = d.save(out, backup=False)
        assert os.path.isfile(out), '保存失败'
        d2 = SaveDoc(out, write_cache=False)
        recs3 = d2.unit_records()
        assert not [r for r in recs3 if r.get('pos_src') == 'none'], '重读副本仍有 noc'
        assert sorted(int(r['key']) for r in recs3) == keep_keys, '重读副本单位集合不符'
        assert len(d2.buildings()) == snap['blds']
        assert len(d2.events()) == snap['events']
        assert len(d2.actions()) == snap['actions']
        assert not _all_hits(d2.plain, keyset), '重读副本里被删 key 仍有残留'
        del res_save
    finally:
        if os.path.exists(out):
            os.remove(out)

    assert _md5(path) == m0, '原档 MD5 变了'
    print('  %s: PASS（删 %d 个无坐标单位，副本重读一致，原档未动）' % (name, res['removed']))


def main():
    # 含大量无坐标单位的真实样本（管理/下载目录里当时留下的）
    big = [p for p in (
        r'C:/Users/zhao5/Downloads/SAVE5BC2.SAV',
        r'C:/Users/zhao5/Downloads/SAVE4D92.SAV',
        r'C:/Users/zhao5/Downloads/SAVE5378.SAV',
    ) if os.path.isfile(p)]
    if not big:
        # 动态找：Downloads / E:/YURI 里含 noc 的档
        cands = []
        for d in (r'C:/Users/zhao5/Downloads', 'E:/YURI', 'D:/YURI'):
            if os.path.isdir(d):
                cands.extend(os.path.join(d, f) for f in sorted(os.listdir(d))
                             if f.upper().endswith('.SAV') and f.upper().startswith('SAVE'))
        for p in cands[:12]:
            try:
                dd = SaveDoc(p, write_cache=False)
                if any(r.get('pos_src') == 'none' for r in dd.unit_records()):
                    big.append(p)
                    break
            except Exception:
                continue
    if not big:
        print('SKIP 没有找到含无坐标单位的存档样本')
        return 0

    print('含无坐标单位的样本：', [os.path.basename(p) for p in big])
    ok_any = False
    for p in big:
        if os.path.basename(p) == 'SAVE5378.SAV':
            # 2 万条大档：顺带验证但耗时 ~30s，可跑
            pass
        test_one(p)
        ok_any = True

    # 干净档（没有无坐标单位）
    for p in (r'C:/Users/zhao5/Downloads/SAVE628D.SAV', 'E:/YURI/SAVE697D.SAV',
              r'C:/Users/zhao5/Downloads/SAVE697D.SAV', 'E:/YURI/SAVE4823.SAV'):
        if os.path.isfile(p):
            dd = SaveDoc(p, write_cache=False)
            if not any(r.get('pos_src') == 'none' for r in dd.unit_records()):
                test_one(p, expect_clean=True)
                break

    assert ok_any
    print('PASS limbo_clean 核心自检全部通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
