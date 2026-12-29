# -*- coding: utf-8 -*-
"""武器槽编辑窗（`ProcessedType.weapon_slots`）。

★★ 这里改的是**存档里的规则**，不是 rulesmd
    VERA 把合并后的结果整份存进存档（`registry_state.families`），载入时
    `object.weapon_list = slots.base()` 直接用。所以改完存盘、进游戏重打，
    伤害/射程/弹道都按新武器走，**不用动 ini、不用改 rules_hash**。

★槽位语义（跟引擎一致，别按 ini 键名想）
    base[0] = 引擎的 Primary（`TurretCount>0` 的类型来自 `Weapon1=`，否则来自 `Primary=`）
    base[1] = Secondary，elite[0]/elite[1] = 精英版主/副
    base[2..17] = Ares 的 `Weapon3..Weapon18`
    `extra_base/extra_elite` 是 Ares 19+ 的变长尾巴，本窗只读（不同步长度，怕把计数弄坏）。

★武器名必须是 Weapon 家族里的类型 ID，写错名字＝武器解析不出来＝等于没装，
  所以输入框带下拉候选 + 实时「存在/不存在」提示。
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

import vera_weapon
from tkinter import messagebox
from tkinter import ttk

FONT_UI = 'Microsoft YaHei UI'

GROUPS = (('base', '基础'), ('elite', '精英'))
SLOT_HINT = {0: '（主武器）', 1: '（副武器）'}


class WeaponDialog(tk.Toplevel):
    def __init__(self, master, sess, row, on_close=None, on_change=None):
        tk.Toplevel.__init__(self, master)
        self.sess = sess
        self.row = row
        self.on_close = on_close
        # ★改一次就通知父窗口置 dirty + 刷表：别等关窗才告诉人家"改过了"
        self.on_change = on_change
        self.changed = False
        self.names = list(vera_weapon.scan(sess)['weapons'])
        self.title('武器槽 —— %s（%s）' % (row['name'], row['family']))
        self.configure(bg='#ffffff')
        self.transient(master)
        self.minsize(600, 480)
        self._build()
        self._reload()

    # ---- 界面 ----
    def _build(self):
        tk.Label(self, text='改的是存档里的类型表（合并后的结果），存盘后进游戏重打就生效。'
                            '槽位 0/1 就是引擎的 Primary/Secondary。'
                            '改动会顺带把规则摘要置 0（引擎当作"转换过的存档"）。',
                 bg='#ffffff', fg='#6b7280', font=(FONT_UI, 9), justify='left',
                 wraplength=560).pack(anchor='w', padx=12, pady=(12, 6))

        wrap = tk.Frame(self, bg='#e5e7eb')
        wrap.pack(fill='both', expand=True, padx=12)
        self.tree = ttk.Treeview(wrap, columns=('grp', 'idx', 'name'),
                                 show='headings', height=12)
        for c, t, w, a in (('grp', '组', 70, 'w'), ('idx', '槽', 60, 'e'),
                           ('name', '武器', 380, 'w')):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor=a, stretch=(c == 'name'))
        sb = ttk.Scrollbar(wrap, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.tree.pack(fill='both', expand=True, side='left')
        self.tree.bind('<<TreeviewSelect>>', self._pick)
        self.tree.bind('<Double-1>', lambda _e: self._focus_name())

        bar = tk.Frame(self, bg='#ffffff')
        bar.pack(fill='x', padx=12, pady=(8, 2))
        tk.Label(bar, text='槽位', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_slot = tk.StringVar()
        self.cb_slot = ttk.Combobox(bar, textvariable=self.var_slot, width=18,
                                    state='readonly', font=(FONT_UI, 9))
        self.cb_slot.pack(side='left', padx=(4, 10))
        tk.Label(bar, text='武器', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        self.var_name = tk.StringVar()
        self.cb_name = ttk.Combobox(bar, textvariable=self.var_name, width=24,
                                    font=('Consolas', 9))
        self.cb_name['values'] = self.names
        self.cb_name.pack(side='left', padx=(4, 6))
        self.cb_name.bind('<KeyRelease>', lambda _e: self._hint())

        bar2 = tk.Frame(self, bg='#ffffff')
        bar2.pack(fill='x', padx=12, pady=(2, 2))
        self.lbl_hint = tk.Label(bar2, text='', bg='#ffffff', fg='#6b7280',
                                 font=(FONT_UI, 9), anchor='w')
        self.lbl_hint.pack(side='left', fill='x', expand=True)
        tk.Button(bar2, text='写入', width=8,
                  command=self._apply).pack(side='right', padx=4)
        tk.Button(bar2, text='清空该槽', width=10,
                  command=self._clear).pack(side='right')

        tk.Label(self, text='基础/精英 2..17 是 Ares 的 Weapon3..18；'
                            'extra_base / extra_elite（19+ 槽）只读。'
                            '想写空槽就直接改上面的「槽位」再输入名字。',
                 bg='#ffffff', fg='#9ca3af', font=(FONT_UI, 8),
                 anchor='w').pack(fill='x', padx=12, pady=(4, 0))

        foot = tk.Frame(self, bg='#ffffff')
        foot.pack(fill='x', padx=12, pady=(6, 10))
        self.lbl = tk.Label(foot, text='', bg='#ffffff', fg='#6b7280',
                            font=(FONT_UI, 9), anchor='w')
        self.lbl.pack(side='left', fill='x', expand=True)
        tk.Button(foot, text='关闭', width=8,
                  command=self._close).pack(side='right')
        self._fill_slot_box()

    def _fill_slot_box(self):
        vals = []
        for g, t in GROUPS:
            for i in range(vera_weapon.SLOT_COUNT):
                vals.append('%s %d%s' % (t, i, SLOT_HINT.get(i, '')))
        self.cb_slot['values'] = vals
        self.cb_slot.current(0)

    # ---- 读 ----
    def _reload(self):
        self.tree.delete(*self.tree.get_children())
        i = 0
        for grp, idx, name in vera_weapon.edit_slots(self.row):
            self.tree.insert('', 'end', iid=str(i), values=(
                '基础' if grp == 'base' else '精英', idx, name or '—'))
            i += 1
        extra = [s['name'] for s in self.row['extra_base'] if s['name']]
        if extra:
            self.tree.insert('', 'end', iid=str(i),
                             values=('扩展', '19+', ', '.join(extra[:6])))
        kids = self.tree.get_children()
        if kids:
            self.tree.selection_set(kids[0])
            self._pick()
        self.lbl.config(text='%s：基础 %d 个有值 / 精英 %d 个有值；weapon_count=%d  turret=%d'
                             % (self.row['name'],
                                sum(1 for s in self.row['base'] if s['name']),
                                sum(1 for s in self.row['elite'] if s['name']),
                                self.row['weapon_count'], self.row['turret']),
                        fg='#374151')

    def _pick(self, _ev=None):
        sel = self.tree.selection()
        if not sel:
            return
        vals = self.tree.item(sel[0], 'values')
        if not vals or vals[0] == '扩展':
            return
        grp = 0 if vals[0] == '基础' else 1
        idx = int(vals[1])
        self.cb_slot.current(grp * vera_weapon.SLOT_COUNT + idx)
        self.var_name.set('' if vals[2] == '—' else vals[2])
        self._hint()

    def _focus_name(self):
        self.cb_name.focus_set()
        self.cb_name.select_range(0, 'end')

    # ---- 提示 ----
    def _hint(self):
        name = (self.var_name.get() or '').strip()
        if not name:
            self.lbl_hint.config(text='留空 = 清空这个槽', fg='#6b7280')
            return
        if vera_weapon.known_weapon(self.sess, name):
            self.lbl_hint.config(text='✔ %s 在存档的 Weapon 家族里' % name, fg='#047857')
        else:
            self.lbl_hint.config(text='⚠ %s 不是这份存档里的武器类型 —— 装上去也解析不出来'
                                      % name, fg='#b45309')

    # ---- 写 ----
    def _current(self):
        cur = self.cb_slot.current()
        if cur < 0:
            return None, None
        grp = 'base' if cur < vera_weapon.SLOT_COUNT else 'elite'
        return grp, cur % vera_weapon.SLOT_COUNT

    def _apply(self):
        grp, idx = self._current()
        if grp is None:
            return
        name = (self.var_name.get() or '').strip()
        if not name:
            self._clear()
            return
        if not vera_weapon.known_weapon(self.sess, name):
            if not messagebox.askyesno(
                    '武器名不存在',
                    '%s 不在这份存档的 Weapon 类型表里。\n'
                    '装上去引擎也解析不出武器，等于没装。\n\n仍然写入吗？' % name,
                    parent=self):
                return
        try:
            n = vera_weapon.set_many(self.sess, [(self.row, grp, idx, name)])
        except Exception as e:                            # noqa: BLE001
            messagebox.showerror('写不了', '%s: %s' % (type(e).__name__, e), parent=self)
            return
        if not n:
            self.lbl.config(text='没变化（那个槽本来就是 %s）' % name, fg='#b45309')
            return
        self.changed = True
        self._reload()
        self._notify()
        self.lbl.config(text='已把 %s %d 写成 %s；还没存盘'
                             % ('基础' if grp == 'base' else '精英', idx, name),
                        fg='#1d4ed8')

    def _clear(self):
        grp, idx = self._current()
        if grp is None:
            return
        slot = vera_weapon.slot_of(self.row, grp, idx)
        if slot is None or slot['name'] is None:
            self.lbl.config(text='那个槽本来就是空的', fg='#b45309')
            return
        try:
            vera_weapon.set_many(self.sess, [(self.row, grp, idx, None)])
        except Exception as e:                            # noqa: BLE001
            messagebox.showerror('清不掉', '%s: %s' % (type(e).__name__, e), parent=self)
            return
        self.changed = True
        self.var_name.set('')
        self._reload()
        self._notify()
        self.lbl.config(text='已清空 %s %d；还没存盘'
                             % ('基础' if grp == 'base' else '精英', idx), fg='#1d4ed8')

    def _notify(self):
        if self.on_change:
            try:
                self.on_change()
            except Exception:                             # noqa: BLE001
                _swallow()

    def _close(self):
        if self.on_close:
            self.on_close(self.changed)
        self.destroy()
