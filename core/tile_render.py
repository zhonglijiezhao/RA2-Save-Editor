# -*- coding: utf-8 -*-
"""真实地形底图渲染（2026-12-26 POC）—— TMP 解码 + iso 拼图

目标：把「地图 · 选位」现在的**平均色块**换成和游戏/地编同源的 **TMP 真图**。
数据链（每一个环节都对着 vera20k 的源码逐行核过）：

  1. MIX 内文件名哈希 = **Westwood 补齐后的标准 CRC32**（不是裸 CRC32）：
     大写文件名 → 补齐到 4 字节（首字节 = len%%4，其余补「最后一个整 4 字节组的
     首字符」）→ 标准 crc32 —— 见 assets/mix_hash.rs::westwood_pad / crc_engine。
     反例消歧：`rulesmd.ini`（11 字节）实测 0x8218F9F4，裸 crc32 是 0x1F674573
     ⇒ 以前「MIX ID 不是 CRC32」的旧结论就是漏了这一段 padding。
  2. theater 配置：`ra2md.mix → localmd.mix → temperatmd.ini`（82 个 TileSet，
     tile_id 空间 0..~500）。每段 `[TileSet%04d]`：
     `TilesInSet=N`（-1 终止）、`FileName=xxx`（空 = 占位无图）；
     第 i 个 tile（**1 起**）文件名 = `{FileName}{i:02}.{ext}`（ext: tem/sno/urb…）
     —— 见 map/theater.rs::parse_tileset_sections。
  3. TMP 文件：温带在 `ra2md.mix → isotemmd.mix`（45 个）、`ra2.mix → isotemp.mix`
     （1035 个）、`ra2.mix → temperat.mix`（237 个）。本模块按 VFS 顺序找。
  4. TMP 格式（assets/tmp_file.rs、tmp_decode.rs）：
     · 头 16B：`u32 tw, th, tile_w, tile_h`（tw/th 是模板格数、tile 是像素尺寸 60×30）
     · 偏移表 `u32[tw*th]`（0=空格）；每个 cell 52B 头：
       `i32 stored_x, stored_y; u32 extra_off, z_off, extra_z_off;
        i32 raw_extra_x, raw_extra_y; u32 extra_w, extra_h, flags;`
       `u8 @40: height, terrain_type, ramp_type, radar_l[3], radar_r[3]`
       flags: 1=extra（悬崖面/影子等在菱形之外的像素） 2=z 数据 4=damaged 变体
     · 菱形像素**不是 RLE**：从 52 字节后开始，每行宽 4→8→… 到 (tile_h/2−1)
       行后每行 −4（4 起步、步进 4），每行在 tile_w 内水平居中。
     · extra 是在菱形之后单独一块 `extra_w × extra_h`（相对 tile 原点
       `raw_extra_x−stored_x, raw_extra_y−stored_y`），非 0 的像素覆盖上去。
     · 颜色 = 调色板索引；`isotem.pal`（`ra2.mix → cache.mix`）768 字节 6-bit，
       引擎按 `v << 2` 扩成 8-bit（assets/pal_file.rs）。
  5. 屏幕位置（render/cell_window.rs 的公式，TILE_W=60 / H=30 / HEIGHT_STEP=15）：
         x = 30*(rx − ry) − 30
         y = 15*(rx + ry) + 15 − 15*level
     即 tile 矩形左上角。
  6. **IsoMapPack5 是差量存储**（2026-12-26 修「中间黑带」）：
     · 地图 `[Map] Size=W,H` 的整个 Size 菱形（`diamond_cells`：`W < rx+ry <= W+2H`
       且 `|rx−ry| < W`，ra2-decomp `MapClass::In_Radar`）先由 fill 填默认 tile ——
       `Fill=Water` 取 0..3 随机，否则 **tile 0**（`Clear01.tem`，见 `draw_fill_tile_index`），
       level = `[Map] Level`（`MapClass::Resize` + fill 行走 0x004ACF81..）；
     · pack 里的记录再逐格覆盖；`tile == 0xFFFF` / 越界 / 空槽位 ⇒ 按 `TILE_CLEAR`
       （tile 0）画（`cell.cpp`：`ITType != ISOTILE_NONE ? ... : IsometricTileTypes[TILE_CLEAR]`）；
     · 绘制顺序 = 引擎序（`Tactical::Draw_Tiles`）：`rx+ry` 升序（屏幕行），同排 `rx` 升序。
"""
import os
import re
import struct
import zlib

try:
    from core import mix as _mix
except Exception:                       # 脚本直跑（core 在 sys.path）
    import mix as _mix

TILE_W = 60
TILE_H = 30
HEIGHT_STEP = 15

# 各 theater 的定义（rules/theater.rs::THEATER_DEFS 的 Python 版）
#
# ★2026-12-26 第二轮定案（推翻 p509 的「overlay 全用 isolun」）：
#   overlay SHP 的调色板**按类型分流**（vera20k src/render/overlay_atlas.rs
#   与 bridge_atlas.rs，逐条对照 ra2-decomp：`flags.tiberium → theater palette` /
#   `flags.wall | is_veins | is_veinhole_monster → unit palette` / 其余 → iso palette）：
#     · 墙/围栏（Wall=yes：CAKRMW 红砖墙、CAFNCB/CAFNCP 铁栅）→ **unit 盘**
#       （unitubn.pal 下红砖墙/灰铁丝网与游戏截图一致；isolun 下呈蓝灰＝p509 误判之源）
#     · 矿/宝石（Tiberium=yes：TIB11/GEM04）→ **theater 盘**（urbann.pal 下金矿、
#       彩宝；iso 盘下是斑驳错色）
#     · 桥/低桥/岩石（其余）→ **iso 盘**（isoubn.pal 下 BRIDGE.UBN=深灰路+白护栏、
#       LOBRDG01.UBN=棕木桥，均与游戏截图一致；isolun 下木桥变蓝灰）
#   `nt_letter`：NewTheater=yes（art.ini）按**文件名第 2 个字母**取分剧场 SHP：
#     T温 A雪 U城 N新城市 D沙 L月，找不到退回 G（Ares 3.0p1 文档 + wiki c17）。
THEATER_DEFS = {
    'TEMPERATE': {'control': 'temperat', 'ext': 'tem', 'ini': 'temperatmd.ini',
                  'iso_pal': 'isotem.pal', 'unit_pal': 'unittem.pal',
                  'tib_pal': 'temperat.pal', 'nt_letter': 'T',
                  'archives': ['temperat.mix', 'tem.mix', 'isotemmd.mix', 'isotemp.mix']},
    'SNOW': {'control': 'snow', 'ext': 'sno', 'ini': 'snowmd.ini',
             'iso_pal': 'isosno.pal', 'unit_pal': 'unitsno.pal',
             'tib_pal': 'snow.pal', 'nt_letter': 'A',
             'archives': ['snowmd.mix', 'snow.mix', 'sno.mix', 'isosnomd.mix', 'isosnow.mix']},
    'URBAN': {'control': 'urban', 'ext': 'urb', 'ini': 'urbanmd.ini',
              'iso_pal': 'isourb.pal', 'unit_pal': 'uniturb.pal',
              'tib_pal': 'urban.pal', 'nt_letter': 'U',
              'archives': ['urban.mix', 'urb.mix', 'isourbmd.mix', 'isourb.mix']},
    'LUNAR': {'control': 'lunar', 'ext': 'lun', 'ini': 'lunarmd.ini',
              'iso_pal': 'isolun.pal', 'unit_pal': 'unitlun.pal',
              'tib_pal': 'lunar.pal', 'nt_letter': 'L',
              'archives': ['lunar.mix', 'lun.mix', 'isolunmd.mix', 'isolun.mix']},
    'DESERT': {'control': 'desert', 'ext': 'des', 'ini': 'desertmd.ini',
               'iso_pal': 'isodes.pal', 'unit_pal': 'unitdes.pal',
               'tib_pal': 'desert.pal', 'nt_letter': 'D',
               'archives': ['desert.mix', 'des.mix', 'isodesmd.mix', 'isodes.mix']},
    'NEWURBAN': {'control': 'urbann', 'ext': 'ubn', 'ini': 'urbannmd.ini',
                 'iso_pal': 'isoubn.pal', 'unit_pal': 'unitubn.pal',
                 'tib_pal': 'urbann.pal', 'nt_letter': 'N',
                 'archives': ['urbann.mix', 'ubn.mix', 'isoubnmd.mix', 'isoubn.mix']},
}

