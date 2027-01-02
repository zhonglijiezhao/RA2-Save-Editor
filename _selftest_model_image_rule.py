# -*- coding: utf-8 -*-
"""回归自检：模型/art 段解析只认 rules 侧 Image=，忽略 art 段内的 Image= 残留键。

定案依据（2027-01-03 玩家报「276,119 附近三个要塞模型识别错误」）：
  · 知识库 `wiki/concepts/c06-ini键归属与作用域.md` 常见误放清单：art 段内 `Image=` 非通用键、引擎不读；
  · E:\\YURI 与 D:\\Ra2Game412 的 artmd.ini 里 `[BFRT] Image=SREF`（残留），rules 侧无 Image；
    BFRT 正确模型是 `bfrt.vxl`（约 68×70），旧逻辑误画成光棱坦克 `sref.vxl`（54×47）；
  · `CAML` art 残留 Image=JOSH（rules 无 Image，应为 CAML）；`CLNT` art 残留 Image=ARND
    但 rules 侧 `Image=CIVC`（应取 CIVC 段与模型，而非 ARND）；
  · 合法 rules 侧复用不得回退：ATESLA rules Image=GAPRIS、TESLA rules Image=NATSLA、APOC rules Image=MTNK。
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_CORE = os.path.join(_HERE, 'core')
for p in (_HERE, _CORE):
    if p not in sys.path:
        sys.path.insert(0, p)

import tile_render as tr  # noqa: E402

PASS = 0
FAIL = 0


def check(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
        print('  [PASS]', msg)
    else:
        FAIL += 1
        print('  [FAIL]', msg)


gd = os.environ.get('RA2_TEST_GAME_DIR') or r'E:\YURI'
if not os.path.isdir(gd):
    print('SKIP: 游戏目录 %s 不存在' % gd)
    sys.exit(0)

vfs = tr.GameVfs(gd)
art = tr._vfs_ini(vfs, 'artmd.ini')
rules = tr._vfs_ini(vfs, 'rulesmd.ini')
mp = {'terrain': {}, 'theater': 'TEMPERATE'}
tdef = tr._theater_def('TEMPERATE')


def render_size(tname, cls='vehicle'):
    kind = 'building' if cls == 'building' else 'unit'
    s = tr.entity_sprite_image(vfs, tdef, mp, {
        'type': tname, 'x': 100, 'y': 100, 'house': 'Americans',
        'class': cls, 'facing': 8192,
    }, kind=kind)
    return (s['w'], s['h']) if s else None


# 源数据判据（若 Mod 作者以后改了 ini，自动按 ini 现算期望值比对）
bfrt_rimg = (rules.get('bfrt') or {}).get('image')
check(not bfrt_rimg, 'BFRT 的 rules 段确实没有 Image=（art 的 Image=SREF 属残留）')
bfrt_sz = render_size('BFRT', 'vehicle')
sref_sz = render_size('SREF', 'vehicle')
# 直接渲染 bfrt.vxl 与 sref.vxl 比较像素内容：BFRT 精灵应与 bfrt 一致、与 sref 不同
sp_bfrt_model = tr._vxl_vehicle_sprite(vfs, 'bfrt', 1, False, 0)  # facing 8192 -> step 1
sp_sref_model = tr._vxl_vehicle_sprite(vfs, 'sref', 1, False, 0)
es_b, ef_b = tr._vxl_entity_of(sp_bfrt_model)
es_s, ef_s = tr._vxl_entity_of(sp_sref_model)
check((es_b['w'], es_b['h']) != (es_s['w'], es_s['h']), 'bfrt.vxl 与 sref.vxl 模型尺寸本身不同（可区分）')

# 用 spy 抓 _vxl_vehicle_sprite 实际收到的 img 文件名（最直接证明加载的是哪个 .vxl）
called = []
orig_fn = tr._vxl_vehicle_sprite
try:
    def spy(vfs_, img_, step_, turret_=False, turret_offset_=0):
        called.append(str(img_).lower())
        return orig_fn(vfs_, img_, step_, turret_, turret_offset_)
    tr._vxl_vehicle_sprite = spy

    render_size('BFRT', 'vehicle')
    check('bfrt' in called and 'sref' not in called,
          'BFRT 加载的 VXL 文件名是 bfrt.vxl 而非 sref.vxl（实际调用：%s）' % called)

    called.clear()
    render_size('SREF', 'vehicle')
    check(called == ['sref'], 'SREF 自身仍加载 sref.vxl（%s）' % called)

    called.clear()
    render_size('CAML', 'infantry')  # CAML 若走 SHP 则 _sprite_of 按 img 名查，另用 plan 级检查
    # 用 _plan 缓存或直接 spy _sprite_of / _building_body_sprite 抓 img
finally:
    tr._vxl_vehicle_sprite = orig_fn

# 抓 SHP / VXL 分支通用的 _plan 输入 img：通过 spy art_e 不可行（dict），改用临时往 rules 写测试段验证
# 1) 残留 art Image 不应覆盖缺省类型名：拿 CLNT / CAML 的 img 在 _sprite_of 调用参数里验证
sprite_imgs = []
orig_shp_of = tr._sprite_of


def spy_sprite_of(vfs_, tdef_, image_, art_sec_):
    sprite_imgs.append((str(image_).upper(), id(art_sec_)))
    return orig_shp_of(vfs_, tdef_, image_, art_sec_)


tr._sprite_of = spy_sprite_of
try:
    tr.entity_sprite_image(vfs, tdef, mp, {
        'type': 'CAML', 'x': 100, 'y': 100, 'house': 'Americans', 'class': 'infantry', 'facing': 0,
    }, kind='unit')
    # CAML 是动物步兵/载具：如果它是 SHP 步兵/动物，应走 CAML；如果走 vehicle 分支同样断言 img
    sprite_imgs.clear()
    tr.entity_sprite_image(vfs, tdef, mp, {
        'type': 'CAML', 'x': 100, 'y': 100, 'house': 'Americans', 'class': 'vehicle', 'facing': 0,
    }, kind='unit')
    imgs_used = [x[0] for x in sprite_imgs]
    check('JOSH' not in imgs_used, 'CAML 未使用 art 残留的 JOSH 图像名（SHP img 调用：%s）' % imgs_used[:4])
finally:
    tr._sprite_of = orig_shp_of

# CLNT 应使用 rules 指定的 CIVC 段（art[img] 里的 voxel 标志与段名与 CIVC 一致）
# 检查 CLNT 解析后的 art 配置来自 [CIVC]（比如比较 _plan 得到的布局对象或 art 段特征键）
clnt_asec_used = []
# 直接通过临时 ArtVFS 注入可读标记：读 _plan 中 _unit_layout(isec) 用到的 isec 特征键不可区分，
# 改用直接调用 collect_entity_items 并 spy _sprite_of 的 art_sec 参数与 [CIVC] 字典内容相等：
tr._sprite_of = spy_sprite_of
try:
    tr.entity_sprite_image(vfs, tdef, mp, {
        'type': 'CLNT', 'x': 100, 'y': 100, 'house': 'Americans', 'class': 'vehicle', 'facing': 0,
    }, kind='unit')
    arnd_img = any(x[0] == 'ARND' for x in sprite_imgs)
    # art_sec 参数应与 art['civc'] 内容一致（若非空）
    sec_match = False
    for _, sec_id in sprite_imgs:
        for k, d in art.items():
            if id(d) == sec_id and k in ('civc', 'arnd'):
                sec_match = (k == 'civc')
    check(not arnd_img and sec_match,
          'CLNT 按 rules 侧 Image=CIVC 取 [CIVC] 段，未采用 art 残留 ARND（调用：%s）' % (sprite_imgs[:3],))
finally:
    tr._sprite_of = orig_shp_of

# 合法 rules 侧 Image 复用不回退
check(render_size('ATESLA', 'building') is not None, 'ATESLA（rules Image=GAPRIS）建筑主体正常出图')
check(render_size('APOC', 'vehicle') is not None, 'APOC（rules Image=MTNK）载具模型正常出图')

print('\n==== 模型 Image= 归属自检结果：PASS %d / FAIL %d ====' % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
