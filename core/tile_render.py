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
try:
    from diag import swallow as _swallow
except Exception:
    try:
        from core.diag import swallow as _swallow
    except Exception:
        def _swallow(*a, **k):
            pass

import math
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


def parse_tile_anims(text):
    """剧场 INI 的 `TileNNAnim / TileNNAttachesTo / TileNNXOffset / TileNNYOffset`
    → `{tile_id: (动画名, 附着子格号, X偏移, Y偏移)}`（2026-12-26 新增）。

    ★由来（SAVE6E87 隧道拱冠 = 用户报的「隧道显示不全」终案）：
      · 隧道口上方的**石拱冠不是 tile**，是引擎/FA2 在画完 TMP 之后叠画的一张
        动画 SHP（`TUNTOP01..04.ubn`）；`dtunn06/wtunnl06/tunnel06` 的第 10 号
        子格、`dtunn01/05/tunnel01/05` 的第 2 号子格里才会触发。
      · 规则照 FA2SP `Ext/CMapData/Body.cpp`（TileAnimations 加载）+ `Ext/CIsoView/
        Body.DrawObjects.cpp::drawTerrainAnim`：
        1. `[TileSet%04d]` 从 0 连续读（`TilesInSet` 坏值按 atoi→0，同
           `parse_theater_ini`），累计出每个 tileset 的起始 tile_id；
        2. 动画键既可能在 `[TileSetNNNN]` 段内，也可能在**以 SetName 命名的段**
           （例：`[*Tunnels A*]`、`[*Road Tunnels A*]`、`[*Water Tunnels*]`）；
        3. `TileNNAnim=<名>`（NN 两位、1 起）= 该 tileset 第 NN 个 tile 的
           **第 AttachesTo 号子格**（`sub == AttachesTo` 才画）；
        4. 绘制锚点：格菱形锚点 `(30*(rx-ry), 15*(rx+ry)+30-15*lv)` 再
           `+(XOffset - 宽/2, YOffset - 高/2)`（与 FA2 的 `x-W/2+XOff,
           y-H/2+YOff+15` 同值：FA2 的格锚点本身比这里多 (+30,+15)）；
        5. 名称为空读不到 SHP（如 `INVISO`）的条目保留但绘制时自动跳过。
    """
    secs = _ini_sections(text)

    def _atoi(s, dv=0):
        try:
            return int(str(s).strip())
        except (TypeError, ValueError):
            return dv

    out = {}
    total = 0
    idx = 0
    while True:
        sec = secs.get('tileset%04d' % idx)
        if sec is None:
            break
        sname = (sec.get('setname') or '').strip().lower()
        srcs = [sec]
        alt = secs.get(sname) if sname else None
        if alt is not None and alt is not sec:
            srcs.append(alt)
        nums = set()
        for dd in srcs:
            for k in dd:
                if len(k) > 8 and k.startswith('tile') and k.endswith('anim') \
                        and k[4:-4].isdigit():
                    nums.add(k[4:-4])
        for nn in nums:
            nm = ''
            for dd in srcs:                       # 段内键优先，其次 [SetName] 段
                nm = (dd.get('tile%sanim' % nn) or '').strip()
                if nm:
                    att = _atoi(dd.get('tile%sattachesto' % nn), 0)
                    xo = _atoi(dd.get('tile%sxoffset' % nn), 0)
                    yo = _atoi(dd.get('tile%syoffset' % nn), 0)
                    out[total + int(nn) - 1] = (nm, att, xo, yo)
                    break
        total += max(0, _atoi(sec.get('tilesinset'), 0))
        idx += 1
    return out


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
    """地图/模型渲染用 VFS：散文件优先，再查 MIX 索引。

    ★2026-12-30（玩家：「存档没有读取到游戏目录下的散装模型和地形文件」）：
      玩家的存档常在 `D:\\YURI\\SAVE0029.SAV`（散装 `CGMIAM07.shp`、`SAKURA.URB`
      这类剧场扩展名 SHP、散装 `artmd.ini` 都在存档旁边），而界面记住的「游戏目录」
      却是另一个目录（如 `E:\\YURI`），甚至那边也有同名旧存档/同名散装 ini。
      ⇒ `extra_dirs` 传**存档所在目录**等附加搜索目录：
        · 散装文件查找顺序 = `extra_dirs`（存档目录）→ `self.dir`（游戏目录框）→ MIX；
          存档目录排最前，保证它自己的 `artmd.ini` 和散装 SHP 成对生效，不被另一
          游戏目录的同名散装 ini 截胡。
        · `extra_dirs` 里的顶层 MIX 也参与索引（同档包优先级时排在游戏目录 MIX 前）。
    """

    # 纯语音/音乐/电影包对地图贴图无用，跳过省索引时间
    _SKIP_MIX_PREFIX = ('language', 'langmd', 'movmd', 'movies', 'thememd',
                        'themec', 'taunts')

    @staticmethod
    def _norm_dir(d):
        try:
            return os.path.normcase(os.path.normpath(os.path.abspath(str(d))))
        except Exception:
            return None

    def __init__(self, game_dir, extra_dirs=None):
        self.dir = game_dir or ''
        ex = []
        for d in (extra_dirs or ()):
            nd = self._norm_dir(d)
            if nd and os.path.isdir(nd) and nd not in ex:
                ex.append(nd)
        self.extra_dirs = ex
        sd = list(ex)
        nd0 = self._norm_dir(self.dir) if self.dir else None
        if nd0 and os.path.isdir(nd0) and nd0 not in sd:
            sd.append(nd0)
        self._search_dirs = sd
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
        pairs = []                # (rank_tuple, dir_idx, path, 文件名)
        # 优先级（高→低）：expandmd99 … expandmd01 → 其它 expand*/patch*（含 expand01.mix）
        #   → ra2md.mix → ra2.mix → ecache*/multimd*/ares.mix 等；跳过纯音视频包。
        # ★2026-12-30 修：原来只开 expandmd*/ra2md/ra2 三类，YR 的 `expand01.mix`、
        #   `ecache01.mix` 整个被漏掉 ⇒ 里面的散装/扩展模型与地形贴图全读不到。
        def rank(fn):
            low = fn.lower()
            stem = low[:-4]
            if low.startswith('expandmd'):
                digs = ''.join(c for c in low[8:-4] if c.isdigit())
                return (0, -int(digs or 0))
            if low.startswith('expand') or low.startswith('patch'):
                digs = ''.join(c for c in stem if c.isdigit())
                return (1, -int(digs or 0))
            if low == 'ra2md.mix':
                return (2, 0)
            if low == 'ra2.mix':
                return (3, 0)
            return (4, 0)
        for _di, _d in enumerate(self._search_dirs):
            try:
                fns = os.listdir(_d)
            except Exception:
                fns = []
            for fn in fns:
                low = fn.lower()
                if not low.endswith('.mix'):
                    continue
                if any(low.startswith(p) for p in self._SKIP_MIX_PREFIX):
                    continue
                # 先按包优先级排，再按目录顺序（extra_dirs 在前）⇒ 保证扩展包永远压基础包
                pairs.append((rank(fn), _di, os.path.join(_d, fn), fn))
        pairs.sort(key=lambda t: (t[0], t[1], t[3].lower()))
        tops = []
        for _rk, _di, fp, fn in pairs:
            try:
                m = _mix.parse_mix(fp)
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
        for _d in self._search_dirs:
            p = os.path.join(_d, name)
            if os.path.isfile(p):
                try:
                    res = open(p, 'rb').read()
                except Exception:
                    res = None
                if res is not None:
                    break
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


def infer_theater(game_dir, tile_ids, vfs=None, extra_dirs=None):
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

    # ★2026-12-26（SAVE4823 上 4 座 NAMISL 落 fallback 方块）：G 版占位文件可能是
    #   **空壳**（`NGMISL.SHP` 152B、6 帧全 None，同 `NATBNK.SHP`）—— 取到全空帧
    #   不算命中，继续下一个候选（`NAMISL.SHP` 自己才有图 8328B）。全部候选都是
    #   空壳时回退首个存在的（坦克碉堡 NATBNK 主体本来就只有空壳，交给 `_put`
    #   用 SpecialAnim 层当静态外观）。
    first_any = [None]

    def _try(name):
        s = _vfs_shp(vfs, name)
        if not s:
            return None
        if first_any[0] is None:
            first_any[0] = s
        fr = s.get('frames') or ()
        return s if any(f is not None for f in fr) else None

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
    return first_any[0]


def _building_body_candidates(img, tdef):
    """建筑主体 SHP 候选名（gamemd `BuildingTypeClass::LoadVisualAssets`
    @0x0045F230 → `FUN_005F96B0` / `FUN_005F9710`；vera20k `art_data.rs::
    building_shp_names` 同口径）：

      ① 名字前两字符 ∈ `[GNCY][AT]` ⇒ 第 2 字母换成当前剧场字母
         （T 温带 / A 雪地 / U 城市 / D 沙漠 / N 新城市 / L 月球）；否则原名
      ② 再把第 2 字母无条件换成 `G`（通用版）
      两个候选扩展名都是 `.SHP`（不带剧场 ext；Theater=yes 的另走 _sprite_of）。

    ★`NewTheater=` **不 gate** 建筑主体：船厂 `GAYARD/NAYARD/YAYARD` 的 art 段
      没写 NewTheater，但原名第 2 字母 `A` 本就是雪地版 ⇒ 新城市要换 `N` 找不到
      就退 `G`（`YGYARD.SHP` 通用版）；之前直接取 `YAYARD.SHP` 显示雪地外观。
    """
    up = str(img or '').strip().upper()
    if not up:
        return []
    if len(up) < 2:
        return [up + '.shp']
    letter = tdef.get('nt_letter')
    first = up
    if letter and up[0] in 'GNCY' and up[1] in 'AT':
        first = up[0] + letter + up[2:]
    generic = up[0] + 'G' + up[2:]
    out = []
    for n in (first, generic):
        c = n + '.shp'
        if c.lower() not in [x.lower() for x in out]:
            out.append(c)
    return out


def _building_body_sprite(vfs, tdef, image, art_sec):
    """建筑主体 SHP：先按 gamemd `building_shp_names` 规则取，兜底走 `_sprite_of`。

    `Theater=yes`（art 段显式声明）的建筑维持旧路径（`{img}.{ext}`）——Yuri 的
    BuildingTypes 目前没有这种段（288 个 Theater=yes 都是树/overlay 类 art 段）。
    """
    img = (image or '').strip()
    if not img:
        return None
    if str((art_sec or {}).get('theater', '')).strip().lower() in ('yes', 'true', '1'):
        return _sprite_of(vfs, tdef, img, art_sec)
    first_any = [None]

    def _try(name):
        s = _vfs_shp(vfs, name)
        if not s:
            return None
        if first_any[0] is None:
            first_any[0] = s
        fr = s.get('frames') or ()
        return s if any(f is not None for f in fr) else None

    for cand in _building_body_candidates(img, tdef):
        s = _try(cand)
        if s:
            return s
    # 引擎规则两候选都没命中（缺文件 / 全是空壳，如 NAMISL: NNMISL/NGMISL 占位空壳）
    # ⇒ 退回旧的宽松查找（剧场 ext / 原名 / 空壳兜底，交给 _sprite_of 原逻辑）。
    s = _sprite_of(vfs, tdef, img, art_sec)
    if s:
        return s
    return first_any[0]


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


