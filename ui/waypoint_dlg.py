# -*- coding: utf-8 -*-
"""路径点表编辑窗（`ScenarioSession.waypoints`）。

★★存档自足：路径点在**存档里**，不在 `.map` 里 —— 把地图删了，巡逻小队照样按
   路径点走。所以这里改的是真东西，不是"给地编看的索引"。

★影响到谁：触发动作的 `waypoint_index`、小队 AI 的 `TeamTypeIniMetadata.waypoint`
  都是**编号指向**，改坐标后自动生效；但**删**一条会让指向它的动作失去目标，
  所以删除前用 `users_of()` 列出来让玩家确认。
"""

import tkinter as tk

import vera_waypoints
from tkinter import messagebox
from tkinter import ttk

FONT_UI = 'Microsoft YaHei UI'


class WaypointDialog(tk.Toplevel):
    def __init__(self, master, sess, on_close=None):
        tk.Toplevel.__init__(self, master)
        self.sess = sess
        self.on_close = on_close
        self.changed = False
        self.title('路径点')
        self.configure(bg='#ffffff')
        self.transient(master)
        self.minsize(520, 460)
        self._build()
        self._reload()

    def _build(self):
        wrap = tk.Frame(self, bg='#e5e7eb')
        wrap.pack(fill='both', expand=True, padx=12, pady=(12, 6))
        self.tree = ttk.Treeview(wrap, columns=('id', 'x', 'y', 'who'),
                                 show='headings', height=14)
        for c, t, w, a in (('id', '编号', 60, 'e'), ('x', 'X', 70, 'e'),
                           ('y', 'Y', 70, 'e'), ('who', '谁在用', 300, 'w')):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor=a, stretch=(c == 'who'))
        self.tree.pack(fill='both', expand=True, side='left')
        sb = ttk.Scrollbar(wrap, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.tree.bind('<<TreeviewSelect>>', self._pick)

        bar = tk.Frame(self, bg='#ffffff')
        bar.pack(fill='x', padx=12, pady=(0, 4))
        tk.Label(bar, text='X', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_x = tk.StringVar()
        tk.Entry(bar, textvariable=self.var_x, width=6,
                 font=('Consolas', 10)).pack(side='left', padx=(2, 6))
        tk.Label(bar, text='Y', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_y = tk.StringVar()
        tk.Entry(bar, textvariable=self.var_y, width=6,
                 font=('Consolas', 10)).pack(side='left', padx=(2, 6))
        tk.Button(bar, text='写入坐标', width=9, command=self._apply).pack(side='left')
        tk.Button(bar, text='新增', width=6, command=self._add).pack(side='left', padx=6)
        tk.Button(bar, text='删除', width=6, command=self._del).pack(side='left')

        tk.Label(self, text='路径点存在存档里（不是地图）；触发动作与小队 AI 都按编号指向它',
                 bg='#ffffff', fg='#9ca3af', font=(FONT_UI, 8),
                 anchor='w').pack(fill='x', padx=12)

        foot = tk.Frame(self, bg='#ffffff')
        foot.pack(fill='x', padx=12, pady=(4, 10))
        self.lbl = tk.Label(foot, text='', bg='#ffffff', fg='#6b7280',
                            font=(FONT_UI, 9), anchor='w')
        self.lbl.pack(side='left', fill='x', expand=True)
        tk.Button(foot, text='关闭', width=8, command=self._close).pack(side='right')

    def _reload(self):
        keep = self.tree.selection()
        keep = keep[0] if keep else None
        self.tree.delete(*self.tree.get_children())
        wps = vera_waypoints.waypoints(self.sess)
        for wid in sorted(wps):
            x, y = wps[wid]
            users = vera_waypoints.users_of(self.sess, wid)
            brief = '；'.join('%s %s' % (k, v.split('（')[0]) for k, v in users[:2])
            if len(users) > 2:
                brief += ' 等 %d 处' % len(users)
            self.tree.insert('', 'end', iid=str(wid), values=(wid, x, y, brief))
        if keep and self.tree.exists(keep):
            self.tree.selection_set(keep)
        self.lbl.config(text='共 %d 条路径点' % len(wps))

    def _pick(self, _ev=None):
        sel = self.tree.selection()
        if sel:
            v = self.tree.item(sel[0], 'values')
            self.var_x.set(str(v[1]))
            self.var_y.set(str(v[2]))

    def _xy(self):
        return int(self.var_x.get().strip() or '0'), int(self.var_y.get().strip() or '0')

    def _apply(self):
        sel = self.tree.selection()
        if not sel:
            self.lbl.config(text='先选一条', fg='#b45309')
            return
        wid = int(sel[0])
        try:
            x, y = self._xy()
            vera_waypoints.set_waypoint(self.sess, wid, x, y)
        except Exception as e:                            # noqa: BLE001
            self.lbl.config(text='写不了：%s' % e, fg='#b91c1c')
            return
        self.changed = True
        self._reload()
        self.lbl.config(text='路径点 %d → (%d,%d)，还没写盘' % (wid, x, y), fg='#1d4ed8')

    def _add(self):
        try:
            x, y = self._xy()
            wid = vera_waypoints.add_waypoint(self.sess, x, y)
        except Exception as e:                            # noqa: BLE001
            self.lbl.config(text='加不了：%s' % e, fg='#b91c1c')
            return
        self.changed = True
        self._reload()
        self.lbl.config(text='新增路径点 %d @(%d,%d)' % (wid, x, y), fg='#1d4ed8')

    def _del(self):
        sel = self.tree.selection()
        if not sel:
            self.lbl.config(text='先选一条', fg='#b45309')
            return
        wid = int(sel[0])
        users = vera_waypoints.users_of(self.sess, wid)
        if users and not messagebox.askyesno(
                '删除路径点',
                '路径点 %d 还有 %d 处在用：\n\n%s\n\n删掉后它们会指向不存在的编号。'
                % (wid, len(users), '\n'.join('· %s %s' % u for u in users[:6])),
                parent=self):
            return
        try:
            vera_waypoints.remove_waypoint(self.sess, wid)
        except Exception as e:                            # noqa: BLE001
            self.lbl.config(text='删不了：%s' % e, fg='#b91c1c')
            return
        self.changed = True
        self._reload()
        self.lbl.config(text='已删除路径点 %d' % wid, fg='#1d4ed8')

    def _close(self):
        if self.on_close:
            self.on_close(self.changed)
        self.destroy()
