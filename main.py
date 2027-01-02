"""ok-Onmyoji 启动入口，装配逻辑见 src/bootstrap.py。

启动形态（按参数分流）：
- 裸启动（无参数，桌面快捷方式 / deploy --launch）与 `--shell`：进入总控窗（单窗口
  多 Tab，实例 UI 是同进程真控件，见 src/shell 与 ok/embedded），由它自动加载 1 号
  实例——这就是应用的默认界面。`--instance N` 兼容旧快捷方式：进壳并聚焦 Tab N。
- 其余（headless 计划执行 `-t/-e/-h` 等）：按原框架入口启动一个独立实例进程。
"""
import os
import sys


def _focus_instance():
    for i, arg in enumerate(sys.argv):
        if arg == '--instance' and i + 1 < len(sys.argv) and sys.argv[i + 1].isdigit():
            return int(sys.argv[i + 1])
    env = os.environ.get("OK_INSTANCE", "")
    return int(env) if env.isdigit() else 1


if __name__ == '__main__':
    argv = sys.argv[1:]
    headless = any(a in argv for a in ('-t', '--task', '-e', '--exit', '-h', '--headless'))
    if headless:
        # 计划任务/无头执行：独立单实例进程（框架单实例语义原样）
        from src.bootstrap import main
        main()
    else:
        from src.shell.shell_app import run as run_shell
        run_shell(focus_instance=None if '--shell' in argv or not argv else _focus_instance())
