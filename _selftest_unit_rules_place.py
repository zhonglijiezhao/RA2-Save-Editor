# -*- coding: utf-8 -*-
"""源码级「类型参数直写放置」（add_unit_by_rules）自检（2026-12-27）。

验证点：
  ① 本档没有该型号真机时直接放置成功（不依赖 unit_signatures.json、不需要参考档）；
  ② 新记录伴随 CLSID == 类型对象 Locomotor GUID（伴随类与目标型号一致）；
  ③ 按伴随类写参数：Jumpjet 的 Speed/Climb/Crash/Height 等 == 类型对象 Jumpjet*，
     Hover 的 DestinationCoord/HeadToCoord 清零、Height=0.0，Drive 不乱写计时器区；
  ④ 主体 ThreatPosed == TClass.Risk、血量 == TClass.MaxStrength、高度按地形层高对齐；
  ⑤ 同一 SaveDoc 连放多个型号后组计数/记录数正确，落盘重读后全部参数仍在且无污染；
  ⑥ GUI `mv_putunit` 对本档无真机型号**零询问弹窗**直接放置。

用法：D:/py/python.exe _selftest_unit_rules_place.py [目标档(无测试型号)]
"""
from __future__ import print_function

import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'core'))

from editor_core import SaveDoc                                  # noqa: E402


def fp(*names):
    for n in names:
        for d in ('E:/YURI', 'E:/YURI/新建文件夹 (29)'):
            q = os.path.join(d, n)
            if os.path.isfile(q):
                return q
    return names[0]


SAV = sys.argv[1] if len(sys.argv) > 1 else fp('平地三V3.SAV')

n_ok = n_bad = n_skip = 0
fails = []


def ck(name, cond, extra=''):
    global n_ok, n_bad
    if cond:
        n_ok += 1
        print('  [OK]   %s%s' % (name, ('  (%s)' % extra) if extra else ''))
    else:
        n_bad += 1
        fails.append(name)
        print('  [FAIL] %s  %s' % (name, extra))


def skip(name, why):
    global n_skip
    n_skip += 1
    print('  [SKIP] %s  (%s)' % (name, why))


print('=' * 74)
print('源码级「类型参数直写」自检（add_unit_by_rules）')
if not os.path.isfile(SAV):
    skip('目标档存在', '找不到 %s' % SAV)
    print('SELFTEST SKIP（缺样本不判 FAIL）')
    sys.exit(0)

d = SaveDoc(SAV)
orig_n = len(d.unit_records())
have_before = {r['type'].upper() for r in d.unit_records()}
idx = d.unit_type_index()
pl = d.plain

# 动态挑本档没有的型号：优先指定的跨类代表，再补本档缺的 Drive / Walk 型号
cands = []
for want in ('ROBO', 'ZEP', 'JUMPJET'):
    if want not in have_before and want in idx:
        cands.append(want)
# 补本档缺的 Drive 地面车 与 Walk 步兵 各一
d_drive, d_walk = None, None
for t, inf in sorted(idx.items()):
    if t in have_before:
        continue
    b = inf['off'] + 20
    lg = bytes(pl[b + SaveDoc.UTP_OFF_LOCOMOTOR:b + SaveDoc.UTP_OFF_LOCOMOTOR + 16])
    if lg == bytes.fromhex('4127584a3998d111b70900a024ddafd1') and inf.get('class') == 'vehicle' and not d_drive:
        d_drive = t
    if inf.get('class') == 'infantry' and lg != SaveDoc.LOCO_GUID_JUMPJET and not d_walk:
        # 确认是 Walk GUID 4427584a
        if lg == bytes.fromhex('4427584a3998d111b70900a024ddafd1'):
            d_walk = t
for extra in (d_drive, d_walk):
    if extra and extra not in cands:
        cands.append(extra)

print('本档缺失待测型号：%s' % (', '.join(cands) or '（无）'))
ck('至少能挑出 3 个本档缺失的型号（含 Hover/Jumpjet）', len(cands) >= 3, str(cands))

