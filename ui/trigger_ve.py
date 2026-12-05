# -*- coding: utf-8 -*-
"""VERA20K 触发器编辑窗（对应原版编辑器那套"改触发"的功能）。

★★ 能做什么
    · 看：事件的类型/参数、动作的类型/参数/路径点；
    · 改：事件类型与参数值、动作类型与参数表、动作路径点；
    · 增删：任意加/减事件与动作（事件/动作在存档里是 `seq`，走变长拼接）；
    · 触发器本身：启用/禁用、复刻、删除。

★★ 与原版编辑器的差异
    原版那套要处理"数字编号 + 参数类型（路径点/文本/队伍/科技…）+ 地编列表"，
    这里 VERA 存的是**已解析的字符串**（`ActionEntry.params: seq<str>`），
    所以参数就是一个字符串列表，按逗号分隔写进去即可 —— 界面因此简单得多，
    但也意味着"填错参数语义"本工具管不了，进游戏才知道对不对。

★★ 一条铁律
    每次改动都直接写进 `sess.buf`，关闭窗口后由主窗口统一刷新 + 保存校验。
    所以这个窗口**不落盘**，改坏了关掉重开就干净了。
"""

import tkinter as tk

import fa2_tables
import vera_edit
import vera_read
import vera_trigger
from tkinter import messagebox
from tkinter import ttk

FONT_UI = 'Microsoft YaHei UI'


