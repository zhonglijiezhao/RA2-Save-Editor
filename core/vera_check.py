"""VERA20K 存档的**语义体检**：结构能走通 ≠ 引擎愿意载入。

★★ 为什么要单独一层
    我们现在有三道关，各管一段，缺一不可：

      ① `vera_edit.verify()`  整份按类型表走到最后一个字节
                              —— 只证明"字节边界自洽"，证明不了语义。
      ② `vera_occupancy.check()` 对象 ↔ 五个格网的账（悬空引用/位掩码/坐标/动画槽）
      ③ 这里：触发器那条链（引擎 `trigger_runtime/lifecycle.rs` 的 validate）

    ★真实教训：复刻触发器时把新触发挂进标签列表、却没接进 `linked` 链。
      ①② 全都通过，游戏却报
      `Tag 0 has a Trigger outside its retained linked-type order`。
      所以保存前必须把 ③ 也跑一遍。
"""

import vera_occupancy
import vera_trigger


def check(sess):
    """→ 问题列表（空 = 三道关都过）。"""
    problems = []
    problems += ['占用格：' + p for p in vera_occupancy.check(sess)[0]]
    problems += ['触发器：' + p for p in vera_trigger.validate(sess)]
    return problems


def report(sess):
    """给人看的几行（CLI / 日志用）。"""
    occ_probs, st = vera_occupancy.check(sess)
    trig_probs = vera_trigger.validate(sess)
    lines = ['对象        %d 个' % st['objects'],
             '格网        占位 %d / 原始位 %d / 隐形 %d / 空中 %d / 基地预留 %d'
             % (st['occupancy_cells'], st['raw_cells'], st['hidden_cells'],
                st['air_cells'], st['base_cells']),
             '占用格      %s' % ('账目自洽 ✅' if not occ_probs else '%d 处 ❌' % len(occ_probs)),
             '触发器      %s' % ('链自洽 ✅' if not trig_probs else '%d 处 ❌' % len(trig_probs))]
    for p in (occ_probs + trig_probs)[:40]:
        lines.append('  - ' + p)
    warns = st.get('warnings') or []
    if warns:
        lines.append('提示        %d 条（不当作错误）' % len(warns))
        for w in warns[:10]:
            lines.append('  · ' + w)
    return '\n'.join(lines)
