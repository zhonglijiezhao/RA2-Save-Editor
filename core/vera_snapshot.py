"""VERA20K（Rust 重写的 YR 引擎）存档 —— **信封级只读**解析。

★★ 为什么单独一个模块（2026-12-04）
    VERA20K 的存档和西木 `.SAV` 是**两套完全不同的容器**，只是扩展名有时也叫 `.sav`：

        magic `VERA20K\\0` + bincode 1(legacy) 值流，无 CFB、无 LZO、无 SWIZZLE 指针表

    引擎源码（GPL-3.0，`github.com/YuriPlanet/vera20k`）把信封写在
    `src/sim/snapshot.rs` 的 `GameSnapshot`，编码规则写在 `src/util/save_codec.rs`。
    本模块只读**信封**（固定顺序、变长的只有两处 String），正文一律不碰：

    偏移  字段                类型        说明
    0x00  product_magic       [u8;8]      恒为 b'VERA20K\\0'
    0x08  envelope_version    u32         本工具认 2
    0x0C  layout              u32         写入方的「类型表指纹」，见下
    0x10  description         String      u64 长度 + UTF-8（玩家填的存档名）
    ...   map_hash            u64         地图文件哈希，载入时与当前地图比对
    ...   rules_hash          u64         合并后规则的哈希，载入时比对
    ...   tick                u64         存档时的模拟帧
    ...   save_timestamp      u64         Unix 秒
    ...   map_name            String      如 'SOV01UMD.MAP'
    ...   compatibility       u32 枚举    0=Retail 1=Ares 2=Phobos 3=Npatch …（能力位组合）
    紧跟正文（`sim: Simulation` + 7 个可选表现层块）。

★★ 三条硬约束（决定了「只读」这条路线的边界，别拿西木档的经验套）
    ① `layout` = sha256(`describe::<GameSnapshot>()` 全文)[0:4] 按小端读成 u32，再 `| 0x8000_0000`。
       引擎 load 时**严格比对**，不等直接拒（`LayoutMismatch`）。任何字段增删/改名都会变
       ⇒ 这个数就是「格式指纹」，也是判断某份 schema 能否读某份档的唯一依据。
    ② 载入还会校验：`tick == 正文 session.tick`、`map_name == 正文 session.map_name`、
       `map_hash / rules_hash == 当前载入的地图 / 规则`。
       ⇒ **只改信封必崩**（唯一例外是 `description`，引擎不校验它）。
    ③ bincode 不自描述、struct 没有长度前缀 ⇒ 想定位正文里某个字段，必须按类型表把
       **前面所有字节都走一遍**。没有类型表就只能黑盒猜 —— 而猜错不会报错，只会下一帧崩
       （引擎有一堆 restore 校验：工厂、附着属性、foundation……）。

★★ 想升级成「能改」要看的两件事
    · 类型表可以**从引擎里生成**：`src/bin/snapshot-layout.rs --describe` 会把整棵树导成文本 DSL
      （`Root struct{f:type,...}` + 每个容器一行），layout 指纹就是它的 sha256 前 4 字节
      ⇒ 拿到 DSL 后可写通用 bincode walker，验收标准是「解码再编码 = 原文件逐字节相同」。
    · 生成它要编译 vera20k（本机 `~/.cargo/bin` 有 1.99.1）；每个引擎版本重编一次，
      用指纹自校验，不要手抄 Rust 结构体。
"""

import os
import struct
import datetime

MAGIC = b'VERA20K\0'
ENVELOPE_VERSION = 2

# 引擎 `RulesCompatibility` 的判别值（顺序即 wire 上的 u32，追加新变体不改旧值）
COMPAT_NAMES = (
    'Retail', 'Ares', 'Phobos', 'Npatch',
    'AresPhobos', 'AresNpatch', 'PhobosNpatch', 'AresPhobosNpatch',
    'VeraX', 'AresVeraX', 'PhobosVeraX', 'NpatchVeraX',
    'AresPhobosVeraX', 'AresNpatchVeraX', 'PhobosNpatchVeraX', 'AresPhobosNpatchVeraX',
)
COMPAT_TEXT = {
    'Retail': '原版规则（无扩展平台）',
    'Ares': 'Ares',
    'Phobos': 'Phobos',
    'Npatch': 'NPatch',
    'AresPhobos': 'Ares + Phobos',
    'AresNpatch': 'Ares + NPatch',
    'PhobosNpatch': 'Phobos + NPatch',
    'AresPhobosNpatch': 'Ares + Phobos + NPatch',
    'VeraX': 'VeraX',
    'AresVeraX': 'Ares + VeraX',
    'PhobosVeraX': 'Phobos + VeraX',
    'NpatchVeraX': 'NPatch + VeraX',
    'AresPhobosVeraX': 'Ares + Phobos + VeraX',
    'AresNpatchVeraX': 'Ares + NPatch + VeraX',
    'PhobosNpatchVeraX': 'Phobos + NPatch + VeraX',
    'AresPhobosNpatchVeraX': 'Ares + Phobos + NPatch + VeraX',
}

