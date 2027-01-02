"""在临时目录加载应用配置、注册任务并检查截图保留策略。"""
import argparse
from importlib import import_module
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace


def _guard_io(root):
    """在框架导入前拦截临时目录外的 Python 文件写入、子进程和联网。"""
    def check(event, args):
        if event == 'open':
            if not args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
                return
            paths = args[:1]
        elif event in {'os.remove', 'os.mkdir', 'os.rmdir', 'os.chmod', 'os.utime', 'os.chdir'}:
            paths = args[:1]
        elif event == 'os.rename':
            paths = args[:2]
        elif event in {'os.link', 'os.symlink', 'subprocess.Popen', 'os.system',
                       'os.startfile', 'socket.connect', 'socket.bind'}:
            raise PermissionError(f'离线探针禁止 {event}')
        else:
            return
        for path in paths:
            # fdopen 接收已打开的描述符；创建文件时的 open 事件已检查过路径。
            if not isinstance(path, int) and not Path(os.fsdecode(path)).resolve().is_relative_to(root):
                raise PermissionError(f'离线探针禁止在临时目录外执行 {event}')

    sys.addaudithook(check)


def _worker(project, framework):
    root = Path.cwd().resolve()
    if root != Path(os.environ['OK_PROBE_ROOT']) or root.is_relative_to(project):
        raise RuntimeError('探针工作目录未隔离')
    _guard_io(root)
    sys.argv = [str(root / 'main.py'), '--headless']
    sys.path[:0] = [str(project)] + ([str(framework)] if framework else [])

    import ok
    import src
    src.__path__ = [str(project / 'src')]
    from ok.core.screenshot import Screenshot
    from src import bootstrap
    from src.ui import screenshot_patch

    config = bootstrap.config.copy()
    config_path = (root / config['config_folder']).resolve()
    if not config_path.is_relative_to(root):
        raise ValueError('配置目录必须位于临时目录内')
    folders = [root / 'screenshots', root / 'click_screenshots']
    for folder in folders:
        folder.mkdir()
        (folder / 'recent.png').touch()
        old = folder / 'expired.png'
        old.touch()
        timestamp = time.time() - 30 * 86400
        os.utime(old, (timestamp, timestamp))
    config.update(config_folder=str(config_path), screenshots_folder=str(folders[0]),
                  click_screenshots_folder=str(folders[1]), check_mutex=False, custom_tasks=False,
                  windows=None, adb=None, use_gui=False)
    matching = config['template_matching'].copy()
    matching['coco_feature_json'] = str(project / matching['coco_feature_json'])
    matching['template_folder'] = str(project / matching.get('template_folder', 'assets/templates'))
    config['template_matching'] = matching

    bootstrap.install_config_migration()
    bootstrap.install_ui_patches()
    if Screenshot._cleanup_folders is not screenshot_patch._cleanup_folders_keep:
        raise RuntimeError('截图保留补丁未生效')

    class OfflineOK(ok.OK):
        def init_device_manager(self):
            self.device_manager = SimpleNamespace()
            ok.og.device_manager = self.device_manager

    app = OfflineOK(config)
    try:
        screenshot = app.screenshot
        if [Path(screenshot.screenshot_folder), Path(screenshot.click_screenshot_folder)] != folders:
            raise RuntimeError('截图目录没有隔离')
        screenshot.task_queue.join()
        if any((folder / 'expired.png').exists() or not (folder / 'recent.png').exists()
               for folder in folders):
            raise RuntimeError('截图保留策略复验失败')
        executor = app.task_executor
        if executor.thread is not None or executor.current_task is not None:
            raise RuntimeError('离线探针期间启动了任务')
        counts = {}
        for key in ('onetime_tasks', 'trigger_tasks'):
            tasks = getattr(executor, key)
            expected = [getattr(import_module(module), name) for module, name in config[key]]
            if [type(t) for t in tasks] != expected:
                raise RuntimeError(f'{key} 注册结果与配置不符')
            counts[key] = len(tasks)
        return counts
    finally:
        app.quit()


