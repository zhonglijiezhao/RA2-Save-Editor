# -*- coding: utf-8 -*-
"""一键打包 RA2 存档编辑器（★这是唯一的打包入口，别的写法都容易踩坑）。

用法：
    D:/py/python.exe build_work/build.py            # 版本号自动 +1（读 _LAST_BUILD.txt）
    D:/py/python.exe build_work/build.py --p 180    # 指定版本号
    D:/py/python.exe build_work/build.py --check    # 只校验现有 build_dist 是否完整

为什么要这个脚本（2026-10-24 §227，玩家实测踩过的坑）：
  · **workpath 必须在命令行给**（`--workpath build_work/_work`）。
    不给就会落在 `<项目>/build/<spec名>/`，那里有个**同名 exe**（半成品，缺
    `_internal\\python313.dll`）——玩家在资源管理器里翻到、双击 ⇒
    "Failed to load Python DLL ... python313.dll"。已有玩家中招。
  · **distpath 每次必须是全新目录**（旧目录上千文件会触发批量删除拦截）。
  · spec 里必须用绝对路径（否则打出"启动即 ModuleNotFoundError"的坏 exe）。
  · 打完后校验 `_internal/python313.dll` 存在、exe 大小合理，再拷进 build_dist。
"""
import os
import re
import shutil
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))          # <项目>/build_work
ROOT = os.path.dirname(HERE)                                # <项目>
SPEC = os.path.join(HERE, 'RA2存档编辑器.spec')
WORK = os.path.join(HERE, '_work')
DIST_INNER = os.path.join(ROOT, 'build_dist', 'RA2存档编辑器')
PY = sys.executable
KEEP_DISTS = 3          # 只保留最近 N 个 build_dist_p*（见 prune_dists）


def _last_version():
    p = os.path.join(HERE, '_LAST_BUILD.txt')
    try:
        return int(open(p, encoding='utf-8').read().strip().split('=')[1])
    except Exception:
        return 179


def _save_version(n):
    try:
        with open(os.path.join(HERE, '_LAST_BUILD.txt'), 'w', encoding='utf-8') as f:
            f.write('p=%d\n' % n)
    except Exception:
        pass


def prune_dists(keep=KEEP_DISTS, dry=False):
    """删掉旧的 `build_dist_p*`，只留最近 keep 个（按版本号排，不看 mtime）。

    ★2026-10-28（审查 P4-17）：每个 onedir 产物约 45MB，历史累积到 111 个 = 3.5GB，
      而它们唯一的价值是"回滚到某一版"——源码在 git 里，随时能重打。
      留最近 3 个足够应付"刚发的这版和上两版对比"。

    只认 `build_dist_p<数字>` 这种名字：`build_dist`（部署目录）、
    `build_dist_old_*`、`build_dist_new` 一律不碰（它们不在自动清理范围里）。
    """
    items = []
    for n in os.listdir(ROOT):
        m = re.match(r'^build_dist_p(\d+)$', n)
        p = os.path.join(ROOT, n)
        if m and os.path.isdir(p):
            items.append((int(m.group(1)), n, p))
    items.sort(reverse=True)
    old = items[keep:]
    if not old:
        print('  构建目录已经是干净的（共 %d 个，保留 %d）' % (len(items), keep))
        return 0
    total = 0
    for ver, n, p in old:
        try:
            sz = sum(os.path.getsize(os.path.join(dp, f))
                     for dp, _dn, fs in os.walk(p) for f in fs)
        except Exception:
            sz = 0
        total += sz
        if dry:
            print('  [dry] 将删除 %-22s %6.0f MB' % (n, sz / 1048576.0))
            continue
        shutil.rmtree(p, ignore_errors=True)
        left = os.path.isdir(p)
        print('  [clean] %-22s %6.0f MB  %s' % (n, sz / 1048576.0,
                                                '（删不掉，可能被占用）' if left else ''))
    print('  %s %d 个旧目录，约 %.1f GB'
          % ('待删' if dry else '已删', len(old), total / 1073741824.0))
    return 0


VERINFO = os.path.join(HERE, '_version_info.txt')

