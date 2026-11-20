# -*- coding: utf-8 -*-
"""记录解析黄金回归（2026-11-20）。

背景：`_scan_records()` 里 GENID 那条正则原来占整个读档 46%（37.5MB 明文 0.65s），
改成位图+find 后 0.033s。这类改动的风险是"快是快了，但少了/多了记录"，
所以留一道门禁：把每个样本的记录解析结果压成摘要，和基线比。

用法
----
    py _golden_records.py            跑全部样本，和 _golden_records_base.json 比
    py _golden_records.py --update   重写基线（只在**确认行为该变**时才用）
    py _golden_records.py --legacy --update
                                     用**权威正则**（GENID_RE.finditer）生成基线，
                                     再不带 --legacy 跑一次，即可证明快解与正则等价

判定：样本的 plain_len / GENID 命中数 / 记录条数 / 记录摘要 任一不同 ⇒ FAIL。
注意本脚本刻意不叫 `_selftest_*`：`_selftest_all.py` 会自动发现并跑它，
而它要 60~90 秒，不该进那个门禁。
"""
import io, os, sys, json, glob, hashlib, time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, 'core'))
import editor_core as ec

BASE = os.path.join(HERE, '_golden_records_base.json')
LEGACY = '--legacy' in sys.argv
if LEGACY:
    # 强制走权威正则，用来生成/校验"旧行为"基线
    ec._genid_offsets = lambda pl: None


def corpus():
    files = []
    for pat in ('_exp/*.SAV', '_exp/*.sav', '_备份存档/*.SAV', '_备份存档/*.sav',
                '_备份存档/*.bak*', '_tmp_country/*.SAV', '_tmp_localvar/*.SAV'):
        files += glob.glob(os.path.join(HERE, pat))
    files.append(r'E:/YURI/ALL01UMD.sav')
    seen, out = set(), []
    for f in files:
        k = os.path.basename(f)
        if k in seen or not os.path.isfile(f):
            continue
        seen.add(k); out.append(f)
    return out


def digest_of(d):
    """一条样本的摘要：明文长度 + GENID 命中 + 记录三元组（id/名字/偏移/分类）
    + 金钱定位结果（所属方经济块 / 主镜像偏移 / 自定义所属方）。

    ★金钱那三项是 2026-11-20 加的：v3 兜底从"逐字节走"改成"find 跳候选"之后，
    最容易出的事故就是**少算一个所属方或多算一个偏移**，必须纳入同一道门禁。
    """
    pl = d.plain
    goffs = ec._genid_offsets(pl)
    if goffs is None:                       # 快解不可用 ⇒ 用权威正则，摘要照样可比
        goffs = [m.start() for m in d.GENID_RE.finditer(pl)]
    recs = [[r.sid, r.name, r.off, r.kind] for r in d.records]
    try:
        econ = {k: list(v) for k, v in (d.find_house_econ() or {}).items()}
    except Exception as e:
        econ = {'__err__': '%s: %s' % (type(e).__name__, e)}
    try:
        mo = d.find_money_offsets()
        money = [mo[0], mo[1]] if mo else None
    except Exception as e:
        money = '__err__: %s: %s' % (type(e).__name__, e)
    try:
        ch = d.find_custom_houses() or []
        custom = [[c.get('name'), c.get('block'), c.get('name_off'),
                   c.get('mask'), c.get('money'), c.get('live')] for c in ch]
    except Exception as e:
        custom = '__err__: %s: %s' % (type(e).__name__, e)
    # ★2026-11-20 加：格对象两张表（CellClass 自键→坐标 / 坐标→对象起点）。
    #   `cell_offsets()` 改成从 `_cell_by_key()` 的同一趟扫描派生之后，
    #   这两张表必须逐条纳入门禁 —— 派生错了就是"单位落错格"。
    try:
        ck = sorted(d._cell_by_key().items())
        co = sorted((xy, j) for xy, j in d.cell_offsets().items())
        cells = [len(ck), len(co),
                 hashlib.sha256(json.dumps([ck[:40], ck[-40:], co[:40], co[-40:]],
                                           separators=(',', ':')).encode()).hexdigest()[:24]]
    except Exception as e:
        cells = '__err__: %s: %s' % (type(e).__name__, e)
    blob = json.dumps([len(pl), goffs, recs, econ, money, custom, cells],
                      ensure_ascii=False, separators=(',', ':'), sort_keys=True)
    return {
        'plain_len': len(pl),
        'n_genid': len(goffs),
        'n_recs': len(recs),
        'n_econ': sum(len(v) for v in econ.values()) if isinstance(econ, dict) else -1,
        'n_cells': cells[0] if isinstance(cells, list) else -1,
        'sha256': hashlib.sha256(blob.encode('utf-8')).hexdigest()[:32],
    }


def main():
    update = '--update' in sys.argv
    base = {}
    if not update and os.path.isfile(BASE):
        with open(BASE, encoding='utf-8') as fh:
            base = json.load(fh)

    cur, bad, skip = {}, 0, 0
    lines = []

    def say(s):
        lines.append(s)

    t0 = time.perf_counter()
    for f in corpus():
        key = os.path.basename(f)
        try:
            cur[key] = digest_of(ec.SaveDoc(f))
        except Exception as e:
            cur[key] = {'err': '%s: %s' % (type(e).__name__, e)}

    for key in sorted(set(base) | set(cur)):
        b, c = base.get(key), cur.get(key)
        if b is None:
            say('  [NEW ] %-42s %s' % (key[:42], c))
        elif c is None:
            say('  [GONE] %-42s' % key[:42]); skip += 1
        elif 'err' in c and 'err' not in b:
            say('  [FAIL] %-42s 解析异常：%s' % (key[:42], c['err'])); bad += 1
        elif b != c:
            diff = {k: (b.get(k), c.get(k)) for k in set(b) | set(c) if b.get(k) != c.get(k)}
            say('  [FAIL] %-42s %s' % (key[:42], diff)); bad += 1

    say('\n样本 %d，耗时 %.1fs' % (len(cur), time.perf_counter() - t0))
    if update:
        with open(BASE, 'w', encoding='utf-8') as fh:
            json.dump(cur, fh, ensure_ascii=False, sort_keys=True, indent=1)
        say('基线已写入 %s（%d 个样本）' % (os.path.basename(BASE), len(cur)))
        rc = 0
    elif not base:
        say('没有基线文件，先跑 --update')
        rc = 2
    else:
        say('结论：' + ('✅ 与基线完全一致' if bad == 0 else '❌ %d 个样本不一致' % bad))
        rc = 0 if bad == 0 else 1

    # 本机沙箱的文件删除钩子会吞掉 stdout（RA2SED_cache 清理会误触），
    # 所以报告同时落盘一份，出问题时直接读文件。
    rep = os.path.join(HERE, '_golden_records_report.txt')
    with open(rep, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n')
    try:
        for s in lines:
            print(s)
    except Exception:
        pass          # stdout 被外部关掉也无所谓，报告已在文件里
    return rc


if __name__ == '__main__':
    sys.exit(main())