class VeraTriggerWindow(tk.Toplevel):
    """一条触发的事件/动作编辑器。"""

    def __init__(self, master, sess, trigger_id, on_close=None):
        tk.Toplevel.__init__(self, master)
        self.sess = sess
        self.tid = trigger_id
        self.on_close = on_close
        self.dirty = False
        self.title('编辑触发 · %s' % trigger_id)
        self.configure(bg='#ffffff')
        self.transient(master)
        self.minsize(720, 520)
        self._build()
        self._reload()

    # ---------------- 界面 ----------------
    def _build(self):
        hdr = tk.Frame(self, bg='#f4f6f9')
        hdr.pack(fill='x')
        self.lbl_head = tk.Label(hdr, text='', bg='#f4f6f9', fg='#111827',
                                 font=(FONT_UI, 11, 'bold'))
        self.lbl_head.pack(side='left', padx=14, pady=8)
        self.btn_toggle = tk.Button(hdr, text='', width=10, command=self._toggle)
        self.btn_toggle.pack(side='right', padx=(4, 14))

        body = tk.Frame(self, bg='#ffffff')
        body.pack(fill='both', expand=True, padx=12, pady=(8, 0))

        # 事件
        tk.Label(body, text='事件', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 10, 'bold')).pack(anchor='w')
        e1 = tk.Frame(body, bg='#ffffff')
        e1.pack(fill='both', expand=True, pady=(2, 6))
        self.tree_ev = ttk.Treeview(e1, columns=('kind', 'value'), show='headings', height=6)
        for c, t, w, a in (('kind', '类型', 300, 'w'), ('value', '参数', 160, 'e')):
            self.tree_ev.heading(c, text=t)
            self.tree_ev.column(c, width=w, anchor=a)
        self.tree_ev.pack(fill='both', expand=True, side='left')
        sb1 = ttk.Scrollbar(e1, orient='vertical', command=self.tree_ev.yview)
        self.tree_ev.configure(yscrollcommand=sb1.set)
        sb1.pack(side='right', fill='y')
        self.tree_ev.bind('<Double-1>', lambda e: self._edit_event())

        be = tk.Frame(body, bg='#ffffff')
        be.pack(fill='x', pady=(0, 10))
        tk.Button(be, text='新增事件…', width=11, command=self._add_event).pack(side='left')
        tk.Button(be, text='修改事件…', width=11, command=self._edit_event).pack(side='left', padx=6)
        tk.Button(be, text='删除事件', width=10, command=self._del_event).pack(side='left')

        # 动作
        tk.Label(body, text='动作', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 10, 'bold')).pack(anchor='w')
        a1 = tk.Frame(body, bg='#ffffff')
        a1.pack(fill='both', expand=True, pady=(2, 6))
        self.tree_ac = ttk.Treeview(a1, columns=('kind', 'params', 'way'), show='headings',
                                    height=7)
        for c, t, w, a in (('kind', '类型', 240, 'w'), ('params', '参数', 330, 'w'),
                           ('way', '路径点', 70, 'e')):
            self.tree_ac.heading(c, text=t)
            self.tree_ac.column(c, width=w, anchor=a)
        self.tree_ac.pack(fill='both', expand=True, side='left')
        sb2 = ttk.Scrollbar(a1, orient='vertical', command=self.tree_ac.yview)
        self.tree_ac.configure(yscrollcommand=sb2.set)
        sb2.pack(side='right', fill='y')
        self.tree_ac.bind('<Double-1>', lambda e: self._edit_action())

        ba = tk.Frame(body, bg='#ffffff')
        ba.pack(fill='x', pady=(0, 6))
        tk.Button(ba, text='新增动作…', width=11, command=self._add_action).pack(side='left')
        tk.Button(ba, text='修改动作…', width=11, command=self._edit_action).pack(side='left', padx=6)
        tk.Button(ba, text='删除动作', width=10, command=self._del_action).pack(side='left')

        foot = tk.Frame(self, bg='#ffffff')
        foot.pack(fill='x', padx=12, pady=(4, 10))
        self.lbl_status = tk.Label(foot, text='', bg='#ffffff', fg='#6b7280',
                                   font=(FONT_UI, 9), anchor='w')
        self.lbl_status.pack(side='left', fill='x', expand=True)
        tk.Button(foot, text='关闭', width=8, command=self._close).pack(side='right')

    # ---------------- 读 ----------------
    def _trig(self):
        trigs = vera_read.triggers(self.sess)
        return next((t for t in trigs if t['id'] == self.tid), None)

    def _reload(self):
        t = self._trig()
        if t is None:
            self.lbl_status.config(text='这条触发不见了（可能刚被删）', fg='#b91c1c')
            return
        self.trig = t
        self.lbl_head.config(text='%s    所属方 %s' % (t['id'], t['owner'] or '（地图）'))
        self.btn_toggle.config(text='禁用' if t['enabled'] else '启用')
        self.tree_ev.delete(*self.tree_ev.get_children())
        for e in t['events']:
            self.tree_ev.insert('', 'end', values=(e['name'], e['value']))
        self.tree_ac.delete(*self.tree_ac.get_children())
        for a in t['actions']:
            wp = '' if a.get('waypoint') is None else str(a['waypoint'])
            self.tree_ac.insert('', 'end',
                                values=(a['name'], ' , '.join(a['params']), wp))

    def _status(self, msg, color='#6b7280'):
        self.lbl_status.config(text=msg, fg=color)

    def _after_change(self, msg):
        self.dirty = True
        self._reload()
        self._status(msg, '#1d4ed8')

    # ---------------- 改 ----------------
    def _toggle(self):
        try:
            vera_edit.set_trigger_enabled(self.sess, self.trig, not self.trig['enabled'])
        except Exception as e:                            # noqa: BLE001
            self._status('改不了：%s' % e, '#b91c1c')
            return
        self._after_change('已%s（还没写盘）' % ('禁用' if self.trig['enabled'] else '启用'))

    def _ev_index(self):
        sel = self.tree_ev.selection()
        return int(self.tree_ev.index(sel[0])) if sel else None

    def _ac_index(self):
        sel = self.tree_ac.selection()
        return int(self.tree_ac.index(sel[0])) if sel else None

    def _add_event(self):
        dlg = _EventDialog(self, None)
        self.wait_window(dlg)
        if dlg.result is None:
            return
        kind, value = dlg.result
        try:
            vera_trigger.add_event(self.sess, self.trig, kind, value)
        except Exception as e:                            # noqa: BLE001
            self._status('加不了：%s' % e, '#b91c1c')
            return
        self._after_change('已新增事件 %s（还没写盘）' % fa2_tables.event_name(kind))

    def _edit_event(self):
        i = self._ev_index()
        if i is None:
            self._status('先选一个事件', '#b45309')
            return
        cur = self.trig['events'][i]
        dlg = _EventDialog(self, cur)
        self.wait_window(dlg)
        if dlg.result is None:
            return
        kind, value = dlg.result
        try:
            vera_edit.set_event(self.sess, self.trig, i, kind=kind, value=value)
        except Exception as e:                            # noqa: BLE001
            self._status('改不了：%s' % e, '#b91c1c')
            return
        self._after_change('事件 #%d 改成 %s=%d（还没写盘）'
                           % (i, fa2_tables.event_name(kind), value))

    def _del_event(self):
        i = self._ev_index()
        if i is None:
            self._status('先选一个事件', '#b45309')
            return
        if not messagebox.askyesno('删除事件', '删掉事件 #%d？' % i, parent=self):
            return
        try:
            vera_trigger.remove_event(self.sess, self.trig, i)
        except Exception as e:                            # noqa: BLE001
            self._status('删不了：%s' % e, '#b91c1c')
            return
        self._after_change('已删除事件 #%d（还没写盘）' % i)

    def _add_action(self):
        dlg = _ActionDialog(self, None)
        self.wait_window(dlg)
        if dlg.result is None:
            return
        kind, params, way = dlg.result
        try:
            vera_trigger.add_action(self.sess, self.trig, kind, params, way)
        except Exception as e:                            # noqa: BLE001
            self._status('加不了：%s' % e, '#b91c1c')
            return
        self._after_change('已新增动作 %s（还没写盘）' % fa2_tables.action_name(kind))

    def _edit_action(self):
        i = self._ac_index()
        if i is None:
            self._status('先选一个动作', '#b45309')
            return
        cur = self.trig['actions'][i]
        dlg = _ActionDialog(self, cur)
        self.wait_window(dlg)
        if dlg.result is None:
            return
        kind, params, way = dlg.result
        try:
            vera_edit.set_action(self.sess, self.trig, i, kind=kind, params=params)
            if way is not None and cur.get('waypoint') != way:
                vera_trigger.set_action_waypoint(self.sess, self.trig, i, way)
        except Exception as e:                            # noqa: BLE001
            self._status('改不了：%s' % e, '#b91c1c')
            return
        self._after_change('动作 #%d 改成 %s（还没写盘）' % (i, fa2_tables.action_name(kind)))

    def _del_action(self):
        i = self._ac_index()
        if i is None:
            self._status('先选一个动作', '#b45309')
            return
        if not messagebox.askyesno('删除动作', '删掉动作 #%d？' % i, parent=self):
            return
        try:
            vera_trigger.remove_action(self.sess, self.trig, i)
        except Exception as e:                            # noqa: BLE001
            self._status('删不了：%s' % e, '#b91c1c')
            return
        self._after_change('已删除动作 #%d（还没写盘）' % i)

    def _close(self):
        if self.on_close:
            self.on_close(self.dirty)
        self.destroy()


