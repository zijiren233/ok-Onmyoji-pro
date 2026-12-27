# -*- coding: utf-8 -*-
"""阴阳寮宴会的桩流程：进寮看宴会在不在进行、按设置代开（料理没筹备完、次数用完、被别的寮集体
活动挡住）、设好式神轮换、挂机到进度走满。锚点均为真实帧实测中心。
需 ok-script 框架环境运行（缺失时整模块跳过）：

    python -m unittest tests.test_banquet_flow
"""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from tests._support import OK_AVAILABLE, requires_ok

if OK_AVAILABLE:
    from ok import TaskDisabledException
    from src.tasks import BanquetTask as banquet_module
    from src.tasks.BanquetTask import BanquetTask
    from src.tasks.mixins import navigation
    from tests.test_team_hub import FakePrimitives

# 实测锚点（素材库帧归一化中心）
HALL_INFO = (0.938, 0.957, '寮信息')            # 寮首页底栏
HALL = [HALL_INFO]
SHRINE = [(0.783, 0.268, '阴阳寮宴会')]          # 寮神社排期板第一行最右的卡
PAGE_TITLE = (0.486, 0.050, '宴会料理')         # 料理页标题
READY = (0.600, 0.355, '全部料理已经完成，可随时开启宴会')
COUNT = (0.552, 0.513, '本周开启次数：0/2')
OPEN_PROMPT = [(0.500, 0.314, '即将在宴会中食用以下料理：'),
               (0.524, 0.550, '取消'), (0.693, 0.550, '确定')]
BUSY = (0.491, 0.330, '同一时间只能开启个阴阳寮集体活动。')   # 提示：OCR 吞了「一」
ROTATE = (0.797, 0.284, '轮换')                  # 挂卡面板右上的木牌
ROTATE_PAGE = [ROTATE, (0.498, 0.614, '退出此界面后开始自动轮换')]
SWAP_PAGE = [(0.504, 0.098, '宴会式神轮换'), (0.602, 0.592, '一键放入')]
BACK = (0.04, 0.06)                              # 左上返回箭头（BACK_BOX 中心）
OPEN_POINT = BanquetTask.OPEN_POINT
SWAP_OK = BanquetTask.SWAP_OK_POINT


def progress(done, total=10):
    return (0.053, 0.134, f'宴会进度:{done}/{total}')


def _fake_task(**config):
    class FakeBanquet(FakePrimitives, BanquetTask):
        frame = None

    task = FakeBanquet()
    task.frame = None
    task._enabled = True
    task.config = {"Open Banquet": False, **config}
    task._humanize_reset = lambda: None
    task.log_summary = lambda *a, **k: None
    task.log_info, task.log_warning, task.info_set = Mock(), Mock(), Mock()
    task.enter_lodge = lambda: task.clicks.append(('nav', 'lodge')) or True
    task.in_home_and_back = lambda: task.clicks.append(('nav', 'home')) or True
    task._back_home_after_task = lambda: task.clicks.append(('nav', 'back_home'))
    # 流程自己回过庭院就算在主页：基类收尾的兜底看一眼在主页，不再走一遍
    task._home_visible = lambda *a, **k: ('nav', 'back_home') in task.clicks
    task.enter_shrine = lambda: task.clicks.append(('nav', 'shrine')) or task.on_click('nav', 'shrine') or True
    return task


def _logged(mock):
    return '\n'.join(str(call.args[0]) for call in mock.call_args_list)


class _Clock:
    """假时钟：桩的 sleep 推进它；确认窗（navigation.time）与挂机计时（任务模块的 time）同源。"""

    t = 1000.0

    @classmethod
    def time(cls):
        return cls.t


