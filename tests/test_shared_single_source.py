# -*- coding: utf-8 -*-
"""跨任务共享单源的单测：按日状态文件（DailyStateMixin）、「获得奖励」弹窗收口
（BaseOmjTask.dismiss_reward_scroll）、OCR 取首个整数（_first_int 认千分位）、寮神社排期卡
入口编排（HomeNavMixin.enter_lodge_schedule_card），以及各任务调用点改引单源后的回归。
需 ok-script 框架环境运行（缺失时整模块跳过）：

    python -m unittest discover tests
"""
import os
import re
import sys
import tempfile
import unittest
from contextlib import contextmanager
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import OK_AVAILABLE, requires_ok as _requires_ok

if OK_AVAILABLE:
    from src.tasks.BaseOmjTask import BaseOmjTask
    from src.tasks.BondlingTask import BondlingTask
    from src.tasks.DailyTask import DailyTask
    from src.tasks.ExplorationTask import ExplorationTask
    from src.tasks.GameEventsBattleTask import GameEventsBattleTask
    from src.tasks.MailTask import MailTask
    from src.tasks.WantedQuestsTask import WantedQuestsTask
    from src.tasks.mixins.daily_state import DailyStateMixin
    from src.tasks.mixins.navigation import HomeNavMixin
    from tests.test_team_hub import FakeFrame, FakePrimitives, _make_fake

    REWARD_SCROLL_TAP = (0.2, 0.23)      # 基类缺省动作区 REWARD_SCROLL_TAP_RECT 中心
    SCROLL_TITLE = (0.499, 0.217, '获得奖励')     # 高卷轴型（邮件/狭间）：标题靠上
    PANEL_TITLE = (0.5, 0.345, '获得奖励')        # 矮面板型（悬赏/地域鬼王）：标题居中


def _fake_of(task_cls):
    """不链框架 Task.__init__ 的任务桩（FakePrimitives 在前，原语全走可编程桩）；类属性
    frame=None 遮蔽任务的只读 frame 属性——FakePrimitives.__init__ 要给它赋值。"""
    return type('Fake', (FakePrimitives, task_cls), {'frame': None})()


def _recording(task):
    task.warnings = []
    task.log_warning = lambda msg, **kw: task.warnings.append(msg)
    return task


def _taps(task):
    return [c for c in task.clicks if c[0] == 'rel']


@contextmanager
def _window_clock(task):
    """将入口确认窗换成假时钟，并让桩的 sleep 推进它——窗耗尽/补点路径不空转真实秒数。"""
    from src.tasks.mixins import navigation
    real_time, real_sleep = navigation.time, task.sleep

    class Clock:
        t = 1000.0

        @staticmethod
        def time():
            return Clock.t

    def sleep(seconds):
        Clock.t += seconds

    navigation.time, task.sleep = Clock, sleep
    try:
        yield Clock
    finally:
        navigation.time, task.sleep = real_time, real_sleep


@_requires_ok
class DailyStateTest(unittest.TestCase):
    """按日状态文件：同日同戳才有效、原子落盘、读盘宽容。"""

    DAY = '2030-01-05'

    def test_round_trip_and_scope(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'nested', 'state.json')      # 子目录不存在：写盘时建
            self.assertIsNone(DailyStateMixin.load_day_state(path, self.DAY))
            data = {'names': ['甲寮'], 'count': 2}
            DailyStateMixin.save_day_state(path, data, self.DAY, version=1)
            self.assertEqual(data, {'names': ['甲寮'], 'count': 2})   # 不改调用方的 dict
            self.assertEqual(os.listdir(os.path.dirname(path)), ['state.json'])
            loaded = DailyStateMixin.load_day_state(path, self.DAY, version=1)
            self.assertEqual(loaded, {'names': ['甲寮'], 'count': 2, 'day': self.DAY, 'version': 1})
            self.assertIsNone(DailyStateMixin.load_day_state(path, '2030-01-06'))     # 隔日失效
            self.assertIsNone(DailyStateMixin.load_day_state(path, self.DAY, version=2))   # 戳不符（结构版本变了）
            self.assertIsNone(DailyStateMixin.load_day_state(path, self.DAY, version=1, kind='boss'))

    def test_unreadable_or_foreign_file_reads_as_empty(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'state.json')
            for content in ('{bad', '[1, 2]', '"text"', ''):
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(content)
                self.assertIsNone(DailyStateMixin.load_day_state(path, self.DAY), content)
            DailyStateMixin.save_day_state(path, {'n': 1}, '2029-12-31')   # 别的日子的存档
            self.assertIsNone(DailyStateMixin.load_day_state(path, self.DAY))

    def test_unreadable_file_reads_as_empty(self):
        """文件被占用等读不了的情况：按没有存档处理，不抛。"""
        with mock.patch('src.tasks.mixins.daily_state.read_json_file', side_effect=OSError('被占用')):
            self.assertIsNone(DailyStateMixin.load_day_state(os.path.join('d', 'state.json'), self.DAY))

    def test_path_is_config_folder_file(self):
        from types import SimpleNamespace
        task = _fake_of(BaseOmjTask)
        task._executor = SimpleNamespace(config_folder=os.path.join('configs', 'instance_2'))
        self.assertEqual(task.day_state_path('abyss_ledger.json'),
                         os.path.join('configs', 'instance_2', 'abyss_ledger.json'))

    def test_failed_write_leaves_no_tmp(self):
        """写盘中途失败（盘满/占用）：异常照抛给调用方记告警，半截临时文件不留。"""
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'state.json')
            DailyStateMixin.save_day_state(path, {'n': 0}, self.DAY)
            with mock.patch('src.config_store.os.replace', side_effect=OSError('被占用')):
                with self.assertRaises(OSError):
                    DailyStateMixin.save_day_state(path, {'n': 1}, self.DAY)
            self.assertEqual(os.listdir(d), ['state.json'])
            self.assertEqual(DailyStateMixin.load_day_state(path, self.DAY)['n'], 0)


