"""智能匹配组件（TeamHubNavigator.auto_match/_cancel_match）与石距/年兽任务接线单测。

不启动窗口、不截图、不连接游戏：用可编程 Fake 桩复现素材实测状态
（154 底栏 → 186 石距大厅四钮位 / 187 年兽三钮位 / 155 全部态无匹配钮 /
190 主页匹配横幅 / 193 协战房间标题），交互语义（秒匹配竞态、横幅消失宽限、
超时点 X 取消、石距自动轮换旋钮白/蓝占比、配置归属与路由）按素材实测与
实测定论断言。需 ok-script 框架环境运行（缺失时整模块跳过）：

    python -m unittest discover tests
"""
import datetime
import os
import sys
import unittest
from unittest.mock import Mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import OK_AVAILABLE, requires_ok as _requires_ok
from tests._vision_frames import VisionFrameTest

if OK_AVAILABLE:
    import numpy as np
    from tests.test_team_hub import FakeBox, FakeFrame, _make_fake

    from src.tasks.BuffBattleTask import BuffBattleTask  # ROOM_TITLE_* / 勾选收敛共享源
    from src.tasks.mixins.team_hub import TeamHubNavigator
    from src.tasks.NianBeastTask import NianBeastTask
    from src.tasks.SekijiTask import SekijiTask


def _hub_state_with(item):
    """186/187/155 大厅态：页顶标题 + 左列 7 项 + 底行按钮（y/文案为实测值）。"""
    texts = [
        (0.102, 0.059, '组队'),        # 155 页顶标题（open_hub 页验信号）
        (0.198, 0.232, '妖气封印'),
        (0.2, 0.333, '经验妖怪'),
        (0.199, 0.435, '金币妖怪'),
        (0.2, 0.536, '年兽'),
        (0.2, 0.639, '石距'),
        (0.2, 0.739, '结界突破'),
        (0.2, 0.842, '真·八岐大蛇'),
    ]
    if item == '石距':       # 186 四钮位
        texts += [(0.392, 0.87, '刷新'), (0.541, 0.869, '自动匹配'),
                  (0.685, 0.869, '创建队伍'), (0.869, 0.868, '自动轮换')]
        title = (0.351, 0.216, '石距')
    elif item == '年兽':     # 年兽页底部显示三个按钮
        texts += [(0.395, 0.869, '刷新'), (0.617, 0.869, '自动匹配'),
                  (0.837, 0.869, '创建队伍')]
        title = (0.352, 0.215, '年兽')
    else:                    # 155「全部」态：无匹配按钮
        texts += [(0.392, 0.87, '刷新'), (0.837, 0.868, '创建队伍')]
        title = (0.41, 0.214, '全部')
    texts.append(title)
    return texts


def _banner_texts(item='经验妖怪'):
    """190 匹配横幅实测：标题项名 + 副行排队文案。"""
    return [(0.36, 0.047, item), (0.401, 0.099, '前方约有0排队......')]


