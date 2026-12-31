# -*- coding: utf-8 -*-
"""式神碎片任务的桩流程：翻章节列表进章节、切页签、选式神、逐场挑战，挑战券不够/没发现/换队失败/
「挑战」点不动/战后落在别的页面各条路径；悬赏封印的碎片路线改走共享层后的回归。锚点均为真实帧实测中心。
需 ok-script 框架环境运行（缺失时整模块跳过）：

    python -m unittest tests.test_shard_flow
"""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from tests._support import OK_AVAILABLE, requires_ok

if OK_AVAILABLE:
    from src.tasks.ShardChallengeTask import ShardChallengeTask
    from src.tasks.WantedQuestsTask import WantedQuestsTask
    from src.tasks.mixins import navigation
    from tests.test_team_hub import FakeFrame, FakePrimitives

# 实测锚点（素材库帧归一化中心）
MAIN_TAB = (0.865, 0.258, '主线')
MAP_TICKETS = (0.471, 0.043, '746')
TITLE = (0.169, 0.040)          # 章节页页首章节名
TICKETS = (0.505, 0.036)        # 章节页页首挑战券
TAB = (0.084, 0.626, '式神碎片')
ROWS = {'11级': (0.206, 1, '山兔'), '6级': (0.331, 2, '樱花妖'), '3级': (0.455, 3, '镰鼬')}
BANNER_NO, BANNER_NAME = (0.240, 0.186), (0.239, 0.270)
CHALLENGE = (0.883, 0.846, '挑战')
COST = (0.880, 0.901, '×1')
UNDISCOVERED_ROWS = {'13级': (0.206, 1, '河童'), '未发现': (0.331, 2, '')}
TOAST = (0.500, 0.332, '未发现可挑战的妖怪，完成普通/困难几率发现')
LOCK = (0.857, 0.729, 'Challenge_Lock')
CHALLENGE_POINT = (0.88, 0.845)


def _cn(n):
    digits = '一二三四五六七八九'
    if n < 10:
        return digits[n - 1]
    tens, ones = divmod(n, 10)
    return ('' if tens == 1 else digits[tens - 1]) + '十' + (digits[ones - 1] if ones else '')


def _map_page(chapters):
    ys = (0.357, 0.504, 0.651) if len(chapters) == 3 else (0.314, 0.461, 0.607, 0.754)
    return [MAIN_TAB] + [(0.87, y, f'第{_cn(n)}章') for n, y in zip(chapters, ys, strict=True)] + [MAP_TICKETS]


# 列表从最后一章往上翻：第二十六~二十八章 → 十七~十九章 → 七~九章 → 一~四章
MAP_PAGES = [_map_page([26, 27, 28]), _map_page([17, 18, 19]), _map_page([7, 8, 9]), _map_page([1, 2, 3, 4])]


def _logged(mock):
    return '\n'.join(str(call.args[0]) for call in mock.call_args_list)


def _rel_clicks(task):
    return [key for kind, key in task.clicks if kind == 'rel']


class _Clock:
    """假时钟：桩的 sleep 推进它，确认窗（navigation.time）跟着走，不空转真实秒数。"""

    t = 1000.0

    @classmethod
    def time(cls):
        return cls.t


