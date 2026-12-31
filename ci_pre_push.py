# -*- coding: utf-8 -*-
"""git pre-push 本地拦截：push 到 GitHub 前先跑 `.github/workflows/selftest.yml` 同款检查。

★为什么有它：CI 有「禁止 `except ...: pass`」全仓扫描（_selftest_diag.py G 节），
本地写新功能时容易顺手又写出几处；以前只靠人记手动跑，发版一 push 就触发 CI 失败邮件。
装进 `.git/hooks/pre-push` 后，本地 push 前必跑这套纯逻辑自检，不过就不让推。

安装（仓库根目录执行一次）：
  # Git Bash:
  printf '#!/bin/sh\\nPY=/d/py/python.exe; [ -x "$PY" ] || PY=python; exec "$PY" ci_pre_push.py\\n' > .git/hooks/pre-push
  chmod +x .git/hooks/pre-push
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))


def main():
    env = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    steps = [
        'ci_compile.py',
        '_selftest_ci_pure.py',
        '_selftest_errormsg.py',
        '_selftest_diag.py',
        '_selftest_save_atomic.py',
    ]
    base = os.path.join(ROOT, '_selftest_baseline.json')
    if os.path.isfile(base) and '"ci": true' in open(base, encoding='utf-8').read():
        steps.append('_selftest_all.py')

    print('[pre-push] 运行 GitHub selftest 同款本地检查（%d 项）…' % len(steps), flush=True)
    for s in steps:
        cmd = [sys.executable, os.path.join(ROOT, s)]
        if s == '_selftest_all.py':
            cmd.append('--ci')
        r = subprocess.run(cmd, cwd=ROOT, env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if r.returncode != 0:
            out = r.stdout.decode('utf-8', errors='replace')
            tail = '\n'.join(out.rstrip().splitlines()[-25:])
            print('\n[pre-push] ✗ %s 未通过（exit %d），已阻止 push！' % (s, r.returncode),
                  file=sys.stderr)
            print(tail, file=sys.stderr)
            print('\n请先修好上面的失败再 push；确需临时跳过可用 git push --no-verify。',
                  file=sys.stderr)
            return 1
        print('  [OK] %s' % s, flush=True)
    print('[pre-push] 全部通过，允许 push。', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