VERINFO_TMPL = """# -*- coding: utf-8 -*-
# 自动生成（build.py），别手改 —— 版本号跟着 --p 走。
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=%(v4s)s, prodvers=%(v4s)s,
    mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([
      StringTable('080404b0', [
        StringStruct('FileDescription', 'RA2 / 尤里的复仇 存档编辑器'),
        StringStruct('FileVersion', '%(fv)s'),
        StringStruct('InternalName', 'RA2SaveEditor'),
        StringStruct('OriginalFilename', 'RA2存档编辑器.exe'),
        StringStruct('ProductName', 'RA2 存档编辑器'),
        StringStruct('ProductVersion', '%(ver)s')])]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])
  ]
)
"""


APPVER = os.path.join(ROOT, 'core', 'app_version.py')

APPVER_TMPL = '''# -*- coding: utf-8 -*-
"""版本信息 —— 界面头部显示的版本号来自这里（★自动生成，别手改）。"""
SEMVER = '@@SEMVER@@'
BUILD = @@BUILD@@

REPO = 'https://github.com/zhonglijiezhao/RA2-Save-Editor'
REPO_SHORT = 'zhonglijiezhao/RA2-Save-Editor'
ISSUES = REPO + '/issues'


def version_text():
    try:
        b = int(BUILD)
    except Exception:
        b = 0
    if b > 0:
        return 'v%s · p%d' % (SEMVER, b)
    return 'v%s' % SEMVER
'''


def _current_semver(default='0.0.0'):
    """读 `core/app_version.py` 里**现有**的 SEMVER —— 打包没给 `--ver` 时就用它。

    ★2026-11-07（玩家：「推送」时发现界面版本倒退成 1.4.0）：原来 `main()` 里缺省是
      **硬编码 '1.4.0'**，于是「忘了传 --ver 的打包」会把 SEMVER 从 1.7.5 直接冲回 1.4.0
      （p361 → p371 就是这么坏的：构建号前进了，版本号反而倒退）。
      缺省语义应该是"只刷构建号，不动版本号"，所以缺省值必须**读当前值**，
      而不是钉死某个历史版本。
    """
    try:
        s = open(APPVER, encoding='utf-8').read()
        m = re.search(r"(?m)^SEMVER\s*=\s*['\"]([^'\"]+)['\"]", s)
        if m:
            return m.group(1)
    except Exception:
        pass
    return default


def write_app_version(ver, semver=None):
    """把 `core/app_version.py` 的 SEMVER / BUILD 刷成本次打包的值 → 路径。

    ★2026-10-29（玩家要求「主页面加版本号」）：界面要显示版本，就得有个**程序自己能读**
      的来源。exe 属性里那份只有玩家手动翻才看得到，还常常被 SmartScreen 挡住。
      这里只改前两行赋值，`REPO` 等手维护的内容原样保留（用正则换行，不整文件覆盖）。
    """
    try:
        v = int(ver)
    except Exception:
        v = 0
    if not semver:
        semver = _current_semver()
    try:
        s = open(APPVER, encoding='utf-8').read()
    except Exception:
        s = None
    if s:
        new = re.sub(r'(?m)^SEMVER\s*=\s*.*$', "SEMVER = '%s'" % semver, s, count=1)
        new = re.sub(r'(?m)^BUILD\s*=\s*.*$', 'BUILD = %d' % v, new, count=1)
        if new != s:
            with open(APPVER, 'w', encoding='utf-8', newline='') as f:
                f.write(new)
        return APPVER
    txt = APPVER_TMPL.replace('@@SEMVER@@', semver).replace('@@BUILD@@', str(v))
    with open(APPVER, 'w', encoding='utf-8', newline='') as f:
        f.write(txt)
    return APPVER


def write_version_info(ver, semver=None):
    """写 `_version_info.txt`（PyInstaller 版本资源）→ 路径。

    ★2026-10-28：以前 exe 的"属性→详细信息"全是空的 —— 玩家报 bug 时说不出
      用的是哪一版，只能靠 zip 文件名猜。

    两套号，都有用：
      · 产品版本 `semver`（1.4.0）—— 玩家认这个
      · 文件版本 1.4.0.<p>（1.4.0.257）—— 同一版本号下重打包也能区分
    """
    try:
        v = int(ver)
    except Exception:
        v = 0
    if not semver:
        semver = _current_semver()
    try:
        a, b, c = (list(map(int, str(semver).split('.'))) + [0, 0, 0])[:3]
    except Exception:
        a, b, c = 1, 4, 0
    v4 = (a, b, c, v % 65536)
    txt = VERINFO_TMPL % {'v4s': repr(v4), 'ver': semver,
                          'fv': '%d.%d.%d.%d' % v4}
    with open(VERINFO, 'w', encoding='utf-8') as f:
        f.write(txt)
    return VERINFO


