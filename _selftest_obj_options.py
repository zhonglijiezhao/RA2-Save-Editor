# -*- coding: utf-8 -*-
"""地编「建筑/单位选项」core 自检（obj_options.py）

全部在临时副本上操作，绝不写游戏目录原档。
"""
import os, sys, struct, tempfile

_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, 'core'))

from editor_core import SaveDoc
import obj_options as oo

SRC = os.environ.get('RA2_TEST_SAV') or r'E:/YURI/SAVE0029.SAV'
passed, failed = [], []


def chk(ok, msg):
    (passed if ok else failed).append(msg)
    print(('PASS ' if ok else 'FAIL ') + msg)


def main():
    if not os.path.exists(SRC):
        print('SKIP 缺样本:', SRC)
        return 0
    d = SaveDoc(SRC, write_cache=False)
    plen0 = len(d.plain)
    bs = d.buildings()
    urs = d.unit_records()
    chk(len(bs) > 10 and len(urs) > 10, '样本含足够建筑与单位（b=%d u=%d）' % (len(bs), len(urs)))

    # 选一栋非发电建筑做完整测试
    b = next(x for x in bs if (d.building_power(x['base'])['power'] or 0) == 0)
    bo = oo.get_building_options(d, b['base'])
    chk(0 <= bo['facing_idx'] <= 7 and bo['sellable'] in (0, 1) and bo['repairable'] in (0, 1),
        '建筑选项读取字段合法：%s hp=%d sell=%d rep=%d face=%d' % (
            b['type'], bo['hp'], bo['sellable'], bo['repairable'], bo['facing_idx']))

    tgt_house = next(h[0] for h in bo['houses'] if h[0] != bo['house_key'])
    new_tag = next((c['key'] for c in bo['tag_choices'] if c['key'] and c['key'] != bo['tag_key']), None)
    new_hp = max(1, bo['max_hp'] // 2) if bo['max_hp'] else max(1, bo['hp'] // 2)
    new_face = (bo['facing_idx'] + 3) % 8
    r = oo.apply_building_options(
        d, b['base'], house_key=tgt_house, hp=new_hp, facing_idx=new_face,
        sellable=1 - bo['sellable'], power_on=False if bo['power_on'] else True,
        repairable=1 - bo['repairable'], tag_key=(new_tag if new_tag is not None else 0))
    chk(len(d.plain) == plen0, '建筑改完明文长度不变（%d）' % len(d.plain))
    chk(bool(r['report']), '建筑改完报告非空：%s' % '；'.join(r['report'][:4]))

    bo2 = oo.get_building_options(d, b['base'])
    chk(bo2['house_key'] == tgt_house, '建筑所属方已改并回读一致')
    chk(bo2['hp'] == new_hp and bo2['hp2'] == new_hp, '建筑 Strength/EstimatedHealth 两份同写一致')
    chk(bo2['facing_idx'] == new_face, '建筑面向已改并回读一致')
    chk(bo2['sellable'] == 1 - bo['sellable'], 'AI变卖已改')
    chk(bo2['power_on'] == (False if bo['power_on'] else True), '耗能/工作已改')
    chk(bo2['repairable'] == 1 - bo['repairable'], 'AI修复已改')
    want_tag = new_tag if new_tag is not None else 0
    chk(bo2['tag_key'] == want_tag, '建筑关联标签已改并回读一致')

    # 标签计数核对
    nodes = {n['x']: n for n in d.celltag_nodes()}
    if new_tag:
        chk(nodes[new_tag]['count'] >= 1, '新标签 CellTag 计数 >= 1（实际 %d）' % nodes[new_tag]['count'])
    # 解挂为 None，再验证旧节点计数减 1
    old_cnt = nodes[new_tag]['count'] if (new_tag and new_tag in nodes) else None
    oo.apply_building_options(d, b['base'], tag_key=0)
    bo3 = oo.get_building_options(d, b['base'])
    chk(bo3['tag_key'] == 0, '建筑关联标签解挂为 None')
    if new_tag and old_cnt is not None:
        nodes2 = {n['x']: n for n in d.celltag_nodes()}
        chk(nodes2[new_tag]['count'] == max(0, old_cnt - 1), '解挂后 CellTag 计数 -1（%d→%d）' % (old_cnt, nodes2[new_tag]['count']))

    # 单位测试
    u = next(x for x in urs if (d.unit_records() and x['hp'] if 'hp' in x else True))
    uo = oo.get_unit_options(d, urs[0]['off'])
    u_rec = next(x for x in urs if x['off'] == uo['off'])
    u_house = next(h[0] for h in uo['houses'] if h[0] != uo['house_key'])
    u_tag_cand = next((c['key'] for c in uo['tag_choices'] if c['key']), 0)
    u_hp = max(10, (uo['max_hp'] or 200) // 3)
    u_face = (uo['facing_idx'] + 2) % 8
    oo.apply_unit_options(d, uo['off'], house_key=u_house, hp=u_hp, facing_idx=u_face, tag_key=u_tag_cand)
    chk(len(d.plain) == plen0, '单位改完明文长度不变')
    uo2 = oo.get_unit_options(d, uo['off'])
    chk(uo2['house_key'] == u_house, '单位所属方已改并回读一致')
    chk(uo2['hp'] == u_hp and uo2['hp2'] == u_hp, '单位 Strength/EstimatedHealth 一致')
    chk(uo2['facing_idx'] == u_face, '单位面向已改并回读一致')
    chk(uo2['tag_key'] == u_tag_cand, '单位关联标签已改并回读一致')

    # 保存到系统临时目录 → 重开档验证落盘
    outdir = tempfile.mkdtemp(prefix='ra2_objopt_')
    outp = os.path.join(outdir, 'test_out.SAV')
    d.save(outp, backup=False)
    chk(os.path.exists(outp) and os.path.getsize(outp) > 10000, '临时副本保存成功：%s' % outp)
    d2 = SaveDoc(outp, write_cache=False)
    bo_re = oo.get_building_options(d2, b['base'])
    uo_re = oo.get_unit_options(d2, uo['off'])
    chk(bo_re['hp'] == new_hp and bo_re['house_key'] == tgt_house and bo_re['facing_idx'] == new_face,
        '重新打开存档后建筑 HP/所属方/面向 保持修改结果')
    chk(uo_re['hp'] == u_hp and uo_re['house_key'] == u_house and uo_re['facing_idx'] == u_face,
        '重新打开存档后单位 HP/所属方/面向 保持修改结果')
    chk(uo_re['tag_key'] == u_tag_cand, '重新打开存档后单位关联标签保持')
    try:
        os.remove(outp)
        os.rmdir(outdir)
    except Exception:
        pass

    print('\n== 汇总：%d PASS / %d FAIL ==' % (len(passed), len(failed)))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