# NewTheater 找不到剧场版时的兜底字母（Ares：falls back to GGWEAP）
NT_FALLBACK_LETTER = 'G'

# ---- overlay 渲染的引擎常量（vera20k src/rules/overlay_types.rs / bridges.rs）----
# `Wall=yes | Tiberium=yes | Crate=yes` 的 overlay 绘制 Y bias（像素，负 = 抬）
OVERLAY_TYPE_Y_DRAW_BIAS = -12
# `Land=Railroad` 再抬 1px
OVERLAY_RAILROAD_Y_BIAS = -1
# 高桥（OverlayType 索引 24/25/237/238 = BRIDGE1/2、BRIDGEB1/2）：
#   状态字节 0..8 = NS 轴（BRIDGE1）、9..17 = EW 轴（BRIDGE2）；
#   state 0/9（完好）帧号 = state + 拉丁方[(ry&3)*4 + (rx&3)]（gamemd g_LatinSquare 实测）
#   state 0..8 Y 抬 -16；state 9..17 Y 抬 -31（CellClass::Get_Draw_Offset）
BRIDGE_BODY_LATIN_SQUARE = (0, 1, 2, 3, 3, 2, 1, 0, 2, 3, 0, 1, 1, 0, 3, 2)
HIGH_BRIDGE_IDX = (24, 25, 237, 238)
HIGH_BRIDGE_NAMES = ('BRIDGE1', 'BRIDGE2', 'BRIDGEB1', 'BRIDGEB2')
HIGH_BRIDGE_Y_NS = -16
HIGH_BRIDGE_Y_EW = -31


# --------------------------------------------------------------------------- #
# ① Westwood MIX 文件名哈希（TS/RA2）
# --------------------------------------------------------------------------- #
def _ww_pad(data):
    """补齐到 4 字节：首补 len%4，其余补 `data[len - len%4]` 那个字符。"""
    n = len(data)
    r = n % 4
    if not r:
        return data
    pad = 4 - r
    fill = data[n - r]
    return data + bytes([r]) + bytes([fill]) * (pad - 1)


def mix_hash(name):
    """RA2/YR 的 MIX 条目 ID = CRC32(westwood_pad(文件名大写))。"""
    return zlib.crc32(_ww_pad(name.upper().encode('latin-1', 'ignore'))) & 0xFFFFFFFF


# --------------------------------------------------------------------------- #
# ② theater ini 解析：tile_id → TMP 文件名
# --------------------------------------------------------------------------- #
def parse_theater_ini(text, ext):
    """`temperatmd.ini` 文本 → list[str|None]，下标 = tile_id。

    规则照 map/theater.rs::parse_tileset_sections：
      · `[TileSet%04d]` 从 0 连续读；**段不存在 ⇒ 停**；
      · ★2026-12-26（SAVE6E87 玩家实测，仿引擎 atoi 语义）：`TilesInSet` 值解析
        失败（TX 地形包 urbannmd.ini 段 105 写了 `TilesInSet=o`，字母 o）⇒
        **当 0 槽、继续读后面的段** —— 引擎/地编就是这么处理的（atoi('o')=0），
        原来直接停会把段 106..229（TX 追加 1645 个 tile）全丢掉，
        「新城市+TX 地形包」的档 950 以上的 tile 全渲染成黑块；
      · `TilesInSet<=0` ⇒ 占 0 槽；
      · `FileName` 空 ⇒ 占 N 槽但都是 None（blank tileset）；
      · 否则第 i 个（1 起）= `{FileName}{i:02}.{ext}`。
    """
    secs = {}
    cur = None
    for ln in text.splitlines():
        s = ln.strip()
        if not s or s.startswith(';'):
            continue
        if s.startswith('[') and ']' in s:
            cur = s[1:s.index(']')].strip().lower()
            secs.setdefault(cur, {})
            continue
        if cur is not None and '=' in s:
            k, v = s.split('=', 1)
            secs[cur].setdefault(k.strip().lower(), v.split(';')[0].strip())
    entries = []
    idx = 0
    while True:
        sec = secs.get('tileset%04d' % idx)
        if sec is None:
            break
        if 'tilesinset' in sec:
            try:
                tis = int(sec['tilesinset'])
            except (ValueError, TypeError):
                tis = 0          # ★坏值（如 'o'）＝引擎 atoi 语义 → 0 槽，继续
        else:
            break                # 键整个缺失才停（保持原行为）
        if tis <= 0:
            tis = 0
        fn = (sec.get('filename') or '').strip()
        if not fn:
            entries.extend([None] * tis)
        else:
            for i in range(1, tis + 1):
                entries.append('%s%02d.%s' % (fn, i, ext))
        idx += 1
    return entries


# --------------------------------------------------------------------------- #
# ③ TMP 解码（assets/tmp_file.rs + tmp_decode.rs）
# --------------------------------------------------------------------------- #
def _diamond_bytes(tile_w, tile_h):
    """一个 cell 的菱形像素索引字节数（行宽 4→+4…→−4，和 rust 完全同序）。"""
    total = 0
    rw = 4
    half = tile_h // 2 - 1
    for j in range(tile_h):
        total += rw
        if j < half:
            rw += 4
        else:
            rw = max(0, rw - 4)
    return total


def _unpack_diamond(src, tile_w, tile_h, buf, bw, ox, oy):
    """把菱形行序列铺进 `buf`（bw 像素宽），原点偏移 (ox, oy)。"""
    pos = 0
    rw = 4
    half = tile_h // 2 - 1
    for j in range(tile_h):
        if rw > 0:
            row = src[pos:pos + rw]
            pos += rw
            x = (tile_w - rw) // 2 - ox
            y = j - oy
            if 0 <= y and 0 <= x and x + rw <= bw:
                off = y * bw + x
                buf[off:off + rw] = row
        if j < half:
            rw += 4
        else:
            rw = max(0, rw - 4)


