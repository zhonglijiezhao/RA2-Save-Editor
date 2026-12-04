"""VERA20K 类型表（layout description）的发现与指纹校验。

★★ 这是什么
    引擎把「存档正文长什么样」定义成一整棵 Rust 类型树。`snapshot-layout --describe`
    （`src/bin/snapshot-layout.rs`）能把整棵树导成一段**文本 DSL**：

        GameSnapshot
        AcademyTypeRules struct{academy:bool,types:seq<TechnoTypeReference>,...}
        ActionDef struct{kind:i32,target:ActionTarget,params:ActionParams,text:str}
        ...

    而存档信封里的 `layout` 就是**这段文本的指纹**：
        layout = sha256(文本字节)[0:4] 按小端读成 u32，再 | 0x8000_0000

    ⇒ 谁给的 schema 都能离线验真：算出来等于存档里的 layout，就一定是同一棵树。
      验不过的类型表**一个字节都不能用**（bincode 不自描述，错一处后面全错位）。

★★ 为什么按指纹存、而不是写进代码
    引擎每加/删/改一个字段，指纹就变；不同 mod 包、不同本地构建各不相同。
    所以类型表是「跟着构建走的数据」，不是代码：放进下面任一目录，按指纹自动认领。
      ① 环境变量 `VERA20K_SCHEMA_DIR`
      ② `%LOCALAPPDATA%\\RA2SED_cache\\vera_schema`
      ③ 程序目录旁的 `vera_schema`
    文件名随便起（`.txt` 即可），认的是内容算出来的指纹，不是文件名。
"""
import hashlib
import os
import struct


def fingerprint(text):
    """文本 → layout 指纹。`text` 是 bytes 或 str（UTF-8 编码后算）。"""
    if isinstance(text, str):
        text = text.encode('utf-8')
    d = hashlib.sha256(text).digest()
    return struct.unpack('<I', d[:4])[0] | 0x80000000


def schema_dirs():
    out = []
    env = (os.environ.get('VERA20K_SCHEMA_DIR') or '').strip()
    if env:
        out.append(env)
    la = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
    out.append(os.path.join(la, 'RA2SED_cache', 'vera_schema'))
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out.append(os.path.join(here, 'vera_schema'))
    return out


def schema_files():
    """所有候选类型表路径（去重，保持目录顺序）。"""
    seen = set()
    out = []
    for d in schema_dirs():
        if not os.path.isdir(d):
            continue
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            if not n.lower().endswith('.txt'):
                continue
            p = os.path.join(d, n)
            if p in seen or not os.path.isfile(p):
                continue
            seen.add(p)
            out.append(p)
    return out


def load(path):
    """→ (指纹, 文本 str)；文件读不了抛 OSError。"""
    with open(path, 'rb') as f:
        raw = f.read()
    return fingerprint(raw), raw.decode('utf-8', 'replace')


def find(layout):
    """按指纹找类型表 → (路径, 文本) 或 None。"""
    for p in schema_files():
        try:
            fp, text = load(p)
        except OSError:
            continue
        if fp == layout:
            return p, text
    return None


def type_count(text):
    """类型表里的容器（struct/enum）条数 —— 首行是根名，其余每行一个容器。"""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return max(0, len(lines) - 1)


def status_text(layout):
    """给人看的一句话：这个指纹有没有对得上的类型表。"""
    hit = find(layout)
    if hit:
        p, text = hit
        return '已找到（%s，%d 个类型）—— 与存档指纹一致，可用于解析正文' % (
            os.path.basename(p), type_count(text))
    return ('未找到 —— 需要写入方那个构建自己导出（`snapshot-layout --describe`）；'
            '官方版本的类型表读不了它（指纹不同 ⇒ 字段必有一处不一样）')


def list_text():
    """`--vera-schema` 不带参数时列出已收录的类型表。"""
    files = schema_files()
    if not files:
        return ('没有找到任何类型表。\n'
                '把 `snapshot-layout --describe` 的输出存成 .txt 放进：\n  %s\n'
                % '\n  '.join(schema_dirs()))
    lines = ['已收录的类型表（按内容算指纹，文件名不作数）：']
    for p in files:
        try:
            fp, text = load(p)
        except OSError as e:
            lines.append('  × %s（读不了：%s）' % (p, e))
            continue
        lines.append('  0x%08X  %5d 个类型  %s' % (fp, type_count(text), p))
    return '\n'.join(lines)
