"""组队身份分流与匹配消费桩单测（组队入口配置删除，匹配并入身份）。

不启动窗口、不截图、不连接游戏：用可编程 Fake 桩复现素材实测状态
（155/163/165/166/188/189/190/191/114 的 OCR 中心与文案），断言：
- 组队入口/组队方式配置已全部删除（觉醒/御魂/石距/妖气金币/经验），能走大厅的一律大厅；
- 御魂身份分流：队长=大厅建队链、自动匹配=交给匹配骨架（进房/开战/重配），失败即败、
  不回落建队邀请链；单人保持选层页；
- 队长等好友：等好友时长内全部进队才开战，未到的按昵称定期重发邀请，到时退房结束任务；
  邀请按每位好友各自的所在页签先找，发出去没被接受不在其余页签里接着找；
  队长没填好友不空等也不点灰着的「挑战」，直接提示；房间被游戏收走回大厅重建；
- 首场后的默认邀请/默认接受按「默认邀请」设置行事；队员原地等邀请，不进探索；
- 队员一场打完房间散了等房主的重新邀请，接到就回房续打，等不到收工；「默认接受」确认一次即算；
- 觉醒：队长恒大厅（属性塔项映射、buff 前置庭院开、失败即败）、单人保持选层页；
- 经验/金币妖怪：身份五分派发（队员原地等邀请）、大厅每轮建队（次轮先回主页）、
  163 两列弹窗自实现（权限蓝勾像素复核）、匹配路队员战斗循环、空房被游戏自动开战
  时接着打而不是当散房退掉。
需 ok-script 框架环境运行（缺失时整模块跳过）：

    python -m unittest discover tests
"""
import os
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import OK_AVAILABLE, requires_ok as _requires_ok

if OK_AVAILABLE:
    import numpy as np

    from src.tasks.AwakeTask import AwakeTask
    from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask
    from src.tasks.BaseYoukaiTask import BaseYoukaiTask
    from src.tasks.ExperienceYoukaiTask import ExperienceYoukaiTask
    from src.tasks.GoldYoukaiTask import GoldYoukaiTask
    from src.tasks.NianBeastTask import NianBeastTask
    from src.tasks.SoulZonesTask import SoulZonesTask
    from src.tasks.mixins.home_buff import HomeBuffMixin
    from src.tasks.mixins.team_hub import TeamHubNavigator

    from tests.test_team_hub import FakeFrame, FakePrimitives


class Q1Primitives(FakePrimitives):
    """补齐任务级测试需要的框架原语桩（结算点击/切自动/回主页/探索导航）。
    不覆写 __init__（构造见 _make_task 的显式双链初始化）。"""

    def click_rect_random(self, rect, **kw):
        self.rect_clicks.append(rect)

    def change_auto(self):
        self.change_auto_calls += 1

    def Back_Home(self, **kw):
        self.back_home_calls += 1
        return True

    def into_explore(self, **kw):
        self.explore_calls.append('into_explore')
        return True

    def click_explore_entrance(self, **kw):
        self.explore_calls.append('explore_entrance')
        return True


def _make_task(cls, **config):
    """真实任务类 + 桩原语：FakePrimitives 方法优先，业务逻辑全真。
    显式双链初始化：FakePrimitives 只有无参 __init__，任务类 __init__ 需手动续链；
    frame 用类属性遮蔽框架只读 property（HomeBuffMixinTest 同款手法）。"""
    stub = type('StubExecutor', (), {'scene': None})()
    task_cls = type('Q1Fake', (Q1Primitives, cls), {'frame': None})
    t = task_cls.__new__(task_cls)
    FakePrimitives.__init__(t)      # 桩状态（texts/features/clicks/swipes/snapshots/frame/on_click）
    t.rect_clicks = []
    t.back_home_calls = 0
    t.change_auto_calls = 0
    t.explore_calls = []
    cls.__init__(t, stub, None)     # 任务配置链（default_config/config_description/config_type）
    t.config = dict(t.default_config)
    t.config.update(config)
    t.frame = FakeFrame()  # 蓝勾像素/帧几何用例可再覆写为真 ndarray
    return t


@_requires_ok
class DungeonRoundTest(unittest.TestCase):
    def test_stamina_popup_at_battle_entry_preserves_completed_count(self):
        from unittest.mock import Mock

        for role in ('单人', '队员'):
            with self.subTest(role=role):
                t = _make_task(SoulZonesTask, UserStatus=role, AttackNumber=3)
                t._lock_team = Mock()
                t._match_fight_page = lambda: None     # 队员：落位时不在准备页或战斗里
                t._member_room_or_reinvite = lambda: True      # 队员：还在房间里跟着打
                t._alone_exit = Mock(return_value=True)
                t._stamina_recent = lambda: t.count == 2 and t.blocked
                t.blocked = False

                def blocked_entry():
                    t.blocked = t.count == 2
                    return None if t.blocked else 'settled'

                t._prepare_dungeon_round = t._alone_round = blocked_entry
                t._wait_battle_result = Mock(return_value=True)
                t.wait_click_feature = Mock(return_value=False)
                run = t.Alone_battle if role == '单人' else t.Member_battle
                self.assertTrue(run())
                self.assertEqual(t.count - 1, 1)
                self.assertEqual(t.back_home_calls + t._alone_exit.call_count, 1)

    def test_early_exit_returns_home_for_every_role(self):
        """进页失败、等不到邀请这类提前退出：人还停在副本页/探索页，收尾补回主页。"""
        from unittest.mock import Mock

        for role in ('队长', '队员', '单人'):
            with self.subTest(role=role):
                t = _make_task(SoulZonesTask, UserStatus=role)
                t.in_home_and_back = t.info_set = t._open_buff_logged = Mock()
                t.dungeon_page = Mock(return_value=False)
                t.click_explore_entrance = Mock(return_value=True)
                t.wait_click_feature = Mock(return_value=False)    # 队员：等不到邀请
                t._home_visible = Mock(return_value=False)
                t._back_home_after_task = Mock()
                self.assertFalse(t._run_impl())
                t._back_home_after_task.assert_called_once_with()

    def test_auto_ready_only_for_supported_dungeons_and_requires_battle(self):
        from unittest.mock import Mock

        from src.tasks.SekijiTask import SekijiTask
        from src.tasks.TrueOrochiTask import TrueOrochiTask

        for cls in (TrueOrochiTask, SekijiTask, AwakeTask, SoulZonesTask):
            with self.subTest(task=cls.__name__):
                t = _make_task(cls, UserStatus='队长')
                t.count = 2
                t._round_entered = True
                t._battle_ready_up = Mock(return_value='ready')
                t.wait_battle_start = Mock(return_value=(None, True))
                t.click_green = Mock()
                self.assertFalse(t._prepare_dungeon_round())
                self.assertFalse(t._round_entered)
                self.assertEqual(t._battle_ready_up.call_count, int(cls is TrueOrochiTask))
                t.click_green.assert_not_called()

    def test_auto_ready_checked_state_skips_the_toggle_click(self):
        """「自动准备」模板两态同位命中：已勾选不补点（防切回关闭），未勾/无 patch 照点。"""
        from unittest.mock import Mock

        from src.tasks.TrueOrochiTask import TrueOrochiTask

        t = _make_task(TrueOrochiTask, UserStatus='队长')
        t.wait_battle_start = Mock(return_value=('ready', True))
        t.battle_entry_state = Mock(return_value=None)
        t.find_one = Mock(return_value=object())
        t.click_box = Mock()
        t._blue_patch_checked = Mock(return_value=True)
        self.assertEqual(t._battle_ready_up(10, t.READY_BOX, t.AUTO_READY_BOX, t.AUTO_READY_FEATURE,
                                           auto_ready_check_patch=t.AUTO_READY_CHECK_PATCH), 'ready')
        t.click_box.assert_not_called()
        t._blue_patch_checked.assert_called_once_with(t.AUTO_READY_CHECK_PATCH)
        t._blue_patch_checked = Mock(return_value=False)
        self.assertEqual(t._battle_ready_up(10, t.READY_BOX, t.AUTO_READY_BOX, t.AUTO_READY_FEATURE,
                                           auto_ready_check_patch=t.AUTO_READY_CHECK_PATCH), 'ready')
        t.click_box.assert_called_once()
        # 未提供勾选色块的玩法保持旧行为：模板命中即点
        t.click_box.reset_mock()
        self.assertEqual(t._battle_ready_up(10, t.READY_BOX, t.AUTO_READY_BOX), 'ready')
        t.click_box.assert_called_once()

    def test_prepare_dungeon_round_passes_auto_ready_check_patch(self):
        from unittest.mock import Mock

        from src.tasks.TrueOrochiTask import TrueOrochiTask

        t = _make_task(TrueOrochiTask, UserStatus='队长')
        t._battle_ready_up = Mock(return_value='ready')
        t.wait_battle_start = Mock(return_value=('battle', True))
        t._stamina_recent = Mock(return_value=False)
        t._battle_clear_time_visible = Mock(return_value=False)
        t.apply_battle_controls = Mock()
        t._prepare_dungeon_round()
        self.assertEqual(t._battle_ready_up.call_args.kwargs.get('auto_ready_check_patch'),
                         t.AUTO_READY_CHECK_PATCH)

    def test_true_orochi_preset_key_is_souls_only_semantics(self):
        """真蛇无换队入口：预设开关为御魂语义自有键（显示「应用预设御魂」），
        队伍名/分组名保留共享键（旧配置值不丢），开关插入序不变。"""
        from unittest.mock import Mock

        from src.tasks.TrueOrochiTask import TrueOrochiTask

        t = _make_task(TrueOrochiTask)
        self.assertNotIn('Preset Enable', t.default_config)
        self.assertIn('Preset Souls Enable', t.default_config)
        self.assertIs(t.default_config['Preset Souls Enable'], False)
        self.assertEqual(t.PRESET_ENABLE_KEY, 'Preset Souls Enable')
        for key in ('Team Name', 'Group Name', '翻页上限'):
            self.assertIn(key, t.default_config, key)
        keys = list(t.default_config)
        self.assertLess(keys.index('Preset Souls Enable'), keys.index('Team Name'))
        # 御魂应用只认自有键：旧键残留不生效
        t = _make_task(TrueOrochiTask, **{'Preset Souls Enable': True, 'Team Name': '蛇队'})
        t._shikigami_apply_souls = Mock(return_value=True)
        self.assertTrue(t._apply_preset_souls())
        t._shikigami_apply_souls.assert_called_once_with('蛇队', '')
        t = _make_task(TrueOrochiTask, **{'Preset Enable': True, 'Team Name': '蛇队'})
        self.assertFalse(t._apply_preset_souls())

    def test_true_orochi_solo_applies_souls_before_entering(self):
        """单人预设=庭院先套御魂再一次进真蛇：不再进真蛇→返回→重进一圈。"""
        from unittest.mock import Mock

        from src.tasks.TrueOrochiTask import TrueOrochiTask

        calls = []
        t = _make_task(TrueOrochiTask, UserStatus='单人',
                       **{'Preset Souls Enable': True, 'Team Name': '蛇队'})
        t.in_home_and_back = lambda: calls.append('home')
        t._apply_preset_souls = lambda: calls.append('souls') or True
        t.dungeon_page = lambda: calls.append('dungeon') or True
        t.Alone_battle = lambda: calls.append('battle') or True
        self.assertTrue(t._run_impl())
        self.assertEqual(calls, ['home', 'souls', 'dungeon', 'battle'])
        # 预设关闭：不套御魂，直接进本
        calls.clear()
        t = _make_task(TrueOrochiTask, UserStatus='单人')
        t.in_home_and_back = lambda: calls.append('home')
        t._apply_preset_souls = Mock(side_effect=AssertionError('未开启预设不应套御魂'))
        t.dungeon_page = lambda: calls.append('dungeon') or True
        t.Alone_battle = lambda: calls.append('battle') or True
        self.assertTrue(t._run_impl())
        self.assertEqual(calls, ['home', 'dungeon', 'battle'])


