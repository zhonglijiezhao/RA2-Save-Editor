# -*- coding: utf-8 -*-
"""v3 兜底循环差分测试（构造式）：旧实现（逐字节 while）vs 新实现（find 跳候选）。

为什么不是随机 fuzz：随机字节几乎不可能同时满足 5 条数值判据，
4000 例只有 8 次命中 —— 那证明的是"拒绝分支一致"，不是"成功分支一致"。
这里改成**故意造合法块**（并把掩码按 rest 顺序摆好），再插入"只差一个条件"的缺陷块，
覆盖：连续命中、命中后 +304 跳过、rest 耗尽提前结束、边界截断。

★★ 维护提醒：本文件里 `old_v3` / `new_v3` 是 `SaveDoc._find_house_econ_impl` 里
v3 兜底段的**副本**。改那边的判据时必须同步改这里，否则本用例会变成"测两份旧代码"
（照样全绿，但没意义）。常量 HOUSE_ECON_TAIL / HOUSE_ECON_GAP / HOUSE_ORDER 是直接
import 的，那边改名会 ImportError ⇒ 门禁会报 error，算是留了个提醒。
"""
import io, os, sys, struct, random

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
H = r'C:/Users/zhao5/Desktop/1RA2存档分析工具/RA2存档编辑器'
sys.path.insert(0, H); sys.path.insert(0, os.path.join(H, 'core'))
import editor_core as ec

HOUSE_ORDER = ec.HOUSE_ORDER
GAP = ec.HOUSE_ECON_GAP
TAIL = ec.HOUSE_ECON_TAIL


def old_v3(pl, last, limit, rest, out):
    """改动前的实现（原样搬运）。"""
    out = {k: list(v) for k, v in out.items()}
    rest = list(rest)
    hits = []
    q = last
    while q < limit and rest:
        v = int.from_bytes(pl[q:q + 3], 'little')
        v304 = int.from_bytes(pl[q + 304:q + 307], 'little')
        mask = struct.unpack_from('<I', pl, q - 4)[0] if q >= 4 else 0
        try:
            f = struct.unpack_from('<f', pl, q - 16)[0]
        except Exception:
            f = 0.0
        idx0 = HOUSE_ORDER.index(rest[0])
        exp_bit = 1 << idx0
        if (v <= 0xFFFFFF and pl[q + 3] == 0
                and pl[q - 12:q - 8] == b'\x05\x00\x00\x00'
                and pl[q - 8:q - 4] == b'\x0a\x00\x00\x00'
                and 0.05 <= f <= 4.0
                and mask <= 0xFFF and (mask & exp_bit)
                and v304 <= 0xFFFFFF and pl[q + 307] == 0
                and abs(v304 - v) <= max(v, 4096)):
            nm = rest.pop(0)
            lst = out.setdefault(nm, [])
            lst.append(q)
            lst.append(q + GAP)
            hits.append(q)
            q += GAP
        else:
            q += 1
    return out, rest, hits


def new_v3(pl, last, limit, rest, out):
    """改动后的实现（与 core/editor_core.py 里一致）。"""
    out = {k: list(v) for k, v in out.items()}
    rest = list(rest)
    hits = []
    q = last
    cands = []
    t = pl.find(TAIL, max(0, last - 12), limit)
    while t >= 0:
        cands.append(t + 12)
        t = pl.find(TAIL, t + 1, limit)
    for cand in cands:
        if not rest or cand >= limit:
            break
        if cand < q:
            continue
        q = cand
        v = int.from_bytes(pl[q:q + 3], 'little')
        v304 = int.from_bytes(pl[q + 304:q + 307], 'little')
        mask = struct.unpack_from('<I', pl, q - 4)[0] if q >= 4 else 0
        try:
            f = struct.unpack_from('<f', pl, q - 16)[0]
        except Exception:
            f = 0.0
        idx0 = HOUSE_ORDER.index(rest[0])
        exp_bit = 1 << idx0
        if (v <= 0xFFFFFF and pl[q + 3] == 0
                and 0.05 <= f <= 4.0
                and mask <= 0xFFF and (mask & exp_bit)
                and v304 <= 0xFFFFFF and pl[q + 307] == 0
                and abs(v304 - v) <= max(v, 4096)):
            nm = rest.pop(0)
            lst = out.setdefault(nm, [])
            lst.append(q)
            lst.append(q + GAP)
            hits.append(q)
            q += GAP
    return out, rest, hits


