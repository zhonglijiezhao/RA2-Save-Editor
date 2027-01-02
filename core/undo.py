# -*- coding: utf-8 -*-
"""Undo / Redo（撤回 / 重做）—— 基于整份明文压缩快照的操作历史。

设计要点（2027-01-02）：
  · 存档写入器直接在 bytearray 明文上做变长插入/删除，偏移随插随漂，「反向补丁」极易错位。
    因此每一步操作记录「操作前的整份明文 + 延迟写账本(pending_*) + info + 注入键集合」，
    恢复快照时把明文写回、清空全部偏移缓存、重扫 records，字节级精确回到操作前状态。
  · 快照压缩：实测 36.6MB 明文 zlib level=1 压到 3.3MB（0.14s），解压仅 0.06s。
    30 步历史只占 ~100MB 内存；拍快照先存未压缩 bytes（拷贝仅 ~5ms），确认真的改了才压缩入栈。
  · 空操作不留历史：只要 plain 与 pending_* 都没变，退出事务时自动丢弃快照，
    也不会清空 redo 栈（例如弹窗点了取消、数值改成原值，按 Ctrl+Z 绝不会「按了没反应」）。
  · 三层合并粒度：
      1) undo_group('中文描述') 显式分组：组内任意多次写入只记一条历史；
      2) SaveDoc 公开写方法自动事务：无显式分组时，最外层一次写方法调用记一条（内部嵌套合并）；
      3) Qt 侧按钮点击分组 / 模块级写函数包装：把一次按钮点击里的多个 doc 调用与模块函数合成一条。
"""
from __future__ import annotations

import contextlib
import copy
import functools
import logging
import zlib

_LOG = logging.getLogger(__name__)

# 默认历史步数（压缩后约 3~4MB/步，30 步 ≈ 100MB）
DEFAULT_MAX_STEPS = 30

# 延迟写账本字段（参与快照与变化比对，恢复时原样写回）
_PENDING_FIELDS = (
    'pending_money', 'pending_houses', 'pending_triggers',
    'pending_events', 'pending_actions', 'pending_attach',
    'pending_bld', 'pending_newtrig',
)

# 恢复快照时必须作废的「依赖明文内容/偏移」缓存属性
# = SaveDoc._reset_caches() 之外 + invalidate_caches() 列表 + _invalidate_if_shifted() 列表的并集
_OFFSET_CACHES = (
    '_house_arr', '_house_econ', '_house_keys_memo', '_objs', '_map', '_mapm',
    '_events', '_actions', '_ticks', '_celltags', '_ctimerlist', '_tagtables',
    '_blds', '_injected_keys', '_btypes', '_bld_tmp', '_tagrecs',
    '_tagpairs_memo', '_tagpersist_memo',
    '_utindex', '_coffs', '_ckey', '_cellmarks', '_custom_houses',
    '_houses_memo', '_hc_frames_memo', '_hstream_memo', '_hslot_memo',
    '_instmaps', '_tagobjs', '_wpbase_memo', '_navmemo', '_attov', '_hblocks',
    '_aiids', '_linkmaps', '_sid2inst', '_terrobjs', '_terrnames', '_terrsav',
    '_occ_memo', '_ovlcells', '_ovl_info', '_ovl_map', '_teamtypes', '_teamlbl',
    '_ovl_memo', '_ovl_names', '_typeobjs_memo', '_wpnwh_memo', '_wpnmarks_memo',
    '_addr_memo', '_utypes_full', '_tags', '_trig_cache', '_unitrecs', '_units_memo',
)