@_requires_ok
class PrepPageSwapTest(unittest.TestCase):
    """御魂组队身份的预设：首场先解锁房间阵容（锁定时点挑战直接开打，不出准备页），进战斗
    准备页在左下「预设」面板换一次出战式神，之后下一场开战前锁定一次，同一房间不再重检。"""
    ROOM = [(0.03, 0.92, 'Soul_Not_Lock'), (0.95, 0.89, 'Challenge_Featrue')]   # 未锁的房间、房主视角
    SWAPPERS = (SoulZonesTask, AwakeTask)        # 组队身份在战斗准备页换队的玩法

    def _soul(self, **config):
        t = _make_task(SoulZonesTask, UserStatus='队长',
                       **{'Preset Enable': True, 'Team Name': '魂土', **config})
        return self._in_an_unlocked_room(t)

    def _awake(self, **config):
        t = _make_task(AwakeTask, UserStatus='队长',
                       **{'Preset Enable': True, 'Team Name': '火队', **config})
        return self._in_an_unlocked_room(t)

    @staticmethod
    def _in_an_unlocked_room(t):
        from unittest.mock import Mock

        t.add_text(0.122, 0.057, '协战队伍')
        t.features += PrepPageSwapTest.ROOM
        t.Lock_team = Mock(return_value=True)
        t._stamina_recent = lambda: False
        t._battle_clear_time_visible = lambda: False
        t.battle_entry_state = lambda: None
        return t

    def test_first_round_unlocks_then_locks_again_after_the_swap(self):
        t = self._soul()
        t._lock_team()
        t._lock_team()                       # 首场没换到队之前一直是解锁
        t.Lock_team.assert_called_with(t.LOCK_BOX, lock=False, confirm=2)
        self.assertEqual(t.Lock_team.call_count, 2)
        t._prep_preset_done = True
        t._lock_team()                       # 换过队：下一场开战前锁定
        t.Lock_team.assert_called_with(t.LOCK_BOX, lock=True, confirm=2)
        self.assertEqual(t.Lock_team.call_count, 3)
        t._lock_team()                       # 同一房间认过一次：后续每场都不再检测
        self.assertEqual(t.Lock_team.call_count, 3)

    def test_lineup_lock_stays_unless_a_prep_page_swap_is_due(self):
        """预设关着、没填队伍名、或玩法没有这个面板（年兽）：照旧锁定阵容，不进换队流程；
        觉醒与御魂同一条链，组队身份开了预设就要在首场的准备页换队。"""
        from unittest.mock import Mock

        for cls, config, due in ((SoulZonesTask, {'Preset Enable': False}, False),
                                 (SoulZonesTask, {'Team Name': ''}, False),
                                 (NianBeastTask, {}, False),
                                 (SoulZonesTask, {}, True),
                                 (AwakeTask, {}, True)):
            with self.subTest(task=cls.__name__, config=config):
                t = _make_task(cls, UserStatus='队长',
                               **{'Preset Enable': True, 'Team Name': '魂土', **config})
                t.add_text(0.122, 0.057, '协战队伍')
                t.features += self.ROOM
                t.Lock_team = Mock(return_value=True)
                self.assertEqual(t._prep_swap_pending(), due)
                t._lock_team()
                t.Lock_team.assert_called_once_with(t.LOCK_BOX, lock=not due, confirm=2)

    def test_awake_team_roles_swap_on_the_prep_page_like_soul_zones(self):
        """觉醒的组队身份与御魂同一条链：首场先解锁，准备页亮鼓出来后换一次队，之后不再换；
        队员解锁点了就走；换队失败同样不拿当前阵容开打，先点左上箭头回主页。"""
        from unittest.mock import Mock

        t = self._awake()
        t._lock_team()
        t.Lock_team.assert_called_with(t.LOCK_BOX, lock=False, confirm=2)
        t.new_ready_drum_check = Mock(return_value=lambda: 'drum')
        t.wait_until = lambda check, **kw: check()
        t.prep_panel_swap = Mock(return_value=True)
        t.wait_battle_start = Mock(return_value=('battle', True))
        self.assertEqual(t._prepare_dungeon_round(), 'battle')
        t.prep_panel_swap.assert_called_once_with('火队', '')
        self.assertEqual(t._prepare_dungeon_round(), 'battle')
        t.prep_panel_swap.assert_called_once()

        member = self._awake()
        member.config['UserStatus'] = '队员'
        member.features = [member.features[-2]]                 # 队员视角：右下没有「挑战」
        member._lock_team()
        member.Lock_team.assert_called_once_with(member.LOCK_BOX, lock=False, confirm=0)
        member.new_ready_drum_check = Mock(return_value=lambda: 'drum')
        member.wait_until = lambda check, **kw: check()
        member.prep_panel_swap = Mock(return_value=False)
        member.wait_battle_start = Mock()
        self.assertIsNone(member._prepare_dungeon_round())
        member.wait_battle_start.assert_not_called()
        self.assertEqual(member.rect_clicks, [member.box_of_screen(*member.PREP_BACK_RECT)])

    def test_the_prep_page_swap_is_shared_by_soul_zones_and_awake_only(self):
        """在战斗准备页换队的是御魂和觉醒（同一个准备页）；其余组队玩法不开这条链，预设说明里
        也不提准备页。"""
        from src.tasks.SekijiTask import SekijiTask
        from src.tasks.TrueOrochiTask import TrueOrochiTask

        for cls in (SoulZonesTask, AwakeTask, TrueOrochiTask, SekijiTask, NianBeastTask):
            with self.subTest(task=cls.__name__):
                self.assertEqual(cls.PREP_PRESET_SWAP, cls in self.SWAPPERS)
                t = _make_task(cls)
                self.assertEqual("战斗准备页" in t.config_description.get("Preset Enable", ""), cls in self.SWAPPERS)

    def test_a_member_locks_without_waiting_for_the_icon_to_flip(self):
        """队员视角回锁点了就走：房主随时可能开战，等图标翻转的这两三秒里页面一换，补点会
        落在准备页左下的「预设」上把面板点开，鼓就点不了了。没点上也只是多走一次准备页。"""
        t = self._soul()
        t.features = [t.features[-2]]                 # 右下没有「挑战」：队员视角
        t._prep_preset_done = True
        t._lock_team()
        t.Lock_team.assert_called_once_with(t.LOCK_BOX, lock=True, confirm=0)

    def test_the_lock_icon_is_waited_for_when_the_room_has_just_landed(self):
        """进房刚落位那一拍房间标题先到、锁图标还没画出来：等到图标出来再动手。原先直接报
        无法识别，首场该解的锁没解开，锁定阵容不出准备页，这一间就再也换不了队。"""
        t = self._soul()
        t.features = [t.features[-1]]                 # 房主视角在，锁图标还没画出来
        windows = []

        def polling(check, **kw):
            windows.append(kw['time_out'])
            for poll in range(3):
                if poll == 2:
                    t.features += self.ROOM[:1]       # 第三拍图标画出来了
                if state := check():
                    return state
            return None

        t.wait_until = polling
        t._lock_team()
        self.assertEqual(windows, [t.LOCK_ICON_WAIT])
        t.Lock_team.assert_called_once_with(t.LOCK_BOX, lock=False, confirm=2)

    def test_the_lock_is_left_alone_if_the_icon_never_shows_or_the_room_is_gone(self):
        """等不到图标不碰锁；等的过程中房间没了（房主开战、到点自动开战）立刻收手。"""
        t = self._soul()
        t.features = [t.features[-1]]                 # 一直没画出来
        t.wait_until = lambda check, **kw: None
        self.assertFalse(t._lock_team())
        t.wait_until = lambda check, **kw: check() or None
        t.features += self.ROOM[:1]
        t.remove_text('协战队伍')                      # 房间没了
        self.assertFalse(t._lock_team())
        t.Lock_team.assert_not_called()

    def test_a_member_waits_for_the_room_to_be_drawn_before_touching_the_lock(self):
        """队员刚接受邀请时房间可能还在加载：等房间标题出来再解锁，首场才来得及出准备页换队
        （队长建队、自动匹配进房都有这一步）。房主手快、人一进房战就开了的（直接落在准备页、
        战斗或结算里）不等标题也不碰锁，直接交给后面的进战等待。"""
        from unittest.mock import Mock

        t = self._soul()
        t.config['UserStatus'] = '队员'
        t.remove_text('协战队伍')
        t.features = [t.features[-2]]                 # 队员视角：右下没有「挑战」
        t._match_fight_page = lambda: None            # 还没开战
        polls = []

        def wait_until(check, time_out=0, **kw):
            landing = time_out == t.MEMBER_LANDING_WAIT
            for _ in range(5):                        # 真身逐拍轮询到出现或超时
                if landing:                           # 只记落位等待的拍数，后面碰锁那次等待不算
                    polls.append(time_out)
                    if len(polls) >= 3:
                        t.add_text(0.122, 0.057, '协战队伍')   # 第三拍房间画出来了
                if hit := check():
                    return hit
            return None

        t.wait_until = wait_until
        t._prepare_dungeon_round = Mock(return_value=None)
        self.assertFalse(t.Member_battle())
        self.assertEqual(polls, [t.MEMBER_LANDING_WAIT] * 3)
        t.Lock_team.assert_called_once_with(t.LOCK_BOX, lock=False, confirm=0)

        # 默认接受且自己锁着阵容：房主一点「挑战」就直接进战斗；或接到时战已开、落在准备页
        for shown in ('prep', 'battle', 'settled'):
            with self.subTest(shown=shown):
                gone = self._soul()
                gone.config['UserStatus'] = '队员'
                gone.remove_text('协战队伍')
                gone._match_fight_page = lambda shown=shown: shown
                gone._prepare_dungeon_round = Mock(return_value=None)
                waits = []
                gone.wait_until = lambda check, time_out=0, **kw: waits.append(time_out) or (check() or None)
                logs = []
                gone.log_info = lambda msg, **kw: logs.append(msg)
                self.assertFalse(gone.Member_battle())
                self.assertEqual(waits, [gone.MEMBER_LANDING_WAIT])   # 一拍就认出来，没干等房间标题
                gone._prepare_dungeon_round.assert_called_once()
                gone.Lock_team.assert_not_called()     # 锁和准备都来不及，也不需要
                self.assertTrue(any('房主已经开战' in msg for msg in logs), logs)

    def test_prep_page_is_swapped_once_before_the_ready_drum(self):
        from unittest.mock import Mock

        t = self._soul()
        t.new_ready_drum_check = Mock(return_value=lambda: 'drum')     # 准备页亮鼓可见
        t.wait_until = lambda check, **kw: check()
        t.prep_panel_swap = Mock(return_value=True)
        t.wait_battle_start = Mock(return_value=('battle', True))
        self.assertEqual(t._prepare_dungeon_round(), 'battle')
        t.prep_panel_swap.assert_called_once_with('魂土', '')
        self.assertTrue(t._prep_preset_done)
        self.assertLessEqual(t.wait_battle_start.call_args.kwargs['timeout'], t.TEAM_START_TIMEOUT)
        self.assertEqual(t._prepare_dungeon_round(), 'battle')         # 续场：不再换队
        t.prep_panel_swap.assert_called_once()

    def test_direct_entry_skips_the_swap_and_leaves_it_for_the_next_round(self):
        """锁定阵容时点挑战直接开战、没有准备页：这场不换，下一场有准备页再换。"""
        from unittest.mock import Mock

        t = self._soul()
        t.battle_entry_state = Mock(return_value='battle')
        t.prep_panel_swap = Mock()
        self.assertEqual(t._prep_preset_swap(30, lambda clicked: None), (True, 30))
        t.prep_panel_swap.assert_not_called()
        self.assertFalse(t._prep_preset_done)

    def test_failed_swap_ends_the_round(self):
        from unittest.mock import Mock

        t = self._soul()
        t.new_ready_drum_check = Mock(return_value=lambda: 'drum')
        t.wait_until = lambda check, **kw: check()
        t.prep_panel_swap = Mock(return_value=False)
        t.wait_battle_start = Mock()
        self.assertIsNone(t._prepare_dungeon_round())
        t.wait_battle_start.assert_not_called()      # 不拿当前阵容硬打
        self.assertFalse(t._prep_preset_done)
        # 结束前先点左上箭头回主页：这个箭头没有模板可认，通用的回主页认不出它，留在这一页收尾穿不出去
        self.assertEqual(t.rect_clicks, [t.box_of_screen(*t.PREP_BACK_RECT)])

    def test_solo_never_swaps_on_a_prep_page(self):
        """单人用的是各层专用队伍，在选层页换好直接进战；通用队伍名还留着（填了专用队伍后
        设置里那一行会隐藏，存着的值还在）也不该在准备页把它换掉。"""
        t = _make_task(SoulZonesTask, UserStatus='单人',
                       **{'Preset Enable': True, 'Team Name': '魂土', 'Moans Team': '悲鸣队'})
        self.assertEqual(t._dungeon_team_name(), '悲鸣队')
        self.assertFalse(t._prep_swap_pending())
        t.config['UserStatus'] = '队长'
        self.assertTrue(t._prep_swap_pending())

    def test_a_prep_page_that_never_shows_leaves_only_a_short_grace_to_the_battle_wait(self):
        """等准备页等到头（既没出准备页也没进战）：这段等待已经花掉，只给后面的开战等待留
        一小段余量，不再把整个窗口原样再给一遍（队员侧要两段 300 秒才报未确认进战）。"""
        from types import SimpleNamespace
        from unittest.mock import Mock, patch

        t = self._soul()
        t.new_ready_drum_check = Mock(return_value=lambda: None)
        t.wait_until = lambda check, **kw: None
        clock = iter((0.0, 300.0))                   # 进等待时 0 秒，等到头 300 秒
        with patch('src.tasks.BaseTeamDungeonTask.time', SimpleNamespace(monotonic=lambda: next(clock))):
            self.assertEqual(t._prep_preset_swap(300, lambda clicked: None), (True, t.TEAM_START_TIMEOUT))
        self.assertFalse(t._prep_preset_done)

    def test_matched_room_swaps_on_the_prep_page_too(self):
        from unittest.mock import Mock

        t = self._soul()
        t.config['UserStatus'] = '自动匹配'
        t._prep_preset_swap = Mock(return_value=(True, 90))
        t._battle_ready_up = Mock(return_value='battle')
        self.assertEqual(t._matched_ready_up(120), 'battle')
        t._prep_preset_swap.assert_called_once()
        self.assertEqual(t._battle_ready_up.call_args.args[0], 90)


