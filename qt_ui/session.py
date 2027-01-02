# -*- coding: utf-8 -*-
"""SaveSession：封装 core.editor_core.SaveDoc，为 Qt 页面提供内存数据与轻量修改。

安全约定（铁律）：
  · 只读原档 + 改内存；保存只允许「另存为新文件」，严禁覆盖原路径。
  · 所有耗时预处理（事件/行为分桶等）都在加载线程里一次做完。
"""
import os
import sys

from PySide6.QtCore import QThread, Signal

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CORE = os.path.join(_HERE, 'core')
if _CORE not in sys.path:
    sys.path.insert(0, _CORE)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from editor_core import SaveDoc  # noqa: E402
import game_ini  # noqa: E402
try:
    import undo as _undo_mod  # noqa: E402
except Exception:
    from core import undo as _undo_mod  # noqa: E402

HOUSE_DOT = {
    'Americans': '#3B82F6', 'Alliance': '#60A5FA', 'French': '#3B82F6',
    'Germans': '#F59E0B', 'British': '#38BDF8', 'Russians': '#EF4444',
    'Africans': '#A16207', 'Arabs': '#F97316', 'Confederation': '#DC2626',
    'YuriCountry': '#A855F7', 'GDI': '#EAB308', 'Nod': '#EF4444',
    'Neutral': '#8E8E93', 'Special': '#8E8E93',
}

VET_LABEL = {0: '新兵', 1: '老兵', 2: '精英', 3: '精英'}
CLASS_LABEL = {'infantry': '步兵', 'unit': '载具', 'aircraft': '飞行器', 'vehicle': '载具'}


