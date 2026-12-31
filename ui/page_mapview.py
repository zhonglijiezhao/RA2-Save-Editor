# -*- coding: utf-8 -*-
"""地图页（原 `App.mapview`）

★2026-10-28（审查 P2-8）：`App` 原来 8400 行、222 个方法，是典型的 God Class。
  这里按"页"切开，**方法体一行没改** —— 用 mixin 而不是把 `self` 换成 `self.app`，
  所以 `self.xxx` 照旧指向同一个 App 实例，行为零变化。
  边界 = 原来 `_tab_xxx()` 那整段（含它引用的私有辅助方法）。
"""
# ★2026-11-06（审核 §3.3）：静默异常统一记账（绝不抛、默认只记内存）。
#   本文件里原来的 `except ...: pass` 已换成 `_swallow()` —— 行为完全不变，
#   但被吞掉的东西会进 diag 缓冲区，随错误日志/退出时落盘，排障不再靠猜。
try:
    from diag import swallow as _swallow
except Exception:                    # diag 不可达（极端情况）⇒ 退化成原来的 pass
    try:
        from core.diag import swallow as _swallow
    except Exception:
        def _swallow(*a, **k):
            pass
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, 'core')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from editor_core import SaveDoc
from ui.msg import filedialog
from ui.msg import messagebox
from tkinter import ttk
from ui.const import UNIT_HOUSE_INHERIT
from ui.const import UNIT_VET_CHOICES
import json
import os
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
import ui_theme
_HERE = _ROOT


class _MvBgCancelled(Exception):
    """后台地图预加载被作废（换档/手动选图/新预加载）⇒ 立即中止计算退出，不再白跑抢 GIL。"""


class MapViewPage(object):
    def _tab_mapview(self, nb):
        f = ttk.Frame(nb, padding=8)
        _ph = ui_theme.page_header(f, '地图 · 选位', '地图只读；拖放 / 移动单位与建筑')
        _ph.pack(fill='x', padx=2, pady=(2, 8))
        # 「规则来源」是全局信息（不是某张卡的操作）⇒ 固定挂在页头右侧常显，
        #   免得挤占本来就只有 ~620px 的卡内宽度
        self.mv_urule = tk.Label(_ph, text='', bg=ui_theme.T['canvas'],
                                 fg=ui_theme.T['muted'], font=(ui_theme.FONT_UI, 8))
        self.mv_urule.pack(side='right', padx=(0, 10))
        _note, self._note_btn_mapview = ui_theme.note_box(f, _ph)
        self._note_box_mapview = _note          # 折叠说明的容器（默认不 pack）
        ttk.Label(_note, text='真实地形图（TMP，与游戏/地编同源）+ 落位判定　★安全闸：以不变量判定「存档 ↔ 地图」是否同一张图'
                          '——主判据是「地图 [Map] Size == 存档自带尺寸」（存档固定头部 0x348E 的 (W,H)），'
                          '与建筑是否被摧毁无关（后期档建筑大量被毁也照常匹配）；'
                          '建筑重合率只作参考提示，不参与放行。尺寸读不出时才退化为「建筑是否都在图上」。',
                  foreground=ui_theme.T['ink_2'], wraplength=700, justify='left').pack(anchor='w')
        self.mv_warn = ttk.Label(
            _note, text='⚠ 只要地图尺寸与存档尺寸一致，本工具就认定是同一张图 —— 动手改之前请先备份存档'
                        '（点右边「备份存档」一键搞定；改完也建议先另存为新文件再进游戏验证）。',
            foreground=ui_theme.T['danger'], wraplength=700, justify='left')
        self.mv_warn.pack(anchor='w', pady=(4, 0))
        # ★§SOV11：定位行的用法（放在说明里，页面上只留控件，不再多占一行）
        ttk.Label(_note,
                  text='定位：在「视图」里给「路径点」填号（或从下拉选）→「跳到点」，选中那一格并居中；'
                       'X / Y 框按回车也可跳到指定格。在地图上点任意一格，坐标会回填到 X / Y；'
                       '拖远了点「居中」回到当前格。'
                       '滚轮直接缩放（以指针所在格为锚点），右键按住拖动平移画面。\n'
                       '✏ 写到 X/Y：把「路径点」框里那号路径点**改到** X / Y 的坐标 —— 只写存档'
                       '（原地 4 字节、长度不变、可再改回来），.map 一律不动。'
                       '改完若地图 [Waypoints] 里同号在别处，图上会在**存档实际位置**多画一个橙圈，'
                       '标签写成「号*」，表示"地图与存档不一致，以存档为准"。',
                  foreground=ui_theme.T['ink_2'], wraplength=700,
                  justify='left').pack(anchor='w', pady=(4, 0))
        # ★§SOV12：单元标记（CellTag 挂接点）的用法
        ttk.Label(_note,
                  text='地图显示：真图默认画出单位+建筑（按所属方本局实际颜色换色）、树/石与覆盖物。'
                       '路径点**以存档为准**（引擎读档走存档；标记仿地编 FinalAlert 2）：绿椭圆 + 绿旗 + '
                       '蓝底黄字编号牌 = 存档里的号、画在存档坐标；'
                       '橙外圈 +「号*」= 地图 [Waypoints] 里同号坐标不同（两边不一致，看绿旗）；'
                       '灰旗灰牌 = 只有地图有、存档里没有的号。\n'
                       '单元标记（CellTag 挂接点）：默认开，同一个 CellTag 的格子画成同色。'
                       '**左键按住绿圈黄叉直接拖到新格子松手**即可移动（只把该格的挂接键挪过去，'
                       'CellTag 挂接总数不变、长度不变；目标格已有标记时不落）。'
                       '删除：选中格后按 **Delete** 键直接删该格标记（不弹窗，只改内存、不保存即还原）；'
                       '或**右键单击**格子弹出菜单（可只删某一个 CellTag 的标记；右键按住拖动仍是平移画面）；'
                       '「🧹 删该格标记」按钮会弹确认框；「📋 列出标记…」可双击跳格、多选批量删。'
                       '只改存档、不写 .map —— 从地图重开任务，标记还会回来。',
                  foreground=ui_theme.T['ink_2'], wraplength=700,
                  justify='left').pack(anchor='w', pady=(4, 0))
        ttk.Label(_note,
                  text='放置建筑：引擎原生建造（由引擎自己造，有建造动画、模型完整，悬崖 / 水面等不可建'
                       '地形会被引擎拒绝），读档约 1 秒生成；触发时机由「事件」下拉选择。\n'
                       '建筑 / 单位框可直接手动输入：类型 ID（如 AMCV）、中文名（如 灰熊）或英文名都能筛选；'
                       '输入后按回车选定，或点「放置 / 放单位」自动识别。括号里的名字优先取 UIName 去 ra2md.csf 查出的游戏内文本。\n'
                       '修旧楼 = 存档在 Buildup 播完前保存 ⇒ 重载后模型显示不全；'
                       '可删除旧楼后用「放置」重新建造。\n'
                       '图例：红 = 该格已被占 ｜ 深红细线 = 与邻格有高度差（悬崖/斜坡）'
                       '｜ 暗色 = 地图外（边界填充格）。',
                  foreground=ui_theme.T['ink_2'], wraplength=700, justify='left').pack(anchor='w', pady=(4, 0))
        ttk.Label(_note,
                  text='★ 开档后地图会在后台自动预加载；改完会提示另存为新文件，进游戏前请先备份。',
                  foreground=ui_theme.T['ink_2'], wraplength=700, justify='left').pack(anchor='w', pady=(4, 0))
        # ★§289：原来 7 行散控件（30+ 个控件挤一页，多个按钮被窗口右缘切掉）
        #   ⇒ 四张「横条式分区」：地图 / 视图 / 放置 / 选中格。
        #   section() 的标题在左侧竖列 ⇒ 分组只多吃 4 条 3px 色条，不像四张普通卡片
        #   那样各多一行标题。低频操作（修旧楼 3 个 / 刷单位 / 学习模板 / 模板库 / 规则目录）
        #   收进两个 ▾ 菜单 —— 和触发页「更多 ▾」同一个口径。
        SUF = 'Surface.TFrame'          # 卡片内：白底
        LB = 'Surface.TLabel'
        MU = 'Muted.TLabel'
        SM = (ui_theme.FONT_UI, 8)
        PAD = 4                          # 同行控件间距；工作区只有 ~740px，别调大

        # ── ① 地图：选图 / 匹配 / 备份 ＋ 地形数据源与剧场 ──
        _s, b1 = ui_theme.section(f, '地图', '只读')

        r = ttk.Frame(b1, style=SUF)
        r.pack(fill='x')
        ttk.Button(r, text='选择地图…', command=self.mv_choose).pack(side='left')
        ttk.Button(r, text='自动匹配', command=self.mv_auto).pack(side='left', padx=(PAD, 0))
        # ★2026-12-26（玩家：「用地编打开这个选项 删除」）：按钮已移除
        #   （fa2_open/_fa2_launcher 方法链保留，以后想恢复直接再 pack 一个按钮）。
        ttk.Button(r, text='备份存档', command=self.mv_backup).pack(side='left', padx=(PAD, 0))
        # ★2026-12-31 玩家要求（二次调整）：覆盖物/地形对象编辑**单行**直接放在本行
        #   「备份存档」右侧到 mv_lbl 之间的空白（蓝框位置），不再单独占两行 section。
        #   宽度不够时自动把低频项收进「更多 ▾」（见 _mv_reflow_terr_inline）。
        ttk.Style(self).configure('MvInline.TButton', padding=(6, 1))
        from ui.terrain_edit_dlg import TerrainOverlayPanel
        self.terr_panel = TerrainOverlayPanel(r, self)
        self.terr_panel.pack(side='left', padx=(10, 0))
        # ★2026-12-26（玩家「菜单要缩小、地图显示要加大」）：地形数据源 / 剧场
        #   原来独占一行 ⇒ **挪到「视图」区第二行**（那行只占 316/628，放得下；
        #   语义也更对：它俩是渲染参数，属于视图）。
        #   ★★§280：地图／地图+存档补格／存档
        #   ★2026-12-26（玩家定）：**默认「存档」**（运行时真实地形，读档后的改动都在）。
        #   有 .MAP 时剧场仍按 .MAP 的 [Basic] Theater（存档里没有剧场字段，真图 TMP 靠它选文件）。
        self.mv_terr_src = tk.StringVar(value='存档')
        self.mv_theater_var = tk.StringVar(value='TEMPERATE')
        # 地图状态（自检断言 app.mv_lbl 文本里有「存档」/「地图」）
        # ★2026-12-26（玩家「全屏下菜单向右排列」）：状态靠行尾（side='right'），
        #   全屏时左边是操作按钮、右边是地图状态，不留一大块空白。
        self.mv_lbl = ttk.Label(r, text='未加载地图', style=MU)
        self.mv_lbl.pack(side='right', padx=(8, 0))
        r.bind('<Configure>', self._mv_reflow_terr_inline, add='+')
        self.mv_lbl.bind('<Configure>', self._mv_reflow_terr_inline, add='+')
        self.after_idle(self._mv_reflow_terr_inline)
        # 兼容旧代码/自检：`mv_src_save` 由下拉派生（True ⇔ 档位 = "存档"），不再单独占界面
        self.mv_src_save = tk.BooleanVar(value=True)
        self.mv_src_save.trace_add('write', self._mv_on_src_save)

        # ── ② 视图：全部平铺成一行（缩放/适应窗口/覆盖物/数据源/剧场/重绘按钮均按玩家要求撤下）──
        _s, b2 = ui_theme.section(f, '视图')

        self.mv_grid = tk.BooleanVar(value=True)
        self.mv_true = tk.BooleanVar(value=True)
        self.mv_rot_kind = tk.IntVar(value=0)
        self._cb_mv_rot = None
        self.mv_ovl = tk.BooleanVar(value=True)
        # 底层显示变量保持默认 True（地图绘制层读 .get()）
        self.mv_wp = tk.BooleanVar(value=True)
        self.mv_marks = tk.BooleanVar(value=True)
        self.mv_units = tk.BooleanVar(value=True)
        self.mv_terr = tk.BooleanVar(value=True)
        self._mv_terr_explicit = False
        # 数据源下拉撤下，但保留 trace（代码里 mv_terr_src.set() 仍走原有刷新回调）
        self.mv_terr_src.trace_add('write', self._mv_on_terr_src)

        # ★2026-12-31 玩家要求：删掉右侧「存档/剧场/重绘」，剩下的选项一排放下。
        r = ttk.Frame(b2, style=SUF)
        r.pack(fill='x')
        ttk.Button(r, text='📋 列出标记…',
                   command=self.mv_list_markers).pack(side='left', padx=(0, 0))
        ttk.Button(r, text='🧹 删该格标记',
                   command=self.mv_delete_markers).pack(side='left', padx=(8, 10))
        # ★2026-12-31（玩家「在地图选位页面加入添加单元标记功能」）：
        #   和「删该格标记」成对——把当前选中格挂到某个已有 CellTag（标签/触发）上。
        ttk.Button(r, text='＋ 添加标记',
                   command=self.mv_add_marker).pack(side='left', padx=(0, 10))
        # ★2026-12-31 玩家要求：删除「定位」标签与「跳到格」按钮。
        #   X/Y 输入框保留（按回车仍可跳格，且「✏ 写到X/Y」读取 X/Y 坐标；点地图格子也会回填）。
        self.mv_gx = tk.StringVar()
        self._e_mv_gx = ttk.Entry(r, textvariable=self.mv_gx, width=4)
        ttk.Label(r, text='X', style=MU, font=SM).pack(side='left', padx=(0, 0))
        self._e_mv_gx.pack(side='left', padx=(2, 0))
        self.mv_gy = tk.StringVar()
        self._e_mv_gy = ttk.Entry(r, textvariable=self.mv_gy, width=4)
        ttk.Label(r, text='Y', style=MU, font=SM).pack(side='left', padx=(6, 0))
        self._e_mv_gy.pack(side='left', padx=(2, 0))
        for _e in (self._e_mv_gx, self._e_mv_gy):
            _e.bind('<Return>', lambda e: self.mv_goto_xy())
        ttk.Label(r, text='路径点', style=LB).pack(side='left', padx=(10, 0))
        self.mv_gwp = tk.StringVar()
        # 可键入号，也能从下拉挑（下拉项 = 本图 [Waypoints] ∪ 存档里有的号）
        self._cb_mv_gwp = ttk.Combobox(r, textvariable=self.mv_gwp, width=6)
        self._cb_mv_gwp.pack(side='left', padx=(4, 0))
        self._cb_mv_gwp.bind('<Return>', lambda e: self.mv_goto_wp())
        self._cb_mv_gwp.bind('<<ComboboxSelected>>', lambda e: self.mv_goto_wp())
        ttk.Button(r, text='跳到点', width=7,
                   command=self.mv_goto_wp).pack(side='left', padx=(4, 0))
        # ★★§SOV13（2026-11-04 玩家：「改路径点坐标这个功能可以做」）：
        #   把「路径点」框里那号改到 X / Y 框的坐标（只写存档的路径点表）。
        ttk.Button(r, text='✏ 写到X/Y', width=10,
                   command=self.mv_set_wp_xy).pack(side='left', padx=(4, 0))
        # ★★§SOV38（2026-11-05 玩家：「在地图选位页面增加新建路径点功能」）：
        #   「写到X/Y」要求先有号；想**凭空造一个新号**（比如给行为 108 的箱子找个落点）
        #   就得自己猜哪个号没被占。这个按钮自动挑空号，或者在「路径点」框里指定号。
        ttk.Button(r, text='＋ 新建点', width=9,
                   command=self.mv_new_wp).pack(side='left', padx=(4, 0))
        ttk.Button(r, text='居中', width=6,
                   command=self.mv_center_sel).pack(side='left', padx=(6, 0))

        # ── ③ 放置：建筑（引擎原生建造）/ 单位（都作用于选中格）──
        _s, b3 = ui_theme.section(f, '放置', '作用于选中格')

        r = ttk.Frame(b3, style=SUF)
        r.pack(fill='x')
        ttk.Label(r, text='建筑', style=LB).pack(side='left')
        # ★§290：类型列表改成"切到本页就填好"（见 _mv_ensure_types），
        #   原来那个 ↻ 刷新按钮去掉了；combo 相应加宽补回空间
        # ★2026-12-27：允许手动输入（ID / 中文名 / 英文名），KeyRelease 动态过滤候选
        self.mv_type = ttk.Combobox(r, width=19)
        self.mv_type.pack(side='left', padx=(5, 0))
        self.mv_type.bind('<KeyRelease>',
                          lambda e: self._on_place_combo_key(e, 'bld'))
        self.mv_type.bind('<<ComboboxSelected>>',
                          lambda e: self._on_place_combo_pick('bld'))
        self.mv_type.bind('<Return>',
                          lambda e: self._commit_place_combo('bld'))
        ttk.Label(r, text='所属', style=LB).pack(side='left', padx=(6, 0))
        # ★2026-10-17：写建筑记录载荷 +336/+544 的 House 键
        self.mv_house = ttk.Combobox(r, width=13, state='readonly')
        self.mv_house.pack(side='left', padx=(5, 0))
        # ★2026-12-30（玩家定案）：点「放置」把模型粘到鼠标上，单击/双击地面放，右键/Esc 收回
        self.btn_bld_arm = ttk.Button(r, text='放置', width=5,
                                      command=lambda: self.mv_arm_place('bld'))
        self.btn_bld_arm.pack(side='left', padx=(8, 0))
        ttk.Button(r, text='删除建筑',
                   command=self.mv_delete).pack(side='left', padx=(4, 0))
        ttk.Button(r, text='改所属方',
                   command=self.mv_set_owner).pack(side='left', padx=(4, 0))
        # ★2026-12-31（玩家「地图选位页面 流逝时间1秒 补动画 通电 断电 查断电 … 这些功能删除」）：
        #   建筑行撤下「事件」下拉（流逝时间 1 秒）与 补动画/通电/断电/查断电（内联 + 「方式 ▾」菜单项全撤）。
        #   `mv_ev` / `_mv_ev_var` 保留为**不 pack 的隐藏控件**，默认「流逝时间 1 秒」——
        #   放置建筑触发参数（page_gift.py 的 `self.mv_ev.get()`）与内部方法链照旧可用。
        self._mv_ev_var = tk.StringVar(value='流逝时间 1 秒')
        _mb3 = ttk.Menubutton(r, text='方式 ▾', style='Ghost.TButton')
        _m3 = tk.Menu(_mb3, tearoff=0)
        _mb3['menu'] = _m3
        _mb3.pack(side='right', padx=(6, 0))

        self._mv_mode_inline = None
        self.mv_ev = ttk.Combobox(b3, width=12, state='readonly',
                                  values=('流逝时间 1 秒', '任何事件(立即)', '流逝时间 5 秒'))
        self.mv_ev.current(0)                       # ★默认 1 秒（不 pack，不显示）
        self.mv_ev.bind('<<ComboboxSelected>>',
                        lambda e: self._mv_ev_var.set(self.mv_ev.get()))
        self._mv_ev_var.trace_add('write',
                                  lambda *a: self.mv_ev.set(self._mv_ev_var.get()))
        st_obj = ttk.Style(self)
        st_obj.configure('MvInline.TButton', padding=(6, 1))

        # 「方式 ▾」菜单只留立即放置入口；方法链 mv_add_anim/mv_set_power/mv_scan_power 保留不删。
        _m3.add_command(label='⚡ 立即放到选中格（引擎原生建造，不挂鼠标）', command=self.mv_place)

        r = ttk.Frame(b3, style=SUF)
        r.pack(fill='x', pady=(4, 0))
        ttk.Label(r, text='单位', style=LB).pack(side='left')
        self.mv_unit = ttk.Combobox(r, width=10)
        self.mv_unit.pack(side='left', padx=(5, 0))
        self.mv_unit.bind('<KeyRelease>',
                          lambda e: self._on_place_combo_key(e, 'unit'))
        self.mv_unit.bind('<<ComboboxSelected>>', self._on_unit_combo_selected)
        self.mv_unit.bind('<Return>',
                          lambda e: self._commit_place_combo('unit'))
        # ★2026-10-17：单位所属方（写记录 +352/+560 的 House 键）—— 默认沿用模板
        ttk.Label(r, text='所属', style=LB).pack(side='left', padx=(5, 0))
        self.mv_u_house = ttk.Combobox(r, width=10, state='readonly',
                                       values=(UNIT_HOUSE_INHERIT,))
        self.mv_u_house.current(0)
        self.mv_u_house.pack(side='left', padx=(5, 0))
        # ★2026-10-18：等级**只由 +0x150 决定**（+0x164 绝对不能碰）；默认「新兵」
        ttk.Label(r, text='等级', style=LB).pack(side='left', padx=(5, 0))
        self.mv_u_vet = ttk.Combobox(r, width=4, state='readonly',
                                     values=UNIT_VET_CHOICES)
        self.mv_u_vet.current(1)
        self.mv_u_vet.pack(side='left', padx=(5, 0))
        self.btn_u_arm = ttk.Button(r, text='放单位', width=5,
                                    command=lambda: self.mv_arm_place('unit'))
        self.btn_u_arm.pack(side='left', padx=(6, 0))
        # ★2026-12-30 地编式连刷：鼠标带半透明模型预览走，左键点哪放哪，右键/Esc 结束
        self.btn_brush = ttk.Button(r, text='连刷', width=5, command=self.mv_toggle_brush)
        self.btn_brush.pack(side='left', padx=(4, 0))
        # ★★§252：默认**不挪位** —— 你选中哪格就放哪格
        self.mv_u_nudge = tk.BooleanVar(value=False)
        ttk.Checkbutton(r, text='挪平地', variable=self.mv_u_nudge,
                        style='Surface.TCheckbutton').pack(side='left', padx=(5, 0))
        # ★2026-12-31 玩家要求：「删除该格单位」从底部「选中格」区挪到单位行
        #   （文字与同行「删除建筑」风格一致不带 emoji；「更多 ▾」菜单/平铺组排在它后面 pack，
        #     宽度不够时优先保证本按钮全文可见）
        ttk.Button(r, text='删除该格单位', style='MvInline.TButton',
                   command=self.mv_delete_units).pack(side='left', padx=(4, 0))
        # ★§216：单位模板库（学习/查看）收进菜单；「刷单位」已按玩家要求从界面删除
        #   （回调 `mv_spawn_team` 方法链保留）。
        _mb = ttk.Menubutton(r, text='更多 ▾', style='Ghost.TButton')
        _m = tk.Menu(_mb, tearoff=0)
        _m.add_command(label='📚 学习模板（从本档学）', command=self.mv_learn_sig)
        _m.add_command(label='模板库…', command=self.mv_show_sig)
        _m.add_command(label='规则目录…', command=self.mv_pick_rules)
        _m.add_command(label='🖌 鼠标带模型连刷（左键放 / Esc 停）',
                       command=self.mv_toggle_brush)
        _m.add_command(label='⚡ 立即放到当前选中格（不挂鼠标）',
                       command=lambda: self.mv_putunit())
        _m.add_command(label='🧹 清除地图上的放置标记',
                       command=self._mv_clear_placed_marks)
        # ★2026-12-26（玩家「全屏下菜单向右排列」）：低频菜单按钮靠行尾
        _mb['menu'] = _m
        _mb.pack(side='right', padx=(5, 0))

        # 单位行「更多 ▾」内联版：宽屏直接平铺在右侧，窄屏收回「更多 ▾」
        inline_u = ttk.Frame(r, style=SUF)
        self._mv_more_inline = inline_u
        st_obj.configure('MvInline.TButton', padding=(6, 1))
        for _txt, _tip_txt, _cmd in (
                ('学习模板', '学习模板（从本档学）', self.mv_learn_sig),
                ('模板库…', '查看单位模板库', self.mv_show_sig),
                ('规则目录…', '选择规则目录', self.mv_pick_rules)):
            _b = ttk.Button(inline_u, text=_txt, command=_cmd, style='MvInline.TButton')
            _b.pack(side='left', padx=(0, 4))
            self._mv_attach_tip(_b, _tip_txt)

        # 赠送行已从界面撤下（2026-12-31 玩家要求），仅初始化底层兼容变量
        self._gift_build_into_map(b3, SUF, LB, MU)

        # 自适应展开/收起（右侧空白够宽就平铺，不够宽才收进二级菜单）
        self._mv_inline_mode_on = None
        self._mv_inline_more_on = None
        self._mv_inline_gift_on = None
        for _inl in (self._mv_mode_inline, self._mv_more_inline):
            if _inl is not None:
                _inl.master.bind('<Configure>', self._mv_reflow_actions, add='+')
        self.after_idle(self._mv_reflow_actions)

        # ★2026-12-31（玩家要求）：原「④ 选中格」整区撤下 ——
        #   复制该格 / 粘贴到此格 / 把源格单位移到此格 从界面删除；
        #   删除该格单位 已挪到上方「单位」行。
        #   底层方法链 mv_copy_units/mv_paste_units/mv_move_units 保留（内部会写
        #   `mv_clip_lbl.config(...)`），故保留**不 pack** 的兼容标签与剪贴板变量。
        self.mv_clip = None
        self.mv_clip_lbl = ttk.Label(b3, text='剪贴板：空', style=MU)
        # 覆盖物/树面板已并入上方「地图」行右侧（terr_panel），此处不再单独占行。

        cw = ttk.Frame(f)
        cw.pack(fill='both', expand=True, pady=(6, 4))
        self.mv_canvas = tk.Canvas(cw, bg=ui_theme.MAP['canvas'], highlightthickness=0)
        # ★§286：画布是深色，用专用深色滚动条（原来浅色 thumb 贴在深底上分不清）
        vs = ttk.Scrollbar(cw, orient='vertical', command=self.mv_canvas.yview,
                           style='Map.Vertical.TScrollbar')
        hs = ttk.Scrollbar(cw, orient='horizontal', command=self.mv_canvas.xview,
                           style='Map.Horizontal.TScrollbar')
        self.mv_canvas.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
        self.mv_canvas.grid(row=0, column=0, sticky='nsew')
        vs.grid(row=0, column=1, sticky='ns')
        hs.grid(row=1, column=0, sticky='ew')
        cw.rowconfigure(0, weight=1)
        cw.columnconfigure(0, weight=1)
        # ★2026-12-27 地编式左键拖拽：按下即选中，按住不放拖到目标格松手放下（>6px 才算拖）；
        #   单击（未超阈值松开）行为与旧 `mv_click` 完全一致，双击选项窗照旧。
        self.mv_canvas.bind('<Button-1>', self._mv_left_press)
        self.mv_canvas.bind('<B1-Motion>', self._mv_left_motion)
        self.mv_canvas.bind('<ButtonRelease-1>', self._mv_left_release)
        # ★2026-12-27：双击地图上的建筑/单位 → 弹出地编同款「选项」窗口（所属方/生命/面向等）
        # ★2026-12-31（玩家反馈「双击半天不弹 / 单击移动时又弹」）：
        #   **不再绑定 Tk `<Double-1>`**。系统双击判定（默认 500ms + 4px 矩形）又严又容易误判：
        #   一旦匹配 `<Double-1>`，第二次按下就不发 `<Button-1>`，但 `<B1-Motion>`/`<ButtonRelease-1>`
        #   照发，拖拽状态与弹窗互相抢。现在所有左键都走 press/motion/release 三段，
        #   由 `_mv_left_release` 统一裁决「双击弹窗」还是「拖拽移动」。
        # ★2026-12-25（玩家要求）：鼠标滚轮缩放地图 + 右键拖动平移画面
        self.mv_canvas.bind('<MouseWheel>', self._mv_wheel)      # Windows / macOS
        self.mv_canvas.bind('<Button-4>', self._mv_wheel)        # X11 上滚
        self.mv_canvas.bind('<Button-5>', self._mv_wheel)        # X11 下滚
        self.mv_canvas.bind('<ButtonPress-3>', self._mv_drag_start)
        self.mv_canvas.bind('<B3-Motion>', self._mv_drag_move)
        self.mv_canvas.bind('<ButtonRelease-3>', self._mv_drag_end)
        # ★2026-12-29：Delete 键删当前选中格的单元标记（只改内存，不保存即还原）
        self.mv_canvas.bind('<Delete>', self._mv_on_delete_key)
        # 连刷：移动跟随幽灵预览（add='+' 不覆盖任何原绑定）；Esc 随时结束连刷
        self.mv_canvas.bind('<Motion>', self._mv_brush_motion, add='+')
        self.mv_canvas.bind('<Escape>', self._mv_brush_esc, add='+')
        try:
            self.bind('<Escape>', self._mv_brush_esc, add='+')
        except Exception:
            _swallow()

        self.mv_info = ttk.Label(f, text='', foreground=ui_theme.T['ink'], justify='left',
                                 wraplength=700)   # ★§289：原来 980 > 工作区 722 ⇒ 被裁
        self.mv_info.pack(anchor='w')
        # ★2026-12-26（玩家「菜单要缩小、地图显示要加大」）：耗能/工作状态标签
        #   原来在「放置」区建筑行里（文案可长达 60 字，如「发电建筑（不适用）· 残兵约 N」），
        #   那一行只有 628px ⇒ 必然撑爆 ⇒ **移到画布下方的信息栏**（宽 700px，放得下）。
        #   控件名不变（mv_power_lbl），_ui_ev387_power 的断言照旧成立。
        self.mv_power_lbl = ttk.Label(f, text='', style=MU, anchor='w',
                                      justify='left', wraplength=700)
        self.mv_power_lbl.pack(anchor='w', pady=(2, 0))

        # ★2026-12-30：原赠送页的黑色日志框搬到这里（放/刷/赠送/改所属方等都会写它），
        #   收进默认折叠的「操作日志」面板，不占画布高度；_gift_log 等老方法照旧用 self.gift_out。
        _pl, _pb, _pt = ui_theme.collapse_panel(
            f, '操作日志', '放置 / 赠送 / 改所属方 / 动画修复记录')
        _pl.pack(fill='x', pady=(2, 0))
        self.gift_out = tk.Text(_pb, height=7, bg=ui_theme.MAP['terminal'],
                                fg=ui_theme.MAP['terminal_text'],
                                insertbackground=ui_theme.MAP['terminal_text'])
        self.gift_out.pack(fill='both', expand=True, pady=(2, 0))

        self.mv_state = {'mp': None, 'ok': False, 'scale': 1, 'img': None,
                         'blds': [], 'occ': {}, 'sel': None, 'path': None,
                         'gdata': None, 'wpdata': None, 'udata': None, 'bdata': None,
                         'marks': None, 'canv': None, 'last_disp': None,
                         'ortho': None, 'size0': None}
        # 后台地图预加载状态（线程只把结果塞进 self.q，一切 mv_state/Tk 写入都在主线程）
        self._mv_bg = None
        self._mv_bg_gen = 0
        self._mv_vfs_lock = threading.Lock()
        self._mv_present_ticket = 0
        # ★2026-12-30 防「最大化花屏」：窗口尺寸活动让路时间戳（主线程写、后台只读普通 float）
        self._mv_last_root_cfg = 0.0
        self._mv_bg_yield_until = 0.0
        self._mv_bg_sched_token = None
        self.bind('<Configure>', self._on_root_cfg_for_mv, add='+')
        return f

    def _mv_reset(self, lazy=False):
        """重置地图页。`lazy=True` ⇒ **只准备好，不渲染**（开档时用，切页再画，§272）。"""
        # 换档 ⇒ 正在手持放置（单位/建筑/覆盖物）必须先收回鼠标（旧档类型/旧档格子都作废）
        try:
            if (getattr(self, '_mv_brush_st', None) or {}).get('on'):
                self._mv_brush_stop('换档', flush_pending=False)
        except Exception:
            _swallow()
        # 换档 ⇒ 内嵌「覆盖物/树」面板的两个类型下拉框立刻按新档重填
        try:
            if getattr(self, 'terr_panel', None) is not None:
                self.terr_panel.on_doc_changed(self.doc)
        except Exception:
            _swallow()
        # 换档/复位 ⇒ 作废待执行的地形局部刷新与真图底图缓存，防旧档像素贴到新档
        try:
            self._mv_cancel_terrain_job()
        except Exception:
            _swallow()
        st = getattr(self, 'mv_state', None)
        if st is not None:
            st['tm_buf1x'] = None
            st['tm_ctx'] = None
        if st is None:
            return
        # ★§290：换档 ⇒ 建筑类型列表要重填；如果玩家当前就停在本页（不会有切页事件），
        #   用 after_idle 立刻补上，免得下拉里还留着上一份档的类型
        self._mv_types_loaded = False
        self._mv_l_press = None
        self._mv_last_click = None       # 手动双击判定的上一次单击记录（换档清空）
        self._mv_fp_memo = None          # 换档/换 mod ⇒ 地基尺寸缓存作废
        # ★换档/复位 ⇒ 作废还在跑的后台预加载与等待轮询
        self._mv_bg_gen = getattr(self, '_mv_bg_gen', 0) + 1
        self._mv_bg = None
        self._mv_present_ticket = getattr(self, '_mv_present_ticket', 0) + 1
        try:
            if self._on_map_tab():
                self.after_idle(self._mv_ensure_types)
        except Exception:
            _swallow()
        p = getattr(getattr(self.doc, '_map', None), 'path', st.get('path')) if self.doc else None
        st.update({'mp': None, 'ok': False, 'img': None, 'blds': [],
                   'occ': {}, 'sel': None, 'path': p, 'gdata': None, 'dims': None,
                   'wpdata': None, 'udata': None, 'bdata': None, 'canv': None, 'marks': None,
                   'last_disp': None, 'ortho': None, 'size0': None})
        self.mv_canvas.delete('all')
        self.mv_info.config(text='')
        if self.doc and not (p and os.path.exists(p)):
            # ★§285：没有 .MAP ⇒ 地形来自存档；同样推迟到切页时再渲染
            st['path'] = None
            if lazy:
                self.mv_deferred = True
                self._mv_defer_path = None
                try:
                    self.mv_lbl.config(text='没有 .MAP ｜ 切到本页时用**存档**画地形',
                                       foreground=ui_theme.T['warn'])
                except Exception:
                    _swallow()
            else:
                try:
                    self.mv_load(None)
                except Exception:
                    _swallow()
            return
        if self.doc and p and os.path.exists(p):
            if lazy:
                # ★§272：**连地图解析也推迟** —— `parse_map()` 对任务图要 10.3 秒，
                #   开档时解析等于白等（玩家多半先看触发表/单位）。
                st['path'] = p
                st['ok'] = False
                self.mv_deferred = True
                self._mv_defer_path = p
                self.mv_lbl.config(text='%s（切到本页再解析渲染，开档更快）'
                                        % os.path.basename(p), foreground=ui_theme.T['muted'])
            else:
                self.mv_load(p)
        else:
            self.mv_lbl.config(text='未加载地图 · 网格模式可点选'
                                   + self._mv_ready_text(),
                               foreground=ui_theme.T['muted'])
            if self.doc:
                self.mv_fit()          # 无地图 ⇒ 画坐标网格

    # ====================================================================== #
    #  ★2026-12-30 开档后后台预加载地图
    #    （玩家：「在打开存档后 就后台加载地图选位的地图，而不是点了地图选位再加载」）
    #    原则：
    #      ① 后台 daemon 线程只做纯 Python 计算（读 doc / MIX / TMP / SHP、render_true_map），
    #         **绝不触碰任何 Tk 控件或 Variable**，也**不写 self.mv_state**；
    #      ② 算完把数据包塞进常驻队列 `self.q`，由 `_poll()` 在主线程消费：
    #         生成 PhotoImage（PPM 法 ~0.5s）并填好 mv_state；
    #      ③ 玩家若已在地图页 ⇒ 立刻贴上画布；还没切过去 ⇒ 切页时直接贴图（0 解析 0 重算）；
    #      ④ 若玩家比后台快先切到了地图页 ⇒ 提示并轮询等后台好了自动上屏；
    #         后台若失败 ⇒ 回退原来的切页同步 mv_load（与旧版行为一致）。
    # ====================================================================== #
    def _on_map_tab(self):
        try:
            return self.nb.select() == str(getattr(self, '_pg_map', ''))
        except Exception:
            return False

    def _on_root_cfg_for_mv(self, ev):
        """根窗口 `<Configure>`（最大化/还原/拖拽改尺寸）：通知后台预加载主动让路。

        ⚠ 子控件的 `<Configure>` 也会沿 bindtags 冒泡到根窗口 ⇒ 只认 `ev.widget is self`。
        """
        try:
            if ev is not None and getattr(ev, 'widget', None) is not self:
                return
        except Exception:
            return
        now = time.time()
        self._mv_last_root_cfg = now
        # 让路窗口拉到 1.0s：覆盖最大化动画及随后的 tree_fit 延迟列宽重算（after 链），
        # 期间后台一直睡，主线程独享 GIL 一口气把重排+重绘画完
        self._mv_bg_yield_until = max(getattr(self, '_mv_bg_yield_until', 0.0), now + 1.0)

    def _mv_bg_yield_cb(self, gen):
        """后台渲染线程的让路/取消钩子（在后台线程里被 `render_true_map` 定期调用）。"""
        if gen != getattr(self, '_mv_bg_gen', 0):
            raise _MvBgCancelled()
        now = time.time()
        until = getattr(self, '_mv_bg_yield_until', 0.0)
        if now < until:
            # 窗口正在最大化/resize 或开档步骤进行中：睡到让路期结束（彻底不占 GIL）
            end = min(until, now + 2.0)
            while time.time() < end:
                time.sleep(0.025)
                if gen != getattr(self, '_mv_bg_gen', 0):
                    raise _MvBgCancelled()
            return
        # 常规：sleep(0) 主动让出当前 GIL 时间片（微秒级返回，绝不触发 Windows 15ms 时钟粒度，
        # 不会像 sleep(0.0012) 那样每 32 格睡 1.5ms 把后台拖慢好几倍）。
        time.sleep(0)

    def _mv_start_bg_load(self, _retry=0, _token=None, _doc=None):
        """开档步骤全部走完后调用（主线程）：收集 UI 参数快照并启动后台地图预加载线程。

        若玩家刚开档就最大化（最近 0.9s 内窗口尺寸还在变），延后到窗口稳定后再起线程，
        让最大化的重排/重绘在没有任何后台 CPU/GIL 争抢的环境下瞬间完成。
        """
        if _token is not None:
            if (_token is not getattr(self, '_mv_bg_sched_token', None)
                    or _doc is not self.doc):
                return
        else:
            _token = object()
            self._mv_bg_sched_token = _token
            _doc = self.doc      # ★规范化：重试 lambda 要传真实 doc，不能把默认参数 None 传下去
        if not self.doc or getattr(self.doc, 'is_vera', False):
            return
        st = getattr(self, 'mv_state', None)
        if st is None or not hasattr(self, 'q'):
            return
        doc = self.doc
        self._mv_bg_gen = getattr(self, '_mv_bg_gen', 0) + 1
        gen = self._mv_bg_gen
        if time.time() - getattr(self, '_mv_last_root_cfg', 0.0) < 0.9:
            self._mv_bg = {'gen': gen, 'doc': doc, 'state': 'loading', 'err': None}
            self.mv_lbl.config(text='后台正在准备地图…', foreground=ui_theme.T['muted'])
            if _retry < 40:
                self.after(500, lambda: self._mv_start_bg_load(
                    _retry=_retry + 1, _token=_token, _doc=_doc))
            return
        # 启动瞬间先给主线程 0.15s 把手头收尾帧画完
        self._mv_bg_yield_until = max(getattr(self, '_mv_bg_yield_until', 0.0),
                                      time.time() + 0.15)
        self.mv_deferred = True
        p = getattr(getattr(doc, '_map', None), 'path', None) or st.get('path')
        if p and not os.path.exists(str(p)):
            p = None
        st['path'] = p
        try:
            params = {
                'gdir': (self.game_dir.get() or '').strip() if hasattr(self, 'game_dir') else '',
                'mode': self._mv_terr_mode(),
                'theater_var': self.mv_theater_var.get() if hasattr(self, 'mv_theater_var') else 'TEMPERATE',
                'mv_theater': getattr(self, 'mv_theater', None),
                'theater_manual': bool(getattr(self, 'mv_theater_manual', False)),
                'draw_ovl': bool(self.mv_ovl.get()) if hasattr(self, 'mv_ovl') else True,
                'draw_tree': self._mv_tree_on(),
                'want_u': bool(self.mv_units.get()) if hasattr(self, 'mv_units') else True,
                'want_true': bool(self.mv_true.get()) if hasattr(self, 'mv_true') else True,
            }
        except Exception:
            params = {'gdir': '', 'mode': 'save', 'theater_var': 'TEMPERATE',
                      'mv_theater': None, 'theater_manual': False,
                      'draw_ovl': True, 'draw_tree': True, 'want_u': True, 'want_true': True}
        self._mv_bg = {'gen': gen, 'doc': doc, 'state': 'loading', 'err': None}
        self.mv_lbl.config(
            text=('后台正在准备地图…' if not p else '%s（后台预加载中…）' % os.path.basename(p)),
            foreground=ui_theme.T['muted'])

        def _run():
            self._mv_bg_worker(gen, doc, p, len(doc.plain), params)

        threading.Thread(target=_run, name='mv-bg-preload', daemon=True).start()

    def _mv_bg_worker(self, gen, doc, path, plain_len, params):
        """后台线程主体：**纯 Python 计算，不碰 Tk / 不改 self.mv_state**。"""
        try:
            # Windows 下把本线程 OS 优先级调低一档，尽量少抢 Tk 主线程响应（失败忽略）
            if sys.platform.startswith('win'):
                try:
                    import ctypes
                    _h = ctypes.windll.kernel32.GetCurrentThread()
                    ctypes.windll.kernel32.SetThreadPriority(_h, -1)  # THREAD_PRIORITY_BELOW_NORMAL
                except Exception:
                    _swallow()

            import map_render as mr
            import tile_render as tr
            ycb = lambda: self._mv_bg_yield_cb(gen)
            ycb()
            gdir = params['gdir']
            vfs = None
            with self._mv_vfs_lock:
                vfs = self._mv_tm_vfs(gdir) if gdir else None

            theater = None
            if path:
                try:
                    theater = mr.parse_map_theater(path)
                    if theater is None:
                        theater = mr.parse_map(path).get('theater')
                except Exception:
                    theater = None
            theater_infer = None
            if not theater and not params['theater_manual']:
                try:
                    _sv0 = doc.terrain_from_save(None)
                    _tiles = {v[0] for v in (_sv0.get('terrain') or {}).values()}
                    _name, _sc = tr.infer_theater(gdir, _tiles, vfs=vfs)
                    if _name:
                        theater = _name
                        theater_infer = _name
                except Exception:
                    theater_infer = None
            if not theater:
                theater = params['mv_theater'] or params['theater_var'] or 'TEMPERATE'

            mode = params['mode']
            if path:
                try:
                    mt = doc.map_match(path)
                except Exception as e:
                    mt = {'ok': False, 'msg': '匹配校验没跑通（不影响使用）：%s' % e}
            else:
                mt = {'ok': False, 'msg': '无 .MAP（地形取自存档）'}

            mp = None
            src = mode
            filled = 0
            map_err = None if path else '没有 .MAP 文件'
            if mode != 'save' and path:
                try:
                    mp = mr.parse_map(path)
                except Exception as e:
                    mp = None
                    map_err = str(e)
            if mp is not None and mode == 'merge':
                try:
                    _sv = doc.terrain_from_save(theater)
                except Exception:
                    _sv = None
                if _sv:
                    _trm = dict(mp['terrain'])
                    for _xy, _v in _sv['terrain'].items():
                        if _xy not in _trm:
                            _trm[_xy] = _v
                            filled += 1
                    mp = dict(mp)
                    mp['terrain'] = _trm
                    mp['size'] = (max(mp['size'][0], _sv['size'][0]),
                                  max(mp['size'][1], _sv['size'][1]))
                    mp['has_terrain'] = True
            ycb()
            if mp is None:
                mp = doc.terrain_from_save(theater)
                src = 'save'
            else:
                mp = dict(mp)
            mp['theater'] = theater
            blds = doc.buildings()
            mp_sz = mp['size']
            cl = doc.coord_limit()
            mp['size'] = mr.canvas_size(mp, blds)
            mp['size'] = (max(mp['size'][0], min(cl[0], 2 * mp_sz[0])),
                          max(mp['size'][1], min(cl[1], 2 * mp_sz[1])))

            # 建筑/单位行（与 _mv_blds / _mv_unit_rows 同结构，但不写共享缓存）
            gk = {}
            for _ in range(40):
                try:
                    # house_keys() 返回 {名字: 键}，这里反成 {键: 名字} 供数字 house 查询
                    gk = {v: k for k, v in (doc.house_keys() or {}).items()}
                except Exception:
                    gk = {}
                if gk or not getattr(doc, '_house_keys_busy', False):
                    break
                time.sleep(0.05)
            # 本局各方实际颜色（读存档 House 对象 RGB，不用 rulesmd 默认 DarkRed）
            hc = {}
            for _nm in (gk.values() if gk else ()):
                try:
                    _rgb = doc.house_rgb(_nm)
                except Exception:
                    _rgb = None
                if _rgb:
                    hc[str(_nm).strip().lower()] = _rgb
            bdata = []
            for b in blds:
                x, y = b.get('x'), b.get('y')
                if x is None or y is None:
                    continue
                h = b.get('house')
                if isinstance(h, int) or (isinstance(h, str) and h.isdigit()):
                    try:
                        h = gk.get(int(h), str(h))
                    except (TypeError, ValueError):
                        h = str(h)
                bdata.append({'x': int(x), 'y': int(y),
                              'type': str(b.get('type') or '?'), 'house': str(h or '')})
            udata = []
            ycb()
            if params['want_true'] and params['want_u']:
                try:
                    for r in (doc.unit_records() or []):
                        x, y = r.get('x'), r.get('y')
                        if x is None or y is None:
                            continue
                        try:
                            facing = int(r.get('facing') or 0) & 0xFFFF
                        except (TypeError, ValueError):
                            facing = 0
                        udata.append({'x': int(x), 'y': int(y),
                                      'type': str(r.get('type') or '?'),
                                      'house': str(r.get('house') or ''),
                                      'class': str(r.get('class') or ''),
                                      'facing': facing})
                except Exception:
                    udata = []
            ovl = None
            trees = None
            try:
                if params['want_true'] and params['draw_ovl']:
                    oc = doc.overlay_cells() or {}
                    if oc:
                        od = doc.overlay_data_cells() or {}
                        ovl = {xy: (t, od.get(xy, 0)) for xy, t in oc.items()}
            except Exception:
                ovl = None
            try:
                if params['want_true'] and params['draw_tree']:
                    trees = [(t.get('x'), t.get('y'), t.get('type'))
                             for t in (doc.terrain_objects() or [])]
            except Exception:
                trees = None

            pack = {
                'plain_len': plain_len, 'path': path, 'theater': theater,
                'theater_infer': theater_infer, 'mt': mt, 'mp': mp, 'blds': blds,
                'src': src, 'filled': filled, 'map_err': map_err,
                'occ': mr.occupancy(blds), 'size0': mr.canvas_size(mp, blds),
                'udata': udata, 'bdata': bdata,
            }
            if params['want_true'] and gdir:
                try:
                    _holder = {}

                    def _bg_layers_cb(w_, h_, b_, c_):
                        c_['base_rgb'] = bytes(b_)
                        _holder['ctx'] = c_

                    w, h, buf, meta = tr.render_true_map(
                        gdir, path or '', vfs=vfs, scale=1, use_level=True, mp=mp,
                        overlays=ovl, terrain_objs=trees,
                        draw_overlays=params['draw_ovl'], draw_trees=params['draw_tree'],
                        units=udata if params['want_u'] else None,
                        buildings=bdata if params['want_u'] else None,
                        draw_entities=params['want_u'], yield_cb=ycb,
                        house_colors=hc, layers_cb=_bg_layers_cb)
                    _ctx = _holder.get('ctx')
                    if _ctx is not None and _ctx.get('w') == w and _ctx.get('h') == h:
                        _ctx['doc_ref'] = doc
                        _ctx['map_path'] = path
                        pack['tm_ctx'] = _ctx
                    pack.update({'w': w, 'h': h, 'buf': buf, 'meta': meta})
                except _MvBgCancelled:
                    raise
                except Exception as _etm:
                    pack['tm_err'] = str(_etm)
            if getattr(self, '_mv_bg_gen', 0) != gen:
                return          # 已被换档/手动选图作废，不再发结果
            self.q.put(('mv_bg', gen, doc, pack))
        except _MvBgCancelled:
            # 被换档/手动选图/新预加载作废 ⇒ 已立即停算并释放 GIL，不发错误消息
            return
        except Exception as e:
            try:
                self.q.put(('mv_bg_err', gen, doc, str(e)))
            except Exception:
                _swallow()

    def _mv_on_bg_ready(self, gen, doc, pack, _retry=0):
        """主线程（`_poll` 收到 `('mv_bg', ...)`）：应用数据并生成 PhotoImage。"""
        bg = getattr(self, '_mv_bg', None)
        if (bg is None or bg.get('gen') != gen or bg.get('state') != 'loading'
                or doc is not self.doc or gen != getattr(self, '_mv_bg_gen', -1)):
            return
        # 窗口刚最大化/resize 完的 0.8s 内，延后做 PhotoImage（~0.5s 主线程活），别插在重绘中间
        if (time.time() - getattr(self, '_mv_last_root_cfg', 0.0) < 0.8) and _retry < 20:
            self.after(400, lambda: self._mv_on_bg_ready(gen, doc, pack, _retry=_retry + 1))
            return
        # 后台计算期间如果玩家在主线程改过档（明文长度变了），这份预渲染作废并重跑一轮
        if len(doc.plain) != pack.get('plain_len'):
            self._mv_start_bg_load()
            return
        st = self.mv_state
        if st.get('path') != pack['path']:
            self._mv_start_bg_load()
            return
        theater = pack['theater']
        st.update({'mp': pack['mp'], 'ok': True, 'blds': pack['blds'],
                   'occ': pack['occ'], 'size0': pack['size0'], 'src': pack['src'],
                   'filled': pack['filled'], 'map_err': pack['map_err'],
                   'udata': pack['udata'], 'bdata': pack['bdata'],
                   'path': pack['path'], 'gdata': None, 'wpdata': None, 'marks': None,
                   'canv': None, 'dims': None, 'img': None, 'tm': None, 'scale': 1,
                   'tm_buf1x': None, 'tm_ctx': None})
        self.mv_theater = theater
        try:
            self.mv_theater_var.set(theater)
        except Exception:
            _swallow()
        st['theater_infer'] = pack.get('theater_infer')
        if pack.get('theater_infer'):
            self._mv_theater_infer = pack['theater_infer']

        # 立即在主线程把底图像素做成 PhotoImage（内存 PPM ~0.4s）；1x 像素缓冲与分层清单
        # 移交给 `st['tm_buf1x']` / `st['tm_ctx']` 保留，供后续覆盖物/树局部增量刷新使用。
        if pack.get('buf') is not None:
            try:
                img = self._mv_photo_from_buf(pack['w'], pack['h'], pack['buf'])
                st['img'] = img
                st['tm'] = self._mv_tm_meta_dict(1, pack['w'], pack['h'], pack['meta'])
                st['tm_buf1x'] = pack.get('buf')
                st['tm_ctx'] = pack.get('tm_ctx')
            except Exception as e:
                st['img'] = None
                st['tm'] = None
                st['tm_buf1x'] = None
                st['tm_ctx'] = None
                pack['tm_err'] = str(e)
            finally:
                pack['buf'] = None

        ok = bool(pack['mt'].get('ok')) and pack['src'] != 'save'
        _nm = os.path.basename(pack['path']) if pack['path'] else '（无 .MAP）'
        self.mv_lbl.config(text='%s%s' % (_nm, ' ✓' if ok else ' ⚠'),
                           foreground=ui_theme.T['ok'] if ok else ui_theme.T['warn'])
        self._map_full_text = '%s ｜ %s' % (_nm, pack['mt'].get('msg', ''))
        self.mv_deferred = True
        self._mv_bg = {'gen': gen, 'doc': doc, 'state': 'ready', 'err': None}
        try:
            self._refresh_unit_rule_label()
        except Exception:
            _swallow()
        if self._on_map_tab():
            self._mv_present_map()

    def _mv_on_bg_err(self, gen, doc, err):
        """主线程：后台整体失败（不弹窗，切页时自动回退原同步 mv_load）。"""
        bg = getattr(self, '_mv_bg', None)
        if bg is None or bg.get('gen') != gen or doc is not self.doc:
            return
        self._mv_bg = {'gen': gen, 'doc': doc, 'state': 'error', 'err': err}
        try:
            self.mv_lbl.config(text='地图后台预加载未成功（切到本页时自动加载）',
                               foreground=ui_theme.T['warn'])
        except Exception:
            _swallow()
        if self._on_map_tab():
            self._mv_present_map()

    def _mv_present_map(self):
        """切到「地图 · 选位」页时把地图弄到画布上（已就绪 ⇒ 毫秒级；在算 ⇒ 等它自动好）。"""
        st = getattr(self, 'mv_state', None)
        if not st or not self.doc:
            return
        bg = getattr(self, '_mv_bg', None)
        if (bg and bg.get('state') == 'ready' and bg.get('doc') is self.doc
                and st.get('ok') and st.get('mp')):
            self._mv_present_ticket = getattr(self, '_mv_present_ticket', 0) + 1
            self.mv_deferred = False
            bg['state'] = 'shown'
            # ★2026-12-30：玩家已经在做放置/连刷（信息栏有 ✅/🖌 反馈）时，后台预加载就绪呈现
            #   不得清掉「放置成功」提示、不得抢状态栏、不得把视角居中跳走（曾导致 Esc 汇总被盖掉）。
            try:
                _it = str(self.mv_info.cget('text') or '')
                busy_fb = (_it.startswith('✅') or _it.startswith('🖌')
                           or bool((getattr(self, '_mv_brush_st', None) or {}).get('on')))
            except Exception:
                busy_fb = False
            if st.get('img') is not None and st.get('tm'):
                self._mv_blit_true_img(center=not busy_fb)
                if not busy_fb:
                    self.status.set('%s（后台已预加载）' % os.path.basename(st['path'])
                                    if st.get('path') else '地形（后台已预加载）')
            else:
                # 底图像素没算成（如游戏目录为空）：地形已就绪，走正常渲染/色块回退即可
                self.mv_render()
            if not busy_fb:
                self.mv_info.config(text='点格子选位 → 上方「放置」选类型 → 放置；下方给出落位判定')
            return
        if bg and bg.get('state') == 'loading' and bg.get('doc') is self.doc:
            self.mv_deferred = True
            self.mv_lbl.config(text='后台正在准备地图…好了自动显示',
                               foreground=ui_theme.T['warn'])
            self.mv_info.config(text='地图正在后台加载（地形 + TMP 真图底图），不卡界面；加载完会自动显示在这里。')
            self.status.set('后台正在准备地图…')
            self._mv_present_ticket = getattr(self, '_mv_present_ticket', 0) + 1
            t = self._mv_present_ticket
            self.after(200, lambda: self._mv_present_wait(t, time.time() + 180))
            return
        # 已经贴好过（例如切走再切回来）：画面原样保留，不动
        if (bg and bg.get('state') == 'shown' and bg.get('doc') is self.doc
                and st.get('img') is not None and self.mv_canvas.find_all()):
            self.mv_deferred = False
            return
        self._mv_present_fallback()

    def _mv_present_wait(self, ticket, deadline):
        if ticket != getattr(self, '_mv_present_ticket', -1):
            return
        if not self._on_map_tab():
            return
        bg = getattr(self, '_mv_bg', None)
        if not bg or bg.get('state') != 'loading' or bg.get('doc') is not self.doc:
            self._mv_present_map()
            return
        if time.time() > deadline:
            self._mv_present_fallback()
            return
        self.after(250, lambda: self._mv_present_wait(ticket, deadline))

    def _mv_present_fallback(self):
        """兜底：回到旧版的同步 mv_load（后台未启动/失败/超时时使用）。"""
        st = getattr(self, 'mv_state', None) or {}
        self.mv_deferred = False
        _p = getattr(self, '_mv_defer_path', None) or st.get('path')
        try:
            if _p:
                self.status.set('正在解析地图 %s …' % os.path.basename(_p))
            else:
                self.status.set('没有 .MAP：正在用存档格对象重建地形…')
            self.update_idletasks()
            self.mv_load(_p)
        except Exception:
            _swallow()

    def _mv_ready_text(self):
        """一句话说明**这份档**能否用引擎原生建造放建筑（建筑放置已固定走这条路）。"""
        if not self.doc:
            return ''
        try:
            trig_ok = self.doc.can_place_by_trigger()
        except Exception:
            trig_ok = False
        if trig_ok:
            return '　｜　引擎原生建造 ✅'
        return '　｜　⚠ 引擎原生建造不可用（本档没有触发/事件对象）'

    def mv_choose(self):
        if not self.doc:
            messagebox.showwarning('提示', '请先打开一个存档')
            return
        p = filedialog.askopenfilename(
            title='选择该存档对应的地图（必须与存档匹配）',
            initialdir=os.path.dirname(self.doc.path),
            filetypes=[('红警地图', '*.map *.yrm'), ('所有文件', '*.*')])
        if p:
            self.mv_load(p)

    def mv_auto(self):
        if not self.doc:
            messagebox.showwarning('提示', '请先打开一个存档')
            return
        p = getattr(getattr(self.doc, '_map', None), 'path', None)
        if not p:
            self.doc.auto_attach_map([self.game_dir.get()])
            p = getattr(getattr(self.doc, '_map', None), 'path', None)
        if not p:
            messagebox.showinfo('未找到地图',
                                '在存档目录和游戏目录里没找到地图。\n请点「选择地图…」手动指定。')
            return
        self.refresh_events()
        self.refresh_actions()
        self.mv_load(p)

    def mv_load(self, path, lazy=False):
        """加载地图 —— ★2026-10-17 20:3x 玩家定案：**不强制匹配，也绝不拦人**。

        「地图不是必须的，不能因为匹配不上连打开都不行」⇒ 这里只做**提示**：
          · 匹配（尺寸一致 / 建筑高度重合 / 建筑全在图内）⇒ 绿字；
          · 疑似不匹配 ⇒ **橙字**说明原因，但地图照样画、选位照样点、放建筑照样放；
          · 地图本身解析失败 ⇒ 退回网格模式，红字说明（仍然不影响放建筑）。
        旧行为（`messagebox.showwarning` 弹框 + 不加载）已移除。
        """
        st = self.mv_state
        self._mv_cancel_render_job()        # 换图/换档：作废还没执行的缩放重绘
        try:
            self._mv_cancel_terrain_job()   # 换图/换档：作废地形局部刷新与真图底图缓存
        except Exception:
            _swallow()
        # ★前台主动加载地图（选图/自动匹配/切数据源/兜底）⇒ 作废后台预加载
        self._mv_bg_gen = getattr(self, '_mv_bg_gen', 0) + 1
        self._mv_bg = None
        self._mv_present_ticket = getattr(self, '_mv_present_ticket', 0) + 1
        # ★§285：没有 .MAP（path 为空 / 文件不在了）也照样能画 —— 地形改用存档格对象。
        if path and not os.path.exists(str(path)):
            st['map_err'] = '地图文件不在了：%s' % os.path.basename(str(path))
            path = None
        if not path:
            st['map_err'] = st.get('map_err') or '没有 .MAP 文件'
        st['path'] = path
        st['map_err'] = None
        mode = self._mv_terr_mode()          # 'map' / 'merge' / 'save'
        theater = None
        # ★「有地图当然更好」（2026-12-26）：即使地形走「存档」档，有 .MAP 也读它的
        #   [Basic] Theater —— 存档里没有剧场字段；剧场选错 ⇒ 真图 TMP 后缀/取色全错。
        if path:
            try:
                import map_render as _mr0
                # ★2026-12-26：只读 `[Map] Theater=`（轻量）—— 默认地形源「存档」时
                #   整张图不必 parse_map 一遍（大地图 IsoMapPack5 解码要 10 秒）
                theater = _mr0.parse_map_theater(path)
                if theater is None:
                    theater = _mr0.parse_map(path).get('theater')
            except Exception:
                theater = None
        if not theater:
            # ★2026-12-26（SAVE6E87 玩家）：没有 .MAP ⇒ 先**按存档地形 tile 索引
            #   自动推断剧场**（tile_render.infer_theater）。存档里没有剧场字段，
            #   但「新城市 + TX 地形包」的档用默认 TEMPERATE 会整片黑块；
            #   引擎/地编知道剧场，我们按「哪个剧场的 tileset+TMP 能全覆盖」反推。
            #   用户手动切过剧场（mv_theater_manual）就尊重手动，不推断。
            try:
                _dk = len(self.doc.plain) if self.doc else 0
            except Exception:
                _dk = 0
            if _dk != getattr(self, '_mv_theater_doc_key', None):
                self.mv_theater_manual = False      # 换了存档 ⇒ 手动标志重置
                self._mv_theater_doc_key = _dk
            if not getattr(self, 'mv_theater_manual', False):
                try:
                    import tile_render as _tr_i
                    _tiles = {v[0] for v in (self.doc.terrain_from_save().get('terrain') or {}).values()} if self.doc else set()
                    _vfs = self._mv_tm_vfs((self.game_dir.get() or '').strip()) if hasattr(self, 'game_dir') else None
                    _name, _sc = _tr_i.infer_theater(
                        (self.game_dir.get() or '').strip() if hasattr(self, 'game_dir') else '',
                        _tiles, vfs=_vfs)
                    if _name:
                        theater = _name
                        self._mv_theater_infer = _name
                        st['theater_infer'] = True
                    elif _sc:
                        st['theater_infer'] = None
                except Exception:
                    _swallow()
        if not theater:
            # 没有地图 ⇒ 用下拉里选的（默认 TEMPERATE：游戏自己的默认剧场）
            theater = (getattr(self, 'mv_theater', None)
                       or (self.mv_theater_var.get() if hasattr(self, 'mv_theater_var')
                           else None)
                       or 'TEMPERATE')
        self.mv_theater = theater
        try:
            self.mv_theater_var.set(theater)
        except Exception:
            _swallow()
        st['gdata'] = None          # 换地图/换档 ⇒ 缓存的建筑/单位/路径点全部作废
        st['wpdata'] = None
        st['udata'] = None
        st['bdata'] = None
        self.status.set('正在校验「地图 ↔ 存档」…')
        self.update_idletasks()
        try:
            mt = (self.doc.map_match(path) if path
                  else {'ok': False, 'msg': '无 .MAP（地形取自存档）'})
        except Exception as e:
            mt = {'ok': False, 'msg': '匹配校验没跑通（不影响使用）：%s' % e}
        import map_render as mr
        mp = None
        src = mode
        filled = 0
        if mode != 'save' and path:
            try:
                mp = mr.parse_map(path)
            except Exception as e:
                mp = None
                st['map_err'] = str(e)
        if mp is not None and mode == 'merge':
            # ★§280「地图+存档补格」：地图是底图（永远不变），存档只补地图里没有的格。
            #   本档实测：地图 42901 格 ⊆ 存档 43080 格，补 179 格（178 个 tile=0 + 1 个 138）。
            try:
                _sv = self.doc.terrain_from_save(theater)
            except Exception:
                _sv = None
            if _sv:
                _tr = dict(mp['terrain'])
                for _xy, _v in _sv['terrain'].items():
                    if _xy not in _tr:
                        _tr[_xy] = _v
                        filled += 1
                mp = dict(mp)
                mp['terrain'] = _tr
                mp['size'] = (max(mp['size'][0], _sv['size'][0]),
                              max(mp['size'][1], _sv['size'][1]))
                mp['has_terrain'] = True
        if mp is None:
            # ★★§278：地图读不到（或用户强制）⇒ 用**存档自己**的格对象重建地形。
            #   实测与 .MAP 渲染只差 1.10% 像素（差的那些是引擎挑的 tile 变体，见 docs §279）。
            try:
                mp = self.doc.terrain_from_save(theater)
                src = 'save'
            except Exception as e:
                st['ok'] = False
                st['mp'] = None
                self.mv_fit()              # 落回网格模式
                self.mv_lbl.config(text='地图读取失败，已退回网格模式（放建筑不受影响）：%s' % e,
                                   foreground=ui_theme.T['danger'])
                self.status.set('地图读取失败：%s' % e)
                return
        st['src'] = src
        st['mp'] = mp
        self.status.set('正在读取存档建筑…')
        self.update_idletasks()
        st['blds'] = self.doc.buildings()
        # 画布范围：优先用**存档自带尺寸**（菱形系 2W×2H），再与内容取大
        mp_sz = st['mp']['size']
        cl = self.doc.coord_limit()
        st['mp']['size'] = mr.canvas_size(st['mp'], st['blds'])
        st['mp']['size'] = (max(st['mp']['size'][0], min(cl[0], 2 * mp_sz[0])),
                            max(st['mp']['size'][1], min(cl[1], 2 * mp_sz[1])))
        st['ok'] = True
        ok = bool(mt.get('ok'))
        _srctxt = ''
        if src == 'save':
            if st.get('theater_infer'):
                _thtxt = ('剧场 %s（按地形自动推断；新城市/TX 包的档选错会黑块）' % theater)
            else:
                _thtxt = ('剧场 %s —— 存档里没这个字段，只影响配色，选位/放建筑不受影响'
                          % theater)
            _srctxt = (' ｜ 地形取自**存档**（%s；%s）'
                       % ('没读到 .MAP: ' + st['map_err'] if st.get('map_err') else '你选的',
                          _thtxt))
            ok = False
        elif src == 'merge':
            _srctxt = ' ｜ 地形 = .MAP 底图 + 存档补 %d 格' % filled
        else:
            _srctxt = ' ｜ 地形取自 .MAP（与存档无关）'
        st['filled'] = filled
        _nm = os.path.basename(path) if path else '（无 .MAP）'
        # ★§289：卡内只留短状态（原来 50+ 字的拼接把这一行顶出窗口右缘）；
        #   完整口径（匹配消息 / 地形来源 / 就绪）进状态栏 +「说明 ▸」
        self.mv_lbl.config(text='%s%s' % (_nm, ' ✓' if ok else ' ⚠'),
                           foreground=ui_theme.T['ok'] if ok else ui_theme.T['warn'])
        # 状态栏只说"哪张图 / 对不对"；地形来源与就绪状态在卡内（下拉 + 说明）看得到
        self._map_full_text = '%s ｜ %s%s' % (_nm, mt.get('msg', ''), _srctxt)
        _srcshort = {'save': '地形：存档', 'merge': '地形：地图+存档补格',
                     'map': '地形：地图'}.get(src, '')
        self.status.set(' ｜ '.join(x for x in (_nm, mt.get('msg', ''), _srcshort) if x))
        if lazy:
            # ★§272：开档时不渲染（生成地形图 + PNG 要 9 秒），切到本页再画
            self.mv_deferred = True
            st['img'] = None
            self.mv_lbl.config(text='%s ✓' % _nm if ok else '%s ⚠' % _nm)
            self._map_full_text = '%s ｜ %s（切到本页时再渲染）' % (_nm, mt.get('msg', ''))
            self.status.set(self._map_full_text)
        else:
            self.mv_deferred = False
            self.mv_fit()
        self.mv_info.config(text=('点格子选位 → 上方「放置」选类型 → 放置；下方给出落位判定'
                                 + ('' if ok else '　⚠ 地图与存档的匹配只是提示，不影响任何操作')))
        # ★挂上地图后规则来源变了（大型任务的自制单位/建筑规则写在地图 INI 里）⇒ 刷新下拉与说明
        try:
            self._refresh_unit_rule_label()
            if hasattr(self, 'mv_unit'):
                self.mv_unit['values'] = self._unit_type_names()
        except Exception:
            _swallow()

    def _mv_dims(self):
        """网格模式的坐标范围 = **菱形坐标空间**（0..2W-1 / 0..2H-1）∪ 实际数据。

        ★2026-10-17：之前用 `map_size()`（80×80）当范围，但放置/建筑/单位用的都是**菱形坐标**
        （`coord_limit()` = 2W×2H = 160×160），所以 y>80 的格子在网格里根本点不到
        ⇒ 现在直接用 `coord_limit()`，再与实际数据取并集（防个别越界坐标漏画）。
        """
        st = self.mv_state
        if st.get('dims'):
            return st['dims']
        try:
            lim = self.doc.coord_limit()
            W, H = int(lim[0]), int(lim[1])
        except Exception:
            W, H = 160, 160
        try:
            bld, unit, wp = self._mv_grid_data()
            for (x, y) in list(bld) + list(unit):
                W, H = max(W, x + 1), max(H, y + 1)
            for (x, y) in wp.values():
                W, H = max(W, x + 1), max(H, y + 1)
        except Exception:
            _swallow()
        st['dims'] = (max(16, min(W, 512)), max(16, min(H, 512)))
        return st['dims']

    def _mv_canv_dims(self):
        """**画布格数**（= 画布上真正画出来的格数），不是菱形空间格数、也不是像素数。

        ★2026-12-26（玩家「地图显示要加大」）：`_mv_dims()` 给的是**菱形坐标空间**
          的格数 (408,408)（0..2W-1 × 0..2H-1），但俯视展开后只占 201×201 格
          ⇒ 用前者算缩放会把地图缩得只剩画布的 46%×58%。
          ⚠ st['canv'] 存的是**像素**尺寸（render_rgb 返回值）⇒ 要除回格数。
          口径必须与 `_mv_render` 一致：旋转 90°/270° 时宽高互换。
        """
        st = getattr(self, 'mv_state', None) or {}
        cv = st.get('canv')
        if cv:
            # ★render_rgb 返回的 W,H 就是**格数**（像素尺寸在 meta['px'] 里）⇒ 不用换算
            if self._mv_rot_kind_now() in (1, 3):
                return int(cv[1]), int(cv[0])
            return int(cv[0]), int(cv[1])

    def _mv_fit_scale_for(self):
        """按当前画布尺寸算出「地图填满窗口」的 scale（不改动状态，只返回数字）。

        ★2026-12-26（玩家「地图显示要加大」）：
          口径必须与 `_mv_render` 完全一致，否则算出来的 scale 与渲染出来的尺寸对不上：
            显示像素宽 = 格数 × scale × xscale（俯视 xscale=2 ⇒ 一格 2:1 扁格）
            显示像素高 = 格数 × scale
          规则 = **横向填满**（可以纵向溢出一点，滚动条本来就有）：
            宽：格数 × s × xscale ≤ 画布宽（+2% 余量）
            高：格数 × s ≤ 画布高 × 1.30（纵向最多溢出 30%，再多就不好看了）
        """
        st = getattr(self, 'mv_state', None) or {}
        cw = max(self.mv_canvas.winfo_width(), 400)
        ch = max(self.mv_canvas.winfo_height(), 300)
        W, H = self._mv_canv_dims()
        _xs = max(1, self._mv_xscale())
        _s = 1
        for s in range(1, 25):
            if W * s * _xs <= cw * 1.02 and H * s <= ch * 1.30:
                _s = s
            else:
                break
        return _s

    def _mv_grid_data(self):
        """无地图模式要画的东西（建筑/单位/路径点）—— 算一次缓存，别每次点都重扫。"""
        st = self.mv_state
        if st.get('gdata') is not None:
            return st['gdata']
        bld, unit, wp = {}, {}, {}
        try:
            for b in self.doc.buildings():
                x, y = b.get('x'), b.get('y')
                if x is not None and y is not None and x >= 0 and y >= 0:
                    bld[(x, y)] = b.get('type')
        except Exception:
            _swallow()
        try:
            for u in self.doc.house_placements():
                unit[(u['x'], u['y'])] = '%s/%s' % (u['type'], u['house'])
        except Exception:
            _swallow()
        try:
            wp = dict(self.doc.waypoints_save())
        except Exception:
            _swallow()
        st['gdata'] = (bld, unit, wp)
        return st['gdata']

    def _mv_attach_tip(self, widget, text):
        """轻量悬停提示（Toplevel 用 geometry 定位，放按钮上方避开下拉/下方内容）。"""
        try:
            tip = tk.Toplevel(widget)
            tip.withdraw()
            tip.overrideredirect(True)
            tk.Label(tip, text=text, bg=ui_theme.T['surface'], fg=ui_theme.T['ink'],
                     relief='solid', bd=1, padx=6, pady=2,
                     font=(ui_theme.FONT_UI, 9)).pack()
            def _enter(e, w=widget, t=tip):
                x = w.winfo_rootx()
                y = w.winfo_rooty() - 26
                t.geometry('+%d+%d' % (x, y))
                t.deiconify()
            def _leave(e, t=tip):
                t.withdraw()
            widget.bind('<Enter>', _enter, add='+')
            widget.bind('<Leave>', _leave, add='+')
            widget.bind('<Button-1>', _leave, add='+')
        except Exception:
            _swallow()

    def _mv_reflow_actions(self, event=None):
        """放置区两行右侧内联控件自适应：右侧空白够宽就平铺，窄了收回 ▾ 菜单。

        用「左侧控件右边界 + 内联组宽度」实测判断（不写死窗口像素阈值），
        并留滞回区间防止临界宽度来回抖动。只在内联显隐状态变化时才改 pack。
        """
        for attr, key in (('_mv_mode_inline', '_mv_inline_mode_on'),
                          ('_mv_more_inline', '_mv_inline_more_on'),
                          ('_mv_gift_inline', '_mv_inline_gift_on')):
            inline = getattr(self, attr, None)
            if inline is None or not inline.winfo_exists():
                continue
            row = inline.master
            w = row.winfo_width()
            if w < 50:
                continue
            mb = next((ch for ch in row.winfo_children()
                       if isinstance(ch, ttk.Menubutton)), None)
            if mb is None:
                continue
            mapped = bool(row.winfo_ismapped())
            left_end, est_left = 0, 0
            for ch in row.winfo_children():
                if ch in (inline, mb):
                    continue
                try:
                    if ch.pack_info().get('side') != 'left':
                        continue
                    est_left += ch.winfo_reqwidth() + 10
                    if mapped and ch.winfo_width() > 1:
                        left_end = max(left_end, ch.winfo_x() + ch.winfo_width())
                except Exception:
                    _swallow()
            if left_end <= 0:
                left_end = est_left
            inline_w = inline.winfo_reqwidth()
            cur = getattr(self, key, None)
            if cur is True:
                show = (w - left_end) >= (inline_w + 12)
            else:
                show = (w - left_end) >= (inline_w + 48)
            if show == cur:
                continue
            if show:
                mb.pack_forget()
                inline.pack(side='right', padx=(6, 0))
            else:
                inline.pack_forget()
                mb.pack(side='right', padx=(6, 0))
            setattr(self, key, show)

    def _mv_wp_points(self):
        """路径点两组数据 → `(地图定义的, 只有存档才有的)`，键是号、值是 (x, y)。

        ★为什么要分两组（§266）：
          · 地图 `[Waypoints]` 里声明的 = **地编里看得见**的那批。填「小队出现于」「运输机起始」
            「行为 80 的路径点」时要对的就是这些号；
          · 存档里的路径点数组（`waypoints_save()`，702 槽）是**引擎运行期**的，可能多出地图
            没定义的点（也可能是地图写了但存档没同步）。两组一起画，对不上一眼就看见。
        坐标空间相同（就是编辑器的格子坐标），不需要换算。
        """
        st = self.mv_state
        if st.get('wpdata') is not None:
            return st['wpdata']
        mp, sv = {}, {}
        path = st.get('path')
        if path:
            try:
                import editor_core as _ec
                mp = dict(_ec.read_scenario_waypoints(path).get('items') or {})
            except Exception:
                mp = {}
        if self.doc:
            try:
                sv = dict(self.doc.waypoints_save() or {})
            except Exception:
                sv = {}
        only = dict((n, c) for n, c in sv.items() if n not in mp)
        st['wpdata'] = (mp, only)
        return st['wpdata']

    def _mv_draw_wp_mark(self, c, cx, cy, n, u=1.0, kind='save', tags=('wp',)):
        """★2026-12-26（玩家：「路径点非常难辨认 仿照地编中的设计」）：FA2 版路径点标记。

        照 FinalAlert 2 的样子（玩家截图）：**绿椭圆**圈住该格 + **绿旗**（深色描边、
        杆在右旗面在左）+ **蓝底黄字编号牌**压在格心（牌子盖住椭圆下半，同地编）。
        以前是「绿圆白字」（圆小、白字糊在浅绿上、在亮地形里与单位标记混成一片）。
          kind='save'    ：存档坐标上的号（权威，亮色）
          kind='diverge' ：地图 [Waypoints] 同号坐标不同 ⇒ 外圈再加橙椭圆 + 右侧「号*」
          kind='only'    ：只有地图有、存档没有 ⇒ 灰旗灰牌（不抢眼）
        编号文字锚点恒为 `(cx, cy)`（格中心）—— 自检与信息栏按这个坐标定位。
        ★2026-12-29：`tags` 可选——正常绘制混入 `wp` 层；拖动预览传 `('dragghost',)`
          复用同一套几何（预览标记与真标记长得一模一样，松手不跳形）。
        """
        m = ui_theme.MAP
        dim = (kind == 'only')
        ring = m['wp_dim'] if dim else m['wp_ring']
        flag = m['wp_dim'] if dim else m['wp_flag']
        edge = m['wp_dim_bg'] if dim else m['wp_edge']
        bg = m['wp_dim_bg'] if dim else m['wp_bg']
        fg = m['wp_dim_fg'] if dim else m['wp_fg']
        u = max(0.75, min(2.2, float(u)))
        rx, ry = 10.0 * u, 5.0 * u
        lw = max(1, int(round(u)))
        if kind == 'diverge':
            c.create_oval(cx - rx - 3.0 * u, cy - ry - 3.0 * u,
                          cx + rx + 3.0 * u, cy + ry + 3.0 * u,
                          outline=m['wp_warn'], width=lw, tags=tags)
        c.create_oval(cx - rx, cy - ry, cx + rx, cy + ry,
                      outline=ring, width=lw, tags=tags)
        pole, fw, fh = 13.0 * u, 11.0 * u, 7.0 * u
        top = cy - ry - pole
        c.create_line(cx, cy - ry, cx, top, fill=edge,
                      width=max(1, int(round(1.2 * u))), tags=tags)
        c.create_rectangle(cx - fw, top, cx - 0.5 * u, top + fh,
                           fill=flag, outline=edge, width=1, tags=tags)
        txt = str(n)
        fp = max(8, int(round(10.0 * u)))
        bw = max(14.0 * u, len(txt) * 6.6 * u + 7.0 * u)
        bh = max(13.0 * u, fp + 4.0 * u)
        c.create_rectangle(cx - bw / 2.0, cy - bh / 2.0, cx + bw / 2.0, cy + bh / 2.0,
                           fill=bg, outline=edge, width=1, tags=tags)
        c.create_text(cx, cy, text=txt, fill=fg,
                      font=('Consolas', -fp, 'bold'), tags=tags)
        if kind == 'diverge':
            c.create_text(cx + rx + 4.0 * u, cy - ry - pole * 0.5, text='%d*' % n,
                          fill=m['wp_warn'], anchor='w',
                          font=('Consolas', -max(8, int(round(9.0 * u))), 'bold'),
                          tags=tags)

    def _mv_draw_waypoints(self, c):
        """画路径点。**以存档为准**（引擎读档走存档），地图 [Waypoints] 只作对照。

        ★★§SOV14（2026-11-04 玩家："把路径点 35 移动到 16,104 好像无效"）：
          以前标记画的是**地图 [Waypoints]** 的坐标 ⇒ 只改存档时标记留在老地方，
          看着就像"没生效"。现在：
            · 绿旗 + 绿椭圆 + 蓝底黄字编号牌（地编同款，见 `_mv_draw_wp_mark`）
              = **存档里有的号**，画在**存档坐标**（引擎实际用的位置）；
            · 橙外圈 + `号*` = 地图里同号但坐标不同（两边不一致，以绿旗为准）；
            · 灰旗灰牌 = **只有地图有、存档里没有**的号（填参数时看着有，引擎未必认）。
        """
        st = self.mv_state
        if self._mv_tm_on():
            return self._mv_tm_draw_waypoints(c)
        s = max(1, int(st.get('scale') or 8))
        sx = s * self._mv_xscale()
        W, H = self._mv_disp_size()          # ★2026-11-07 旋转：按显示空间判边界
        mp, _only = self._mv_wp_points()
        try:
            sv = dict(self.doc.waypoints_save() or {}) if self.doc else {}
        except Exception:
            sv = {}
        u = max(0.75, min(1.8, s / 10.0))
        # ① 存档里的点（权威）
        for n, (x0, y0) in sorted(sv.items()):
            x, y = self._mv_cell(x0, y0)
            if not (0 <= x < W and 0 <= y < H):
                continue
            cx, cy = x * sx + sx / 2.0, y * s + s / 2.0
            p = mp.get(n)
            div = p is not None and (int(p[0]), int(p[1])) != (int(x0), int(y0))
            self._mv_draw_wp_mark(c, cx, cy, n, u, 'diverge' if div else 'save')
        # ② 只有地图有、存档里没有的号（灰旗灰牌）
        for n, (x0, y0) in sorted(mp.items()):
            if n in sv:
                continue
            x, y = self._mv_cell(x0, y0)
            if not (0 <= x < W and 0 <= y < H):
                continue
            cx, cy = x * sx + sx / 2.0, y * s + s / 2.0
            self._mv_draw_wp_mark(c, cx, cy, n, u, 'only')


    # ---------------- ★§SOV12 单元标记（CellTag 挂接点）：显示 / 列表 / 删除 ----------------
    MV_MARK_PALETTE = ('#FF7A00', '#41D3FF', '#FFD400', '#8CFF41',
                       '#FF4FD8', '#B98CFF', '#FF5A5A', '#5CFFC8')

    def _mv_marks_data(self):
        """这条存档的全部单元标记（缓存在 `st['marks']`，换档时 st 会重建）。"""
        st = self.mv_state
        if st.get('marks') is not None:
            return st['marks']
        try:
            st['marks'] = self.doc.cell_markers() if self.doc else []
        except Exception:
            st['marks'] = []
        return st['marks']

    def _mv_mark_color_map(self, marks):
        """CellTag 键 → 颜色（同一个 CellTag 的标记同色，一眼看出属于哪条触发）。"""
        keys = sorted({m['cell_key'] for m in marks})
        pal = self.MV_MARK_PALETTE
        return {k: pal[i % len(pal)] for i, k in enumerate(keys)}

    def _mv_draw_markers(self, c):
        """画 CellTag 的挂接点（单元标记）。返回画了几个。"""
        if self._mv_tm_on():
            return self._mv_tm_draw_markers(c)
        try:
            if not (hasattr(self, 'mv_marks') and bool(self.mv_marks.get())):
                return 0
        except Exception:
            return 0
        st = getattr(self, 'mv_state', None) or {}
        s = max(1, int(st.get('scale') or 8))
        sx = s * self._mv_xscale()
        if s < 2:                     # 1 倍时一格只有 1 像素，画了也只是噪点
            return 0
        marks = self._mv_marks_data()
        if not marks or len(marks) > 5000:
            return 0
        rx = max(4.0, min(sx * 0.48, 22.0))
        ry = max(2.5, min(s * 0.42, 12.0))
        lw = max(1, int(round(rx / 8.0)))
        xw = max(1, int(round(rx / 8.0)))
        seen = set()
        for m in marks:
            pos = (int(m['x']), int(m['y']))
            if pos in seen:
                continue
            seen.add(pos)
            mx, my = self._mv_cell(m['x'], m['y'])          # ★旋转：存档坐标 → 显示坐标
            cx, cy = mx * sx + sx / 2.0, my * s + s / 2.0
            self._mv_draw_cellmark_shape(c, cx, cy, rx, ry, lw, xw)
        return len(marks)

    def _mv_draw_cellmark_shape(self, c, cx, cy, rx, ry, lw, xw, tags=('cellmark',)):
        """地编同款单元标记：绿圈椭圆（#37BF1E 边、#AF3516 红底）+ 内部黄色 X 叉（#F0E020）。

        造型、配色与尺寸比例取自玩家给的参考地编截图（原图标记外径约 30×17px），
        叉线端点收在椭圆半径 78% 处（与绿圈之间留一圈红底，同参考图），比旧版 3px 青小十字醒目得多。
        `tags` 可选：拖拽 ghost 复用时传 `('dragghost',)`，松手随预览层一起清掉。
        """
        m = ui_theme.MAP
        fill = m.get('cm_fill', '#AF3516')
        ring = m.get('cm_ring', '#37BF1E')
        cross = m.get('cm_x', '#F0E020')
        c.create_oval(cx - rx, cy - ry, cx + rx, cy + ry,
                      fill=fill, outline=ring, width=lw, tags=tags)
        ex, ey = 0.78 * rx, 0.78 * ry
        c.create_line(cx - ex, cy - ey, cx + ex, cy + ey,
                      fill=cross, width=xw, tags=tags)
        c.create_line(cx - ex, cy + ey, cx + ex, cy - ey,
                      fill=cross, width=xw, tags=tags)

    # ---------------- ★2026-12-29 单元标记：像素拾取 / 左键拖动 / Delete 与右键菜单 ----------------
    def _mv_mark_screen(self, x0, y0):
        """单元标记（格坐标）→ 画布像素中心 `(cx, cy)`（与两种视图的绘制完全同口径）。"""
        if self._mv_tm_on():
            return self._mv_tm_c(int(x0), int(y0))
        st = getattr(self, 'mv_state', None) or {}
        s = max(1, int(st.get('scale') or 8))
        mx, my = self._mv_cell(int(x0), int(y0))
        sx = s * self._mv_xscale()
        return (mx * sx + sx / 2.0, my * s + s / 2.0)

    def _mv_mark_radii(self):
        """单元标记绘制椭圆的半宽/半高 `(rx, ry)`（与 `_mv_draw_markers` / tm 版一致）。"""
        if self._mv_tm_on():
            z = max(1, int(self._mv_tm_geom().get('zoom') or 1))
            return (15.0 * z, 8.5 * z)
        st = getattr(self, 'mv_state', None) or {}
        s = max(1, int(st.get('scale') or 8))
        sx = s * self._mv_xscale()
        return (max(4.0, min(sx * 0.48, 22.0)), max(2.5, min(s * 0.42, 12.0)))

    def _mv_pick_mark_at(self, event):
        """鼠标位置落在哪个单元标记椭圆上 → `{'marker': m, 'others': [...]}` 或 None。

        判据：
          · 「单元标记」勾选必须开着（看不见的不拖）；
          · 非真图倍率 s<2 时本来就没画标记，也不响应；
          · 椭圆方程 `(dx/rx)^2 + (dy/ry)^2 <= 1.3`（比外接矩形准，少抢路径点旗杆/牌子）；
          · 同一格挂多个 CellTag 时，拖动离点击像素最近的那个，并在 `others` 里带回同格其它标记。
        """
        if not self.doc:
            return None
        try:
            if not bool(getattr(self, 'mv_marks', None) and self.mv_marks.get()):
                return None
        except Exception:
            return None
        if not self._mv_tm_on():
            st = getattr(self, 'mv_state', None) or {}
            if int(st.get('scale') or 1) < 2:
                return None
        try:
            px = self.mv_canvas.canvasx(event.x)
            py = self.mv_canvas.canvasy(event.y)
        except Exception:
            return None
        rx, ry = self._mv_mark_radii()
        best = None
        for m in (self._mv_marks_data() or []):
            try:
                cx, cy = self._mv_mark_screen(m['x'], m['y'])
            except Exception:
                continue
            q = ((px - cx) / rx) ** 2 + ((py - cy) / ry) ** 2
            if q <= 1.3 and (best is None or q < best[0]):
                best = (q, m)
        if best is None:
            return None
        m0 = best[1]
        others = [m for m in self._mv_marks_data()
                  if (int(m['x']), int(m['y'])) == (int(m0['x']), int(m0['y']))
                  and int(m['cell_key']) != int(m0['cell_key'])]
        return {'marker': m0, 'others': others}

    def _mv_check_mark_drop(self, m, nx, ny):
        """单元标记能否落到 `(nx, ny)` → `(ok, reason)`（只读）。"""
        try:
            W, H = self._mv_cell_space()
        except Exception:
            W = H = 0
        if W and H and not (0 <= nx < W and 0 <= ny < H):
            return False, '目标 (%d,%d) 超出地图范围 %d×%d' % (nx, ny, W, H)
        try:
            return self.doc.check_cell_marker_move(m, nx, ny)
        except Exception as e:
            return False, '检查失败：%s' % e

    def _mv_draw_mark_drag_ghost(self, p, nx, ny, ok, msg):
        """单元标记拖拽预览：目标格绿/红高亮 + 目标位置画同款椭圆叉 + 原格虚线框 + 标签。"""
        c = self.mv_canvas
        try:
            c.delete('dragghost')
        except Exception:
            _swallow()
        m = p['obj']
        sx, sy = p.get('src') or p['cell']
        outline = '#16A34A' if ok else '#DC2626'
        fill = '#86EFAC' if ok else '#FCA5A5'
        tm = self._mv_tm_on()

        def _cell_shape(x, y, **kw):
            if tm:
                z = int(self._mv_tm_geom().get('zoom') or 1)
                cx, cy = self._mv_tm_c(x, y)
                pts = (cx, cy - 15 * z, cx + 30 * z, cy, cx, cy + 15 * z, cx - 30 * z, cy)
                return c.create_polygon(*pts, tags=('dragghost',), **kw)
            dx, dy = self._mv_cell(x, y)
            s = self._mv_scale_now()
            sxp = s * self._mv_xscale()
            return c.create_rectangle(dx * sxp, dy * s, (dx + 1) * sxp, (dy + 1) * s,
                                      tags=('dragghost',), **kw)

        try:
            _cell_shape(nx, ny, fill=fill, outline='', stipple='gray50')
            _cell_shape(nx, ny, fill='', outline=outline, width=2)
            _cell_shape(sx, sy, fill='', outline='#FACC15', width=2, dash=(4, 3))
            cx, cy = self._mv_mark_screen(nx, ny)
            rx, ry = self._mv_mark_radii()
            lw = max(1, int(round(rx / 8.0)))
            xw = max(1, int(round(rx / 8.0)))
            self._mv_draw_cellmark_shape(c, cx, cy, rx, ry, lw, xw, tags=('dragghost',))
        except Exception:
            _swallow()
        nm = m.get('trigger_name') or (m.get('trigger') or '?')
        label = '单元标记 %08X「%s」→ (%d,%d)%s' % (
            int(m['cell_key']), nm, nx, ny, '' if ok else ('\n不可放：' + msg))
        try:
            if tm:
                z = int(self._mv_tm_geom().get('zoom') or 1)
                tx, ty = self._mv_tm_c(nx, ny)
                ty -= (20 * z + 10)
            else:
                dx, dy = self._mv_cell(nx, ny)
                s = self._mv_scale_now()
                tx, ty = (dx + 0.5) * s * self._mv_xscale(), dy * s - 6
            tid = c.create_text(tx + 4, ty - 10, anchor='w', text=label,
                                fill='#14532D' if ok else '#991B1B',
                                font=('Microsoft YaHei UI', 9, 'bold'), tags=('dragghost',))
            bb = c.bbox(tid)
            if bb:
                rid = c.create_rectangle(bb[0] - 5, bb[1] - 3, bb[2] + 5, bb[3] + 3,
                                         fill='#FFF8DC' if ok else '#FEE2E2',
                                         outline=outline, width=1, tags=('dragghost',))
                try:
                    c.tag_lower(rid, tid)
                except Exception:
                    _swallow()
        except Exception:
            _swallow()

    def _mv_after_mark_refresh(self, sel_x, sel_y):
        """单元标记增删/移动后：清缓存、重画标记层、选中目标格并刷新信息栏。"""
        st = getattr(self, 'mv_state', None) or {}
        st['marks'] = None
        st['sel'] = (int(sel_x), int(sel_y))
        try:
            self.mv_canvas.delete('cellmark')
            self._mv_draw_markers(self.mv_canvas)
            self._mv_draw_sel()
        except Exception:
            _swallow()
        try:
            self.mv_gx.set(str(int(sel_x)))
            self.mv_gy.set(str(int(sel_y)))
        except Exception:
            _swallow()
        try:
            self.mv_info.config(text=self._mv_info_text(int(sel_x), int(sel_y)))
        except Exception:
            _swallow()

    def _mv_finish_mark_drag(self, m, sx, sy, cell):
        """松开左键：把单元标记 `m` 从 (sx,sy) 挪到目标格 `cell`（只写内存存档）。"""
        if not cell:
            self._mv_after_mark_refresh(sx, sy)
            self.status.set('已放回原位 (%d,%d)，未改动' % (sx, sy))
            return False
        nx, ny = int(cell[0]), int(cell[1])
        if (nx, ny) == (sx, sy):
            self._mv_after_mark_refresh(sx, sy)
            self.status.set('已放回原位 (%d,%d)，未改动' % (sx, sy))
            return False
        ok, why = self._mv_check_mark_drop(m, nx, ny)
        if not ok:
            try:
                self.bell()
            except Exception:
                _swallow()
            self._mv_after_mark_refresh(sx, sy)
            self.mv_info.config(text='未移动单元标记（仍在格 (%d,%d)）：\n%s'
                                     % (sx, sy, why))
            self.status.set('未移动单元标记 %08X：%s' % (int(m['cell_key']), why))
            return False
        try:
            info = self.doc.move_cell_marker(m, nx, ny)
        except Exception as e:
            self._mv_after_mark_refresh(sx, sy)
            self.status.set('移动单元标记失败（未落盘）：%s' % e)
            messagebox.showerror('移动失败', '单元标记移到 (%d,%d) 失败：\n%s' % (nx, ny, e),
                                 parent=self)
            return False
        self._mv_after_mark_refresh(nx, ny)
        nm = info.get('trigger_name') or (info.get('trigger') or '?')
        msg = ('已把单元标记 CellTag %08X（触发「%s」）从 (%d,%d) 移到 (%d,%d)。\n'
               '做法：源格 CellClass +80 清 0、目标格 CellClass +80 写入该 CellTag 自键；'
               'CellTag 挂接总数不变（仍为 %d），存档长度不变。\n'
               '改的是当前内存里的存档，确认无误后请点「保存 / 另存为新文件」写盘；'
               '只改存档、不写 .map。'
               % (info['cell_key'], nm, sx, sy, nx, ny, info['count']))
        try:
            self.mv_info.config(text=msg)
        except Exception:
            _swallow()
        self.status.set('移动完成：单元标记 %08X (%d,%d) → (%d,%d)（挂接总数 %d 不变）'
                        % (info['cell_key'], sx, sy, nx, ny, info['count']))
        return True

    def mv_delete_marker_one(self, m, confirm=False, parent=None):
        """精准删除**一条**单元标记（按它的 `link_off` + `cell_key`），返回是否删成。"""
        if not self.doc or not m:
            return False
        x, y = int(m['x']), int(m['y'])
        nm = m.get('trigger_name') or (m.get('trigger') or '?')
        if confirm:
            if not messagebox.askyesno(
                    '删除单元标记',
                    '删除 (%d,%d) 上 CellTag %08X（触发「%s」）的单元标记？\n\n'
                    '该格 CellClass +80 清 0、CellTag 挂接数 %d → %d，对象不删、长度不变。\n'
                    '只改内存存档，不保存即还原。' % (x, y, m['cell_key'], nm,
                                                     m['count'], max(0, m['count'] - 1)),
                    parent=parent or self):
                return False
        try:
            self.doc.clear_cell_marker(m, rescan=True)
        except Exception as e:
            messagebox.showwarning('删除失败', '(%d,%d) CellTag %08X：%s' % (x, y, m['cell_key'], e),
                                   parent=parent or self)
            return False
        self._mv_after_mark_refresh(x, y)
        self.status.set('已删除 (%d,%d) 的单元标记 CellTag %08X（挂接数 %d → %d）—— 记得保存写盘'
                        % (x, y, m['cell_key'], m['count'], max(0, m['count'] - 1)))
        return True

    def _mv_on_delete_key(self, _ev=None):
        """按 Delete：直接删除当前选中格上的全部单元标记（不弹窗；只改内存，不保存即还原）。"""
        st = getattr(self, 'mv_state', None)
        if not self.doc or not st or not st.get('sel'):
            return
        x, y = st['sel']
        try:
            ms = self.doc.cell_markers_at(x, y)
        except Exception:
            return
        if not ms:
            return
        okn, errs = 0, []
        for i, m in enumerate(ms):
            try:
                self.doc.clear_cell_marker(m, rescan=(i == len(ms) - 1))
                okn += 1
            except Exception as e:
                errs.append(str(e))
        self._mv_after_mark_refresh(x, y)
        self.status.set('Delete：已删除 (%d,%d) 的 %d 个单元标记（只改内存，不保存即还原）%s'
                        % (x, y, okn, ('，%d 个失败' % len(errs)) if errs else ''))

    def _mv_mark_context_menu(self, ev):
        """右键单击地图格：弹出单元标记菜单（右键按住拖动仍是平移画面）。"""
        if not self.doc:
            return
        cell = self._mv_event_cell(ev)
        if not cell:
            return
        x, y = int(cell[0]), int(cell[1])
        st = getattr(self, 'mv_state', None)
        if st is not None:
            st['sel'] = (x, y)
            self._mv_refresh_sel()
            try:
                self.mv_info.config(text=self._mv_info_text(x, y))
            except Exception:
                _swallow()
        try:
            ms = self.doc.cell_markers_at(x, y)
        except Exception:
            ms = []
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label='格子 (%d,%d)　左键按住绿圈黄叉可拖动' % (x, y),
                         state='disabled')
        menu.add_separator()
        # ── 覆盖物 / 弹坑 / 地形对象（树）快捷操作（2026-12-31） ──
        try:
            _o = self.doc.overlay_at_save(x, y)
            if _o:
                _why = self.doc.overlay_restricted_reason(_o['idx'], for_new=False)
                if _why:
                    menu.add_command(label='🧱 覆盖物 %s（受限不可删）' % _o['name'], state='disabled')
                else:
                    menu.add_command(label='🧱 删覆盖物：%s' % _o['name'],
                                     command=lambda xx=x, yy=y: self.mv_del_ovl_quick(xx, yy))
            sm = self.doc.smudge_at_save(x, y)
            if sm:
                menu.add_command(label='🕳 删弹坑：%s（%d×%d 整块）' % (sm['name'], sm['w'], sm['h']),
                                 command=lambda xx=x, yy=y: self.mv_del_smudge_quick(xx, yy))
            t = self.doc.terrain_at(x, y)
            if t:
                menu.add_command(label='🌳 删树/地形对象：%s（HP %s）' % (t['type'], t['hp']),
                                 command=lambda xx=x, yy=y: self.mv_del_tree_quick(xx, yy))
        except Exception:
            _swallow()
        menu.add_command(label='🛠 选中此格改覆盖物/树（用上方内嵌栏）',
                         command=lambda xx=x, yy=y: self.mv_open_terrain_dlg(cell=(xx, yy)))
        menu.add_separator()
        if ms:
            for m in ms[:10]:
                nm = m.get('trigger_name') or (m.get('trigger') or '?')
                menu.add_command(
                    label='🗑 删除 CellTag %08X（%s，挂接 %d）' % (m['cell_key'], nm, m['count']),
                    command=lambda mm=m: self.mv_delete_marker_one(mm, confirm=False))
            if len(ms) > 10:
                menu.add_command(
                    label='🗑 删除该格全部 %d 个标记' % len(ms),
                    command=lambda: self.mv_delete_markers())
        else:
            menu.add_command(label='该格没有单元标记', state='disabled')
        menu.add_separator()
        menu.add_command(label='＋ 给该格添加单元标记…',
                         command=lambda xx=x, yy=y: self.mv_add_marker(xx, yy))
        menu.add_command(label='📋 列出全部单元标记…', command=self.mv_list_markers)
        try:
            menu.tk_popup(ev.x_root, ev.y_root)
        finally:
            try:
                menu.grab_release()
            except Exception:
                _swallow()

    def _mv_on_marks(self):
        """勾选变化 ⇒ **只重画标记层**（不重绘整图：大图全量要 2 秒以上）。"""
        try:
            c = self.mv_canvas
            c.delete('cellmark')
            self._mv_draw_markers(c)
            marks = self._mv_marks_data()
            tot = len(marks)
            n_tag = len({m['cell_key'] for m in marks})
            if not bool(self.mv_marks.get()):
                self.status.set('单元标记：已隐藏（叠加 ▾ 里可再打开）')
            elif (tot and not self._mv_tm_on()
                  and int(self.mv_state.get('scale') or 1) < 2):
                self.status.set('单元标记：共 %d 个（%d 条 CellTag）—— 当前网格倍率太小画不出，'
                                '放大到 2 倍以上就能看到' % (tot, n_tag))
            else:
                self.status.set('单元标记：显示 %d 格（%d 条 CellTag，绿圈红底黄叉）'
                                % (len({(m['x'], m['y']) for m in marks}), n_tag))
        except Exception as e:
            self.status.set('切换单元标记失败：%s' % e)

    def mv_delete_markers(self):
        """删掉「选中格」上的单元标记（解挂 + 挂接数 −1，§SOV12）。"""
        st = getattr(self, 'mv_state', None)
        if not self.doc:
            messagebox.showwarning('提示', '请先打开一个存档', parent=self)
            return
        if not st or not st.get('sel'):
            messagebox.showinfo(
                '先选一格',
                '在地图上点一下目标格（或用「定位」跳到坐标），再删它的单元标记。',
                parent=self)
            return
        x, y = st['sel']
        try:
            ms = self.doc.cell_markers_at(x, y)
        except Exception as e:
            messagebox.showerror('读不到单元标记', str(e), parent=self)
            return
        if not ms:
            messagebox.showinfo(
                '这格没有单元标记',
                '(%d,%d) 上没有 CellTag 挂接点。\n'
                '（叠加 ▾ → 「单元标记（CellTag 挂接点）」可以在图上看到全部标记）' % (x, y),
                parent=self)
            return
        lines = ['(%d, %d) 上有 %d 个单元标记：' % (x, y, len(ms))]
        for m in ms:
            nm = m.get('trigger_name') or (m.get('trigger') or '?')
            lines.append('　· CellTag %08X ｜ 标签 %08X ｜ 触发「%s」｜ 挂接 %d → %d'
                         % (m['cell_key'], m['tag_key'], nm, m['count'],
                            max(0, m['count'] - 1)))
        lines += ['',
                  '做法：把这格的「CellClass +80」清 0（不再挂在这个 CellTag 上），'
                  '同时把 CellTag 的挂接数 −1；对象本身不删，存档长度不变。',
                  '只改存档、不写 .map —— 下次从地图重开任务，标记还会回来。',
                  '不可撤销 —— 建议先在主窗口「备份存档」。',
                  '',
                  '确定删除吗？']
        if not messagebox.askyesno('删除单元标记', '\n'.join(lines), parent=self):
            return
        ok, errs = [], []
        for i, m in enumerate(ms):
            try:
                ok.append(self.doc.clear_cell_marker(m, rescan=(i == len(ms) - 1)))
            except Exception as e:
                errs.append('CellTag %08X：%s' % (m.get('cell_key') or 0, e))
        st['marks'] = None
        try:
            self.mv_canvas.delete('cellmark')
            self._mv_draw_markers(self.mv_canvas)
        except Exception:
            _swallow()
        try:
            self.mv_info.config(text=self._mv_info_text(x, y))
        except Exception:
            _swallow()
        if errs:
            messagebox.showwarning('部分没删成', '\n'.join(errs), parent=self)
        if ok:
            self.status.set('已删除 (%d,%d) 的 %d 个单元标记（挂接数 %s → %s）'
                            % (x, y, len(ok),
                               '、'.join(str(i['count_before']) for i in ok),
                               '、'.join(str(i['count_after']) for i in ok)))

    def _mv_add_marker_dialog(self, x, y, choices):
        """「添加单元标记」选宿主 CellTag 的小弹窗 → 返回选中的 choices 下标或 None（取消）。

        拆成独立方法是为了 UI 自检能直接驱动（不真弹窗）。
        """
        dlg = tk.Toplevel(self)
        dlg.title('添加单元标记 · (%d,%d)' % (x, y))
        dlg.transient(self)
        dlg.grab_set()
        dlg.resizable(False, False)
        frm = ttk.Frame(dlg, padding=12)
        frm.pack(fill='both', expand=True)
        ttk.Label(
            frm,
            text=('把格子 (%d,%d) 挂到哪个 CellTag 上？\n'
                  '单元标记属于某个标签（标签的运行期 CellTag）；添加后该 CellTag 的挂接数 +1。')
            % (x, y),
            wraplength=470, justify='left').pack(anchor='w')
        labels = ['%s（%s）· 现挂 %d 格 · CellTag %08X'
                  % ((c.get('trigger_name') or '（无名触发）'), (c.get('trigger') or '?'),
                     (c.get('count') or 0), c['cell_key']) for c in choices]
        cb = ttk.Combobox(frm, values=labels, state='readonly', width=60)
        cb.pack(anchor='w', fill='x', pady=(10, 0))
        cb.current(0)
        ret = {}

        def _ok(_ev=None):
            i = cb.current()
            if 0 <= i < len(choices):
                ret['i'] = i
            dlg.destroy()

        row = ttk.Frame(frm)
        row.pack(fill='x', pady=(12, 0))
        ttk.Button(row, text='取消', command=dlg.destroy).pack(side='right')
        ttk.Button(row, text='确定', command=_ok).pack(side='right', padx=(0, 6))
        dlg.bind('<Return>', _ok)
        dlg.bind('<Escape>', lambda e: dlg.destroy())
        dlg.wait_window()
        return ret.get('i')

    def mv_add_marker(self, x=None, y=None):
        """「＋ 添加标记」：把 (x, y)（默认选中格 / X、Y 框）挂到某个已有 CellTag 上。

        对应 `SaveDoc.add_cell_marker()`：`CellClass +80 ← CellTag 自键`、`CellTag +64 += 1`
        （原地 8 字节、存档长度不变；与「删该格标记」/ 拖动同构）。
        一格只能挂一个 CellTag；先删掉旧标记再挂新的。
        """
        if not self.doc:
            messagebox.showwarning('提示', '请先打开一个存档', parent=self)
            return
        if x is None or y is None:
            x = y = None
            tx = (self.mv_gx.get() or '').strip()
            ty = (self.mv_gy.get() or '').strip()
            if tx or ty:
                try:
                    x, y = int(tx), int(ty)
                except Exception:
                    self.status.set('X 和 Y 要一起填整数（现在是 “%s” / “%s”）' % (tx, ty))
                    return
            if x is None:
                sel = (getattr(self, 'mv_state', None) or {}).get('sel')
                if sel:
                    x, y = int(sel[0]), int(sel[1])
        if x is None:
            self.status.set('先在地图上点一格（或在 X / Y 填坐标），再点「＋ 添加标记」')
            return
        x, y = int(x), int(y)
        try:
            choices = self.doc.celltag_choices() or []
        except Exception as e:
            messagebox.showerror('读不到 CellTag', str(e), parent=self)
            return
        if not choices:
            messagebox.showinfo(
                '本档没有 CellTag',
                '单元标记必须挂在一个标签（CellTag）上，本档的触发集群里没有 CellTag 节点。\n'
                '请先到「触发」页新建一条触发，再回来添加单元标记。', parent=self)
            return
        i = self._mv_add_marker_dialog(x, y, choices)
        if i is None:
            return
        c = choices[i]
        try:
            info = self.doc.add_cell_marker(x, y, c['cell_key'])
        except Exception as e:
            messagebox.showerror('添加单元标记失败', str(e), parent=self)
            return
        st = getattr(self, 'mv_state', None)
        if st is not None:
            st['marks'] = None
        try:
            self.mv_canvas.delete('cellmark')
            self._mv_draw_markers(self.mv_canvas)
        except Exception:
            _swallow()
        try:
            self.mv_info.config(text=self._mv_info_text(x, y))
        except Exception:
            _swallow()
        self.status.set('已在 (%d,%d) 添加单元标记：CellTag %08X（%s）· 挂接数 %d → %d'
                        % (x, y, c['cell_key'],
                           c.get('trigger_name') or c.get('trigger') or '?',
                           info['count_before'], info['count_after']))

    def mv_list_markers(self):
        """列出全部单元标记：双击跳格、可多选删除（§SOV12）。"""
        if not self.doc:
            messagebox.showwarning('提示', '请先打开一个存档', parent=self)
            return
        try:
            marks = self._mv_marks_data()
        except Exception as e:
            messagebox.showerror('读不到单元标记', str(e), parent=self)
            return
        if not marks:
            messagebox.showinfo('没有单元标记',
                                '这份存档里没有任何 CellTag 挂接点。', parent=self)
            return
        col = self._mv_mark_color_map(marks)
        dlg = tk.Toplevel(self)
        dlg.title('单元标记（CellTag 挂接点）· 共 %d 个' % len(marks))
        dlg.transient(self)
        dlg.minsize(560, 320)
        frm = ttk.Frame(dlg, padding=8)
        frm.pack(fill='both', expand=True)
        ttk.Label(frm, text='双击一行 = 跳到该格；选中多行可一次删除。'
                            '在地图上左键按住绿圈黄叉可直接拖动，选中格按 Delete 也可删。只改存档，不写 .map。',
                  foreground=ui_theme.T['muted']).pack(anchor='w', pady=(0, 6))
        wrap = ttk.Frame(frm)
        wrap.pack(fill='both', expand=True)
        tv = ttk.Treeview(wrap, columns=('x', 'y', 'cell', 'tag', 'trig', 'cnt'),
                          show='headings', height=16, selectmode='extended')
        for cid, txt, w in (('x', 'X', 50), ('y', 'Y', 50), ('cell', 'CellTag', 90),
                            ('tag', '标签', 90), ('trig', '触发', 200), ('cnt', '挂接', 55)):
            tv.heading(cid, text=txt)
            tv.column(cid, width=w, anchor='center' if cid != 'trig' else 'w')
        ys = ttk.Scrollbar(wrap, orient='vertical', command=tv.yview)
        tv.configure(yscrollcommand=ys.set)
        tv.pack(side='left', fill='both', expand=True)
        ys.pack(side='right', fill='y')
        for i, m in enumerate(marks):
            tv.insert('', 'end', iid=str(i), values=(
                m['x'], m['y'], '%08X' % m['cell_key'], '%08X' % m['tag_key'],
                m.get('trigger_name') or (m.get('trigger') or '?'), m['count']))
        row = ttk.Frame(frm)
        row.pack(side='bottom', fill='x', pady=(8, 0))

        def _goto(_ev=None):
            sel = tv.selection()
            if not sel:
                return
            m = marks[int(sel[0])]
            self.mv_goto(m['x'], m['y'])
            self.status.set('已跳到单元标记 (%d,%d) ｜ CellTag %08X ｜ %s'
                            % (m['x'], m['y'], m['cell_key'],
                               m.get('trigger_name') or '?'))
        tv.bind('<Double-1>', _goto)

        def _del():
            sel = tv.selection()
            if not sel:
                messagebox.showinfo('提示', '先选中要删的行', parent=dlg)
                return
            picked = [marks[int(i)] for i in sel]
            head = '\n'.join('　· (%d,%d) CellTag %08X ｜ %s'
                             % (m['x'], m['y'], m['cell_key'],
                                m.get('trigger_name') or '?')
                             for m in picked[:12])
            if len(picked) > 12:
                head += '\n　… 还有 %d 个' % (len(picked) - 12)
            if not messagebox.askyesno(
                    '删除 %d 个单元标记' % len(picked),
                    '将从对应 CellTag 上解挂（挂接数各 −1），只改存档：\n\n%s\n\n'
                    '不可撤销，建议先「备份存档」。确定删除吗？' % head,
                    parent=dlg):
                return
            okn = 0
            errs = []
            for i, m in enumerate(picked):
                try:
                    self.doc.clear_cell_marker(m, rescan=(i == len(picked) - 1))
                    okn += 1
                except Exception as e:
                    errs.append('(%d,%d) %s' % (m['x'], m['y'], e))
            self.mv_state['marks'] = None
            try:
                self.mv_canvas.delete('cellmark')
                self._mv_draw_markers(self.mv_canvas)
                self.mv_info.config(text=self._mv_info_text(*self.mv_state['sel'])
                                    if self.mv_state.get('sel') else '')
            except Exception:
                _swallow()
            dlg.destroy()
            if errs:
                messagebox.showwarning('部分没删成', '\n'.join(errs[:8]), parent=self)
            self.status.set('已删除 %d 个单元标记%s' % (
                okn, '，%d 个失败' % len(errs) if errs else ''))

        ttk.Button(row, text='跳到该格（或双击行）', command=_goto).pack(side='left')
        ttk.Button(row, text='🗑 删除选中', command=_del).pack(side='left', padx=(8, 0))
        ttk.Button(row, text='关闭', command=dlg.destroy).pack(side='right')

    # ---------------- 地形来源（§280） ----------------
    TERR_SRC_MODES = ('地图', '地图+存档补格', '存档')

    def _mv_on_terr_toggle(self):
        """「树/石」勾选回调：记住玩家动过手，再重绘。"""
        self._mv_terr_explicit = True
        self.mv_render()

    def _mv_tree_on(self):
        """树/石是否要画（★默认开；玩家手动取消「树/石」后按勾选状态）。"""
        try:
            return bool(self.mv_terr.get())
        except Exception:
            return True

    def _mv_terr_mode(self):
        """当前地形来源档位 → `'map'` / `'merge'` / `'save'`（控件不在时按"地图"）。"""
        try:
            v = self.mv_terr_src.get()
        except Exception:
            v = '地图'
        if v.startswith('存档') and '补' not in v:
            return 'save'
        if '补' in v:
            return 'merge'
        return 'map'

    def _mv_on_theater(self):
        """★§285：换剧场只变配色（tile→颜色/贴图映射），格子数据不动 ⇒ 直接重载地形。"""
        if getattr(self, '_mv_terr_sync', False):
            return
        self.mv_theater = self.mv_theater_var.get()
        # ★2026-12-26：用户手动选了剧场 ⇒ 关掉自动推断（尊重手动）
        self.mv_theater_manual = True
        p = (getattr(self, 'mv_state', None) or {}).get('path')
        try:
            if p:
                self.mv_load(p)        # 有地图：地图的 [Basic] Theater 优先，这里只是提醒
            else:
                self.mv_load(None)
            self.status.set('剧场已切到 %s（只改配色，格子/选位/放置不受影响）' % self.mv_theater)
        except Exception as e:
            self.status.set('切剧场失败：%s' % e)

    def _mv_on_terr_src(self, *_):
        """下拉变了 ⇒ 同步旧 BooleanVar，然后重载地形。"""
        if getattr(self, '_mv_terr_sync', False):
            return
        self._mv_terr_sync = True
        try:
            self.mv_src_save.set(self._mv_terr_mode() == 'save')
        except Exception:
            _swallow()
        finally:
            self._mv_terr_sync = False
        self._mv_reload_terrain()

    def _mv_on_src_save(self, *_):
        """旧 BooleanVar 被外部改动（自检/老脚本）⇒ 反写下拉。"""
        if getattr(self, '_mv_terr_sync', False):
            return
        self._mv_terr_sync = True
        try:
            if self.mv_src_save.get():
                self.mv_terr_src.set('存档')
            elif self._mv_terr_mode() == 'save':
                self.mv_terr_src.set('地图')
        except Exception:
            _swallow()
        finally:
            self._mv_terr_sync = False

    def _mv_reload_terrain(self):
        """切换地形来源 ⇒ 重新装载地形（同一个地图文件不动）。"""
        p = (getattr(self, 'mv_state', None) or {}).get('path')
        if not self.doc:
            return
        try:
            self.mv_load(p)          # ★§285：p 可以为空（= 只用存档地形）
        except Exception as e:
            self.status.set('重载地形失败：%s' % e)

    def _mv_toggle_units(self):
        """勾/取消「单位」：**只重画单位这一层**，不动底图、也不改缩放。

        ★★2026-11-07（玩家：「点击单位后 地图会放大20倍 会卡一会儿 有没有优化空间」）：
          旧行为是"勾上就自动把缩放拉到 20 倍并整图重绘"（20 倍 = 7880×7840 = 6180 万像素，
          实测 5.2 秒）。两条都不必要：
            · 单位标记本来就是**画布图元**（不是烘焙进底图的），可以单独删/画；
            · 倍率门槛已放宽到 5 倍（方块随倍率缩放），8 倍下就看得清。
          现在是毫秒级：`delete('unit')` + 只画单位。
        """
        c = self.mv_canvas
        st = getattr(self, 'mv_state', None) or {}
        if not st.get('ok') and not st.get('canv'):
            return
        # ★2026-12-26：真图模式下「单位」开关管的是**烘焙进底图的 SHP 精灵层**
        #   （单位 + 建筑，含所属方换色/影子）⇒ 切换必须整图重渲染；
        #   未贴图的（体素载具等）仍用方块标记画在画布上。
        if self._mv_tm_on():
            try:
                self._mv_render_true()
                tm = st.get('tm') or {}
                if self.mv_units.get():
                    self.status.set('已显示真实单位 %d 个 / 建筑 %d 栋（附加动画 %d 层；'
                                    '体素炮塔 %d 座、体素载具已画；未贴图 %d 个画方块）'
                                    % (tm.get('units', 0), tm.get('blds', 0),
                                       tm.get('baux', 0), tm.get('btur_vxl', 0),
                                       len(tm.get('ufb') or []) + len(tm.get('bfb') or [])))
                else:
                    self.status.set('已隐藏单位/建筑（SHP 精灵层）')
            except Exception as e:
                try:
                    self.status.set('重绘单位/建筑失败：%s' % e)
                except Exception:
                    _swallow()
            return
        try:
            c.delete('unit')
            if self.mv_units.get():
                n = self._mv_draw_units(c)
                s = int(st.get('scale') or 8)
                if n:
                    self.status.set('已显示 %d 个单位位置（%d 倍；滚轮/± 放大看细节）' % (n, s))
                elif s < 5:
                    self.status.set('单位标记要 5 倍以上才画（当前 %d 倍，点「+」或滚轮放大）' % s)
                else:
                    self.status.set('这份存档没读到带坐标的单位')
            else:
                self.status.set('已隐藏单位标记')
        except Exception as e:
            try:
                self.status.set('画单位标记失败：%s' % e)
            except Exception:
                _swallow()

    def _mv_unit_rows(self):
        """单位**完整记录**（含 class/facing）→ `[dict]`（缓存 `mv_state['udata']`）。

        ★数据源用 `doc.unit_records()`（单位实例记录，权威）而不是 `house_placements()`：
          后者是"建筑与单位混排"的布置表，在**测试/重开局的档里经常是空的**
          （实测 `SAVE5AF1` / `SAVE26E9` 都是 0 条），只有正儿八经的任务档才有内容。
          `unit_records()` 在 `光棱 飞碟干净.SAV` 上读出 1420 条（1365 条带坐标）、耗时 0.4 秒，
          其中 55 条没有坐标 = 模板/未部署的记录，直接丢掉。
        """
        st = self.mv_state
        if st.get('udata') is not None:
            return st['udata']
        out = []
        if self.doc:
            try:
                for r in (self.doc.unit_records() or []):
                    x, y = r.get('x'), r.get('y')
                    if x is None or y is None:
                        continue
                    try:
                        facing = int(r.get('facing') or 0) & 0xFFFF
                    except (TypeError, ValueError):
                        facing = 0
                    out.append({'x': int(x), 'y': int(y),
                                'type': str(r.get('type') or '?'),
                                'house': str(r.get('house') or ''),
                                'class': str(r.get('class') or ''),
                                'facing': facing})
            except Exception:
                out = []
        st['udata'] = out
        return out

    def _mv_units(self):
        """存档里的**单位**（步兵/载具实例记录）→ `[(x, y, 类型, 所属方)]`（旧接口）。"""
        return [(r['x'], r['y'], r['type'], r['house']) for r in self._mv_unit_rows()]

    def _mv_house_colors(self):
        """本局所属方实际颜色 `{house小写名: (r,g,b)}`（读存档 House `+0x570D`，不碰 Tk 控件）。"""
        out = {}
        if not self.doc:
            return out
        try:
            names = list(self.doc.house_keys() or {})
        except Exception:
            names = []
        for nm in names:
            try:
                rgb = self.doc.house_rgb(nm)
            except Exception:
                rgb = None
            if rgb:
                out[str(nm).strip().lower()] = rgb
        return out

    def _mv_blds(self):
        """存档里的**建筑** → `[{'x','y','type','house'}]`（house 键转名字；缓存 `bdata`）。"""
        st = self.mv_state
        if st.get('bdata') is not None:
            return st['bdata']
        gk = {}
        try:
            gk = {v: k for k, v in (self.doc.house_keys() or {}).items()}
        except Exception:
            gk = {}
        out = []
        for b in (st.get('blds') or []):
            x, y = b.get('x'), b.get('y')
            if x is None or y is None:
                continue
            h = b.get('house')
            if isinstance(h, int) or (isinstance(h, str) and h.isdigit()):
                try:
                    h = gk.get(int(h), str(h))
                except (TypeError, ValueError):
                    h = str(h)
            out.append({'x': int(x), 'y': int(y),
                        'type': str(b.get('type') or '?'),
                        'house': str(h or '')})
        st['bdata'] = out
        return out

    def _mv_terr_text(self, x, y):
        """信息栏补充文字：该格有没有 Terrain 对象（树/石/路牌）或弹坑。"""
        out = ''
        try:
            t = self.doc.terrain_at(x, y) if self.doc else None
            if t:
                out += '　地形对象：%s（HP %s）' % (t.get('type'), t.get('hp'))
        except Exception:
            _swallow()
        try:
            sm = self.doc.smudge_at_save(x, y) if self.doc else None
            if sm:
                out += '　弹坑：%s（%d×%d）' % (sm['name'], sm['w'], sm['h'])
        except Exception:
            _swallow()
        return out

    def _mv_draw_terrain(self, c):
        """Terrain 对象（树 / 石头 / 路牌 / 花…）标记 —— 深绿圆点，勾选框「树/石」控制（默认关）。

        ★§281：树/石头是**独立对象类**（CLSID `ce2d270e…`），不是覆盖物、也不是地形贴图，
          但它**占格**（`+0x138` 的 `0x10` 位）⇒ 那格不能放单位/建筑。
          默认关是因为量大（大档 3334 棵），全画会盖住地形。
        """
        if not (self.mv_terr.get() if hasattr(self, 'mv_terr') else False):
            return 0
        if self._mv_tm_on():
            return self._mv_tm_draw_terrain(c)
        st = self.mv_state
        s = int(st.get('scale') or 8)
        sx = s * self._mv_xscale()
        if s < 2:                      # 1 倍时一格 1 像素，画不出东西
            return 0
        try:
            ts = self.doc.terrain_objects()
        except Exception:
            return 0
        if not ts:
            return 0
        d = max(3.0, min(s - 1, s * 0.66))
        n = 0
        for t in ts:
            x, y = t.get('x'), t.get('y')
            if not isinstance(x, int) or not isinstance(y, int):
                continue
            x, y = self._mv_cell(x, y)                  # ★旋转：存档坐标 → 显示坐标
            cx, cy = x * sx + sx / 2.0, y * s + s / 2.0
            c.create_oval(cx - d / 2.0, cy - d / 2.0, cx + d / 2.0, cy + d / 2.0,
                          fill=ui_theme.MAP['terrain'], outline=ui_theme.MAP['terrain_line'], width=1, tags=('terr',))
            n += 1
        return n

    def _mv_draw_units(self, c):
        """单位标记（勾了「单位」就画）：琥珀色小方块 + 白描边，同格多台标 ×N。

        ★★2026-11-07 改（玩家：「勾单位后跳 20 倍，卡一会儿」）：
          以前门槛是 **≥20 倍**（所以勾选时要把视图强行拉到 20 倍，那一下 5 秒）。
          现在门槛降到 **5 倍**，方块尺寸随倍率线性缩放（`s*0.32`，夹在 2..11 像素）：
            · 8 倍 ⇒ 每格 8px、方块约 5px ⇒ 一眼能看出"这格有单位"；
            · 20 倍以上 ⇒ 方块封顶 11px，不再变大；「×N」只在 ≥14 倍才标，
              否则低倍率下文字会把邻格糊住。

        ★为什么不按敌我上色：`houses()` 的 `is_player` 在部分档上不可靠 ——
          实测 `光棱 飞碟干净.SAV` 判成 `Russians`，可档里 1365 台单位**一台 Russians 都没有**
          （Alliance/Americans/YuriCountry），照它上色会全画成"敌方"。
          按玩家"编号别猜"的一贯要求，这里只标位置，不猜阵营。
        """
        st = self.mv_state
        if self._mv_tm_on():
            return self._mv_tm_draw_units(c)
        s = int(st.get('scale') or 8)
        sx = s * self._mv_xscale()
        if s < 5:                      # 5 倍以下方块会盖住邻格，看不出东西
            return 0
        if not (self.mv_units.get() if hasattr(self, 'mv_units') else False):
            return 0
        W, H = self._mv_disp_size()             # ★旋转：按显示空间判边界
        us = self._mv_units()
        if not us:
            return 0
        # ★2026-11-07：按**显示格**合并（俯视时两个 iso 半格压在同一格，
        #   分开画会得到两个完全重叠的方块；合并后 ×N 显示这一格的总台数）。
        per = {}
        for x0, y0, _t, _h in us:
            d = self._mv_cell(x0, y0)
            per[d] = per.get(d, 0) + 1
        r = max(2.0, min(11.0, s * 0.32))       # ★随倍率缩放：8 倍≈2.6px、20 倍≈6.4px
        n = 0
        for (x, y), cnt in per.items():
            if not (0 <= x < W and 0 <= y < H):
                continue
            cx, cy = x * sx + sx / 2.0, y * s + s / 2.0
            c.create_rectangle(cx - r, cy - r, cx + r, cy + r, fill=ui_theme.MAP['unit'],
                               outline=ui_theme.T['on_dark'], width=1, tags=('unit',))
            if cnt > 1 and s >= 14:              # 低倍率不标 ×N（会糊住邻格）
                c.create_text(cx, cy - r - 6, text='×%d' % cnt, fill=ui_theme.T['ink'],
                              font=('Consolas', 8, 'bold'), tags=('unit',))
            n += 1
        return n

    def _mv_grid_safe(self):
        """网格模式的入口：任何异常都在画布上写清楚，绝不留黑屏。"""
        try:
            self._mv_render_grid()
        except Exception:
            import traceback
            try:
                self.mv_canvas.delete('all')
                self.mv_canvas.create_text(
                    16, 16, anchor='nw', fill=ui_theme.T['danger'], width=880, justify='left',
                    text='网格绘制出错（请把这段发给开发者）：\n\n' + traceback.format_exc()[-900:])
            except Exception:
                _swallow()

    def _mv_render_grid(self):
        """**无地图模式**：按坐标范围画格子 —— 依然可以点选格子（触发法放置不需要地图）。"""
        st = self.mv_state
        c = self.mv_canvas
        W0, H0 = self._mv_dims()            # 原始（存档）坐标空间
        st['size0'] = (int(W0), int(H0))
        if self._mv_rot_kind_now() in (1, 3):   # ★2026-11-07 旋转：90°/270° 宽高互换
            W, H = int(H0), int(W0)
        else:
            W, H = int(W0), int(H0)
        st['canv'] = (int(W), int(H))       # ★§SOV11：网格模式的画布格子数
        s = max(2, int(st.get('scale') or 8))
        st['scale'] = s
        st['canv_scale'] = int(s)           # ★2026-12-26：记渲染时的 scale（配套 canv 用）
        bld, unit, wp = self._mv_grid_data()
        c.delete('all')
        c.configure(scrollregion=(0, 0, W * s, H * s))
        c.create_rectangle(0, 0, W * s, H * s, fill=ui_theme.MAP['ground'], outline='')
        for x in range(0, W + 1):
            c.create_line(x * s, 0, x * s, H * s, fill=ui_theme.MAP['grid'] if x % 10 else ui_theme.MAP['grid_major'])
        for y in range(0, H + 1):
            c.create_line(0, y * s, W * s, y * s, fill=ui_theme.MAP['grid'] if y % 10 else ui_theme.MAP['grid_major'])
        # ★旋转后刻度仍写**存档坐标**（玩家定位/日志都是原始坐标）：
        #   k=1 左旋：横轴=存档 y，纵轴=W0-1-x；k=2：两轴都反向；k=3 右旋：横轴=H0-1-y，纵轴=存档 x
        _rk = self._mv_rot_kind_now()
        for x in range(0, W, 10):
            if _rk == 2:
                _lh = int(W0) - 1 - x
            elif _rk == 3:
                _lh = int(H0) - 1 - x
            else:
                _lh = x
            c.create_text(x * s + 2, 2, text=str(_lh), anchor='nw',
                          fill=ui_theme.MAP['grid_text'], font=('Consolas', 7))
        for y in range(0, H, 10):
            if _rk == 1:
                _lv = int(W0) - 1 - y
            elif _rk == 2:
                _lv = int(H0) - 1 - y
            else:
                _lv = y
            c.create_text(2, y * s + 2, text=str(_lv), anchor='nw',
                          fill=ui_theme.MAP['grid_text'], font=('Consolas', 7))
        for (x0, y0), t in bld.items():
            x, y = self._mv_cell(x0, y0)
            if x < W and y < H:
                c.create_rectangle(x * s, y * s, (x + 1) * s, (y + 1) * s,
                                   fill=ui_theme.MAP['building'], outline='', stipple='gray50')
        # ★§267：单位标记改成与地图模式同一套画法（默认关 + ≥5 倍才画），
        #   原来"一直画蓝椭圆"的行为撤掉 —— 小比例下几百个单位糊成一片，看不出东西。
        # ★§266：路径点（与地图模式同一套画法：地编同款绿旗+蓝底黄字编号牌；灰=只有地图有）
        if bool(self.mv_wp.get() if hasattr(self, 'mv_wp') else True):
            try:
                self._mv_draw_waypoints(c)
            except Exception:
                for n, (x0, y0) in wp.items():
                    x, y = self._mv_cell(x0, y0)
                    if x < W and y < H:
                        c.create_text(x * s + s / 2, y * s + s / 2, text=str(n),
                                      fill=ui_theme.MAP['wp_text'], font=('Consolas', 7))
        try:
            self._mv_draw_markers(c)      # ★§SOV12：单元标记
        except Exception:
            _swallow()
        try:
            self._mv_draw_terrain(c)
        except Exception:
            _swallow()
        # §283：覆盖物标记（默认开；画在树/石之下、单位之上）
        try:
            self._mv_draw_overlays(c)
        except Exception:
            _swallow()
        try:
            self._mv_draw_units(c)
        except Exception:
            _swallow()
        try:
            self._mv_draw_sel()
        except Exception:
            _swallow()
        try:
            self._mv_fill_wp_combo()
        except Exception:
            _swallow()
        self._mv_redraw_placed_marks()
        self._mv_after_full_render_layers()

    def _ovl_colors(self):
        """覆盖物索引 → 颜色（按类别，一次算好给整张图用）。

        ★颜色只按"**挡不挡路**"这一条分档（`overlay_blocks_placement` 是唯一判据）：
          金 = 矿/宝石（不挡）／深灰 = 一切挡路的（墙·沙袋·铁丝网·石头·`Land=Rock`）
          蓝 = 桥面·铁轨·低桥（改地块但能过）／浅灰 = 其它
        """
        out = {}
        try:
            info = self.doc.overlay_type_info(self._mv_rules_path()) or {}
        except Exception:
            info = {}
        for idx in info:
            try:
                blocks = self.doc.overlay_blocks_placement(idx, self._mv_rules_path())
            except Exception:
                blocks = False
            d = info.get(idx) or {}
            if d.get('tiberium'):
                col = ui_theme.MAP['ore']          # 矿 / 宝石
            elif blocks:
                col = ui_theme.MAP['block']          # 挡路的一律深灰
            elif d.get('overrides') or d.get('land'):
                col = ui_theme.MAP['bridge']          # 桥面 / 铁轨 / 低桥（改地块但能走）
            else:
                col = ui_theme.T['muted_soft']          # 其它
            out[idx] = col
        return out

    def _mv_draw_overlays(self, c):
        """覆盖物标记（§283）—— 勾了「覆盖物」就画，画在树/石之下、单位之上。

        数据源 = 格对象 `+0x58`（存档自己记的），绝不从 .MAP 猜。
        颜色见 `_ovl_colors()`：金=矿/宝石、深灰=墙/沙袋/铁丝网、褐=石头、蓝=桥面/铁轨。
        1 倍时一格 1 像素画不出东西，`scale < 3` 直接不画。
        """
        if not (self.mv_ovl.get() if hasattr(self, 'mv_ovl') else True):
            return 0
        if self._mv_tm_on():
            return self._mv_tm_draw_overlays(c)
        st = self.mv_state
        s = int(st.get('scale') or 8)
        sx = s * self._mv_xscale()
        if s < 3:
            return 0
        try:
            cells = self.doc.overlay_cells()
        except Exception:
            return 0
        if not cells:
            return 0
        W, H = self._mv_disp_size()             # ★旋转：按显示空间判边界
        cols = self._ovl_colors()
        d = max(2.0, min(s - 1, s * 0.5))
        n = 0
        for (x0, y0), idx in cells.items():
            x, y = self._mv_cell(x0, y0)
            if not (0 <= x < W and 0 <= y < H):
                continue
            col = cols.get(idx, ui_theme.T['muted_soft'])
            cx, cy = x * sx + sx / 2.0, y * s + s / 2.0
            if col == ui_theme.MAP['block']:            # 墙类：实心方块（一眼看出"这格不能放"）
                c.create_rectangle(cx - d / 2.0, cy - d / 2.0, cx + d / 2.0, cy + d / 2.0,
                                   fill=col, outline=ui_theme.MAP['outline_soft'], width=1, tags=('ovl',))
            else:                            # 其它：圆点
                c.create_oval(cx - d / 2.0, cy - d / 2.0, cx + d / 2.0, cy + d / 2.0,
                              fill=col, outline=ui_theme.T['on_dark'] if col == ui_theme.MAP['ore'] else '',
                              width=1, tags=('ovl',))
            n += 1
        return n

    def mv_render(self):
        import base64
        import map_render as mr
        # ★2026-11-07：手动重绘/勾选项重绘时，把还没执行的"合并缩放"任务撤掉，
        #   免得 130ms 后又被它按旧倍率覆盖一次（任务回调里会先把自己置空，不会自取消）。
        if getattr(self, '_mv_job', None):
            self._mv_cancel_render_job()
        st = getattr(self, 'mv_state', None)
        if not st:
            return
        if not st['ok'] or not st['mp']:
            if self.doc:
                self._mv_grid_safe()
            return
        # ★2026-12-26：真实地形（TMP）视图走独立渲染（真 TMP 贴图 + 2:1 等距）；
        #   失败就自动退掉开关、继续走下面的示意色块，保证不会黑屏。
        if self._mv_tm_on():
            try:
                self._mv_render_true()
            except Exception as _e_tm:
                # ★2026-12-26：失败时**临时**退回旧示意色块（不再 mv_true=False 永久关掉——
                #   真图是默认唯一视图、没有开关了；填好游戏目录/修好后点「重绘」即恢复真图）
                st['tm'] = None
                try:
                    self.status.set('真实地形渲染失败：%s —— 临时用示意色块（检查游戏目录后点重绘）'
                                    % _e_tm)
                except Exception:
                    _swallow()
            else:
                return
        # ★★§SOV11：选中格**不再烘焙进位图**（原来每次点格子都要整图重渲染：
        #   509×493 @10 倍 = 2.5 秒）。现在选中框是画布图元，点选/跳转只更新这一层。
        # ★2026-11-07 旋转：先按**原始**数据算出坐标空间 W0×H0（`_mv_cell` 靠它做映射），
        #   再按需要旋转一份给渲染用 —— `st['mp']` / `st['blds']` 本身永远是原始数据。
        mp0, blds0 = st['mp'], st['blds']
        W0, H0 = mr.canvas_size(mp0, blds0)
        st['size0'] = (int(W0), int(H0))
        _rk = self._mv_rot_kind_now()
        if _rk == 4:
            # ★俯视：等距逆变换，菱形展开成矩形（玩家 2026-11-07 要的那个效果）
            mp, blds, _osz, _oinfo = mr.ortho_map(mp0, blds0)
            st['ortho'] = dict(_oinfo, size=tuple(_osz))
        elif _rk:
            st['ortho'] = None
            mp, blds, _sz = mr.rot_map(mp0, blds0, (W0, H0), kind=_rk)
        else:
            st['ortho'] = None
            mp, blds = mp0, blds0
        W, H, buf, meta = mr.render_rgb(mp, blds, st['scale'],
                                        sel=None, grid=bool(self.mv_grid.get()),
                                        xscale=self._mv_xscale())
        st['canv'] = (int(W), int(H))       # ★§SOV11：居中/越界要用**这块画布**的格子数
        # ★2026-12-26：记下**渲染时用的 scale** —— canv 是像素，
        #   要除回格数必须用同一个 scale（用当前 scale 会算错）。
        st['canv_scale'] = int(st.get('scale') or 1)
        # ★2026-11-07：PNG 用 level=1 —— 大图（20 倍 = 6180 万像素）压缩从 0.84s 降到 0.37s，
        #   体积 1.2MB→3.4MB 只多占几兆内存，玩家体感是"少等半秒"。
        png = mr.to_png(meta['px'][0], meta['px'][1], buf, level=1)
        try:
            st['img'] = tk.PhotoImage(data=base64.b64encode(png))
        except tk.TclError:                 # 退路：落临时文件再读
            import tempfile
            fp = os.path.join(tempfile.gettempdir(), '_ra2_mapview.png')
            open(fp, 'wb').write(png)
            st['img'] = tk.PhotoImage(file=fp)
        # ★2026-11-07 旋转：occupancy 必须按**原始**建筑算 —— `meta['occupancy']` 来自
        #   渲染用的（可能已旋转的）建筑表，键是显示坐标；信息栏查询用的是存档坐标。
        st['occ'] = mr.occupancy(st['blds'])
        c = self.mv_canvas
        c.delete('all')
        c.create_image(0, 0, anchor='nw', image=st['img'])
        # ★§266：路径点叠加（勾选框控制；画在地形图之上，缩放/重绘自动跟随）
        if bool(self.mv_wp.get() if hasattr(self, 'mv_wp') else True):
            try:
                self._mv_draw_waypoints(c)
            except Exception:
                _swallow()
        # ★§SOV12：单元标记（CellTag 挂接点，默认开；同一 CellTag 同色）
        try:
            self._mv_draw_markers(c)
        except Exception:
            _swallow()
        # ★§281：树/石标记（默认关；画在路径点之上、单位之下）
        try:
            self._mv_draw_terrain(c)
        except Exception:
            _swallow()
        # ★§283：覆盖物标记（默认开；画在树/石之下、单位之上）
        try:
            self._mv_draw_overlays(c)
        except Exception:
            _swallow()
        # ★§267：单位标记（默认关；≥5 倍才画，画在路径点之上）
        try:
            self._mv_draw_units(c)
        except Exception:
            _swallow()
        c.configure(scrollregion=(0, 0, meta['px'][0], meta['px'][1]))
        try:
            self._mv_draw_sel()
        except Exception:
            _swallow()
        # ★§SOV11：路径点下拉的候选 = 本图 [Waypoints] ∪ 存档里的号（渲染后必已就绪）
        try:
            self._mv_fill_wp_combo()
        except Exception:
            _swallow()

    # ====================================================================== #
    #  ★2026-12-26 真实地形（TMP）视图 —— 向地编看齐
    #    core/tile_render.py 负责：westwood_pad+crc32 查 MIX → ra2md.mix/localmd.mix
    #    的 temperatmd.ini（tile_id → `{FileName}{NN}.tem`）→ isotemp/isotemmd.mix 取
    #    TMP → 菱形解包（无 RLE）+ isotem.pal 上色 → 2:1 等距（60×30 tile）拼图。
    #    这里只管「画到画布上 + 叠加层的像素坐标 + 点选/居中/缩放锚点」。
    #    ★只在「原始」方向用：真图自带等距几何，旋转/俯视都是另一种画法，不混用。
    # ====================================================================== #
    def _mv_tm_on(self):
        """真实地形模式是否生效（开关打开 + 有地图）。"""
        st = getattr(self, 'mv_state', None) or {}
        try:
            return bool(getattr(self, 'mv_true', None) is not None
                        and self.mv_true.get() and st.get('ok') and st.get('mp'))
        except Exception:
            return False

    def _mv_extra_dirs(self, gdir=''):
        """存档所在目录作为附加散装文件搜索目录（★2026-12-30）。

        玩家存档在 `D:\\YURI`（散装 `CGMIAM07.shp`、`SAKURA.URB` 都在旁边），而界面
        「游戏目录」框可能停在 `E:\\YURI` ⇒ 光读 `gdir` 会漏掉存档目录的散装模型/地形。
        把存档目录传给 `GameVfs(extra_dirs=...)`，它优先于 `gdir` 的散文件与 MIX。
        """
        try:
            p = getattr(self.doc, 'path', '') if self.doc else ''
            if p and os.path.isfile(str(p)):
                d = os.path.dirname(os.path.abspath(str(p)))
                if not gdir or (os.path.normcase(os.path.normpath(d))
                                != os.path.normcase(os.path.normpath(str(gdir)))):
                    return [d]
        except Exception:
            _swallow()
        return []

    def _mv_tm_vfs(self, gdir, extra_dirs=None):
        """按 (游戏目录, 存档目录等附加目录) 缓存一份 GameVfs（扫 MIX 索引要时间，别每次重建）。"""
        if extra_dirs is None:
            extra_dirs = self._mv_extra_dirs(gdir)
        key = (gdir, tuple(extra_dirs or ()))
        v = getattr(self, '_mv_vfs_cache', None)
        if v is None or v[0] != key:
            import tile_render as tr
            v = (key, tr.GameVfs(gdir, extra_dirs=extra_dirs))
            self._mv_vfs_cache = v
        return v[1]

    def _mv_tm_geom(self):
        return (getattr(self, 'mv_state', None) or {}).get('tm') or {}

    # ------------------------------------------------------------------ #
    #  放置后「实时可见 + 明确提示」层（2026-12-30）
    #  ★为什么不用放置后全量 mv_render()：
    #    真图模式 render_true_map 每次纯 Python 重拼整张 TMP 底图，大图要数秒，
    #    且旧代码漏清 udata / bdata 缓存 ⇒ 玩家点完「放单位」又卡又看不到新东西。
    #    现在改为：立即失效数据缓存 + 在画布上以图元毫秒级画出「刚放置」标记牌
    #    （绿色闪烁圈 + 深绿底白字型号标签），并给出明确的「✅ 放置成功」提示。
    #    标记存入 st['placed_marks']，缩放/平移/后续重绘后由 _mv_redraw_placed_marks
    #    自动重画在最上层；想看完整烘焙贴图时手动点「重绘」即可（缓存已失效）。
    # ------------------------------------------------------------------ #
    def _mv_invalidate_entities_cache(self, bld=False):
        """单位/建筑/网格缓存一并作废（修复放单位漏清 udata、放建筑漏清 bdata）。"""
        st = getattr(self, 'mv_state', None) or {}
        if not st:
            return
        st['udata'] = None
        st['gdata'] = None
        if bld:
            st['bdata'] = None
            if self.doc:
                try:
                    st['blds'] = self.doc.buildings()
                except Exception:
                    _swallow()
            try:
                import map_render as mr
                st['occ'] = mr.occupancy(st.get('blds') or [])
            except Exception:
                _swallow()

    def _mv_placed_px(self, x, y):
        """存档格 (x,y) → 画布像素中心（真图 / 普通色块 / 网格三模式通用）。"""
        st = getattr(self, 'mv_state', None) or {}
        if self._mv_tm_on() and st.get('tm'):
            return self._mv_tm_c(x, y)
        s = self._mv_scale_now()
        ux, uy = self._mv_cell(x, y)
        sx = s * self._mv_xscale()
        return ((ux + 0.5) * sx, (uy + 0.5) * s)

    def _mv_redraw_placed_marks(self):
        """把 st['placed_marks'] 全部画到画布最上层（纯图元，毫秒级）。"""
        c = getattr(self, 'mv_canvas', None)
        st = getattr(self, 'mv_state', None) or {}
        if c is None:
            return
        try:
            c.delete('placed_mark')
        except Exception:
            _swallow()
        marks = st.get('placed_marks') or []
        for m in marks[-30:]:
            try:
                x, y = m['x'], m['y']
                kind = m.get('kind') or 'unit'
                label = (m.get('label') or '').strip()
                px, py = self._mv_placed_px(x, y)
                if kind == 'pending':
                    body_fill, edge, ring = '#FFB300', '#5D3A00', '#FFB300'
                elif kind == 'bld':
                    body_fill, edge, ring = '#2EE59D', '#0B3D24', '#00E676'
                else:
                    body_fill, edge, ring = '#22C55E', '#083B22', '#00E676'
                # 外圈定位环 + 落点主体块/点
                r = 11 if kind != 'bld' else 12
                c.create_oval(px - r - 4, py - r - 4, px + r + 4, py + r + 4,
                              outline=ring, width=2, tags=('placed_mark',))
                if kind == 'bld':
                    c.create_rectangle(px - 9, py - 9, px + 9, py + 9,
                                       fill=body_fill, outline=edge, width=2,
                                       tags=('placed_mark',))
                else:
                    c.create_oval(px - 8, py - 8, px + 8, py + 8,
                                  fill=body_fill, outline=edge, width=2,
                                  tags=('placed_mark',))
                txt = ('%s' % label) if label else ('%d,%d' % (x, y))
                if kind == 'pending':
                    txt = '待生成 ' + txt
                tid = c.create_text(px, py - 24, text=txt, fill='#FFFFFF',
                                    font=('Microsoft YaHei', 9, 'bold'),
                                    tags=('placed_mark',))
                bb = c.bbox(tid)
                if bb:
                    rid = c.create_rectangle(bb[0] - 5, bb[1] - 2, bb[2] + 5, bb[3] + 2,
                                             fill=('#8A5300' if kind == 'pending' else '#146C43'),
                                             outline='#FFFFFF', width=1,
                                             tags=('placed_mark',))
                    c.tag_lower(rid, tid)
            except Exception:
                _swallow()

    # ------------------------------------------------------------------ #
    #  真模型增量贴图（方案 A）+ 鼠标带模型连刷（方案 B）—— 2026-12-30
    #  贴图用 tile_render.entity_sprite_image（与全量 render_true_map 共用
    #  collect_entity_items，像素级对齐已验证：0.8ms/件，车体像素 0 差异），
    #  作为独立透明 PNG 图元叠在现有底图上，底图本身永不重算。
    # ------------------------------------------------------------------ #
    def _mv_spr_photo(self, tname, cls, x, y, house='', facing=0, kind='unit', alpha=1.0):
        """→ (photo_1x, dx_rel, dy_rel) 或 (None, None)：相对格菱形中心的像素偏移。"""
        hc = self._mv_house_colors()
        key = (kind, str(tname or '').upper(), str(cls or ''), str(house or ''),
               int(facing or 0) & 0xFFFF, round(float(alpha), 3),
               hc.get(str(house or '').strip().lower()))
        cache = getattr(self, '_mv_spr_cache', None)
        if cache is None:
            cache = self._mv_spr_cache = {}
        if key in cache:
            return cache[key]
        st = getattr(self, 'mv_state', None) or {}
        mp = st.get('mp')
        if not self.doc or not mp:
            return (None, None)
        gdir = (self.game_dir.get() or '').strip() if hasattr(self, 'game_dir') else ''
        if not gdir:
            gdir = getattr(self.doc, 'GAME_DIR', '') or getattr(SaveDoc, 'GAME_DIR', '') or ''
        if not gdir:
            return (None, None)
        try:
            import base64
            import tile_render as tr
            tdef = tr._theater_def(mp.get('theater'))
            vfs = self._mv_tm_vfs(gdir)
            tm = st.get('tm') or {}
            row = {'x': int(x), 'y': int(y), 'type': tname, 'house': house,
                   'class': cls or '', 'facing': int(facing or 0) & 0xFFFF}
            info = tr.entity_sprite_image(
                vfs, tdef, mp, row, kind=kind, terrain=mp.get('terrain'),
                lv0=int(tm.get('lv0') or 0), use_level=True,
                decl_size=tuple(mp.get('decl_size') or (0, 0)), alpha_scale=alpha,
                house_colors=hc)
            if not info:
                cache[key] = (None, None, None)
                return cache[key]
            img = tk.PhotoImage(data=base64.b64encode(info['png']))
            res = (img, info['x0'] - info['ax'], info['y0'] - info['ay'])
            cache[key] = res
            return res
        except Exception:
            _swallow()
            return (None, None, None)

    def _mv_place_sprite_on_canvas(self, tag, x, y, tname, house='', facing=0,
                                   cls='', kind='unit', alpha=1.0):
        """在画布贴一张（或半透明）真模型 sprite；成功返回 True。"""
        img, dxr, dyr = self._mv_spr_photo(tname, cls, x, y, house=house,
                                           facing=facing, kind=kind, alpha=alpha)
        if img is None:
            return False
        st = self.mv_state
        c = self.mv_canvas
        try:
            ax_c, ay_c = self._mv_placed_px(int(x), int(y))
            if self._mv_tm_on() and st.get('tm'):
                z = int(st['tm'].get('zoom') or 1)
                disp = img.zoom(z, z) if z > 1 else img
                left, top = ax_c + dxr * z, ay_c + dyr * z
            else:
                disp = img
                left, top = ax_c + dxr, ay_c + dyr
            cid = c.create_image(left, top, anchor='nw', image=disp, tags=(tag,))
            c.tag_raise(cid)
            # 防 GC 强引用（按图元 id 记，删除时顺带清）
            refs = getattr(self, '_mv_spr_refs', None)
            if refs is None:
                refs = self._mv_spr_refs = {}
            refs[cid] = disp
            return True
        except Exception:
            _swallow()
            return False

    def _mv_show_placed_sprite(self, x, y, tname, house='', facing=0, kind='unit'):
        """记录一个增量贴图并重画增量贴图层（最多保留最近 120 个）。"""
        st = self.mv_state
        lst = st.setdefault('placed_sprites', [])
        lst.append({'x': int(x), 'y': int(y), 'type': tname, 'house': house,
                    'facing': int(facing or 0) & 0xFFFF, 'kind': kind})
        if len(lst) > 120:
            del lst[:-120]
        return self._mv_redraw_placed_sprites() > 0

    def _mv_redraw_placed_sprites(self):
        c = getattr(self, 'mv_canvas', None)
        st = getattr(self, 'mv_state', None) or {}
        if c is None:
            return 0
        try:
            c.delete('placed_spr')
        except Exception:
            _swallow()
        refs = getattr(self, '_mv_spr_refs', None)
        if refs:
            for k in list(refs.keys()):
                refs.pop(k, None)
        n = 0
        for m in (st.get('placed_sprites') or [])[-120:]:
            ok = self._mv_place_sprite_on_canvas(
                'placed_spr', m['x'], m['y'], m['type'], house=m.get('house') or '',
                facing=m.get('facing') or 0, kind=m.get('kind') or 'unit', alpha=1.0)
            if ok:
                n += 1
        return n

    def _mv_after_full_render_layers(self):
        """全量重绘后的图元层同步：勾了「单位」则底图已含实体 ⇒ 清增量贴图防重影。"""
        st = getattr(self, 'mv_state', None) or {}
        c = getattr(self, 'mv_canvas', None)
        if c is None:
            return
        try:
            has_u = bool(self.mv_units.get()) if hasattr(self, 'mv_units') else False
        except Exception:
            has_u = False
        if st.get('placed_sprites'):
            if has_u:
                st['placed_sprites'] = []
                try:
                    c.delete('placed_spr')
                except Exception:
                    _swallow()
            else:
                self._mv_redraw_placed_sprites()
        # 若正开着连刷，全量重绘会抹掉画布图元 ⇒ 把 ghost 补回来
        bst = getattr(self, '_mv_brush_st', None) or {}
        if bst.get('on') and bst.get('cell'):
            self._mv_brush_draw_ghost(bst['cell'])
        # 树/石「待写入」残影（brush_pending）同样补回
        try:
            if bst.get('tree_pending'):
                self._mv_redraw_tree_pending()
        except Exception:
            _swallow()

    # ---------------- 连刷（方案 B） ---------------- #
    def mv_arm_place(self, kind='unit'):
        """「放单位」/建筑「放置」/覆盖物「放置」/「种树/放石」按钮入口：把当前选中的型号粘到鼠标上。

        每次点击都按当前下拉框型号刷新手持对象（方便换型号后直接再点按钮切换），
        在地图上单击或双击地面放置，右键或 Esc 收回鼠标。
        """
        if kind not in ('bld', 'ovl', 'tree'):
            kind = 'unit'
        if getattr(self, '_mv_brush_st', None) and self._mv_brush_st.get('on'):
            self._mv_brush_stop('重新手持')
        self._mv_brush_start(kind=kind)

    def mv_toggle_brush(self):
        """「连刷」按钮开关：开启/关闭单位手持放置。"""
        bst = getattr(self, '_mv_brush_st', None) or {}
        if bst.get('on'):
            self._mv_brush_stop()
        else:
            self._mv_brush_start(kind='unit')

    def _mv_brush_start(self, kind='unit'):
        if not self.doc:
            messagebox.showwarning('放置', '请先打开一个存档')
            return False
        kind = kind if kind in ('bld', 'ovl', 'tree') else 'unit'
        pp = None
        if kind == 'ovl':
            tp = getattr(self, 'terr_panel', None)
            err = '覆盖物面板未就绪。'
            if tp is not None:
                try:
                    pp, err = tp.parse_ovl_choice()
                except Exception as e:
                    pp, err = None, '读取覆盖物选择失败：%s' % e
            if pp is None:
                msg = err or '请先在「覆盖物」下拉框选好要放的类型。'
                self.status.set(msg)
                messagebox.showwarning('放置', msg)
                return False
            tname = pp.get('name') or ('#%s' % pp.get('idx'))
            house = ''
            fp = (1, 1)
        elif kind == 'tree':
            tp = getattr(self, 'terr_panel', None)
            err = '地形对象面板未就绪。'
            tname = None
            if tp is not None:
                try:
                    tname, err = tp.parse_tree_choice()
                except Exception as e:
                    tname, err = None, '读取树种选择失败：%s' % e
            if not tname:
                msg = err or '请先在「地形对象」下拉框选好树种/石头名称。'
                self.status.set(msg)
                messagebox.showwarning('放置', msg)
                return False
            house = ''
            fp = (1, 1)
        else:
            tname = self._picked_place_type(kind, quiet=False)
            if not tname:
                msg = ('请先在「建筑」下拉框选好要放置的建筑型号。' if kind == 'bld'
                       else '请先在「单位」下拉框选好要连刷的型号。')
                self.status.set(msg)
                messagebox.showwarning('放置', msg)
                return False
            house = self._picked_house('mv_house') if kind == 'bld' else self._picked_house('mv_u_house')
            fp = (1, 1)
            if kind == 'bld':
                try:
                    fp = tuple(int(v) for v in (self.doc.foundation_of(tname) or (1, 1)))
                except Exception:
                    fp = (1, 1)
        self._mv_brush_st = {
            'on': True, 'kind': kind, 'tname': tname, 'house': house, 'fp': fp,
            'ovl': pp, 'tree_pending': [], 'tree_job': None,
            'cell': None, 'placed': 0, 'skipped': 0, 'warns': [], 'recent_cells': set(),
        }
        try:
            self.btn_brush.config(text='连刷中' if kind == 'unit' else '连刷')
            self.btn_u_arm.config(text='手持中' if kind == 'unit' else '放单位')
            self.btn_bld_arm.config(text='放置中' if kind == 'bld' else '放置')
            tp = getattr(self, 'terr_panel', None)
            if tp is not None:
                tp.btn_add_ov.config(text='手持中' if kind == 'ovl' else '放置')
                tp.btn_add_tr.config(text='手持中' if kind == 'tree' else '种树/放石')
        except Exception:
            _swallow()
        try:
            self.mv_canvas.config(cursor='crosshair')
            self.mv_canvas.focus_set()
        except Exception:
            _swallow()
        # 预暖一次贴图缓存，让鼠标上的 ghost 立即出现
        try:
            if kind == 'ovl':
                self._mv_ovl_ghost_photo(tname, pp.get('idx'), pp.get('data'))
            elif kind == 'tree':
                self._mv_tree_ghost_photo(tname, 0.62)
            else:
                self._mv_spr_photo(tname, 'vehicle' if kind == 'unit' else 'building',
                                   0, 0, house=house or '', facing=0,
                                   kind='building' if kind == 'bld' else 'unit', alpha=0.62)
        except Exception:
            _swallow()
        if kind == 'ovl':
            tip = ('已粘到鼠标上：移动地图鼠标出现覆盖物 %s 预览，单击地面放置（可连续放），'
                   '右键或按 Esc 收回鼠标。%s'
                   % (tname, '（替换本格已有覆盖物）' if pp.get('overwrite') else ''))
        elif kind == 'tree':
            tip = ('已粘到鼠标上：移动地图鼠标出现 %s 预览，单击地面连续种/放（停手松一下即批量写入），'
                   '右键或按 Esc 收回鼠标。' % tname)
        else:
            how = '引擎原生建造（模型完整，进游戏读档约 1 秒生成）' if kind == 'bld' else ''
            tip = ('已粘到鼠标上：移动地图鼠标出现 %s 预览，单击或双击地面放置（可连续放），'
                   '右键或按 Esc 收回鼠标。%s' % (tname, ('方式：' + how) if how else ''))
        self.status.set(tip)
        self.mv_info.config(text='🖌 ' + tip, foreground=ui_theme.T['ok'])
        if kind == 'ovl':
            self._gift_log('[手持放置开始] 覆盖物 类型 %s（#%s，密度 %s，替换=%s）'
                           % (tname, pp.get('idx'), pp.get('density'),
                              '是' if pp.get('overwrite') else '否'))
        elif kind == 'tree':
            self._gift_log('[手持放置开始] 地形对象 树种 %s（左键连续点，停手后批量写入）' % tname)
        else:
            self._gift_log('[手持放置开始] %s 型号 %s（所属方 %s，地基 %sx%s）'
                           % ('建筑' if kind == 'bld' else '单位', tname, house or '沿用', fp[0], fp[1]))
        # 若鼠标当前已在画布上，立刻让模型出现在鼠标所在格
        try:
            w = self.mv_canvas.winfo_containing(*self.mv_canvas.winfo_pointerxy())
            if w is self.mv_canvas:
                class _E:
                    pass
                e = _E()
                e.x = self.mv_canvas.winfo_pointerx() - self.mv_canvas.winfo_rootx()
                e.y = self.mv_canvas.winfo_pointery() - self.mv_canvas.winfo_rooty()
                self._mv_brush_motion(e)
        except Exception:
            _swallow()
        return True

    def _mv_brush_stop(self, reason='', flush_pending=True):
        bst = getattr(self, '_mv_brush_st', None) or {}
        was_on = bool(bst.get('on'))
        # 种树/放石是攒批写入：收回鼠标前先把已点下的待写队列落完（换档作废则直接丢弃）
        if bst.get('kind') == 'tree' and (bst.get('tree_pending') or bst.get('tree_job')):
            job = bst.get('tree_job')
            bst['tree_job'] = None
            if job is not None:
                try:
                    self.after_cancel(job)
                except Exception:
                    _swallow()
            if flush_pending:
                try:
                    self._mv_brush_tree_flush()
                except Exception:
                    _swallow()
            else:
                n_drop = len(bst.get('tree_pending') or [])
                bst['tree_pending'] = []
                if n_drop:
                    bst['placed'] = max(0, int(bst.get('placed') or 0) - n_drop)
                try:
                    self.mv_canvas.delete('brush_pending')
                except Exception:
                    _swallow()
        bst['on'] = False
        self._mv_brush_st = bst
        try:
            self.mv_canvas.delete('brush_ghost')
            self.mv_canvas.delete('brush_pending')
            self.mv_canvas.config(cursor='')
            self.btn_brush.config(text='连刷')
            self.btn_u_arm.config(text='放单位')
            self.btn_bld_arm.config(text='放置')
            tp = getattr(self, 'terr_panel', None)
            if tp is not None:
                tp.btn_add_ov.config(text='放置')
                tp.btn_add_tr.config(text='种树/放石')
        except Exception:
            _swallow()
        if was_on:
            try:
                self._mv_brush_keep_status_until = time.time() + 1.5
            except Exception:
                _swallow()
            n, sk = int(bst.get('placed') or 0), int(bst.get('skipped') or 0)
            kind = bst.get('kind')
            if kind == 'bld':
                unit_lbl = ' 栋 '
            elif kind == 'ovl':
                unit_lbl = ' 个 '
            elif kind == 'tree':
                unit_lbl = ' 棵 '
            else:
                unit_lbl = ' 台 '
            msg = ('已收回鼠标（放置结束）：本次成功放置 %d%s%s（跳过 %d 个占用/不可放位置）。'
                   '修改已写入内存（未落盘），完成后点左上角「原地保存」或「另存为…」'
                   % (n, unit_lbl, bst.get('tname') or '', sk))
            self.status.set(msg)
            self.mv_info.config(text='✅ ' + msg, foreground=ui_theme.T['ok'])
            self._gift_log('[放置结束] %s（原因：%s）%s'
                           % (msg, reason or '手动结束',
                              ('｜警告汇总：' + '；'.join(bst['warns'][:6])) if bst.get('warns') else ''))

    def _mv_brush_esc(self, event=None):
        if (getattr(self, '_mv_brush_st', None) or {}).get('on'):
            self._mv_brush_stop('Esc')
            return 'break'
        return None

    def _mv_brush_cell_ok(self, x, y):
        """不弹窗的轻量可放判定（含建筑整个地基范围多格检查）。"""
        bst = getattr(self, '_mv_brush_st', None) or {}
        if bst.get('kind') == 'ovl':
            return self._mv_brush_ovl_cell_ok(x, y)
        if bst.get('kind') == 'tree':
            return self._mv_brush_tree_cell_ok(x, y)
        fw, fh = bst.get('fp') or (1, 1)
        for dx in range(int(fw)):
            for dy in range(int(fh)):
                gx, gy = int(x) + dx, int(y) + dy
                if (gx, gy) in (bst.get('recent_cells') or ()):
                    return False, '本次刚在该格放过'
                try:
                    if self.doc.cell_taken(gx, gy):
                        return False, '格子 (%d,%d) 已被占用' % (gx, gy)
                except Exception:
                    _swallow()
                try:
                    o = self.doc.cell_ovl_blocked(gx, gy,
                                                  ini_path=self._mv_rules_path(),
                                                  map_path=(self.mv_state or {}).get('path'))
                    if o:
                        return False, '(%d,%d) 有挡路覆盖物 %s' % (gx, gy, o.get('name') or o)
                except Exception:
                    _swallow()
        return True, ''

    # ---------------- 覆盖物手持连刷（2026-12-31 玩家要求：和放单位一样粘鼠标 / 右键取消） ----------------

    def _mv_brush_ovl_cell_ok(self, x, y):
        """手持覆盖物的轻量可放判定（不弹窗，口径与 SaveDoc.add_overlay 一致）。"""
        bst = getattr(self, '_mv_brush_st', None) or {}
        x, y = int(x), int(y)
        if (x, y) in (bst.get('recent_cells') or ()):
            return False, '本次刚在该格放过'
        doc = self.doc
        if doc is None:
            return False, '未打开存档'
        try:
            if (x, y) not in doc.cell_offsets():
                return False, '地图外或无此格'
        except Exception:
            _swallow()
            return False, '格子信息不可用'
        trees = bst.get('tree_cells')
        if trees is None:
            try:
                trees = bst['tree_cells'] = {(t.get('x'), t.get('y'))
                                             for t in (doc.terrain_objects() or [])}
            except Exception:
                trees = bst['tree_cells'] = set()
        if (x, y) in trees:
            return False, '该格有树/石头，不能叠放覆盖物'
        try:
            cur = doc.overlay_at(x, y)
            if cur is not None:
                if not (bst.get('ovl') or {}).get('overwrite'):
                    return False, '该格已有覆盖物'
                if doc.overlay_restricted_reason(cur, for_new=False):
                    return False, '原有覆盖物受限，不能替换'
        except Exception:
            _swallow()
        return True, ''

    # ---------------- 树/石手持连刷（2027-01-01 玩家要求：地形对象也做同样修改） ----------------

    def _mv_brush_tree_cell_ok(self, x, y):
        """手持树/石的轻量可放判定（不弹窗，口径与 SaveDoc.add_terrain_object 一致）。"""
        bst = getattr(self, '_mv_brush_st', None) or {}
        x, y = int(x), int(y)
        if (x, y) in (bst.get('recent_cells') or ()):
            return False, '本次刚在该格放过'
        doc = self.doc
        if doc is None:
            return False, '未打开存档'
        try:
            co = doc.cell_offsets().get((x, y))
        except Exception:
            co = None
        if co is None:
            return False, '地图外或无此格'
        trees = bst.get('tree_cells')
        if trees is None:
            try:
                trees = bst['tree_cells'] = {(t.get('x'), t.get('y'))
                                             for t in (doc.terrain_objects() or [])}
            except Exception:
                trees = bst['tree_cells'] = set()
        if (x, y) in trees:
            return False, '该格已有树/石头'
        try:
            import struct
            if struct.unpack_from('<I', doc.plain, co + doc.CELL_HEAD_OFF)[0] != 0:
                return False, '该格已被单位/建筑占用'
        except Exception:
            _swallow()
        try:
            cur = doc.overlay_at(x, y)
            if cur is not None:
                info = (doc.overlay_types_save() or {}).get(cur) or {}
                if not info.get('tiberium'):
                    return False, '该格有覆盖物 %s（树只能顶掉矿，非矿覆盖物挡路）' % (info.get('name') or '')
        except Exception:
            _swallow()
        return True, ''

    def _mv_ovl_ghost_data(self, x, y):
        """覆盖物 ghost 预览帧号：墙 = 四正方向邻格同款墙的连接掩码（与写入后引擎自动算的一致）。"""
        bst = getattr(self, '_mv_brush_st', None) or {}
        pp = bst.get('ovl') or {}
        idx = pp.get('idx')
        if idx is None:
            return 0
        if pp.get('wall'):
            m = 0
            try:
                oc = (self.doc.overlay_cells() or {}) if self.doc else {}
            except Exception:
                oc = {}
            for bit, (dx, dy) in ((1, (0, -1)), (2, (1, 0)), (4, (0, 1)), (8, (-1, 0))):
                try:
                    if oc.get((int(x) + dx, int(y) + dy)) == idx:
                        m |= bit
                except Exception:
                    _swallow()
            return m
        return int(pp.get('data') or 0)

    def _mv_ovl_ghost_photo(self, tname, ov_idx, data, alpha=0.62):
        """覆盖物单格半透明贴图 → `(photo_1x, dx, dy)` 或 `(None, None, None)`。

        贴图按 (idx, data, alpha) 缓存在 `tm_ctx['_ovl_ghost_cache']`（换图/换档 ctx
        重建即自动失效）；与真图底图共用 `tile_render.overlay_sprite_image` 同口径。
        """
        st = getattr(self, 'mv_state', None) or {}
        ctx = st.get('tm_ctx')
        if not ctx or not self.doc:
            return (None, None, None)
        if ov_idx is None:
            return (None, None, None)
        cache = ctx.get('_ovl_ghost_cache')
        if cache is None:
            cache = ctx['_ovl_ghost_cache'] = {}
        key = (int(ov_idx), int(data or 0), round(float(alpha), 3))
        if key in cache:
            return cache[key]
        try:
            import base64
            import tile_render as tr
            info = tr.overlay_sprite_image(ctx, 0, 0, int(ov_idx),
                                           data=int(data or 0), alpha_scale=alpha)
            if not info:
                cache[key] = (None, None, None)
                return cache[key]
            img = tk.PhotoImage(data=base64.b64encode(info['png']))
            res = (img, info['dx'], info['dy'])
            cache[key] = res
            return res
        except Exception:
            _swallow()
            cache[key] = (None, None, None)
            return cache[key]

    def _mv_place_ovl_ghost(self, tag, x, y, alpha=0.62):
        """在画布贴一张半透明覆盖物贴图（连刷 ghost）；缓存没有贴图时返回 False。"""
        bst = getattr(self, '_mv_brush_st', None) or {}
        pp = bst.get('ovl') or {}
        tname = bst.get('tname') or pp.get('name') or ''
        data = self._mv_ovl_ghost_data(x, y)
        img, dxr, dyr = self._mv_ovl_ghost_photo(tname, pp.get('idx'), data, alpha=alpha)
        if img is None:
            return False
        st = self.mv_state
        c = self.mv_canvas
        try:
            ax_c, ay_c = self._mv_placed_px(int(x), int(y))
            if self._mv_tm_on() and st.get('tm'):
                z = int(st['tm'].get('zoom') or 1)
                disp = img.zoom(z, z) if z > 1 else img
                left, top = ax_c + dxr * z, ay_c + dyr * z
            else:
                disp = img
                left, top = ax_c + dxr, ay_c + dyr
            cid = c.create_image(left, top, anchor='nw', image=disp, tags=(tag,))
            c.tag_raise(cid)
            refs = getattr(self, '_mv_spr_refs', None)
            if refs is None:
                refs = self._mv_spr_refs = {}
            refs[cid] = disp
            return True
        except Exception:
            _swallow()
            return False

    def _mv_tree_ghost_photo(self, tname, alpha=0.62):
        """树/石单棵半透明贴图（含影子）→ `(photo_1x, dx, dy)` 或 `(None, None, None)`。

        贴图按 (树种名, alpha) 缓存在 `tm_ctx['_tree_ghost_cache']`；与真图底图共用
        `tile_render.tree_sprite_image` 同口径。
        """
        st = getattr(self, 'mv_state', None) or {}
        ctx = st.get('tm_ctx')
        if not ctx or not self.doc or not tname:
            return (None, None, None)
        cache = ctx.get('_tree_ghost_cache')
        if cache is None:
            cache = ctx['_tree_ghost_cache'] = {}
        key = (str(tname).upper(), round(float(alpha), 3))
        if key in cache:
            return cache[key]
        try:
            import base64
            import tile_render as tr
            info = tr.tree_sprite_image(ctx, 0, 0, tname, alpha_scale=alpha)
            if not info:
                cache[key] = (None, None, None)
                return cache[key]
            img = tk.PhotoImage(data=base64.b64encode(info['png']))
            res = (img, info['dx'], info['dy'])
            cache[key] = res
            return res
        except Exception:
            _swallow()
            cache[key] = (None, None, None)
            return cache[key]

    def _mv_place_tree_ghost(self, tag, x, y, alpha=0.62):
        """在画布贴一张半透明树/石贴图（ghost 或待写入残影）；没有贴图时返回 False。"""
        bst = getattr(self, '_mv_brush_st', None) or {}
        tname = bst.get('tname') or ''
        img, dxr, dyr = self._mv_tree_ghost_photo(tname, alpha=alpha)
        if img is None:
            return False
        st = self.mv_state
        c = self.mv_canvas
        try:
            ax_c, ay_c = self._mv_placed_px(int(x), int(y))
            if self._mv_tm_on() and st.get('tm'):
                z = int(st['tm'].get('zoom') or 1)
                disp = img.zoom(z, z) if z > 1 else img
                left, top = ax_c + dxr * z, ay_c + dyr * z
            else:
                disp = img
                left, top = ax_c + dxr, ay_c + dyr
            cid = c.create_image(left, top, anchor='nw', image=disp, tags=(tag,))
            c.tag_raise(cid)
            refs = getattr(self, '_mv_spr_refs', None)
            if refs is None:
                refs = self._mv_spr_refs = {}
            refs[cid] = disp
            return True
        except Exception:
            _swallow()
            return False

    def _mv_redraw_tree_pending(self):
        """重画手持树/石已点下但尚未写入的格（`brush_pending`：同款树贴图残影 + 绿框）。"""
        bst = getattr(self, '_mv_brush_st', None) or {}
        pts = list(bst.get('tree_pending') or [])
        c = getattr(self, 'mv_canvas', None)
        if c is None or not pts:
            return
        try:
            c.delete('brush_pending')
        except Exception:
            _swallow()
        for (x, y) in pts:
            try:
                self._mv_place_tree_ghost('brush_pending', x, y, alpha=0.95)
                if self._mv_tm_on() and self.mv_state.get('tm'):
                    z = int(self.mv_state['tm'].get('zoom') or 1)
                    cx, cy = self._mv_tm_c(x, y)
                    poly = (cx, cy - 15 * z, cx + 30 * z, cy, cx, cy + 15 * z, cx - 30 * z, cy)
                    c.create_polygon(*poly, outline='#00E676', fill='', width=1,
                                     tags=('brush_pending',))
                else:
                    s = self._mv_scale_now()
                    ux, uy = self._mv_cell(x, y)
                    sx = s * self._mv_xscale()
                    x0, y0 = ux * sx, uy * s
                    c.create_rectangle(x0, y0, x0 + sx, y0 + s, outline='#00E676', width=1,
                                       tags=('brush_pending',))
            except Exception:
                _swallow()
        try:
            c.tag_raise('brush_pending')
        except Exception:
            _swallow()

    def _mv_brush_queue_tree(self, x, y):
        """手持树/石：点一下先入待写队列 + 画同款树贴图残影，静默 240ms 后批量写入（一次提交多棵）。"""
        bst = getattr(self, '_mv_brush_st', None) or {}
        x, y = int(x), int(y)
        pend = bst.setdefault('tree_pending', [])
        if (x, y) in pend:
            return False
        pend.append((x, y))
        try:
            self._mv_redraw_tree_pending()
        except Exception:
            _swallow()
        job = bst.get('tree_job')
        if job is not None:
            try:
                self.after_cancel(job)
            except Exception:
                _swallow()
        try:
            bst['tree_job'] = self.after(240, self._mv_brush_tree_flush)
        except Exception:
            bst['tree_job'] = None
        return True

    def _mv_brush_tree_flush(self):
        """把手持树/石攒下的待写格一次批量写入（`SaveDoc.add_terrain_objects_batch`）+ 局部增量刷新。"""
        bst = getattr(self, '_mv_brush_st', None) or {}
        job = bst.get('tree_job')
        bst['tree_job'] = None
        if job is not None:
            try:
                self.after_cancel(job)
            except Exception:
                _swallow()
        pts = bst.get('tree_pending') or []
        if not pts:
            return 0
        bst['tree_pending'] = []
        try:
            c = getattr(self, 'mv_canvas', None)
            if c is not None:
                c.delete('brush_pending')
        except Exception:
            _swallow()
        doc = self.doc
        tname = bst.get('tname') or ''
        if doc is None:
            return 0
        try:
            self.status.set('正在写入 %d 棵 %s…（批量一次提交）' % (len(pts), tname))
            self.update_idletasks()
        except Exception:
            _swallow()
        try:
            r = doc.add_terrain_objects_batch(tname, pts)
        except Exception as e:
            bst['skipped'] = int(bst.get('skipped') or 0) + len(pts)
            bst['placed'] = max(0, int(bst.get('placed') or 0) - len(pts))
            bst.setdefault('warns', []).append('批量写入失败（已回滚）：%s' % e)
            self._gift_log('[手持种树失败] %d 棵已回滚：%s' % (len(pts), e))
            try:
                self.status.set('写入失败（内存已回滚）：%s' % e)
            except Exception:
                _swallow()
            return 0
        added = r.get('added') or []
        skip = r.get('skipped') or []
        if skip:
            bst['skipped'] = int(bst.get('skipped') or 0) + len(skip)
            bst['placed'] = max(0, int(bst.get('placed') or 0) - len(skip))
            for xy, why in skip[:6]:
                bst.setdefault('warns', []).append('%s@(%d,%d)' % (why, int(xy[0]), int(xy[1])))
        cells = [(int(a['x']), int(a['y'])) for a in added]
        if cells:
            try:
                self._mv_after_terrain_edit(sel=cells[-1], cells=cells)
            except Exception:
                _swallow()
        try:
            if bst.get('on') and bst.get('cell'):
                self._mv_brush_draw_ghost(bst['cell'])
        except Exception:
            _swallow()
        return len(added)

    def _mv_brush_draw_ghost(self, xy):
        c = getattr(self, 'mv_canvas', None)
        bst = getattr(self, '_mv_brush_st', None) or {}
        if c is None or not bst.get('on'):
            return
        try:
            c.delete('brush_ghost')
        except Exception:
            _swallow()
        if not xy:
            return
        hx, hy = int(xy[0]), int(xy[1])
        bst['cell'] = (hx, hy)
        ok, why = self._mv_brush_cell_ok(hx, hy)
        col = '#00E676' if ok else '#FF5252'
        tname = bst.get('tname') or ''
        house = bst.get('house') or ''
        kind = bst.get('kind')
        is_bld = kind == 'bld'
        is_ovl = kind == 'ovl'
        is_tree = kind == 'tree'
        fw, fh = bst.get('fp') or (1, 1)
        # 1) 半透明模型跟随（单位/建筑真实模型贴图；覆盖物/树 = 该格 SHP 贴图）
        if is_ovl:
            self._mv_place_ovl_ghost('brush_ghost', hx, hy, alpha=0.62)
        elif is_tree:
            self._mv_place_tree_ghost('brush_ghost', hx, hy, alpha=0.62)
        else:
            self._mv_place_sprite_on_canvas(
                'brush_ghost', hx, hy, tname, house=house, facing=0,
                cls='building' if is_bld else 'vehicle',
                kind='building' if is_bld else 'unit', alpha=0.62)
        # 2) 落点格子的绿/红框（覆盖物 1 格；建筑按地基逐格）
        try:
            for dx in range(int(fw)):
                for dy in range(int(fh)):
                    gx, gy = hx + dx, hy + dy
                    if self._mv_tm_on() and self.mv_state.get('tm'):
                        z = int(self.mv_state['tm'].get('zoom') or 1)
                        cx, cy = self._mv_tm_c(gx, gy)
                        pts = (cx, cy - 15 * z, cx + 30 * z, cy, cx, cy + 15 * z, cx - 30 * z, cy)
                        c.create_polygon(*pts, outline=col, fill='', width=2, tags=('brush_ghost',))
                    else:
                        s = self._mv_scale_now()
                        ux, uy = self._mv_cell(gx, gy)
                        sx = s * self._mv_xscale()
                        x0, y0 = ux * sx, uy * s
                        c.create_rectangle(x0, y0, x0 + sx, y0 + s, outline=col, width=2,
                                           tags=('brush_ghost',))
            if (is_ovl or is_tree) and tname:
                # 覆盖物 / 树名标签（贴在格子下方；黑描边 + 绿/红字，半透明贴图上也能看清）
                cx, cy = self._mv_placed_px(hx, hy)
                if self._mv_tm_on() and self.mv_state.get('tm'):
                    z = int(self.mv_state['tm'].get('zoom') or 1)
                    ty = cy + 15 * z + 3
                else:
                    s = self._mv_scale_now()
                    ty = cy + s / 2.0 + 3
                for ddx, ddy, cc in ((1, 1, '#000000'), (0, 0, col)):
                    c.create_text(cx + ddx, ty + ddy, text=tname, anchor='n',
                                  fill=cc, font=('Microsoft YaHei UI', 8, 'bold'),
                                  tags=('brush_ghost',))
            c.tag_raise('brush_ghost')
        except Exception:
            _swallow()
        if ok:
            bad = ''
        elif (is_ovl or is_tree) and why:
            bad = '（不可放：%s）' % why
        else:
            bad = '（不可放：地基占用/有墙）'
        if is_ovl:
            label_txt = '覆盖物 ' + tname
        elif is_tree:
            label_txt = '地形对象 ' + tname
        else:
            label_txt = tname
        tail = '单击/双击放，右键/Esc 收回鼠标' if not is_tree else '单击连续种（停手后批量写入），右键/Esc 收回鼠标'
        st_tip = ('鼠标放置中 [%s]：已放 %d（跳过 %d）｜落点 (%d,%d)%s｜%s'
                  % (label_txt, int(bst.get('placed') or 0),
                     int(bst.get('skipped') or 0), hx, hy, bad, tail))
        self.status.set(st_tip)

    def _mv_brush_motion(self, event):
        bst = getattr(self, '_mv_brush_st', None) or {}
        if not bst.get('on'):
            return
        try:
            xy = self._mv_event_cell(event)
        except Exception:
            xy = None
        old = bst.get('cell')
        if xy != old or (xy and not self.mv_canvas.find_withtag('brush_ghost')):
            self._mv_brush_draw_ghost(xy)

    def _mv_brush_place_at(self, event):
        try:
            xy = self._mv_event_cell(event)
        except Exception:
            xy = None
        if not xy:
            return False
        return self._mv_brush_place_cell(int(xy[0]), int(xy[1]))

    def _mv_brush_put_ovl(self, x, y):
        """手持覆盖物单次落子：写内存 + 局部增量刷新画布。失败返回 False（不弹窗）。"""
        bst = getattr(self, '_mv_brush_st', None) or {}
        pp = bst.get('ovl') or {}
        doc = self.doc
        if doc is None or pp.get('idx') is None:
            return False
        try:
            r = doc.add_overlay(int(x), int(y), int(pp['idx']), data=pp.get('data'),
                                overwrite=bool(pp.get('overwrite')))
        except ValueError as e:
            bst.setdefault('warns', []).append('%s@(%d,%d)' % (e, int(x), int(y)))
            return False
        except Exception as e:
            self._gift_log('[手持覆盖物异常] (%d,%d)：%s' % (x, y, e))
            return False
        try:
            tp = getattr(self, 'terr_panel', None)
            if tp is not None and hasattr(tp, '_after_change'):
                tp._after_change((int(x), int(y)),
                                 '已放置覆盖物 %s @(%d,%d)（只改内存）'
                                 % (r.get('name') or '', int(x), int(y)))
            else:
                self._mv_after_terrain_edit(sel=(int(x), int(y)))
        except Exception:
            _swallow()
        return True

    def _mv_brush_place_cell(self, x, y):
        """手持模式单次落子（单位/建筑/覆盖物）：被占用/不可放直接跳过，全程不弹窗。"""
        bst = self._mv_brush_st
        ok, why = self._mv_brush_cell_ok(x, y)
        if not ok:
            bst['skipped'] = int(bst.get('skipped') or 0) + 1
            if why and len(bst.setdefault('warns', [])) < 40:
                bst['warns'].append('%s@(%d,%d)' % (why, int(x), int(y)))
            self._mv_brush_draw_ghost((x, y))
            return False
        kind = bst.get('kind')
        ok_put = False
        try:
            if kind == 'ovl':
                ok_put = bool(self._mv_brush_put_ovl(int(x), int(y)))
            elif kind == 'tree':
                ok_put = bool(self._mv_brush_queue_tree(int(x), int(y)))
            elif kind == 'bld':
                ok_put = bool(self.mv_place(cell=(int(x), int(y)), quiet=True))
            else:
                ok_put = bool(self.mv_putunit(cell=(int(x), int(y)), quiet=True))
        except Exception as e:
            self._gift_log('[手持放置异常] (%d,%d)：%s' % (x, y, e))
            ok_put = False
        if ok_put:
            bst['placed'] = int(bst.get('placed') or 0) + 1
            bst.setdefault('recent_cells', set()).add((int(x), int(y)))
            for w in (getattr(self, '_last_place_warnings', None) or [])[:2]:
                s = '%s@(%d,%d)' % (w, int(x), int(y))
                if s not in bst['warns']:
                    bst['warns'].append(s)
        else:
            bst['skipped'] = int(bst.get('skipped') or 0) + 1
        # ghost 保持在鼠标所在格（如果落点被 nudge 挪到别处，模型已贴在真实落点，原格若未被占仍可放）
        self._mv_brush_draw_ghost((x, y))
        return ok_put

    def _mv_clear_placed_marks(self):
        st = getattr(self, 'mv_state', None) or {}
        st['placed_marks'] = []
        st['placed_sprites'] = []
        self._mv_flash_token = getattr(self, '_mv_flash_token', 0) + 1
        try:
            self.mv_canvas.delete('placed_mark')
            self.mv_canvas.delete('placed_flash')
            self.mv_canvas.delete('placed_spr')
        except Exception:
            _swallow()
        self.status.set('已清除地图上的放置标记与增量贴图（不影响已放进存档的对象，点「重绘」可重新渲染）')

    def _mv_center_canvas_px(self, px, py):
        """不改缩放倍率，把画布像素点 (px,py) 滚到视口中央。"""
        c = self.mv_canvas
        try:
            c.update_idletasks()
        except Exception:
            _swallow()
        try:
            sr = c.cget('scrollregion')
            parts = [float(v) for v in str(sr).replace(',', ' ').split()]
            if len(parts) == 4:
                x0, y0, x1, y1 = parts
            else:
                x0, y0, x1, y1 = 0.0, 0.0, px * 2, py * 2
            tw, th = max(1.0, x1 - x0), max(1.0, y1 - y0)
            vw, vh = max(1, c.winfo_width()), max(1, c.winfo_height())
            left = 0.0 if tw <= vw else max(x0, min(x1 - vw, px - vw / 2.0))
            top = 0.0 if th <= vh else max(y0, min(y1 - vh, py - vh / 2.0))
            c.xview_moveto(0.0 if tw <= vw else left / tw)
            c.yview_moveto(0.0 if th <= vh else top / th)
        except Exception:
            _swallow()

    def _mv_announce_place(self, x, y, title, detail='', label='', kind='unit',
                           sprite_ok=False, from_brush=False):
        """放置成功后统一收口：真模型贴图/标记 + 提示 + 视口跟随 + 日志。"""
        x, y = int(x), int(y)
        st = self.mv_state
        if not sprite_ok:
            marks = st.setdefault('placed_marks', [])
            marks.append({'x': x, 'y': y, 'label': label, 'kind': kind})
            if len(marks) > 30:
                del marks[:-30]
        if not from_brush:
            st['sel'] = (x, y)
            st['last_disp'] = None
            # 无地图网格模式渲染极快（纯线条），直接重绘让格上色块也实时更新；
            # 有地图时只做图元叠加，避免全量 TMP 重渲卡界面。
            if not (st.get('ok') and st.get('mp')):
                try:
                    self._mv_render_grid()
                except Exception:
                    _swallow()
            try:
                self._mv_draw_sel()
            except Exception:
                _swallow()
            self._mv_redraw_placed_marks()
            try:
                self.mv_gx.set(str(x))
                self.mv_gy.set(str(y))
            except Exception:
                _swallow()
        if not from_brush:
            # 标记不在当前视口内 ⇒ 自动居中过去，保证玩家一定看得见
            px, py = self._mv_placed_px(x, y)
            c = self.mv_canvas
            try:
                vx0, vy0 = c.canvasx(0), c.canvasy(0)
                vw, vh = max(1, c.winfo_width()), max(1, c.winfo_height())
                if not (vx0 + 30 <= px <= vx0 + vw - 30 and vy0 + 30 <= py <= vy0 + vh - 30):
                    self._mv_center_canvas_px(px, py)
            except Exception:
                _swallow()
            # 绿色脉冲闪圈（闪 5 次 ≈ 1 秒；期间连放新单位则旧闪圈自动让位）
            tok = getattr(self, '_mv_flash_token', 0) + 1
            self._mv_flash_token = tok
            _ring_col = '#FFB300' if kind == 'pending' else '#00E676'

            def _pulse(step):
                if getattr(self, '_mv_flash_token', 0) != tok:
                    return
                try:
                    if not c.winfo_exists():
                        return
                    c.delete('placed_flash')
                    if step < 5:
                        rr = 20 + (step % 2) * 7
                        cx, cy = self._mv_placed_px(x, y)
                        c.create_oval(cx - rr, cy - rr, cx + rr, cy + rr,
                                      outline='#FFFF66' if step % 2 else _ring_col,
                                      width=4 if step % 2 == 0 else 3, tags=('placed_flash',))
                        c.tag_raise('placed_flash')
                        self.after(170, lambda: _pulse(step + 1))
                except Exception:
                    _swallow()

            _pulse(0)
            msg = '✅ %s' % title
            if detail:
                msg += '\n%s' % detail
            try:
                self.mv_info.config(text=msg, foreground=ui_theme.T['ok'])
            except Exception:
                _swallow()
            try:
                self.status.set('✅ %s' % title)
            except Exception:
                _swallow()
        try:
            self._gift_log('[放置反馈] %s%s' % (title, (' ｜ ' + detail.replace('\n', ' ')) if detail else ''))
        except Exception:
            _swallow()


    def _mv_tm_c(self, x, y):
        """真图模式：存档 (x,y) → 画布像素（该格 tile 菱形的中心，已含 zoom/偏移）。"""
        m = self._mv_tm_geom()
        z = int(m.get('zoom') or 1)
        ox, oy = m.get('offset') or (0, 0)
        lv = int(m.get('lv0') or 0)
        try:
            lv = int((self.mv_state['mp'].get('terrain') or {}).get((int(x), int(y)), (0, 0, lv))[2])
        except Exception:
            lv = 0
        return ((30 * (int(x) - int(y)) - ox) * z,
                (15 * (int(x) + int(y)) + 30 - 15 * lv - oy) * z)

    def _mv_tm_pick(self, px, py):
        """真图模式：画布像素 → 地图格 (rx,ry)。

        ★整张 Size 菱形都算（含 IsoMapPack5 没写的默认草地填充格，2026-12-26）：
          先按 level 0 反解出最近的 iso 格，再在 ±4 邻域 + 附近有地形记录的格子里，
          用「菱形度量」`|dx|/30 + |dy|/15` 挑包含该点的格（高台的 level 会把格心
          抬高 15*lv，所以候选要带邻域；菱形度量才是真正的格内判定，欧氏最近会
          在菱形左右尖角处选错格）。
        """
        m = self._mv_tm_geom()
        z = int(m.get('zoom') or 1)
        ox, oy = m.get('offset') or (0, 0)
        u, v = px / float(z) + ox, py / float(z) + oy
        st = getattr(self, 'mv_state', None) or {}
        mp = st.get('mp') or {}
        terr = mp.get('terrain') or {}
        lv0 = int(m.get('lv0') or 0)
        s = (v - 30) / 15.0            # rx+ry
        d = u / 30.0                   # rx-ry
        rx0 = int(round((s + d) / 2.0))
        ry0 = int(round((s - d) / 2.0))
        # 只有从 .MAP 读的才有 `decl_size`（= [Map] Size，可做 Size 菱形判定）；
        # 地形取自存档时没有声明尺寸，就不做菱形过滤（候选照常取邻域）。
        W, H = mp.get('decl_size') or (0, 0)
        cand = set()
        for dx in range(-4, 5):
            for dy in range(-4, 5):
                cand.add((rx0 + dx, ry0 + dy))
        for k in terr:
            if abs(int(k[0]) - rx0) <= 5 and abs(int(k[1]) - ry0) <= 5:
                cand.add((int(k[0]), int(k[1])))
        best, bd, blv = None, None, -1
        for (rx, ry) in cand:
            if W and H and not (W < rx + ry <= W + 2 * H and abs(rx - ry) < W):
                continue
            lv = int((terr.get((rx, ry)) or (0, 0, lv0))[2] or 0)
            dx = 30 * (rx - ry) - u
            dy = 15 * (rx + ry) + 30 - 15 * lv - v
            dd = abs(dx) / 30.0 + abs(dy) / 15.0
            # 同一点可能同时落在「台地顶(level 4)」和它下面的填充格上：取画在上面的
            # （level 大）那一格，和画面一致，也不受集合遍历顺序影响。
            if bd is None or dd < bd - 1e-9 or (abs(dd - bd) <= 1e-9 and lv > blv):
                bd, best, blv = dd, (rx, ry), lv
        return best

    def _mv_tm_view_center_default(self):
        """真图：把视口居中到地形记录（池塘/台地）重心；没记录居中到地图中心。

        ★2026-12-26：`_mv_on_true` 原来内联这段；现在真图是默认视图（没有开关），
          加载完/适应窗口时也要居中（否则 3000×1515 的整图停在左上角只看到草地）。
        """
        st = getattr(self, 'mv_state', None) or {}
        try:
            ks = list((st['mp'].get('terrain') or {}).keys())
            if ks:
                fx = sum(k[0] for k in ks) / float(len(ks))
                fy = sum(k[1] for k in ks) / float(len(ks))
            else:
                W, H = st['mp'].get('decl_size') or st['mp']['size']
                fx = fy = (W + H) / 2.0
            self._mv_tm_center_on(int(round(fx)), int(round(fy)))
        except Exception:
            _swallow()

    def _mv_on_true(self):
        """勾/取消「真实地形」：勾上 ⇒ 强制「原始（菱形）」方向 + 缩放落 1×；重绘。"""
        try:
            on = bool(self.mv_true.get())
        except Exception:
            on = False
        st = getattr(self, 'mv_state', None) or {}
        if on:
            st['_pre_true_scale'] = int(st.get('scale') or 8)
            st['scale'] = 1
            if self._mv_rot_kind_now() != 0:
                self.mv_rot_kind.set(0)
                self._mv_sync_rot_cb()
            if not st.get('ok') or not st.get('mp'):
                self.status.set('先加载一张地图（真实地形要读游戏目录里的 theater ini + TMP 素材）')
                return
        else:
            st['tm'] = None
            st['scale'] = max(1, min(24, int(st.get('_pre_true_scale') or 8)))
        self.mv_render()
        if on and self._mv_tm_on():
            # ★整图现在是「整张 Size 菱形」= 3000×1515，勾上时若停在左上角只看到一片草地
            #   ⇒ 把视口居中到地形记录（池塘/台地）的重心；没记录就居中到地图中心。
            self._mv_tm_view_center_default()
            tm = st.get('tm') or {}
            _uinfo = ''
            try:
                if self.mv_units.get():
                    _uinfo = ' · 单位 %s/建筑 %s（附加动画 %s 层；体素炮塔 %s 座、未贴图 %s）' % (
                        tm.get('units', 0), tm.get('blds', 0), tm.get('baux', 0),
                        tm.get('btur_vxl', 0),
                        len(tm.get('ufb') or []) + len(tm.get('bfb') or []))
            except Exception:
                _swallow()
            self.status.set('真实地形（TMP）：%d× · %s 格（填充 %s + 地图 %s）· 覆盖物 %s · 树/石 %s · 拱冠动画 %s'
                            '%s（滚轮/± 调 1~4×；点格选位/叠加层照旧）'
                            % (int(st.get('scale') or 1), tm.get('tiles'),
                               tm.get('fill'), len(st['mp'].get('terrain') or {}),
                               tm.get('ovl'), tm.get('trees'), tm.get('tanim', 0),
                               _uinfo))

    def _mv_render_true(self):
        """真实地形渲染（mv_render 的分支）：TMP 底图 → PhotoImage → 叠加层。"""
        import base64
        import map_render as mr
        import tile_render as tr
        st = self.mv_state
        gdir = (self.game_dir.get() or '').strip() if hasattr(self, 'game_dir') else ''
        if not gdir:
            raise RuntimeError('「游戏目录」为空（真实地形要读游戏目录里的 TMP 素材）')
        # mv_goto / 边界校验要用 `size0`（普通 mv_render 里是在后面算的，这里先补上）
        try:
            _W0, _H0 = mr.canvas_size(st['mp'], st['blds'])
            st['size0'] = (int(_W0), int(_H0))
        except Exception:
            _swallow()
        # ★2026-12-26（玩家：点哪个建筑都提示「空（无建筑）」）：真图分支以前只在旧
        #   色块 `mv_render` 末尾才建 `st['occ']` ⇒ 默认真图下 `_mv_info_text` 的
        #   `st['occ'].get((x, y))` 恒为 None（明明 check_cell 说与 ATESLA 占格重叠）。
        #   这里按原始存档坐标补建（与旧分支同口径：occupancy(st['blds'])）。
        try:
            st['occ'] = mr.occupancy(st['blds'])
        except Exception:
            _swallow()
        z = max(1, min(4, int(st.get('scale') or 1)))
        st['scale'] = z
        # 覆盖物 / 地形对象（树/石）：用 SHP 真实贴图画进底图（开关沿用页面上的「覆盖物」「树/石」）
        draw_ovl = bool(self.mv_ovl.get()) if hasattr(self, 'mv_ovl') else True
        draw_tree = self._mv_tree_on()
        ovl = None
        trees = None
        try:
            if self.doc and draw_ovl:
                oc = self.doc.overlay_cells() or {}
                if oc:
                    od = self.doc.overlay_data_cells() or {}
                    ovl = {xy: (t, od.get(xy, 0)) for xy, t in oc.items()}
        except Exception:
            ovl = None
            _swallow()
        try:
            if self.doc and draw_tree:
                trees = [(t.get('x'), t.get('y'), t.get('type'))
                         for t in (self.doc.terrain_objects() or [])]
        except Exception:
            trees = None
            _swallow()
        # 单位 / 建筑（2026-12-26）：勾了「单位」才把真实 SHP 精灵烘焙进底图
        #   （所属方换色 + 影子；体素载具/无素材的退回方块标记，见 _mv_tm_draw_units）
        want_u = bool(self.mv_units.get()) if hasattr(self, 'mv_units') else False
        us_rows = bd_rows = None
        if self.doc and want_u:
            try:
                us_rows = self._mv_unit_rows()
            except Exception:
                us_rows = None
                _swallow()
            try:
                bd_rows = self._mv_blds()
            except Exception:
                bd_rows = None
                _swallow()
        self._mv_true_ctx_pending = None
        w, h, buf, meta = tr.render_true_map(
            gdir, st.get('path') or '', vfs=self._mv_tm_vfs(gdir),
            scale=1, use_level=True, mp=st['mp'],
            overlays=ovl, terrain_objs=trees,
            draw_overlays=draw_ovl, draw_trees=draw_tree,
            units=us_rows, buildings=bd_rows, draw_entities=want_u,
            house_colors=self._mv_house_colors(), layers_cb=self._mv_capture_true_layers)
        img = self._mv_photo_from_buf(w, h, buf)
        if z > 1:
            img = img.zoom(z, z)            # 放大交给 Tk（C 层，比 py 逐像素快）
        # ★2026-12-31：保留 1x 完整像素缓冲 + 纯 TMP 底图与分层清单，供覆盖物/树局部增量重烘
        _ctx = getattr(self, '_mv_true_ctx_pending', None)
        self._mv_true_ctx_pending = None
        if _ctx is not None and _ctx.get('w') == w and _ctx.get('h') == h:
            _ctx['doc_ref'] = self.doc
            _ctx['map_path'] = st.get('path')
            st['tm_ctx'] = _ctx
            st['tm_buf1x'] = buf          # render_true_map 返回的 bytearray（1x 原图）
        else:
            st['tm_ctx'] = None
            st['tm_buf1x'] = None
        st['img'] = img
        st['tm'] = self._mv_tm_meta_dict(z, w, h, meta)
        self._mv_blit_true_img(center=False)

    @staticmethod
    def _mv_tm_meta_dict(z, w, h, meta):
        return {'zoom': z, 'offset': tuple(meta.get('offset') or (0, 0)),
                'base': (w, h), 'px': (w * z, h * z),
                'files': meta.get('files'), 'tiles': meta.get('tiles'),
                'fill': meta.get('fill'), 'lv0': meta.get('lv0', 0),
                'ovl': meta.get('ovl', 0), 'trees': meta.get('trees', 0),
                'tanim': meta.get('tanim', 0),
                'units': meta.get('units', 0), 'blds': meta.get('blds', 0),
                'baux': meta.get('baux', 0), 'btur_vxl': meta.get('btur_vxl', 0),
                'ufb': meta.get('ufb') or [], 'bfb': meta.get('bfb') or [],
                'ovl_fb': meta.get('ovl_fallback') or [],
                'tree_fb': meta.get('tree_fallback') or []}

    def _mv_photo_from_buf(self, w, h, buf):
        """把 RGB 像素字节流做成 tk.PhotoImage（**必须在主线程调用**）。

        ★2026-12-31：优先**内存 PPM**（Tk 8.6 直接吃 bytes 形式的 PPM -data，实测 74MP 约 0.43s），
        不再每次往磁盘写/读 222MB 临时文件；不支持或异常时才退回旧临时文件法 / PNG 兜底。
        """
        import base64
        import map_render as mr
        img = None
        try:
            img = tk.PhotoImage(data=b'P6\n%d %d\n255\n' % (int(w), int(h)) + bytes(buf))
        except Exception:
            img = None
        if img is None:
            try:
                import tempfile as _tf
                _fp = os.path.join(_tf.gettempdir(), '_ra2_mapview_true_%d.ppm' % os.getpid())
                with open(_fp, 'wb') as _f:
                    _f.write(b'P6\n%d %d\n255\n' % (w, h))
                    _f.write(buf)
                try:
                    img = tk.PhotoImage(file=_fp)
                finally:
                    try:
                        os.remove(_fp)
                    except Exception:
                        _swallow()
            except Exception:
                img = None
        if img is None:
            png = mr.to_png(w, h, buf, level=1)
            try:
                img = tk.PhotoImage(data=base64.b64encode(png))
            except tk.TclError:                 # 退路：落临时文件再读
                import tempfile
                fp = os.path.join(tempfile.gettempdir(), '_ra2_mapview_true.png')
                open(fp, 'wb').write(png)
                img = tk.PhotoImage(file=fp)
        return img

    def _mv_blit_true_img(self, center=False):
        """把已生成的 `st['img']` 真图底图贴上画布并画叠加层（纯 Tk 画布操作，毫秒级）。"""
        st = self.mv_state
        tm = st.get('tm') or {}
        w, h = tm.get('base') or (1, 1)
        z = int(tm.get('zoom') or 1)
        self._mv_cancel_render_job()
        c = self.mv_canvas
        c.delete('all')
        c.create_image(0, 0, anchor='nw', image=st['img'])
        c.configure(scrollregion=(0, 0, w * z, h * z))
        for fn in (self._mv_draw_waypoints, self._mv_draw_markers, self._mv_draw_terrain,
                   self._mv_draw_overlays, self._mv_draw_units):
            try:
                fn(c)
            except Exception:
                _swallow()
        try:
            self._mv_draw_sel()
        except Exception:
            _swallow()
        try:
            self._mv_fill_wp_combo()
        except Exception:
            _swallow()
        self._mv_redraw_placed_marks()
        self._mv_after_full_render_layers()
        if center:
            self._mv_tm_view_center_default()

    # ---- 真图模式的叠加层（坐标 = 菱形中心，单位像素；原版公式换这些） ----
    def _mv_tm_draw_waypoints(self, c):
        st = self.mv_state
        z = int((st.get('tm') or {}).get('zoom') or 1)
        u = min(2.2, 1.0 + 0.4 * (z - 1))      # z=1:1.0 2:1.4 3:1.8 4:2.2
        mp, _only = self._mv_wp_points()
        try:
            sv = dict(self.doc.waypoints_save() or {}) if self.doc else {}
        except Exception:
            sv = {}
        for n, (x0, y0) in sorted(sv.items()):
            cx, cy = self._mv_tm_c(x0, y0)
            p = mp.get(n)
            div = p is not None and (int(p[0]), int(p[1])) != (int(x0), int(y0))
            self._mv_draw_wp_mark(c, cx, cy, n, u, 'diverge' if div else 'save')
        for n, (x0, y0) in sorted(mp.items()):
            if n in sv:
                continue
            cx, cy = self._mv_tm_c(x0, y0)
            self._mv_draw_wp_mark(c, cx, cy, n, u, 'only')

    def _mv_tm_draw_markers(self, c):
        try:
            if not (hasattr(self, 'mv_marks') and bool(self.mv_marks.get())):
                return 0
        except Exception:
            return 0
        marks = self._mv_marks_data()
        if not marks or len(marks) > 5000:
            return 0
        z = max(1, int(self._mv_tm_geom().get('zoom') or 1))
        rx, ry = 15.0 * z, 8.5 * z           # 参考图原尺寸：外径约 30×17px（z=1）
        lw = max(2, int(round(1.5 * z)))      # 整数线宽（Tk 画布浮点线宽会断续）
        xw = max(2, int(round(1.5 * z)))
        seen = set()
        for m in marks:
            pos = (int(m['x']), int(m['y']))
            if pos in seen:
                continue
            seen.add(pos)
            cx, cy = self._mv_tm_c(m['x'], m['y'])
            self._mv_draw_cellmark_shape(c, cx, cy, rx, ry, lw, xw)
        return len(marks)

    def _mv_tm_draw_terrain(self, c):
        if not self._mv_tree_on():
            return 0
        try:
            ts = self.doc.terrain_objects()
        except Exception:
            return 0
        if not ts:
            return 0
        # ★真图模式：树/石的 SHP 已经画进底图了，这里只补「没贴图」的格（画圆点）
        tm = (getattr(self, 'mv_state', None) or {}).get('tm') or {}
        fb = tm.get('tree_fb')
        if self._mv_tm_on() and fb is not None:
            if not fb:
                return 0
            fbs = set(tuple(k) for k in fb)
            ts = [t for t in ts if (t.get('x'), t.get('y')) in fbs]
        d = 6.0
        n = 0
        for t in ts:
            x, y = t.get('x'), t.get('y')
            if not isinstance(x, int) or not isinstance(y, int):
                continue
            cx, cy = self._mv_tm_c(x, y)
            c.create_oval(cx - d / 2.0, cy - d / 2.0, cx + d / 2.0, cy + d / 2.0,
                          fill=ui_theme.MAP['terrain'], outline=ui_theme.MAP['terrain_line'],
                          width=1, tags=('terr',))
            n += 1
        return n

    def _mv_tm_draw_overlays(self, c):
        if not (self.mv_ovl.get() if hasattr(self, 'mv_ovl') else True):
            return 0
        try:
            cells = self.doc.overlay_cells()
        except Exception:
            return 0
        if not cells:
            return 0
        # ★真图模式：覆盖物 SHP 已画进底图；只给「没贴图」的格画标记点
        tm = (getattr(self, 'mv_state', None) or {}).get('tm') or {}
        fb = tm.get('ovl_fb')
        if self._mv_tm_on() and fb is not None:
            if not fb:
                return 0
            fbs = set(tuple(k) for k in fb)
            cells = {k: v for k, v in cells.items() if tuple(k) in fbs}
            if not cells:
                return 0
        cols = self._ovl_colors()
        d = 6.0
        n = 0
        for (x0, y0), idx in cells.items():
            col = cols.get(idx, ui_theme.T['muted_soft'])
            cx, cy = self._mv_tm_c(x0, y0)
            if col == ui_theme.MAP['block']:
                c.create_rectangle(cx - d / 2.0, cy - d / 2.0, cx + d / 2.0, cy + d / 2.0,
                                   fill=col, outline=ui_theme.MAP['outline_soft'], width=1,
                                   tags=('ovl',))
            else:
                c.create_oval(cx - d / 2.0, cy - d / 2.0, cx + d / 2.0, cy + d / 2.0,
                              fill=col, outline=(ui_theme.T['on_dark']
                                                 if col == ui_theme.MAP['ore'] else ''),
                              width=1, tags=('ovl',))
            n += 1
        return n

    def _mv_tm_draw_units(self, c):
        """真图模式的单位/建筑标记层：SHP 已经画进底图，这里只给**没贴图的**画方块。

        fallback 来自 `tm['ufb']`（单位：体素载具 `Voxel=yes` / 读不到素材）与
        `tm['bfb']`（建筑）；两者皆空 ⇒ 什么都不画。
        """
        if not (self.mv_units.get() if hasattr(self, 'mv_units') else False):
            return 0
        st = self.mv_state
        tm = st.get('tm') or {}
        pts = list(tm.get('ufb') or []) + list(tm.get('bfb') or [])
        per = {}
        for p in pts:
            try:
                k = (int(p[0]), int(p[1]))
            except Exception:
                continue
            per[k] = per.get(k, 0) + 1
        r = 4.0
        n = 0
        for (x, y), cnt in per.items():
            cx, cy = self._mv_tm_c(x, y)
            c.create_rectangle(cx - r, cy - r, cx + r, cy + r, fill=ui_theme.MAP['unit'],
                               outline=ui_theme.T['on_dark'], width=1, tags=('unit',))
            if cnt > 1:
                c.create_text(cx, cy - r - 6, text='×%d' % cnt, fill=ui_theme.T['ink'],
                              font=('Consolas', 8, 'bold'), tags=('unit',))
            n += 1
        return n

    def _mv_tm_draw_sel(self):
        st = self.mv_state
        c = self.mv_canvas
        sel = st.get('sel')
        if not sel:
            return
        z = int(self._mv_tm_geom().get('zoom') or 1)
        cx, cy = self._mv_tm_c(*sel)
        pts = (cx, cy - 15 * z, cx + 30 * z, cy, cx, cy + 15 * z, cx - 30 * z, cy)
        try:
            c.create_polygon(*pts, outline='#FFD400', fill='', width=2, tags=('selbox',))
            c.create_polygon(*pts, outline='#1E78C8', fill='', width=1, tags=('selbox',))
        except Exception:
            _swallow()

    def _mv_tm_click(self, event):
        """真图模式点选：画布像素 → 最近 terrain 格。"""
        st = self.mv_state
        c = self.mv_canvas
        try:
            px, py = c.canvasx(event.x), c.canvasy(event.y)
        except Exception:
            return
        xy = self._mv_tm_pick(px, py)
        if not xy:
            return
        x, y = xy
        st['sel'] = (x, y)
        st['last_disp'] = None
        self._mv_refresh_sel()
        try:
            self.mv_gx.set(str(x))
            self.mv_gy.set(str(y))
        except Exception:
            _swallow()
        try:
            self.mv_info.config(text=self._mv_info_text(x, y))
        except Exception:
            _swallow()

    def _mv_tm_center_on(self, x, y):
        """真图模式居中：把 (x,y) 的菱形中心放到视口正中。"""
        c = getattr(self, 'mv_canvas', None)
        m = self._mv_tm_geom()
        if c is None or not m:
            return
        try:
            c.update_idletasks()
        except Exception:
            _swallow()
        tw, th = m.get('px') or (1, 1)
        vw = max(1, c.winfo_width())
        vh = max(1, c.winfo_height())
        cx, cy = self._mv_tm_c(x, y)
        left = 0 if tw <= vw else max(0, min(tw - vw, cx - vw / 2.0))
        top = 0 if th <= vh else max(0, min(th - vh, cy - vh / 2.0))
        try:
            c.xview_moveto(0.0 if tw <= vw else left / float(tw))
            c.yview_moveto(0.0 if th <= vh else top / float(th))
        except Exception:
            _swallow()

    def _mv_view_center_cell(self):
        """视口正中那一格（缩放的锚点用）；算不出来返回 None。"""
        st = getattr(self, 'mv_state', None) or {}
        c = getattr(self, 'mv_canvas', None)
        if c is None:
            return None
        if self._mv_tm_on():
            try:
                return self._mv_tm_pick(c.canvasx(max(1, c.winfo_width()) / 2.0),
                                        c.canvasy(max(1, c.winfo_height()) / 2.0))
            except Exception:
                return None
        s = self._mv_scale_now()
        sx = s * self._mv_xscale()
        W, H = self._mv_cell_space()
        try:
            cx = c.canvasx(max(1, c.winfo_width()) / 2.0)
            cy = c.canvasy(max(1, c.winfo_height()) / 2.0)
        except Exception:
            return None
        x, y = int(cx // sx), int(cy // s)
        if 0 <= x < W and 0 <= y < H:
            return (x, y)
        return None

    def mv_zoom(self, d, keep_px=None):
        st = getattr(self, 'mv_state', None)
        if not st or not st['ok']:
            return
        # ★2026-12-25（滚轮）：给了 keep_px（指针在画布里的坐标）⇒ 缩放后让指针底下
        #   那一格留在原处（游标锚定）；没给（按钮 / 快捷键）⇒ 沿用视口正中做锚点。
        keep = self._mv_keep_spot_for(*keep_px) if keep_px else None
        # ★§SOV11：缩放前记住视口正中那格，缩放后把它放回正中 ——
        #   否则每点一次 ± 视图就漂回左上，找远处的格子等于白找。
        anchor = None if keep else self._mv_view_center_cell()
        # 真图模式：scale 就是「TMP 缩放倍率」（1~4×，60×30px 一格）；普通模式 1..24 像素/格
        if self._mv_tm_on():
            st['scale'] = max(1, min(4, st['scale'] + d))
        else:
            st['scale'] = max(1, min(24, st['scale'] + d))
        # ★2026-11-07：全量重绘在大图上要 1~3 秒（20 倍 = 6180 万像素）。
        #   改成"130ms 内连点只画最后一帧"（`_mv_schedule_render`），
        #   连点 5 下不再串 5 次重绘。
        if keep:
            self._mv_schedule_render(anchor, keep=keep)
        else:
            self._mv_schedule_render(anchor)

    def _mv_keep_spot_for(self, px, py):
        """把画布里的客户区坐标 `(px, py)` 换算成「浮点显示格坐标 + 指针位置」。

        返回 `(gx, gy, px, py)`：`gx, gy` 是含格内偏移的浮点格坐标（`canvasx(px)/sx`），
        缩放后靠它把同一格摆回指针底下（见 `_mv_keep_spot`）。
        """
        c = getattr(self, 'mv_canvas', None)
        if c is None:
            return None
        if self._mv_tm_on():
            m = self._mv_tm_geom()
            z = int(m.get('zoom') or 1)
            ox, oy = m.get('offset') or (0, 0)
            try:
                return (c.canvasx(px) / float(z) + ox, c.canvasy(py) / float(z) + oy, px, py)
            except Exception:
                return None
        try:
            s = self._mv_scale_now()
            sx = s * self._mv_xscale()
            cx = c.canvasx(px)
            cy = c.canvasy(py)
            return (cx / float(sx), cy / float(s), px, py)
        except Exception:
            _swallow()
            return None

    def _mv_keep_spot(self, gx, gy, px, py):
        """滚动画布，让浮点显示格 `(gx, gy)` 落在客户区 `(px, py)` 处（滚轮缩放锚定）。"""
        c = getattr(self, 'mv_canvas', None)
        if c is None:
            return
        try:
            c.update_idletasks()
        except Exception:
            _swallow()
        if self._mv_tm_on():
            m = self._mv_tm_geom()
            z = int(m.get('zoom') or 1)
            ox, oy = m.get('offset') or (0, 0)
            tw, th = m.get('px') or (1, 1)
            vw = max(1, c.winfo_width())
            vh = max(1, c.winfo_height())
            left = 0 if tw <= vw else max(0, min(tw - vw, (gx - ox) * z - px))
            top = 0 if th <= vh else max(0, min(th - vh, (gy - oy) * z - py))
            try:
                c.xview_moveto(0.0 if tw <= vw else left / float(tw))
                c.yview_moveto(0.0 if th <= vh else top / float(th))
            except Exception:
                _swallow()
            return
        try:
            s = self._mv_scale_now()
            sx = s * self._mv_xscale()
            W, H = self._mv_cell_space()
            tw, th = W * sx, H * s
            vw = max(1, c.winfo_width())
            vh = max(1, c.winfo_height())
            left = 0 if tw <= vw else max(0, min(tw - vw, gx * sx - px))
            top = 0 if th <= vh else max(0, min(th - vh, gy * s - py))
            c.xview_moveto(0.0 if tw <= vw else left / float(tw))
            c.yview_moveto(0.0 if th <= vh else top / float(th))
        except Exception:
            _swallow()

    def _mv_wheel(self, ev):
        """鼠标滚轮：上滚放大 / 下滚缩小，锚点 = 指针底下那一格。"""
        st = getattr(self, 'mv_state', None)
        if not st or not st.get('ok') or not st.get('mp'):
            return None             # 网格模式 / 没图：不拦滚轮事件
        try:
            d = getattr(ev, 'delta', 0) or 0
            if d:
                step = 1 if d > 0 else -1
            else:
                step = 1 if int(getattr(ev, 'num', 0) or 0) == 4 else -1
            self.mv_zoom(step, keep_px=(ev.x, ev.y))
        except Exception as e:
            try:
                self.status.set('滚轮缩放失败：%s' % e)
            except Exception:
                _swallow()
        return 'break'

    def _mv_drag_start(self, ev):
        """右键按下：开始拖动画布（平移视图）；同时记起点供「右键单击弹菜单」判定。"""
        if (getattr(self, '_mv_brush_st', None) or {}).get('on'):
            self._mv_brush_stop()
            return 'break'
        self._mv_r_press = (int(getattr(ev, 'x', 0)), int(getattr(ev, 'y', 0)))
        self._mv_r_moved = False
        try:
            self.mv_canvas.scan_mark(ev.x, ev.y)
            self.mv_canvas.configure(cursor='fleur')
        except Exception:
            _swallow()
        return 'break'

    def _mv_drag_move(self, ev):
        """右键拖动：画布跟手平移。"""
        try:
            r0 = getattr(self, '_mv_r_press', None)
            if r0 and (int(ev.x) - r0[0]) ** 2 + (int(ev.y) - r0[1]) ** 2 >= 25:
                self._mv_r_moved = True
            self.mv_canvas.scan_dragto(ev.x, ev.y, gain=1)
        except Exception:
            _swallow()
        return 'break'

    def _mv_drag_end(self, ev=None):
        """松开右键：恢复光标；若几乎没移动（右键单击）⇒ 弹出单元标记操作菜单。"""
        moved = getattr(self, '_mv_r_moved', False)
        r0 = getattr(self, '_mv_r_press', None)
        self._mv_r_press = None
        self._mv_r_moved = False
        try:
            self.mv_canvas.configure(cursor='')
        except Exception:
            _swallow()
        if ev is not None and r0 is not None and not moved:
            try:
                if (int(ev.x) - r0[0]) ** 2 + (int(ev.y) - r0[1]) ** 2 < 25:
                    self._mv_mark_context_menu(ev)
            except Exception:
                _swallow()
        return 'break'

    def _mv_cancel_render_job(self):
        """取消还没执行的"合并重绘"任务（换图/适应窗口/重绘前必须调，否则旧任务会覆盖新视图）。"""
        j = getattr(self, '_mv_job', None)
        if j:
            try:
                self.after_cancel(j)
            except Exception:
                _swallow()
        self._mv_job = None

    def _mv_schedule_render(self, anchor=None, delay=130, keep=None):
        """★2026-11-07：连点「+」时**合并成一次重绘**。

        20 倍整图要 2~3 秒（6180 万像素 + PNG + Tk 解码），连点 5 下 = 5 次全量重绘。
        改成 130ms 内的连点只画最后一帧：点 5 下从"5 次 × 1~3 秒"变成"1 次"。
        单次点击只多 0.13 秒（远小于重绘本身），换来连点时体感顺畅。
        """
        self._mv_cancel_render_job()
        st = self.mv_state
        s = int(st.get('scale') or 8)
        try:
            self.status.set('正在按 %d 倍重绘地图…' % s)
            self.update_idletasks()
        except Exception:
            _swallow()

        def _do():
            self._mv_job = None
            try:
                self.mv_render()
                if keep:
                    self._mv_keep_spot(*keep)
                elif anchor:
                    self._mv_center_on(*anchor)
                if self._mv_tm_on():
                    self.status.set('真实地形（TMP）：%d×（滚轮/± 调 1~4×；「适应窗口」一键铺满）' % s)
                else:
                    self.status.set('缩放 = 每格 %d 像素（滚轮/± 再调；「适应窗口」一键铺满）' % s)
            except Exception as e:
                try:
                    self.status.set('重绘失败：%s' % e)
                except Exception:
                    _swallow()

        self._mv_job = self.after(delay, _do)

    def mv_fit(self):
        st = getattr(self, 'mv_state', None)
        if not st:
            return
        self._mv_cancel_render_job()
        if not st['ok'] or not st['mp']:
            if not self.doc:
                return
            self.update_idletasks()
            cw = max(self.mv_canvas.winfo_width(), 400)
            ch = max(self.mv_canvas.winfo_height(), 300)
            # ★2026-12-26（玩家「地图显示要加大」）：**这里原来也用 _mv_dims()** ——
            #   那是菱形空间格数 (408,408)，而实际显示格数只有 201×201（俯视展开后），
            #   于是 867×344 的视口算出 0.84 ⇒ 钳成 scale=1，地图只占画布 46%×58%。
            #   正确口径 = 显示格数（_mv_canv_dims：旋转时宽高互换）。
            W, H = self._mv_canv_dims()
            _f = min(cw / float(W), ch / float(H)) * 0.96
            st['scale'] = max(4, min(24, int(round(_f)) or 4))
            self._mv_grid_safe()
            return
        if self._mv_tm_on():
            # 真图：zoom 只有 1~4 整数档，选「能塞进窗口的最大档」（塞不下就 1× 贴左上）
            # ★2026-12-26：zoom 只能是**整数**（1~4）：TMP 贴图按 z 倍整数缩放，
            #   0.5 会让贴图糊掉/错位 ⇒ 这里只四舍五入到整数档，不给小数。
            #   （底图 3000×1515 本身就远大于视口 ⇒ 1× 已经"装不下"，最大就是 1×）
            c = self.mv_canvas
            self.update_idletasks()
            m = self._mv_tm_geom()
            if not m:
                # ★首次渲染先按 1×（另一个默认 8 会让 _mv_render_true 先渲 4× 巨图，慢 10 倍）
                st['scale'] = 1
                self.mv_render()
                m = self._mv_tm_geom()
            bw, bh = m.get('base') or (1, 1)
            vw = max(200, c.winfo_width())
            vh = max(200, c.winfo_height())
            _f = min(vw / float(bw), vh / float(bh)) * 0.96
            z = max(1, min(4, int(round(_f)) or 1))
            if int(st.get('scale') or 1) != z:
                st['scale'] = z
                self.mv_render()
            self._mv_tm_view_center_default()
            return
        self.update_idletasks()
        cw = max(self.mv_canvas.winfo_width(), 400)
        ch = max(self.mv_canvas.winfo_height(), 300)
        # ★★2026-12-26（玩家「地图显示要加大」）：**缩放口径原来算错了** ——
        #   旧代码拿 st['mp']['size'] = (408,408)（**菱形空间**格数）去除画布宽高，
        #   得出 0.84 倍 ⇒ 钳成 scale=1 ⇒ 俯视图只有 402×201 像素，
        #   在 867×344 的画布里只占 46%×58%，右边和下边全空着。
        #   ★ 口径必须与渲染一致 ⇒ **先渲染一次**拿到 st['canv']（像素尺寸），
        #     再据此算「填满窗口」的 scale，最后重渲染一次。
        #     （不能只算一次：首次渲染前 st['canv'] 还是旧值，格数算不准。）
        self.mv_render()
        st['scale'] = self._mv_fit_scale_for()
        self.mv_render()

    def _mv_draw_sel(self):
        """只画「选中格」这一层（画布图元，tag='selbox'）。

        ★§SOV11：以前选中格是烘焙进位图的（`render_rgb(sel=…)`），于是每点一格都要
        整图重渲染 —— 509×493 @10 倍要 2.5 秒。改成图元后点选/跳转是毫秒级。
        """
        c = getattr(self, 'mv_canvas', None)
        st = getattr(self, 'mv_state', None) or {}
        if c is None:
            return
        try:
            c.delete('selbox')
            c.delete('goto')          # 选中格变了，上一次跳转准星一并清掉（避免残留盖住路径点编号）
            if hasattr(self, 'mv_info'):
                self.mv_info.config(foreground=ui_theme.T['ink'])
        except Exception:
            _swallow()
        sel = st.get('sel')
        if not sel:
            return
        if self._mv_tm_on():
            return self._mv_tm_draw_sel()
        s = self._mv_scale_now()
        x, y = self._mv_cell(*sel)          # ★旋转：存档坐标 → 显示坐标（sel 本身仍是存档坐标）
        try:
            sx = s * self._mv_xscale()
            c.create_rectangle(x * sx, y * s, (x + 1) * sx, (y + 1) * s,
                               outline='#FFD400', width=2, tags=('selbox',))
            c.create_rectangle(x * sx + 1, y * s + 1, (x + 1) * sx - 1, (y + 1) * s - 1,
                               outline='#1E78C8', width=1, tags=('selbox',))
        except Exception:
            _swallow()

    def _mv_refresh_sel(self):
        """更新选中格但不重绘整图（点选 / 跳转走这条）；还没渲染过才回落全量。"""
        st = getattr(self, 'mv_state', None) or {}
        if st.get('ok') and st.get('mp'):
            if st.get('img') is None:
                self.mv_render()
                return
        elif not st.get('canv'):
            self._mv_grid_safe()
            return
        self._mv_draw_sel()
        # ★2026-11-17：顺手刷新「耗能/工作」提示（缺这个方法时静默跳过）
        try:
            self._mv_power_refresh()
        except Exception:
            _swallow()
        # 覆盖物/树内嵌面板直接读 mv_state['sel']，无需任何坐标同步

    # ---------------- ★2026-12-31 覆盖物 / 弹坑 / 树石删建（内嵌，不弹窗） ----------------
    def _mv_reflow_terr_inline(self, _e=None):
        """按「地图」行蓝框净宽调整 terr_panel 平铺档位（宽屏全平铺，窄屏收进「更多 ▾」）。

        起点 = panel.winfo_x()（紧贴「备份存档」右侧，固定不随 panel 自身宽度变）；
        终点 = 地图行右内边距 − mv_lbl 的请求宽度（reqwidth 不受压缩影响，避免互相挤压抖动）。
        """
        panel = getattr(self, 'terr_panel', None)
        if panel is None:
            return
        try:
            r = panel.master
            rw = r.winfo_width()
            if rw < 200 or not r.winfo_ismapped():
                return
            avail = rw - panel.winfo_x() - self.mv_lbl.winfo_reqwidth() - 24
            panel.reflow(avail)
        except Exception:
            _swallow()

    def mv_open_terrain_dlg(self, cell=None):
        """兼容入口（原打开弹窗，现已内嵌）：只返回内嵌面板 `terr_panel`，不再创建窗口。

        传入 `cell=(x, y)` 时把地图当前选中格切到该格（右键菜单「选中此格改覆盖物/树」用）。
        """
        panel = getattr(self, 'terr_panel', None)
        if panel is None:
            return None
        panel.ensure_choices()
        target = cell or (self.mv_state or {}).get('sel')
        if cell and target:
            panel.set_cell(int(target[0]), int(target[1]))
        return panel

    # ------------------------------------------------------------------ #
    #  覆盖物 / 树编辑后的「局部增量重烘 + 120ms 合并节流」（2026-12-31 性能优化）
    #  原实现：每次点一下小窗都全图 render_true_map（3.5~4.2s）+ 222MB PPM 写盘 + 全图 zoom。
    #  现实现：全量渲染时缓存纯 TMP 底图 + 1x 完整像素缓冲 + 分层清单；单格编辑只重烘受影响
    #  的小矩形（~20–150ms），再用 PhotoImage copy 原地贴回底图，画布叠加图元不动。
    # ------------------------------------------------------------------ #
    def _mv_capture_true_layers(self, w, h, buf, ctx):
        """`render_true_map(layers_cb=...)` 回调：此刻 `buf` 只画了纯 TMP 层，立即拷一份做底。"""
        try:
            ctx['base_rgb'] = bytes(buf)
            self._mv_true_ctx_pending = ctx
        except Exception:
            self._mv_true_ctx_pending = None
            _swallow()

    def _mv_cancel_terrain_job(self):
        job = getattr(self, '_mv_terr_job', None)
        self._mv_terr_job = None
        if job is not None:
            try:
                self.after_cancel(job)
            except Exception:
                _swallow()
        self._mv_terr_dirty = set()

    def _mv_terrain_cache_usable(self, st):
        if not (self._mv_tm_on() and st and st.get('tm_buf1x') is not None
                and st.get('tm_ctx') is not None and st.get('img') is not None):
            return False
        ctx = st['tm_ctx']
        # 双保险：换档或换地图后旧缓存绝不可用于增量
        return (ctx.get('doc_ref') is self.doc
                and ctx.get('map_path') == st.get('path')
                and len(st['tm_buf1x']) == ctx['w'] * ctx['h'] * 3)

    def _mv_after_terrain_edit(self, sel=None, cells=None, full=False):
        """覆盖物/弹坑/树改动后刷新画布：真图单格改动走局部增量（节流合并），其余全量重绘。

        `cells`：本次受影响的格子列表（默认取 `sel` 单格）；`full=True`（如全图清弹坑）强制全量。
        """
        st = getattr(self, 'mv_state', None)
        if st is not None:
            st['gdata'] = None
            st['udata'] = None
            if sel:
                st['sel'] = (int(sel[0]), int(sel[1]))
        target = [((int(c[0]), int(c[1]))) for c in (cells or ([] if sel is None else [sel]))]
        if (not full and target and self._mv_terrain_cache_usable(st)):
            dirty = getattr(self, '_mv_terr_dirty', None)
            if dirty is None:
                dirty = self._mv_terr_dirty = set()
            dirty.update(target)
            if getattr(self, '_mv_terr_job', None) is None:
                try:
                    self._mv_terr_job = self.after(120, self._mv_flush_terrain_dirty)
                except Exception:
                    self._mv_terr_job = None
            if sel:
                try:
                    self._mv_draw_sel()
                    self.mv_info.config(text=self._mv_info_text(int(sel[0]), int(sel[1])))
                except Exception:
                    _swallow()
            return
        self._mv_cancel_terrain_job()
        self._mv_full_terrain_redraw(sel)

    def _mv_full_terrain_redraw(self, sel=None):
        try:
            if self._mv_tm_on():
                self._mv_render_true()
            else:
                self.mv_render()
        except Exception:
            try:
                self.mv_render()
            except Exception:
                _swallow()
        if sel:
            try:
                self._mv_refresh_sel()
                self.mv_info.config(text=self._mv_info_text(int(sel[0]), int(sel[1])))
            except Exception:
                _swallow()

    @staticmethod
    def _cluster_terrain_cells(dirty_cells, max_dist=8):
        """把相距 ≤ max_dist 格的 dirty 格子并成一簇（连点邻近位置合并成一次小补丁）。"""
        pts = sorted(set(dirty_cells))
        clusters = []
        for p in pts:
            merged = False
            for cl in clusters:
                for q in cl:
                    if abs(p[0] - q[0]) <= max_dist and abs(p[1] - q[1]) <= max_dist:
                        cl.append(p)
                        merged = True
                        break
                if merged:
                    break
            if not merged:
                clusters.append([p])
        # 二次合并：簇扩大后新出现的桥接点可能把两簇拉近，做一次简单归并
        changed = True
        while changed and len(clusters) > 1:
            changed = False
            out = []
            used = [False] * len(clusters)
            for i in range(len(clusters)):
                if used[i]:
                    continue
                cur = list(clusters[i])
                used[i] = True
                for j in range(i + 1, len(clusters)):
                    if used[j]:
                        continue
                    if any(abs(a[0] - b[0]) <= max_dist and abs(a[1] - b[1]) <= max_dist
                           for a in cur for b in clusters[j]):
                        cur.extend(clusters[j])
                        used[j] = True
                        changed = True
                out.append(cur)
            clusters = out
        return clusters

    def _mv_flush_terrain_dirty(self):
        """防抖回调：把 120ms 内积累的格子分簇，逐簇做局部补丁；任一失败退回一次全量重烘。"""
        self._mv_terr_job = None
        dirty = sorted(getattr(self, '_mv_terr_dirty', set()) or set())
        self._mv_terr_dirty = set()
        st = getattr(self, 'mv_state', None) or {}
        if not dirty:
            return
        if not self._mv_terrain_cache_usable(st):
            self._mv_full_terrain_redraw(None)
            return
        import time as _time
        clusters = self._cluster_terrain_cells(dirty, max_dist=8)
        if len(dirty) > 300 or len(clusters) > 24:
            self._mv_full_terrain_redraw(None)
            return
        t0 = _time.perf_counter()
        for cl in clusters:
            if not self._mv_patch_true_terrain_once(cl):
                self._mv_full_terrain_redraw(None)
                return
        # 只同步「没贴图格」的 fallback 标记点（terr/ovl tag），不删底图/路径点/增量模型层
        try:
            c = self.mv_canvas
            c.delete('terr')
            c.delete('ovl')
            self._mv_tm_draw_terrain(c)
            self._mv_tm_draw_overlays(c)
        except Exception:
            _swallow()
        try:
            tm = st.get('tm') or {}
            ctx = st['tm_ctx']
            tm['trees'] = len(ctx.get('tree_items') or [])
            tm['ovl'] = len(ctx.get('ovl_items') or [])
            tm['tree_fb'] = list(ctx.get('tree_fallback') or [])
            tm['ovl_fb'] = list(ctx.get('ovl_fallback') or [])
        except Exception:
            _swallow()
        cost_ms = (_time.perf_counter() - t0) * 1000.0
        self._last_terrain_patch_info = {'n_cells': len(dirty), 'clusters': len(clusters),
                                         'ms': round(cost_ms, 1), 'mode': 'patch'}
        try:
            bst0 = self._mv_brush_st if getattr(self, '_mv_brush_st', None) else None
            if bst0 and bst0.get('on'):
                pass                    # 手持中：下面补画 ghost 会把状态栏改成「鼠标放置中…」
            elif time.time() < float(getattr(self, '_mv_brush_keep_status_until', 0) or 0):
                pass                    # 刚结束手持：保留「已收回鼠标…」汇总，别被刷新提示盖掉
            else:
                self.status.set('覆盖物/树已局部刷新（%d 格 / %d 块，%.0f ms；只改内存，保存才落盘）'
                                % (len(dirty), len(clusters), cost_ms))
        except Exception:
            _swallow()
        # 手持连刷中：局部刷新会重画 terr/ovl 图元并改写状态栏 ⇒ 把鼠标 ghost 补回最上层
        try:
            bst = getattr(self, '_mv_brush_st', None) or {}
            if bst.get('on') and bst.get('cell'):
                self._mv_brush_draw_ghost(bst['cell'])
            if bst.get('tree_pending'):
                self._mv_redraw_tree_pending()
        except Exception:
            _swallow()

    def _mv_patch_true_terrain_once(self, cl_cells):
        """对一簇格子重烘局部矩形并把像素写回 `st['img']`（PhotoImage copy，不重建整图）。"""
        import tile_render as tr
        st = self.mv_state
        doc = self.doc
        if doc is None:
            return False
        try:
            draw_ovl = bool(self.mv_ovl.get()) if hasattr(self, 'mv_ovl') else True
            draw_tree = self._mv_tree_on()
        except Exception:
            draw_ovl, draw_tree = True, True
        try:
            ovl = {}
            if draw_ovl:
                oc = doc.overlay_cells() or {}
                od = doc.overlay_data_cells() or {}
                ovl = {xy: (t, od.get(xy, 0)) for xy, t in oc.items()}
            trees = []
            if draw_tree:
                trees = [(t.get('x'), t.get('y'), t.get('type'))
                         for t in (doc.terrain_objects() or [])]
            # ctx 清单缓存按开关状态维护：若用户中途改了覆盖物/树开关，全量重绘会重建 ctx
            pr = tr.patch_true_map(st['tm_ctx'], st['tm_buf1x'], ovl, trees, cl_cells)
            if pr is None:
                return False
            bx0, by0, dw, dh, pbuf = pr
            sub = tk.PhotoImage(data=b'P6\n%d %d\n255\n' % (dw, dh) + pbuf)
            z = int((st.get('tm') or {}).get('zoom') or 1)
            disp = sub.zoom(z, z) if z > 1 else sub
            st['img'].tk.call(st['img'], 'copy', disp, '-to', int(bx0 * z), int(by0 * z))
            return True
        except Exception:
            _swallow()
            return False

    def mv_del_ovl_quick(self, x, y):
        """右键菜单：直接删该格覆盖物（不弹确认，只改内存）。"""
        try:
            r = self.doc.remove_overlay(x, y)
        except Exception as e:
            self.status.set('删覆盖物失败：%s' % e)
            return
        if r['removed']:
            self._mv_after_terrain_edit((x, y))
            self.status.set('已删除 (%d,%d) 覆盖物（只改内存，保存才落盘）' % (x, y))
        elif r['skipped']:
            self.status.set('未删：%s' % r['skipped'][0][1])

    def mv_del_smudge_quick(self, x, y):
        """右键菜单：删除该格所属整块弹坑。"""
        try:
            r = self.doc.remove_smudge_at(x, y)
        except Exception as e:
            self.status.set('删弹坑失败：%s' % e)
            return
        if r['removed_cells']:
            self._mv_after_terrain_edit((x, y))
            self.status.set('已删弹坑 %s（%d 格）' % (r['name'], r['removed_cells']))

    def mv_del_tree_quick(self, x, y):
        """右键菜单：直接删该格树/地形对象（带内部回滚保护，失败不污染内存）。"""
        t = self.doc.terrain_at(x, y)
        try:
            r = self.doc.remove_terrain_at(x, y)
        except Exception as e:
            self.status.set('删树失败（内存已回滚）：%s' % e)
            messagebox.showerror('删除失败', '删除失败，本次改动已回滚未写入：\n%s' % e)
            return
        if r.get('removed'):
            self._mv_after_terrain_edit((x, y))
            self.status.set('已删除 %s @(%d,%d)（只改内存，保存才落盘）' % (t['type'] if t else '树', x, y))

    # ---------------- ★§SOV11（2026-11-04）按坐标 / 路径点定位并居中 ----------------
    def _mv_cell_space(self):
        """当前视图的格子范围 `(W, H)` —— 必须与 `scrollregion` / 渲染用的是同一套。

        优先取上一次渲染实际用的画布格子数（`canvas_size()` 会被建筑/地形撑大，
        不一定等于地图声明的 `size`，用错了居中就会偏）。
        """
        st = getattr(self, 'mv_state', None) or {}
        if st.get('canv'):
            try:
                W, H = st['canv']
                return int(W), int(H)
            except Exception:
                _swallow()
        if st.get('ok') and st.get('mp'):
            try:
                W, H = st['mp']['size']
                return int(W), int(H)
            except Exception:
                _swallow()
        try:
            W, H = self._mv_dims()
        except Exception:
            W, H = 160, 160
        return int(W), int(H)

    # ---------------- ★2026-11-07 视图旋转（玩家：「地图向左旋转 90 度 更符合观感」） ----------------
    #
    # 存档里的地形坐标是**等距坐标**（0..2W × 0..2H 的菱形空间），按直角坐标直接画出来
    # 就是一整块斜 45° 的菱形。这里给一个"左旋 90°"的显示变换：
    #     格 (x, y) → (y, W0-1-x)        （逆时针；新宽 = H0，新高 = W0）
    # 变换**只发生在显示层**：存档坐标（`st['sel']`、写盘、日志）永远是原始坐标，
    # 只有"画到哪里"和"点到哪一格"过一下 `_mv_cell` / `_mv_unrot`。
    # 显示方式：0 原始（菱形）/ 1 左旋 90° / 2 转 180° / 3 右旋 90° / 4 俯视（菱形展开成矩形）
    MV_ROT_NAMES = ('原始（菱形）', '左旋 90°', '转 180°', '右旋 90°', '俯视（展开）')
    MV_ROT_KINDS = (4, 0, 1, 2, 3)          # 下拉 index → kind（俯视排第一，按玩家要求做默认）

    def _mv_rot_kind_now(self):
        """当前显示方式（0..4，见 `MV_ROT_NAMES`）。"""
        try:
            return int(self.mv_rot_kind.get() or 0) % 5
        except Exception:
            return 0

    def _mv_on_rot_cb(self, _e=None):
        """下拉选了某一项 ⇒ 写进变量再重绘。"""
        if getattr(self, '_cb_mv_rot', None) is None:
            return
        try:
            i = self._cb_mv_rot.current()
            if 0 <= i < len(self.MV_ROT_KINDS):
                self.mv_rot_kind.set(self.MV_ROT_KINDS[i])
        except Exception:
            _swallow()
        self._mv_on_rot()

    def _mv_sync_rot_cb(self):
        """把变量里的 kind 反映到下拉（自检/程序改 kind 时用）。"""
        if getattr(self, '_cb_mv_rot', None) is None:   # 方向下拉已移除（真图唯一视图）
            return
        try:
            k = self._mv_rot_kind_now()
            i = self.MV_ROT_KINDS.index(k)
            if self._cb_mv_rot.current() != i:
                self._cb_mv_rot.current(i)
        except Exception:
            _swallow()

    def _mv_rot_on(self):
        """是否发生了旋转（宽高要互换的那种：左旋/右旋 90°）。"""
        return self._mv_rot_kind_now() != 0

    def _mv_size0(self):
        """**旋转前**的画布格子数 `(W0, H0)` —— 坐标变换的基准空间。"""
        st = getattr(self, 'mv_state', None) or {}
        s0 = st.get('size0')
        if s0:
            try:
                return int(s0[0]), int(s0[1])
            except Exception:
                _swallow()
        c = st.get('canv')
        if c:
            a, b = int(c[0]), int(c[1])
            # 只有 90°/270° 才换宽高；180° 宽高不变
            return (b, a) if self._mv_rot_kind_now() in (1, 3) else (a, b)
        try:
            W, H = st['mp']['size'] if st.get('mp') else self._mv_dims()
            return int(W), int(H)
        except Exception:
            return 160, 160

    def _mv_xscale(self):
        """每格**宽** / 高的比：俯视展开时 2:1（和地编 minimap 同一比例），其它 1:1。

        ★2026-11-07：RA2 的 cell 在屏幕上本来就是扁的（tile 60×30），地编 minimap 也是 2:1；
          展开后按正方形画会显得"纵向拉长"，所以这里统一把横向乘 2。
        """
        return 2 if self._mv_ortho_ready() else 1

    def _mv_ortho(self):
        """俯视展开的参数 `{'s0','d0','cells','size'}`（没渲染过时是空的）。"""
        st = getattr(self, 'mv_state', None) or {}
        o = st.get('ortho')
        return o if isinstance(o, dict) else {}

    def _mv_ortho_ready(self):
        """有地图 + 选「俯视」+ 已经算过展开表 ⇒ 才走等距逆变换。"""
        st = getattr(self, 'mv_state', None) or {}
        return (self._mv_rot_kind_now() == 4 and st.get('ok') and st.get('mp')
                and bool(self._mv_ortho().get('size')))

    def _mv_disp_size(self):
        """**显示**用的画布格子数（90°/270° 宽高互换；俯视 ⇒ 展开后的矩形）。"""
        if self._mv_ortho_ready():
            return tuple(self._mv_ortho()['size'])
        W0, H0 = self._mv_size0()
        return (H0, W0) if self._mv_rot_kind_now() in (1, 3) else (W0, H0)

    def _mv_cell(self, x, y):
        """存档（等距）格坐标 → 显示格坐标。"""
        x, y = int(x), int(y)
        if self._mv_ortho_ready():
            o = self._mv_ortho()
            # ★等距逆变换：u = x-y, v = x+y（详见 map_render.ortho_map 的注释）
            return ((x - y - int(o['s0'])) // 2, (x + y - int(o['d0'])) // 2)
        k = self._mv_rot_kind_now()
        if not k or k == 4:             # 4 但没展开表（网格模式）⇒ 当作不转
            return x, y
        W0, H0 = self._mv_size0()
        if k == 1:                      # 左旋 90°
            return y, (W0 - 1 - x)
        if k == 2:                      # 180°
            return (W0 - 1 - x), (H0 - 1 - y)
        return (H0 - 1 - y), x          # 3 右旋 90°

    def _mv_unrot(self, u, v):
        """显示格坐标 → 存档（等距）格坐标。俯视走反查表 ⇒ 点哪格就是哪格。"""
        u, v = int(u), int(v)
        if self._mv_ortho_ready():
            o = self._mv_ortho()
            hit = (o.get('cells') or {}).get((u, v))
            if hit:
                return int(hit[0]), int(hit[1])
            uu = int(o['s0']) + 2 * u        # 空格：按公式反算（可能偏半格，不影响选位）
            vv = int(o['d0']) + 2 * v
            return int((uu + vv) // 2), int((vv - uu) // 2)
        k = self._mv_rot_kind_now()
        if not k or k == 4:
            return u, v
        W0, H0 = self._mv_size0()
        if k == 1:                      # u=y, v=W0-1-x
            return (W0 - 1 - v), u
        if k == 2:                      # u=W0-1-x, v=H0-1-y
            return (W0 - 1 - u), (H0 - 1 - v)
        return v, (H0 - 1 - u)          # 3 右旋：u=H0-1-y, v=x

    # ---------------- ★2026-11-07 俯视「半格」：点单位圆点却选中隔壁格 ----------------
    # 展开公式 i=(x−y−s0)//2、j=(x+y−d0)//2 是 2:1 合并：一个显示格压着**两个**
    # 存档 iso 半格（u、v 同奇偶的那两组解），例如本档显示格 (183,20) = iso (204,37)
    # 与 iso (205,37)。`cells` 反查表只留了其中一个（地形里先到的那个），于是点在
    # (205,37) 的 HTK 上的方块会被换算成 (204,37) ⇒ 「格 (204,37) 上没有单位」。
    # 修法：点选时把两个候选都算出来，优先落在**真有东西**的那个半格上。
    def _mv_ortho_candidates(self, u, v):
        """俯视显示格 `(u,v)` → 它压住的存档 iso 半格列表（最多 2 个，反查表那个排第一）。"""
        o = self._mv_ortho()
        try:
            s0, d0 = int(o['s0']), int(o['d0'])
        except Exception:
            return []
        out = []
        for p in (0, 1):
            for q in (0, 1):
                uu, vv = s0 + 2 * int(u) + p, d0 + 2 * int(v) + q
                if (vv - uu) % 2:           # u、v 必须同奇偶，否则 x/y 不是整数
                    continue
                c = ((uu + vv) // 2, (vv - uu) // 2)
                if c not in out:
                    out.append(c)
        hit = (o.get('cells') or {}).get((int(u), int(v)))
        if hit:
            hit = (int(hit[0]), int(hit[1]))
            if hit in out:
                out.remove(hit)
            out.insert(0, hit)              # 地形反查表那个 = 默认（空格时仍按旧行为）
        return out

    def _mv_half_score(self, c, unit_counts, occ, wps, marks):
        """这个半格「有多少东西」——点选时用来挑真正想操作的那一格。"""
        # ★单位压倒一切：点在单位方块上，就一定选到有单位的那半个格，
        #   别被另一半的建筑/路径点抢走（不然「删除该格单位」又会假阴性）。
        n = unit_counts.get(c, 0)
        s = (1000000 + min(n, 50)) if n else 0
        if c in occ:
            s += 10000
        if c in wps:
            s += 200
        if c in marks:
            s += 100
        return s

    def _mv_half_context(self):
        """一次性把点选打分要用的四张表备好（都走缓存，点一下不查全档）。"""
        st = getattr(self, 'mv_state', None) or {}
        unit_counts = {}
        try:
            for x, y, _t, _h in self._mv_units():
                unit_counts[(x, y)] = unit_counts.get((x, y), 0) + 1
        except Exception:
            _swallow()
        occ = st.get('occ') or {}
        wps = set()
        try:
            _mp, _only = self._mv_wp_points()
            for cc in list(_mp.values()) + list(_only.values()):
                wps.add((int(cc[0]), int(cc[1])))
        except Exception:
            _swallow()
        marks = set()
        try:
            if st.get('marks') is not None:      # 没缓存就不为一次点击去扫全档
                for m in (st.get('marks') or []):
                    marks.add((int(m['x']), int(m['y'])))
        except Exception:
            _swallow()
        return unit_counts, occ, wps, marks

    def _mv_pick_cell(self, u, v):
        """显示格 → 存档 iso 格（点选专用；非俯视/无地图仍走原来的 `_mv_unrot`）。"""
        if not self._mv_ortho_ready():
            return self._mv_unrot(u, v)
        cands = self._mv_ortho_candidates(u, v)
        if len(cands) < 2:
            return cands[0] if cands else self._mv_unrot(u, v)
        st = self.mv_state
        try:
            ctx = self._mv_half_context()
            scores = [self._mv_half_score(c, *ctx) for c in cands]
        except Exception:
            _swallow()
            return cands[0]
        pairs = sorted(zip(cands, scores), key=lambda t: -t[1])
        content = [c for c, s in pairs if s > 0]
        if not content:
            return pairs[0][0]                   # 两个半格都空 ⇒ 地形反查表那个
        if len(content) == 1:
            return content[0]                    # ★玩家那一例：只有 (205,37) 有 HTK
        # 两个半格都有东西：连点同一显示格 ⇒ 在它们之间轮换（否则永远够不到另一半）
        cur = tuple(st.get('sel') or ()) if st.get('sel') else None
        if st.get('last_disp') == (u, v) and cur in content:
            return content[(content.index(cur) + 1) % len(content)]
        return content[0]

    def _mv_on_rot(self):
        """切「左旋90°」⇒ 整图重绘（底图 + 所有叠加层都跟着换轴）。"""
        st = getattr(self, 'mv_state', None) or {}
        st['sel'] = None
        st['last_disp'] = None               # 换方向后不要接着上次的「半格轮换」
        if getattr(self, 'mv_true', None) is not None and self.mv_true.get():
            # ★2026-12-26：真实地形（TMP）只有「原始」方向有意义 —— 一改方向就退出
            #   真图模式、恢复原来的像素倍率（免得画布被当成真图像素坐标系用）。
            self.mv_true.set(False)
            st['tm'] = None
            try:
                st['scale'] = max(1, min(24, int(st.get('_pre_true_scale') or 8)))
            except Exception:
                st['scale'] = 8
        self._mv_sync_rot_cb()
        self._mv_cancel_render_job()
        try:
            self.mv_render()
        except Exception as e:
            try:
                self.status.set('旋转重绘失败：%s' % e)
            except Exception:
                _swallow()
            return
        try:
            self.status.set('地图显示：%s（点格子 / 定位坐标仍是存档里的原始坐标）'
                            % self.MV_ROT_NAMES[self._mv_rot_kind_now()])
        except Exception:
            _swallow()

    def _mv_scale_now(self):
        """当前每格像素数（渲染用同一套口径，别各算各的）。"""
        st = getattr(self, 'mv_state', None) or {}
        s = int(st.get('scale') or 8)
        return max(1, s) if (st.get('ok') and st.get('mp')) else max(2, s)

    def _mv_fill_wp_combo(self):
        """把路径点号填进「路径点」下拉（本图 [Waypoints] ∪ 存档里的号）。"""
        cb = getattr(self, '_cb_mv_gwp', None)
        if cb is None:
            return
        try:
            mp, only = self._mv_wp_points()
        except Exception:
            return
        vals = [str(n) for n in sorted(set(mp) | set(only))]
        try:
            cur = list(cb.cget('values') or [])
            if cur != vals:
                cb['values'] = vals
        except Exception:
            try:
                cb['values'] = vals
            except Exception:
                _swallow()

    def _mv_center_on(self, x, y):
        """把画布滚到让 (x,y) 落在视口正中（整图比视口小 ⇒ 贴左上，滚也无意义）。"""
        st = getattr(self, 'mv_state', None) or {}
        c = getattr(self, 'mv_canvas', None)
        if c is None:
            return
        if self._mv_tm_on():
            return self._mv_tm_center_on(x, y)
        try:
            c.update_idletasks()
        except Exception:
            _swallow()
        s = self._mv_scale_now()
        sx = s * self._mv_xscale()
        W, H = self._mv_cell_space()
        tw, th = W * sx, H * s
        vw = max(1, c.winfo_width())
        vh = max(1, c.winfo_height())
        cx, cy = (x + 0.5) * sx, (y + 0.5) * s
        left = 0 if tw <= vw else max(0, min(tw - vw, cx - vw / 2.0))
        top = 0 if th <= vh else max(0, min(th - vh, cy - vh / 2.0))
        try:
            # scrollregion = (0,0,tw,th) ⇒ moveto 的参数是「左边界 / 总宽」
            c.xview_moveto(0.0 if tw <= vw else left / float(tw))
            c.yview_moveto(0.0 if th <= vh else top / float(th))
        except Exception:
            _swallow()

    def mv_center_sel(self):
        """把视图重新居中到当前选中格（拖远了想回来用这个）。"""
        st = getattr(self, 'mv_state', None) or {}
        if not (st.get('sel')):
            self.status.set('先在地图上点一格，或在 X / Y 里填坐标后点「跳到格」')
            return
        x, y = st['sel']
        self._mv_center_on(*self._mv_cell(x, y))     # ★旋转：存档坐标 → 显示坐标
        self.status.set('视图已居中到 (%d,%d)' % (x, y))

    def mv_goto(self, x, y, why='', marker=True):
        """选中 (x,y) 并居中；越界/没开档返回 False（由调用方给提示）。

        marker=False 时不画格心黄色准星：跳到路径点/刚写完路径点时，准星圆环+十字
        正好压在蓝底编号牌正中央把编号盖掉（路径点本身已有绿旗绿牌，居中即可一眼看到）。
        """
        st = getattr(self, 'mv_state', None)
        if not st:
            return False
        if not self.doc:
            self.status.set('先打开一个存档')
            return False
        W, H = self._mv_size0()         # ★旋转：边界按**存档**坐标空间判（不是显示空间）
        if not (0 <= int(x) < W and 0 <= int(y) < H):
            self.status.set('%s 超出范围：当前这张图是 %d×%d（x 0..%d，y 0..%d）'
                            % (why or '目标坐标', W, H, W - 1, H - 1))
            return False
        x, y = int(x), int(y)
        st['sel'] = (x, y)
        st['last_disp'] = None           # 手动输坐标 ⇒ 不参与「连点轮换半格」
        self._mv_refresh_sel()          # ★只换选中框：跳转不再等 2 秒重绘
        _ux, _uy = self._mv_cell(x, y)  # ★旋转：居中/准星都按显示坐标画
        self._mv_center_on(_ux, _uy)
        # 跳转后画个醒目的十字准星（选中别处或下次重绘时清掉）
        if marker:
            try:
                s = self._mv_scale_now()
                c = self.mv_canvas
                if self._mv_tm_on():
                    cx, cy = self._mv_tm_c(x, y)
                    r = max(9.0, 2.5 * int(self._mv_tm_geom().get('zoom') or 1))
                else:
                    cx, cy = (_ux + 0.5) * s * self._mv_xscale(), (_uy + 0.5) * s
                    r = max(9.0, s * 1.8)
                c.create_line(cx - r, cy, cx + r, cy, fill='#FFD400', width=2, tags=('goto',))
                c.create_line(cx, cy - r, cx, cy + r, fill='#FFD400', width=2, tags=('goto',))
                c.create_oval(cx - r * 0.55, cy - r * 0.55, cx + r * 0.55, cy + r * 0.55,
                              outline='#FFD400', width=2, tags=('goto',))
            except Exception:
                _swallow()
        try:
            self.mv_gx.set(str(x))
            self.mv_gy.set(str(y))
        except Exception:
            _swallow()
        try:
            self.mv_info.config(text=self._mv_info_text(x, y))
        except Exception:
            _swallow()
        return True

    def mv_goto_xy(self):
        """「跳到格」：按 X / Y 框里的坐标定位。"""
        if not getattr(self, 'mv_state', None):
            return
        if not self.doc:
            self.status.set('先打开一个存档')
            return
        tx = (self.mv_gx.get() or '').strip()
        ty = (self.mv_gy.get() or '').strip()
        try:
            x, y = int(tx), int(ty)
        except Exception:
            self.status.set('X / Y 要填整数（现在是 “%s” / “%s”）' % (tx, ty))
            return
        W, H = self._mv_cell_space()
        if self.mv_goto(x, y, '坐标 (%d,%d)' % (x, y)):
            self.status.set('已跳到 (%d,%d)　当前图 %d×%d' % (x, y, W, H))

    def mv_goto_wp(self):
        """「跳到点」：按路径点号定位（先查地图定义的，再查只有存档里的）。"""
        if not getattr(self, 'mv_state', None):
            return
        if not self.doc:
            self.status.set('先打开一个存档')
            return
        raw = (self.mv_gwp.get() or '').strip()
        if not raw:
            self.status.set('填一个路径点号（也可以从下拉里选）')
            return
        try:
            n = int(raw.split()[0])
        except Exception:
            self.status.set('路径点号要填数字（现在是 “%s”）' % raw)
            return
        try:
            mp, only = self._mv_wp_points()
        except Exception:
            mp, only = {}, {}
        where, pos = '地图定义', mp.get(n)
        if pos is None:
            pos, where = only.get(n), '只有存档里'
        if pos is None:
            have = sorted(set(mp) | set(only))
            self.status.set(
                '没有 %d 号路径点（本图/本档共 %d 个：%s%s）'
                % (n, len(have), ','.join(str(v) for v in have[:14]),
                   ' …' if len(have) > 14 else ''))
            return
        x, y = pos
        if self.mv_goto(x, y, '路径点 %d' % n, marker=False):
            self.status.set('路径点 %d（%s）在 (%d,%d)，视图已居中' % (n, where, x, y))

    def _mv_mark_text(self, x, y):
        """该格的单元标记说明（没算过且显示关着就返回空，别为了一句话全档扫一遍）。"""
        st = getattr(self, 'mv_state', None) or {}
        marks = st.get('marks')
        if marks is None:
            try:
                if not (hasattr(self, 'mv_marks') and bool(self.mv_marks.get())):
                    return ''
            except Exception:
                return ''
            marks = self._mv_marks_data()
        mk = [m for m in marks if (m['x'], m['y']) == (x, y)]
        if not mk:
            return ''
        bits = []
        for m in mk[:4]:
            bits.append('%08X → %s（挂 %d）'
                        % (m['cell_key'], m.get('trigger_name') or m.get('trigger') or '?',
                           m['count']))
        more = '　等 %d 个' % len(mk) if len(mk) > 4 else ''
        return '　★单元标记：%d 个（%s%s）' % (len(mk), '、'.join(bits), more)

    def mv_new_wp(self):
        """「＋ 新建点」：在 X / Y 框（或选中格）上**新建**一个路径点（§SOV38）。

        号怎么定：
          · 「路径点」框里有号、且那个号当前是空的 ⇒ **就用它**（想指定号时先填它）；
          · 没填 / 那号已被占用 ⇒ 自动挑空号：优先「当前最大号 +1」，再退回最小的空号。

        底层还是 `SaveDoc.ensure_waypoint_at()` + `set_waypoint()`：**原地写 4 字节**，
        存档长度不变；`.MAP` 那份一律不动（本项目铁律：路径点只写存档）。
        该格**已经有**路径点时不会重复建 —— 直接跳过去并告知是几号。
        """
        if not self.doc:
            messagebox.showwarning('提示', '请先打开一个存档', parent=self)
            return
        W, H = self._mv_cell_space()
        # 目标格：优先 X / Y 框（点地图会自动回填，可手改成精确坐标），其次选中格
        tx = (self.mv_gx.get() or '').strip()
        ty = (self.mv_gy.get() or '').strip()
        x = y = None
        if tx or ty:
            try:
                x, y = int(tx), int(ty)
            except Exception:
                self.status.set('X 和 Y 要一起填整数（现在是 “%s” / “%s”）' % (tx, ty))
                return
        if x is None:
            sel = (getattr(self, 'mv_state', None) or {}).get('sel')
            if sel:
                x, y = int(sel[0]), int(sel[1])
        if x is None:
            self.status.set('先在地图上点一格，或在 X / Y 里填坐标，再点「＋ 新建点」')
            return
        if not (0 <= x < W and 0 <= y < H):
            self.status.set('坐标 (%d,%d) 超出范围：当前这张图是 %d×%d（x 0..%d，y 0..%d）'
                            % (x, y, W, H, W - 1, H - 1))
            return
        # ① 这格已经有路径点？不重复建（同格多点没意义，引擎也只用最小编号那个）
        try:
            same = sorted(n for n, c in (self.doc.waypoints_save() or {}).items()
                          if tuple(c) == (x, y))
        except Exception:
            same = []
        if same:
            n = same[0]
            try:
                self.mv_gwp.set(str(n))
            except Exception:
                _swallow()
            self.mv_goto(x, y, '路径点 %d' % n, marker=False)
            self.status.set('(%d,%d) 已经有路径点了（%s 号）⇒ 不重复新建'
                            % (x, y, '、'.join(str(v) for v in same)))
            return
        # ② 想用的号（可以不给）
        want = None
        raw = (self.mv_gwp.get() or '').strip()
        if raw:
            try:
                cand = int(raw.split()[0])
            except Exception:
                cand = None
            if cand is None:
                self.status.set('「路径点」框里要填数字（现在是 “%s”），或者清空让它自动挑号'
                                % raw)
                return
            if not (0 <= cand < self.doc.WP_COUNT):
                self.status.set('路径点号要 0..%d（现在是 %d）'
                                % (self.doc.WP_COUNT - 1, cand))
                return
            want = cand
        lim = self.doc.waypoint_limit()
        try:
            n = self.doc.ensure_waypoint_at(x, y, prefer=want)
        except Exception as e:
            messagebox.showerror('新建不了', str(e), parent=self)
            return
        if n is None:
            messagebox.showerror(
                '新建不了',
                '路径点表已经满了（0..%d 全被占用），没有空号可用。\n\n'
                '先把不用的点清掉（把它的坐标写成 0）再新建。' % lim,
                parent=self)
            return
        # ③ 让所有缓存与视图跟上（路径点表变了）
        st = getattr(self, 'mv_state', None) or {}
        st['wpdata'] = None
        st['gdata'] = None
        try:
            self._mv_fill_wp_combo()
        except Exception:
            _swallow()
        try:
            self.mv_canvas.delete('wp')
            if bool(getattr(self, 'mv_wp', None) and self.mv_wp.get()):
                self._mv_draw_waypoints(self.mv_canvas)
        except Exception:
            _swallow()
        try:
            self.mv_gwp.set(str(n))
        except Exception:
            _swallow()
        self.mv_goto(x, y, '新路径点 %d' % n, marker=False)
        extra = []
        if want is not None and n != want:
            extra.append('%d 号已经被占了，改用空号 %d' % (want, n))
        try:
            mmax = self.doc.map_waypoint_max()
        except Exception:
            mmax = None
        if mmax is not None and n > mmax:
            extra.append('地图 [Waypoints] 里没有这一号 —— 只写进存档，游戏内照样可用')
        self.status.set('已新建 %d 号路径点 @ (%d,%d)%s　→ 记得「保存」写盘'
                        % (n, x, y, ('　（' + '；'.join(extra) + '）') if extra else ''))

    def mv_set_wp_xy(self):
        """把「路径点」框里那号路径点改到 X / Y 框的坐标（只写存档，§SOV13）。

        底层是 `SaveDoc.set_waypoint()`：**原地改 4 字节**（x、y 各 u16），
        存档长度不变、写完立刻回读校验。`.MAP` 那份一律不动 ——
        本项目铁律：路径点只写存档，地图上的点请玩家自己在地编里改。
        """
        st = getattr(self, 'mv_state', None)
        if not self.doc:
            messagebox.showwarning('提示', '请先打开一个存档', parent=self)
            return
        raw = (self.mv_gwp.get() or '').strip()
        if not raw:
            messagebox.showinfo('先选一个路径点',
                                '在「路径点」框里填号（或从下拉里选），再点「✏ 写到 X/Y」。',
                                parent=self)
            return
        try:
            n = int(raw.split()[0])
        except Exception:
            self.status.set('路径点号要填数字（现在是 “%s”）' % raw)
            return
        if not (0 <= n < self.doc.WP_COUNT):
            self.status.set('路径点号要 0..%d（现在是 %d）' % (self.doc.WP_COUNT - 1, n))
            return
        tx = (self.mv_gx.get() or '').strip()
        ty = (self.mv_gy.get() or '').strip()
        try:
            x, y = int(tx), int(ty)
        except Exception:
            self.status.set('X / Y 要填整数（现在是 “%s” / “%s”）' % (tx, ty))
            return
        W, H = self._mv_cell_space()
        if not (0 <= x < W and 0 <= y < H):
            self.status.set('坐标 (%d,%d) 超出范围：当前这张图是 %d×%d（x 0..%d，y 0..%d）'
                            % (x, y, W, H, W - 1, H - 1))
            return
        try:
            old = self.doc.waypoint_cell(n)
        except Exception:
            old = None
        map_pos = None                       # 地图那份只作对照（绝不写）
        try:
            _mp, _only = self._mv_wp_points()
            map_pos = _mp.get(n)
        except Exception:
            _swallow()
        extra = []
        if map_pos and (int(map_pos[0]), int(map_pos[1])) != (x, y):
            extra.append('地图 [Waypoints] 里 %d 号在 (%d,%d) —— 本工具只写存档，'
                         '改完两边会不一致（地图那份请你自己在地编里改）。'
                         % (n, map_pos[0], map_pos[1]))
        if old is None:
            extra.append('这一号原来没有坐标 ⇒ 等于新建一个路径点。')
        if not messagebox.askyesno(
                '改 %d 号路径点' % n,
                '把 %d 号路径点从 %s 改到 (%d, %d)？\n\n'
                '只写存档的路径点表（原地 4 字节，存档长度不变），不写 .map。\n'
                '不可撤销 —— 建议先「备份存档」。%s'
                % (n, ('(%d, %d)' % tuple(old)) if old else '（空）', x, y,
                   ''.join('\n\n' + e for e in extra)),
                parent=self):
            return
        try:
            res = self.doc.set_waypoint(n, x, y)
        except Exception as e:
            messagebox.showerror('写不进去', str(e), parent=self)
            return
        st['wpdata'] = None                  # 路径点缓存要重算（这号坐标变了）
        try:
            self._mv_fill_wp_combo()
        except Exception:
            _swallow()
        try:
            self.mv_canvas.delete('wp')
            if bool(getattr(self, 'mv_wp', None) and self.mv_wp.get()):
                self._mv_draw_waypoints(self.mv_canvas)
        except Exception:
            _swallow()
        self.mv_goto(res[0], res[1], marker=False)   # 跳到新位置；不画准星免得盖住刚写的路径点编号
        self.status.set('已把 %d 号路径点写到 (%d,%d)%s%s'
                        % (n, res[0], res[1],
                           '（原来 (%d,%d)）' % tuple(old) if old else '（新建）',
                           '　⚠ 与地图 [Waypoints] 不一致（只改了存档）'
                           if (map_pos and (int(map_pos[0]), int(map_pos[1])) != res)
                           else ''))

    def _mv_info_text(self, x, y):
        """选中格的信息栏文本 —— 鼠标点选与「定位」共用（§SOV11 抽出来，避免两套文案）。"""
        import map_render as mr
        st = getattr(self, 'mv_state', None) or {}
        head = '选中格 (%d,%d)' % (x, y)
        if self._mv_ortho_ready():          # ★俯视：同时报"俯视格"，方便和地编 minimap 对位
            try:
                _i, _j = self._mv_cell(x, y)
                head += '　俯视格 (%d,%d)' % (_i, _j)
                # ★2026-11-07：一个俯视格压着两个 iso 半格。若另一半上有单位，
                #   明说出来（玩家手输坐标时不会误以为"这格真没单位"）。
                _sib = [tuple(c) for c in self._mv_ortho_candidates(_i, _j)
                        if tuple(c) != (x, y)]
                if _sib:
                    _uc = {}
                    for _ux, _uy, _t, _h in self._mv_units():
                        _uc[(_ux, _uy)] = _uc.get((_ux, _uy), 0) + 1
                    _notes = ['(%d,%d) %d 台单位' % (c[0], c[1], _uc[c])
                              for c in _sib if _uc.get(c)]
                    if _notes:
                        head += '　⚠ 同格另一半：%s（点该格切过去）' % '、'.join(_notes)
            except Exception:
                _swallow()
        # ★2026-12-27 玩家定案：可见区域可被触发调整（工具不读触发），静态蓝线判断会误报，
        #   故状态栏不再显示「在蓝线外（游戏里不显示这块地图）」提示。
        try:
            head += self._mv_terr_text(x, y)
        except Exception:
            _swallow()
        try:
            head += self._mv_ovl_text(x, y)
        except Exception:
            _swallow()
        if not (st.get('ok') and st.get('mp')):
            # 无地图模式：建筑 / 单位 / 路径点全来自存档
            try:
                bld, unit, wp = self._mv_grid_data()
            except Exception:
                bld, unit, wp = {}, {}, {}
            head += ('　建筑：%s' % bld[(x, y)]) if (x, y) in bld else '　建筑：无'
            if (x, y) in unit:
                head += '　单位：%s' % unit[(x, y)]
            wps = [n for n, c in wp.items() if c == (x, y)]
            if wps:
                head += '　路径点：%s' % ','.join(str(n) for n in wps)
            try:
                head += self._mv_mark_text(x, y)
            except Exception:
                _swallow()
            W, H = self._mv_cell_space()
            head += ('\n（未挂地图：按存档坐标 %d×%d 画网格；引擎原生建造不依赖地图，可直接放置）'
                     % (W, H))
            return head
        # 有地图：路径点（两组）/ 单位 / 该格建筑详情 + 落位判定
        # ★§SOV14：路径点**以存档为准**报（地图那份只作对照），否则改完存档点这一格
        #   会说"没有路径点"，和画布上的绿旗标记对不上。
        try:
            sv = dict(self.doc.waypoints_save() or {}) if self.doc else {}
            mp_w, _only = self._mv_wp_points()
            here = [n for n, cc in sorted(sv.items())
                    if (int(cc[0]), int(cc[1])) == (x, y)]
            if here:
                head += '　路径点（存档）：%s' % ','.join(str(n) for n in here)
                diff = [n for n in here if n in mp_w
                        and (int(mp_w[n][0]), int(mp_w[n][1])) != (x, y)]
                if diff:
                    head += '　⚠ 地图里这些号在别处：%s' % '、'.join(
                        '%d(%d,%d)' % (n, int(mp_w[n][0]), int(mp_w[n][1]))
                        for n in diff[:3])
            onlymap = [n for n, cc in sorted(mp_w.items())
                       if (int(cc[0]), int(cc[1])) == (x, y) and n not in sv]
            if onlymap:
                head += '　路径点（只有地图有、存档没有）：%s' % ','.join(
                    str(n) for n in onlymap)
        except Exception:
            _swallow()
        try:
            head += self._mv_mark_text(x, y)
        except Exception:
            _swallow()
        try:
            us = [t for (ux, uy, t, _h) in self._mv_units() if (ux, uy) == (x, y)]
            if us:
                show = '、'.join(us[:6])
                if len(us) > 6:
                    show += ' …（共 %d 台）' % len(us)
                head += '　单位：%s' % show
        except Exception:
            _swallow()
        b = (st.get('occ') or {}).get((x, y))
        if b:
            head += ('　该格建筑：%s（耐久 %d，所属方指针 0x%08X，挂接键 0x%08X，对象 @0x%X）'
                     % (b['type'], b['hp'], b['house'], b['tag'], b['base']))
        else:
            head += '　空（无建筑）'
        try:
            msgs = mr.check_cell(st['mp'], st['blds'], x, y)
        except Exception:
            msgs = []
        return head + ('\n' + '\n'.join(msgs) if msgs else '')

    def _mv_event_cell(self, event):
        """画布鼠标事件 → 地图格 `(x, y)`（越界/不在地图上返回 None）。供点选与拖拽共用。"""
        st = getattr(self, 'mv_state', None) or {}
        c = self.mv_canvas
        try:
            px, py = c.canvasx(event.x), c.canvasy(event.y)
        except Exception:
            return None
        if self._mv_tm_on():
            return self._mv_tm_pick(px, py)
        if not st.get('ok') or not st.get('mp'):
            if not self.doc:
                return None
            s = max(2, int(st.get('scale') or 8))
            sx = s * self._mv_xscale()
            u, v = int(px // sx), int(py // s)
            W, H = self._mv_disp_size()
            if not (0 <= u < W and 0 <= v < H):
                return None
        else:
            s = st['scale']
            sx = s * self._mv_xscale()
            u, v = int(px // sx), int(py // s)
        x, y = self._mv_pick_cell(u, v)
        return (x, y)

    def mv_click(self, event):
        """点画布 → 选中该格（信息栏与「定位」共用同一套文案，§SOV11）。"""
        st = getattr(self, 'mv_state', None)
        if not st:
            return
        if self._mv_tm_on():
            return self._mv_tm_click(event)
        xy = self._mv_event_cell(event)
        if not xy:
            return
        x, y = int(xy[0]), int(xy[1])
        s = max(2, int(st.get('scale') or 8)) if not (st['ok'] and st['mp']) else st['scale']
        sx = s * self._mv_xscale()
        u = int(self.mv_canvas.canvasx(event.x) // sx)
        v = int(self.mv_canvas.canvasy(event.y) // s)
        st['sel'] = (x, y)
        st['last_disp'] = (u, v) if self._mv_ortho_ready() else None
        self._mv_refresh_sel()
        # ★§SOV11：坐标回填到「定位」的两个输入框 —— 点一格就能看到精确坐标，
        #   想微调/复制也不必再算（拖到别处后点「居中选中」也能回来）。
        try:
            self.mv_gx.set(str(x))
            self.mv_gy.set(str(y))
        except Exception:
            _swallow()
        self.mv_info.config(text=self._mv_info_text(x, y))

    # ---------------- 地编式左键拖拽移动单位/建筑（2026-12-27 玩家要求） ----------------
    # 手感对齐地编：左键点在单位/建筑上即选中；按住左键不放拖动时出现地基/格预览框
    #   （绿 = 可放，红 = 放不下），松开左键落到目标格；拖回原格或拖到非法位置不移动。
    # 兼容性：位移 < 6px 松开视为普通单击（按下时已调 `mv_click` 完成选中）；
    #   双击第二次按下走 `<Double-1>`（Tk 只触发最具体的绑定），弹选项窗不受影响。

    def _mv_bld_size(self, b):
        """建筑真实地基 `(W, H)`（`doc.buildings()` 不带 `fp`，统一查 `foundation_of`）。"""
        memo = getattr(self, '_mv_fp_memo', None)
        if memo is None:
            memo = self._mv_fp_memo = {}
        t = b.get('type') or ''
        if t not in memo:
            try:
                w, h = self.doc.foundation_of(t)
            except Exception:
                w, h = 1, 1
            memo[t] = (int(w or 1), int(h or 1))
        return memo[t]

    def _mv_pick_drag_target(self, cell):
        """点选格 → `('building', b)` / `('unit', rec)` / None（建筑按真实地基多格命中）。"""
        if not self.doc or not cell:
            return None
        x, y = int(cell[0]), int(cell[1])
        # ① 建筑地基覆盖（点 3×3 建造厂任意一格都能抓起整栋）
        try:
            for b in (self.mv_state.get('blds') or self.doc.buildings()):
                if not isinstance(b.get('x'), int):
                    continue
                w, h = self._mv_bld_size(b)
                if b['x'] <= x < b['x'] + w and b['y'] <= y < b['y'] + h:
                    return ('building', b)
        except Exception:
            _swallow()
        # ② 该格上的单位（用 `unit_records()` 全量记录，不用漏型号的 house_placements）
        try:
            urs = [r for r in (self.doc.unit_records() or [])
                   if r.get('x') == x and r.get('y') == y]
            if urs:
                return ('unit', urs[0])
        except Exception:
            _swallow()
        # ③ 视觉容差兜底（只在 cell 本身无建筑也无单位时）：高楼 SHP 往屏幕上方延伸，
        #   点在楼顶图案上时换算格落在地基外**上方** 1~2 格 ⇒ 楼地基在点击格下方
        #   （iso 屏幕下方 = x+y 变大，即 x+1 / y+1 方向）。
        blds = (getattr(self, 'mv_state', None) or {}).get('blds') or []
        if not blds and self.doc:
            try:
                blds = self.doc.buildings() or []
            except Exception:
                blds = []
        for cx, cy in ((x + 1, y), (x, y + 1), (x + 1, y + 1),
                       (x + 2, y), (x, y + 2), (x + 2, y + 1), (x + 1, y + 2),
                       (x + 3, y), (x, y + 3), (x + 2, y + 2)):
            for b in blds:
                if not isinstance(b.get('x'), int):
                    continue
                w, h = self._mv_bld_size(b)
                if b['x'] <= cx < b['x'] + w and b['y'] <= cy < b['y'] + h:
                    return ('building', b)
        return None

    # ---------------- 路径点标记的几何 / 像素命中（★2026-12-29 路径点也可左键拖动） ----------------
    # 手感与单位/建筑一致：左键按在路径点标记（绿椭圆 + 绿旗 + 蓝底编号牌）上按住拖走，
    # 松开左键落到目标格 ⇒ `SaveDoc.set_waypoint()` 原地改 4 字节（只写存档、不写 .map）。
    # 标记是**像素级**拾取（比单位/建筑的整格拾取更精确）：点在标记上就拖路径点，
    # 点同一格的其它位置仍按原逻辑选单位/建筑；看不见（「路径点」勾选框关）就不响应。

    def _mv_wp_mark_u(self):
        """路径点标记缩放系数 u —— 与 `_mv_draw_waypoints` / `_mv_tm_draw_waypoints` 同口径。"""
        st = getattr(self, 'mv_state', None) or {}
        if self._mv_tm_on():
            z = int((st.get('tm') or {}).get('zoom') or 1)
            return min(2.2, 1.0 + 0.4 * (z - 1))          # z=1:1.0 2:1.4 3:1.8 4:2.2
        s = max(1, int(st.get('scale') or 8))
        return max(0.75, min(1.8, s / 10.0))

    def _mv_wp_screen(self, x0, y0):
        """路径点（存档格坐标）→ 画布像素中心 `(cx, cy)`（与绘制同一套换算）。"""
        if self._mv_tm_on():
            return self._mv_tm_c(int(x0), int(y0))
        st = getattr(self, 'mv_state', None) or {}
        s = max(1, int(st.get('scale') or 8))
        x, y = self._mv_cell(int(x0), int(y0))
        sx = s * self._mv_xscale()
        return (x * sx + sx / 2.0, y * s + s / 2.0)

    def _mv_wp_mark_bbox(self, cx, cy, n, u):
        """路径点标记拾取盒 `(x0, y0, x1, y1)`：与 `_mv_draw_wp_mark` 几何一致，另留 2px 容差。

        覆盖 绿椭圆(cx±10u, cy±5u) + 旗杆/旗面(顶部到 cy-5u-13u) + 编号牌(以 cy 为中心)。
        """
        rx, ry = 10.0 * u, 5.0 * u
        pole, fw = 13.0 * u, 11.0 * u
        fp = max(8, int(round(10.0 * u)))
        bw = max(14.0 * u, len(str(n)) * 6.6 * u + 7.0 * u)
        bh = max(13.0 * u, fp + 4.0 * u)
        pad = 2.0
        return (cx - max(rx, bw / 2.0, fw) - pad,
                cy - ry - pole - pad,
                cx + max(rx, bw / 2.0) + pad,
                cy + max(ry, bh / 2.0) + pad)

    def _mv_pick_wp_at(self, event):
        """鼠标位置是否落在某个**存档路径点**的标记上 → `(n, (x, y))` / None。

        · 只看存档里有的号（灰牌=只在 .map 里有的不拖：本项目铁律不写 .map）；
        · 多个标记重叠时取离鼠标最近的，平手取号小的；
        · 坐标用画布坐标系（`canvasx/canvasy`），与绘制同一坐标空间。
        """
        if not self.doc:
            return None
        try:
            px, py = self.mv_canvas.canvasx(event.x), self.mv_canvas.canvasy(event.y)
        except Exception:
            return None
        try:
            sv = dict(self.doc.waypoints_save() or {})
        except Exception:
            sv = {}
        if not sv:
            return None
        u = self._mv_wp_mark_u()
        tm = self._mv_tm_on()
        W = H = 0
        if not tm:                       # 与 `_mv_draw_waypoints` 一致：非真图只画显示范围内的点
            try:
                W, H = self._mv_disp_size()
            except Exception:
                W = H = 0
        best = None
        for n, (x0, y0) in sorted(sv.items()):
            try:
                if W and H:
                    dx, dy = self._mv_cell(x0, y0)
                    if not (0 <= dx < W and 0 <= dy < H):
                        continue
                cx, cy = self._mv_wp_screen(x0, y0)
            except Exception:
                continue
            bx0, by0, bx1, by1 = self._mv_wp_mark_bbox(cx, cy, n, u)
            if bx0 <= px <= bx1 and by0 <= py <= by1:
                d = (px - cx) ** 2 + (py - cy) ** 2
                if best is None or d < best[0]:
                    best = (d, int(n), (int(x0), int(y0)))
        return None if best is None else (best[1], best[2])

    def _mv_check_wp_drop(self, n, x, y):
        """把 n 号路径点拖到 (x,y) 能否落 → `(ok, reason)`（只读，不写任何字节）。"""
        n = int(n)
        x, y = int(x), int(y)
        W = H = 0
        try:
            W, H = self._mv_cell_space()
        except Exception:
            _swallow()
        if not (0 <= x < W and 0 <= y < H):
            return False, '目标 (%d,%d) 不在当前地图范围 %d×%d 内（x 0..%d，y 0..%d）' % (
                x, y, W, H, W - 1, H - 1)
        lim = int(getattr(self.doc, 'WP_COORD_MAX', 511) or 511)
        if x > lim or y > lim:
            return False, '坐标超出路径点坐标上限 0..%d' % lim
        try:
            sv = dict(self.doc.waypoints_save() or {}) if self.doc else {}
        except Exception:
            sv = {}
        same = sorted(k for k, c in sv.items()
                      if k != n and (int(c[0]), int(c[1])) == (x, y))
        if same:
            return False, '目标 (%d,%d) 已有 %s 号路径点（同格只留一个）' % (
                x, y, '、'.join(str(v) for v in same))
        return True, ''

    def _mv_left_press(self, event):
        """左键按下：先照旧选中该格，再记录拖拽起点与候选对象。

        ★2026-12-29：先做**路径点标记**像素命中（标记画在最上层，与地编里一样
          点牌子就是选路径点）；命中且「路径点」层开着 ⇒ 这次拖的是路径点
          （`kind='waypoint'`），否则才走建筑/单位/空格容差的原逻辑。
        """
        self._mv_l_press = None
        if (getattr(self, '_mv_brush_st', None) or {}).get('on'):
            self._mv_last_click = None
            self._mv_brush_place_at(event)
            return 'break'
        try:
            self.mv_canvas.focus_set()     # 让 Delete 键作用在地图上，而不是还留在输入框里
        except Exception:
            _swallow()
        try:
            self.mv_click(event)
        except Exception:
            _swallow()
        if not self.doc:
            return
        # ★2026-12-29：单元标记画在路径点/单位之上 ⇒ 像素命中也最先查它（绿圈黄叉椭圆）
        hit_m = self._mv_pick_mark_at(event)
        if hit_m:
            m0 = hit_m['marker']
            mx, my = int(m0['x']), int(m0['y'])
            self._mv_l_press = {
                'cell': (mx, my), 'src': (mx, my), 'b_off': (0, 0),
                'px': int(getattr(event, 'x', 0)), 'py': int(getattr(event, 'y', 0)),
                'kind': 'cellmark', 'obj': dict(m0), 'dragging': False, 'rcache': {},
            }
            return
        try:
            wp_on = bool(getattr(self, 'mv_wp', None) and self.mv_wp.get())
        except Exception:
            wp_on = False
        if wp_on:
            hit = self._mv_pick_wp_at(event)
            if hit:
                n, (wx, wy) = hit
                self._mv_l_press = {
                    'cell': (wx, wy), 'src': (wx, wy), 'b_off': (0, 0),
                    'px': int(getattr(event, 'x', 0)), 'py': int(getattr(event, 'y', 0)),
                    'kind': 'waypoint', 'obj': {'n': n, 'x': wx, 'y': wy},
                    'dragging': False, 'rcache': {},
                }
                return
        cell = self._mv_event_cell(event)
        if not cell:
            return
        tgt = self._mv_pick_drag_target(cell)
        if not tgt:
            return
        kind, obj = tgt
        cx, cy = int(cell[0]), int(cell[1])
        # 建筑保持「抓起偏移」：抓着 4×4 楼的哪个位置，拖着时那部分就一直在鼠标下（抓起不跳格）
        if kind == 'building':
            ox0, oy0 = int(obj['x']), int(obj['y'])
            b_off = (cx - ox0, cy - oy0)
        else:
            ox0, oy0 = cx, cy
            b_off = (0, 0)
        self._mv_l_press = {
            'cell': (cx, cy), 'src': (ox0, oy0), 'b_off': b_off,
            'px': int(getattr(event, 'x', 0)), 'py': int(getattr(event, 'y', 0)),
            'kind': kind, 'obj': obj, 'dragging': False, 'rcache': {},
        }

    def _mv_left_motion(self, event):
        """按住左键移动：超 6px 进入拖拽态，画绿/红落点预览（只动图元，不重烘底图）。"""
        p = getattr(self, '_mv_l_press', None)
        if not p or not p.get('kind'):
            return
        if not p['dragging']:
            if (int(event.x) - p['px']) ** 2 + (int(event.y) - p['py']) ** 2 < 36:
                return
            p['dragging'] = True
            try:
                self.mv_canvas.config(cursor='fleur')
            except Exception:
                _swallow()
            if p['kind'] == 'waypoint':
                what = '%d 号路径点' % p['obj']['n']
            elif p['kind'] == 'cellmark':
                what = '单元标记 CellTag %08X' % int(p['obj']['cell_key'])
            else:
                what = p['obj'].get('type') or ''
            self.status.set('拖拽移动中：%s —— 拖到目标位置松开左键放下（绿可放 / 红不可放）'
                            % what)
        cell = self._mv_event_cell(event)
        p['hover_cell'] = tuple(cell) if cell else None
        if not cell:
            self.mv_canvas.delete('dragghost')
            return
        if p['kind'] == 'cellmark':
            mx, my = int(cell[0]), int(cell[1])
            ok, msg = self._mv_check_mark_drop(p['obj'], mx, my)
            self._mv_draw_mark_drag_ghost(p, mx, my, ok, msg)
            return
        if p['kind'] == 'waypoint':
            wx, wy = int(cell[0]), int(cell[1])
            ok, msg = self._mv_check_wp_drop(p['obj']['n'], wx, wy)
            self._mv_draw_wp_drag_ghost(p, wx, wy, ok, msg)
            return
        offx, offy = p.get('b_off', (0, 0))
        nx, ny = int(cell[0]) - offx, int(cell[1]) - offy
        kind, obj = p['kind'], p['obj']
        ck = (nx, ny)
        cached = p['rcache'].get(ck)
        if cached is None:
            try:
                ctx = p.get('ctx')
                if ctx is None:
                    ctx = p['ctx'] = self.doc.drop_context(
                        ini_path=self._mv_rules_path())
                if kind == 'building':
                    ok, msg = self.doc.check_building_drop(obj, nx, ny, ctx=ctx)
                else:
                    ok, msg = self.doc.check_unit_drop(obj, nx, ny, ctx=ctx)
            except Exception as e:
                ok, msg = False, '检查失败：%s' % e
            cached = (ok, msg)
            if len(p['rcache']) < 512:
                p['rcache'][ck] = cached
        ok, msg = cached
        self._mv_draw_drag_ghost(p, nx, ny, ok, msg)

    def _mv_left_release(self, event):
        """松开左键：先裁决是否为手动双击（弹选项窗），否则按原逻辑处理单击/拖拽移动。"""
        p = getattr(self, '_mv_l_press', None)
        self._mv_l_press = None
        try:
            self.mv_canvas.delete('dragghost')
            self.mv_canvas.config(cursor='')
        except Exception:
            _swallow()
        if not p:
            return
        try:
            if self._mv_try_dblclick_on_release(p, event):
                return
        except Exception:
            _swallow()
        if not p.get('dragging'):
            return
        if not self.doc:
            return
        kind, obj = p['kind'], p['obj']
        sx, sy = p.get('src') or p['cell']
        if kind == 'cellmark':
            cell = self._mv_event_cell(event) or p.get('hover_cell')
            self._mv_finish_mark_drag(obj, int(sx), int(sy), cell)
            return
        if kind == 'waypoint':
            cell = self._mv_event_cell(event) or p.get('hover_cell')
            self._mv_finish_wp_drag(obj['n'], int(sx), int(sy), cell)
            return
        offx, offy = p.get('b_off', (0, 0))
        cell = self._mv_event_cell(event) or p.get('hover_cell')
        nx = int(cell[0]) - offx if cell else -99999
        ny = int(cell[1]) - offy if cell else -99999
        if not cell or (nx, ny) == (sx, sy):
            self._mv_refresh_sel()
            self.status.set('已放回原位 (%d,%d)，未改动' % (sx, sy))
            return
        label = obj.get('type') or '?'
        try:
            # 落盘前用**最新**上下文再体检一次（不沿用拖拽中途的旧缓存）
            ini_path = self._mv_rules_path()
            ctx = self.doc.drop_context(ini_path=ini_path)
            if kind == 'building':
                ok, why = self.doc.check_building_drop(obj, nx, ny, ctx=ctx)
            else:
                ok, why = self.doc.check_unit_drop(obj, nx, ny, ctx=ctx)
            if not ok:
                self.status.set('未移动 %s：%s' % (label, why))
                self.mv_info.config(text='未移动 %s（仍在格 (%d,%d)）：\n%s'
                                         % (label, sx, sy, why))
                try:
                    self.bell()
                except Exception:
                    _swallow()
                self._mv_refresh_sel()
                return
            self.status.set('正在把 %s 从 (%d,%d) 移到 (%d,%d)…' % (label, sx, sy, nx, ny))
            self.update_idletasks()
            if kind == 'building':
                lv_delta = 0
                try:
                    terr = (self.mv_state.get('mp') or {}).get('terrain') or {}
                    lv_old = int((terr.get((sx, sy)) or (0, 0, 0))[2] or 0)
                    lv_new = int((terr.get((nx, ny)) or (0, 0, lv_old))[2] or 0)
                    lv_delta = lv_new - lv_old
                except Exception:
                    lv_delta = 0
                r = self.doc.move_building_to(obj['base'], nx, ny,
                                              lv_delta=lv_delta, ini_path=ini_path)
            else:
                r = self.doc.set_unit_cell(obj, nx, ny)
            self._mv_after_move_refresh(nx, ny)
            extra = ''
            if kind == 'building' and r.get('anims_moved'):
                extra = '，附着动画 %d 个已同步' % r['anims_moved']
            self.mv_info.config(
                text='已把 %s %s 从格 (%d,%d) 移到 (%d,%d)（地基与格占用已更新%s）。\n'
                     '改的是当前内存里的存档，确认无误后请点「另存为新文件」写盘。'
                     % (('建筑' if kind == 'building' else '单位'), label, sx, sy, nx, ny, extra))
            self.status.set('移动完成：%s (%d,%d) → (%d,%d)' % (label, sx, sy, nx, ny))
        except Exception as e:
            self.status.set('移动失败（未落盘）：%s' % e)
            try:
                self._mv_after_move_refresh(sx, sy, render=True)
            except Exception:
                _swallow()
            messagebox.showerror('移动失败', '%s %s 移动到 (%d,%d) 失败：\n%s'
                                             % ('建筑' if kind == 'building' else '单位',
                                                label, nx, ny, e))

    def _mv_after_move_refresh(self, sel_x, sel_y, render=True):
        """移动落盘后刷新建筑/单位/占格缓存并重绘，选中新格。"""
        st = self.mv_state
        st['blds'] = self.doc.buildings()
        st['gdata'] = None
        st['udata'] = None
        st['bdata'] = None
        st['occ'] = None
        st['sel'] = (int(sel_x), int(sel_y))
        if render:
            self.mv_render()
        self._mv_draw_sel()
        try:
            self.mv_gx.set(str(sel_x))
            self.mv_gy.set(str(sel_y))
        except Exception:
            _swallow()

    def _mv_draw_drag_ghost(self, p, nx, ny, ok, msg):
        """画拖拽预览：地基逐格绿/红菱形（或矩形）+ 顶部说明标签 + 原位置虚线框。"""
        c = self.mv_canvas
        try:
            c.delete('dragghost')
        except Exception:
            _swallow()
        kind, obj = p['kind'], p['obj']
        if kind == 'building':
            w, h = self._mv_bld_size(obj)
        else:
            w, h = 1, 1
        outline = '#16A34A' if ok else '#DC2626'
        fill = '#86EFAC' if ok else '#FCA5A5'
        sx, sy = p.get('src') or p['cell']
        tm = self._mv_tm_on()

        def _rect_cell(x, y, **kw):
            if tm:
                z = int(self._mv_tm_geom().get('zoom') or 1)
                cx, cy = self._mv_tm_c(x, y)
                pts = (cx, cy - 15 * z, cx + 30 * z, cy, cx, cy + 15 * z, cx - 30 * z, cy)
                return c.create_polygon(*pts, tags=('dragghost',), **kw)
            dx, dy = self._mv_cell(x, y)
            s = self._mv_scale_now()
            sxp = s * self._mv_xscale()
            return c.create_rectangle(dx * sxp, dy * s, (dx + 1) * sxp, (dy + 1) * s,
                                      tags=('dragghost',), **kw)

        for i in range(w):
            for j in range(h):
                try:
                    _rect_cell(nx + i, ny + j, fill=fill, outline='', stipple='gray50')
                except Exception:
                    _swallow()
        # 外框：把地基外圈格的菱形/矩形边加粗描一遍（贴合地形起伏，坡地也不会画歪）
        for i in range(w):
            for j in range(h):
                if i in (0, w - 1) or j in (0, h - 1):
                    try:
                        _rect_cell(nx + i, ny + j, fill='', outline=outline, width=2)
                    except Exception:
                        _swallow()
        try:
            _rect_cell(sx, sy, fill='', outline='#FACC15', width=2, dash=(4, 3))
        except Exception:
            _swallow()
        # 标签放在地基首格上方
        label = '%s  (%d,%d)%s' % (obj.get('type') or '?', nx, ny,
                                   '' if ok else ('\n不可放：' + msg))
        try:
            if tm:
                z = int(self._mv_tm_geom().get('zoom') or 1)
                tx, ty = self._mv_tm_c(nx, ny)
                ty -= (20 * z + 10)
            else:
                dx, dy = self._mv_cell(nx, ny)
                s = self._mv_scale_now()
                tx, ty = (dx + 0.5) * s * self._mv_xscale(), dy * s - 6
            tid = c.create_text(tx + 4, ty - 10, anchor='w', text=label,
                                fill='#14532D' if ok else '#991B1B',
                                font=('Microsoft YaHei UI', 9, 'bold'), tags=('dragghost',))
            bb = c.bbox(tid)
            if bb:
                rid = c.create_rectangle(bb[0] - 5, bb[1] - 3, bb[2] + 5, bb[3] + 3,
                                         fill='#FFF8DC' if ok else '#FEE2E2',
                                         outline=outline, width=1, tags=('dragghost',))
                try:
                    c.tag_lower(rid, tid)
                except Exception:
                    _swallow()
        except Exception:
            _swallow()

    # ---------------- ★2026-12-29 左键拖拽路径点（与单位/建筑同一套手感） ----------------
    def _mv_draw_wp_drag_ghost(self, p, wx, wy, ok, msg):
        """路径点拖拽预览：目标格绿/红高亮 + 目标位置画同款编号牌 + 原格虚线框 + 标签。"""
        c = self.mv_canvas
        try:
            c.delete('dragghost')
        except Exception:
            _swallow()
        n = p['obj']['n']
        sx, sy = p.get('src') or p['cell']
        outline = '#16A34A' if ok else '#DC2626'
        fill = '#86EFAC' if ok else '#FCA5A5'
        tm = self._mv_tm_on()

        def _cell_shape(x, y, **kw):
            if tm:
                z = int(self._mv_tm_geom().get('zoom') or 1)
                cx, cy = self._mv_tm_c(x, y)
                pts = (cx, cy - 15 * z, cx + 30 * z, cy, cx, cy + 15 * z, cx - 30 * z, cy)
                return c.create_polygon(*pts, tags=('dragghost',), **kw)
            dx, dy = self._mv_cell(x, y)
            s = self._mv_scale_now()
            sxp = s * self._mv_xscale()
            return c.create_rectangle(dx * sxp, dy * s, (dx + 1) * sxp, (dy + 1) * s,
                                      tags=('dragghost',), **kw)

        try:
            _cell_shape(wx, wy, fill=fill, outline='', stipple='gray50')
            _cell_shape(wx, wy, fill='', outline=outline, width=2)
            _cell_shape(sx, sy, fill='', outline='#FACC15', width=2, dash=(4, 3))
        except Exception:
            _swallow()
        # 目标位置的编号牌预览（dragghost 标签；可放=亮色同款，不可放=灰样提示）
        try:
            cx, cy = self._mv_wp_screen(wx, wy)
            self._mv_draw_wp_mark(c, cx, cy, n, self._mv_wp_mark_u(),
                                  'save' if ok else 'only', tags=('dragghost',))
        except Exception:
            _swallow()
        label = '%d 号路径点  (%d,%d)%s' % (n, wx, wy,
                                           '' if ok else ('\n不可放：' + msg))
        try:
            if tm:
                z = int(self._mv_tm_geom().get('zoom') or 1)
                tx, ty = self._mv_tm_c(wx, wy)
                ty -= (20 * z + 10)
            else:
                dx, dy = self._mv_cell(wx, wy)
                s = self._mv_scale_now()
                tx, ty = (dx + 0.5) * s * self._mv_xscale(), dy * s - 6
            tid = c.create_text(tx + 4, ty - 10, anchor='w', text=label,
                                fill='#14532D' if ok else '#991B1B',
                                font=('Microsoft YaHei UI', 9, 'bold'), tags=('dragghost',))
            bb = c.bbox(tid)
            if bb:
                rid = c.create_rectangle(bb[0] - 5, bb[1] - 3, bb[2] + 5, bb[3] + 3,
                                         fill='#FFF8DC' if ok else '#FEE2E2',
                                         outline=outline, width=1, tags=('dragghost',))
                try:
                    c.tag_lower(rid, tid)
                except Exception:
                    _swallow()
        except Exception:
            _swallow()

    def _mv_finish_wp_drag(self, n, sx, sy, cell):
        """松开左键：把 n 号路径点从 (sx,sy) 拖到 `cell` 对应格并落盘（只写存档 4 字节）。"""
        if not cell:
            self._mv_refresh_sel()
            self.status.set('已放回原位 (%d,%d)，未改动' % (sx, sy))
            return False
        nx, ny = int(cell[0]), int(cell[1])
        if (nx, ny) == (sx, sy):
            self._mv_refresh_sel()
            self.status.set('已放回原位 (%d,%d)，未改动' % (sx, sy))
            return False
        ok, why = self._mv_check_wp_drop(n, nx, ny)
        if not ok:
            self.status.set('未移动 %d 号路径点：%s' % (n, why))
            try:
                self.mv_info.config(text='未移动 %d 号路径点（仍在格 (%d,%d)）：\n%s'
                                         % (n, sx, sy, why))
            except Exception:
                _swallow()
            try:
                self.bell()
            except Exception:
                _swallow()
            self._mv_refresh_sel()
            return False
        map_pos = None                        # 地图那份只作对照（绝不写）
        try:
            _mp, _only = self._mv_wp_points()
            map_pos = _mp.get(n)
        except Exception:
            _swallow()
        try:
            res = self.doc.set_waypoint(n, nx, ny)
        except Exception as e:
            self.status.set('移动 %d 号路径点失败：%s' % (n, e))
            try:
                messagebox.showerror('移动失败', '%d 号路径点移到 (%d,%d) 失败：\n%s'
                                                 % (n, nx, ny, e))
            except Exception:
                _swallow()
            try:
                self._mv_after_wp_move_refresh(n, sx, sy)
            except Exception:
                _swallow()
            return False
        self._mv_after_wp_move_refresh(n, res[0], res[1])
        warn = ''
        if map_pos and (int(map_pos[0]), int(map_pos[1])) != (res[0], res[1]):
            warn = '　⚠ 与地图 [Waypoints] 不一致（只改了存档）'
        self.status.set('已把 %d 号路径点从 (%d,%d) 移到 (%d,%d)%s　→ 记得「保存」写盘'
                        % (n, sx, sy, res[0], res[1], warn))
        try:
            tail = ''
            if map_pos and (int(map_pos[0]), int(map_pos[1])) != (res[0], res[1]):
                tail = ('\n\n⚠ 地图 [Waypoints] 里 %d 号在 (%d,%d) —— 本工具只写存档，'
                        '地图那份请你自己在地编里改。' % (n, map_pos[0], map_pos[1]))
            self.mv_info.config(
                text='已把 %d 号路径点从 (%d,%d) 移到 (%d,%d)（只写存档路径点表 4 字节，'
                     '存档长度不变）。\n改的是当前内存里的存档，确认无误后请点「另存为新文件」写盘。%s'
                     % (n, sx, sy, res[0], res[1], tail))
        except Exception:
            _swallow()
        return True

    def _mv_after_wp_move_refresh(self, n, sel_x, sel_y):
        """路径点拖动落盘后：清缓存、重画路径点层、选中新格并回填输入框。"""
        st = getattr(self, 'mv_state', None) or {}
        st['wpdata'] = None
        st['gdata'] = None
        st['sel'] = (int(sel_x), int(sel_y))
        st['last_disp'] = None
        try:
            self._mv_fill_wp_combo()
        except Exception:
            _swallow()
        try:
            c = self.mv_canvas
            c.delete('wp')
            if bool(getattr(self, 'mv_wp', None) and self.mv_wp.get()):
                self._mv_draw_waypoints(c)
                # 重画的 wp 图元会落在最顶层 ⇒ 降回原来的层级（在地形/标记/单位/选中框之下）
                for anchor in ('terr', 'cellmark', 'ovl', 'unit', 'selbox'):
                    if c.find_withtag(anchor):
                        c.tag_lower('wp', anchor)
                        break
        except Exception:
            _swallow()
        try:
            if getattr(self, 'mv_gwp', None) is not None:
                self.mv_gwp.set(str(n))
            if getattr(self, 'mv_gx', None) is not None:
                self.mv_gx.set(str(sel_x))
            if getattr(self, 'mv_gy', None) is not None:
                self.mv_gy.set(str(sel_y))
        except Exception:
            _swallow()
        self._mv_refresh_sel()

    # ---------------- 双击地图建筑/单位 → 地编式「选项」弹窗（2026-12-27） ----------------
    def _mv_objects_on_cell(self, cell):
        """返回 (cell 上的建筑 dict 或 None, [cell 上的单位记录, ...])。以存档数据为准。"""
        x, y = int(cell[0]), int(cell[1])
        st = getattr(self, 'mv_state', None) or {}
        b = (st.get('occ') or {}).get((x, y))
        if b is None and self.doc:
            try:
                b = next((bb for bb in self.doc.buildings()
                          if (bb['x'], bb['y']) == (x, y)), None)
            except Exception:
                b = None
        urs = []
        if self.doc:
            try:
                urs = [r for r in self.doc.unit_records()
                       if r.get('x') == x and r.get('y') == y]
            except Exception:
                urs = []
        return b, urs

    def _mv_dbl_limits(self):
        """手动双击判定阈值 `(最大间隔秒, 两次按下最大像素距)`：随系统双击时间略放宽。"""
        lim = getattr(self, '_mv_dbl_lim_cache', None)
        if lim is not None:
            return lim
        dt, px = 0.55, 16.0
        try:
            import ctypes
            ms = int(ctypes.windll.user32.GetDoubleClickTime())
            if ms > 0:
                dt = min(0.65, max(0.42, ms / 1000.0 + 0.05))
        except Exception:
            _swallow()
        self._mv_dbl_lim_cache = (dt, px)
        return dt, px

    def _mv_options_target_for(self, p, event):
        """给双击弹窗找对象 `(kind, obj)`（kind='building'|'unit' 或 None）。

        与左键拖拽共用 `_mv_pick_drag_target`：能抓起来拖的建筑/单位（含大建筑任意地基格、
        楼顶视觉容差格），双击就一定能弹出它的选项窗，不再各查各的坐标。
        """
        if p and p.get('kind') in ('building', 'unit') and p.get('obj'):
            return p['kind'], p['obj']
        cell = None
        try:
            cell = self._mv_event_cell(event)
        except Exception:
            cell = None
        if cell is None and p:
            cell = p.get('cell')
        if cell is not None and self.doc:
            try:
                tgt = self._mv_pick_drag_target(cell)
            except Exception:
                tgt = None
            if tgt and tgt[0] in ('building', 'unit'):
                return tgt[0], tgt[1]
        return None, None

    def _mv_open_target_options(self, kind, obj):
        """按目标打开「建筑/单位选项」小窗（已改为松手手动裁决后调用）。"""
        from ui.obj_options_dlg import open_obj_options
        if kind == 'building':
            open_obj_options(self, 'building', obj['base'])
            return True
        if kind == 'unit':
            open_obj_options(self, 'unit', obj['off'])
            return True
        return False

    def _mv_try_dblclick_on_release(self, p, event):
        """松手时手动裁决双击：命中返回 True（消费本次事件，绝不移动对象），否则 False。

        判定规则（同时满足才算双击，专门治「单击移动误弹」）：
          1. 两次点击是**同一个对象**（同建筑 base / 同单位 off）；
          2. 两次**按下位置**相距 ≤ 16px（允许手抖，但换个位置点就不算）；
          3. 本次是干净的单击（未超 6px 拖拽阈值），或松手点离按下点 ≤ 22px 的原地抖动；
          4. 距上一次点击间隔 ≤ 系统双击间隔（略放宽，封顶 650ms）。
        一旦发生了真实拖拽（位移大、松手落点远离按下点），清空点击历史，不触发也不接续双击。
        """
        now = time.monotonic()
        px, py = float(p.get('px') or 0), float(p.get('py') or 0)
        try:
            rx, ry = float(event.x), float(event.y)
        except Exception:
            rx, ry = px, py
        drift = ((rx - px) ** 2 + (ry - py) ** 2) ** 0.5
        is_drag = bool(p.get('dragging'))

        if is_drag and drift > 22.0:
            self._mv_last_click = None
            return False

        kind, obj = self._mv_options_target_for(p, event)
        oid = None
        if kind == 'building' and obj is not None:
            oid = obj.get('base')
        elif kind == 'unit' and obj is not None:
            oid = obj.get('off', obj.get('key'))
        if kind not in ('building', 'unit') or oid is None:
            self._mv_last_click = None
            return False

        max_dt, max_px = self._mv_dbl_limits()
        last = getattr(self, '_mv_last_click', None)
        hit = False
        if last is not None and last.get('kind') == kind and last.get('oid') == oid:
            dt = now - float(last.get('t') or 0)
            dist = ((px - float(last.get('px') or 0)) ** 2
                    + (py - float(last.get('py') or 0)) ** 2) ** 0.5
            if 0 <= dt <= max_dt and dist <= max_px:
                hit = True

        if hit:
            self._mv_last_click = None
            # 选中该对象当前所在格（只更新选中框，不走带「半格轮换」的 mv_click，
            # 否则正俯视模式下双击第二次按下会把 sel 换到隔壁半格而弹错/弹不出）
            try:
                st = self.mv_state
                ox = int(obj.get('x')) if obj.get('x') is not None else int(p['src'][0])
                oy = int(obj.get('y')) if obj.get('y') is not None else int(p['src'][1])
                st['sel'] = (ox, oy)
                st['last_disp'] = None
                self._mv_refresh_sel()
            except Exception:
                _swallow()
            try:
                self._mv_open_target_options(kind, obj)
            except Exception as e:
                _swallow()
                try:
                    self.status.set('打开选项窗口失败：%s' % e)
                except Exception:
                    _swallow()
            # 即使开窗口出错也返回 True：本次判为双击，绝不能顺手把对象挪了
            return True

        if is_drag:
            self._mv_last_click = None
            return False
        self._mv_last_click = {'t': now, 'px': px, 'py': py, 'kind': kind, 'oid': oid}
        return False

    def mv_open_options_at_click(self, event):
        """立即对 event 处的建筑/单位弹出「选项」窗（兼容旧调用与外部入口）。"""
        if (getattr(self, '_mv_brush_st', None) or {}).get('on'):
            self._mv_brush_place_at(event)
            return 'break'
        if not self.doc:
            return
        kind, obj = self._mv_options_target_for(None, event)
        if kind is not None and obj is not None:
            # 顺手更新选中格（不触发半格轮换跳转）
            try:
                st = self.mv_state
                if obj.get('x') is not None and obj.get('y') is not None:
                    st['sel'] = (int(obj['x']), int(obj['y']))
                    st['last_disp'] = None
                    self._mv_refresh_sel()
            except Exception:
                _swallow()
            return self._mv_open_target_options(kind, obj)
        try:
            cell = self._mv_event_cell(event)
            self.status.set('此处附近没有建筑或单位' + (
                '（格 %d,%d）' % (cell[0], cell[1]) if cell else ''))
        except Exception:
            _swallow()
        return None

    def mv_backup(self):
        """一键备份当前存档（只复制、不删改；用户钦定：尺寸一致即认定同图 ⇒ 动手前先备份）"""
        if not self.doc:
            messagebox.showwarning('提示', '请先打开一个存档')
            return
        import shutil
        ts = time.strftime('%Y%m%d-%H%M%S')
        base = self.doc.path
        dst = '%s.bak-%s' % (base, ts)
        n = 0
        while os.path.exists(dst):
            n += 1
            dst = '%s.bak-%s(%d)' % (base, ts, n)
        try:
            shutil.copy2(base, dst)
        except Exception as e:
            messagebox.showerror('备份失败', str(e))
            return
        # ★2026-10-28：改用 `modified()`（比 `dirty()` 可靠 —— 后者漏报直接改明文的操作）
        dirty = self._is_modified()
        msg = '已备份到：\n%s\n\n大小 %.1f KB' % (dst, os.path.getsize(dst) / 1024.0)
        if dirty:
            msg += ('\n\n注意：备份的是**磁盘上的原文件**；当前编辑器里还有未保存的改动，'
                    '若要连改动一起留档，请再「另存为新文件」。')
        self.status.set('已备份存档 → %s' % os.path.basename(dst))
        messagebox.showinfo('备份完成', msg)

    # ---------------- 赠送建筑（2026-10-15 配方，游戏内验收通过） ----------------
    # ------------------------------------------------------------------ #
    # 用地图编辑器（FinalAlert2 / HDM Edition）打开当前地图
    #   —— 本工具的地图页是"示意图"（按 minimap.ini 给格子上色）；
    #      想看真实地形画面，直接把挂好的 .map 交给地编显示最直观。
    # ------------------------------------------------------------------ #
    _FA2_DIRS = [
        r'C:\Users\zhao5\Desktop\WorkBuddy\红警MOD制作素材工具与教程\HJDB',
        r'C:\Users\zhao5\Desktop\红色警戒\FinalAlert2SP 1.6.1.0 LBW 20230525',
        r'C:\Users\zhao5\Desktop\红色警戒\3232\FinalAlert2SP 1.6.1.0 LBW 20230525',
        r'C:\Users\zhao5\Desktop\红色警戒\3232\FinalAlert2SP 1.4.0.1',
        r'E:\Mental Omega\Map Editor',
    ]
    _FA2_EXES = ('FA2SPLaunch.exe', 'FinalAlert2SP.exe', 'FinalAlert2MO.exe')

    @staticmethod
    def _app_dir():
        if getattr(sys, 'frozen', False):
            return os.path.dirname(os.path.abspath(sys.executable))
        return _HERE

    @classmethod
    def _cfg_path(cls):
        """配置文件放 `%APPDATA%\\RA2SED\\editor_config.json`。

        ★2026-10-28（审查 P4-21）：原来写在**程序目录**，装在 `Program Files` 下会因
          无写权限而静默失败（`except: pass`）—— 玩家的"记住游戏目录"就永远不生效。
          老版本留在程序目录的同名文件会在第一次读不到时自动迁移过来。
        """
        base = os.environ.get('APPDATA') or os.path.expanduser('~')
        d = os.path.join(base, 'RA2SED')
        try:
            os.makedirs(d, exist_ok=True)
        except Exception:
            return os.path.join(cls._app_dir(), 'editor_config.json')
        p = os.path.join(d, 'editor_config.json')
        if not os.path.exists(p):
            # 迁移老位置（程序目录）里的配置，别让老用户丢设置
            old = os.path.join(cls._app_dir(), 'editor_config.json')
            if os.path.exists(old):
                try:
                    with open(old, encoding='utf-8') as f:
                        data = json.load(f)
                    with open(p, 'w', encoding='utf-8') as f:
                        json.dump(data, f, ensure_ascii=False, indent=2)
                except Exception:
                    _swallow()
        return p

    def _cfg_get(self, key, default=None):
        try:
            with open(self._cfg_path(), encoding='utf-8') as f:
                return json.load(f).get(key, default)
        except Exception:
            return default

    def _cfg_set(self, key, val):
        p = self._cfg_path()
        try:
            d = {}
            if os.path.exists(p):
                with open(p, encoding='utf-8') as f:
                    d = json.load(f)
            d[key] = val
            with open(p, 'w', encoding='utf-8') as f:
                json.dump(d, f, ensure_ascii=False, indent=2)
        except Exception:
            _swallow()

    def _sync_game_dir(self, persist=False):
        """把界面上的「游戏目录」交给 core —— rules/art 的定位全看这个。

        ★2026-10-28（审查 P0-4）：core 以前只认写死的开发者路径，玩家装在别处时
          可建造判定 / Foundation / Power 会**静默失效**。现在由界面统一告知。
        `persist=True` 时顺便写进配置（下次启动自动带出来）。
        """
        d = (self.game_dir.get() or '').strip()
        try:
            SaveDoc.set_game_dir(d)
        except Exception:
            _swallow()
        if persist and d:
            self._cfg_set('game_dir', d)

    def _fa2_launcher(self, ask=True):
        r"""返回 (kind, 工作目录)。优先级：**FA2SPLaunch.exe**（新版 Unicode 启动器）
        > Syringe+FinalAlert2YR.dat（老 bat 那套）> 其它 FA2 exe。

        ⚠ 实测（2026-10-16 18:17）：**直接用 Syringe.exe 会被拒**——Syringe 的 syringe.log 记着
        `WinMain: arguments = "…Syringe.exe FinalAlert2YR.dat E:\YURI\all01umd.map"` 之后
        报 `No or invalid command line arguments given`（它判定目标无效）。而且 HJDB 里
        `RunFA2sp.bat` 是 2024 年的、`FA2SPLaunch.exe` 是 2026 年的 ⇒ 新入口才是它。
        """
        seen, cands = set(), []
        d0 = self._cfg_get('fa2_dir')
        for c in ([d0] if d0 else []) + self._FA2_DIRS:
            if c and c.lower() not in seen:
                seen.add(c.lower())
                cands.append(c)
        for c in cands:
            if not os.path.isdir(c):
                continue
            for nm in ('FA2SPLaunch.exe',):
                if os.path.exists(os.path.join(c, nm)):
                    return os.path.join(c, nm), c
            if (os.path.exists(os.path.join(c, 'Syringe.exe'))
                    and os.path.exists(os.path.join(c, 'FinalAlert2YR.dat'))):
                return 'syringe', c
            for nm in self._FA2_EXES:
                if os.path.exists(os.path.join(c, nm)):
                    return os.path.join(c, nm), c
        if not ask:
            return None, None
        c = filedialog.askdirectory(
            title='没找到地编，请选择 FinalAlert2（地编）所在目录')
        if not c:
            return None, None
        self._cfg_set('fa2_dir', c)
        return self._fa2_launcher(ask=False)

    @staticmethod
    def _fa2_touch_recent(d, mp):
        """把地图写进地编的「最近文件」列表（FinalAlert.ini 是 **GBK** 编码）。

        兜底用：万一地编不吃命令行参数，打开后也能在最近文件里一眼点到这张图。
        会先备份成 `FinalAlert.ini.bak-编辑器`。返回 True/False。
        """
        ini = os.path.join(d, 'FinalAlert.ini')
        if not os.path.exists(ini):
            return False
        try:
            raw = open(ini, 'rb').read()
            txt = raw.decode('gbk', 'replace')
            m = re.search(r'(?m)^\[Files\][ \t]*\r?\n((?:[ \t]*\d+=.*\r?\n?)*)', txt)
            if not m:
                return False
            items = []
            for line in m.group(1).splitlines():
                line = line.strip()
                if '=' in line:
                    items.append(line.split('=', 1)[1])
            items = [p for p in items
                     if os.path.normcase(p) != os.path.normcase(mp)]
            items.insert(0, mp)
            items = items[:10]
            new = '[Files]\n' + ''.join('%d=%s\n' % (i, p)
                                        for i, p in enumerate(items))
            bak = ini + '.bak-编辑器'
            if not os.path.exists(bak):
                open(bak, 'wb').write(raw)
            open(ini, 'wb').write((txt[:m.start()] + new + txt[m.end():]).encode('gbk', 'replace'))
            return True
        except Exception:
            return False

    def fa2_open(self):
        """把当前存档挂的地图交给地编打开（真实地形画面，比示意图直观）。"""
        if not self.doc:
            messagebox.showwarning('提示', '请先打开一个存档')
            return
        # 优先用地图页**当前已加载**的那张图；否则退回存档**已挂载**的地图
        mp = None
        try:
            mp = (getattr(self, 'mv_state', None) or {}).get('path')
        except Exception:
            mp = None
        if not mp:
            try:
                mp = self.doc.map_path          # ★这是 property，不是方法
            except Exception:
                mp = None
        if not mp or not os.path.exists(mp):
            messagebox.showwarning(
                '提示', '还没有可用的地图文件。\n\n'
                        '请先在地图页点「自动匹配」或「选择地图…」把地图载入，再点「用地编打开」。')
            return
        kind, wd = self._fa2_launcher()
        if not kind:
            return
        # 兜底：先把它塞进地编的「最近文件」列表（万一不吃命令行参数）
        recent_ok = self._fa2_touch_recent(wd, mp)
        try:
            if kind == 'syringe':
                cmd = [os.path.join(wd, 'Syringe.exe'), 'FinalAlert2YR.dat', mp]
            else:
                cmd = [kind, mp]
            subprocess.Popen(cmd, cwd=wd)
            extra = '；已加入地编「最近文件」' if recent_ok else ''
            self.status.set('已交给地编打开：%s（%s）%s' % (os.path.basename(mp), wd, extra))
        except Exception as e:
            messagebox.showerror('失败', '启动地图编辑器失败：%s' % e)