# 明确的只读方法白名单（不进入「候选写方法」拦截，避免高频查询白拷贝字节比对）。
# 注意：拿不准的方法一律【不】放进本表 —— 它们会被当作候选写方法调用一次并比对字节，
# 若没改动会自动丢弃快照，绝不会误记；漏放只读白名单最多多花几毫秒，绝不漏撤。
READONLY_METHODS = frozenset({
    # 生命周期 / 容器 / 保存基准（save 会清 pending_* 并推进 plain_orig/contents/ranges，绝不能回滚这些）
    'load', 'save', 'invalidate_caches', 'set_game_dir', 'note_save_dir',
    # 状态/杂项只读
    'dirty', 'modified', 'diff', 'hexdump', 'search',
    'export_weapons_csv', 'export_weapons_ini',
    # AI / 队伍 / 脚本只读
    'taskforces', 'team_types', 'team_detail', 'team_key_of', 'team_refs',
    'script_types', 'house_build_list', 'game_lists',
    # 动作/事件只读
    'actions', 'events', 'action_chain', 'action_owner_sids', 'event_chain',
    'event_attach_bits', 'owner_sid_of_event', 'owner_sid_of_action',
    # 空气墙 / 动画 / 地址只读
    'air_wall_cells', 'anim_phase_default', 'anim_proto', 'anim_records',
    # 挂接查询只读（attach_free_buildings 等 attach_* 是写操作，不在此列）
    'attach_live_count', 'attach_overview',
    # 建筑只读
    'building_anim_key', 'building_anim_state', 'building_at', 'building_power',
    'building_survivors', 'building_types', 'buildings', 'buildings_of_house',
    'can_add_placed', 'can_create_trigger', 'can_place_by_trigger', 'can_synth_unit',
    'can_toggle_trigger', 'broken_position_units', 'bridge_like_tiles',
    # 格子只读（cell_taken / cell_markers 等在地图绘制里高频调用）
    'cell_flat_info', 'cell_kind', 'cell_level', 'cell_levels', 'cell_markers',
    'cell_markers_at', 'cell_offset', 'cell_offsets', 'cell_overlay_info',
    'cell_ovl_blocked', 'cell_struct_array', 'cell_struct_slots', 'cell_taken',
    'cell_terrain', 'cell_tile', 'cell_visible',
    'celltag_choices', 'celltag_flags', 'celltag_marker_cells', 'celltag_nodes',
    'celltag_persist', 'celltag_timer_list',
    # 阵营 / 房屋只读
    'country_index_map', 'country_order', 'coord_limit', 'drop_context',
    'find_custom_houses', 'find_house_array', 'find_house_econ', 'find_money_offsets',
    'fix_unit_position_slots',  # 名字像修位但实际是占位/位置查询？保守起见下面单独处理
    'free_attach_slot', 'free_cell_near', 'flat_cell_near', 'foundation_of',
    'game_ini', 'get_money', 'guid_bytes',
    'house_attr', 'house_index', 'house_key_of', 'house_keys', 'house_label',
    'house_obj_off', 'house_of_building', 'house_order', 'house_placements',
    'house_power', 'house_rgb', 'house_run_index', 'house_slot_map', 'house_tags_tables',
    'house_trigger_owner_key', 'houses', 'ignore_ai_text', 'ignore_global_ai',
    'is_captured', 'is_map_sid', 'is_team_action', 'iso_to_cell',
    # 局部变量只读
    'local_var', 'local_var_defined', 'local_var_events', 'local_var_table',
    # 地图只读
    'map_cells', 'map_local_size', 'map_lookup_hint', 'map_match', 'map_overlay_at',
    'map_size', 'map_tile_size', 'map_variables', 'map_waypoint_max', 'map_waypoints',
    'nearest_waypoint', 'node_of_event', 'norm_house',
    # 覆盖物 / 弹坑 / 地形只读
    'obj_addr', 'object_keys', 'ortho_origin', 'overlay_at', 'overlay_at_save',
    'overlay_blocks_placement', 'overlay_category', 'overlay_cells',
    'overlay_data_cells', 'overlay_free_cell_near', 'overlay_label',
    'overlay_names', 'overlay_restricted_reason', 'overlay_type_info',
    'overlay_types_save', 'overlay_types_save', 'own_tag_persist',
    'pending_build_triggers', 'placeable_unit_types', 'player_house',
    'pointer_refs', 'probe_event_size', 'projectile_objects', 'projectile_shrapnel',
    # 运行时状态只读
    'repeat_pitfall', 'resolve_house', 'resolve_ptr', 'runtime_links',
    'runtime_owner_names', 'runtime_owners', 'runtime_status', 'rules_source',
    # 触发只读（trigger_link_* / trigger_tag_* 全是查询；tag_registry_sync 是写不放这里）
    'semi_persist_remaining', 'smudge_at_save', 'smudge_types_save',
    'tag_fields', 'tag_health', 'tag_key_of', 'tag_label', 'tag_obj_off',
    'tag_objects', 'tag_persist', 'tag_records', 'tag_registry_audit',
    'tag_registry_tables', 'tag_table_expected', 'tag_type_records',
    'tech_type_choices', 'template_health', 'terrain_at', 'terrain_count',
    'terrain_from_save', 'terrain_objects', 'terrain_type_key_by_name',
    'terrain_type_names', 'terrain_type_table', 'terrain_variant_cells',
    'terrain_warning', 'tick_blocks', 'time_ticks', 'timer_table_slot',
    'trigger_action', 'trigger_action_list', 'trigger_actions', 'trigger_attach_bits',
    'trigger_attach_count', 'trigger_blocked_by', 'trigger_dependents',
    'trigger_detail', 'trigger_downstream', 'trigger_event_list',
    'trigger_events_self_contained', 'trigger_has_own_tag', 'trigger_inst_off',
    'trigger_is_disabled', 'trigger_link_chain', 'trigger_link_maps',
    'trigger_link_parents', 'trigger_link_sid', 'trigger_markers',
    'trigger_objects', 'trigger_owner_key', 'trigger_owner_name',
    'trigger_readiness', 'trigger_rec', 'trigger_repeat_type', 'trigger_runtime_state',
    'trigger_seq_info', 'trigger_shared_info', 'trigger_tag_owner',
    'trigger_tag_pairs', 'trigger_tag_sid', 'type_addr_map', 'type_display',
    'type_field', 'type_fields', 'type_immune_psionics',
    'unit_key_refs', 'unit_pos_slots', 'unit_records', 'unit_signature',
    'unit_type_display', 'unit_type_index', 'unit_type_objects', 'unit_types',
    'unit_weapon_list', 'unit_weapon_slots', 'units', 'units_placeable',
    'visible_area', 'walkable_tiles', 'warhead_map_by_ptr', 'warhead_objects',
    'warhead_of_weapon', 'waypoint_base', 'waypoint_cell', 'waypoint_limit',
    'waypoint_of_cell', 'waypoint_offset', 'waypoints', 'waypoints_from_map',
    'waypoints_save', 'weapon_objects', 'weapon_projectiles', 'weapon_warhead_map',
})
# 修正：fix_unit_position_slots 名字带 fix，宁可当候选写方法也不放只读白名单
READONLY_METHODS = READONLY_METHODS - {'fix_unit_position_slots'}

