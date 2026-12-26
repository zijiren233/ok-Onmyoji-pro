"""日常-庭院事务 / 日常-邮件领取 两任务的离线契约测试。

不启动窗口、不截图、不连接游戏；需 ok-script 框架环境（缺失时整模块跳过，
与 test_smoke 同口径）。覆盖：可构造性、配置所有权（无跨任务键）、流程图 DSL
可渲染、定位框常量合法性、当日免重复记账语义、素材路径不进仓库的隐私红线、
任务已注册进 globals/TASK_MAP 的注册口径。
"""
import os
import sys
import unittest
from unittest.mock import Mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import requires_ok as _requires_ok

# 分组 M 三文件（DailyTask 为签到入口补全，同组核对范围）
GROUP_FILES = ("src/tasks/CourtyardAffairTask.py", "src/tasks/MailTask.py", "src/tasks/DailyTask.py")

# 本组任务不得出现的跨任务配置键（预设/换队/邀请类配置归属战斗与邀请任务）
FOREIGN_CONFIG_KEYS = ("Preset Enable", "Team Name", "Group Name", "FindMode", "Friend 1 Tab", "Friend 2 Tab",
                       "Relic Team", "Instant Team", "Card Rule")


def _stub_executor():
    return type("StubExecutor", (), {"scene": None})()


@_requires_ok
class ConstructTest(unittest.TestCase):
    """两任务可构造、任务名与配置声明齐全且不含跨任务键。"""

    def _make(self, cls):
        t = cls(_stub_executor(), None)
        self.assertIsNotNone(t)
        return t

    def test_courtyard_task_constructible(self):
        from src.tasks.CourtyardAffairTask import CourtyardAffairTask

        t = self._make(CourtyardAffairTask)
        self.assertEqual(t.name, "日常-庭院事务")
        for key in ("Refresh Target", "Refresh Limit", "Confirm Dialog"):
            self.assertIn(key, t.default_config, f"缺少配置 {key}")
            self.assertIn(key, t.config_description, f"缺少配置描述 {key}")
        self.assertEqual(t.config_type["Confirm Dialog"]["options"], ["取消", "确认"])
        self.assertGreaterEqual(t.config_type["Refresh Limit"]["min"], 1)

    def test_mail_task_constructible(self):
        from src.tasks.MailTask import MailTask

        t = self._make(MailTask)
        self.assertEqual(t.name, "日常-邮件领取")
        self.assertEqual(t.description, "邮箱一键领取全部邮件奖励")

    def test_failed_claim_still_closes_mail(self):
        from src.tasks.MailTask import MailTask

        task = self._make(MailTask)
        task._humanize_reset = Mock()
        task.in_home_and_back = Mock(return_value=True)
        task._open_mail_page = Mock(return_value=True)
        task._claim_all = Mock(return_value=False)
        task._close_mail_page = Mock(return_value=True)
        task.log_summary = Mock()

        self.assertFalse(task.run())
        task._close_mail_page.assert_called_once_with()

    def test_no_foreign_config_keys(self):
        from src.tasks.CourtyardAffairTask import CourtyardAffairTask
        from src.tasks.MailTask import MailTask

        for cls in (CourtyardAffairTask, MailTask):
            t = self._make(cls)
            for key in FOREIGN_CONFIG_KEYS:
                self.assertNotIn(key, t.default_config, f"{cls.__name__} 不应声明 {key}")


@_requires_ok
class FlowchartTest(unittest.TestCase):
    """两任务 FLOW_CHART 均可通过 DSL 归一化并完整渲染（未注册任务单独渲染）。"""

    def test_flowcharts_render(self):
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from src.ui.flow_dsl import normalize
        from src.ui.flowchart import render_flow_png

        from src.tasks.CourtyardAffairTask import CourtyardAffairTask
        from src.tasks.MailTask import MailTask

        import tempfile
        with tempfile.TemporaryDirectory(prefix='omj_group_m_') as tmp:
            for cls in (CourtyardAffairTask, MailTask):
                with self.subTest(task=cls.__name__):
                    nodes = normalize(cls.FLOW_CHART)
                    self.assertGreater(len(nodes), 0)
                    ok, height = render_flow_png(
                        cls.FLOW_CHART, os.path.join(tmp, f'{cls.__name__}.png'),
                        readme=cls.README or '')
                    self.assertTrue(ok, f"{cls.__name__} 流程图导出失败")
                    self.assertGreater(height, 0)