class _World:
    """点击/拖动驱动的页面状态机。rows=右侧式神列表（标签 → (行 y, 序号, 名字)，名字空着的是
    「未发现」）；selected=进页时竖条选中的 (序号, 名字)，None=没有竖条；banner_name=竖条上的
    名字（默认就是选中那个的名字）；select_stuck=点行不换选中；landing=战后落点（None=不明）；
    tickets_left=打完一场后挑战券剩几张（None=不变）。"""

    def __init__(self, task, chapter=18, *, rows=ROWS, selected=(3, '镰鼬'), banner_name=None,
                 select_stuck=False, landing='shard', tickets_left=None, gameplay_tab=False):
        self.task, self.chapter, self.rows = task, chapter, dict(rows)
        self.selected, self.banner_name, self.select_stuck = selected, banner_name, select_stuck
        self.landing = landing
        self.gameplay_tab = gameplay_tab
        self.tickets, self.tickets_left = 746, tickets_left
        self.drags = []
        self.fights = 0
        task.frame = FakeFrame()
        task.features = [LOCK]
        task.on_click = self.click
        task.sleep = self.sleep
        task._swipe = lambda x, y, to_x, to_y, duration: self.drag(y, to_y)
        task.in_home_and_back = lambda: True
        task.into_explore = lambda: self.show(self.entry_page()) or True
        task.Back_Home = lambda: True
        task._grind_rest = Mock()
        task.prepare_battle = Mock(side_effect=lambda **_: 'battle')
        task.Find_finish = Mock(side_effect=lambda *_a, **_k: self.after_fight())
        self.show(MAP_PAGES[0])

    def entry_page(self):
        # 停在「玩法」页签时右侧列表里没有章节名
        return [MAIN_TAB, MAP_TICKETS] if self.gameplay_tab else MAP_PAGES[0]

    def show(self, texts):
        self.task.texts = [(cx, cy, str(self.tickets) if text == '746' else text) for cx, cy, text in texts]

    def chapter_page(self):
        return [(*TITLE, f'第{_cn(self.chapter)}章'), (*TICKETS, '746'), TAB]

    def shard_page(self):
        page = self.chapter_page() + [(0.90, y, label) for label, (y, _, _) in self.rows.items()]
        page += [CHALLENGE, COST]
        if self.selected:
            page += [(*BANNER_NO, str(self.selected[0])), (*BANNER_NAME, self.banner_name or self.selected[1])]
        return page

    def drag(self, y, to_y):
        self.drags.append((y, to_y))
        current = next((i for i, page in enumerate(MAP_PAGES) if self.task.texts == page), None)
        if current is None:
            return
        if y < to_y and current + 1 < len(MAP_PAGES):      # 手指往下拖：看更早的章节
            self.show(MAP_PAGES[current + 1])
        elif y > to_y and current > 0:                     # 手指往上拖：看更晚的章节
            self.show(MAP_PAGES[current - 1])

    def click(self, kind, key):
        if kind == 'box' and key == f'第{_cn(self.chapter)}章':
            self.show(self.chapter_page())
        elif kind == 'ocr' and key == '式神碎片':
            self.show(self.shard_page())
        elif kind == 'ocr' and key == '主线':
            self.show(MAP_PAGES[0])
        elif kind == 'rel' and key == CHALLENGE_POINT:
            pass                                          # 开打由 prepare_battle / Find_finish 的桩接着演
        elif kind == 'rel' and abs(key[0] - 0.8) < 0.031 and not self.select_stuck:
            row = next((v for label, v in self.rows.items() if abs(v[0] - key[1]) < 0.031), None)
            if row and row[1]:
                self.selected = (row[1], row[2])
                self.show(self.shard_page())

    def after_fight(self):
        self.fights += 1
        if self.tickets_left is not None:
            self.tickets = self.tickets_left
            self.show(self.task.texts)          # 页首的余量跟着变
        landing = self.landing
        if landing == 'chapter':
            self.show(self.chapter_page())
        elif landing == 'map':
            self.show(next(page for page in MAP_PAGES if f'第{_cn(self.chapter)}章' in [t[2] for t in page]))
        elif landing == 'unknown':
            self.show([(0.5, 0.5, '神秘页面')])
        return 1

    def sleep(self, seconds):
        _Clock.t += seconds


def _fake_task(**config):
    real = ShardChallengeTask(SimpleNamespace(scene=None), None)

    class FakeShard(FakePrimitives, ShardChallengeTask):
        frame = FakeFrame()

    task = FakeShard()
    task.config = {**real.default_config, **config}
    task.trigger_count = 1
    task._enabled = True
    task.log_info, task.log_warning, task.info_set = Mock(), Mock(), Mock()
    return task


