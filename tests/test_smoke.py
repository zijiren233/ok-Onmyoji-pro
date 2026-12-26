"""冒烟测试：验证注册表、基类拆分、验证包、流程图 DSL 与旧配置迁移的一致性。

不启动窗口、不截图、不连接游戏；需在 Windows 且已安装 ok-script 框架的环境运行
（框架缺失时自动跳过全部用例，不报收集错误）：

    python -m unittest discover tests

ok-script 框架不随仓库分发（运行目录才有），测试会尝试从默认安装位置引入。
"""
import os
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

# 探测 ok 框架是否可用：不可用时整模块跳过，而不是抛未捕获 ImportError
# 导致 unittest 收集阶段直接失败
from tests._support import OK_AVAILABLE, requires_ok as _requires_ok

if OK_AVAILABLE:
    from src.config import config
else:
    config = None  # 框架缺失时 src.config（依赖 ok）也无法导入，占位避免收集期报错


def _stub_executor():
    return type("StubExecutor", (), {"scene": None})()


@_requires_ok
class RegistrationTest(unittest.TestCase):
    """注册表中的每个条目都必须指向真实存在的模块与类，且均可构造。"""

    def test_onetime_tasks_resolvable_and_constructible(self):
        stub = _stub_executor()
        for module_name, class_name in config["onetime_tasks"]:
            with self.subTest(task=class_name):
                module = __import__(module_name, fromlist=[class_name])
                cls = getattr(module, class_name)
                inst = cls(stub, None)
                self.assertIsNotNone(inst)

    def test_trigger_tasks_resolvable_and_constructible(self):
        stub = _stub_executor()
        for module_name, class_name in config["trigger_tasks"]:
            with self.subTest(task=class_name):
                module = __import__(module_name, fromlist=[class_name])
                cls = getattr(module, class_name)
                inst = cls(stub, None)
                self.assertIsNotNone(inst)

    def test_custom_tabs_resolvable(self):
        for module_name, class_name in config["custom_tabs"]:
            with self.subTest(tab=class_name):
                module = __import__(module_name, fromlist=[class_name])
                self.assertTrue(hasattr(module, class_name),
                                f"{module_name} 中找不到类 {class_name}")

    def test_task_map_names_match_instances(self):
        from src.globals import ALL_TASK_NAMES, TASK_MAP

        stub = _stub_executor()
        for name in ALL_TASK_NAMES:
            with self.subTest(task=name):
                inst = TASK_MAP[name](stub, None)
                self.assertEqual(inst.name, name)


@_requires_ok
class ArchitectureTest(unittest.TestCase):
    """核心拆分后的继承结构与公共基类契约检查。"""

    def test_base_omj_task_mixins_mro(self):
        from src.tasks.BaseOmjTask import BaseOmjTask
        from src.tasks.mixins import HomeNavMixin, HumanizeMixin, SwipeBackendMixin

        for mixin in (HomeNavMixin, HumanizeMixin, SwipeBackendMixin):
            self.assertTrue(issubclass(BaseOmjTask, mixin))

    def test_dungeon_and_youkai_base_hierarchy(self):
        from src.tasks.AwakeTask import AwakeTask
        from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask
        from src.tasks.BaseYoukaiTask import BaseYoukaiTask
        from src.tasks.ExperienceYoukaiTask import ExperienceYoukaiTask
        from src.tasks.GoldYoukaiTask import GoldYoukaiTask
        from src.tasks.SoulZonesTask import SoulZonesTask

        self.assertTrue(issubclass(AwakeTask, BaseTeamDungeonTask))
        self.assertTrue(issubclass(SoulZonesTask, BaseTeamDungeonTask))
        self.assertTrue(issubclass(GoldYoukaiTask, BaseYoukaiTask))
        self.assertTrue(issubclass(ExperienceYoukaiTask, BaseYoukaiTask))


@_requires_ok
class FlowchartTest(unittest.TestCase):
    """所有声明了 FLOW_CHART 的任务都必须能通过 DSL 归一化并完整渲染。"""

    def test_all_task_flowcharts_render(self):
        # 离屏平台渲染：不弹窗口、不依赖显示器；Qt 需在首次创建应用前设定
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
        from src.ui.flow_dsl import normalize
        from src.ui.flowchart import render_flow_png

        checked = 0
        with tempfile.TemporaryDirectory(prefix='omj_flow_test_') as tmp:
            for module_name, class_name in (config["onetime_tasks"]
                                            + config["trigger_tasks"]):
                module = __import__(module_name, fromlist=[class_name])
                cls = getattr(module, class_name)
                chart = vars(cls).get("FLOW_CHART")
                if chart is None:
                    continue
                with self.subTest(task=class_name):
                    nodes = normalize(chart)
                    self.assertGreater(len(nodes), 0)
                    ok, height = render_flow_png(
                        chart, os.path.join(tmp, f'{class_name}.png'),
                        readme=vars(cls).get("README") or '',
                        tables=vars(cls).get("FLOW_TABLES"))
                    self.assertTrue(ok, f"{class_name} 流程图导出失败")
                    self.assertGreater(height, 0, f"{class_name} 渲染高度异常")
                    checked += 1
        self.assertGreater(checked, 0)