def _parse_cell(data, off, tile_w, tile_h):
    """解一个 TMP cell（52B 头 + 菱形 + 可选 z/extra），返回 dict 或 None。"""
    if off + 52 > len(data):
        return None
    hdr = data[off:off + 52]
    (stored_x, stored_y, extra_off, z_off, extra_z_off,
     raw_extra_x, raw_extra_y, ew, eh, flags) = struct.unpack_from('<iiIIIiiIII', hdr, 0)
    height_b, terr_type, ramp_type = hdr[40], hdr[41], hdr[42]
    has_extra = bool(flags & 1)
    has_z = bool(flags & 2)
    if has_extra:
        ex = raw_extra_x - stored_x
        ey = raw_extra_y - stored_y
        min_x = min(0, ex)
        min_y = min(0, ey)
        max_x = max(tile_w, ex + ew)
        max_y = max(tile_h, ey + eh)
        bw, bh = max_x - min_x, max_y - min_y
        ox, oy = min_x, min_y
    else:
        ex = ey = 0
        ew = eh = 0
        bw, bh = tile_w, tile_h
        ox, oy = 0, 0
    if bw <= 0 or bh <= 0 or bw > 2048 or bh > 2048:
        return None
    pix = bytearray(bw * bh)
    dlen = _diamond_bytes(tile_w, tile_h)
    d0 = off + 52
    if d0 + dlen > len(data):
        return None
    _unpack_diamond(data[d0:d0 + dlen], tile_w, tile_h, pix, bw, ox, oy)
    if has_extra:
        e0 = off + extra_off
        if e0 + ew * eh > len(data):
            return None
        extra = data[e0:e0 + ew * eh]
        for j in range(eh):
            by = ey + j - oy
            if not (0 <= by < bh):
                continue
            for i in range(ew):
                v = extra[j * ew + i]
                if v:
                    bx = ex + i - ox
                    if 0 <= bx < bw:
                        pix[by * bw + bx] = v
    return {'pixels': pix, 'w': bw, 'h': bh, 'ox': ox, 'oy': oy,
            'height': height_b, 'terrain_type': terr_type, 'ramp_type': ramp_type,
            'has_extra': has_extra, 'has_z': has_z}


def parse_tmp(data):
    """TMP 文件 → {'tw','th','w','h','cells': [dict|None]*tw*th}（不缓存，调用方缓存）。"""
    if len(data) < 16:
        return None
    tw, th, tile_w, tile_h = struct.unpack_from('<4I', data, 0)
    tw &= 0xff
    th &= 0xFF
    if not tw or not th or tile_w < 4 or tile_h < 2:
        return None
    count = tw * th
    if 16 + count * 4 > len(data):
        return None
    offs = struct.unpack_from('<%dI' % count, data, 16)
    cells = []
    for off in offs:
        cells.append(None if off == 0 else _parse_cell(data, off, tile_w, tile_h))
    return {'tw': tw, 'th': th, 'w': tile_w, 'h': tile_h, 'cells': cells}


# --------------------------------------------------------------------------- #
# ④ 调色板
# --------------------------------------------------------------------------- #
def parse_pal(data):
    """768 字节 6-bit VGA 调色板 → 256 个 (r,g,b)（引擎口径：`v << 2`）。"""
    out = []
    for i in range(256):
        j = i * 3
        if j + 3 > len(data):
            out.append((0, 0, 0))
        else:
            out.append((data[j] << 2, data[j + 1] << 2, data[j + 2] << 2))
    return out


# --------------------------------------------------------------------------- #
# ⑤ 游戏目录 VFS：散文件 → 顶层 MIX（expandmd* 数字大优先、再 ra2md/ra2）→ 嵌套
# --------------------------------------------------------------------------- #
class GameVfs(object):
    def __init__(self, game_dir):
        self.dir = game_dir
        self._tops = None
        self._sub = {}            # (id(top), entry_id) -> parsed mix or None
        self._cache = {}          # 文件名小写 -> bytes | None
        self._index = None        # ★fid -> (mix, entry)：全库一次性索引（见 _ensure_index）

    def _ensure_index(self):
        """★2026-12-26（剧场自动推断要读几千个 TMP）：一次性把全库建成本地索引。

        以前 `read()` 每个未命中文件名都要从顶层 BFS 钻 mix 找一遍 —— 像
        「剧场推断」这种要探几百个不存在文件的用法，一次 = 全库空扫一遍，
        实测 SAVE6E87 推断 48 秒。建一次索引（顺序与原 BFS 完全一致，保证
        「同名文件谁优先」不变）之后 read 就是 O(1) 查表。
        """
        if self._index is not None:
            return self._index
        idx = {}
        stack = list(self._open_tops())
        seen = 0
        while stack:
            m = stack.pop(0)
            seen += 1
            if seen > 4000:
                break
            tag = m.get('_name', '?')
            for e in m['entries']:
                idx.setdefault(e[0], (m, e))
            if tag.count('/') < 3:      # 最多钻 3 层（与原 read 一致）
                for sub in self._children(m, tag):
                    stack.append(sub)
        self._index = idx
        return idx

    def _open_tops(self):
        if self._tops is not None:
            return self._tops
        names = []
        try:
            for fn in os.listdir(self.dir):
                low = fn.lower()
                if low.endswith('.mix'):
                    names.append(fn)
        except Exception:
            names = []
        # 优先级（高→低）：expandmd99 … expandmd01 → ra2md.mix → ra2.mix →
        # language/langmd（只取必要的几类，其它跳过省时间）
        def rank(fn):
            low = fn.lower()
            if low.startswith('expandmd'):
                digs = ''.join(c for c in low[8:-4] if c.isdigit())
                return (0, -int(digs or 0))
            if low == 'ra2md.mix':
                return (1, 0)
            if low == 'ra2.mix':
                return (2, 0)
            return (9, 0)
        names.sort(key=rank)
        tops = []
        for fn in names:
            if rank(fn)[0] == 9:
                continue
            try:
                m = _mix.parse_mix(os.path.join(self.dir, fn))
            except Exception:
                m = None
            if m:
                m['_name'] = fn
                tops.append(m)
        self._tops = tops
        return tops

    @staticmethod
    def _children(m, tag):
        """把 m 里「像 MIX」的条目拆出来（缓存），返回子 mix 列表。"""
        subs = []
        for e in m['entries']:
            if e[2] < 16:
                continue
            try:
                if not _mix.looks_like_mix(m['data'], m['data_start'] + e[1], e[2]):
                    continue
                sub = _mix.parse_mix_prefix(m['data'], m['data_start'] + e[1], e[2])
            except Exception:
                continue
            if sub and sub.get('entries'):
                sub['_name'] = '%s/%s' % (tag, hex(e[0]))
                subs.append(sub)
        return subs

    def read(self, name):
        key = name.lower()
        if key in self._cache:
            return self._cache[key]
        res = None
        p = os.path.join(self.dir, name)
        if os.path.isfile(p):
            try:
                res = open(p, 'rb').read()
            except Exception:
                res = None
        if res is None:
            fid = mix_hash(name)
            ie = self._ensure_index().get(fid)
            if ie is not None:
                m, e = ie
                try:
                    res = bytes(_mix.entry_bytes(m, e))
                except Exception:
                    res = None
        self._cache[key] = res
        return res