# 常见写方法的中文说明（用于历史标签 / 按钮 tooltip / 状态栏提示）
ACTION_LABELS = {
    'set_house_money': '修改阵营金钱', 'set_money': '修改金钱',
    'adjust_house_power': '调整电力', 'set_house_attr': '修改阵营属性',
    'set_building_power': '切换建筑电力', 'set_building_owner': '修改建筑所属方',
    'set_building_captured': '修改建筑占领状态', 'set_building_hp': '修改建筑血量',
    'set_unit_house': '修改单位所属方', 'set_unit_cell': '移动单位',
    'set_unit_weapon': '修改单位武器', 'set_unit_type': '修改单位型号',
    'move_building_to': '移动建筑', 'move_units_at': '批量移动单位',
    'remove_unit': '删除单位', 'soft_remove_unit': '移除单位', 'remove_building': '删除建筑',
    'detach_building': '删除建筑(脱离)', 'attach_free_buildings': '挂接游离建筑',
    'add_unit_by_clone': '放置单位', 'add_unit_by_rules': '放置单位',
    'add_unit_by_signature': '放置单位', 'add_unit_by_synth': '放置单位',
    'import_unit_from': '导入单位', 'spawn_units_by_trigger': '按触发刷兵',
    'add_placed_building': '放置建筑', 'finalize_placed_building': '完成建筑放置',
    'make_building_buildup': '建筑建造动画收尾', 'place_building_by_trigger': '放置建筑',
    'add_building_anim': '添加建筑动画', 'repair_building_anim': '修复建筑动画',
    'add_overlay': '放置覆盖物', 'remove_overlay': '删除覆盖物',
    'remove_overlays': '批量删除覆盖物', 'clear_cell_kind': '清除格子类型',
    'set_cell_kind': '修改格子类型', 'set_cell_kind_batch': '批量修改格子类型',
    'remove_terrain_at': '删除地形对象', 'remove_terrain_objects': '删除地形对象',
    'add_terrain_object': '种树/地形对象', 'add_terrain_objects_batch': '批量种树',
    'clear_all_smudges': '清除全部弹坑', 'remove_smudge_at': '删除弹坑',
    'add_cell_marker': '添加单元标记', 'clear_cell_marker': '删除单元标记',
    'move_cell_marker': '移动单元标记', 'occupy_cells': '占用格子',
    'occupy_cells_exact': '精确占用格子', 'clear_cell_slots': '清理格子占位',
    'clear_celltag_flags': '清除单元标记标志', 'set_celltag_flags': '设置单元标记标志',
    'set_trigger_flags': '修改触发标志', 'set_trigger_link': '修改触发链接',
    'set_trigger_name': '触发重命名', 'set_trigger_never_fire': '设置触发永不触发',
    'set_trigger_owner': '修改触发所属方', 'set_trigger_repeat_type': '修改触发持久性',
    'toggle_trigger': '启用/禁用触发', 'soft_disable_trigger': '禁用触发',
    'remove_trigger': '删除触发', 'renumber_triggers': '触发重编号',
    'copy_trigger': '复制触发', 'create_trigger': '新建触发',
    'create_trigger_multi': '新建触发', 'clear_trigger_tripped': '清除触发已触发状态',
    'set_event': '修改事件参数', 'add_event': '添加事件', 'remove_event': '删除事件',
    'move_event': '移动事件顺序', 'set_action': '修改行为参数',
    'add_action': '添加行为', 'remove_action': '删除行为', 'move_action': '移动行为顺序',
    'set_attach_count': '修改挂接计数', 'attach_team_to_trigger': '小队挂到触发',
    'attach_trigger_to_building': '触发挂到建筑', 'attach_orphan_tags': '挂接孤立标签',
    'detach_unit_from_team': '从小队摘除单位', 'repair_attach_leak': '修复挂接泄漏',
    'repair_tag_registries': '修复标签登记表', 'tag_registry_sync': '同步标签登记表',
    'repair_trigger_runtime': '修复触发运行状态', 'scrub_tag_stale': '清理标签残留引用',
    'sweep_key_refs': '清理键引用', 'clone_taskforce': '新建特遣部队',
    'clone_team': '新建作战小队', 'clone_script': '新建脚本',
    'set_team_field': '修改小队字段', 'create_ai_team': '新建作战小队',
    'define_local_var': '新建局部变量', 'ensure_local_var': '确保局部变量',
    'set_local_var_name': '局部变量改名', 'set_local_var_value': '修改局部变量值',
    'set_local_var_default': '修改局部变量默认值', 'remove_local_var': '删除局部变量',
    'clear_local_var': '清除局部变量', 'ensure_waypoint_at': '新建路径点',
    'set_waypoint': '修改路径点', 'register_waypoints_to_map': '注册路径点',
    'set_visible_area': '修改可见区域', 'set_ignore_global_ai': '切换忽略全局AI',
    'sync_time_ticks': '同步时间帧数', 'set_weapon_field': '修改武器参数',
    'set_weapon_projectile': '修改武器弹头/抛射体', 'set_projectile_shrapnel': '修改抛射体破片',
    'set_projectile_shrapnel_weapon': '修改破片武器', 'set_warhead_verse': '修改弹头克制',
    'set_type_field': '修改类型字段', 'set_type_immune_psionics': '修改心控免疫',
    'set_tag_name': '标签改名', 'clear_air_walls': '清除空气墙',
}

