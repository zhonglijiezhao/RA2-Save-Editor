# -*- coding: utf-8 -*-
"""VERA20K 存档 · 「地图」页签（P3-1 地图视图）。

做四件事（路线图 `docs/ROADMAP-全量复刻-20261207.md` P3-1 的最小集）：
  ① 等距地形（`core/vera_map.py` 出 RGB → PNG → `PhotoImage`，与老 `.SAV` 的地图页同一个套路）
  ② 对象点（建筑/载具/步兵/飞机分色）+ 图例
  ③ 点选高亮 + 与「对象」页签联动
  ④ 定位居中（按 iso 坐标或格子坐标跳过去）

★为什么渲染走后台线程：首次要用 `vera_occupancy.map_dims()`，它内部
  `resolve(['sim','session'])` 在 85MB 的档上要跑 11 秒（见 `vera_map.terrain_of` 的注释）。
  之后有缓存只要 0.1 秒。所以页签上先写"正在渲染…"，算完再贴图，绝不卡界面。

★滚轮缩放是**重新渲染**而不是放大位图：位图 1:1 贴在 Canvas 上，
  改变 `scale` 后重画，这样格子边界始终清晰（老地图页签也是这个做法）。
"""

try:
    from diag import swallow as _swallow
except Exception:
    try:
        from core.diag import swallow as _swallow
    except Exception:
        def _swallow(*a, **k):
            pass

import base64
import os
import queue
import threading

import tkinter as tk

import map_render
import vera_map
import vera_occupancy
from tkinter import ttk

FONT_UI = 'Microsoft YaHei UI'

SCALES = ('1', '2', '3', '4', '5')
CAT_ORDER = ('Structure', 'Unit', 'Infantry', 'Aircraft')
CAT_CN = {'Structure': '建筑', 'Unit': '载具', 'Infantry': '步兵', 'Aircraft': '飞机'}


