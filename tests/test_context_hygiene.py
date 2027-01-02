"""同进程多实例语境卫生守卫：静态扫描防全局 og / communicate 回流。

规则：
1. ok/ui/、ok/core/、src/ui/ 下 .py 文件的类体内不允许出现裸 `og.<attr>` 或模块级
   `communicate.<attr>`（排除 import 行、注释/文档串、实例/形参属性如 `self.og` /
   `app.og` / `self.communicate`、默认参数 `og=None` / `communicate=None` 及回退赋值）。
   合理的框架/进程级基础设施文件固化在白名单并注明原因。
2. src/tasks/ 下不允许 `from ok import og`（白名单为空）。
"""
import ast
import io
import os
import re
import tokenize
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SCAN_ROOTS = ('ok/ui', 'ok/core', 'src/ui')
TASKS_ROOT = 'src/tasks'

# 类体内允许出现裸 og. / 模块级 communicate. 的白名单（均附原因；新增前先确认无法改走 self.og/self.communicate）
UI_CLASS_WHITELIST = {
    # 进程级独立错误弹窗：确认后显式退出整个进程（og.app.quit）并发全局 start_success
    'ok/ui/qt/MessageWindow.py',
    # 框架全局事件总线定义与 Qt 事件分发器基础设施
    'ok/ui/qt/Communicate.py',
    'ok/ui/qt/events.py',
    # 框架设置分组工具（类体已隔离，保留为框架基础设施白名单）
    'ok/ui/qt/settings/config_section.py',
    # 旧版/插件自定义 Tab 兼容基类：未注入 app/executor 时回退模块级 og
    'ok/ui/qt/widget/Tab.py',
    'ok/ui/qt/widget/CustomTab.py',
}

UI_CLASS_WHITELIST_PREFIXES = (
    # 无状态 UI 基础控件库
    'ok/ui/qt/kit/',
)

TASKS_WHITELIST = set()

_SKIP_TOKEN_TYPES = (
    tokenize.NL,
    tokenize.NEWLINE,
    tokenize.COMMENT,
    tokenize.INDENT,
    tokenize.DEDENT,
    tokenize.ENCODING,
)
_FROM_OK_IMPORT_OG = re.compile(r'^\s*from\s+ok\s+import\b.*\bog\b')


def _is_whitelisted(rel_path, whitelist, prefixes=()):
    if rel_path in whitelist:
        return True
    return any(rel_path.startswith(prefix) for prefix in prefixes)


def scan_source_class_bare_refs(source, rel_path='<memory>'):
    """扫描单个 Python 源码字符串中所有类体内的裸 og.<attr> / communicate.<attr>。"""
    tree = ast.parse(source, filename=rel_path)
    class_ranges = [
        (node.lineno, node.end_lineno or node.lineno, node.name)
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef)
    ]
    if not class_ranges:
        return []

    lines = source.splitlines()
    tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    violations = []

    for idx, tok in enumerate(tokens):
        if tok.type != tokenize.NAME or tok.string not in ('og', 'communicate'):
            continue
        lineno = tok.start[0]
        owner_cls = None
        for start, end, cls_name in class_ranges:
            if start <= lineno <= end:
                owner_cls = cls_name
                break
        if owner_cls is None:
            continue

        prev_tok = next(
            (tokens[j] for j in range(idx - 1, -1, -1) if tokens[j].type not in _SKIP_TOKEN_TYPES),
            None,
        )
        next_tok = next(
            (tokens[j] for j in range(idx + 1, len(tokens)) if tokens[j].type not in _SKIP_TOKEN_TYPES),
            None,
        )
        # 排除属性访问（self.og / cls.og / app.og / self.communicate 等）与 def/class 名
        if prev_tok is not None and prev_tok.string == '.':
            continue
        if prev_tok is not None and prev_tok.type == tokenize.NAME and prev_tok.string in ('def', 'class'):
            continue
        # 只拦截裸 og.<attr> / communicate.<attr>（放行 og=None、else og、from ok import og 等）
        if next_tok is None or next_tok.string != '.':
            continue

        attr_tok = next(
            (tokens[j] for j in range(idx + 1, len(tokens))
             if tokens[j].type not in _SKIP_TOKEN_TYPES and tokens[j].string != '.'),
            None,
        )
        attr_name = attr_tok.string if attr_tok is not None else ''

        raw_line = lines[lineno - 1].strip()
        if raw_line.startswith('from ') or raw_line.startswith('import '):
            continue
        if raw_line.startswith('#'):
            continue

        violations.append(f'{rel_path}:{lineno} [{owner_cls}] {tok.string}.{attr_name} | {raw_line}')

    return violations