# 显式 group 若用了这类过泛的标签，且组内只有一个具体子操作标签，就换成更具体的那个
_GENERIC_LABELS = frozenset({
    '确定', '保存', '应用', 'OK', 'Ok', '修改', '保存修改', '确认', '确定修改',
    '编辑', '写入', '应用修改', '确认修改', '是的', 'Yes',
})


class UndoManager(object):
    """挂在 SaveDoc 实例上的撤销管理器（`doc.undo_mgr` 或 `get_undo(doc)`）。"""

    def __init__(self, doc, max_steps=DEFAULT_MAX_STEPS):
        self.doc = doc
        self.max_steps = int(max_steps or DEFAULT_MAX_STEPS)
        self._undo = []          # list[dict]：每条是「某操作之前」的状态
        self._redo = []          # list[dict]
        self._depth = 0          # 事务嵌套深度
        self._open_raw = None    # 当前事务开始时的未压缩 bytes 快照
        self._open_pend = None
        self._open_meta = None   # (info, injected_keys, map_ref)
        self._open_labels = []   # 组内直接子操作标签（不含嵌套）
        self._group_labels = []  # 显式 undo_group 指定的标签栈
        self._label_stack = []   # 与 _depth 平行的 label 栈
        self._restoring = False  # undo/redo 恢复期间为 True，屏蔽自动事务
        self._get_dirty = None   # callable -> bool（可选，由界面注入）
        self._set_dirty = None   # callable(bool)（可选，由界面注入）
        self.on_change = None    # callable() 历史栈变化回调（供 Qt 刷新按钮状态）

    # ------------------------------------------------------------------
    # 状态查询
    # ------------------------------------------------------------------
    def set_dirty_hooks(self, getter, setter):
        self._get_dirty = getter
        self._set_dirty = setter

    def can_undo(self):
        return bool(self._undo)

    def can_redo(self):
        return bool(self._redo)

    def undo_label(self):
        return self._undo[-1]['label'] if self._undo else ''

    def redo_label(self):
        return self._redo[-1]['label'] if self._redo else ''

    def undo_count(self):
        return len(self._undo)

    def redo_count(self):
        return len(self._redo)

    def labels(self):
        return [s['label'] for s in reversed(self._undo)]

    def clear(self):
        self._undo = []
        self._redo = []
        self._depth = 0
        self._open_raw = self._open_pend = self._open_meta = None
        self._open_labels = []
        self._group_labels = []
        self._label_stack = []
        self._notify()

    def _notify(self):
        cb = self.on_change
        if cb is not None:
            try:
                cb()
            except Exception as e:
                _LOG.debug('undo on_change callback failed: %s', e)

    # ------------------------------------------------------------------
    # 事务 / 分组
    # ------------------------------------------------------------------
    def _snapshot_live(self, label=''):
        """拍当前未压缩快照（plain 拷贝约 5ms）。"""
        doc = self.doc
        pend = {}
        for k in _PENDING_FIELDS:
            if hasattr(doc, k):
                pend[k] = copy.deepcopy(getattr(doc, k))
        dirty = None
        if self._get_dirty is not None:
            try:
                dirty = bool(self._get_dirty())
            except Exception:
                dirty = None
        return {
            'raw': bytes(doc.plain),
            'pend': pend,
            'info': copy.deepcopy(getattr(doc, 'info', {}) or {}),
            'injected': set(getattr(doc, '_injected_keys', set()) or ()),
            'map_ref': getattr(doc, '_map', None),
            'dirty': dirty,
            'label': label,
        }

    def _compress_snap(self, snap):
        snap['plain_z'] = zlib.compress(snap.pop('raw'), 1)
        return snap

    def begin_group(self, label=None):
        """显式分组开始：组内所有写操作合并成一条历史。"""
        if self._restoring:
            self._group_labels.append(None)
            return
        label = str(label).strip() if label else None
        self._group_labels.append(label)
        self._enter_txn(label)

    def end_group(self):
        if not self._group_labels:
            return
        self._group_labels.pop()
        if self._restoring:
            return
        self._exit_txn()

    @contextlib.contextmanager
    def group(self, label=None):
        self.begin_group(label)
        try:
            yield self
        finally:
            self.end_group()

    def _method_scope(self, name):
        if self._restoring:
            return _NULL_CTX
        return _MethodScope(self, name)

    def _enter_txn(self, label=None):
        if self._depth == 0:
            self._open_raw = None
            # 先记录 label，再拍快照（拍快照若意外触发查询方法也不会死循环，因 _depth 先置 1）
            self._depth = 1
            try:
                snap = self._snapshot_live(label or '')
            except Exception:
                self._depth = 0
                raise
            self._open_raw = snap['raw']
            self._open_pend = snap['pend']
            self._open_meta = (snap['info'], snap['injected'], snap['map_ref'], snap['dirty'])
            self._open_labels = []
            self._label_stack = [label] if label else []
            # 暂存快照基础字段
            self._open_base = snap
        else:
            self._depth += 1
            self._label_stack.append(label)

    def _exit_txn(self):
        if self._depth == 0:
            return
        label = self._label_stack.pop() if self._label_stack else None
        self._depth -= 1
        if self._depth > 0:
            if label and label not in self._open_labels:
                self._open_labels.append(label)
            return
        # 回到最外层：检查是否真改了字节或延迟账本
        open_base = self._open_base
        self._open_base = None
        open_raw = self._open_raw
        open_pend = self._open_pend
        self._open_raw = self._open_pend = self._open_meta = None
        try:
            doc = self.doc
            same_plain = (len(doc.plain) == len(open_raw)
                          and bytes(doc.plain) == open_raw)
            same_pend = True
            if same_plain:
                for k, v in open_pend.items():
                    if hasattr(doc, k) and getattr(doc, k) != v:
                        same_pend = False
                        break
            if same_plain and same_pend:
                return  # 空操作：丢弃，不清 redo 栈，不发通知
            # 挑选历史标签
            final_label = label or open_base.get('label') or ''
            # 如果最外层 label 为空或是过泛的「确定/应用」等，用组内具体子操作标签替换/拼接
            child_labels = list(dict.fromkeys(
                l for l in self._open_labels if l and l != final_label))
            self._open_labels = []
            if not final_label or final_label in _GENERIC_LABELS:
                if len(child_labels) == 1:
                    final_label = child_labels[0]
                elif len(child_labels) > 1:
                    final_label = ' / '.join(child_labels[:2]) + (' 等' if len(child_labels) > 2 else '')
            if not final_label:
                final_label = '编辑存档'
            # 若 final_label 是「修改小队字段」这类通用字段名且是外层 group 给的，保留即可
            open_base['label'] = final_label
            self._compress_snap(open_base)
            self._undo.append(open_base)
            overflow = len(self._undo) - self.max_steps
            if overflow > 0:
                del self._undo[:overflow]
            # 新分支操作：清空重做栈
            self._redo = []
            self._notify()
        except Exception:
            self._open_labels = []
            # 绝不让历史记录异常破坏正常编辑

    # ------------------------------------------------------------------
    # 撤销 / 重做
    # ------------------------------------------------------------------
    def undo(self):
        if self._restoring or self._depth != 0 or not self._undo:
            return None
        target = self._undo.pop()
        cur = self._snapshot_live(label=target['label'])
        self._compress_snap(cur)
        self._redo.append(cur)
        try:
            self._apply(target)
        except Exception:
            # 恢复失败时把栈恢复回去，避免状态撕裂
            self._redo.pop()
            self._undo.append(target)
            raise
        self._notify()
        return target['label']

    def redo(self):
        if self._restoring or self._depth != 0 or not self._redo:
            return None
        target = self._redo.pop()
        cur = self._snapshot_live(label=target['label'])
        self._compress_snap(cur)
        self._undo.append(cur)
        try:
            self._apply(target)
        except Exception:
            self._undo.pop()
            self._redo.append(target)
            raise
        self._notify()
        return target['label']

    def _apply(self, target):
        """把 target 快照恢复到 doc（只回滚业务明文与账本，不动保存基准 contents/ranges/plain_orig）。"""
        doc = self.doc
        raw = zlib.decompress(target['plain_z'])
        self._restoring = True
        try:
            # 换新 bytearray 对象，避免外部残留 memoryview 导致 BufferError
            doc.plain = bytearray(raw)
            # 基础缓存全清（注意会清 _injected_keys 与 _map）
            doc._reset_caches()
            # 偏移/内容缓存全清
            for a in _OFFSET_CACHES:
                if hasattr(doc, a):
                    setattr(doc, a, None)
            doc._cache_len = len(doc.plain)
            # 还原延迟账本、info、注入键、地图挂载引用
            for k, v in target['pend'].items():
                setattr(doc, k, copy.deepcopy(v))
            info_copy = copy.deepcopy(target['info'])
            if isinstance(getattr(doc, 'info', None), dict):
                doc.info = info_copy
            if hasattr(doc, '_injected_keys'):
                doc._injected_keys = set(target['injected'] or ())
            if target.get('map_ref') is not None:
                doc._map = target['map_ref']
            # 重扫触发/标签记录表（偏移已变）
            doc.records = doc._scan_records()
            # dirty 状态回调
            if self._set_dirty is not None and target.get('dirty') is not None:
                try:
                    self._set_dirty(bool(target['dirty']))
                except Exception as e:
                    _LOG.debug('undo dirty hook failed: %s', e)
        finally:
            self._restoring = False


