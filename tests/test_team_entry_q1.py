"""组队身份分流与匹配消费桩单测（组队入口配置删除，匹配并入身份）。

不启动窗口、不截图、不连接游戏：用可编程 Fake 桩复现素材实测状态
（155/163/165/166/188/189/190/191/114 的 OCR 中心与文案），断言：
- 组队入口/组队方式配置已全部删除（觉醒/御魂/石距/妖气金币/经验），能走大厅的一律大厅；
- 御魂身份分流：队长=大厅建队链、自动匹配=auto_match 消费（wait 上限）失败即败、
  匹配后队员语义（leader_page/invitation 跳过、leader_battle 等房主开打后交队员骨架）；
- 觉醒：队长恒大厅（属性塔项映射、buff 前置庭院开、失败即败）、单人保持选层页；
- 经验/金币妖怪：身份四分派发、大厅每轮建队（次轮先回主页）、163 两列弹窗自实现
  （权限蓝勾像素复核）、匹配路队员战斗循环。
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
    """御魂身份分流：队长=大厅建队链、自动匹配=auto_match 消费、队员语义三步消费。"""

    def _matched_task(self):
        t = _make_task(SoulZonesTask, UserStatus='自动匹配')
        calls = []
        t.open_buff = lambda selected: calls.append('buff') or True
        t.open_hub = lambda: calls.append('open_hub') or True
        t.select_target = lambda item, sub=None: calls.append((item, sub)) or True

        def auto_match(item, sub_item=None, wait=0, on_selected=None):
            calls.append(('auto_match', item, sub_item, wait))
            return True

        t.auto_match = auto_match
        t.SoulZones_page = lambda: 'SCENE_SENTINEL'
        return t, calls

    def test_match_routing_consumes_auto_match_with_wait(self):
        t, calls = self._matched_task()
        self.assertTrue(t.dungeon_page())
        self.assertTrue(t._hub_matched)
        self.assertEqual(calls[0], 'buff')  # 先庭院开加成
        # 匹配链（进大厅/选目标/点匹配/等进房）由 auto_match 组件全程完成，
        # 任务侧不得重复导航（auto_match 内部自做 open_hub/select_target）
        self.assertNotIn('open_hub', calls)
        self.assertNotIn(('御魂', '悲鸣'), calls)
        am = [c for c in calls if isinstance(c, tuple) and c[0] == 'auto_match'][0]
        self.assertEqual(am[1], '御魂')
        self.assertEqual(am[2], '悲鸣')
        self.assertEqual(am[3], t.MATCH_WAIT_SECONDS)  # 等匹配进房上限透传组件

    def test_match_failure_does_not_fall_back_to_scene(self):
        t, calls = self._matched_task()
        t.auto_match = lambda *a, **k: False
        self.assertFalse(t.dungeon_page())
        self.assertFalse(t._hub_matched)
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

    def test_member_semantics_through_leader_chain(self):
        t, calls = self._matched_task()
        t.dungeon_page()
        # leader_page：跳过场景建队链且不清标志（invitation/leader_battle 还要分路）
        t._enter_team_room = lambda: (_ for _ in ()).throw(AssertionError('场景建队链不得执行'))
        self.assertTrue(t.leader_page())
        self.assertTrue(t._hub_matched)
        # invitation：匹配路绝不邀请（配置了好友也不得触碰邀请原语）
        t.config['Friend 1'] = '好友甲'
        t._invite_one = lambda *a, **k: (_ for _ in ()).throw(AssertionError('匹配路不得邀请'))
        self.assertTrue(t.invitation())
        # leader_battle：消费标志 → 专属匹配连战循环（成员语义：无邀请、无好友等待）
        t.add_text(0.122, 0.057, '协战队伍')   # 房间标题=在房
        t._wait_matched_room_start = lambda: calls.append('wait_start') or 'battle'
        t._wait_battle_result = lambda: calls.append('battle') or True
        self.assertTrue(t.leader_battle())
        self.assertNotIn('SCENE_SENTINEL', calls)
        self.assertIn('wait_start', calls)
        self.assertIn('battle', calls)
        self.assertNotIn('member_battle', calls)   # 不再复用队员骨架（连战循环定版）
        self.assertFalse(t._hub_matched)  # 标志在 leader_battle 消费复位

    def test_leader_battle_scene_path_untouched(self):
        from unittest.mock import patch

        t = _make_task(SoulZonesTask, UserStatus='队长', AttackNumber=1)
        t._read_ready_drum = lambda rect=None, **_: (None, False)
        self.assertFalse(t._hub_matched)
        t.add_text(0.17, 0.765, '通关时间00:23')  # 66/67 结算常驻文字：桩环境假胜一轮
        t.click_rect_random = lambda *args, **kw: t.remove_text('通关时间00:23')

        def poll(check, **kw):
            for _ in range(6):
                t.frame = FakeFrame()
                if state := check():
                    return state
            return None

        t.wait_until = poll
        # 队长走基类队长循环（大厅标志未置位时不误入匹配路分支）
        with patch('src.tasks.mixins.battle_settlement.time.monotonic', side_effect=range(100)):
            self.assertTrue(t.leader_battle())
        self.assertEqual(t.back_home_calls, 1)  # SoulZones LEADER_EXIT_HOME_AND_BACK=False → Back_Home

    def _room_task(self, texts_with_room=True, remove_on_second_wait=False):
        t = _make_task(SoulZonesTask, UserStatus='自动匹配')
        t._read_ready_drum = lambda rect=None, **_: (None, False)
        if texts_with_room:
            t.add_text(0.122, 0.057, '协战队伍')  # 114/161/162/191 房间标题实测同位
        calls = []

        def on_wait():
            calls.append(1)
            if remove_on_second_wait and len(calls) >= 2:
                t.remove_text('协战队伍')
                t.add_text(0.05, 0.92, '手动')

        def wait_until(condition, time_out=0, settle_time=-1, raise_if_not_found=False,
                       post_action=None, pre_action=None):
            on_wait()
            return condition()

        t.wait_until = wait_until
        return t, calls

    def test_wait_matched_room_start_two_phases(self):
        t, calls = self._room_task(remove_on_second_wait=True)
        self.assertEqual(t._wait_matched_room_start(), 'battle')
        self.assertEqual(len(calls), 3)  # 进房、离房、确认战斗

    def test_task_limit_while_waiting_for_host_ends_without_matching_again(self):
        from unittest.mock import Mock

        t, _ = self._room_task()
        t._time_up = Mock(side_effect=(False, True))
        t.auto_match = Mock()
        self.assertTrue(t._matched_member_loop())
        self.assertEqual(t.count - 1, 0)
        t.auto_match.assert_not_called()
        self.assertEqual(t.back_home_calls, 1)

    def test_wait_matched_room_never_enters_fails(self):
        for count in (1, 2):
            with self.subTest(count=count):
                t, _ = self._room_task(texts_with_room=False)
                t.count = count
                self.assertFalse(t._wait_matched_room_start())
                self.assertTrue(any('未进入房间' in s for s in t.snapshots))

    def test_host_already_finished_skips_rejoin_and_auto(self):
        from unittest.mock import Mock

        t = _make_task(SoulZonesTask, UserStatus='自动匹配', AttackNumber=1)
        t.features.append((0.3, 0.2, 'Battle_Success'))
        t._rejoin_matched_room = Mock(side_effect=AssertionError('不可在结算时重新匹配'))
        t._wait_battle_result = Mock(return_value=True)
        self.assertEqual(t._wait_matched_room_start(), 'settled')
        self.assertTrue(t._matched_member_loop())
        t._wait_battle_result.assert_called_once_with()
        self.assertEqual(t.change_auto_calls, 0)
        self.assertEqual(t.count, 2)

    def test_wait_matched_room_host_never_starts_fails(self):
        t, calls = self._room_task()  # 房间标题一直在：房主不开打 → 超时失败
        self.assertFalse(t._wait_matched_room_start())
        self.assertTrue(any('等房主开打超时' in s for s in t.snapshots))

    def test_disbanded_room_rematches_without_counting_a_battle(self):
        for landing in ('庭院', '组队'):
            with self.subTest(landing=landing):
                t = _make_task(SoulZonesTask, UserStatus='自动匹配', AttackNumber=1)
                t.add_text(0.12, 0.057, '协战队伍')
                t._read_ready_drum = lambda rect=None, **_: (None, False)

                def transition(condition, **kw):
                    if kw['time_out'] == t.MATCH_ROOM_AUTO_START_TIMEOUT:
                        t.remove_text('协战队伍')
                        if landing == '庭院':
                            t.features.append((0.5, 0.4, 'Home_Town'))
                        else:
                            t.add_text(0.12, 0.057, '组队')
                            t.add_text(0.84, 0.87, '创建队伍')
                    return condition()

                from unittest.mock import Mock
                t.wait_until = transition
                t._wait_battle_result = Mock()
                t.auto_match = Mock(return_value=False)
                self.assertFalse(t._matched_member_loop())
                t.auto_match.assert_called_once()
                t._wait_battle_result.assert_not_called()
                self.assertEqual(t.change_auto_calls, 0)
                self.assertEqual(t.count, 1)
                self.assertEqual(t.back_home_calls, int(landing == '组队'))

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
        """_run_impl 按身份派发：先主页开加成，再走各身份循环（队员保留探索等邀请）。
        入场幂等检查另测（test_youkai_attempts），此处打桩隔离保持派发聚焦。"""
        seq = []
        t = self._youkai_task(ExperienceYoukaiTask, UserStatus='自动匹配',
                              **{'Buff Enable': ['金币增加50']})
        t.in_home_and_back = lambda: seq.append('home') or True
        t._open_buff_logged = lambda: seq.append('buff')
        t._matched_battle_loop = lambda: seq.append('matched') or True
        self.assertTrue(t._run_impl())
        self.assertEqual(seq, ['home', 'buff', 'matched'])

        t2 = self._youkai_task(ExperienceYoukaiTask, UserStatus='队长')
        t2.in_home_and_back = lambda: True
        t2._open_buff_logged = lambda: None
        t2._leader_battle_invite_loop = lambda: True
        self.assertTrue(t2._run_impl())

        t3 = self._youkai_task(ExperienceYoukaiTask, UserStatus='单人')
        t3.in_home_and_back = lambda: True
        t3._open_buff_logged = lambda: None
        t3.Alone_battle = lambda: True
        self.assertTrue(t3._run_impl())

        seq4 = []
        t4 = self._youkai_task(ExperienceYoukaiTask, UserStatus='队员')
        t4.in_home_and_back = lambda: True
        t4._open_buff_logged = lambda: seq4.append('buff4')
        t4.Member_battle = lambda: seq4.append('member') or True
        self.assertTrue(t4._run_impl())
        self.assertIn('member', seq4)

        seq5 = []
        t5 = self._youkai_task(ExperienceYoukaiTask, UserStatus='公开组队')
        t5.in_home_and_back = lambda: True
        t5._open_buff_logged = lambda: None
        t5._public_room_battle_loop = lambda: seq5.append('public') or True
        self.assertTrue(t5._run_impl())
        self.assertEqual(seq5, ['public'])

    def test_wait_entry_promoted_host_starts_once(self):
        """匹配房原房主退出接任房主：挑战可点即代点一次开战（点击只发一次）。"""
        t = self._youkai_task(ExperienceYoukaiTask, UserStatus='自动匹配')
        t.features = [(0.95, 0.9, 'Challenge_Featrue')]
        t.texts = [(0.1, 0.05, '协战队伍')]   # 房间存活判据

        def on_click(kind, key):
            if key == 'Challenge_Featrue':
                # 开战：房间标题消失，落到准备页（左下「预设」）
                t.features = []
                t.texts = [(0.05, 0.93, '预设')]

        t.on_click = on_click
        t.battle_controls_visible = lambda: False

        def two_round_wait(condition, **kw):
            first = condition()
            return condition() or first

        t.wait_until = two_round_wait
        self.assertEqual(t._wait_youkai_entry(60, matched=True), 'prep')
        self.assertEqual([k for k, _ in t.clicks], ['box'])   # 挑战只点一次

    def test_wait_entry_promoted_host_grey_waits(self):
        """接任房主但房里还没有队友（灰键提示）：不点挑战，继续等人。"""
        t = self._youkai_task(ExperienceYoukaiTask, UserStatus='自动匹配')
        t.features = [(0.95, 0.9, 'Challenge_Featrue')]
        t.texts = [(0.5, 0.33, '需要有队友才能开始战斗'), (0.1, 0.05, '协战队伍')]
        self.assertIsNone(t._wait_youkai_entry(60, matched=True))
        self.assertEqual(t.clicks, [])

    def test_public_room_loop_dissolve_streak_ends_task(self):
        """公开房连续两轮无人入队（房间自动解散）：回主页重建后按收工处理。"""
        t = self._youkai_task(ExperienceYoukaiTask, UserStatus='公开组队')
        seq = []
        t._hub_room = lambda public=False: seq.append('room') or True
        t.wait_room_start_clickable = lambda wait: seq.append(f'wait{wait}') or 'dissolved'
        self.assertTrue(t._public_room_battle_loop())
        self.assertEqual(seq, ['room', f'wait{t.PUBLIC_JOIN_WAIT}',
                               'room', f'wait{t.PUBLIC_JOIN_WAIT}'])
        self.assertEqual(t.back_home_calls, 2)   # 每轮解散后回主页再重建

    def test_public_room_loop_starts_when_joiner_arrives(self):
        """公开房有人入队（挑战可点）：点挑战 → 准备链 → 结算计场。"""
        t = self._youkai_task(ExperienceYoukaiTask, UserStatus='公开组队')
        seq = []
        t._hub_room = lambda public=False: seq.append('room') or True
        t.wait_room_start_clickable = lambda wait: 'clickable'
        t._wait_youkai_entry = lambda timeout: seq.append('entry') or 'prep'
        t.wait_battle_start = lambda *a, **k: seq.append('drum') or ('battle', False)
        t.apply_battle_controls = lambda **kw: None
        t._wait_and_click_settle = lambda rect=None: seq.append('settle') or True
        self.assertTrue(t._public_room_battle_loop())
        self.assertEqual(seq, ['room', 'entry', 'drum', 'settle'])
        self.assertIn((0.93, 0.85, 0.98, 0.94), t.rect_clicks)   # 房主开战位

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

    def test_leader_invite_loop_uses_hub_room(self):
        """队长循环建队走 _hub_room（大厅）；建队失败即 False，不回落。"""
        t = self._youkai_task(ExperienceYoukaiTask)
        t._hub_room = lambda: False
        self.assertFalse(t._leader_battle_invite_loop())
        self.assertEqual(t.back_home_calls, 0)


if __name__ == '__main__':
    unittest.main()