@_requires_ok
class LeaderWaitTest(unittest.TestCase):
    """队长等好友就位：等好友时长内全部进队才开战，未到的按昵称定期重发邀请，到时退房结束。"""

    ROOM_TITLE = (0.122, 0.057, '协战队伍')
    SLOT_1, SLOT_2 = (0.50, 0.18), (0.83, 0.18)     # 落在 TEAM_SLOT_BOXES 两位内

    def _leader(self, **config):
        from unittest.mock import Mock

        t = _make_task(SoulZonesTask, UserStatus='队长',
                       **{'AttackNumber': 1, 'Friend 1': '甲', 'Friend 2': '乙', **config})
        t.add_text(*self.ROOM_TITLE)
        t._lock_team = t._prepare_and_start_battle = t._prepare_dungeon_round = Mock()
        t._wait_battle_result = t._exit_with_back_confirm = Mock()
        t.invited = []
        t._invite_one = lambda name, xy, box, findmode: t.invited.append((name, xy)) or True
        return t

    @staticmethod
    def _frozen_clock():
        """钉住等人模块的时钟：重发邀请的耗时是按真实时钟从等待窗里扣的，机器忙时一次重发
        就扣掉十几毫秒，片长的精确断言会漂；钉住后每片才是整的。"""
        from types import SimpleNamespace
        from unittest.mock import patch

        return patch('src.tasks.mixins.invite.time', SimpleNamespace(monotonic=lambda: 0.0))

    def test_full_team_is_ready_without_reinviting(self):
        t = self._leader()
        t.add_text(*self.SLOT_1, '甲')
        t.add_text(*self.SLOT_2, '乙')
        waits = []
        t.wait_until = lambda check, time_out=0, **kw: waits.append(time_out) or check()
        self.assertEqual(t._wait_teammates_ready(['甲', '乙']), 'ready')
        self.assertEqual(waits, [t.REINVITE_INTERVAL])
        self.assertEqual(t.invited, [])

    def test_missing_friend_is_reinvited_until_arriving(self):
        t = self._leader()
        t.add_text(*self.SLOT_1, '甲')
        waits = []

        def wait_until(check, time_out=0, **kw):
            waits.append(time_out)
            if len(waits) == 1:
                return None                      # 第一片到时，乙还没进队
            t.add_text(*self.SLOT_2, '乙')         # 重发邀请后乙进队
            return check()

        t.wait_until = wait_until
        self.assertEqual(t._wait_teammates_ready(['甲', '乙']), 'ready')
        self.assertEqual(waits, [20, 20])
        self.assertEqual(t.invited, [('乙', t.INVITE_SLOT_POINTS[1])])

    def test_wait_window_is_split_into_reinvite_intervals(self):
        """默认 120 秒=6 片 20 秒、片间重发 5 次；非整除的时长末片取余量，余量不够再等一片就不重发。"""
        for total, slices, invites in ((120, [20] * 6, 5), (45, [20, 20, 5], 1)):
            with self.subTest(total=total):
                t = self._leader(**{'Team Wait': total})
                t.add_text(*self.SLOT_1, '甲')
                seen = []
                t.wait_until = lambda check, time_out=0, _seen=seen, **kw: _seen.append(time_out)
                with self._frozen_clock():
                    self.assertIsNone(t._wait_teammates_ready(['甲', '乙']))
                self.assertEqual(seen, slices)
                self.assertEqual(len(t.invited), invites)

    def test_returning_friends_get_a_grace_before_the_first_reinvite(self):
        """续场回到房间：没到位的好友多半还在回房路上，头 30 秒不重发邀请（重发会打开
        邀请面板挡住队友位），过点再按没收到邀请重发——宽限不是按 20 秒一片凑的，第二片
        切到 30 秒为止；窗口太短等不到就只等不重发。"""
        for total, slices, invites in ((120, [20, 10, 20, 20, 20, 20, 10], 4), (45, [20, 10, 15], 0)):
            with self.subTest(total=total):
                t = self._leader(**{'Team Wait': total})
                t.add_text(*self.SLOT_1, '甲')
                seen = []
                t.wait_until = lambda check, time_out=0, _seen=seen, **kw: _seen.append(time_out)
                with self._frozen_clock():
                    self.assertIsNone(t._wait_teammates_ready(['甲', '乙'], returning=True))
                self.assertEqual(seen, slices)
                self.assertEqual(len(t.invited), invites)

    def test_entering_a_new_room_forgets_the_confirmed_lineup_lock(self):
        """换了一间房：上一间确认过的阵容锁不算数（重建的房起始未必是锁着的），新房重新认；
        队友数、房间时刻也一并归零。"""
        t = self._leader()
        t._mark_room_entered()
        t._room_team_size = 2
        t._confirmed_lineup = ('room', t.LOCK_BOX)
        t._mark_room_entered()
        self.assertIsNone(t._confirmed_lineup)
        self.assertEqual(t._room_team_size, 0)
        self.assertTrue(t._room_fresh)
        self.assertIsNotNone(t._room_since)

    def test_reinvite_time_counts_against_the_wait_window(self):
        """重发要逐个翻页签找人，离线好友一轮要几十秒：耗时计入等待窗，到点不再重发。"""
        from unittest.mock import patch

        t = self._leader()
        clock = [0.0]
        t._reinvite_missing = lambda targets, boxes: clock.__setitem__(0, clock[0] + 70)
        seen = []
        t.wait_until = lambda check, time_out=0, _seen=seen, **kw: _seen.append(time_out)
        with patch('src.tasks.mixins.invite.time') as fake:
            fake.monotonic = lambda: clock[0]
            self.assertIsNone(t._wait_teammates_ready(['甲', '乙']))
        # 等 20 秒 → 重发占 70 秒 → 再等 20 秒 → 只剩 10 秒，不够再等一片，不重发
        self.assertEqual(seen, [20, 20, 10])
        self.assertEqual(clock[0], 70)

    def test_wait_is_capped_by_the_room_lifetime_until_a_battle_is_fought(self):
        """刚建的房约 5 分钟不开战就被游戏收走：邀请本身耗掉的时间要从等好友窗口里扣，
        留出退房余量。开过一场回到房间，游戏的倒计时重新计，进房时刻作废，按完整窗口等。"""
        from unittest.mock import patch

        t = self._leader(**{'Team Wait': 240})
        t.add_text(*self.SLOT_1, '甲')
        seen = []
        t.wait_until = lambda check, time_out=0, _seen=seen, **kw: _seen.append(time_out)
        with patch('src.tasks.mixins.team_room.time') as fake:
            fake.monotonic = lambda: 200.0
            t._room_since = 20.0                       # 建房后邀请已花去 180 秒
            self.assertIsNone(t._wait_teammates_ready(['甲', '乙']))
            self.assertEqual(seen[0], 20)
            self.assertEqual(sum(seen), 300 - 180 - t.ROOM_EXIT_MARGIN)
            seen.clear()
            t._room_since = None                       # 开过一场：倒计时重新计
            self.assertIsNone(t._wait_teammates_ready(['甲', '乙']))
            self.assertEqual(sum(seen), 240)

    def test_leaving_for_battle_restarts_the_room_clock(self):
        """点「挑战」开战后房间倒计时重新计：进房时刻作废，之后等人不受旧时刻封顶；
        新房间标记不动，留给这一间首场结算后的弹窗巡检。"""
        t = self._leader()
        t._mark_room_entered()
        t.click_entry_confirm = lambda click, *a, **kw: click() or True
        t.features = [(0.95, 0.9, 'Challenge_Featrue')]
        self.assertTrue(t._click_room_challenge())
        self.assertIsNone(t._room_since)
        self.assertTrue(t._room_fresh)

    def test_a_single_missed_title_does_not_count_as_a_closed_room(self):
        """房间标题单帧读不到不下结论：换一帧再读，仍在就还在房间里；两帧都没有才算不在。"""
        t = self._leader()
        t.add_text(*self.ROOM_TITLE)
        misses = [1]                       # 第一帧读不到（一帧遮挡/漏读）

        def ocr(**kw):
            if misses[0]:
                misses[0] -= 1
                return []
            return FakePrimitives.ocr(t, **kw)

        t.ocr = ocr
        self.assertTrue(t._still_in_room())     # 第二帧读到：仍在房间里
        misses[0] = 5
        self.assertFalse(t._still_in_room())    # 连续两帧都没有：房间不在

    def test_wait_window_is_clamped_to_the_selectable_range(self):
        for value, expected in ((9999, 240), (-5, 30), ('abc', 120), (90, 90)):
            with self.subTest(value=value):
                t = self._leader(**{'Team Wait': value})
                self.assertEqual(t._team_wait(), expected)

    def test_late_friend_is_reinvited_by_name_not_by_slot_order(self):
        """先接受的好友会占靠前的空位：空的是第 2 位，要请的是没来的甲，不是按位序对应的乙。"""
        t = self._leader()
        t.add_text(*self.SLOT_1, '乙')
        boxes = [t.box_of_screen(*box) for box in t.TEAM_SLOT_BOXES]
        t._reinvite_missing(['甲', '乙'], boxes)
        self.assertEqual(t.invited, [('甲', t.INVITE_SLOT_POINTS[1])])

    def _inviter(self, rosters, joins=None, stuck=False, **config):
        """真邀请链 + 邀请面板桩。rosters={页签: [昵称…]}：点空位打开面板停在第一页，点页签
        换页并换名单，点名单里的名字再点「邀请」=发出邀请、面板关闭；joins={昵称: 队友位}
        里的昵称收到邀请后出现在那一位；stuck=点了「邀请」面板也不关（邀请没发出去）。
        返回 (任务, 面板关着时被搜过的页签)。"""
        joins = joins or {}
        t = _make_task(SoulZonesTask, UserStatus='队长', **{'Friend 1': '甲', 'Friend 2': '乙', **config})
        tabs = list(rosters)
        room, invited, closed_searches = [], [], []
        state = {'tab': None}

        def show(tab):
            state['tab'] = tab
            panel = [(0.30 + 0.10 * i, 0.15, name) for i, name in enumerate(tabs)] if tab else []
            panel += [(0.45, 0.35 + 0.10 * i, name) for i, name in enumerate(rosters.get(tab, []))]
            t.texts = [*room, *panel]

        def on_click(kind, key):
            if kind == 'rel' and key[1] < 0.5:           # 点空位「+」：打开面板
                show(tabs[0])
            elif kind == 'ocr' and key in tabs:          # 点页签
                show(key)
            elif kind == 'ocr':
                invited.append(key)
            elif key == (0.6, 0.79):                     # 点「邀请」：面板关闭
                if invited[-1] in joins:
                    room.append((0.50 + 0.33 * joins[invited[-1]], 0.18, invited[-1]))
                if not stuck:
                    show(None)

        def wait_click_ocr(box=None, match=None, **kw):
            if not state['tab']:
                closed_searches.append(match.pattern)
            return FakePrimitives.wait_click_ocr(t, box=box, match=match, **kw)

        t.on_click = on_click
        t.wait_click_ocr = wait_click_ocr
        t.ocr_and_click = lambda match, time_out=6, box=None, **kw: t.wait_click_ocr(box=box, match=match)
        return t, closed_searches

    @staticmethod
    def _tab_clicks(t, rosters):
        return [key for kind, key in t.clicks if kind == 'ocr' and key in rosters]

    def test_a_friend_is_searched_on_their_own_tab_first(self):
        """给好友指定了所在页签就直接去那一页找：跨区的好友不再先在「好友」页白等一轮；
        指错了仍到其余页签找到；没指定的照「寻找队友模式」的顺序，两位好友可以不一样。"""
        rosters = {'好友': ['路人'], '跨区': ['甲'], '寮友': ['乙']}
        for config, want in (({'Friend 1 Tab': '跨区'}, ['跨区']),
                             ({'Friend 1 Tab': '好友'}, ['好友', '跨区']),
                             ({'Friend 1 Tab': '自动'}, ['好友', '跨区']),
                             ({'FindMode': '寮友'}, ['寮友', '好友', '跨区']),
                             ({'FindMode': '寮友', 'Friend 1 Tab': '跨区'}, ['跨区'])):
            with self.subTest(config=config):
                t, closed = self._inviter(rosters, joins={'甲': 0}, **config)
                self.assertTrue(t._invite_one('甲', t.INVITE_SLOT_POINTS[0], t.INVITE_CONFIRM_BOXES[0],
                                              t.config['FindMode']))
                self.assertEqual(self._tab_clicks(t, rosters), want)
                self.assertEqual(closed, [])
        t, closed = self._inviter(rosters, joins={'乙': 1}, **{'Friend 1 Tab': '跨区'})
        self.assertTrue(t._invite_one('乙', t.INVITE_SLOT_POINTS[1], t.INVITE_CONFIRM_BOXES[1], t.config['FindMode']))
        self.assertEqual(self._tab_clicks(t, rosters), ['好友', '跨区', '寮友'])    # 乙 没指定：列表顺序
        for name, point, box, want in (('甲', 0, t.INVITE_CONFIRM_BOXES[0], ['跨区']),
                                       ('乙', 1, t.INVITE_CONFIRM_BOXES[1], ['寮友'])):
            with self.subTest(friend=name):                              # 两位好友各搜各的页签
                t, closed = self._inviter(rosters, joins={name: point},
                                          **{'Friend 1 Tab': '跨区', 'Friend 2 Tab': '寮友'})
                self.assertTrue(t._invite_one(name, t.INVITE_SLOT_POINTS[point], box, t.config['FindMode']))
                self.assertEqual(self._tab_clicks(t, rosters), want)

    def test_an_unanswered_invite_does_not_search_the_other_tabs(self):
        """邀请发出后对方 20 秒没进队：面板已经关了，对方是还没接受、不在别的页签里——
        不再在关着的面板上把其余页签各白等到超时，直接进入下一次重试。"""
        rosters = {'好友': ['路人'], '跨区': ['甲']}
        t, closed = self._inviter(rosters, **{'Friend 1 Tab': '跨区'})
        self.assertFalse(t._invite_one('甲', t.INVITE_SLOT_POINTS[0], t.INVITE_CONFIRM_BOXES[0], t.config['FindMode']))
        self.assertEqual(self._tab_clicks(t, rosters), ['跨区'] * 3)      # 三次重试各只搜指定的那一页
        self.assertEqual(closed, [])
        self.assertEqual([key for kind, key in t.clicks if key == (0.6, 0.79)], [(0.6, 0.79)] * 3)

    def test_a_panel_left_open_by_a_failed_send_is_not_reopened(self):
        """点了「邀请」面板却没关（名字没点上、「邀请」点空）：重试时不再点空位「+」——面板
        开着时那一下会落在面板里的好友列表上点到别人；直接在开着的面板里接着找。"""
        rosters = {'好友': ['路人'], '跨区': ['甲']}
        t, closed = self._inviter(rosters, stuck=True, **{'Friend 1 Tab': '跨区'})
        self.assertFalse(t._invite_one('甲', t.INVITE_SLOT_POINTS[0], t.INVITE_CONFIRM_BOXES[0], t.config['FindMode']))
        opened = [key for kind, key in t.clicks if kind == 'rel' and key == (0.5, 0.35)]
        self.assertEqual(len(opened), 1)                                 # 只在头一次点开面板
        self.assertEqual(self._tab_clicks(t, rosters), ['跨区'] * 3)
        self.assertEqual(closed, [])

    def test_leader_exits_without_starting_when_a_friend_never_arrives(self):
        t = self._leader()
        t.add_text(*self.SLOT_1, '甲')
        t.wait_until = lambda check, **kw: None       # 乙始终没来
        self.assertFalse(t.leader_battle())
        t._prepare_and_start_battle.assert_not_called()
        t._exit_with_back_confirm.assert_called_once()
        self.assertEqual(t.back_home_calls, 1)
        self.assertTrue(any('等好友超时' in s for s in t.snapshots))

    def test_time_limit_during_the_wait_ends_the_task_normally(self):
        from unittest.mock import Mock

        t = self._leader()
        t._time_up = Mock(side_effect=(False, True))   # 进循环时未到点，等人期间到点
        t.wait_until = lambda check, **kw: check()
        self.assertTrue(t.leader_battle())
        t._prepare_and_start_battle.assert_not_called()
        self.assertEqual(t.snapshots, [])

    def test_room_gone_during_the_wait_is_rebuilt_then_gives_up_after_two_empty_rounds(self):
        """等人期间房间被游戏收走（空房约 5 分钟自动离开）：人已不在房间里，不点退房，
        回大厅重建再请一轮；连续两轮都没等到人就按收工，不无限重建。"""
        from unittest.mock import Mock

        t = self._leader(AttackNumber=0)
        t.remove_text('协战队伍')
        builds = []

        def wait_until(check, **kw):
            if builds:                      # 重建后的那一轮：等人期间房间又被收走
                t.remove_text('协战队伍')
            return check()

        def invite():
            builds.append(1)
            t.add_text(*self.ROOM_TITLE)   # 重建成功回到房间
            return True

        t.wait_until = wait_until
        t.in_home_and_back = Mock(return_value=True)
        t.dungeon_page = t.leader_page = Mock(return_value=True)
        t.invitation = invite
        self.assertTrue(t.leader_battle())
        self.assertEqual(len(builds), 1)   # 首轮被收走后重建一次；第二轮又没等到人就收工
        t._prepare_and_start_battle.assert_not_called()
        t._exit_with_back_confirm.assert_not_called()

    def test_leader_without_friends_is_told_what_to_do_instead_of_clicking(self):
        """队长没填好友：仅邀请的房间不会有人进队，空房的「挑战」点了也开不了战。
        直接提示改用其他身份并退房收尾，不空等、不点挑战。"""
        from unittest.mock import Mock

        t = _make_task(SoulZonesTask, UserStatus='队长', AttackNumber=1)
        t.add_text(*self.ROOM_TITLE)
        t._lock_team = t._prepare_and_start_battle = Mock()
        t._exit_with_back_confirm = Mock()
        warns = []
        t.log_warning = lambda msg, **kw: warns.append(msg)
        self.assertFalse(t.leader_battle())
        t._prepare_and_start_battle.assert_not_called()
        t._exit_with_back_confirm.assert_called_once()   # 人还在房间里，收尾先退房
        self.assertTrue(any('未填写好友' in w for w in warns))

    def test_public_room_without_friends_never_waits_for_a_name_list(self):
        from unittest.mock import Mock

        from src.tasks.SekijiTask import SekijiTask

        t = _make_task(SekijiTask, UserStatus='公开组队', AttackNumber=1)
        t._wait_teammates_ready = Mock(side_effect=AssertionError('公开房不按好友名单等待'))
        t.add_text(*self.ROOM_TITLE)
        t.add_text(*self.SLOT_1, '路人')                  # 任意路人入队即可开战
        t.features.append((0.95, 0.89, 'Challenge_Featrue'))
        t._lock_team = t._prepare_and_start_battle = t._exit_with_back_confirm = Mock()
        t._prepare_dungeon_round = Mock(return_value='battle')
        t._wait_battle_result = Mock(return_value=True)
        self.assertTrue(t.leader_battle())

    def test_public_room_rebuilds_when_nobody_comes_and_quits_after_two_empty_rounds(self):
        """公开房一直没人来：不点灰着的「挑战」，退房回大厅重建；连续两轮无人按收工（不算失败）。"""
        from unittest.mock import Mock

        from src.tasks.SekijiTask import SekijiTask

        t = _make_task(SekijiTask, UserStatus='公开组队', AttackNumber=0)
        t.add_text(*self.ROOM_TITLE)
        t.features.append((0.95, 0.89, 'Challenge_Featrue'))
        t._lock_team = t._prepare_and_start_battle = Mock()
        t._exit_with_back_confirm, t.in_home_and_back = (Mock(return_value=True) for _ in range(2))
        t.dungeon_page, t.leader_page, t.invitation = (Mock(return_value=True) for _ in range(3))
        self.assertTrue(t.leader_battle())
        self.assertEqual(t.dungeon_page.call_count, 1)             # 首轮空场后重建一次
        self.assertEqual(t._exit_with_back_confirm.call_count, 2)  # 重建前退房一次 + 收尾退房一次
        t._prepare_and_start_battle.assert_not_called()