def check(dist_inner=DIST_INNER):
    """校验一个 onedir 产物是否完整（有 exe + _internal/python31x.dll）。"""
    exe = os.path.join(dist_inner, 'RA2存档编辑器.exe')
    if not os.path.isfile(exe):
        return False, '缺 exe：%s' % exe
    internal = os.path.join(dist_inner, '_internal')
    if not os.path.isdir(internal):
        return False, '缺 _internal 目录（这是构建中间产物，不是正式产物）'
    dlls = [f for f in os.listdir(internal) if f.lower().startswith('python3') and f.endswith('.dll')]
    if not dlls:
        return False, '_internal 里没有 python3xx.dll ⇒ exe 一启动就会 Failed to load Python DLL'
    sz = os.path.getsize(exe)
    if sz < 1_500_000:
        return False, 'exe 只有 %d 字节，太小（正常约 3MB）' % sz
    # ★P0-3（2026-12-30）：swizzle_slots.json 必须随包发布（p532/p534 曾因漏带导致单指针引用检测完全失效）
    swz = os.path.join(internal, 'swizzle_slots.json')
    if not os.path.isfile(swz):
        return False, '缺 _internal/swizzle_slots.json（删对象 Swizzle 引用检测必用）'
    try:
        import json as _json
        _d = _json.load(open(swz, encoding='utf-8'))
        for _c in ('TActionClass', 'TEventClass', 'TaskForceClass'):
            if not (_d.get(_c) and _d[_c].get('offs')):
                return False, '_internal/swizzle_slots.json 缺 %s 的有效槽位' % _c
    except Exception as e:
        return False, '_internal/swizzle_slots.json 解析失败：%s' % e
    return True, 'OK：%s（%d 字节），_internal 里 %s' % (os.path.basename(exe), sz, dlls[0])