@_requires_ok
class RewardScrollTest(unittest.TestCase):
    """「获得奖励」通用弹窗收口：公共框认两种标题位置、全词门控、点到消失为止。"""

    def _task(self, texts=()):
        task = _recording(_fake_of(BaseOmjTask))
        task.texts = list(texts)
        return task

    def test_absent_returns_none_without_click(self):
        task = self._task([])
        self.assertIsNone(task.dismiss_reward_scroll())
        self.assertEqual(task.clicks, [])

    def test_host_page_reward_text_does_not_open(self):
        """宿主页面上的「奖励」类文字（奖励页表头、领取确认弹窗）不算弹窗：全词门控。"""
        for text in ('奖励', '已领取', '或鬼王奖励', '获得'):
            task = self._task([(0.5, 0.3, text)])
            self.assertIsNone(task.dismiss_reward_scroll(), text)
            self.assertEqual(task.clicks, [])

    def test_both_title_positions_closed_by_one_tap(self):
        for title in (SCROLL_TITLE, PANEL_TITLE):
            task = self._task([title])
            task.on_click = lambda kind, key: setattr(task, 'texts', [])
            self.assertTrue(task.dismiss_reward_scroll(), title)
            self.assertEqual(_taps(task), [('rel', REWARD_SCROLL_TAP)])

    def test_persists_retries_then_reports_false(self):
        task = self._task([PANEL_TITLE])
        with _window_clock(task):
            self.assertFalse(task.dismiss_reward_scroll(attempts=3))
        self.assertEqual(_taps(task), [('rel', REWARD_SCROLL_TAP)] * 3)
        self.assertEqual(len(task.warnings), 1)
        self.assertEqual(task.snapshots, ['获得奖励卷轴-未关'])
        task = self._task([SCROLL_TITLE])
        with _window_clock(task):
            self.assertFalse(task.dismiss_reward_scroll(what="清扫奖励卷轴"))
        self.assertEqual(task.snapshots, ['清扫奖励卷轴-未关'])       # 留证标签跟随调用方

    def test_custom_tap_rect_and_wait(self):
        task = self._task([SCROLL_TITLE])
        task.on_click = lambda kind, key: setattr(task, 'texts', [])
        probes = []
        real_wait = task.wait_ocr

        def wait_ocr(box=None, match=None, time_out=0, **kw):
            probes.append((match.pattern, time_out))
            return real_wait(box=box, match=match, time_out=time_out, **kw)

        task.wait_ocr = wait_ocr
        self.assertTrue(task.dismiss_reward_scroll(time_out=1.5, tap_rect=(0.42, 0.57, 0.58, 0.63)))
        self.assertEqual(probes[0], ('获得奖励', 1.5))              # time_out>0：先等它弹出
        self.assertEqual(_taps(task), [('rel', (0.5, 0.6))])       # 弹窗内空白条（调用方自带）


@_requires_ok
class FirstIntTest(unittest.TestCase):
    """OCR 文本取首个整数：千分位逗号（半角/全角）先剥。"""

    def test_comma_thousands(self):
        first = BaseOmjTask._first_int
        self.assertEqual(first('3,083,419'), 3083419)
        self.assertEqual(first('1，234'), 1234)
        self.assertEqual(first('12/30'), 12)
        self.assertEqual(first('剩余 5'), 5)

    def test_missing_returns_default(self):
        first = BaseOmjTask._first_int
        self.assertIsNone(first(''))
        self.assertIsNone(first(None))
        self.assertEqual(first('无数字', 0), 0)