@_requires_ok
class DefaultInviteTest(unittest.TestCase):
    """新房间首场结算后的默认邀请/默认接受：登记成同帧巡检的弹窗，按「默认邀请」设置行事；
    每进一个新房间都收一遍，同一房间的续场不再等。"""

    @staticmethod
    def _drive(task):
        """驱动弹窗巡检：每读一次时钟前进 0.3 秒，每次轮询换一张新帧。返回替换时钟的 patch。"""
        from unittest.mock import patch

        clock = [0.0]

        class _Time:
            @staticmethod
            def monotonic():
                clock[0] += 0.3
                return clock[0]

            @staticmethod
            def time():
                return 1_700_000_000 + clock[0]   # 弹窗门禁的节流也读这个时钟

        task.sleep = lambda seconds: setattr(task, 'frame', FakeFrame())
        return patch('src.tasks.mixins.navigation.time', _Time)

    def _settle(self, task):
        task.ready_drum_button = lambda rect=None: None    # 还在房间里：没有准备鼓
        task._room_fresh = True
        with self._drive(task):
            task._after_settle()

    def test_leader_ticks_default_only_when_enabled(self):
        for setting, clicks in (('勾选默认', [('box', '默认'), ('ocr', '确定')]),
                                ('每次询问', [('ocr', '确定')])):
            with self.subTest(setting=setting):
                t = _make_task(SoulZonesTask, UserStatus='队长', **{'Default Invite': setting})
                t.add_text(0.5, 0.5, '默认')
                t.add_text(0.5, 0.62, '确定')
                with self._drive(t):
                    self.assertEqual(t.sweep_prompts(t._settle_prompts(), wait=6), ['默认邀请'])
                self.assertEqual(t.clicks, clicks)

    def test_member_accepts_by_default_only_when_enabled(self):
        for setting, names, clicks in (
                ('勾选默认', ['默认接受'],
                 [('box', 'Member_Confirm'), ('feature', 'Leader_Invitation'), ('ocr', '确定')]),
                ('每次询问', [], [])):
            with self.subTest(setting=setting):
                t = _make_task(SoulZonesTask, UserStatus='队员', **{'Default Invite': setting})
                t.features += [(0.18, 0.34, 'Member_Confirm'), (0.49, 0.5, 'Leader_Invitation')]
                t.add_text(0.55, 0.55, '确定')
                with self._drive(t):
                    self.assertEqual(t.sweep_prompts(t._settle_prompts(), wait=6), names)
                self.assertEqual(t.clicks, clicks)

    def test_prompts_are_swept_for_every_new_room_but_not_for_followup_rounds(self):
        """默认邀请/默认接受是每个新房间首场之后各问一次：建队、重建、重新匹配进房都要收，
        同一房间的续场不再等。队员侧等「默认接受」的窗口更长。"""
        t = _make_task(SoulZonesTask, UserStatus='队长', AttackNumber=3)
        waits = []
        t.sweep_prompts = lambda prompts, **kw: waits.append(kw['wait']) or ['默认邀请']
        self._settle(t)             # 第一间房的首场
        t._after_settle()           # 同一房间的续场：不再问，也不再等
        t._mark_room_entered()      # 房间被收走后重建
        t._after_settle()
        self.assertEqual(waits, [t.SETTLE_PROMPT_WAIT] * 2)
        member = _make_task(SoulZonesTask, UserStatus='队员')
        waits.clear()
        member.sweep_prompts = t.sweep_prompts
        self._settle(member)
        self.assertEqual(waits, [member.MEMBER_CONFIRM_TIMEOUT])

    def test_matched_host_closes_the_invite_and_goes_back_to_the_room_at_once(self):
        """自动匹配成了房主：首场后只被问「默认邀请」，关掉它就收工回房开下一场，
        不陪不会来的「默认接受」等满队员侧的长窗口（房里队友到齐了却干等的就是这个）。"""
        import src.tasks.mixins.navigation as navigation

        for setting, clicks in (('勾选默认', [('box', '默认'), ('ocr', '确定')]),
                                ('每次询问', [('ocr', '确定')])):
            with self.subTest(setting=setting):
                t = _make_task(SoulZonesTask, UserStatus='自动匹配', **{'Default Invite': setting})
                t.add_text(0.5, 0.5, '默认')
                t.add_text(0.5, 0.62, '确定')
                t.ready_drum_button = lambda rect=None: None      # 还在房间里：没有准备鼓
                t._room_fresh = True
                with self._drive(t):
                    t._after_settle()
                    spent = navigation.time.monotonic()
                self.assertLess(spent, t.MEMBER_CONFIRM_TIMEOUT)
                self.assertEqual(t.clicks, clicks)

    def test_a_member_stops_waiting_for_prompts_once_the_host_has_started(self):
        """队员还在收首场后的弹窗时房主可能已经开战：房间没了、准备页的亮鼓或战斗一出现就
        收工去点准备，不陪还没来的「默认接受」等满长窗口。房间标题还在就一定没走，哪怕
        读得到鼓；上一场没散的结算页也不算。单人不会被谁带离页面，不问。"""
        import src.tasks.mixins.navigation as navigation

        t = _make_task(SoulZonesTask, UserStatus='队员')          # 登记了默认接受：窗口是长的那档
        drum = [None]
        logs = []
        t.ready_drum_button = lambda rect=None: drum[0]
        t.battle_result_visible = lambda: True                     # 上一场的结算页还没散
        t.log_info = lambda msg, **kw: logs.append(msg)
        t._room_fresh = True
        with self._drive(t):
            t._after_settle()
            spent = navigation.time.monotonic()
            self.assertGreaterEqual(spent, t.MEMBER_CONFIRM_TIMEOUT)
            self.assertEqual(t.clicks, [])
            drum[0] = object()                                     # 房主开战：准备页亮鼓
            t._room_fresh = True
            t._after_settle()
            self.assertLess(navigation.time.monotonic() - spent, 2)
        self.assertEqual(t.clicks, [])
        self.assertTrue(any('不再等' in msg for msg in logs), logs)   # 不说成「没有出现待处理的弹窗」
        t.add_text(0.122, 0.057, '协战队伍')                       # 还在房间里：读得到鼓也不算
        self.assertFalse(t._left_room_for_battle())

        solo = _make_task(SoulZonesTask, UserStatus='单人')
        solo._left_room_for_battle = lambda: self.fail('单人不会被谁带离页面')
        solo.count = 1
        with self._drive(solo):
            solo._after_settle()

    def test_a_prompt_still_showing_after_the_host_started_is_handled_first(self):
        """弹窗还压在战斗页上时照常收掉，不因为已经离页就丢下它。"""
        t = _make_task(SoulZonesTask, UserStatus='队员')
        t.features += [(0.18, 0.34, 'Member_Confirm'), (0.49, 0.5, 'Leader_Invitation')]
        t.add_text(0.55, 0.55, '确定')
        t.battle_controls_visible = lambda: True                   # 战斗已经开打
        t._room_fresh = True
        with self._drive(t):
            t._after_settle()
        self.assertEqual(t.clicks, [('box', 'Member_Confirm'), ('feature', 'Leader_Invitation'), ('ocr', '确定')])
        self.assertFalse(t._room_fresh)

    def test_a_member_stops_waiting_for_prompts_once_the_host_reinvites(self):
        """房主打完就散队、随即重新邀请，邀请条上却没有「默认接受」齿轮（房主没有开启默认邀请）：
        齿轮要有房主开了默认邀请才会挂在邀请条上，没开的每轮都得手动点「接受」。原先陪它等满
        30 秒的长窗口，邀请条早就过期了，根本走不到点「接受」那一步；现在条一出来就不等了，
        赶紧去接。队员和自动匹配成了队员的都一样。条上带着齿轮的照旧先把「默认接受」做完，
        确认过一次之后游戏自动接受；房主侧身份不认别人的邀请条。"""
        import src.tasks.mixins.navigation as navigation

        for role, config in (('队员', {}), ('自动匹配', {'Soul Zones': '悲鸣'})):
            with self.subTest(role=role):
                t = _make_task(SoulZonesTask, UserStatus=role, **config)
                t._round_host = False
                t.features.append((0.11, 0.505, 'Invitation_Confirm'))   # 好友申请那一行叠在上面：绿勾在第二行
                t.add_text(0.33, 0.55, '御魂悲鸣')
                logs = []
                t.log_info = lambda msg, **kw: logs.append(msg)
                t.ready_drum_button = lambda rect=None: None      # 还在房间里：没有准备鼓
                t._room_fresh = True
                with self._drive(t):
                    t._after_settle()
                    spent = navigation.time.monotonic()
                self.assertLess(spent, 2)
                self.assertEqual(t.clicks, [])                      # 点「接受」是下一步（_member_room_or_reinvite）的事
                self.assertTrue(any('房主已经重新邀请' in msg for msg in logs), logs)
                self.assertTrue(t._sees_default_accept())            # 齿轮没做成确认，下一间房首场后照旧去认

        # 条上带着齿轮：巡检照旧先把「默认接受」连同它引出的确认做完，不当成单纯的邀请放过去
        t = _make_task(SoulZonesTask, UserStatus='队员')
        t.features += [(0.11, 0.505, 'Invitation_Confirm'), (0.186, 0.505, 'Member_Confirm'),
                       (0.49, 0.5, 'Leader_Invitation')]
        t.add_text(0.33, 0.55, '御魂悲鸣')
        t.add_text(0.55, 0.55, '确定')
        logs = []
        t.log_info = lambda msg, **kw: logs.append(msg)
        t.ready_drum_button = lambda rect=None: None
        t._room_fresh = True
        with self._drive(t):
            t._after_settle()
        self.assertEqual(t.clicks, [('box', 'Member_Confirm'), ('feature', 'Leader_Invitation'), ('ocr', '确定')])
        self.assertTrue(t._default_accept_done)
        self.assertFalse(any('房主已经重新邀请' in msg for msg in logs), logs)

        # 自动匹配成了房主：别人发来的邀请条不打断房主自己的「默认邀请」弹窗
        host = _make_task(SoulZonesTask, UserStatus='自动匹配')
        host._round_host = True
        host.features.append((0.11, 0.505, 'Invitation_Confirm'))
        host.add_text(0.33, 0.55, '御魂悲鸣')
        logs = []
        host.log_info = lambda msg, **kw: logs.append(msg)
        host.ready_drum_button = lambda rect=None: None
        host._room_fresh = True
        with self._drive(host):
            host._after_settle()
            spent = navigation.time.monotonic()
        self.assertGreaterEqual(spent, host.SETTLE_PROMPT_WAIT)
        self.assertFalse(any('房主已经重新邀请' in msg for msg in logs), logs)

    def test_a_matched_member_accepts_the_reinvite_right_after_the_first_fight(self):
        """御魂自动匹配成了队员、设了「勾选默认」：首场打完房主就重新邀请（条上没有齿轮）。整条链
        走一遍——结算后的弹窗巡检一见到邀请条就收工，紧接着点「接受」回房接着打第二场，中间
        不再陪齿轮等满 30 秒。"""
        import src.tasks.mixins.navigation as navigation
        from unittest.mock import Mock

        t = _make_task(SoulZonesTask, UserStatus='自动匹配', AttackNumber=2, **{'Soul Zones': '悲鸣'})
        t._lock_team = Mock()
        t._round_host = False
        t.ready_drum_button = lambda rect=None: None
        t.battle_controls_visible = lambda: False
        rounds, began, accepted = [], [], []

        def fake_round(page):
            rounds.append(page)
            t.remove_text('协战队伍')                        # 打完即散，人回庭院
            t.features = [(0.5, 0.4, 'Home_Town')]
            if len(rounds) == 1:                             # 房主的重新邀请：条上没有齿轮
                t.features.append((0.11, 0.505, 'Invitation_Confirm'))
                t.add_text(0.33, 0.55, '御魂悲鸣')
            began.append(navigation.time.monotonic())
            return True

        def accept(kind, key):
            accepted.append(navigation.time.monotonic())
            t.features.clear()
            t.add_text(0.122, 0.057, '协战队伍')

        t._matched_round = fake_round
        t.on_click = accept
        t.add_text(0.122, 0.057, '协战队伍')
        t._mark_room_entered()                                # 刚匹配进的新房间：首场结算后要巡检默认接受
        match = Mock(return_value=False)
        t.in_home_and_back = Mock()
        with self._drive(t):
            self.assertTrue(t._matched_room_battle(match))
        self.assertEqual(rounds, ['room', 'room'])
        self.assertEqual(t.clicks, [('box', 'Invitation_Confirm')])
        match.assert_not_called()                            # 接到了邀请，没有重新匹配
        self.assertLess(accepted[0] - began[0], t.MEMBER_CONFIRM_TIMEOUT)

    def test_the_long_member_window_is_waited_only_for_the_default_accept_prompt(self):
        """长窗口是给晚一点才出现的「默认接受」留的：自动匹配设成「每次询问」时不登记它，
        成了队员就一个都不会被问，只按普通的短窗口等。"""
        for setting, wait in (('勾选默认', SoulZonesTask.MEMBER_CONFIRM_TIMEOUT),
                              ('每次询问', SoulZonesTask.SETTLE_PROMPT_WAIT)):
            with self.subTest(setting=setting):
                t = _make_task(SoulZonesTask, UserStatus='自动匹配', **{'Default Invite': setting})
                waits = []
                t.sweep_prompts = lambda prompts, **kw: waits.append(kw['wait']) or []
                self._settle(t)
                self.assertEqual(waits, [wait])

    def test_a_matched_host_without_any_prompt_does_not_wait_the_long_member_window(self):
        """自动匹配成了房主、一个弹窗都没出现（队友在结算前就走了，游戏不会再问默认邀请）：
        房主视角不会被问「默认接受」，照短窗口等，不陪队员侧的长窗口干等。"""
        t = _make_task(SoulZonesTask, UserStatus='自动匹配')
        waits = []
        t.sweep_prompts = lambda prompts, **kw: waits.append(kw['wait']) or []
        t.ready_drum_button = lambda rect=None: None
        self._settle(t)                                             # 队员视角：默认接受可能晚来
        t.features.append((0.95, 0.89, 'Challenge_Featrue'))         # 房主视角
        self._settle(t)
        self.assertEqual(waits, [t.MEMBER_CONFIRM_TIMEOUT, t.SETTLE_PROMPT_WAIT])

    def test_treasure_goes_first_and_each_prompt_is_handled_once(self):
        """御魂首场后「发现宝藏」弹窗可能和默认邀请叠着出现：一趟巡检都收掉，宝藏先点。"""
        t = _make_task(SoulZonesTask, UserStatus='队长')
        t.add_text(0.5, 0.25, '发现宝藏')
        t.add_text(0.5, 0.5, '默认')
        t.add_text(0.5, 0.62, '确定')
        with self._drive(t):
            self.assertEqual(t.sweep_prompts(t._settle_prompts(), wait=6), ['发现宝藏', '默认邀请'])
        self.assertEqual(t.clicks, [('rel', (0.1, 0.1)), ('box', '默认'), ('ocr', '确定')])

    def test_matched_identity_registers_both_sides(self):
        """自动匹配进房可能是队员也可能是房主：默认接受与默认邀请都登记，谁出现处理谁；
        「每次询问」时只留房主侧（关掉弹窗用），不碰「默认接受」。"""
        from src.tasks.SekijiTask import SekijiTask
        from src.tasks.TrueOrochiTask import TrueOrochiTask

        for role, setting, names in (
                ('自动匹配', '勾选默认', ['发现宝藏', '默认接受', '默认邀请']),
                ('自动匹配', '每次询问', ['发现宝藏', '默认邀请']),
                ('队员', '勾选默认', ['发现宝藏', '默认接受']),
                ('队员', '每次询问', ['发现宝藏']),
                ('队长', '每次询问', ['发现宝藏', '默认邀请']),
                ('单人', '勾选默认', ['邀请好友'])):
            with self.subTest(role=role, setting=setting):
                t = _make_task(SoulZonesTask, UserStatus=role, **{'Default Invite': setting})
                self.assertEqual([prompt[0] for prompt in t._settle_prompts()], names)
        for cls in (AwakeTask, TrueOrochiTask, SekijiTask):
            with self.subTest(task=cls.__name__):
                t = _make_task(cls, UserStatus='单人')
                names = [prompt[0] for prompt in t._settle_prompts()]
                self.assertEqual(names, [] if cls is TrueOrochiTask else ['邀请好友'])

    def test_solo_invite_popup_is_dismissed(self):
        t = _make_task(AwakeTask, UserStatus='单人')
        t.features.append((0.49, 0.5, 'Leader_Invitation'))
        t.add_text(0.59, 0.58, '确定')
        self._settle(t)
        self.assertEqual(t.clicks, [('box', 'Leader_Invitation'), ('ocr', '确定')])
        self.assertFalse(t._room_fresh)

    def test_member_waits_for_the_invite_where_it_stands(self):
        """队员不进探索：开加成后原地等邀请条。"""
        t = _make_task(SoulZonesTask, UserStatus='队员')
        steps = []
        t.info_set = lambda *a: steps.append(a)
        t._open_buff_logged = lambda: None
        t.click_explore_entrance = lambda **kw: self.fail('队员不必进探索等邀请')
        t.Member_battle = lambda: True
        t.wait_click_feature = lambda *a, **kw: t.explore_calls.append('invite') or True
        self.assertTrue(t._run_dungeon())
        self.assertEqual(t.explore_calls, ['invite'])
        self.assertEqual(steps, [('步骤', '等待队长邀请')])
        self.assertTrue(t._room_fresh)      # 接受邀请=进了新房间：首场结算后要巡检「默认接受」

    def test_the_default_accept_is_confirmed_once_per_host(self):
        """「默认接受」确认成了，同一位房主之后的邀请游戏会自动接受：再进他的房，首场结算后
        不再登记它，也不陪它等长窗口。确认没做成（弹窗没来、找不到确定）不算数；下一轮运行、
        重新匹配换了一间房都重新算。"""
        from tests.test_team_hub import FakeBox

        t = _make_task(SoulZonesTask, UserStatus='队员')
        gear = FakeBox(0.186, 0.34, 'Member_Confirm')
        self.assertFalse(t._confirm_default_accept(gear, t.frame))       # 确认弹窗没来
        self.assertTrue(t._sees_default_accept())
        t.features.append((0.49, 0.5, 'Leader_Invitation'))
        t.add_text(0.55, 0.55, '确定')
        self.assertTrue(t._confirm_default_accept(gear, t.frame))
        self.assertFalse(t._sees_default_accept())
        self.assertNotIn('默认接受', [prompt[0] for prompt in t._settle_prompts()])
        waits = []
        t.sweep_prompts = lambda prompts, **kw: waits.append(kw['wait']) or []
        self._settle(t)
        self.assertEqual(waits, [t.SETTLE_PROMPT_WAIT])
        t._humanize_reset()
        self.assertTrue(t._sees_default_accept())
        t._default_accept_done = True
        t._rejoin_matched_room(lambda: True)                             # 重新匹配进的另一间房
        self.assertFalse(t._default_accept_done)

    def test_the_long_default_accept_window_is_the_same_in_every_dungeon(self):
        """「默认接受」挂在首场结算之后、来得比别的弹窗晚，各玩法是同一张邀请条：队员侧的长窗口
        觉醒、真蛇与御魂一致。"""
        from src.tasks.TrueOrochiTask import TrueOrochiTask

        for cls in (SoulZonesTask, AwakeTask, TrueOrochiTask):
            with self.subTest(task=cls.__name__):
                t = _make_task(cls, UserStatus='队员')
                waits = []
                t.sweep_prompts = lambda prompts, **kw: waits.append(kw['wait']) or []
                self._settle(t)
                self.assertEqual(waits, [30])


