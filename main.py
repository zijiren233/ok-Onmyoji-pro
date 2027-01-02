"""ok-Onmyoji 启动入口，装配逻辑见 src/bootstrap.py。

三种启动形态（按参数分流）：
- 裸启动（无参数，桌面快捷方式 / deploy --launch）：先起总控窗（单窗口多 Tab 管理全部
  实例，见 src/shell），由它拉起 1 号实例并收进第一个 Tab——这就是应用的默认界面。
- `--shell`：只跑总控窗本体。
- 其余（`--instance N`、headless 计划执行 `-t/-e` 等）：按原框架入口启动实例进程。
"""
import os
import subprocess
import sys

if __name__ == '__main__':
    argv = sys.argv[1:]
    if '--shell' in argv:
        from src.shell.shell_app import run as run_shell
        run_shell()
    elif not argv:
        # 默认形态：换到 --shell 入口再跑（干净的进程名让实例识别不会把总控窗
        # 认成 1 号；这个短暂父进程没有任何窗口，随即退出）
        from src.instances import launch_shell
        launch_shell()
    else:
        from src.bootstrap import main
        main()
