# -*- coding: utf-8 -*-
"""自检：VXL 体素渲染（core/vxl_render.py + tile_render VXL 接入，2026-12-26）。

参考 vera20k `assets/vxl_file.rs` / `vxl_decode.rs` / `hva_file.rs` / `vpl_file.rs` /
`render/vxl_raster.rs`（legacy 投影）/ `render/vxl_normals.rs`。
依赖 E:/YURI 的素材（fv.vxl / fv.hva / gtgcantur.vxl / voxels.vpl）；缺素材整段 SKIP。
"""
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'core'))

import tile_render as tr
import vxl_render as vr

GAME = r'E:/YURI'
OK, FAIL = [], []
SKIP = []


def ck(c, msg):
    (OK if c else FAIL).append(msg)
    print('  [%s] %s' % ('PASS' if c else 'FAIL', msg))


def skip(msg):
    SKIP.append(msg)
    print('  [SKIP] %s' % msg)


def main():
    if not os.path.isdir(GAME):
        skip('游戏目录不存在 %s' % GAME)
        print('结果：%d 通过 / %d 失败 / %d 跳过' % (len(OK), len(FAIL), len(SKIP)))
        return 0
    vfs = tr.GameVfs(GAME)
    raw_fv = vfs.read('fv.vxl')
    raw_hva = vfs.read('fv.hva')
    raw_vpl = vfs.read('voxels.vpl')
    if not (raw_fv and raw_hva and raw_vpl):
        skip('缺素材 fv.vxl / fv.hva / voxels.vpl')
        print('结果：%d 通过 / %d 失败 / %d 跳过' % (len(OK), len(FAIL), len(SKIP)))
        return 0

    print('① 解析：VXL / HVA / VPL')
    vx = vr.parse_vxl(raw_fv)
    ck(vx is not None and len(vx['limbs']) == 1, 'fv.vxl 解析出 1 个 limb')
    lb = vx['limbs'][0]
    ck(lb['name'] == 'DUMMY01', 'limb 名 DUMMY01（%s）' % lb['name'])
    ck((lb['size_x'], lb['size_y'], lb['size_z']) == (42, 31, 21),
       '网格 42×31×21（%d×%d×%d）' % (lb['size_x'], lb['size_y'], lb['size_z']))
    ck(len(lb['voxels']) == 6667, '体素数 6667（%d）' % len(lb['voxels']))
    ck(lb['normals_mode'] == 4, 'normals_mode=4（RA2 245 项表）')
    ck(abs(lb['scale'] - 0.08333334) < 1e-5, 'scale≈1/12（%s）' % lb['scale'])
    ck(lb['bounds'][0] < 0 < lb['bounds'][3] and lb['bounds'][4] > 0,
       'bounds 跨原点（模型以原点为中心）：%s' % (lb['bounds'],))
    ck(all(0 <= v[0] < 42 and 0 <= v[1] < 31 and 0 <= v[2] < 21 for v in lb['voxels']),
       '所有体素坐标在网格内')
    ck(len({(v[0], v[1], v[2]) for v in lb['voxels']}) == len(lb['voxels']),
       '体素坐标无重复（列 span 解码无重叠）')
    ck(vr.parse_vxl(b'not a vxl' + raw_fv) is None, '坏 magic → None')
    ck(vr.parse_vxl(raw_fv[:200]) is None, '截断文件 → None')
    hv = vr.parse_hva(raw_hva)
    ck(hv is not None and hv['frame_count'] == 1 and hv['section_count'] == 1,
       'fv.hva：1 帧 × 1 节（%s×%s）' % (hv and hv['frame_count'], hv and hv['section_count']))
    ck(hv['names'] == ['DUMMY01'], 'HVA 节名 DUMMY01（%s）' % hv['names'])
    vpl = vr.parse_vpl(raw_vpl)
    ck(vpl is not None and vpl['num_sections'] == 32 and len(vpl['pages']) == 32,
       'voxels.vpl：32 个光照页（%s）' % (vpl and vpl['num_sections']))
    ck(vpl['first_remap'] == 16 and vpl['last_remap'] == 31,
       'VPL remap 区间 16..31（%d..%d）' % (vpl['first_remap'], vpl['last_remap']))
    ck(all(len(pg) == 256 for pg in vpl['pages']), '每页 256 字节')

    print('② 朝向量化 / 机体矩阵 / 光照页')
    ck(vr.facing_step16(0) == 0 and vr.facing_step16(0x8000) == 16
       and vr.facing_step16(0xFFFF) == 0,
       'facing_step16：0→0、0x8000→16、0xFFFF→0')
    steps_all = {vr.facing_step16(v) for v in range(0, 65536, 256)}
    ck(len(steps_all) == 32, '16 位一圈覆盖全部 32 步')
    ck(vr.facing_step16(0x0400) == 1 and vr.facing_step16(0x03FF) == 0,
       '半程进位边界：f16=0x0400 才进第 1 步（round-half-up）')
    m8 = vr.body_facing_matrix(8)
    ck(all(abs(m8[i][j] - (1.0 if i == j else 0.0)) < 1e-6 for i in range(3)
           for j in range(3)), 'step 8 → 机体旋转 = 单位矩阵（RotateZ(0)）')
    # 正交性：R R^T = I
    ok_orth = True
    for st in (0, 5, 13, 27, 31):
        m = vr.body_facing_matrix(st)
        for i in range(3):
            for j in range(3):
                d = sum(m[i][k] * m[j][k] for k in range(3))
                if abs(d - (1.0 if i == j else 0.0)) > 1e-5:
                    ok_orth = False
    ck(ok_orth, 'body_facing 各步正交（R·Rᵀ=I）')
    ck(len({vr.body_facing_matrix(s) for s in range(32)}) == 32, '32 步矩阵两两不同')
    pages = vr.blinn_phong_pages(4, vr.body_facing_matrix(8))
    ck(len(pages) == 256 and pages[253] == pages[254] == pages[255] == 16,
       '光照页表 256 项；253..255 恒为环境页 16')
    ck(min(pages[:245]) == 0 and max(pages[:245]) >= 20,
       '页值范围覆盖 0..高光（min=%d max=%d）' % (min(pages[:245]), max(pages[:245])))
    ck(len(set(pages[:245])) == 31 and sorted(set(pages[:245])) == list(range(31)),
       '245 个法线覆盖 31 个光照页（0..30 全用到）')
    lx, ly, lz = vr._model_light(tuple(tuple(r[:3]) for r in vr._CAMERA_ROWS))
    ck(abs((lx * lx + ly * ly + lz * lz) ** 0.5 - 1.0) < 1e-5,
       'model_light 是单位向量（旋转不改长度）')

    print('③ render_vxl（legacy 投影 + z-buffer）')
    sp0 = vr.render_vxl(vx, hv, vpl, step=0)
    ck(sp0['w'] == 55 and sp0['h'] == 47, 'FV step0 精灵 55×47（%dx%d）' % (sp0['w'], sp0['h']))
    ck(sp0['offset_x'] == -27 and sp0['offset_y'] == -31,
       'offset = (-27,-31)（%s,%s）' % (sp0['offset_x'], sp0['offset_y']))
    nz = sum(1 for v in sp0['indices'] if v)
    ck(900 < nz < 1200, '非零像素 ~1001（%d）' % nz)
    ck(len(sp0['indices']) == 55 * 47, 'indices 长度 = w*h')
    sp0b = vr.render_vxl(vx, hv, vpl, step=0)
    ck(bytes(sp0['indices']) == bytes(sp0b['indices']), '同输入两次渲染完全一致（确定性）')
    # 16 位 facing 直传 == 量化后 step
    sp_f = vr.render_vxl(vx, hv, vpl, facing=0x8000)
    ck(bytes(sp_f['indices']) == bytes(vr.render_vxl(vx, hv, vpl, step=16)['indices']),
       'facing=0x8000 等价于 step=16')
    sps = [vr.render_vxl(vx, hv, vpl, step=s) for s in range(32)]
    ck(len({bytes(s['indices']) for s in sps}) == 32, '32 个朝向渲染结果两两不同')
    dnz = None
    if (sp0['w'], sp0['h']) == (sps[16]['w'], sps[16]['h']):
        dnz = sum(1 for a, b in zip(sp0['indices'], sps[16]['indices']) if a != b)
    else:
        dnz = abs(nz - sum(1 for v in sps[16]['indices'] if v)) + 1
    ck(dnz > 100, '半圈（step 0 vs 16）明显不同（%s）' % dnz)
    sp_novpl = vr.render_vxl(vx, hv, None, step=0)
    d_novpl = sum(1 for a, b in zip(sp0['indices'], sp_novpl['indices']) if a != b)
    ck(d_novpl > 300, 'VPL 光照生效：有/无 VPL 差异 %d 像素' % d_novpl)
    ck(any(v == 0 for v in sp0['indices']), '精灵含透明像素 0')
    # 无 limb / 空模型 → 空 sprite
    sp_empty = vr.render_vxl({'limbs': []}, None, vpl, step=0)
    ck(sp_empty['w'] == 0 and sp_empty['h'] == 0, '空模型 → 0×0 sprite')
    # 单体素合成模型：钉死 bounds / 投影 / 像素位置（step 8 = 无机体旋转）
    fake = {'limbs': [{'name': 'body', 'scale': 1.0,
                       'transform': (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0),
                       'bounds': (0.0, 0.0, 0.0, 2.0, 2.0, 2.0),
                       'size_x': 2, 'size_y': 2, 'size_z': 2, 'normals_mode': 4,
                       'voxels': [(0, 0, 0, 10, 0)]}]}
    fsp = vr.render_vxl(fake, None, None, step=8)
    ck((fsp['w'], fsp['h']) == (7, 7), '单体素合成模型 7×7（%dx%d）' % (fsp['w'], fsp['h']))
    ck(fsp['offset_x'] == -2 and fsp['offset_y'] == -4,
       '单体素 offset = (-2,-4)（%s,%s）' % (fsp['offset_x'], fsp['offset_y']))
    ck(fsp['indices'][3 * 7 + 2] == 10 and sum(1 for v in fsp['indices'] if v) == 1,
       '单体素落在 (2,3) 且只有 1 个像素')
    # 随机法线/颜色页：单像素在有 VPL 时走页映射
    fake_vpl = {'pages': [bytes([7] * 256)]}
    fsp2 = vr.render_vxl(fake, None, fake_vpl, step=8)
    ck(fsp2['indices'][3 * 7 + 2] == 7, '有 VPL 时像素 = pages[page][color]（7）')

    print('④ 炮塔 pivot / 图层合成 / 接入')
    ck(vr.turret_pivot_screen_offset(0, 8) == (0.0, 0.0), 'TurretOffset=0 → 位移 (0,0)')
    p0 = vr.turret_pivot_screen_offset(200, 8)
    p8 = vr.turret_pivot_screen_offset(200, 16)
    ck(abs(p0[0] - p8[0]) > 1.0, 'TurretOffset=200 不同朝向位移不同（%.2f vs %.2f）' % (p0[0], p8[0]))
    u = 200 * vr._MODEL_UNITS_PER_LEPTON
    ck(abs(p0[0] - u * 0.7082) < 0.01 and abs(p0[1] - u * 0.3530) < 0.01,
       'step8（无机体旋转）位移 = offset×换算 经相机投影 (%.2f,%.2f)' % p0)
    ck((p0[0] ** 2 + p0[1] ** 2) ** 0.5 <= u + 1e-6, '屏幕位移长度 ≤ 3D 位移长度')
    a = {'indices': bytearray([0, 1, 0, 2] * 4), 'w': 4, 'h': 4, 'offset_x': 0.0, 'offset_y': 0.0}
    b = {'indices': bytearray([0, 0, 3, 0]), 'w': 2, 'h': 2, 'offset_x': 5.0, 'offset_y': 7.0}
    mg = tr._vxl_merge_layers([(a, 0.0, 0.0), (b, -1.0, 2.0)])
    ck(mg is not None and mg['w'] == 6 and mg['h'] == 11, '图层合成尺寸 6×11（%s×%s）'
       % (mg and mg['w'], mg and mg['h']))
    ck(mg['offset_x'] == 0 and mg['offset_y'] == 0 and mg['indices'][10 * 6 + 4] == 3,
       '图层合成把第二层 (0,1) 像素落在 (4,10)')
    sp_veh = tr._vxl_vehicle_sprite(vfs, 'fv', 0, turret=True)
    ck(sp_veh is not None and sp_veh['w'] >= 55, 'FV 含炮塔合成 sprite（%s×%s）'
       % (sp_veh and sp_veh['w'], sp_veh and sp_veh['h']))
    nz_veh = sum(1 for v in sp_veh['indices'] if v) if sp_veh else 0
    ck(nz_veh > nz, 'FV 含炮塔后非零像素 %d > 车体 %d（炮塔层叠上）' % (nz_veh, nz))
    ck(tr._vxl_vehicle_sprite(vfs, 'fv', 0, turret=True) is sp_veh, 'sprite 缓存命中同一对象')
    ck(tr._vxl_vehicle_sprite(vfs, 'no_such_model_xyz', 0) is None, '未知模型 → None')
    tsp = tr._vxl_turret_sprite(vfs, 'gtgcantur', 0)
    ck(tsp is not None and (tsp['w'], tsp['h']) == (78, 76), 'GTGCANTUR 炮塔 78×76（%s×%s）'
       % (tsp and tsp['w'], tsp and tsp['h']))
    ck(sum(1 for v in tsp['indices'] if v) > 500, 'GTGCANTUR 体素像素 > 500')
    bsp = tr._vxl_turret_sprite(vfs, 'gtgcanbarl', 0)
    ck(bsp is not None and (bsp['w'], bsp['h']) == (55, 45),
       'GTGCANBARL 炮管 sprite 55×45（%s×%s）' % (bsp and bsp['w'], bsp and bsp['h']))
    ck(sum(1 for v in bsp['indices'] if v) == 500 + 68 and bsp['offset_x'] == 6
       and bsp['offset_y'] == -69, '炮管像素 568、offset (6,-69)')
    da = {'indices': bytearray([1]), 'depth': [5.0], 'w': 1, 'h': 1,
          'offset_x': 0.0, 'offset_y': 0.0}
    db = {'indices': bytearray([2]), 'depth': [3.0], 'w': 1, 'h': 1,
          'offset_x': 0.0, 'offset_y': 0.0}
    ck(tr._vxl_merge_layers([(db, 0, 0), (da, 0, 0)])['indices'][0] == 1
       and tr._vxl_merge_layers([(da, 0, 0), (db, 0, 0)])['indices'][0] == 1,
       '深度合成：depth 大的层胜（与追加先后无关）')
    eshp, efr = tr._vxl_entity_of(sp0)
    ck(efr['x'] - eshp['w'] // 2 == sp0['offset_x'] and efr['y'] - eshp['h'] // 2 == sp0['offset_y'],
       '伪 frame 定位：帧 x/y − w,h//2 = offset（%d vs %s）'
       % (efr['x'] - eshp['w'] // 2, sp0['offset_x']))
    ck(efr['pixels'] is sp0['indices'] and eshp['w'] == 55, '伪 frame 像素即 sprite 索引')
    rules = tr._vfs_ini(vfs, 'rulesmd.ini')
    art = tr._vfs_ini(vfs, 'artmd.ini')
    ck(tr._turret_offset_of({} , {}, None) == 0, '_turret_offset_of 缺省 0')
    ck(tr._turret_offset_of({'turrettoffset': '-120,0'}, {}, None) == -120,
       '_turret_offset_of 取 X 分量（-120）')
    ck(tr._turret_offset_of({}, {'turrettoffset': '64'}, None) == 64, '_turret_offset_of 读 art')

    print('\n结果：%d 通过 / %d 失败 / %d 跳过' % (len(OK), len(FAIL), len(SKIP)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
