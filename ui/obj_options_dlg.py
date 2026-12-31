# -*- coding: utf-8 -*-
"""地编「建筑选项 / 单位选项」同款弹窗（2026-12-27）

由「地图 · 选位」页**双击地图上的建筑或单位**直接弹出（入口只有这一个，不加列表/搜索）。
字段严格按玩家清单：
  · 建筑：所属方、生命值、面向、AI变卖、耗能/工作、AI修复、关联标签
  · 单位：所属方、生命值、面向、关联标签

按钮只有「取消」「确定」（与地编一致）：
  · 确定 = 原地写内存并关窗（不弹保存框，玩家之后自行「另存为 / 保存」）；
  · 取消 = 放弃本次改动直接关窗。
窗口不独占输入（玩家可以不关窗继续双击地图上的另一个建筑/单位，窗口会切到新的对象）。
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
import sys
import tkinter as tk
from tkinter import ttk

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (_ROOT, os.path.join(_ROOT, 'core')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from ui.msg import messagebox                  # noqa: E402
import obj_options as oo                       # noqa: E402


class ObjectOptionsDialog(tk.Toplevel):
    """仿地编建筑/单位选项小窗（单例复用：双击新对象时切换到新对象）。"""

    def __init__(self, master, doc):
        super().__init__(master)
        self.app = master
        self.doc = doc
        self._cur_opt = None
        self._form_houses = []
        self._form_tags = []
        self._tag_choices = None
        # ★2026-12-31：transient 必须挂主窗口 Toplevel（以前传页签 Frame 会报错被吞，
        #   弹窗不随主窗口置顶 ⇒ 主窗口一激活就把弹窗压在底下，玩家以为「没弹出来」）
        self._app_top = master.winfo_toplevel() if hasattr(master, 'winfo_toplevel') else master
        self._placed_once = False

        try:
            self.transient(self._app_top)
        except Exception:
            _swallow()
        self.resizable(True, False)
        self.protocol('WM_DELETE_WINDOW', self._on_close)
        self.bind('<Escape>', lambda e: self._on_close())
        self.bind('<Return>', lambda e: self._apply_and_close())

    def load_target(self, kind, ref):
        """把窗口切到指定对象并刷新全部控件。kind='building'|'unit'，ref=base 或单位记录 off。"""
        doc = getattr(self.app, 'doc', None) or self.doc
        self.doc = doc
        if self._tag_choices is None:
            self._tag_choices = oo.tag_choices(doc)
        if kind == 'building':
            opt = oo.get_building_options(doc, ref, tag_choices_list=self._tag_choices)
        else:
            opt = oo.get_unit_options(doc, ref, tag_choices_list=self._tag_choices)
        self._cur_opt = opt
        self.title('%s选项 — %s @(%s,%s)' % (
            '建筑' if kind == 'building' else '单位', opt['type'],
            opt['x'] if opt['x'] is not None else '?', opt['y'] if opt['y'] is not None else '?'))
        self._build_ui()
        # ★2026-12-31：首次打开定位到鼠标右下方（避免以前默认贴在屏幕左上角 (0,0) 看不见）；
        #   之后复用窗口时保持玩家摆好的位置不动，只切内容。
        if not self._placed_once:
            self._place_near_pointer()
            self._placed_once = True
        self._bring_front()
        return opt

    def _place_near_pointer(self):
        """把窗口放在鼠标附近（右侧放不下就放左侧），并夹在屏幕可见范围内。"""
        try:
            self.update_idletasks()
            w = max(540, int(self.winfo_width() or self.winfo_reqwidth()))
            h = max(200, int(self.winfo_height() or self.winfo_reqheight()))
            px, py = int(self.winfo_pointerx()), int(self.winfo_pointery())
            sw, sh = int(self.winfo_screenwidth()), int(self.winfo_screenheight())
            x, y = px + 28, py + 24
            if x + w > sw - 8:
                x = px - w - 28
            x = max(8, min(int(x), max(8, sw - w - 8)))
            if y + h > sh - 48:
                y = py - h - 24
            y = max(8, min(int(y), max(8, sh - h - 48)))
            self.geometry('%dx%d+%d+%d' % (w, h, int(x), int(y)))
        except Exception:
            _swallow()

    def _bring_front(self):
        """显示并提到主窗口上方（transient 保证不被主窗口盖住，Windows 下再闪一次置顶确保到前台）。"""
        try:
            self.deiconify()
        except Exception:
            _swallow()
        top = getattr(self, '_app_top', None)
        try:
            if top is not None and top.winfo_exists():
                self.lift(top)
            else:
                self.lift()
        except Exception:
            _swallow()
        try:
            if os.name == 'nt':
                self.attributes('-topmost', True)
                self.update_idletasks()
                self.attributes('-topmost', False)
                if top is not None and top.winfo_exists():
                    self.lift(top)
        except Exception:
            _swallow()
        try:
            self.focus_force()
        except Exception:
            try:
                self.focus_set()
            except Exception:
                _swallow()

    def _build_ui(self):
        for w in self.winfo_children():
            w.destroy()
        opt = self._cur_opt
        is_bld = opt['kind'] == 'building'

        outer = ttk.Frame(self, padding=(16, 14))
        outer.pack(fill='both', expand=True)
        outer.columnconfigure(1, weight=1)
        outer.columnconfigure(3, weight=1)

        # 行 0：所属方 | AI修复（仅建筑）
        ttk.Label(outer, text='所属方:').grid(row=0, column=0, sticky='w', pady=6)
        self.cb_house = ttk.Combobox(outer, state='readonly', width=26)
        self.cb_house.grid(row=0, column=1, sticky='w', padx=(8, 22), pady=6)
        if is_bld:
            ttk.Label(outer, text='AI修复:').grid(row=0, column=2, sticky='e', pady=6)
            self.cb_repair = ttk.Combobox(outer, state='readonly', width=12, values=('0', '1'))
            self.cb_repair.grid(row=0, column=3, sticky='w', padx=(8, 0), pady=6)

        # 行 1：生命值 [输入框] /满血 (百分比)
        ttk.Label(outer, text='生命值:').grid(row=1, column=0, sticky='w', pady=6)
        hp_f = ttk.Frame(outer)
        hp_f.grid(row=1, column=1, sticky='w', padx=(8, 22), pady=6)
        self.hp_var = tk.StringVar(value=str(opt['hp']))
        self.ent_hp = ttk.Entry(hp_f, textvariable=self.hp_var, width=10)
        self.ent_hp.pack(side='left')
        self.lbl_hp_max = ttk.Label(hp_f, text='')
        self.lbl_hp_max.pack(side='left', padx=(8, 0))
        self.hp_var.trace_add('write', lambda *a: self._update_hp_ratio())

        # 行 2：面向
        ttk.Label(outer, text='面向:').grid(row=2, column=0, sticky='w', pady=6)
        self.cb_facing = ttk.Combobox(outer, state='readonly', width=16,
                                     values=list(oo.FACING_CHOICES))
        self.cb_facing.grid(row=2, column=1, sticky='w', padx=(8, 22), pady=6)

        r_tag = 3
        if is_bld:
            # 行 3：AI变卖
            ttk.Label(outer, text='AI变卖:').grid(row=3, column=0, sticky='w', pady=6)
            self.cb_sell = ttk.Combobox(outer, state='readonly', width=16, values=('0', '1'))
            self.cb_sell.grid(row=3, column=1, sticky='w', padx=(8, 22), pady=6)

            # 行 4：耗能/工作（右侧放发电/状态提示）
            ttk.Label(outer, text='耗能/工作:').grid(row=4, column=0, sticky='w', pady=6)
            self.cb_power = ttk.Combobox(outer, state='readonly', width=16, values=('0', '1'))
            self.cb_power.grid(row=4, column=1, sticky='w', padx=(8, 22), pady=6)
            pnote = ''
            if (opt.get('power') or 0) > 0:
                pnote = '⚡ 发电建筑，引擎强制通电'
            self.lbl_power_tip = ttk.Label(outer, text=pnote,
                                           foreground='#B26A00' if pnote else '#666666')
            self.lbl_power_tip.grid(row=4, column=2, columnspan=2, sticky='w', pady=6)
            r_tag = 5

        # 关联标签（独占一整行，与截图一致）
        ttk.Label(outer, text='关联标签:').grid(row=r_tag, column=0, sticky='w', pady=(12, 6))
        tag_f = ttk.Frame(outer)
        tag_f.grid(row=r_tag, column=1, columnspan=3, sticky='ew', padx=(8, 0), pady=(12, 6))
        tag_f.columnconfigure(0, weight=1)
        self.cb_tag = ttk.Combobox(tag_f, state='readonly')
        self.cb_tag.grid(row=0, column=0, sticky='ew')
        self.lbl_tag_sub = ttk.Label(outer, text='', foreground='#666666')
        self.lbl_tag_sub.grid(row=r_tag + 1, column=1, columnspan=3, sticky='w', padx=(8, 0))

        # 底部：取消 / 确定（右对齐，地编同款）
        brow = ttk.Frame(outer)
        brow.grid(row=r_tag + 2, column=0, columnspan=4, sticky='ew', pady=(18, 2))
        self.btn_ok = ttk.Button(brow, text='确定', width=10, command=self._apply_and_close)
        self.btn_ok.pack(side='right')
        self.btn_cancel = ttk.Button(brow, text='取消', width=10, command=self._on_close)
        self.btn_cancel.pack(side='right', padx=(0, 10))

        self._fill_form(opt)
        self.update_idletasks()
        # 调整窗口尺寸贴合内容
        w = max(self.winfo_reqwidth() + 8, 540)
        h = self.winfo_reqheight() + 8
        self.geometry('%dx%d' % (w, h))

    def _fill_form(self, opt):
        # 所属方
        houses = list(opt['houses'])
        if not any(h[0] == opt['house_key'] for h in houses):
            houses.insert(0, (opt['house_key'], opt['house_label'] or ('0x%08X' % opt['house_key']), ''))
        self._form_houses = houses
        self.cb_house['values'] = [h[1] for h in houses]
        self.cb_house.current(next((i for i, h in enumerate(houses) if h[0] == opt['house_key']), 0))

        self.hp_var.set(str(opt['hp']))
        self._update_hp_ratio()
        self.cb_facing.current(opt['facing_idx'])

        if opt['kind'] == 'building':
            self.cb_sell.set(str(opt['sellable']))
            self.cb_power.set(str(opt['power_on']))
            self.cb_repair.set(str(opt['repairable']))

        choices = list(self._tag_choices)
        self._tag_keep_only_key = False
        if opt['tag_key'] and not any(c['key'] == opt['tag_key'] for c in choices):
            # 当前挂着的标签节点已不在存档（例如已执行销毁）：保留一项占位，不改动即不动它
            choices = choices[:1] + [{'key': opt['tag_key'],
                                      'label': '⚠ 原关联标签（节点已销毁，键 %08X）' % opt['tag_key'],
                                      'keep_only': True}] + choices[1:]
        self._form_tags = choices
        self.cb_tag['values'] = [c['label'] for c in choices]
        tidx = next((i for i, c in enumerate(choices) if c['key'] == opt['tag_key']), 0)
        self.cb_tag.current(tidx)
        self._update_tag_sub()

        self.cb_tag.bind('<<ComboboxSelected>>', lambda e: self._update_tag_sub())

    def _update_hp_ratio(self):
        if not self._cur_opt:
            return
        try:
            hp = int(self.hp_var.get())
        except Exception:
            self.lbl_hp_max.config(text='/ 无效')
            return
        mx = self._cur_opt.get('max_hp') or 0
        if mx > 0:
            self.lbl_hp_max.config(text='/%d (%.0f%%)' % (mx, 100.0 * hp / mx))
        else:
            self.lbl_hp_max.config(text='/ 未知满血')

    def _update_tag_sub(self):
        ti = self.cb_tag.current()
        if 0 <= ti < len(self._form_tags):
            c = self._form_tags[ti]
            if c['key']:
                self.lbl_tag_sub.config(text='挂接计数：%d' % (c.get('count') or 0))
            else:
                self.lbl_tag_sub.config(text='未挂接触发标签')

    def _apply_and_close(self):
        opt = self._cur_opt
        if not opt or not self.doc:
            self._on_close()
            return
        try:
            hp = int(self.hp_var.get().strip())
        except Exception:
            messagebox.showerror('输入有误', '生命值必须是整数。', parent=self)
            return
        if hp < 1 or hp > 1000000:
            messagebox.showerror('输入有误', '生命值应在 1..1000000 之间。', parent=self)
            return
        hi = self.cb_house.current()
        ti = self.cb_tag.current()
        fi = self.cb_facing.current()
        if hi < 0 or ti < 0 or fi < 0:
            return
        house_key = self._form_houses[hi][0]
        tag_choice = self._form_tags[ti]
        tag_key = opt['tag_key'] if tag_choice.get('keep_only') else tag_choice['key']

        try:
            if opt['kind'] == 'building':
                r = oo.apply_building_options(
                    self.doc, opt['base'], house_key=house_key, hp=hp, facing_idx=fi,
                    sellable=int(self.cb_sell.get()), power_on=int(self.cb_power.get()),
                    repairable=int(self.cb_repair.get()), tag_key=tag_key)
            else:
                r = oo.apply_unit_options(
                    self.doc, opt['off'], house_key=house_key, hp=hp, facing_idx=fi, tag_key=tag_key)
        except Exception as e:
            messagebox.showerror('修改失败（未写入）', str(e), parent=self)
            return

        # 刷新主窗口标题（未保存 * 号）与状态栏
        try:
            self.app._refresh_title()
        except Exception:
            _swallow()
        try:
            msg = '；'.join(r['report']) if r['report'] else '数值无变化'
            self.app.status.set('✅ %s %s：%s（尚未保存）' % (
                opt['type'],
                ('(%d,%d)' % (opt['x'], opt['y'])) if opt['x'] is not None else '',
                msg))
        except Exception:
            _swallow()
        try:
            if r['report']:
                self.app._gift_log('[对象选项] %s %s' % (opt['type'], '；'.join(r['report'])))
        except Exception:
            _swallow()
        if r.get('warnings'):
            messagebox.showwarning('已写入，但有提示', '\n'.join(r['warnings']), parent=self)

        # 刷新地图显示（若地图页已渲染）
        try:
            mv_st = getattr(self.app, 'mv_state', None)
            if mv_st is not None:
                mv_st['blds'] = self.doc.buildings()
                mv_st['udata'] = None     # 朝向/所属方改动后单位缓存一并作废
                if getattr(self.app, 'mv_canvas', None) is not None and (mv_st.get('ok') or mv_st.get('sel')):
                    self.app.mv_render()
                if mv_st.get('sel') and hasattr(self.app, '_mv_power_refresh'):
                    self.app._mv_power_refresh()
                if mv_st.get('sel') and hasattr(self.app, 'mv_info'):
                    self.app.mv_info.config(text=self.app._mv_info_text(*mv_st['sel']))
        except Exception:
            _swallow()
        self._on_close()

    def _on_close(self):
        if getattr(self.app, '_objopt_win', None) is self:
            self.app._objopt_win = None
        try:
            self.destroy()
        except Exception:
            _swallow()


def open_obj_options(app, kind, ref):
    """双击入口：打开（或复用）选项小窗并定位到指定建筑/单位。"""
    doc = getattr(app, 'doc', None)
    if not doc:
        return None
    win = getattr(app, '_objopt_win', None)
    if win is None or not win.winfo_exists():
        win = ObjectOptionsDialog(app, doc)
        app._objopt_win = win
    try:
        win.load_target(kind, ref)
    except Exception as e:
        messagebox.showerror('读取对象失败', str(e), parent=app)
        win._on_close()
        return None
    return win