@_requires_ok
class LodgeScheduleCardTest(unittest.TestCase):
    """寮神社排期卡入口编排：排期板下移一屏再找（scroll_board）/ 不下移直接按找不到收。"""

    LODGE = (0.5, 0.917, 'YinYang_Lodge')
    SHRINE = (0.705, 0.91, 'YinYang_Shrine')
    CARD = (0.6, 0.688, '狭间暗域')      # 排期卡：卡片框内、寮首页宽框之外

    def _task(self, texts):
        task = _recording(_make_fake(HomeNavMixin))
        task.features = [self.LODGE, self.SHRINE]
        task.texts = list(texts)
        task.swiped = []
        task.swipe_relative = lambda x, y, to_x, to_y, duration=0, settle_time=0, **k: (
            task.swiped.append((x, y, to_x, to_y)), task._swipe(x, y, to_x, to_y, duration))[1]
        task.entered = []
        return task

    def test_scroll_board_finds_card_below_first_screen(self):
        """排期卡不在首屏：上滑一屏后再找，找到点入并复核目标页。"""
        task = self._task([])
        task.on_swipe = lambda: task.texts.append(self.CARD)
        self.assertTrue(task.enter_lodge_schedule_card(
            re.compile('狭间暗域'), (0.0, 0.42, 1.0, 0.95),
            lambda: task.entered.append(1) or True, scroll_board=True))
        self.assertEqual(task.swiped, [(0.5, 0.75, 0.5, 0.45)])      # 方向锁定：向上滑一屏
        self.assertEqual(task.entered, [1])
        self.assertLess(task.clicks.index(('feature', 'YinYang_Shrine')),
                        task.clicks.index(('ocr', '狭间暗域')))
        self.assertEqual(task.warnings, [])

    def test_without_scroll_board_missing_card_fails(self):
        """不要求下移的玩法（阴界之门）：首屏没有就直接按找不到收，不做上滑。"""
        task = self._task([])
        self.assertFalse(task.enter_lodge_schedule_card(
            re.compile('阴界之门'), (0.05, 0.5, 0.5, 0.72), lambda: True))
        self.assertEqual(task.swiped, [])
        self.assertEqual(len(task.warnings), 1)
        self.assertIn('阴界之门', task.warnings[0])