@_requires_ok
class MemberReinviteTest(unittest.TestCase):
    """队员一场打完房间散了（跨区房主的队伍每场都要重新邀请）：原地等房主的重新邀请，在邀请条上
    点「接受」回房续打，接到的算新房间；等不到、或者不是本副本的邀请不接，按散队收工。"""

    def _member(self, cls=SoulZonesTask, **config):
        t = _make_task(cls, **{'UserStatus': '队员', **config})
        t.ready_drum_button = lambda rect=None: None      # 还没进下一场：没有准备鼓
        t.battle_controls_visible = lambda: False
        return t

    def _card(self, t, dungeon='御魂悲鸣', gear=False):
        """庭院左上的邀请条（好友申请那一行叠在上面）：绿勾在第二行，同一行写着副本名。"""
        t.features.append((0.11, 0.505, 'Invitation_Confirm'))
        if gear:
            t.features.append((0.186, 0.505, 'Member_Confirm'))
        t.add_text(0.33, 0.55, dungeon)

    @staticmethod
    def _accept_means_room(t):
        t.on_click = lambda kind, key: (t.features.clear(), t.add_text(0.122, 0.057, '协战队伍'))

    def test_still_in_the_room_or_already_in_the_next_battle_needs_no_invite(self):
        t = self._member()
        t.add_text(0.122, 0.057, '协战队伍')
        self.assertEqual(t._member_room_or_reinvite(), 'room')
        self.assertFalse(t._room_fresh)                   # 同一间房接着打，不算新房间
        t.remove_text('协战队伍')
        t.ready_drum_button = lambda rect=None: object()  # 房主已经开了下一场：准备页亮鼓、人还没点准备
        self.assertEqual(t._member_room_or_reinvite(), 'prep')
        self.assertFalse(t._room_fresh)
        t.ready_drum_button = lambda rect=None: None
        t.battle_controls_visible = lambda: True          # 已经打起来了
        self.assertEqual(t._member_room_or_reinvite(), 'battle')
        self.assertFalse(t._room_fresh)
        self.assertEqual(t.clicks, [])

    @staticmethod
    def _polling(t, change):
        """驱动等待：第二拍之前让 change 发生。返回 (替换后的 wait_until, 拍数表)。"""
        polls = []

        def wait_until(check, **kw):
            for _ in range(3):
                polls.append(1)
                if len(polls) == 2:
                    change()
                if page := check():
                    return page

        return wait_until, polls

    def test_the_next_battle_starting_during_the_wait_is_followed_at_once(self):
        """还在队里、只是上一拍没读到房间标题：等的这几秒里队长开了下一场，立刻跟上去，
        不当成散队等到头。"""
        t = self._member()
        drum = []
        t.ready_drum_button = lambda rect=None: drum[0] if drum else None
        t.wait_until, polls = self._polling(t, lambda: drum.append(object()))
        self.assertEqual(t._member_room_or_reinvite(), 'prep')
        self.assertEqual(len(polls), 2)
        self.assertFalse(t._room_fresh)
        self.assertEqual(t.clicks, [])

    def test_a_room_that_takes_the_member_in_by_itself_is_a_new_room(self):
        """默认接受已经确认过：游戏自己把人放进新房，没点过「接受」也算进了新房间。"""
        t = self._member()
        t.wait_until, _ = self._polling(t, lambda: t.add_text(0.122, 0.057, '协战队伍'))
        self.assertEqual(t._member_room_or_reinvite(), 'room')
        self.assertTrue(t._room_fresh)
        self.assertEqual(t.clicks, [])

    def test_the_hosts_new_invite_is_accepted_as_a_new_room(self):
        t = self._member()
        self._card(t)
        self._accept_means_room(t)
        self.assertTrue(t._member_room_or_reinvite())
        self.assertEqual(t.clicks, [('box', 'Invitation_Confirm')])
        self.assertTrue(t._room_fresh)                    # 新房间：首场后照例收默认接受

    def test_only_an_invite_for_this_dungeon_is_taken(self):
        """自动匹配只接所选层的邀请；队员层随房主，是御魂就接。"""
        matched = self._member(UserStatus='自动匹配', **{'Soul Zones': '悲鸣'})
        self._card(matched, dungeon='御魂神罚')
        logs = []
        matched.log_info = lambda msg, **kw: logs.append(msg)
        self.assertFalse(matched._member_room_or_reinvite())
        self.assertEqual(matched.clicks, [])
        self.assertIn('邀请条上写的不是悲鸣，不接', logs)
        member = self._member()
        self._card(member, dungeon='御魂神罚')
        self._accept_means_room(member)
        self.assertTrue(member._member_room_or_reinvite())
        self.assertEqual(member.clicks, [('box', 'Invitation_Confirm')])

    def test_the_reinvite_tolerates_a_misread_layer_name(self):
        """邀请条上的层名读法有出入（「虚无」读作「虛无」）也认得出来：照样接，不再白等 20 秒才重新匹配。"""
        t = self._member(UserStatus='自动匹配', **{'Soul Zones': '虚无'})
        self._card(t, dungeon='御魂虛无')
        self._accept_means_room(t)
        self.assertEqual(t._member_room_or_reinvite(), 'room')
        self.assertEqual(t.clicks, [('box', 'Invitation_Confirm')])

    def test_the_inviters_nickname_is_not_mistaken_for_the_dungeon(self):
        """邀请者的昵称里带着要打的层名，条上写的却是别的层：只认副本名那一行，不接。"""
        t = self._member(UserStatus='自动匹配', **{'Soul Zones': '悲鸣'})
        self._card(t, dungeon='御魂神罚')
        t.add_text(0.40, 0.477, '御魂悲鸣')                  # 昵称那一行：在绿勾中心线以上
        self._accept_means_room(t)
        logs = []
        t.log_info = lambda msg, **kw: logs.append(msg)
        self.assertFalse(t._member_room_or_reinvite())
        self.assertEqual(t.clicks, [])
        self.assertIn('邀请条上写的不是悲鸣，不接', logs)

    def test_a_layer_that_is_not_readable_yet_is_read_again(self):
        """绿勾先画出来、副本名晚一拍才读得到：接着等到读得到再接，不因为一次读不出就不接。"""
        t = self._member(UserStatus='自动匹配', **{'Soul Zones': '悲鸣'})
        t.features.append((0.11, 0.505, 'Invitation_Confirm'))
        self._accept_means_room(t)
        t.wait_until, polls = self._polling(t, lambda: t.add_text(0.33, 0.55, '御魂悲鸣'))
        self.assertEqual(t._member_room_or_reinvite(), 'room')
        self.assertEqual(len(polls), 3)                   # 等邀请两拍 + 接受后等落位一拍
        self.assertEqual(t.clicks, [('box', 'Invitation_Confirm')])

    def test_no_new_invite_ends_the_following(self):
        t = self._member()
        logs = []
        t.log_info = lambda msg, **kw: logs.append(msg)
        self.assertFalse(t._member_room_or_reinvite())
        self.assertEqual(t.clicks, [])
        self.assertIn(f'{t.MEMBER_REINVITE_WAIT} 秒内没有等到房主的重新邀请', logs)

    def test_the_default_accept_gear_on_the_card_is_settled_before_accepting(self):
        """默认接受还没确认过：邀请条上的齿轮连同它引出的确认先做完再点「接受」；
        设成「每次询问」的不碰齿轮。"""
        t = self._member()
        self._card(t, gear=True)

        def click(kind, key):
            if key == 'Member_Confirm':
                t.features = [f for f in t.features if f[2] != 'Member_Confirm'] + [(0.49, 0.5, 'Leader_Invitation')]
            elif key == 'Leader_Invitation':
                t.features = [f for f in t.features if f[2] != 'Leader_Invitation']
                t.add_text(0.55, 0.55, '确定')
            elif key == '确定':
                t.remove_text('确定')
            else:
                t.features.clear()
                t.add_text(0.122, 0.057, '协战队伍')

        t.on_click = click
        self.assertTrue(t._member_room_or_reinvite())
        self.assertEqual(t.clicks, [('box', 'Member_Confirm'), ('feature', 'Leader_Invitation'),
                                    ('ocr', '确定'), ('box', 'Invitation_Confirm')])
        self.assertTrue(t._default_accept_done)
        asking = self._member(**{'Default Invite': '每次询问'})
        self._card(asking, gear=True)
        self._accept_means_room(asking)
        self.assertTrue(asking._member_room_or_reinvite())
        self.assertEqual(asking.clicks, [('box', 'Invitation_Confirm')])

    def test_a_game_that_lets_the_member_in_by_itself_needs_no_accept_click(self):
        """点齿轮时游戏顺手把默认接受做掉、直接放进房间：确认弹窗不会再有，人已在房里。"""
        t = self._member()
        self._card(t, gear=True)
        self._accept_means_room(t)
        self.assertTrue(t._member_room_or_reinvite())
        self.assertEqual(t.clicks, [('box', 'Member_Confirm')])
        self.assertFalse(t._default_accept_done)          # 没做成确认：下一间房首场后还会去认

    def test_an_accept_that_does_not_lead_back_into_the_room_is_reported(self):
        t = self._member()
        self._card(t)
        warnings, snapshots = [], []
        t.log_warning = lambda msg, **kw: warnings.append(msg)
        t.snapshot = lambda label='': snapshots.append(label)
        self.assertFalse(t._member_room_or_reinvite())    # 点了「接受」，房间标题始终没出来
        self.assertEqual(t.clicks, [('box', 'Invitation_Confirm')] * 2)
        self.assertEqual(snapshots, ['重新邀请-没回到房间'])
        self.assertEqual(len(warnings), 1)

    def test_an_accept_that_lands_on_the_prep_page_or_in_the_battle_is_a_new_room(self):
        """接邀请时房主手快、人一进房战就开了：来不及锁阵容，直接落在准备页（还没点准备）、
        战斗或结算。这几种落位都算接到了——只认房间标题会把它们当成没回到房间，转头去重新匹配。"""
        for shown, page in (('prep', 'prep'), ('battle', 'battle'), ('settled', 'settled')):
            with self.subTest(shown=shown):
                t = self._member()
                self._card(t)
                warnings, snapshots, logs = [], [], []
                t.log_warning = lambda msg, **kw: warnings.append(msg)
                t.snapshot = lambda label='': snapshots.append(label)
                t.log_info = lambda msg, **kw: logs.append(msg)

                def click(kind, key):
                    if key == 'Invitation_Confirm':        # 房间标题没出来，人已经在下一场里
                        t.features.clear()
                        if shown == 'prep':
                            t.ready_drum_button = lambda rect=None: object()
                        elif shown == 'battle':
                            t.battle_controls_visible = lambda: True
                        else:
                            t.battle_entry_state = lambda: 'settled'

                t.on_click = click
                self.assertEqual(t._member_room_or_reinvite(), page)
                self.assertEqual(t.clicks, [('box', 'Invitation_Confirm')])
                self.assertTrue(t._room_fresh)             # 经邀请条进的房：首场后照例收默认接受
                self.assertEqual((warnings, snapshots), ([], []))
                self.assertFalse(any('已回到房间' in msg for msg in logs), logs)

    def test_a_member_keeps_following_the_host_who_reinvites(self):
        """队员循环：首场打完房间散了、房主重新邀请就接着打；等不到邀请才收工。"""
        from unittest.mock import Mock

        for reinvited, rounds in ((True, 2), (False, 1)):
            with self.subTest(reinvited=reinvited):
                t = self._member(AttackNumber=3)
                t._lock_team = Mock()
                t._prepare_dungeon_round = Mock(return_value='battle')
                t._after_settle = Mock(side_effect=lambda: t.remove_text('协战队伍'))   # 打完即散
                t._wait_battle_result = Mock(return_value=True)
                t.Back_Home = Mock()
                logs = []
                t.log_info = lambda msg, **kw: logs.append(msg)
                t.add_text(0.122, 0.057, '协战队伍')
                if reinvited:
                    self._card(t)
                    self._accept_means_room(t)
                self.assertTrue(t.Member_battle())
                self.assertEqual(t._wait_battle_result.call_count, rounds)
                self.assertEqual(t.clicks, [('box', 'Invitation_Confirm')] if reinvited else [])
                self.assertEqual(any('队伍已散，队员收工' in msg for msg in logs), True)
                t.Back_Home.assert_called_once()