class _FlowCase(unittest.TestCase):
    def setUp(self):
        self.real_times = navigation.time
        navigation.time = _Clock
        _Clock.t = 1000.0

    def tearDown(self):
        navigation.time = self.real_times


@requires_ok
class ShardConfigTest(unittest.TestCase):
    def test_name_table_and_modes(self):
        task = ShardChallengeTask(SimpleNamespace(scene=None), None)
        self.assertEqual(task.name, "战斗-式神碎片")
        self.assertEqual(task.default_config["Target Mode"], "式神名")
        self.assertEqual(task.default_config["Shikigami"], "镰鼬")
        self.assertEqual(ShardChallengeTask.SHIKIGAMI, {"镰鼬": (18, 3)})
        modes = task.config_type["Target Mode"]
        self.assertEqual(modes["options"], ["式神名", "自定义章节"])
        self.assertEqual(modes["sub_configs"], {"式神名": ["Shikigami"], "自定义章节": ["Chapter", "Index"]})
        for key in ("Target Mode", "Shikigami", "Chapter", "Index", "Preset Enable", "Team Name", "Group Name"):
            self.assertIn(key, task.config_description, key)
        for key in ("AttackNumber", "Time Limit", "BattleTime", "Green Enable"):
            self.assertIn(key, task.default_config, key)

    def test_target_resolves_both_modes_the_same_way(self):
        task = _fake_task()
        self.assertEqual(task._target(), (18, 3, '镰鼬'))
        task.config.update({"Target Mode": "自定义章节", "Chapter": 7, "Index": 2})
        self.assertEqual(task._target(), (7, 2, None))
        task.config.update({"Chapter": 29})
        self.assertIsNone(task._target())
        task.config.update({"Chapter": 18, "Index": 4})
        self.assertIsNone(task._target())
        task.config.update({"Target Mode": "式神名", "Shikigami": "山兔"})
        self.assertIsNone(task._target())
        self.assertIn("式神名表里没有", _logged(task.log_warning))


CUSTOM = {"Target Mode": "自定义章节"}