@_requires_ok
class CallSiteRegressionTest(unittest.TestCase):
    """各任务调用点改引单源后的行为回归。"""

    def test_gift_store_scroll_absent_means_direct_grant(self):
        task = _fake_of(DailyTask)
        task.texts = []
        task._claim_reward_scroll()
        self.assertEqual(task.clicks, [])
        task.texts = [SCROLL_TITLE]
        task.on_click = lambda kind, key: setattr(task, 'texts', [])
        task._claim_reward_scroll()
        self.assertEqual(_taps(task), [('rel', REWARD_SCROLL_TAP)])

    def test_mail_unclosable_scroll_fails_claim(self):
        """邮件：卷轴点了三次仍在 → 领取按失败收；领取后木牌消失（已领态）时正常走完。"""
        task = _recording(_fake_of(MailTask))
        task.features = [(0.1, 0.85, 'Email_Finish')]
        task.texts = [SCROLL_TITLE]
        self.assertFalse(task._claim_all())
        self.assertEqual(_taps(task), [('rel', REWARD_SCROLL_TAP)] * 3)
        task = _fake_of(MailTask)
        task.features = [(0.1, 0.85, 'Email_Finish')]
        task.texts = []
        task.on_click = lambda kind, key: setattr(task, 'features', [])   # 领取后木牌消失
        self.assertTrue(task._claim_all())

    def test_wanted_claim_closes_reward_panel(self):
        task = _fake_of(WantedQuestsTask)
        task.texts = [(0.3, 0.56, '领取')]

        def on_click(kind, key):
            if kind == 'box' and key == '领取':
                task.remove_text('领取')                               # 该卡转已封印
                task.texts.append(PANEL_TITLE)
            elif kind == 'rel':
                task.remove_text('获得奖励')                           # 点空白 → 弹窗消失

        task.on_click = on_click
        self.assertTrue(task._claim_ready())
        self.assertEqual(_taps(task), [('rel', REWARD_SCROLL_TAP)])

    def test_event_entry_scroll_without_a_close_x_is_tapped_outside(self):
        """奖励卷轴压着首页、右上角没有可点的叉叉：点共享的卷轴外空白。"""
        task = _fake_of(GameEventsBattleTask)
        task.frame = FakeFrame()
        home = (0.086, 0.58, '战斗')      # 活动首页上爬塔卡片的「战斗」标签
        task.texts = [SCROLL_TITLE, home]
        task.on_click = lambda kind, key: task.remove_text('获得奖励')
        self.assertTrue(task._wait_for_event_home())
        self.assertEqual(task.clicks, [('rel', REWARD_SCROLL_TAP)])
        task = _fake_of(GameEventsBattleTask)
        task.frame = FakeFrame()
        task.texts = [home]
        self.assertTrue(task._wait_for_event_home())
        self.assertEqual(task.clicks, [])

    def test_sweep_popup_ladder_continues_on_scroll(self):
        task = _fake_of(ExplorationTask)
        task.texts = []
        self.assertFalse(task._dismiss_sweep_popups())         # 无弹窗：本轮没处理东西
        task.texts = [PANEL_TITLE]
        task.on_click = lambda kind, key: setattr(task, 'texts', [])
        self.assertTrue(task._dismiss_sweep_popups())          # 处理过弹窗：调用方继续循环

    def test_bondling_buy_plate_scroll_marks_success(self):
        """只买指定商品一份，验证奖励关闭、回到原契灵，以及该盘库存从零变为一。"""
        target = (0.28, 0.37, '月魔兔')
        cases = (
            # 商品、数量、付款结果、结契页余量、结果、付款次数
            ('百物式盘', '1', 'reward', '1/200', 'bought', 1),
            ('千咒式盘', '1', 'reward', '1/200', 'error', 0),
            ('鸣契石', '1', 'reward', '1/200', 'error', 0),
            ('百物式盘', '2', 'reward', '1/200', 'error', 0),
            ('百物式盘', '1', 'insufficient', '0/200', 'exhausted', 1),
            ('百物式盘', '1', 'stuck_insufficient', '0/200', 'error', 1),
            ('百物式盘', '1', 'sold_out', '0/200', 'exhausted', 0),
            ('百物式盘', '1', 'stuck_sold_out', '0/200', 'error', 0),
            ('百物式盘', '1', 'no_response', '1/200', 'error', 1),
            ('百物式盘', '1', 'stuck_reward', '1/200', 'error', 1),
            ('百物式盘', '1', 'stuck_shop', '1/200', 'error', 1),
            ('百物式盘', '1', 'reward', '0/200', 'error', 1),
            ('百物式盘', '1', 'reward', '3/200', 'error', 1),
            ('百物式盘', '1', 'reward', '/200', 'error', 1),
        )
        for item, quantity, response, after, expected, payments in cases:
            with self.subTest(item=item, quantity=quantity, response=response, after=after):
                task = _fake_of(BondlingTask)
                task.config = {'Bondling Mode': '低级盘子', 'Buy Low Plate': True, 'Bondling Class': '月魔兔'}
                task.features = [(0.518, 0.041, 'Bondling_Plate_Plus')]
                task.texts = [target, (0.47, 0.043, '0/200')]
                task.screen = 'catch'
                task._stone_screen = lambda: task.screen
                remaining = 0 if response.endswith('sold_out') else 3
                shop = [(0.5, 0.19, item), (0.5, 0.235, f'(剩余{remaining}个)'), (0.47, 0.67, quantity),
                        (0.52, 0.80, '60')]

                def click(kind, key):
                    if kind == 'box' and key == 'Bondling_Plate_Plus':
                        task.screen, task.texts = 'plate_shop', shop.copy()
                    elif kind == 'box' and key == '60':
                        if response.endswith('insufficient'):
                            task.texts.append((0.5, 0.33, '契忆不足'))
                        elif response != 'no_response':
                            task.screen, task.texts = 'reward', [SCROLL_TITLE]
                    elif kind == 'rel' and key == REWARD_SCROLL_TAP:
                        if task.screen == 'reward' and response != 'stuck_reward':
                            task.screen, task.texts = 'plate_shop', shop.copy()
                        elif task.screen == 'plate_shop' and not response.startswith('stuck_'):
                            task.screen, task.texts = 'catch', [target, (0.47, 0.043, after)]

                task.on_click = click
                self.assertEqual(task._try_buy_plate(), expected)
                self.assertEqual(task.clicks.count(('box', '60')), payments)

    def test_bondling_battle_scroll_settles_via_left_blank(self):
        """结契战斗等待：结算屏不是通用版式，「获得奖励」卷轴在场=战斗已结算——
        用调用方自带动作区点左上空白（禁点屏幕中心，会弹物品详情）。"""
        task = _fake_of(BondlingTask)
        task.config = {"Continuous Catch": False, "BattleTime": 100}
        task.texts = [SCROLL_TITLE]
        task.on_click = lambda kind, key: task.remove_text('获得奖励')
        bumps = []
        task._bump = lambda key: bumps.append(key)
        task._stone_screen = lambda **_: 'catch'
        self.assertEqual(task._catch_battle_wait(), 'settled')
        self.assertEqual(_taps(task), [('rel', (0.25, 0.25))])  # 调用方自带动作区的中心
        self.assertEqual(bumps, [])


if __name__ == "__main__":
    unittest.main()
