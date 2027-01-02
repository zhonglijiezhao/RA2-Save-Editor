# -*- coding: utf-8 -*-
import hashlib, os, sys
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtWidgets import QApplication
app = QApplication([])
from qt_ui.main_window import MainWindow, pick_default_sample

src = pick_default_sample()
def md5(p):
    h = hashlib.md5()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()

md5_before = md5(src)
win = MainWindow()
s = win.session
s.load(src)
win.refresh_all()
assert len(s.trig_rows()) > 0, 'trig rows empty'
assert len(s.obj_rows()) > 100, 'obj rows empty'

# 1) 找一条可切换且当前为启用的触发
cands = [r for r in s.trig_rows() if r.get('_can_toggle') and r['state_key'] == 'on']
assert cands, 'no toggleable on trigger'
rec = cands[0]
ok, msg, skey = s.toggle_trigger(rec['sid'], False)
assert ok and skey == 'off', (ok, msg, skey)
print('[1] toggle ok:', rec['sid'], rec['name'], '->', skey)

# 2) 改玩家资金
s.set_house_money('Americans', 54321)
assert s.summary()['money'] == 54321
print('[2] money in-memory ok: 54321')

# 3) 另存副本到临时目录（不进游戏目录）
out = os.path.join(os.environ['TEMP'], 'qt_hig_verify_copy.sav')
saved = s.save_copy(out)
assert os.path.isfile(saved) and os.path.getsize(saved) > 0
assert not s.dirty

# 4) 重新读档验证落盘
from core.editor_core import SaveDoc
d2 = SaveDoc(saved)
m2 = [h for h in d2.houses() if h['short'] == 'Americans'][0]
assert m2['money'] == 54321, ('saved money mismatch', m2['money'])
rt2 = {x['sid']: x for x in d2.runtime_status()}
assert rt2[rec['sid']]['rt_enabled'] is False, ('saved rt_enabled mismatch', rt2[rec['sid']])
print('[4] saved copy re-read ok: money=54321, trigger disabled persisted')

# 5) 原档 md5 未变
assert md5(src) == md5_before, 'original save modified!'
print('[5] original save md5 unchanged OK')

# 6) UI 过滤逻辑（分段+搜索）
win.page_triggers._seg_idx = 0
win.page_triggers.search.setText('路径点')
win.page_triggers.proxy.refresh()
cnt = win.page_triggers.proxy.rowCount()
assert 0 < cnt < 155, ('filter count weird', cnt)
win.page_triggers.search.setText('')
win.page_triggers.proxy.refresh()
print('[6] UI search filter ok, matched rows:', cnt)

os.remove(saved)
print('ALL QT HIG PROTOTYPE CHECKS PASSED')