@_requires_ok
class AutoMatchTest(unittest.TestCase):
    """auto_match 全链：154 底栏进大厅 → 选目标 → 点匹配钮 → 横幅/房间轮询 → 超时取消。"""

    def _task(self, item='石距', hook=None):
        task = _make_fake(TeamHubNavigator, BuffBattleTask)
        task.battle_entry_state = Mock(return_value=None)
        task._battle_clear_time_visible = Mock(return_value=False)
        task.ready_drum_button = Mock(return_value=None)
        task._time_up = Mock(return_value=False)             # 挑战时限：用到时由用例拨到「已到」
        task.texts = [(0.356, 0.931, '组队')]   # 154 底栏组队文字（大厅入口）
        task.frame = FakeFrame()
        task.BANNER_APPEAR_WAIT = 2             # 缩短真实等待（time.time 实时语义）

        def on_click(kind, key):
            if kind == 'ocr' and key == '组队':
                task.texts = _hub_state_with(item)  # 进大厅（154→155/186/187）
            if hook:
                hook(task, kind, key)

        task.on_click = on_click
        return task

    def test_happy_path_banner_then_room(self):
        """点击匹配 → 190 横幅出现 → 房间标题出现 → True；on_selected 钩子在点按钮前执行。"""
        order = []

        def hook(task, kind, key):
            if kind == 'ocr' and key == '自动匹配':
                task.texts.extend(_banner_texts())      # 190 横幅
                order.append('clicked')

                def _disband():
                    task.texts = [t for t in task.texts if '排队' not in t[2]]
                    task.texts.append((0.122, 0.057, '协战队伍'))   # 193 房间标题

                task._disband = _disband

        task = self._task(hook=hook)

        def on_selected():
            order.append('rotated')

        def sleep_hook(s):
            if getattr(task, '_disband', None):
                task._disband()
                task._disband = None

        task.sleep = sleep_hook
        self.assertTrue(task.auto_match('石距', on_selected=on_selected))
        self.assertEqual(order[0], 'rotated')   # 钩子先于匹配按钮点击执行
        self.assertIn('clicked', order)
        self.assertIn(('ocr', '自动匹配'), task.clicks)

    def test_instant_match_race_room_before_banner(self):
        """秒匹配竞态：房间标题先于横幅出现 → 直接 True 不等横幅。"""

        def hook(task, kind, key):
            if kind == 'ocr' and key == '自动匹配':
                task.texts.append((0.122, 0.057, '协战队伍'))

        task = self._task(hook=hook)
        self.assertTrue(task.auto_match('石距'))
        self.assertNotIn('前方约有0排队......', [t for _, _, t in task.texts])

    def test_attempts_toast_ends_queue_even_when_banner_is_visible(self):
        def queued(task, kind, key):
            if (kind, key) == ('ocr', '自动匹配'):
                task.texts = _banner_texts()

        task = self._task(hook=queued)
        task._attempts_toast_veto = Mock(return_value=True)
        task._match_fight_page = Mock()
        task._cancel_match = Mock()
        self.assertFalse(task.auto_match('石距'))
        task._attempts_toast_veto.assert_called_once()
        task._match_fight_page.assert_not_called()
        task._cancel_match.assert_not_called()

    def test_an_interrupt_hook_is_asked_along_the_way_and_its_answer_is_returned_as_is(self):
        """匹配途中的插话钩子（匹配骨架靠它在路上接房主的重新邀请）：进了大厅、选好目标、排队等待的
        每一拍都会问一次，它返回什么 auto_match 就原样返回什么、不再往下匹配——大厅里就说有事的
        连匹配键都不点；排队里说有事的，那一拍带着「正在排队」。"""
        def queued(task, kind, key):
            if (kind, key) == ('ocr', '自动匹配'):
                task.texts = _banner_texts()      # 排上了队，横幅挂着

        cases = ((['room'], False, False), ([None, 'room'], False, False), ([None, None, 'prep'], True, True))
        for answers, clicked, was_queued in cases:
            with self.subTest(answers=answers):
                task = self._task(hook=queued)
                interrupt = Mock(side_effect=answers + [AssertionError('已经不匹配了，不再问')])
                task._match_interrupt = interrupt
                self.assertEqual(task.auto_match('石距'), answers[-1])
                self.assertEqual(interrupt.call_count, len(answers))
                self.assertEqual(('ocr', '自动匹配') in task.clicks, clicked)
                self.assertEqual(interrupt.call_args.kwargs.get('queued', False), was_queued)

    def test_expired_banner_checks_for_room_or_battle_before_cancelling(self):
        for page in ('room', 'battle'):
            with self.subTest(page=page):
                def queued(task, kind, key):
                    if (kind, key) == ('ocr', '自动匹配'):
                        task.texts = _banner_texts()
                        if page == 'room':
                            task.add_text(0.122, 0.057, '协战队伍')
                        else:
                            task.battle_entry_state.return_value = 'battle'

                task = self._task(hook=queued)
                task._cancel_match = Mock()
                self.assertTrue(task.auto_match('石距', wait=0))
                task._cancel_match.assert_not_called()

    def test_timeout_clicks_banner_x_and_fails(self):
        """等待超时：点横幅 X（实测位）→ 复核横幅仍在 → 补点一次 → 留证 False。"""
        x_clicks = []

        def hook(task, kind, key):
            if kind == 'ocr' and key == '自动匹配':
                task.texts.extend(_banner_texts())
            elif kind == 'rel':
                x_clicks.append(key)

        task = self._task(hook=hook)
        self.assertFalse(task.auto_match('石距', wait=0.3))
        # 首点+复核补点：落点为横幅 X 按钮（MATCH_BANNER_CLOSE_RECT）内随机点
        rect = TeamHubNavigator.MATCH_BANNER_CLOSE_RECT
        self.assertEqual(len([p for p in x_clicks
                              if rect[0] <= p[0] <= rect[2] and rect[1] <= p[1] <= rect[3]]), 2)
        self.assertTrue(any('取消后横幅仍在' in s for s in task.snapshots))

    def test_banner_vanishes_without_room_fails_after_grace(self):
        """横幅消失且宽限内无房间信号=匹配中断 → 留证 False，不空等总超时、不点 X。"""

        def hook(task, kind, key):
            if kind == 'ocr' and key == '自动匹配':
                task.texts.extend(_banner_texts())

        task = self._task(hook=hook)
        task.BANNER_GONE_GRACE = 0.05

        def sleep_hook(s):
            task.texts = [t for t in task.texts if '排队' not in t[2]]  # 横幅消失，房间不来

        task.sleep = sleep_hook
        self.assertFalse(task.auto_match('石距', wait=30))
        self.assertTrue(any('横幅消失且未进房' in s for s in task.snapshots))
        self.assertEqual([c for c in task.clicks if c[0] == 'rel'], [])

    def test_banner_never_appears_fails_without_blind_click(self):
        """横幅一直不出现：留证 False；无横幅时不盲点 X（页面位置未知）。"""
        task = self._task()
        task.BANNER_APPEAR_WAIT = 0.05
        self.assertFalse(task.auto_match('石距'))
        self.assertTrue(any('横幅未出现' in s for s in task.snapshots))
        self.assertEqual([c for c in task.clicks if c[0] == 'rel'], [])

    def test_match_button_missing_on_all_tab(self):
        """155「全部」态底行无匹配按钮：选中成功但点不到匹配钮 → 留证 False。"""

        def hook(task, kind, key):
            if kind == 'box' and key == '石距':
                task.texts = [(cx, cy, t) for cx, cy, t in task.texts if t != '全部']
                task.texts.append((0.351, 0.216, '石距'))   # 左列可选中，标题换目标

        task = self._task(item='全部', hook=hook)
        self.assertFalse(task.auto_match('石距'))
        self.assertTrue(any('找不到匹配按钮石距' in s for s in task.snapshots))
        self.assertEqual([c for c in task.clicks if c == ('ocr', '自动匹配')], [])

    def test_year_beast_uses_same_chain(self):
        """从年兽页点击自动匹配，等待系统送入协战房间。"""

        def hook(task, kind, key):
            if kind == 'ocr' and key == '自动匹配':
                task.texts = [(0.122, 0.057, '协战队伍')]

        task = self._task(item='年兽', hook=hook)
        self.assertTrue(task.auto_match('年兽', wait=60))

    @staticmethod
    def _banner_x_clicks(task):
        rect = TeamHubNavigator.MATCH_BANNER_CLOSE_RECT
        return [p for kind, p in task.clicks
                if kind == 'rel' and rect[0] <= p[0] <= rect[2] and rect[1] <= p[1] <= rect[3]]

    def test_the_time_limit_ends_the_queue_and_cancels_the_banner(self):
        """挑战时限在排队时到了：不等匹配上限，横幅还挂着就先取消，按没排到收尾。"""
        def hook(task, kind, key):
            if kind == 'ocr' and key == '自动匹配':
                task.texts = _banner_texts()                  # 190 横幅
                task._time_up = Mock(return_value=True)      # 点完匹配时限就到了
            elif kind == 'rel':                              # 点横幅 X：横幅消失
                task.texts = [t for t in task.texts if '排队' not in t[2]]

        task = self._task(hook=hook)
        warns = []
        task.log_warning = lambda msg, **kw: warns.append(msg)
        self.assertFalse(task.auto_match('石距', wait=2))
        self.assertEqual(len(self._banner_x_clicks(task)), 1)
        self.assertFalse(any('超时' in w for w in warns))    # 不是等满匹配上限才取消的
        self.assertEqual(task.snapshots, [])

    def test_the_time_limit_without_a_banner_neither_waits_nor_clicks_blindly(self):
        """时限到了横幅还没出来：直接收尾，不陪等横幅出现的那一段，也不盲点 X。"""

        def hook(task, kind, key):
            if kind == 'ocr' and key == '自动匹配':
                task._time_up = Mock(return_value=True)

        task = self._task(hook=hook)
        task.BANNER_APPEAR_WAIT = 5
        self.assertFalse(task.auto_match('石距', wait=30))
        self.assertEqual(task.snapshots, [])                  # 不按「横幅未出现」留证
        self.assertEqual([c for c in task.clicks if c[0] == 'rel'], [])

    def test_a_cancel_is_confirmed_only_once_the_banner_is_really_gone(self):
        """取消匹配：横幅确认消失了才算取消成功；点了两次 X 横幅还在的不算，留证。"""
        def vanishes(task, kind, key):
            if kind == 'rel':                                # 点横幅 X：横幅消失
                task.texts = [t for t in task.texts if '排队' not in t[2]]

        task = self._task(hook=vanishes)
        task.texts.extend(_banner_texts())
        self.assertFalse(task._cancel_match())
        self.assertTrue(task._match_cancel_confirmed)
        self.assertEqual(len(self._banner_x_clicks(task)), 1)

        task = self._task()                                   # 横幅怎么点都在
        task.texts.extend(_banner_texts())
        self.assertFalse(task._cancel_match())
        self.assertFalse(task._match_cancel_confirmed)
        self.assertEqual(len(self._banner_x_clicks(task)), 2)
        self.assertTrue(any('取消后横幅仍在' in s for s in task.snapshots))

    def test_a_match_that_lands_while_cancelling_counts_as_matched(self):
        """取消匹配撞上匹配成功：点了叉叉人进了房、点了叉叉弹窗里的「确定」一点人进了房、点了叉叉人直接
        落进战斗——都按匹配成功接着走（auto_match 返回 True），不再当取消成功去排队；排到点的那一拍
        人已经进了房的，叉叉不用点。"""
        room = (0.122, 0.057, '协战队伍')
        dialog = (0.55, 0.62, '确定')
        x_rect = TeamHubNavigator.MATCH_BANNER_CLOSE_RECT

        def racing(moment):
            def hook(task, kind, key):
                if (kind, key) == ('ocr', '自动匹配'):
                    task.texts = _banner_texts()
                elif kind == 'rel' and x_rect[0] <= key[0] <= x_rect[2] and x_rect[1] <= key[1] <= x_rect[3]:
                    task.texts = {'after_x': [room], 'after_confirm': _banner_texts() + [dialog], 'battle': []}[moment]
                    if moment == 'battle':
                        task.battle_entry_state.return_value = 'battle'
                elif kind in ('box', 'ocr') and key == '确定':     # 弹窗里的「确定」：人这时才进房
                    task.texts = [room]
            return hook

        for moment in ('after_x', 'after_confirm', 'battle'):
            with self.subTest(moment=moment):
                task = self._task(hook=racing(moment))
                self.assertTrue(task.auto_match('石距', wait=0.3))
                self.assertEqual(len(self._banner_x_clicks(task)), 1)
                self.assertFalse(task._match_cancel_confirmed)     # 不记成「取消成功」

        task = self._task()
        task.texts = [room]
        self.assertTrue(task._cancel_match())
        self.assertEqual([c for c in task.clicks if c[0] == 'rel'], [])

    def test_the_time_limit_cannot_cancel_a_match_that_already_landed(self):
        """挑战时限到了去取消匹配，取消的路上匹配成功了：人已经在队里，这一场照打，不按收尾处理。"""
        def hook(task, kind, key):
            if (kind, key) == ('ocr', '自动匹配'):
                task.texts = _banner_texts()
                task._time_up = Mock(return_value=True)
            elif kind == 'rel':                                 # 点了叉叉，人却进了房
                task.texts = [(0.122, 0.057, '协战队伍')]

        task = self._task(hook=hook)
        self.assertTrue(task.auto_match('石距', wait=30))