class _NullCtx(object):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


_NULL_CTX = _NullCtx()


class _MethodScope(object):
    def __init__(self, mgr, name):
        self.mgr = mgr
        self.name = name
        self.active = False

    def __enter__(self):
        self.active = not self.mgr._restoring
        if self.active:
            label = ACTION_LABELS.get(self.name, self.name)
            self.mgr._enter_txn(label)
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.active:
            # 异常抛出时同样收尾：若已写入部分字节则保留快照供撤回，未写入则自动丢弃
            self.mgr._exit_txn()
        return False


# ---------------------------------------------------------------------------
# 安装与自动包装
# ---------------------------------------------------------------------------
def get_undo(doc, max_steps=DEFAULT_MAX_STEPS):
    """取 doc 上的 UndoManager，没有就创建并安装公开方法拦截。"""
    mgr = getattr(doc, 'undo_mgr', None)
    if mgr is None or mgr.doc is not doc:
        install_doc_undo(doc, max_steps=max_steps)
        mgr = doc.undo_mgr
    return mgr


def install_doc_undo(doc, max_steps=DEFAULT_MAX_STEPS):
    """给 SaveDoc 安装撤销管理器，并在类层面包装一次公开候选写方法（幂等）。"""
    mgr = getattr(doc, 'undo_mgr', None)
    if mgr is None or mgr.doc is not doc:
        mgr = UndoManager(doc, max_steps=max_steps)
        doc.undo_mgr = mgr
    else:
        if max_steps and mgr.max_steps != int(max_steps):
            mgr.max_steps = int(max_steps)
    _wrap_savedoc_methods(type(doc))
    _wrap_core_module_writers()
    return mgr