class SaveSession:
    def __init__(self):
        self.doc = None
        self.path = ''
        self.dirty = False
        self.game_dir = ''
        self._house_key_cn = {}
        self._trig_rows = []
        self._trig_detail = {}
        self._ev_type_opts = []   # [(type_id, 中文名, 出现触发数)]，按出现次数降序
        self._ac_type_opts = []
        self._obj_rows = []
        self._houses = []
        self._type_cn_cache = {}
        self._gt_types = 'unset'

    # ------------------------------------------------------------------
    def load(self, path, game_dir=''):
        self.path = os.path.abspath(path)
        self.dirty = False
        gd = game_dir
        if not gd or not os.path.isdir(gd):
            try:
                gd = game_ini.detect_game_dir() or ''
            except Exception:
                gd = ''
        self.game_dir = gd
        if gd:
            try:
                SaveDoc.set_game_dir(gd)
            except Exception:
                pass
        self.doc = SaveDoc(self.path)
        try:
            _undo_mod.install_doc_undo(self.doc)
        except Exception:
            pass
        if getattr(self.doc, 'error', None):
            raise RuntimeError(str(self.doc.error))
        self._build_caches()
        return self.doc

    def _house_cn(self, key):
        if isinstance(key, str) and not key.isdigit():
            for h in self._houses:
                if h['short'] == key:
                    return h['cn'] or h['short']
            return key
        return self._house_key_cn.get(key, '未知')

    def _build_caches(self):
        d = self.doc
        # 阵营
        self._houses = list(d.houses() or [])
        self._house_key_cn = {h['key']: (h['cn'] or h['short']) for h in self._houses}
        self.rebuild_triggers()
        self.rebuild_objects()

    def _type_label_disp(self, tid):
        """型号显示文字：有 CSF 中文名则显示 `乳牛（COW）` 样式，否则原样显示英文 ID。"""
        t = str(tid or '?')
        if t in self._type_cn_cache:
            return self._type_cn_cache[t]
        if self._gt_types == 'unset':
            try:
                import game_ini
                self._gt_types = game_ini.get_types(
                    save_dir=os.path.dirname(self.path) if self.path else None,
                    game_dir=self.game_dir or None)
            except Exception:
                self._gt_types = None
        cn = ''
        if self._gt_types is not None and hasattr(self._gt_types, 'label_cn'):
            try:
                cn = (self._gt_types.label_cn(t) or '').strip()
            except Exception:
                cn = ''
        out = ('{}（{}）'.format(cn, t) if cn and cn.upper() != t.upper() else t)
        self._type_cn_cache[t] = out
        return out

    def rebuild_objects(self):
        d = self.doc
        # 单位 + 建筑
        self._obj_rows = []
        try:
            for u in (d.unit_records() or []):
                cls = CLASS_LABEL.get(str(u.get('class', '')), str(u.get('class', '') or '单位'))
                vet = VET_LABEL.get(u.get('veterancy'), str(u.get('veterancy', 0)))
                house = self._house_cn(u.get('house'))
                tname = u.get('type', '?')
                self._obj_rows.append({
                    'name': tname,
                    'name_disp': self._type_label_disp(tname),
                    'type_id': tname,
                    'cat': cls,
                    'cat_key': 'unit',
                    'house': house,
                    'pos': '(%s, %s)' % (u.get('x'), u.get('y')),
                    'hp': '—',
                    'vet': vet,
                    'off_hex': hex(u.get('off', 0)),
                    'x': u.get('x'), 'y': u.get('y'),
                })
        except Exception:
            pass
        try:
            for b in (d.buildings() or []):
                house = self._house_cn(b.get('house'))
                tname = b.get('type', '?')
                self._obj_rows.append({
                    'name': tname,
                    'name_disp': self._type_label_disp(tname),
                    'type_id': tname,
                    'cat': '建筑',
                    'cat_key': 'bld',
                    'house': house,
                    'pos': '(%s, %s)' % (b.get('x'), b.get('y')),
                    'hp': b.get('hp') if b.get('hp') is not None else '—',
                    'vet': '—',
                    'off_hex': hex(b.get('base', 0)),
                    'x': b.get('x'), 'y': b.get('y'),
                })
        except Exception:
            pass

    def rebuild_triggers(self):
        d = self.doc
        # 触发 / 标签 / AI 记录
        rtmap = {}
        try:
            rtmap = {s['sid']: s for s in (d.runtime_status() or [])}
        except Exception:
            rtmap = {}

        from collections import defaultdict
        ev_map = defaultdict(list)
        try:
            for e in (d.events() or []):
                sid = d.owner_sid_of_event(e.get('key'))
                if sid:
                    ev_map[sid].append(e)
        except Exception:
            pass

        ac_map = defaultdict(list)
        try:
            for a in (d.actions() or []):
                sid = d.owner_sid_of_action(a.get('obj'))
                if sid:
                    ac_map[sid].append(a)
        except Exception:
            pass

        self._trig_rows = []
        self._trig_detail = {}
        ev_stat = {}   # event type_id -> [中文名, 出现触发数]
        ac_stat = {}
        self._ev_type_opts = []
        self._ac_type_opts = []
        for r in (d.records or []):
            kind = r.kind or '其它'
            st = rtmap.get(r.sid, {})
            rt_en = st.get('rt_enabled')
            rec_en = getattr(r, 'enabled', None)

            if kind != '触发':
                fg, bg = ('#7C3AED', '#F3ECFF') if kind == 'AI' else ('#5B6472', '#F0F1F5')
                badge = (kind, fg, bg)
                state_key = kind
                state_text = kind
            else:
                state_key = self._trig_state_key(r, st, rt_en, rec_en)
                badge = self._trig_badge(state_key)
                state_text = badge[0]

            evs = sorted(ev_map.get(r.sid, []), key=lambda e: e.get('obj', 0))
            acs = ac_map.get(r.sid, [])
            ev_types, ac_types = [], []
            if kind == '触发':
                ev_types = sorted({int(e['type']) for e in evs if e.get('type') is not None})
                ac_types = sorted({int(a['type']) for a in acs if a.get('type') is not None})
                for tid in ev_types:
                    nm = next((str(e.get('name') or tid) for e in evs if e.get('type') is not None and int(e['type']) == tid), str(tid))
                    if tid not in ev_stat:
                        ev_stat[tid] = [nm, 0]
                    ev_stat[tid][1] += 1
                for tid in ac_types:
                    nm = next((str(a.get('name') or tid) for a in acs if a.get('type') is not None and int(a['type']) == tid), str(tid))
                    if tid not in ac_stat:
                        ac_stat[tid] = [nm, 0]
                    ac_stat[tid][1] += 1
            row = {
                'sid': r.sid,
                'name': r.name or '(未命名)',
                'kind': kind,
                'state': state_text,
                'state_key': state_key,
                'ev_n': len(evs) if kind == '触发' else '',
                'ac_n': len(acs) if kind == '触发' else '',
                '_ev_types': tuple(ev_types),
                '_ac_types': tuple(ac_types),
                '_badge': {'state': badge},
                '_rec': r,
                '_can_toggle': bool(kind == '触发' and d.can_toggle_trigger(r)),
            }
            blob_parts = [str(r.sid), str(r.name or ''), kind, state_text]
            for e in evs[:20]:
                blob_parts.append(str(e.get('name') or ''))
                blob_parts.append(str(e.get('arg_text') or ''))
            for a in acs[:20]:
                blob_parts.append(str(a.get('name') or ''))
                blob_parts.append(str(a.get('arg_text') or ''))
            row['_search'] = ' '.join(blob_parts)
            self._trig_rows.append(row)
            self._trig_detail[r.sid] = {
                'row': row, 'rt': st, 'events': evs, 'actions': acs,
            }
        self._ev_type_opts = sorted(((k, v[0], v[1]) for k, v in ev_stat.items()),
                                    key=lambda x: (-x[2], x[0]))
        self._ac_type_opts = sorted(((k, v[0], v[1]) for k, v in ac_stat.items()),
                                    key=lambda x: (-x[2], x[0]))

    def ev_type_options(self):
        return list(self._ev_type_opts)

    def ac_type_options(self):
        return list(self._ac_type_opts)

    @staticmethod
    def _trig_state_key(r, st, rt_en, rec_en):
        if not st.get('has_node') and rt_en is None:
            return 'disabled' if rec_en is False else 'detached'
        val = rt_en if rt_en is not None else rec_en
        if val is True:
            return 'on'
        if val is False:
            return 'off'
        return 'unknown'

    @staticmethod
    def _trig_badge(state_key):
        if state_key == 'on':
            return ('启用', '#248A3D', '#E4F7E9')
        if state_key == 'off':
            return ('禁用', '#C93400', '#FFF0E0')
        if state_key == 'detached':
            return ('未挂接', '#6E6E73', '#F0F0F4')
        return ('禁用', '#6E6E73', '#F0F0F4')

    # ------------------------------------------------------------------
    def summary(self):
        d = self.doc
        if d is None:
            return {}
        player_h = None
        for h in self._houses:
            if h.get('is_player'):
                player_h = h
                break
        if player_h is None and self._houses:
            player_h = self._houses[0]
        money = player_h['money'] if player_h else (d.get_money() or 0)
        units = sum(1 for o in self._obj_rows if o['cat_key'] == 'unit')
        blds = sum(1 for o in self._obj_rows if o['cat_key'] == 'bld')
        trigs = sum(1 for r in self._trig_rows if r['kind'] == '触发')
        tags = sum(1 for r in self._trig_rows if r['kind'] == '标签')
        try:
            va = d.visible_area() or {}
        except Exception:
            va = {}
        try:
            mname = d.scenario_map_name() or '—'
        except Exception:
            mname = '—'
        return {
            'money': money,
            'player_cn': player_h['cn'] if player_h else '—',
            'player_short': player_h['short'] if player_h else '',
            'units': units,
            'blds': blds,
            'trigs': trigs,
            'tags': tags,
            'map_name': mname,
            'va_local': va.get('local'),
            'va_size': va.get('size'),
            'size_bytes': os.path.getsize(self.path) if os.path.exists(self.path) else 0,
            'file_name': os.path.basename(self.path),
        }

    def houses(self):
        return self._houses

    def trig_rows(self):
        return self._trig_rows

    def trig_detail(self, sid):
        return self._trig_detail.get(sid)

    def obj_rows(self):
        if getattr(self, '_obj_cache_stale', False):
            self.rebuild_objects()
            self._obj_cache_stale = False
        return self._obj_rows

    def toggle_trigger(self, sid, on):
        """内存切换触发启用状态，返回 (ok, message, new_state_key)。"""
        info = self._trig_detail.get(sid)
        if not info:
            return False, '找不到该触发记录', 'unknown'
        d = self.doc
        rec = info['row']['_rec']
        try:
            d.toggle_trigger(rec, bool(on))
        except Exception as e:
            return False, str(e), info['row']['state_key']
        try:
            rt_new = {s['sid']: s for s in (d.runtime_status() or [])}
            st = rt_new.get(sid, info['rt'])
            info['rt'] = st
            skey = self._trig_state_key(rec, st, st.get('rt_enabled'), getattr(rec, 'enabled', None))
            info['row']['state_key'] = skey
            badge = self._trig_badge(skey)
            info['row']['state'] = badge[0]
            info['row']['_badge'] = {'state': badge}
            self.dirty = True
            return True, ('已' + ('启用' if skey == 'on' else '禁用')) + '（内存已改，尚未写盘）', skey
        except Exception as e:
            self.dirty = True
            return True, '已切换（状态重算提示：%s）' % e, info['row']['state_key']

    def set_house_money(self, short, value):
        d = self.doc
        v = int(value)
        with _undo_mod.undo_group(d, '修改金钱'):
            d.set_house_money(short, v)
            for h in self._houses:
                if h['short'] == short:
                    h['money'] = v
                    # 若是玩家方，同步主资金字段
                    if h.get('is_player'):
                        try:
                            d.set_money(v)
                        except Exception:
                            pass
        self.dirty = True

    def spawn_units(self, tname, house, vet, x0, y0, n=1, auto_nudge=True):
        """按原版三级回退策略放置新单位。返回 (ok_cnt, last_err_str, placed_list)。

        placed_list: [{'x','y','type','house'}] 本次真实新增的落点（含 nudge 后的精确格）。
        """
        d = self.doc
        ok_cnt = 0
        last_err = ''
        placed_list = []
        # ★性能（2027-01-02 玩家反馈「放单位/建筑迟滞」）：原实现每次刷兵前后各全表拉一次 unit_records
        #   做 key diff，且循环内每轮再查 _has（单次全表扫 ~0.25s，一次刷兵光查列表就 ~0.7s）。
        #   改为：循环外只查一次 _has，直接用底层放置返回 info['cell'] 拿真实落点，不再全表 diff。
        tname_up = str(tname).strip().upper()
        try:
            _ucls = (d.unit_type_index().get(tname_up) or {}).get('class') or ''
        except Exception:
            _ucls = ''
        try:
            _can_synth = d.can_synth_unit(tname)
        except Exception:
            _can_synth = False
        _has_lazy = [None]   # 惰性 _has：只有非直写且直写失败回退时才需要全表判断一次
        def _has_model():
            if _has_lazy[0] is None:
                try:
                    _has_lazy[0] = any(r['type'].upper() == tname_up for r in (d.unit_records() or []))
                except Exception:
                    _has_lazy[0] = False
            return _has_lazy[0]
        # auto_nudge=False（不挪平地）：严格按玩家指定的格子放，不预检吸附到别处；
        # auto_nudge=True 时才把地图外无效点预吸附到引擎认可的空地。
        bx, by = int(x0), int(y0)
        if auto_nudge:
            for rad, clr in ((8, 1), (30, 0), (80, 0), (200, 0)):
                try:
                    spot = d.free_cell_near(bx, by, radius=rad, clearance=clr, terrain=False)
                except Exception:
                    spot = None
                if spot:
                    bx, by = int(spot[0]), int(spot[1])
                    break
        _grp_lbl = '刷兵 ' + str(tname) + ((' ×%d' % int(n)) if int(n) > 1 else '')
        with _undo_mod.undo_group(d, _grp_lbl):
            for _ in range(int(n)):
                try:
                    info = None
                    if _can_synth:
                        try:
                            info = d.add_unit_by_synth(tname, bx, by, house=house, veterancy=vet, auto_nudge=auto_nudge)
                        except Exception:
                            info = None
                    if info is None and not _can_synth and not _has_model():
                        info = d.add_unit_by_rules(tname, bx, by, house=house, veterancy=vet, auto_nudge=auto_nudge)
                    elif info is None and _can_synth and not _has_model():
                        info = d.add_unit_by_rules(tname, bx, by, house=house, veterancy=vet, auto_nudge=auto_nudge)
                    if info is None:
                        info = d.add_unit_by_clone(tname, bx, by, house=house, veterancy=vet, auto_nudge=auto_nudge)
                    ok_cnt += 1
                    # 直接取真实落点（synth 返回 'cell' 或 'cell_nudge'，clone/rules 取 cell/x,y 兜底）
                    px, py = bx, by
                    if isinstance(info, dict):
                        cell_xy = info.get('cell')
                        if isinstance(cell_xy, (list, tuple)) and len(cell_xy) >= 2:
                            px, py = int(cell_xy[0]), int(cell_xy[1])
                        elif info.get('x') is not None and info.get('y') is not None:
                            px, py = int(info['x']), int(info['y'])
                    placed_list.append({'x': px, 'y': py, 'type': tname,
                                        'house': (info.get('house') if isinstance(info, dict) else None) or house,
                                        'class': _ucls, 'key': (info.get('key') if isinstance(info, dict) else None)})
                except Exception as e:
                    last_err = str(e)
                    break
        if ok_cnt:
            self.dirty = True
            self._obj_cache_stale = True
        return ok_cnt, last_err, placed_list

    def bld_group_index(self, b):
        """buildings()['base'] == _bld_group 记录偏移 + 72（原版页口径）。"""
        try:
            hs, _ = self.doc._bld_group()
            for i, g in enumerate(hs):
                if g + 72 == b.get('base'):
                    return i
        except Exception:
            pass
        return None

    def save_copy(self, out_path):
        out = os.path.abspath(out_path)
        if os.path.normcase(out) == os.path.normcase(os.path.abspath(self.path)):
            raise RuntimeError('为保护原始存档，请另存为新文件名（不覆盖原档）。')
        self.doc.save(out, backup=False)
        self.dirty = False
        return out


class LoadWorker(QThread):
    ok = Signal(object)
    failed = Signal(str)

    def __init__(self, session, path, game_dir='', parent=None):
        super().__init__(parent)
        self.session = session
        self.path = path
        self.game_dir = game_dir

    def run(self):
        try:
            self.session.load(self.path, self.game_dir)
            self.ok.emit(self.session)
        except Exception as e:
            import traceback
            traceback.print_exc()
            self.failed.emit(str(e))