# --------------------------------------------------------------------------- #
# ⑥ 渲染：把每个 cell 的 TMP 贴到 iso 坐标上
# --------------------------------------------------------------------------- #
def _theater_def(name):
    d = THEATER_DEFS.get(str(name or 'TEMPERATE').upper())
    return d or THEATER_DEFS['TEMPERATE']


def infer_theater(game_dir, tile_ids, vfs=None):
    """★2026-12-26（SAVE6E87 玩家）：没有 .MAP 时**按存档地形 tile 索引自动推断剧场**。

    为什么：存档里没有剧场字段（§278 定案），但剧场选错 ⇒ TMP 后缀/取色全错，
    「新城市 + TX 地形包」的档用默认 TEMPERATE 会整片黑块。引擎/地编知道剧场，
    我们只能反推 —— 反推依据：每个剧场 ini 的 tileset 覆盖区间与 TMP 素材不同。

    打分 =「越界 + 空槽 + TMP 文件实际读不到」的 tile 数，缺失**唯一最小**的
    剧场就是它。实测 SAVE6E87（有效 tile 628 种，max=2091）：
      NEWURBAN 0 ｜ SNOW 95 ｜ URBAN 49 ｜ DESERT 181 ｜ TEMPERATE 204 ｜ LUNAR 338
      ⇒ NEWURBAN 唯一命中。（SNOW 覆盖 2299 看似全覆盖，但高段 TMP 文件实际不存在。）

    返回 (剧场名或 None, {剧场: 缺失数})；无法唯一判定时剧场名为 None。
    """
    try:
        tiles = sorted({int(t) for t in (tile_ids or ()) if 0 <= int(t) < 0xFFFF})
    except Exception:
        return None, {}
    if not tiles:
        return None, {}
    try:
        if vfs is None:
            vfs = GameVfs(game_dir)
        scores = {}
        for name, td in THEATER_DEFS.items():
            raw = vfs.read(td['ini'])
            if not raw:
                scores[name] = len(tiles)
                continue
            try:
                ent = parse_theater_ini(raw.decode('latin-1', 'ignore'), td['ext'])
            except Exception:
                scores[name] = len(tiles)
                continue
            miss = 0
            for t in tiles:
                if t >= len(ent) or ent[t] is None or vfs.read(ent[t]) is None:
                    miss += 1
            scores[name] = miss
        best = min(scores.values())
        winners = [k for k, v in scores.items() if v == best]
        return (winners[0] if len(winners) == 1 else None), scores
    except Exception:
        return None, {}


# --------------------------------------------------------------------------- #
# ⑥ 地图填充：IsoMapPack5 是「差量」存储，没写的格子 = 填充 tile
# --------------------------------------------------------------------------- #
def parse_map_fill(path):
    """读地图 `[Map]` 的 `Fill` / `Level` → (fill:str, level:int)。

    ra2-decomp `MapClass::Resize` 把 Size 菱形里每个格子都先按 `Level` 建好，
    再由 fill 行走（`0x004ACF81..`）填默认 tile：
      · `Fill=Water` → 场景随机 0..3；否则（Clear/缺省）→ **tile 0**（`Clear01.tem`）。
    `IsoMapPack5` 只覆盖「与默认不同」的格子 —— 没出现在 pack 里的格子就是它。
    """
    fill, level = 'Clear', 0
    try:
        txt = open(path, 'rb').read().decode('utf-8', 'replace')
    except Exception:
        return fill, level
    m = re.search(r'(?m)^\[Map\](.*?)(?=^\[|\Z)', txt, re.S)
    if not m:
        return fill, level
    sec = m.group(1)
    m2 = re.search(r'(?m)^Fill\s*=\s*(\S*)', sec)
    if m2 and m2.group(1):
        fill = m2.group(1).strip()
    m3 = re.search(r'(?m)^Level\s*=\s*(-?\d+)', sec)
    if m3:
        level = int(m3.group(1)) & 0xFF
    return fill, level


def diamond_cells(w, h):
    """Size 菱形（`MapClass::In_Radar`）的全部格子，按引擎绘制顺序。

    条件（`SizeDiamond::from_size(W, H)`）：`near = W`、`far = W + 2H`，
    `near < rx+ry <= far` 且 `|rx-ry| < near`。
    顺序（`Tactical::Draw_Tiles` / `CellIterator`）：`rx+ry` 升序（屏幕行），
    同一行 `rx` 升序（从左到右）—— 这就是画家序，后画的盖住先画的。
    """
    near = int(w)
    far = int(w) + 2 * int(h)
    out = []
    for s in range(near + 1, far + 1):
        lo = (s - near) // 2 + 1
        hi = (s + near - 1) // 2
        for rx in range(lo, hi + 1):
            out.append((rx, s - rx))
    return out


def _pix_runs(pixels, pw, ph, pal):
    """索引图 → 「不透明像素的连续段」列表 `[(dy, dx, rgb_bytes)]`（0 = 透明）。"""
    runs = []
    for j in range(ph):
        base = j * pw
        i = 0
        while i < pw:
            if pixels[base + i] == 0:
                i += 1
                continue
            k = i
            while k < pw and pixels[base + k] != 0:
                k += 1
            seg = bytearray()
            for t in range(base + i, base + k):
                r, g, b = pal[pixels[t]]
                seg.append(r)
                seg.append(g)
                seg.append(b)
            runs.append((j, i, bytes(seg)))
            i = k
    return runs


def _pix_mask_runs(pixels, pw, ph):
    """索引图 → 非 0 像素的连续段 `[(dy, dx0, dx1)]`（影子帧：非 0 = 压暗）。"""
    runs = []
    for j in range(ph):
        base = j * pw
        i = 0
        while i < pw:
            if pixels[base + i] == 0:
                i += 1
                continue
            k = i
            while k < pw and pixels[base + k] != 0:
                k += 1
            runs.append((j, i, k))
            i = k
    return runs


def _cell_runs(cell, pal):
    """TMP cell → runs（缓存在 cell['_runs']）。"""
    runs = cell.get('_runs')
    if runs is None:
        runs = _pix_runs(cell['pixels'], cell['w'], cell['h'], pal)
        cell['_runs'] = runs
    return runs


