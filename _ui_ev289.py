# -*- coding: utf-8 -*-
"""§289 自检：地图页四张横条式分区 + 全页无横向溢出 + 低频操作收进菜单。

为什么单独立一套：这一轮改的是**布局**（按钮最小宽度、分区容器、行内控件宽度），
翻车方式都是"某个按钮/文字被窗口右缘吃掉"，靠肉眼看图靠不住 ⇒ 用 reqwidth 硬量。
"""
import io
import os
import sys
import importlib.util

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'core'))

spec = importlib.util.spec_from_file_location('g', os.path.join(HERE, 'RA2存档编辑器.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
import ui_theme  # noqa: E402

PASS = []
FAIL = []


def ui_source():
    """主程序 + ui/ 下所有页面的源码（★P2-8 拆页后，文本断言必须扫全部）。"""
    root = os.path.dirname(os.path.abspath(__file__))
    parts = []
    p = os.path.join(root, 'RA2存档编辑器.py')
    if os.path.exists(p):
        parts.append(io.open(p, encoding='utf-8').read())
    udir = os.path.join(root, 'ui')
    if os.path.isdir(udir):
        for n in sorted(os.listdir(udir)):
            if n.endswith('.py'):
                parts.append(io.open(os.path.join(udir, n), encoding='utf-8').read())
    return '\n'.join(parts)


def ck(cond, msg):
    (PASS if cond else FAIL).append(msg)
    print('  [%s] %s' % ('PASS' if cond else 'FAIL', msg))


app = m.App()
app.geometry('1280x820')
app.update()
app.nb.select(6)                     # 地图 · 选位
for _ in range(6):
    app.update()
page = app.nb._pages[6]

# ── ① 四张分区，标题与顺序 ──
sections = []
for w in page.winfo_children():
    if w.winfo_class() != 'Frame':
        continue
    kids = w.winfo_children()
    if len(kids) != 1:
        continue
    sub = kids[0].winfo_children()
    if len(sub) != 2:
        continue
    head, body = sub
    try:
        title = head.winfo_children()[1].winfo_children()[0].cget('text')
    except Exception:
        continue
    if not title:
        continue
    sections.append((title, body))

titles = [t for t, _ in sections]
ck(titles == ['地图', '视图', '放置', '选中格'], '四张分区且顺序正确：%s' % titles)

# ── ② 每行不溢出（核心断言：reqwidth ≤ body 宽）──
total_rows = 0
for title, body in sections:
    have = body.winfo_width()
    for k, row in enumerate(body.winfo_children()):
        total_rows += 1
        need = row.winfo_reqwidth()
        ck(need <= have, '[%s] 第 %d 行 %d ≤ %d（余 %d）'
           % (title, k + 1, need, have, have - need))
ck(total_rows >= 6, '四张卡共 %d 行控件（★2026-12-26 压缩后 6 行；原来 8 行散排）' % total_rows)

# ★★2026-12-26（玩家「菜单要缩小、地图显示要加大」）：
#   「视图」区的「显示 / 定位」两行收进了**可折叠面板**「显示与定位 ▸」，
#   「放置」区的「触发法 / 事件 / 修旧楼 / 耗能开关」收进了「方式 ▾」二级菜单。
#   ⇒ 这两条断言改口径：① 折叠面板**默认收起**（省高度），
#     ② 展开后所有控件仍在（功能没丢）。
_pnl = None


def _find_collapse(w, depth=0):
    """在整棵控件树里找「显示与定位」折叠按钮（深度有限，防跑飞）。"""
    global _pnl
    if _pnl is not None or depth > 6:
        return
    try:
        kids = w.winfo_children()
    except Exception:
        return
    for c in kids:
        try:
            if c.winfo_class() == 'TButton' and str(c.cget('text')).startswith('显示与定位'):
                _pnl = c
                return
        except Exception:
            pass
        _find_collapse(c, depth + 1)


_find_collapse(page)
ck(_pnl is not None, '有「显示与定位」折叠面板')
if _pnl is not None:
    ck(str(_pnl.cget('text')).endswith('▸'),
       '折叠面板默认收起（▸）：%s' % str(_pnl.cget('text')))
    # 展开后：定位行控件必须还在（app.mv_gx / _cb_mv_gwp / mv_center_sel 都得能用）
    _pnl.invoke()
    for _ in range(4):
        app.update()
    ck(str(_pnl.cget('text')).endswith('▾'),
       '点开后变 ▾（展开）：%s' % str(_pnl.cget('text')))
    ck(hasattr(app, 'mv_gx') and hasattr(app, 'mv_gy'), '展开后 X / Y 输入框还在')
    ck(hasattr(app, '_cb_mv_gwp'), '展开后路径点下拉还在')
    ck(hasattr(app, 'mv_center_sel'), '展开后「居中」还在')
    _pnl.invoke()                       # 收回，保持默认状态
    for _ in range(2):
        app.update()

# ── ③ 三个 ▾ 菜单都在，且项数对 ──
menus = {}
for title, body in sections:
    for row in body.winfo_children():
        for c in row.winfo_children():
            if c.winfo_class() != 'TMenubutton':
                continue
            label = c.cget('text')
            try:
                menu = app.nametowidget(str(c.cget('menu')))
                menus[label] = menu
            except Exception:
                menus[label] = None
# ★★§SOV13（2026-11-04 玩家：「路径点、单元标记、单位、树石这些选项，不用叠加，
#   直接向右边排列显示」）⇒ 原来的「叠加 ▾」整个撤掉，4 个勾选摊平成一行。
# ★2026-12-26：「修旧楼 ▾」并入「方式 ▾」（放置方式二级菜单）。
ck(set(menus) == {'更多 ▾', '方式 ▾'},
   '两个折叠菜单（叠加 ▾ 已摊平、修旧楼 ▾ 已并入方式 ▾）：%s' % sorted(menus))
for label, want in (('更多 ▾', 4), ('方式 ▾', 6)):
    menu = menus.get(label)
    n = 0
    if menu is not None:
        try:
            # separator 也算一项，只数真命令/勾选项
            for i in range(menu.index('end') + 1):
                if menu.type(i) != 'separator':
                    n += 1
        except Exception:
            n = 0
    ck(n == want, '%s 有 %d 项可点（期望 %d）' % (label, n, want))

# ── ④ 属性没被改坏（回调都靠这些名字）──
for name in ('mv_type', 'mv_house', 'mv_unit', 'mv_u_house', 'mv_u_vet', 'mv_u_nudge',
             'mv_via', 'mv_ev', 'mv_terr_src', 'mv_theater_var', '_cb_theater',
             'mv_clip_lbl', 'mv_urule', 'mv_lbl', 'mv_info', 'mv_grid', 'mv_ovl',
             'mv_wp', 'mv_units', 'mv_terr', 'mv_src_save'):
    ck(hasattr(app, name), '属性 %s 还在' % name)

ck(app.mv_clip is None, '剪贴板初始为空（mv_clip 定义在按钮之后也没事）')
# ★§SOV13：显示行 4 个勾选摊平 + 单元标记两个命令按钮 + 路径点写入按钮
for name in ('mv_wp', 'mv_marks', 'mv_units', 'mv_terr'):
    ck(hasattr(app, name), '显示勾选 %s 还在' % name)
ck(all(hasattr(app, f) for f in ('mv_list_markers', 'mv_delete_markers',
                                 'mv_set_wp_xy')),
   '列出标记 / 删该格标记 / 写到 X-Y 三个回调都在')
ck(app._cb_theater.cget('values') and len(app._cb_theater.cget('values')) == 6,
   '剧场下拉 6 个选项')

# ── ⑤ 状态文本不再超长（§289：原来 50+ 字拼接被右缘裁）──
app._set_doc(m.SaveDoc(r'E:/YURI/SAVE4823.SAV'))
app.update()
ck(len(app.mv_lbl.cget('text')) <= 40,
   '卡内地图状态 %d 字（≤40）：%r' % (len(app.mv_lbl.cget('text')),
                                app.mv_lbl.cget('text')))
ck(app.mv_urule.winfo_ismapped(), '「规则来源」挂在页头且可见：%r'
   % (app.mv_urule.cget('text')[:28],))
ck(int(app.mv_info.cget('wraplength')) <= 720,
   '画布下提示 wraplength=%s（≤720，不再被裁）' % app.mv_info.cget('wraplength'))

# ── ⑥ 按钮最小宽度不再是 105（clam 的 -width 11）──
st = ui_theme.ttk.Style(app)
ck(str(st.lookup('TButton', 'width')) in ('0', 'None'), 'TButton width=%r（自适应）'
   % st.lookup('TButton', 'width'))
_b = [c for c in page.winfo_children()]      # 拿一个真按钮量一下
_w = None
for title, body in sections:
    for row in body.winfo_children():
        for c in row.winfo_children():
            if c.winfo_class() == 'TButton' and c.cget('text') in ('放置', '放单位', '重绘'):
                _w = c.winfo_reqwidth()
                break
ck(_w is not None and _w < 100, '两字按钮宽 %s px（<100，原来固定 105）' % _w)

# ── ⑦ 赠送建筑页三行也不溢出 ──
app.nb.select(7)
for _ in range(6):
    app.update()
gpage = app.nb._pages[7]
for w in gpage.winfo_children():
    if w.winfo_class() != 'Frame':
        continue
    need, have = w.winfo_reqwidth(), gpage.winfo_width()
    ck(need <= have + 2, '赠送页行 %d ≤ %d' % (need, have))

# ── ⑧ 逐页切换仍然正常 ──
ok = True
for i in range(len(app.nb.tabs())):
    try:
        app.nb.select(i)
        app.update()
    except Exception as e:
        ok = False
        print('   页 %d 切换失败：%r' % (i, e))
ck(ok, '10 页逐页切换无异常')

# ── ⑨ §290：切进来就把「建筑类型」填好，↻ 刷新按钮已删除 ──
app.nb.select(6)
for _ in range(8):
    app.update()
_vals = list(app.mv_type.cget('values'))
ck(len(_vals) > 0, '切到地图页自动填好建筑类型 %d 项（不用点刷新）' % len(_vals))
ck(len(app.mv_unit.cget('values')) > 0,
   '单位下拉也填好了 %d 项' % len(app.mv_unit.cget('values')))
ck(len(app.mv_house.cget('values')) > 0,
   '所属方下拉 %d 项' % len(app.mv_house.cget('values')))
# 只查**地图页**这几张卡里还有没有 ↻（别处窗口的刷新按钮不算）
_refresh = []
for _t, _body in sections:
    for _row in _body.winfo_children():
        for _c in _row.winfo_children():
            try:
                if _c.cget('text') == '↻':
                    _refresh.append(_c)
            except Exception:
                pass
ck(not _refresh, '「↻ 刷新」按钮已从地图页删除')
_src = ui_source()
ck('def _mv_ensure_types' in _src, '切页自动填充入口 _mv_ensure_types 在')

app.destroy()
print('\n结果：%d 通过 / %d 失败' % (len(PASS), len(FAIL)))
if FAIL:
    for f in FAIL:
        print('  失败：', f)
sys.exit(1 if FAIL else 0)