@_requires_ok
class MroCompatTest(unittest.TestCase):
    """P 组 BuffBattleTask 混入 HomeBuffMixin 后，四个任务类不得再显式声明该 Mixin。"""

    def test_all_tasks_resolve_and_keep_abilities(self):
        for cls, base in ((SoulZonesTask, BaseTeamDungeonTask),
                          (AwakeTask, BaseTeamDungeonTask),
                          (ExperienceYoukaiTask, BaseYoukaiTask),
                          (GoldYoukaiTask, BaseYoukaiTask)):
            self.assertTrue(issubclass(cls, TeamHubNavigator), cls.__name__)
            self.assertTrue(issubclass(cls, HomeBuffMixin), cls.__name__)  # 经 BuffBattleTask 传入
            self.assertTrue(issubclass(cls, base), cls.__name__)


@_requires_ok
class EntryConfigRemovedTest(unittest.TestCase):
    """组队入口/组队方式配置在全部组队任务中删除。"""

    def test_team_entry_gone_everywhere(self):
        for cls in (SoulZonesTask, AwakeTask, ExperienceYoukaiTask, GoldYoukaiTask):
            t = _make_task(cls)
            self.assertNotIn('Team Entry', t.default_config, cls.__name__)
            self.assertNotIn('Team Entry', t.config_type, cls.__name__)
            self.assertNotIn('Team Entry', t.config_description, cls.__name__)

    def test_team_mode_gone_and_identity_has_match(self):
        """石距：Team Mode/Team Entry 删除，UserStatus 恢复且含「自动匹配」。"""
        from src.tasks.SekijiTask import SekijiTask
        t = _make_task(SekijiTask)
        self.assertNotIn('Team Mode', t.default_config)
        self.assertNotIn('Team Entry', t.default_config)
        self.assertEqual(t.config_type['UserStatus']['options'], ['队长', '自动匹配', '公开组队'])
        self.assertEqual(t.default_config.get('UserStatus'), '队长')

    def test_soulzones_identity_has_match(self):
        t = _make_task(SoulZonesTask)
        self.assertEqual(t.config_type['UserStatus']['options'], ['队长', '自动匹配', '队员', '单人'])

    def test_awake_identity_no_match(self):
        """觉醒身份锁定：仅 队长/队员/单人（大厅无匹配按钮，实测），防误加自动匹配回归；
        描述覆写为本任务口径，不带基类共享描述的匹配注记。"""
        t = _make_task(AwakeTask)
        self.assertEqual(t.config_type['UserStatus']['options'], ['队长', '队员', '单人'])
        self.assertEqual(t.default_config.get('UserStatus'), '队长')
        self.assertIn('觉醒大厅无匹配入口', t.config_description['UserStatus'])

    def test_removed_keys_in_startup_migration(self):
        """Team Entry/Team Mode 进启动迁移清单：旧档案 JSON 加载即剥除。"""
        from src.globals import _REMOVED_CONFIG_KEYS, _migrate_task_config
        self.assertIn('Team Entry', _REMOVED_CONFIG_KEYS)
        self.assertIn('Team Mode', _REMOVED_CONFIG_KEYS)
        data = {'Loop Minutes': 60, 'Team Entry': '场景', 'Team Mode': '创建队伍',
                'UserStatus': '队长'}
        self.assertTrue(_migrate_task_config(data, 'instance.json'))
        self.assertNotIn('Team Entry', data)
        self.assertNotIn('Team Mode', data)
        self.assertIn('UserStatus', data)   # 未列入清单的键不动


