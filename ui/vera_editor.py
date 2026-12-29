# -*- coding: utf-8 -*-
"""VERA20K 存档窗口 —— 阵营金钱可改；对象 / 触发只读。

★★ 为什么单独一个窗口，而不是接进「所属方金钱」那一页
    那一页整套是围着西木 `.SAV` 写的：`doc.plain` 明文 + 固定偏移 + CFB 重建落盘。
    VERA20K 的档是 `VERA20K\\0` + bincode 值流，没有一块能复用；硬塞进去会让
    "保存"那条链路同时管两种容器，风险远大于收益。所以这里独立一个窗口：
    读 → 按类型表走查 → 只改那几个字节 → 校验 → 原子落盘，一条直线。

★★ 三个页签
    · 阵营金钱：**可改**。钱包 / 基准 / 已花三处一起写（只改钱包会让两者对不上）。
    · 对象：只读。`sim.substrate.entities` 里每个实体的类别/类型/阵营/位置/血量。
    · 触发：只读。`sim.trigger_runtime` 的定义 + 存档期的启用/计时/完成数。

★★ 几个刻意的选择
    · 解析放后台线程：85MB 的档走一趟 ~11 秒，主线程冻住会让人以为程序死了；
    · 改值不走查：偏移在读阵营表时就记下了，改 4 字节而已（长度不变）；
    · 保存前必走一遍（`vera_edit.verify`）：走到最后一个字节才许写盘，
      否则宁可报错也不落盘 —— bincode 走错一处，游戏只会给一句"載入遊戲發生錯誤"；
    · 覆盖原档前先写 `.bak`。
"""
try:
    from diag import swallow as _swallow
except Exception:
    try:
        from core.diag import swallow as _swallow
    except Exception:
        def _swallow(*a, **k):
            pass

import os
import queue
import threading
import tkinter as tk

import vera_check
import vera_edit
import vera_occupancy
import vera_read
import vera_snapshot
import vera_trigger
from tkinter import filedialog
from tkinter import messagebox
from tkinter import ttk

from .page_veramap import VeraMapPage

FONT_UI = 'Microsoft YaHei UI'

CAT_TEXT = {'Unit': '载具', 'Infantry': '步兵', 'Structure': '建筑', 'Aircraft': '飞机'}


def _vet_text(v):
    """精英等级：存档里是 f32 0/1/2（`rank_cache` 恒为 255，不用管）。"""
    if v is None:
        return ''
    return '新兵' if abs(v) < 0.5 else ('精兵' if abs(v - 1) < 0.5 else '精英')