# --------------------------------------------------------------------------- #
# ⑧ 所属方换色 + 单位 / 建筑 SHP 精灵（2026-12-26 新增）
# --------------------------------------------------------------------------- #
# 【所属方换色】unittem/unitubn 等「单位盘」把索引 16..31 留给阵营色：
#   引擎启动时按 `[Colors]` 的 HSV 算 16 级明暗梯度替换整段（最亮 16 → 最暗 31）。
#   · `[<House>] Color=<颜色名>`（如 Americans→Gold、Russians→DarkRed）
#   · `[<颜色名>] = H,S,V`（3 个 0..255 整数）
#   梯度算法逐字照 vera20k `rules/house_colors.rs`（gamemd 的 f32 采样系数 +
#   6 扇区整数 HSV→RGB），系数是 `f32` 位模式，不能换算成十进制近似值
#   （差 1 LSB 整条色带就变）。
_SATURATION_FACTOR_BITS = (
    0x3F4422AA, 0x3F4B7F08, 0x3F5289B4, 0x3F591E6A,
    0x3F5F397A, 0x3F64C0EE, 0x3F69E0D7, 0x3F6E7DB7,
    0x3F7284E4, 0x3F76167A, 0x3F791E30, 0x3F7B9107,
    0x3F7D8284, 0x3F7EE5F9, 0x3F7FB848, 0x3F800000,
)
_VALUE_FACTOR_BITS = (
    0x3F7B14BE, 0x3F68AA48, 0x3F5F397A, 0x3F54330F,
    0x3F47DE65, 0x3F3A37B6, 0x3F2B561A, 0x3F1B52BB,
    0x3F0A1E5D, 0x3EF050C4, 0x3ECACE62, 0x3EA3F505,
    0x3E780CBD, 0x3E25C58B, 0x3DA6522F, 0x250D3000,
)

# 步兵朝向槽位表（gamemd 的 32 dword 表，N/NW/W/SW/S/SE/E/NE 逆时针，vera20k
# `sim/animation.rs::INFANTRY_FACING_SLOT_TABLE`）：facing 字节 → step32 → 槽位。
# 尾部两个 7 是原版「北弧提前收口」（facing 236..255 + 0..11 归槽 7），别"修正"。
_INFANTRY_FACING_SLOT_TABLE = (
    7, 7, 6, 6, 6, 6, 5, 5, 5, 5, 4, 4, 4, 4, 3, 3,
    3, 3, 2, 2, 2, 2, 1, 1, 1, 1, 0, 0, 0, 0, 7, 7,
)


def _f32_of_bits(bits):
    """f32 位模式 → Python float（经 struct，保证与 gamemd 的 f32 值一模一样）。"""
    return struct.unpack('<f', struct.pack('<I', bits))[0]