@_requires_ok
class SoulZonesIdentityTest(unittest.TestCase):
    """御魂身份分流：队长=大厅建队链、自动匹配=匹配骨架、单人保持选层页。"""

    def _matched_task(self):
        t = _make_task(SoulZonesTask, UserStatus='自动匹配')
        calls = []
        t._open_buff_logged = lambda: calls.append('buff')

        def auto_match(item, sub_item=None, wait=0, on_selected=None):
            calls.append(('auto_match', item, sub_item, wait))
            return True

        t.auto_match = auto_match
        t.SoulZones_page = lambda: 'SCENE_SENTINEL'
        return t, calls

    def test_match_routing_hands_over_to_matched_room_battle(self):
        """自动匹配：开加成后整条进房/开战/重配交给匹配骨架，不走建队邀请链；
        每次进房（含重配）都是大厅智能匹配所选御魂层，等进房上限透传组件。"""
        t, calls = self._matched_task()
        rooms = []
        t._matched_room_battle = lambda match: rooms.append(match()) or True
        for step in ('dungeon_page', 'leader_page', 'invitation', 'leader_battle'):
            setattr(t, step, lambda *a, _step=step, **k: (_ for _ in ()).throw(
                AssertionError(f'匹配路不得走建队链 {_step}')))
        self.assertTrue(t._run_dungeon())
        self.assertEqual(calls[0], 'buff')  # 先庭院开加成
        self.assertEqual(rooms, [True])
        am = [c for c in calls if isinstance(c, tuple) and c[0] == 'auto_match'][0]
        self.assertEqual(am[1:], ('御魂', '悲鸣', t.MATCH_WAIT_SECONDS))
        t.config['Soul Zones'] = '虚无'
        self.assertEqual(t._rematch_room(), True)
        self.assertEqual(calls[-1][1:3], ('御魂', '虚无'))

    def test_match_failure_does_not_fall_back_to_scene(self):
        t, calls = self._matched_task()
        t._matched_room_battle = lambda match: False
        self.assertFalse(t._run_dungeon())
        self.assertNotIn('SCENE_SENTINEL', calls)  # 失败即败，不回落场景路

    def test_leader_routing_hub_chain(self):
        """队长：大厅建队链（buff → open_hub → 选御魂+层 → create_team），不碰匹配。"""
        t = _make_task(SoulZonesTask, UserStatus='队长')
        calls = []
        t.open_buff = lambda selected: calls.append('buff') or True
        t.open_hub = lambda: calls.append('open_hub') or True
        t.select_target = lambda item, sub=None: calls.append((item, sub)) or True
        t.create_team = lambda item, sub=None: calls.append('create_team') or True
        t.SoulZones_page = lambda: 'SCENE_SENTINEL'
        self.assertTrue(t.dungeon_page())
        self.assertTrue(t._hub_room_ready)
        self.assertEqual(calls[0], 'buff')
        self.assertIn('open_hub', calls)
        self.assertIn(('御魂', '悲鸣'), calls)  # 左列选御魂+所选层（默认配置悲鸣）
        self.assertIn('create_team', calls)

    def test_single_keeps_scene(self):
        """单人不走大厅（选层页挑战）：保持原御魂选层页导航。"""
        t = _make_task(SoulZonesTask, UserStatus='单人')
        t.SoulZones_page = lambda: 'SCENE_SENTINEL'
        self.assertEqual(t.dungeon_page(), 'SCENE_SENTINEL')

    def test_leader_battle_runs_the_shared_leader_loop_once_friends_are_in(self):
        from unittest.mock import patch

        t = _make_task(SoulZonesTask, UserStatus='队长', AttackNumber=1, **{'Friend 1': '甲'})
        t._read_ready_drum = lambda rect=None, **_: (None, False)
        t.add_text(0.122, 0.057, '协战队伍')
        t.add_text(0.50, 0.18, '甲')                 # 好友已在队友位 1
        t.add_text(0.17, 0.765, '通关时间00:23')  # 66/67 结算常驻文字：桩环境假胜一轮
        t.click_rect_random = lambda *args, **kw: t.remove_text('通关时间00:23')
        starts = []
        t._prepare_and_start_battle = lambda: starts.append(t.count)

        def poll(check, **kw):
            for _ in range(6):
                t.frame = FakeFrame()
                if state := check():
                    return state
            return None

        t.wait_until = poll
        with patch('src.tasks.mixins.battle_settlement.time.monotonic', side_effect=range(100)):
            self.assertTrue(t.leader_battle())
        self.assertEqual(starts, [1])            # 好友到位才点挑战，只点一次
        self.assertEqual(t.back_home_calls, 1)  # SoulZones LEADER_EXIT_HOME_AND_BACK=False → Back_Home

    def test_matched_host_starts_as_soon_as_a_teammate_is_in(self):
        """匹配进房后本方是房主（右下有挑战钮）：有人入队就点挑战开战，不退房重配。"""
        from unittest.mock import Mock

        t = _make_task(SoulZonesTask, UserStatus='自动匹配')
        t.add_text(0.122, 0.057, '协战队伍')
        t.add_text(0.83, 0.18, '路人')                 # 队友位 2 有人
        t.features.append((0.95, 0.89, 'Challenge_Featrue'))
        t.on_click = lambda kind, key: t.features.clear()   # 点完成员进战，房间切走
        t._matched_ready_up = lambda wait: 'battle'
        t.apply_battle_controls = Mock()
        t._wait_battle_result = Mock(return_value=True)
        self.assertTrue(t._matched_round('room'))
        self.assertEqual(t.clicks, [('box', 'Challenge_Featrue')])

    def test_matched_host_in_an_empty_room_never_clicks(self):
        """匹配房原房主退出、本方接任但没人进队：空房的「挑战」是灰键，不点；
        到点仍没开战按「房间仍在」退房重配。"""
        from unittest.mock import Mock

        t = _make_task(SoulZonesTask, UserStatus='自动匹配')
        t.add_text(0.122, 0.057, '协战队伍')
        t.features.append((0.95, 0.89, 'Challenge_Featrue'))
        t._matched_ready_up = lambda wait: False
        t.click_box = Mock()
        self.assertFalse(t._matched_round('room'))
        t.click_box.assert_not_called()

    def test_matched_host_waits_for_the_whole_team_between_rounds(self):
        """匹配接任房主、房里两个队友：续场回到房间先只回来一个时不点「挑战」，
        上一场一起打的队友都回房才开下一场。"""
        from unittest.mock import Mock

        t = _make_task(SoulZonesTask, UserStatus='自动匹配', AttackNumber=2)
        t.add_text(0.122, 0.057, '协战队伍')
        t.add_text(0.50, 0.18, '路人甲')
        t.add_text(0.83, 0.18, '路人乙')
        t.features.append((0.95, 0.89, 'Challenge_Featrue'))
        t.on_click = lambda kind, key: t.features.clear()   # 点完成员进战，房间切走
        t._matched_ready_up = lambda wait: 'battle'
        t.apply_battle_controls = Mock()
        t._wait_battle_result = Mock(return_value=True)
        self.assertTrue(t._matched_round('room'))
        self.assertEqual(t.clicks, [('box', 'Challenge_Featrue')])      # 第一场：两人都在

        t.features.append((0.95, 0.89, 'Challenge_Featrue'))           # 回到房间，仍是房主
        t.remove_text('路人乙')                                         # 乙还在结算页没回房
        t._matched_round('room')
        t._matched_round('room')                                        # 轮询几拍都不点
        self.assertEqual(t.clicks, [('box', 'Challenge_Featrue')])
        t.add_text(0.83, 0.18, '路人乙')
        self.assertTrue(t._matched_round('room'))
        self.assertEqual(t.clicks, [('box', 'Challenge_Featrue')] * 2)   # 到齐才开下一场

    def test_leader_waits_for_both_friends_again_after_every_round(self):
        """队长填了两个好友：每场回到房间都要等两人都回房才点「挑战」，
        先回来的那个不会触发挥下的开战。"""
        from unittest.mock import Mock

        t = _make_task(SoulZonesTask, UserStatus='队长', AttackNumber=2,
                       **{'Friend 1': '甲', 'Friend 2': '乙'})
        t.add_text(0.122, 0.057, '协战队伍')
        t.add_text(0.50, 0.18, '甲')
        t.add_text(0.83, 0.18, '乙')
        starts = []
        polls = []
        t._lock_team = Mock()
        t._prepare_and_start_battle = lambda: starts.append(t.count)
        t._prepare_dungeon_round = Mock(return_value='battle')
        t._wait_battle_result = Mock(return_value=True)
        t._after_settle = Mock(side_effect=lambda: t.remove_text('乙'))   # 打完一场乙还在结算页

        def poll(check, **kw):
            for i in range(6):
                polls.append((len(starts), any(text == '乙' for _, _, text in t.texts)))
                if state := check():
                    return state
                if t.count == 2 and i == 1:
                    t.add_text(0.83, 0.18, '乙')       # 第二场：第三拍乙回到房间
            return None

        t.wait_until = poll
        self.assertTrue(t.leader_battle())
        self.assertEqual(starts, [1, 2])                # 两场都在两人到齐后才点挑战
        missing = [started for started, both in polls if not both]
        self.assertEqual(missing, [1, 1])                # 乙没回房的两拍里都还没开第二场

    def test_each_new_room_in_the_matched_loop_gets_its_own_settle_sweep(self):
        """匹配骨架：每场结算后都走结算收尾。重新匹配进的新房间重新登记（首场弹窗会再问
        一次）；打完回到同一间房不登记，续场不再等。"""
        from unittest.mock import Mock

        def run(room_dissolves):
            t = _make_task(SoulZonesTask, UserStatus='自动匹配', AttackNumber=2)
            t.add_text(0.122, 0.057, '协战队伍')
            seen = []

            def fake_round(page):
                seen.append((page, t._room_fresh))
                if room_dissolves:
                    t.remove_text('协战队伍')       # 打完房间即散
                return True

            def fake_match():
                t.add_text(0.122, 0.057, '协战队伍')   # 重新匹配进房
                return True

            t._room_fresh = True
            t._after_settle = Mock(side_effect=lambda: setattr(t, '_room_fresh', False))
            t._lock_team = Mock()
            t._matched_round = fake_round
            t._wait_matched_landing = lambda: 'room' if t._still_in_room() else 'rejoin'
            t.in_home_and_back = Mock()
            self.assertTrue(t._matched_room_battle(match=fake_match))
            self.assertEqual(t._after_settle.call_count, 2)
            return seen

        self.assertEqual(run(True), [('room', True), ('rejoin', True)])
        self.assertEqual(run(False), [('room', True), ('room', False)])

    def test_treasure_probe_order_and_frequency(self):
        for count, both, order, result in [
                (1, False, ['finish', 'treasure'], None),
                (2, False, ['treasure', 'finish'], None),
                (1, True, ['finish'], 'finish'),
                (2, True, ['treasure'], 'treasure')]:
            with self.subTest(count=count, both=both):
                t = _make_task(SoulZonesTask)
                t.count = count
                calls = []
                t.find_one = lambda *a, **kw: calls.append('finish') or ('finish' if both else None)
                t.ocr = lambda **kw: calls.append('treasure') or both
                t.battle_result_visible = lambda: False
                self.assertEqual(t._solo_result(), result)
                self.assertEqual(calls, order)

    def test_solo_round_rejects_missing_challenge_and_skips_auto_on_finish(self):
        from unittest.mock import Mock

        t = _make_task(SoulZonesTask, UserStatus='单人')
        t._wait_battle_result = Mock(side_effect=AssertionError('无需再等结算'))
        self.assertFalse(t._alone_round())
        t.add_text(0.91, 0.83, '挑战')
        t.features.append((0.3, 0.2, 'Battle_Finish'))
        self.assertTrue(t._alone_round())
        self.assertEqual(t.clicks, [('ocr', '挑战'), ('box', 'Battle_Finish')])
        self.assertEqual(t.change_auto_calls, 0)


@_requires_ok
class AwakeIdentityTest(unittest.TestCase):
    """觉醒：队长恒大厅（属性塔映射、buff 前置、失败即败）、单人保持选层页。"""

    def test_config_ownership(self):
        t = _make_task(AwakeTask)
        self.assertNotIn('Team Entry', t.default_config)
        self.assertNotIn('Team Entry', t.config_type)
        self.assertFalse(t._hub_room_ready)

    def _hub_task(self, awake='火', layer='拾层'):
        t = _make_task(AwakeTask, UserStatus='队长', Awake=awake, **{'Awake Zones': layer})
        calls = []
        t.open_buff = lambda selected: calls.append('buff') or True
        t.open_hub = lambda: calls.append('open_hub') or True
        t.select_target = lambda item, sub=None: calls.append((item, sub)) or True
        t.create_team = lambda item, sub=None: calls.append('create_team') or True
        t.awake_page = lambda: 'SCENE_SENTINEL'
        return t, calls

    def test_hub_routing_with_element_mapping(self):
        t, calls = self._hub_task(awake='火')
        self.assertTrue(t.dungeon_page())
        self.assertTrue(t._hub_room_ready)
        self.assertIn(('觉醒业火轮', '拾层'), calls)  # 实测左列项+层列二级
        self.assertIn('create_team', calls)
        t2, calls2 = self._hub_task(awake='风', layer='壹层')
        self.assertTrue(t2.dungeon_page())
        self.assertIn(('觉醒风转符', '壹层'), calls2)

    def test_hub_fail_does_not_fall_back_to_scene(self):
        t, calls = self._hub_task()
        t.open_hub = lambda: calls.append('open_hub_fail') or False
        self.assertFalse(t.dungeon_page())
        self.assertNotIn('SCENE_SENTINEL', calls)  # 失败即败，不回落场景路

    def test_single_keeps_scene(self):
        """单人不走大厅（选层页挑战）：保持原觉醒选层页导航。"""
        t, calls = self._hub_task()
        t.config['UserStatus'] = '单人'
        self.assertEqual(t.dungeon_page(), 'SCENE_SENTINEL')

    def test_leader_page_consumes_hub_flag(self):
        t, calls = self._hub_task()
        t.dungeon_page()
        t._enter_team_room = lambda: (_ for _ in ()).throw(AssertionError('场景建队链不得执行'))
        self.assertTrue(t.leader_page())  # 大厅路已在房间，跳过场景「组队→创建队伍」
        self.assertFalse(t._hub_room_ready)

    def test_awake_page_buff_moved_to_start(self):
        """buff 前置：awake_page 先庭院开加成再进探索（探索路径不再碰加成）。"""
        t = _make_task(AwakeTask, UserStatus='队长')
        order = []
        t.open_buff = lambda selected: order.append('buff') or False
        t.info_set = lambda *a, **k: None
        t.awake_page()  # 探索入口后无觉醒特征/文案 → 返回 False，但顺序可断言
        self.assertEqual(order, ['buff'])
        self.assertEqual(t.explore_calls, ['explore_entrance'])


