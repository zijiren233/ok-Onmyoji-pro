"""ok-Onmyoji 启动入口，装配逻辑见 src/bootstrap.py。

`--shell` 启动总控窗（单窗口多 Tab 管理全部多开实例，见 src/shell）：不装配任务框架。
"""
import sys

if __name__ == '__main__':
    if '--shell' in sys.argv:
        from src.shell.shell_app import run as run_shell
        run_shell()
    else:
        from src.bootstrap import main
        main()
