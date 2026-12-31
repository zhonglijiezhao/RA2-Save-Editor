# -*- coding: utf-8 -*-
"""触发编辑器对话框（原在主程序里的 `TriggerEditor`）。

★2026-10-28（审查 P2-8）：从主程序拆出来 —— 触发页要用它，
  留在主文件里就成了"页面 ↔ 主程序"的循环导入。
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

from editor_core import ACTION_TYPES, action_keys, event_keys
from editor_core import ACTION_TRIG_TYPES
from editor_core import ACTION_TAG_TYPES
from editor_core import ACTION_RECT_TYPES, ACTION_TEXT_TYPES, ACTION_TEAM_VALUE_TYPES
from editor_core import ACTION_VALUE2_TYPES, ACTION_TECH_NAME_TYPES
from editor_core import ENGINE_PTYPE_TEXT
from editor_core import EVENT_TYPES
from editor_core import action_name
from editor_core import action_note
from editor_core import action_ptype
from editor_core import event_name
from editor_core import event_note
from editor_core import event_ptype
from ui.msg import messagebox
from tkinter import ttk
from ui.const import REPEAT_LABEL
import tkinter as tk
import ui_theme



class TriggerEditor(tk.Toplevel):
    """仿 FA2「触发编辑器」——一个窗口里把一条触发改完（2026-10-20）。

    与截图一致的分区：触发设置 / 事件设置 / 行为设置。
    写入全部走 core 里已定案（或本轮新增并自检过）的接口：
      set_trigger_name / set_trigger_owner / set_trigger_repeat_type /
      set_trigger_flags / set_event / add_action / remove_action /
      create_trigger / copy_trigger / remove_trigger
    ⚠ 所有改动只在内存里，回主窗口「保存」才写盘。
    """

    def __init__(self, app, sid=None, new=False):
        tk.Toplevel.__init__(self, app)
        self.app = app
        self.doc = app.doc
        self.title('触发编辑器（仿地编）')
        self.transient(app)
        # ★2026-10-27：以前写死 880x740，实测内容要 989x813 ⇒ 底部「保存/关闭」整排被裁掉
        #   （玩家截图里根本看不到保存按钮）。改到 `_build()` 之后按内容自适应。
        self.minsize(780, 560)
        self._sids = []
        self._cur = None
        self._new_mode = bool(new)      # 新建模式：下拉先摆成"空白新触发"的默认值
        self._pending_name = None       # 新建模式下"还没写进存档"的名字
        self._build()
        if new and sid is None:      # 新建模式：拿一条"有实例"的触发当展示基准
            for _r in self.doc.records:
                if _r.kind != '触发':
                    continue
                try:
                    if self.doc.trigger_detail(_r.sid)['editable']:
                        sid = _r.sid
                        break
                except Exception:
                    _swallow()
        self.reload(sid)
        self.bind('<Escape>', lambda e: self.destroy())
        if new:
            # ★2026-10-20 玩家反馈：点开就建、关掉也不回滚 ⇒ 改成**惰性创建**：
            #   打开只是进入"新建模式"（摆好默认值），**一个字节都不写**；
            #   真要建，点窗口里的「新建」。
            self._enter_new_mode()
        # ★★2026-10-27：内容宽度要等**列表灌满小队名**之后才定（实测 880→995）
        #   ⇒ 尺寸放到 idle 里再量一次，否则底部「保存/关闭」那排会被裁掉。
        self.after_idle(self._fit_window)

    def _work_area(self):
        """屏幕工作区（不含任务栏）`(left, top, width, height)`，取不到退回屏幕尺寸。"""
        try:
            import ctypes

            class _RECT(ctypes.Structure):
                _fields_ = [('left', ctypes.c_long), ('top', ctypes.c_long),
                            ('right', ctypes.c_long), ('bottom', ctypes.c_long)]
            r = _RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0) and r.right > r.left:
                return r.left, r.top, r.right - r.left, r.bottom - r.top
        except Exception:
            _swallow()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        return 0, 0, sw, max(400, sh - 64)

    def _fit_window(self):
        """按内容调整窗口尺寸，同时保证窗口不超出屏幕工作区。

        ★2026-12-31 玩家截图：「新建触发」窗口底边超出屏幕下沿，最后一排
        「✔ 保存该触发 / 💾 保存到文件 / 关闭」完全看不到。以前只按 reqheight 撑大，
        也不管窗口左上角 y 坐标；现在宽高都钳在工作区内，并把窗口位置收回工作区。
        配合底部按钮栏先 `pack(side='bottom')`，按钮永远钉在窗口内可见。
        """
        try:
            self.update_idletasks()
            wx, wy, ww, wh = self._work_area()
            # geometry 的宽高是**客户区**尺寸，外框还要加上标题栏/边框（实测 deco）
            deco_h = max(30, self.winfo_rooty() - self.winfo_y())
            deco_w = max(16, self.winfo_rootx() - self.winfo_x()) + 8
            reqw = max(880, self.winfo_reqwidth())
            reqh = max(740, self.winfo_reqheight())
            w = min(reqw, max(600, ww - deco_w - 16))
            h = min(reqh, max(520, wh - deco_h - 12))
            x, y = self.winfo_x(), self.winfo_y()
            # 还没正经摆过位置（或位置在工作区外）⇒ 居中偏上放
            if x <= wx and y <= wy or x >= wx + ww or y >= wy + wh:
                x = wx + max(0, (ww - w - deco_w) // 2)
                y = wy + max(0, (wh - h - deco_h) // 4)
            else:
                x = max(wx, min(x, wx + ww - w - deco_w))
                y = max(wy, min(y, wy + wh - h - deco_h))
            self.geometry('%dx%d+%d+%d' % (w, h, x, y))
        except Exception:
            _swallow()

    # ---------------- 构建 ----------------
    def _build(self):
        pad = dict(padx=6, pady=3)
        # ===== 底部按钮栏（★最先 pack 且 side='bottom'，先切走底部空间）=====
        # 原因：Tk pack 按顺序分配 cavity，最后 pack 的控件在窗口偏矮时会被挤到窗口外。
        #   先 pack bar，再把剩下的空间交给上面各分区，中间行为列表自动伸缩。
        bar = ttk.Frame(self)
        self.bar_bottom = bar
        bar.pack(side='bottom', fill='x', padx=8, pady=(0, 8))
        # ★2026-10-20 玩家反馈"没有保存按钮"：底部提示文字太长，把右边的按钮挤没了。
        #   现在**按钮先占位**（右边固定框），文字再填剩下的宽度并自动换行。
        btnbox = ttk.Frame(bar)
        btnbox.pack(side='right')
        ttk.Button(btnbox, text='关闭', width=8, command=self.destroy).pack(side='right')
        # ★2026-10-27 玩家要求「编辑完可以点保存」：直接从这儿把整个存档写盘
        #   （走主窗口同一条路：自动备份到 _备份存档、文件名过长会先提醒）
        ttk.Button(btnbox, text='💾 保存到文件', width=14,
                   command=self.save_to_file).pack(side='right', padx=(0, 2))
        ttk.Button(btnbox, text='✔ 保存该触发', width=14,
                   command=self.save_doc).pack(side='right', padx=(0, 8))
        ttk.Label(bar, text='改动先落在存档内存里（新建模式=真正创建这条触发）；'
                            '要写到文件请回主窗口「保存」。删除无法撤销，建议先备份。',
                  foreground=ui_theme.T['warn'], wraplength=520, justify='left'
                  ).pack(side='left', fill='x', expand=True)
        # ===== 触发设置 =====
        top = ttk.Labelframe(self, text='触发设置', padding=8)
        top.pack(fill='x', padx=8, pady=(8, 4))
        r0 = ttk.Frame(top)
        r0.pack(fill='x')
        ttk.Label(r0, text='当前触发').pack(side='left')
        self.cb_t = ttk.Combobox(r0, width=44, state='readonly')
        self.cb_t.pack(side='left', padx=6)
        self.cb_t.bind('<<ComboboxSelected>>', lambda e: self._on_pick_trigger())
        ttk.Button(r0, text='新建', width=5, command=self.new_trigger).pack(side='left', padx=2)
        ttk.Button(r0, text='复制', width=5, command=self.copy_trigger).pack(side='left', padx=2)
        ttk.Button(r0, text='删除', width=5, command=self.del_trigger).pack(side='left', padx=2)
        self.btn_reload = ttk.Button(r0, text='↻', width=3, command=lambda: self.reload())
        self.btn_reload.pack(side='left', padx=2)

        r1 = ttk.Frame(top)
        r1.pack(fill='x', pady=(6, 0))
        ttk.Label(r1, text='名称').pack(side='left')
        self.var_name = tk.StringVar()
        e = ttk.Entry(r1, textvariable=self.var_name, width=26)
        self.ent_name = e          # ★§257：新建后自动聚焦到这里（点完就能直接打字改名）
        e.pack(side='left', padx=6)
        e.bind('<Return>', lambda ev: self.apply_name())
        # ★§256（玩家 2026-10-25）：「新触发的名字能不能填入即生效和地编中一样，
        #   不用再点一次改名」⇒ 新建模式下边打边记（`_pending_name`），创建时直接用它。
        self.var_name.trace_add('write', lambda *_a: self._on_name_change())
        ttk.Button(r1, text='改名', command=self.apply_name).pack(side='left')
        ttk.Label(r1, text='  ID：').pack(side='left')
        self.lbl_sid = ttk.Label(r1, text='—', foreground=ui_theme.T['muted'])
        self.lbl_sid.pack(side='left')

        r2 = ttk.Frame(top)
        r2.pack(fill='x', pady=(4, 0))
        ttk.Label(r2, text='国家').pack(side='left')
        self.cb_owner = ttk.Combobox(r2, width=20, state='readonly')
        self.cb_owner.pack(side='left', padx=6)
        ttk.Label(r2, text='重复类型').pack(side='left', padx=(10, 0))
        self.cb_rep = ttk.Combobox(r2, width=18, state='readonly',
                                   values=['0 一次性·任一挂载', '1 一次性·挂载清空',
                                           '2 可重复'])
        self.cb_rep.pack(side='left', padx=6)
        # ★§157：含局部变量事件（36/37）的触发，持久性必须 0（1=永不触发 / 2=反复执行）
        self.lbl_rep_hint = ttk.Label(r2, text='', foreground=ui_theme.T['danger'])
        self.lbl_rep_hint.pack(side='left', padx=(2, 0))
        ttk.Button(r2, text='应用', width=5, command=self.apply_owner_rep).pack(side='left')

        # ★§SOV06（2026-11-04 玩家：「下级触发的显示和写入」）：
        #   存档记录帧 `+132` = **下级（关联）触发**的实例键（0 = 链尾），所以在存档里
        #   就能读、也能写 —— 以前这里只挂着"（存档里未定位·待样本）"一行灰字。
        #   语义（334 条实档逐条核对）：一个标签 = 一条链；链头挂标签、其余从触发
        #   没有自己的标签，靠这条链串起来。
        r2b = ttk.Frame(top)
        r2b.pack(fill='x', pady=(4, 0))
        ttk.Label(r2b, text='下级触发').pack(side='left')
        self.cb_link = ttk.Combobox(r2b, width=38, state='readonly')
        self.cb_link.pack(side='left', padx=6)
        self.btn_link = ttk.Button(r2b, text='应用', width=5, command=self.apply_link)
        self.btn_link.pack(side='left')
        self.btn_link_jump = ttk.Button(r2b, text='跳到下级 →', width=11,
                                        command=self.jump_link)
        self.btn_link_jump.pack(side='left', padx=(2, 0))
        # ★§SOV10（2026-11-04 玩家："能扫到那18个单元标记吗"）：CellTag 的挂接数只是个数，
        #   具体挂在哪几格 = 宿主记录里存着 CellTag 键，能一个个扫出来。
        self.btn_markers = ttk.Button(r2b, text='📍 单元标记…', width=13,
                                      command=self.show_markers)
        self.btn_markers.pack(side='left', padx=(2, 0))
        # 链关系单独一行（链可能几十条，塞在同一行会把窗口撑到两千像素）
        self.lbl_link = ttk.Label(top, text='', foreground=ui_theme.T['muted'],
                                  wraplength=640, justify='left')
        self.lbl_link.pack(anchor='w', pady=(2, 0))

        r3 = ttk.Frame(top)
        r3.pack(fill='x', pady=(4, 0))
        self.var_dis = tk.BooleanVar()
        self.var_easy = tk.BooleanVar()
        self.var_norm = tk.BooleanVar()
        self.var_hard = tk.BooleanVar()
        ttk.Checkbutton(r3, text='禁用', variable=self.var_dis,
                        command=self.apply_flags).pack(side='left')
        ttk.Checkbutton(r3, text='简单', variable=self.var_easy,
                        command=self.apply_flags).pack(side='left', padx=(12, 0))
        ttk.Checkbutton(r3, text='普通', variable=self.var_norm,
                        command=self.apply_flags).pack(side='left', padx=(8, 0))
        ttk.Checkbutton(r3, text='困难', variable=self.var_hard,
                        command=self.apply_flags).pack(side='left', padx=(8, 0))
        self.lbl_state = ttk.Label(r3, text='', foreground=ui_theme.T['muted'])
        self.lbl_state.pack(side='left', padx=12)
        # ★2026-10-22 §168：引擎只认 CellTag 的剩余挂载数（0x6E53A0 / 0x485250 / 0x485130），
        #   所以"计数漏账"能救回来的唯一办法就是把它改回实际存活数 —— 这里给一个一键入口。
        self.btn_fixcnt = ttk.Button(r3, text='修计数', width=7,
                                     command=self.fix_attach_count)
        self.btn_fixcnt.pack(side='right', padx=(4, 0))
        self.btn_clrflag = ttk.Button(r3, text='清标志', width=7,
                                      command=self.clear_celltag_flags)
        self.btn_clrflag.pack(side='right', padx=(4, 0))
        # ★2026-12-25 源码核对：TriggerClass::IsTripped（node+84，每事件 1 bit）
        self.btn_clrtrip = ttk.Button(r3, text='清触发位', width=9,
                                      command=self.clear_tripped)
        self.btn_clrtrip.pack(side='right', padx=(4, 0))

        # ===== 事件设置（§174：可多条，与地编一致） =====
        ev = ttk.Labelframe(self, text='事件设置（可多条 · 同一触发内的多个事件恒为 AND）',
                            padding=8)
        ev.pack(fill='x', padx=8, pady=4)
        r4 = ttk.Frame(ev)
        r4.pack(fill='x')
        ttk.Label(r4, text='事件类型').pack(side='left')
        self.cb_ev = ttk.Combobox(r4, width=30, state='readonly')
        self.cb_ev.pack(side='left', padx=6)
        self.cb_ev.bind('<<ComboboxSelected>>', lambda e: self._ev_type_changed())
        ttk.Label(r4, text='参数').pack(side='left', padx=(8, 0))
        self.var_evarg = tk.StringVar()
        # ★2026-10-20：「所属方型」参数改成下拉（0 = 玩家自己，其余按存档阵营顺序）
        self.cb_evarg = ttk.Combobox(r4, textvariable=self.var_evarg, width=18)
        self.cb_evarg.pack(side='left', padx=6)
        ttk.Button(r4, text='改选中', width=6, command=self.apply_event).pack(side='left')
        ttk.Button(r4, text='＋添加', width=7,
                   command=self.add_event_gui).pack(side='left', padx=2)
        ttk.Button(r4, text='删除', width=5,
                   command=self.del_event_gui).pack(side='left', padx=2)
        self.lbl_evcnt = ttk.Label(r4, text='', foreground=ui_theme.T['muted'])
        self.lbl_evcnt.pack(side='left', padx=8)

        evbody = ttk.Frame(ev)
        evbody.pack(fill='x', pady=(6, 0))
        ecols = ('idx', 'type', 'name', 'arg', 'argtext')
        self.tv_ev = ttk.Treeview(evbody, columns=ecols, show='headings', height=3)
        sb_ev = ttk.Scrollbar(evbody, orient='vertical', command=self.tv_ev.yview)
        self.tv_ev.configure(yscrollcommand=sb_ev.set)
        sb_ev.pack(side='right', fill='y')
        for c, t, w, a in (('idx', '#', 30, 'center'), ('type', '类型', 44, 'center'),
                           ('name', '事件', 230, 'w'), ('arg', '参数', 66, 'e'),
                           ('argtext', '参数含义', 170, 'w')):
            self.tv_ev.heading(c, text=t)
            self.tv_ev.column(c, width=w, anchor=a)
        self.tv_ev.pack(side='left', fill='both', expand=True)
        self.tv_ev.bind('<<TreeviewSelect>>', lambda e: self._ev_pick())
        self.lbl_evhint = ttk.Label(ev, text='', foreground=ui_theme.T['ink_2'], wraplength=820,
                                    justify='left')
        self.lbl_evhint.pack(anchor='w', pady=(4, 0))

        # ===== 行为设置 =====
        ac = ttk.Labelframe(self, text='行为设置（可多条，按顺序执行）', padding=8)
        ac.pack(fill='both', expand=True, padx=8, pady=(4, 8))
        r5 = ttk.Frame(ac)
        r5.pack(fill='x')
        ttk.Label(r5, text='行为类型').pack(side='left')
        self.cb_ac = ttk.Combobox(r5, width=34, state='readonly')
        self.cb_ac.pack(side='left', padx=6)
        self.cb_ac.bind('<<ComboboxSelected>>', lambda e: self._ac_type_changed())
        self.lbl_acarg = ttk.Label(r5, text='参数')
        self.lbl_acarg.pack(side='left', padx=(8, 0))
        self.var_acarg = tk.StringVar()
        self.cb_acarg = ttk.Combobox(r5, textvariable=self.var_acarg, width=20)
        self.cb_acarg.pack(side='left', padx=6)
        ttk.Button(r5, text='改选中', width=6, command=self.apply_action).pack(side='left')
        ttk.Button(r5, text='添加', width=5, command=self.add_action).pack(side='left', padx=2)
        ttk.Button(r5, text='复制', width=5, command=self.dup_action).pack(side='left', padx=2)
        ttk.Button(r5, text='删除', width=5, command=self.del_action).pack(side='left', padx=2)

        # ★§255：行为 80/107（援军 / 超时空援军）专用行 —— 小队在「参数」下拉里选，
        #   这里填**路径点号**（地编里 80 也是"小队类型 + 路径点"两个字段）。
        self.var_wp = tk.StringVar()
        self.row_wp = ttk.Frame(ac)
        ttk.Label(self.row_wp, text='路径点').pack(side='left')
        # ★2026-12-31：路径点改成可下拉也可手输的 Combobox（列出本档路径点号+坐标，
        #   选完 `_parse_arg` 取前导数字写档），与地编「路径点」下拉一致。
        self.cb_wp = ttk.Combobox(self.row_wp, textvariable=self.var_wp, width=18)
        self.cb_wp.pack(side='left', padx=6)
        self.lbl_wp_hint = ttk.Label(
            self.row_wp, text='（上面的「参数」= 小队，这里 = 刷出来的位置；留空 = 0）',
            foreground=ui_theme.T['muted'])
        self.lbl_wp_hint.pack(side='left')

        # ★2026-11-17：行为 106「设置科技等级」专用行 ——
        #   科技类型是**字符串**（对象 +104，8 字节 ASCII），等级才是「参数」框那个数（+164）。
        #   以前 106 只有一个参数框、又没有这一支 ⇒ 参数框空、什么都填不进去（玩家反馈）。
        self.var_ac_tech = tk.StringVar()
        self.row_tech = ttk.Frame(ac)
        self.lbl_tech = ttk.Label(self.row_tech, text='科技类型')
        self.lbl_tech.pack(side='left')
        self.cb_ac_tech = ttk.Combobox(self.row_tech, textvariable=self.var_ac_tech, width=16)
        self.cb_ac_tech.pack(side='left', padx=6)
        self.lbl_tech_hint = ttk.Label(
            self.row_tech,
            text='（上面「参数」= 等级：0–10 可建造；-1 或大于 10 = 不可建造。'
                 '这里 = 科技类型名，如 AEGIS / GAPILE）',
            foreground=ui_theme.T['muted'])
        self.lbl_tech_hint.pack(side='left')

        # ★★ 2026-12-30（玩家：行为 40 参数不对、而且不能调整）：
        #   源码 `TActionClass::TriggerRect` 是 4 个 int32（X, Y, Width, Height），
        #   地编里就是「拆分」后那 4 格（左 / 上 / 宽 / 高）。这里照地编给 4 个输入框。
        self.var_ac_rx = tk.StringVar()
        self.var_ac_ry = tk.StringVar()
        self.var_ac_rw = tk.StringVar()
        self.var_ac_rh = tk.StringVar()
        self.row_rect = ttk.Frame(ac)
        ttk.Label(self.row_rect, text='视野矩形').pack(side='left')
        for _lb, _v in (('左', self.var_ac_rx), ('上', self.var_ac_ry),
                        ('宽', self.var_ac_rw), ('高', self.var_ac_rh)):
            ttk.Label(self.row_rect, text=_lb).pack(side='left', padx=(6, 0))
            ttk.Entry(self.row_rect, textvariable=_v, width=6).pack(side='left', padx=(2, 0))
        ttk.Label(self.row_rect,
                  text='（= 源码 TriggerRect 的 X / Y / Width / Height，存于行为对象 +72..+87）',
                  foreground=ui_theme.T['muted']).pack(side='left', padx=(8, 0))

        # ★★ 2026-12-30：附加数值行 ——
        #   · 104 闪烁作战小队：帧数（+164）    · 105 对话气泡：气泡帧号 1/2/3（+164）
        #   · 129 设置超武充能百分比 / 132 设置超武冷却总时间：Value2（+92）
        self.var_ac_extra = tk.StringVar()
        self.row_extra = ttk.Frame(ac)
        self.lbl_extra = ttk.Label(self.row_extra, text='附加数值')
        self.lbl_extra.pack(side='left')
        ttk.Entry(self.row_extra, textvariable=self.var_ac_extra, width=10).pack(side='left', padx=6)
        self.lbl_extra_hint = ttk.Label(self.row_extra, text='',
                                        foreground=ui_theme.T['muted'])
        self.lbl_extra_hint.pack(side='left')

        body = ttk.Frame(ac)
        body.pack(fill='both', expand=True, pady=(6, 0))
        self.frm_ac_body = body
        cols = ('idx', 'type', 'name', 'arg', 'argtext')
        self.tv_ac = ttk.Treeview(body, columns=cols, show='headings', height=8)
        sb_ac = ttk.Scrollbar(body, orient='vertical', command=self.tv_ac.yview)
        self.tv_ac.configure(yscrollcommand=sb_ac.set)
        sb_ac.pack(side='right', fill='y')
        for c, t, w, a in (('idx', '#', 34, 'center'), ('type', '类型', 46, 'center'),
                           ('name', '行为类型', 240, 'w'), ('arg', '参数', 70, 'e'),
                           ('argtext', '参数含义', 150, 'w')):
            self.tv_ac.heading(c, text=t)
            self.tv_ac.column(c, width=w, anchor=a)
        self.tv_ac.pack(side='left', fill='both', expand=True)
        self.tv_ac.bind('<<TreeviewSelect>>', lambda e: self._ac_pick())
        self.lbl_achint = ttk.Label(ac, text='', foreground=ui_theme.T['ink_2'], wraplength=820,
                                    justify='left')
        self.lbl_achint.pack(anchor='w', pady=(4, 0))

    # ---------------- 新建模式（惰性：不点「新建」就不写存档） ----------------
    def _enter_new_mode(self):
        """进入"新建模式"= 一张**空白表单**（页面上的东西一个字节都不写）。

        ★2026-10-20 玩家要求（第三轮）：
          · 当前触发下拉显示「（新建·尚未保存）」，不再挂着某条真实触发；
          · 行为列表**清空**（以前会把基准触发的行为照抄在下面，看着像"已经加好了"）；
          · 事件/行为都先记在内存的"待建清单"里，点「✔ 保存该触发」才真正 create。
        """
        self._new_mode = True
        n = 1
        names = set()
        for r in self.doc.records:
            if r.kind == '触发':
                names.add(r.name)
        while ('新触发%d' % n) in names:
            n += 1
        self._pending_name = '新触发%d' % n
        self._pending_events = [(8, 0)]   # 事件清单（§174：可多条，默认 8 任何事件/参数 0）
        self._pending_actions = []        # 行为：空白起步，点「添加」才会有一条
        self._cur = None
        self._det = {'actions': [], 'event': None}
        self._load_new_form()

    def _load_new_form(self):
        """把"待建清单"画到界面上（新建模式专用，不读任何真实触发）。"""
        self.cb_t.set('（新建·尚未保存）')
        self.lbl_sid.config(text='（新建·尚未写入存档）', foreground=ui_theme.T['warn'])
        self.var_name.set(getattr(self, '_pending_name', '新触发'))
        # 国家默认游戏里当前玩家阵营
        try:
            _rows = self.doc.houses() or []
            hs = [h.get('cn') or h.get('short') for h in _rows]
            self.cb_owner['values'] = hs
            # ★2026-12-26：player_house() 给的是英文短名（Americans），列表项是中文（美国）
            #   ⇒ 要按 short 找回对应那一项，否则玩家是苏俄时会默认落成「美国」（列表第 0 个）。
            _by = {h.get('short'): (h.get('cn') or h.get('short')) for h in _rows}
            me = self.doc.player_house()
            me_lbl = _by.get(me) or me
            self.cb_owner.set(me_lbl if me_lbl in hs else (hs[0] if hs else ''))
        except Exception:
            _swallow()
        self.cb_rep.current(0)
        self.lbl_rep_hint.config(text='')
        self.var_dis.set(False)
        self.var_easy.set(True)
        self.var_norm.set(True)
        self.var_hard.set(True)
        # 事件
        keys = event_keys()          # 跳过地编标「(无效)」的（2026-11-05 玩家要求）
        self._ev_keys = keys
        self.cb_ev['values'] = ['%d  %s' % (k, EVENT_TYPES[k][0]) for k in keys]
        pend = getattr(self, '_pending_events', [(8, 0)])
        et, ea = pend[0] if pend else (8, 0)
        if et in keys:
            self.cb_ev.current(keys.index(et))
        self.var_evarg.set(str(ea))
        # 行为
        akeys = action_keys()        # 跳过地编标「(无效)」的（2026-11-05 玩家要求）
        self._ac_keys = akeys
        self.cb_ac['values'] = ['%d  %s' % (k, ACTION_TYPES[k][0]) for k in akeys]
        self.cb_ac.set('')
        self.var_acarg.set('')
        self._fill_events()
        self._fill_actions()
        self._ev_hint()
        self._ac_hint()
        self.lbl_state.config(foreground=ui_theme.T['warn'],
                              text='新建模式（未写入存档）：填名称 / 选事件 / 加行为 → 点「✔ 保存该触发」；'
                                   '直接关闭 = 什么都不发生')
        # ★§SOV06：新触发建出来会带一个自己的新标签 ⇒ 它是新链的链头，下级 = 0
        try:
            self._link_choices_cache = [('（无 · 链尾）', None)]
            self.cb_link['values'] = ['（新建 · 建完再设）']
            self.cb_link.set('（新建 · 建完再设）')
            self.lbl_link.config(text='新触发 = 新链的链头（自带标签），建完再选下级')
        except Exception:
            _swallow()
        self.app.status.set('新建触发：现在还没写进存档，点「✔ 保存该触发」才创建')

    def _blocked_in_new(self):
        """新建模式还没落盘时，禁止改"当前触发"的其它字段（免得改到基准那条）。"""
        if getattr(self, '_new_mode', False):
            messagebox.showinfo(
                '新建模式', '这条触发**还没建出来**（存档里没有它）。\n\n'
                '把名称/事件类型/行为类型选好后，点左上角「新建」创建；\n'
                '建好之后再改禁用、难度、国家、行为等其它字段。', parent=self)
            return True
        return False

    def _on_pick_trigger(self):
        """下拉里选东西：选到真实触发就退出"新建模式"（新建表单会被丢掉）。"""
        txt = self.cb_t.get()
        if getattr(self, '_new_mode', False) and not txt.startswith('（新建'):
            self._new_mode = False
            self._pending_actions = []
            self.app.status.set('已退出新建模式（未创建任何触发）')
        if txt.startswith('（新建'):
            self._load_new_form()
            return
        # ★★§SOV02：这里原来只调 `self.reload()`，而 `reload()` 在 `sid=None` 时用的是
        #   `keep or self._cur`（= 上一条触发）⇒ **下拉里选什么都不换人**，界面会瞬间
        #   弹回原来那条。必须把下拉当前项对应的 sid 显式传进去。
        i = self.cb_t.current()
        sid = self._sids[i] if 0 <= i < len(self._sids) else None
        self.reload(sid=sid)

    # ---------------- 载入 ----------------
    def reload(self, sid=None, keep=None):
        try:
            self.doc = self.app.doc
            self._sids = []
            vals = []
            for r in self.doc.records:
                if r.kind != '触发':
                    continue
                self._sids.append(r.sid)
                vals.append('%s  %s' % (r.sid, r.name))
            if getattr(self, '_new_mode', False):
                # 新建模式：下拉第一项是占位，别显示成"正在编辑某条真实触发"
                self.cb_t['values'] = ['（新建·尚未保存）'] + vals
                self.cb_t.current(0)
                self._load_new_form()
                return
            self.cb_t['values'] = vals
            if sid is None:
                sid = keep or self._cur
            if sid in self._sids:
                i = self._sids.index(sid)
            else:
                i = 0
            self.cb_t.current(i)
            self._load_one()
        except Exception as e:
            messagebox.showerror('载入失败', str(e), parent=self)

    def _load_one(self):
        if getattr(self, '_new_mode', False):
            self._load_new_form()
            return
        i = self.cb_t.current()
        if i < 0 or i >= len(self._sids):
            return
        sid = self._sids[i]
        self._cur = sid
        det = self.doc.trigger_detail(sid)
        self._det = det
        self.lbl_sid.config(text=sid, foreground=ui_theme.T['muted'])
        self.var_name.set(det['name'])
        # 国家
        _rows = self.doc.houses() or []
        hs = [h.get('cn') or h.get('short') for h in _rows]
        self.cb_owner['values'] = hs
        # ★2026-12-26：det['owner'] 是英文短名（Alliance），列表项是中文（韩国）——
        #   原来直接拿英文去比对，永远比不上 ⇒ 下拉框把"英文短名"或认不出时的
        #   '?1dee8c50' 原样显示出来（玩家截图里的乱码）。这里按 short 找回中文项。
        _by = {h.get('short'): (h.get('cn') or h.get('short')) for h in _rows}
        _lbl = _by.get(det['owner']) or det['owner']
        if _lbl in hs:
            self.cb_owner.set(_lbl)
        else:
            self.cb_owner.set(_lbl or '（读不出）')
        # 重复类型
        rp = det['repeat'] or '0'
        self.cb_rep.current(int(rp) if rp in ('0', '1', '2') else 0)
        # ★§158：持久性 1 是"计数型"，两种坑要实时提示
        # ★★§SOV09（2026-11-04 玩家纠正）：**"进入事件挂多个对象"只有持久 1 才有问题**。
        #   持久 0 / 2 时，挂多少个对象都只是"任意一个进入就满足"，完全正常
        #   （挂到单元标记上同理）。以前这句红字不分持久性一律弹，把正常写法报成"永不执行"。
        tip, col = '', ui_theme.T['danger']
        try:
            natt = det['attached'] or 0
            etypes = [e['type'] for e in self.doc.trigger_event_list(sid)]
            if rp == '1' and 1 in etypes and natt >= 2:
                tip = '⚠ 进入事件 + 持久1 挂 %d 个对象：已知 BUG（永不执行）' % natt
            elif rp in ('0', '2') and 1 in etypes and natt >= 2:
                tip = ('进入事件挂 %d 个对象 · 重复类型 %s ⇒ 任意一个进入就满足（正常写法）'
                       % (natt, rp))
                col = ui_theme.T['muted']
            elif natt == 0 and rp == '1':
                tip = '⚠ 挂接 0 个对象：持久1 永不触发'
                col = ui_theme.T['muted']
            elif natt == 0:
                tip = '挂接 0 个对象：没有东西能"进入"它 ⇒ 不会被满足（先挂到建筑/单元标记上）'
                col = ui_theme.T['muted']
            elif len([t for t in etypes if t != 8]) > 1 and rp == '1':
                # ★§163/§166：离场记账被"还没满足的其它事件"卡住（8 任何事件恒真，不算）
                tip = ('⚠ 多条事件 + 挂 %d 个对象：摧毁/变卖必须发生在其它事件满足**之后**，'
                       '否则那几次离场不记账 ⇒ 永不执行' % natt)
        except Exception:
            tip = ''
        self.lbl_rep_hint.config(text=tip, foreground=col)
        # 标志
        self.var_dis.set(bool(det['disabled']))
        self.var_easy.set(bool(det['easy']))
        self.var_norm.set(bool(det['normal']))
        self.var_hard.set(bool(det['hard']))
        state = '有运行期实例' if det['editable'] else '只有定义（只读）'
        if det['has_node']:
            state += ' · TagNode ✓'
        if det['has_cell']:
            state += ' · CellTag ✓ · %s' % self._attach_text(det)
        if det['ticks']:
            state += ' · 计时 %g 秒' % (det['ticks'] / 15.0)
        # ★2026-12-25 源码核对：TriggerClass::IsTripped / TagClass::IsToDie / IsCurrentlySprung
        if det.get('tripped'):
            state += ' · 已触发事件位 0x%X' % det['tripped']
        if det.get('tag_to_die'):
            state += ' · ⚠ 标签已标记删除（IsToDie）'
        if det.get('tag_sprung'):
            state += ' · 标签正在 Spring（IsCurrentlySprung）'
        # ★§159/§160：运行期状态（CellTag 节点消失 = 已执行的唯一可靠指纹）
        try:
            _rs = self.doc.trigger_runtime_state(sid)
            if _rs['has_tag']:
                if _rs.get('suppress'):
                    # ★§168：CellTag +0x34 非 0 ⇒ 0x6E53A0 一进门就 return，连计数都不动
                    state += (' · ⚠ 标签被抑制（+0x34 = %d ⇒ 引擎静默跳过，永不执行）'
                              % _rs['suppress'])
                elif _rs['leak'] and _rs['leak'] > 0:
                    # ★§163：计数 > 实际存活 ⇒ 有离场发生在其它事件满足之前，引擎没记账
                    state += (' · ⚠ 计数漏账 %d（还写着 %d 个 / 实际存活建筑 %d 个 ⇒ 永不执行）'
                              % (_rs['leak'], _rs['remain'], _rs['live']))
                elif _rs['executed']:
                    state += ' · ✔ 已执行（挂载数归零、标签已销毁）'
                elif _rs.get('fired'):
                    # ★§SOV01：一次性触发跑完引擎不回收 CellTag/TagNode ⇒ 指纹是
                    #   "仍在定时表 + 帧数归零"（详见 runtime_status 文档）
                    state += ' · ✔ 已执行（计时已归零，引擎仍留着条目）'
                else:
                    if det.get('repeat') == '0':
                        # ★§SOV09：持久 0 不记数，没有"剩余挂载"这回事
                        state += ' · 未执行（节点还在；持久0 不计数，任一挂接满足即执行一次）'
                    else:
                        state += (' · 未执行（节点还在，剩余挂载 %s）'
                                  % (_rs['remain'] if _rs['remain'] is not None else '—'))
                if _rs['ev_fired']:
                    state += '·事件已满足'
                # 持久 1 才有意义：把"还差几个"直接摆出来
                if (det.get('repeat') == '1' and not _rs['executed']
                        and not _rs.get('suppress')
                        and not (_rs['leak'] and _rs['leak'] > 0)
                        and isinstance(_rs['remain'], int)):
                    state += '·持久1 还差 %d 个对象离场' % _rs['remain']
        except Exception:
            _swallow()
        # ★§SOV03：关联触发（FA2「关联触发」= 主触发把标签共享给从触发，从触发标签已删）
        try:
            _sh = self.doc.trigger_shared_info(sid)
        except Exception:
            _sh = None
        if _sh:
            state += ' · 关联触发：共用「%s」的标签' % _sh['owner_name']
            if _sh.get('down'):
                state += '·下级 %s' % _sh['down']
        # ★★§SOV07（玩家 SAVE4823 实验）：上级被禁用 ⇒ 本条永不触发，摆到状态行最前面
        try:
            if (_rs or {}).get('blocked_by'):
                state = ('⚠ 上级 %s 已禁用 ⇒ 本条永远不会触发　｜　'
                         % _rs['blocked_by']) + state
        except Exception:
            _swallow()
        self.lbl_state.config(text=state)
        self._fill_link(sid)
        # 事件下拉（选项 = 编号 + 名称）
        # ★2026-10-20：0 = 地编占位项「-无事件-」，写进存档会崩 ⇒ 下拉里**直接不列**
        keys = event_keys()          # 跳过地编标「(无效)」的（2026-11-05 玩家要求）
        self._ev_keys = keys
        self.cb_ev['values'] = ['%d  %s' % (k, EVENT_TYPES[k][0]) for k in keys]
        self.cb_ev.current(keys.index(8) if 8 in keys else 0)   # 默认「8 任何事件」
        evd = det['event']
        if evd:
            if evd['type'] in keys:
                self.cb_ev.current(keys.index(evd['type']))
            else:                   # 事件类型 0（占位）等异常值：只显示、不动下拉
                self.cb_ev.set('%d  %s' % (evd['type'], evd['name']))
            self.var_evarg.set(str(evd['arg']))
        else:
            self.cb_ev.set('—')
            self.var_evarg.set('')
        # 行为下拉 + 列表
        akeys = action_keys()        # 跳过地编标「(无效)」的（2026-11-05 玩家要求）
        self._ac_keys = akeys
        self.cb_ac['values'] = ['%d  %s' % (k, ACTION_TYPES[k][0]) for k in akeys]
        # ★2026-10-20 玩家要求：**行为类型默认留空**（以前预选 21 让人以为"只能新增一条"）。
        #   选中下面列表的某一行会自动回填，改完点「改选中」即可原地改。
        self.cb_ac.set('')
        self.var_acarg.set('')
        if getattr(self, '_new_mode', False):
            # 新建模式下不继承"当前触发"的事件/行为选择 —— 摆成 8 任何事件 + 21 播放语音
            if 8 in self._ev_keys:
                self.cb_ev.current(self._ev_keys.index(8))
            self.var_evarg.set('0')
            self.cb_ac.set('')
            self.var_acarg.set('')
        self._fill_events()
        self._fill_actions()
        self._ev_hint()
        self._ac_hint()

    # ---------------- 事件列表（§174：多事件） ----------------
    def _fill_events(self):
        """把该触发的事件链画到列表里 —— **从上到下 = 引擎评估顺序**（链头在前）。

        §155/§163：存档里事件是**链头插逆序**，链头 = 地编列表最后一条；
        引擎按链序短路 ⇒ **最上面那条不满足，下面的根本不看**。
        所以这里按链序显示，并在标题里写清楚"任一不满足就短路"。
        """
        try:
            self.tv_ev.delete(*self.tv_ev.get_children())
        except Exception:
            return
        self._ev_rows = []
        if getattr(self, '_new_mode', False):
            for i, (t, a) in enumerate(getattr(self, '_pending_events', []), 1):
                try:
                    at = self.doc._arg_text(event_ptype(t), a)
                except Exception:
                    at = ''
                self.tv_ev.insert('', 'end', iid=str(i), values=(
                    i, t, event_name(t), a, at))
                self._ev_rows.append({'key': None, 'type': t, 'arg': a})
            self._ev_finish()
            return
        if not self._cur:
            self._ev_finish()
            return
        try:
            ch = self.doc.trigger_event_list(self._cur)
        except Exception:
            ch = []
        for i, e in enumerate(ch, 1):
            try:
                at = self.doc._arg_text(event_ptype(e['type']), e['arg'])
            except Exception:
                at = ''
            self.tv_ev.insert('', 'end', iid=str(i), values=(
                i, e['type'], event_name(e['type']), e['arg'], at))
            self._ev_rows.append({'key': e.get('key'), 'type': e['type'],
                                  'arg': e['arg']})
        self._ev_finish()

    def _ev_finish(self):
        """列表重建后的收尾：更新计数 + 选中第一行（= 链头 = 引擎最先评估的那条）。"""
        self._ev_count_hint()
        try:
            kids = self.tv_ev.get_children()
            if kids:
                self.tv_ev.selection_set(kids[0])
                self.tv_ev.focus(kids[0])
        except Exception:
            _swallow()

    def _ev_count_hint(self):
        n = len(getattr(self, '_ev_rows', []) or [])
        if n <= 1:
            txt, col = ('共 %d 条' % n, ui_theme.T['muted'])
        else:
            txt, col = ('共 %d 条（AND：任一不满足即短路，上面先评估）' % n, ui_theme.T['warn'])
        try:
            self.lbl_evcnt.config(text=txt, foreground=col)
        except Exception:
            _swallow()

    def _ev_pick(self):
        """选中列表某行 → 把类型/参数回填到上面的编辑控件（与行为列表同样的手感）。"""
        sel = self.tv_ev.selection()
        if not sel:
            return
        try:
            row = int(sel[0]) - 1
        except ValueError:
            return
        rows = getattr(self, '_ev_rows', [])
        if not (0 <= row < len(rows)):
            return
        r = rows[row]
        if r['type'] in self._ev_keys:
            self.cb_ev.current(self._ev_keys.index(r['type']))
        else:
            self.cb_ev.set('%d  %s' % (r['type'], event_name(r['type'])))
        self.var_evarg.set(str(r['arg']))
        self._ev_hint()

    def add_event_gui(self):
        """＋添加：新建模式先记在清单里，真实模式直接写进存档（链头插）。"""
        i = self.cb_ev.current()
        if i < 0 or i >= len(self._ev_keys):
            messagebox.showwarning('提示', '先在左边选一个事件类型', parent=self)
            return
        try:
            arg = self._parse_arg(self.var_evarg.get())
        except ValueError:
            messagebox.showwarning('提示', '参数必须是整数', parent=self)
            return
        t = self._ev_keys[i]
        if getattr(self, '_new_mode', False):
            self._pending_events = list(getattr(self, '_pending_events', [])) + [(t, arg)]
            self._fill_events()
            self.app.status.set('新建触发：已加事件 %s（参数 %d），共 %d 条 —— 还没写入存档'
                                % (event_name(t), arg, len(self._pending_events)))
            return
        if not self._cur:
            return
        try:
            self.doc.add_event(self._cur, t, arg)
        except Exception as e:
            messagebox.showerror('添加失败（存档未改动）', str(e), parent=self)
            return
        self.after_change('已加事件 %s（参数 %d）' % (event_name(t), arg))

    def del_event_gui(self):
        """删除选中事件（只剩 1 条时拒绝 —— 没有事件的触发引擎不评估）。"""
        sel = self.tv_ev.selection()
        if not sel:
            messagebox.showinfo('提示', '先在下面列表里选中要删的那条事件', parent=self)
            return
        row = int(sel[0]) - 1
        rows = getattr(self, '_ev_rows', [])
        if not (0 <= row < len(rows)):
            return
        if len(rows) <= 1:
            messagebox.showwarning(
                '不能删', '这条触发只剩 1 个事件了。\n\n'
                '没有事件的触发引擎不会评估 —— 要让它失效请用「禁用」或软删除。',
                parent=self)
            return
        r = rows[row]
        if getattr(self, '_new_mode', False):
            pend = list(getattr(self, '_pending_events', []))
            del pend[row]
            self._pending_events = pend
            self._fill_events()
            self.app.status.set('新建触发：已移除 1 条事件（共 %d 条）' % len(pend))
            return
        if not self._cur or not r.get('key'):
            return
        if not messagebox.askyesno(
                '确认删除这条事件？',
                '将从触发里删掉「%s」（参数 %d）。\n\n'
                '其余事件不动；删除无法撤销。' % (event_name(r['type']), r['arg']),
                parent=self):
            return
        try:
            self.doc.remove_event(self._cur, r['key'])
        except Exception as e:
            messagebox.showerror('删除失败（存档未改动）', str(e), parent=self)
            return
        self.after_change('已删事件 %s' % event_name(r['type']))

    def _ac_text(self, atype, arg, team=0, waypoint=0, trigger=None, tag=None, tech='',
                 rect=None, text='', value2=None):
        """「参数含义」列的文字：80/107 显示「小队名 · 路径点」，触发型显示「→ 哪条触发」。"""
        if atype == 139:
            try:
                return '中断 %d 帧（%s 秒）' % (int(arg or 0), '%g' % round((arg or 0) / 15.0, 2))
            except Exception:
                return '%s 帧' % arg
        if atype in ACTION_RECT_TYPES:
            # ★★ 2026-12-30：行为 40 = 视野矩形（左/上/宽/高），与地编 4 格同序
            try:
                _r = tuple(rect) if rect else (int(arg or 0), 0, 0, 0)
                return '左 %s 上 %s 宽 %s 高 %s' % _r
            except Exception:
                return '左 %s 上 ? 宽 ? 高 ?' % arg
        if atype in ACTION_TEXT_TYPES:
            return '文本 → %s' % (text or '（未填 CSF 标签）')
        if atype == 106:
            # ★2026-11-17：106 设置科技等级 = 科技类型（+104 ASCII）+ 等级（+164）。
            #   等级 0–10 可建造；-1 或大于 10 = 不可建造（玩家口径），显示时标出来。
            try:
                _lv = int(arg)
            except Exception:
                _lv = arg
            _tag = ''
            if isinstance(_lv, int) and not (0 <= _lv <= 10):
                _tag = '（不可建造）'
            return '%s 等级 %s%s' % (tech or '（未设置科技类型）', _lv, _tag)
        if atype in ACTION_TRIG_TYPES:
            return self._trig_ref_text(trigger)
        if atype in ACTION_TAG_TYPES:
            # ★★§SOV31：标签型（70 摧毁标签）—— 参数是标签对象的实例键
            return self._tag_ref_text(tag or arg)
        if self.doc.is_team_action(atype):
            nm = next((lab for lab, k in self._team_choices() if k == team), '')
            nm = nm or ('小队 %08X' % team if team else '（没选小队）')
            if atype in self.doc.SPAWN_ACTIONS:
                return '%s · 路径点 %s' % (nm, waypoint)
            if atype in ACTION_TEAM_VALUE_TYPES:
                return '%s · %s %s' % (nm, '闪烁帧数' if atype == 104 else '气泡帧号', arg)
            return nm
        if atype in ACTION_VALUE2_TYPES:
            return '超武槽位 %s · %s %s' % (arg, '充能%' if atype == 129 else '冷却',
                                          value2 if value2 is not None else 0)
        if atype == self.doc.CRATE_ACTION:
            # ★★2026-11-05：`108 创建工具箱` = 奖励箱类型（+164）+ **路径点（+0x58）**
            box = self.doc._arg_text(action_ptype(atype), arg) or '（未设置）'
            try:
                cell = self.doc.waypoint_cell(waypoint) if waypoint else None
            except Exception:
                cell = None
            return '%s @ 路径点 %s%s' % (box, waypoint or '（未填）',
                                        (' 格%s' % (cell,)) if cell else '')
        if atype in self.doc.WAYPOINT_ACTIONS:
            # ★★2026-11-05：其余「要填路径点」的行为（41 播放动画 / 48 移动视野 / 55 小地图
            #   事件 / 95 核弹打击 / 109 铁幕 / 112 居中视野 / 125 建建筑 / 128 传送所有单位）
            #   路径点也在 +0x58，参数列显示「参数 @ 路径点 N 格(x,y)」。
            try:
                cell = self.doc.waypoint_cell(waypoint) if waypoint else None
            except Exception:
                cell = None
            base = self.doc._arg_text(action_ptype(atype), arg)
            base = base if (base and base != '0') else ''
            return '%s@ 路径点 %s%s' % ((base + ' ') if base else '',
                                        waypoint if waypoint is not None else '（未填）',
                                        (' 格%s' % (cell,)) if cell else '')
        return self.doc._arg_text(action_ptype(atype), arg)

    def _trig_ref_text(self, sid):
        """触发型行为的参数显示：`01000000 AAAAAA（自己）` / `（没指定）`。

        ★§SOV07（2026-11-04）：玩家给的写法里，「54 禁止触发」的参数就是**自己**，
        用来给"可重复"的关联触发收尾。以前这里读的是 +72（恒 0）⇒ 界面上完全看不出
        它禁的是谁。
        """
        if not sid:
            return '（没指定触发）'
        nm = next((r.name for r in self.doc.records
                   if r.kind == '触发' and r.sid == sid), '') or ''
        me = '（自己）' if sid == getattr(self, '_cur', None) else ''
        return ('%s %s%s' % (sid, nm, me)).strip()

    def _trig_choices(self):
        """触发型参数的下拉候选 → `[(显示文字, sid), …]`（含「（没指定）」）。"""
        out = [('（没指定触发）', None)]
        try:
            for r in self.doc.records:
                if r.kind != '触发':
                    continue
                me = '（自己）' if r.sid == getattr(self, '_cur', None) else ''
                out.append(('%s %s%s' % (r.sid, r.name, me), r.sid))
        except Exception:
            _swallow()
        return out

    def _tag_ref_text(self, v):
        """标签型行为的参数显示：`01000006 aaaa 1` / `（没指定标签）`。

        ★★§SOV31（2026-11-05 玩家：「地编的做法就是列表就是标签的列表」）：
        行为 `70 摧毁标签` 的参数 = **标签对象**，地编就是拿标签列表下拉的；
        存档里存的是标签对象 `+16` 的**实例键**（对象 `+96` 处，不是 +72/+164）。
        """
        if v in (None, '', 0):
            return '（没指定标签）'
        if isinstance(v, str):
            sid = v.strip().upper()
            nm = next((r.name for r in self.doc.records
                       if r.kind == '标签' and r.sid == sid), '') or ''
            return ('%s %s' % (sid, nm)).strip()
        try:
            return self.doc.tag_label(int(v)) or ('标签 %08X' % (int(v) & 0xFFFFFFFF))
        except Exception:
            return str(v)

    def _tag_choices(self):
        """标签型参数的下拉候选 → `[(显示文字, 标签SID), …]`（含「（没指定标签）」）。"""
        out = [('（没指定标签）', None)]
        try:
            for t in self.doc.tag_objects():
                nm = ('%s %s' % (t['sid'], t['name'])).strip()
                if t['sid'] == getattr(self, '_cur_tag', None):
                    nm += '（自己的标签）'
                out.append((nm, t['sid']))
        except Exception:
            _swallow()
        return out

    def _tag_from_text(self):
        """从参数框文字里取标签 sid（`01000006 aaaa 1` → `01000006`）。"""
        t = (self.var_acarg.get() or '').strip()
        if not t:
            return None
        for tok in t.split():
            if len(tok) == 8 and all(c in '0123456789ABCDEFabcdef' for c in tok):
                return tok.upper()
        return None

    def _fill_actions(self):
        self.tv_ac.delete(*self.tv_ac.get_children())
        if getattr(self, '_new_mode', False):
            for i, it in enumerate(getattr(self, '_pending_actions', []), 1):
                if isinstance(it, dict):
                    t, a = int(it['type']), int(it.get('arg') or 0)
                    tm, wp = it.get('team') or 0, it.get('waypoint') or 0
                    tg = it.get('trigger')
                    ttag = it.get('tag')
                else:
                    t, a = int(it[0]), int(it[1])
                    tm, wp = 0, 0
                    tg = None
                    ttag = None
                _irect = it.get('rect') if isinstance(it, dict) else None
                _itext = (it.get('text') if isinstance(it, dict) else '') or ''
                if t in ACTION_RECT_TYPES:
                    _argcol = ','.join(str(x) for x in (_irect or (a, 0, 0, 0)))
                elif t in ACTION_TEXT_TYPES:
                    _argcol = _itext
                else:
                    _argcol = (ttag if t in ACTION_TAG_TYPES else
                               (wp if t in self.doc.SPAWN_ACTIONS else a))
                self.tv_ac.insert('', 'end', iid=str(i), values=(
                    i, t, action_name(t), _argcol,
                    self._ac_text(t, a, tm, wp, tg, ttag,
                                  (it.get('tech_name') if isinstance(it, dict) else ''),
                                  rect=_irect, text=_itext,
                                  value2=(it.get('value2') if isinstance(it, dict) else None))))
            return
        for i, a in enumerate(self._det.get('actions') or [], 1):
            # ★§219.8：援军行为 80/107 的参数在 +0x44（小队键）/+0x58（路径点），
            #   不是默认的 +0x48（恒 0）。参数列显示路径点，含义列显示小队+路径点。
            argcol = a['arg']
            if a.get('type') in self.doc.SPAWN_ACTIONS:
                argcol = a.get('waypoint', 0)
            elif a.get('type') in ACTION_TRIG_TYPES:
                # ★§SOV07：触发型行为的参数列显示**目标触发 ID**（在 +100，不是 +72）
                argcol = a.get('trigger') or 0
            elif a.get('type') in ACTION_TAG_TYPES:
                # ★★§SOV31：标签型（70 摧毁标签）参数列显示**目标标签 ID**（在 +96）
                argcol = a.get('tag') or (a.get('tag_key') or 0)
            elif self.doc.is_team_action(a.get('type')):
                # ★§283.9：小队型（4/5/7）参数列显示**小队 ID**（不是 0，避免看着像空的）
                _tk = a.get('team_key') or a.get('team') or 0
                argcol = next((t['sid'] for t in (self.doc.team_types() or [])
                               if t.get('key') == _tk), _tk)
            elif a.get('type') in ACTION_RECT_TYPES:
                # ★★ 2026-12-30：行为 40 参数列显示 4 个矩形值（与地编 4 格同序）
                argcol = ','.join(str(x) for x in (a.get('rect') or (a['arg'], 0, 0, 0)))
            elif a.get('type') in ACTION_TEXT_TYPES:
                argcol = a.get('text') or ''
            self.tv_ac.insert('', 'end', iid=str(i), values=(
                i, a['type'], action_name(a['type']), argcol,
                self._ac_text(a['type'], a['arg'],
                              a.get('team') or a.get('team_key') or 0,
                              a.get('waypoint') or 0,
                              a.get('trigger'),
                              a.get('tag') or a.get('tag_key'),
                              a.get('tech_name') or '',
                              rect=a.get('rect'), text=a.get('text') or '',
                              value2=a.get('value2'))))

    # ---------------- 触发设置 ----------------
    def apply_name(self):
        # ★新建模式下 _cur 是 None（还没有真实触发），但名字仍要能记下来
        if getattr(self, '_new_mode', False):
            nm = self.var_name.get().strip()
            if not nm:
                messagebox.showwarning('提示', '名字不能为空', parent=self)
                return
            if not self._name_bytes_ok(nm):
                messagebox.showwarning(
                    '名字太长',
                    '存档里触发名是 52 字节的 GBK 字段：最多 %d 字节'
                    '（约 25 个汉字）。当前 %d 字节。'
                    % (self.NAME_MAX_BYTES, len(nm.encode('gbk', 'ignore'))), parent=self)
                return
            self._pending_name = nm
            self.app.status.set('新建名已记为 %r（还没写入存档，点「新建」才生效）'
                                % self._pending_name)
            return
        try:
            self.doc.set_trigger_name(self._cur, self.var_name.get())
        except Exception as e:
            messagebox.showerror('改名失败', str(e), parent=self)
            return
        self.after_change('已改名：%s' % self.var_name.get())

    def apply_owner_rep(self):
        if self._blocked_in_new():
            return
        if not self._cur:
            return
        det = self._det
        rec = self.doc.trigger_rec(self._cur)
        msgs = []
        try:
            owner = self.cb_owner.get()
            # ★2026-12-26：下拉项是中文名（韩国），det['owner'] 是英文短名（Alliance）
            #   ⇒ 先按 houses() 换回 short 再比，否则每次都当成"改了国家"重复写盘。
            owner_short = None
            try:
                for _h in (self.doc.houses() or []):
                    if (_h.get('cn') or _h.get('short')) == owner:
                        owner_short = _h.get('short')
                        break
            except Exception:
                _swallow()
            if owner and (owner_short or owner) != det['owner']:
                self.doc.set_trigger_owner(rec, owner)
                msgs.append('国家 → %s' % owner)
            rep = str(self.cb_rep.current())
            if rep in ('0', '1', '2') and rep != (det['repeat'] or ''):
                # ★§157：含局部变量事件（36/37）的触发，1 = 永不触发、2 = 反复执行
                tip = self.doc.repeat_pitfall(self._cur, rep)
                if tip and not messagebox.askyesno(
                        '⚠ 持久性有坑', tip + '\n\n仍要写 %s 吗？' % rep, parent=self):
                    return
                # ★§SOV03：关联触发的从触发没有自己的标签 ⇒ 写的是**整条链共用**的那个标签，
                #   也就是把整组一起改了。必须先说清楚（这档 8 条共用 1 个标签）。
                sh = None
                try:
                    sh = self.doc.trigger_shared_info(self._cur)
                except Exception:
                    sh = None
                if sh:
                    n = len(sh.get('chain') or [])
                    if not messagebox.askyesno(
                            '这是关联触发',
                            '本条与「%s」等 %d 条触发**共用同一个标签**'
                            '（FA2「关联触发」，自己那份标签已删）。\n\n'
                            '改触发类型 = 改这个共用标签的持久性 ⇒ **整组 %d 条一起变**。\n\n'
                            '仍要写吗？' % (sh['owner_name'], n, n), parent=self):
                        return
                self.doc.set_trigger_repeat_type(self._cur, int(rep))
                msgs.append('触发类型 → %s%s'
                            % (REPEAT_LABEL[int(rep)],
                               ('（共用「%s」的标签）' % sh['owner_name']) if sh else ''))
        except Exception as e:
            messagebox.showerror('写入失败', str(e), parent=self)
            return
        self.after_change('；'.join(msgs) or '无改动')

    # ---------------- 下级触发（关联触发链，§SOV06） ----------------
    def _link_choices(self):
        """下拉候选 `[(显示文字, sid 或 None), …]`。

        ★§SOV06：`〔自己有标签〕` 是实测出来的关键标记 —— 334 条实档里
          **从触发一律没有自己的标签**（链头挂标签、其余靠 +132 串起来），
          所以"有标签的当别人的下级"属于实档 0 例的形态，选的时候要能看见。
        """
        out = [('（无 · 链尾）', None)]
        try:
            im = self.doc._instance_maps()
            k2sid = im.get('sid') or {}
            has_tag = {k2sid.get(k) for k in (im.get('tag_of_inst') or {})}
        except Exception:
            has_tag = set()
        try:
            for r in self.doc.records:
                if r.kind != '触发':
                    continue
                out.append(('%s  %s%s' % (r.sid, r.name,
                                          '  〔自己有标签〕' if r.sid in has_tag else ''),
                            r.sid))
        except Exception:
            _swallow()
        return out

    def _fill_link(self, sid=None):
        """把「上级 → 本条 → 下级 / 整条链」摆到界面（§SOV06）。"""
        sid = sid or getattr(self, '_cur', None)
        self._link_choices_cache = self._link_choices()
        try:
            self.cb_link['values'] = [c[0] for c in self._link_choices_cache]
        except Exception:
            _swallow()
        if not sid:
            try:
                self.cb_link.set('（无 · 链尾）')
                self.lbl_link.config(text='')
            except Exception:
                _swallow()
            return
        names = {}
        try:
            for r in self.doc.records:
                if r.kind == '触发':
                    names.setdefault(r.sid, r.name)
        except Exception:
            _swallow()
        info, down = None, None
        try:
            info = self.doc.trigger_seq_info(sid)
            down = info.get('down')
        except Exception:
            info = None
        cur = '（无 · 链尾）'
        if down:
            for lab, s in self._link_choices_cache:
                if s == down:
                    cur = lab
                    break
            else:
                cur = '%s  %s' % (down, names.get(down, '?'))
        try:
            self.cb_link.set(cur)
        except Exception:
            _swallow()
        parts = []
        if info:
            up = info.get('up')
            parts.append(('上级：%s %s' % (up, names.get(up, ''))) if up
                         else '链头（没有上级）')
            parts.append(('下级：%s %s' % (down, names.get(down, ''))) if down
                         else '链尾（没有下级）')
            chain = info.get('chain') or [sid]
            if len(chain) > 1:
                pos = chain.index(sid) + 1 if sid in chain else 1
                # 整条链可能有几十条（本档最长 28）⇒ 只报"第几/共几 + 两头"，别把窗口撑爆
                parts.append('这条链共 %d 条，本条第 %d 条（链头 %s … 链尾 %s）'
                             % (len(chain), pos,
                                names.get(chain[0], chain[0]),
                                names.get(chain[-1], chain[-1])))
            # ★★§SOV07（玩家 2026-11-04 两次修正后定案）：
            #   · 本条**没有**自己的标签（共用链头那个）⇒ 命全靠链，上级一停就永不触发；
            #   · 本条**有**自己的标签 ⇒ 按自己的标签执行，上级禁用/删除**不影响**它。
            try:
                mine = self.doc.trigger_has_own_tag(sid)
                selfc = self.doc.trigger_events_self_contained(sid)
                if up:
                    if mine and selfc:
                        # ★§SOV08（权威确认）：流逝时间这类不需要挂接对象 ⇒ 链对它没意义
                        parts.append('本条是计时/自足型事件（流逝时间等）+ 有自己的标签 ⇒ '
                                     '不受上级限制')
                    elif not mine:
                        parts.append('⚠ 本条没有自己的标签（共用链头那个）⇒ '
                                     '上级被禁用/删除就永不触发')
                    else:
                        parts.append('⚠ 本条的事件要挂接对象（进入/摧毁…）⇒ 挂接对象来自'
                                     '上级的标签，上级被禁用/删除就不触发')
                deps = self.doc.trigger_dependents(sid)
                down_all = self.doc.trigger_downstream(sid)
                if deps:
                    parts.append('⚠ 禁用/删除本条 ⇒ 下面 %d 条（无标签的）一起失效' % len(deps))
                elif down_all:
                    # 下级都"有自己的标签"或"根本没有事件对象" —— 都比"被拖死"更准确地说清楚
                    n_own = sum(1 for x in down_all if self.doc.trigger_has_own_tag(x))
                    n_empty = len(down_all) - n_own - len(deps)
                    bits = []
                    if n_own:
                        bits.append('%d 条有自己的标签（不受影响）' % n_own)
                    if n_empty:
                        bits.append('%d 条没有事件对象（本来就空转，不会触发）' % n_empty)
                    parts.append('下级：' + '、'.join(bits))
                elif up:
                    parts.append('本条是链尾')
            except Exception:
                _swallow()
        try:
            self.lbl_link.config(text='　·　'.join(parts))
        except Exception:
            _swallow()

    def apply_link(self):
        """把下拉里选的那条写成**本条的下级** —— 只写记录帧 +132 的 4 个字节。

        读写在 core（`set_trigger_link`）：成环/自指/目标没实例在那边就拒绝；
        "实档里没见过的形态"（目标自己有标签、目标已有上级、原下级失去上级）
        走二次确认，因为它是 4 字节、随时能改回来的操作。
        """
        if self._blocked_in_new() or not self._cur:
            return
        lab = self.cb_link.get()
        tgt, found = None, False
        for l, s in (getattr(self, '_link_choices_cache', None) or []):
            if l == lab:
                tgt, found = s, True
                break
        if not found and lab and not lab.startswith('（无'):
            messagebox.showinfo('提示', '先在下拉里选一条触发（或选「无 · 链尾」）', parent=self)
            return
        try:
            pre = self.doc.set_trigger_link(self._cur, tgt, dry=True)
        except Exception as e:
            messagebox.showerror('不能这样连（存档未改动）', str(e), parent=self)
            return
        if not pre['changed']:
            self.app.status.set('下级触发没变（现在就是这个值）')
            return
        if pre['warnings']:
            if not messagebox.askyesno(
                    '⚠ 这条链的形态实档里没见过',
                    '\n\n'.join('· ' + w for w in pre['warnings'])
                    + '\n\n这次只改 4 个字节（记录帧 +132），随时能改回来。\n\n仍然要写吗？',
                    parent=self):
                return
        try:
            r = self.doc.set_trigger_link(self._cur, tgt)
        except Exception as e:
            messagebox.showerror('写入失败（存档未改动）', str(e), parent=self)
            return
        self.after_change('下级触发 → %s' % (r['new_sid'] or '（无 · 链尾）'))

    def show_markers(self):
        """把这条触发的 CellTag 上挂的**每个单元标记**列出来（§SOV10）。"""
        if not self._cur:
            return
        try:
            mk = self.doc.trigger_markers(self._cur)
        except Exception as e:
            messagebox.showerror('读不到单元标记', str(e), parent=self)
            return
        det = self._det or {}
        cells = mk.get('cells') or []
        cnt = mk.get('count')
        lines = ['触发 %s %s' % (self._cur, det.get('name') or ''),
                 '标签 %s · CellTag %s · 挂接数 %s'
                 % (('%08X' % mk['tag_key']) if mk.get('tag_key') else '—',
                    ('%08X' % mk['cell_key']) if mk.get('cell_key') else '—',
                    cnt if cnt is not None else '—'), '']
        if not cells:
            lines.append('扫不到任何单元标记（挂接数 %s）。' % (cnt,))
            if cnt:
                lines.append('挂接数不为 0 但一条记录都没扫到 —— 挂接对象可能已全部离场（§163）。')
        else:
            byy = {}
            for x, y in cells:
                byy.setdefault(y, []).append(x)
            lines.append('扫到 %d 个单元标记（按 y 分行，列出 x）：' % len(cells))
            for y in sorted(byy):
                lines.append('  y=%-3d  x= %s' % (y, ', '.join(str(v) for v in sorted(byy[y]))))
            xs = [c[0] for c in cells]
            ys = [c[1] for c in cells]
            lines.append('')
            lines.append('范围：x %d..%d · y %d..%d（共 %d 个）'
                         % (min(xs), max(xs), min(ys), max(ys), len(cells)))
            if cnt is not None and cnt != len(cells):
                lines.append('⚠ 挂接数 %s ≠ 扫到 %d 个：差的 %d 个挂接对象已经不在存档里'
                             '（引擎的计数没减，就是 §163 说的"漏账"）。'
                             % (cnt, len(cells), cnt - len(cells)))
        text = '\n'.join(lines)

        dlg = tk.Toplevel(self)
        dlg.title('单元标记（CellTag 挂接点）')
        dlg.transient(self)
        dlg.minsize(420, 240)
        frm = ttk.Frame(dlg, padding=10)
        frm.pack(fill='both', expand=True)
        ttk.Label(frm, text=text.split('\n')[0], font=('', 10, 'bold')).pack(anchor='w')
        ttk.Label(frm, text=text.split('\n')[1], foreground=ui_theme.T['muted']
                  ).pack(anchor='w', pady=(0, 6))
        # ★先 pack 底部按钮行（side='bottom'），再 pack 文本框 ——
        #   pack 按调用顺序分配空间，文本 expand=True 会把后 pack 的按钮挤出可视区。
        row = ttk.Frame(frm)
        row.pack(side='bottom', fill='x', pady=(8, 0))
        # 高度按内容行数给足，**不 expand** —— 让窗口的自然高度正好装下所有控件，
        # 否则文本框会把底部按钮顶出可视区（2026-11-04 自己踩的）。
        tv = tk.Text(frm, width=56, height=min(16, max(4, len(lines) - 2)),
                     wrap='none',
                     font=(getattr(ui_theme, 'FONT_MONO', '') or 'Consolas', 9))
        tv.insert('1.0', '\n'.join(lines[2:]))
        tv.configure(state='disabled')
        tv.pack(side='top', fill='x')
        dlg.resizable(True, True)
        # ★显式给尺寸（按行数算）：Tk 的自然尺寸算不准 Text 的行高，
        #   只靠 pack 自适应会把底部按钮挤出可视区（2026-11-04 试了三轮才定下来）。
        _lines = max(4, len(lines) - 2)
        dlg.geometry('560x%d' % min(620, 200 + 18 * _lines))

        def _copy():
            try:
                self.clipboard_clear()
                self.clipboard_append(text)
                self.app.status.set('已复制 %d 个单元标记坐标' % len(cells))
            except Exception:
                _swallow()
        ttk.Button(row, text='复制全部', command=_copy).pack(side='left')
        ttk.Button(row, text='关闭', command=dlg.destroy).pack(side='right')

    def jump_link(self):
        """切到「下级」那条触发（顺着链往下走，不用在下拉里翻）。"""
        if not self._cur:
            return
        try:
            down = self.doc.trigger_link_sid(self._cur)
        except Exception:
            down = None
        if not down:
            self.app.status.set('本条没有下级（链尾）')
            return
        if down not in self._sids:
            self.app.status.set('下级 %s 不在触发列表里（可能只有定义、没有实例）' % down)
            return
        self.cb_t.current(self._sids.index(down))
        self._load_one()
        self.app.status.set('已跳到下级 %s' % down)

    # ---------------- 运行期组件修复（§168） ----------------
    def fix_attach_count(self):
        """把 CellTag 的剩余挂载数改回「实际还活着的挂载建筑数」。

        依据（§168 反汇编）：引擎在"对象离场"时只做一件事 —— 若这条触发的**全部事件
        都已满足**，就把该对象身上的 CellTag 摘掉、计数 −1；不满足就什么也不记（对象已
        消失 ⇒ 永久丢账）。所以计数 > 实际存活数就是死档，唯一救法是把计数压回实际值，
        让剩下的每一次离场都能 −1，减到 1 的那次执行。
        """
        if self._blocked_in_new() or not self._cur:
            return
        try:
            st = self.doc.trigger_runtime_state(self._cur)
        except Exception as e:
            messagebox.showerror('读取失败', str(e), parent=self)
            return
        if not st['has_tag'] or st['executed']:
            messagebox.showinfo('无需修复',
                                '这条触发在本档里没有可改的 CellTag（已执行 / 只有定义）。',
                                parent=self)
            return
        if st['live'] is None:
            messagebox.showinfo('统计不到',
                                '统计不到存活的挂载建筑（标签挂的可能是单位或其它对象）。\n'
                                '请用下面的数字框手动指定。', parent=self)
            return
        r = self.doc.repair_attach_leak(self._cur)
        if not r['ok']:
            messagebox.showwarning('救不回来', r['text'], parent=self)
            return
        self.after_change('修计数：%s' % r['text'])
        messagebox.showinfo('已修复', r['text'], parent=self)
        try:
            self._refresh_state_only()
        except Exception:
            _swallow()

    def clear_celltag_flags(self):
        """把 CellTag 的抑制位 `+0x34` / 重入残留 `+0x35` 清零（正常档本来就是 0）。"""
        if self._blocked_in_new() or not self._cur:
            return
        try:
            fl = self.doc.celltag_flags(self._cur)
        except Exception as e:
            messagebox.showerror('读取失败', str(e), parent=self)
            return
        if fl is None:
            messagebox.showinfo('无需修复', '这条触发在本档里没有 CellTag 节点。', parent=self)
            return
        if (fl['suppress'], fl['busy']) == (0, 0):
            messagebox.showinfo('本来就是 0',
                                '抑制位 / 重入位都已经是 0，不用改。', parent=self)
            return
        if not messagebox.askyesno(
                '清零标志字节',
                '抑制位 = %d、重入位 = %d。\n'
                '抑制位非 0 会让引擎一进门就 return（这条触发彻底失效）。\n'
                '确定清零吗？' % (fl['suppress'], fl['busy']), parent=self):
            return
        try:
            r = self.doc.clear_celltag_flags(self._cur)
        except Exception as e:
            messagebox.showerror('写入失败', str(e), parent=self)
            return
        self.after_change('清 CellTag 标志 %s → (0, 0)' % (r['old'],))

    def clear_tripped(self):
        """清空运行期「已触发事件位」TriggerClass::IsTripped（node+84，每事件 1 bit）。"""
        if self._blocked_in_new() or not self._cur:
            return
        try:
            det = self.doc.trigger_detail(self._cur)
        except Exception as e:
            messagebox.showerror('读取失败', str(e), parent=self)
            return
        if not det.get('has_node'):
            messagebox.showinfo(
                '无需清理',
                '这条触发在本档里没有运行实例（TriggerClass），没有可清的已触发位。\n\n'
                '一次性触发执行完后，引擎会删掉它的运行实例（状态行显示「已执行…标签已销毁」）。\n'
                '想让它重新触发，不是清这里，而是重建实例：\n'
                '  · 触发页「更多 ▾ → 修复缺组件触发…」，或\n'
                '  · 「挂接」页的「🧩 补建挂接节点」。',
                parent=self)
            return
        tr = int(det.get('tripped') or 0)
        if tr == 0:
            messagebox.showinfo('本来就是 0', '已触发事件位已经是 0，不用清。', parent=self)
            return
        if not messagebox.askyesno(
                '清空已触发事件位',
                '已触发事件位 = 0x%X（为 1 的事件在引擎眼里算"已满足"）。\n'
                '清 0 后所有事件会重新参与判定。确定清空吗？' % tr, parent=self):
            return
        try:
            r = self.doc.clear_trigger_tripped(self._cur)
        except Exception as e:
            messagebox.showerror('写入失败', str(e), parent=self)
            return
        self.after_change('已清触发位 0x%X → 0' % r['old'])

    def _attach_text(self, det):
        """CellTag 挂接说明 —— 挂接点**不一定都是建筑**（单元标记常常是空地格）。

        ★§SOV09（2026-11-04 玩家指出）：这个档的触发挂在 18 个**单元标记**上，
          以前一律写成"挂接 18 栋"，看着像 18 栋楼。
        """
        n = int(det.get('attached') or 0)
        nb = 0
        try:
            tk = (self.doc.trigger_objects(det.get('sid') or '') or {}).get('tag_key')
            for b in (self.doc.attach_overview() or []):
                if tk is not None and b.get('tag_key') != tk:
                    continue
                nb += len(b.get('buildings') or [])
        except Exception:
            nb = 0
        if n and nb >= n:
            return '挂接 %d 栋建筑' % n
        if nb:
            return '挂接 %d 个（%d 个查到建筑，其余是单元标记/空地）' % (n, nb)
        return '挂接 %d 个单元标记/空地（本档没查到建筑）' % n

    def _refresh_state_only(self):
        """只重刷顶部那一行状态（不重建整个触发列表，保持用户当前选中）。"""
        try:
            det = self.doc.trigger_detail(self._cur)
            rs = self.doc.trigger_runtime_state(self._cur)
        except Exception:
            return
        state = '有运行期实例' if det['editable'] else '只有定义（只读）'
        if det['has_node']:
            state += ' · TagNode ✓'
        if det['has_cell']:
            state += ' · CellTag ✓ · %s' % self._attach_text(det)
        vmap = {'executed': ' · ✔ 已执行（挂载数归零、标签已销毁）',
                'fired': ' · ✔ 已执行（计时已归零，引擎仍留着条目）',
                'no_tag': ' · 本档无标签对象',
                'suppressed': ' · ⚠ 标签被抑制（+0x34 非 0 ⇒ 引擎静默跳过）'}
        if rs['verdict'] in vmap:
            state += vmap[rs['verdict']]
        elif rs['verdict'] == 'dead':
            state += (' · ⚠ 计数漏账 %d（还写着 %d 个 / 实际存活建筑 %d 个 ⇒ 永不执行）'
                      % (rs['leak'], rs['remain'], rs['live']))
        elif det.get('repeat') == '0':
            state += ' · 未执行（节点还在；持久0 不计数，任一挂接满足即执行一次）'
        else:
            state += ' · 未执行（节点还在，剩余挂载 %s）' % rs['remain']
            if det.get('repeat') == '1' and isinstance(rs['remain'], int):
                state += '·持久1 还差 %d 个对象离场' % rs['remain']
        self.lbl_state.config(text=state)

    def apply_flags(self):
        if self._blocked_in_new():
            return
        if not self._cur:
            return
        try:
            self.doc.set_trigger_flags(self._cur, disabled=self.var_dis.get(),
                                       easy=self.var_easy.get(),
                                       normal=self.var_norm.get(),
                                       hard=self.var_hard.get())
        except Exception as e:
            messagebox.showerror('写入失败', str(e), parent=self)
            return
        self.after_change('禁用=%s 简单=%s 普通=%s 困难=%s'
                          % (self.var_dis.get(), self.var_easy.get(),
                             self.var_norm.get(), self.var_hard.get()))

    # ---------------- 事件 ----------------
    @staticmethod
    def _parse_arg(txt):
        """把参数框里的文本转成整数：取**前导数字**。

        允许 "8"、"8 古巴"、"256（表里没有这个号）"（§SOV20 的动画/粒子会在
        编号后面跟中文说明，且没有空格分隔，用 `split()[0]` 会解析失败）。
        """
        import re as _re
        t = (txt or '').strip()
        if not t:
            return 0
        m = _re.match(r'(-?\d+)', t)
        if not m:
            raise ValueError('参数要以数字开头：%r' % t)
        return int(m.group(1))

    def _var_choices(self, limit=99):
        """局部变量型参数的候选 → `[(显示文字, 引擎索引), …]`。

        ★★§SOV32（2026-11-07 玩家：「新建局部变量后 触发行为 下拉表为空」）：
        地编 ptype=3 = **局部变量型**（行为 56/57 设置·清除局部变量、事件 36/37
        局部变量被设置·清除），参数存的是**引擎索引（0 基）** —— 就是局部变量页
        「引擎索引」那一列，不是「地编第几条」。地编的下拉就是这个变量清单，
        所以这里等价照搬：0..98 共 99 条（FA2 只开放 99 条），有名字的显示名字。
        """
        out = []
        try:
            rows = self.doc.local_var_table() or []
        except Exception:
            return out
        for r in rows:
            i = int(r['index'])
            if i >= limit:
                continue
            nm = (r.get('name') or '').strip()
            if nm:
                lab = '%d %s' % (i, nm)
                if r.get('source') != 'map':
                    lab += '（仅存档）'      # 地编 FA2 里选不中，但它照样能跑
            elif (r.get('name_map') or '').strip():
                lab = '%d %s（地图）' % (i, r['name_map'].strip())
            else:
                lab = '%d （未定义）' % i
            out.append((lab, i))
        return out

    def _var_label(self, idx):
        """局部变量号 → `'0 V1'` 这种人话（认不出就给原号）。"""
        try:
            for lab, i in self._var_choices():
                if i == int(idx):
                    return lab
        except Exception:
            _swallow()
        return '变量 %s' % idx

    def _fill_arg_values(self, combo, ptype, cur, atype=None):
        """按参数类型给参数下拉填候选值（所属方型 = 阵营顺序，0 恒为玩家自己）。"""
        try:
            if atype == 139:
                # ★2026-12-31 玩家反馈：139 中断小地图参数不对（标签应为「时间(帧)」）。
                #   源码 TAction_RADAR_BLACKOUT → house->Create_Radar_Outage(Data.Value)
                #   → RadarBlackoutTimer = duration（帧计时器，单位帧，1 秒 = 15 帧），
                #   存对象 +164。下拉给常用帧数（带秒数标注），框可编辑可手输任意帧数。
                frames = (0, 15, 30, 45, 60, 75, 150, 225, 300, 450, 600, 900)
                vals = ['%d' % n if n == 0 else ('%d（%d 秒）' % (n, n // 15)) for n in frames]
                combo['values'] = vals
                if isinstance(cur, int):
                    lab = next((s for s in vals if int(s.split('（')[0]) == cur), None)
                    if lab is None:
                        if cur > 0:
                            lab = '%d（约 %.1f 秒）' % (cur, cur / 15.0)
                            combo['values'] = vals + [lab]
                        else:
                            lab = str(cur)
                            combo['values'] = vals + [lab]
                    combo.set(lab)
                else:
                    combo.set(vals[0])
                return
            if ptype == 3:
                # ★★§SOV32（2026-11-07 玩家：新建局部变量后参数下拉为空）：
                #   ptype=3 = 局部变量型 —— 以前没有这一支，直接落到最后的 else
                #   `combo['values'] = []` ⇒ 行为 56/57 和事件 36/37 的参数下拉恒空，
                #   玩家只能盲填数字。现在下拉 = 本档局部变量清单（引擎索引）。
                _ch = self._var_choices()
                combo['values'] = [c[0] for c in _ch]
                if isinstance(cur, int) and _ch:
                    combo.set(self._var_label(cur))
                elif not _ch:
                    combo.set('%s' % (cur if cur is not None else 0))
                return
            if ptype == 39:
                # ★2026-11-17：106 设置科技等级的「参数」= 等级（科技类型在单独的框里）。
                #   玩家口径：一般 0–10；**10 以上或 -1 = 不可建造** ⇒ 下拉给常用值，
                #   但框可编辑，填别的数照样能写进去。
                combo['values'] = [str(i) for i in range(11)] + ['-1（不可建造）']
                if cur is not None:
                    combo.set('-1（不可建造）' if cur == -1 else str(cur))
                return
            if ptype == 38:
                # ★★§SOV31（2026-11-05 玩家：「地编的做法就是列表就是标签的列表」）：
                #   行为 `70 摧毁标签` —— 下拉 = 本档全部标签（Tag），存的是标签对象的实例键。
                _ch = self._tag_choices()
                combo['values'] = [c[0] for c in _ch]
                if cur:
                    lab = next((l for l, s in _ch if s and s == str(cur).upper()), None)
                    combo.set(lab or self._tag_ref_text(cur))
                return
            if ptype == 13:
                # ★★ 2026-12-30：ptype 13 是**文本**（行为 11/103），存档里存的是
                #   CSF 标签名（源码 `Text[32]` @obj+129），不是编号 ——
                #   下拉给 ra2md.csf 的标签名（带正文预览，写入时取「｜」前的标签名）。
                try:
                    from game_tables import arg_choices   # noqa: F401（保持模块加载）
                    tb = self.doc.game_lists() if self.doc else None
                    keys = (tb or {}).get('csf_keys') or []
                    if keys:
                        tx = (tb or {}).get('csf_text') or {}
                        vals = []
                        # ★2026-12-31：不再截断前 1500 条（审核实测 azsgt:a001 等后排标签找不到）。
                        for k in keys:
                            s = ' '.join((tx.get(k) or '').split())[:20]
                            vals.append('%s｜%s' % (k, s) if s else k)
                        # 全量 CSF 标签可能上万：同一存档内反复点选时别每次重设整个下拉列表
                        _ck = (id(self.doc), len(vals), tuple(vals[:4]))
                        if (getattr(self, '_csf_vals_key', None) != _ck
                                or len(combo['values'] or ()) != len(vals)):
                            combo['values'] = vals
                            self._csf_vals_key = _ck
                        if isinstance(cur, str) and cur:
                            hit = next((v for v in vals
                                        if v.split('｜')[0] == cur), cur)
                            combo.set(hit)
                        return
                except Exception:
                    _swallow()
                combo['values'] = []
                return
            if ptype == 30:
                # ★2026-12-30：ptype 30 = 路径点编号（17/18/59/63/64/65/66/101）——
                #   源码这些行为拿 `Data.Value` 当路径点号（`Get_Waypoint_Cell(Data.Value)`），
                #   存 +164。下拉 = 本档路径点表。
                try:
                    wps = self.doc.waypoints_save() or {}
                    combo['values'] = ['%d @%s' % (n, cc) for n, cc in sorted(wps.items())]
                    if isinstance(cur, int) and cur in wps:
                        combo.set('%d @%s' % (cur, wps[cur]))
                    elif cur is not None:
                        combo.set(str(cur))
                except Exception:
                    _swallow()
                    combo['values'] = []
                return
            if ptype in (12, 16, 17, 18, 25, 26, 41):
                # ★★§SOV20 / 2026-11-04：这些 ptype 的参数是**游戏列表里的编号**，
                #   地编就是按表下拉、把编号存进存档的：
                #     12 影片(artmd [Movies]) 16 音效(soundmd [SoundList])
                #     17 音乐(thememd [Themes]) 18 语音(evamd [DialogList])
                #     25 动画(rulesmd [Animations]) 26 粒子系统([ParticleSystems])
                #     41 武器/弹头([WeaponTypes] 优先、缺则 [Warheads]，行为 42 用)
                #   ★取文件的活交给 game_tables（散文件 > MIX 数字大优先，自动解密），
                #     玩家不需要先解包 —— 这是玩家 2026-11-04 的硬要求。
                try:
                    from game_tables import arg_choices, arg_label
                    tb = self.doc.game_lists() if self.doc else None
                    vals = arg_choices(tb, ptype)
                    combo['values'] = vals
                    if vals:
                        if isinstance(cur, int):
                            combo.set(arg_label(tb, ptype, cur))
                        return
                except Exception:
                    _swallow()
                combo['values'] = []
                return
            if ptype == 31:
                # ★§SOV16：地编 ptype=31 = 「奖励箱类型」（108 创建工具箱 的参数）。
                #   值实测存在行为对象 +164，不是 +72。
                from fa2_tables import CRATE_TYPES
                vals = ['%d %s' % (k, CRATE_TYPES[k]) for k in sorted(CRATE_TYPES)]
                combo['values'] = vals
                if isinstance(cur, int) and 0 <= cur < len(vals):
                    combo.set(vals[cur])
                return
            if ptype == 43:
                # ★2026-12-31 玩家反馈：行为 55「建立小地图事件」参数下拉为空（地编里叫「雷达事件」）。
                #   ptype=43 候选 0~16 共 17 项（名称抄自 FA2sp.dll 下拉表，范围同 ra2-map-editor）。
                #   主参数存行为对象 +164（实档 SAVE0029 行为 55：v72=0, v164=1/5），路径点另存 +0x58。
                #   框为空时 cur 经 `_parse_arg('')` 得 0 ⇒ 默认显示 `0 - 战斗事件`（与地编默认 0 一致）。
                from fa2_tables import RADAR_EVENT_TYPES
                vals = ['%d - %s' % (k, RADAR_EVENT_TYPES[k]) for k in sorted(RADAR_EVENT_TYPES)]
                combo['values'] = vals
                if isinstance(cur, int):
                    lab = next((s for s in vals if int(s.split()[0]) == cur), None)
                    combo.set(lab or '%d（未知雷达事件类型）' % cur)
                elif vals:
                    combo.set(vals[0])
                return
            if ptype in (20, 36):
                # ★2026-12-31 玩家反馈：行为 134 重置超武冷却时间参数不对（显示「0 美国（玩家）」）。
                #   根因：ptype 20 以前没有这一支 ⇒ 下拉候选清空成 []，而参数框还残留上一个
                #   行为的文本（所属方型自动填的「0 美国（玩家）」）。
                #   正确值 = rules [SuperWeaponTypes] 列表序号（0 起，存对象 +164）。
                from game_tables import superweapon_choices
                vals = superweapon_choices(self.doc.game_lists() if self.doc else None)
                combo['values'] = vals
                if not vals:
                    # 取不到 rules 列表时也别留非数字的旧文字误导玩家
                    try:
                        combo.set(str(self._parse_arg(self.var_acarg.get())))
                    except Exception:
                        combo.set('0')
                elif isinstance(cur, int):
                    lab = next((s for s in vals if int(s.split()[0]) == cur), None)
                    if lab is None:
                        lab = '%d（超武列表无此序号）' % cur
                        combo['values'] = vals + [lab]
                    combo.set(lab)
                else:
                    combo.set(vals[0])
                return
            if ptype == 14:
                # ★§SOV07：触发型（53 允许触发 / 54 禁止触发 / 12 摧毁触发 / 22 强制触发）
                ch = self._trig_choices()
                combo['values'] = [c[0] for c in ch]
                if isinstance(cur, str) and cur:
                    lab = next((l for l, s in ch if s == cur), None)
                    combo.set(lab or ('%s' % cur))
                return
            if ptype == 2:
                # ★★2026-11-09：所属方型 = **地图 [Countries] 的国家序号**
                #   （0 美国 / 7 古巴 / **8 苏俄** / 12 中立 / 13 特殊），不是"玩家恒为 0"。
                #   下拉文字就用 idx 打头，`_parse_arg` 取前导数字 ⇒ 显示什么就写什么。
                #   ★最后一项 `-1 任意所属方` 与 FA2「所属方(Countries注册表)」下拉一致
                #     （玩家 2026-11-09 样本：改成 -1 后"不分国家都能触发"）。
                hs = self.doc.country_order() or []
                vals = ['%d %s%s' % (h['idx'], (h['cn'] or h['short']),
                                     '（玩家）' if h['is_player'] else '')
                        for h in hs]
                vals.append('-1 任意所属方')
                # ★S-11（2026-12-30 源码审核，TActionClass::FindHouseByIndex
                #   src/taction.cpp:2490 / house2.cpp:145）：还有两类源码支持的特殊值：
                #   `8997 (0x2325)` → 触发所属方（trig->Get_House()）；
                #   `4475..4482 (0x117b..0x1182)` → 多人玩家槽 A~H（FindByPlayerAt）。
                #   注意：-2/-3 是 INI 文本层 <random> 标记，FindHouseByIndex 对它们返回 NULL，
                #   不作为行为国家参数推荐。
                extra = [(8997, '触发所属方（同上触发者国家）')] + [
                    (4475 + i, '多人玩家槽 %s' % chr(ord('A') + i)) for i in range(8)]
                vals += ['%d %s' % (k, lab) for k, lab in extra]
                combo['values'] = vals
                if cur is not None:
                    lab = next((v for v, h in zip(vals, hs) if h['idx'] == cur), None)
                    if lab is None and cur == -1:
                        lab = '-1 任意所属方'
                    if lab is None:
                        lab = next((('%d %s' % (k, l)) for k, l in extra if k == cur), None)
                    if lab is None:
                        lab = '%d（表里没这一项）' % cur      # 模型加了阵营：原样显示，别吞掉
                        combo['values'] = vals + [lab]
                    combo.set(lab)
            else:
                combo['values'] = []           # 其它类型：自由填数字
        except Exception:
            combo['values'] = []

    def _default_country_arg(self, var):
        """「所属方型」参数框里那个没意义的 0 → 换成**本档玩家的国家序号**。

        ★2026-11-09：只给"用户手动切换事件/行为类型"这条路用（`reload` / `_ev_pick` 不走，
          免得把已存的值偷偷改掉）。苏俄关里参数 0 = **美国**，留着它写下去就是一条永不触发
          的死触发 —— 01000284「间谍进入科技电厂摧毁铁塔」就是这么废掉的。
        参数不是 0 / -1（说明人家自己填过）就一律不动。
        """
        try:
            cur = self._parse_arg(var.get())
        except Exception:
            cur = 0
        if cur != 0:            # 只兜"还没填过"的 0；-1 = 用户明确选了「任意所属方」，别动
            return
        try:
            pl = next((h for h in (self.doc.country_order() or []) if h['is_player']), None)
        except Exception:
            pl = None
        if pl is not None and pl['idx']:
            var.set(str(pl['idx']))

    def _ev_type_changed(self):
        """用户手动换了事件类型：切到「所属方型」就把参数默认成玩家所属方。"""
        i = self.cb_ev.current()
        if 0 <= i < len(self._ev_keys) and EVENT_TYPES[self._ev_keys[i]][1] == 2:
            self._default_country_arg(self.var_evarg)
        self._ev_hint()

    def _ev_hint(self):
        i = self.cb_ev.current()
        if i < 0:
            self.lbl_evhint.config(text='该触发没有可编辑的事件')
            return
        k = self._ev_keys[i]
        pt = EVENT_TYPES[k][1]
        try:
            cur = self._parse_arg(self.var_evarg.get())
        except Exception:
            cur = None
        self._fill_arg_values(self.cb_evarg, pt, cur)
        if pt == 2:
            hs = self.doc.country_order() or []
            pl = next((h for h in hs if h['is_player']), None)
            t = ('所属方型：参数 = 地图 [Countries] 的国家序号'
                 '（0 美国 / 7 古巴 / 8 苏俄 / 12 中立 / 13 特殊）'
                 '，最后一项 -1 = 任意所属方（不分国家）—— 本档玩家 = %s%s'
                 % ('%d %s' % (pl['idx'], pl['cn']) if pl else '?',
                    '，要"玩家自己"就选它' if pl else ''))
        elif pt == 0:
            t = '没有参数（参数会被忽略）'
        elif pt == 6:
            t = '数值型（秒数 / 金额 / 数量）'
        else:
            t = '参数类型 %d（对象类型 ID）' % pt
        nt = event_note(k) or ''
        self.lbl_evhint.config(text=t + ('　' + nt if nt else ''))

    def apply_event(self):
        """「改选中」：把编辑控件里的类型/参数写到**列表里选中的那条事件**上。

        ★§174：一个触发可以有多条事件（AND）。要再添一条请点「＋添加」——
          以前这里是"改唯一那条"，有了多事件以后必须明确"改哪一条"。
        """
        i = self.cb_ev.current()
        if i < 0 or i >= len(self._ev_keys):
            messagebox.showwarning('提示', '先在左边选一个事件类型', parent=self)
            return
        try:
            arg = self._parse_arg(self.var_evarg.get())
        except ValueError:
            messagebox.showwarning('提示', '参数必须是整数', parent=self)
            return
        t = self._ev_keys[i]
        sel = self.tv_ev.selection()
        if not sel:
            messagebox.showinfo('提示',
                                '先在下面列表里**选中要改的那条事件**。\n\n'
                                '要给触发再添一个条件，请点「＋添加」。', parent=self)
            return
        try:
            row = int(sel[0]) - 1
        except ValueError:
            return
        rows = getattr(self, '_ev_rows', [])
        if not (0 <= row < len(rows)):
            return
        if getattr(self, '_new_mode', False):
            pend = list(getattr(self, '_pending_events', []))
            pend[row] = (t, arg)
            self._pending_events = pend
            self._fill_events()
            self.app.status.set('新建触发：第 %d 条事件 → %s（参数 %d）—— 还没写入存档'
                                % (row + 1, event_name(t), arg))
            return
        key = rows[row].get('key')
        ev = next((e for e in self.doc.events() if e.get('key') == key), None)
        if ev is None:
            messagebox.showinfo('提示', '找不到这条事件对象（存档可能已变化，请点 ↻）',
                                parent=self)
            return
        try:
            self.doc.set_event(ev, etype=t, arg=arg)
        except Exception as e:
            messagebox.showerror('写入失败', str(e), parent=self)
            return
        note = getattr(self.doc, 'time_sync_note', '') or ''
        # ★2026-10-20：缺运行期组件（TagNode/CellTag）⇒ 引擎根本不执行它。
        #   最容易踩的场景：新建的触发本来是「8 任何事件」，改成「13 流逝时间」后就变成"死触发"。
        #   ⇒ 这里**自动补齐**（等价于「修复缺组件触发」那套），并在状态栏说明。
        rep = ''
        try:
            det2 = self.doc.trigger_detail(self._cur)
            if not det2['has_node']:
                inst = self.doc.trigger_inst_off(self._cur)
                if inst is not None:
                    info = self.doc.repair_trigger_runtime(inst)
                    rep = '；已自动补 TagNode/CellTag（帧 %d）' % info['ticks']
                    for w in info.get('warnings') or []:
                        rep += '　⚠ ' + w
        except Exception as e:
            rep = '；⚠ 自动补组件失败：%s' % e
        self.after_change('事件 → %s（参数 %d）%s%s'
                          % (event_name(t), arg, note, rep))

    # ---------------- 行为 ----------------
    # ---- ★§255：行为 80/107（援军 / 超时空援军）的小队 + 路径点 ----
    def _team_choices(self):
        """地图定义的作战小队 `[('01000241  a飞船转圈A', 键), …]`（AI 生成的不列）。"""
        out = []
        try:
            for t in (self.doc.team_types() or []):
                if not t.get('defined', True):
                    continue
                out.append(('%s  %s' % (t['sid'], t['name']), t['key']))
        except Exception:
            _swallow()
        return out

    def _fill_team_values(self, combo, cur_key):
        ch = self._team_choices()
        combo['values'] = [c[0] for c in ch]
        if cur_key:
            for lab, k in ch:
                if k == cur_key:
                    combo.set(lab)
                    break
        return ch

    def _team_key_from_text(self, text):
        """把「参数」框里的文字解析成小队键：`ID 名称` / `ID` / `0x键`。"""
        s = (text or '').strip()
        if not s:
            return None
        for lab, k in self._team_choices():
            if lab == s:
                return k
        try:
            for t in (self.doc.team_types() or []):
                if t['sid'] and t['sid'] in s:
                    return t['key']
        except Exception:
            _swallow()
        if s.lower().startswith('0x'):
            try:
                return int(s, 16)
            except ValueError:
                return None
        return None

    def _set_wp_hint(self, atype):
        """「路径点」这一行的说明文字按行为类型变（108 是箱子落点，不是小队出兵点）。"""
        try:
            # 填充本档路径点候选（值形如 `144 @A`，提交时 `_parse_arg` 只取前导数字 144）；
            # 个别档路径点表解析为空时兜底给 0~99 纯编号，下拉也不落空。
            try:
                wps = self.doc.waypoints_save() or {}
                vals = ['%d @%s' % (n, cc) for n, cc in sorted(wps.items())]
                self.cb_wp['values'] = vals or [str(n) for n in range(100)]
            except Exception:
                self.cb_wp['values'] = [str(n) for n in range(100)]
            if atype == 55:
                # 55 默认路径点就是 0，0 号路径点完全有效，不能套「0 ⇒ 引擎找不到落点」那句
                self.lbl_wp_hint.config(
                    text='（小地图事件刷在哪个路径点：可下拉选本档路径点或直接填编号；'
                         '0 号路径点也是有效位置）')
                if not (self.var_wp.get() or '').strip():
                    self.var_wp.set('0')
            elif atype == self.doc.CRATE_ACTION:
                self.lbl_wp_hint.config(
                    text='（箱子刷到哪个路径点；和地图上编号一致，留空 / 0 ⇒ 箱子不刷）')
            elif (atype in self.doc.WAYPOINT_ACTIONS
                  and not self.doc.is_team_action(atype)):
                # ★2026-11-05：41/48/55/95/109/112/125/128 —— 路径点 = 行为生效的位置
                self.lbl_wp_hint.config(
                    text='（这个行为在哪个路径点生效；填路径点号，留空 / 0 ⇒ 引擎找不到落点）')
            else:
                self.lbl_wp_hint.config(
                    text='（上面的「参数」= 小队，这里 = 刷出来的位置；留空 = 0）')
        except Exception:
            _swallow()

    def _show_wp(self, show):
        try:
            if show:
                if not self.row_wp.winfo_ismapped():
                    self.row_wp.pack(fill='x', pady=(6, 0), before=self.frm_ac_body)
            else:
                self.row_wp.pack_forget()
        except Exception:
            _swallow()

    def _show_tech(self, show, atype=None):
        """「科技类型 / 建筑型号」行只在行为 106 / 125 时出现（同 `_show_wp` 的套路）。

        显示时顺带把候选填进下拉 —— 来源是**规则文件的四个注册表**
        （建筑 / 载具 / 步兵 / 飞机），玩家口径「能建造的建筑 + 能被生产的单位」。
        取不到规则文件就保持空白（框可编辑，手打类型 ID 照样能写）。
        106 标签为「科技类型」，125（将建筑建于…）标签为「建筑型号」（写同一个 +104 槽）。
        """
        try:
            if show:
                if int(atype or 0) == 125:
                    self.lbl_tech.config(text='建筑型号')
                    self.lbl_tech_hint.config(
                        text='（必填：建筑 ID，如 CABHUT / GAPILE → 写行为 +104；'
                             '落点填下方「路径点」；上面「参数」框不用填）')
                else:
                    self.lbl_tech.config(text='科技类型')
                    self.lbl_tech_hint.config(
                        text='（上面「参数」= 等级：0–10 可建造；-1 或大于 10 = 不可建造。'
                             '这里 = 科技类型名，如 AEGIS / GAPILE）')
                if not self.row_tech.winfo_ismapped():
                    self.row_tech.pack(fill='x', pady=(6, 0), before=self.frm_ac_body)
                # 每个存档只填一次（换档按路径失效）；561 个候选，别每次按键都重设
                key = getattr(self.doc, 'path', None) if self.doc else None
                if getattr(self, '_tech_choices_key', None) != key:
                    vals = []
                    try:
                        vals = self.doc.tech_type_choices() if self.doc else []
                    except Exception:
                        vals = []
                    if vals:
                        self.cb_ac_tech['values'] = tuple(vals)
                        self._tech_choices_key = key
            else:
                self.row_tech.pack_forget()
        except Exception:
            _swallow()

    def _show_rect(self, show):
        """「视野矩形」那一行只在行为 40 时出现。"""
        try:
            if show:
                if not self.row_rect.winfo_ismapped():
                    self.row_rect.pack(fill='x', pady=(6, 0), before=self.frm_ac_body)
            else:
                self.row_rect.pack_forget()
        except Exception:
            _swallow()

    def _show_extra(self, show):
        """「附加数值」那一行只在 104/105/129/132 时出现。"""
        try:
            if show:
                if not self.row_extra.winfo_ismapped():
                    self.row_extra.pack(fill='x', pady=(6, 0), before=self.frm_ac_body)
            else:
                self.row_extra.pack_forget()
        except Exception:
            _swallow()

    def _set_extra_mode(self, atype):
        """按行为类型换「附加数值」行的标签与说明；不相关就隐藏。"""
        try:
            t = int(atype)
        except Exception:
            return
        if t == 104:
            self.lbl_extra.config(text='闪烁帧数')
            self.lbl_extra_hint.config(text='（小队闪烁多少游戏帧：15 帧 = 1 秒；写行为 +164）')
            self._show_extra(True)
        elif t == 105:
            self.lbl_extra.config(text='气泡帧号')
            self.lbl_extra_hint.config(
                text='（talkbubl.shp 帧号 0=无 / 1=* / 2=? / 3=!；写行为 +164。「参数」= 作战小队）')
            self._show_extra(True)
        elif t == 129:
            self.lbl_extra.config(text='充能百分比')
            self.lbl_extra_hint.config(
                text='（0–100，写行为 +92 的 Value2；「参数」= 超武编号，写 +164）')
            self._show_extra(True)
        elif t == 132:
            self.lbl_extra.config(text='冷却总时间')
            self.lbl_extra_hint.config(
                text='（写行为 +92 的 Value2；「参数」= 超武编号，写 +164）')
            self._show_extra(True)
        else:
            self._show_extra(False)

    def _trig_from_text(self):
        """从参数框文字里取触发 sid（`01000000 AAAAAA（自己）` → `01000000`）。"""
        t = (self.var_acarg.get() or '').strip()
        if not t:
            return None
        for tok in t.split():
            if len(tok) == 8 and all(c in '0123456789ABCDEFabcdef' for c in tok):
                return tok.upper()
        return None

    def _tech_from_text(self):
        """从「科技类型」框取类型 ID：`AEGIS 神盾巡洋舰` / `AEGIS-神盾巡洋舰` → `AEGIS`。

        下拉候选是「ID 中文名」的写法（地编口径），但存档里那个槽只有 8 字节 ASCII，
        所以写入前必须剥掉中文名。
        """
        t = (self.var_ac_tech.get() or '').strip()
        if not t:
            return ''
        return t.split()[0].split('-')[0].strip().upper()

    def _ac_payload(self, atype):
        """按行为类型算提交用的 `(arg, kwargs)` —— 小队型走小队+路径点，触发型走 trigger。"""
        if atype in ACTION_RECT_TYPES:
            # ★★ 2026-12-30：行为 40「调整玩家视野大小」= 4 个矩形字段（源码 TriggerRect）
            vals = []
            for _nm, _var in (('左(X)', self.var_ac_rx), ('上(Y)', self.var_ac_ry),
                              ('宽(W)', self.var_ac_rw), ('高(H)', self.var_ac_rh)):
                s = (_var.get() or '').strip()
                try:
                    vals.append(int(s) if s else 0)
                except ValueError:
                    raise ValueError('视野矩形的「%s」要填整数（现在是 %r）' % (_nm, s))
            return vals[0], {'rect': tuple(vals)}
        if atype in ACTION_TEXT_TYPES:
            # ★★ 2026-12-30：行为 11/103 的参数是 Text[32]（CSF 标签名，如 azsgt:a001）
            s = (self.var_acarg.get() or '').strip()
            if '｜' in s:
                s = s.split('｜')[0].strip()
            tok = s.split()[0] if s.split() else ''
            if not tok:
                raise ValueError('行为 11/103 要填 CSF 文本标签（如 azsgt:a001 / MISSION:ALL01a）')
            if any(ord(c) > 127 for c in tok):
                raise ValueError('CSF 文本标签只能用 ASCII 字符（%r 不行）' % tok)
            if len(tok.encode('ascii', 'ignore')) > 31:
                raise ValueError('CSF 文本标签太长：源码 Text[32] 最多 31 字符')
            return 0, {'text': tok}
        if atype == 106:
            # ★2026-11-17：106「设置科技等级」= 科技类型（对象 +104，8B ASCII）+ 等级（+164）。
            #   实测 01000000：(+104='AEGIS', +164=5, +72=0)。
            tn = self._tech_from_text()
            if not tn:
                raise ValueError('106「设置科技等级」要先填「科技类型」（如 AEGIS / GAPILE）')
            try:
                lv = self._parse_arg(self.var_acarg.get())
            except ValueError:
                raise ValueError('106 的等级要填整数：0–10 可建造；-1 或大于 10 = 不可建造')
            # ★2026-11-17 玩家口径：**一般 0–10；10 以上或 -1 表示不可建造** ——
            #   所以不能按 0–10 硬限，只挡住比 -1 更小的值。
            if lv < -1:
                raise ValueError('106 的等级不能小于 -1（要"不可建造"就填 -1 或大于 10 的数）')
            return lv, {'tech_name': tn}
        if atype == 125:
            # ★2026-12-31（审核缺陷 2）修复：125 以前落到 WAYPOINT_ACTIONS 分支，只传 waypoint
            #   不传 tech_name ⇒ 写进存档的是空型号。现在型号走「建筑型号」框（+104），
            #   落点走路径点（+0x58），二者缺一不提交。
            tn = self._tech_from_text()
            if not tn:
                raise ValueError('125「将建筑建于…」要先填「建筑型号」（如 CABHUT / GAPILE）')
            raw_wp = (self.var_wp.get() or '').strip()
            if not raw_wp:
                raise ValueError('125「将建筑建于…」要填路径点号（建筑建在那个路径点）')
            try:
                wp = self._parse_arg(raw_wp)
            except ValueError:
                raise ValueError('125 的路径点必须是整数')
            if wp < 0:
                raise ValueError('125 的路径点号不能是负数')
            return 0, {'tech_name': tn, 'waypoint': wp}
        if atype in ACTION_TRIG_TYPES:
            # ★§SOV07：触发型参数写**对象 +100**（实例键），不是通用 +72
            sid = self._trig_from_text()
            if not sid:
                raise ValueError('这条行为的参数是「触发」—— 先在「参数」里选一条'
                                 '（要"禁止自己"就选（自己）那条）')
            return 0, {'trigger': sid}
        if atype in ACTION_TAG_TYPES:
            # ★★§SOV31：标签型（70 摧毁标签）参数写**对象 +96**（标签对象的实例键），
            #   不是 +72/+164 —— 写错位置的表现是"参数恒 0、进游戏什么也不摧毁"。
            sid = self._tag_from_text()
            if not sid:
                raise ValueError('这条行为的参数是「标签」—— 先在「参数」里选一个标签')
            return 0, {'tag': sid}
        if self.doc.is_team_action(atype):
            # ★§283.9：小队型（4 建立 / 5 解散 / 7 援军 / 80 / 107）—— 参数 = 小队键（+0x44）
            tkey = self._team_key_from_text(self.var_acarg.get())
            if not tkey:
                raise ValueError('这条行为的参数是「作战小队」—— 先在「参数」里选一支')
            if atype in ACTION_TEAM_VALUE_TYPES:
                # ★2026-12-30：104 闪烁作战小队 = 小队 + 帧数（+164）；
                #   105 对话气泡 = 小队 + 气泡帧号 1/2/3（+164，源码 `Team` + `Data.Value`）
                _nv = self._parse_arg(self.var_ac_extra.get() or '0')
                if atype == 105 and _nv not in (0, 1, 2, 3):
                    raise ValueError('105 的气泡帧号只能是 0（无气泡）/ 1(*) / 2(?) / 3(!)')
                return _nv, {'team': tkey}
            if atype in self.doc.SPAWN_ACTIONS:
                try:
                    wp = self._parse_arg((self.var_wp.get() or '0').strip())
                except ValueError:
                    raise ValueError('路径点必须是整数')
                return 0, {'team': tkey, 'waypoint': wp}
            return 0, {'team': tkey}
        if atype in ACTION_VALUE2_TYPES:
            # ★2026-12-30：129 设超武充能% / 132 设超武冷却总时间 ——
            #   源码 `Data.Value`（+164）= 超武下标（「参数」框），
            #   `Value2`（+92）= 充能% / 冷却时间（「附加数值」框）。
            _v2 = self._parse_arg(self.var_ac_extra.get() or '0')
            return self._parse_arg(self.var_acarg.get() or '0'), {'value2': _v2}
        if atype == self.doc.CRATE_ACTION:
            # ★★2026-11-05（玩家：箱子要刷到路径点）：奖励箱类型走 +164，路径点走 +0x58
            try:
                wp = self._parse_arg((self.var_wp.get() or '0').strip())
            except ValueError:
                raise ValueError('路径点必须是整数（箱子刷到那个路径点）')
            if wp <= 0:
                raise ValueError('108「创建工具箱」要给路径点：箱子就刷在那个点')
            return self._parse_arg(self.var_acarg.get()), {'waypoint': wp}
        if atype in self.doc.WAYPOINT_ACTIONS:
            # ★★2026-11-05：41/48/55/95/109/112/125/128 —— 路径点同样走 +0x58。
            #   和 108 不同：这里允许留空（写 0），不硬拦（先建行为、后补落点也行）。
            raw = (self.var_wp.get() or '').strip()
            if not raw:
                return self._parse_arg(self.var_acarg.get()), {}
            try:
                wp = self._parse_arg(raw)
            except ValueError:
                raise ValueError('路径点必须是整数（这个行为要在哪个路径点生效）')
            if wp < 0:
                raise ValueError('路径点号不能是负数')
            return self._parse_arg(self.var_acarg.get()), {'waypoint': wp}
        return self._parse_arg(self.var_acarg.get()), {}

    def _ac_type_changed(self):
        """用户手动换了行为类型：切到「所属方型」就把参数默认成玩家所属方。"""
        keys = getattr(self, '_ac_keys', [])
        j = self.cb_ac.current()
        if 0 <= j < len(keys) and ACTION_TYPES[keys[j]][1] == 2:
            self._default_country_arg(self.var_acarg)
        elif 0 <= j < len(keys) and ACTION_TYPES[keys[j]][1] in (20, 36):
            # 切到超武型行为：清掉上一个行为残留的国家/其它文字，默认 0（地编首项 NukeSpecial）
            self.var_acarg.set('0')
        elif 0 <= j < len(keys):
            # ★2026-12-31 通用根治「切行为类型后参数框残留旧类型文字」（139 中断小地图残留国家名等）：
            #   对没有下拉列表、纯手填数值的参数类型，切类型时若当前框里不是纯整数（含国家名/超武名
            #   等旧文本），一律重置为 '0'；纯整数保留。文本/小队/触发/标签等专用控件不动。
            _pt = ACTION_TYPES[keys[j]][1]
            _free_numeric = (_pt not in (2, 3, 12, 13, 14, 16, 17, 18, 20, 25, 26, 30, 31, 36, 38, 39, 41, 43)
                             and keys[j] not in self.doc.WAYPOINT_ACTIONS
                             and keys[j] not in ACTION_RECT_TYPES
                             and keys[j] not in ACTION_TEXT_TYPES
                             and not self.doc.is_team_action(keys[j]))
            if _free_numeric:
                _s = (self.var_acarg.get() or '').strip()
                try:
                    int(_s)
                except ValueError:
                    self.var_acarg.set('0')
        if 0 <= j < len(keys):
            _t = keys[j]
            # ★2026-12-30：切到 40 时矩形框空着就先填 0；104/105/129/132 同理
            if _t in ACTION_RECT_TYPES:
                for _v in (self.var_ac_rx, self.var_ac_ry, self.var_ac_rw, self.var_ac_rh):
                    if not (_v.get() or '').strip():
                        _v.set('0')
            if _t in ACTION_TEAM_VALUE_TYPES or _t in ACTION_VALUE2_TYPES:
                if not (self.var_ac_extra.get() or '').strip():
                    self.var_ac_extra.set('0')
        self._ac_hint()

    def _ac_hint(self):
        nt = ''
        sel = self.tv_ac.focus()
        if sel:
            i = int(sel) - 1
            acts = self._det.get('actions') or []
            if 0 <= i < len(acts):
                nt = action_note(acts[i]['type']) or ''
        if not nt:
            j = self.cb_ac.current()
            if j >= 0:
                nt = action_note(self._ac_keys[j]) or ''
        # 参数下拉：按当前类型的参数类型填（所属方型 ⇒ 阵营顺序）
        try:
            # ★★2026-10-27：以前这里只看**列表里那行**的类型，于是「选中某行 → 在上面的
            #   下拉里改成别的类型」时，参数下拉还停在旧类型的候选上（改 4/7 时看着像
            #   “选不了小队”）。现在：下拉里的类型和行类型不一致 ⇒ 以**下拉**为准。
            k = None
            k_row = None
            sel2 = self.tv_ac.focus()
            acts2 = (self._det or {}).get('actions') or []
            if sel2 and 0 <= int(sel2) - 1 < len(acts2):
                k_row = acts2[int(sel2) - 1]['type']
            k_cb = (self._ac_keys[self.cb_ac.current()]
                    if self.cb_ac.current() >= 0 else None)
            k = k_cb if (k_row is None or k_cb != k_row) else k_row
            if k is None:
                self.lbl_acarg.config(text='参数')
                self._show_rect(False)
                self._show_extra(False)
            if k is not None:
                pt = action_ptype(k)
                # 行为 55 参数 = 雷达事件；ptype 20 超武族参数 = 超级武器；139 = 时间(帧)（同地编标签）
                self.lbl_acarg.config(
                    text='超级武器' if pt in (20, 36) else (
                        '雷达事件' if pt == 43 else ('时间(帧)' if k == 139 else '参数')))
                # ★2026-12-30：按类型显示/隐藏「视野矩形」（40）与「附加数值」（104/105/129/132）
                self._show_rect(k in ACTION_RECT_TYPES)
                self._set_extra_mode(k)
                if self.doc.is_team_action(k):
                    # ★§283.9：小队型（4/5/7/80/107/104/105）的「参数」= 作战小队；
                    #   只有 80/107 另外带一个路径点输入。
                    _ch = self._fill_team_values(
                        self.cb_acarg, self._team_key_from_text(self.var_acarg.get())) or []
                    # ★★2026-11-05：108 创建工具箱 也要路径点（箱子刷到那里）
                    _spawn = k in self.doc.WAYPOINT_ACTIONS
                    self._set_wp_hint(k)
                    self._show_wp(_spawn)
                    self._show_tech(k in (106, 125), k)
                    if k in ACTION_TEAM_VALUE_TYPES:
                        nt = ('小队型 + 数值：参数下拉 = 作战小队（本档 %d 个）；'
                              '下面「%s」= %s（写 +164）'
                              % (len(_ch), '闪烁帧数' if k == 104 else '气泡帧号',
                                 '15 帧 = 1 秒' if k == 104 else '1=* 2=? 3=!')) + \
                             ('　' + nt if nt else '')
                    else:
                        nt = ('小队型：参数下拉 = 作战小队（本档 %d 个）' % len(_ch)) + \
                             ('；「路径点」= 刷出来的位置' if _spawn else '') + \
                             ('　' + nt if nt else '')
                else:
                    try:
                        cur = self._parse_arg(self.var_acarg.get())
                    except Exception:
                        cur = None
                    if pt == 14:                       # ★§SOV07：触发型参数 = 目标 sid
                        cur = self._trig_from_text()
                    elif pt == 38:                     # ★§SOV31：标签型参数 = 标签 sid
                        cur = self._tag_from_text()
                    elif pt == 13:                     # ★2026-12-30：文本型 = CSF 标签名
                        cur = (self.var_acarg.get() or '').strip().split('｜')[0].strip() or None
                    self._fill_arg_values(self.cb_acarg, pt, cur, atype=k)
                    # ★★2026-11-05：108 创建工具箱 在**非小队型**这一支，也要显示「路径点」
                    self._set_wp_hint(k)
                    self._show_wp(k in self.doc.WAYPOINT_ACTIONS)
                    self._show_tech(k in (106, 125), k)
                    if k == 125:
                        nt = ('将建筑建于…：「建筑型号」框必填建筑 ID（写行为 +104，如 CABHUT）；'
                              '「路径点」框填落点路径点号（写 +0x58）；「参数」框对 125 无意义可留空') + \
                             ('　' + nt if nt else '')
                    if pt == 2:
                        _hs = self.doc.country_order() or []
                        _pl = next((h for h in _hs if h['is_player']), None)
                        nt = ('所属方型：参数 = 地图 [Countries] 的国家序号'
                              '（0 美国 / 7 古巴 / 8 苏俄 / 12 中立 13 特殊）；'
                              '-1 = 任意所属方（不分国家）；本档玩家 = %s'
                              % ('%d %s' % (_pl['idx'], _pl['cn']) if _pl else '?')) + \
                             ('　' + nt if nt else '')
                    elif pt == 14:
                        nt = ('触发型：参数 = 目标触发（存档里存在行为对象 +100 的实例键，'
                              '不是 +72）—— 选「自己」就是"这条触发跑完把自己禁掉"') + \
                             ('　' + nt if nt else '')
                    elif pt == 38:
                        # ★★§SOV31：标签型（70 摧毁标签）—— 参数在对象 +96，不是 +72/+164
                        nt = ('标签型：参数 = 目标标签（存在行为对象 +96 的实例键）—— '
                              '执行后这个标签连同挂在它上面的所有触发一起被销毁') + \
                             ('　' + nt if nt else '')
                    elif pt == 3:
                        # ★★§SOV32（2026-11-07）：局部变量型（56/57 设置·清除局部变量）
                        _ch3 = self._var_choices()
                        _n_named = len([1 for l, _i in _ch3 if '未定义' not in l])
                        nt = ('局部变量型：参数 = 引擎索引（0 起），下拉就是「局部变量…」'
                              '窗口里那 99 条清单（有名字的 %d 条，含地图 [VariableNames]）。'
                              'FA2 里选不中不影响执行 —— 引擎只认存档里这个号。'
                              % _n_named) + ('　' + nt if nt else '')
                    elif k == self.doc.CRATE_ACTION:
                        nt = ('创建工具箱：参数 = 奖励箱类型（+164）；下面「路径点」= 箱子刷到哪个点'
                              '（+0x58，和援军/建建筑同一个字段）。路径点留空/为 0 ⇒ 箱子不刷。') + \
                             ('　' + nt if nt else '')
                    elif pt in (25, 26):
                        _tb = self.doc.game_lists() if self.doc else None
                        _n = len((_tb or {}).get('animations' if pt == 25 else 'particle_systems') or {})
                        nt = ('%s：参数 = rulesmd `[%s]` 里的编号（本目录共 %d 项，可下拉选）'
                              % ('动画' if pt == 25 else '粒子系统',
                                 'Animations' if pt == 25 else 'ParticleSystems', _n)) + \
                             ('　' + nt if nt else '')
                    elif pt == 6:
                        if k == 139:
                            # 139 参数单位是帧（源码直接赋给帧计时器 RadarBlackoutTimer），不是秒
                            nt = ('中断小地图（源码 TAction_RADAR_BLACKOUT）：参数 = 持续帧数（存行为 +164），'
                                  '直接赋给雷达中断计时器 RadarBlackoutTimer。单位是帧不是秒：1 秒 = 15 帧'
                                  '（150 = 10 秒，450 = 30 秒）；可下拉选常用帧数或直接手输整数') + \
                                 ('　' + nt if nt else '')
                        else:
                            nt = ('数值型（秒数 / 金额 / 数量）：存在行为对象 +164，不是 +72 —— '
                                  '工具已按类型自动写对位置') + \
                                 ('　' + nt if nt else '')
                    elif pt == 31:
                        nt = ('奖励箱类型（0 大量金钱 / 1 随机单位 / 7 重置黑幕 / '
                              '8 显示全图 / 12 一次核弹 / 17 一片矿 …）'
                              '（实测存在行为对象 +164，不是 +72）') + \
                             ('　' + nt if nt else '')
                    elif k in ACTION_RECT_TYPES:
                        nt = ('视野矩形：4 个整数 = 源码 `TriggerRect`（X/Y/Width/Height，'
                              '行为对象 +72..+87），与地编「拆分」后那 4 格（左/上/宽/高）'
                              '一一对应；改完点「改选中」') + ('　' + nt if nt else '')
                    elif k in ACTION_TEXT_TYPES:
                        nt = ('文本触发：参数 = CSF 文本标签（源码 `Text[32]`，行为对象 +129），'
                              '如 azsgt:a001 / MISSION:ALL01a；下拉是 ra2md.csf 的标签名') + \
                             ('　' + nt if nt else '')
                    elif k in ACTION_VALUE2_TYPES:
                        nt = ('超武：上面「超级武器」= 超武序号（rules `[SuperWeaponTypes]` 列表顺序，'
                              '0 起，存行为 +164）；下面「%s」= 数值（源码 `Value2`，存 +92）'
                              % ('充能百分比 0–100' if k == 129 else '冷却总时间（帧，15 帧=1 秒）')) + \
                             ('　' + nt if nt else '')
                    elif pt == 30:
                        nt = ('路径点编号（存在行为对象 +164，不是 +0x58）：'
                              '引擎拿这个号去查本档路径点表') + ('　' + nt if nt else '')
                    elif pt == 43:
                        nt = ('雷达事件（ptype 43）：上面「参数」= 雷达事件类型 0~16（写行为 +164，'
                              '默认 0 战斗事件；0/3/4 红框、1/2 黄框、5 蓝框）；'
                              '下面「路径点」= 事件刷在哪个路径点（写行为 +0x58，0 号路径点有效）') + \
                             ('　' + nt if nt else '')
                    elif pt in (20, 36):
                        nt = ('超级武器（ptype %d）：参数 = 超武序号（rules `[SuperWeaponTypes]` 列表顺序，'
                              '0 起，存行为 +164）。源码 `house->SuperWeapon` 数组就是按该列表逐个建的，'
                              '下标即列表序号' % pt) + ('　' + nt if nt else '')
        except Exception:
            _swallow()
        # ★2026-10-20：附带「引擎口径」的参数类型（来自地图 [Actions] 真实数据），
        #   避免再拿地编口径的数字去填——两者编号不同（见主文档 §126）。
        try:
            _m = getattr(self.doc, '_map', None)
            if _m is not None and k is not None:
                _pts = (_m.action_param_types() or {}).get(k)
                if _pts:
                    _t = ' / '.join('%d %s' % (x, ENGINE_PTYPE_TEXT.get(x, '?'))
                                    for x in sorted(_pts))
                    nt = ('引擎参数类型：%s' % _t) + ('　' + nt if nt else '')
        except Exception:
            _swallow()
        self.lbl_achint.config(text=nt or '（该行为没有备注）')

    def _ac_pick(self):
        """选中行为行 ⇒ 把它的类型/参数回填到上面两个控件，方便直接改。"""
        self._ac_hint()
        sel = self.tv_ac.focus()
        acts = (self._det or {}).get('actions') or []
        if not sel:
            return
        try:
            a = acts[int(sel) - 1]
        except Exception:
            return
        if a['type'] in getattr(self, '_ac_keys', ()):
            self.cb_ac.current(self._ac_keys.index(a['type']))
        else:
            self.cb_ac.set('%d  %s' % (a['type'], action_name(a['type'])))
        if a['type'] in ACTION_RECT_TYPES:
            # ★★ 2026-12-30：行为 40 —— 回填 4 个矩形字段（左/上/宽/高）
            _r = a.get('rect') or (a.get('arg') or 0, 0, 0, 0)
            self.var_ac_rx.set(str(_r[0]))
            self.var_ac_ry.set(str(_r[1]))
            self.var_ac_rw.set(str(_r[2]))
            self.var_ac_rh.set(str(_r[3]))
            self.var_acarg.set('')
            self.var_wp.set('')
        elif a['type'] in ACTION_TEXT_TYPES:
            # ★★ 2026-12-30：行为 11/103 —— 参数框 = CSF 文本标签（Text[32]）
            self.var_acarg.set(a.get('text') or '')
            self.var_wp.set('')
        elif self.doc.is_team_action(a['type']):
            # ★§283.9：小队型（4/5/7/80/107/104/105）—— 小队键在 +0x44；只有 80/107 有路径点
            self._fill_team_values(self.cb_acarg,
                                   a.get('team') or a.get('team_key') or 0)
            self.var_wp.set(str(a.get('waypoint') or 0)
                            if a['type'] in self.doc.SPAWN_ACTIONS else '')
        elif a['type'] in ACTION_TRIG_TYPES:
            # ★§SOV07：触发型 —— 参数框显示「SID 名字（自己）」，写的是 +100 的实例键
            self.var_acarg.set(self._trig_ref_text(a.get('trigger')))
            self.var_wp.set('')
        elif a['type'] in ACTION_TAG_TYPES:
            # ★★§SOV31：标签型 —— 参数框显示「SID 名字」，写的是 +96 的标签实例键
            self.var_acarg.set(self._tag_ref_text(a.get('tag') or a.get('tag_key')))
            self.var_wp.set('')
        elif a['type'] == self.doc.CRATE_ACTION:
            # ★★2026-11-05：108 创建工具箱 —— 参数框 = 箱子类型，另有「路径点」
            self.var_acarg.set(self.doc._arg_text(action_ptype(a['type']), a['arg']))
            self.var_wp.set(str(a.get('waypoint') or ''))
        elif a['type'] in (106, 125):
            # ★2026-11-17（106）/ 2026-12-31 补（125）：型号回填「科技类型 / 建筑型号」框。
            #   必须在 WAYPOINT_ACTIONS 分支之前 —— 125 也在 WAYPOINT_ACTIONS 里，
            #   以前被那个分支截走，结果参数框回填 arg=0、型号框没填。
            self._show_tech(True, a['type'])   # 先把候选填好，下面才能回填带中文名的那一项
            if a['type'] == 106:
                self.var_acarg.set(str(a['arg']))
            else:
                self.var_acarg.set('')
            _tn = a.get('tech_name') or ''
            if _tn:
                # 回填成下拉里那一项（带中文名），看着跟地编一致
                try:
                    _hit = next((v for v in self.cb_ac_tech.cget('values')
                                 if str(v).split()[0].upper() == _tn.upper()), None)
                except Exception:
                    _hit = None
                _tn = _hit or _tn
            self.var_ac_tech.set(_tn)
            if a['type'] == 125:
                self.var_wp.set(str(a['waypoint']) if a.get('waypoint') is not None else '')
            else:
                self.var_wp.set('')
        elif a['type'] in self.doc.WAYPOINT_ACTIONS:
            # ★★2026-11-05：41/48/55/95/109/112/128 —— 参数照常，另带路径点（+0x58）
            self.var_acarg.set(self.doc._arg_text(action_ptype(a['type']), a['arg']))
            # waypoint=0 也是合法路径点号，显示 '0' 而不是空白
            self.var_wp.set(str(a['waypoint']) if a.get('waypoint') is not None else '')
        else:
            self.var_acarg.set(str(a['arg']))
            self.var_wp.set('')
        # ★2026-12-30：附加数值框回填（104 帧数 / 105 气泡帧号 / 129·132 Value2）
        if a['type'] in ACTION_VALUE2_TYPES:
            self.var_ac_extra.set(str(a.get('value2') or 0))
        elif a['type'] in ACTION_TEAM_VALUE_TYPES:
            self.var_ac_extra.set(str(a.get('arg') or 0))
        else:
            self.var_ac_extra.set('')
        # ★填完再刷一次提示：所属方型会把 "8" 显示成 "8 古巴"，不然下拉看着像空的
        self._ac_hint()

    def _pending_sel(self):
        """新建模式下：返回选中行在待建清单里的下标（没有则 None）。"""
        sel = self.tv_ac.focus()
        try:
            i = int(sel) - 1
        except Exception:
            return None
        return i if 0 <= i < len(getattr(self, '_pending_actions', [])) else None

    def apply_action(self):
        """把**选中那条行为**改成上面选的类型/参数（原地改 8 字节，不增删对象）。"""
        if getattr(self, '_new_mode', False):
            i = self._pending_sel()
            if i is None:
                self.app.status.set('新建触发：先在列表里选一条行为再改')
                return
            j = self.cb_ac.current()
            if j < 0:
                self.app.status.set('新建触发：先选行为类型')
                return
            _t = self._ac_keys[j]
            try:
                arg, kw = self._ac_payload(_t)
            except ValueError as e:
                self.app.status.set(str(e))
                return
            self._pending_actions[i] = dict({'type': _t, 'arg': arg}, **kw)
            self._fill_actions()
            self.app.status.set('新建触发：第 %d 条行为 → %s（%s）'
                                % (i + 1, ACTION_TYPES[_t][0],
                                   self._ac_text(_t, arg, kw.get('team') or 0,
                                                 kw.get('waypoint') or 0,
                                                 kw.get('trigger'), kw.get('tag'))))
            return
        sel = self.tv_ac.focus()
        acts = (self._det or {}).get('actions') or []
        if not sel or not (0 <= int(sel) - 1 < len(acts)):
            messagebox.showinfo('提示', '先在列表里选一条行为，再改上面的类型/参数', parent=self)
            return
        i = self.cb_ac.current()
        if i < 0:
            messagebox.showinfo('提示', '先选行为类型', parent=self)
            return
        _t = self._ac_keys[i]
        try:
            arg, kw = self._ac_payload(_t)
        except ValueError as e:
            messagebox.showwarning('提示', str(e), parent=self)
            return
        a = acts[int(sel) - 1]
        try:
            self.doc.set_action(a, atype=_t, arg=arg, **kw)
        except Exception as e:
            messagebox.showerror('修改失败', str(e), parent=self)
            return
        self.after_change('行为 #%s → %s（%s）'
                          % (sel, ACTION_TYPES[_t][0],
                             self._ac_text(_t, arg, kw.get('team') or 0,
                                           kw.get('waypoint') or 0,
                                           kw.get('trigger'), kw.get('tag'))))

    def add_action(self):
        if getattr(self, '_new_mode', False):
            j = self.cb_ac.current()
            if j < 0:
                # 没选类型就点「添加」：只提示，不弹框（玩家要求）
                self.app.status.set('新建触发：先在「行为类型」里选一个再点「添加」')
                return
            _t = self._ac_keys[j]
            try:
                arg, kw = self._ac_payload(_t)
            except ValueError as e:
                self.app.status.set(str(e))
                return
            self._pending_actions.append(dict({'type': _t, 'arg': arg}, **kw))
            self._fill_actions()
            self.app.status.set('新建触发：已加第 %d 条行为 %s（%s）—— 还没写入存档'
                                % (len(self._pending_actions), ACTION_TYPES[_t][0],
                                   self._ac_text(_t, arg, kw.get('team') or 0,
                                                 kw.get('waypoint') or 0,
                                                 kw.get('trigger'), kw.get('tag'))))
            return
        i = self.cb_ac.current()
        if i < 0 or not self._cur:
            return
        _t = self._ac_keys[i]
        try:
            arg, kw = self._ac_payload(_t)
        except ValueError as e:
            messagebox.showwarning('提示', str(e), parent=self)
            return
        try:
            # ★2026-10-27：插入一条行为要重扫全档记录（本档约 2.5 秒）——
            #   先把光标变忙、状态栏写一句并把界面刷出来，别让玩家以为程序死了。
            self.config(cursor='watch')
            self.app.status.set('正在插入行为…（大档约 2 秒）')
            self.app.update_idletasks()
        except Exception:
            _swallow()
        try:
            self.doc.add_action(self._cur, _t, arg, **kw)
        except Exception as e:
            messagebox.showerror('添加失败', str(e), parent=self)
            return
        finally:
            try:
                self.config(cursor='')
            except Exception:
                _swallow()
        self.after_change('已添加行为：%s（%s）'
                          % (ACTION_TYPES[_t][0],
                             self._ac_text(_t, arg, kw.get('team') or 0,
                                           kw.get('waypoint') or 0,
                                           kw.get('trigger'), kw.get('tag'))))

    def dup_action(self):
        if getattr(self, '_new_mode', False):
            i = self._pending_sel()
            if i is None:
                self.app.status.set('新建触发：先在列表里选一条行为')
                return
            self._pending_actions.insert(i + 1, self._pending_actions[i])
            self._fill_actions()
            self.app.status.set('新建触发：已复制第 %d 条行为' % (i + 1))
            return
        sel = self.tv_ac.focus()
        acts = self._det.get('actions') or []
        if not sel or not (0 <= int(sel) - 1 < len(acts)):
            messagebox.showinfo('提示', '先在列表里选一条行为', parent=self)
            return
        a = acts[int(sel) - 1]
        # ★2026-12-30：复制行为要把**所有参数槽**一起抄（以前只传 type+arg ⇒
        #   40 的矩形 / 11·103 的文本 / 小队 / 路径点 / 触发 / 标签 / 科技名 全丢）
        _t = a['type']
        _arg = a.get('arg') or 0
        _kw = {}
        try:
            if _t in ACTION_RECT_TYPES:
                _kw['rect'] = a.get('rect')
                _arg = 0
            elif _t in ACTION_TEXT_TYPES:
                _kw['text'] = a.get('text') or ''
                _arg = 0
            elif _t in ACTION_TRIG_TYPES:
                _kw['trigger'] = a.get('trigger') or a.get('trigger_key') or 0
            elif _t in ACTION_TAG_TYPES:
                _kw['tag'] = a.get('tag') or a.get('tag_key') or 0
            elif self.doc.is_team_action(_t):
                _kw['team'] = a.get('team') or a.get('team_key') or 0
                if _t in self.doc.SPAWN_ACTIONS:
                    _kw['waypoint'] = a.get('waypoint') or 0
            elif _t in self.doc.WAYPOINT_ACTIONS:
                _kw['waypoint'] = a.get('waypoint') or 0
            if _t in ACTION_TECH_NAME_TYPES and a.get('tech_name'):
                _kw['tech_name'] = a['tech_name']
                if _t == 125:
                    _kw['waypoint'] = a.get('waypoint') or 0
            if _t in ACTION_VALUE2_TYPES:
                _kw['value2'] = a.get('value2') or 0
            self.doc.add_action(self._cur, _t, _arg, **_kw)
        except Exception as e:
            messagebox.showerror('复制失败', str(e), parent=self)
            return
        self.after_change('已复制行为：%s' % a['name'])

    def del_action(self):
        if getattr(self, '_new_mode', False):
            i = self._pending_sel()
            if i is None:
                self.app.status.set('新建触发：先在列表里选一条行为')
                return
            it = self._pending_actions.pop(i)
            t = it['type'] if isinstance(it, dict) else it[0]
            self._fill_actions()
            self.app.status.set('新建触发：已删掉第 %d 条行为（%s）' % (i + 1, action_name(t)))
            return
        sel = self.tv_ac.focus()
        acts = self._det.get('actions') or []
        if not sel or not (0 <= int(sel) - 1 < len(acts)):
            messagebox.showinfo('提示', '先在列表里选一条行为', parent=self)
            return
        a = acts[int(sel) - 1]
        # ★2026-10-20 玩家要求：**最后一条也能删**（删完就是"空触发"，引擎不执行任何动作，
        #   这和新建时"一条行为都不加"是同一种形态，已自检过）。只多问一句。
        tail = ('\n\n⚠ 这是最后一条行为：删完这条触发就没有任何动作了'
                '（相当于空触发，引擎不会做任何事）。') if len(acts) == 1 else ''
        if not messagebox.askyesno('确认删除', '删掉这条行为？\n\n#%s %s（参数 %d）%s'
                                   % (sel, a['name'], a['arg'], tail), parent=self):
            return
        try:
            self.doc.remove_action(self._cur, a['key'])
        except Exception as e:
            messagebox.showerror('删除失败', str(e), parent=self)
            return
        self.after_change('已删除行为：%s' % a['name'])

    # ---------------- 新建 / 复制 / 删除 ----------------
    def _next_new_name(self):
        """下一个可用的「新触发N」名字。"""
        n = 1
        try:
            names = {r.name for r in self.doc.records if r.kind == '触发'}
        except Exception:
            names = set()
        while ('新触发%d' % n) in names:
            n += 1
        return '新触发%d' % n

    def new_trigger(self):
        """点「新建」= **立刻建一条**（不再是"先进表单、再点一次才建"两步走）。

        ★§257 玩家 2026-10-25：「已经点了新建了 写入名字后 再点一次新建才会刷新触发名，
          能不能省略这步」⇒ 取消两段式：
          · 点一下就在存档里建出来（名字取「新触发N」，建完自动选中它）；
          · 之后**改名字是实时的**（见 `_on_name_change`），不用再点「改名」；
          · 事件默认给一条「8 任何事件」，下面随时改/加；行为可以先不加（空触发合法）。

        旧路径（`TriggerEditor(new=True)`，脚本用）仍走"待建清单"：那种情况下
        `_pending_name / _pending_events / _pending_actions` 有值，按清单一次建完。
        """
        if not self.doc:
            messagebox.showwarning('提示', '请先打开一个存档', parent=self)
            return
        events = list(getattr(self, '_pending_events', []) or [])
        acts = list(getattr(self, '_pending_actions', []) or [])
        if not events:
            events = [(8, 0)]          # 默认「8 任何事件」，玩家在下面改
        nm = (getattr(self, '_pending_name', None) or self._next_new_name())[:16]
        et = events[0][0]
        # ★2026-10-20 玩家要求：**没有行为就建一条空触发**（不再硬塞 21 播放语音，
        #   否则还得再加一条才能把它删掉）。actions=None 就是不建行为对象。
        try:
            info = self.doc.create_trigger_multi(
                nm, events, acts or None,
                owner=self.cb_owner.get() if self.cb_owner.get() else None,
                persistence=self.cb_rep.current() if self.cb_rep.current() >= 0 else 0)
        except Exception as e:
            messagebox.showerror('新建失败', str(e), parent=self)
            return
        sid = info['trigger_id']
        warn = list(info.get('warnings') or [])
        self._new_mode = False
        self._pending_name = None
        self._pending_actions = []
        self._pending_events = []
        # ★§158：持久性 1 是计数型，两个坑在"新建"这一步就要提醒。
        #   ★2026-11-05：要用**真正写进去的那个值**（`info['persistence']`）——
        #   core 在"没挂对象"时会把 1 自动降级成 0 并给出说明，
        #   这里若还按下拉框的 1 去提醒，等于对着已修好的结果喊"会永不触发"。
        _per = info.get('persistence')
        if _per is None:
            _per = self.cb_rep.current() if self.cb_rep.current() >= 0 else 0
        if _per == 1:
            if et == 1:
                warn.append('进入事件（1）+ 持久性 1 挂到多个对象上是**已知 BUG**（永不执行）；'
                            '多建筑请改用「每栋持久 0 进入 → 行为 56 设局部变量 + 汇总触发」')
            else:
                warn.append('持久性 1 要挂到对象上才会计数（挂 0 个对象永不触发）；'
                            '新触发还没有挂接对象，建议先留 0')
        msg = ('已新建 %s（%s）· 事件 %d 条（%s）· 行为 %d 条%s'
               % (sid, nm, len(events),
                  '、'.join(event_name(t) for t, _a in events[:3])
                  + ('…' if len(events) > 3 else ''),
                  len(acts),
                  '（空触发 —— 要加行为就在下面「添加」）' if not acts else ''))
        if warn:
            msg += '　⚠ ' + '；'.join(warn)
        self.after_change(msg, new_sid=sid)
        # ★§257：建完把光标丢进名字框并全选 —— 想改名直接打字覆盖，一步都不用多点
        try:
            self.after(60, lambda: (self.ent_name.focus_set(),
                                    self.ent_name.select_range(0, 'end')))
        except Exception:
            _swallow()

    def copy_trigger(self):
        if self._blocked_in_new():
            return
        if not self._cur:
            return
        try:
            info = self.doc.copy_trigger(self._cur)
        except Exception as e:
            messagebox.showerror('复制失败', str(e), parent=self)
            return
        warn = '；'.join(info.get('warnings') or [])
        self.after_change('已复制为 %s（%s）%s'
                          % (info['sid'], info['name'], ('　⚠ ' + warn) if warn else ''),
                          new_sid=info['sid'])

    def del_trigger(self):
        if self._blocked_in_new():
            return
        """删除 = 两个选项：**软删除**（改条件，永不满足，可逆）/ **真删除**（移除对象）。

        ★2026-10-20 玩家方案：软删除只改 8 个字节，安全性高、随时能改回来；
          真删除干净但动字节最多（实例/标签/事件/N 条行为/TagNode/CellTag），
          还要重排后面所有触发的序号 —— 所以默认推荐软删除。
        """
        if not self._cur:
            return
        det = self._det
        if not det.get('editable'):
            messagebox.showwarning('不能删', det.get('note') or '该记录没有运行期实例', parent=self)
            return
        mode = self._ask_delete_mode(det)
        if not mode:
            return
        if mode == 'soft':
            try:
                info = self.doc.soft_disable_trigger(self._cur)
            except Exception as e:
                messagebox.showerror('软删除失败', str(e), parent=self)
                return
            self.after_change('已软删除 %s（%s）：事件 → %s，参数 %s（%s）'
                              % (info['sid'], info['name'], info['mode'],
                                 info['arg'], info['note']))
            return
        if not messagebox.askyesno(
                '⚠ 确认真删除这条触发？',
                '将整条删除：实例 + 标签 + 事件 + %d 条行为 + TagNode/CellTag'
                '（若挂了建筑，会先把建筑的挂接字段清掉），并重排后面所有触发的序号。\n\n'
                '%s　%s\n\n%s'
                '真删除无法撤销 —— 建议先在主窗口「备份存档」。\n\n确定删除吗？'
                % (len(det.get('actions') or []), det['sid'], det['name'],
                   self._link_delete_warning()),
                icon='warning', default='no', parent=self):
            return
        try:
            info = self.doc.remove_trigger(self._cur)
        except Exception as e:
            messagebox.showerror('删除失败', str(e), parent=self)
            return
        msg = ('已真删除触发 %s（%s）：移除 %d 字节（%s）%s'
               % (info['sid'], info['name'], info['bytes_removed'],
                  '、'.join(info['objects']),
                  '，清掉 %d 处建筑挂接' % len(info['detached'])
                  if info['detached'] else ''))
        # ★P0-3：同步告知对被删触发目标引用的清扫结果
        if info.get('refs_swept'):
            msg += ('；已同步清理其它行为里指向本触发的 %d 处目标引用'
                    % info['refs_swept'])
        if info.get('leftover_refs'):
            _nl = sum(len(v) for v in info['leftover_refs'].values())
            msg += ('；⚠ 仍有 %d 处目标引用未清掉，保存前请先执行「清理残留引用」' % _nl)
        # ★§SOV06：链上还有人 ⇒ 说清楚"它没有上级了 / 链头没了只剩孤儿"
        if info.get('spliced'):
            msg += '；链已接上（%d 条上级改指本条的下级）' % len(info['spliced'])
        if info.get('orphans'):
            msg += ('；⚠ 链上 %d 条下级（%s）现在**必失效**（上级没了，自己有没有标签都一样）'
                    % (len(info['orphans']), '、'.join(info['orphans'][:4])
                       + ('…' if len(info['orphans']) > 4 else '')))
        self.after_change(msg)

    def _downstream_note(self, sid=None):
        """「本条失效会连带哪些」的一句话（软/真删除、禁用共用）。"""
        sid = sid or self._cur
        if not sid:
            return ''
        try:
            down = self.doc.trigger_downstream(sid)
            deps = self.doc.trigger_dependents(sid)
        except Exception:
            return ''
        if not down:
            return ''
        txt = ''
        if deps:
            txt += ('\n⚠ 后面还挂 %d 条「没有自己标签」的下级：%s\n'
                    '　 不管软删还是真删，它们都会一起失效。\n'
                    % (len(deps), '、'.join(deps[:5]) + ('…' if len(deps) > 5 else '')))
        if len(down) > len(deps):
            txt += ('　 （另有 %d 条下级有自己的标签，删本条不影响它们）\n'
                    % (len(down) - len(deps)))
        return txt

    def _link_delete_warning(self):
        """真删除前的「链」提醒（§SOV07）：**删/禁上级 ⇒ 下级必失效**（玩家实测）。"""
        try:
            si = self.doc.trigger_seq_info(self._cur)
        except Exception:
            return ''
        chain = si.get('chain') or []
        ups = [x for x in (self.doc.trigger_link_parents().get(self._cur) or [])]
        lines = []
        down = chain[chain.index(self._cur) + 1:] if self._cur in chain else []
        try:
            deps = self.doc.trigger_dependents(self._cur)
        except Exception:
            deps = []
        if deps:
            lines.append('⚠ 后面还挂 %d 条「没有自己标签」的下级：\n'
                         '   %s\n'
                         '   删掉本条，它们就没人驱动了（必失效）。'
                         % (len(deps), '、'.join(deps[:6]) + ('…' if len(deps) > 6 else '')))
        if len(down) > len(deps):
            lines.append('（另有 %d 条下级有自己的标签，删除本条不影响它们）'
                         % (len(down) - len(deps)))
        if down and ups:
            lines.append('本条在链上（上级 %s），删除后上级会自动改指它的下级 %s —— 链不断。'
                         % ('、'.join(ups) or '?',
                            '、'.join(down[:3]) + ('…' if len(down) > 3 else '')))
        return ('\n'.join(lines) + '\n\n') if lines else ''

    def _ask_delete_mode(self, det):
        """让玩家选「软删除 / 真删除 / 取消」，返回 'soft' / 'hard' / None。"""
        dlg = tk.Toplevel(self)
        dlg.title('删除触发 —— 选一种方式')
        dlg.transient(self)
        dlg.resizable(False, False)
        frm = ttk.Frame(dlg, padding=14)
        frm.pack(fill='both', expand=True)
        att = int(det.get('attached') or 0)
        ttk.Label(frm, text='%s　%s' % (det['sid'], det['name']),
                  font=('', 10, 'bold')).pack(anchor='w')
        ttk.Label(
            frm, justify='left', wraplength=560, foreground=ui_theme.T['ink_2'],
            text='\n软删除（推荐·可逆）：一个对象都不删，只把事件改成永不满足 ——\n'
                 '　 · 挂了建筑（本档 %d 栋）或是计时触发 → 「13 流逝时间」+ 参数拉到上限\n'
                 '　　 （16,777,215 秒 ≈ 194 天连续游戏，实际永远到不了）\n'
                 '　 · 没挂建筑 → 「1 进入事件」参数 0，没有东西会"进入"它\n'
                 '　 只改 8 个字节；以后想恢复，把事件类型/参数改回去即可。\n\n'
                 '真删除（干净但不可逆）：实例 + 标签 + 事件 + %d 条行为 + TagNode/CellTag\n'
                 '　 全部移除，还要重排后面所有触发的序号 —— 动字节最多，建议先在主窗口备份。\n'
                 '%s'
                 % (att, len(det.get('actions') or []),
                    self._downstream_note(det.get('sid')))).pack(anchor='w', pady=(8, 12))
        out = {'v': None}

        def pick(v):
            out['v'] = v
            dlg.destroy()
        row = ttk.Frame(frm)
        row.pack(fill='x')
        ttk.Button(row, text='软删除（推荐）', command=lambda: pick('soft')).pack(side='left')
        ttk.Button(row, text='真删除…', command=lambda: pick('hard')).pack(side='left', padx=8)
        ttk.Button(row, text='取消', command=dlg.destroy).pack(side='right')
        dlg.grab_set()
        self.wait_window(dlg)
        return out['v']

    # ---------------- 保存 ----------------
    def save_to_file(self):
        """「💾 保存到文件」——把**整个存档**写盘（§283.9，玩家 2026-10-27 要求）。

        走主窗口「原地保存(自动备份)」同一条路：先弹确认、自动备份到 `_备份存档`、
        文件名过长（GBK>50B，实测会读档报错）会先拦一下。本对话框不重载存档，
        保存后可以继续编辑。
        """
        if not self.doc or not getattr(self.doc, 'path', None):
            messagebox.showwarning('提示', '还没有打开存档', parent=self)
            return
        self.app.save_inplace()

    def save_doc(self):
        """「✔ 保存该触发」——**把这一条触发保存进存档内存**，不是保存整个存档文件。

        · 新建模式：真正 create（事件 + 行为清单一起建），建完切到编辑态；
        · 编辑态：这里的改动本来就是即时写进内存的（改字节/增删对象），
          点这个按钮 = 刷新主窗口 + 明确告诉你"已在内存里，写文件请回主窗口"。
        """
        if getattr(self, '_new_mode', False):
            self.new_trigger()
            return
        if not self._cur:
            return
        self.after_change('触发 %s 的改动已应用（在存档内存里）；'
                          '要写文件请回主窗口点「保存」' % self._cur)

    # ---------------- 统一善后 ----------------
    # ★★§SOV02（2026-11-03 玩家实测）：触发名在存档里是 **52 字节的 GBK 字段**
    #   （`_write_name_at(..., span=52)`，`set_trigger_name` 允许到 51 B）。
    #   这里以前写死 `nm[:16]` —— 按**字符**砍 16 个，于是 'Player_Has_Plant1'
    #   （17 字符）被砍成 'Player_Has_Plant'；而 `_on_name_change` 是**实时写盘**的，
    #   所以玩家只是**用触发编辑器打开一次**，8 条 'Player_Has_Plant1..8' 的尾号
    #   就全被写没了。改成按 GBK 字节数判（超了就不写并提示），绝不静默截断。
    NAME_MAX_BYTES = 51

    def _name_bytes_ok(self, nm):
        """名字能否塞进 52 B 的 GBK 字段（0 < GBK 字节数 ≤ 51）。"""
        try:
            n = len((nm or '').encode('gbk', 'ignore'))
        except Exception:
            return False
        return 0 < n <= self.NAME_MAX_BYTES

    def _on_name_change(self):
        """名字**随输入实时生效**（地编同款，不用再点「改名」）。

        ★§257 玩家 2026-10-25：「写入名字后 再点一次新建才会刷新触发名，能不能省略这步」
          ⇒ 两种情形都做到"打完就是"：
          · 新建模式（旧入口）：实时写 `_pending_name`，点「新建」时就用它；
          · **普通模式（编辑已有触发）：直接改名**（与当前名相同就跳过，
            避免 `reload()` 回填时自己触发一遍写盘）。

        ★★§SOV02：回填时**必须原样保留**（一个字节都别动）—— 以前这里 `nm[:16]`
          会在回填瞬间把长名字截短并立刻写进存档（"打开一次就掉尾号"）。
        """
        nm = (self.var_name.get() or '').strip()
        if not nm:
            return                       # 清空不写（存档里名字不能为空）
        if not self._name_bytes_ok(nm):
            try:
                self.app.status.set(
                    '名字太长：存档里触发名是 52 字节的 GBK 字段（上限 %d 字节，'
                    '约 25 个汉字 / 50 个英文字符）—— 这次**没有写入**' % self.NAME_MAX_BYTES)
            except Exception:
                _swallow()
            return
        if getattr(self, '_new_mode', False):
            self._pending_name = nm
            try:
                self.app.status.set('新建触发名：%s（点「新建」立即创建）' % nm)
            except Exception:
                _swallow()
            return
        cur = getattr(self, '_cur', None)
        if not cur:
            return
        if nm == ((self._det or {}).get('name') or ''):
            return                        # reload 回填的同名，不用写
        try:
            self.doc.set_trigger_name(cur, nm)
            self._det['name'] = nm
            self.app._lists_dirty = True
            self.app.status.set('触发名 → %s（已写进内存，回主窗口「保存」才落盘）' % nm)
        except Exception:
            _swallow()

    def after_change(self, msg, new_sid=None):
        """改完一处后的收尾。

        ★★§256 性能（玩家 2026-10-25：「触发编辑器每点一个操作都会小卡一下」）：
          主窗口那三张列表是**全量重扫**（`refresh_records` 本档 ~2 秒，它要逐条判
          「运行期状态/是否已执行」）。以前每次改一个字段都刷三张表 ⇒ 编辑器里
          点一下卡两秒。现在只**标脏**，关闭编辑器时刷一次；编辑器自己的界面照常立刻刷新。
        """
        try:
            self.app._lists_dirty = True
        except Exception:
            _swallow()
        self.app.status.set(msg + '（尚未保存）')
        self.reload(new_sid or self._cur)

    def destroy(self):
        """关闭窗口时把主窗口那三张列表刷一次（§256：改的过程中只标脏，免得每步卡 2 秒）。"""
        try:
            if getattr(self.app, '_lists_dirty', False):
                self.app._lists_dirty = False
                self.app.refresh_records()
                self.app.refresh_events()
                self.app.refresh_actions()
        except Exception:
            _swallow()
        try:
            tk.Toplevel.destroy(self)
        except Exception:
            _swallow()