class _EventDialog(tk.Toplevel):
    """事件的小编辑框：类型（下拉）+ 参数（整数）。"""

    def __init__(self, master, cur):
        tk.Toplevel.__init__(self, master)
        self.title('事件')
        self.configure(bg='#ffffff')
        self.transient(master)
        self.resizable(False, False)
        self.result = None
        self.vars = {}
        keys = fa2_tables.event_keys()
        self.names = {i: fa2_tables.event_name(i) for i in keys}

        tk.Label(self, text='类型', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).grid(row=0, column=0, sticky='w', padx=12, pady=(12, 4))
        self.var_kind = tk.StringVar()
        self.cmb = ttk.Combobox(self, textvariable=self.var_kind, width=42, state='readonly',
                                values=['%d  %s' % (i, self.names[i]) for i in keys])
        self.cmb.grid(row=0, column=1, padx=(4, 12), pady=(12, 4), sticky='w')
        if cur:
            self.cmb.current(keys.index(cur['kind']) if cur['kind'] in keys else 0)

        tk.Label(self, text='参数', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).grid(row=1, column=0, sticky='w', padx=12, pady=4)
        self.var_val = tk.StringVar(value=str(cur['value']) if cur else '0')
        tk.Entry(self, textvariable=self.var_val, width=14,
                 font=('Consolas', 10)).grid(row=1, column=1, sticky='w', padx=(4, 12), pady=4)

        bar = tk.Frame(self, bg='#ffffff')
        bar.grid(row=2, column=0, columnspan=2, sticky='e', padx=12, pady=(8, 12))
        tk.Button(bar, text='取消', width=8, command=self.destroy).pack(side='right')
        tk.Button(bar, text='确定', width=8, command=self._ok).pack(side='right', padx=6)

    def _ok(self):
        txt = self.var_kind.get()
        if not txt:
            return
        kind = int(txt.split()[0])
        try:
            value = int(self.var_val.get().strip() or '0')
        except ValueError:
            messagebox.showwarning('参数', '参数要写整数', parent=self)
            return
        self.result = (kind, value)
        self.destroy()