def scan_file_class_bare_refs(rel_path):
    abs_path = os.path.join(REPO_ROOT, rel_path)
    with io.open(abs_path, encoding='utf-8') as f:
        return scan_source_class_bare_refs(f.read(), rel_path)


def scan_source_tasks_ok_og_imports(source, rel_path='<memory>'):
    """扫描源码中是否存在 `from ok import og`（含多导入项与别名）。"""
    tree = ast.parse(source, filename=rel_path)
    violations = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == 'ok':
            if any(alias.name == 'og' for alias in node.names):
                violations.append(f'{rel_path}:{node.lineno} from ok import og')
    return violations


def _iter_py_files(rel_root):
    base = os.path.join(REPO_ROOT, rel_root)
    if not os.path.isdir(base):
        return []
    found = []
    for root, _dirs, files in os.walk(base):
        for fn in files:
            if fn.endswith('.py'):
                rel = os.path.relpath(os.path.join(root, fn), REPO_ROOT).replace(os.sep, '/')
                found.append(rel)
    return sorted(found)


class ContextHygieneTest(unittest.TestCase):
    """多实例语境隔离静态守卫。"""

    def test_no_bare_og_or_communicate_in_class_bodies(self):
        violations = []
        for rel_root in SCAN_ROOTS:
            for rel_path in _iter_py_files(rel_root):
                if _is_whitelisted(rel_path, UI_CLASS_WHITELIST, UI_CLASS_WHITELIST_PREFIXES):
                    continue
                violations.extend(scan_file_class_bare_refs(rel_path))
        self.assertEqual(
            violations,
            [],
            '类体内发现裸 og./communicate. 引用（同进程多实例下会串台或空指针），'
            '请改用 self.og / self.communicate 或经构造参数注入：\n' + '\n'.join(violations),
        )

    def test_no_from_ok_import_og_in_src_tasks(self):
        violations = []
        for rel_path in _iter_py_files(TASKS_ROOT):
            if rel_path in TASKS_WHITELIST:
                continue
            abs_path = os.path.join(REPO_ROOT, rel_path)
            with io.open(abs_path, encoding='utf-8') as f:
                violations.extend(scan_source_tasks_ok_og_imports(f.read(), rel_path))
        self.assertEqual(
            violations,
            [],
            'src/tasks/ 下禁止 from ok import og（白名单为空）：\n' + '\n'.join(violations),
        )

    def test_scanner_detects_bare_and_ignores_scoped_and_comments(self):
        sample = """
from ok import og
from ok.core.events import communicate

def helper(og=None, communicate=None):
    # og.app in comment
    "communicate.log in docstring"
    return og, communicate

class CleanWidget:
    def __init__(self, app=None, og=None, communicate=None):
        self.og = app.og if app is not None else og
        self.communicate = app.communicate if app is not None else communicate
        self.communicate.log.connect(self._on_log)
        from ok import og as _unused

    def ok_method(self):
        return self.og.app.tr('hi')

class LeakyWidget:
    def bad(self):
        og.app.quit()
        communicate.frame.emit()
"""
        hits = scan_source_class_bare_refs(sample, 'sample.py')
        self.assertEqual(len(hits), 2, hits)
        self.assertIn('og.app', hits[0])
        self.assertIn('communicate.frame', hits[1])

        bad_task = "from ok import Logger, og as global_og\n"
        self.assertEqual(len(scan_source_tasks_ok_og_imports(bad_task, 't.py')), 1)
        clean_task = "# from ok import og\nfrom ok import Logger\n"
        self.assertEqual(scan_source_tasks_ok_og_imports(clean_task, 't.py'), [])
        self.assertTrue(_FROM_OK_IMPORT_OG.search('from ok import og'))


if __name__ == '__main__':
    unittest.main()