def undo_group(doc, label=None):
    """便捷上下文管理器：`with undo_group(doc, '修改 xxx'):`；doc 未装 undo 时也能安全使用。"""
    if doc is None:
        return _NULL_CTX
    mgr = get_undo(doc)
    return mgr.group(label)


def _wrap_savedoc_methods(cls):
    if getattr(cls, '_undo_wrapped', False):
        return
    for name in list(vars(cls).keys()):
        if name.startswith('_') or name in READONLY_METHODS:
            continue
        fn = vars(cls)[name]
        if isinstance(fn, (staticmethod, classmethod)) or not callable(fn):
            continue
        setattr(cls, name, _make_method_wrapper(fn, name))
    # 类方法也要包（set_game_dir 已在只读白名单；其它 classmethod 极少）
    setattr(cls, '_undo_wrapped', True)


def _make_method_wrapper(fn, name):
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        mgr = getattr(self, 'undo_mgr', None)
        if mgr is None or mgr._restoring:
            return fn(self, *args, **kwargs)
        with mgr._method_scope(name):
            return fn(self, *args, **kwargs)
    wrapper._undo_wrapped_fn = True
    return wrapper


def _wrap_module_func(mod, fname, label=None):
    fn = getattr(mod, fname, None)
    if fn is None or not callable(fn) or getattr(fn, '_undo_wrapped_fn', False):
        return
    lbl = label or ACTION_LABELS.get(fname, fname)

    @functools.wraps(fn)
    def wrapper(doc, *args, **kwargs):
        if doc is None or not hasattr(doc, 'plain'):
            return fn(doc, *args, **kwargs)
        mgr = get_undo(doc)
        if mgr._restoring:
            return fn(doc, *args, **kwargs)
        with mgr.group(lbl):
            return fn(doc, *args, **kwargs)
    wrapper._undo_wrapped_fn = True
    setattr(mod, fname, wrapper)


