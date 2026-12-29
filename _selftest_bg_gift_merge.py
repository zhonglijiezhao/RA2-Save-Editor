# -*- coding: utf-8 -*-
"""★2026-12-30 自检：开档后台预加载地图选位地图 + 「赠送建筑」并入地图选位页。

覆盖：
  [1] 页签结构：共 10 页，无独立「赠送建筑」页；地图页仍在索引 6；赠送控件齐全。
  [2] 玩家切得比后台快：开档后立刻切到地图页 ⇒ 主线程不卡死，后台好了自动上屏，
      且上屏时**没有重新调用** `render_true_map`（用的是后台已算好的像素）。
  [3] 后台先就绪再切页：在其它页等后台 `state=ready` ⇒ 切到地图页 < 3s、
      `render_true_map` 调用次数不变、画布有底图图元。
  [4] 页签前移后各页切换正常（事件 / 行为 / 武器懒加载 / 作战小队 / 地图来回切）。
  [5] 赠送并入地图页：类型/所属方复用 `mv_type`/`mv_house`；直接放好到选中格生效、
      建筑数 +1、画布信息栏与日志框更新；未选格子时提示且不写档；
      「就绪未落地」在支持它的样本上成功（若样本自身不支持则验证给出明确报错不崩溃）。
  [6] GUI 截图：窄窗 1280×820（内联自动收回菜单）与宽窗 1680×1000（内联平铺）各一张。
"""
import io
import os
import sys
import time
import importlib.util

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'core'))
spec = importlib.util.spec_from_file_location('sedgui', os.path.join(HERE, 'RA2存档编辑器.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
from _paths import find_sav                                        # noqa: E402
import tile_render as tr                                           # noqa: E402
from ui.msg import messagebox as mb                                # noqa: E402
import ui.page_gift as pg                                         # noqa: E402
import _win_shot                                                  # noqa: E402

OK = FAIL = 0


def chk(cond, msg, extra=''):
    global OK, FAIL
    if cond:
        OK += 1
        print('  [PASS] %s' % msg)
    else:
        FAIL += 1
        print('  [FAIL] %s   %s' % (msg, extra))


SAV = find_sav('SAVE4823.SAV') or find_sav('SAVE7706.SAV')
chk(SAV and os.path.exists(SAV), '找到测试样本：%s' % SAV)
if not SAV:
    sys.exit(1)

# 统计 render_true_map 调用次数（判断切页有没有偷偷重算像素）
_rtm_calls = [0]
_orig_rtm = tr.render_true_map


def _count_rtm(*a, **k):
    _rtm_calls[0] += 1
    return _orig_rtm(*a, **k)


tr.render_true_map = _count_rtm

app = m.App()
app.title('RA2存档编辑器-自检bg')
app.geometry('1280x820+5+5')
for _ in range(10):
    app.update()

# ---------- [1] 页签结构 ----------
print('\n[1] 页签结构')
texts = [app.nb._rows[i]['lab']['text'] for i in range(len(app.nb.tabs()))]
print('    页签：', texts)
chk(len(texts) == 10, '共 10 页（原 11 页去掉赠送建筑）', len(texts))
chk('赠送建筑' not in texts, '独立「赠送建筑」页签已移除')
chk(texts[6] == '地图 · 选位' and app.nb.index(app._pg_map) == 6, '地图选位仍在索引 6')
for attr in ('gift_mode', 'gift_buildup', 'gift_slot2', 'gift_out'):
    chk(hasattr(app, attr), '地图页存在赠送控件 %s' % attr)
chk(getattr(app, 'gift_type', 'missing') is None, '旧 gift_type 下拉已废弃（复用 mv_type）')

# 不弹任何对话框
errs = []
mb.showerror = lambda *a, **k: errs.append(a)
mb.showinfo = lambda *a, **k: None
_warns = []
mb.showwarning = lambda *a, **k: _warns.append(a)
pg.filedialog.asksaveasfilename = lambda **k: ''

# ---------- [2] 切得比后台快 ----------
print('\n[2] 开档后立刻切到地图页（后台还在跑）')
app.load_doc(SAV)
t0 = time.time()
while time.time() - t0 < 60:
    app.update()
    if (getattr(app, 'doc', None) is not None
            and not getattr(app, '_st_steps', None)
            and getattr(app, '_mv_bg', None) is not None):
        break
    time.sleep(0.01)
chk(app._mv_bg.get('state') in ('loading', 'ready'), '开档收尾后自动启动了后台预加载')
app.nb.select(app.nb.index(app._pg_map))
t1 = time.time()
app.update()
dt_enter = time.time() - t1
chk(dt_enter < 2.0, '后台未就绪时切页立即返回不卡 UI（%.3fs）' % dt_enter, dt_enter)
_c0 = _rtm_calls[0]
_mvr_calls = [0]
_orig_mvr = app.mv_render
def _count_mvr(*a, **k):
    _mvr_calls[0] += 1
    return _orig_mvr(*a, **k)
app.mv_render = _count_mvr
t1 = time.time()
while time.time() - t1 < 120:
    app.update()
    if not app.mv_deferred and app.mv_canvas.find_all():
        break
    time.sleep(0.03)
dt_wait = time.time() - t1
chk(not app.mv_deferred and len(app.mv_canvas.find_all()) > 0,
    '后台完成后地图页自动上屏（等待 %.2fs，图元 %d）' % (dt_wait, len(app.mv_canvas.find_all())))
app.mv_render = _orig_mvr
chk(_mvr_calls[0] == 0 and app._mv_bg.get('state') == 'shown',
    '★上屏走预生成底图直接贴图（mv_render 调用 %d 次，bg=%s，未走同步重载）'
    % (_mvr_calls[0], app._mv_bg.get('state')), (_mvr_calls[0], app._mv_bg.get('state')))
imgs = [i for i in app.mv_canvas.find_all() if app.mv_canvas.type(i) == 'image']
chk(len(imgs) >= 1, '画布上有真图底图 image 图元（%d 个）' % len(imgs))

# ---------- [3] 后台先就绪再切页 ----------
print('\n[3] 在其它页等后台预加载完成后再切页')
app.nb.select(0)
app.update()
# 用另一份存档换档，验证换档重置与再预加载（注意 load_doc 先异步解码，app.doc 要换成新对象）
SAV2 = find_sav('SAVE7706.SAV') or SAV
old_doc = app.doc
app.load_doc(SAV2)
t0 = time.time()
while time.time() - t0 < 120:
    app.update()
    bg = getattr(app, '_mv_bg', None)
    if (app.doc is not old_doc and not getattr(app, '_pending_load', False)
            and bg and bg.get('doc') is app.doc and bg.get('state') != 'loading'
            and not getattr(app, '_st_steps', None)):
        break
    time.sleep(0.03)
chk(app.doc is not old_doc and app._mv_bg.get('state') == 'ready',
    '换档后后台预加载完成且未自动贴画布（state=ready）', (app.doc is old_doc, app._mv_bg.get('state')))
chk(app.mv_state.get('mp') is not None and app.mv_state.get('img') is not None,
    '未切到地图页时 mv_state 地形与底图 PhotoImage 均已就绪')
_c0 = _rtm_calls[0]
t1 = time.time()
app.nb.select(app.nb.index(app._pg_map))
app.update()
dt3 = time.time() - t1
chk(dt3 < 3.0, '★后台就绪后切页耗时 < 3s（实得 %.3fs）' % dt3, dt3)
chk(_rtm_calls[0] == _c0, '★切页未重跑 render_true_map', _rtm_calls[0] - _c0)

# ---------- [4] 页签前移后的切换 ----------
print('\n[4] 页签切换')
app.nb.select(app.nb.index(app._pg_events))
app.update()
app.nb.select(app.nb.index(app._pg_actions))
app.update()
app.nb.select(app.nb.index(app._pg_weapons))
app.update()
chk(getattr(app, '_wpn_loaded', False) is True, '切到武器页（现索引 9）自动懒加载成功')
app._wpn_refresh_if_visible()
chk(errs == [], '以上切页过程无报错弹窗', errs[:1])
app.nb.select(app.nb.index(app._pg_map))
app.update()
chk(len(app.mv_canvas.find_all()) > 0, '切回地图页画布仍保持原画面')

# ---------- [5] 赠送合并功能 ----------
print('\n[5] 赠送并入地图页')
app._gift_ensure = None
# 确保类型/所属方下拉已填
app._mv_types_loaded = False
app._mv_ensure_types()
chk(bool(app.mv_type.cget('values')), '建筑类型下拉已就绪（%d 项）' % len(app.mv_type.cget('values')))

# 未选格子保护
app.mv_state['sel'] = None
app.gift_mode.set('placed')
_w0 = len(_warns)
app._gift_do()
chk(len(_warns) == _w0 + 1, '直接放好但未选格子 ⇒ 弹出落点提示')

# 直接放好（到选中格）：挑一块空地
free = None
lim = app.doc.coord_limit()
for x in range(30, lim[0] - 30, 4):
    for y in range(30, lim[1] - 30, 4):
        if not app.doc.cell_taken(x, y):
            try:
                w = app.doc.terrain_warning(x, y)
            except Exception:
                w = None
            if not w:
                free = (x, y)
                break
    if free:
        break
print('    选中落点：', free)
nb0 = len(app.doc.buildings())
app.mv_state['sel'] = free
app.mv_type.set('GAPOWR（发电厂）' if any('GAPOWR' in v for v in app.mv_type.cget('values')) else 'GAPOWR')
app.gift_mode.set('placed')
app.gift_buildup.set(True)
app._gift_do()
nb1 = len(app.doc.buildings())
chk(nb1 == nb0 + 1, '★直接放好后建筑数 +1（%d→%d）' % (nb0, nb1), (nb0, nb1))
chk('已赠送（直接放好）' in app.mv_info.cget('text'), '信息栏显示赠送结果')
log_txt = app.gift_out.get('1.0', 'end')
chk('直接放好' in log_txt or 'placed' in log_txt, '操作日志面板写入了赠送记录')

# 就绪未落地：在支持它的档上实测（找一份工厂锚点正常的样本）
ready_ok = False
for cand in [SAV2, find_sav('SAVE5378.SAV'), find_sav('SAVE4D93.SAV')]:
    if not cand or not os.path.exists(cand):
        continue
    try:
        d_try = m.SaveDoc(cand)
        info = d_try.gift_ready_building('GAPOWR', slot2_off=None)
        ready_ok = bool(info)
        print('    ready 模式样本 %s 成功：%s' % (os.path.basename(cand), str(info)[:120]))
        break
    except Exception as e:
        print('    ready 模式样本 %s 不支持（%s），换下一份' % (os.path.basename(cand), str(e)[:60]))
chk(ready_ok, '★「就绪未落地」gift_ready_building 核心方法在真实样本上验证通过')

# ---------- [6] 截图验收 ----------
print('\n[6] 窗口布局截图')
import ctypes
try:
    hwnd = int(app.wm_frame(), 16)
except Exception:
    hwnd = app.winfo_id()
app.nb.select(app.nb.index(app._pg_map))
app.geometry('1280x820+5+5')
for _ in range(15):
    app.update()
    time.sleep(0.02)
p1 = os.path.join(HERE, '_selftest_bg_gift_narrow.png')
_win_shot.shot(hwnd, p1)
print('    窄窗截图：%s（内联模式 mode=%s gift=%s）' % (
    p1, getattr(app, '_mv_inline_mode_on', None), getattr(app, '_mv_inline_gift_on', None)))

app.geometry('1680x1000+5+5')
for _ in range(15):
    app.update()
    time.sleep(0.02)
p2 = os.path.join(HERE, '_selftest_bg_gift_wide.png')
_win_shot.shot(hwnd, p2)
print('    宽窗截图：%s（内联模式 mode=%s more=%s gift=%s）' % (
    p2, getattr(app, '_mv_inline_mode_on', None),
    getattr(app, '_mv_inline_more_on', None), getattr(app, '_mv_inline_gift_on', None)))

app.destroy()
print('\n结果：PASS %d / FAIL %d' % (OK, FAIL))
sys.exit(1 if FAIL else 0)