# --------------------------------------------------------------------------- #
# ⑦ SHP(TS) 精灵：覆盖物（桥/围栏/矿…）与地形对象（树/石）用的是 SHP，不是 TMP
# --------------------------------------------------------------------------- #
def parse_shp(data):
    """SHP(TS) → {'w','h','frames': [{'x','y','w','h','pixels'} | None]}。

    格式（vera20k `assets/shp_file.rs` + `shp_decode.rs`）：
      · 头 8B：`u16 0, u16 画布宽, u16 画布高, u16 帧数`；
      · 每帧头 24B：`u16 x, y, w, h`；`@8 u8 format`（bit1 = 行式 RLE-Zero）；
        `@20 u32 data_off`（文件绝对偏移；0 / w=h=0 ⇒ 空帧）；
      · 帧像素 `0` = 透明；RLE 每行 `u16 行长（含自身）` + 数据（非 0 = 字面量，
        `0, n` = n 个透明）。
    """
    if len(data) < 8:
        return None
    zero, cw, ch, n = struct.unpack_from('<4H', data, 0)
    if zero != 0 or not cw or not ch or not n or 8 + n * 24 > len(data):
        return None
    frames = []
    for i in range(n):
        o = 8 + i * 24
        fx, fy, fw, fh = struct.unpack_from('<4H', data, o)
        fmt = data[o + 8]
        off = struct.unpack_from('<I', data, o + 20)[0]
        if not off or not fw or not fh or off >= len(data):
            frames.append(None)
            continue
        try:
            if fmt & 2:
                pix = _shp_rle(data[off:], fw, fh)
            else:
                pix = bytes(data[off:off + fw * fh])
                if len(pix) < fw * fh:
                    pix += b'\x00' * (fw * fh - len(pix))
        except Exception:
            frames.append(None)
            continue
        frames.append({'x': fx, 'y': fy, 'w': fw, 'h': fh, 'pixels': pix})
    return {'w': cw, 'h': ch, 'frames': frames}


def _shp_rle(data, w, h):
    """SHP(TS) 行式 RLE-Zero → w*h 个调色板索引。"""
    out = bytearray()
    off = 0
    n = len(data)
    for _row in range(h):
        if off + 2 > n:
            break
        ln = data[off] | (data[off + 1] << 8)
        end = min(n, off + max(2, ln))
        p = off + 2
        got = 0
        while got < w and p < end:
            b = data[p]
            p += 1
            if b:
                out.append(b)
                got += 1
            else:
                if p >= end:
                    break
                c = data[p]
                p += 1
                k = min(c, w - got)
                out.extend(b'\x00' * k)
                got += k
        if got < w:
            out.extend(b'\x00' * (w - got))
        off = off + ln if ln >= 2 else end
    if len(out) < w * h:
        out.extend(b'\x00' * (w * h - len(out)))
    return bytes(out[:w * h])


def _pal_sig(pal):
    """pal 的内容指纹（帧缓存 key）。pal 每次渲染都新建 list，id(pal) 会被
    地址复用撞车（frame 缓存跨调用保留）⇒ 用内容 hash。"""
    try:
        return hash(tuple(pal))
    except Exception:
        return id(pal)


def _frame_runs(fr, pal):
    # ★2026-12-26：缓存 key 必须带调色板！原来只挂在 frame 对象上，同一帧被
    #   第一个使用者（比如 TMP 通道的 pal）渲过后就永久锁定那套颜色——
    #   overlay 换盘（isolun）后帧还是 iso 色 = 用户报的「斑驳/错色」元凶之一。
    key = _pal_sig(pal)
    runs = fr.get('_runs_map')
    if runs is None:
        runs = {}
        fr['_runs_map'] = runs
    got = runs.get(key)
    if got is None:
        got = _pix_runs(fr['pixels'], fr['w'], fr['h'], pal)
        runs[key] = got
    return got


def _frame_mask_runs(fr):
    runs = fr.get('_mruns')
    if runs is None:
        runs = _pix_mask_runs(fr['pixels'], fr['w'], fr['h'])
        fr['_mruns'] = runs
    return runs


def _ini_sections(text):
    """极简 INI → `{段名小写: {键小写: 值}}`（同名段先到先得；去 `;` 注释）。"""
    secs = {}
    cur = None
    for ln in text.splitlines():
        s = ln.strip()
        if not s or s.startswith(';'):
            continue
        if s.startswith('[') and ']' in s:
            cur = s[1:s.index(']')].strip().lower()
            secs.setdefault(cur, {})
            continue
        if cur is not None and '=' in s:
            k, v = s.split('=', 1)
            secs[cur].setdefault(k.strip().lower(), v.split(';')[0].strip())
    return secs


def _vfs_ini(vfs, name):
    """VFS 读 `rulesmd.ini` / `artmd.ini` 并缓存解析结果（读不到返回 {}）。"""
    cache = getattr(vfs, '_ini_cache', None)
    if cache is None:
        cache = {}
        vfs._ini_cache = cache
    key = name.lower()
    if key not in cache:
        raw = vfs.read(name)
        cache[key] = _ini_sections(raw.decode('latin-1', 'replace')) if raw else {}
    return cache[key]


def _vfs_shp(vfs, name):
    """VFS 读 SHP 并缓存解析结果（按小写名）。"""
    cache = getattr(vfs, '_shp_cache', None)
    if cache is None:
        cache = {}
        vfs._shp_cache = cache
    key = name.lower()
    if key not in cache:
        raw = vfs.read(name)
        cache[key] = parse_shp(raw) if raw else None
    return cache[key]


def _sprite_of(vfs, tdef, image, art_sec):
    """图像名 + art 段 → SHP。

    ★2026-12-26（SAVE6E87 墙色排查终案）：**art.ini `NewTheater=yes` 的精灵
    不是换文件后缀，而是换文件名第 2 个字母**（Ares 3.0p1 文档 + wiki c17 定案）：
      `[CAKRMW]` 在新城市（UBN）剧场取 **CNKRMW.SHP**（isoubn.mix 内），温带取
      CTKRMW.SHP、雪地取原名 CAKRMW.SHP（A=雪字母）；剧场版不存在退回 G 字母
      （CCKRMW），再退回原名。CNKRMW 与 CAKRMW 同为 103624B 但内容不同——
      之前一直用 CAKRMW 渲，帧内容就错了。
    非 NewTheater 精灵维持旧序：`{img}.{theater ext}` → `{img}.shp`。
    """
    img = (image or '').strip()
    if not img:
        return None

    def _try(name):
        s = _vfs_shp(vfs, name)
        return s

    if str((art_sec or {}).get('newtheater', '')).strip().lower() in ('yes', 'true', '1') \
            and len(img) >= 2:
        letter = tdef.get('nt_letter')
        if letter:
            # 原名第 2 字母恰好就是本剧场字母时（如雪地取 CAKRMW 原名）无需替换
            if img[1].upper() != letter.upper():
                alt = img[0] + letter + img[2:]
                for cand in ('%s.%s' % (alt, tdef['ext']), '%s.shp' % alt):
                    s = _try(cand)
                    if s:
                        return s
                fb = img[0] + NT_FALLBACK_LETTER + img[2:]
                for cand in ('%s.%s' % (fb, tdef['ext']), '%s.shp' % fb):
                    s = _try(cand)
                    if s:
                        return s
    for cand in ('%s.%s' % (img, tdef['ext']), '%s.shp' % img):
        s = _try(cand)
        if s:
            return s
    return None


def _blit_runs(buf, stride, W, H, x0, y0, runs):
    for j, i, rgb in runs:
        yy = y0 + j
        if yy < 0 or yy >= H:
            continue
        n = len(rgb) // 3
        xx = x0 + i
        if xx < 0 or xx + n > W:
            continue
        o = yy * stride + xx * 3
        buf[o:o + len(rgb)] = rgb