@requires_ok
class ShardFlowTest(_FlowCase):
    def test_name_mode_scrolls_to_the_chapter_and_fights(self):
        """镰鼬 = 第十八章第 3 个：列表停在第二十八章，往下拖一次见到第十八章，点进去、切页签、
        竖条已经是第 3 个就不再点，锁阵容点「挑战」打一场。"""
        task = _fake_task(AttackNumber=1)
        world = _World(task)
        self.assertTrue(task._run_impl())
        self.assertEqual(world.drags, [(0.34, 0.7)])
        self.assertIn(('box', '第十八章'), task.clicks)
        self.assertIn(('ocr', '式神碎片'), task.clicks)
        self.assertEqual(_rel_clicks(task), [CHALLENGE_POINT])
        self.assertEqual(world.fights, 1)
        self.assertIn('进入第18章', _logged(task.log_info))

    def test_custom_mode_picks_the_row_by_index(self):
        task = _fake_task(AttackNumber=1, **CUSTOM, Chapter=1, Index=3)
        world = _World(task, chapter=1)
        self.assertTrue(task._run_impl())
        self.assertEqual(len(world.drags), 3)               # 二十八 → 十七 → 七 → 一，都往下拖
        self.assertTrue(all(a < b for a, b in world.drags))
        self.assertIn(('box', '第一章'), task.clicks)
        self.assertEqual(world.fights, 1)

    def test_map_left_on_the_gameplay_tab_switches_back_to_mainline(self):
        """停在「玩法」页签时右侧列表里读不到章节名：点一下「主线」再翻。"""
        task = _fake_task(AttackNumber=1)
        world = _World(task, gameplay_tab=True)
        self.assertTrue(task._run_impl())
        self.assertEqual(task.clicks[0], ('ocr', '主线'))
        self.assertEqual(world.fights, 1)

    def test_row_that_is_not_selected_yet_is_clicked(self):
        """进页默认选着第 1 个：点第 3 行，竖条变成 3「镰鼬」才算选中。"""
        task = _fake_task(AttackNumber=1)
        world = _World(task, selected=(1, '山兔'))
        self.assertTrue(task._run_impl())
        self.assertEqual(_rel_clicks(task)[:1], [(0.8, 0.455)])
        self.assertEqual(world.fights, 1)

    def test_row_that_will_not_select_fails_without_fighting(self):
        """点了目标行竖条上的名字还是别的（点了没换选中）：补点一次仍对不上，不进战斗按
        失败收尾。"""
        task = _fake_task(AttackNumber=1)
        world = _World(task, selected=(1, '山兔'), select_stuck=True)
        self.assertFalse(task._run_impl())
        self.assertEqual(world.fights, 0)
        self.assertEqual(_rel_clicks(task), [(0.8, 0.455)] * 2)
        self.assertIn('与「镰鼬」对不上', _logged(task.log_warning))

    def test_name_that_does_not_match_the_banner_fails(self):
        task = _fake_task(AttackNumber=1)
        world = _World(task, banner_name='山兔')
        self.assertFalse(task._run_impl())
        self.assertEqual(world.fights, 0)
        self.assertIn('对不上', _logged(task.log_warning))
        self.assertNotIn(CHALLENGE_POINT, _rel_clicks(task))

    def test_fewer_rows_than_the_index_fails(self):
        task = _fake_task(AttackNumber=1, **CUSTOM, Index=3)
        world = _World(task, rows={'13级': (0.206, 1, '河童'), '3级': (0.331, 2, '樱花妖')},
                        selected=(1, '河童'))
        self.assertFalse(task._run_impl())
        self.assertEqual(world.fights, 0)
        self.assertIn('只有 2 行', _logged(task.log_warning))

    def test_undiscovered_target_ends_unfinished_without_fighting(self):
        """第八章第 2 个写着「未发现」：不点行、不点「挑战」，写明原因按未完成结束。"""
        task = _fake_task(AttackNumber=1, **CUSTOM, Chapter=8, Index=2)
        world = _World(task, chapter=8, rows=UNDISCOVERED_ROWS, selected=None)
        self.assertFalse(task._run_impl())
        self.assertEqual(len(world.drags), 2)
        self.assertEqual(world.fights, 0)
        self.assertEqual(_rel_clicks(task), [])
        self.assertIn('还没发现', _logged(task.log_warning))

    def test_chapter_page_without_the_shard_tab_fails_without_clicking(self):
        """章节页左栏没有「式神碎片」页签（不开放式神挑战的章节）：不在这一页上空点，当场按失败返回。"""
        task = _fake_task(AttackNumber=1, **CUSTOM)
        world = _World(task)
        task._enter_chapter = lambda chapter: True
        world.show([(*TITLE, '第十八章'), (*TICKETS, '746')])
        self.assertIs(task._reach_shard_page(18, 3, None), False)
        self.assertEqual(task.clicks, [])
        self.assertEqual(_Clock.t, 1000.0)
        self.assertIn('没有读到「式神碎片」页签', _logged(task.log_warning))
        self.assertIn('没有「式神碎片」页签', _logged(task.log_warning))

    def test_shard_tab_that_does_not_respond_fails_after_retries(self):
        """页签在、点了没反应：补点两次还是没有「挑战」，写明原因按失败返回。"""
        task = _fake_task(AttackNumber=1, **CUSTOM)
        world = _World(task)
        task._enter_chapter = lambda chapter: True
        world.show(world.chapter_page())
        task.on_click = lambda kind, key: None
        self.assertIs(task._reach_shard_page(18, 3, None), False)
        self.assertEqual(task.clicks.count(('ocr', '式神碎片')), 3)
        self.assertIn('点了没反应', _logged(task.log_warning))

    def test_too_few_tickets_on_the_map_quits_before_entering_the_chapter(self):
        task = _fake_task()
        world = _World(task)
        world.tickets = 0
        world.show(MAP_PAGES[0])
        self.assertTrue(task._run_impl())
        self.assertEqual(world.drags, [])
        self.assertNotIn(('box', '第十八章'), task.clicks)
        self.assertIn('挑战券只剩 0 张', _logged(task.log_info))

    def test_tickets_running_out_after_a_fight_ends_cleanly(self):
        task = _fake_task(AttackNumber=5)
        world = _World(task, tickets_left=0)
        self.assertTrue(task._run_impl())
        self.assertEqual(world.fights, 1)
        self.assertIn('不够再打一场', _logged(task.log_info))
        self.assertEqual(task.count, 2)

    def test_challenge_click_that_does_nothing_is_retried_once_then_fails(self):
        task = _fake_task(AttackNumber=1)
        _World(task)
        task.prepare_battle = Mock(side_effect=lambda **_: None)
        self.assertFalse(task._run_impl())
        self.assertEqual(_rel_clicks(task), [CHALLENGE_POINT] * 2)
        self.assertIn('点击未生效', _logged(task.log_warning))

    def test_undiscovered_toast_after_the_challenge_click_ends_unfinished(self):
        task = _fake_task(AttackNumber=1)
        world = _World(task)
        task.prepare_battle = Mock(side_effect=lambda **_: world.show(world.task.texts + [TOAST]) or None)
        self.assertFalse(task._run_impl())
        self.assertEqual(_rel_clicks(task), [CHALLENGE_POINT])
        self.assertIn('未发现可挑战的妖怪', _logged(task.log_warning))

    def test_landing_on_the_chapter_page_reopens_the_tab(self):
        task = _fake_task(AttackNumber=2)
        world = _World(task, landing='chapter')
        self.assertTrue(task._run_impl())
        self.assertEqual(world.fights, 2)
        self.assertEqual(task.clicks.count(('ocr', '式神碎片')), 2)

    def test_landing_on_the_map_reenters_the_chapter(self):
        task = _fake_task(AttackNumber=2)
        world = _World(task, landing='map')
        self.assertTrue(task._run_impl())
        self.assertEqual(world.fights, 2)
        self.assertEqual(task.clicks.count(('box', '第十八章')), 2)

    def test_unknown_landing_goes_home_and_navigates_again(self):
        task = _fake_task(AttackNumber=2)
        world = _World(task, landing='unknown')
        self.assertTrue(task._run_impl())
        self.assertEqual(world.fights, 2)
        self.assertIn('回主页重进', _logged(task.log_warning))
        self.assertEqual(task.clicks.count(('box', '第十八章')), 2)

    def test_list_that_will_not_move_fails(self):
        task = _fake_task(AttackNumber=1)
        world = _World(task)
        task._swipe = lambda x, y, to_x, to_y, duration: world.drags.append((y, to_y))
        self.assertFalse(task._run_impl())
        self.assertEqual(len(world.drags), 2)
        self.assertIn('拖不动', _logged(task.log_warning))
        self.assertEqual(world.fights, 0)

    def test_stamina_flag_quits_cleanly(self):
        task = _fake_task()
        world = _World(task)
        task._stamina_recent = lambda: True
        self.assertTrue(task._run_impl())
        self.assertEqual(world.fights, 0)
        self.assertIn('体力不足', _logged(task.log_warning))

    def test_preset_swap_runs_once_before_the_fights_and_failure_stops_the_task(self):
        task = _fake_task(AttackNumber=2, **{"Preset Enable": True, "Team Name": "碎片队"})
        world = _World(task)
        task.switch_team_by_page_preset = Mock(return_value=True)
        self.assertTrue(task._run_impl())
        task.switch_team_by_page_preset.assert_called_once_with('碎片队', group_name='',
                                                               scrollbar=task._PRESET_SCROLLBAR)
        self.assertEqual(world.fights, 2)
        task = _fake_task(AttackNumber=2, **{"Preset Enable": True, "Team Name": "碎片队"})
        world = _World(task)
        task.switch_team_by_page_preset = Mock(return_value=False)
        self.assertFalse(task._run_impl())
        self.assertEqual(world.fights, 0)
        self.assertIn('换队失败', _logged(task.log_warning))

    def test_drag_is_shorter_near_the_target(self):
        task = _fake_task()
        seen = []
        task._swipe = lambda x, y, to_x, to_y, duration: seen.append(to_y - y)
        task.sleep = lambda s: None
        task._drag_list(earlier=True, gap=10)
        task._drag_list(earlier=True, gap=1)
        task._drag_list(earlier=False, gap=1)
        self.assertAlmostEqual(seen[0], 0.36, places=3)
        self.assertAlmostEqual(seen[1], 0.12, places=3)
        self.assertAlmostEqual(seen[2], -0.12, places=3)