class MatchLandingFramesTest(VisionFrameTest):
    def test_hub_match_hands_fast_landings_to_the_fight_without_clicking(self):
        from src.tasks.ExperienceYoukaiTask import ExperienceYoukaiTask

        cases = ((NianBeastTask, '年兽', '187', '234'), (SekijiTask, '石距', '186', '76'),
                 (SekijiTask, '石距', '186', '65'), (NianBeastTask, '年兽', '187', '66'),
                 (SekijiTask, '石距', '186', '67'), (NianBeastTask, '年兽', '187', '194'),
                 (ExperienceYoukaiTask, '经验妖怪', '189', '235'), (ExperienceYoukaiTask, '经验妖怪', '189', '236'))
        for cls, name, lobby, landing in cases:
            for queued in (False, True):
                with self.subTest(task=name, page=landing, queued=queued):
                    self.set_frame(lobby)
                    task = self.task(cls)
                    task.open_hub = task._hub_page_visible
                    task.select_target = lambda item, sub: task._target_confirmed(item, sub)
                    task.click_box = Mock()
                    task.click_rect_random = Mock()
                    task._match_fight_page = Mock(wraps=task._match_fight_page)
                    pages = iter(['190', '190', landing] if queued else [landing])

                    def press(match, box, **_):
                        self.assertTrue(task.ocr(match=match, box=box))
                        self.set_frame(next(pages))
                        return True

                    task.wait_click_ocr = Mock(side_effect=press)
                    task.sleep = lambda _: self.set_frame(next(pages))
                    self.assertTrue(task.auto_match(name))
                    task.wait_click_ocr.assert_called_once()
                    task._match_fight_page.assert_called_once()
                    task.click_box.assert_not_called()
                    task.click_rect_random.assert_not_called()

    def test_lobby_home_dark_drum_and_exit_dialog_are_not_a_fight(self):
        from src.tasks.ExperienceYoukaiTask import ExperienceYoukaiTask

        for cls in (NianBeastTask, ExperienceYoukaiTask):
            task = self.task(cls)
            for page in ('155', '175', '190', '313', '61'):
                with self.subTest(task=cls.__name__, page=page):
                    self.set_frame(page)
                    self.assertIsNone(task._match_fight_page())


