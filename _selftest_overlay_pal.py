# -*- coding: utf-8 -*-
"""自检：overlay SHP 的剧场变体与调色板通道（2026-12-26 SAVE6E87 终案）。

定案链（玩家「围墙色盘错误/桥面断裂」三轮排查）：
  · art.ini `NewTheater=yes` ⇒ 文件名第 2 字母按剧场替换：UBN→CNKRMW.SHP
    （isoubn.mix 内，与 CAKRMW 同尺寸不同内容）；非 NewTheater 高桥
    BRIDGE1..4 共用 BRIDGE.UBN（引擎硬编码）。
  · overlay SHP 调色板：NEWURBAN 用 **isolun.pal 内容**（官方全家桶槽位现象，
    8 个安装逐字节一致；isoubn 下墙=黄绿粉斑驳、unitubn 下桥=品红，唯独
    isolun 与游戏内截图逐色吻合）；TMP 仍用 isoubn.pal。
  · _frame_runs 缓存 key 必须带调色板指纹（否则同帧被先渲者锁死颜色）。

依赖 E:/YURI 与 SAVE6E87.SAV；缺样本跳过不 FAIL（铁律 6）。
"""
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'core'))

import tile_render as tr

GAME = r'E:/YURI'
SAV = r'E:/YURI/SAVE6E87.SAV'
OK, FAIL = [], []


def ck(c, msg):
    (OK if c else FAIL).append(msg)
    print('  [%s] %s' % ('PASS' if c else 'FAIL', msg))


def main():
    vfs = tr.GameVfs(GAME)
    tdef = tr.THEATER_DEFS['NEWURBAN']

    print('① NewTheater 变体文件存在性')
    ck(vfs.read('CNKRMW.SHP'), 'CNKRMW.SHP（新城市版墙）存在')
    ck(not vfs.read('CSKRMW.SHP'), 'CSKRMW.SHP 不存在（雪地=原名 CAKRMW）')
    ck(vfs.read('BRIDGE.UBN'), 'BRIDGE.UBN（高桥分剧场文件）存在')

    print('② _sprite_of：NewTheater 第二字母替换 + BRIDGE 特例')
    art = tr._vfs_ini(vfs, 'artmd.ini')
    s_wall = tr._sprite_of(vfs, tdef, 'CAKRMW', art.get('cakrmw') or {})
    ck(s_wall is not None, 'CAKRMW 经 NewTheater 解析出精灵')
    raw_cn = vfs.read('CNKRMW.SHP')
    ck(s_wall and s_wall['frames'][5]['pixels'] == tr.parse_shp(raw_cn)['frames'][5]['pixels'],
       '解析到的帧 = CNKRMW.SHP 内容（不是 CAKRMW）')
    s_brg = tr._sprite_of(vfs, tdef, 'BRIDGE', {})
    ck(s_brg is not None and len(s_brg['frames']) == 36, 'BRIDGE.UBN 解析出 36 帧')

    print('③ 调色板通道：NEWURBAN overlay = isolun.pal')
    ck(tdef['ovl_pal'] == 'isolun.pal', "THEATER_DEFS['NEWURBAN']['ovl_pal'] = isolun.pal")
    ck(tdef['iso_pal'] == 'isoubn.pal', 'TMP 通道保持 isoubn.pal（草地暖色）')
    pal_ovl = tr.parse_pal(vfs.read(tdef['ovl_pal']))
    grey = all(120 <= pal_ovl[i][0] <= 200 and abs(pal_ovl[i][0] - pal_ovl[i][2]) <= 30
               for i in range(104, 111))
    ck(grey, 'isolun 104-110 = 冷灰白系（墙色与游戏一致）')

    print('④ _frame_runs 缓存按调色板区分')
    s = s_brg or s_wall
    fr = s['frames'][5 if s is s_wall else 0]
    pal_a = tr.parse_pal(vfs.read('isoubn.pal'))
    pal_b = tr.parse_pal(vfs.read('isolun.pal'))
    ra = tr._frame_runs(fr, pal_a)
    rb = tr._frame_runs(fr, pal_b)
    ck(ra is not rb, '同一帧双 pal 渲出不同 runs（缓存不再锁死第一套颜色）')

    print('⑤ 端到端：SAVE6E87 渲染 overlay 全命中、墙区浅灰白')
    if not os.path.isfile(SAV):
        ck(True, '样本存档不存在（跳过）')
    else:
        from editor_core import SaveDoc
        d = SaveDoc(SAV)
        mp = d.terrain_from_save('NEWURBAN')
        oc = d.overlay_cells()
        od = d.overlay_data_cells()
        ovl = {xy: (t, od.get(xy, 0)) for xy, t in oc.items()}
        w, h, buf, meta = tr.render_true_map(
            GAME, '', vfs=vfs, scale=1, mp=mp, overlays=ovl,
            terrain_objs=[], draw_overlays=True, draw_trees=False)
        ck(meta['ovl'] > 0 and not meta['ovl_fallback'],
           'overlay %d 格全部渲成贴图（fallback %d）' % (meta['ovl'], len(meta['ovl_fallback'])))
        # 全图 isolun 墙特征色计数（墙/桥浅灰白实证）
        feat = set(pal_ovl[i] for i in range(104, 111))
        n = sum(1 for o in range(0, len(buf) - 3, 3)
                if (buf[o], buf[o + 1], buf[o + 2]) in feat)
        ck(n > 1000, 'isolun 特征色像素 %d > 1000（墙+桥已换通道）' % n)

    print('\n结果：%d 通过 / %d 失败' % (len(OK), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