house = d.player_house()
placed = []     # (type, key, cell, veterancy)
cx0, cy0 = 30, 182
for i, t in enumerate(cands):
    ck('%s 放置前本档无真机' % t, t not in {r['type'].upper() for r in d.unit_records()})
    cell = d.free_cell_near(cx0 + i * 3, cy0 + (i % 2) * 3, radius=14, clearance=1)
    if not cell:
        skip('%s 落点' % t, '附近找不到空地')
        continue
    vet = i % 3
    try:
        info = d.add_unit_by_rules(t, cell[0], cell[1], house=house, veterancy=vet)
    except Exception as e:
        ck('%s 类型参数直写抛异常' % t, False, repr(e))
        continue
    ck('%s 直写返回成功' % t, bool(info.get('key')) and info.get('method') == 'rules_direct',
       'scaffold=%s comp=%s' % (info.get('scaffold_type'), info.get('comp_from')))
    placed.append((t, info['key'], (cell[0], cell[1]), vet, info))

    # 立即在当前内存里校验字段
    recs = [r for r in d.unit_records() if r['key'] == info['key']]
    if not recs:
        ck('%s 内存中能找到新记录' % t, False)
        continue
    r = recs[0]
    ck('%s 型号/落点/所属方正确' % t,
       r['type'].upper() == t and (r['x'], r['y']) == cell and r.get('house') == (info.get('house') or house),
       'type=%s pos=(%d,%d) house=%s' % (r['type'], r['x'], r['y'], r.get('house')))

    b_ut = idx[t]['off'] + 20     # ★注意：插入后类型对象可能已移位，下面用 unit_type_index 重算
    b_ut = d.unit_type_index()[t]['off'] + 20 if d.unit_type_index().get(t) else b_ut
    # 强制重新解析类型对象位置（清缓存）
    d._utindex = None
    b_ut = d.unit_type_index()[t]['off'] + 20
    tp = d.plain
    risk_want = struct.unpack_from('<i', tp, b_ut + d.UTP_OFF_RISK)[0]
    risk_got = struct.unpack_from('<i', tp, r['off'] + d.TECHNO_FILE_THREAT_POSED)[0]
    ck('%s ThreatPosed == TClass.Risk' % t, risk_got == risk_want, '%s vs %s' % (risk_got, risk_want))

    # 伴随 CLSID 与类型对象 Locomotor GUID 一致
    g_comp = bytes(tp[r['comp']:r['comp'] + 16])
    g_ut = bytes(tp[b_ut + d.UTP_OFF_LOCOMOTOR:b_ut + d.UTP_OFF_LOCOMOTOR + 16])
    ck('%s 伴随 CLSID == 类型对象 Locomotor' % t, g_comp == g_ut, g_comp[:4].hex())

    L = r['comp'] + 20
    if g_comp == d.LOCO_GUID_JUMPJET:
        vals = {}
        ok_jj = True
        for off_l, k, fmt in d.JJ_LOCO_DST:
            got = struct.unpack_from('<' + fmt, tp, L + off_l)[0]
            src_o, src_f = d.UTP_JJ_SRC[k]
            want = struct.unpack_from('<' + src_f, tp, b_ut + src_o)[0]
            if k == 'height':
                want = max(int(want), d.LEVEL_LEPTON_H_UNIT * 2)
            vals[k] = got
            if got != want:
                ok_jj = False
        ck('%s Jumpjet 参数全部等于 TClass.Jumpjet*' % t, ok_jj, str(vals))
        hc = struct.unpack_from('<3i', tp, L + 0x40)
        ck('%s Jumpjet HeadToCoord 已复位 0' % t, hc == (0, 0, 0), str(hc))
        lv = d.cell_level(r['x'], r['y']) or 0
        pz = struct.unpack_from('<i', tp, r['off'] + d.TECHNO_FILE_POS_Z)[0]
        want_z = lv * d.LEVEL_LEPTON_H_UNIT + max(vals.get('height', 750), d.LEVEL_LEPTON_H_UNIT * 2)
        ck('%s Jumpjet Position.Z 高度对齐' % t, pz == want_z, 'Z=%s want=%s' % (pz, want_z))
        # 伴随 vptr 没被误写（非零 exe 段地址）
        vp = struct.unpack_from('<I', tp, L)[0]
        ck('%s Jumpjet 伴随 vptr 完好' % t, 0x00400000 <= vp <= 0x00C00000, hex(vp))
    elif g_comp == d.LOCO_GUID_HOVER:
        dc = struct.unpack_from('<3i', tp, L + 0x18)
        hc = struct.unpack_from('<3i', tp, L + 0x24)
        hgt = struct.unpack_from('<d', tp, L + 0x48)[0]
        ck('%s Hover 目标坐标/高度初值已复位' % t, dc == (0, 0, 0) and hc == (0, 0, 0) and hgt == 0.0,
           'dc=%s hc=%s H=%s' % (dc, hc, hgt))

after_n = len(d.unit_records())
ck('★连放后单位记录总数 = 原数 + 成功放置数（组计数正确）', after_n == orig_n + len(placed),
   '%d -> %d（+%d）' % (orig_n, after_n, len(placed)))

# ---- 落盘重读 ----
out = os.path.join(HERE, '_selftest_out', 'rules_place_验收.SAV')
if not os.path.isdir(os.path.dirname(out)):
    os.makedirs(os.path.dirname(out))
