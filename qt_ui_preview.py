# -*- coding: utf-8 -*-
"""RA2 存档编辑器 · Apple HIG (Qt / PySide6) 原型入口

用法：
  D:\\py\\pythonw.exe qt_ui_preview.py                 # 正常打开交互窗口（默认加载演示存档）
  D:\\py\\pythonw.exe qt_ui_preview.py --sav <路径>     # 指定存档
  D:\\py\\python.exe qt_ui_preview.py --shot <目录>     # 自动加载并输出 4 张界面截图后退出
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont

from qt_ui.theme import global_qss
from qt_ui.main_window import MainWindow, pick_default_sample


def _pump(app, ms=120):
    import time
    end = time.time() + ms / 1000.0
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def main():
    args = sys.argv[1:]
    shot_dir = None
    shot_all_dir = None
    sav_path = ''
    if '--shot-all' in args:
        i = args.index('--shot-all')
        shot_all_dir = args[i + 1] if i + 1 < len(args) else os.path.join(_HERE, 'qt_ui', '_shots_all')
    if '--shot' in args:
        i = args.index('--shot')
        shot_dir = args[i + 1]
    if '--sav' in args:
        i = args.index('--sav')
        sav_path = args[i + 1]

    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    f = QFont('Microsoft YaHei UI', 10)
    app.setFont(f)
    app.setStyleSheet(global_qss())

    win = MainWindow()
    win.show()

    target = sav_path or pick_default_sample()
    if shot_all_dir:
        # 真 windows 平台逐页截图（字体与玩家实际运行完全一致）
        os.makedirs(shot_all_dir, exist_ok=True)
        if not target:
            print('NO SAMPLE SAV FOUND')
            sys.exit(3)
        win.session.load(target)
        win.refresh_all()
        _pump(app, 300)

        for i, k in enumerate(['overview', 'objects', 'map', 'houses', 'triggers',
                               'attach', 'vars', 'ai', 'gift', 'weapon', 'search'], 1):
            win.switch_page(k)
            _pump(app, 250 if k == 'map' else 120)
            win.repaint()
            app.processEvents()
            fp = os.path.join(shot_all_dir, '{:02d}_{}.png'.format(i, k))
            win.grab().save(fp)
            print('shot-all', fp, flush=True)

        # 孤儿标签后台统计完成后补一张
        win.switch_page('attach')
        win.page_attach.seg.set_current(1)
        end_t = __import__('time').time() + 45
        while not win.page_attach._orphan_loaded and __import__('time').time() < end_t:
            _pump(app, 200)
        _pump(app, 120)
        win.repaint()
        app.processEvents()
        fp = os.path.join(shot_all_dir, '06b_attach_orphans.png')
        win.grab().save(fp)
        print('shot-all', fp, flush=True)

        # 触发编辑器对话框截图（非模态 show 直接抓）
        from qt_ui.dialogs import TriggerEditDialog
        win.switch_page('triggers')
        _pump(app, 120)
        sel = win.page_triggers.selected_row_or_current()
        if sel:
            dlg = TriggerEditDialog(win, sid=sel['sid'], parent=win)
            dlg.resize(980, 780)
            dlg.show()
            _pump(app, 300)
            fp = os.path.join(shot_all_dir, '12_trigger_editor.png')
            dlg.grab().save(fp)
            print('shot-all', fp, flush=True)
            dlg.reject()
        sys.exit(0)
    elif shot_dir:
        os.makedirs(shot_dir, exist_ok=True)

        state = {'loaded': False}

        def on_fail(msg):
            print('LOAD FAILED:', msg)
            app.exit(2)

        # 连接一次性的完成回调
        orig_load = win.load_path

        def tracked_load(path, game_dir=''):
            orig_load(path, game_dir)
            if win._worker is not None:
                win._worker.ok.connect(lambda _s: state.__setitem__('loaded', True))
                win._worker.failed.connect(on_fail)

        win.load_path = tracked_load
        if not target:
            print('NO SAMPLE SAV FOUND')
            app.exit(3)
            return
        win.load_path(target)

        def do_shots():
            if not state['loaded']:
                QTimer.singleShot(150, do_shots)
                return
            _pump(app, 300)

            # 1. 概览
            win.switch_page('overview')
            _pump(app, 200)
            win.grab().save(os.path.join(shot_dir, '01_overview.png'))
            print('shot 01_overview.png')

            # 2. 触发器（右侧 Inspector 显示一条有事件行为的触发）
            win.switch_page('triggers')
            _pump(app, 250)
            win.grab().save(os.path.join(shot_dir, '02_triggers.png'))
            print('shot 02_triggers.png')

            # 3. 单位与建筑
            win.switch_page('objects')
            win.page_objects.tv.selectRow(3)
            _pump(app, 200)
            win.grab().save(os.path.join(shot_dir, '03_objects.png'))
            print('shot 03_objects.png')

            # 4. 迁移蓝图示意（地图视图）
            win.switch_page('map')
            _pump(app, 150)
            win.grab().save(os.path.join(shot_dir, '04_blueprint_map.png'))
            print('shot 04_blueprint_map.png')

            app.quit()

        QTimer.singleShot(300, do_shots)
    else:
        if target:
            win.load_path(target)

    sys.exit(app.exec())


if __name__ == '__main__':
    main()
