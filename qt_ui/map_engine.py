# -*- coding: utf-8 -*-
"""真地图引擎：core/tile_render.render_true_map 真 TMP 贴图 + 精确 2:1 等距坐标变换 + 精灵缓存。

线程模型：
  · 主线程 prepare_snapshot() 只读快照轻量数据（不碰 blob 写操作）；
  · worker 线程 render_snapshot_qimage() 纯像素渲染并缩放为半尺寸 QImage（不碰 SaveDoc）；
  · 主线程收到 QImage 后创建 QPixmap，并按需生成单位精灵/幽灵贴图缓存。
坐标约定（与原版 page_mapview._mv_tm_c / _mv_tm_pick 完全一致）：
  逻辑画布坐标 = 1x 世界像素坐标 - meta['offset']。
  格 (x,y) 中心逻辑坐标：cx = 30*(x-y) - ox, cy = 15*(x+y) + 30 - 15*lv - oy。
"""
import os
import sys
import time

from PySide6.QtCore import Qt, QThread, Signal, QPointF
from PySide6.QtGui import QImage, QPixmap, QPolygonF
from PySide6.QtCore import QPoint

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CORE = os.path.join(_HERE, 'core')
if _CORE not in sys.path:
    sys.path.insert(0, _CORE)


def prepare_snapshot(doc, theater):
    """主线程收集纯渲染所需快照（深拷贝关键 list/dict，worker 不触碰 SaveDoc）。"""
    mp = doc.terrain_from_save(theater)
    ovl = None
    trees = None
    try:
        oc = doc.overlay_cells() or {}
        od = doc.overlay_data_cells() or {}
        if oc:
            ovl = {xy: (t, od.get(xy, 0)) for xy, t in oc.items()}
    except Exception:
        ovl = None
    try:
        trees = [(t.get('x'), t.get('y'), t.get('type')) for t in (doc.terrain_objects() or [])
                 if t.get('x') is not None and t.get('y') is not None]
    except Exception:
        trees = None

    us_rows = []
    try:
        for r in (doc.unit_records() or []):
            x, y = r.get('x'), r.get('y')
            if x is None or y is None:
                continue
            try:
                facing = int(r.get('facing') or 0) & 0xFFFF
            except (TypeError, ValueError):
                facing = 0
            us_rows.append({'x': int(x), 'y': int(y),
                            'type': str(r.get('type') or '?'),
                            'house': str(r.get('house') or ''),
                            'class': str(r.get('class') or ''),
                            'facing': facing})
    except Exception:
        pass

    blds_raw = doc.buildings() or []
    gk = {}
    try:
        gk = {v: k for k, v in (doc.house_keys() or {}).items()}
    except Exception:
        pass
    bd_rows = []
    for b in blds_raw:
        x, y = b.get('x'), b.get('y')
        if x is None or y is None:
            continue
        h = b.get('house')
        if isinstance(h, int) or (isinstance(h, str) and h.isdigit()):
            try:
                h = gk.get(int(h), str(h))
            except (TypeError, ValueError):
                h = str(h)
        bd_rows.append({'x': int(x), 'y': int(y), 'type': str(b.get('type') or '?'), 'house': str(h or '')})

    house_colors = {}
    try:
        for nm in (doc.house_keys() or {}):
            try:
                rgb = doc.house_rgb(nm)
                if rgb:
                    house_colors[str(nm).strip().lower()] = rgb
            except Exception:
                pass
    except Exception:
        pass

    return {
        'mp': mp, 'ovl': ovl, 'trees': trees, 'us_rows': us_rows, 'bd_rows': bd_rows,
        'house_colors': house_colors, 'theater': theater,
    }


