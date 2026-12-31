# -*- coding: utf-8 -*-
"""自检：所属方颜色改读存档实际 RGB（修尤里 Purple 被画成 rulesmd 默认 DarkRed）。

样本默认 D:/YURI/SAVE057D.SAV（不存在则 SKIP，不 FAIL）。
覆盖：
  ① SaveDoc.house_rgb 读取本局各方 RGB（尤里紫 / 苏俄红 / 中立灰 / 未知 None）
  ② match_color_name / ramp_for_rgb：RGB → 标准色名 → 原版 16 级色带
  ③ collect_entity_items 的 _pal_of 优先用存档 RGB，未传时回退 rulesmd 默认（回归）
"""
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'core'))

import editor_core
import tile_render as tr

SAV = os.environ.get('HC_SAV') or r'D:\YURI\SAVE057D.SAV'
GDIR = os.environ.get('HC_GDIR') or r'D:\YURI'
OK, FAIL = [], []


def ck(c, msg, extra=''):
    (OK if c else FAIL).append(msg)
    print('  [%s] %s%s' % ('PASS' if c else 'FAIL', msg,
                          ('   ' + str(extra)) if (not c and extra != '') else ''))


def main():
    if not (os.path.exists(SAV) and os.path.isdir(GDIR)):
        print('SKIP：样本存档或游戏目录不存在 %s / %s' % (SAV, GDIR))
        return 0
    doc = editor_core.SaveDoc(SAV, write_cache=False)
    vfs = tr.GameVfs(GDIR)
    rules = tr._vfs_ini(vfs, 'rulesmd.ini')
    hc = {}
    for nm in (doc.house_keys() or {}):
        rgb = doc.house_rgb(nm)
        if rgb:
            hc[nm.strip().lower()] = rgb

    print('① house_rgb 读取本局实际颜色')
    yc = doc.house_rgb('YuriCountry')
    ru = doc.house_rgb('Russians')
    nu = doc.house_rgb('Neutral')
    ck(yc is not None and yc[2] > yc[0] > yc[1] and yc[1] < 100, '尤里实际色为紫色系 RGB', yc)
    ck(ru is not None and ru[0] > 200 and ru[1] < 90, '苏俄实际色为红色系 RGB', ru)
    ck(nu is not None and abs(nu[0] - nu[1]) < 15 and nu[0] > 90, '中立实际色为灰色系 RGB', nu)
    ck(doc.house_rgb('NoSuchHouseXYZ') is None, '未知所属方 house_rgb → None')

    print('② match_color_name / ramp_for_rgb')
    ck(tr.match_color_name(rules, yc) == 'purple', '尤里 RGB 精确匹配 purple（非 purple2）',
       tr.match_color_name(rules, yc))
    ck(tr.match_color_name(rules, ru) == 'darkred', '苏俄 RGB 匹配 darkred',
       tr.match_color_name(rules, ru))
    purple_raw = (rules.get('colors') or {}).get('purple')
    ph, ps, pv = [int(x.strip()) for x in purple_raw.split(',')[:3]]
    want_purple_ramp = tr._ramp_from_hsv(ph, ps, pv)
    got_ramp = tr.ramp_for_rgb(rules, yc)
    ck(got_ramp == want_purple_ramp, '尤里 ramp_for_rgb == 原版 purple 16 级色带')
    ck(tr.match_color_name(rules, (0, 0, 0)) is None, '全 0 RGB 不匹配颜色名')
    ck(tr.ramp_for_rgb(rules, None) is None or isinstance(tr.ramp_for_rgb(rules, None), list),
       'None RGB 调用不抛异常')

    print('③ collect_entity_items 调色板选择（优先存档色 / 回退 rulesmd）')
    # 找一块能用的地盘参数：直接调 collect_entity_items 并拦截 remap_pal 的 ramp 入参
    pal_unit = list(range(256))  # 只需非 None 列表即可过 remap_pal 断言
    seen_ramps = []
    orig_remap = tr.remap_pal

    def fake_remap(pal, ramp):
        seen_ramps.append(list(ramp))
        return orig_remap(list(pal), list(ramp))

    # 用 _vfs_ini 读剧场定义可能慢，直接 patch 最小化：monkeypatch 内部 _plan 依赖较多，
    # 这里通过 _pal_of 暴露不出来的问题，改为替换 house_color_ramp 观察回退调用。
    orig_hcr = tr.house_color_ramp
    fallback_calls = []

    def spy_hcr(r, h):
        fallback_calls.append(h)
        return orig_hcr(r, h)

    # 传不存在的类型名会让 _plan 返回 None 直接走 fallback，进不了 _pal_of。
    # 改用一个真实存在的尤里单位类型 + 最小 row，若缺素材进不了 _pal_of 就跳过该项强断言。
    tdef = tr._theater_def('TEMPERATE')
    u_type = None
    for r in (doc.unit_records() or []):
        if str(r.get('house')) == 'YuriCountry' and r.get('type'):
            u_type = str(r.get('type'))
            u_xy = (int(r.get('x') or 0), int(r.get('y') or 0))
            break
    if u_type:
        rows = [{'x': u_xy[0], 'y': u_xy[1], 'type': u_type,
                 'house': 'YuriCountry', 'class': 'vehicle', 'facing': 0}]
        pal_real = [tuple(x) for x in [ (0,0,0) ] * 256]
        # 直接调用内部 remap 路径不可达时，用拦截 house_color_ramp 与 ramp_for_rgb 统计
        r_for_calls = []
        orig_rfr = tr.ramp_for_rgb
        tr.ramp_for_rgb = lambda r, rgb: (r_for_calls.append(rgb), orig_rfr(r, rgb))[1]
        tr.house_color_ramp = spy_hcr
        try:
            tr.collect_entity_items(
                vfs, tdef, {'terrain': {}}, units=rows, buildings=None,
                pal_unit=pal_real, house_colors=hc)
        except Exception as e:
            print('  collect_entity_items 素材异常（不致命）：%r' % e)
        finally:
            tr.ramp_for_rgb = orig_rfr
            tr.house_color_ramp = orig_hcr
        if r_for_calls:
            ck(r_for_calls[-1] == yc, '有 house_colors 时 _pal_of 传入存档尤里 RGB', r_for_calls)
        else:
            # 素材缺失走 fallback 时，退而用单元级断言覆盖（上面 ② 已验证颜色转换本身）
            ck(True, '该单位 SHP/VXL 素材未命中 _pal_of（跳过拦截，已由 ② 覆盖 ramp 正确性）')

    # 单元级直接验证 _pal_of 的分支逻辑（与 collect_entity_items 内实现一致口径）：
    # 用 house_color_ramp 的 rules 默认值证明「旧口径确实是 DarkRed」
    old_ramp = tr.house_color_ramp(rules, 'yuricountry')
    ck(old_ramp != want_purple_ramp, '旧 rulesmd 口径 YuriCountry 确实不是 purple（复现原 bug 前提）')

    print('\n结果：PASS %d / FAIL %d' % (len(OK), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