def put_block(pl, q, mask, f=1.0, v=1000, v304=None, tail=True,
              bad_byte3=False, bad_live4=False):
    """在偏移 q 处写一个经济块（可故意破坏某一项）。"""
    if v304 is None:
        v304 = v
    if tail:
        pl[q - 12:q - 4] = TAIL
    struct.pack_into('<I', pl, q - 4, mask & 0xFFFFFFFF)
    struct.pack_into('<f', pl, q - 16, f)
    pl[q:q + 3] = (v & 0xFFFFFF).to_bytes(3, 'little')
    pl[q + 3] = 1 if bad_byte3 else 0
    pl[q + GAP:q + GAP + 3] = (v304 & 0xFFFFFF).to_bytes(3, 'little')
    pl[q + GAP + 3] = 1 if bad_live4 else 0


random.seed(20261120)
bad = 0
cases = 0
stats = dict(hit_cases=0, hits=0, multi=0, exhausted=0, truncated=0)

for trial in range(2000):
    n = random.randint(1200, 5000)
    pl = bytearray(random.getrandbits(8) for _ in range(n))
    last = random.randint(0, 200)

    nrest = random.randint(1, 6)
    rest = HOUSE_ORDER[1:1 + nrest]

    # 逐个摆块：有的紧邻（相距 GAP，触发跳过语义），有的远离
    q = last + random.randint(16, 80)
    placed = 0
    while placed < nrest and q + GAP + 400 < n:
        idx = HOUSE_ORDER.index(rest[placed])
        kind = random.random()
        if kind < 0.55:                       # 合法块
            put_block(pl, q, 1 << idx, v=random.randint(0, 0xFFFFF))
            placed += 1
            q += GAP if random.random() < 0.5 else random.randint(GAP, 600)
        else:                                 # 缺陷块：只破一项
            which = random.choice(['mask', 'float', 'v', 'byte3', 'live4', 'tail', 'drift'])
            kw = dict(mask=1 << idx)
            if which == 'mask':
                kw['mask'] = random.choice([0, 0xFFF, (1 << idx) ^ 1])
            elif which == 'float':
                kw['f'] = random.choice([0.0, 0.01, 4.5, 100.0, -1.0])
            elif which == 'v':
                kw['v'] = 0x1000000 + random.randint(0, 999)
            elif which == 'byte3':
                kw['bad_byte3'] = True
            elif which == 'live4':
                kw['bad_live4'] = True
            elif which == 'tail':
                kw['tail'] = False
            elif which == 'drift':
                kw['v'] = 1000
                kw['v304'] = 1000 + 5000
            put_block(pl, q, **kw)
            q += random.randint(1, 40)
        if random.random() < 0.15:
            q += random.randint(1, 300)

    limit = min(n - 312, last + 400000)
    if limit <= last:
        continue

    seed_out = {HOUSE_ORDER[0]: [0]}
    a = old_v3(pl, last, limit, rest, seed_out)
    b = new_v3(pl, last, limit, rest, seed_out)
    cases += 1
    if a != b:
        bad += 1
        if bad <= 3:
            print('  [FAIL] trial#%d last=%d limit=%d rest=%s' % (trial, last, limit, rest))
            print('         旧 hits=%s rest=%s' % (a[2], a[1]))
            print('         新 hits=%s rest=%s' % (b[2], b[1]))
    if a[2]:
        stats['hit_cases'] += 1
        stats['hits'] += len(a[2])
        if len(a[2]) >= 2:
            stats['multi'] += 1
    if not a[1]:
        stats['exhausted'] += 1
    if a[2] and a[2][-1] + GAP >= limit:
        stats['truncated'] += 1

print('差分用例 %d 例，不一致 %d' % (cases, bad))
print('  有命中的用例 %d 例 / 累计命中 %d 次 / 多次命中 %d 例'
      % (stats['hit_cases'], stats['hits'], stats['multi']))
print('  rest 被跑空 %d 例 / 命中后撞到 limit 边界 %d 例'
      % (stats['exhausted'], stats['truncated']))
print('结论：' + ('✅ 新旧逐字节等价' if bad == 0 else '❌ 存在差异'))
print('PASS %d / FAIL %d' % (cases, bad))
sys.exit(0 if bad == 0 else 1)