# 信封里最长的两个 String 也不该超过这个数（description / map_name 都是人写的短名）
_MAX_STRING = 4096


class VeraFormatError(Exception):
    """VERA20K 存档信封读不出来 —— 消息直接可以给玩家看。"""


def _u32(b, o):
    return struct.unpack_from('<I', b, o)[0]


def _u64(b, o):
    return struct.unpack_from('<Q', b, o)[0]


def _string(b, o, what):
    if o + 8 > len(b):
        raise VeraFormatError('存档在「%s」处提前结束（文件被截断？）' % what)
    n = _u64(b, o)
    o += 8
    if n > _MAX_STRING:
        raise VeraFormatError('「%s」长度异常（%d 字节）—— 这多半不是 VERA20K 存档' % (what, n))
    if o + n > len(b):
        raise VeraFormatError('存档在「%s」处提前结束（要 %d 字节，只剩 %d）'
                              % (what, n, len(b) - o))
    try:
        s = b[o:o + n].decode('utf-8')
    except UnicodeDecodeError:
        raise VeraFormatError('「%s」不是合法 UTF-8 —— 这多半不是 VERA20K 存档' % what)
    return s, o + n


def is_vera(raw_or_path):
    """只判 magic（8 字节），给列表扫描用 —— 不读整个文件。"""
    try:
        if isinstance(raw_or_path, (bytes, bytearray)):
            return bytes(raw_or_path[:8]) == MAGIC
        with open(raw_or_path, 'rb') as f:
            return f.read(8) == MAGIC
    except OSError:
        return False


def envelope(raw):
    """解析信封 → dict。`raw` 是整个文件的 bytes（只用到头部几十字节）。"""
    if len(raw) < 8 or bytes(raw[:8]) != MAGIC:
        raise VeraFormatError('不是 VERA20K 存档（文件头不是 VERA20K\\0）')
    if len(raw) < 16:
        raise VeraFormatError('存档在信封开头就结束了（文件被截断？）')
    env = {'magic': MAGIC,
           'envelope_version': _u32(raw, 8),
           'layout': _u32(raw, 12)}
    if env['envelope_version'] != ENVELOPE_VERSION:
        # 版本 1 的信封字段更少，这里不硬解 —— 直接把结论告诉玩家
        raise VeraFormatError(
            '这个存档是 VERA20K 信封版本 %d，本工具只认版本 %d（旧版信封字段不同）'
            % (env['envelope_version'], ENVELOPE_VERSION))
    o = 16
    env['description'], o = _string(raw, o, '存档描述')
    if o + 32 > len(raw):
        raise VeraFormatError('存档在哈希/帧号处提前结束（文件被截断？）')
    env['map_hash'] = _u64(raw, o)
    env['rules_hash'] = _u64(raw, o + 8)
    # ★偏移记下来：改类型表后要把 rules_hash 置 0（见 vera_edit.set_rules_hash）
    env['rules_off'] = o + 8
    env['tick'] = _u64(raw, o + 16)
    env['save_timestamp'] = _u64(raw, o + 24)
    o += 32
    env['map_name'], o = _string(raw, o, '地图名')
    if o + 4 > len(raw):
        raise VeraFormatError('存档在「兼容标记」处提前结束（文件被截断？）')
    env['compatibility'] = _u32(raw, o)
    o += 4
    env['header_len'] = o
    env['size'] = len(raw)
    env['body_len'] = len(raw) - o
    return env


def probe(path):
    """给 SaveDoc 用：是 VERA20K 档就返回解析结果，否则 None（不抛异常）。

    ★只读头部 264 字节 —— 列表扫描时每个档都要摸一遍，大档 85MB 不能整个读。
      所以 `size / body_len` 用 `os.path.getsize()` 补真值，别用已读长度。
      信封读坏（被截断、版本不符）时抛 `VeraFormatError`，由调用方翻成人话。
    """
    try:
        with open(path, 'rb') as f:
            head = f.read(8)
            if head != MAGIC:
                return None
            rest = f.read(256)          # 信封最长几十字节，256 足够
        env = envelope(head + rest)
        env['size'] = os.path.getsize(path)
        env['body_len'] = env['size'] - env['header_len']
        return env
    except OSError:
        return None