class _ActionDialog(tk.Toplevel):
    """动作的小编辑框：类型（下拉）+ 参数表（逗号分隔）+ 路径点（可空）。"""

    def __init__(self, master, cur):
        tk.Toplevel.__init__(self, master)
        self.title('动作')
        self.configure(bg='#ffffff')
        self.transient(master)
        self.resizable(False, False)
        self.result = None
        keys = fa2_tables.action_keys()
        self.names = {i: fa2_tables.action_name(i) for i in keys}

        tk.Label(self, text='类型', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).grid(row=0, column=0, sticky='w', padx=12, pady=(12, 4))
        self.var_kind = tk.StringVar()
        self.cmb = ttk.Combobox(self, textvariable=self.var_kind, width=46, state='readonly',
                                values=['%d  %s' % (i, self.names[i]) for i in keys])
        self.cmb.grid(row=0, column=1, padx=(4, 12), pady=(12, 4), sticky='w')
        if cur:
            self.cmb.current(keys.index(cur['kind']) if cur['kind'] in keys else 0)

        tk.Label(self, text='参数', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).grid(row=1, column=0, sticky='w', padx=12, pady=4)
        self.var_params = tk.StringVar(value=','.join(cur['params']) if cur else '')
        tk.Entry(self, textvariable=self.var_params, width=46,
                 font=('Consolas', 10)).grid(row=1, column=1, sticky='w', padx=(4, 12), pady=4)
        tk.Label(self, text='（逗号分隔；VERA 存的是已解析的字符串）', bg='#ffffff', fg='#9ca3af',
                 font=(FONT_UI, 8)).grid(row=2, column=1, sticky='w', padx=(4, 12))

        tk.Label(self, text='路径点', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).grid(row=3, column=0, sticky='w', padx=12, pady=4)
        self.var_way = tk.StringVar(value='' if not cur or cur.get('waypoint') is None
                                    else str(cur['waypoint']))
        tk.Entry(self, textvariable=self.var_way, width=10,
                 font=('Consolas', 10)).grid(row=3, column=1, sticky='w', padx=(4, 12), pady=4)

        bar = tk.Frame(self, bg='#ffffff')
        bar.grid(row=4, column=0, columnspan=2, sticky='e', padx=12, pady=(8, 12))
        tk.Button(bar, text='取消', width=8, command=self.destroy).pack(side='right')
        tk.Button(bar, text='确定', width=8, command=self._ok).pack(side='right', padx=6)

    def _ok(self):
        txt = self.var_kind.get()
        if not txt:
            return
        kind = int(txt.split()[0])
        params = [p.strip() for p in self.var_params.get().split(',') if p.strip()]
        raw = self.var_way.get().strip()
        try:
            way = int(raw) if raw else None
        except ValueError:
            messagebox.showwarning('路径点', '路径点要写整数（留空表示没有）', parent=self)
            return
        self.result = (kind, params, way)
        self.destroy()
