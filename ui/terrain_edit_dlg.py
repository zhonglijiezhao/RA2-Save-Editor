# -*- coding: utf-8 -*-
"""覆盖物 / 弹坑 / 地形对象（树/石）编辑小窗（2026-12-31）

由「地图」页右键菜单「🛠 覆盖物 / 树 新建与清理…」或「选中格」区的「🌳 覆盖物/树…」按钮打开。
非模态、单例复用：
  · 玩家在地图上单击格子时，窗口自动跟随同步目标格；
  · 所有操作只改内存，不自动写盘（玩家自行「另存为…」或「保存」）；
  · 桥梁/桥面、矿脉类首版按约定不支持删建（按钮/接口会给出原因），箱子禁止新建但可删。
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


class TerrainOverlayDialog(tk.Toplevel):
    """非模态覆盖物 / 弹坑 / 树石编辑窗口。"""

    def __init__(self, master, doc):
        super().__init__(master)
        self.app = master
        self.doc = doc
        self.cell = None
        self._ovl_choices = []          # [(idx, 显示文本)]

        try:
            self.title('覆盖物 / 弹坑 / 树石编辑')
            self.transient(master)
        except Exception:
            _swallow()
        self.resizable(False, True)
        self.protocol('WM_DELETE_WINDOW', self._on_close)
        self.bind('<Escape>', lambda e: self._on_close())

        pad = {'padx': 8, 'pady': 4}
        top = ttk.Frame(self)
        top.pack(fill='x', **pad)
        ttk.Label(top, text='目标格 X').pack(side='left')
        self.var_x = tk.StringVar(value='')
        self.var_y = tk.StringVar(value='')
        e_x = ttk.Entry(top, textvariable=self.var_x, width=6)
        e_x.pack(side='left', padx=(2, 6))
        ttk.Label(top, text='Y').pack(side='left')
        e_y = ttk.Entry(top, textvariable=self.var_y, width=6)
        e_y.pack(side='left', padx=(2, 6))
        for e in (e_x, e_y):
            e.bind('<Return>', lambda ev: self._apply_xy())
        ttk.Button(top, text='定位到该格', command=self._apply_xy).pack(side='left', padx=(0, 8))
        ttk.Button(top, text='取地图当前选中格', command=self._pick_from_map).pack(side='left')

        self.lbl_cur = ttk.Label(self, text='未选择格子（可在地图上点选一格）', justify='left', anchor='nw',
                                 wraplength=480)
        self.lbl_cur.pack(fill='x', **pad)

        # ── 覆盖物 ──
        f1 = ttk.LabelFrame(self, text='覆盖物（沙袋墙 / 围墙 / 矿 / 岩石装饰等）')
        f1.pack(fill='x', padx=8, pady=4)
        r1 = ttk.Frame(f1)
        r1.pack(fill='x', padx=6, pady=3)
        ttk.Button(r1, text='🗑 删本格覆盖物', command=self.do_del_ovl).pack(side='left')
        ttk.Button(r1, text='🕳 删本格弹坑（整块）', command=self.do_del_smudge).pack(side='left', padx=(6, 0))
        ttk.Button(r1, text='🧹 全图清弹坑(行为118)', command=self.do_clear_smudges).pack(side='left', padx=(6, 0))

        r2 = ttk.Frame(f1)
        r2.pack(fill='x', padx=6, pady=3)
        ttk.Label(r2, text='类型').pack(side='left')
        self.cb_ov_type = ttk.Combobox(r2, width=34)
        self.cb_ov_type.pack(side='left', padx=(4, 4))
        ttk.Label(r2, text='矿密度').pack(side='left')
        self.var_density = tk.StringVar(value='1')
        ttk.Entry(r2, textvariable=self.var_density, width=4).pack(side='left', padx=(2, 4))

        r3 = ttk.Frame(f1)
        r3.pack(fill='x', padx=6, pady=3)
        self.var_ov_overwrite = tk.BooleanVar(value=False)
        ttk.Checkbutton(r3, text='替换本格已有覆盖物', variable=self.var_ov_overwrite).pack(side='left')
        ttk.Button(r3, text='➕ 在目标格放覆盖物', command=self.do_add_ovl).pack(side='left', padx=(10, 0))

        # ── 地形对象（树/石） ──
        f2 = ttk.LabelFrame(self, text='地形对象（树 / 石头 / 路牌 / 花等，独立对象）')
        f2.pack(fill='x', padx=8, pady=4)
        r4 = ttk.Frame(f2)
        r4.pack(fill='x', padx=6, pady=3)
        ttk.Button(r4, text='🗑 删本格树/石', command=self.do_del_tree).pack(side='left')
        ttk.Label(r4, text='（删除只清对象，不走被炮火摧毁事件）', foreground='#666666').pack(side='left', padx=8)

        r5 = ttk.Frame(f2)
        r5.pack(fill='x', padx=6, pady=3)
        ttk.Label(r5, text='树种').pack(side='left')
        self.cb_tree_type = ttk.Combobox(r5, width=20)
        self.cb_tree_type.pack(side='left', padx=(4, 4))
        ttk.Button(r5, text='🌳 在目标格种树/放石', command=self.do_add_tree).pack(side='left', padx=(4, 0))

        ttk.Label(self,
                  text='说明：覆盖物改动只改格内字段（长度不变），会自动同步通行性和墙接头；\n'
                       '桥梁/桥面、矿脉类首版不支持删建；树种下拉只列本档类型表已有的类型。\n'
                       '只改内存！确认效果后请用主窗口「另存为…」或「保存」落盘（先备份）。',
                  justify='left', foreground='#555555').pack(fill='x', padx=8, pady=(2, 8))

        self._reload_choices()
        self.refresh_status()

    # ---------------- 基础辅助 ----------------

    def _on_close(self):
        try:
            if getattr(self.app, '_terr_ovl_dlg', None) is self:
                self.app._terr_ovl_dlg = None
        except Exception:
            _swallow()
        self.destroy()

    def _doc(self):
        return getattr(self.app, 'doc', None) or self.doc

    def _rules_path(self):
        try:
            return self.app._mv_rules_path()
        except Exception:
            return None

    def on_doc_changed(self, new_doc):
        """换存档后同步到新档：清掉旧档目标格坐标与下拉残留选择，按新档重填类型表。"""
        self.doc = new_doc
        self.cell = None
        self.var_x.set('')
        self.var_y.set('')
        self.cb_ov_type.set('')
        self.cb_tree_type.set('')
        self._reload_choices(force_reset=True)
        self.refresh_status()

    def _reload_choices(self, force_reset=False):
        doc = self._doc()
        if not doc:
            return
        try:
            ots = doc.overlay_types_save()
        except Exception:
            ots = {}
        rp = self._rules_path()
        labels = {}
        try:
            labels = {k: v for k, v in (doc.overlay_type_info(rp) or {}).items()}
        except Exception:
            labels = {}
        self._ovl_choices = []
        dis = []
        for idx in sorted(ots.keys()):
            if doc.overlay_restricted_reason(idx, for_new=True):
                continue
            info = ots[idx]
            nm = info['name']
            cn = (labels.get(idx) or {}).get('display') or ''
            tag = ''
            if info.get('tiberium'):
                tag = '矿'
            elif info.get('wall'):
                tag = '墙'
            elif info.get('is_rock'):
                tag = '石'
            extra = '（%s）' % tag if tag else ''
            text = '#%d %s%s%s' % (idx, nm, (' %s' % cn) if cn and cn.upper() != nm.upper() else '', extra)
            self._ovl_choices.append((idx, text))
            dis.append(text)
        self.cb_ov_type['values'] = dis
        if force_reset or self.cb_ov_type.get() not in dis:
            self.cb_ov_type.set('')
        if dis and not self.cb_ov_type.get():
            # 默认选沙袋（方便玩家直接放墙测试）
            pick = next((t for _i, t in self._ovl_choices if 'GASAND' in t), dis[0])
            self.cb_ov_type.set(pick)

        try:
            tt = doc.terrain_type_table()
        except Exception:
            tt = {}
        names = sorted({v['name'] for v in tt.values() if v.get('name') and not v['name'].startswith('?')})
        self.cb_tree_type['values'] = names
        if force_reset or self.cb_tree_type.get() not in names:
            self.cb_tree_type.set('')
        if names and not self.cb_tree_type.get():
            pick = 'TREE01' if 'TREE01' in names else names[0]
            self.cb_tree_type.set(pick)

    def _apply_xy(self):
        try:
            x, y = int(self.var_x.get()), int(self.var_y.get())
        except Exception:
            messagebox.showwarning('坐标无效', '请输入整数坐标 X / Y', parent=self)
            return
        self.set_cell(x, y)
        try:
            self.app.mv_goto(x, y, why='覆盖物/树编辑定位')
        except Exception:
            _swallow()

    def _pick_from_map(self):
        st = getattr(self.app, 'mv_state', None) or {}
        sel = st.get('sel')
        if sel:
            self.set_cell(int(sel[0]), int(sel[1]))
        else:
            messagebox.showinfo('提示', '地图上还没有选中格，请先在地图上点一格。', parent=self)

    def set_cell(self, x, y):
        self.cell = (int(x), int(y))
        self.var_x.set(str(int(x)))
        self.var_y.set(str(int(y)))
        self.refresh_status()

    def refresh_status(self):
        doc = self._doc()
        if not doc or self.cell is None:
            self.lbl_cur.config(text='未选择格子（可在地图上点选一格）')
            return
        x, y = self.cell
        lines = ['当前目标格：(%d, %d)' % (x, y)]
        try:
            o = doc.overlay_at_save(x, y)
            if o:
                r = doc.overlay_restricted_reason(o['idx'], for_new=False)
                lines.append('· 覆盖物：#%d %s%s（数据帧 %s）%s'
                             % (o['idx'], o.get('name'), (' [墙]' if o.get('wall') else ''),
                                o.get('data'), '　⚠ 受限不可删' if r else ''))
            else:
                lines.append('· 覆盖物：无')
        except Exception as e:
            lines.append('· 覆盖物：读取失败 %s' % e)
        try:
            sm = doc.smudge_at_save(x, y)
            if sm:
                lines.append('· 弹坑：#%d %s（%d×%d 整块）' % (sm['idx'], sm['name'], sm['w'], sm['h']))
            else:
                lines.append('· 弹坑：无')
        except Exception:
            pass
        try:
            t = doc.terrain_at(x, y)
            if t:
                lines.append('· 树/地形对象：%s（HP %s）' % (t['type'], t['hp']))
            else:
                lines.append('· 树/地形对象：无')
        except Exception:
            pass
        self.lbl_cur.config(text='\n'.join(lines))

    def _need_cell(self):
        if self.cell is None:
            messagebox.showinfo('提示', '请先选一个目标格（地图上点选或手动输入坐标）。', parent=self)
            return None
        return self.cell

    def _after_change(self, sel=None, log_msg='', full=False):
        try:
            if hasattr(self.app, '_mv_after_terrain_edit'):
                self.app._mv_after_terrain_edit(sel=sel, full=full)
        except Exception as e:
            try:
                self.app.status.set('刷新地图显示异常：%s' % e)
            except Exception:
                _swallow()
        self.refresh_status()
        if log_msg:
            try:
                self.app.status.set(log_msg)
            except Exception:
                _swallow()

    # ---------------- 覆盖物 / 弹坑动作 ----------------

    def do_del_ovl(self):
        sel = self._need_cell()
        if not sel:
            return
        try:
            r = self._doc().remove_overlay(sel[0], sel[1])
        except Exception as e:
            messagebox.showerror('删除失败（未写入）', str(e), parent=self)
            return
        if r['removed']:
            self._after_change(sel, '已删除 (%d,%d) 覆盖物（只改内存，保存才落盘）' % sel)
        elif r['skipped']:
            messagebox.showwarning('未删除', r['skipped'][0][1], parent=self)
        else:
            messagebox.showinfo('提示', '该格本来就没有覆盖物。', parent=self)

    def do_del_smudge(self):
        sel = self._need_cell()
        if not sel:
            return
        try:
            r = self._doc().remove_smudge_at(sel[0], sel[1])
        except Exception as e:
            messagebox.showerror('删除失败', str(e), parent=self)
            return
        if r['removed_cells']:
            self._after_change(sel, '已删除 %s 整块弹坑（%d 格）' % (r['name'], r['removed_cells']))
        else:
            messagebox.showinfo('提示', '该格及所属块没有弹坑。', parent=self)

    def do_clear_smudges(self):
        doc = self._doc()
        if not doc:
            return
        if not messagebox.askyesno('全图清弹坑',
                                  '将清除全图所有弹坑/烧焦痕迹（效果等同触发行为 118「清除全部污染」）。\n\n'
                                  '只改内存、不自动保存。确定继续？',
                                  icon='warning', parent=self):
            return
        try:
            r = doc.clear_all_smudges()
        except Exception as e:
            messagebox.showerror('清理失败', str(e), parent=self)
            return
        self._after_change(self.cell, '已全图清除弹坑：%d 块 / %d 格（只改内存）' % (r['blocks'], r['cells']),
                           full=True)
        messagebox.showinfo('完成', '已清除全图弹坑 %d 块（共 %d 格）。\n只改了内存，确认无误后请保存。'
                            % (r['blocks'], r['cells']), parent=self)

    def do_add_ovl(self):
        sel = self._need_cell()
        if not sel:
            return
        text = self.cb_ov_type.get()
        chosen = None
        for idx, t in self._ovl_choices:
            if t == text:
                chosen = idx
                break
        if chosen is None:
            # 允许用户直接输入 #数字 或 英文 ID
            s = text.strip()
            try:
                if s.startswith('#'):
                    chosen = int(s[1:].split()[0])
                elif s.isdigit():
                    chosen = int(s)
                else:
                    chosen = s.split()[0]
            except Exception:
                pass
        if chosen is None:
            messagebox.showwarning('类型无效', '请从下拉框选择一个覆盖物类型。', parent=self)
            return
        density = None
        try:
            if self.var_density.get().strip():
                density = int(self.var_density.get())
        except Exception:
            pass
        doc = self._doc()
        try:
            r = doc.add_overlay(sel[0], sel[1], chosen, data=density,
                                overwrite=bool(self.var_ov_overwrite.get()))
        except ValueError as e:
            messagebox.showwarning('不能放置', str(e), parent=self)
            return
        except Exception as e:
            messagebox.showerror('放置失败', str(e), parent=self)
            return
        self._after_change(sel, '已放置覆盖物 %s @(%d,%d)（只改内存）' % (r['name'], sel[0], sel[1]))

    # ---------------- 树/石动作 ----------------

    def do_del_tree(self):
        sel = self._need_cell()
        if not sel:
            return
        t = self._doc().terrain_at(sel[0], sel[1])
        if not t:
            messagebox.showinfo('提示', '该格没有树/地形对象。', parent=self)
            return
        try:
            r = self._doc().remove_terrain_at(sel[0], sel[1])
        except Exception as e:
            messagebox.showerror('删除失败（内存已回滚）', str(e), parent=self)
            return
        self._after_change(sel, '已删除 %s @(%d,%d)（只改内存，可另存验证）' % (t['type'], sel[0], sel[1]))

    def do_add_tree(self):
        sel = self._need_cell()
        if not sel:
            return
        nm = self.cb_tree_type.get().strip()
        if not nm:
            messagebox.showwarning('提示', '请填写或选择树种名称。', parent=self)
            return
        try:
            r = self._doc().add_terrain_object(nm, sel[0], sel[1])
        except ValueError as e:
            messagebox.showwarning('不能放置', str(e), parent=self)
            return
        except Exception as e:
            messagebox.showerror('放置失败（内存已回滚）', str(e), parent=self)
            return
        self._after_change(sel, '已放置 %s @(%d,%d)（HP %d，只改内存）' % (r['type'], sel[0], sel[1], r['hp']))