@_requires_ok
class MigrationAndBootstrapTest(unittest.TestCase):
    """旧配置迁移与启动装配入口验证。"""

    def test_legacy_task_name_migration(self):
        from src.globals import ALL_TASK_NAMES, TASK_MAP, migrate_legacy_task_names

        sample = {
            "schedules": {
                "日常-战斗-个人突破": {"enabled": True},
                "日常-逢魔之时": {"enabled": True},
                "战斗-魂土": {"enabled": False},
            },
            "list": ["日常-战斗-个人突破", "日常-逢魔之时", "战斗-魂土"],
        }
        migrated = migrate_legacy_task_names(sample)
        self.assertIn("日常-战斗-个人、寮突破", migrated["schedules"])
        self.assertNotIn("日常-战斗-个人突破", migrated["schedules"])
        self.assertNotIn("日常-逢魔之时", migrated["schedules"])
        self.assertIn("战斗-八岐大蛇", migrated["schedules"])
        self.assertNotIn("战斗-魂土", migrated["schedules"])
        self.assertEqual(migrated["list"], ["日常-战斗-个人、寮突破", "战斗-八岐大蛇"])
        # 改名映射里的旧名仍要能查到任务（运行时兼容），但不进规范名列表
        self.assertIs(TASK_MAP.get("战斗-魂土"), TASK_MAP.get("战斗-八岐大蛇"))
        self.assertNotIn("战斗-魂土", ALL_TASK_NAMES)
        for name in ALL_TASK_NAMES:
            self.assertIn(name, TASK_MAP)

    def test_packed_task_config_migration(self):
        from src.globals import _migrate_task_config

        # 伪装人类打包串 "开关,下限,上限" → 三个独立键
        data = {"Humanize": "0,15,40", "AttackNumber": 3}
        self.assertTrue(_migrate_task_config(data, "DuelTask.json"))
        self.assertEqual(data["Humanize Enable"], False)
        self.assertEqual(data["Humanize Min"], 15)
        self.assertEqual(data["Humanize Max"], 40)
        self.assertNotIn("Humanize", data)
        self.assertEqual(data["AttackNumber"], 3)

        # 序号换队方案整体下线：旧键（含同名不同型的 "组,队" 字符串）直接移除
        data = {"Preset Team": "2,3", "Preset Group": 2, "Lock Team Enable": True,
                "RealmRaid_Team": "", "Team Name": "一阵"}
        self.assertTrue(_migrate_task_config(data, "GoryouRealmTask.json"))
        self.assertNotIn("Preset Team", data)
        self.assertNotIn("Preset Group", data)
        self.assertNotIn("Lock Team Enable", data)
        self.assertNotIn("RealmRaid_Team", data)
        self.assertEqual(data["Team Name"], "一阵")

        # 超鬼王 6 段票数字符串 → 整数列表；活动爬塔的同名 int 键不动
        data = {"ApTickets": "1,2,3"}
        self.assertTrue(_migrate_task_config(data, "UberBossTask.json"))
        self.assertEqual(data["Ap Tickets"], [1, 2, 3, 0, 0, 0])
        self.assertNotIn("ApTickets", data)
        data = {"ApTickets": 7}
        self.assertFalse(_migrate_task_config(data, "GameEventsBattleTask.json"))
        self.assertEqual(data["ApTickets"], 7)

        # 幂等：无旧键的文件不动
        data = {"Humanize Enable": True, "Team Name": "一阵"}
        self.assertFalse(_migrate_task_config(data, "SoulZonesTask.json"))
        self.assertEqual(data, {"Humanize Enable": True, "Team Name": "一阵"})

        # 狭间旧全局《低血量延后》拆成三类各自的阈值：旧发布默认值（30/40）跟随改「自动」
        #（每类按模式推导更优阈值，配置档案同改），自定义过的数值就近取 5% 档保留，
        # 0=关闭原样保留。 AbyssShadowsTask.json 还会走顺序迁移（补顺序版本键），
        # 因此只断言阈值键的值，不断言整体 changed。
        for value, want in ((30, "自动"), (40, "自动"), (0, "0"), (35, "35"), (33, "35"),
                            (100, "100"), ("abc", "自动")):
            with self.subTest(value=value):
                data = {"Low HP Skip": value}
                _migrate_task_config(data, "AbyssShadowsTask.json")
                self.assertEqual([data[k] for k in ("Elite Low HP Skip", "General Low HP Skip",
                                                    "Boss Low HP Skip")], [want] * 3)
                self.assertNotIn("Low HP Skip", data)
        data = {"Low HP Skip": 30, "_abyss_order_version": 1,
                "Region Order": "1,2,3,4", "Challenge Order": "3,2,1"}
        self.assertTrue(_migrate_task_config(data, "AbyssShadowsTask.json"))
        self.assertEqual(data["Elite Low HP Skip"], "自动")
        # 配置档案（is_profile=True 跳过顺序迁移）同样迁移
        data = {"Low HP Skip": 30}
        self.assertTrue(_migrate_task_config(data, "AbyssShadowsTask.json", is_profile=True))
        self.assertEqual(data["Elite Low HP Skip"], "自动")

        # 狭间旧版全局《成绩模式》拆成三类各自的模式（配置档案同改）：旧值套用到三个新键，
        # 旧键移除；迁移后各自改过也不再被覆盖（幂等）。
        data = {"Score Mode": "限时打满"}
        _migrate_task_config(data, "AbyssShadowsTask.json")
        self.assertEqual((data["Elite Mode"], data["General Mode"], data["Boss Mode"]),
                         ("限时打满", "限时打满", "限时打满"))
        self.assertNotIn("Score Mode", data)
        self.assertFalse(_migrate_task_config(data, "AbyssShadowsTask.json"))
        data["Elite Mode"] = "摸一下"
        self.assertFalse(_migrate_task_config(data, "AbyssShadowsTask.json"))
        self.assertEqual(data["Elite Mode"], "摸一下")
        data = {"Score Mode": "自定义成绩", "Elite Score": 300}
        self.assertTrue(_migrate_task_config(data, "AbyssShadowsTask.json", is_profile=True))
        self.assertEqual((data["Elite Mode"], data["Elite Score"]), ("自定义成绩", 300))
        self.assertNotIn("Score Mode", data)

        # 狭间首轮选怪旧默认《按卡位》跟随改为《区内优先高血量》（血量比较只在区内，
        # 不跨区跑腿）；显式改过选怪方式的存档不动
        data = {"Target Selection": "按卡位"}
        _migrate_task_config(data, "AbyssShadowsTask.json")
        self.assertEqual(data["Target Selection"], "区内优先高血量")
        data = {"Target Selection": "跨区优先高血量"}
        _migrate_task_config(data, "AbyssShadowsTask.json")
        self.assertEqual(data["Target Selection"], "跨区优先高血量")

    def test_idle_home_anchor(self):
        """主页摸鱼锚点：首触只排期不摸鱼、到期消费一次、临近收尾不摸鱼、重入保护、队员禁用。"""
        stub = _stub_executor()
        from src.tasks.BaseBattleTask import BaseBattleTask

        t = BaseBattleTask(stub, None)
        t.config = {"Humanize Enable": True, "Humanize Min": 10, "Humanize Max": 25,
                    "UserStatus": "单人"}
        t._humanize_reset()
        calls = []
        # 门控（时钟/收尾临近/主页可见）留在真 idle_humanize 里，只 mock 动作与收尾层
        t._home_visible = lambda *a, **k: True
        t._endgame_near = lambda: False
        t.IDLE_ACTIONS = ('chat',)
        t._idle_chat = lambda: calls.append('chat') or 'ok'
        t._idle_recover = lambda: None

        # 首次到锚点：仅排期时钟，不摸鱼
        t.idle_at_home_anchor()
        self.assertEqual(calls, [])
        self.assertIsNotNone(t._idle_next_at)

        # 时钟到期：消费一次并重新排期
        t._idle_next_at = 0
        t.idle_at_home_anchor()
        self.assertEqual(calls, ['chat'])
        self.assertGreater(t._idle_next_at, 0)

        # 临近收尾：到期也不开新摸鱼，且不消费额度
        t._idle_next_at = 0
        calls.clear()
        t._endgame_near = lambda: True
        t.idle_at_home_anchor()
        self.assertEqual(calls, [])
        self.assertEqual(t._idle_next_at, 0)
        t._endgame_near = lambda: False

        # 重入保护：摸鱼进行中（_idle_in_progress）不二次触发
        t._idle_next_at = 0
        t._idle_in_progress = True
        t.idle_at_home_anchor()
        self.assertEqual(calls, [])
        self.assertEqual(t._idle_next_at, 0)   # 未消费额度
        t._idle_in_progress = False

        # 多人玩法：锚点恒不触发
        t.config["UserStatus"] = "队员"
        t.idle_at_home_anchor()
        self.assertEqual(calls, [])

    def test_humanize_gap_reads_typed_config(self):
        stub = _stub_executor()
        from src.tasks.BaseBattleTask import BaseBattleTask

        t = BaseBattleTask(stub, None)
        t.config = {"Humanize Enable": True, "Humanize Min": 10, "Humanize Max": 25}
        self.assertEqual(t._humanize_gap_minutes(), (10, 25))
        t.config["Humanize Enable"] = False
        self.assertIsNone(t._humanize_gap_minutes())
        t.config["Humanize Enable"] = True
        t.config["Humanize Min"] = 30
        t.config["Humanize Max"] = 20          # 上下限颠倒时自动交换
        self.assertEqual(t._humanize_gap_minutes(), (20, 30))

    def test_preset_resolution_is_name_based(self):
        stub = _stub_executor()
        from src.tasks.BaseBattleTask import BaseBattleTask

        t = BaseBattleTask(stub, None)
        t.config = {"Team Name": "  一阵 ", "Preset Enable": True}
        self.assertEqual(t._resolve_preset(), ("name", "一阵"))
        t.config["Team Name"] = ""
        self.assertIsNone(t._resolve_preset())
        self.assertFalse(hasattr(t, "_parse_preset"))   # 编号制解析已删除

    def test_preset_paths_are_split_by_scenario(self):
        """预设应用双路径契约：式神录御魂 API 在基类；战斗内弹窗换队 API 整体删除。"""
        stub = _stub_executor()
        from src.tasks.BaseBattleTask import BaseBattleTask

        t = BaseBattleTask(stub, None)
        for method in ("_apply_preset_souls", "_shikigami_apply_souls", "switch_team_by_page_panel"):
            self.assertTrue(callable(getattr(t, method, None)), f"缺少 {method}")
        for gone in ("switch_team_on_prep", "apply_preset_on_prep", "_preset_pending",
                     "switch_task_preset", "SwitchSoul_by_name", "switch_preset_team"):
            self.assertFalse(hasattr(t, gone), f"{gone} 应已删除")

        # 空名=不换队跳过）；开关关闭返回 False 是
        # 调用方先判开关的历史口径（现有调用点都在开关门禁内）
        t.config = {"Preset Enable": True, "Team Name": ""}
        t.soul_calls = []
        t._shikigami_apply_souls = lambda name, group="": t.soul_calls.append(name) or True
        self.assertTrue(t._apply_preset_souls())   # 空名跳过：不进式神录
        self.assertEqual(t.soul_calls, [])
        t.config["Preset Enable"] = False
        t.config["Team Name"] = "一阵"
        self.assertFalse(t._apply_preset_souls())

    def test_ocr_calls_use_supported_kwargs(self):
        """self.ocr() 只支持框架签名 kwargs（无 raise_if_not_found/time_out，只有 wait_ocr 有）。

        突破页预设换队的 panel_open 曾误传 raise_if_not_found，运行到即 TypeError
        直接终止任务（实机踩雷）；本守卫静态扫描全 src 防复发。"""
        import re
        src_dir = os.path.join(REPO_ROOT, "src")
        call_re = re.compile(r"self\.ocr\((?:[^()]|\([^()]*\))*?\)")
        bad = []
        for root, _dirs, files in os.walk(src_dir):
            for fn in files:
                if not fn.endswith(".py"):
                    continue
                path = os.path.join(root, fn)
                with open(path, encoding="utf-8") as f:
                    text = f.read()
                for m in call_re.finditer(text):
                    if "raise_if_not_found" in m.group(0) or "time_out" in m.group(0):
                        line = text[:m.start()].count("\n") + 1
                        bad.append(f"{os.path.relpath(path, REPO_ROOT)}:{line}")
        self.assertEqual(bad, [], f"self.ocr() 传了不支持的参数: {bad}")

    def test_preset_config_ownership_matches_scenario(self):
        """预设配置归属契约：面板类与式神录御魂类任务都含分组键（起御魂应用也按分组定位），不换队任务无预设键。"""
        from src.tasks.AreaBossTask import AreaBossTask
        from src.tasks.AwakeTask import AwakeTask
        from src.tasks.BondlingTask import BondlingTask
        from src.tasks.DuelTask import DuelTask
        from src.tasks.ExperienceYoukaiTask import ExperienceYoukaiTask
        from src.tasks.ExplorationTask import ExplorationTask
        from src.tasks.ExploreRaidLoopTask import ExploreRaidLoopTask
        from src.tasks.GameEventsBattleTask import GameEventsBattleTask
        from src.tasks.GateTask import GateTask
        from src.tasks.GoldYoukaiTask import GoldYoukaiTask
        from src.tasks.GoryouRealmTask import GoryouRealmTask
        from src.tasks.HeroTask import HeroTask
        from src.tasks.HuntTask import HuntTask
        from src.tasks.RealmRaidTask import RealmRaidTask
        from src.tasks.SecretTask import SecretTask
        from src.tasks.ShardChallengeTask import ShardChallengeTask
        from src.tasks.SoulZonesTask import SoulZonesTask
        from src.tasks.UberBossTask import UberBossTask
        from src.tasks.WantedQuestsTask import WantedQuestsTask

        def keys(t):
            return set(t.default_config)

        # 不换队的任务：不出现任何预设配置
        for cls in (ExplorationTask,):
            t = cls(_stub_executor(), None)
            for key in ("Preset Enable", "Team Name", "Group Name"):
                self.assertNotIn(key, keys(t), f"{cls.__name__} 不应声明 {key}")

        # 页面「队伍预设」面板类（已接入）：开关 + 队伍名 + 分组名
        panel_tasks = (AreaBossTask, GoryouRealmTask, HeroTask, HuntTask, WantedQuestsTask,
                       AwakeTask, SoulZonesTask, RealmRaidTask, BondlingTask, ExploreRaidLoopTask,
                       GateTask, ShardChallengeTask)
        for cls in panel_tasks:
            t = cls(_stub_executor(), None)
            for key in ("Preset Enable", "Team Name", "Group Name"):
                self.assertIn(key, keys(t), f"{cls.__name__} 缺少 {key}")
                self.assertIn(key, t.config_description, f"{cls.__name__} 缺少 {key} 描述")

        # 面板未接入的 pending 任务：只保留开关供诚实告警，队伍名/分组名不上界面
        for cls in (UberBossTask,):
            t = cls(_stub_executor(), None)
            self.assertIn("Preset Enable", keys(t), f"{cls.__name__} 缺少 Preset Enable")
            for key in ("Team Name", "Group Name"):
                self.assertNotIn(key, keys(t), f"{cls.__name__} 未接入不应声明 {key}")
                self.assertNotIn(key, t.config_description, f"{cls.__name__} 未接入不应声明 {key} 描述")

        # 式神录御魂类：开关 + 队伍名 + 分组名（御魂应用也按分组名定位，
        # 跨分组自动搜索已删除；石距此前裁掉的 Group Name 一并恢复）
        from src.tasks.SekijiTask import SekijiTask
        souls_tasks = (DuelTask, GoldYoukaiTask, ExperienceYoukaiTask, SekijiTask)
        for cls in souls_tasks:
            t = cls(_stub_executor(), None)
            for key in ("Preset Enable", "Team Name", "Group Name"):
                self.assertIn(key, keys(t), f"{cls.__name__} 缺少 {key}")
                self.assertIn(key, t.config_description, f"{cls.__name__} 缺少 {key} 描述")

        # 年兽/真蛇（同基类链 A 类）：分组名恢复保留——_apply_preset_souls 统一消费
        # Group Name 与队伍名配套定位分组。真蛇预设开关是御魂语义自有键（无换队入口）
        from src.tasks.NianBeastTask import NianBeastTask
        from src.tasks.TrueOrochiTask import TrueOrochiTask
        t = NianBeastTask(_stub_executor(), None)
        for key in ("Preset Enable", "Team Name", "Group Name"):
            self.assertIn(key, keys(t), f"NianBeastTask 缺少 {key}")
            self.assertIn(key, t.config_description, f"NianBeastTask 缺少 {key} 描述")
        t = TrueOrochiTask(_stub_executor(), None)
        for key in ("Preset Souls Enable", "Team Name", "Group Name"):
            self.assertIn(key, keys(t), f"TrueOrochiTask 缺少 {key}")
            self.assertIn(key, t.config_description, f"TrueOrochiTask 缺少 {key} 描述")
        self.assertNotIn("Preset Enable", keys(t))

        # 多人恒禁用玩法：Humanize 三键全裁（TEAM_SESSION=True 下 Enable 零效果）
        for cls in (SekijiTask, NianBeastTask):
            t = cls(_stub_executor(), None)
            for key in ("Humanize Enable", "Humanize Min", "Humanize Max"):
                self.assertNotIn(key, keys(t), f"{cls.__name__} 不应声明 {key}")

        # 秘闻竞速（混合类）：式神录套御魂 + 首场准备页面板换式神（分组名两路共用）
        t = SecretTask(_stub_executor(), None)
        for key in ("Preset Enable", "Team Name", "Group Name"):
            self.assertIn(key, keys(t), f"SecretTask 缺少 {key}")
            self.assertIn(key, t.config_description, f"SecretTask 缺少 {key} 描述")

        # 悬赏秘闻专属键（与碎片面板的 Team/Group 相互独立）
        t = WantedQuestsTask(_stub_executor(), None)
        for key in ("Secret Team Name", "Secret Group Name"):
            self.assertIn(key, keys(t), f"WantedQuestsTask 缺少 {key}")
            self.assertIn(key, t.config_description, f"WantedQuestsTask 缺少 {key} 描述")

        # 活动爬塔（罪狱试炼单副本）：页内「队伍预设」分组名+队伍名+预设换队开关
        # （开关+空名双门统一，默认 True 保留历史「填名即换队」行为）
        t = GameEventsBattleTask(_stub_executor(), None)
        self.assertIn("Team Name", keys(t))
        self.assertIn("Group Name", keys(t))
        self.assertIn("Preset Enable", keys(t))
        self.assertIn("Preset Enable", t.config_description)
        self.assertNotIn("Relic Team", keys(t))
        self.assertNotIn("Instant Team", keys(t))
        self.assertNotIn("ApMode", keys(t))
        self.assertNotIn("GeneralClimb", keys(t))
        self.assertNotIn("IsOcr", keys(t))
        self.assertNotIn("GeneralTickets", keys(t))
        self.assertNotIn("ApTickets", keys(t))

    def test_findmode_declared_only_by_invite_tasks(self):
        """邀请好友的查找页签只由有邀请流程的任务声明。"""
        from src.tasks.AwakeTask import AwakeTask
        from src.tasks.ExplorationTask import ExplorationTask
        from src.tasks.GoldYoukaiTask import GoldYoukaiTask
        from src.tasks.GoryouRealmTask import GoryouRealmTask
        from src.tasks.HeroTask import HeroTask
        from src.tasks.HuntTask import HuntTask

        for cls in (GoldYoukaiTask, AwakeTask, ExplorationTask):
            t = cls(_stub_executor(), None)
            self.assertIn("FindMode", t.default_config, f"{cls.__name__} 缺少 FindMode")
            self.assertIn("Friend 1 Tab", t.default_config, f"{cls.__name__} 缺少好友所在页签")
            self.assertEqual(t.config_type["FindMode"]["type"], "drop_down", f"{cls.__name__} 的 FindMode 应为下拉框")
        for cls in (GoryouRealmTask, HeroTask, HuntTask):
            t = cls(_stub_executor(), None)
            self.assertNotIn("FindMode", t.default_config,
                             f"{cls.__name__} 无邀请流程不应声明 FindMode")
            self.assertNotIn("Friend 1 Tab", t.default_config,
                             f"{cls.__name__} 无邀请流程不应声明好友所在页签")

    def test_hunt_battletime_covers_four_minutes_and_settlement(self):
        from src.tasks.HuntTask import HuntTask

        t = HuntTask(_stub_executor(), None)
        self.assertEqual(t.default_config["BattleTime"], 270)
        self.assertGreater(t.config_type["BattleTime"]["min"], 240)
        self.assertIn("4 分钟", t.config_description["BattleTime"])

    def test_bootstrap_ui_patch_entrypoints(self):
        import src.bootstrap  # noqa: F401
        from src.ui.diagnosis_patch import install_diagnosis_patch
        from src.ui.favorite_patch import install_favorite_patch
        from src.ui.flow_patch import install_flow_patch
        from src.ui.log_patch import install_log_patches
        from src.ui.profile_patch import install_profile_patch
        from src.ui.screenshot_patch import install_screenshot_retention_patch
        from src.ui.spinbox_patch import install_spinbox_patch

        for fn in (install_spinbox_patch, install_profile_patch, install_favorite_patch,
                   install_flow_patch, install_log_patches, install_diagnosis_patch,
                   install_screenshot_retention_patch):
            self.assertTrue(callable(fn))