def compat_name(code):
    return COMPAT_NAMES[code] if 0 <= code < len(COMPAT_NAMES) else '未知(%d)' % code


def compat_text(code):
    name = compat_name(code)
    return COMPAT_TEXT.get(name, name)


def timestamp_text(ts):
    if not ts:
        return '-'
    try:
        return datetime.datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M:%S')
    except (OverflowError, OSError, ValueError):
        return str(ts)


def layout_note(layout):
    """一句话说明 layout 指纹意味着什么（别让玩家以为 0xB3B99F82 是版本号）。"""
    return ('layout 0x%08X —— 写入方引擎的「类型表指纹」(sha256(类型描述)[0:4] | 0x80000000)。'
            '引擎只读得进指纹相同的档：换引擎版本、换改动过 ini 的 mod，老档都会直接拒载。'
            % layout)


def info_dict(env):
    """给 SaveDoc.info / 列表列用的键值（键名沿用西木档那套，少改界面）。"""
    return {
        '格式': 'VERA20K（bincode 1）',
        '任务名': env['map_name'],
        '存档名': env['description'],
        '地图': env['map_name'],
        '时间': timestamp_text(env['save_timestamp']),
        '金钱': '-',
        '金钱字段': '-',
        '帧号': env['tick'],
        'layout': '0x%08X' % env['layout'],
        '规则': compat_text(env['compatibility']),
        '大小': fmt_size(env['size']),
    }


def fmt_size(n):
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return ('%d %s' % (n, unit)) if unit == 'B' else ('%.1f %s' % (n, unit))
        n /= 1024.0


def _schema_status(layout):
    """类型表有没有收录 —— 报告里那一行（失败不能拖垮整个报告）。"""
    try:
        import vera_schema
        return vera_schema.status_text(layout)
    except Exception:
        return '未知（类型表模块不可用）'


def report(env, path=''):
    """给人看的整段报告（只读窗口 / CLI `--vera-info` 共用）。"""
    lines = [
        '格式        VERA20K 存档（信封 v%d，正文 bincode 1）' % env['envelope_version'],
        '文件        %s' % (path or '-'),
        '大小        %s（%d 字节，其中正文 %s）'
        % (fmt_size(env['size']), env['size'], fmt_size(env['body_len'])),
        '',
        '存档名      %s' % env['description'],
        '地图        %s' % env['map_name'],
        '存档时间    %s' % timestamp_text(env['save_timestamp']),
        '模拟帧号    %d' % env['tick'],
        '规则兼容    %s（判别值 %d）' % (compat_text(env['compatibility']), env['compatibility']),
        '地图哈希    0x%016X' % env['map_hash'],
        '规则哈希    0x%016X' % env['rules_hash'],
        '',
        layout_note(env['layout']),
        '类型表      %s' % _schema_status(env['layout']),
        '',
    ]
    if _schema_found(env['layout']):
        lines += [
            '能改        阵营金钱；对象（血量/所属/位置/朝向/任务/精英/冻结/批量/克隆/删除）；'
            '存档名；',
            '            触发（启用/事件动作/路径点/复刻/删除/新建标签/换主触发）；'
            '武器槽；可见区域。',
            '            界面 8 个页签都能用（含地图视图），CLI 走 `--vera-*` 各条。',
            '还没做      地图尺寸（要重建三套网格）、Ares 19+ 武器槽、援军/赠送、单元标记。',
            '别碰        layout 指纹 / 地图名 / map_hash：载入时逐项比对，改了就进不去。',
            '            改存档里的「规则」（武器/数值）时要把信封 rules_hash 置 0，',
            '            工具已经自动处理（`vera_edit.set_rules_hash`），别手改那两个字节。',
        ]
    else:
        lines += [
            '只能看      这份档的类型表还没收录，正文无法定位。',
            '怎么做      用写入方那个构建跑 `snapshot-layout --describe`，',
            '            把输出存成 .txt 放进 %LOCALAPPDATA%\\RA2SED_cache\\vera_schema\\。',
        ]
    return '\n'.join(lines)


def _schema_found(layout):
    try:
        import vera_schema
        return vera_schema.find(layout) is not None
    except Exception:
        return False


def report_path(path):
    """便利函数：给 CLI 用，返回报告文本；不是 VERA 档抛 VeraFormatError。"""
    with open(path, 'rb') as f:
        raw = f.read()
    return report(envelope(raw), path)


def save_dir_of(path):
    return os.path.dirname(os.path.abspath(path))
