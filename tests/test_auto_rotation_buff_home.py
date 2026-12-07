"""Q2 组桩单测：困28/困28循环「Auto Rotation」配置与 buff 主页化（提前在庭院开加成）。

不启动窗口、不截图、不连接游戏：真实任务类 + 可编程桩（与 test_team_hub 同口径），
锁定以下契约：
- 配置归属与默认值：ExplorationTask / ExploreRaidLoopTask 均声明 Auto Rotation
  （drop_down 开/关，默认开）；
- 轮换门控：选「关」时 _ensure_auto_rotation 纯跳过（零点击零检测，不做确保关闭）；
  选「开」保持现状无条件确保打开（白度 0.2 阈值手法不变）；
- buff 主页化：任务开头在主页提前开加成（幂等、失败可补开），Exploration_page 与
  加成彻底解耦（无 open_buff 参数、无探索途中开/补开路径），ExploreRaidLoopTask 每段
  探索在回庭院时机重新开加成，Hero/Goryou 途中开加成调用点已删；
- MRO：HomeBuffMixin 唯一混入点在 BuffBattleTask，全战斗任务族 open_buff 位置自适应
  （庭院灯笼/探索透传），下游不得重复显式声明。

需 ok-script 框架环境（缺失时整模块跳过，与 test_smoke 同口径）。
"""
import os
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import OK_AVAILABLE, requires_ok as _requires_ok

if OK_AVAILABLE:
    from src.tasks.mixins.home_buff import HomeBuffMixin
    from src.tasks.BaseBattleTask import BaseBattleTask
    from src.tasks.BuffBattleTask import BuffBattleTask
    from src.tasks.BaseYoukaiTask import BaseYoukaiTask
    from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask
    from src.tasks.ExplorationTask import ExplorationTask
    from src.tasks.ExploreRaidLoopTask import ExploreRaidLoopTask
    from src.tasks.HeroTask import HeroTask
    from src.tasks.GoryouRealmTask import GoryouRealmTask


class FakeOcrBox:
    """最小 OCR 命中框：repr 即 name，供 str(res) 的文本包含判断。"""

    def __init__(self, name):
        self.name = name

    def __repr__(self):
        return self.name


def _stub_executor():
    return type("StubExecutor", (), {"scene": None})()


def _make_task(cls, config_overrides=None):
    """构造真实任务实例并注入测试配置（框架 config 在 load_config 前为 None）；
    box_of_screen 桩化（框架实现依赖 executor 几何，与 test_team_hub 同口径）。"""
    t = cls(_stub_executor(), None)
    t.config = dict(t.default_config)
    if config_overrides:
        t.config.update(config_overrides)
    t.box_of_screen = lambda *a, **k: (0, 0, 1, 1)
    return t


@_requires_ok
class MixinMroTest(unittest.TestCase):
    """HomeBuffMixin 唯一混入点在 BuffBattleTask，全战斗任务族 MRO 位置自适应。"""

    def test_mixin_declared_only_on_buff_battle_task(self):
        """唯一混入点契约：BuffBattleTask 直继承 HomeBuffMixin，下游一律不得重复声明
       （与基类层声明会同序 C3 冲突）。"""
        self.assertIn(HomeBuffMixin, BuffBattleTask.__bases__)
        for cls in (ExplorationTask, HeroTask, GoryouRealmTask,
                    BaseYoukaiTask, BaseTeamDungeonTask):
            self.assertNotIn(HomeBuffMixin, cls.__bases__,
                             f"{cls.__name__} 不得重复显式混入 HomeBuffMixin")

    def test_task_families_have_mixin_before_base(self):
        for cls in (ExplorationTask, ExploreRaidLoopTask, HeroTask, GoryouRealmTask,
                    BaseYoukaiTask, BaseTeamDungeonTask):
            mro = cls.__mro__
            self.assertIn(HomeBuffMixin, mro, f"{cls.__name__} 缺少 HomeBuffMixin")
            self.assertLess(mro.index(HomeBuffMixin), mro.index(BaseBattleTask),
                            f"{cls.__name__} 的 HomeBuffMixin 必须先于 BaseBattleTask")

    def test_buff_battle_task_carries_mechanism(self):
        """机制方法挂在唯一混入点基类上，全部下游可用。"""
        self.assertTrue(hasattr(BuffBattleTask, "_open_buff_early"))
        self.assertTrue(hasattr(BuffBattleTask, "_buff_early_done"))
        for cls in (ExplorationTask, ExploreRaidLoopTask, HeroTask, GoryouRealmTask,
                    BaseYoukaiTask, BaseTeamDungeonTask):
            self.assertTrue(hasattr(cls, "_open_buff_early"), cls.__name__)

    def test_soulzones_inherits_mixin_via_base(self):
        """SoulZonesTask 显式 HM 去重后经 BaseTeamDungeonTask 继承（防回归）。"""
        from src.tasks.SoulZonesTask import SoulZonesTask
        self.assertIn(HomeBuffMixin, SoulZonesTask.__mro__)
        self.assertLess(SoulZonesTask.__mro__.index(HomeBuffMixin),
                        SoulZonesTask.__mro__.index(BaseBattleTask))

    def test_loop_task_mro_resolves_through_exploration(self):
        """循环任务双继承（探索, 突破）下 mixin 仍先于 BaseBattleTask。"""
        from src.tasks.RealmRaidTask import RealmRaidTask
        mro = ExploreRaidLoopTask.__mro__
        self.assertLess(mro.index(HomeBuffMixin), mro.index(RealmRaidTask))
        self.assertLess(mro.index(HomeBuffMixin), mro.index(BaseBattleTask))