def _blit_shadow(buf, stride, W, H, x0, y0, runs):
    """SHP 影子帧：非 0 像素把底图压暗一半（引擎 SHAPE_SHADOW 同口径）。"""
    for j, i0, i1 in runs:
        yy = y0 + j
        if yy < 0 or yy >= H:
            continue
        a0 = x0 + i0
        a1 = x0 + i1
        if a0 < 0 or a1 > W:
            continue
        o = yy * stride + a0 * 3
        for _ in range(a1 - a0):
            buf[o] >>= 1
            buf[o + 1] >>= 1
            buf[o + 2] >>= 1
            o += 3


def _overlay_registry(vfs):
    """rulesmd `[OverlayTypes]` → `{引擎索引: 名字}`。

    ★索引 = 列表**位置（0 起）**，不是 INI 键（键在 40/41/183 缺号，比引擎枚举大 1~4；
      例：键 209=LOBRDB01 在引擎里是 205）。与 `editor_core.overlay_names` 同口径。
    """
    rules = _vfs_ini(vfs, 'rulesmd.ini')
    rows = []
    for k, v in (rules.get('overlaytypes') or {}).items():
        if k.isdigit():
            rows.append((int(k), (v or '').strip()))
    rows.sort(key=lambda t: t[0])
    return {i: nm for i, (_k, nm) in enumerate(rows)}


def _ovl_flags(rules, name):
    """overlay 类型（rules 同名段）→ 渲染要用的 flags（vera20k OverlayTypeFlags 子集）。

    只取影响贴图的三类：`Wall=yes`（墙/围栏）、`Tiberium=yes`（矿/宝石）、
    `Crate=yes`（箱子）—— 它们走 unit 或 theater 盘且自带 -12px Y bias；
    `Land=Railroad` 再 -1。`IsVeins/IsVeinholeMonster` 只改盘不改 bias。
    """
    sec = rules.get(str(name or '').lower()) or {}

    def _yn(k):
        return str(sec.get(k, '')).strip().lower() in ('yes', 'true', '1')

    return {'wall': _yn('wall'), 'tiberium': _yn('tiberium'), 'crate': _yn('crate'),
            'veins': _yn('isveins'), 'veinhole': _yn('isveinholemonster'),
            'land': str(sec.get('land', '')).strip().lower()}


def _overlay_frame_and_bias(oid, name, flags, data, rx, ry):
    """overlay 格的 SHP 帧号 + 额外 Y 偏移（像素，负 = 抬）。

    · 高桥（BRIDGE1/2、BRIDGEB1/2）：data = **桥状态字节**（0..8 NS / 9..17 EW），
      不是帧号！state 0/9（完好）帧号 = state + 拉丁方[(ry&3)*4 + (rx&3)]
      （gamemd g_LatinSquare；否则全图同帧 0 ⇒ 每格贴同一段桥、接缝处「断裂」）；
      Y 偏移 state 0..8 = -16、9..17 = -31（CellClass::Get_Draw_Offset）。
    · 其余：data 直接是帧号；`Wall/Tiberium/Crate=yes` → Y bias -12，
      `Land=Railroad` 再 -1。
    """
    state = int(data or 0)
    if oid in HIGH_BRIDGE_IDX or str(name or '').upper() in HIGH_BRIDGE_NAMES:
        if state in (0, 9):
            frame = state + BRIDGE_BODY_LATIN_SQUARE[((int(ry) & 3) << 2) + (int(rx) & 3)]
        else:
            frame = state
        ybias = HIGH_BRIDGE_Y_NS if state <= 8 else HIGH_BRIDGE_Y_EW
        return frame, ybias
    ybias = OVERLAY_TYPE_Y_DRAW_BIAS if (flags.get('tiberium') or flags.get('wall')
                                         or flags.get('crate')) else 0
    if flags.get('land') == 'railroad':
        ybias += OVERLAY_RAILROAD_Y_BIAS
    return state, ybias


def _overlay_pal(flags, pal_iso, pal_unit, pal_tib):
    """overlay 用哪套盘（vera20k overlay_atlas.rs 分流）：tiberium→theater 盘；
    wall/veins/veinhole→unit 盘；其余→iso 盘。"""
    if flags.get('tiberium'):
        return pal_tib
    if flags.get('wall') or flags.get('veins') or flags.get('veinhole'):
        return pal_unit
    return pal_iso


def _terrain_registry(vfs):
    """rulesmd 的地形对象段 → `{名字小写: {'spawns_tiberium','is_animated'}}`。

    地形对象没有 `[TerrainTypes]` 的索引表可依赖，直接用类型名查同名段
    （`[TIBTRE01]` 等；`SpawnsTiberium=` / `IsAnimated=` 都在段里）。
    """
    rules = _vfs_ini(vfs, 'rulesmd.ini')
    return rules