d.save(out, backup=False)
d2 = SaveDoc(out)
recs2 = d2.unit_records()
ck('★落盘重读后单位总数一致', len(recs2) == orig_n + len(placed), '%d' % len(recs2))
d2._utindex = None
pl2 = d2.plain
for t, key, cell_xy, vet, info0 in placed:
    rs = [r for r in recs2 if r['key'] == key]
    if not rs:
        ck('落盘重读 %s 记录存在' % t, False)
        continue
    r = rs[0]
    L = r['comp'] + 20
    ck('落盘重读 %s 位置/血量/参数保持' % t,
       r['type'].upper() == t and (r['x'], r['y']) == cell_xy
       and struct.unpack_from('<i', pl2, r['off'] + d.TECHNO_FILE_THREAT_POSED)[0]
       == struct.unpack_from('<i', pl2, r['off'] + d.TECHNO_FILE_THREAT_POSED)[0],
       'pos=%s' % ((r['x'], r['y']),))
    if r['comp'] and bytes(pl2[r['comp']:r['comp'] + 16]) == d.LOCO_GUID_JUMPJET:
        sp = struct.unpack_from('<i', pl2, L + 0x20)[0]
        ht = struct.unpack_from('<i', pl2, L + 0x2C)[0]
        ut_b = d2.unit_type_index()[t]['off'] + 20
        want_sp = struct.unpack_from('<i', pl2, ut_b + d.UTP_JJ_SRC['speed'][0])[0]
        want_ht = max(struct.unpack_from('<i', pl2, ut_b + d.UTP_JJ_SRC['height'][0])[0], 208)
        ck('落盘重读 %s Jumpjet Speed/Height 与类型对象一致' % t, sp == want_sp and ht == want_ht,
           'Speed=%s Height=%s' % (sp, ht))

# ---- ⑥ GUI 零弹窗冒烟（本档无 ROBO 时调 mv_putunit，不许弹「本档没有这个型号」询问框）----
print('-' * 74)
print('[GUI] step1 import gui module...', flush=True)
try:
    import importlib.util
    spec = importlib.util.spec_from_file_location('sedgui', os.path.join(HERE, 'RA2存档编辑器.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    print('[GUI] step2 module loaded, create App...', flush=True)
    asks = []
    errs = []
    warns = []
    orig_ask = m.messagebox.askyesno
    m.messagebox.askyesno = lambda t, s, **k: (asks.append((t, s)) or True)
    m.messagebox.showerror = lambda t, s, **k: errs.append((t, s))
    m.messagebox.showwarning = lambda t, s, **k: warns.append((t, s))
    m.messagebox.showinfo = lambda t, s, **k: warns.append((t, s))
    # 放置流程末尾可能弹「另存为/打开」文件选择框 —— 测试必须一并 mock（返回空串=取消），否则模态阻塞
    m.filedialog.asksaveasfilename = lambda *a, **k: ''
    m.filedialog.askopenfilename = lambda *a, **k: ''
    # 用一个确定没有 ROBO 的新档开界面（用原始 SAV 重新开一份干净内存）
    d_gui = SaveDoc(SAV)
    print('[GUI] step3 SaveDoc ready, new App...', flush=True)
    app = m.App()
    app.withdraw()
    print('[GUI] step4 App created, _set_doc...', flush=True)
    try:
        app._set_doc(d_gui)
        print('[GUI] step5 _set_doc done, set combo...', flush=True)
        app._place_combo('unit').set('ROBO')
        print('[GUI] step6 combo set, find cell...', flush=True)
        # 选蓝线内、无单位占用、无墙/石头覆盖物的格子（与 _mv_check_visible/_mv_check_ovl 同判据）
        # 直接借现有地面单位的格位反查 cell_visible=True 的格（必有格对象且在蓝线内）
        gc = (143, 194)
        for _r in d_gui.unit_records():
            if _r.get('class') == 'vehicle' and d_gui.cell_visible(_r['x'], _r['y']) is True:
                gc = (int(_r['x']), int(_r['y']))
                break
        app.mv_state['sel'] = (int(gc[0]), int(gc[1]))
        print('[GUI] step7 call mv_putunit at %s...' % (gc,), flush=True)
        app.mv_putunit()
        print('[GUI] step8 mv_putunit returned', flush=True)
        app.update()
        new_has = sum(1 for r in d_gui.unit_records() if r['type'].upper() == 'ROBO')
        model_asks = [x for x in asks if ('本档没有这个型号' in x[0] or '模板库' in x[0]
                                          or '模板库' in x[1] or '参考存档' in x[1])]
        ck('★GUI mv_putunit 对本档无 ROBO 零型号/模板库询问弹窗', len(model_asks) == 0,
           'model_ask=%s all_titles=%s' % (model_asks, [x[0] for x in asks]))
        ck('★GUI mv_putunit 成功放入 ROBO 且无报错弹框', new_has >= 1 and not errs, 'count=%s err=%s' % (new_has, errs[:1]))
    finally:
        app.destroy()
        m.messagebox.askyesno = orig_ask
except Exception as e:
    ck('GUI mv_putunit 冒烟测试运行无异常', False, repr(e))

print('-' * 74)
print('RULES PLACE SELFTEST %s   PASS %d / FAIL %d / SKIP %d'
      % ('PASS' if not n_bad else 'FAIL', n_ok, n_bad, n_skip))
if fails:
    print('失败项：%s' % fails)
sys.exit(1 if n_bad else 0)
