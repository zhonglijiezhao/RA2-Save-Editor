# -*- coding: utf-8 -*-
"""GUI 自检：地图页放置建筑/单位框可手动输入，默认名优先显示 CSF 中文名（带截图）。"""
import importlib.util
import io
import os
import sys
from types import SimpleNamespace

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'core'))

spec = importlib.util.spec_from_file_location('g', os.path.join(HERE, 'RA2存档编辑器.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
import game_ini
from ui.msg import messagebox

PASS, FAIL = [], []


def ck(cond, msg):
    (PASS if cond else FAIL).append(msg)
    print('  [%s] %s' % ('PASS' if cond else 'FAIL', msg))


app = m.App()
app.geometry('1280x820')
app.update()

# 只在本进程指定游戏目录，绝不落盘改玩家配置
if os.path.isdir(r'E:\YURI'):
    game_ini.clear_cache()
    app.apply_game_dir(r'E:\YURI', persist=False)
    m.SaveDoc.set_game_dir(r'E:\YURI')

sample = os.path.join(HERE, '_exp', 'sample_单位_大兵+灰熊.SAV')
ck(os.path.isfile(sample), '测试样本存在：%s' % os.path.basename(sample))
app._set_doc(m.SaveDoc(sample))
app.nb.select(6)
for _ in range(10):
    app.update()
app._mv_ensure_types()
for _ in range(4):
    app.update()

ck(str(app.mv_type.cget('state')) != 'readonly', '建筑下拉不再是 readonly（可键入）')
ck(str(app.mv_unit.cget('state')) != 'readonly', '单位下拉不再是 readonly（可键入）')

bvals = list(app.mv_type.cget('values'))
uvals = list(app.mv_unit.cget('values'))
b_gacnst = next((v for v in bvals if v.startswith('GACNST')), '')
b_atesla = next((v for v in bvals if v.startswith('ATESLA')), '')
u_mtnk = next((v for v in uvals if v.startswith('MTNK')), '')
print('    下拉样例：%s | %s | %s' % (b_gacnst, b_atesla, u_mtnk))
ck('建造' in b_gacnst and b_gacnst != 'GACNST', '建筑 GACNST 显示中文名：%s' % b_gacnst)
ck(bool(b_atesla), '建筑下拉含 ATESLA：%s' % b_atesla)
ck('灰熊' in u_mtnk, '单位 MTNK 默认显示 CSF 中文名：%s' % u_mtnk)

# 手动输入中文全名 → 回车规范化
app.mv_unit.set('灰熊坦克')
app._commit_place_combo('unit')
ck(app.mv_unit.get().startswith('MTNK（') and '_picked' not in app.mv_unit.get(),
   '输入「灰熊坦克」回车后规范为：%s' % app.mv_unit.get())

# 手动输入中文片段 → KeyRelease 过滤候选 → 放置解析拿到 MTNK
app.mv_unit.set('灰熊')
app._on_place_combo_key(SimpleNamespace(keysym='bear'), 'unit')
fvals = list(app.mv_unit.cget('values'))
ck(bool(fvals) and all('灰熊' in v for v in fvals), '键入「灰熊」后候选已过滤（%d 项）' % len(fvals))
ck(app._picked_place_type('unit', quiet=True) == 'MTNK',
   '直接输入片段「灰熊」点放单位也能解析为 MTNK')

# 手动输入英文/代码小写
app.mv_type.set('atesla')
ck(app._picked_place_type('bld', quiet=True) == 'ATESLA', '手动输入小写 ID「atesla」→ ATESLA')
app.mv_type.set(b_atesla.split('（')[0] and b_atesla)
app.mv_unit.set(u_mtnk)

# 未知输入：非静默时弹提示（拦截 messagebox 防阻塞），返回 None 不乱放
warns = []
_orig_warn = messagebox.showwarning
messagebox.showwarning = lambda *a, **k: warns.append(a)
try:
    app.mv_unit.set('绝对不存在的单位名字XYZ')
    got = app._picked_place_type('unit', quiet=False)
finally:
    messagebox.showwarning = _orig_warn
ck(got is None and len(warns) == 1, '未知名字拒绝放置并弹一次提示（不静默选错型号）')

# 恢复美观的展示值并截图（PrintWindow 抓窗口自身像素）
app.mv_type.set(b_atesla or (b_gacnst or 'AMCV'))
app.mv_unit.set(u_mtnk or 'MTNK')
app.status.set('测试：手动输入建筑/单位名称（ID 或中文名）')
for _ in range(5):
    app.update()
out_dir = os.path.join(HERE, '_selftest_out')
os.makedirs(out_dir, exist_ok=True)
out_png = os.path.join(out_dir, 'place_manual_name.png')
try:
    from _win_shot import find, shot
    hwnds = find('存档编辑器')
    if hwnds:
        # 找到属于当前进程的窗口（find 可能同时找到正在运行的正式版 exe）
        mine = [h for h, _t in hwnds if h == app.winfo_id()] or [app.winfo_id()]
        shot(mine[0], out_png)
    else:
        shot(app.winfo_id(), out_png)
    ck(os.path.isfile(out_png) and os.path.getsize(out_png) > 10000,
       'GUI 截图已生成：%s' % out_png)
except Exception as e:
    ck(False, 'GUI 截图失败：%s' % e)

app.destroy()
print('\n结果：%d 通过 / %d 失败' % (len(PASS), len(FAIL)))
if FAIL:
    for f in FAIL:
        print('  失败：', f)
sys.exit(1 if FAIL else 0)
