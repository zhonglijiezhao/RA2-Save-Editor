# -*- coding: utf-8 -*-
"""VERA20K 触发器编辑窗（事件/动作的增删改 + 参数类型提示 + 新建标签）。

★★ 能做什么
    · 看：事件的类型/参数、动作的类型/参数/路径点；
    · 改：事件类型与参数值、动作类型与参数表、动作路径点；
    · 增删：任意加/减事件与动作（事件/动作在存档里是 `seq`，走变长拼接）；
    · 触发器本身：启用/禁用、复刻、删除。

★★ 参数怎么给控件（`vera_param` 那一层提供的）
    地编给每个事件/行为标了「参数类型」(ptype)，但 VERA 存档里**没有**这个字段，
    只存已经解析好的字符串。所以这里按 ptype 分派：
      · 所属方 → 国家序号下拉（0 美 / 8 苏俄 / 12 中立…）
      · 小队 / 触发 / 标签 / 类型名 / 路径点 / 奖励箱 → 从**本档**取候选下拉
      · 数值 → 数字输入校验
      · 其余 → 文本框 + 提示
    说明区把 `fa2_tables` 里攒下的地编备注一并显示（那批备注是踩坑换来的，别丢）。

★★ 动作的 7 个参数槽（2026-12-05 实测 685/685 个动作都是这个形状）
    [0] 前置值   [1] **主参数**（ptype 说的就是它）   [2..5] 四个扩展 dword
    [6] 路径点字母（A=0 / AB=27 / KM=298，与 waypoint_index 双份，必须同步）
    界面上「主参数」单独一个大控件，前置/扩展收在下面一行，路径点单列。

★★ 一条铁律
    每次改动都直接写进 `sess.buf`，关闭窗口后由主窗口统一刷新 + 保存校验。
    所以这个窗口**不落盘**，改坏了关掉重开就干净了。
"""

try:
    from diag import swallow as _swallow
except Exception:
    try:
        from core.diag import swallow as _swallow
    except Exception:
        def _swallow(*a, **k):
            pass

import tkinter as tk

import fa2_tables
import vera_edit
import vera_param
import vera_read
import vera_trigger
from tkinter import messagebox
from tkinter import ttk

FONT_UI = 'Microsoft YaHei UI'
FONT_MONO = 'Consolas'