_MODULE_WRAP_DONE = False


def _wrap_core_module_writers():
    """包装 core 里以 doc 为第一参数直接改明文的模块级写函数。"""
    global _MODULE_WRAP_DONE
    if _MODULE_WRAP_DONE:
        return
    _MODULE_WRAP_DONE = True
    try:
        try:
            from . import ai_objects as aio
        except Exception:
            import ai_objects as aio
        aio_labels = {
            'set_team_veteran': '修改小队星级', 'set_taskforce_member': '修改特遣编成',
            'set_taskforce_size': '修改特遣人数', 'clear_taskforce': '清空特遣部队',
            'set_team_script': '修改小队脚本', 'set_team_house': '修改小队所属阵营',
            'set_team_waypoint': '修改小队路径点', 'set_team_loadable': '修改小队装载属性',
            'set_team_tag': '修改小队关联标签', 'set_team_flag': '修改小队标志',
            'set_team_mc_decision': '修改小队心控结果', 'remove_taskforce_member': '删除特遣槽位',
            'set_taskforce_units': '修改特遣部队编成', 'set_script_entries': '修改动作脚本步骤',
            'set_ai_name': '修改 AI 名称',
        }
        for fname, lbl in aio_labels.items():
            _wrap_module_func(aio, fname, lbl)
    except Exception as e:
        _LOG.debug('wrap ai_objects failed: %s', e)
    try:
        try:
            from . import obj_options as oo
        except Exception:
            import obj_options as oo
        _wrap_module_func(oo, 'apply_building_options', '修改建筑选项')
        _wrap_module_func(oo, 'apply_unit_options', '修改单位选项')
    except Exception as e:
        _LOG.debug('wrap obj_options failed: %s', e)
    try:
        try:
            from . import limbo_clean
        except Exception:
            import limbo_clean
        _wrap_module_func(limbo_clean, 'clean', '清除无坐标单位')
    except Exception as e:
        _LOG.debug('wrap limbo_clean failed: %s', e)