def _hsv_to_rgb_gamemd(h, s, v):
    """gamemd 的 6 扇区整数 HSV→RGB（vera20k `rules/color_scheme.rs::hsv_to_rgb`）。"""
    h = int(h) & 0xFF
    s = int(s) & 0xFF
    v = int(v) & 0xFF
    f = (h * 6) % 255
    region = (h * 6) // 255
    p = ((255 - s) * v) // 255
    q = ((255 - (f * s) // 255) * v) // 255
    t = ((255 - ((255 - f) * s) // 255) * v) // 255
    if region == 0:
        return (v, t, p)
    if region == 1:
        return (q, v, p)
    if region == 2:
        return (p, v, t)
    if region == 3:
        return (p, q, v)
    if region == 4:
        return (t, p, v)
    if region == 5:
        return (v, p, q)
    return (v, t, p)


def _ramp_from_hsv(h, s, v):
    """HSV → 16 级阵营色 ramp（gamemd 原版系数，供 house_color_ramp / ramp_for_rgb 共用）。"""
    out = []
    for i in range(16):
        ms = int(_f32_of_bits(_SATURATION_FACTOR_BITS[i]) * s)   # trunc toward 0
        mv = int(_f32_of_bits(_VALUE_FACTOR_BITS[i]) * v)
        out.append(_hsv_to_rgb_gamemd(h, min(255, ms), min(255, mv)))
    return out


def house_color_ramp(rules, house):
    """所属方名（'Americans' / 'Neutral' …）→ 16 级阵营色 `[(r,g,b)]*16`（无则 None）。

    `rules` 是 `_vfs_ini(vfs, 'rulesmd.ini')` 的结果。索引 16+i 用 ramp[i]：
    i=0 最亮（原版 idx16=(252,0,0) 位），i=15 最暗（idx31=(32,0,0) 位）。
    注意：这里查的是 rulesmd `[<House>] Color=` **静态默认色**（如 YuriCountry→DarkRed），
    与存档本局实际分配的颜色可能不同；有存档 RGB 时优先用 `ramp_for_rgb`。
    """
    hs = str(house or '').strip().lower()
    if not hs:
        return None
    sec = (rules or {}).get(hs)
    if not sec:
        return None
    cname = str(sec.get('color') or '').strip().lower()
    if not cname:
        return None
    raw = ((rules or {}).get('colors') or {}).get(cname)
    if not raw:
        return None
    try:
        hsv = [int(x.strip()) for x in str(raw).split(',')[:3]]
    except (TypeError, ValueError):
        return None
    if len(hsv) != 3:
        return None
    return _ramp_from_hsv(*hsv)


def _hsv_ref_rgbs(h, s, v):
    """同一 HSV 的两种参考 RGB（标准 float 转换 + gamemd 6 扇区整数转换）。"""
    import colorsys
    r, g, b = colorsys.hsv_to_rgb(h / 255.0, s / 255.0, v / 255.0)
    rgb_std = (int(round(r * 255)), int(round(g * 255)), int(round(b * 255)))
    return (rgb_std, _hsv_to_rgb_gamemd(h, s, v))


def match_color_name(rules, rgb):
    """把存档读到的所属方 RGB 匹配回 `rulesmd [Colors]` 的标准颜色名（小写）。

    实测（2026-12-31 SAVE057D）：用主色 RGB 对两种参考 RGB 取最小距离，尤里 (152,72,184)
    精确命中 `purple`（不会误落 purple2/purple3），苏俄命中 `darkred`，中立命中 `grey`。
    匹配不到返回 None。
    """
    if not rgb or len(rgb) < 3:
        return None
    r0, g0, b0 = int(rgb[0]), int(rgb[1]), int(rgb[2])
    if r0 == 0 and g0 == 0 and b0 == 0:
        return None
    best_name, best_d = None, None
    for name, raw in ((rules or {}).get('colors') or {}).items():
        try:
            h, s, v = [int(x.strip()) for x in str(raw).split(',')[:3]]
        except (TypeError, ValueError):
            continue
        if len((h, s, v)) != 3:
            continue
        for rr, gg, bb in _hsv_ref_rgbs(h, s, v):
            d = (r0 - rr) ** 2 + (g0 - gg) ** 2 + (b0 - bb) ** 2
            if best_d is None or d < best_d:
                best_d, best_name = d, str(name).strip().lower()
    return best_name


def ramp_for_rgb(rules, rgb):
    """存档里的所属方实际 RGB → 16 级阵营色 ramp（优先复用 `[Colors]` 标准色的原版梯度）。

    命中 `[Colors]` 颜色名时直接用该颜色的 HSV 走 gamemd 16 级公式，保证色盘明暗曲线
    与游戏一致；`[Colors]` 为空时退回用 RGB 自身转 HSV 生成。
    """
    import colorsys
    cname = match_color_name(rules, rgb)
    if cname:
        raw = ((rules or {}).get('colors') or {}).get(cname)
        try:
            h, s, v = [int(x.strip()) for x in str(raw).split(',')[:3]]
            return _ramp_from_hsv(h, s, v)
        except (TypeError, ValueError):
            _swallow()
    try:
        r, g, b = int(rgb[0]) / 255.0, int(rgb[1]) / 255.0, int(rgb[2]) / 255.0
    except (TypeError, ValueError, IndexError):
        return None
    hh, ss, vv = colorsys.rgb_to_hsv(r, g, b)
    return _ramp_from_hsv(int(round(hh * 255)), int(round(ss * 255)), int(round(vv * 255)))


def remap_pal(pal, ramp):
    """单位盘 + 阵营 ramp → 换了 16..31 号的新盘（其余索引原样）。"""
    out = list(pal)
    out[16:32] = list(ramp)
    return out


def _infantry_facing_slot(facing):
    """facing（16 位 0..65535 一整圈）→ 步兵 SHP 方向槽（0..7）。

    gamemd：`step32 = (((f16 >> 10) + 1) >> 1) & 0x1F`
    → `INFANTRY_FACING_SLOT_TABLE[step32]`（vera20k `step32_from_facing16`）。
    """
    f16 = int(facing) & 0xFFFF
    step32 = (((f16 >> 10) + 1) >> 1) & 0x1F
    return _INFANTRY_FACING_SLOT_TABLE[step32]


def _vehicle_facing_slot(facing):
    """facing（16 位）→ 载具 SHP 方向块槽（0..7）：`(dir + 1) & 7`。

    dir = `(f16 + 0x1000) >> 13 & 7`（四舍五入到 8 方位，北=0 顺时针；= `(f8+16)//32`）；
    外层 +1 是原版「第 0 块 = NW」的偏移（vera20k `vehicle_facing_slot`）。
    """
    f16 = int(facing) & 0xFFFF
    d = ((f16 + 0x1000) >> 13) & 7
    return (d + 1) & 7


def _unit_layout(art_sec):
    """载具 SHP 的帧布局参数：`(facings, walk_frames, stand_frames, start_walk, start_stand)`。

    默认值照 vera20k `rules/shp_vehicle_sequence.rs`（UnitType 构造器 + ART 读取）：
      Facings=8、WalkFrames=12、StandingFrames=0（默认 → 待机回退用 walk 块首帧）、
      StartWalkFrame=0、StartStandFrame=WalkFrames×Facings（仅 StandingFrames>0 才有意义）。
    """
    sec = art_sec or {}

    def _int(k, dv):
        try:
            return int(float(str(sec.get(k, '')).strip()))
        except (TypeError, ValueError):
            return dv

    fac = _int('facings', 8)
    if fac <= 0:
        fac = 1
    walk = _int('walkframes', 12)
    if walk < 0:
        walk = 0
    stand = _int('standingframes', 0)
    if stand < 0:
        stand = 0
    sw = _int('startwalkframe', 0)
    ss = _int('startstandframe', walk * fac)
    return fac, walk, stand, sw, ss


def _entity_frames(kind, layout, shp, facing=0):
    """（kind='infantry'/'vehicle'/'building'）→ `(f, body_fr, shadow_fr)` 或 None。

    影子帧 = 本体帧 + 总帧数//2（SHP 两倍帧结构；空槽是 None 自然跳过）。
    步兵：默认 Ready `0,1,1`（frame = slot）。载具：StandingFrames>0 →
    `StartStand + slot*StandingFrames`，否则 `StartWalk + slot*WalkFrames`。
    建筑：静态第 0 帧。越界/空帧退回第 0 帧；连第 0 帧也没有 ⇒ None。
    """
    frames = shp.get('frames') or []
    n = len(frames)
    if not n:
        return None
    if kind == 'building':
        f = 0
    elif kind == 'infantry':
        f = _infantry_facing_slot(facing)
    else:
        fac, walk, stand, sw, ss = layout
        slot = _vehicle_facing_slot(facing) if fac == 8 else 0
        if stand > 0:
            f = ss + slot * stand
        else:
            f = sw + slot * walk
    if not (0 <= f < n) or frames[f] is None:
        f = 0 if frames[0] is not None else None
    if f is None:
        return None
    body = frames[f]
    sh = None
    if n >= 2:
        hi = f + n // 2
        if 0 <= hi < n:
            sh = frames[hi]
    return f, body, sh


# --------------------------------------------------------------------------- #
# ⑨ VXL 体素（载具 / 建筑体素炮塔，2026-12-26）—— 实现在 core/vxl_render.py
# --------------------------------------------------------------------------- #
def _vxl_vpl(vfs):
    """`voxels.vpl` 光照页表（按 vfs 缓存；读不到 → None 走无光照回退）。"""
    c = getattr(vfs, '_vxl_vpl', None)
    if c is None:
        import vxl_render as _vr
        raw = vfs.read('voxels.vpl')
        c = (_vr.parse_vpl(raw) if raw else None) or False
        vfs._vxl_vpl = c
    return c or None


def _vxl_cached(vfs, name, kind):
    """`{name}.vxl` / `{name}.hva` 解析结果（按 vfs 缓存；读不到/坏 → None）。"""
    import vxl_render as _vr
    c = getattr(vfs, '_vxl_files', None)
    if c is None:
        c = {}
        vfs._vxl_files = c
    key = (kind, name.lower())
    if key not in c:
        raw = vfs.read('%s.%s' % (name, kind))
        if not raw:
            c[key] = None
        else:
            c[key] = _vr.parse_vxl(raw) if kind == 'vxl' else _vr.parse_hva(raw)
    return c[key]


def _round_half_away(x):
    """四舍五入（away from zero，Rust `f32::round` 口径）。"""
    return int(math.floor(x + 0.5)) if x >= 0 else -int(math.floor(-x + 0.5))


def _vxl_merge_layers(layers):
    """多层体素精灵（body / turret / barrel，`(sprite, dx, dy)`）合成一张。

    ★2026-12-26：按各层 `depth`（wz，大 = 近）合成（vera20k `merge_voxels`
      口径）；没有 depth 的（自检假 sprite）按后层覆盖前层。
    """
    if not layers:
        return None
    minx = min(sp['offset_x'] + dx for sp, dx, _dy in layers)
    miny = min(sp['offset_y'] + dy for sp, _dx, dy in layers)
    maxx = max(sp['offset_x'] + dx + sp['w'] for sp, dx, _dy in layers)
    maxy = max(sp['offset_y'] + dy + sp['h'] for sp, _dx, dy in layers)
    x0 = _round_half_away(minx)
    y0 = _round_half_away(miny)
    w = int(math.ceil(maxx)) - x0
    h = int(math.ceil(maxy)) - y0
    if w <= 0 or h <= 0:
        return None
    out = bytearray(w * h)
    odepth = [float('-inf')] * (w * h)
    for sp, dx, dy in layers:
        px0 = _round_half_away(sp['offset_x'] + dx) - x0
        py0 = _round_half_away(sp['offset_y'] + dy) - y0
        sw, sh = sp['w'], sp['h']
        src = sp['indices']
        dpt = sp.get('depth')
        for j in range(sh):
            yy = py0 + j
            if yy < 0 or yy >= h:
                continue
            row = j * sw
            dst = yy * w
            for i in range(sw):
                v = src[row + i]
                if not v:
                    continue
                xx = px0 + i
                if xx < 0 or xx >= w:
                    continue
                bi = dst + xx
                if dpt is not None:
                    dv = dpt[row + i]
                    if dv <= odepth[bi]:
                        continue
                    odepth[bi] = dv
                out[bi] = v
    return {'indices': out, 'w': w, 'h': h, 'offset_x': float(x0), 'offset_y': float(y0),
            'depth': odepth}


def _vxl_vehicle_sprite(vfs, img, step, turret=False, turret_offset=0):
    """载具体素 → 合成 sprite（缓存 `vfs._vxl_sprite_cache`）或 None。

    参考 vera20k `render/vxl_raster.rs`（legacy 投影）+ 地编 `map_sprites.rs
    ::voxel_frames`：`{img}.vxl/.hva` = 车体；`Turret=yes` 时再叠
    `{img}tur.vxl`（炮塔）与 `{img}barl.vxl`（炮管），偏移 = `TurretOffset`
    （lepton）经 `camera*body_facing(step)` 投影（`turret_pivot_screen_offset`）。
    """
    import vxl_render as _vr
    cache = getattr(vfs, '_vxl_sprite_cache', None)
    if cache is None:
        cache = {}
        vfs._vxl_sprite_cache = cache
    key = ('veh', img.lower(), int(step), bool(turret), int(turret_offset))
    if key in cache:
        return cache[key]
    res = None
    vx = _vxl_cached(vfs, img, 'vxl')
    if vx:
        vpl = _vxl_vpl(vfs)
        hv = _vxl_cached(vfs, img, 'hva')
        sp0 = _vr.render_vxl(vx, hv, vpl, step=step)
        if sp0 and sp0['w'] > 1 and sp0['h'] > 1:
            layers = [(sp0, 0.0, 0.0)]
            if turret:
                for suf in ('tur', 'barl'):
                    pvx = _vxl_cached(vfs, img + suf, 'vxl')
                    if not pvx:
                        continue
                    phv = _vxl_cached(vfs, img + suf, 'hva')
                    psp = _vr.render_vxl(pvx, phv, vpl, step=step)
                    if psp and psp['w'] > 1 and psp['h'] > 1:
                        dx, dy = _vr.turret_pivot_screen_offset(turret_offset, step)
                        layers.append((psp, dx, dy))
            res = _vxl_merge_layers(layers)
    cache[key] = res
    return res


def _vxl_turret_sprite(vfs, name, step=0):
    """建筑体素炮塔（`TurretAnimIsVoxel=yes` 的 `TurretAnim`，如 GTGCANTUR）→ sprite。"""
    import vxl_render as _vr
    cache = getattr(vfs, '_vxl_sprite_cache', None)
    if cache is None:
        cache = {}
        vfs._vxl_sprite_cache = cache
    key = ('tur', name.lower(), int(step))
    if key in cache:
        return cache[key]
    res = None
    vx = _vxl_cached(vfs, name, 'vxl')
    if vx:
        hv = _vxl_cached(vfs, name, 'hva')
        sp = _vr.render_vxl(vx, hv, _vxl_vpl(vfs), step=step)
        if sp and sp['w'] > 1 and sp['h'] > 1:
            res = sp
    cache[key] = res
    return res


def _vxl_entity_of(sp):
    """sprite → `(伪 shp{w,h}, 伪 frame{x,y,w,h,pixels})`，复用 SHP 的单位绘制管线。

    现有绘制/包围盒代码按 `左上 = 锚点 + frame.x − shp.w//2` 定位；令
    `frame.x = round(offset_x) + w//2` 即可让左上落到 `锚点 + offset_x`。
    """
    w, h = int(sp['w']), int(sp['h'])
    fr = {'w': w, 'h': h, 'pixels': sp['indices'],
          'x': _round_half_away(sp['offset_x']) + w // 2,
          'y': _round_half_away(sp['offset_y']) + h // 2}
    return {'w': w, 'h': h}, fr


def _turret_offset_of(rsec, asec, isec=None):
    """`TurretOffset=`（lepton，取 X 分量；原版 rules/art 未设 ⇒ 0）。

    单位炮塔 pivot 用它算屏幕位移（`vxl_render.turret_pivot_screen_offset`）。
    """
    for sec in (asec, rsec, isec):
        v = (sec or {}).get('turrettoffset')
        if v:
            try:
                return int(float(str(v).split(',')[0].strip() or 0))
            except (TypeError, ValueError):
                return 0
    return 0


def _terrain_registry(vfs):
    """rulesmd 的地形对象段 → `{名字小写: {'spawns_tiberium','is_animated'}}`。

    地形对象没有 `[TerrainTypes]` 的索引表可依赖，直接用类型名查同名段
    （`[TIBTRE01]` 等；`SpawnsTiberium=` / `IsAnimated=` 都在段里）。
    """
    rules = _vfs_ini(vfs, 'rulesmd.ini')
    return rules


def collect_entity_items(vfs, tdef, mp, units=None, buildings=None, pal_unit=None,
                         terrain=None, lv0=0, use_level=True, decl_size=(0, 0), tick=None,
                         house_colors=None):
    """收集单位/建筑的绘制图层 → (ent_items, unit_fallback, bld_fallback, counters)。

    从 render_true_map 原样提取（2026-12-30）：全量渲染与「放置后增量贴单件」共用
    同一份锚点、朝向、附属层（BibShape/ActiveAnim/TurretAnim）与所属方调色板逻辑。
    """
    import time as _time
    terrain = terrain if terrain is not None else (mp.get('terrain') or {})
    W, H = decl_size or (0, 0)
    if tick is None:
        _yc = [0]

        def _tick():
            _yc[0] += 1
            if _yc[0] >= 32:
                _yc[0] = 0
                _time.sleep(0)
    else:
        _tick = tick

    def _cell_lv(rx, ry):
        rec = terrain.get((rx, ry))
        if rec is not None:
            return int(rec[2] or 0) if use_level else 0
        return lv0 if (W and H) else 0

    ent_items = []
    unit_fallback = []
    bld_fallback = []
    n_units = n_blds = n_baux = n_btur_vxl = 0
    art_e = _vfs_ini(vfs, 'artmd.ini')
    rules_e = _vfs_ini(vfs, 'rulesmd.ini')
    pal_house_cache = {}

    hc_map = {str(k or '').strip().lower(): v for k, v in (house_colors or {}).items()}

    def _pal_of(house):
        key = str(house or '').strip().lower()
        if key in pal_house_cache:
            return pal_house_cache[key]
        # ★2026-12-31：优先用存档里该 House 的实际颜色（尤里本局 Purple 而非 rulesmd 默认 DarkRed）
        ramp = None
        if key and hc_map.get(key):
            ramp = ramp_for_rgb(rules_e, hc_map[key])
        if not ramp:
            ramp = house_color_ramp(rules_e, key)
        p = remap_pal(pal_unit, ramp) if ramp else pal_unit
        pal_house_cache[key] = p
        return p

    def _yn(v):
        return str(v or '').strip().lower() in ('yes', 'true', '1')

    plan_cache = {}

    # 建筑附加 SHP 部件（2026-12-26 修「巨炮/防空炮只显示底座 + 好多建筑显示不全」）：
    #   · `BibShape=`（art）：地基垫，画在主体之前（同画布，同锚点）
    #   · `ActiveAnim` / `Two` / `Three` / `Four`（art）：常态运作层动画（如
    #     GATECH_A 雷达、NARADR_A 旋转天线、GAREFNL1..4 灯、YAPOWR_A/B 电球）
    #   · `IdleAnim`（art）：空闲层（未开工/空闲时的那一层，如 YAPOWR_C）
    #   · `TurretAnim`（rules 段）：炮塔。`TurretAnimIsVoxel=yes` 是体素模型
    #     （GTGCANTUR/FLAKTUR.vxl，不在 SHP 管线里 ⇒ 记 btur_vxl 跳过），
    #     否则按 SHP 第 0 帧叠上（SHP 炮塔的多向帧从 0 起）
    #   · 这批动画 SHP 与原版建筑主体**同一画布尺寸**（逐类型核过：GATECH
    #     346×300、GAREFN 210×196、GAWEAP 266×224、YAPOWR 174×142…）⇒
    #     直接同锚点叠画；`ActiveAnimZAdjust/YSort` 只影响 z 深度、不改 2D 位置
    #     （全部 186 处非零偏移里 X/Y 没有一个非零）
    #   · 找不到 SHP / 变体名不存在（如 ActiveAnimDamaged）静默跳过
    _BANIM_KEYS = ('activeanim', 'activeanimtwo', 'activeanimthree', 'activeanimfour',
                   'idleanim', 'turretanim')
    # ★2026-12-26（玩家：坦克碉堡未显示）：`NATBNK.SHP` 6 帧全是空帧（138×126 无
    #   任何像素）—— 碉堡的墙/带黄黑条纹的平台全写在 SpecialAnim 系列
    #   （`SpecialAnim=NATBNK_A` 下沿 + `SpecialAnimTwo=NATBNK_B` 平台；A2/B2 无文件）。
    #   ⇒ 主体全空帧的 building 用 SpecialAnim 层当静态外观（正常建筑不画，
    #   免得把光棱塔充能态之类的 SpecialAnim 当成常态层）。
    _BSPECIAL_KEYS = ('specialanim', 'specialanimtwo', 'specialanimthree',
                      'specialanimfour')

    def _building_parts(asec, rsec):
        """建筑附加部件 → `{'bib','anims','specials','turret_vxl','barrel_vxl',...}`。"""
        def _name(k):
            return str(asec.get(k) or rsec.get(k) or '').strip()

        # ★Ares 文档（Alternate Theater Art For BuildingTypes）：「BuildingTypes
        #   whose artmd.ini entry has NewTheater=yes ⇒ 其 SHP 文件名第 2 字母按
        #   剧场替换」—— 名下的动画 SHP 一并适用（回收站 YAGRND 带冰＝雪地版：
        #   ActiveAnim 的 `YAGRND_D` 段 `Image=YAGRND_B`，而 `[YAGRND_B]` 段自身
        #   没写 NewTheater ⇒ 之前没换字母，直接取了 `YAGRND_B.SHP`（雪地原版，
        #   带冰柱）；按建筑段 NewTheater 强制替换 → YNGRND_B(无) → YGGRND_B（通用）✓）。
        nt = _yn(asec.get('newtheater')) or _yn(rsec.get('newtheater'))

        def _load(nm):
            if not nm:
                return None
            asec_a = art_e.get(nm.lower()) or {}
            sect = asec_a
            if nt and not _yn(asec_a.get('newtheater')):
                sect = dict(asec_a)
                sect['newtheater'] = 'yes'
            s = _sprite_of(vfs, tdef, asec_a.get('image') or nm, sect)
            return s if (s and s.get('frames')) else None

        out = {'bib': _load(_name('bibshape')), 'anims': [], 'specials': [],
               'turret_vxl': '', 'barrel_vxl': '', 'turret_dx': 0, 'turret_dy': 0}
        for k in _BANIM_KEYS:
            nm = _name(k)
            if not nm:
                continue
            if k == 'turretanim' and _yn(asec.get('turretanimisvoxel')
                                         or rsec.get('turretanimisvoxel')):
                # 体素炮塔：名 → VXL 管线；位置锚 = 同主体锚点 + rules/art 的
                # `TurretAnimX/Y`（像素；GTGCAN = 3,28，地编 building.rs 同口径）
                out['turret_vxl'] = nm
                for dsrc in (rsec, asec):
                    try:
                        if dsrc.get('turretanimx') is not None and not out['turret_dx']:
                            out['turret_dx'] = int(float(dsrc.get('turretanimx')))
                        if dsrc.get('turretanimy') is not None and not out['turret_dy']:
                            out['turret_dy'] = int(float(dsrc.get('turretanimy')))
                    except (TypeError, ValueError):
                        _swallow()
                # ★体素炮管（GTGCANBARL，巨炮「无炮管」缺的这层）：vera20k
                #   `building_voxel_pair_names`：TurretAnim 名第 4 位之后含 `TUR`
                #   ⇒ 炮管名 = 该 `TUR` 前的串 + `BARL`（GTGCANTUR → GTGCANBARL）；
                #   名字无 TUR 时用 `BarrelAnimIsVoxel` 的 `VoxelBarrelFile`/Image。
                tn = nm.upper()
                i_tur = tn.find('TUR', 4)
                barl = (tn[:i_tur] + 'BARL') if i_tur >= 0 else ''
                if not barl and _yn(rsec.get('barrelanimisvoxel')
                                    or asec.get('barrelanimisvoxel')):
                    barl = str(rsec.get('voxelbarrelfile') or asec.get('voxelbarrelfile')
                               or asec.get('image') or rsec.get('image') or '').strip().upper()
                if barl and vfs.read(barl.lower() + '.vxl') is not None:
                    out['barrel_vxl'] = barl
                continue
            s = _load(nm)
            if s:
                out['anims'].append((k, s))
        seen_special = set()
        for k in _BSPECIAL_KEYS:
            s = _load(_name(k))
            if s and id(s) not in seen_special:
                # natbnk_a2/b2 的 art 段 image 都指回 NATBNK_A/B（同一张 SHP）
                # ⇒ 按 sprite 对象去重，免得同一层叠两遍虚增 baux
                seen_special.add(id(s))
                out['specials'].append((k, s))
        return out

    def _plan(tname, cls):
        """→ `(shp, kind, layout)` 或 None（无 SHP / 体素单位）。按 (类型, 类) 缓存。"""
        k = (str(tname or '').upper(), cls)
        if k in plan_cache:
            return plan_cache[k]
        tl = str(tname or '').strip().lower()
        rsec = rules_e.get(tl) or {}
        # ★★2027-01-03（玩家「276,119 附近三个要塞模型识别错误」定案）：
        #   `Image=` 是 **rules 侧**键（决定用哪个 art 段与模型文件，缺省 = 类型 ID）；
        #   **art 段内的 `Image=` 是常见复制残留，游戏引擎不读**（知识库 c06 §常见误放清单定案）。
        #   实例：`[BFRT]` 的 art 段残留 `Image=SREF`，旧逻辑优先读它 ⇒ BFRT 被画成光棱坦克
        #   `sref.vxl`，而游戏内真实外观是 `bfrt.vxl`；同理 `CAML`（残留 JOSH）与
        #   `CLNT`（残留 ARND，其 rules `Image=CIVC` 才是正解）。rules 侧 Image 仍正常支持
        #   ATESLA→GAPRIS、TESLA→NATSLA、APOC→MTNK 等合法复用。
        img = (rsec.get('image') or str(tname or '')).strip()
        asec = art_e.get(img.lower()) or art_e.get(tl) or {}
        res = None
        if img:
            # ★art 配置一律取**图像名对应段**（`art_e[img]`）：类型名≠rules.Image 的
            #   建筑（ATESLA→GAPRIS、TESLA→NATSLA）的 ActiveAnim / TurretAnim /
            #   BibShape / NewTheater 都写在 image 段（`[GAPRIS]`）—— 只看类型名段
            #   会全丢（光棱塔「无头」＝ ActiveAnim GAPRIS_B 没加载）。
            #   载具 `Voxel=yes` 同理（APOC→MTNK）。
            isec = asec
            if cls == 'vehicle' and (_yn(asec.get('voxel')) or _yn(isec.get('voxel'))):
                off = _turret_offset_of(rsec, asec, isec)
                res = (None, 'vxl', {'img': img, 'turret': _yn(rsec.get('turret')),
                                     'turret_offset': off})
            else:
                # ★建筑主体走 gamemd building_shp_names（NewTheater 不 gate）；
                #   单位/步兵维持 _sprite_of（NewTheater 才换字母）。
                if cls == 'building':
                    shp = _building_body_sprite(vfs, tdef, img, isec)
                else:
                    shp = _sprite_of(vfs, tdef, img, isec)
                if shp and shp.get('frames'):
                    if cls == 'infantry':
                        res = (shp, 'infantry', None)
                    elif cls == 'vehicle':
                        res = (shp, 'vehicle', _unit_layout(isec))
                    else:
                        res = (shp, 'building', _building_parts(isec, rsec))
        plan_cache[k] = res
        return res

    def _put(rx, ry, tname, cls, house, facing, fb):
        nonlocal n_units, n_blds, n_baux, n_btur_vxl
        pl = _plan(tname, cls)
        if not pl:
            fb.append((rx, ry))
            return
        shp, kind, layout = pl
        if kind == 'vxl':
            import vxl_render as _vr
            step = _vr.facing_step16(facing)
            sp = _vxl_vehicle_sprite(vfs, layout.get('img'), step,
                                     bool(layout.get('turret')),
                                     int(layout.get('turret_offset') or 0))
            if sp is None:
                fb.append((rx, ry))
                return
            lv = _cell_lv(rx, ry)
            ax = (TILE_W // 2) * (rx - ry)
            ay = (TILE_H // 2) * (rx + ry) + TILE_H - HEIGHT_STEP * lv
            epal = _pal_of(house)
            eshp, efr = _vxl_entity_of(sp)
            ent_items.append((rx + ry, rx, ax, ay, eshp, efr, None, epal))
            n_units += 1
            return
        fr = _entity_frames(kind, layout, shp, facing)
        if fr is None and kind == 'building' and layout and layout.get('specials'):
            # ★主体 SHP 全空帧（坦克碉堡 NATBNK）：静帧外观 = SpecialAnim 层
            fr = (0, None, None)
        if fr is None:
            fb.append((rx, ry))
            return
        _f, body, shadow = fr
        lv = _cell_lv(rx, ry)
        ax = (TILE_W // 2) * (rx - ry)
        ay = (TILE_H // 2) * (rx + ry) + TILE_H - HEIGHT_STEP * lv
        # ★2026-12-26(3)：建筑锚点 = BuildingClass::Render_Coord = PositionCoord −
        #   (128,128) lepton（ra2-decomp building.cpp:161-164）→ 像素比「格菱形中心」
        #   **高 15px（HEIGHT_STEP）**；单位/overlay/树是格中心（不动）。
        #   推导：Coord_To_Pixel(lepton) = (30*(lx-ly), 15*(lx+ly))/256，而 tile 画布
        #   的格菱形中心 = P + (0,15)（eg. 1×1 建筑 Center_Coord 的 P 与菱形中心差
        #   (0,15)；2×2 center_xy = loc + 128 与 foundation 几何中心一致，验出 C=P+(0,15)）。
        #   ⇒ Render_Coord 的 lepton 比格中心少 (128,128)，只把像素 y 抬 15px。
        #   之前把建筑也按菱形中心画 ⇒ 整体低 15px（尤里心控塔压围墙的成因）。
        if kind == 'building':
            ay -= HEIGHT_STEP
        epal = _pal_of(house)
        if kind == 'building' and layout:
            bib = layout.get('bib')
            if bib:
                bfr = bib['frames'][0] if bib['frames'] else None
                if bfr:
                    ent_items.append((rx + ry, rx, ax, ay, bib, bfr, None, epal))
                    n_baux += 1
        if body is not None:
            ent_items.append((rx + ry, rx, ax, ay, shp, body, shadow, epal))
        if kind == 'building' and layout:
            for _bk, eshp in (layout.get('anims') or ()):
                efr = eshp['frames'][0] if eshp['frames'] else None
                if efr:
                    ent_items.append((rx + ry, rx, ax, ay, eshp, efr, None, epal))
                    n_baux += 1
            if body is None:
                # 主体全空帧 ⇒ SpecialAnim 层当静态外观（NATBNK_A 下沿 + _B 平台）
                for _sk, eshp in (layout.get('specials') or ()):
                    efr = eshp['frames'][0] if eshp['frames'] else None
                    if efr:
                        ent_items.append((rx + ry, rx, ax, ay, eshp, efr, None, epal))
                        n_baux += 1
            tv = layout.get('turret_vxl')
            if tv:
                # 体素炮塔 + 体素炮管（GTGCANBARL）先按 depth 合成一张再叠
                # （同一 TurretAnimX/Y 偏移，避免「巨炮无炮管」/ 层间遮挡错）
                layers = []
                tsp = _vxl_turret_sprite(vfs, tv, 0)
                if tsp is not None:
                    layers.append((tsp, 0.0, 0.0))
                bv = layout.get('barrel_vxl')
                if bv:
                    bsp = _vxl_turret_sprite(vfs, bv, 0)
                    if bsp is not None:
                        layers.append((bsp, 0.0, 0.0))
                if layers:
                    gsp = layers[0][0] if len(layers) == 1 else _vxl_merge_layers(layers)
                    if gsp is not None:
                        tshp, tfr = _vxl_entity_of(gsp)
                        tfr['x'] += int(layout.get('turret_dx') or 0)
                        tfr['y'] += int(layout.get('turret_dy') or 0)
                        ent_items.append((rx + ry, rx, ax, ay, tshp, tfr, None, epal))
                        n_btur_vxl += 1
        if cls == 'building':
            n_blds += 1
        else:
            n_units += 1

    for it in (units or ()):              # dict 或 (x, y, type, house[, class[, facing]])
        _tick()
        if isinstance(it, dict):
            rx, ry = it.get('x'), it.get('y')
            tname = it.get('type')
            house = it.get('house')
            cls = str(it.get('class') or '').strip().lower()
            facing = it.get('facing') or 0
        else:
            t = tuple(it) + ('',) * max(0, 6 - len(it))
            rx, ry, tname, house = t[0], t[1], t[2], t[3]
            cls = str(t[4] or '').strip().lower()
            facing = t[5] or 0
        if rx is None or ry is None or not tname:
            continue
        rx, ry = int(rx), int(ry)
        if cls not in ('infantry', 'vehicle'):
            cat = str((rules_e.get(str(tname).strip().lower()) or {})
                      .get('category', '')).strip().lower()
            cls = 'infantry' if cat == 'soldier' else 'vehicle'
        try:
            facing = int(facing) & 0xFFFF
        except (TypeError, ValueError):
            facing = 0
        _put(rx, ry, tname, cls, house, facing, unit_fallback)

    for it in (buildings or ()):          # dict 或 (x, y, type, house)
        _tick()
        if isinstance(it, dict):
            rx, ry, tname, house = (it.get('x'), it.get('y'),
                                    it.get('type'), it.get('house'))
        else:
            t = tuple(it) + ('',) * max(0, 4 - len(it))
            rx, ry, tname, house = t[0], t[1], t[2], t[3]
        if rx is None or ry is None or not tname:
            continue
        _put(int(rx), int(ry), tname, 'building', house, 0, bld_fallback)


    ent_items.sort(key=lambda e: (e[0], e[1]))
    return (ent_items, unit_fallback, bld_fallback,
            (n_units, n_blds, n_baux, n_btur_vxl))




def _build_ovl_items(vfs, tdef, overlays, lv_fn, pal, pal_unit, pal_tib, xy_keys=None):
    """覆盖物 SHP 绘制项（供全量 render_true_map 与局部补丁 patch_true_map 共用同一公式）。

    返回 `(ovl_items, ovl_fallback, ovl_keys)`：
      `ovl_items` 元素 `(rx+ry, rx, x0, y0, fr, pal)`（与原 render_true_map 完全一致）；
      `ovl_keys[i]` = 第 i 项对应的格子 `(rx, ry)`（平行列表，方便局部替换时按格剔除旧项）。
    """
    ovl_items, ovl_fallback, ovl_keys = [], [], []
    bc_cache = {}       # SHP 缓存 id -> 本体帧数（后半影子帧不算可取本体）
    if overlays:
        reg = _overlay_registry(vfs)
        art = _vfs_ini(vfs, 'artmd.ini')
        rules = _vfs_ini(vfs, 'rulesmd.ini')
        keys = sorted(overlays.keys(), key=lambda k: (int(k[0]) + int(k[1]), int(k[0])))
        for xy in keys:
            rx, ry = int(xy[0]), int(xy[1])
            if xy_keys is not None and (rx, ry) not in xy_keys:
                continue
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
            if nm.upper() in ('BRIDGE1', 'BRIDGE2', 'BRIDGE3', 'BRIDGE4'):
                img = 'BRIDGE'
            shp = _sprite_of(vfs, tdef, img, asec)
            fidx, ybias = _overlay_frame_and_bias(tid, nm, fl, data, rx, ry)
            # ★2027-01-01（玩家「SROCK01/TROCK01 放下去是青色色块」定案）：
            #   RA2 覆盖物 SHP 普遍是「前半本体 + 后半影子」，影子帧像素只含 0（透明）/1（阴影强度），
            #   而 iso 盘索引 1 = (0,252,252) 亮青色。旧逻辑把 OverlayData 直接当全表帧号、且不画影子，
            #   一旦 OverlayData=1 撞到 2 帧石头（帧0本体/帧1影子）就画出亮青色弯钩。
            #   这里只把「落进后半影子区」的帧号映射回本体区（对正常 data 全落在本体区的墙/桥零改动）。
            if shp and fidx >= 0:
                sk = id(shp)
                bc = bc_cache.get(sk)
                if bc is None:
                    frs = shp['frames']
                    nfr = len(frs)
                    bc = nfr
                    if nfr >= 2 and nfr % 2 == 0:
                        back = [f for f in frs[nfr // 2:] if f]
                        if back and sum(1 for f in back if all(b in (0, 1) for b in f['pixels'])) >= 0.9 * len(back):
                            bc = nfr // 2
                    bc_cache[sk] = bc
                if bc > 0 and fidx >= bc:
                    fidx = fidx % bc
            if not shp or not (0 <= fidx < len(shp['frames'])):
                ovl_fallback.append((rx, ry))
                continue
            fr = shp['frames'][fidx]
            if not fr:
                continue
            lv = lv_fn(rx, ry)
            ax = (TILE_W // 2) * (rx - ry)
            ay = (TILE_H // 2) * (rx + ry) + TILE_H - HEIGHT_STEP * lv
            x0 = ax + fr['x'] - shp['w'] // 2
            y0 = ay + fr['y'] - shp['h'] // 2 + ybias
            ovl_items.append((rx + ry, rx, x0, y0, fr,
                              _overlay_pal(fl, pal, pal_unit, pal_tib)))
            ovl_keys.append((rx, ry))
    return ovl_items, ovl_fallback, ovl_keys


def _build_tree_items(vfs, tdef, terrain_objs, lv_fn, pal, pal_unit, xy_keys=None):
    """地形对象（树/石）绘制项（全量与局部补丁共用公式），返回 `(tree_items, fallback, keys)`。"""
    tree_items, tree_fallback, tree_keys = [], [], []
    if terrain_objs:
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
            if xy_keys is not None and (rx, ry) not in xy_keys:
                continue
            rsec = rules.get(str(tname).lower()) or {}
            asec = art.get(str(tname).lower()) or {}
            img = asec.get('image') or rsec.get('image') or str(tname)
            shp = _sprite_of(vfs, tdef, img, asec)
            if not shp or not shp['frames'] or not shp['frames'][0]:
                tree_fallback.append((rx, ry))
                continue
            half = len(shp['frames']) // 2
            shadow = shp['frames'][half] if 0 < half < len(shp['frames']) else None
            lv = lv_fn(rx, ry)
            ax = (TILE_W // 2) * (rx - ry)
            ay = (TILE_H // 2) * (rx + ry) + TILE_H - HEIGHT_STEP * lv
            spawns = str(rsec.get('spawnstiberium', '')).strip().lower() in ('yes', 'true', '1')
            if spawns:
                ay -= 16
            tree_items.append((rx + ry, rx, ax, ay, shp, shp['frames'][0], shadow,
                               pal_unit if spawns else pal))
            tree_keys.append((rx, ry))
    return tree_items, tree_fallback, tree_keys


def render_true_map(game_dir, map_path, vfs=None, scale=1, bg=(12, 12, 12),
                    mp=None, use_level=True, overlays=None, terrain_objs=None,
                    draw_overlays=True, draw_trees=True,
                    units=None, buildings=None, draw_entities=True, yield_cb=None,
                    extra_dirs=None, house_colors=None, layers_cb=None):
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
    # ★2026-12-30：可选 `yield_cb`（仅 GUI 后台预加载传入；离线/主线程调用为 None 零开销影响）——
    #   让后台渲染线程能定期**主动 sleep 释放 GIL**、响应窗口最大化让路与换档立即取消，
    #   避免纯 Python 像素循环每 5ms 抢 GIL 把主线程 Tk 重绘压成挤牙膏（开档最大化花屏根因）。
    _yc_cnt = [0]

    def _tick():
        if yield_cb is None:
            return
        _yc_cnt[0] += 1
        if _yc_cnt[0] >= 32:
            _yc_cnt[0] = 0
            yield_cb()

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
    # ③-2 剧场附着的 tile 动画（隧道石拱冠 TUNTOP01..04 / 瀑布 WAxx 等）：
    #   tile 画完后叠画的 SHP，见 parse_tile_anims 注释。
    tanims = parse_tile_anims(ini_raw.decode('utf-8', 'replace'))
    tanim_cache = {}

    def _tanim_sprite(name):
        """动画名 → (shp, 帧0) 或 None（读不到/空帧）。按名缓存。"""
        if name in tanim_cache:
            return tanim_cache[name]
        nm = name.strip()
        raw = vfs.read('%s.%s' % (nm, tdef['ext'])) or vfs.read('%s.shp' % nm)
        shp = parse_shp(raw) if raw else None
        fr = shp['frames'][0] if (shp and shp['frames']) else None
        tanim_cache[name] = (shp, fr) if fr else None
        return tanim_cache[name]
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
        _tick()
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
        # tile 动画（拱冠/瀑布）：附着子格对上了才画，紧跟该格 TMP 之后（引擎序）
        pl_anim = None
        ta = tanims.get(tid)
        if ta and sub == ta[1]:
            aspr = _tanim_sprite(ta[0])
            if aspr is not None:
                ashp, afr = aspr
                ax = (TILE_W // 2) * (rx - ry)
                ay = (TILE_H // 2) * (rx + ry) + TILE_H - HEIGHT_STEP * int(lv)
                # 位置校准 (+60, +67)：FA2SP HDM（12-19 实装 dll）画出的拱冠比
                # FA2sp master 公式（x-W/2+XOff, y-H/2+YOff+15）整体偏右 60、偏下 67；
                # 拿 SAVE6E87 的 3 处 TUNTOP04 与 FA2 截图做带掩膜 NCC，位移
                # (60,67) 处相关度 1.000（±1px 掉到 0.77）→ 定死这两个像素常量。
                pl_anim = (ashp, afr,
                           ax + (TILE_W - ashp['w']) // 2 + ta[2] + 60,
                           ay + (TILE_H - ashp['h']) // 2 + ta[3] + 67)
        placed.append((rx + ry, rx, sx, sy, cell, pl_anim))
    if not placed:
        raise RuntimeError('没有解析出任何可贴图的 tile')

    # ---- 覆盖物（SHP 精灵）：帧号 = data 字节（高桥例外，见 _overlay_frame_and_bias）----
    if draw_overlays and overlays:
        ovl_items, ovl_fallback, _ovl_keys = _build_ovl_items(
            vfs, tdef, overlays, _cell_lv, pal, pal_unit, pal_tib)
    else:
        ovl_items, ovl_fallback, _ovl_keys = [], [], []

    # ---- 地形对象（树/石，SHP 精灵）：body 帧 0 + shadow 帧 `帧数//2` ----
    if draw_trees and terrain_objs:
        tree_items, tree_fallback, _tree_keys = _build_tree_items(
            vfs, tdef, terrain_objs, _cell_lv, pal, pal_unit)
    else:
        tree_items, tree_fallback, _tree_keys = [], [], []

    # ---- 单位 / 建筑（SHP 精灵，2026-12-26）----
    # 锚点 = 格菱形中心 `(30*(rx-ry), 15*(rx+ry)+30-15*lv)`，再加 `帧 x,y − 画布中心`
    #   （与 overlay / 树同一公式）。调色板 = 单位盘 + 所属方 16..31 色带
    #   （`house_color_ramp`）；影子帧 = 本体 + 总帧数//2（两倍帧结构）。
    # 绘制序与地形一致：`rx+ry` 升序、同排 `rx` 升序（等距遮挡）。
    ent_items = []
    unit_fallback = []
    bld_fallback = []
    n_units = n_blds = n_baux = n_btur_vxl = 0
    if draw_entities and (units or buildings):
        (ent_items, unit_fallback, bld_fallback,
         (n_units, n_blds, n_baux, n_btur_vxl)) = collect_entity_items(
            vfs, tdef, mp, units=units, buildings=buildings, pal_unit=pal_unit,
            terrain=terrain, lv0=lv0, use_level=use_level, decl_size=(W, H), tick=_tick,
            house_colors=house_colors)

    def _rect_of(x0, y0, fr):
        return (x0, y0, x0 + fr['w'], y0 + fr['h'])

    rects = [(p[2], p[3], p[2] + p[4]['w'], p[3] + p[4]['h']) for p in placed]
    n_tanim = 0
    for p in placed:                      # tile 动画（拱冠/瀑布）的包围盒也要算进画布
        if p[5] is not None:
            _ashp, _afr, ax0, ay0 = p[5]
            rects.append((ax0, ay0, ax0 + _afr['w'], ay0 + _afr['h']))
            n_tanim += 1
    for _s, _rx, x0, y0, fr, fr_pal in ovl_items:
        rects.append(_rect_of(x0, y0, fr))
    for _s, _rx, ax, ay, shp, body, shadow, _tpal in tree_items:
        for fr in (shadow, body):
            if fr:
                rects.append(_rect_of(ax + fr['x'] - shp['w'] // 2,
                                      ay + fr['y'] - shp['h'] // 2, fr))
    for _s, _rx, ax, ay, shp, body, shadow, _epal in ent_items:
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
    for _s, _rx, sx, sy, cell, pl_anim in placed:
        _tick()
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
        if pl_anim is not None:
            # ★tile 动画（TUNTOP 拱冠/瀑布）：紧跟该格 TMP 之后画（FA2 同序）
            _ashp, _afr, ax0, ay0 = pl_anim
            _blit_runs(buf, stride, w, h, ax0 - min_x, ay0 - min_y,
                       _frame_runs(_afr, pal))
    # ★2026-12-31：可选 `layers_cb`（地图页增量局部刷新用）—— 在 TMP 底图画完、
    #   覆盖物尚未画上去的时刻回调，交出纯 TMP 底图 `buf`（回调方需自行拷贝）与
    #   三层绘制清单。默认 None 零开销、完全不影响原有输出与 meta。
    if layers_cb is not None:
        layers_cb(w, h, buf, {
            'w': w, 'h': h, 'offset': (min_x, min_y),
            'ovl_items': ovl_items, 'ovl_keys': _ovl_keys, 'ovl_fallback': ovl_fallback,
            'tree_items': tree_items, 'tree_keys': _tree_keys, 'tree_fallback': tree_fallback,
            'ent_items': ent_items,
            'vfs': vfs, 'tdef': tdef, 'pal': pal, 'pal_unit': pal_unit, 'pal_tib': pal_tib,
            'terrain': terrain, 'lv0': lv0, 'use_level': use_level, 'W': W, 'H': H,
        })
    # 覆盖物：底图之后、按引擎格序（盘按类型分流：墙/围栏=unit、矿=theater、桥/岩石=iso）
    for _s, _rx, x0, y0, fr, fr_pal in ovl_items:
        _tick()
        _blit_runs(buf, stride, w, h, x0 - min_x, y0 - min_y, _frame_runs(fr, fr_pal))
    # 地形对象（树/石）与单位/建筑**同一条深度队列**：引擎按 (rx+ry, rx) 统一排序，
    #   树在建筑前面（格子更靠下/靠右）时树盖住建筑。之前树全画完再画单位建筑
    #   ⇒ 建筑永远压住树（2026-12-26 玩家：应该是树遮挡坦克碉堡）。
    #   每项「先影后体」（影子只压暗，与树同法）。
    for _s, _rx, ax, ay, shp, body, shadow, _pal in sorted(
            tree_items + ent_items, key=lambda e: (e[0], e[1])):
        _tick()
        if shadow:
            _blit_shadow(buf, stride, w, h,
                         ax + shadow['x'] - shp['w'] // 2 - min_x,
                         ay + shadow['y'] - shp['h'] // 2 - min_y,
                         _frame_mask_runs(shadow))
        _blit_runs(buf, stride, w, h,
                   ax + body['x'] - shp['w'] // 2 - min_x,
                   ay + body['y'] - shp['h'] // 2 - min_y,
                   _frame_runs(body, _pal))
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
            'ovl': len(ovl_items), 'trees': len(tree_items), 'tanim': n_tanim,
            'units': n_units, 'blds': n_blds,
            'baux': n_baux, 'btur_vxl': n_btur_vxl,
            'ufb': unit_fallback, 'bfb': bld_fallback,
            'ovl_fallback': ovl_fallback, 'tree_fallback': tree_fallback,
            'missing': [k for k, v in tmp_cache.items() if v is None][:10],
            'offset': (min_x, min_y), 'px': (w * scale, h * scale)}
    return w * scale, h * scale, buf, meta


def encode_rgba_png(w, h, rgba):
    """纯标准库把 RGBA 字节流编码成 PNG（Tk PhotoImage 原生支持 alpha 混合）。"""
    import zlib
    import struct
    stride = w * 4
    raw = bytearray((stride + 1) * h)
    mv = memoryview(rgba)
    for y in range(h):
        o = y * (stride + 1)
        raw[o] = 0
        raw[o + 1:o + 1 + stride] = mv[y * stride:(y + 1) * stride]

    def _ck(tag, data):
        return (struct.pack('>I', len(data)) + tag + data
                + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff))

    ihdr = struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + _ck(b'IHDR', ihdr)
            + _ck(b'IDAT', zlib.compress(bytes(raw), 3)) + _ck(b'IEND', b''))


def entity_sprite_image(vfs, tdef, mp, row, kind='unit', terrain=None, lv0=0,
                        use_level=True, decl_size=(0, 0), alpha_scale=1.0,
                        house_colors=None):
    """单个单位/建筑 → {'png', 'x0', 'y0', 'ax', 'ay', 'w', 'h'} 或 None。

    `x0, y0` 是贴图左上角在 render_true_map 世界像素坐标系中的位置（与 meta['offset']
    同基准，不含 zoom）；画布左上角坐标 = ((x0 - offset[0])*zoom, (y0 - offset[1])*zoom)。
    影子画成半透明黑（alpha≈110），本体 RGBA 全不透明；alpha_scale<1 时整体半透明
    （供连刷 ghost 鼠标跟随预览用）。
    """
    row = dict(row)
    pal_unit = None
    _pr = vfs.read(tdef.get('unit_pal') or '')
    if _pr:
        pal_unit = parse_pal(_pr)
    if pal_unit is None:
        _pr = vfs.read(tdef.get('iso_pal') or '')
        if _pr:
            pal_unit = parse_pal(_pr)
    if kind == 'building':
        items, fb, _bf, _c = collect_entity_items(
            vfs, tdef, mp, units=None, buildings=[row], terrain=terrain,
            lv0=lv0, use_level=use_level, decl_size=decl_size, pal_unit=pal_unit,
            house_colors=house_colors)
    else:
        items, _uf, _bf, _c = collect_entity_items(
            vfs, tdef, mp, units=[row], buildings=None, terrain=terrain,
            lv0=lv0, use_level=use_level, decl_size=decl_size, pal_unit=pal_unit,
            house_colors=house_colors)
    if not items:
        return None
    rx0, ry0 = int(row.get('x') or 0), int(row.get('y') or 0)
    boxes = []
    for _s, _rx, ax, ay, shp, body, shadow, _pal in items:
        for fr in (shadow, body):
            if fr and fr.get('w') and fr.get('h'):
                boxes.append((ax + fr['x'] - shp['w'] // 2, ay + fr['y'] - shp['h'] // 2,
                              ax + fr['x'] - shp['w'] // 2 + fr['w'],
                              ay + fr['y'] - shp['h'] // 2 + fr['h']))
    if not boxes:
        return None
    bx0 = min(b[0] for b in boxes)
    by0 = min(b[1] for b in boxes)
    bx1 = max(b[2] for b in boxes)
    by1 = max(b[3] for b in boxes)
    bw, bh = bx1 - bx0, by1 - by0
    if bw <= 0 or bh <= 0 or bw > 2048 or bh > 2048:
        return None
    rgba = bytearray(bw * bh * 4)
    a_body = max(0, min(255, int(round(255 * alpha_scale))))
    a_shad = max(0, min(255, int(round(110 * alpha_scale))))
    for _s, _rx, ax, ay, shp, body, shadow, pal in items:
        if shadow:
            x0 = ax + shadow['x'] - shp['w'] // 2 - bx0
            y0 = ay + shadow['y'] - shp['h'] // 2 - by0
            # _frame_mask_runs 返回 (j, i0, i1) 列半开区间（与 _blit_shadow 一致，不是 rgb 字节串）
            for j, i0, i1 in _frame_mask_runs(shadow):
                yy = y0 + j
                if yy < 0 or yy >= bh:
                    continue
                for col in range(max(0, i0), min(bw - x0, i1)):
                    o = (yy * bw + x0 + col) * 4
                    if rgba[o + 3] == 0:
                        rgba[o] = rgba[o + 1] = rgba[o + 2] = 0
                        rgba[o + 3] = a_shad
        if body:
            x0 = ax + body['x'] - shp['w'] // 2 - bx0
            y0 = ay + body['y'] - shp['h'] // 2 - by0
            for j, i, rgb in _frame_runs(body, pal):
                yy = y0 + j
                if yy < 0 or yy >= bh:
                    continue
                rgb_mv = memoryview(rgb)
                for k in range(len(rgb) // 3):
                    xx = x0 + i + k
                    if 0 <= xx < bw:
                        o = (yy * bw + xx) * 4
                        rgba[o:o + 3] = rgb_mv[k * 3:k * 3 + 3]
                        rgba[o + 3] = a_body
    terrain_map = terrain if terrain is not None else (mp.get('terrain') or {})
    rec = terrain_map.get((rx0, ry0))
    lv = int(rec[2] or 0) if (rec and use_level) else (0 if rec else (lv0 if (decl_size[0] and decl_size[1]) else 0))
    _ax = (TILE_W // 2) * (rx0 - ry0)
    _ay = (TILE_H // 2) * (rx0 + ry0) + TILE_H - HEIGHT_STEP * lv
    return {'png': encode_rgba_png(bw, bh, rgba), 'x0': bx0, 'y0': by0,
            'ax': _ax, 'ay': _ay, 'w': bw, 'h': bh}


def overlay_sprite_image(ctx, rx, ry, ov_type, data=0, alpha_scale=1.0):
    """单个覆盖物格 → {'png', 'dx', 'dy', 'w', 'h'} 或 None（连刷鼠标 ghost 预览用）。

    `dx, dy` 是贴图左上角相对**格菱形中心**的像素偏移（世界像素、1x，不含 zoom）：
    画布左上角 = 格中心画布像素 + (dx*zoom, dy*zoom)。
    与 render_true_map / patch_true_map 共用 `_build_ovl_items`（帧号 / 调色板 /
    类型 Y bias / 高度偏移全同口径）；贴图是半透明 RGBA（alpha_scale），只画本格。
    `ctx` 取 `mv_state['tm_ctx']`（需含 vfs/tdef/pal/pal_unit/pal_tib/terrain 等）。
    """
    if not ctx:
        return None
    vfs, tdef = ctx.get('vfs'), ctx.get('tdef')
    pal, pal_u, pal_t = ctx.get('pal'), ctx.get('pal_unit'), ctx.get('pal_tib')
    if not vfs or not tdef:
        return None
    terrain_map = ctx.get('terrain') or {}
    use_level = ctx.get('use_level', True)
    lv0 = ctx.get('lv0', 0)
    Wm, Hm = ctx.get('W') or 0, ctx.get('H') or 0

    def lv_fn(x, y):
        rec = terrain_map.get((x, y))
        if rec is not None:
            return int(rec[2] or 0) if use_level else 0
        return lv0 if (Wm and Hm) else 0

    rx, ry = int(rx), int(ry)
    try:
        items, _fb, _keys = _build_ovl_items(
            vfs, tdef, {(rx, ry): (int(ov_type), int(data or 0))},
            lv_fn, pal, pal_u, pal_t)
    except Exception:
        return None
    if not items:
        return None
    _s, _rx, x0, y0, fr, fpal = items[0]
    w, h = int(fr['w']), int(fr['h'])
    if w <= 0 or h <= 0 or w > 2048 or h > 2048:
        return None
    rgba = bytearray(w * h * 4)
    a_body = max(0, min(255, int(round(255 * alpha_scale))))
    for j, i, rgb in _frame_runs(fr, fpal):
        if j < 0 or j >= h:
            continue
        rgb_mv = memoryview(rgb)
        for k in range(len(rgb) // 3):
            xx = i + k
            if 0 <= xx < w:
                o = (j * w + xx) * 4
                rgba[o:o + 3] = rgb_mv[k * 3:k * 3 + 3]
                rgba[o + 3] = a_body
    ax = (TILE_W // 2) * (rx - ry)
    ay = (TILE_H // 2) * (rx + ry) + TILE_H - HEIGHT_STEP * lv_fn(rx, ry)
    return {'png': encode_rgba_png(w, h, rgba), 'dx': x0 - ax, 'dy': y0 - ay,
            'w': w, 'h': h}


def tree_sprite_image(ctx, rx, ry, type_name, alpha_scale=1.0):
    """单棵地形对象（树/石）+ 影子 → 半透明 RGBA PNG（连刷 ghost 预览用）。

    `dx, dy` 是贴图左上角相对**格菱形中心**的像素偏移（世界像素、1x，不含 zoom）；
    画布左上角 = 格中心画布像素 + (dx*zoom, dy*zoom)。
    与 render_true_map / patch_true_map 共用 `_build_tree_items`（同帧号 / 调色板 /
    SpawnsTiberium 的 -16px 偏移）；影子画成半透明黑（同 entity_sprite_image 画法）。
    """
    if not ctx or not type_name:
        return None
    vfs, tdef = ctx.get('vfs'), ctx.get('tdef')
    pal, pal_u = ctx.get('pal'), ctx.get('pal_unit')
    if not vfs or not tdef:
        return None
    terrain_map = ctx.get('terrain') or {}
    use_level = ctx.get('use_level', True)
    lv0 = ctx.get('lv0', 0)
    Wm, Hm = ctx.get('W') or 0, ctx.get('H') or 0

    def lv_fn(x, y):
        rec = terrain_map.get((x, y))
        if rec is not None:
            return int(rec[2] or 0) if use_level else 0
        return lv0 if (Wm and Hm) else 0

    rx, ry = int(rx), int(ry)
    try:
        items, _fb, _keys = _build_tree_items(
            vfs, tdef, [(rx, ry, str(type_name))], lv_fn, pal, pal_u)
    except Exception:
        return None
    if not items:
        return None
    _s, _rx, ax, ay, shp, body, shadow, tpal = items[0]
    if not body:
        return None
    bx0 = ax + body['x'] - shp['w'] // 2
    by0 = ay + body['y'] - shp['h'] // 2
    bx1 = bx0 + int(body['w'])
    by1 = by0 + int(body['h'])
    if shadow:
        sx0 = ax + shadow['x'] - shp['w'] // 2
        sy0 = ay + shadow['y'] - shp['h'] // 2
        bx0 = min(bx0, sx0)
        by0 = min(by0, sy0)
        bx1 = max(bx1, sx0 + int(shadow['w']))
        by1 = max(by1, sy0 + int(shadow['h']))
    bw, bh = int(bx1 - bx0), int(by1 - by0)
    if bw <= 0 or bh <= 0 or bw > 2048 or bh > 2048:
        return None
    rgba = bytearray(bw * bh * 4)
    a_body = max(0, min(255, int(round(255 * alpha_scale))))
    a_shad = max(0, min(255, int(round(110 * alpha_scale))))
    if shadow:
        x0 = ax + shadow['x'] - shp['w'] // 2 - bx0
        y0 = ay + shadow['y'] - shp['h'] // 2 - by0
        for j, i0, i1 in _frame_mask_runs(shadow):
            yy = y0 + j
            if yy < 0 or yy >= bh:
                continue
            for col in range(max(0, i0), min(i1, bw - x0)):
                xx = x0 + col
                if 0 <= xx < bw:
                    o = (yy * bw + xx) * 4
                    if rgba[o + 3] == 0:
                        rgba[o] = rgba[o + 1] = rgba[o + 2] = 0
                        rgba[o + 3] = a_shad
    x0 = ax + body['x'] - shp['w'] // 2 - bx0
    y0 = ay + body['y'] - shp['h'] // 2 - by0
    for j, i, rgb in _frame_runs(body, tpal):
        yy = y0 + j
        if yy < 0 or yy >= bh:
            continue
        rgb_mv = memoryview(rgb)
        for k in range(len(rgb) // 3):
            xx = x0 + i + k
            if 0 <= xx < bw:
                o = (yy * bw + xx) * 4
                rgba[o:o + 3] = rgb_mv[k * 3:k * 3 + 3]
                rgba[o + 3] = a_body
    return {'png': encode_rgba_png(bw, bh, rgba), 'dx': bx0 - ax, 'dy': by0 - ay,
            'w': bw, 'h': bh}


# --------------------------------------------------------------------------- #
#  局部增量补丁（2026-12-31 性能优化）：覆盖物/树单格编辑后只重烘受影响的小矩形，
#  不再全图 render_true_map + 整图 PPM 落盘 + 全图 zoom。
# --------------------------------------------------------------------------- #

def _tm_item_bbox_world(it, is_ovl):
    """item → 世界像素包围盒 `(x0, y0, x1, y1)`（含影子帧；与全量包围盒口径一致）。"""
    if is_ovl:
        _s, _rx, x0, y0, fr, _pal = it
        return (x0, y0, x0 + fr['w'], y0 + fr['h'])
    _s, _rx, ax, ay, shp, body, shadow, _pal = it
    xs0, ys0, xs1, ys1 = [], [], [], []
    for fr in (shadow, body):
        if fr and fr.get('w') and fr.get('h'):
            x = ax + fr['x'] - shp['w'] // 2
            y = ay + fr['y'] - shp['h'] // 2
            xs0.append(x)
            ys0.append(y)
            xs1.append(x + fr['w'])
            ys1.append(y + fr['h'])
    if not xs0:
        return None
    return (min(xs0), min(ys0), max(xs1), max(ys1))


def _blit_runs_clip(buf, stride, W, H, x0, y0, runs):
    """与 `_blit_runs` 同像素口径，但跨界 run 只裁掉越界像素、保留界内部分（供局部 patch 用）。"""
    for j, i, rgb in runs:
        yy = y0 + j
        if yy < 0 or yy >= H:
            continue
        n = len(rgb) // 3
        xx = x0 + i
        sx, ex = 0, n
        if xx < 0:
            sx = -xx
            xx = 0
        if xx + (ex - sx) > W:
            ex = sx + (W - xx)
        if ex <= sx:
            continue
        o = yy * stride + xx * 3
        buf[o:o + (ex - sx) * 3] = rgb[sx * 3:ex * 3]


def _blit_shadow_clip(buf, stride, W, H, x0, y0, runs):
    """与 `_blit_shadow` 同口径（非空像素 RGB 各右移 1 位），跨界部分裁剪。"""
    for j, i0, i1 in runs:
        yy = y0 + j
        if yy < 0 or yy >= H:
            continue
        a0 = max(0, x0 + i0)
        a1 = min(W, x0 + i1)
        if a1 <= a0:
            continue
        o = yy * stride + a0 * 3
        for _ in range(a1 - a0):
            buf[o] >>= 1
            buf[o + 1] >>= 1
            buf[o + 2] >>= 1
            o += 3


def patch_true_map(ctx, buf1x, overlays, terrain_objs, cells,
                   margin_x=2, margin_y=3, max_frac=0.15):
    """对 1x 完整底图 `buf1x` 做局部重烘（原地更新），返回 `(bx0, by0, dw, dh, patch_rgb_bytes)`。

    算法正确性（O(1) 固定矩形，零迭代滚雪球）：
      · 变化只发生在 `cells`（及墙接头外扩 `exp_cells` 内的邻格）；新/旧项的像素包围盒并集
        一次性并入矩形 R（外扩 16px，clip 到画布），**此后不再扩大 R**。
      · 参与重画的清单 = `exp_cells` 内新建 ovl/tree 项 + **所有 bbox 与 R 相交**的旧 ovl/tree
        （格子不在 exp_cells 者）与旧 ent 项。跨界项用 `_blit_runs_clip` 只把落在 R 内的像素写回。
      · R 内任意像素 p：覆盖 p 的项其 bbox 必含 p ⇒ 必与 R 相交 ⇒ 必在清单内 ⇒ R 内像素与全量同序绘制一致。
      · R 外任意像素 p：未被任何新项或 exp_cells 内旧项覆盖（它们 bbox 已全部并入 R），而 exp_cells 外项
        未变化 ⇒ `buf1x` 原值保持不变 ⇒ 也与全量一致。
    失败 / 面积超限返回 `None`，由调用方退回全量重烘。
    """
    if not ctx or buf1x is None or not cells:
        return None
    base_rgb = ctx.get('base_rgb')
    if base_rgb is None:
        return None
    w, h = int(ctx['w']), int(ctx['h'])
    if w <= 0 or h <= 0 or len(buf1x) != w * h * 3:
        return None
    ox, oy = ctx['offset']
    base_cells = set((int(x), int(y)) for x, y in cells)
    mx, my = max(1, int(margin_x)), max(1, int(margin_y))
    exp_cells = set((x + dx, y + dy) for (x, y) in base_cells
                    for dx in range(-mx, mx + 1) for dy in range(-my, my + 1))

    terrain_map = ctx.get('terrain') or {}
    use_level = ctx.get('use_level', True)
    lv0 = ctx.get('lv0', 0)
    Wm, Hm = ctx.get('W') or 0, ctx.get('H') or 0

    def lv_fn(rx, ry):
        rec = terrain_map.get((rx, ry))
        if rec is not None:
            return int(rec[2] or 0) if use_level else 0
        return lv0 if (Wm and Hm) else 0

    vfs, tdef = ctx['vfs'], ctx['tdef']
    pal, pal_u, pal_t = ctx['pal'], ctx['pal_unit'], ctx['pal_tib']

    ovl_new, ovl_fb_new, _k1 = _build_ovl_items(
        vfs, tdef, overlays or {}, lv_fn, pal, pal_u, pal_t, xy_keys=exp_cells)
    tree_new, tree_fb_new, _k2 = _build_tree_items(
        vfs, tdef, terrain_objs or [], lv_fn, pal, pal_u, xy_keys=exp_cells)

    def to_local(b):
        return (b[0] - ox, b[1] - oy, b[2] - ox, b[3] - oy)

    def _hits(b, r):
        return b[2] > r[0] and b[0] < r[2] and b[3] > r[1] and b[1] < r[3]

    # 一次性固定 R：外扩格子菱形框 + exp_cells 内旧项 bbox + 新项 bbox 并集 + 16px 余量
    x0s, y0s, x1s, y1s = [], [], [], []
    for cx, cy in base_cells:
        ax = (TILE_W // 2) * (cx - cy)
        ay = (TILE_H // 2) * (cx + cy) + TILE_H - HEIGHT_STEP * lv_fn(cx, cy)
        x0s.append(ax - ox - 64)
        y0s.append(ay - oy - 64)
        x1s.append(ax - ox + 64)
        y1s.append(ay - oy + 32)
    for it, k in zip(ctx.get('ovl_items') or (), ctx.get('ovl_keys') or []):
        if k in exp_cells:
            b = to_local(_tm_item_bbox_world(it, True))
            x0s.append(b[0]); y0s.append(b[1]); x1s.append(b[2]); y1s.append(b[3])
    for it, k in zip(ctx.get('tree_items') or (), ctx.get('tree_keys') or []):
        if k in exp_cells:
            bb = _tm_item_bbox_world(it, False)
            if bb is not None:
                b = to_local(bb)
                x0s.append(b[0]); y0s.append(b[1]); x1s.append(b[2]); y1s.append(b[3])
    for it in ovl_new:
        b = to_local(_tm_item_bbox_world(it, True))
        x0s.append(b[0]); y0s.append(b[1]); x1s.append(b[2]); y1s.append(b[3])
    for it in tree_new:
        bb = _tm_item_bbox_world(it, False)
        if bb is not None:
            b = to_local(bb)
            x0s.append(b[0]); y0s.append(b[1]); x1s.append(b[2]); y1s.append(b[3])
    if not x0s:
        return None
    bx0 = max(0, int(min(x0s)) - 16)
    by0 = max(0, int(min(y0s)) - 16)
    bx1 = min(w, int(max(x1s)) + 16)
    by1 = min(h, int(max(y1s)) + 16)
    dw, dh = bx1 - bx0, by1 - by0
    if dw <= 0 or dh <= 0 or dw * dh > max_frac * w * h:
        return None
    rect = (bx0, by0, bx1, by1)

    # 清单：所有 bbox 与 R 相交的跨界旧项也要算进来（R 外像素不会写到它们）
    ovl_old = []
    for it, k in zip(ctx.get('ovl_items') or (), ctx.get('ovl_keys') or []):
        if k in exp_cells:
            continue
        if _hits(to_local(_tm_item_bbox_world(it, True)), rect):
            ovl_old.append(it)
    tree_old, ent_hit = [], []
    for it, k in zip(ctx.get('tree_items') or (), ctx.get('tree_keys') or []):
        if k in exp_cells:
            continue
        bb = _tm_item_bbox_world(it, False)
        if bb is not None and _hits(to_local(bb), rect):
            tree_old.append(it)
    for it in (ctx.get('ent_items') or []):
        bb = _tm_item_bbox_world(it, False)
        if bb is not None and _hits(to_local(bb), rect):
            ent_hit.append(it)

    ovl_draw = sorted(ovl_old + ovl_new, key=lambda e: (e[0], e[1]))
    te_draw = sorted((tree_old + tree_new) + ent_hit, key=lambda e: (e[0], e[1]))

    pbuf = bytearray(dw * dh * 3)
    pstride = dw * 3
    fstride = w * 3
    row_bytes = dw * 3
    for y in range(dh):
        so = (by0 + y) * fstride + bx0 * 3
        pbuf[y * pstride:(y + 1) * pstride] = base_rgb[so:so + row_bytes]

    px_origin_x = bx0 + ox
    py_origin_y = by0 + oy
    for _s, _rx, x0, y0, fr, fr_pal in ovl_draw:
        _blit_runs_clip(pbuf, pstride, dw, dh, x0 - px_origin_x, y0 - py_origin_y,
                        _frame_runs(fr, fr_pal))
    for _s, _rx, ax, ay, shp, body, shadow, _tpal in te_draw:
        if shadow:
            _blit_shadow_clip(pbuf, pstride, dw, dh,
                              ax + shadow['x'] - shp['w'] // 2 - px_origin_x,
                              ay + shadow['y'] - shp['h'] // 2 - py_origin_y,
                              _frame_mask_runs(shadow))
        _blit_runs_clip(pbuf, pstride, dw, dh,
                        ax + body['x'] - shp['w'] // 2 - px_origin_x,
                        ay + body['y'] - shp['h'] // 2 - py_origin_y,
                        _frame_runs(body, _tpal))

    # 写回 1x 完整底图缓存
    for y in range(dh):
        do = (by0 + y) * fstride + bx0 * 3
        buf1x[do:do + row_bytes] = pbuf[y * pstride:(y + 1) * pstride]

    # ★同步更新 ctx 里的清单缓存（否则同一格连续「种树→再种邻树/删树」时，
    #   第二次补丁会拿全量时的旧清单把第一次新增的项漏画）。
    keep_ovl = [(it, k) for it, k in zip(ctx.get('ovl_items') or (),
                                         ctx.get('ovl_keys') or []) if k not in exp_cells]
    keep_ovl.extend(zip(ovl_new, _k1))
    keep_ovl.sort(key=lambda ik: (ik[0][0], ik[0][1]))
    ctx['ovl_items'] = [it for it, _k in keep_ovl]
    ctx['ovl_keys'] = [k for _it, k in keep_ovl]
    ctx['ovl_fallback'] = [xy for xy in (ctx.get('ovl_fallback') or [])
                           if xy not in exp_cells] + list(ovl_fb_new)

    keep_tree = [(it, k) for it, k in zip(ctx.get('tree_items') or (),
                                          ctx.get('tree_keys') or []) if k not in exp_cells]
    keep_tree.extend(zip(tree_new, _k2))
    keep_tree.sort(key=lambda ik: (ik[0][0], ik[0][1]))
    ctx['tree_items'] = [it for it, _k in keep_tree]
    ctx['tree_keys'] = [k for _it, k in keep_tree]
    ctx['tree_fallback'] = [xy for xy in (ctx.get('tree_fallback') or [])
                            if xy not in exp_cells] + list(tree_fb_new)
    return (bx0, by0, dw, dh, bytes(pbuf))
