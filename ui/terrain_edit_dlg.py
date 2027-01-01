# -*- coding: utf-8 -*-
"""覆盖物 / 弹坑 / 地形对象（树/石）**内嵌编辑面板**（2026-12-31 改版）

★2026-12-31 玩家要求：
  · **不再弹窗**：原来独立的 `TerrainOverlayDialog(tk.Toplevel)` 改成直接嵌在
    「地图 · 选位」页工具条里的 `TerrainOverlayPanel(ttk.Frame)`；
  · 功能控件**横向向右排列**（覆盖物一行、地形对象一行）；
  · 覆盖物类型与树种/地形对象类型都做成下拉框；
  · **删除「目标格 X/Y」「定位到该格」「取地图当前选中格」三项** ——
    所有操作直接作用于地图当前选中格（`mv_state['sel']`）。

约定不变：
  · 所有操作只改内存，不自动写盘（玩家自行「另存为…」或「保存」）；
  · 桥梁/桥面、矿脉类按约定不支持删建（接口会给出原因），箱子禁止新建但可删。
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

import ui_theme                              # noqa: E402
from ui.msg import messagebox                # noqa: E402


class TerrainOverlayPanel(ttk.Frame):
    """内嵌在地图页「地图」行右侧空白处的一行覆盖物 / 弹坑 / 树石编辑条。

    · 全部控件单行向右排列，作用于地图当前选中格；
    · 窗口够宽（如 1920 全屏，蓝框约 1280px）→ 全部平铺（档位 0）；
    · 窗口变窄 → 自动把低频项（替换/密度/弹坑，再往后是标签/删除）收进「更多 ▾」菜单，
      不溢出、不挤右侧地图状态标签（跟地图页「方式 ▾ / 更多 ▾」自适应同一套路）。
    """

    def __init__(self, master, app):
        super().__init__(master, style='Surface.TFrame')
        self.app = app
        self.doc = getattr(app, 'doc', None)
        self._ovl_choices = []          # [(idx, 显示文本)]
        self._choices_doc = None        # 已填类型下拉对应的 doc（防重复扫描）
        self._tier = 0
        self._req_cache = {}

        ttk.Style(self).configure('MvInline.TButton', padding=(6, 1))
        SM = (ui_theme.FONT_UI, 8)
        LB = 'Surface.TLabel'

        # 按显示顺序一次性建好（pack 顺序由 _apply_tier 按档位重排）
        self.lbl_ov = ttk.Label(self, text='覆盖物', style=LB, font=SM)
        self.cb_ov_type = ttk.Combobox(self, width=23)
        self.lbl_den = ttk.Label(self, text='密度', style=LB, font=SM)
        self.var_density = tk.StringVar(value='1')
        self.ent_den = ttk.Entry(self, textvariable=self.var_density, width=3)
        self.var_ov_overwrite = tk.BooleanVar(value=False)
        self.chk_ow = ttk.Checkbutton(self, text='替换', variable=self.var_ov_overwrite,
                                     style='Surface.TCheckbutton')
        self.btn_add_ov = ttk.Button(self, text='放置', width=4, style='MvInline.TButton',
                                     command=self.arm_ovl_place)
        self.btn_del_ov = ttk.Button(self, text='删除', width=4, style='MvInline.TButton',
                                     command=self.do_del_ovl)
        self.btn_del_sm = ttk.Button(self, text='删弹坑', style='MvInline.TButton',
                                     command=self.do_del_smudge)
        self.btn_clr_sm = ttk.Button(self, text='全图清弹坑', style='MvInline.TButton',
                                     command=self.do_clear_smudges)
        self.sep = tk.Frame(self, width=10, bg=ui_theme.T['surface'])
        self.lbl_tr = ttk.Label(self, text='地形对象', style=LB, font=SM)
        self.cb_tree_type = ttk.Combobox(self, width=15)
        self.btn_add_tr = ttk.Button(self, text='种树/放石', style='MvInline.TButton',
                                     command=self.arm_tree_place)
        self.btn_del_tr = ttk.Button(self, text='删树/石', style='MvInline.TButton',
                                     command=self.do_del_tree)
        self.more_mb = ttk.Menubutton(self, text='更多 ▾', style='Ghost.TButton')
        self.more_menu = tk.Menu(self.more_mb, tearoff=0)
        self.more_mb['menu'] = self.more_menu

        self._all_items = [self.lbl_ov, self.cb_ov_type, self.lbl_den, self.ent_den,
                           self.chk_ow, self.btn_add_ov, self.btn_del_ov,
                           self.btn_del_sm, self.btn_clr_sm, self.sep,
                           self.lbl_tr, self.cb_tree_type, self.btn_add_tr,
                           self.btn_del_tr, self.more_mb]

        self._apply_tier(0)
        self._reload_choices()
        try:
            self.app._mv_attach_tip(self.more_mb, '弹坑 / 矿密度 / 替换等更多覆盖物与树石操作')
        except Exception:
            _swallow()

    # ---------------- 单行自适应档位 ----------------

    def _tier_items(self, t):
        full = self._all_items[:14]     # 不含 more_mb
        if t == 0:
            return full
        if t == 1:
            # 收起：密度标签/框、替换勾选、删弹坑、全图清弹坑 → 进「更多 ▾」
            return [w for w in full if w not in (
                self.lbl_den, self.ent_den, self.chk_ow, self.btn_del_sm, self.btn_clr_sm)] + [self.more_mb]
        if t == 2:
            # 再收起「覆盖物 / 地形对象」两个文字标签（下拉框本身已表明含义）
            return [w for w in self._tier_items(1) if w not in (self.lbl_ov, self.lbl_tr)]
        # 档位 3：再收起「删弹坑已收」，这里把「删树/石」按钮也收进菜单，压缩下拉宽度
        return [w for w in self._tier_items(2) if w not in (self.btn_del_tr,)]

    def _tier_width(self, t):
        if t not in self._req_cache:
            items = self._tier_items(t)
            self._req_cache[t] = sum(w.winfo_reqwidth() for w in items) + 4 * len(items) + 4
        return self._req_cache[t]

    def _apply_tier(self, t):
        items = self._tier_items(t)
        idset = {id(w) for w in items}
        for w in self._all_items:
            if id(w) in idset:
                if not w.winfo_manager():
                    # 按顺序插到下一个已显示的兄弟之前
                    pos = items.index(w)
                    nxt = next((v for v in items[pos + 1:] if v.winfo_manager()), None)
                    w.pack(side='left', padx=(0, 4), before=nxt)
            else:
                if w.winfo_manager():
                    w.pack_forget()
        self._tier = t
        self._rebuild_more_menu()

    def reflow(self, avail):
        """按蓝框可用净宽（像素）自动选档；带 32px 滞回避免临界宽度反复抖动。"""
        if avail is None or avail < 120:
            return
        t = self._tier
        while t < 3 and self._tier_width(t) > avail:
            t += 1
        while t > 0 and self._tier_width(t - 1) + 32 <= avail:
            t -= 1
        if t != self._tier:
            self._apply_tier(t)

    def _set_density_dialog(self):
        from ui.msg import simpledialog
        v = simpledialog.askinteger('矿密度', '输入矿密度（正整数，默认 1）：',
                                    initialvalue=self.var_density.get(), minvalue=0, maxvalue=99,
                                    parent=self.winfo_toplevel())
        if v is not None:
            self.var_density.set(str(v))
            self._rebuild_more_menu()

    def _rebuild_more_menu(self):
        m = self.more_menu
        m.delete(0, 'end')
        m.add_checkbutton(label='替换本格已有覆盖物', variable=self.var_ov_overwrite)
        m.add_command(label='矿密度：%s（点击修改）' % (self.var_density.get() or '1'),
                      command=self._set_density_dialog)
        m.add_separator()
        m.add_command(label='📍 在选中格立即放一个覆盖物（不手持）', command=self.do_add_ovl)
        m.add_command(label='🕳 删本格弹坑（整块）', command=self.do_del_smudge)
        m.add_command(label='🧹 全图清弹坑（行为 118）', command=self.do_clear_smudges)
        m.add_separator()
        m.add_command(label='🗑 删本格树/石', command=self.do_del_tree)
        m.add_command(label='🌳 在选中格立即种一棵树/放一块石（不手持）', command=self.do_add_tree)

    # ---------------- 基础辅助 ----------------

    @property
    def cell(self):
        """当前目标格 = 地图当前选中格（只读派生，不再单独维护一份坐标）。"""
        sel = (getattr(self.app, 'mv_state', None) or {}).get('sel')
        if sel:
            try:
                return (int(sel[0]), int(sel[1]))
            except Exception:
                return None
        return None

    def _doc(self):
        return getattr(self.app, 'doc', None)

    def _rules_path(self):
        try:
            return self.app._mv_rules_path()
        except Exception:
            return None

    def on_doc_changed(self, new_doc=None):
        """换档 / 切页兜底：重填两个类型下拉框。"""
        self.doc = new_doc if new_doc is not None else self._doc()
        self._reload_choices(force_reset=True)
        self._choices_doc = self.doc

    def ensure_choices(self):
        """若当前存档还没填过下拉（如换档后 `_mv_reset` 早于 `_mv_ensure_types`），补填一次。"""
        doc = self._doc()
        if doc is not None and self._choices_doc is not doc:
            self.on_doc_changed(doc)

    def _reload_choices(self, force_reset=False):
        doc = self._doc()
        if not doc:
            self.cb_ov_type['values'] = ()
            self.cb_tree_type['values'] = ()
            return
        self.doc = doc
        self._choices_doc = doc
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
        # 下拉宽度缓存失效（首次填完字体度量可能才就绪）
        self._req_cache.clear()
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

    def set_cell(self, x, y):
        """兼容辅助：把地图当前选中格切到 `(x, y)`（不再弹窗、不再调本格坐标框）。"""
        x, y = int(x), int(y)
        st = getattr(self.app, 'mv_state', None)
        if st is not None:
            st['sel'] = (x, y)
            st['last_disp'] = None
        try:
            self.app._mv_refresh_sel()
        except Exception:
            _swallow()
        try:
            self.app.mv_gx.set(str(x))
            self.app.mv_gy.set(str(y))
            self.app.mv_info.config(text=self.app._mv_info_text(x, y))
        except Exception:
            _swallow()

    def _need_cell(self):
        sel = self.cell
        if sel is None:
            messagebox.showinfo('提示', '请先在地图上点选一格。', parent=self)
            return None
        return sel

    def _after_change(self, sel=None, log_msg='', full=False):
        try:
            if hasattr(self.app, '_mv_after_terrain_edit'):
                self.app._mv_after_terrain_edit(sel=sel, full=full)
        except Exception as e:
            try:
                self.app.status.set('刷新地图显示异常：%s' % e)
            except Exception:
                _swallow()
        if sel:
            # 顺手刷新画布下方信息栏里的覆盖物/树现状
            try:
                self.app.mv_info.config(text=self.app._mv_info_text(int(sel[0]), int(sel[1])))
            except Exception:
                _swallow()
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

    def parse_ovl_choice(self):
        """读当前覆盖物下拉 / 密度 / 替换勾选 → `(params, None)` 或 `(None, 错误说明)`。

        ★2026-12-31 手持连刷：`arm_ovl_place`（点「放置」粘到鼠标）与 `do_add_ovl`
          （立即在选中格放一个）共用同一套解析，口径与 `SaveDoc.add_overlay` 写入完全一致：
          · 矿类 data = 密度 clamp 到 1..15；墙类 data 由连接掩码自动算（None）；
          · 其余普通覆盖物 data = 0（不吃矿密度框默认的 1，避免石头取到影子帧）。
        """
        self.ensure_choices()
        doc = self._doc()
        if doc is None:
            return None, '请先打开一个存档。'
        text = (self.cb_ov_type.get() or '').strip()
        if not text:
            return None, '请先在「覆盖物」下拉框选好一个覆盖物类型。'
        chosen = None
        for idx, t in self._ovl_choices:
            if t == text:
                chosen = idx
                break
        if chosen is None:
            # 允许用户直接输入 #数字 或 英文 ID
            try:
                if text.startswith('#'):
                    chosen = int(text[1:].split()[0])
                elif text.isdigit():
                    chosen = int(text)
                else:
                    chosen = text.split()[0]
            except Exception:
                chosen = None
        if chosen is None:
            return None, '覆盖物类型「%s」认不出来，请从下拉框选择。' % text
        try:
            ots = doc.overlay_types_save() or {}
        except Exception:
            ots = {}
        idx = None
        if isinstance(chosen, int):
            if chosen in ots:
                idx = chosen
        else:
            nm = str(chosen).strip().upper()
            idx = next((i for i, v in ots.items()
                        if (v.get('name') or '').upper() == nm), None)
        if idx is None:
            return None, '覆盖物类型「%s」不在本存档覆盖物类型表里。' % text
        info = ots[idx]
        nm = info.get('name') or ''
        try:
            reason = doc.overlay_restricted_reason(idx, for_new=True)
        except Exception:
            reason = None
        if reason:
            return None, '%s（%s）' % (reason, nm or text)
        density = None
        try:
            if (self.var_density.get() or '').strip():
                density = int(self.var_density.get())
        except Exception:
            density = None
        if info.get('wall'):
            data = None
        elif info.get('tiberium'):
            data = 1 if density is None else max(1, min(15, int(density)))
        else:
            # ★2027-01-01：「密度」框默认 '1' 是给矿用的；非矿覆盖物（石头 SROCK01/TROCK01、废墟等）
            #   的 OverlayData 原版恒为 0，若跟着矿密度写成 1，石头会取到第 1 帧影子画成青色色块。
            data = 0
        label = next((t for i, t in self._ovl_choices if i == idx), '') or ('#%d %s' % (idx, nm))
        return {'idx': idx, 'name': nm, 'label': label, 'data': data,
                'density': density, 'overwrite': bool(self.var_ov_overwrite.get()),
                'wall': bool(info.get('wall')), 'tiberium': bool(info.get('tiberium'))}, None

    def arm_ovl_place(self):
        """「放置」按钮：把当前覆盖物粘到鼠标上（和放单位同款连刷），左键连续放、右键/Esc 收回。"""
        pp, err = self.parse_ovl_choice()
        if err:
            try:
                self.app.status.set(err)
            except Exception:
                _swallow()
            messagebox.showwarning('放置覆盖物', err, parent=self)
            return
        try:
            self.app.mv_arm_place('ovl')
        except Exception as e:
            messagebox.showerror('放置失败', str(e), parent=self)

    def do_add_ovl(self):
        """旧行为：立即在地图当前选中格放一个覆盖物（「更多 ▾」里保留，不手持）。"""
        sel = self._need_cell()
        if not sel:
            return
        pp, err = self.parse_ovl_choice()
        if err:
            messagebox.showwarning('不能放置', err, parent=self)
            return
        doc = self._doc()
        try:
            r = doc.add_overlay(sel[0], sel[1], pp['idx'], data=pp['data'],
                                overwrite=bool(pp['overwrite']))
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

    def parse_tree_choice(self):
        """读「地形对象」下拉框 → `(类型名, None)` 或 `(None, 错误说明)`。"""
        self.ensure_choices()
        doc = self._doc()
        if doc is None:
            return None, '请先打开一个存档。'
        nm = (self.cb_tree_type.get() or '').strip()
        if not nm:
            return None, '请先在「地形对象」下拉框选好树种/石头名称。'
        try:
            tt = doc.terrain_type_table() or {}
        except Exception:
            tt = {}
        names = {(v.get('name') or '').upper() for v in tt.values()}
        if nm.upper() not in names:
            return None, '树种/地形类型「%s」不在本档地形对象类型表里。' % nm
        return nm, None

    def arm_tree_place(self):
        """「种树/放石」按钮：把当前树种粘到鼠标上（和放单位/覆盖物同款连刷），左键连续放、右键/Esc 收回。"""
        nm, err = self.parse_tree_choice()
        if err:
            try:
                self.app.status.set(err)
            except Exception:
                _swallow()
            messagebox.showwarning('放置地形对象', err, parent=self)
            return
        try:
            self.app.mv_arm_place('tree')
        except Exception as e:
            messagebox.showerror('放置失败', str(e), parent=self)

    def do_add_tree(self):
        """旧行为：立即在地图当前选中格种一棵树/放一块石（「更多 ▾」里保留，不手持）。"""
        sel = self._need_cell()
        if not sel:
            return
        nm, err = self.parse_tree_choice()
        if err:
            messagebox.showwarning('不能放置', err, parent=self)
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


# 旧名别名（外部若 import TerrainOverlayDialog 拿到的是同一个内嵌面板类，不再是 Toplevel）
TerrainOverlayDialog = TerrainOverlayPanel