class BoxConstantsTest(unittest.TestCase):
    """定位框常量必须是合法归一化端点（无需框架，纯常量校验）。"""

    def _iter_boxes(self, cls):
        for name, val in vars(cls).items():
            if name.isupper() and isinstance(val, tuple) and len(val) == 4 \
                    and all(isinstance(v, (int, float)) for v in val):
                yield name, val

    def test_boxes_normalized(self):
        from src.tasks.CourtyardAffairTask import CourtyardAffairTask
        from src.tasks.MailTask import MailTask

        for cls in (CourtyardAffairTask, MailTask):
            for name, box in self._iter_boxes(cls):
                x0, y0, x1, y1 = box
                self.assertTrue(0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1,
                                f"{cls.__name__}.{name} = {box} 不是合法归一化框")

    def test_daily_sign_slip_box_normalized(self):
        from src.tasks.DailyTask import DailyTask

        x0, y0, x1, y1 = DailyTask.SIGN_SLIP_BOX
        self.assertTrue(0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1)


@_requires_ok
class DailyCapSemanticsTest(unittest.TestCase):
    """庭院事务当日免重复记账语义（复用 DailyCapMixin._daily_capped，0 点换日）。

    不调 _mark_daily_capped（首记会触发框架推送截图，stub 执行器无 nullable_frame）；
    记账侧直接写类属性字典，读侧走任务继承的 _daily_capped。"""

    def test_daily_cap_roundtrip(self):
        from datetime import datetime

        from src.tasks.CourtyardAffairTask import CourtyardAffairTask
        from src.tasks.mixins import DailyCapMixin

        old = DailyCapMixin._daily_capped_areas
        try:
            DailyCapMixin._daily_capped_areas = {}
            t = CourtyardAffairTask(_stub_executor(), None)
            today = datetime.now().strftime('%Y-%m-%d')
            self.assertFalse(t._daily_capped("庭院事务"))
            DailyCapMixin._daily_capped_areas["庭院事务"] = today
            self.assertTrue(t._daily_capped("庭院事务"))
            self.assertFalse(t._daily_capped("其他玩法"), "不同玩法互不影响")
            DailyCapMixin._daily_capped_areas["庭院事务"] = "2000-01-01"
            self.assertFalse(t._daily_capped("庭院事务"), "非当日记录不生效（换日失效）")
        finally:
            DailyCapMixin._daily_capped_areas = old


class PrivacyGuardTest(unittest.TestCase):
    """素材库绝对路径/盘符路径不得进仓库文件（截图素材属隐私）。"""

    def test_no_local_paths_in_group_files(self):
        for rel in GROUP_FILES:
            path = os.path.join(REPO_ROOT, rel)
            with open(path, encoding="utf-8") as f:
                text = f.read()
            for marker in (".zcode", "assets\\ok-Onmyoji",
                           "assets/ok-Onmyoji", "ok-Onmyoji\\data"):
                self.assertNotIn(marker, text, f"{rel} 泄露本地素材路径: {marker}")


@_requires_ok
class RegisteredByDesignTest(unittest.TestCase):
    """注册口径：两任务为常规每日编排项，主会话注册后必须出现在 globals 注册表里。"""

    def test_group_tasks_in_task_map(self):
        from src.globals import TASK_MAP
        from src.tasks.CourtyardAffairTask import CourtyardAffairTask
        from src.tasks.MailTask import MailTask

        self.assertIs(TASK_MAP["日常-庭院事务"], CourtyardAffairTask)
        self.assertIs(TASK_MAP["日常-邮件领取"], MailTask)


if __name__ == "__main__":
    unittest.main()
