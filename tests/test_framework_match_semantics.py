# -*- coding: utf-8 -*-
"""框架匹配语义契约（AST 静态审计 src/，不依赖 ok 框架）：
①框架 ocr/wait_ocr/wait_click_ocr/find_* 对 str match 是全等语义，正则必须
  re.compile——裸 '^确定$' 曾永不命中，刷新确认弹窗在屏仍报「未见」→带模态切寮
  页签卡死（338 实帧事故）。仓库自有 ocr_and_click 会把 str 编译成正则，不受限。
②框架 wait_condition 把 time_out=0 回退成 10 秒缺省——「单帧探测」传 0 曾致
  进探索地图后空烧 10 秒才点突破。单帧请走 find_one 或 0<time_out<1。
两类字面量模式再现即失败；确需等值匹配带元字符的字面量（玩家名等）时加入
ALLOWLIST 并注释原因。
③find_one 默认 limit=1 只对 CCOEFF 走 minMaxLoc 全局最大；掩膜 CCORR 等其余
  方法走 NMS 后按空间序截断——丢弃最高分命中、留下最靠左上的过阈点（掩膜
  CCORR 地板分高，阈给低必踩框角落，阴阳寮入口探针 0.78 假象事故）。带
  mask_function/match_method 的调用一律走 BaseOmjTask.find_best_feature。
"""
import ast
import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC = REPO_ROOT / 'src'

EQ_CALLS = {'ocr', 'wait_ocr', 'wait_click_ocr', 'find_one', 'find_feature',
            'find_features', 'wait_feature', 'wait_click_feature'}
WAIT_CALLS = {'wait_ocr', 'wait_feature', 'wait_click_feature', 'wait_click_ocr', 'wait_until'}
MASKY_CALLS = {'find_one'}
MASKY_KWARGS = {'mask_function', 'match_method'}
REGEXY = re.compile(r'[\\^$|*+?()\[\]{}]')

# (相对路径, 行号, 调用名)：等值匹配/零超时的已审豁免项，新增需注释依据
ALLOWLIST = set()


def _audit():
    issues = []
    for path in sorted(SRC.rglob('*.py')):
        tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        rel = path.relative_to(SRC).as_posix()
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            name = node.func.attr
            where = (rel, node.lineno, name)
            if name in EQ_CALLS:
                for kw in node.keywords:
                    v = kw.value
                    if kw.arg != 'match':
                        continue
                    literals = ([v] if isinstance(v, ast.Constant) and isinstance(v.value, str)
                                else v.elts if isinstance(v, (ast.List, ast.Tuple)) else [])
                    for lit in literals:
                        if isinstance(lit, ast.Constant) and isinstance(lit.value, str) \
                                and REGEXY.search(lit.value) and where not in ALLOWLIST:
                            issues.append(('等值匹配收到正则str（须re.compile）',
                                           rel, node.lineno, name, repr(lit.value)))
            if name in WAIT_CALLS:
                for kw in node.keywords:
                    v = kw.value
                    if kw.arg == 'time_out' and isinstance(v, ast.Constant) and v.value == 0 \
                            and where not in ALLOWLIST:
                        issues.append(('阻塞等待 time_out=0（框架回退10秒）',
                                       rel, node.lineno, name, ''))
                if name == 'wait_until' and len(node.args) >= 2 \
                        and isinstance(node.args[1], ast.Constant) and node.args[1].value == 0 \
                        and where not in ALLOWLIST:
                    issues.append(('阻塞等待位置超时0（框架回退10秒）',
                                   rel, node.lineno, name, ''))
            if name in MASKY_CALLS:
                for kw in node.keywords:
                    if kw.arg in MASKY_KWARGS:
                        issues.append(('find_one 带掩膜/非常规方法（须走 find_best_feature）',
                                       rel, node.lineno, name, kw.arg))
    return issues


class FrameworkMatchSemanticsTest(unittest.TestCase):
    def test_no_regex_str_into_equality_match(self):
        issues = [i for i in _audit() if i[0].startswith('等值匹配')]
        self.assertEqual(issues, [], '\n'.join(map(str, issues)))

    def test_no_zero_timeout_into_blocking_waits(self):
        issues = [i for i in _audit() if '回退10秒' in i[0]]
        self.assertEqual(issues, [], '\n'.join(map(str, issues)))

    def test_no_mask_or_custom_method_into_find_one(self):
        issues = [i for i in _audit() if i[0].startswith('find_one 带掩膜')]
        self.assertEqual(issues, [], '\n'.join(map(str, issues)))


if __name__ == '__main__':
    unittest.main()
