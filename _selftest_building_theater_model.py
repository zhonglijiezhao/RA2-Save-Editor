# -*- coding: utf-8 -*-
"""自检：建筑主体 SHP 的剧场字母替换（船厂雪地模型修复，2026-12-27）。

玩家报：新城市剧场地图里的船厂显示雪地模型。
根因（gamemd `BuildingTypeClass::LoadVisualAssets @0x0045F230` →
`FUN_005F96B0` / `FUN_005F9710`，vera20k `rules/art_data.rs::building_shp_names`
同口径）：
  · 建筑主体 SHP **不看 `NewTheater=`**：名字前两字符 ∈ `[GNCY][AT]` ⇒ 第 2 字母
    换成当前剧场字母（T/A/U/D/N/L），找不到退回 G（通用版），扩展名都是 `.SHP`。
  · 船厂 `YAYARD/NAYARD/GAYARD` 的 art 段没写 NewTheater，原名第 2 字母 `A`
    恰是雪地版 ⇒ 旧逻辑直接取 `YAYARD.SHP` = 雪地外观；新城市应 `YNYARD`(无) →
    `YGYARD.SHP`（通用版）。

依赖 E:/YURI 游戏目录；缺样本跳过不 FAIL。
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
PASS, FAIL = [], []


def ck(cond, msg):
    (PASS if cond else FAIL).append(msg)
    print('  [%s] %s' % ('PASS' if cond else 'FAIL', msg))


def main():
    if not os.path.isdir(GAME):
        print('[SKIP] 游戏目录不存在：%s' % GAME)
        return

    vfs = tr.GameVfs(GAME)
    art = tr._vfs_ini(vfs, 'artmd.ini')
    rules = tr._vfs_ini(vfs, 'rulesmd.ini')
    TD = tr.THEATER_DEFS

    print('① _building_body_candidates：gamemd building_shp_names 规则')
    ck(tr._building_body_candidates('YAYARD', TD['NEWURBAN'])
       == ['YNYARD.shp', 'YGYARD.shp'],
       '新城市 YAYARD → [YNYARD.shp, YGYARD.shp]（先剧场字母 N，再 G 回退）')
    ck(tr._building_body_candidates('YAYARD', TD['SNOW'])
       == ['YAYARD.shp', 'YGYARD.shp'],
       '雪地 YAYARD → [YAYARD.shp, YGYARD.shp]（第 2 字母 A 本就是雪地版）')
    ck(tr._building_body_candidates('YAYARD', TD['TEMPERATE'])
       == ['YTYARD.shp', 'YGYARD.shp'],
       '温带 YAYARD → [YTYARD.shp, YGYARD.shp]')
    ck(tr._building_body_candidates('ABC123', TD['NEWURBAN'])
       == ['ABC123.shp', 'AGC123.shp'],
       '非 [GNCY][AT] 名字不换剧场字母（只试原名 + G 回退）')

    print('② 素材：YAYARD.SHP（雪地 A）与 YGYARD.SHP（通用 G）都存在且内容不同')
    a_raw = vfs.read('YAYARD.SHP')
    g_raw = vfs.read('YGYARD.SHP')
    ck(bool(a_raw) and bool(g_raw) and len(a_raw) != len(g_raw),
       'YAYARD.SHP=%s B / YGYARD.SHP=%s B（不同文件）'
       % (len(a_raw or b''), len(g_raw or b'')))

    print('③ 主体解析：船厂在新城市取通用版，雪地仍取雪地版')
    t_new, t_snow = TD['NEWURBAN'], TD['SNOW']
    for nm in ('YAYARD', 'NAYARD', 'GAYARD'):
        asec = art.get(nm.lower()) or {}
        s_new = tr._building_body_sprite(vfs, t_new, nm, asec)
        s_g = tr._vfs_shp(vfs, nm[0] + 'GYARD.SHP')
        ck(s_new is not None and s_new is s_g,
           '%s 新城市 → %sGYARD.SHP（通用版，非雪地 %s.SHP）'
           % (nm, nm[0], nm))
    s_snow = tr._building_body_sprite(vfs, t_snow, 'YAYARD', art.get('yayard') or {})
    s_a = tr._vfs_shp(vfs, 'YAYARD.SHP')
    ck(s_snow is not None and s_snow is s_a,
       'YAYARD 雪地 → YAYARD.SHP（雪地版不变）')

    print('④ 其它同规则建筑 / 动画部件不被误改')
    s_ca = tr._building_body_sprite(vfs, t_new, 'CACUFGL', art.get('cacufgl') or {})
    ck(s_ca is tr._vfs_shp(vfs, 'CNCUFGL.SHP'),
       '无 NewTheater 的平民旗帜 CACUFGL 新城市 → CNCUFGL.SHP（新城市专属版，旧取 CACUFGL 雪地版）')
    s_gt = tr._building_body_sprite(vfs, TD['TEMPERATE'], 'GTGCAN', art.get('gtgcan') or {})
    ck(s_gt is tr._vfs_shp(vfs, 'GGGCAN.SHP'),
       'GTGCAN 温带 → GGGCAN.SHP（NewTheater 名字第 2 字母==剧场字母时旧逻辑漏 G 回退）')
    s_a2 = tr._sprite_of(vfs, t_new, 'YAYARD_A', art.get('yayard_a') or {})
    ck(s_a2 is tr._vfs_shp(vfs, 'YGYARD_A.SHP'),
       '_sprite_of(YAYARD_A, NewTheater=yes) 仍走原逻辑 → YGYARD_A.SHP（行为未变）')

    print('⑤ 端到端：render_true_map 新城市建筑分支确实用 YGYARD')
    called = []
    orig = tr._building_body_sprite

    def spy(vfs_, tdef_, img, art_sec):
        s = orig(vfs_, tdef_, img, art_sec)
        called.append((img, s))
        return s

    tr._building_body_sprite = spy
    try:
        mp = {'terrain': {(5, 5): (0, 0, 0)}, 'theater': 'NEWURBAN',
              'size': (1, 1), 'decl_size': None}
        w, h, buf, meta = tr.render_true_map(
            GAME, '', vfs=vfs, mp=mp, draw_overlays=False, draw_trees=False,
            units=[], buildings=[{'x': 5, 'y': 5, 'type': 'YAYARD',
                                  'house': 'YuriCountry'}],
            draw_entities=True)
    finally:
        tr._building_body_sprite = orig
    hit = [s for img, s in called
           if img == 'YAYARD' and s is tr._vfs_shp(vfs, 'YGYARD.SHP')]
    ck(bool(hit), 'render_true_map → 建筑分支用 YGYARD.SHP（调用记录 %d 次）' % len(called))
    ck(meta.get('blds') == 1 and meta.get('bfb') == [],
       '船厂成功入画：blds=1 / bfb=[]（实际 %s / %s）'
       % (meta.get('blds'), meta.get('bfb')))

    print('结果：%d 通过 / %d 失败' % (len(PASS), len(FAIL)))


if __name__ == '__main__':
    main()
    sys.exit(1 if FAIL else 0)
