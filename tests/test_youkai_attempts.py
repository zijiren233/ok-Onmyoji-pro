"""入场幂等检查（遭遇卡「剩余挑战次数」）单测。

不启动窗口、不截图、不连接游戏：用可编程 Fake 桩复现素材实测状态
（222/223 遭遇卡「剩余挑战次数」行中心与文案），断言：
- 读数正则：锚「挑战次数」容「剩→刺」误读/全半角冒号/分隔摆动，读不出 None；
- 入场检查：0 次 → True（收工）、有剩余 → False、页面没进去 → None（fail-open）、
  卡行读不出跳过；完成后回主页；
- 身份口径：队长/自动匹配/单人开局检查（检查先于预设御魂/加成），队员跟随
  邀请不做检查；
- 石距：仅周末（愤怒的石距窗口，_is_weekend 单源）读愤怒的石距卡，平日不检查。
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
    from src.tasks.ExperienceYoukaiTask import ExperienceYoukaiTask
    from src.tasks.GoldYoukaiTask import GoldYoukaiTask
    from src.tasks.NianBeastTask import NianBeastTask
    from src.tasks.SekijiTask import SekijiTask

    from tests.test_team_entry_q1 import _make_task
    from tests.test_team_hub import FakePrimitives


@_requires_ok
class HubCooldownBadgeTest(unittest.TestCase):
    """大厅左列倒计时角标检测（零态实测：'10时2分' @ 名上方 delta 0.034）。"""

    def _task(self, texts, frame=True):
        t = _make_task(GoldYoukaiTask)
        t.texts = list(texts)
        if not frame:
            t.frame = None
        return t

    def test_badge_detected_zero_state(self):
        """零态实测几何：角标 (0.147,0.436) +「经验妖怪」名 (0.199,0.470)。"""
        t = self._task([(0.147, 0.436, '10时2分'), (0.199, 0.470, '经验妖怪')])
        self.assertTrue(t._hub_item_in_cooldown('经验妖怪'))

    def test_no_badge_available_state(self):
        """可用态（实测）：列内只有项名 → False。"""
        t = self._task([(0.199, 0.470, '经验妖怪'), (0.199, 0.572, '金币妖怪')])
        self.assertFalse(t._hub_item_in_cooldown('经验妖怪'))

    def test_neighbor_badge_not_matched(self):
        """邻项角标（名上方 -0.136）不入本项角标带：金币的角标不算经验的。"""
        t = self._task([(0.199, 0.470, '经验妖怪'),
                        (0.147, 0.538, '8时5分'),
                        (0.199, 0.572, '金币妖怪')])
        self.assertFalse(t._hub_item_in_cooldown('经验妖怪'))
        self.assertTrue(t._hub_item_in_cooldown('金币妖怪'))

    def test_no_frame_fail_open(self):
        """无帧像素坐标可用 → False（fail-open 放行）。"""
        t = self._task([(0.147, 0.436, '10时2分'), (0.199, 0.470, '经验妖怪')], frame=False)
        self.assertFalse(t._hub_item_in_cooldown('经验妖怪'))


@_requires_ok
class HubRoomExhaustedTest(unittest.TestCase):
    """_hub_room 角标分支：置位收工标记；队长/单人循环消费后按完成收场。"""

    def test_hub_room_sets_exhausted_flag(self):
        """选中后角标可见 → 置位标记 + False，不进创建弹窗。"""
        t = _make_task(GoldYoukaiTask)
        seq = []
        t.open_hub = lambda: seq.append('hub') or True
        t.select_target = lambda item, sub=None: seq.append(('sel', item)) or True
        t._hub_item_in_cooldown = lambda item: seq.append('badge') or True
        t._hub_create_dialog = lambda: seq.append('dialog') or True
        self.assertFalse(t._hub_room())
        self.assertTrue(t._attempts_exhausted)
        self.assertEqual(seq, ['hub', ('sel', '金币妖怪'), 'badge'])

    def test_leader_loop_consumes_flag_as_pass(self):
        """队长循环：角标失败轮消费标记 → True（收工不算失败），标记复位。"""
        t = _make_task(GoldYoukaiTask, AttackNumber=1)
        rooms = []

        def fake_room(public=False):
            rooms.append(1)
            t._attempts_exhausted = True
            return False

        t._hub_room = fake_room
        t._stamina_recent = lambda: False
        self.assertTrue(t._host_battle_loop('friends'))
        self.assertEqual(rooms, [1])
        self.assertFalse(t._attempts_exhausted)

    def test_leader_loop_plain_failure_still_false(self):
        """无标记的建队失败照旧 False（收工语义只给角标分支）。"""
        t = _make_task(GoldYoukaiTask, AttackNumber=1)
        t._hub_room = lambda public=False: False
        t._stamina_recent = lambda: False
        self.assertFalse(t._host_battle_loop('friends'))

    def test_alone_loop_consumes_flag_as_pass(self):
        t = _make_task(ExperienceYoukaiTask, AttackNumber=1)
        t._hub_room = lambda public=False: setattr(t, '_attempts_exhausted', True) or False
        t._stamina_recent = lambda: False
        self.assertTrue(t.Alone_battle())
        self.assertFalse(t._attempts_exhausted)


@_requires_ok
class RunImplNoDetourTest(unittest.TestCase):
    """_run_impl 身份派发（开局不绕探索页，卡检撤出主流程）——
    「已打完/冷却」由建队/匹配链内的大厅角标复核兜住
    （HubCooldownBadgeTest/HubRoomExhaustedTest/MatchedBadgeVetoTest）。"""

    def _youkai(self, cls, status, **cfg):
        t = _make_task(cls, UserStatus=status, AttackNumber=1, **cfg)
        t.calls = []
        t.in_home_and_back = lambda: t.calls.append('home') or True
        return t

    def test_leader_direct_to_hub_chain(self):
        """队长开局直达大厅链（预设→加成→循环），全程不进探索页。"""
        t = self._youkai(GoldYoukaiTask, '队长', **{'Buff Enable': ['金币增加50']})
        t._open_buff_logged = lambda: t.calls.append('buff')
        t._host_battle_loop = lambda fill: t.calls.append('leader') or True
        self.assertTrue(t._run_impl())
        self.assertEqual(t.calls, ['home', 'buff', 'leader'])
        self.assertEqual(t.explore_calls, [])   # 全程未碰探索（撤卡检绕路）

    def test_match_direct_to_hub_chain(self):
        """自动匹配开局直达匹配循环，不进探索页。"""
        t = self._youkai(GoldYoukaiTask, '自动匹配', **{'Buff Enable': ['金币增加50']})
        t._open_buff_logged = lambda: t.calls.append('buff')
        t._matched_battle_loop = lambda: t.calls.append('matched') or True
        self.assertTrue(t._run_impl())
        self.assertEqual(t.calls, ['home', 'buff', 'matched'])
        self.assertEqual(t.explore_calls, [])

    def test_alone_direct_dispatch(self):
        t = self._youkai(ExperienceYoukaiTask, '单人')
        t.Alone_battle = lambda: t.calls.append('alone') or True
        self.assertTrue(t._run_impl())
        self.assertEqual(t.calls, ['home', 'alone'])

    def test_member_waits_in_place_with_or_without_buffs(self):
        """队员原地等邀请：开完加成直接进队员循环，不进探索（邀请条在庭院同样弹出）。"""
        for buffs in ([], ['金币增加50']):
            with self.subTest(buffs=buffs):
                t = self._youkai(ExperienceYoukaiTask, '队员', **{'Buff Enable': buffs})
                t._open_buff_logged = lambda: t.calls.append('buff')
                t.click_explore_entrance = lambda **kw: t.calls.append('explore') or True
                t.Member_battle = lambda: t.calls.append('member') or True
                self.assertTrue(t._run_impl())
                self.assertEqual(t.calls, ['home', *(['buff'] if buffs else []), 'member'])
                self.assertEqual(t.explore_calls, [])


@_requires_ok
class SekijiWeekendEntryTest(unittest.TestCase):
    """石距入场幂等：建队/匹配链内大厅角标复核（单源 _is_weekend 只管默认次数）。"""

    def _task(self, weekend):
        stub = type('StubExecutor', (), {'scene': None})()
        t = SekijiTask(stub, None)
        t.config = dict(t.default_config)
        t.config['UserStatus'] = '自动匹配'   # 默认「队长」会走真 dungeon_page，本组聚焦入口检查
        t.calls = []
        t._is_weekend = lambda: weekend   # 实例属性遮蔽 staticmethod（测试缝）
        t.in_home_and_back = lambda: t.calls.append('home') or True
        t.Back_Home = lambda: t.calls.append('back') or True   # 建队路否决收工落点
        t.open_buff = lambda selected: t.calls.append('buff') or False
        return t

    def test_run_impl_no_explore_detour(self):
        """开局不绕探索页：直接 加成→匹配循环。"""
        t = self._task(weekend=True)
        t._matched_room_battle = lambda match=None: t.calls.append('matched') or True

        def _no_detour(*a, **k):
            raise AssertionError('开局不得绕探索页读卡')

        t._daily_attempts_exhausted = _no_detour   # 属性已删，防误接回归
        self.assertTrue(t._run_impl())
        self.assertEqual(t.calls, ['home', 'buff', 'matched'])

    def test_is_weekend_matches_cap_semantics(self):
        """默认次数与周末窗口共用 _is_weekend 单源（口径不裂开）。"""
        import datetime
        t = self._task(weekend=datetime.datetime.now().weekday() >= 5)
        cap = 1 if t._is_weekend() else 2
        self.assertEqual(t.default_config['AttackNumber'], cap)

    def test_dungeon_page_badge_sets_flag(self):
        """队长建队路：选中石距后角标可见 → 置位标记 False（不轮换不建队）。"""
        t = self._task(weekend=False)
        t.config['UserStatus'] = '队长'
        t.calls = []
        t.open_buff = lambda selected: True
        t.open_hub = lambda: t.calls.append('hub') or True
        t.select_target = lambda item, sub=None: t.calls.append(('sel', item)) or True
        t._hub_item_in_cooldown = lambda item: t.calls.append('badge') or True
        t._toggle_hub_rotation = lambda: t.calls.append('rotation')
        t.create_team = lambda item, sub=None: t.calls.append('create') or True
        self.assertFalse(t.dungeon_page())
        self.assertTrue(t._attempts_exhausted)
        self.assertEqual(t.calls, ['hub', ('sel', '石距'), 'badge'])

    def test_created_run_impl_consumes_flag_as_pass(self):
        """队长路：dungeon_page 角标失败被 _run_impl 消费 → True 收工、标记复位、回主页。"""
        t = self._task(weekend=False)
        t.config['UserStatus'] = '队长'

        def fake_dungeon():
            t._attempts_exhausted = True
            return False

        t.dungeon_page = fake_dungeon
        self.assertTrue(t._run_impl())
        self.assertFalse(t._attempts_exhausted)
        self.assertIn('back', t.calls)   # 统一落点回主页

    def test_matched_hook_rotation_and_veto(self):
        """匹配路合并钩子：轮换开启→先轮换再角标；轮换关闭→只角标复核。"""
        t = self._task(weekend=False)
        t.config['Auto Rotation'] = True
        seq = []
        t._toggle_hub_rotation = lambda: seq.append('rotation')
        t._hub_badge_veto = lambda item: seq.append(('veto', item)) or False
        t._matched_selected_hook()
        self.assertEqual(seq, ['rotation', ('veto', '石距')])

        t2 = self._task(weekend=False)
        t2.config['Auto Rotation'] = False
        seq2 = []
        t2._toggle_hub_rotation = lambda: seq2.append('rotation')
        t2._hub_badge_veto = lambda item: seq2.append(('veto', item)) or False
        t2._matched_selected_hook()
        self.assertEqual(seq2, [('veto', '石距')])


@_requires_ok
class StaminaQuitBranchTest(unittest.TestCase):
    """三循环体力收工分支（定版口径此前无测试锚点）。"""

    def test_matched_room_stamina_quit(self):
        """石距/年兽共享匹配循环：体力窗内收工，不再匹配进房。"""
        t = _make_task(NianBeastTask, AttackNumber=0)
        t.trigger_count = 0
        t._lock_team = lambda: None
        t._stamina_recent = lambda: True
        t._still_in_room = lambda: False
        t.in_home_and_back = lambda: True

        def _no_match(*a, **k):
            raise AssertionError('体力收工不得再匹配')

        self.assertTrue(t._matched_room_battle(match=_no_match))

    def test_youkai_matched_loop_stamina_quit(self):
        t = _make_task(GoldYoukaiTask, UserStatus='自动匹配')
        t._stamina_recent = lambda: True

        def _no_room():
            raise AssertionError('体力收工不得再匹配')

        t._hub_match_room = _no_room
        self.assertTrue(t._matched_battle_loop())
        self.assertEqual(t.back_home_calls, 1)   # 退出可能仍在的陌生人房间

    def test_stamina_popup_after_entering_matched_room_ends_without_rematching(self):
        t = _make_task(GoldYoukaiTask, UserStatus='自动匹配')
        t._still_in_room = lambda: True
        checks = iter((False, True))
        t._stamina_recent = lambda: next(checks)
        t._hub_match_room = lambda: self.fail('体力不足时不应重新匹配')
        self.assertTrue(t._matched_battle_loop())
        self.assertEqual(t.count - 1, 0)
        self.assertEqual(t.back_home_calls, 1)

    def test_sekiji_stamina_popup_during_matched_round_keeps_completed_count(self):
        t = _make_task(SekijiTask, AttackNumber=2)
        t.trigger_count = 1
        t._lock_team = lambda: None
        t._still_in_room = lambda: True
        t._stamina_recent = lambda: t._round_entered
        t._exit_matched_room = lambda: True

        def blocked(page):
            t._round_entered = True
            return False

        t._matched_round = blocked
        self.assertTrue(t._matched_room_battle(match=lambda: False))
        self.assertEqual(t.count, 1)
        self.assertEqual(t.trigger_count, 1)

    def test_leader_loop_stamina_quit(self):
        t = _make_task(GoldYoukaiTask, AttackNumber=1)
        t._stamina_recent = lambda: True

        def _no_room():
            raise AssertionError('体力收工不得再建队')

        t._hub_room = _no_room
        self.assertTrue(t._host_battle_loop('friends'))

    def test_alone_loop_stamina_quit(self):
        t = _make_task(ExperienceYoukaiTask, AttackNumber=1)
        t._stamina_recent = lambda: True
        t._hub_room = lambda: (_ for _ in ()).throw(AssertionError('体力收工不得再建队'))
        self.assertTrue(t.Alone_battle())


@_requires_ok
class MatchedBadgeVetoTest(unittest.TestCase):
    """匹配路角标否决（幂等定版）：on_selected 钩子 → auto_match 中止不点
    匹配按钮 → 两条匹配循环消费标记按完成收工。金币/经验/石距/年兽同判据。"""

    def _component_fake(self, cls):
        """组件级桩（FakePrimitives + 真任务类，显式双链初始化）。"""
        stub = type('StubExecutor', (), {'scene': None})()
        task_cls = type('VetoFake', (FakePrimitives, cls), {'frame': None})
        t = task_cls.__new__(task_cls)
        FakePrimitives.__init__(t)
        cls.__init__(t, stub, None)
        t.config = dict(t.default_config)
        t.box_of_screen = lambda *a, **k: (0, 0, 1, 1)
        return t

    def test_auto_match_veto_before_match_button(self):
        """钩子置位标记 → auto_match 中止，「自动匹配」按钮在位也不点。"""
        t = self._component_fake(GoldYoukaiTask)
        t.open_hub = lambda: True
        t.select_target = lambda item, sub=None: True
        t.add_text(0.617, 0.869, '自动匹配')   # 匹配按钮在位（若未否决会被点击）
        t._hub_badge_veto = lambda item: setattr(t, '_attempts_exhausted', True) or True
        self.assertFalse(t.auto_match('金币妖怪', None, wait=10,
                                      on_selected=lambda: t._hub_badge_veto('金币妖怪')))
        self.assertEqual(t.clicks, [])

    def test_badge_veto_semantics(self):
        """可见→True+置位；不可见→False+不置位（fail-open 不误伤）。"""
        t = _make_task(GoldYoukaiTask)
        t.texts = [(0.147, 0.436, '10时2分'), (0.199, 0.470, '经验妖怪')]
        self.assertTrue(t._hub_badge_veto('经验妖怪'))
        self.assertTrue(t._attempts_exhausted)
        t2 = _make_task(GoldYoukaiTask)
        t2.texts = [(0.199, 0.470, '经验妖怪')]
        self.assertFalse(t2._hub_badge_veto('经验妖怪'))
        self.assertFalse(getattr(t2, '_attempts_exhausted', False))

    def test_matched_youkai_loop_consumes_flag(self):
        """金币/经验匹配循环：匹配被否决 → break 收工 True、标记复位、回主页。"""
        t = _make_task(GoldYoukaiTask, UserStatus='自动匹配', AttackNumber=1)

        def fake_room():
            t._attempts_exhausted = True
            return False

        t._hub_match_room = fake_room
        t._stamina_recent = lambda: False
        self.assertTrue(t._matched_battle_loop())
        self.assertFalse(t._attempts_exhausted)
        self.assertEqual(t.back_home_calls, 1)   # 循环收尾 Back_Home

    def test_matched_room_battle_consumes_flag(self):
        """石距/年兽共享匹配循环（MatchedRoomBattleMixin）：否决 → 收工 True。"""
        t = self._component_fake(NianBeastTask)
        t.trigger_count = 0
        t._lock_team = lambda: None
        t._stamina_recent = lambda: False
        t._still_in_room = lambda: False
        t.in_home_and_back = lambda: True

        def match():
            t._attempts_exhausted = True
            return False

        self.assertTrue(t._matched_room_battle(match))
        self.assertFalse(t._attempts_exhausted)

    def test_nian_beast_wiring_passes_badge_hook(self):
        """年兽接线：auto_match(wait=120, on_selected=角标否决钩子)。"""
        stub = type('StubExecutor', (), {'scene': None})()
        t = NianBeastTask(stub, None)
        t.config = dict(t.default_config)
        t.in_home_and_back = lambda: True
        t.open_buff = lambda selected: False
        veto_items = []
        t._hub_badge_veto = lambda item: veto_items.append(item) or False
        hooks = []

        def fake_auto_match(item, sub_item=None, wait=None, on_selected=None):
            hooks.append((item, wait, on_selected))
            return True

        t.auto_match = fake_auto_match
        t._matched_room_battle = lambda match: (match(), True)[1]
        self.assertTrue(t._run_impl())
        item, wait, hook = hooks[0]
        self.assertEqual(item, '年兽')
        self.assertEqual(wait, 120)
        self.assertIsNotNone(hook)
        hook()                                  # 钩子复核角标（否决单源）
        self.assertEqual(veto_items, ['年兽'])


@_requires_ok
class CancelMatchAndRotationTest(unittest.TestCase):
    """组件编排补盲：取消匹配成功分支、轮换开关编排、
    石距建队失败留证。"""

    def _component_fake(self, cls):
        stub = type('StubExecutor', (), {'scene': None})()
        task_cls = type('CmpFake', (FakePrimitives, cls), {'frame': None})
        t = task_cls.__new__(task_cls)
        FakePrimitives.__init__(t)
        cls.__init__(t, stub, None)
        t.config = dict(t.default_config)
        t.box_of_screen = lambda *a, **k: (0, 0, 1, 1)
        return t

    def test_cancel_match_success_with_confirm_dialog(self):
        """点横幅 X → 容错确认弹窗命中并确认 → 横幅消失（成功分支）。"""
        t = self._component_fake(GoldYoukaiTask)
        t.add_text(0.401, 0.099, '前方约有0排队......')   # 匹配横幅副行
        t.add_text(0.5, 0.65, '确定')                     # 确认弹窗按钮（MATCH_CONFIRM_BAND 内）

        def on_click(kind, key):
            if kind == 'ocr' and key == '确定':
                t.remove_text('前方约有0排队......')      # 确认后横幅消失

        t.on_click = on_click
        self.assertFalse(t._cancel_match())               # 取消语义=未进房 False
        self.assertIn(('ocr', '确定'), t.clicks)          # 容错确认弹窗被点到
        self.assertNotIn('前方约有0排队......', [x[2] for x in t.texts])
        self.assertNotIn('自动匹配-取消后横幅仍在', t.snapshots)

    def test_toggle_rotation_already_on_no_click(self):
        """已开启 → 不点按钮直接返回（编排段一）。"""
        stub = type('StubExecutor', (), {'scene': None})()
        t = SekijiTask(stub, None)
        t.config = dict(t.default_config)
        t.box_of_screen = lambda *a, **k: (0, 0, 1, 1)
        clicks = []
        t.ocr_and_click = lambda match, **k: clicks.append(match) or True
        t._hub_rotation_on = lambda: True
        self.assertTrue(t._toggle_hub_rotation())
        self.assertEqual(clicks, [])

    def test_toggle_rotation_click_then_confirmed(self):
        """未开 → 点一次复核开启 → True。"""
        stub = type('StubExecutor', (), {'scene': None})()
        t = SekijiTask(stub, None)
        t.config = dict(t.default_config)
        t.box_of_screen = lambda *a, **k: (0, 0, 1, 1)
        clicks = []
        t.ocr_and_click = lambda match, **k: clicks.append(match) or True
        states = iter([False, True])
        t._hub_rotation_on = lambda: next(states)
        self.assertTrue(t._toggle_hub_rotation())
        self.assertEqual(clicks, [['自动轮换']])

    def test_toggle_rotation_click_but_still_off_warns_only(self):
        """点了仍没开（未配置轮换式神）：只告警返回 False，流程不中断。"""
        stub = type('StubExecutor', (), {'scene': None})()
        t = SekijiTask(stub, None)
        t.config = dict(t.default_config)
        t.box_of_screen = lambda *a, **k: (0, 0, 1, 1)
        clicks = []
        t.ocr_and_click = lambda match, **k: clicks.append(match) or True
        states = iter([False, False])
        t._hub_rotation_on = lambda: next(states)
        warns = []
        t.log_warning = lambda *a, **k: warns.append(a)
        self.assertFalse(t._toggle_hub_rotation())
        self.assertEqual(clicks, [['自动轮换']])
        self.assertEqual(len(warns), 1)
        self.assertIn('不影响流程继续', warns[0][0])

    def test_sekiji_create_team_missing_button_snapshots(self):
        """大厅无「创建队伍」钮 → 留证 False（失败分支）。"""
        t = self._component_fake(SekijiTask)
        self.assertFalse(t.create_team('石距'))
        self.assertIn('石距大厅-找不到创建队伍按钮', t.snapshots)

    def test_matched_loop_round_fail_room_gone_direct_false(self):
        """单场失败且房间已散：不经退房确认直接 False。"""
        from unittest.mock import Mock

        t = _make_task(NianBeastTask, AttackNumber=1)
        t.trigger_count = 0
        t._lock_team = lambda: None
        t._stamina_recent = lambda: False
        t._still_in_room = lambda: False
        t.new_ready_drum_check = lambda rect=None, *, quick=False: Mock(return_value=None, button=None)
        homes = []
        t.in_home_and_back = lambda: homes.append('home') or True
        exits = []
        t._exit_with_back_confirm = lambda box=None: exits.append(1) or True
        self.assertFalse(t._matched_room_battle(match=lambda: True))
        self.assertEqual(exits, [])              # 房间已散：无退房确认
        self.assertEqual(homes, [])              # 直接失败收场，不做收尾回主页

    def test_youkai_matched_loop_settle_timeout_false(self):
        """匹配路结算等待超时 → 任务 False。"""
        t = _make_task(GoldYoukaiTask, UserStatus='自动匹配', AttackNumber=1)
        t.add_text(0.06, 0.93, '预设')           # 开打信号常驻
        t._hub_match_room = lambda: True
        t.wait_battle_start = lambda observe, **kw: ('battle', False)
        t._wait_and_click_settle = lambda rect=None: False
        self.assertFalse(t._matched_battle_loop())

    def test_youkai_matched_loop_registers_the_room_it_matched_into(self):
        """匹配进房要登记成新房间：上一间房「上一场开战时的队友数」不带进这一间——否则新房
        人少时，房主开战会被当成续场有人没回，白等 30 秒宽限。"""
        t = _make_task(GoldYoukaiTask, UserStatus='自动匹配', AttackNumber=1)
        t.add_text(0.06, 0.93, '预设')
        t._room_team_size = 4                    # 上一间房开战时有 4 个队友
        t._room_fresh = False
        t._hub_match_room = lambda: True
        t.wait_battle_start = lambda observe, **kw: ('battle', False)
        t._wait_and_click_settle = lambda rect=None: False
        self.assertFalse(t._matched_battle_loop())
        self.assertEqual(t._room_team_size, 0)
        self.assertTrue(t._room_fresh)

    def test_hub_room_open_hub_fail_no_select(self):
        """进大厅失败即 False，不触目标选择。"""
        t = _make_task(GoldYoukaiTask)
        t.count = 1
        t.open_hub = lambda: False

        def _no_select(*a, **k):
            raise AssertionError('进大厅失败不得选目标')

        t.select_target = _no_select
        self.assertFalse(t._hub_room())


@_requires_ok
class PrepPagePresetSwapGateTest(unittest.TestCase):
    """妖气战斗准备页预设换队（两段式）门控：开关关/队伍名空=不换队且不碰面板；
    开启且填名=按名调用 prep_panel_swap 并透传其成败（失败即败）。"""

    def test_gate_off_or_empty_skips_swap(self):
        t = _make_task(GoldYoukaiTask)
        calls = []
        t.prep_panel_swap = lambda *a, **k: calls.append(a) or True
        t.config["Preset Enable"] = False
        t.config["Team Name"] = "金币"
        self.assertTrue(t._prep_page_preset_swap())
        self.assertEqual(calls, [])
        t.config["Preset Enable"] = True
        t.config["Team Name"] = ""
        self.assertTrue(t._prep_page_preset_swap())
        self.assertEqual(calls, [])

    def test_swap_runs_only_on_first_prep_round(self):
        """首场换队后面板出战持续生效：续场准备页不再开关面板；单帧亮鼓口径
        只在面板刚收起的首场使用，续场准备页重新加载恢复连续确认。"""
        from unittest.mock import Mock

        t = _make_task(GoldYoukaiTask, **{'Preset Enable': True, 'Team Name': '金币'})
        swaps = []
        drums = []
        t.prep_panel_swap = lambda *a, **k: swaps.append(a) or True
        t.count = 1
        t.apply_battle_controls = Mock()

        def wait_battle_start(observe=None, *, timeout=8, rect=None, on_unknown=None,
                              return_on_ready=False, quick_drum=False):
            drums.append(quick_drum)
            return 'battle', False

        t.wait_battle_start = wait_battle_start
        self.assertTrue(t._start_youkai_battle('prep'))
        self.assertTrue(t._start_youkai_battle('prep'))
        self.assertEqual(len(swaps), 1)
        self.assertEqual(drums, [True, False])
        self.assertTrue(t._prep_preset_done)
        # 每轮 run 复位：调度器可能跨轮复用实例，新 run 重新换队校验
        t._humanize_reset()
        self.assertFalse(t._prep_preset_done)

    def test_skipped_prep_after_swapped_round_keeps_configured_team(self):
        """本轮已换队后续场直接开战（未经准备页）：阵容持续生效，不再算失败。"""
        from unittest.mock import Mock

        t = _make_task(GoldYoukaiTask, **{'Preset Enable': True, 'Team Name': '金币'})
        t.prep_panel_swap = Mock(return_value=True)
        t.wait_battle_start = Mock(return_value=('battle', False))
        t.apply_battle_controls = Mock()
        t.count = 1
        t.add_text(0.05, 0.92, '自动')
        self.assertTrue(t._start_youkai_battle('prep'))
        self.assertTrue(t._prep_preset_done)
        self.assertTrue(t._start_youkai_battle('battle'))
        self.assertEqual(t.apply_battle_controls.call_count, 2)

    def test_all_roles_count_direct_result_without_waiting_for_ready(self):
        from unittest.mock import Mock

        for role, run in (('队长', lambda t: t._host_battle_loop('friends')),
                          ('单人', lambda t: t._host_battle_loop('solo')),
                          ('公开组队', lambda t: t._host_battle_loop('public')),
                          ('队员', lambda t: t.Member_battle()),
                          ('自动匹配', lambda t: t._matched_battle_loop())):
            with self.subTest(role=role):
                t = _make_task(GoldYoukaiTask, UserStatus=role, AttackNumber=1)
                t.features.append((0.3, 0.2, 'Youkai_Success'))
                t._hub_match_room = t._hub_room = t.invitation = t.wait_click_feature = Mock(return_value=True)
                t._click_room_challenge = Mock(return_value=True)
                t.wait_battle_start = Mock(side_effect=AssertionError('已结算'))
                t._wait_and_click_settle = Mock(return_value=True)
                self.assertTrue(run(t))
                t._wait_and_click_settle.assert_called_once()
                self.assertEqual(t.count, 2)
                self.assertEqual(t.change_auto_calls, 0)

    def test_required_preset_skipped_by_auto_start_stops_task(self):
        t = _make_task(GoldYoukaiTask, **{'Preset Enable': True, 'Team Name': '金币'})
        t.add_text(0.05, 0.92, '手动')
        self.assertFalse(t._start_youkai_battle(t._wait_youkai_entry(60)))
        self.assertEqual(t.change_auto_calls, 0)

    def test_member_waits_for_the_next_battle_after_a_loading_frame(self):
        from unittest.mock import Mock

        t = _make_task(GoldYoukaiTask, UserStatus='队员', AttackNumber=2)
        t.wait_click_feature = Mock(return_value=True)
        t.click_green = Mock()
        t.add_text(0.05, 0.92, '自动')
        t._wait_and_click_settle = Mock(side_effect=lambda rect: t.remove_text('自动') or True)

        def poll(check, **kw):
            if state := check():
                return state
            t.add_text(0.05, 0.92, '自动')
            return check()

        t.wait_until = poll
        self.assertTrue(t.Member_battle())
        self.assertEqual(t._wait_and_click_settle.call_count, 2)
        self.assertEqual(t.count, 3)
        self.assertEqual(t.change_auto_calls, 1)
        t.click_green.assert_called_once()

    def test_bright_drum_after_all_retries_stops_before_settlement(self):
        from unittest.mock import Mock

        t = _make_task(GoldYoukaiTask)
        drum = object()
        t.new_ready_drum_check = lambda rect=None, *, quick=False: Mock(return_value=drum, button=drum)
        t.click_box = Mock()

        def poll(condition, **kw):
            self.assertEqual(kw['time_out'], t.BattleTime)
            for _ in range(4):
                if state := condition():
                    return state
            self.fail('准备鼓补点用尽时应直接结束等待')

        t.wait_until = poll
        self.assertFalse(t._start_youkai_battle('prep'))
        self.assertEqual(t.click_box.call_count, 3)
        self.assertEqual(t.change_auto_calls, 0)

    def test_gate_calls_swap_and_propagates_result(self):
        t = _make_task(GoldYoukaiTask)
        t.config["Preset Enable"] = True
        t.config["Team Name"] = "金币"
        t.config["Group Name"] = "常用"
        calls = []
        t.prep_panel_swap = lambda name, group="", *a, **k: calls.append((name, group)) or True
        self.assertTrue(t._prep_page_preset_swap())
        self.assertEqual(calls, [("金币", "常用")])
        # 同一轮 run 内首场换过即沿用，不再重复开关面板
        self.assertTrue(t._prep_page_preset_swap())
        self.assertEqual(len(calls), 1)
        # 新一轮 run 复位后重新换队，面板失败按失败传播
        t._humanize_reset()
        t.prep_panel_swap = lambda *a, **k: False
        self.assertFalse(t._prep_page_preset_swap())

    def test_matched_loop_swaps_before_ready_click(self):
        """匹配路：换队发生在点准备之前（开启且填名时，面板换队先于战斗手势）。"""
        t = _make_task(GoldYoukaiTask, UserStatus='自动匹配', AttackNumber=1)
        t.config["Preset Enable"] = True
        t.config["Team Name"] = "金币"
        t.add_text(0.06, 0.93, '预设')
        t._hub_match_room = lambda: True
        order = []
        t.prep_panel_swap = lambda *a, **k: order.append('swap') or True
        t._wait_and_click_settle = lambda rect=None: order.append('settle') or True

        t.wait_battle_start = lambda observe, **kw: order.append('ready_click') or ('battle', True)
        t.change_auto = lambda: order.append('auto')
        self.assertTrue(t._matched_battle_loop())
        self.assertEqual(order, ['swap', 'ready_click', 'auto', 'settle'])


if __name__ == '__main__':
    unittest.main()