def render_true_map(game_dir, map_path, vfs=None, scale=1, bg=(12, 12, 12),
                    mp=None, use_level=True, overlays=None, terrain_objs=None,
                    draw_overlays=True, draw_trees=True):
    """真实 TMP 底图 → (w, h, bytearray RGB, meta)。

    `mp` 取 `map_render.parse_map` 的结果（IsoMapPack5 原始 (x,y) 等距坐标）。
    位置公式：`x = 30*(rx-ry) - 30`、`y = 15*(rx+ry) + 15 - 15*level`（+ tile 的 extra 原点）。

    ★IsoMapPack5 是**差量**存储（2026-12-26 修）：
      · 地图 `[Map] Size=W,H` 的整个 Size 菱形（`diamond_cells`）先按 fill 填默认
        tile（Clear → tile 0 `Clear01.tem`；Water → 0..3 伪随机），level = `[Map] Level`；
      · pack 里的记录再逐格覆盖；
      · 记录里 `tile == 0xFFFF` / 越界 / 空槽位 ⇒ 引擎按 `TILE_CLEAR`（tile 0）画
        （ra2-decomp `cell.cpp`：`ITType != ISOTILE_NONE ? IsometricTileTypes[ITType]
        : IsometricTileTypes[TILE_CLEAR]`）。

    ★覆盖物 / 地形对象（2026-12-26 补）：它们是 **SHP** 精灵，不在 TMP 底图里。
      · `overlays`：`{(x,y): (类型索引, data字节)}`（或 `{(x,y): 索引}`）；帧号 = data 字节
        （`CellClass::DrawOverlay_Body` 直接拿 `Cell+0x11E`；墙 = `damage<<4|连通位`、
        矿 = 密度）；空帧/越界帧不画（低桥两侧列 data=0/2 就是空帧）。
      · `terrain_objs`：`[(x,y,类型名)]` 或 `[{'x','y','type'}]`；body 帧 0、shadow 帧
        `帧数//2`；`SpawnsTiberium=yes`（TIBTRE01）锚点上移 16px。
      · 两者锚点都在格菱形中心 `(30*(rx-ry), 15*(rx+ry)+30-15*level)`，
        精灵左上角 = 锚点 + `(frame_x - 画布宽//2, frame_y - 画布高//2)`（vera20k
        `stored_frame_offset` + `overlays.rs` 的 `screen + TILE/2 + offset`）。
      · 画在底图之后（底图整张 → 覆盖物按引擎序 → 地形对象按引擎序）。
    """
    import map_render as _mr
    if mp is None:
        mp = _mr.parse_map(map_path)
    tdef = _theater_def(mp.get('theater'))
    if vfs is None:
        vfs = GameVfs(game_dir)
    # theater ini
    ini_raw = vfs.read(tdef['ini'])
    if not ini_raw:
        raise RuntimeError('找不到 theater ini：%s（应从 ra2md.mix/localmd.mix 取）' % tdef['ini'])
    entries = parse_theater_ini(ini_raw.decode('utf-8', 'replace'), tdef['ext'])
    # 调色板
    pal_raw = vfs.read(tdef['iso_pal'])
    if not pal_raw:
        raise RuntimeError('找不到调色板：%s（应从 ra2.mix/cache.mix 取）' % tdef['iso_pal'])
    pal = parse_pal(pal_raw)
    # ★★2026-12-26 第二轮定案（vera20k overlay_atlas / bridge_atlas）：
    #   overlay SHP 的盘按**类型 flags 分流**（不再全用同一套）：
    #     · Wall=yes/IsVeins/IsVeinholeMonster → unit 盘（unitubn.pal：红砖墙/灰铁栅）
    #     · Tiberium=yes → theater 盘（urbann.pal：金矿/彩宝）
    #     · 其余（桥/低桥/岩石）→ iso 盘（isoubn.pal：深灰桥面白护栏 / 棕木桥）
    #   p509 的「全用 isolun」作废：那会让 CAKRMW 红砖墙变蓝灰、木桥变蓝灰+黄斑。
    pal_unit_raw = vfs.read(tdef['unit_pal'])
    pal_unit = parse_pal(pal_unit_raw) if pal_unit_raw else pal
    pal_tib_raw = vfs.read(tdef.get('tib_pal') or '')
    pal_tib = parse_pal(pal_tib_raw) if pal_tib_raw else pal
    # 每个 tile 的解码结果（按文件名缓存）
    tmp_cache = {}

    def _cell_of(tid, sub):
        """(tile_id, sub) → 解好的 TMP cell 或 None（越界/空槽位/读不到都 None）。"""
        if tid is None or tid < 0 or tid >= len(entries):
            return None
        fname = entries[tid]
        if not fname:
            return None
        if fname not in tmp_cache:
            raw = vfs.read(fname)
            tmp_cache[fname] = parse_tmp(raw) if raw else None
        tmp = tmp_cache[fname]
        if not tmp or not (0 <= sub < len(tmp['cells'])):
            return None
        return tmp['cells'][sub]

    # ---- 整张 Size 菱形：默认填充 → pack 覆盖 ----
    # ★必须用地图文件 `[Map] Size` 的**声明值**（`decl_size`）：`mp['size']` 会被
    #   地图页改写成「画布显示格数」（2W×2H 的菱形系），拿它当 Size 会把菱形放大 4 倍。
    #   没有 `decl_size`（地形取自存档 / 无 .MAP）⇒ 存档里本来就有全部格子，不填充。
    W, H = mp.get('decl_size') or (0, 0)
    fill, lv0 = parse_map_fill(map_path) if (map_path and os.path.isfile(str(map_path))) else ('Clear', 0)
    is_water = str(fill).strip().lower() == 'water'
    terrain = mp.get('terrain') or {}
    clear_cell = _cell_of(0, 0)
    if clear_cell is None:
        raise RuntimeError('找不到默认填充 tile（tile 0 = %s）' % (entries[0] if entries else '?'))

    def _cell_lv(rx, ry):
        """格子高度：pack 里有就用记录的 level；否则是填充格的 `[Map] Level`。"""
        rec = terrain.get((rx, ry))
        if rec is not None:
            return int(rec[2] or 0) if use_level else 0
        return lv0 if (W and H) else 0

    placed = []            # (sum, rx, sx, sy, cell) —— 已按绘制序
    if W and H:
        cells = diamond_cells(W, H)
        in_dia = set(cells)
        # 菱形外的 pack 记录（声明尺寸小于实际记录时）也要画：接在最后，仍按引擎序
        for k in sorted(terrain.keys(), key=lambda k: (k[0] + k[1], k[0])):
            if k not in in_dia:
                cells.append(k)
    else:                  # 没声明 Size：只画 pack / 存档里的格子（与旧行为一致）
        cells = sorted(terrain.keys(), key=lambda k: (k[0] + k[1], k[0]))
    n_fill = 0
    for rx, ry in cells:
        rec = terrain.get((rx, ry))
        if rec is None:
            if not (W and H):            # 无声明尺寸：不填充
                continue
            tid, sub, lv = (1 + (rx * 7 + ry * 13) % 3) if is_water else 0, 0, lv0
            n_fill += 1
        else:
            tid, sub, lv = rec
            if tid is None or tid == 0xFFFF or tid < 0 or tid >= len(entries):
                tid, sub = 0, 0          # ISOTILE_NONE → TILE_CLEAR
            elif not entries[tid]:
                tid, sub = 0, 0
        if not use_level:
            lv = 0
        cell = clear_cell if tid == 0 else _cell_of(tid, sub)
        if cell is None:
            # 记录指向的 TMP 缺图/子格越界 ⇒ 退回 Clear（引擎 Recalc_Attributes 同口径）
            cell = clear_cell
        sx = (TILE_W // 2) * (rx - ry) - (TILE_W // 2) + cell['ox']
        sy = (TILE_H // 2) * (rx + ry) + (TILE_H // 2) - HEIGHT_STEP * int(lv) + cell['oy']
        placed.append((rx + ry, rx, sx, sy, cell))
    if not placed:
        raise RuntimeError('没有解析出任何可贴图的 tile')

    # ---- 覆盖物（SHP 精灵）：帧号 = data 字节（高桥例外，见 _overlay_frame_and_bias）----
    ovl_items = []          # (sum, rx, x0, y0, frame, pal)
    ovl_fallback = []       # 没画成真实贴图的格（UI 退回画标记点）
    if draw_overlays and overlays:
        reg = _overlay_registry(vfs)
        art = _vfs_ini(vfs, 'artmd.ini')
        rules = _vfs_ini(vfs, 'rulesmd.ini')
        for xy in sorted(overlays.keys(), key=lambda k: (int(k[0]) + int(k[1]), int(k[0]))):
            rx, ry = int(xy[0]), int(xy[1])
            val = overlays[xy]
            if isinstance(val, (tuple, list)):
                tid, data = int(val[0]), int(val[1] if len(val) > 1 else 0)
            else:
                tid, data = int(val), 0
            nm = reg.get(tid)
            if not nm:
                ovl_fallback.append((rx, ry))
                continue
            fl = _ovl_flags(rules, nm)
            asec = art.get(nm.lower()) or {}
            img = asec.get('image') or (rules.get(nm.lower()) or {}).get('image') or nm
            # ★高桥系统特例：BRIDGE1..4 共用 `BRIDGE.shp/.ubn`（引擎硬编码，
            #   art.ini 里 [BRIDGE1] 无 Image 键）；不加这条 BRIDGE1 永远找不到图。
            if nm.upper() in ('BRIDGE1', 'BRIDGE2', 'BRIDGE3', 'BRIDGE4'):
                img = 'BRIDGE'
            shp = _sprite_of(vfs, tdef, img, asec)
            fidx, ybias = _overlay_frame_and_bias(tid, nm, fl, data, rx, ry)
            if not shp or not (0 <= fidx < len(shp['frames'])):
                ovl_fallback.append((rx, ry))
                continue
            fr = shp['frames'][fidx]
            if not fr:
                continue                    # 空帧（低桥两侧列 data=0/2）：引擎也不画
            lv = _cell_lv(rx, ry)
            ax = (TILE_W // 2) * (rx - ry)
            ay = (TILE_H // 2) * (rx + ry) + TILE_H - HEIGHT_STEP * lv
            x0 = ax + fr['x'] - shp['w'] // 2
            y0 = ay + fr['y'] - shp['h'] // 2 + ybias
            ovl_items.append((rx + ry, rx, x0, y0, fr,
                              _overlay_pal(fl, pal, pal_unit, pal_tib)))

    # ---- 地形对象（树/石，SHP 精灵）：body 帧 0 + shadow 帧 `帧数//2` ----
    tree_items = []         # (sum, rx, ax, ay, shp, body, shadow)
    tree_fallback = []
    if draw_trees and terrain_objs:
        art = _vfs_ini(vfs, 'artmd.ini')
        rules = _vfs_ini(vfs, 'rulesmd.ini')
        rows = []
        for it in terrain_objs:
            if isinstance(it, dict):
                rows.append((it.get('x'), it.get('y'), it.get('type')))
            elif it is not None and len(it) >= 3:
                rows.append((it[0], it[1], it[2]))
        rows.sort(key=lambda t: (int(t[0]) + int(t[1]), int(t[0])))
        for rx, ry, tname in rows:
            if rx is None or ry is None or not tname:
                continue
            rx, ry = int(rx), int(ry)
            rsec = rules.get(str(tname).lower()) or {}
            asec = art.get(str(tname).lower()) or {}
            img = asec.get('image') or rsec.get('image') or str(tname)
            shp = _sprite_of(vfs, tdef, img, asec)
            if not shp or not shp['frames'] or not shp['frames'][0]:
                tree_fallback.append((rx, ry))
                continue
            half = len(shp['frames']) // 2
            shadow = shp['frames'][half] if 0 < half < len(shp['frames']) else None
            lv = _cell_lv(rx, ry)
            ax = (TILE_W // 2) * (rx - ry)
            ay = (TILE_H // 2) * (rx + ry) + TILE_H - HEIGHT_STEP * lv
            spawns = str(rsec.get('spawnstiberium', '')).strip().lower() in ('yes', 'true', '1')
            if spawns:
                ay -= 16                     # Terrain DrawIt 的 16px 抬升（vera20k）
            # SpawnsTiberium 树用 unit 盘，其余用 iso 盘（overlay_atlas.rs 同口径）
            tree_items.append((rx + ry, rx, ax, ay, shp, shp['frames'][0], shadow,
                               pal_unit if spawns else pal))

    def _rect_of(x0, y0, fr):
        return (x0, y0, x0 + fr['w'], y0 + fr['h'])

    rects = [(p[2], p[3], p[2] + p[4]['w'], p[3] + p[4]['h']) for p in placed]
    for _s, _rx, x0, y0, fr, fr_pal in ovl_items:
        rects.append(_rect_of(x0, y0, fr))
    for _s, _rx, ax, ay, shp, body, shadow, _tpal in tree_items:
        for fr in (shadow, body):
            if fr:
                rects.append(_rect_of(ax + fr['x'] - shp['w'] // 2,
                                      ay + fr['y'] - shp['h'] // 2, fr))
    min_x = min(r[0] for r in rects)
    min_y = min(r[1] for r in rects)
    max_x = max(r[2] for r in rects)
    max_y = max(r[3] for r in rects)
    w = max_x - min_x
    h = max_y - min_y
    scale = max(1, int(scale))
    # 先按 1× 画，再整体放大（scale>1 只给离线预览用，UI 走 Tk zoom）
    buf = bytearray(bytes(bg) * (w * h)) if bg != (0, 0, 0) else bytearray(w * h * 3)
    # 绘制序 = 引擎序（rx+ry 升序，同排 rx 升序）—— 已在 diamond_cells 里排好
    stride = w * 3
    for _s, _rx, sx, sy, cell in placed:
        dx = sx - min_x
        dy = sy - min_y
        for j, i, rgb in _cell_runs(cell, pal):
            yy = dy + j
            if yy < 0 or yy >= h:
                continue
            xx = dx + i
            if xx < 0 or xx + len(rgb) // 3 > w:
                continue
            o = yy * stride + xx * 3
            buf[o:o + len(rgb)] = rgb
    # 覆盖物：底图之后、按引擎格序（盘按类型分流：墙/围栏=unit、矿=theater、桥/岩石=iso）
    for _s, _rx, x0, y0, fr, fr_pal in ovl_items:
        _blit_runs(buf, stride, w, h, x0 - min_x, y0 - min_y, _frame_runs(fr, fr_pal))
    # 地形对象：影子先压暗，再画本体
    for _s, _rx, ax, ay, shp, body, shadow, tpal in tree_items:
        if shadow:
            _blit_shadow(buf, stride, w, h,
                         ax + shadow['x'] - shp['w'] // 2 - min_x,
                         ay + shadow['y'] - shp['h'] // 2 - min_y,
                         _frame_mask_runs(shadow))
        _blit_runs(buf, stride, w, h,
                   ax + body['x'] - shp['w'] // 2 - min_x,
                   ay + body['y'] - shp['h'] // 2 - min_y,
                   _frame_runs(body, tpal))
    if scale > 1:
        out = bytearray(w * h * scale * scale * 3)
        ow = w * scale
        for y in range(h):
            row = buf[y * stride:(y + 1) * stride]
            big = bytearray()
            for x in range(w):
                px = row[x * 3:x * 3 + 3]
                big += px * scale
            for sy2 in range(scale):
                o = (y * scale + sy2) * ow * 3
                out[o:o + ow * 3] = big
        buf = out
    meta = {'w': w, 'h': h, 'scale': scale, 'theater': mp.get('theater'),
            'ini': tdef['ini'], 'pal': tdef['iso_pal'],
            'tiles': len(placed), 'fill': n_fill, 'fill_tile': 0, 'lv0': lv0,
            'files': len(tmp_cache),
            'ovl': len(ovl_items), 'trees': len(tree_items),
            'ovl_fallback': ovl_fallback, 'tree_fallback': tree_fallback,
            'missing': [k for k, v in tmp_cache.items() if v is None][:10],
            'offset': (min_x, min_y), 'px': (w * scale, h * scale)}
    return w * scale, h * scale, buf, meta