@_requires_ok
class AutoRotationConfigTest(unittest.TestCase):
    """「Auto Rotation」配置归属、默认值与门控语义。"""

    def test_exploration_config_declared(self):
        t = _make_task(ExplorationTask)
        self.assertEqual(t.default_config.get("Auto Rotation"), "开")
        self.assertEqual(t.config_type["Auto Rotation"]["type"], "drop_down")
        self.assertEqual(t.config_type["Auto Rotation"]["options"], ["开", "关"])
        self.assertIn("Auto Rotation", t.config_description)

    def test_loop_task_config_declared(self):
        t = _make_task(ExploreRaidLoopTask)
        self.assertEqual(t.default_config.get("Auto Rotation"), "开")
        self.assertEqual(t.config_type["Auto Rotation"]["options"], ["开", "关"])
        self.assertIn("Auto Rotation", t.config_description)
        # 循环任务裁掉的多人键不含轮换配置
        self.assertNotIn("UserStatus", t.default_config)

    def test_enabled_parser_default_on(self):
        t = _make_task(ExplorationTask)
        self.assertTrue(t._auto_rotation_enabled())  # 默认开
        t.config["Auto Rotation"] = "开"
        self.assertTrue(t._auto_rotation_enabled())
        t.config["Auto Rotation"] = "关"
        self.assertFalse(t._auto_rotation_enabled())
        # 缺失/空值按默认开（缺省安全）
        t.config["Auto Rotation"] = ""
        self.assertTrue(t._auto_rotation_enabled())
        del t.config["Auto Rotation"]
        self.assertTrue(t._auto_rotation_enabled())

    def test_ensure_rotation_off_pure_skip(self):
        """选「关」：纯跳过——不白度检测、不点击（不做确保关闭）。"""
        t = _make_task(ExplorationTask, {"Auto Rotation": "关"})
        t.calculate_color_percentage = lambda *a, **k: self.fail("选关时不应做白度检测")
        t.click_relative = lambda *a, **k: self.fail("选关时不应点击轮换开关")
        t._ensure_auto_rotation()  # 不抛即通过

    def test_ensure_rotation_on_already_open(self):
        """选「开」且白占比达标（58/56 困28 白度实测手法不变）：不点击。"""
        t = _make_task(ExplorationTask, {"Auto Rotation": "开"})
        clicks = []
        t.calculate_color_percentage = lambda *a, **k: 0.5  # >0.2 阈值
        t.click_relative = lambda *a, **k: clicks.append((a, k))
        t._ensure_auto_rotation()
        self.assertEqual(clicks, [])

    def test_ensure_rotation_on_clicks_when_dark(self):
        """选「开」且白占比不达标：点左下角轮换开关 (0.1, 0.93)（点位与手法不变）。"""
        t = _make_task(ExplorationTask, {"Auto Rotation": "开"})
        clicks = []
        t.calculate_color_percentage = lambda *a, **k: 0.05
        t.click_relative = lambda x, y, **k: clicks.append((x, y))
        t._ensure_auto_rotation()
        self.assertEqual(clicks, [(0.1, 0.93)])