@requires_ok
class WantedShardRouteTest(_FlowCase):
    def test_wanted_shard_route_fights_through_the_shared_page_code(self):
        """悬赏线索行「前往」进章节页后：点页签等到「挑战」、按设置换队、点「挑战」、等结算。"""
        real = WantedQuestsTask(SimpleNamespace(scene=None), None)

        class FakeWanted(FakePrimitives, WantedQuestsTask):
            frame = FakeFrame()

        task = FakeWanted()
        task.config = {**real.default_config, "Preset Enable": True, "Team Name": "碎片队"}
        task.trigger_count = 1
        task.features = [LOCK]
        task.log_info, task.log_warning = Mock(), Mock()
        task._restore_list_page = lambda: True
        task._claim_ready = lambda: True
        task._card_is_sealed = lambda slot: task.count >= 2
        task._present_world_precheck = lambda slot: False
        task._locked_mystery_precheck = lambda slot: False
        task._open_card_detail = lambda index, slot: True
        task._wanted_remaining = lambda: 12
        task._parse_clue_rows = lambda: ([{'type': '式神碎片', 'y': 0.40, 'confidence': 1.0,
                                           'name': '第七章(数量:14)', 'qty': 14}], True, False)
        task._back_to_wanted = lambda **kw: True
        task.Back_Home = lambda: True
        task._turn_list_page = lambda right: None
        task.switch_team_by_page_preset = Mock(return_value=True)
        task.Lock_team = Mock(return_value=True)
        task.prepare_battle = Mock(side_effect=lambda **_: 'battle')
        task.Find_finish = Mock(return_value=1)
        chapter_page = [(*TITLE, '第七章'), (*TICKETS, '746'), TAB]
        shard_page = chapter_page + [(0.90, y, label) for label, (y, _, _) in ROWS.items()] + [CHALLENGE, COST]
        task.texts = [(0.86, 0.40, '前往')]
        task.on_click = lambda kind, key: task.texts.__setitem__(
            slice(None), list(chapter_page if key == '前往' else shard_page))
        self.assertTrue(task.wanted_battle())
        self.assertIn(('box', '前往'), task.clicks)
        self.assertIn(('ocr', '式神碎片'), task.clicks)
        task.switch_team_by_page_preset.assert_called_once_with('碎片队', group_name='',
                                                               scrollbar=task._PRESET_SCROLLBAR)
        task.Lock_team.assert_called_once()
        self.assertEqual(_rel_clicks(task), [CHALLENGE_POINT])
        task.Find_finish.assert_called_once()
        self.assertTrue(hasattr(WantedQuestsTask, '_PRESET_GO_BOX'))   # 手动停止的退场识别还在用这个框