class VeraMapPage(object):
    def __init__(self, host):
        self.host = host
        self.sess = None
        self.objs = []
        self.meta = {}
        self.ready = False
        self.scale = 2
        self.sel = None
        self.picked = None
        self.img = None
        self.cw = self.ch = 0
        self._q = queue.Queue()
        self._busy = False
        self._job = None
        self._drag = None
        self._dirty = False

    # ---------------- 界面 ----------------
    def build(self, parent):
        self.var_scale = tk.StringVar(value=str(self.scale))
        self.var_grid = tk.BooleanVar(value=False)
        self.var_units = tk.BooleanVar(value=True)
        self.var_bldg = tk.BooleanVar(value=True)

        bar = tk.Frame(parent, bg='#ffffff')
        bar.pack(fill='x', padx=2, pady=(8, 4))
        tk.Label(bar, text='比例', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left')
        cb = ttk.Combobox(bar, textvariable=self.var_scale, width=3, state='readonly',
                          values=SCALES)
        cb.pack(side='left', padx=(4, 6))
        cb.bind('<<ComboboxSelected>>', lambda _e: self.set_scale(int(self.var_scale.get())))
        for text, var, cmd in (('格线', self.var_grid, self._toggle_grid),
                               ('单位', self.var_units, lambda: self.draw_marks()),
                               ('建筑', self.var_bldg, lambda: self.draw_marks())):
            tk.Checkbutton(bar, text=text, variable=var, bg='#ffffff',
                           font=(FONT_UI, 9), command=cmd).pack(side='left')
        tk.Button(bar, text='适应窗口', width=9, command=self.fit).pack(side='left', padx=(10, 2))
        tk.Button(bar, text='重画', width=6, command=self.reload).pack(side='left')

        tk.Label(bar, text='  定位', bg='#ffffff', fg='#374151',
                 font=(FONT_UI, 9)).pack(side='left', padx=(12, 0))
        self.var_gx = tk.StringVar()
        self.var_gy = tk.StringVar()
        tk.Label(bar, text='X', bg='#ffffff', fg='#6b7280',
                 font=(FONT_UI, 8)).pack(side='left', padx=(4, 1))
        tk.Entry(bar, textvariable=self.var_gx, width=5,
                 font=('Consolas', 9)).pack(side='left')
        tk.Label(bar, text='Y', bg='#ffffff', fg='#6b7280',
                 font=(FONT_UI, 8)).pack(side='left', padx=(4, 1))
        tk.Entry(bar, textvariable=self.var_gy, width=5,
                 font=('Consolas', 9)).pack(side='left')
        tk.Button(bar, text='跳转', width=6, command=self.goto_xy).pack(side='left', padx=4)

        lg = tk.Frame(parent, bg='#ffffff')
        lg.pack(fill='x', padx=2, pady=(0, 4))
        for cat in CAT_ORDER:
            tk.Label(lg, text='●', bg='#ffffff', fg=vera_map.CAT_COLOR[cat],
                     font=(FONT_UI, 11)).pack(side='left')
            tk.Label(lg, text=CAT_CN[cat] + '  ', bg='#ffffff', fg='#6b7280',
                     font=(FONT_UI, 8)).pack(side='left')
        tk.Label(lg, text='｜ 绿地=地形（越亮越高） 蓝=水（mc=6/2 才算水，'
                          '0/7 都是可走地面） 格线按 1 格描边',
                 bg='#ffffff', fg='#9ca3af', font=(FONT_UI, 8)).pack(side='left')

        wrap = tk.Frame(parent, bg='#12141a')
        wrap.pack(fill='both', expand=True, padx=2)
        self.canvas = tk.Canvas(wrap, bg='#12141a', highlightthickness=0,
                                xscrollincrement=24, yscrollincrement=24)
        ys = ttk.Scrollbar(wrap, orient='vertical', command=self.canvas.yview)
        xs = ttk.Scrollbar(wrap, orient='horizontal', command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
        ys.pack(side='right', fill='y')
        xs.pack(side='bottom', fill='x')
        self.canvas.pack(side='left', fill='both', expand=True)

        self.canvas.bind('<Configure>', self._on_resize)
        self.canvas.bind('<Button-1>', self._on_click)
        self.canvas.bind('<ButtonPress-2>', self._drag_start)
        self.canvas.bind('<B2-Motion>', self._drag_move)
        self.canvas.bind('<ButtonPress-3>', self._drag_start)
        self.canvas.bind('<B3-Motion>', self._drag_move)
        self.canvas.bind('<Motion>', self._on_motion)
        self.canvas.bind('<MouseWheel>', self._on_wheel)
        self.canvas.bind('<Shift-MouseWheel>', self._on_wheel)

        self.lbl = tk.Label(parent, text='打开存档后自动绘制。蓝=水，绿地越亮海拔越高；'
                                        '中键/右键拖动，滚轮缩放，左键点选对象。',
                            bg='#ffffff', fg='#6b7280', font=(FONT_UI, 9), anchor='w')
        self.lbl.pack(fill='x', padx=2, pady=(4, 6))
        self._poll()

    # ---------------- 数据 ----------------
    def set_data(self, sess, objs, refresh=False):
        """解析完（或整组重读后）把最新数据放进来。`refresh=True` 时立即重画。"""
        changed = sess is not self.sess
        self.sess = sess
        self.objs = objs or []
        self.ready = False
        if changed or refresh or not self.img:
            self._dirty = True
            if self._is_visible():
                self.reload()
        elif refresh:
            self.reload()

    def _is_visible(self):
        try:
            return self.host.nb.index(self.host.nb.select()) == self._tab_index()
        except Exception:                                  # noqa: BLE001
            return False

    def _tab_index(self):
        try:
            return self.host.nb.index(self.host.tab_map)
        except Exception:                                  # noqa: BLE001
            return 7

    def reload(self):
        if not self.sess or self._busy:
            return
        self._busy = True
        self.lbl.config(text='正在渲染地图（首次要算地图尺寸，约 11 秒；之后就快了）…',
                        fg='#6b7280')
        sess, scale, grid = self.sess, self.scale, bool(self.var_grid.get())

        def work():
            try:
                w, h, buf, meta = vera_map.render(sess, scale=scale, grid=grid)
                png = map_render.to_png(w, h, buf, level=1)
                self._q.put(('img', w, h, png, meta))
            except Exception as e:                          # noqa: BLE001
                import traceback
                self._q.put(('err', '%s: %s' % (type(e).__name__, e),
                             traceback.format_exc()[-800:]))
        threading.Thread(target=work, daemon=True).start()

    def _poll(self):
        try:
            while True:
                msg = self._q.get_nowait()
                if msg[0] == 'img':
                    self._on_img(msg[1], msg[2], msg[3], msg[4])
                elif msg[0] == 'err':
                    self._busy = False
                    self.lbl.config(text='渲染失败：%s' % msg[1], fg='#b91c1c')
                    self.canvas.delete('all')
                    self.canvas.create_text(16, 16, anchor='nw', fill='#fca5a5',
                                            width=880, justify='left',
                                            text='地图渲染出错（把这段发给开发者）：\n\n' + msg[2])
        except queue.Empty:
            _swallow()
        except Exception as e:                              # noqa: BLE001
            self.lbl.config(text='消息异常：%s' % e, fg='#b91c1c')
        self.canvas.after(120, self._poll)

    def _on_img(self, w, h, png, meta):
        self._busy = False
        self.meta = meta
        self.cw, self.ch = w, h
        try:
            self.img = tk.PhotoImage(data=base64.b64encode(png))
        except tk.TclError:                                 # 退路：落盘再读
            import tempfile
            fp = os.path.join(tempfile.gettempdir(), '_vera_mapview.png')
            with open(fp, 'wb') as f:
                f.write(png)
            self.img = tk.PhotoImage(file=fp)
        self.ready = True
        self._dirty = False
        self.canvas.delete('all')
        self.canvas.create_image(0, 0, anchor='nw', image=self.img, tags=('bg',))
        self.canvas.configure(scrollregion=(0, 0, w, h))
        self.draw_marks()
        ter = '有' if meta.get('has_terrain') else '无（只画了网格）'
        self.lbl.config(
            text='地图 %dx%d 格 · iso %dx%d · 比例 %d · 地形%s · 对象 %d 个'
                 '　｜　中键/右键拖动、滚轮缩放、左键点选'
                 % (meta.get('W') or 0, meta.get('H') or 0, meta.get('S') or 0,
                    meta.get('S') or 0, meta.get('scale') or 0, ter, len(self.objs)),
            fg='#047857')

    # ---------------- 对象点 ----------------
    def draw_marks(self):
        if not self.ready:
            return
        self.canvas.delete('mark')
        self.canvas.delete('sel')
        S = self.meta.get('S') or 0
        s = self.meta.get('scale') or 2
        if not S:
            return
        show_u = bool(self.var_units.get())
        show_b = bool(self.var_bldg.get())
        r = max(2.0, 1.6 * s)
        n = 0
        for o in self.objs:
            cat = o.get('cat')
            if cat == 'Structure':
                if not show_b:
                    continue
                d = r * 1.7
                shape = 'rect'
            else:
                if not show_u:
                    continue
                d = r
                shape = 'oval'
            px, py = vera_map.iso_to_px(o['rx'], o['ry'], s, S)
            c = vera_map.CAT_COLOR.get(cat, '#ffffff')
            if shape == 'rect':
                self.canvas.create_rectangle(px - d, py - d, px + d, py + d,
                                             fill=c, outline='#ffffff', width=1,
                                             tags=('mark',))
            else:
                self.canvas.create_oval(px - d, py - d, px + d, py + d,
                                        fill=c, outline='', tags=('mark',))
            n += 1
        if self.picked is not None:
            self._draw_sel()
        self.canvas.tag_raise('mark')
        self.canvas.tag_raise('sel')

    def _draw_sel(self):
        self.canvas.delete('sel')
        o = self.picked
        if not o:
            return
        S = self.meta.get('S') or 0
        s = self.meta.get('scale') or 2
        px, py = vera_map.iso_to_px(o['rx'], o['ry'], s, S)
        d = max(9.0, 4.0 * s)
        self.canvas.create_oval(px - d, py - d, px + d, py + d,
                                outline='#ffffff', width=2, tags=('sel',))
        self.canvas.create_oval(px - d - 2, py - d - 2, px + d + 2, py + d + 2,
                                outline='#111827', width=1, tags=('sel',))

    # ---------------- 交互 ----------------
    def _on_resize(self, _ev=None):
        if self.ready:
            self.canvas.configure(scrollregion=(0, 0, self.cw, self.ch))

    def _on_wheel(self, ev):
        d = 1 if (ev.delta > 0 or ev.num == 4) else -1
        self.set_scale(self.scale + d)

    def set_scale(self, sc):
        sc = max(1, min(5, int(sc)))
        if sc == self.scale:
            return
        keep = self._view_iso_center()
        self.scale = sc
        self.var_scale.set(str(sc))
        self.reload()
        if keep:
            # 渲染完成后按同一个 iso 中心重新居中：等 _on_img 时再调，这里先记住
            self._pending_center = keep

    def _view_iso_center(self):
        if not self.ready or not self.meta.get('S'):
            return None
        try:
            x0 = self.canvas.canvasx(0)
            y0 = self.canvas.canvasy(0)
            x1 = x0 + self.canvas.winfo_width()
            y1 = y0 + self.canvas.winfo_height()
        except Exception:                                  # noqa: BLE001
            return None
        return vera_map.px_to_iso((x0 + x1) / 2.0, (y0 + y1) / 2.0,
                                  self.meta.get('scale') or 2, self.meta['S'])

    def fit(self):
        self.set_scale(1)
        self.after_idle_center(0.5, 0.5)
        self.canvas.xview_moveto(0.5)
        self.canvas.yview_moveto(0.5)

    def after_idle_center(self, fx, fy):
        try:
            self.canvas.xview_moveto(max(0.0, min(1.0, fx)))
            self.canvas.yview_moveto(max(0.0, min(1.0, fy)))
        except Exception:                                  # noqa: BLE001
            _swallow()

    def goto_xy(self):
        if not self.ready:
            return
        S = self.meta.get('S') or 0
        try:
            rx = int(self.var_gx.get().strip() or 0)
            ry = int(self.var_gy.get().strip() or 0)
        except ValueError:
            self.lbl.config(text='定位要两个整数（存档里的 X / Y 坐标）', fg='#b91c1c')
            return
        self.center_on_px(*vera_map.iso_to_px(rx, ry, self.meta.get('scale') or 2, S))
        self.lbl.config(text='已定位到 X=%d Y=%d' % (rx, ry), fg='#047857')

    def center_on_px(self, px, py):
        if not self.cw or not self.ch:
            return
        try:
            vw = self.canvas.winfo_width()
            vh = self.canvas.winfo_height()
        except Exception:                                  # noqa: BLE001
            return
        self.canvas.xview_moveto(max(0.0, min(1.0, (px - vw / 2.0) / float(self.cw))))
        self.canvas.yview_moveto(max(0.0, min(1.0, (py - vh / 2.0) / float(self.ch))))

    def center_on_obj(self, o):
        if not self.ready:
            return
        S = self.meta.get('S') or 0
        self.center_on_px(*vera_map.iso_to_px(o['rx'], o['ry'],
                                             self.meta.get('scale') or 2, S))
        self.picked = o
        self._draw_sel()

    def _on_motion(self, ev):
        if not self.ready:
            return
        S = self.meta.get('S') or 0
        if not S:
            return
        px = self.canvas.canvasx(ev.x)
        py = self.canvas.canvasy(ev.y)
        rx, ry = vera_map.px_to_iso(px, py, self.meta.get('scale') or 2, S)
        ix, iy = int(round(rx)), int(round(ry))
        cell = vera_occupancy.iso_to_cell(ix, iy, self.meta.get('W') or 0) \
            if self.meta.get('W') else None
        txt = '鼠标 X=%d Y=%d' % (ix, iy)
        if cell:
            txt += '　格子 (%d, %d)' % cell
        self.lbl.config(text=txt, fg='#6b7280')

    def _on_click(self, ev):
        if not self.ready or not self.objs:
            return
        S = self.meta.get('S') or 0
        s = self.meta.get('scale') or 2
        px = self.canvas.canvasx(ev.x)
        py = self.canvas.canvasy(ev.y)
        best = None
        bd = None
        for o in self.objs:
            ox, oy = vera_map.iso_to_px(o['rx'], o['ry'], s, S)
            d = (ox - px) ** 2 + (oy - py) ** 2
            if bd is None or d < bd:
                bd = d
                best = o
        if bd is not None and bd <= max(14.0, 5.0 * s) ** 2:
            self.picked = best
            self._draw_sel()
            self.lbl.config(
                text='%s %s · %s · HP %s · X=%d Y=%d · 实体 %s'
                     % (CAT_CN.get(best.get('cat'), best.get('cat')), best.get('type'),
                        best.get('owner'), best.get('health'), best.get('rx'),
                        best.get('ry'), best.get('id')),
                fg='#111827')
            try:
                self.host.select_object(best)
            except Exception:                              # noqa: BLE001
                _swallow()
        else:
            self.picked = None
            self.canvas.delete('sel')

    def _drag_start(self, ev):
        self.canvas.scan_mark(ev.x, ev.y)

    def _drag_move(self, ev):
        self.canvas.scan_dragto(ev.x, ev.y, gain=1)

    def _toggle_grid(self):
        self.reload()