def main():
    args = sys.argv[1:]
    qt_mode = '--qt' in args            # ★2027-01-02：--qt 打 qt_ui_preview.py，独立输出不覆盖 tkinter 的 build_dist
    spec_path = os.path.join(HERE, 'RA2存档编辑器-Qt.spec') if qt_mode else SPEC
    dist_inner_target = (os.path.join(ROOT, 'build_dist_qt', 'RA2存档编辑器') if qt_mode else DIST_INNER)
    semver = _current_semver()          # ★缺省沿用当前版本号，只前进构建号（见 _current_semver）
    if '--ver' in args:
        try:
            semver = args[args.index('--ver') + 1]
        except Exception:
            print('--ver 后面要跟版本号（如 %s）' % semver); return 2
    if '--clean' in args:
        print('清理旧构建目录（保留最近 %d 个 build_dist_p*）' % KEEP_DISTS)
        return prune_dists(dry=('--dry' in args))
    if '--check' in args:
        ok, msg = check()
        print(('[OK]   ' if ok else '[FAIL] ') + msg)
        return 0 if ok else 1
    ver = None
    if '--p' in args:
        try:
            ver = int(args[args.index('--p') + 1])
        except Exception:
            print('--p 后面要跟数字'); return 2
    if ver is None:
        ver = _last_version() + 1
    dist = os.path.join(ROOT, ('build_dist_qt_p%d' if qt_mode else 'build_dist_p%d') % ver)
    print('=== 打包 p%d%s ===' % (ver, '（Qt 版）' if qt_mode else ''))
    print('  spec   : %s' % spec_path)
    print('  workpath: %s' % WORK)
    print('  distpath: %s' % dist)
    if os.path.isdir(dist):
        print('  ⚠ distpath 已存在（旧目录上千文件会触发批量删除拦截）⇒ 换版本号或先手动删')
        return 3
    try:
        print('  版本资源: 产品 %s / 文件 %s.p%d' % (semver, semver, ver))
        write_version_info(ver, semver)
        write_app_version(ver, semver)      # → 界面头部显示的版本号
    except Exception as e:
        print('  ⚠ 版本资源生成失败（不影响打包）：%s' % e)
    cmd = [PY, '-m', 'PyInstaller', spec_path, '--noconfirm',
           '--workpath', WORK, '--distpath', dist]
    log = os.path.join(ROOT, '_build_p%d.log' % ver)
    env = dict(os.environ)
    if qt_mode:
        # ★2027-01-02 Qt 瘦身：PyInstaller 的 bindepend 会顺着 PATH 找 DLL 依赖。
        #   本机 PATH 里混着 PortableGit 的 mingw64\bin 和 JDK bin，曾导致：
        #     · libcrypto-3-x64.dll / libssl-3-x64.dll 从 PortableGit 目录被抓进包（6.5 MB 冗余）；
        #     · ucrtbase.dll / api-ms-win-*.dll 从 JDK 目录解析。
        #   Qt 打包时把这些非系统开发目录从 PATH 剔除（不影响 shell 本身调用 git/python）。
        clean_path = []
        removed_path = []
        for p in env.get('PATH', '').split(os.pathsep):
            if not p:
                continue
            pl = p.lower()
            if ('portablegit' in pl) or ('\\jdk\\' in pl) or ('/jdk/' in pl):
                removed_path.append(p)
                continue
            clean_path.append(p)
        env['PATH'] = os.pathsep.join(clean_path)
        # 清掉 Qt 分析的 work 缓存目录，确保 spec 改动（excludes/白名单）完全生效
        qt_work = os.path.join(WORK, 'RA2存档编辑器-Qt')
        if os.path.isdir(qt_work):
            shutil.rmtree(qt_work, ignore_errors=True)
        print('  [Qt瘦身] 已从打包 PATH 移除 %d 个 Git/JDK 目录，避免误抓外部 OpenSSL' % len(removed_path))
        for rp in removed_path:
            print('    - %s' % rp)
    with open(log, 'wb') as f:
        rc = subprocess.call(cmd, cwd=ROOT, env=env, stdout=f, stderr=subprocess.STDOUT)
    if rc != 0:
        print('  ✗ PyInstaller 失败（rc=%d），看日志：%s' % (rc, log))
        return rc
    src = os.path.join(dist, 'RA2存档编辑器')
    ok, msg = check(src)
    print(('  [OK]   ' if ok else 'FAIL') + msg)
    if not ok:
        return 4
    if not os.path.isdir(dist_inner_target):
        if qt_mode:
            os.makedirs(dist_inner_target, exist_ok=True)
        else:
            print('  ✗ 找不到 build_dist/RA2存档编辑器（部署目录）'); return 5
    try:
        if qt_mode and os.path.isdir(os.path.join(dist_inner_target, '_internal')):
            # ★2027-01-02：copytree(dirs_exist_ok=True) 只增不删。Qt 瘦身或 Qt 版本升级后，
            #   旧部署目录 _internal 里淘汰掉的 DLL 会残留，导致"打包小了、部署目录还是 124MB"。
            #   先整体删掉旧 _internal 再拷入；玩家数据在根目录（unit_signatures.json 等）不受影响。
            print('  清理部署目录旧 _internal（防止已淘汰 DLL 残留）...')
            shutil.rmtree(os.path.join(dist_inner_target, '_internal'))
        shutil.copytree(src, dist_inner_target, dirs_exist_ok=True)
    except Exception as e:
        print('  ✗ 拷贝到部署目录失败：%s' % str(e)[:120])
        print('    ★最常见原因：**编辑器正开着**（exe/dll 被占用）⇒ 关掉窗口再重跑。')
        print('    产物在：%s（完整，可直接双击）' % src)
        _save_version(ver)
        return 7
    ok2, msg2 = check(dist_inner_target)
    print(('  [OK]   已部署到 %s：' % dist_inner_target if ok2 else '  [FAIL] 部署后校验失败：') + msg2)
    # 预置型号签名主库同步到部署目录（直接跑部署目录里的 exe 也有模板库）
    _sig_main = os.path.join(ROOT, 'unit_signatures.json')
    if os.path.isfile(_sig_main):
        try:
            shutil.copy2(_sig_main, os.path.join(dist_inner_target, 'unit_signatures.json'))
        except Exception as e:
            print('  ⚠ 同步 unit_signatures.json 失败：%s' % str(e)[:100])
    _save_version(ver)
    if qt_mode:
        _sz = sum(os.path.getsize(os.path.join(dp, fn))
                  for dp, _dn, fs in os.walk(dist_inner_target) for fn in fs)
        print('  [Qt瘦身] 部署目录总大小：%.1f MB（%s）' % (_sz / 1048576.0, dist_inner_target))
    print('=== 完成 p%d ===' % ver)
    prune_dists()          # ★P4-17：只留最近 3 个，别让磁盘长到几个 GB
    return 0 if ok2 else 6


if __name__ == '__main__':
    sys.exit(main())