class VeraSaveWindow(tk.Toplevel):
    def __init__(self, master, path, env=None, icon_path=None):
        tk.Toplevel.__init__(self, master)
        self.path = path
        self.env = env or {}
        self._orig_size = (env or {}).get('size', 0)
        self.icon_path = icon_path
        self.sess = None
        self.items = []
        self.objects = []
        self.triggers = []
        self.dirty = False
        self._q = queue.Queue()
        self._busy = False
        self.wpn_ready = False
        self._wpn_busy = False
        self.wpn_rows = []

        self.title('VERA20K 存档 · %s' % os.path.basename(path))
        self.configure(bg='#ffffff')
        self.transient(master)
        self.minsize(820, 620)
        self._build()
        if icon_path:
            try:
                self.iconbitmap(icon_path)
            except Exception:
                _swallow()
        self._start_parse()
        self.after(120, self._poll)
        self.protocol('WM_DELETE_WINDOW', self._on_close)

    # ---------------- 界面 ----------------
    def _meta_text(self):
        e = self.env or {}
        if not e:
            return '（信封未解析）'
        sch = vera_snapshot._schema_status(e['layout'])
        return '\n'.join([
            '存档名   %s' % e['description'],
            '地图     %s      大小 %s' % (e['map_name'], vera_snapshot.fmt_size(e['size'])),
            '时间     %s      帧号 %d'
            % (vera_snapshot.timestamp_text(e['save_timestamp']), e['tick']),
            'layout   0x%08X   %s' % (e['layout'], sch),
        ])

    def _build(self):
        hdr = tk.Frame(self, bg='#f4f6f9')
        hdr.pack(fill='x')
        tk.Label(hdr, text='VERA20K 存档', bg='#f4f6f9', fg='#111827',
                 font=(FONT_UI, 12, 'bold')).pack(side='left', padx=14, pady=9)
        tk.Label(hdr, text=os.path.basename(self.path), bg='#f4f6f9', fg='#6b7280',
                 font=(FONT_UI, 9)).pack(side='left', padx=4)

        box = tk.Frame(self, bg='#ffffff')
        box.pack(fill='x', padx=14, pady=(8, 0))
        self.txt = tk.Text(box, height=4, wrap='word', bd=0, bg='#ffffff',
                           fg='#374151', font=('Consolas', 9), padx=0, pady=0)
        self.txt.pack(fill='x')
        self.txt.insert('1.0', self._meta_text())
        self.txt.config(state='disabled')

        namebar = tk.Frame(self, bg='#ffffff')
        namebar.pack(fill='x', padx=14, pady=(6, 0))
        tk.Label(namebar, text='存档名', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_desc = tk.StringVar(value=(self.env or {}).get('description', ''))
        self.ent_desc = tk.Entry(namebar, textvariable=self.var_desc, width=34,
                                 font=(FONT_UI, 9))
        self.ent_desc.pack(side='left', padx=(6, 6))
        self.btn_desc = tk.Button(namebar, text='改名', width=8, command=self._rename,
                                  state='disabled')
        self.btn_desc.pack(side='left')
        tk.Label(namebar, text='  引擎不校验这个字段，改了在「载入游戏」列表里就是新名字',
                 bg='#ffffff', fg='#9ca3af', font=(FONT_UI, 8)).pack(side='left')

        self.nb = ttk.Notebook(self)
        self.nb.pack(fill='both', expand=True, padx=12, pady=(8, 0))
        self.tab_money = tk.Frame(self.nb, bg='#ffffff')
        self.tab_obj = tk.Frame(self.nb, bg='#ffffff')
        self.tab_trig = tk.Frame(self.nb, bg='#ffffff')
        self.nb.add(self.tab_money, text='阵营金钱')
        self.nb.add(self.tab_obj, text='对象')
        self.nb.add(self.tab_trig, text='触发')
        self.tab_team = tk.Frame(self.nb, bg='#ffffff')
        self._build_teams(self.tab_team)
        self.nb.add(self.tab_team, text='作战小队')
        self.tab_link = tk.Frame(self.nb, bg='#ffffff')
        self._build_links(self.tab_link)
        self.nb.add(self.tab_link, text='挂接')
        self.tab_tag = tk.Frame(self.nb, bg='#ffffff')
        self._build_attach_tags(self.tab_tag)
        self.nb.add(self.tab_tag, text='标签挂接')
        self.tab_wpn = tk.Frame(self.nb, bg='#ffffff')
        self._build_weapons(self.tab_wpn)
        self.nb.add(self.tab_wpn, text='武器表')
        # ★地图放最后一个页签：前面的 3/4/5/6 索引被 `_on_tab_changed` 硬编码了，
        #   插在中间会让小队/挂接/标签页签全错位。
        self.tab_map = tk.Frame(self.nb, bg='#ffffff')
        self._map = VeraMapPage(self)
        self._map.build(self.tab_map)
        self.nb.add(self.tab_map, text='地图')
        self.nb.bind('<<NotebookTabChanged>>', self._on_tab_changed)
        self._build_money(self.tab_money)
        self._build_objects(self.tab_obj)
        self._build_triggers(self.tab_trig)

        foot = tk.Frame(self, bg='#ffffff')
        foot.pack(fill='x', padx=14, pady=(6, 12))
        self.lbl_status = tk.Label(foot, text='正在读取…', bg='#ffffff', fg='#6b7280',
                                   font=(FONT_UI, 9), anchor='w')
        self.lbl_status.pack(side='left', fill='x', expand=True)
        tk.Button(foot, text='关闭', width=8, command=self._on_close).pack(side='right')
        self.btn_save = tk.Button(foot, text='保存', width=10, command=self._save,
                                  state='disabled')
        self.btn_save.pack(side='right', padx=6)
        self.btn_saveas = tk.Button(foot, text='另存为…', width=10,
                                    command=self._save_as, state='disabled')
        self.btn_saveas.pack(side='right')

    # ---- 页签 1：阵营金钱 ----
    def _build_money(self, parent):
        tk.Label(parent, text='改的时候「钱包 / 基准 / 已花」三处一起写：基准是下一关继承的起点，'
                              '只改钱包会让两者对不上。结算分不读钱，不动。',
                 bg='#ffffff', fg='#6b7280', font=(FONT_UI, 8), justify='left',
                 wraplength=760).pack(anchor='w', padx=2, pady=(8, 6))
        wrap = tk.Frame(parent, bg='#e5e7eb')
        wrap.pack(fill='both', expand=True, padx=2)
        cols = ('house', 'credits', 'scenario', 'spent', 'score',
                'tech', 'iq', 'ctrl', 'human', 'off')
        self.tree = ttk.Treeview(wrap, columns=cols, show='headings', height=12)
        for c, text, width, anchor in (
                ('house', '阵营', 170, 'w'), ('credits', '钱包', 100, 'e'),
                ('scenario', '基准', 100, 'e'), ('spent', '已花', 80, 'e'),
                ('score', '结算分', 70, 'e'), ('tech', '科技', 56, 'e'),
                ('iq', 'IQ', 60, 'e'), ('ctrl', '玩家控', 62, 'e'),
                ('human', '人', 40, 'e'), ('off', '偏移', 90, 'e')):
            self.tree.heading(c, text=text)
            self.tree.column(c, width=width, anchor=anchor, stretch=(c == 'house'))
        self.tree.pack(fill='both', expand=True, padx=1, pady=1)
        self.tree.bind('<<TreeviewSelect>>', self._on_pick)
        self.tree.bind('<Double-1>', lambda e: self.ent_amt.focus_set())

        bar = tk.Frame(parent, bg='#ffffff')
        bar.pack(fill='x', pady=(8, 6))
        tk.Label(bar, text='金额', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_amt = tk.StringVar()
        self.ent_amt = tk.Entry(bar, textvariable=self.var_amt, width=14,
                                font=('Consolas', 10))
        self.ent_amt.pack(side='left', padx=(6, 6))
        self.ent_amt.bind('<Return>', lambda e: self._apply())
        self.btn_apply = tk.Button(bar, text='改选中阵营', width=12,
                                   command=self._apply, state='disabled')
        self.btn_apply.pack(side='left')
        tk.Button(bar, text='重新解析', width=10,
                  command=self._reload).pack(side='left', padx=8)

        bar2 = tk.Frame(parent, bg='#ffffff')
        bar2.pack(fill='x', pady=(0, 6))
        tk.Label(bar2, text='科技等级', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_tech = tk.StringVar()
        tk.Entry(bar2, textvariable=self.var_tech, width=6,
                 font=('Consolas', 10)).pack(side='left', padx=(4, 8))
        tk.Label(bar2, text='IQ', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_iq = tk.StringVar()
        tk.Entry(bar2, textvariable=self.var_iq, width=7,
                 font=('Consolas', 10)).pack(side='left', padx=(4, 8))
        self.var_ctrl = tk.BooleanVar()
        tk.Checkbutton(bar2, text='玩家控制', variable=self.var_ctrl, bg='#ffffff',
                       font=(FONT_UI, 9)).pack(side='left')
        self.var_human = tk.BooleanVar()
        tk.Checkbutton(bar2, text='人', variable=self.var_human, bg='#ffffff',
                       font=(FONT_UI, 9)).pack(side='left', padx=(6, 8))
        tk.Button(bar2, text='应用这几项', width=11,
                  command=self._apply_house_fields).pack(side='left')

        bar3 = tk.Frame(parent, bg='#ffffff')
        bar3.pack(fill='x', pady=(0, 6))
        tk.Label(bar3, text='可见区域（地图 LocalSize）  左', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_va = {}
        for key, width in (('left', 5), ('top', 5), ('width', 5), ('height', 5)):
            if key != 'left':
                tk.Label(bar3, text=key and ('上' if key == 'top' else ('宽' if key == 'width' else '高')),
                         bg='#ffffff', fg='#374151', font=(FONT_UI, 9)).pack(side='left')
            v = tk.StringVar()
            self.var_va[key] = v
            tk.Entry(bar3, textvariable=v, width=width,
                     font=('Consolas', 10)).pack(side='left', padx=(3, 6))
        tk.Button(bar3, text='改可见区域', width=11,
                  command=self._apply_visible_area).pack(side='left')
        tk.Label(bar3, text='（= 开局摄像机范围；不影响地形）', bg='#ffffff', fg='#9ca3af',
                 font=(FONT_UI, 8)).pack(side='left', padx=6)

    # ---- 页签 4：作战小队（只读）----
    def _build_teams(self, parent):
        tk.Label(parent, text='作战小队是"脚本 + 特遣队 + INI 侧"三张表拼出来的：'
                              '下面一行列出小队，选中后看它的特遣成员与动作脚本。',
                 bg='#ffffff', fg='#6b7280', font=(FONT_UI, 8), justify='left',
                 wraplength=760).pack(anchor='w', padx=2, pady=(8, 6))
        wrap = tk.Frame(parent, bg='#e5e7eb')
        wrap.pack(fill='both', expand=True, padx=2)
        cols = ('name', 'house', 'script', 'tf', 'prio', 'wp', 'max', 'vet', 'flag')
        self.tree_team = ttk.Treeview(wrap, columns=cols, show='headings', height=11)
        for c, text, width, anchor in (
                ('name', '小队', 150, 'w'), ('house', '所属', 90, 'w'),
                ('script', '脚本', 130, 'w'), ('tf', '特遣', 130, 'w'),
                ('prio', '优先级', 60, 'e'), ('wp', '出生点', 60, 'e'),
                ('max', 'Max', 50, 'e'), ('vet', '老兵', 50, 'e'),
                ('flag', '标记', 80, 'w')):
            self.tree_team.heading(c, text=text)
            self.tree_team.column(c, width=width, anchor=anchor,
                                  stretch=(c in ('name', 'script', 'tf')))
        sb = ttk.Scrollbar(wrap, orient='vertical', command=self.tree_team.yview)
        self.tree_team.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.tree_team.pack(fill='both', expand=True, padx=1, pady=1, side='left')
        self.tree_team.bind('<<TreeviewSelect>>', self._on_team_pick)

        bar = tk.Frame(parent, bg='#ffffff')
        bar.pack(fill='x', pady=(6, 0))
        self.lbl_team = tk.Label(bar, text='还没读', bg='#ffffff', fg='#6b7280',
                                 font=(FONT_UI, 9), anchor='w')
        self.lbl_team.pack(side='left', fill='x', expand=True)
        tk.Button(bar, text='刷新', width=7,
                  command=self._reload_teams).pack(side='right')
        ebar = tk.Frame(parent, bg='#ffffff')
        ebar.pack(fill='x', pady=(0, 4))
        self.var_tprio = tk.StringVar()
        self.var_tvet = tk.StringVar()
        self.var_twp = tk.StringVar()
        self.var_tmax = tk.StringVar()
        for label, var, width in (('优先级', self.var_tprio, 5),
                                  ('老兵', self.var_tvet, 4),
                                  ('出生点', self.var_twp, 5),
                                  ('Max', self.var_tmax, 4)):
            tk.Label(ebar, text=label, bg='#ffffff', fg='#374151',
                     font=(FONT_UI, 9)).pack(side='left')
            tk.Entry(ebar, textvariable=var, width=width,
                     font=('Consolas', 10)).pack(side='left', padx=(3, 8))
        tk.Button(ebar, text='应用这几项', width=11,
                  command=self._apply_team).pack(side='left')
        tk.Button(ebar, text='复制这支', width=10,
                  command=self._clone_team).pack(side='left', padx=6)
        tk.Label(ebar, text='（特遣/脚本与原小队共用；复制只加定义）', bg='#ffffff',
                 fg='#9ca3af', font=(FONT_UI, 8)).pack(side='left', padx=4)

        self.txt_team = tk.Text(parent, height=7, wrap='word', bg='#f9fafb',
                                fg='#111827', font=('Consolas', 9), relief='flat')
        self.txt_team.pack(fill='x', padx=2, pady=(4, 6))
        self.txt_team.insert('1.0', '（选中一支小队，这里显示特遣成员与动作脚本）')

    # ---- 页签 5：挂接（乘客 / 进驻）----
    def _build_links(self, parent):
        tk.Label(parent, text='运载工具与它载着的乘客（`passenger_role` 两端：'
                              '乘客 `role=Inside`、运载工具 `cargo.passengers`）。'
                              '「放出来」= 清链接 + 落到车旁的空格。',
                 bg='#ffffff', fg='#6b7280', font=(FONT_UI, 8), justify='left',
                 wraplength=760).pack(anchor='w', padx=2, pady=(8, 6))
        wrap = tk.Frame(parent, bg='#e5e7eb')
        wrap.pack(fill='both', expand=True, padx=2)
        self.tree_link = ttk.Treeview(wrap, columns=('carrier', 'pax'), show='headings',
                                      height=13)
        self.tree_link.heading('carrier', text='运载工具')
        self.tree_link.heading('pax', text='乘客')
        self.tree_link.column('carrier', width=220, anchor='w')
        self.tree_link.column('pax', width=420, anchor='w')
        sb = ttk.Scrollbar(wrap, orient='vertical', command=self.tree_link.yview)
        self.tree_link.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.tree_link.pack(fill='both', expand=True, padx=1, pady=1, side='left')

        bar = tk.Frame(parent, bg='#ffffff')
        bar.pack(fill='x', pady=(6, 6))
        self.lbl_link = tk.Label(bar, text='还没读', bg='#ffffff', fg='#6b7280',
                                 font=(FONT_UI, 9), anchor='w')
        self.lbl_link.pack(side='left', fill='x', expand=True)
        tk.Button(bar, text='放出来（选中乘客）', width=16,
                  command=self._eject_pax).pack(side='right', padx=4)
        tk.Button(bar, text='刷新', width=7,
                  command=self._reload_links).pack(side='right')

    def _reload_links(self):
        if not self.sess:
            return
        try:
            import vera_links
            rows = vera_links.passengers(self.sess)
        except Exception as e:                            # noqa: BLE001
            self.lbl_link.config(text='读不了：%s' % e, fg='#b91c1c')
            return
        self.links = rows
        self.tree_link.delete(*self.tree_link.get_children())
        for i, (cid, ctype, pax) in enumerate(rows):
            self.tree_link.insert('', 'end', iid=str(i),
                                  values=('%s（%d）' % (ctype, cid),
                                          '、'.join('%s（%d）' % (t, p) for p, t in pax)))
        self.lbl_link.config(text=('载着人的运载工具：%d 个' % len(rows)) if rows
                             else '这份档没有乘客（游戏里装员后再来）',
                             fg='#047857' if rows else '#6b7280')

    def _eject_pax(self):
        if not getattr(self, 'links', None):
            self.lbl_link.config(text='没有可卸载的乘客', fg='#b45309')
            return
        sel = self.tree_link.selection()
        if not sel:
            self.lbl_link.config(text='先选一行', fg='#b45309')
            return
        import vera_links
        cid, ctype, pax = self.links[int(sel[0])]
        if not pax:
            return
        name = '%s（%d）' % (pax[0][1], pax[0][0])
        if not messagebox.askyesno('放出来',
                                   '把 %s 从 %s（%d）里放出来？\n\n'
                                   '会清掉两端的挂接，并把它落到车旁的空格。'
                                   % (name, ctype, cid), parent=self):
            return
        try:
            obj = next(o for o in self.objects if o['id'] == pax[0][0])
            r = vera_links.detach(self.sess, obj)
        except Exception as e:                            # noqa: BLE001
            self.lbl_link.config(text='放不出来：%s' % e, fg='#b91c1c')
            return
        self.dirty = True
        self._refresh_all()
        self._reload_links()
        self.lbl_link.config(text='%s 已放到 (%d,%d)；还没写盘'
                             % (name, r['cell'][0], r['cell'][1]), fg='#1d4ed8')

    # ---- 页签 6：标签挂接（对象/小队 → 标签）----
    def _build_attach_tags(self, parent):
        tk.Label(parent, text='谁挂着哪个标签（`trigger_runtime.attachments`）：'
                              '对象型(0) / 小队型(1) → 标签。解挂会整条删掉。',
                 bg='#ffffff', fg='#6b7280', font=(FONT_UI, 8), justify='left',
                 wraplength=760).pack(anchor='w', padx=2, pady=(8, 6))
        wrap = tk.Frame(parent, bg='#e5e7eb')
        wrap.pack(fill='both', expand=True, padx=2)
        self.tree_tag = ttk.Treeview(wrap, columns=('kind', 'id', 'tag'), show='headings',
                                     height=13)
        for c, t, w, a in (('kind', '类型', 90, 'w'), ('id', '对象/小队 ID', 140, 'e'),
                           ('tag', '标签', 160, 'w')):
            self.tree_tag.heading(c, text=t)
            self.tree_tag.column(c, width=w, anchor=a, stretch=(c == 'tag'))
        sb = ttk.Scrollbar(wrap, orient='vertical', command=self.tree_tag.yview)
        self.tree_tag.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.tree_tag.pack(fill='both', expand=True, padx=1, pady=1, side='left')
        bar = tk.Frame(parent, bg='#ffffff')
        bar.pack(fill='x', pady=(6, 6))
        self.lbl_tag = tk.Label(bar, text='还没读', bg='#ffffff', fg='#6b7280',
                                font=(FONT_UI, 9), anchor='w')
        self.lbl_tag.pack(side='left', fill='x', expand=True)
        tk.Button(bar, text='解除挂接', width=10,
                  command=self._detach_tag).pack(side='right', padx=4)
        tk.Button(bar, text='刷新', width=7,
                  command=self._reload_tags).pack(side='right')

    def _reload_tags(self):
        if not self.sess:
            return
        try:
            import vera_tag_attach as vta
            rows = vta.attachments(self.sess)
            cells = vta.cell_tag_count(self.sess)
        except Exception as e:                            # noqa: BLE001
            self.lbl_tag.config(text='读不了：%s' % e, fg='#b91c1c')
            return
        self.att_rows = rows
        self.tree_tag.delete(*self.tree_tag.get_children())
        for i, r in enumerate(rows):
            self.tree_tag.insert('', 'end', iid=str(i), values=(
                '对象' if r['kind'] == 'object' else '小队', r['id'], r['tag_id']))
        self.lbl_tag.config(text='挂接 %d 条；另有单元格标记 %d 条（键是打包索引，暂只读）'
                                 % (len(rows), cells), fg='#047857')

    def _detach_tag(self):
        sel = self.tree_tag.selection()
        if not sel or not getattr(self, 'att_rows', None):
            self.lbl_tag.config(text='先选一条', fg='#b45309')
            return
        r = self.att_rows[int(sel[0])]
        if not messagebox.askyesno('解除挂接',
                                   '解除 %s %d 与标签 %s 的挂接？'
                                   % ('对象' if r['kind'] == 'object' else '小队',
                                      r['id'], r['tag_id']), parent=self):
            return
        try:
            import vera_tag_attach as vta
            vta.detach(self.sess, r)
        except Exception as e:                            # noqa: BLE001
            self.lbl_tag.config(text='解不了：%s' % e, fg='#b91c1c')
            return
        self.dirty = True
        self._reload_tags()
        self.lbl_tag.config(text='已解除 %d → %s；还没写盘' % (r['id'], r['tag_id']),
                            fg='#1d4ed8')

    # ---- 页签 7：武器表 ----
    def _build_weapons(self, parent):
        tk.Label(parent, text='类型表里的武器槽（ProcessedType.weapon_slots）：槽 0/1 就是引擎的 '
                              'Primary / Secondary，精英版单独一组。这是**合并后的规则**，'
                              '改完存盘、进游戏重打就生效，不用动 ini。'
                              '改过之后会把信封的规则摘要置 0（引擎当作「转换过的存档」，'
                              '跳过摘要比对），否则它可能报「rules differs from the saved game」。',
                 bg='#ffffff', fg='#6b7280', font=(FONT_UI, 8), justify='left',
                 wraplength=820).pack(anchor='w', padx=2, pady=(8, 4))

        bar = tk.Frame(parent, bg='#ffffff')
        bar.pack(fill='x', padx=2, pady=(0, 4))
        tk.Label(bar, text='类别', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_wfam = tk.StringVar(value='全部')
        cb = ttk.Combobox(bar, textvariable=self.var_wfam, width=8, state='readonly',
                          values=('全部', '建筑', '载具', '飞机', '步兵'), font=(FONT_UI, 9))
        cb.pack(side='left', padx=(4, 10))
        cb.bind('<<ComboboxSelected>>', lambda _e: self._fill_weapons())
        tk.Label(bar, text='搜索', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_wq = tk.StringVar()
        ent = tk.Entry(bar, textvariable=self.var_wq, width=16, font=('Consolas', 9))
        ent.pack(side='left', padx=(4, 6))
        ent.bind('<KeyRelease>', lambda _e: self._fill_weapons())
        tk.Button(bar, text='编辑…', width=8,
                  command=self._open_weapon_dlg).pack(side='right', padx=4)
        self.btn_wedit = bar.winfo_children()[-1]

        wrap = tk.Frame(parent, bg='#e5e7eb')
        wrap.pack(fill='both', expand=True, padx=2)
        cols = ('name', 'fam', 'p', 's', 'ep', 'es', 'n')
        self.tree_wpn = ttk.Treeview(wrap, columns=cols, show='headings', height=14)
        for c, t, w, a in (('name', '类型', 130, 'w'), ('fam', '类别', 70, 'w'),
                           ('p', '主武器', 130, 'w'), ('s', '副武器', 120, 'w'),
                           ('ep', '精英主', 130, 'w'), ('es', '精英副', 110, 'w'),
                           ('n', '槽数', 60, 'e')):
            self.tree_wpn.heading(c, text=t)
            self.tree_wpn.column(c, width=w, anchor=a,
                                 stretch=(c in ('p', 's', 'ep', 'es')))
        sb = ttk.Scrollbar(wrap, orient='vertical', command=self.tree_wpn.yview)
        self.tree_wpn.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.tree_wpn.pack(fill='both', expand=True, padx=1, pady=1, side='left')
        self.tree_wpn.bind('<Double-1>', lambda _e: self._open_weapon_dlg())
        self.tree_wpn.bind('<<TreeviewSelect>>', self._on_wpn_pick)

        self.lbl_wpn = tk.Label(parent, text='切到这一页才开始读类型表（大档约 5 秒）',
                                bg='#ffffff', fg='#6b7280', font=(FONT_UI, 9),
                                anchor='w')
        self.lbl_wpn.pack(fill='x', padx=2, pady=(6, 4))

    FAM_TEXT = {'Building': '建筑', 'Vehicle': '载具', 'Aircraft': '飞机',
                'Infantry': '步兵'}

    def _reload_weapons(self, force=False):
        """后台读一次类型表（`scan` 有缓存，改完不用重走）。"""
        if not self.sess:
            return
        if self._wpn_busy:
            return
        if self.wpn_ready and not force:
            self._fill_weapons()
            return
        self._wpn_busy = True
        self.lbl_wpn.config(text='正在读类型表（大档约 5 秒）…', fg='#6b7280')
        sess = self.sess

        def work():
            try:
                import vera_weapon as vw
                vw.scan(sess)
                self._q.put(('wpn', sess))
            except Exception as e:                       # noqa: BLE001
                self._q.put(('wpn_err', e))
        threading.Thread(target=work, daemon=True).start()

    def _fill_weapons(self):
        if not self.sess:
            return
        import vera_weapon as vw
        fam = {'建筑': 'Building', '载具': 'Vehicle', '飞机': 'Aircraft',
               '步兵': 'Infantry'}.get(self.var_wfam.get())
        try:
            rows = vw.rows(self.sess, fam, self.var_wq.get())
        except Exception as e:                            # noqa: BLE001
            self.lbl_wpn.config(text='读不了：%s' % e, fg='#b91c1c')
            return
        self.wpn_rows = rows
        self.tree_wpn.delete(*self.tree_wpn.get_children())
        for i, r in enumerate(rows):
            self.tree_wpn.insert('', 'end', iid=str(i), values=(
                r['name'], self.FAM_TEXT.get(r['family'], r['family']),
                r['primary'] or '—', r['secondary'] or '—',
                r['elite_primary'] or '—', r['elite_secondary'] or '—',
                '%d/%d' % (r['n_base'], r['n_elite'])))
        try:
            self.lbl_wpn.config(text=vw.summary(self.sess) + '　｜　表格 %d 行'
                                     % len(rows), fg='#047857')
        except Exception:                                 # noqa: BLE001
            self.lbl_wpn.config(text='表格 %d 行' % len(rows), fg='#047857')

    def _wpn_at(self):
        sel = self.tree_wpn.selection()
        if not sel or not self.wpn_rows:
            return None
        i = int(sel[0])
        return self.wpn_rows[i] if 0 <= i < len(self.wpn_rows) else None

    def _on_wpn_pick(self, _ev=None):
        r = self._wpn_at()
        if not r:
            return
        self.lbl_wpn.config(
            text='%s（%s）主 %s / 副 %s ｜ 精英 %s / %s ｜ turret=%d weapon_count=%d'
                 % (r['name'], self.FAM_TEXT.get(r['family'], r['family']),
                    r['primary'] or '—', r['secondary'] or '—',
                    r['elite_primary'] or '—', r['elite_secondary'] or '—',
                    r['turret'], r['weapon_count']), fg='#374151')

    def _open_weapon_dlg(self):
        r = self._wpn_at()
        if not r:
            self.lbl_wpn.config(text='先选一个类型', fg='#b45309')
            return
        try:
            from weapon_dlg import WeaponDialog
        except Exception:                                 # noqa: BLE001
            from ui.weapon_dlg import WeaponDialog
        dlg = WeaponDialog(self, self.sess, r['row'], on_close=self._wpn_closed,
                           on_change=self._wpn_changed)
        dlg.grab_set()
        return dlg

    def _wpn_changed(self):
        self.dirty = True
        self._fill_weapons()

    def _wpn_closed(self, changed):
        if changed:
            self.dirty = True
            self._fill_weapons()

    def _on_tab_changed(self, _ev=None):
        try:
            cur = self.nb.index(self.nb.select())
        except Exception:                                 # noqa: BLE001
            return
        if cur == 3 and self.sess and not self.tree_team.get_children():
            self._reload_teams()
        if cur == 4 and self.sess and not self.tree_link.get_children():
            self._reload_links()
        if cur == 5 and self.sess and not self.tree_tag.get_children():
            self._reload_tags()
        if cur == 6 and self.sess:
            self._reload_weapons()
        if cur == 7 and self.sess:
            self._map.set_data(self.sess, self.objects)
            if not self._map.ready and not self._map._busy:
                self._map.reload()

    def _reload_teams(self):
        if not self.sess:
            return
        try:
            import vera_teams
            rows = vera_teams.team_types(self.sess)
            t, tf, sc = vera_teams.summary(self.sess)
        except Exception as e:                            # noqa: BLE001
            self.lbl_team.config(text='读不了：%s' % e, fg='#b91c1c')
            return
        self.teams = rows
        self.tree_team.delete(*self.tree_team.get_children())
        for i, r in enumerate(rows):
            flag = ('基防 ' if r.get('base_defense') else '') + \
                   ('自杀 ' if r.get('suicide') else '')
            self.tree_team.insert('', 'end', iid=str(i), values=(
                r['name'], r.get('house') or '', r['script'], r['task_force'],
                r['priority'], r.get('waypoint', ''), r.get('max_teams', ''),
                r.get('veteran', ''), flag.strip()))
        self.lbl_team.config(text='小队 %d / 特遣 %d / 脚本 %d（只读）' % (t, tf, sc),
                             fg='#047857')

    def _team_at(self):
        sel = self.tree_team.selection()
        if not sel or not getattr(self, 'teams', None):
            return None
        return self.teams[int(sel[0])]

    def _apply_team(self):
        r = self._team_at()
        if r is None:
            self.lbl_team.config(text='先选一支小队', fg='#b45309')
            return
        import vera_teams
        try:
            def _int(v):
                t = v.get().strip()
                return int(t) if t else None
            vera_teams.set_team_fields(
                self.sess, r, priority=_int(self.var_tprio),
                veteran=_int(self.var_tvet), waypoint=_int(self.var_twp),
                max_teams=_int(self.var_tmax))
        except Exception as e:                            # noqa: BLE001
            self.lbl_team.config(text='改不了：%s' % e, fg='#b91c1c')
            return
        self.dirty = True
        idx = self.tree_team.selection()[0]
        self._reload_teams()
        if self.tree_team.exists(idx):
            self.tree_team.selection_set(idx)
        self.lbl_team.config(text='已改 %s 的优先级/老兵/出生点/Max；还没写盘' % r['name'],
                             fg='#1d4ed8')

    def _clone_team(self):
        r = self._team_at()
        if r is None:
            self.lbl_team.config(text='先选一支小队', fg='#b45309')
            return
        import vera_teams
        try:
            new = vera_teams.clone_team(self.sess, r)
        except Exception as e:                            # noqa: BLE001
            self.lbl_team.config(text='复制不了：%s' % e, fg='#b91c1c')
            return
        self.dirty = True
        self._reload_teams()
        self.lbl_team.config(text='已复制出新小队 %s；还没写盘' % new['name'], fg='#1d4ed8')

    def _on_team_pick(self, _ev=None):
        sel = self.tree_team.selection()
        if not sel or not getattr(self, 'teams', None):
            return
        import vera_teams
        r = self.teams[int(sel[0])]
        lines = ['小队 %s  特遣 %s  脚本 %s' % (r['name'], r['task_force'], r['script'])]
        members = vera_teams.task_force(self.sess, r['task_force_id'])
        if members:
            # ★ObjectCategory 枚举顺序是 Infantry/Vehicle/Aircraft/Building
            #   （不是 EntityCategory 那套 Unit/Infantry/Structure/Aircraft）
            cat = {0: '步兵', 1: '载具', 2: '飞机', 3: '建筑'}
            lines.append('特遣成员：' + '、'.join(
                '%s ×%d' % (name, cnt) if cat.get(c) is None
                else '%s %s×%d' % (cat.get(c), name, cnt)
                for c, name, cnt in members))
        acts = vera_teams.script_actions(self.sess, r['script_id'])
        if acts:
            lines.append('动作脚本（号, 参数）：' + ' → '.join('%d,%d' % a for a in acts[:14])
                         + (' …共 %d 步' % len(acts) if len(acts) > 14 else ''))
        self.var_tprio.set(str(r.get('priority', '')))
        self.var_tvet.set(str(r.get('veteran', '')))
        self.var_twp.set(str(r.get('waypoint', '')))
        self.var_tmax.set(str(r.get('max_teams', '')))
        self.txt_team.delete('1.0', 'end')
        self.txt_team.insert('1.0', '\n'.join(lines))

    # ---- 页签 2：对象 ----
    def _build_objects(self, parent):
        self.lbl_obj = tk.Label(parent, text='正在解析…', bg='#ffffff', fg='#6b7280',
                                font=(FONT_UI, 9), anchor='w')
        self.lbl_obj.pack(fill='x', padx=2, pady=(8, 6))
        fbar = tk.Frame(parent, bg='#ffffff')
        fbar.pack(fill='x', padx=2, pady=(0, 4))
        tk.Label(fbar, text='筛选', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_q = tk.StringVar()
        e = tk.Entry(fbar, textvariable=self.var_q, width=18, font=(FONT_UI, 9))
        e.pack(side='left', padx=(4, 6))
        e.bind('<Return>', lambda _e: self._apply_filter())
        self.var_qcat = tk.StringVar(value='全部')
        ttk.Combobox(fbar, textvariable=self.var_qcat, width=6, state='readonly',
                     values=['全部', '载具', '步兵', '建筑', '飞机']).pack(side='left')
        tk.Label(fbar, text='  X', bg='#ffffff', fg='#6b7280',
                 font=(FONT_UI, 8)).pack(side='left')
        self.var_qx0, self.var_qx1 = tk.StringVar(), tk.StringVar()
        tk.Entry(fbar, textvariable=self.var_qx0, width=4,
                 font=('Consolas', 9)).pack(side='left', padx=(3, 1))
        tk.Label(fbar, text='..', bg='#ffffff', fg='#6b7280').pack(side='left')
        tk.Entry(fbar, textvariable=self.var_qx1, width=4,
                 font=('Consolas', 9)).pack(side='left', padx=(1, 4))
        tk.Label(fbar, text='Y', bg='#ffffff', fg='#6b7280',
                 font=(FONT_UI, 8)).pack(side='left')
        self.var_qy0, self.var_qy1 = tk.StringVar(), tk.StringVar()
        tk.Entry(fbar, textvariable=self.var_qy0, width=4,
                 font=('Consolas', 9)).pack(side='left', padx=(3, 1))
        tk.Label(fbar, text='..', bg='#ffffff', fg='#6b7280').pack(side='left')
        tk.Entry(fbar, textvariable=self.var_qy1, width=4,
                 font=('Consolas', 9)).pack(side='left', padx=(1, 6))
        tk.Button(fbar, text='筛选', width=6, command=self._apply_filter).pack(side='left')
        tk.Button(fbar, text='清除', width=6, command=self._clear_filter).pack(side='left', padx=4)
        self.lbl_q = tk.Label(fbar, text='', bg='#ffffff', fg='#6b7280',
                              font=(FONT_UI, 8))
        self.lbl_q.pack(side='left', padx=6)

        wrap = tk.Frame(parent, bg='#e5e7eb')
        wrap.pack(fill='both', expand=True, padx=2, pady=(0, 6))
        cols = ('cat', 'type', 'owner', 'pos', 'hp', 'face', 'mis', 'vet', 'frz', 'id')
        self.tree_obj = ttk.Treeview(wrap, columns=cols, show='headings', height=12)
        for c, text, width, anchor in (
                ('cat', '类别', 66, 'w'), ('type', '类型', 150, 'w'),
                ('owner', '阵营', 150, 'w'), ('pos', '位置', 96, 'w'),
                ('hp', '血量', 76, 'e'), ('face', '朝向', 62, 'e'),
                ('mis', '任务', 52, 'e'), ('vet', '精英', 56, 'e'),
                ('frz', '冻', 36, 'e'), ('id', '实体 ID', 84, 'e')):
            self.tree_obj.heading(c, text=text)
            self.tree_obj.column(c, width=width, anchor=anchor,
                                 stretch=(c in ('type', 'owner')))
        sb = ttk.Scrollbar(wrap, orient='vertical', command=self.tree_obj.yview)
        self.tree_obj.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.tree_obj.pack(fill='both', expand=True, padx=1, pady=1, side='left')
        self.tree_obj.bind('<<TreeviewSelect>>', self._on_obj_pick)

        bar = tk.Frame(parent, bg='#ffffff')
        bar.pack(fill='x', pady=(6, 6))
        tk.Label(bar, text='血量', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_hp = tk.StringVar()
        self.ent_hp = tk.Entry(bar, textvariable=self.var_hp, width=9,
                               font=('Consolas', 10))
        self.ent_hp.pack(side='left', padx=(4, 4))
        tk.Button(bar, text='改血量', width=8,
                  command=self._apply_obj_health).pack(side='left')
        tk.Label(bar, text='   所属方', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_owner = tk.StringVar()
        self.cmb_owner = ttk.Combobox(bar, textvariable=self.var_owner, width=18,
                                      state='readonly')
        self.cmb_owner.pack(side='left', padx=(4, 4))
        tk.Button(bar, text='改所属', width=8,
                  command=self._apply_obj_owner).pack(side='left')
        tk.Button(bar, text='批量(同类型)', width=13,
                  command=lambda: self._batch('type')).pack(side='left', padx=(10, 4))
        tk.Button(bar, text='批量(同类别)', width=13,
                  command=lambda: self._batch('cat')).pack(side='left')
        # 第二行半：朝向 / 任务 / 精英 / 冻结
        bar1b = tk.Frame(parent, bg='#ffffff')
        bar1b.pack(fill='x', pady=(0, 6))
        tk.Label(bar1b, text='朝向', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_face = tk.StringVar()
        tk.Entry(bar1b, textvariable=self.var_face, width=7,
                 font=('Consolas', 10)).pack(side='left', padx=(4, 2))
        tk.Label(bar1b, text='(0..65535)', bg='#ffffff', fg='#9ca3af',
                 font=(FONT_UI, 8)).pack(side='left')
        tk.Label(bar1b, text='  任务', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_mis = tk.StringVar()
        tk.Entry(bar1b, textvariable=self.var_mis, width=5,
                 font=('Consolas', 10)).pack(side='left', padx=(4, 2))
        tk.Label(bar1b, text='  精英', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_vet = tk.StringVar()
        ttk.Combobox(bar1b, textvariable=self.var_vet, width=6, state='readonly',
                     values=['0 新兵', '1 精兵', '2 精英']).pack(side='left', padx=(4, 6))
        self.var_frz = tk.BooleanVar()
        tk.Checkbutton(bar1b, text='冻结', variable=self.var_frz, bg='#ffffff',
                       font=(FONT_UI, 9)).pack(side='left')
        tk.Button(bar1b, text='应用', width=7,
                  command=self._apply_obj_fields).pack(side='left', padx=6)

        # 第二行：挪位（只支持 1×1 载具；占用格同步维护）
        bar2 = tk.Frame(parent, bg='#ffffff')
        bar2.pack(fill='x', pady=(0, 6))
        tk.Label(bar2, text='挪到格子', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_rx = tk.StringVar()
        self.var_ry = tk.StringVar()
        tk.Label(bar2, text='X', bg='#ffffff', fg='#6b7280',
                 font=(FONT_UI, 8)).pack(side='left', padx=(4, 2))
        tk.Entry(bar2, textvariable=self.var_rx, width=5,
                 font=('Consolas', 10)).pack(side='left')
        tk.Label(bar2, text='Y', bg='#ffffff', fg='#6b7280',
                 font=(FONT_UI, 8)).pack(side='left', padx=(4, 2))
        tk.Entry(bar2, textvariable=self.var_ry, width=5,
                 font=('Consolas', 10)).pack(side='left')
        tk.Button(bar2, text='挪位', width=8,
                  command=self._move_obj).pack(side='left', padx=6)
        tk.Button(bar2, text='克隆到这', width=9,
                  command=self._clone_obj).pack(side='left')
        tk.Button(bar2, text='删除选中', width=9,
                  command=self._delete_obj).pack(side='left', padx=6)
        tk.Label(bar2, text='  整体平移 dx', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_mdx = tk.StringVar(value='0')
        self.var_mdy = tk.StringVar(value='0')
        tk.Entry(bar2, textvariable=self.var_mdx, width=4,
                 font=('Consolas', 10)).pack(side='left', padx=(3, 2))
        tk.Label(bar2, text='dy', bg='#ffffff', fg='#6b7280',
                 font=(FONT_UI, 8)).pack(side='left')
        tk.Entry(bar2, textvariable=self.var_mdy, width=4,
                 font=('Consolas', 10)).pack(side='left', padx=(3, 4))
        tk.Button(bar2, text='平移选中', width=9,
                  command=self._move_many).pack(side='left')
        tk.Label(bar2, text='载具 1×1、建筑按地基整块平移；目标是空格。步兵/飞机下一步',
                 bg='#ffffff', fg='#9ca3af', font=(FONT_UI, 8)).pack(side='left')

    # ---- 页签 3：触发 ----
    def _build_triggers(self, parent):
        self.lbl_trig = tk.Label(parent, text='正在解析…', bg='#ffffff', fg='#6b7280',
                                 font=(FONT_UI, 9), anchor='w')
        self.lbl_trig.pack(fill='x', padx=2, pady=(8, 6))
        wrap = tk.Frame(parent, bg='#e5e7eb')
        wrap.pack(fill='both', expand=True, padx=2, pady=(0, 6))
        cols = ('id', 'owner', 'state', 'events', 'actions', 'timer', 'done')
        self.tree_trig = ttk.Treeview(wrap, columns=cols, show='headings', height=12)
        for c, text, width, anchor in (
                ('id', '触发 ID', 150, 'w'), ('owner', '所属方', 120, 'w'),
                ('state', '状态', 60, 'w'), ('events', '事件', 210, 'w'),
                ('actions', '动作', 300, 'w'), ('timer', '计时', 90, 'e'),
                ('done', '完成', 60, 'e')):
            self.tree_trig.heading(c, text=text)
            self.tree_trig.column(c, width=width, anchor=anchor,
                                  stretch=(c in ('events', 'actions')))
        sb = ttk.Scrollbar(wrap, orient='vertical', command=self.tree_trig.yview)
        self.tree_trig.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.tree_trig.pack(fill='both', expand=True, padx=1, pady=1, side='left')
        self.tree_trig.bind('<<TreeviewSelect>>', self._on_trig_pick)

        bar = tk.Frame(parent, bg='#ffffff')
        bar.pack(fill='x', pady=(6, 6))
        self.btn_trig_on = tk.Button(bar, text='启用选中', width=10,
                                     command=lambda: self._set_trig_enabled(True),
                                     state='disabled')
        self.btn_trig_on.pack(side='left')
        self.btn_trig_off = tk.Button(bar, text='禁用选中', width=10,
                                      command=lambda: self._set_trig_enabled(False),
                                      state='disabled')
        self.btn_trig_off.pack(side='left', padx=6)
        tk.Button(bar, text='编辑选中…', width=10,
                  command=self._edit_trigger).pack(side='left', padx=6)
        tk.Button(bar, text='复刻选中', width=9,
                  command=self._clone_trigger).pack(side='left')
        tk.Button(bar, text='标签…', width=8,
                  command=self._open_tags).pack(side='left', padx=(6, 0))
        tk.Button(bar, text='路径点…', width=9,
                  command=self._open_waypoints).pack(side='left', padx=(6, 0))
        tk.Button(bar, text='新建标签…', width=10,
                  command=self._new_tag).pack(side='left', padx=(6, 0))
        tk.Button(bar, text='删除触发', width=9,
                  command=self._delete_trigger).pack(side='left', padx=6)
        tk.Label(bar, text='启用/禁用两个位一起改；复刻=连体复制并挂回原标签；'
                           '新建标签=建标签+空触发；标签…里可换链头',
                 bg='#ffffff', fg='#9ca3af', font=(FONT_UI, 8)).pack(side='left', padx=6)

    # ---------------- 解析（后台） ----------------
    def _start_parse(self):
        if self._busy:
            return
        self._busy = True
        self.lbl_status.config(text='正在解析正文（85MB 的档约 11 秒）…', fg='#6b7280')
        path = self.path

        def work():
            try:
                sess = vera_edit.load(path)
                items = vera_edit.houses(sess)
                objs, cats = vera_read.objects(sess)
                trs = vera_read.triggers(sess)
                self._q.put(('ok', sess, items, objs, cats, trs))
            except Exception as e:                       # noqa: BLE001 —— 线程里必须兜住
                self._q.put(('err', e))
                return
            # ★解析已交付，界面已经可用；接着顺手把地图要用的尺寸算好。
            #   `map_dims()` 内部 resolve(['sim','session']) 在 85MB 的档上要 11 秒，
            #   不预热的话玩家第一次点「地图」要干等；放在这条线程里跑，用户无感。
            try:
                import vera_map
                vera_map.terrain_of(sess)
            except Exception:                            # noqa: BLE001
                _swallow()
        threading.Thread(target=work, daemon=True).start()

    def _poll(self):
        try:
            while True:
                msg = self._q.get_nowait()
                if msg[0] == 'ok':
                    self._on_parsed(msg[1], msg[2], msg[3], msg[4], msg[5])
                elif msg[0] == 'err':
                    self._busy = False
                    self.lbl_status.config(text='解析失败：%s' % msg[1], fg='#b91c1c')
                elif msg[0] == 'wpn':
                    self._wpn_busy = False
                    self.wpn_ready = True
                    if msg[1] is self.sess:
                        self._fill_weapons()
                elif msg[0] == 'wpn_err':
                    self._wpn_busy = False
                    self.lbl_wpn.config(text='武器表读不了：%s' % msg[1], fg='#b91c1c')
        except queue.Empty:
            _swallow()
        except Exception as e:                           # 单条坏消息不能让轮询停摆
            self.lbl_status.config(text='消息处理异常：%s' % e, fg='#b91c1c')
        self.after(120, self._poll)

    def _on_parsed(self, sess, items, objs, cats, trs):
        self._busy = False
        self.sess = sess
        self.wpn_ready = False
        self.items = items
        self.objects = objs
        self.triggers = trs
        self._fill_tree()
        self._fill_objects(cats)
        self._fill_triggers()
        self.btn_apply.config(state='normal')
        self.btn_desc.config(state='normal')
        self.btn_trig_on.config(state='normal')
        self.btn_trig_off.config(state='normal')
        self.cmb_owner['values'] = [it['name'] for it in items]
        self.btn_save.config(state='normal')
        self.btn_saveas.config(state='normal')
        self.nb.tab(1, text='对象 (%d)' % len(objs))
        self.nb.tab(2, text='触发 (%d)' % len(trs))
        self.lbl_status.config(
            text='已解析：%d 个阵营 / %d 个对象 / %d 条触发（类型表 %s）'
                 % (len(items), len(objs), len(trs), os.path.basename(sess.schema_path)),
            fg='#047857')
        try:
            va = vera_edit.visible_area(sess) or {}
            for key in ('left', 'top', 'width', 'height'):
                if key in self.var_va:
                    self.var_va[key].set(str(va.get(key, '')))
        except Exception:                                 # noqa: BLE001
            _swallow()
        if items:
            self.tree.selection_set(self.tree.get_children()[0])
            self._on_pick()
        # ★地图页签只是把数据接过来，**不在这里渲染** —— 玩家没点它就不该花那几秒
        try:
            self._map.set_data(sess, objs)
        except Exception:                                 # noqa: BLE001
            _swallow()

    def _fill_tree(self):
        self.tree.delete(*self.tree.get_children())
        for it in self.items:
            self.tree.insert('', 'end', iid=str(it['idx']), values=(
                it['name'], it['credits'], it['scenario_credits'],
                it['spent_credits'], it['score'],
                it.get('tech_level', ''), it.get('current_iq', ''),
                '✓' if it.get('player_control') else '✗',
                '✓' if it.get('is_human') else '✗',
                '0x%X' % it['credits_off']))

    def _obj_match(self, o):
        """筛选条件：关键字（类型/阵营，不区分大小写）+ 类别 + 坐标区间。"""
        q = self.var_q.get().strip().lower()
        if q and q not in str(o.get('type', '')).lower() \
                and q not in str(o.get('owner', '')).lower():
            return False
        cat = self.var_qcat.get()
        if cat and cat != '全部':
            want = {'载具': 'Unit', '步兵': 'Infantry', '建筑': 'Structure',
                    '飞机': 'Aircraft'}[cat]
            if o['cat'] != want:
                return False
        for lo_key, hi_key, val in (('var_qx0', 'var_qx1', o['rx']),
                                    ('var_qy0', 'var_qy1', o['ry'])):
            lo = getattr(self, 'var_qx0' if lo_key == 'var_qx0' else 'var_qy0')
            hi = getattr(self, 'var_qx1' if lo_key == 'var_qx0' else 'var_qy1')
            try:
                if lo.get().strip() and val < int(lo.get()):
                    return False
                if hi.get().strip() and val > int(hi.get()):
                    return False
            except ValueError:
                _swallow()
        return True

    def _apply_filter(self):
        self._fill_objects(getattr(self, '_cats', {}))
        shown = len(self.tree_obj.get_children())
        self.lbl_q.config(text='显示 %d / %d' % (shown, len(self.objects)))

    def _clear_filter(self):
        self.var_q.set('')
        self.var_qcat.set('全部')
        for v in (self.var_qx0, self.var_qx1, self.var_qy0, self.var_qy1):
            v.set('')
        self._fill_objects(getattr(self, '_cats', {}))
        self.lbl_q.config(text='')

    def _fill_objects(self, cats):
        self._cats = cats
        self.tree_obj.delete(*self.tree_obj.get_children())
        for i, o in enumerate(self.objects):
            if not self._obj_match(o):
                continue
            self.tree_obj.insert('', 'end', iid=str(i), values=(
                CAT_TEXT.get(o['cat'], o['cat']), o['type'], o['owner'],
                '(%d,%d)' % (o['rx'], o['ry']), o['health'],
                ('%d°' % round((o.get('facing') or 0) * 360 / 65536)) if o.get('facing') is not None else '',
                o.get('mission', ''), _vet_text(o.get('veterancy')),
                '✓' if o.get('deactivated') else '', o['id']))
        parts = ['%s %d' % (CAT_TEXT.get(k, k), v) for k, v in
                 sorted(cats.items(), key=lambda kv: -kv[1])]
        self.lbl_obj.config(text='共 %d 个对象：%s（血量 / 所属 / 位置可改）'
                            % (len(self.objects), '、'.join(parts) or '无'))

    def _fill_triggers(self):
        self.tree_trig.delete(*self.tree_trig.get_children())
        for i, t in enumerate(self.triggers):
            ev = '；'.join('%s=%s' % (e['name'], e['value']) for e in t['events']) or '（无）'
            ac = '；'.join(a['name'] for a in t['actions']) or '（无）'
            tm = '%d+%d' % t['timer'] if t['timer'] else ''
            self.tree_trig.insert('', 'end', iid=str(i), values=(
                t['id'], t['owner'] or '（地图）',
                '启用' if t['enabled'] else '禁用', ev, ac, tm, t['completed']))
        self.lbl_trig.config(
            text='共 %d 条触发定义（可编辑：选中后点「编辑选中…」/「新建标签…」；'
                 '计时 = 起始帧+时长）' % len(self.triggers))

    def _refresh_all(self):
        """拼接类操作（挪位/克隆/改名）之后，**所有缓存的绝对偏移都失效** —— 整组重读。

        都从当前 `sess.buf` 走，不碰磁盘：houses 0.3s / objects 0.2s / triggers 0.3s。
        不做这一步，接着"改血量"就会按过期偏移写，把数据写到别人身上。
        """
        self.items = vera_edit.houses(self.sess)
        self.objects, cats = vera_read.objects(self.sess)
        self.triggers = vera_read.triggers(self.sess)
        # ★武器表的缓存也是绝对偏移 —— 拼接之后必须作废，否则改武器会写到别处
        try:
            import vera_weapon as vw
            vw._CACHE.clear()
        except Exception:                                 # noqa: BLE001
            _swallow()
        self.wpn_ready = False
        self._fill_tree()
        self._fill_objects(cats)
        self._fill_triggers()
        # ★地图页签里的对象点也是从 `self.objects` 来的 —— 挪位/克隆之后必须重画
        try:
            self._map.set_data(self.sess, self.objects, refresh=True)
        except Exception:                                 # noqa: BLE001
            _swallow()
        self.cmb_owner['values'] = [it['name'] for it in self.items]
        try:
            if self.tree_wpn.get_children():
                self.tree_wpn.delete(*self.tree_wpn.get_children())
                self.wpn_rows = []
                self.lbl_wpn.config(text='对象改过了，切回「武器表」会重新读类型表',
                                    fg='#b45309')
        except Exception:                                 # noqa: BLE001
            _swallow()

    # ---------------- 存档名 ----------------
    def _rename(self):
        if not self.sess:
            return
        text = self.var_desc.get().strip()
        if not text:
            self.lbl_status.config(text='存档名不能空', fg='#b45309')
            return
        try:
            vera_edit.set_description(self.sess, text)
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='改名失败：%s' % e, fg='#b91c1c')
            return
        self.env['description'] = text
        self.env['size'] = len(self.sess.buf)      # 元信息里的"大小"跟着当前字节数走
        self.dirty = True
        self._refresh_all()                        # 改名是变长操作，偏移全变
        self.txt.config(state='normal')
        self.txt.delete('1.0', 'end')
        self.txt.insert('1.0', self._meta_text())
        self.txt.config(state='disabled')
        self.lbl_status.config(
            text='存档名 → %s（长度 %+d 字节，已重走校验）；还没写盘'
                 % (text, len(self.sess.buf) - self._orig_size), fg='#1d4ed8')

    # ---------------- 对象改值 ----------------
    def _obj_at(self):
        sel = self.tree_obj.selection()
        if not sel:
            self.lbl_status.config(text='先在对象表里选一个对象', fg='#b45309')
            return None
        return self.objects[int(sel[0])]

    def _refresh_obj_row(self, i):
        o = self.objects[i]
        self.tree_obj.item(str(i), values=(
            CAT_TEXT.get(o['cat'], o['cat']), o['type'], o['owner'],
            '(%d,%d)' % (o['rx'], o['ry']), o['health'],
            ('%d°' % round((o.get('facing') or 0) * 360 / 65536))
            if o.get('facing') is not None else '',
            o.get('mission', ''), _vet_text(o.get('veterancy')),
            '✓' if o.get('deactivated') else '', o['id']))

    def select_object(self, o):
        """地图页签点中一个对象 → 切到「对象」页签并选中那一行（双向联动的另一半）。

        ★iid 用的是 `self.objects` 里的**全局下标**，不是过滤后的行号 ——
          地图上点到的对象可能被当前筛选条件挡住，那就先清筛选再选。
        """
        if not o:
            return
        try:
            i = self.objects.index(o)
        except ValueError:
            return
        if str(i) not in self.tree_obj.get_children():
            self._clear_filter()
        if str(i) in self.tree_obj.get_children():
            self.tree_obj.selection_set(str(i))
            self.tree_obj.see(str(i))
            self._on_obj_pick()

    def _on_obj_pick(self, _ev=None):
        sel = self.tree_obj.selection()
        if not sel:
            return
        o = self.objects[int(sel[0])]
        self.var_hp.set(str(o['health']))
        self.var_owner.set(o['owner'])
        self.var_rx.set(str(o['rx']))
        self.var_ry.set(str(o['ry']))
        self.var_face.set('' if o.get('facing') is None else str(o['facing']))
        self.var_mis.set('' if o.get('mission') is None else str(o['mission']))
        v = o.get('veterancy')
        self.var_vet.set('' if v is None else
                         ('0 新兵' if abs(v) < 0.5 else '1 精兵' if abs(v - 1) < 0.5 else '2 精英'))
        self.var_frz.set(bool(o.get('deactivated')))

    def _apply_obj_fields(self):
        """改朝向 / 任务 / 精英 / 冻结（定长原地改）。"""
        if not self.sess:
            return
        o = self._obj_at()
        if o is None:
            return
        try:
            face = int(self.var_face.get().strip()) if self.var_face.get().strip() else None
            mis = int(self.var_mis.get().strip()) if self.var_mis.get().strip() else None
            vet = self.var_vet.get().strip()
            vet_v = float(vet[0]) if vet else None
            vera_edit.set_object_field(self.sess, o, facing=face, mission=mis,
                                       veterancy=vet_v,
                                       deactivated=bool(self.var_frz.get()))
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='改不了：%s' % e, fg='#b91c1c')
            return
        self.dirty = True
        self._refresh_obj_row(self.objects.index(o))
        self.lbl_status.config(text='%s：朝向/任务/精英/冻结已改；还没写盘' % o['type'],
                               fg='#1d4ed8')

    def _apply_obj_health(self):
        if not self.sess:
            return
        o = self._obj_at()
        if o is None:
            return
        try:
            hp = int(self.var_hp.get().strip().replace(',', ''), 0)
        except ValueError:
            self.lbl_status.config(text='血量要写整数', fg='#b45309')
            return
        try:
            vera_edit.set_object_health(self.sess, o, hp)
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='改不了：%s' % e, fg='#b91c1c')
            return
        self.dirty = True
        self._refresh_obj_row(self.objects.index(o))
        self.lbl_status.config(text='%s 血量 → %d；还没写盘' % (o['type'], hp),
                               fg='#1d4ed8')

    def _apply_obj_owner(self):
        if not self.sess:
            return
        o = self._obj_at()
        if o is None:
            return
        want = self.var_owner.get().strip()
        house = next((it for it in self.items if it['name'] == want), None)
        if house is None:
            self.lbl_status.config(text='先在下拉里选一个阵营', fg='#b45309')
            return
        try:
            vera_edit.set_object_owner(self.sess, o, house['name_id'])
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='改不了：%s' % e, fg='#b91c1c')
            return
        o['owner'] = house['name']
        self.dirty = True
        self._refresh_obj_row(self.objects.index(o))
        self.lbl_status.config(text='%s 所属方 → %s；还没写盘' % (o['type'], house['name']),
                               fg='#1d4ed8')

    def _batch(self, mode):
        """把「同类型 / 同类别」的对象一起改成上面输入的血量与所属方。

        ★只动定长字段（每对象 8 字节），不碰结构、不碰占用格 —— 和原版编辑器
          的"整类改所属"是同一类操作，风险最低。
        """
        if not self.sess:
            return
        o = self._obj_at()
        if o is None:
            return
        house = next((it for it in self.items if it['name'] == self.var_owner.get().strip()), None)
        try:
            hp = int(self.var_hp.get().strip().replace(',', ''), 0)
        except ValueError:
            self.lbl_status.config(text='血量要写整数', fg='#b45309')
            return
        group = (vera_edit.same_type(self.objects, o) if mode == 'type'
                 else vera_edit.same_cat(self.objects, o))
        label = ('同类型 %s' % o['type']) if mode == 'type' else ('同类别 %s' % CAT_TEXT.get(o['cat'], o['cat']))
        msg = '把 %s 的 %d 个对象全部改成：血量 %d' % (label, len(group), hp)
        if house is not None:
            msg += '、所属方 %s' % house['name']
        msg += '？'
        if not messagebox.askyesno('批量修改', msg, parent=self):
            return
        try:
            vera_edit.batch_health(self.sess, group, hp)
            if house is not None:
                vera_edit.batch_owner(self.sess, group, house['name_id'], house['name'])
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='批量改失败：%s' % e, fg='#b91c1c')
            return
        self.dirty = True
        for i, x in enumerate(self.objects):
            self._refresh_obj_row(i)
        self.lbl_status.config(text='%s 的 %d 个对象已改（还没写盘）' % (label, len(group)),
                               fg='#1d4ed8')

    def _move_obj(self):
        """把选中的载具挪到 (X,Y)。占用格、位掩码、实体坐标三处一起改。"""
        if not self.sess:
            return
        o = self._obj_at()
        if o is None:
            return
        try:
            rx = int(self.var_rx.get().strip())
            ry = int(self.var_ry.get().strip())
        except ValueError:
            self.lbl_status.config(text='X / Y 要写整数格子坐标', fg='#b45309')
            return
        old = (o['rx'], o['ry'])
        try:
            vera_occupancy.move_object(self.sess, o, rx, ry)
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='挪不了：%s' % e, fg='#b91c1c')
            return
        self.dirty = True
        self._refresh_all()
        self.lbl_status.config(text='%s (%d,%d) → (%d,%d)；占用格已同步，还没写盘'
                               % (o['type'], old[0], old[1], rx, ry), fg='#1d4ed8')

    def _clone_obj(self):
        """把选中的载具复制一份到 (X,Y)。entities/logic/display/占位 四处一起补。"""
        if not self.sess:
            return
        o = self._obj_at()
        if o is None:
            return
        try:
            rx = int(self.var_rx.get().strip())
            ry = int(self.var_ry.get().strip())
        except ValueError:
            self.lbl_status.config(text='X / Y 要写整数格子坐标', fg='#b45309')
            return
        try:
            new_id = vera_occupancy.clone_object(self.sess, o, rx, ry)
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='克隆不了：%s' % e, fg='#b91c1c')
            return
        self.dirty = True
        self._refresh_all()
        self.lbl_status.config(text='已克隆 %s → 新实体 %d @(%d,%d)；还没写盘'
                               % (o['type'], new_id, rx, ry), fg='#1d4ed8')

    def _move_many(self):
        """把选中的一批对象整体平移 (dx,dy)：一次拼接改完占位/位掩码/坐标。"""
        if not self.sess:
            return
        sel = self.tree_obj.selection()
        if not sel:
            self.lbl_status.config(text='先在表里选几个对象', fg='#b45309')
            return
        objs = [self.objects[int(i)] for i in sel]
        try:
            dx = int(self.var_mdx.get().strip() or '0')
            dy = int(self.var_mdy.get().strip() or '0')
            n = vera_occupancy.move_many(self.sess, objs, dx, dy)
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='挪不了：%s' % e, fg='#b91c1c')
            return
        self.dirty = True
        self._refresh_all()
        self.lbl_status.config(text='%d 个对象整体平移 (%+d,%+d)；还没写盘' % (n, dx, dy),
                               fg='#1d4ed8')

    def _delete_obj(self):
        """删除选中的对象（可多选）：占位/位掩码/业主槽/logic/display/本体 全拆。

        ★多选时走 `delete_many`：一次拼接把 N 个（连同奴隶）删完，
          不是循环调用（80MB 上逐个删要 8 秒/个）。
        ⚠ 如果它还挂在作战小队、进驻、武器目标里，本工具查不到 —— 载入时引擎可能报
        "引用缺失"。所以默认要确认，并且**先另存为**再进游戏试。
        """
        if not self.sess:
            return
        sel = self.tree_obj.selection()
        if not sel:
            return
        objs = [self.objects[int(i)] for i in sel]
        brief = '\n'.join('· %s（实体 %d）@(%d,%d)'
                          % (o['type'], o['id'], o['rx'], o['ry']) for o in objs[:8])
        if len(objs) > 8:
            brief += '\n… 共 %d 个' % len(objs)
        if not messagebox.askyesno(
                '删除对象',
                '删掉这 %d 个对象？\n\n%s\n\n会拆掉占位登记、位掩码、logic、display 与本体；'
                '带奴隶的会把奴隶一起删。\n'
                '如果它们属于某个作战小队/正在进驻，引擎载入可能报"引用缺失"。'
                % (len(objs), brief), parent=self):
            return
        o = objs[0]
        try:
            ids = vera_occupancy.delete_many(self.sess, objs)
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='删不了：%s' % e, fg='#b91c1c')
            return
        self.dirty = True
        self._refresh_all()
        self.lbl_status.config(
            text='已删除 %d 个对象（含奴隶共 %d 个实体：%s）；还没写盘'
                 % (len(objs), len(ids), '、'.join(str(i) for i in ids[:8])),
            fg='#1d4ed8')

    # ---------------- 触发改值 ----------------
    def _on_trig_pick(self, _ev=None):
        return

    def _set_trig_enabled(self, on):
        if not self.sess:
            return
        sel = self.tree_trig.selection()
        if not sel:
            self.lbl_status.config(text='先在触发表里选一条', fg='#b45309')
            return
        t = self.triggers[int(sel[0])]
        try:
            vera_edit.set_trigger_enabled(self.sess, t, on)
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='改不了：%s' % e, fg='#b91c1c')
            return
        self.dirty = True
        ev = '；'.join('%s=%s' % (e['name'], e['value']) for e in t['events']) or '（无）'
        ac = '；'.join(a['name'] for a in t['actions']) or '（无）'
        tm = '%d+%d' % t['timer'] if t['timer'] else ''
        self.tree_trig.item(str(t['index']), values=(
            t['id'], t['owner'] or '（地图）', '启用' if on else '禁用',
            ev, ac, tm, t['completed']))
        self.lbl_status.config(text='%s → %s；还没写盘' % (t['id'], '启用' if on else '禁用'),
                               fg='#1d4ed8')

    def _clone_trigger(self):
        """复刻选中触发：定义/状态/顺序/标签挂接 五处一起补，默认禁用。"""
        if not self.sess:
            return
        sel = self.tree_trig.selection()
        if not sel:
            self.lbl_status.config(text='先在触发表里选一条', fg='#b45309')
            return
        t = self.triggers[int(sel[0])]
        try:
            idx, nid = vera_trigger.clone_trigger(self.sess, t['id'])
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='复刻不了：%s' % e, fg='#b91c1c')
            return
        self.dirty = True
        self._refresh_all()
        self.lbl_status.config(text='已复刻 %s → %s（下标 %d，禁用）；还没写盘'
                               % (t['id'], nid, idx), fg='#1d4ed8')

    def _new_tag(self):
        """新建标签 + 一条空触发（之后在「编辑选中…」里给它加事件/动作）。"""
        if not self.sess:
            return
        try:
            from ui.trigger_ve import _NewTagDialog
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='对话框打不开：%s' % e, fg='#b91c1c')
            return
        dlg = _NewTagDialog(self, self.sess)
        self.wait_window(dlg)
        if not dlg.result:
            return
        self.lbl_status.config(text='正在写入（大档要十几秒）…', fg='#6b7280')
        self.update_idletasks()
        try:
            r = vera_trigger.create_tag(self.sess, **dlg.result)
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='建不了：%s' % e, fg='#b91c1c')
            return
        self.dirty = True
        self._refresh_all()
        sub = next((t for t in self.triggers if t['id'] == r['trigger_id']), None)
        if sub is not None:
            try:
                self.tree_trig.selection_set(str(sub['index']))
                self.tree_trig.see(str(sub['index']))
            except Exception:                             # noqa: BLE001
                _swallow()
        self.lbl_status.config(
            text='已新建标签 %s（触发 %s）：选中它点「编辑选中…」加事件；'
                 '空触发不会被轮询，加了事件保存时会自动登记；还没写盘'
                 % (r['tag_id'], r['trigger_id']), fg='#1d4ed8')

    def _edit_trigger(self):
        """打开触发器编辑窗（事件/动作的增删改）。"""
        if not self.sess:
            return
        sel = self.tree_trig.selection()
        if not sel:
            self.lbl_status.config(text='先在触发表里选一条', fg='#b45309')
            return
        t = self.triggers[int(sel[0])]
        try:
            from ui.trigger_ve import VeraTriggerWindow
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='编辑器打不开：%s' % e, fg='#b91c1c')
            return

        def done(changed):
            if changed:
                self.dirty = True
                self._refresh_all()
                self.lbl_status.config(text='触发已改动；还没写盘', fg='#1d4ed8')
        win = VeraTriggerWindow(self, self.sess, t['id'], on_close=done)
        try:
            win.geometry('+%d+%d' % (self.winfo_rootx() + 80, self.winfo_rooty() + 60))
        except Exception:
            _swallow()

    def _open_waypoints(self):
        """路径点表（`session.waypoints`，**存在存档里**，不是地图）。"""
        if not self.sess:
            return
        try:
            from ui.waypoint_dlg import WaypointDialog
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='路径点窗打不开：%s' % e, fg='#b91c1c')
            return

        def done(changed):
            if changed:
                self.dirty = True
                self._refresh_all()
                self.lbl_status.config(text='路径点已改；还没写盘', fg='#1d4ed8')
        win = WaypointDialog(self, self.sess, on_close=done)
        try:
            win.geometry('+%d+%d' % (self.winfo_rootx() + 90, self.winfo_rooty() + 70))
        except Exception:
            _swallow()

    def _open_tags(self):
        """标签列表：改名字 / repeat / 设主触发（可以跨链，见 TagsDialog）。"""
        if not self.sess:
            return
        try:
            from ui.trigger_ve import TagsDialog
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='标签窗打不开：%s' % e, fg='#b91c1c')
            return

        def done(changed):
            if changed:
                self.dirty = True
                self._refresh_all()
                self.lbl_status.config(text='标签已改；还没写盘', fg='#1d4ed8')
        win = TagsDialog(self, self.sess, on_close=done)
        try:
            win.geometry('+%d+%d' % (self.winfo_rootx() + 90, self.winfo_rooty() + 70))
        except Exception:
            _swallow()

    def _delete_trigger(self):
        """删除选中触发（定义/状态/顺序/挂接/链指针全收拾）。"""
        if not self.sess:
            return
        sel = self.tree_trig.selection()
        if not sel:
            self.lbl_status.config(text='先在触发表里选一条', fg='#b45309')
            return
        t = self.triggers[int(sel[0])]
        if not messagebox.askyesno(
                '删除触发',
                '删掉触发 %s？\n\n会同时收拾：定义表、状态表、遍历顺序、标签挂接、linked 链。'
                % t['id'], parent=self):
            return
        try:
            vera_trigger.delete_trigger(self.sess, t['index'])
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='删不了：%s' % e, fg='#b91c1c')
            return
        self.dirty = True
        self._refresh_all()
        self.lbl_status.config(text='已删除触发 %s；还没写盘' % t['id'], fg='#1d4ed8')

    def _apply_house_fields(self):
        """改选中的科技等级 / IQ / 玩家控制 / 人机（都是定长原地改）。"""
        if not self.sess:
            return
        idx = self._house_at()
        if idx is None:
            return
        item = next((it for it in self.items if it['idx'] == idx), None)
        if item is None:
            return
        try:
            tech = int(self.var_tech.get().strip()) if self.var_tech.get().strip() else None
            iq = int(self.var_iq.get().strip()) if self.var_iq.get().strip() else None
            vera_edit.set_house_fields(self.sess, item, tech_level=tech, iq=iq,
                                       player_control=bool(self.var_ctrl.get()),
                                       is_human=bool(self.var_human.get()))
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='改不了：%s' % e, fg='#b91c1c')
            return
        self.dirty = True
        self.items = vera_edit.houses(self.sess)
        self._fill_tree()
        if self.tree.exists(str(idx)):
            self.tree.selection_set(str(idx))
        self.lbl_status.config(text='%s：科技/IQ/控制位已改；还没写盘' % item['name'],
                               fg='#1d4ed8')

    def _apply_visible_area(self):
        """改可见区域（`playfield_bounds` 的 左/上/宽/高）。"""
        if not self.sess:
            return
        try:
            want = {}
            for key in ('left', 'top', 'width', 'height'):
                txt = self.var_va[key].get().strip()
                if txt:
                    want[key] = int(txt)
            vera_edit.set_visible_area(self.sess, **want)
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='改不了：%s' % e, fg='#b91c1c')
            return
        self.dirty = True
        va = vera_edit.visible_area(self.sess) or {}
        self.lbl_status.config(
            text='可见区域 → 左%s 上%s 宽%s 高%s；还没写盘'
            % (va.get('left'), va.get('top'), va.get('width'), va.get('height')),
            fg='#1d4ed8')

    # ---------------- 阵营改值 ----------------
    def _on_pick(self, _ev=None):
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        for it in self.items:
            if it['idx'] == idx:
                self.var_amt.set(str(it['credits']))
                self.var_tech.set(str(it.get('tech_level', '')))
                self.var_iq.set(str(it.get('current_iq', '')))
                self.var_ctrl.set(bool(it.get('player_control')))
                self.var_human.set(bool(it.get('is_human')))
                break

    def _house_at(self):
        """当前选中的阵营 idx（没有选中返回 None）。"""
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def _apply(self):
        if not self.sess:
            return
        sel = self.tree.selection()
        if not sel:
            self.lbl_status.config(text='先在上面选一个阵营', fg='#b45309')
            return
        idx = int(sel[0])
        item = next((it for it in self.items if it['idx'] == idx), None)
        if item is None:
            return
        try:
            amount = int(self.var_amt.get().strip().replace(',', ''), 0)
        except ValueError:
            self.lbl_status.config(text='金额要写整数（也认 0x 开头的十六进制）', fg='#b45309')
            return
        try:
            _buf, changes = vera_edit.patch_money(self.sess, item, amount)
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='改不了：%s' % e, fg='#b91c1c')
            return
        self.dirty = True
        self.tree.item(str(idx), values=(item['name'], item['credits'],
                                         item['scenario_credits'],
                                         item['spent_credits'], item['score'],
                                         '0x%X' % item['credits_off']))
        self.lbl_status.config(
            text='%s：钱包 %s → %s（基准同步、已花 0）；还没写盘'
                 % (item['name'], changes[0][1], changes[0][2]), fg='#1d4ed8')

    def _reload(self):
        if self._busy:
            return
        if self.dirty and not messagebox.askyesno(
                '重新解析', '还没保存的改动会丢掉，继续？', parent=self):
            return
        self.sess = None
        self.items = []
        self.objects = []
        self.triggers = []
        self.dirty = False
        self.tree.delete(*self.tree.get_children())
        self.tree_obj.delete(*self.tree_obj.get_children())
        self.tree_trig.delete(*self.tree_trig.get_children())
        self._start_parse()

    # ---------------- 保存 ----------------
    def _verify_then_write(self, target, backup):
        """先整份走一遍，走到尾才写。走不通就一个字都不写。"""
        try:
            end = vera_edit.verify(self.sess.schema, self.sess.buf)
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='校验没通过，未写盘：%s' % e, fg='#b91c1c')
            return
        if end != len(self.sess.buf):
            self.lbl_status.config(
                text='校验没通过（%d / %d 字节），未写盘' % (end, len(self.sess.buf)),
                fg='#b91c1c')
            return
        # ★注册表先对齐：改了事件/动作 ⇒ 标签的分类位会变 ⇒ logic/map/house 三张表
        #   必须跟着重算，否则"加了流逝时间事件但标签不进 logic_tags" ⇒ 永不触发。
        #   （引擎载入时 classified=true 就直接用表，不会自己重算。）
        try:
            fixed = vera_trigger.ensure_registry(self.sess)
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='注册表同步失败，未写盘：%s' % e, fg='#b91c1c')
            return
        # ★结构走查只能证明"字节自洽"，引擎还会校验触发器链/占用格 —— 一起跑
        try:
            bad = vera_check.check(self.sess)
        except Exception as e:                            # noqa: BLE001
            self.lbl_status.config(text='语义体检跑不动，未写盘：%s' % e, fg='#b91c1c')
            return
        if bad:
            self.lbl_status.config(
                text='语义体检 %d 处问题，未写盘：%s' % (len(bad), bad[0]), fg='#b91c1c')
            return
        try:
            vera_edit.save_atomic(target, self.sess.buf, backup=backup)
        except OSError as e:
            self.lbl_status.config(text='写盘失败：%s' % e, fg='#b91c1c')
            return
        self.dirty = False
        self.path = target
        self.title('VERA20K 存档 · %s' % os.path.basename(target))
        extra = ('；顺手修正了 ' + '，'.join(fixed)) if fixed else ''
        self.lbl_status.config(text='已写入 %s（%d 字节走了校验）%s' % (target, end, extra),
                               fg='#047857')

    def _save(self):
        if not self.sess or self._busy:
            return
        if not self.dirty:
            self.lbl_status.config(text='没有改动', fg='#6b7280')
            return
        if not messagebox.askyesno(
                '覆盖保存', '覆盖原文件？\n%s\n\n会先写一份 .bak 备份。' % self.path,
                parent=self):
            return
        self._verify_then_write(self.path, backup=True)

    def _save_as(self):
        if not self.sess or self._busy:
            return
        base = os.path.splitext(os.path.basename(self.path))[0]
        target = filedialog.asksaveasfilename(
            parent=self, title='另存为', defaultextension='.sav',
            initialdir=os.path.dirname(self.path),
            initialfile=base + '_改钱.sav',
            filetypes=[('VERA20K 存档', '*.sav *.bin'), ('所有文件', '*.*')])
        if not target:
            return
        self._verify_then_write(target, backup=False)

    # ---------------- 关闭 ----------------
    def _on_close(self):
        if self.dirty and not messagebox.askyesno(
                '关闭', '还有改动没写盘，确定关闭？', parent=self):
            return
        try:
            self.destroy()
        except Exception:
            _swallow()