def render_snapshot_qimage(snap, game_dir, draw_overlays=True, draw_trees=True,
                           draw_entities=True, half=False):
    """在工作线程执行（不碰 SaveDoc，不创建 QPixmap）：返回 (QImage, full_w, full_h, meta, vfs, tdef)。

    默认 half=False 保留 1x 原始全分辨率像素（玩家反馈缩半尺寸后放大模糊，必须点对点清晰）。
    """
    import tile_render as tr

    vfs = tr.GameVfs(game_dir)
    tdef = tr._theater_def(snap['mp'].get('theater') or snap.get('theater') or 'TEMPERATE')
    ctx_box = {}

    def _cb(w, h, buf, ctx):
        if isinstance(ctx, dict):
            ctx_box['vfs'] = ctx.get('vfs') or vfs
            ctx_box['tdef'] = ctx.get('tdef') or tdef

    w, h, buf, meta = tr.render_true_map(
        game_dir, '', vfs=vfs, scale=1, use_level=True, mp=snap['mp'],
        overlays=snap.get('ovl'), terrain_objs=snap.get('trees'),
        draw_overlays=draw_overlays, draw_trees=draw_trees,
        units=snap.get('us_rows'), buildings=snap.get('bd_rows'),
        draw_entities=draw_entities, house_colors=snap.get('house_colors'),
        layers_cb=_cb,
    )

    # ★实时精灵层预热（在后台 worker 线程完成，主线程零冷启动卡顿）：
    #   底图只烘地形/矿/树（draw_entities=False），单位与建筑全由画布精灵层实时画。
    #   这里按「型号+所属+朝向桶」去重（约百余种组合），把首次 SHP/VXL 冷启动和贴图
    #   解码都放在后台做完，主线程只需从 png 建 QPixmap。
    pre = {}
    mp = snap['mp']
    lv0 = int(meta.get('lv0') or 0) if isinstance(meta, dict) else 0
    try:
        todo = []
        seen = set()
        for kind, rows in (('unit', snap.get('us_rows') or []),
                           ('building', snap.get('bd_rows') or [])):
            for r in rows:
                tname = str(r.get('type') or '')
                if not tname or tname == '?':
                    continue
                house_s = str(r.get('house') or '')
                cls_s = str(r.get('class') or ('building' if kind == 'building' else ''))
                fk = (int(r.get('facing') or 0) & 0xFFFF) // 8192
                facing_b = fk * 8192 if kind == 'unit' else 0
                cls_key = str(r.get('class') or '') if kind == 'unit' else ''
                sk = sprite_key(kind, tname, house_s, cls_key, facing_b, 1.0)
                if sk in seen:
                    continue
                seen.add(sk)
                todo.append((sk, kind, tname, house_s, cls_key, facing_b))
        for sk, kind, tname, house_s, cls_key, facing_b in todo:
            try:
                info = tr.entity_sprite_image(
                    vfs, tdef, mp,
                    {'type': tname, 'x': 200, 'y': 200, 'house': house_s,
                     'class': (cls_key or ('building' if kind == 'building' else '')),
                     'facing': facing_b},
                    kind=kind, terrain=mp.get('terrain') or {}, lv0=lv0, use_level=True,
                    house_colors=snap.get('house_colors'), alpha_scale=1.0)
                if info and info.get('png'):
                    pre[sk] = (info['png'], int(info['x0']) - int(info['ax']),
                               int(info['y0']) - int(info['ay']))
            except Exception:
                continue
    except Exception:
        pass
    # 转成 RGB32 QImage 后深拷贝脱离原始 bytearray，随后立即释放 ~216MB 的源缓冲
    img = QImage(bytes(buf), w, h, w * 3, QImage.Format_RGB888).convertToFormat(QImage.Format_RGB32).copy()
    del buf
    import gc
    gc.collect()
    if half:
        img = img.scaled(max(1, w // 2), max(1, h // 2), Qt.IgnoreAspectRatio, Qt.FastTransformation).copy()
    return img, w, h, meta, ctx_box.get('vfs') or vfs, ctx_box.get('tdef') or tdef, pre


class TrueMapRenderWorker(QThread):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, snap, game_dir, opts, gen, parent=None):
        super().__init__(parent)
        self.snap = snap
        self.game_dir = game_dir
        self.opts = opts
        self.gen = gen

    def run(self):
        try:
            res = render_snapshot_qimage(
                self.snap, self.game_dir,
                draw_overlays=self.opts.get('draw_overlays', True),
                draw_trees=self.opts.get('draw_trees', True),
                draw_entities=self.opts.get('draw_entities', True),
                half=bool(self.opts.get('half', False)))
            self.done.emit((self.gen, res))
        except Exception as e:
            import traceback
            traceback.print_exc()
            self.failed.emit('%s: %s' % (self.gen, e))


def sprite_key(kind, tname, house, cls='', facing=0, alpha=1.0):
    """精灵缓存统一键（预热与 engine.sprite 共用，保证预热的条目 100% 命中）。"""
    kind_s = 'building' if kind == 'building' else 'unit'
    fk = ((int(facing or 0) & 0xFFFF) // 8192) if kind_s == 'unit' else 0
    return (kind_s, str(tname or '').upper(), str(house or '').strip().lower(),
            str(cls or ''), fk, round(float(alpha), 2))


class TrueMapEngine:
    """主线程持有：缩放后的真地形 QPixmap、坐标换算、单位精灵缓存。"""

    def __init__(self, qimg_half, full_w, full_h, meta, mp, vfs, tdef, game_dir, house_colors,
                 decl_size=(0, 0), pre_sprites=None):
        self.pm = QPixmap.fromImage(qimg_half)
        self.full_w = int(full_w)
        self.full_h = int(full_h)
        # 底图绘制目标矩形（通常与 full_w×full_h 1:1 原尺寸一致）
        self.pm_scale_x = float(self.full_w) / max(1, self.pm.width())
        self.pm_scale_y = float(self.full_h) / max(1, self.pm.height())
        self.meta = meta or {}
        off = self.meta.get('offset') or (0, 0)
        self.ox, self.oy = int(off[0]), int(off[1])
        self.lv0 = int(self.meta.get('lv0') or 0)
        self.W, self.H = (int(decl_size[0] or 0), int(decl_size[1] or 0))
        self.mp = mp
        self.terr = mp.get('terrain') or {}
        self.vfs = vfs
        self.tdef = tdef
        self.game_dir = game_dir
        self.house_colors = house_colors or {}
        self._spr_cache = {}
        if pre_sprites:
            for sk, val in pre_sprites.items():
                try:
                    png, dx, dy = val
                    pm = QPixmap()
                    if pm.loadFromData(png):
                        self._spr_cache[sk] = (pm, dx, dy)
                except Exception:
                    continue

    def level_of(self, gx, gy):
        rec = self.terr.get((int(gx), int(gy)))
        try:
            return int(rec[2] or 0) if rec else self.lv0
        except Exception:
            return self.lv0

    def cell_center(self, gx, gy):
        """返回该格菱形中心在逻辑画布坐标（全分辨率 1x 像素，减 offset）的位置。"""
        gx, gy = int(gx), int(gy)
        lv = self.level_of(gx, gy)
        return (30 * (gx - gy) - self.ox,
                15 * (gx + gy) + 30 - 15 * lv - self.oy)

    def diamond_corners(self, gx, gy):
        """该格菱形的四个屏幕/逻辑顶点（上、右、下、左），与原版公式一致。"""
        cx, cy = self.cell_center(gx, gy)
        return [(cx, cy - 15), (cx + 30, cy), (cx, cy + 15), (cx - 30, cy)]

    def pick_cell(self, px, py):
        """逻辑画布像素 → 地图格 (rx, ry)：原版菱形度量（高台优先）。"""
        u, v = px + self.ox, py + self.oy
        s = (v - 30) / 15.0
        d = u / 30.0
        rx0 = int(round((s + d) / 2.0))
        ry0 = int(round((s - d) / 2.0))
        cand = set()
        # ±10 邻域覆盖高台 level 0~15 抬升导致的初解最大 ~7.5 格偏移（原版 ±4 在高台会漏格）
        for dx in range(-10, 11):
            for dy in range(-10, 11):
                cand.add((rx0 + dx, ry0 + dy))

        valid = [c for c in cand
                 if not (self.W and self.H and not (self.W < c[0] + c[1] <= self.W + 2 * self.H
                                                    and abs(c[0] - c[1]) < self.W))]
        if not valid:
            return None

        def _key(c):
            rx, ry = c
            lv = self.level_of(rx, ry)
            dx = 30 * (rx - ry) - u
            dy = 15 * (rx + ry) + 30 - 15 * lv - v
            dd = abs(dx) / 30.0 + abs(dy) / 15.0
            # 精度 5 位小数吸收浮点毛刺；同级选高台；再平手用屏幕欧氏距离保证确定性
            return (round(dd, 5), -lv, abs(dx) + abs(dy))

        return min(sorted(valid), key=_key)

    def sprite(self, tname, house, cls='', facing=0, alpha=1.0, kind='unit'):
        """生成并缓存单位/建筑精灵贴图 → (QPixmap, dx_rel, dy_rel)。

        `kind`：`'unit'`（默认）或 `'building'`（建筑贴图，含所属色/地基锚点）。
        dx_rel, dy_rel 为贴图左上角相对「格心锚点」的偏移（世界 1x 像素，已抵消 level 差与 offset）。
        缓存键不含格子坐标，同型号换格直接命中缓存（0.0ms）。
        """
        house_s = str(house or '')
        kind_s = str(kind or 'unit')
        key = sprite_key(kind_s, tname, house_s, cls, facing, alpha)
        if key in self._spr_cache:
            return self._spr_cache[key]
        fk = key[4]
        cls_s = str(cls or '')
        tdef = self.tdef
        info = None
        try:
            import tile_render as tr
            row = {'type': str(tname), 'x': 200, 'y': 200, 'house': house_s,
                   'class': (cls_s or ('building' if kind_s == 'building' else '')),
                   'facing': ((fk * 8192) if kind_s == 'unit' else int(facing or 0) & 0xFFFF)}
            # 用已知高度 0 的参考格（或在第 200,200 的 level），dx_rel 相减后自动抵消 level 差
            info = tr.entity_sprite_image(
                self.vfs, tdef, self.mp, row, kind=('building' if kind_s == 'building' else 'unit'),
                terrain=self.terr,
                lv0=self.lv0, use_level=True, house_colors=self.house_colors,
                alpha_scale=float(alpha))
        except Exception:
            info = None
        res = None
        if info and info.get('png'):
            pm = QPixmap()
            if pm.loadFromData(info['png']):
                res = (pm, int(info['x0']) - int(info['ax']), int(info['y0']) - int(info['ay']))
        self._spr_cache[key] = res
        return res