@_requires_ok
class BuffEarlyOpenTest(unittest.TestCase):
    """buff 主页化：任务开头在主页提前开加成（幂等/失败补开/参数兼容语义）。"""

    def test_early_open_idempotent(self):
        t = _make_task(ExplorationTask, {"Buff Enable": ["经验增加50"]})
        calls = []
        t.open_buff = lambda selected, close=False: calls.append(selected) or True
        self.assertTrue(t._open_buff_early())
        self.assertTrue(t._buff_early_done)
        self.assertTrue(t._open_buff_early())  # 已提前开启：幂等跳过
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0], ["经验增加50"])

    def test_early_open_no_config_is_noop(self):
        t = _make_task(ExplorationTask, {"Buff Enable": []})
        t.open_buff = lambda *a, **k: self.fail("未配置加成不应开面板")
        self.assertTrue(t._open_buff_early())
        self.assertFalse(t._buff_early_done)

    def test_early_open_failure_stays_retryable(self):
        """开启失败不置位：导航前的调用点（如队员分支主页补开）可重试。"""
        t = _make_task(ExplorationTask, {"Buff Enable": ["经验增加50"]})
        results = iter([False, True])
        t.open_buff = lambda selected, close=False: next(results)
        self.assertFalse(t._open_buff_early())
        self.assertFalse(t._buff_early_done)
        self.assertTrue(t._open_buff_early())  # 补开成功后置位
        self.assertTrue(t._buff_early_done)

    def test_exploration_page_no_buff_semantics(self):
        """Exploration_page 最终形态：与加成彻底解耦——不早开、不开面板、不关面板；
        加成一律由任务开头在主页（庭院）完成（_run_impl 级测试覆盖）。"""
        t = _make_task(ExplorationTask, {"Buff Enable": ["经验增加50"]})
        order = []
        t._open_buff_early = lambda: order.append("early") or True
        t.open_buff = lambda *a, **k: order.append("open_buff") or True
        t.into_explore = lambda: order.append("into_explore") or True
        t.ocr_and_click = lambda *a, **k: True
        t.select_hard_mode = lambda: order.append("hard") or True
        # 入口确认轮询：首查未进（触发灯笼点击），点击后进入
        ocr_calls = {'n': 0}

        def fake_ocr(*a, **k):
            ocr_calls['n'] += 1
            return [FakeOcrBox('二十八')] if ocr_calls['n'] > 1 else []

        t.ocr = fake_ocr
        t.sleep = lambda s: None   # 两轮确认的轮询间隔不走真实 humanize sleep
        self.assertTrue(t.Exploration_page())
        self.assertEqual(order, ["into_explore", "hard"])

    def test_exploration_page_hard_false_no_buff(self):
        """读票导航路（hard=False）同样零加成语义（无 open_buff 参数，无反向兼容）。"""
        t = _make_task(ExplorationTask, {"Buff Enable": ["经验增加50"]})
        t._open_buff_early = lambda: self.fail("导航路不应触发早开")
        t.open_buff = lambda *a, **k: self.fail("导航路不应开面板")
        t.into_explore = lambda: True
        t.ocr_and_click = lambda *a, **k: True
        t.wait_ocr = lambda *a, **k: [FakeOcrBox("探索")]
        ocr_calls = {'n': 0}

        def fake_ocr(*a, **k):
            ocr_calls['n'] += 1
            return [FakeOcrBox('二十八')] if ocr_calls['n'] > 1 else []

        t.ocr = fake_ocr
        t.sleep = lambda s: None   # 两轮确认的轮询间隔不走真实 humanize sleep
        self.assertTrue(t.Exploration_page(hard=False))

    def test_exploration_page_no_en_route_buff(self):
        """早开失败也不在探索大地图补开（最终形态无探索途中加成路径）。"""
        t = _make_task(ExplorationTask, {"Buff Enable": ["经验增加50"]})
        t._open_buff_early = lambda: self.fail("Exploration_page 不应触发早开")
        t.open_buff = lambda *a, **k: self.fail("Exploration_page 不应再开加成")
        t.into_explore = lambda: True
        t.ocr_and_click = lambda *a, **k: True
        t.select_hard_mode = lambda: True
        ocr_calls = {'n': 0}

        def fake_ocr(*a, **k):
            ocr_calls['n'] += 1
            return [FakeOcrBox('二十八')] if ocr_calls['n'] > 1 else []

        t.ocr = fake_ocr
        t.sleep = lambda s: None   # 两轮确认的轮询间隔不走真实 humanize sleep
        self.assertTrue(t.Exploration_page())

    def test_run_impl_opens_buff_at_home_before_modes(self):
        """任务开头先回主页再提前开加成（队长分支导航前完成）。"""
        t = _make_task(ExplorationTask, {"UserStatus": "队长", "Buff Enable": ["经验增加50"]})
        order = []
        t.in_home_and_back = lambda: order.append("home") or True
        t._open_buff_early = lambda: order.append("early") or True
        t.Exploration_page = lambda *a, **k: order.append("page") or True
        t.Leader_page = lambda: True
        t.Invitation = lambda: True
        t.Leader_battle = lambda: True
        self.assertTrue(t._run_impl())
        self.assertEqual(order, ["home", "early", "page"])

    def test_member_branch_retry_semantics(self):
        """队员分支：任务开头早开失败时，进探索前仍在主页补开一次（buff 主页化：
        探索路径不碰加成）；早开已成功则不再重复开面板。"""
        # 场景一：开头早开失败 → 队员分支补开成功（真实 _open_buff_early 驱动）
        t = _make_task(ExplorationTask, {"UserStatus": "队员", "Buff Enable": ["经验增加50"]})
        t.in_home_and_back = lambda: True
        t.click_explore_entrance = lambda time_out=4: True
        t.Member_battle = lambda: True
        results = iter([False, True])
        calls = []
        t.open_buff = lambda selected, close=False: calls.append("open_buff") or next(results)
        self.assertTrue(t._run_impl())
        self.assertEqual(calls, ["open_buff", "open_buff"])
        self.assertTrue(t._buff_early_done)

        # 场景二：开头早开成功 → 队员分支幂等跳过（零重复开面板）
        t2 = _make_task(ExplorationTask, {"UserStatus": "队员", "Buff Enable": ["经验增加50"]})
        t2.in_home_and_back = lambda: True
        t2.click_explore_entrance = lambda time_out=4: True
        t2.Member_battle = lambda: True
        calls2 = []
        t2.open_buff = lambda selected, close=False: calls2.append("open_buff") or True
        self.assertTrue(t2._run_impl())
        self.assertEqual(calls2, ["open_buff"])

    def test_loop_task_reopens_buff_each_phase_at_courtyard_timing(self):
        """循环任务：每段探索在回庭院时机重新开加成（先复位标记再早开）。"""
        t = _make_task(ExploreRaidLoopTask, {"Buff Enable": ["经验增加50"]})
        t._home_visible = lambda: True
        t.Back_Home = lambda: True
        resets = []

        def fake_early():
            resets.append(t._buff_early_done)  # 记录早开时刻的复位状态
            return True

        t._open_buff_early = fake_early
        t.Exploration_page = lambda *a, **k: True
        t.select_hard_mode = lambda: True
        t.Alone_battle = lambda laps=None, stop_when=None: True
        closed = []
        t.close_buff_after_task = lambda: closed.append(True)
        self.assertTrue(t._explore_phase(9999999999))
        self.assertEqual(resets, [False])   # 段首已复位后才早开（上一段 finally 已关加成）
        self.assertEqual(len(closed), 1)    # finally 统一关加成

    def test_hero_task_early_open_order(self):
        t = _make_task(HeroTask, {"Buff Enable": ["经验增加50"]})
        order = []
        t.in_home_and_back = lambda: order.append("home") or True
        t._open_buff_early = lambda: order.append("early") or True
        t.hero_page = lambda: order.append("hero") or True
        t.battle_page = lambda: True
        t.Back_Home = lambda: True
        self.assertTrue(t._run_impl())
        self.assertEqual(order, ["home", "early", "hero"])

    def test_goryou_task_early_open_order(self):
        t = _make_task(GoryouRealmTask, {"Buff Enable": ["经验增加50"]})
        order = []
        t.in_home_and_back = lambda: order.append("home") or True
        t._open_buff_early = lambda: order.append("early") or True
        t.GoryouRealm_page = lambda: order.append("page") or True
        t.battle = lambda: True
        t.Back_Home = lambda: True
        self.assertTrue(t._run_impl())
        self.assertEqual(order, ["home", "early", "page"])

    def test_goryou_page_no_en_route_buff(self):
        """GoryouRealm_page 不再在探索大地图开加成（旧调用点已删）。"""
        t = _make_task(GoryouRealmTask, {"Buff Enable": ["经验增加50"]})
        t.open_buff = lambda *a, **k: self.fail("GoryouRealm_page 不应再开加成")
        t.into_explore = lambda: True
        t.wait_click_feature = lambda *a, **k: True
        t.wait_ocr = lambda *a, **k: [FakeOcrBox("御灵")]
        t.ocr = lambda *a, **kw: [FakeOcrBox("御灵")]
        t.sleep = lambda *a: None
        t.click_rect_random = lambda *a, **k: None
        self.assertTrue(t.GoryouRealm_page())

    def test_hero_page_no_en_route_buff(self):
        """hero_page 不再在探索大地图开加成（旧调用点已删）。"""
        t = _make_task(HeroTask, {"Buff Enable": ["经验增加50"]})
        t.open_buff = lambda *a, **k: self.fail("hero_page 不应再开加成")
        t.into_explore = lambda: True
        t.wait_click_feature = lambda *a, **k: True
        t.ocr = lambda *a, **kw: [FakeOcrBox("英杰试炼")]   # 到达判据：页面标题
        t.wait_ocr = lambda *a, **k: [FakeOcrBox("源氏")]
        t.sleep = lambda *a: None
        self.assertTrue(t.hero_page())
        self.assertTrue(t.israikou)


if __name__ == "__main__":
    unittest.main()