@_requires_ok
class SekijiTaskTest(unittest.TestCase):
    """石距任务接线：配置归属、双入口路由、自动轮换旋钮判定、匹配/建队编排。"""

    def _task(self):
        stub = type('StubExecutor', (), {'scene': None})()
        t = SekijiTask(stub, None)
        t.config = dict(t.default_config)  # 框架 config 在 load_config 前为 None，测试直接给值
        t.sleep = lambda *a: None
        t.box_of_screen = lambda *a, **k: (0, 0, 1, 1)
        return t

    def test_config_ownership(self):
        """组队方式/入口配置删除，匹配并入 UserStatus（队长/自动匹配）。"""
        t = self._task()
        self.assertNotIn('Team Mode', t.default_config)
        self.assertNotIn('Team Entry', t.default_config)
        self.assertNotIn('Team Mode', t.config_type)
        self.assertNotIn('Team Entry', t.config_type)
        self.assertEqual(t.default_config.get('UserStatus'), '队长')
        self.assertEqual(t.config_type['UserStatus']['options'], ['队长', '自动匹配', '公开组队'])
        self.assertFalse(t.default_config.get('Auto Rotation'))
        # 石距（周一~周五）次数储存上限 2 次、愤怒的石距（周六~周日）1 次（官方介绍
        # 232/233）——默认按当日玩法自动设置
        cap = 1 if datetime.datetime.now().weekday() >= 5 else 2
        self.assertEqual(t.default_config.get('AttackNumber'), cap)
        self.assertIn('储存上限', t.config_description['AttackNumber'])
        # 多人恒禁用玩法：Humanize 三键全裁（TEAM_SESSION=True 下 Enable 零效果）
        for key in ('Humanize Enable', 'Humanize Min', 'Humanize Max'):
            self.assertNotIn(key, t.default_config, key)
        # 邀请好友属于队长建队路：继承保留
        self.assertIn('Friend 1', t.default_config)
        self.assertIn('FindMode', t.default_config)

    def test_public_mode_targets_create_and_start_wait(self):
        """石距公开组队：不按好友名单邀请/等待，建队取消「不公开」勾选；开战前用长等待
        等任意路人（_gather_team），队长私房没填好友直接提示。"""
        t = self._task()
        t.config['UserStatus'] = '公开组队'
        self.assertEqual(t._invite_targets(), [])

        confirmed = iter([True, False])   # 首查已勾「不公开」→ 点击取消 → 复核未勾
        clicks = []
        t._open_create_dialog = lambda: True
        t.wait_ocr = lambda *a, **k: [Mock()]
        t._private_confirmed = lambda box=None, patch=None: next(confirmed)
        t.ocr_and_click = lambda match, **kw: clicks.append(match) or True
        t.wait_click_ocr = lambda *a, **k: True
        self.assertTrue(t.create_team('石距', public=True))
        self.assertEqual(clicks, [['不公开', '仅邀请'], ['创建']])

        # 队长私房：不进取消分支
        t.config['UserStatus'] = '队长'
        confirmed = iter([True])
        clicks.clear()
        self.assertTrue(t.create_team('石距'))
        self.assertEqual(clicks, [['创建']])

        # 开战前等人：公开房用长等待等任意路人入队，等到可点即就位，散房原样上报
        t.config['UserStatus'] = '公开组队'
        seen = []
        t.wait_room_start_clickable = lambda wait, **kw: seen.append(wait) or 'clickable'
        self.assertEqual(t._gather_team(), 'ready')
        self.assertEqual(seen, [t.PUBLIC_JOIN_WAIT])
        t.wait_room_start_clickable = lambda wait, **kw: 'disbanded'
        self.assertEqual(t._gather_team(), 'disbanded')

        # 队长私房没填好友：不会有队友进队，不空等也不点，直接提示配置问题
        t.config['UserStatus'] = '队长'
        warns = []
        t.log_warning = lambda msg, **kw: warns.append(msg)
        t.room_teammate_count = lambda: 0
        self.assertIs(t._gather_team(), False)
        self.assertTrue(any('未填写好友' in w for w in warns))

    def test_hub_created_route(self):
        """创建队伍+大厅路：开加成 → open_hub → select → 轮换(按需) → create_team → 置位。"""
        t = self._task()
        calls = []
        t.open_buff = lambda selected: calls.append('buff') or True
        t.open_hub = lambda: calls.append('hub') or True
        t.select_target = lambda item, sub=None: calls.append(item) or True
        t.create_team = lambda item, sub=None, public=False: calls.append('create') or True
        t._toggle_hub_rotation = lambda: calls.append('rotation')

        t.config['Auto Rotation'] = True
        self.assertTrue(t.dungeon_page())
        self.assertEqual(calls, ['buff', 'hub', '石距', 'rotation', 'create'])
        self.assertTrue(t._hub_room_ready)
        # leader_page 消费置位标志 → 直接进邀请阶段
        self.assertTrue(t.leader_page())
        self.assertFalse(t._hub_room_ready)

    def test_sekiji_create_dialog_two_column(self):
        """石距大厅创建弹窗两列版式（实测）：无预选继承行/取消钮——蓝勾复核后
        直接点「45 创建」（体力数字与按钮文字合并成条，str 全等会失配，须正则子串）。"""
        from tests.test_team_hub import FakePrimitives

        stub = type('StubExecutor', (), {'scene': None})()
        task_cls = type('SekijiDlgFake', (FakePrimitives, SekijiTask), {'frame': None})
        t = task_cls.__new__(task_cls)
        FakePrimitives.__init__(t)
        SekijiTask.__init__(t, stub, None)
        t.config = dict(t.default_config)
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        x1, y1, x2, y2 = t.SEKIJI_PRIVATE_CHECK_PATCH
        frame[int(y1 * 1080):int(y2 * 1080), int(x1 * 1920):int(x2 * 1920)] = (255, 40, 20)  # BGR 蓝勾
        t.frame = frame
        t.add_text(0.685, 0.869, '创建队伍')   # 大厅创建队伍按钮（实测位）

        def on_click(kind, key):
            if kind == 'ocr' and key == '创建队伍':
                t.add_text(0.499, 0.253, '创建队伍')          # 弹窗标题
                t.add_text(0.419, 0.594, '不公开（仅邀请）')   # 无 ✅ 前缀（227 同 163 口径）
                t.add_text(0.510, 0.713, '45 创建')           # 体力数字合并条目
            elif kind == 'ocr' and key == '45 创建':
                t.add_text(0.122, 0.057, '协战队伍')          # 193/224 房间标题

        t.on_click = on_click
        self.assertTrue(t.create_team('石距'))
        self.assertIn(('ocr', '45 创建'), t.clicks)   # 正则子串命中合并条目
        self.assertNotIn(('ocr', '取消'), t.clicks)   # 两列弹窗无取消钮

    def test_rotation_disabled_skips_toggle(self):
        t = self._task()
        t.open_buff = lambda selected: True
        t.open_hub = lambda: True
        t.select_target = lambda item, sub=None: True
        t.create_team = lambda item, sub=None, public=False: True
        clicked = []
        t._toggle_hub_rotation = lambda: clicked.append(1)
        t.config['Auto Rotation'] = False
        self.assertTrue(t.dungeon_page())
        self.assertEqual(clicked, [])

    def test_hub_fail_fails_dungeon_page(self):
        """大厅建队失败即败（场景路已删除，无回落）。"""
        t = self._task()
        t.open_buff = lambda selected: False
        t.open_hub = lambda: False
        self.assertFalse(t.dungeon_page())

    def test_rotation_knob_pixel_judgement(self):
        """旋钮白/蓝占比判定（关 / 开实测签名）：开启 True、关闭/按钮不在位 False。"""
        t = self._task()
        t.ocr = lambda match=None, box=None, **k: [FakeBox(0.869, 0.868, '自动轮换')]
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        # frame 是基类只读 property：用带类属性 frame 的子类遮蔽（test_team_hub 同法）
        t.__class__ = type('SekijiFrameStub', (t.__class__,), {'frame': frame})
        self.assertFalse(t._hub_rotation_on())          # 黑底=关闭签名（white 0/blue 0）
        x1, y1, x2, y2 = t.ROTATION_KNOB_PATCH
        frame[int(y1 * 1080):int(y2 * 1080), int(x1 * 1920):int(x2 * 1920)] = (200, 130, 60)  # BGR 亮蓝
        self.assertTrue(t._hub_rotation_on())           # 开启态签名（开判据 white>0.08 / blue>0.22，_orig 复测重锚）
        t.ocr = lambda match=None, box=None, **k: []    # 按钮不在位=按未开处理（不误判）
        self.assertFalse(t._hub_rotation_on())

    def test_matched_flow_wiring(self):
        """自动匹配身份：匹配连战循环接管（match 钩子装配 auto_match）；轮换开启时挂钩子。
        入场幂等检查另测（test_youkai_attempts），此处打桩隔离保持接线聚焦。"""
        t = self._task()
        t.config['UserStatus'] = '自动匹配'
        t.config['Auto Rotation'] = True
        calls = {}
        t.in_home_and_back = lambda: True
        t.auto_match = lambda item, sub_item=None, wait=None, on_selected=None: (
            calls.__setitem__('item', item), calls.__setitem__('on_selected', on_selected), True)[2]
        captured = {}
        t._matched_room_battle = lambda match: (captured.__setitem__('match', match), 'MATCH_OK')[1]
        self.assertTrue(t._run_impl())
        captured['match']()                              # 匹配钩子被装配且可调用
        self.assertEqual(calls['item'], '石距')
        self.assertIsNotNone(calls['on_selected'])       # 轮换开启 → 挂大厅轮换钩子

        t2 = self._task()
        t2.config['UserStatus'] = '自动匹配'
        t2.config['Auto Rotation'] = False
        calls2 = {}
        t2.in_home_and_back = lambda: True
        t2.auto_match = lambda item, sub_item=None, wait=None, on_selected=None: (
            calls2.__setitem__('on_selected', on_selected), True)[1]
        captured2 = {}
        t2._matched_room_battle = lambda match: (captured2.__setitem__('match', match), True)[1]
        self.assertTrue(t2._run_impl())
        captured2['match']()
        # on_selected 恒挂合并钩子（幂等定版）：轮换（按需）+ 大厅角标否决，
        # 轮换关闭时钩子仍在（只做角标复核）
        self.assertIsNotNone(calls2['on_selected'])

    def test_created_flow_wiring(self):
        """创建队伍路：dungeon_page → leader_page → invitation → leader_battle。
        入场幂等检查另测（test_youkai_attempts），此处打桩隔离保持接线聚焦。"""
        t = self._task()
        calls = []
        t.in_home_and_back = lambda: True
        t.dungeon_page = lambda: calls.append('dungeon') or True
        t.leader_page = lambda: calls.append('leader') or True
        t.invitation = lambda: calls.append('invite') or True
        t.leader_battle = lambda: calls.append('battle') or 'LEADER_OK'
        self.assertTrue(t._run_impl())
        self.assertEqual(calls, ['dungeon', 'leader', 'invite', 'battle'])
        # 邀请失败 → return False
        t2 = self._task()
        t2.in_home_and_back = lambda: True
        t2.dungeon_page = lambda: True
        t2.leader_page = lambda: True
        t2.invitation = lambda: False
        self.assertFalse(t2._run_impl())