class _World:
    """点击驱动的页面状态机。banquet=进寮时的进度（None=寮里没有宴会）；busy=开席被别的寮集体
    活动挡住；toast_life=集体活动提示停几次等待后淡出（None=不淡出）。"""

    def __init__(self, task, *, banquet=None, bubble=READY, count=COUNT, busy=False, toast_life=None):
        self.task, self.busy, self.toast_life = task, busy, toast_life
        self.bubble, self.count = bubble, count
        self.started = False
        self.done = banquet           # 当前宴会进度；None=没在宴会中
        self.end_after = None         # 设了就在这么多次轮询后散场（进度条消失）
        self.polls = 0
        task.texts = list(HALL) + ([progress(banquet)] if banquet else [])
        task.on_click = self.click
        task.sleep = self.sleep

    def show(self, texts):
        self.task.texts = list(texts)

    def hall(self):
        self.show(HALL + ([progress(self.done)] if self.done else []))

    def click(self, kind, key):
        page = self.task.texts
        if kind == 'nav' and key == 'shrine':
            self.show(SHRINE)
        elif kind == 'ocr' and key == '阴阳寮宴会':
            self.show([PAGE_TITLE, self.bubble, self.count])
        elif kind == 'rel' and key == OPEN_POINT:
            self.show(page + OPEN_PROMPT)
        elif kind == 'ocr' and key == '确定':
            if self.busy:
                self.show([PAGE_TITLE, self.bubble, self.count, *OPEN_PROMPT, BUSY])
            else:
                self.started, self.done = True, 1
                self.show([PAGE_TITLE, self.bubble, self.count])
        elif kind == 'ocr' and key == '取消':
            self.show([PAGE_TITLE, self.bubble, self.count])
        elif kind == 'rel' and key == BACK:
            if PAGE_TITLE in page or ROTATE in page or SWAP_PAGE[0] in page:
                self.hall()
        elif kind == 'rel' and key == BanquetTask.SLOT_POINTS[0]:
            self.show(ROTATE_PAGE)
        elif kind == 'ocr' and key == '轮换':
            self.show(SWAP_PAGE)
        elif kind == 'ocr' and key == '一键放入':
            self.show(page + [(0.756, 0.188, '数量50/50')])
        elif kind == 'rel' and key == SWAP_OK:
            self.show(ROTATE_PAGE)

    def sleep(self, seconds):
        _Clock.t += seconds
        if self.toast_life and BUSY in self.task.texts:
            self.toast_life -= 1
            if not self.toast_life:
                self.task.remove_text(BUSY[2])
        if self.done and HALL_INFO in self.task.texts:
            self.polls += 1
            self.done = None if self.end_after == self.polls else min(10, self.done + 1)
            self.hall()


@requires_ok
class BanquetConfigTest(unittest.TestCase):
    def test_open_banquet_is_off_by_default(self):
        task = BanquetTask(SimpleNamespace(scene=None), None)
        self.assertEqual(task.name, "日常-寮内-宴会")
        self.assertIs(task.default_config["Open Banquet"], False)
        self.assertIn("Open Banquet", task.config_description)
        self.assertEqual(task.config_type, {})     # 布尔项不需要选项类型