def run_probe(project, *, config_dir=None, instance=1):
    project = Path(project).resolve(strict=True)
    if instance < 1 or not (project / 'src' / 'bootstrap.py').is_file():
        raise ValueError('需要有效的项目目录和正整数实例编号')
    framework = None
    from importlib.util import find_spec
    if not (project / 'ok').is_dir():
        spec = find_spec('ok')
        if spec and spec.origin:
            framework = Path(spec.origin).resolve().parent.parent
    if framework is None and find_spec('pyappify') is None:
        if local := os.environ.get('LOCALAPPDATA'):
            installed = Path(local) / 'ok-Onmyoji/data/apps/ok-Onmyoji/working'
            if (installed / 'pyappify').is_dir() or (not (project / 'ok').is_dir() and (installed / 'ok').is_dir()):
                framework = installed
    with tempfile.TemporaryDirectory(prefix='ok-probe-') as name:
        root = Path(name).resolve()
        if config_dir is not None:
            source = Path(config_dir).resolve(strict=True)
            if not source.is_dir():
                raise ValueError('配置来源必须是实例配置目录')
            target = root / 'configs'
            if instance != 1:
                target /= f'instance_{instance}'
            target.mkdir(parents=True)
            for path in source.glob('*.json'):
                if path.is_file() and not path.is_symlink():
                    shutil.copyfile(path, target / path.name)
        for catalog in (project / 'i18n').glob('*/LC_MESSAGES/*.mo'):
            target = root / catalog.relative_to(project)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(catalog, target)

        env = os.environ.copy()
        # 避免继承启动器的外部 app.json 路径及其读取线程。
        env.pop('PYAPPIFY_APP_JSON_PATH', None)
        for key in ('HOME', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'XDG_CACHE_HOME',
                    'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'TEMP', 'TMP', 'TMPDIR'):
            path = root / key
            path.mkdir()
            env[key] = str(path)
        env.update(QT_QPA_PLATFORM='offscreen', OK_INSTANCE=str(instance), OK_PROBE_ROOT=str(root))
        # 子进程直接调用本文件的函数，命令行入口始终先新建临时目录。
        worker = (
            "import json, runpy, sys; from pathlib import Path; "
            "probe, project, framework = sys.argv[1:]; "
            "result = runpy.run_path(probe)['_worker'](Path(project), framework); "
            "Path('result.json').write_text(json.dumps(result), encoding='utf-8')"
        )
        command = [sys.executable, '-I', '-B', '-X', 'utf8', '-c', worker,
                   str(Path(__file__).resolve()), str(project), str(framework or '')]
        result = subprocess.run(command, cwd=root, env=env, capture_output=True, timeout=90)
        if result.returncode:
            errors = result.stderr.decode('utf-8', errors='replace').strip().splitlines()
            raise RuntimeError(errors[-1] if errors else f'子进程退出码 {result.returncode}')
        return json.loads((root / 'result.json').read_text(encoding='utf-8'))


def _shell_binding_available():
    """总控窗（main.py --shell）的 dock 绑定是否装好：缺包只提示，不算启动失败。"""
    try:
        import PySide6QtAds  # noqa: F401
        return True
    except ImportError:
        return False


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--config-dir', type=Path, help='只读复制此实例目录下的 JSON 配置')
    parser.add_argument('--instance', type=int, default=1)
    args = parser.parse_args()
    counts = run_probe(args.project_root, config_dir=args.config_dir, instance=args.instance)
    shell_note = '总控窗依赖齐' if _shell_binding_available() else '缺 PySide6-QtAds（总控窗不可用）'
    print(f"离线启动检查通过：{counts['onetime_tasks']} 个手动任务，"
          f"{counts['trigger_tasks']} 个后台任务；截图保留策略通过；{shell_note}。")
