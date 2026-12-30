# -*- coding: utf-8 -*-
"""自检：地图/模型渲染 VFS 能读到存档目录的散装模型与地形贴图（2026-12-30）

背景：玩家存档在 D:\\YURI（散装 CGMIAM07.shp、SAKURA.URB 与散装 artmd.ini 都在旁边），
界面「游戏目录」却停在 E:\\YURI ⇒ 只查 gdir 会漏掉散装资源，树变绿点、建筑无贴图。
修复：GameVfs(game_dir, extra_dirs=[存档目录]) —— extra_dirs 的散文件优先于 game_dir。

不依赖本机特定目录（用临时目录造假 ini 验证优先级）；D:\\YURI 样本在时追加真实断言。
"""
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, 'core'))

import tile_render as tr  # noqa: E402

passed = failed = skipped = 0


def ck(cond, msg):
    global passed, failed
    if cond:
        passed += 1
        print('  [PASS] %s' % msg)
    else:
        failed += 1
        print('  [FAIL] %s' % msg)


def main():
    global skipped
    tmp = tempfile.mkdtemp(prefix='ra2_loose_vfs_')
    try:
        d_game = os.path.join(tmp, 'game_other')
        d_sav = os.path.join(tmp, 'sav_game')
        os.makedirs(d_game)
        os.makedirs(d_sav)
        # 两边都有同名散装 artmd.ini，但只有存档目录那份定义了 SAKURA（剧场版）
        with open(os.path.join(d_game, 'artmd.ini'), 'w') as f:
            f.write('[OTHER]\nImage=OTHER\n')
        with open(os.path.join(d_sav, 'artmd.ini'), 'w') as f:
            f.write('[SAKURA]\nTheater=yes\n')
        # 散装模型 / 剧场扩展名地形贴图（内容伪装成 shp 头即可测 read）
        with open(os.path.join(d_game, 'CGMIAM07.shp'), 'wb') as f:
            f.write(b'OLD_GAME_DIR')
        with open(os.path.join(d_sav, 'CGMIAM07.shp'), 'wb') as f:
            f.write(b'SAV_DIR_BODY')
        with open(os.path.join(d_sav, 'SAKURA.URB'), 'wb') as f:
            f.write(b'SAKURA_UBN_SHP')

        vfs = tr.GameVfs(d_game, extra_dirs=[d_sav])
        ck((vfs.read('artmd.ini') or b'').startswith(b'[SAKURA]'),
           'extra_dirs（存档目录）的散装 artmd.ini 优先于 game_dir')
        ck(vfs.read('CGMIAM07.shp') == b'SAV_DIR_BODY',
           '同名散装模型优先取存档目录的版本')
        ck(vfs.read('sakura.urb') == b'SAKURA_UBN_SHP',
           '剧场扩展名散装贴图（.URB，大小写不敏感）能从存档目录读到')
        ck(vfs.read('missing.shp') is None, '不存在的文件返回 None 不报错')

        # 存档目录与游戏目录相同时去重，不重复扫描
        vfs_same = tr.GameVfs(d_sav, extra_dirs=[d_sav])
        ck(vfs_same._search_dirs == [os.path.normcase(os.path.normpath(d_sav))],
           'extra_dirs 与 game_dir 相同时去重')

        # 真实玩家样本（缺样本按项目铁律 SKIP 不 FAIL）
        sav = r'D:\YURI\SAVE0029.SAV'
        if os.path.isfile(sav) and os.path.isfile(r'D:\YURI\CGMIAM07.shp'):
            vfs_r = tr.GameVfs(r'E:\YURI', extra_dirs=[r'D:\YURI'])
            art = tr._vfs_ini(vfs_r, 'artmd.ini')
            tdef = tr._theater_def('NEWURBAN')
            s_sak = tr._sprite_of(vfs_r, tdef, 'SAKURA', art.get('sakura') or {})
            a_cg = art.get('cgmiam07') or {}
            s_cg = tr._sprite_of(vfs_r, tdef, a_cg.get('image') or 'CGMIAM07', a_cg)
            ck(bool(s_sak and s_sak['frames'] and s_sak['frames'][0] is not None),
               '真实样本：错配 gdir=E:\\YURI 时仍解出 SAKURA 樱花树贴图')
            ck(bool(s_cg and s_cg['frames'] and s_cg['frames'][0] is not None),
               '真实样本：错配 gdir=E:\\YURI 时仍解出 CGMIAM07 别墅贴图')
        else:
            skipped += 1
            print('  [SKIP] D:\\YURI 真实样本不在本机，跳过样本断言')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print('\n结果：PASS %d / FAIL %d / SKIP %d' % (passed, failed, skipped))
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