@_requires_ok
class NianBeastTaskTest(unittest.TestCase):
    """年兽任务接线：仅匹配一条路、配置裁剪、匹配等待上限透传。"""

    def _task(self):
        stub = type('StubExecutor', (), {'scene': None})()
        t = NianBeastTask(stub, None)
        t.config = dict(t.default_config)
        t.sleep = lambda *a: None
        t.box_of_screen = lambda *a, **k: (0, 0, 1, 1)
        return t

    def test_config_ownership(self):
        """仅匹配：UserStatus/邀请好友/寻找模式全裁掉；匹配等待上限默认 120。"""
        t = self._task()
        for key in ('UserStatus', 'Friend 1', 'Friend 1 Tab', 'Friend 2', 'Friend 2 Tab', 'FindMode'):
            self.assertNotIn(key, t.default_config)
            self.assertNotIn(key, t.config_description)
            self.assertNotIn(key, t.config_type)
        self.assertEqual(t.default_config.get('Match Wait'), 120)
        self.assertEqual(t.config_type['Match Wait']['min'], 30)
        self.assertEqual(t.config_type['Match Wait']['max'], 600)
        # 年兽挑战次数储存上限 2 次（0:00/12:00 各恢复 1 次）——默认打满
        self.assertEqual(t.default_config.get('AttackNumber'), 2)
        self.assertIn('储存上限', t.config_description['AttackNumber'])
        # A 类预设御魂保留（房间内没有换队入口）；分组名恢复保留——式神录套御魂
        # 经 _apply_preset_souls 消费它与队伍名配套定位分组
        self.assertIn('Preset Enable', t.default_config)
        self.assertIn('Team Name', t.default_config)
        self.assertIn('Group Name', t.default_config)
        self.assertIn('Group Name', t.config_description)
        # 多人恒禁用玩法：Humanize 三键全裁（TEAM_SESSION=True 下 Enable 零效果）
        for key in ('Humanize Enable', 'Humanize Min', 'Humanize Max'):
            self.assertNotIn(key, t.default_config, key)

    def test_run_impl_passes_match_wait(self):
        """匹配等待上限透传 auto_match(wait=)（经 match 钩子装配进连战循环）。"""
        t = self._task()
        calls = {}
        captured = {}
        t.in_home_and_back = lambda: True
        t.open_buff = lambda selected: True

        def _auto_match(item, sub_item=None, wait=None, on_selected=None):
            calls['item'] = item
            calls['wait'] = wait
            return True

        t.auto_match = _auto_match
        t._matched_room_battle = lambda match: (captured.__setitem__('match', match),
                                                calls.__setitem__('battle', 1), 'MATCH_OK')[2]
        self.assertTrue(t._run_impl())
        captured['match']()                     # match 钩子装配且可调用
        self.assertEqual(calls['item'], '年兽')
        self.assertEqual(calls['wait'], 120)
        t.config['Match Wait'] = 300
        self.assertTrue(t._run_impl())
        captured['match']()
        self.assertEqual(calls['wait'], 300)

        t2 = self._task()
        t2.in_home_and_back = lambda: True
        t2.open_buff = lambda selected: False
        battle = []
        am_calls = []
        t2.auto_match = lambda item, sub_item=None, wait=None, on_selected=None: am_calls.append(1) or False
        t2._matched_room_battle = lambda match: battle.append(1) or False
        self.assertFalse(t2._run_impl())        # 连战循环桩返回 False
        self.assertEqual(battle, [1])           # 循环桩被调用
        self.assertEqual(am_calls, [])          # 匹配本体未触达（auto_match 已并入循环内）

    def test_matched_round_chain(self):
        """匹配房间单场：等人到齐 → 点挑战 → 准备链 → 检测自动 → 结算。本方是房主等有人
        进队（上限 60 秒），队员视角等房主开战（上限 120 秒）。"""

        def room(host, state):
            t = self._task()
            calls = []
            t.room_host_view = (lambda: True) if host else (lambda: False)
            t.wait_room_start_clickable = lambda wait, **kw: calls.append(('wait', wait)) or state
            t._click_room_challenge = lambda: calls.append('challenge') or True
            t.count = 1
            return t, calls

        t, calls = room(True, 'clickable')
        t._matched_ready_up = lambda wait: calls.append('ready') or 'battle'
        t.change_auto = lambda: True
        t._wait_battle_result = lambda: True
        self.assertTrue(t._matched_round())
        self.assertEqual(calls, [('wait', t.MATCH_ROOM_READY_WAIT), 'challenge', 'ready'])
        t, calls = room(False, 'clickable')
        t.wait_room_start_clickable = lambda wait, **kw: calls.append(('wait', wait)) or None   # 房主一直没开战
        t._matched_ready_up = lambda wait: self.fail('等到头没人开战，不该再空等准备页')
        self.assertFalse(t._matched_round())

    def test_empty_room_round_gives_up_without_waiting_for_a_prep_page(self):
        """本方是房主、等到头房里还是没人：不点挑战，也不再空等一段准备页，直接按本轮
        没开战交给调用方退房重配。"""
        from tests.test_matched_room import _make_task

        t = _make_task()
        t.add_text(0.122, 0.057, '协战队伍')
        t.features.append((0.95, 0.89, 'Challenge_Featrue'))
        t.wait_room_start_clickable = lambda wait, **kw: None
        t._matched_ready_up = lambda wait: self.fail('空房等到头不该再等准备页')
        t._click_room_challenge = lambda: self.fail('空房不点挑战')
        self.assertFalse(t._matched_round())

    def test_empty_room_waits_for_teammate_before_clicking(self):
        """空房（队友位没人）不点「挑战」，有人进队后才点。年兽房空房键是灰的，
        点了只弹「需要有队友才能开始战斗」；原实现拿这条提示当判据，点之前读不到，
        接任房主后空房照点。"""
        from tests.test_matched_room import _make_task

        t = _make_task()
        t.add_text(0.122, 0.057, '协战队伍')
        t.features.append((0.95, 0.89, 'Challenge_Featrue'))
        t.wait_until = lambda condition, **kw: condition() or condition()   # 连问两拍：头一拍只记在场人数
        t._matched_ready_up = lambda wait: False
        self.assertFalse(t._matched_round())                 # 空房：等到头没开战
        self.assertEqual(t.clicks, [])                       # 全程没点挑战

        t.add_text(0.50, 0.18, '路人甲')                     # 队友位 1 进人
        t.on_click = lambda *_: t.features.clear()           # 点完房间切走
        t._matched_ready_up = lambda wait: 'battle'
        t._wait_battle_result = lambda: True
        t.count = 1
        self.assertTrue(t._matched_round())
        self.assertEqual(t.clicks, [('box', 'Challenge_Featrue')])

    def test_exit_matched_room_skips_back_when_disbanded(self):
        """房间已散（打完自动散房）：不点 Back 直接回主页。"""
        t = self._task()
        back = []
        t._still_in_room = lambda: False
        t._exit_with_back_confirm = lambda box: back.append(1)
        t.in_home_and_back = lambda: True
        self.assertTrue(t._exit_matched_room())
        self.assertEqual(back, [])
        t._still_in_room = lambda: True
        self.assertTrue(t._exit_matched_room())
        self.assertEqual(back, [1])


if __name__ == '__main__':
    unittest.main()