@requires_ok
class BanquetFlowTest(unittest.TestCase):
    """进寮 → 看进度/代开 → 轮换 → 挂机。"""

    def setUp(self):
        self.real_times = (navigation.time, banquet_module.time)
        navigation.time, banquet_module.time = _Clock, _Clock
        _Clock.t = 1000.0

    def tearDown(self):
        navigation.time, banquet_module.time = self.real_times

    def test_no_banquet_without_open_finishes_quietly(self):
        """没勾代开而寮里没有宴会：只进寮看一眼，按无事可做收尾，不告警。"""
        task = _fake_task()
        _World(task)
        self.assertTrue(task.run())
        self.assertEqual(task.clicks, [('nav', 'home'), ('nav', 'lodge'), ('nav', 'back_home')])
        self.assertIn('不代开', _logged(task.log_info))
        self.assertEqual(task.log_warning.call_args_list, [])

    def test_banquet_in_progress_attends_without_opening(self):
        """寮里已在宴会中：不进神社、不点开启，设好轮换后挂到 10/10。"""
        task = _fake_task(**{"Open Banquet": True})
        _World(task, banquet=5)
        self.assertTrue(task.run())
        self.assertEqual(task.clicks, [
            ('nav', 'home'), ('nav', 'lodge'),
            ('rel', BanquetTask.SLOT_POINTS[0]), ('ocr', '轮换'), ('ocr', '一键放入'), ('rel', SWAP_OK),
            ('rel', BACK), ('nav', 'back_home')])
        self.assertIn('式神轮换已设好', _logged(task.log_info))
        self.assertIn('赴宴结束', _logged(task.log_info))
        self.assertEqual(task.log_warning.call_args_list, [])

    def test_open_enabled_starts_the_banquet_then_attends(self):
        task = _fake_task(**{"Open Banquet": True})
        _World(task)
        self.assertTrue(task.run())
        self.assertEqual(task.clicks, [
            ('nav', 'home'), ('nav', 'lodge'), ('nav', 'shrine'), ('ocr', '阴阳寮宴会'),
            ('rel', OPEN_POINT), ('ocr', '确定'), ('rel', BACK),
            ('rel', BanquetTask.SLOT_POINTS[0]), ('ocr', '轮换'), ('ocr', '一键放入'), ('rel', SWAP_OK),
            ('rel', BACK), ('nav', 'back_home')])
        self.assertIn('宴会已开启', _logged(task.log_info))
        self.assertEqual(task.log_warning.call_args_list, [])

    def test_open_blocked_by_another_guild_activity_cancels(self):
        """点「确定」被「同一时间只能开启一个阴阳寮集体活动」挡住：不再重点、点「取消」收场、
        按未完成结束并写明原因。提示只停几秒，淡出以后原因照样说得清、弹窗照样收掉。"""
        for toast_life in (None, 2, 1):
            with self.subTest(toast_life=toast_life):
                task = _fake_task(**{"Open Banquet": True})
                _World(task, busy=True, toast_life=toast_life)
                self.assertFalse(task.run())
                self.assertEqual(task.clicks.count(('ocr', '确定')), 1)
                self.assertEqual(task.clicks, [
                    ('nav', 'home'), ('nav', 'lodge'), ('nav', 'shrine'), ('ocr', '阴阳寮宴会'),
                    ('rel', OPEN_POINT), ('ocr', '确定'), ('ocr', '取消'), ('rel', BACK),
                    ('nav', 'back_home')])
                self.assertIn('别的集体活动', _logged(task.log_warning))
                self.assertIn('宴会没开成', _logged(task.log_warning))
                self.assertNotIn('没开成', _logged(task.log_info))

    def test_confirm_that_leaves_the_prompt_open_fails_and_cancels(self):
        """没看到冲突提示但弹窗不关（点「确定」没有反应）：窗内按首点被吞补点一次，仍不关就
        点「取消」收场、按未完成结束。"""
        task = _fake_task(**{"Open Banquet": True})
        world = _World(task)

        def stuck(kind, key):
            if key in (OPEN_POINT, '确定'):
                world.show([PAGE_TITLE, READY, COUNT, *OPEN_PROMPT])
            else:
                world.click(kind, key)

        task.on_click = stuck
        self.assertFalse(task.run())
        self.assertEqual(task.clicks.count(('ocr', '确定')), 2)   # 窗内没关，按首点被吞补点一次
        self.assertEqual(task.clicks.count(('ocr', '取消')), 1)
        self.assertIn('开启弹窗还在', _logged(task.log_warning))
        self.assertNotIn('别的集体活动', _logged(task.log_warning))

    def test_dishes_not_ready_fail_with_the_page_text(self):
        task = _fake_task(**{"Open Banquet": True})
        _World(task, bubble=(0.600, 0.355, '料理筹备中，请稍候'))
        self.assertFalse(task.run())
        self.assertNotIn(('rel', OPEN_POINT), task.clicks)
        self.assertIn('还没筹备完', _logged(task.log_warning))
        self.assertIn('料理筹备中', _logged(task.log_warning))
        self.assertEqual(task.clicks[-2:], [('rel', BACK), ('nav', 'back_home')])

    def test_weekly_opens_used_up_fail_without_clicking(self):
        task = _fake_task(**{"Open Banquet": True})
        _World(task, count=(0.552, 0.513, '本周开启次数：2/2'))
        self.assertFalse(task.run())
        self.assertNotIn(('rel', OPEN_POINT), task.clicks)
        self.assertIn('次数已经用完', _logged(task.log_warning))

    def test_missing_confirm_dialog_fails(self):
        """没有开启权限等：点了「开启」没有确认弹窗 → 不盲点，按未完成结束。"""
        task = _fake_task(**{"Open Banquet": True})
        world = _World(task)
        task.on_click = lambda kind, key: None if key == OPEN_POINT else world.click(kind, key)
        self.assertFalse(task.run())
        self.assertNotIn(('ocr', '确定'), task.clicks)
        self.assertNotIn(('ocr', '取消'), task.clicks)
        self.assertIn('没看到确认弹窗', _logged(task.log_warning))

    def test_schedule_card_entry_does_not_reenter_the_lodge(self):
        task = _fake_task(**{"Open Banquet": True})
        _World(task)
        seen = []
        real = task.enter_lodge_schedule_card
        task.enter_lodge_schedule_card = lambda *a, **kw: seen.append(kw) or real(*a, **kw)
        task.enter_lodge = lambda: self.fail('已经在寮首页，不该再从庭院进寮')
        task.enter_shrine = lambda: False          # 神社没点到：排期卡找不到 → 代开失败
        self.assertFalse(task._open_banquet())
        self.assertEqual(seen, [{'enter_lodge': False}])

    def test_hall_with_a_covered_bottom_bar_is_not_backed_out_of(self):
        """宴会在进行、底栏被横幅盖住（读不到「寮信息」）：凭左上的「宴会进度」认出还在寮首页，
        不点返回——寮首页自己的返回箭头会退出寮；挂卡面板后面也露着进度，靠「轮换」木牌分开。"""
        task = _fake_task()
        task.texts = [progress(4)]
        self.assertTrue(task._back_to_hall())
        self.assertEqual(task.clicks, [])
        task.texts = [progress(4), ROTATE]
        self.assertFalse(task._back_to_hall())
        self.assertEqual(task.clicks, [('rel', BACK)] * 3)
        self.assertIn('没能回到寮首页', _logged(task.log_warning))

    def test_back_button_waits_for_a_covering_banner_to_clear(self):
        """回到寮首页时底栏先被盖了一下：等它过去再认，认出来就不点返回。"""
        task = _fake_task()
        task.texts = [PAGE_TITLE]
        real_wait_until = task.wait_until
        task.wait_until = lambda condition, **kw: (world.show(HALL + [progress(3)]), real_wait_until(condition, **kw))[1]
        world = _World.__new__(_World)
        world.task, world.done = task, 3
        self.assertTrue(task._back_to_hall())
        self.assertEqual(task.clicks, [])

    # ---- 进寮 / 轮换 ----
    def test_lodge_entry_failure_returns_false_and_goes_home(self):
        task = _fake_task()
        _World(task)
        task.enter_lodge = lambda: False
        self.assertFalse(task.run())
        self.assertEqual(task.clicks, [('nav', 'home'), ('nav', 'back_home')])
        self.assertEqual(task.log_warning.call_args_list, [])   # 进不去的原因由 enter_lodge 自己写，这里不再重复

    def test_a_progress_that_is_still_drawing_is_waited_for(self):
        """刚进寮首页左上角还没画全，第一眼读不到「宴会进度」：稍等再读，读到了就照常赴宴，
        不当成「寮里没有宴会」。"""
        task = _fake_task()
        world = _World(task)
        real, reads = task._banquet_progress, []

        def progress():
            reads.append(1)
            if len(reads) > 1 and world.done is None:
                world.done = 5
                world.hall()
            return real()

        task._banquet_progress = progress
        self.assertTrue(task.run())
        self.assertIn('赴宴', _logged(task.log_info))
        self.assertNotIn('不代开', _logged(task.log_info))

    def test_a_banquet_that_starts_while_the_open_was_refused_is_still_attended(self):
        """代开被挡住、点「取消」收场的同时宴会却开起来了（比如别人同时开的）：回寮首页再读一眼，
        读到「宴会进度」就照常赴宴，不按未完成结束。"""
        task = _fake_task(**{"Open Banquet": True})
        world = _World(task, busy=True)
        real_click = world.click

        def click(kind, key):
            real_click(kind, key)
            if key == '取消':
                world.done = 3

        task.on_click = click
        self.assertTrue(task.run())
        self.assertIn('别的集体活动', _logged(task.log_warning))
        self.assertIn('赴宴结束', _logged(task.log_info))
        self.assertNotIn('宴会没开成', _logged(task.log_warning))

    def test_an_open_that_never_shows_the_progress_fails_with_its_own_reason(self):
        """开启弹窗关掉了、寮首页左上却一直没出现「宴会进度」：多等一会儿，还没有就按未完成结束，
        日志写明是开了没起来，不是被挡住。"""
        task = _fake_task(**{"Open Banquet": True})
        world = _World(task)
        real_click = world.click

        def click(kind, key):
            if key == '确定':
                world.show([PAGE_TITLE, READY, COUNT])        # 弹窗关了，宴会却没起来
            else:
                real_click(kind, key)

        task.on_click = click
        self.assertFalse(task.run())
        self.assertIn('一直没出现「宴会进度」', _logged(task.log_warning))
        self.assertNotIn('别的集体活动', _logged(task.log_warning))

    def test_rotation_setup_failure_only_warns_and_still_waits(self):
        """挂卡点不开轮换界面：三张挂卡各试一次，告警后照常挂机（只给当前出战的式神吃经验）。"""
        task = _fake_task()
        _World(task, banquet=3)
        task.on_click = lambda kind, key: None
        self.assertTrue(task.run())
        self.assertEqual([c for c in task.clicks if c[0] == 'rel'],
                         [('rel', point) for point in BanquetTask.SLOT_POINTS])
        self.assertIn('没打开轮换界面', _logged(task.log_warning))
        self.assertIn('式神轮换没设好', _logged(task.log_warning))

    # ---- 挂机 ----
    def test_banquet_ending_early_finishes_with_a_warning(self):
        """进度没走满宴会就散了（左上的「宴会进度」没了、人还在寮首页）：按已完成收尾。"""
        task = _fake_task()
        world = _World(task, banquet=5)
        world.end_after = 1
        self.assertTrue(task._wait_banquet())
        self.assertIn('没走到满', _logged(task.log_warning))
        self.assertEqual(task.clicks, [])

    def test_stopping_while_waiting_raises(self):
        task = _fake_task()
        _World(task, banquet=2)
        task.sleep = lambda seconds: setattr(task, '_enabled', False)
        with self.assertRaises(TaskDisabledException):
            task._wait_banquet()

    def test_progress_never_read_fails(self):
        task = _fake_task()
        _World(task)
        self.assertFalse(task._wait_banquet())
        self.assertIn('一直没读到', _logged(task.log_warning))

    def test_a_banquet_seen_at_zero_then_gone_still_counts_as_attended(self):
        """读到过「宴会进度:0/10」之后进度条没了（刚开席就散）：赴过宴，按已完成收尾。"""
        task = _fake_task()
        task.texts = [HALL_INFO, progress(0)]
        task.sleep = lambda seconds: task.texts.__setitem__(slice(None), [t for t in task.texts if t != progress(0)])
        self.assertTrue(task._wait_banquet())
        self.assertIn('最后一次读到 0', _logged(task.log_warning))

    def test_hall_title_is_a_second_anchor_when_the_bottom_bar_is_covered(self):
        """底栏被横幅、卷轴盖住而寮里没有宴会（左上没有进度可认）：顶上的标题「阴阳寮」也说明人在寮首页；
        挂卡、轮换面板开着时不算。"""
        task = _fake_task()
        title = (0.429, 0.057, '阴阳寮')
        for texts, expected in (([title], True), ([title, ROTATE], False), ([title, SWAP_PAGE[0]], False),
                                ([(0.499, 0.055, '烟花')], False)):
            with self.subTest(texts=texts):
                task.texts = list(texts)
                self.assertIs(task._in_hall(), expected)
        task.texts = [title]
        self.assertTrue(task._back_to_hall())
        self.assertEqual(task.clicks, [])

    def test_progress_hidden_by_a_scroll_is_revealed_by_dismissing_it(self):
        """读不到进度也不在寮首页（结算卷轴盖着）：顺手点掉卷轴再看，不算散场。"""
        task = _fake_task()
        world = _World(task, banquet=7)
        world.done = None                           # 进度由卷轴点掉后的画面给，状态机不再推进
        task.texts = [(0.5, 0.3, '获得奖励')]
        task._in_hall = lambda: False
        task.dismiss_reward_scroll = lambda *a, **k: world.show(HALL + [progress(10)])
        self.assertTrue(task._wait_banquet())

    def test_leaving_the_lodge_while_waiting_stops_waiting(self):
        """挂着挂着人不在寮首页了（被顶出去、误退了寮）：既读不到进度也不在寮首页，一分钟就收，
        不空等到上限；赴过宴按已完成收尾，一场没赴上按失败。"""
        for banquet, expected in ((2, True), (None, False)):
            with self.subTest(banquet=banquet):
                task = _fake_task()
                world = _World(task, banquet=banquet)
                task.dismiss_reward_scroll = Mock()
                real_sleep = world.sleep

                def sleep(seconds):
                    real_sleep(seconds)
                    task.texts = [(0.5, 0.9, '庭院')]      # 第一次等待后人已不在寮里

                task.sleep = sleep
                self.assertIs(task._wait_banquet(), expected)
                self.assertIn('不在寮首页', _logged(task.log_warning))
                self.assertEqual(task.dismiss_reward_scroll.call_count, 4)   # 第 3 到第 6 次没读到时各点一次


if __name__ == '__main__':
    unittest.main()