@_requires_ok
class VerifyTasksTest(unittest.TestCase):
    """验证任务包与兼容层的一致性。"""

    def setUp(self):
        import json
        self._json = json
        self._tmp = tempfile.TemporaryDirectory()
        from ok.util import config as ok_config
        self._ok_config = ok_config
        self._old_folder = ok_config.Config.config_folder
        ok_config.Config.config_folder = self._tmp.name

    def tearDown(self):
        self._ok_config.Config.config_folder = self._old_folder
        self._tmp.cleanup()

    def _write(self, fname, content):
        import os
        path = os.path.join(self._tmp.name, fname)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        return path

    def _run_one(self, cls):
        """实例化并直接跑 verify()，抓取验证期间的框架日志供断言明细文案。"""
        t = cls(_stub_executor(), None)
        with self.assertLogs("ok", level="INFO") as cm:
            ok = bool(t.verify())
        return t, ok, "\n".join(cm.output)

    def test_verify_package_and_compat_export_match(self):
        from src.tasks import VerifyTasks
        from src.tasks import verify

        self.assertEqual(VerifyTasks.VERIFY_CLASSES, verify.VERIFY_CLASSES)
        self.assertGreater(len(verify.VERIFY_CLASSES), 0)
        for cls in verify.VERIFY_CLASSES:
            self.assertIs(getattr(VerifyTasks, cls.__name__), cls)

    def test_verify_titles_unique(self):
        from src.tasks.verify import VERIFY_CLASSES
        names = [cls.__name__ for cls in VERIFY_CLASSES]
        self.assertEqual(len(names), len(set(names)),
                         "VERIFY_CLASSES 存在重复类名")
        titles = [cls.TITLE for cls in VERIFY_CLASSES]
        self.assertEqual(len(titles), len(set(titles)),
                         "VERIFY_CLASSES 存在重复 TITLE（BY_TITLE 按名索引会被后者遮蔽）")

    def test_verify_unsafe_items_declared(self):
        """消耗资源项必须显式声明退出全量自检（IN_ALL=False）并给出首次确认提示（ALERT）。

        双门槛（SAFE and IN_ALL）之外再卡声明完整性：SAFE=False 却留在 IN_ALL 里只能靠
        VerifyAll 的过滤兜底，一旦遗漏就会在全量自检里消耗用户资源。"""
        from src.tasks.verify import RUNNABLE
        for cls in RUNNABLE:
            if not cls.SAFE:
                self.assertFalse(cls.IN_ALL,
                                 f"{cls.__name__} SAFE=False 却未显式声明 IN_ALL=False")
                self.assertTrue(cls.ALERT, f"{cls.__name__} SAFE=False 却没有 ALERT 首次确认提示")

    def test_verify_batch_config_health(self):
        """批次自检：损坏/缺失文件、重名批次、空子批次引用、间接互套环（提案 B）。"""
        import os
        from src import batch_model as bm
        from src.tasks.verify import VerifyBatchConfig
        folder = self._tmp.name

        # 文件缺失：通过且不落盘
        _, ok, _ = self._run_one(VerifyBatchConfig)
        self.assertTrue(ok)
        self.assertFalse(os.path.exists(bm.batch_file(folder)))

        # 损坏 JSON：失败并给出拒写保护指引
        self._write("batch.json", "{broken")
        _, ok, log = self._run_one(VerifyBatchConfig)
        self.assertFalse(ok)
        self.assertIn("拒写", log)

        # 重名批次 + 空子批次引用 + 间接环 A→B→A：全部失败
        self._write("batch.json", self._json.dumps({
            "version": 1,
            "batches": [
                {"id": "b1", "name": "日常批", "items": [{"task": "一键多任务", "profile": "空批"}]},
                {"id": "b2", "name": "空批", "items": []},
                {"id": "b3", "name": "环A", "items": [{"task": "一键多任务", "profile": "环B"}]},
                {"id": "b4", "name": "环B", "items": [{"task": "一键多任务", "profile": "环A"}]},
                {"id": "b5", "name": "未命名批次", "items": []},
                {"id": "b6", "name": "未命名批次", "items": []},
                {"id": "b7", "name": "   ", "items": []},
            ]}, ensure_ascii=False))
        _, ok, log = self._run_one(VerifyBatchConfig)
        self.assertFalse(ok)
        self.assertIn("同名批次", log)
        self.assertIn("为空", log)
        self.assertIn("互套成环", log)
        self.assertIn("名称为空", log)

        # 健康批次：通过（整表重置，避免带上前面阶段的问题批次）
        bm.save_batches({"version": 1, "batches": [
            {"id": "b1", "name": "健康批", "items": [{"task": "日常-签到", "profile": ""}]}]},
            config_folder=folder)
        _, ok, _ = self._run_one(VerifyBatchConfig)
        self.assertTrue(ok)

    def test_verify_schedule_config_cross_check(self):
        """调度自检：损坏/缺失文件、挂批次空档案、引用不存在批次（提案 C）。"""
        import os
        from src import batch_model as bm
        from src import scheduler_model as sm
        from src.tasks.verify import VerifyScheduleConfig
        folder = self._tmp.name

        # 文件缺失：通过且不落盘
        _, ok, _ = self._run_one(VerifyScheduleConfig)
        self.assertTrue(ok)
        self.assertFalse(os.path.exists(sm.schedule_file(folder)))

        # 损坏 JSON：失败
        self._write("schedule.json", "{oops")
        _, ok, _ = self._run_one(VerifyScheduleConfig)
        self.assertFalse(ok)

        # 调度行挂一键多任务：未选批次 / 引用不存在批次 / 引用空批次 → 全部失败
        bm.save_batches({"version": 1, "batches": [
            {"id": "b1", "name": "好批", "items": [{"task": "日常-签到", "profile": ""}]},
            {"id": "b2", "name": "空批", "items": []}]}, config_folder=folder)

        def sched_row(rid, profile):
            return {"id": rid, "task": "一键多任务", "enabled": True, "cron": "0 8 * * *",
                    "priority": 20, "profile": profile, "last_run": "", "next_run": "",
                    "last_status": "", "last_message": ""}

        sm.save_schedule({"version": 2, "plans": [{"id": "p1", "name": "方案", "rows": [
            sched_row("r1", ""),
            sched_row("r2", "不存在的批"),
            sched_row("r3", "空批"),
            sched_row("r4", "好批"),
        ]}], "active_id": "p1"}, config_folder=folder)
        _, ok, log = self._run_one(VerifyScheduleConfig)
        self.assertFalse(ok)
        self.assertIn("未指定要运行的批次", log)
        self.assertIn("不存在", log)
        self.assertIn("为空", log)

        # 只留健康行：通过
        sm.save_schedule({"version": 2, "plans": [{"id": "p1", "name": "方案", "rows": [
            sched_row("r4", "好批")]}], "active_id": "p1"}, config_folder=folder)
        _, ok, _ = self._run_one(VerifyScheduleConfig)
        self.assertTrue(ok)

    def test_verify_profiles_integrity(self):
        """档案体系自检：孤儿批次目录 / 改名遗留目录 / 非法档案名 / 损坏 JSON（提案 A）。"""
        import os
        from src.task_profiles import task_profiles_dir
        from src.tasks.verify import VerifyProfilesIntegrity
        folder = self._tmp.name

        # 干净目录：通过且不创建任何文件
        _, ok, _ = self._run_one(VerifyProfilesIntegrity)
        self.assertTrue(ok)
        self.assertEqual(os.listdir(folder), [])

        # 孤儿批次档案目录 + 改名遗留目录 + 非法名 + 损坏 JSON：全部失败
        orphan = task_profiles_dir("一键多任务", folder)
        os.makedirs(orphan, exist_ok=True)
        self._write(os.path.join(orphan, "旧档.json"), "{}")
        renamed = task_profiles_dir("战斗-魂土", folder)
        os.makedirs(renamed, exist_ok=True)
        self._write(os.path.join(renamed, "a.json"), "{}")
        bad_dir = task_profiles_dir("日常-签到", folder)
        os.makedirs(bad_dir, exist_ok=True)
        self._write(os.path.join(bad_dir, "a+b.json"), "{}")
        self._write(os.path.join(bad_dir, "坏档.json"), "{broken")
        _, ok, log = self._run_one(VerifyProfilesIntegrity)
        self.assertFalse(ok)
        self.assertIn("旧版键值档案目录", log)
        self.assertIn("已更名任务", log)
        self.assertIn("档案名不合法", log)
        self.assertIn("JSON 损坏", log)

    def test_verify_configs_health(self):
        """配置文件完整性自检：坏 JSON 必报；残留 tmp 只提示不判失败（提案 D）。"""
        from src.tasks.verify import VerifyConfigsHealth
        _, ok, _ = self._run_one(VerifyConfigsHealth)
        self.assertTrue(ok)   # 目录不存在也通过
        self._write("SoulZonesTask.json", "[]")           # 不是 JSON 对象 → 失败
        self._write("schedule.abc.tmp", "{}")             # 残留临时文件 → 仅日志提示
        _, ok, log = self._run_one(VerifyConfigsHealth)
        self.assertFalse(ok)
        self.assertIn("SoulZonesTask.json", log)
        self.assertIn("残留原子写临时文件", log)


if __name__ == "__main__":
    unittest.main()