@_requires_ok
class YoukaiIdentityTest(unittest.TestCase):
    """经验/金币妖怪身份四分派发：大厅每轮建队（次轮先回主页）、163 两列弹窗、匹配循环。"""

    def _youkai_task(self, cls, **extra):
        cfg = {'AttackNumber': 1, 'UserStatus': '队长'}
        cfg.update(extra)
        return _make_task(cls, **cfg)

    def test_config_ownership_both_tasks(self):
        for cls in (ExperienceYoukaiTask, GoldYoukaiTask):
            t = _make_task(cls)
            self.assertNotIn('Team Entry', t.default_config, cls.__name__)
            self.assertEqual(t.config_type['UserStatus']['options'],
                             ['队长', '自动匹配', '队员', '单人', '公开组队'], cls.__name__)
            self.assertEqual(t.HUB_ITEM, '经验妖怪' if cls is ExperienceYoukaiTask else '金币妖怪')

    def test_youkai_page_scene_nav_for_verify(self):
        """youkai_page 仅供诊断验证项使用：纯场景导航，不再开加成、无任何入口配置。"""
        t = self._youkai_task(ExperienceYoukaiTask)
        buff = []
        t.open_buff = lambda selected: buff.append(1) or True
        t.features.append((0.5, 0.9, 'Exploration_Youkai'))
        self.assertTrue(t.youkai_page())
        self.assertEqual(buff, [])  # buff 已移到 _run_impl 开头，本方法不再开
        self.assertEqual(t.explore_calls, ['into_explore'])
        self.assertIn(('feature', 'Exploration_Youkai'), t.clicks)

    def test_run_impl_dispatch_by_identity(self):
        """_run_impl 按身份派发：先主页开加成，再走各身份循环（队员原地等邀请，不进探索）。
        入场幂等检查另测（test_youkai_attempts），此处打桩隔离保持派发聚焦。"""
        from unittest.mock import Mock

        seq = []
        t = self._youkai_task(ExperienceYoukaiTask, UserStatus='自动匹配',
                              **{'Buff Enable': ['金币增加50']})
        t.in_home_and_back = lambda: seq.append('home') or True
        t._open_buff_logged = lambda: seq.append('buff')
        t._matched_battle_loop = lambda: seq.append('matched') or True
        self.assertTrue(t._run_impl())
        self.assertEqual(seq, ['home', 'buff', 'matched'])

        for status, fill in (('队长', 'friends'), ('公开组队', 'public')):
            with self.subTest(status=status):
                t2 = self._youkai_task(ExperienceYoukaiTask, UserStatus=status)
                t2.in_home_and_back = lambda: True
                t2._open_buff_logged = lambda: None
                t2._host_battle_loop = Mock(return_value=True)
                self.assertTrue(t2._run_impl())
                t2._host_battle_loop.assert_called_once_with(fill)

        t3 = self._youkai_task(ExperienceYoukaiTask, UserStatus='单人')
        t3.in_home_and_back = lambda: True
        t3._open_buff_logged = lambda: None
        t3.Alone_battle = lambda: True
        self.assertTrue(t3._run_impl())

        seq4 = []
        t4 = self._youkai_task(ExperienceYoukaiTask, UserStatus='队员')
        t4.in_home_and_back = lambda: True
        t4._open_buff_logged = lambda: seq4.append('buff4')
        t4.click_explore_entrance = lambda **kw: seq4.append('explore')
        t4.Member_battle = lambda: seq4.append('member') or True
        self.assertTrue(t4._run_impl())
        self.assertEqual(seq4, ['member'])   # 原地等邀请，不进探索
        self.assertEqual(t4.explore_calls, [])

    def test_wait_entry_promoted_host_starts_once(self):
        """匹配房原房主退出接任房主：有队友且挑战可点就替全场开战一次。点击走带消失
        确认与补点的共享链，轮询里只发起一次，不反复点。"""
        t = self._youkai_task(ExperienceYoukaiTask, UserStatus='自动匹配')
        t.features = [(0.95, 0.9, 'Challenge_Featrue')]
        t.texts = [(0.1, 0.05, '协战队伍'), (0.30, 0.20, '路人甲')]   # 房间存活判据 + 队友位 1 有人
        calls = []
        t._click_room_challenge = lambda: calls.append('challenge') or True

        def three_round_wait(condition, **kw):
            for _ in range(3):
                condition()
            return None

        t.wait_until = three_round_wait
        self.assertIsNone(t._wait_youkai_entry(60, matched=True))
        self.assertEqual(calls, ['challenge'])

    def test_wait_entry_promoted_host_in_an_empty_room_waits(self):
        """接任房主但房里还没有队友：不点挑战（妖气空房的键是金的，点了就单人开战），
        继续等匹配进人；到点游戏自己会自动开始。"""
        t = self._youkai_task(ExperienceYoukaiTask, UserStatus='自动匹配')
        t.features = [(0.95, 0.9, 'Challenge_Featrue')]
        t.texts = [(0.1, 0.05, '协战队伍')]
        self.assertIsNone(t._wait_youkai_entry(60, matched=True))
        self.assertEqual(t.clicks, [])

    def test_public_room_loop_dissolve_streak_ends_task(self):
        """公开房连续两轮无人入队（房间被收走）：回主页重建后按收工处理。"""
        t = self._youkai_task(ExperienceYoukaiTask, UserStatus='公开组队')
        seq = []
        t._hub_room = lambda public=False: seq.append(('room', public)) or True
        t.wait_room_start_clickable = lambda wait: seq.append(f'wait{wait}') or 'disbanded'
        self.assertTrue(t._host_battle_loop('public'))
        self.assertEqual(seq, [('room', True), f'wait{t.PUBLIC_JOIN_WAIT}'] * 2)
        self.assertEqual(t.back_home_calls, 3)   # 每轮房间被收走回主页一次，收尾再回一次

    def test_public_room_loop_starts_when_joiner_arrives(self):
        """公开房有人入队：点挑战 → 准备链 → 结算计场；不再盲点固定坐标。"""
        t = self._youkai_task(ExperienceYoukaiTask, UserStatus='公开组队')
        seq = []
        t._hub_room = lambda public=False: seq.append('room') or True
        t.wait_room_start_clickable = lambda wait: 'clickable'
        t._click_room_challenge = lambda: seq.append('challenge') or True
        t._wait_youkai_entry = lambda timeout: seq.append('entry') or 'prep'
        t.wait_battle_start = lambda *a, **k: seq.append('drum') or ('battle', False)
        t.apply_battle_controls = lambda **kw: None
        t._wait_and_click_settle = lambda rect=None: seq.append('settle') or True
        self.assertTrue(t._host_battle_loop('public'))
        self.assertEqual(seq, ['room', 'challenge', 'entry', 'drum', 'settle'])
        self.assertEqual(t.rect_clicks, [])

    def test_public_room_autostart_is_fought_not_abandoned(self):
        """妖气空房到点被游戏自动开战（横幅「自动开始」）：房间没了不等于散房，
        接着打完这一场，不退房重建。"""
        t = self._youkai_task(ExperienceYoukaiTask, UserStatus='公开组队')
        seq = []
        t._hub_room = lambda public=False: True
        t.wait_room_start_clickable = lambda wait: 'battle'   # _room_departed 认出已自动开战
        t._click_room_challenge = lambda: self.fail('已经开战，不再点挑战')
        t.wait_battle_start = lambda *a, **k: self.fail('已经开战，不再等准备鼓')
        t.apply_battle_controls = lambda **kw: seq.append('auto')
        t._wait_and_click_settle = lambda rect=None: seq.append('settle') or True
        self.assertTrue(t._host_battle_loop('public'))
        self.assertEqual(seq, ['auto', 'settle'])
        self.assertEqual(t.back_home_calls, 1)       # 只有收尾那一次

    def test_room_departed_tells_autostart_from_disband(self):
        t = self._youkai_task(ExperienceYoukaiTask)
        t._still_in_room = lambda: False
        t.texts = [(0.06, 0.93, '预设')]
        self.assertEqual(t._room_departed(), 'prep')
        t.texts = []
        t.features = [(0.5, 0.4, 'Home_Town')]
        self.assertEqual(t._room_departed(), 'disbanded')
        t.features = []
        self.assertEqual(t._room_departed(), 'disbanded')   # 认不出落在哪也按散房

    def test_leader_with_friends_refuses_to_start_short_handed(self):
        """队长填了好友：等好友时长内没到齐就不带空位开战，退房结束任务
        （原逻辑逐个等 30 秒后记缺席照常开战，也不重发邀请）。"""
        t = self._youkai_task(ExperienceYoukaiTask, UserStatus='队长', **{'Friend 1': '甲'})
        t.add_text(0.122, 0.057, '协战队伍')
        t._hub_room = lambda public=False: True
        t.invitation = lambda: True
        t._gather_team = lambda **kw: None
        t._click_room_challenge = lambda: self.fail('好友没到齐不得点挑战')
        self.assertFalse(t._host_battle_loop('friends'))
        self.assertEqual(t.back_home_calls, 1)
        self.assertTrue(any('等好友超时' in s for s in t.snapshots))

    def test_leader_without_friends_starts_alone(self):
        """队长没填好友就没有邀请对象：妖气房空着也能开战，按单人口径直接开打。"""
        t = self._youkai_task(ExperienceYoukaiTask, UserStatus='队长')
        t.add_text(0.122, 0.057, '协战队伍')
        seq = []
        t._hub_room = lambda public=False: True
        t._gather_team = lambda **kw: self.fail('没填好友不按名单等人')
        t._click_room_challenge = lambda: seq.append('challenge') or True
        t._wait_youkai_entry = lambda timeout: seq.append('entry') or 'battle'
        t.apply_battle_controls = lambda **kw: None
        t._wait_and_click_settle = lambda rect=None: seq.append('settle') or True
        self.assertTrue(t._host_battle_loop('friends'))
        self.assertEqual(seq, ['challenge', 'entry', 'settle'])

    def test_hub_room_first_round_no_back_home(self):
        t = self._youkai_task(ExperienceYoukaiTask)
        t.count = 1
        seq = []
        t.open_hub = lambda: seq.append('open_hub') or True
        t.select_target = lambda item, sub=None: seq.append(('select', item)) or True
        t._open_create_dialog = lambda: seq.append('create') or True
        t._hub_create_dialog = lambda public=False: seq.append('dialog') or True
        self.assertTrue(t._hub_room())
        self.assertEqual(seq, ['open_hub', ('select', '经验妖怪'), 'create', 'dialog'])
        self.assertEqual(t.back_home_calls, 0)   # 首轮已在主页，不回主页

    def test_hub_room_second_round_backs_home_first(self):
        """第二轮起战斗后落在妖气探索页：先回主页再进大厅重建。"""
        t = self._youkai_task(ExperienceYoukaiTask)
        t.count = 2
        seq = []
        orig_back = t.Back_Home

        def back():
            seq.append('back_home')
            return orig_back()

        t.Back_Home = back
        t.open_hub = lambda: seq.append('open_hub') or True
        t.select_target = lambda item, sub=None: True
        t._open_create_dialog = lambda: True
        t._hub_create_dialog = lambda public=False: seq.append('dialog') or True
        self.assertTrue(t._hub_room())
        self.assertEqual(seq[0], 'back_home')    # 回主页在建队之前
        self.assertEqual(t.back_home_calls, 1)

    def test_hub_create_dialog_happy_path_163(self):
        """163 两列弹窗实测态：标题 (0.499,0.254)、不公开行 (0.424,0.593)（勾图标本体
        OCR 读不出 ✅ → 蓝勾像素判定）、创建 (0.533,0.714)、创建后房间标题落位。"""
        t = self._youkai_task(ExperienceYoukaiTask)
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        x1, y1, x2, y2 = t.HUB_PRIVATE_CHECK_PATCH
        frame[int(y1 * 1080):int(y2 * 1080), int(x1 * 1920):int(x2 * 1920)] = (255, 40, 20)  # BGR 蓝勾
        t.frame = frame
        t.add_text(0.499, 0.254, '创建队伍')
        t.add_text(0.424, 0.593, '不公开（仅邀请）')  # 无 ✅ 前缀（实测）
        t.add_text(0.533, 0.714, '创建')

        def on_click(kind, key):
            if kind == 'ocr' and key == '创建':
                t.add_text(0.122, 0.057, '协战队伍')  # 191 房间标题

        t.on_click = on_click
        self.assertTrue(t._hub_create_dialog())
        self.assertIn(('ocr', '创建'), t.clicks)

    def test_hub_create_dialog_unchecked_private_fails_without_frame(self):
        """无 ✅ 前缀 + 无帧像素可判 → 补点后仍不通过 → 失败留证（未勾态未实测）。"""
        t = self._youkai_task(ExperienceYoukaiTask)
        t.frame = None
        t.add_text(0.499, 0.254, '创建队伍')
        t.add_text(0.424, 0.593, '不公开（仅邀请）')
        self.assertFalse(t._hub_create_dialog())
        self.assertTrue(any('权限设不上不公开' in s for s in t.snapshots))

    def test_hub_create_dialog_missing_fails(self):
        t = self._youkai_task(ExperienceYoukaiTask)
        self.assertFalse(t._hub_create_dialog())
        self.assertTrue(any('弹窗未打开' in s for s in t.snapshots))

    def test_hub_match_room_consumes_auto_match(self):
        t = self._youkai_task(GoldYoukaiTask, UserStatus='自动匹配')
        seq = []

        def auto_match(item, sub_item=None, wait=0, on_selected=None):
            seq.append(('auto_match', item, sub_item, wait))
            seq.append(('hook', on_selected))
            return True

        t.open_hub = lambda: seq.append('open_hub') or True
        t.select_target = lambda item, sub=None: seq.append(('select', item)) or True
        t.auto_match = auto_match
        self.assertTrue(t._hub_match_room())
        # 匹配链由组件全程完成（内部自做 open_hub/select_target）：任务侧一次导航都不做
        self.assertEqual(seq[0], ('auto_match', '金币妖怪', None, 120))
        # on_selected 挂大厅角标否决钩子（幂等定版，选中后点匹配前复核）
        self.assertIsNotNone(seq[1][1])

    def test_matched_battle_loop_member_semantics(self):
        """匹配身份战斗循环：首轮匹配进房后等房主开打（等「预设|加成」），点准备、
        切自动、等结算；循环结束 Back_Home 退出别人的房间。全程无邀请/等好友。"""
        t = self._youkai_task(ExperienceYoukaiTask, UserStatus='自动匹配')
        t.add_text(0.06, 0.93, '预设')  # 准备页竖签（开打信号）
        seq = []
        t._hub_match_room = lambda: seq.append('room') or True
        t.wait_battle_start = lambda observe, **kw: seq.append('ready') or ('battle', True)
        t._wait_and_click_settle = lambda rect=None: seq.append('settle') or True
        self.assertTrue(t._matched_battle_loop())
        self.assertEqual(seq, ['room', 'ready', 'settle'])
        self.assertGreaterEqual(t.change_auto_calls, 1)
        self.assertEqual(t.rect_clicks, [])
        self.assertEqual(t.back_home_calls, 1)

    def test_matched_battle_loop_fail_paths(self):
        t = self._youkai_task(ExperienceYoukaiTask, UserStatus='自动匹配')
        t._hub_match_room = lambda: False
        self.assertFalse(t._matched_battle_loop())  # 匹配进房失败 → False
        t2 = self._youkai_task(GoldYoukaiTask, UserStatus='自动匹配')
        rooms = []

        def fake_room():
            rooms.append(1)
            return len(rooms) < 2   # 第二次重配开始失败收场

        t2._hub_match_room = fake_room  # 房主迟迟不开打（无「预设|加成」信号）→ 退房重配
        self.assertFalse(t2._matched_battle_loop())
        self.assertTrue(any('匹配房间未开打' in s for s in t2.snapshots))
        self.assertEqual(len(rooms), 2)   # 房主不开打触发一次重配（不再直接失败）

    def test_matched_battle_loop_rematches_after_room_dissolved(self):
        """打完一场房间即散：回主页重新匹配继续下一场（散房不再收工）。"""
        t = self._youkai_task(ExperienceYoukaiTask, UserStatus='自动匹配', **{'AttackNumber': 0})
        t.add_text(0.122, 0.057, '协战队伍')   # 初始在房
        def wait_turn(check, **kw):
            if kw['time_out'] == t.MATCH_ROOM_AUTO_START_TIMEOUT and t._still_in_room():
                t.remove_text('协战队伍')
                t.add_text(0.06, 0.93, '预设')
            return check()

        t.wait_until = wait_turn
        rooms = []
        settles = []

        def fake_room():
            rooms.append(1)
            t.features.clear()
            t.add_text(0.06, 0.93, '预设')
            return len(rooms) < 3

        def fake_settle(rect=None):
            settles.append(t.count)
            t.remove_text('协战队伍')
            t.remove_text('预设')
            t.features.append((0.5, 0.4, 'Home_Town'))
            return True

        t._hub_match_room = fake_room
        t._wait_and_click_settle = fake_settle
        t.ready_drum_button = lambda: None
        t.wait_battle_start = lambda observe, **kw: ('battle', False)
        self.assertFalse(t._matched_battle_loop())   # 第三次重配失败才收场
        self.assertEqual(settles, [1, 2, 3])         # 每次重配进房都打了一场
        self.assertEqual(len(rooms), 3)              # 三次重配（第三次失败收场）
        self.assertEqual(t.back_home_calls, 3)       # 三次散房回主页

    def test_leader_loop_uses_hub_room(self):
        """队长循环建队走 _hub_room（大厅）；建队失败即 False，不回落。"""
        t = self._youkai_task(ExperienceYoukaiTask)
        t._hub_room = lambda public=False: False
        self.assertFalse(t._host_battle_loop('friends'))
        self.assertEqual(t.back_home_calls, 0)


if __name__ == '__main__':
    unittest.main()