class VeraTriggerWindow(tk.Toplevel):
    """一条触发的事件/动作编辑器。"""

    def __init__(self, master, sess, trigger_id, on_close=None, index=None):
        tk.Toplevel.__init__(self, master)
        self.sess = sess
        self.tid = trigger_id
        self.on_close = on_close
        self.dirty = False
        self.ix = index or vera_param.Index(sess)
        self._tag_label = None
        self.title('编辑触发 · %s' % trigger_id)
        self.configure(bg='#ffffff')
        self.transient(master)
        self.minsize(780, 560)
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
        self.lbl_tag = tk.Label(hdr, text='', bg='#f4f6f9', fg='#6b7280',
                                font=(FONT_UI, 9))
        self.lbl_tag.pack(side='right', padx=8)

        sub = tk.Frame(self, bg='#ffffff')
        sub.pack(fill='x', padx=12, pady=(6, 0))
        tk.Label(sub, text='ID', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_id = tk.StringVar()
        tk.Entry(sub, textvariable=self.var_id, width=16,
                 font=(FONT_MONO, 10)).pack(side='left', padx=(4, 4))
        tk.Button(sub, text='改名', width=7, command=self._rename).pack(side='left')
        tk.Label(sub, text='   所属方', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_owner = tk.StringVar()
        self.cmb_owner = ttk.Combobox(sub, textvariable=self.var_owner, width=16,
                                      state='readonly')
        self.cmb_owner.pack(side='left', padx=(4, 4))
        tk.Button(sub, text='应用', width=6, command=self._apply_owner).pack(side='left')
        tk.Button(sub, text='全局 / 局部变量…', width=15,
                  command=self._open_vars).pack(side='left', padx=(12, 0))
        tk.Button(sub, text='设为下级…', width=10,
                  command=self._set_parent).pack(side='left', padx=(8, 0))
        tk.Button(sub, text='从链中摘出', width=11,
                  command=self._detach).pack(side='left', padx=(6, 0))

        body = tk.Frame(self, bg='#ffffff')
        body.pack(fill='both', expand=True, padx=12, pady=(8, 0))

        # 事件
        tk.Label(body, text='事件', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 10, 'bold')).pack(anchor='w')
        e1 = tk.Frame(body, bg='#ffffff')
        e1.pack(fill='both', expand=True, pady=(2, 6))
        self.tree_ev = ttk.Treeview(e1, columns=('kind', 'value', 'meaning'),
                                    show='headings', height=5)
        for c, t, w, a in (('kind', '类型', 260, 'w'), ('value', '参数', 90, 'w'),
                           ('meaning', '参数含义', 380, 'w')):
            self.tree_ev.heading(c, text=t)
            self.tree_ev.column(c, width=w, anchor=a,
                                stretch=(c == 'meaning'))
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
        self.tree_ac = ttk.Treeview(a1, columns=('kind', 'params', 'way', 'meaning'),
                                    show='headings', height=7)
        for c, t, w, a in (('kind', '类型', 230, 'w'), ('params', '参数', 240, 'w'),
                           ('way', '路径点', 70, 'e'), ('meaning', '主参数含义', 200, 'w')):
            self.tree_ac.heading(c, text=t)
            self.tree_ac.column(c, width=w, anchor=a, stretch=(c == 'params'))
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
        tk.Label(ba, text='双击行也能改；参数按地编的「参数类型」给控件与候选',
                 bg='#ffffff', fg='#9ca3af', font=(FONT_UI, 8)).pack(side='left', padx=8)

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

    def _tag_of(self, tid):
        """这条触发挂在哪个标签上 → '标签 ID 名字' / ''。"""
        try:
            sc = vera_trigger.scan(self.sess)
        except Exception:                                  # noqa: BLE001
            return ''
        typ = next((t['index'] for t in sc['triggers'] if t['id'] == tid), None)
        if typ is None:
            return ''
        for t in sc['tag_types']:
            if t['trigger'] == typ:
                return '标签 %s %s' % (t['id'], vera_param.readable(t['name']))
        return ''

    def _reload(self):
        t = self._trig()
        if t is None:
            self.lbl_status.config(text='这条触发不见了（可能刚被删）', fg='#b91c1c')
            return
        self.trig = t
        self.lbl_head.config(text='%s    所属方 %s'
                             % (t['id'], vera_param.readable(t['owner'] or '') or '（地图）'))
        self.btn_toggle.config(text='禁用' if t['enabled'] else '启用')
        self.var_id.set(t['id'])
        names = [''] + [h['short'] for h in vera_edit.houses(self.sess)]
        self.cmb_owner['values'] = names
        self.var_owner.set(t['owner'] or '')
        if self._tag_label is None:
            self._tag_label = self._tag_of(t['id'])
        self.lbl_tag.config(text=self._tag_label)
        if hasattr(self, 'lbl_chain'):
            self.lbl_chain.config(text=self._chain_text())
        self.tree_ev.delete(*self.tree_ev.get_children())
        for e in t['events']:
            pt = fa2_tables.event_ptype(e['kind'])
            self.tree_ev.insert('', 'end', values=(
                '%d  %s' % (e['kind'], fa2_tables.event_name(e['kind'])),
                e['value'], _scalar_meaning(pt, e['value'])))
        self.tree_ac.delete(*self.tree_ac.get_children())
        for a in t['actions']:
            slot = vera_param.action_slots(a['kind'], a['params'], a.get('waypoint'))
            pt = fa2_tables.action_ptype(a['kind'])
            self.tree_ac.insert('', 'end', values=(
                '%d  %s' % (a['kind'], fa2_tables.action_name(a['kind'])),
                ' , '.join(a['params']),
                '' if a.get('waypoint') is None else str(a['waypoint']),
                _meaning(self.ix, pt, slot['main'])))

    def _status(self, msg, color='#6b7280'):
        self.lbl_status.config(text=msg, fg=color)

    def _after_change(self, msg):
        self.dirty = True
        self.ix.invalidate()
        self._reload()
        self._status(msg, '#1d4ed8')

    # ---------------- 改：ID / 所属方 / 变量 ----------------
    def _rename(self):
        """改触发 ID（变长字符串；挂接关系不变，标签还是那个标签）。"""
        new = self.var_id.get().strip()
        if not new or new == self.trig['id']:
            self._status('没改动', '#6b7280')
            return
        try:
            vera_trigger.set_trigger_id(self.sess, self.trig, new)
        except Exception as e:                            # noqa: BLE001
            self._status('改不了：%s' % e, '#b91c1c')
            return
        self.tid = new
        self.title('编辑触发 · %s' % new)
        self._tag_label = None
        self._after_change('ID → %s（还没写盘）' % new)

    def _apply_owner(self):
        txt = self.var_owner.get().strip()
        owner = txt or None
        try:
            vera_trigger.set_trigger_owner(self.sess, self.trig, owner)
        except Exception as e:                            # noqa: BLE001
            self._status('改不了：%s' % e, '#b91c1c')
            return
        self._after_change('所属方 → %s（还没写盘）'
                           % (vera_param.readable(owner) if owner else '（地图）'))

    def _set_parent(self):
        """把这条触发设为另一条触发的下级（`linked`）。

        知识库（c14 §基本结构）：链是 Tag→FirstTrigger→NextTrigger…，整条链共用
        一个标签；下级触发本来就不该有自己的标签，这是**正常形态**。
        """
        others = [t for t in vera_trigger.trigger_ids(self.sess) if t[1] != self.trig['id']]
        if not others:
            self._status('没有别的触发可以当上级', '#b45309')
            return
        dlg = _ParentDialog(self, others)
        self.wait_window(dlg)
        if dlg.result is None:
            return
        try:
            vera_trigger.set_trigger_linked(self.sess, self.trig['index'], dlg.result)
        except Exception as e:                            # noqa: BLE001
            self._status('设不了：%s' % e, '#b91c1c')
            return
        self._tag_label = None
        self._after_change('已设为 %s 的下级（还没写盘）'
                           % next(t[1] for t in others if t[0] == dlg.result))

    def _chain_text(self):
        """关联链：`pTag->FirstTrigger->NextTrigger…`，整条链共用一个标签，
        且 `FirstTrigger` 反而是最下级（知识库 c14 §基本结构）。"""
        try:
            tag_idx, head, chain = vera_trigger.chain_of(self.sess, self.trig['index'])
        except Exception:                              # noqa: BLE001
            return ''
        if not chain:
            return '关联链：不在任何链上（没有标签父级，引擎会拒载）'
        ids = [t[1] for t in vera_trigger.trigger_ids(self.sess)]
        parts = []
        for d in chain:
            mark = '主' if d == head else '下'
            parts.append('%s[%s]' % (mark, ids[d] if d < len(ids) else d))
        return '关联链（标签 %s）：%s' % (tag_idx, ' → '.join(parts))

    def _detach(self):
        """把这条触发从链上摘下来，并为它新建一个标签（独立成链）。"""
        try:
            r = vera_trigger.detach_trigger(self.sess, self.trig['index'])
        except Exception as e:                            # noqa: BLE001
            self._status('摘不了：%s' % e, '#b91c1c')
            return
        self._tag_label = None
        self._after_change('已从链中摘出，并新建标签 %d 给它（还没写盘）' % r['new_tag'])

    def _open_vars(self):
        dlg = _VarsDialog(self, self.sess)
        self.wait_window(dlg)
        if dlg.changed:
            self.dirty = True
            self._status('变量已改（还没写盘）', '#1d4ed8')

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
        dlg = _EventDialog(self, None, self.ix)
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
        dlg = _EventDialog(self, cur, self.ix)
        self.wait_window(dlg)
        if dlg.result is None:
            return
        kind, value = dlg.result
        try:
            vera_edit.set_event(self.sess, self.trig, i, kind=kind, value=value)
        except Exception as e:                            # noqa: BLE001
            self._status('改不了：%s' % e, '#b91c1c')
            return
        self._after_change('事件 #%d 改成 %s = %d（还没写盘）'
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
        dlg = _ActionDialog(self, None, self.ix)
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
        dlg = _ActionDialog(self, cur, self.ix)
        self.wait_window(dlg)
        if dlg.result is None:
            return
        kind, params, way = dlg.result
        try:
            vera_edit.set_action(self.sess, self.trig, i, kind=kind, params=params)
            # ★路径点要写两个副本（opt<u32> + params[6] 字母），所以总是走一遍
            vera_trigger.set_action_waypoint(self.sess, self.trig, i, way)
        except Exception as e:                            # noqa: BLE001
            self._status('改不了：%s' % e, '#b91c1c')
            return
        self._after_change('动作 #%d 改成 %s（还没写盘）'
                           % (i, fa2_tables.action_name(kind)))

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


# ---------------------------------------------------------------------------
# 参数含义（表格里的那一列）
# ---------------------------------------------------------------------------
def _meaning(ix, ptype, value):
    """把主参数翻成人话：所属方/数值/类型名之类。"""
    how = vera_param.ptype_input(ptype)
    text = (value or '').strip()
    if not text:
        return ''
    try:
        if how == 'country':
            n = int(text)
            return vera_param.COUNTRIES[n] if 0 <= n < len(vera_param.COUNTRIES) \
                else '国家%d' % n
        if how == 'crate':
            return fa2_tables.crate_name(int(text))
        if how == 'waypoint':
            v = vera_param.letter_waypoint(text)
            if v is not None:
                return '路径点 %d（%s）' % (v, text)
    except (TypeError, ValueError):
        _swallow()
    return ''


def _scalar_meaning(ptype, value):
    how = vera_param.ptype_input(ptype)
    if how == 'country':
        try:
            n = int(value)
        except (TypeError, ValueError):
            return ''
        return vera_param.COUNTRIES[n] if 0 <= n < len(vera_param.COUNTRIES) else ''
    if how == 'crate':
        try:
            return fa2_tables.crate_name(int(value))
        except (TypeError, ValueError):
            return ''
    return ''


# ---------------------------------------------------------------------------
# 通用控件：按 ptype 给输入框
# ---------------------------------------------------------------------------
class _ArgField(object):
    """一个 ptype 驱动的输入控件：下拉（可编辑）/ 文本框 / 禁用。"""

    def __init__(self, parent, ix, ptype, value, width=34):
        self.ix = ix
        self.ptype = ptype
        self.picker = None
        cands, note = ix.candidates(ptype)
        self.how = vera_param.ptype_input(ptype)
        self.note = note
        self.var = tk.StringVar(value='' if value is None else str(value))
        if self.how == 'none':
            self.widget = tk.Entry(parent, textvariable=self.var, width=width,
                                   font=(FONT_MONO, 10), state='disabled')
            self.var.set('')
        elif cands:
            self.widget = ttk.Combobox(parent, textvariable=self.var, width=width,
                                       values=list(cands))
        else:
            self.widget = tk.Entry(parent, textvariable=self.var, width=width,
                                   font=(FONT_MONO, 10))

    def get(self):
        return self.var.get().strip()

    def bind_change(self, fn):
        try:
            self.widget.bind('<<ComboboxSelected>>', lambda e: fn())
        except Exception:                                  # noqa: BLE001
            _swallow()


def _help_box(parent, text, height=5):
    """只读说明框（自动换行）。"""
    box = tk.Text(parent, height=height, wrap='word', font=(FONT_UI, 9),
                  bg='#f9fafb', fg='#4b5563', relief='flat',
                  highlightthickness=1, highlightbackground='#e5e7eb')
    box.insert('1.0', text)
    box.configure(state='disabled')
    return box


def _set_help(box, text):
    box.configure(state='normal')
    box.delete('1.0', 'end')
    box.insert('1.0', text)
    box.configure(state='disabled')


class _EventDialog(tk.Toplevel):
    """事件编辑框：类型（下拉）+ 按 ptype 给的主参数 + 地编说明。"""

    def __init__(self, master, cur, ix):
        tk.Toplevel.__init__(self, master)
        self.title('事件')
        self.configure(bg='#ffffff')
        self.transient(master)
        self.resizable(True, False)
        self.minsize(620, 0)
        self.ix = ix
        self.result = None
        keys = fa2_tables.event_keys()
        self.keys = keys

        tk.Label(self, text='类型', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).grid(row=0, column=0, sticky='w', padx=12, pady=(12, 4))
        self.var_kind = tk.StringVar()
        self.cmb = ttk.Combobox(
            self, textvariable=self.var_kind, width=52, state='readonly',
            values=['%d  %s' % (i, fa2_tables.event_name(i)) for i in keys])
        self.cmb.grid(row=0, column=1, sticky='w', padx=(4, 12), pady=(12, 4))
        cur_kind = cur['kind'] if cur else keys[0]
        if cur_kind in keys:
            self.cmb.current(keys.index(cur_kind))
        else:
            self.var_kind.set('%d  %s' % (cur_kind, fa2_tables.event_name(cur_kind)))
        self.cmb.bind('<<ComboboxSelected>>', lambda e: self._on_kind())

        self.box = _help_box(self, '', height=4)
        self.box.grid(row=1, column=0, columnspan=2, sticky='ew', padx=12, pady=(2, 6))

        self.lbl_arg = tk.Label(self, text='参数', bg='#ffffff', fg='#374151',
                                font=(FONT_UI, 9))
        self.lbl_arg.grid(row=2, column=0, sticky='nw', padx=12, pady=4)
        self.arg_holder = tk.Frame(self, bg='#ffffff')
        self.arg_holder.grid(row=2, column=1, sticky='w', padx=(4, 12), pady=4)
        self.arg = None
        self._ptype = None
        self._on_kind(cur_value=str(cur['value']) if cur else '0')

        bar = tk.Frame(self, bg='#ffffff')
        bar.grid(row=4, column=0, columnspan=2, sticky='e', padx=12, pady=(8, 12))
        tk.Button(bar, text='取消', width=8, command=self.destroy).pack(side='right')
        tk.Button(bar, text='确定', width=8, command=self._ok).pack(side='right', padx=6)

    def _kind(self):
        txt = self.var_kind.get()
        try:
            return int(txt.split()[0])
        except (ValueError, IndexError):
            return None

    def _on_kind(self, cur_value=None):
        kind = self._kind()
        if kind is None:
            return
        pt = fa2_tables.event_ptype(kind)
        _set_help(self.box, vera_param.event_help(kind))
        self.lbl_arg.config(text='参数（%s）' % vera_param.ptype_name(pt))
        if self._ptype == pt and self.arg is not None:
            return
        self._ptype = pt
        old = cur_value if cur_value is not None else (self.arg.get() if self.arg else '0')
        for w in self.arg_holder.winfo_children():
            w.destroy()
        self.arg = _ArgField(self.arg_holder, self.ix, pt,
                             old if old != '' else '0')
        self.arg.widget.pack(side='left')
        tk.Label(self.arg_holder, text='  ' + (self.arg.note or '').replace('**', ''),
                 bg='#ffffff', fg='#9ca3af', font=(FONT_UI, 8)).pack(side='left')

    def _ok(self):
        kind = self._kind()
        if kind is None:
            return
        pt = fa2_tables.event_ptype(kind)
        txt = self.arg.get() if self.arg else '0'
        if vera_param.ptype_input(pt) in ('int', 'country', 'crate', 'waypoint') \
                and txt != '':
            try:
                value = int(txt.split()[0])
            except ValueError:
                messagebox.showwarning('参数', '这个参数要整数', parent=self)
                return
        else:
            try:
                value = int(txt or '0')
            except ValueError:
                value = 0
        self.result = (kind, value)
        self.destroy()


class _ActionDialog(tk.Toplevel):
    """动作编辑框：类型 + 主参数（按 ptype）+ 前置/扩展槽 + 路径点 + 说明。"""

    def __init__(self, master, cur, ix):
        tk.Toplevel.__init__(self, master)
        self.title('动作')
        self.configure(bg='#ffffff')
        self.transient(master)
        self.resizable(True, False)
        self.minsize(700, 0)
        self.ix = ix
        self.result = None
        keys = fa2_tables.action_keys()
        self.keys = keys
        slot = vera_param.action_slots(cur['kind'], cur['params'],
                                       cur.get('waypoint')) if cur else \
            {'pre': '0', 'main': '0', 'extra': ['', '', '', ''],
             'way': None, 'letter': 'A'}

        tk.Label(self, text='类型', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).grid(row=0, column=0, sticky='w', padx=12, pady=(12, 4))
        self.var_kind = tk.StringVar()
        self.cmb = ttk.Combobox(
            self, textvariable=self.var_kind, width=56, state='readonly',
            values=['%d  %s' % (i, fa2_tables.action_name(i)) for i in keys])
        self.cmb.grid(row=0, column=1, columnspan=3, sticky='w', padx=(4, 12), pady=(12, 4))
        cur_kind = cur['kind'] if cur else keys[0]
        if cur_kind in keys:
            self.cmb.current(keys.index(cur_kind))
        else:
            self.var_kind.set('%d  %s' % (cur_kind, fa2_tables.action_name(cur_kind)))
        self.cmb.bind('<<ComboboxSelected>>', lambda e: self._on_kind())

        self.box = _help_box(self, '', height=4)
        self.box.grid(row=1, column=0, columnspan=4, sticky='ew', padx=12, pady=(2, 6))

        self.lbl_main = tk.Label(self, text='主参数', bg='#ffffff', fg='#374151',
                                 font=(FONT_UI, 9))
        self.lbl_main.grid(row=2, column=0, sticky='nw', padx=12, pady=4)
        self.main_holder = tk.Frame(self, bg='#ffffff')
        self.main_holder.grid(row=2, column=1, columnspan=3, sticky='w',
                              padx=(4, 12), pady=4)
        self.main = None

        tk.Label(self, text='参数 1（前置）', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).grid(row=3, column=0, sticky='w', padx=12, pady=4)
        self.var_pre = tk.StringVar(value=slot['pre'])
        tk.Entry(self, textvariable=self.var_pre, width=10,
                 font=(FONT_MONO, 10)).grid(row=3, column=1, sticky='w',
                                            padx=(4, 12), pady=4)

        tk.Label(self, text='扩展 2–5', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).grid(row=4, column=0, sticky='w', padx=12, pady=4)
        exf = tk.Frame(self, bg='#ffffff')
        exf.grid(row=4, column=1, columnspan=3, sticky='w', padx=(4, 12), pady=4)
        self.vars_ex = []
        for v in slot['extra']:
            var = tk.StringVar(value=v)
            tk.Entry(exf, textvariable=var, width=8,
                     font=(FONT_MONO, 10)).pack(side='left', padx=(0, 6))
            self.vars_ex.append(var)
        tk.Label(exf, text='（多数行为不用；40 调整视野大小 用满这四个）',
                 bg='#ffffff', fg='#9ca3af', font=(FONT_UI, 8)).pack(side='left')

        tk.Label(self, text='路径点', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).grid(row=5, column=0, sticky='w', padx=12, pady=4)
        wf = tk.Frame(self, bg='#ffffff')
        wf.grid(row=5, column=1, columnspan=3, sticky='w', padx=(4, 12), pady=4)
        self.var_way = tk.StringVar(value='' if slot['way'] is None else str(slot['way']))
        tk.Entry(wf, textvariable=self.var_way, width=10,
                 font=(FONT_MONO, 10)).pack(side='left')
        self.lbl_letter = tk.Label(wf, text='', bg='#ffffff', fg='#6b7280',
                                   font=(FONT_MONO, 9))
        self.lbl_letter.pack(side='left', padx=6)
        tk.Label(wf, text='（留空 = 没有落点）', bg='#ffffff', fg='#9ca3af',
                 font=(FONT_UI, 8)).pack(side='left')
        self.var_way.trace_add('write', lambda *a: self._sync_letter())

        bar = tk.Frame(self, bg='#ffffff')
        bar.grid(row=7, column=0, columnspan=4, sticky='e', padx=12, pady=(8, 12))
        tk.Button(bar, text='取消', width=8, command=self.destroy).pack(side='right')
        tk.Button(bar, text='确定', width=8, command=self._ok).pack(side='right', padx=6)

        self._ptype = None
        self._mk_main(slot['main'])
        self._on_kind()
        self._sync_letter()

    # ---- 动态区 ----
    def _kind(self):
        txt = self.var_kind.get()
        try:
            return int(txt.split()[0])
        except (ValueError, IndexError):
            return None

    def _mk_main(self, value):
        for w in self.main_holder.winfo_children():
            w.destroy()
        kind = self._kind()
        pt = fa2_tables.action_ptype(kind) if kind is not None else 0
        self.main = _ArgField(self.main_holder, self.ix, pt, value)
        self.main.widget.pack(side='left')
        tk.Label(self.main_holder, text='  ' + (self.main.note or '').replace('**', ''),
                 bg='#ffffff', fg='#9ca3af', font=(FONT_UI, 8)).pack(side='left')

    def _on_kind(self):
        kind = self._kind()
        if kind is None:
            return
        pt = fa2_tables.action_ptype(kind)
        _set_help(self.box, vera_param.action_help(kind))
        self.lbl_main.config(text='主参数（%s）' % vera_param.ptype_name(pt))
        if self._ptype == pt and self.main is not None:
            return
        self._ptype = pt
        old = self.main.get() if self.main else '0'
        self._mk_main(old if old != '' else '0')

    def _sync_letter(self):
        raw = self.var_way.get().strip()
        if raw == '':
            self.lbl_letter.config(text='字母槽不动')
            return
        try:
            n = int(raw)
        except ValueError:
            self.lbl_letter.config(text='要整数')
            return
        self.lbl_letter.config(text='= 字母 %s' % vera_param.waypoint_letter(n))

    def _ok(self):
        kind = self._kind()
        if kind is None:
            return
        pt = fa2_tables.action_ptype(kind)
        main = self.main.get() if self.main else '0'
        how = vera_param.ptype_input(pt)
        if how in ('int', 'country', 'crate', 'waypoint') and main != '':
            try:
                int(main.split()[0])
            except ValueError:
                messagebox.showwarning('主参数', '这个参数要整数', parent=self)
                return
        raw = self.var_way.get().strip()
        if raw:
            try:
                way = int(raw)
            except ValueError:
                messagebox.showwarning('路径点', '路径点要写整数（留空表示没有）', parent=self)
                return
        else:
            way = None
        params = vera_param.join_slots(self.var_pre.get(), main,
                                       [v.get() for v in self.vars_ex], way)
        self.result = (kind, params, way)
        self.destroy()


class _NewTagDialog(tk.Toplevel):
    """新建标签的小表单：标签 ID / 名字 / 重复次数 / 新触发 ID。"""

    def __init__(self, master, sess):
        tk.Toplevel.__init__(self, master)
        self.title('新建标签')
        self.configure(bg='#ffffff')
        self.transient(master)
        self.resizable(False, False)
        self.sess = sess
        self.result = None
        sc = vera_trigger.scan(sess)
        self.var_id = tk.StringVar(value=vera_trigger.next_tag_id(sc))
        self.var_trig = tk.StringVar(value=vera_trigger.next_trigger_id(sc))
        self.var_name = tk.StringVar(value='新标签')
        self.var_repeat = tk.StringVar(value='0')

        tk.Label(self, text='新建一个标签，并配一条空触发（事件/动作都空，等你往里加）。',
                 bg='#ffffff', fg='#374151', font=(FONT_UI, 9)).grid(
            row=0, column=0, columnspan=2, sticky='w', padx=12, pady=(12, 2))
        tk.Label(self, text='空触发没有事件 ⇒ 分类位 0 ⇒ 现在不会被轮询（这是对的）；\n'
                            '加了事件/动作后，保存时工具会自动把它登记进 logic/map/house 表。',
                 bg='#ffffff', fg='#9ca3af', font=(FONT_UI, 8), justify='left').grid(
            row=1, column=0, columnspan=2, sticky='w', padx=12, pady=(0, 8))

        rows = (('标签 ID', self.var_id), ('标签名', self.var_name),
                ('重复次数', self.var_repeat), ('新触发 ID', self.var_trig))
        for i, (label, var) in enumerate(rows, start=2):
            tk.Label(self, text=label, bg='#ffffff', fg='#374151',
                     font=(FONT_UI, 9)).grid(row=i, column=0, sticky='w', padx=12, pady=3)
            tk.Entry(self, textvariable=var, width=24,
                     font=(FONT_MONO, 10)).grid(row=i, column=1, sticky='w',
                                                padx=(4, 12), pady=3)
        tk.Label(self, text='（重复次数 0=只触发一次；1、2… 原版那套含义）',
                 bg='#ffffff', fg='#9ca3af', font=(FONT_UI, 8)).grid(
            row=6, column=1, sticky='w', padx=(4, 12))

        bar = tk.Frame(self, bg='#ffffff')
        bar.grid(row=7, column=0, columnspan=2, sticky='e', padx=12, pady=(10, 12))
        tk.Button(bar, text='取消', width=8, command=self.destroy).pack(side='right')
        tk.Button(bar, text='新建', width=8, command=self._ok).pack(side='right', padx=6)

    def _ok(self):
        try:
            repeat = int(self.var_repeat.get().strip() or '0')
        except ValueError:
            messagebox.showwarning('重复次数', '要写整数', parent=self)
            return
        self.result = {'tag_id': self.var_id.get().strip(),
                       'name': self.var_name.get().strip() or '新标签',
                       'repeat': repeat,
                       'trigger_id': self.var_trig.get().strip()}
        self.destroy()


class _VarsDialog(tk.Toplevel):
    """全局 / 局部变量（`TriggerRuntime.globals_set / locals_set`，都是 `BTreeSet<u32>`）。

    ★★语义（P2-1）：集合里的数字是「**已置位的变量编号**」，**不是变量值**；
      触发事件「局部变量被设置 / 被清除」判定的就是这个集合。
      引擎读档硬校验：全局编号必须 < 50、局部必须 < 100（越界拒载），
      集合有序且无重复 ⇒ 这里只让加/改编号本身，写回时自动按升序排列。
    """

    def __init__(self, master, sess):
        tk.Toplevel.__init__(self, master)
        self.sess = sess
        self.changed = False
        self.title('全局 / 局部变量（已置位的变量编号）')
        self.configure(bg='#ffffff')
        self.transient(master)
        self.minsize(460, 440)
        self._build()
        self._reload()

    def _build(self):
        tk.Label(self, bg='#ffffff', fg='#6b7280', font=(FONT_UI, 9), anchor='w',
                 justify='left', wraplength=430,
                 text='表里每一行是一个「已置位的变量编号」（不是变量值）。\n'
                      '全局编号范围 0–49，局部 0–99；越界或重复编号会被引擎拒载。'
                 ).pack(fill='x', padx=12, pady=(10, 2))
        wrap = tk.Frame(self, bg='#e5e7eb')
        wrap.pack(fill='both', expand=True, padx=12, pady=(4, 6))
        self.tree = ttk.Treeview(wrap, columns=('domain', 'idx', 'value'), show='headings',
                                 height=12)
        for c, t, w, a in (('domain', '域', 70, 'w'), ('idx', '第几个', 70, 'e'),
                           ('value', '置位变量编号', 130, 'e')):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor=a)
        self.tree.pack(fill='both', expand=True, side='left')
        sb = ttk.Scrollbar(wrap, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.tree.bind('<<TreeviewSelect>>', self._pick)

        bar = tk.Frame(self, bg='#ffffff')
        bar.pack(fill='x', padx=12, pady=(0, 6))
        tk.Label(bar, text='变量编号', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_val = tk.StringVar(value='0')
        tk.Entry(bar, textvariable=self.var_val, width=10,
                 font=('Consolas', 10)).pack(side='left', padx=(4, 6))
        tk.Label(bar, text='加到', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_dom = tk.StringVar(value='全局')
        ttk.Combobox(bar, textvariable=self.var_dom, values=['全局', '局部'], width=6,
                     state='readonly').pack(side='left', padx=(4, 6))
        tk.Button(bar, text='新增', width=7, command=self._add).pack(side='left')
        tk.Button(bar, text='改选中', width=8, command=self._set).pack(side='left', padx=4)
        tk.Button(bar, text='删除选中', width=9, command=self._del).pack(side='left')

        foot = tk.Frame(self, bg='#ffffff')
        foot.pack(fill='x', padx=12, pady=(0, 10))
        self.lbl = tk.Label(foot, text='', bg='#ffffff', fg='#6b7280',
                            font=(FONT_UI, 9), anchor='w')
        self.lbl.pack(side='left', fill='x', expand=True)
        tk.Button(foot, text='关闭', width=8, command=self.destroy).pack(side='right')

    def _domain(self):
        return 'globals' if self.var_dom.get().startswith('全') else 'locals'

    def _reload(self):
        self.tree.delete(*self.tree.get_children())
        for dom, label in (('globals', '全局'), ('locals', '局部')):
            for i, v in enumerate(vera_trigger.variables(self.sess, dom)):
                self.tree.insert('', 'end', iid='%s-%d' % (dom, i),
                                 values=(label, i, v))
        self.lbl.config(text='全局已置位 %d 个（0–49）/ 局部已置位 %d 个（0–99）；按升序保存'
                        % (len(vera_trigger.variables(self.sess, 'globals')),
                           len(vera_trigger.variables(self.sess, 'locals'))))

    def _pick(self, _ev=None):
        sel = self.tree.selection()
        if sel:
            self.var_val.set(str(self.tree.item(sel[0], 'values')[2]))
            self.var_dom.set('全局' if sel[0].startswith('globals') else '局部')

    def _value(self):
        txt = self.var_val.get().strip()
        if not txt:
            raise ValueError('请填变量编号（整数）')
        try:
            return int(txt)
        except ValueError:
            raise ValueError('变量编号必须是整数（全局 0–49 / 局部 0–99）')

    def _add(self):
        try:
            vera_trigger.add_variable(self.sess, self._domain(), self._value())
        except Exception as e:                            # noqa: BLE001
            self.lbl.config(text='加不了：%s' % e, fg='#b91c1c')
            return
        self.changed = True
        self._reload()

    def _set(self):
        sel = self.tree.selection()
        if not sel:
            self.lbl.config(text='先选一个', fg='#b45309')
            return
        dom, idx = sel[0].split('-')
        try:
            vera_trigger.set_variable(self.sess, dom, int(idx), self._value())
        except Exception as e:                            # noqa: BLE001
            self.lbl.config(text='改不了：%s' % e, fg='#b91c1c')
            return
        self.changed = True
        self._reload()

    def _del(self):
        sel = self.tree.selection()
        if not sel:
            self.lbl.config(text='先选一个', fg='#b45309')
            return
        dom, idx = sel[0].split('-')
        try:
            vera_trigger.remove_variable(self.sess, dom, int(idx))
        except Exception as e:                            # noqa: BLE001
            self.lbl.config(text='删不了：%s' % e, fg='#b91c1c')
            return
        self.changed = True
        self._reload()


class TagsDialog(tk.Toplevel):
    """标签列表：改名字 / 改 repeat（主触发暂只读，见下）。

    ★为什么不给"改主触发"动的地方：`TagType.trigger` 是 `linked` 链的链头，
      改它等于把链的方向/成员改了；而 `LiveTag.triggers` 放的是**活下标**、
      链里放的是**定义下标**（这档实测就有 活0↔定义1 的错位），两套下标一一对上
      还得处理"同一条触发不能挂两个标签"。盲改九成会触发引擎的
      `outside its retained linked-type order` / `linked by multiple live Tags`。
      等把"按链重建整张标签表"做出来之后再放开。
    """

    def __init__(self, master, sess, on_close=None):
        tk.Toplevel.__init__(self, master)
        self.sess = sess
        self.on_close = on_close
        self.changed = False
        self.title('标签')
        self.configure(bg='#ffffff')
        self.transient(master)
        self.minsize(680, 460)
        self._build()
        self._reload()

    def _build(self):
        wrap = tk.Frame(self, bg='#e5e7eb')
        wrap.pack(fill='both', expand=True, padx=12, pady=(12, 6))
        self.tree = ttk.Treeview(wrap, columns=('id', 'name', 'repeat', 'main', 'n'),
                                 show='headings', height=12)
        for c, t, w, a in (('id', '标签 ID', 120, 'w'), ('name', '名字', 220, 'w'),
                           ('repeat', 'repeat', 70, 'e'), ('main', '主触发', 100, 'e'),
                           ('n', '挂几个触发', 90, 'e')):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor=a, stretch=(c == 'name'))
        self.tree.pack(fill='both', expand=True, side='left')
        sb = ttk.Scrollbar(wrap, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.tree.bind('<<TreeviewSelect>>', self._pick)

        bar = tk.Frame(self, bg='#ffffff')
        bar.pack(fill='x', padx=12, pady=(0, 4))
        tk.Label(bar, text='名字', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_name = tk.StringVar()
        tk.Entry(bar, textvariable=self.var_name, width=26,
                 font=(FONT_UI, 9)).pack(side='left', padx=(4, 4))
        tk.Button(bar, text='改名', width=7, command=self._rename).pack(side='left')
        tk.Label(bar, text='  repeat', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_rep = tk.StringVar()
        tk.Entry(bar, textvariable=self.var_rep, width=6,
                 font=('Consolas', 9)).pack(side='left', padx=(4, 4))
        tk.Button(bar, text='应用', width=6, command=self._set_repeat).pack(side='left')
        tk.Button(bar, text='设主触发…', width=10,
                  command=self._set_main).pack(side='left', padx=(10, 0))
        tk.Button(bar, text='删除标签', width=10,
                  command=self._delete_tag).pack(side='right')

        self.lbl_chain = tk.Label(self, text='', bg='#ffffff', fg='#6b7280',
                                  font=(FONT_UI, 8), anchor='w')
        self.lbl_chain.pack(fill='x', padx=12)
        tk.Label(self, text='「设主触发」可以跨链：把那条链整条移交过来，原标签变瘦/变空，'
                            '本标签原来的链会自动补一个新标签接住（大档上这一步要几十秒）。'
                            '删除标签会连带删掉它挂着的触发。',
                 bg='#ffffff', fg='#9ca3af', font=(FONT_UI, 8), anchor='w',
                 justify='left', wraplength=760).pack(fill='x', padx=12)

        foot = tk.Frame(self, bg='#ffffff')
        foot.pack(fill='x', padx=12, pady=(4, 10))
        self.lbl = tk.Label(foot, text='', bg='#ffffff', fg='#6b7280',
                            font=(FONT_UI, 9), anchor='w')
        self.lbl.pack(side='left', fill='x', expand=True)
        tk.Button(foot, text='关闭', width=8, command=self._close).pack(side='right')

    def _reload(self):
        # ★重填表会丢选中项 —— 记住它，重填后恢复（否则"改名之后接着改 repeat"会
        #   报"先选一个标签"，因为 selection 被 delete 清掉了）
        keep = self.tree.selection()
        keep = keep[0] if keep else None
        self.tree.delete(*self.tree.get_children())
        rows = vera_trigger.tag_ids(self.sess)
        live = vera_trigger.tag_live_triggers(self.sess)
        for (idx, tid, name, rep, main), lv in zip(rows, live):
            self.tree.insert('', 'end', iid=str(idx),
                             values=(tid, name, rep,
                                     '' if main is None else main,
                                     len(lv[3]) if lv else 0))
        if keep and self.tree.exists(keep):
            self.tree.selection_set(keep)
        self.lbl.config(text='共 %d 个标签' % len(rows))

    def _pick(self, _ev=None):
        sel = self.tree.selection()
        if not sel:
            return
        vals = self.tree.item(sel[0], 'values')
        self.var_name.set(vals[1])
        self.var_rep.set(str(vals[2]))

    def _idx(self):
        sel = self.tree.selection()
        if not sel:
            self.lbl.config(text='先选一个标签', fg='#b45309')
            return None
        return int(sel[0])

    def _rename(self):
        i = self._idx()
        if i is None:
            return
        try:
            vera_trigger.set_tag_name(self.sess, i, self.var_name.get().strip())
        except Exception as e:                            # noqa: BLE001
            self.lbl.config(text='改不了：%s' % e, fg='#b91c1c')
            return
        self.changed = True
        self._reload()
        self.lbl.config(text='名字已改（还没写盘）', fg='#1d4ed8')

    def _set_repeat(self):
        i = self._idx()
        if i is None:
            return
        try:
            rep = int(self.var_rep.get().strip() or '0')
        except ValueError:
            self.lbl.config(text='repeat 要写整数', fg='#b45309')
            return
        try:
            vera_trigger.set_tag_repeat(self.sess, i, rep)
        except Exception as e:                            # noqa: BLE001
            self.lbl.config(text='改不了：%s' % e, fg='#b91c1c')
            return
        self.changed = True
        self._reload()
        self.lbl.config(text='repeat 已改（还没写盘）', fg='#1d4ed8')

    def _ask_main_trigger(self, rows, tag_name):
        """弹「选一条触发」→ 返回定义下标（测试里可以替换掉，免得卡在模态上）。"""
        dlg = _ParentDialog(
            self, rows, title='设主触发',
            hint='给标签「%s」选一条触发当链头。可以跨链：目标那条链会整条移交给它'
                 '（原标签变瘦或变空），本标签原来的链会自动补一个新标签接住。'
                 % tag_name)
        self.wait_window(dlg)
        return dlg.result

    def _set_main(self):
        i = self._idx()
        if i is None:
            return
        sc = vera_trigger.scan(self.sess)
        rows = [(t['index'], t['id']) for t in sc['triggers']]
        if not rows:
            self.lbl.config(text='这份档没有触发，换不了链头', fg='#b45309')
            return
        vals = self.tree.item(str(i), 'values')
        pick = self._ask_main_trigger(rows, vals[1])
        if pick is None:
            return
        self.lbl.config(text='正在改…（大档要几十秒）', fg='#6b7280')
        self.update_idletasks()
        try:
            r = vera_trigger.set_tag_main(self.sess, i, pick)
        except Exception as e:                            # noqa: BLE001
            self.lbl.config(text='改不了：%s' % e, fg='#b91c1c')
            return
        self.changed = True
        self._reload()
        msg = '主触发已改成 %d' % pick
        if r['new_tag'] is not None:
            msg += '；旧链补了新标签 #%d（接住 %d 条触发）' % (r['new_tag'], len(r['lost']))
        if r['stolen']:
            msg += '；%d 个标签被抢瘦' % len(r['stolen'])
        self.lbl.config(text=msg + '，还没写盘', fg='#1d4ed8')

    def _delete_tag(self):
        i = self._idx()
        if i is None:
            return
        vals = self.tree.item(str(i), 'values')
        trg = vera_trigger.tag_live_triggers(self.sess)
        n_trig = next((len(t[3]) for t in trg if t[0] == i), 0)
        if not messagebox.askyesno(
                '删除标签',
                '删掉标签「%s」？\n\n它挂着的 %d 条触发会**一起删掉** —— 引擎要求每条存活触发'
                '都得有标签父级，只删标签会留下没爹的触发、载入直接拒。' % (vals[1], n_trig),
                parent=self):
            return
        try:
            vera_trigger.delete_tag(self.sess, i)
        except Exception as e:                            # noqa: BLE001
            self.lbl.config(text='删不了：%s' % e, fg='#b91c1c')
            return
        self.changed = True
        self._reload()
        self.lbl.config(text='已删除标签（连带 %d 条触发），还没写盘' % n_trig, fg='#1d4ed8')

    def _close(self):
        if self.on_close:
            self.on_close(self.changed)
        self.destroy()


class _ParentDialog(tk.Toplevel):
    """选一条触发：可以当"上级"，也可以当标签的链头。"""

    def __init__(self, master, rows, title='设为下级',
                 hint='选择上级触发（本触发将挂到它的链上）'):
        tk.Toplevel.__init__(self, master)
        self.title(title)
        self.configure(bg='#ffffff')
        self.transient(master)
        self.resizable(False, False)
        self.result = None
        self.rows = rows
        tk.Label(self, text=hint, bg='#ffffff', fg='#374151', font=(FONT_UI, 9),
                 justify='left', wraplength=420).pack(anchor='w', padx=12, pady=(12, 4))
        self.var = tk.StringVar()
        self.cmb = ttk.Combobox(self, textvariable=self.var, width=40, state='readonly',
                                values=['%s（定义 %d）' % (t[1], t[0]) for t in rows])
        self.cmb.pack(padx=12, anchor='w')
        if rows:
            self.cmb.current(0)
        bar = tk.Frame(self, bg='#ffffff')
        bar.pack(fill='x', padx=12, pady=12)
        tk.Button(bar, text='取消', width=8, command=self.destroy).pack(side='right')
        tk.Button(bar, text='确定', width=8, command=self._ok).pack(side='right', padx=6)

    def _ok(self):
        i = self.cmb.current()
        if i < 0:
            return
        self.result = self.rows[i][0]
        self.destroy()
