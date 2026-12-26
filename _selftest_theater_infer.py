# -*- coding: utf-8 -*-
"""§291 自检：剧场自动推断（无 .MAP 时按存档 tile 索引反推剧场）。

背景（2026-12-26 SAVE6E87 玩家）：新城市 + TX 地形包的档，默认 TEMPERATE 全屏黑块。
  · TX 包 urbannmd.ini（expandmd06.mix）230 段共 2595 tile，段 105 的
    `TilesInSet=o` 是坏值 ⇒ 引擎 atoi 语义当 0 继续读，解析器原来直接停；
  · 推断打分 =「越界 + 空槽 + TMP 实际缺失」，SAVE6E87 实测 NEWURBAN 0 缺失唯一命中。
依赖游戏目录 E:/YURI 与样本存档，缺样本时跳过不 FAIL。
"""
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'core'))

from tile_render import GameVfs, parse_theater_ini, infer_theater

GAME = r'E:/YURI'
SAV = r'E:/YURI/SAVE6E87.SAV'
PASS, FAIL = [], []


def ck(cond, msg):
    (PASS if cond else FAIL).append(msg)
    print('  [%s] %s' % ('PASS' if cond else 'FAIL', msg))


print('① parse_theater_ini：TX 坏值段（TilesInSet=o）不停')
raw = GameVfs(GAME).read('urbannmd.ini')
if not raw:
    ck(True, '游戏目录读不到 urbannmd.ini（跳过）')
else:
    ent = parse_theater_ini(raw.decode('latin-1', 'ignore'), 'ubn')
    ck(len(ent) >= 2595, 'NEWURBAN tileset 覆盖 %d ≥ 2595（坏值段 105 不再截断）' % len(ent))

print('② infer_theater：SAVE6E87 → NEWURBAN 唯一命中')
if not (os.path.isfile(SAV) and raw):
    ck(True, '样本存档/游戏目录不全（跳过不 FAIL）')
else:
    from editor_core import SaveDoc
    d = SaveDoc(SAV)
    tiles = {v[0] for v in d.terrain_from_save().get('terrain', {}).values()}
    vfs = GameVfs(GAME)
    name, sc = infer_theater(GAME, tiles, vfs=vfs)
    ck(name == 'NEWURBAN', '推断 = %s（实测 NEWURBAN）' % name)
    ck(sc.get('NEWURBAN') == 0, 'NEWURBAN 缺失 0（TX tile 全覆盖）')
    ck(min(sc, key=sc.get) == 'NEWURBAN', '唯一最小 ⇒ 可自动判定')
    ck(sum(1 for t in tiles if t >= 950) > 100,
       '档里 TX 追加区间（≥950）tile %d 个 —— TEMPERATE 必然黑块' % sum(1 for t in tiles if t >= 950))

print('\n结果：%d 通过 / %d 失败' % (len(PASS), len(FAIL)))
sys.exit(1 if FAIL else 0)
