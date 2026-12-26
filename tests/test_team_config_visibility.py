"""组队身份、队伍预设与探索突破轮换的设置和执行条件。"""
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tests._support import OK_AVAILABLE, requires_ok

if OK_AVAILABLE:
    from src.task_settings import settings_visibility
    from src.tasks.AwakeTask import AwakeTask
    from src.tasks.ExperienceYoukaiTask import ExperienceYoukaiTask
    from src.tasks.ExplorationTask import ExplorationTask
    from src.tasks.ExploreRaidLoopTask import ExploreRaidLoopTask
    from src.tasks.GoldYoukaiTask import GoldYoukaiTask
    from src.tasks.NianBeastTask import NianBeastTask
    from src.tasks.SekijiTask import SekijiTask
    from src.tasks.SougenbiTask import SougenbiTask
    from src.tasks.SoulZonesTask import SoulZonesTask
    from src.tasks.TrueOrochiTask import TrueOrochiTask


@requires_ok
class TeamSettingsTest(unittest.TestCase):
    def task(self, cls, **values):
        task = cls(SimpleNamespace(scene=None), None)
        task.config = {**task.default_config, **values}
        task.log_info = Mock()
        return task

    def test_invitation_solo_rest_and_awakening_layer_follow_role(self):
        for cls in (AwakeTask, SoulZonesTask, TrueOrochiTask, GoldYoukaiTask, ExperienceYoukaiTask,
                    SekijiTask, ExplorationTask):
            task = self.task(cls)
            visible = settings_visibility(task.config, task.config_type)
            for role in task.config_type["UserStatus"]["options"]:
                with self.subTest(task=cls.__name__, role=role):
                    task.config["UserStatus"] = role
                    for friend in ("Friend 1", "Friend 2"):
                        if friend in task.default_config:
                            task.config[friend] = " "
                            self.assertEqual(visible(friend), role == "队长")
                            self.assertFalse(visible(f"{friend} Tab"))
                    self.assertFalse(visible("FindMode"))
                    name_key = "Friend 2" if "Friend 2" in task.config else "Friend 1"
                    task.config[name_key] = " 好友[1] "
                    self.assertEqual(visible("FindMode"), role == "队长")
                    self.assertEqual(visible(f"{name_key} Tab"), role == "队长")
                    other = "Friend 1" if name_key == "Friend 2" else None
                    if other:
                        self.assertFalse(visible(f"{other} Tab"))
                    if role != "公开组队":   # 公开组队等任意路人，不按好友名单等待/邀请
                        self.assertEqual(task._invite_targets(), ["好友[1]"])
                    if "Humanize Enable" in task.config:
                        self.assertEqual(visible("Humanize Enable"), role == "单人")
                        self.assertEqual(visible("Humanize Min"), role == "单人")
                    self.assertTrue(visible("Buff Enable"))
                    if cls is AwakeTask:
                        for key in ("Awake", "Awake Zones"):
                            self.assertEqual(visible(key), role != "队员")
        task = self.task(NianBeastTask)
        self.assertTrue(settings_visibility(task.config, task.config_type)("Match Wait"))
        for key in ("UserStatus", "Friend 1", "Friend 2", "FindMode", "Friend 1 Tab", "Friend 2 Tab",
                    "Humanize Enable", "Team Wait", "Default Invite"):
            self.assertNotIn(key, task.default_config)
            self.assertNotIn(key, task.config_type)
        task = self.task(ExplorationTask)
        self.assertFalse(settings_visibility(task.config, task.config_type)("翻页上限"))

    def test_each_friend_has_a_tab_dropdown_right_after_their_name(self):
        """邀请好友的三类任务里，每位好友的所在页签是紧跟名字的下拉框（自动/好友/跨区/寮友）；
        「寻找队友模式」都是下拉框，没单独指定页签的好友按它先搜。不邀请好友的任务两个键都不留。"""
        for cls in (SoulZonesTask, AwakeTask, SekijiTask, TrueOrochiTask, GoldYoukaiTask, ExperienceYoukaiTask,
                    ExplorationTask):
            with self.subTest(task=cls.__name__):
                task = self.task(cls)
                keys = list(task.default_config)
                tabs = [key for key in keys if key.endswith(" Tab")]
                self.assertEqual(tabs, ["Friend 1 Tab"] + (["Friend 2 Tab"] if "Friend 2" in keys else []))
                for tab in tabs:
                    self.assertEqual(keys[keys.index(tab.removesuffix(" Tab")) + 1], tab)
                    self.assertEqual(task.default_config[tab], "自动")
                    spec = task.config_type[tab]
                    self.assertEqual((spec["type"], spec["options"]), ("drop_down", ["自动", "好友", "跨区", "寮友"]))
                    self.assertEqual(spec["show_when"][0], (tab.removesuffix(" Tab"),))
                    self.assertEqual(task.config_description[tab], task.FRIEND_TAB_DESCRIPTION)
                    self.assertIn(tab, task.config_type["UserStatus"]["sub_configs"]["队长"])
                self.assertEqual(task.config_type["FindMode"]["type"], "drop_down")
                self.assertEqual(set(task.config_type["FindMode"]["options"]) - {"最近"}, set(task.FINDMODE_TABS))
        for cls in (NianBeastTask, SougenbiTask, ExploreRaidLoopTask):
            with self.subTest(task=cls.__name__):
                task = self.task(cls)
                for key in ("Friend 1 Tab", "Friend 2 Tab"):
                    for table in (task.default_config, task.config_description, task.config_type):
                        self.assertNotIn(key, table)
                self.assertFalse(task.default_config.keys() & {"Friend 1", "Friend 2", "FindMode"})

    def test_friend_tab_dropdowns_follow_their_name_in_the_real_form(self):
        """真实配置表单：两位好友的「所在页签」是紧跟名字的下拉框，填了名字才显示，选了的值
        写回配置；换成队长以外的身份整组不显示。"""
        from ok.core import config_schema
        from ok.ui.qt.tasks import tasks_page
        from ok.util.config import Config
        from src.ui.task_settings_patch import install_task_settings_patch
        from tests.test_instances import _qapp

        app = _qapp()
        for module, key in ((tasks_page, "ConfigForm"), (config_schema, "config_visibility")):
            self.enterContext(patch.object(module, key, getattr(module, key)))
        install_task_settings_patch()
        task = self.task(SoulZonesTask)
        with TemporaryDirectory() as folder:
            config = Config("SoulZonesTask", task.default_config, folder=folder)
            form = tasks_page.ConfigForm(task, config, task.default_config, task.config_description, task.config_type)
            self.addCleanup(form.close)
            rows = form.config_widget_by_key
            order = list(rows)
            self.assertEqual(order[order.index("Friend 1"):order.index("FindMode") + 1],
                             ["Friend 1", "Friend 1 Tab", "Friend 2", "Friend 2 Tab", "FindMode"])
            rows["UserStatus"].combo_box.setCurrentText("队长")
            app.processEvents()
            for key in ("Friend 1", "Friend 2"):
                self.assertFalse(rows[key].isHidden(), key)
            for key in ("Friend 1 Tab", "Friend 2 Tab", "FindMode"):      # 没填名字：页签都先不露面
                self.assertTrue(rows[key].isHidden(), key)
            rows["Friend 1"].update_config("跨区好友")
            app.processEvents()
            self.assertFalse(rows["Friend 1 Tab"].isHidden())
            self.assertFalse(rows["FindMode"].isHidden())
            self.assertTrue(rows["Friend 2 Tab"].isHidden())
            tab = rows["Friend 1 Tab"].combo_box
            self.assertEqual([tab.itemText(i) for i in range(tab.count())], ["自动", "好友", "跨区", "寮友"])
            self.assertEqual([rows["FindMode"].combo_box.itemText(i) for i in range(rows["FindMode"].combo_box.count())],
                             ["最近", "好友", "跨区", "寮友"])
            tab.setCurrentText("跨区")
            app.processEvents()
            self.assertEqual(config["Friend 1 Tab"], "跨区")
            rows["UserStatus"].combo_box.setCurrentText("自动匹配")
            app.processEvents()
            for key in ("Friend 1", "Friend 1 Tab", "Friend 2", "Friend 2 Tab", "FindMode"):
                self.assertTrue(rows[key].isHidden(), key)

    def test_team_wait_and_default_invite_follow_the_roles_that_see_them(self):
        """「等好友时长」只属于填了好友的队长；「默认邀请」属于看得到该询问的身份：
        队长要填了好友才有邀请对象，队员（御魂的自动匹配同理）不填好友也看得到。"""
        task = self.task(SoulZonesTask)
        self.assertEqual(task.default_config["Team Wait"], 120)
        self.assertEqual((task.config_type["Team Wait"]["min"], task.config_type["Team Wait"]["max"]), (30, 240))
        self.assertEqual(task.default_config["Default Invite"], "勾选默认")
        self.assertEqual(task.config_type["Default Invite"]["options"], ["勾选默认", "每次询问"])
        visible = settings_visibility(task.config, task.config_type)
        self.assertIn("Team Wait", task.config_type["UserStatus"]["sub_configs"]["队长"])
        for role in task.config_type["UserStatus"]["options"]:
            with self.subTest(role=role):
                task.config.update(UserStatus=role, **{"Friend 1": "", "Friend 2": ""})
                self.assertFalse(visible("Team Wait"))
                self.assertEqual(visible("Default Invite"), role in ("队员", "自动匹配"))
                task.config["Friend 1"] = "好友[1]"
                self.assertEqual(visible("Team Wait"), role == "队长")
                self.assertEqual(visible("Default Invite"), role != "单人")
        for cls, prompted in ((AwakeTask, ("队长", "队员")), (TrueOrochiTask, ("队长", "队员")),
                              (SekijiTask, ("队长",))):
            with self.subTest(task=cls.__name__):
                task = self.task(cls)
                children = task.config_type["UserStatus"]["sub_configs"]
                self.assertEqual(tuple(r for r, keys in children.items() if "Default Invite" in keys), prompted)
                self.assertIn("Team Wait", children["队长"])
                visible = settings_visibility(task.config, task.config_type)
                task.config.update(UserStatus="队长", **{"Friend 1": ""})
                self.assertFalse(visible("Team Wait"))
                self.assertFalse(visible("Default Invite"))
        # 两项紧跟在邀请页签之后，四个组队副本口径一致
        for cls in (SoulZonesTask, AwakeTask, SekijiTask, TrueOrochiTask):
            keys = list(self.task(cls).default_config)
            at = keys.index("FindMode")
            self.assertEqual(keys[at:at + 3], ["FindMode", "Team Wait", "Default Invite"], cls.__name__)
        for cls in (NianBeastTask, SougenbiTask):
            task = self.task(cls)
            self.assertNotIn("Team Wait", task.default_config, cls.__name__)
            self.assertNotIn("Default Invite", task.default_config, cls.__name__)
        # 妖气：队长同样有「等好友时长」；每场重新建队，没有首场后的默认邀请询问
        for cls in (GoldYoukaiTask, ExperienceYoukaiTask):
            with self.subTest(task=cls.__name__):
                task = self.task(cls)
                visible = settings_visibility(task.config, task.config_type)
                self.assertNotIn("Default Invite", task.default_config)
                children = task.config_type["UserStatus"]["sub_configs"]
                self.assertEqual(tuple(r for r, keys in children.items() if "Team Wait" in keys), ("队长",))
                task.config.update(UserStatus="队长", **{"Friend 1": "", "Friend 2": ""})
                self.assertFalse(visible("Team Wait"))
                task.config["Friend 1"] = "好友[1]"
                self.assertTrue(visible("Team Wait"))
                keys = list(task.default_config)
                self.assertEqual(keys[keys.index("FindMode"):keys.index("FindMode") + 2], ["FindMode", "Team Wait"])

    def test_invitation_matches_nickname_literally_at_both_steps(self):
        task = self.task(ExperienceYoukaiTask)
        task.click_relative = Mock()
        task.box_of_screen = Mock()
        task.ocr = Mock(return_value=[])                 # 面板关着：页签标题读不到
        task.wait_click_ocr = Mock(return_value=True)
        task.wait_ocr = Mock(return_value=[Mock()])
        task.ocr_and_click = Mock(return_value=True)
        self.assertTrue(task._invite_one("队员[1]", (0.5, 0.5), (0, 0, 1, 1), "好友"))
        select = task.ocr_and_click.call_args.args[0]
        confirm = task.wait_ocr.call_args.kwargs["match"]
        for pattern in (select, confirm):
            self.assertTrue(pattern.fullmatch("队员[1]"))
            self.assertIsNone(pattern.fullmatch("队员1"))

    def test_soul_layer_and_preset_names_track_the_hot_form_and_disk(self):
        from ok.core import config_schema
        from ok.ui.qt.tasks import tasks_page
        from ok.util.config import Config
        from src.ui.task_settings_patch import install_task_settings_patch
        from tests.test_instances import _qapp

        app = _qapp()
        for module, key in ((tasks_page, "ConfigForm"), (config_schema, "config_visibility")):
            self.enterContext(patch.object(module, key, getattr(module, key)))
        install_task_settings_patch()
        task = self.task(SoulZonesTask)
        with TemporaryDirectory() as folder:
            config = Config("SoulZonesTask", task.default_config, folder=folder)
            form = tasks_page.ConfigForm(task, config, task.default_config, task.config_description, task.config_type)
            self.addCleanup(form.close)
            rows = form.config_widget_by_key
            rows["UserStatus"].combo_box.setCurrentText("单人")
            rows["Preset Enable"].switch_button.setChecked(True)
            for zone, key in task.VARIANT_TEAMS.items():
                rows["Soul Zones"].combo_box.setCurrentText(zone)
                rows[key].update_config("专用队")
                app.processEvents()
                self.assertFalse(rows[key].isHidden())
                self.assertTrue(rows["Team Name"].isHidden())
                self.assertFalse(rows["Group Name"].isHidden())
                self.assertFalse(rows["翻页上限"].isHidden())
                self.assertTrue(all(rows[other].isHidden() for other in task.VARIANT_TEAMS.values() if other != key))
            rows["UserStatus"].combo_box.setCurrentText("队员")
            for key in ("Soul Zones", *task.VARIANT_TEAMS.values(), "Group Name", "翻页上限"):
                self.assertTrue(rows[key].isHidden(), key)
            self.assertFalse(rows["Team Name"].isHidden())
            rows["Team Name"].update_config("通用队")
            self.assertFalse(rows["Group Name"].isHidden())
            rows["Preset Enable"].switch_button.setChecked(False)
            self.assertTrue(rows["Team Name"].isHidden())
            self.assertTrue(rows["Group Name"].isHidden())
            reopened = Config("SoulZonesTask", task.default_config, folder=folder)
            self.assertEqual(reopened["Team Name"], "通用队")
            self.assertTrue(all(reopened[key] == "专用队" for key in task.VARIANT_TEAMS.values()))

    def test_soul_solo_and_team_paths_consume_the_displayed_name(self):
        task = self.task(SoulZonesTask, **{"Preset Enable": True, "Group Name": " 分组 ",
                                          "Team Name": "通用队", "Moans Team": "专用队"})
        task.switch_team_by_page_panel = Mock(return_value=True)
        task._shikigami_apply_souls = Mock(return_value=True)
        for role in task.TEAM_ROLES:
            with self.subTest(role=role):
                task.config["UserStatus"] = role
                if role == "单人":
                    self.assertTrue(task._apply_alone_page_preset())
                    self.assertEqual(task.switch_team_by_page_panel.call_args.args[:2], ("专用队", "分组"))
                else:
                    self.assertTrue(task._apply_preset_souls())
                    task._shikigami_apply_souls.assert_called_with("通用队", "分组")

    def test_awake_tower_names_follow_the_selected_tower_in_the_real_form(self):
        """觉醒四个属性塔的专用队伍名与御魂各层同一套机制：只显示当前所选属性的那一行（单人且开了
        预设），填了之后通用队伍名让位；换成队长，层数照选，专用队伍行收起、通用队伍名回来。"""
        from ok.core import config_schema
        from ok.ui.qt.tasks import tasks_page
        from ok.util.config import Config
        from src.ui.task_settings_patch import install_task_settings_patch
        from tests.test_instances import _qapp

        app = _qapp()
        for module, key in ((tasks_page, "ConfigForm"), (config_schema, "config_visibility")):
            self.enterContext(patch.object(module, key, getattr(module, key)))
        install_task_settings_patch()
        task = self.task(AwakeTask)
        self.assertEqual(task.VARIANT_TEAMS, {"火": "Fire Team", "风": "Wind Team",
                                              "水": "Water Team", "雷": "Thunder Team"})
        with TemporaryDirectory() as folder:
            config = Config("AwakeTask", task.default_config, folder=folder)
            form = tasks_page.ConfigForm(task, config, task.default_config, task.config_description, task.config_type)
            self.addCleanup(form.close)
            rows = form.config_widget_by_key
            rows["UserStatus"].combo_box.setCurrentText("单人")
            rows["Preset Enable"].switch_button.setChecked(True)
            for tower, key in task.VARIANT_TEAMS.items():
                rows["Awake"].combo_box.setCurrentText(tower)
                rows[key].update_config("专用队")
                app.processEvents()
                self.assertFalse(rows[key].isHidden(), key)
                self.assertFalse(rows["Awake Zones"].isHidden())
                self.assertTrue(rows["Team Name"].isHidden())
                self.assertFalse(rows["Group Name"].isHidden())
                self.assertFalse(rows["翻页上限"].isHidden())
                self.assertTrue(all(rows[other].isHidden() for other in task.VARIANT_TEAMS.values() if other != key))
            rows["UserStatus"].combo_box.setCurrentText("队长")
            app.processEvents()
            for key in ("Awake", "Awake Zones", "Team Name"):
                self.assertFalse(rows[key].isHidden(), key)
            for key in (*task.VARIANT_TEAMS.values(), "Group Name", "翻页上限"):
                self.assertTrue(rows[key].isHidden(), key)
            reopened = Config("AwakeTask", task.default_config, folder=folder)
            self.assertTrue(all(reopened[key] == "专用队" for key in task.VARIANT_TEAMS.values()))

    def test_awake_solo_swaps_to_the_tower_team_and_team_roles_use_the_shared_one(self):
        """单人选层页按所选属性的专用队伍名换队，那一项留空回退通用队伍名；队长/队员只认通用队伍名
        （组队身份不用专用队伍名）。没有这一层的玩法（真蛇）照旧只用通用队伍名。"""
        task = self.task(AwakeTask, **{"Preset Enable": True, "Group Name": " 分组 ", "Team Name": "通用队",
                                       "Fire Team": "火队", "Wind Team": " "})
        task.switch_team_by_page_panel = Mock(return_value=True)
        task._shikigami_apply_souls = Mock(return_value=True)
        for tower, name in (("火", "火队"), ("风", "通用队"), ("雷", "通用队")):
            with self.subTest(tower=tower):
                task.config.update(UserStatus="单人", Awake=tower)
                self.assertTrue(task._apply_alone_page_preset())
                self.assertEqual(task.switch_team_by_page_panel.call_args.args[:2], (name, "分组"))
        for role in ("队长", "队员"):
            with self.subTest(role=role):
                task.config.update(UserStatus=role, Awake="火")
                self.assertTrue(task._apply_preset_souls())
                task._shikigami_apply_souls.assert_called_with("通用队", "分组")
        snake = self.task(TrueOrochiTask, UserStatus="单人", **{"Preset Souls Enable": True, "Team Name": "通用队"})
        snake.switch_team_by_page_panel = Mock(return_value=True)
        self.assertIsNone(snake._dungeon_team_name())
        self.assertTrue(snake._apply_alone_page_preset())
        self.assertEqual(snake.switch_team_by_page_panel.call_args.args[:2], ("通用队", ""))

    def test_explore_raid_settings_and_switching_at_lap_boundaries(self):
        task = self.task(ExploreRaidLoopTask, **{"Tickets": 27, "Team Name": "突破队", "Preset Enable": True})
        visible = settings_visibility(task.config, task.config_type)
        task._tickets_ocr_now = Mock(return_value=30)
        for personal in (False, True):
            for guild in (False, True):
                with self.subTest(personal=personal, guild=guild):
                    task.config.update(RealmRaid=personal, RyouToppa=guild)
                    task._tickets_ocr_now.reset_mock()
                    for key in ("Tickets", "Raid Level"):
                        self.assertEqual(visible(key), personal)
                    self.assertEqual(visible("Ryou First"), personal and guild)
                    for key in ("Preset Enable", "Team Name", "Group Name", "翻页上限"):
                        self.assertEqual(visible(key), personal or guild)
                    for key in ("Buff Enable", "Auto Rotation", "BattleTime", "Green Enable", "Humanize Enable"):
                        self.assertTrue(visible(key), key)
                    self.assertEqual(task._explore_stop_check(float("inf"), 0), personal)
                    self.assertEqual(task._explore_stop_check(float("inf"), 1), personal or guild)
                    self.assertEqual(task._tickets_ocr_now.call_count, 2 if personal else 0)
        for hours in (0, 1, 12, 24):
            task.config["Daily Active Hours"] = hours
            self.assertEqual(visible("Long Rest Minutes"), hours > 0)

    def test_guild_only_cycle_starts_a_raid_after_exploration(self):
        task = self.task(ExploreRaidLoopTask, RealmRaid=False, RyouToppa=True)
        task._home_visible = task.Exploration_page = task.select_hard_mode = Mock(return_value=True)
        task._stamina_recent = task._daily_capped = Mock(return_value=False)
        task.humanize_schedule_pause = task.remember_frame = task.idle_humanize = Mock()
        task.in_home_and_back = task.close_buff_after_task = task._open_buff_early = Mock()
        task._tickets_ocr_now = Mock(side_effect=AssertionError("寮挑战不消耗个人突破券"))
        task._raid_checked = Mock(return_value=("capped", 0))

        def explore(*, laps, stop_when):
            self.assertEqual(task.Alone_battle.call_count, 1)
            self.assertFalse(stop_when(0))
            self.assertTrue(stop_when(1))
            return True

        task.Alone_battle = Mock(side_effect=explore)
        self.assertTrue(task._run_impl())
        task.Alone_battle.assert_called_once()
        task._raid_checked.assert_called_once()

    def test_break_before_raid_can_exhaust_the_five_minute_margin(self):
        task = self.task(ExploreRaidLoopTask, **{"Loop Minutes": 10})
        task._home_visible = Mock(return_value=True)
        task._stamina_recent = task._daily_capped = Mock(return_value=False)
        task.humanize_schedule_pause = task.remember_frame = task.in_home_and_back = Mock()
        task._raid_checked = Mock(side_effect=AssertionError("剩余时间不足，不应进入突破"))
        clock = Mock(return_value=0)

        def explore(_):
            task._explore_stop_reason = "full"
            clock.return_value = 299
            return True

        task._explore_phase = explore
        task.idle_humanize = Mock(side_effect=lambda: setattr(clock, "return_value", clock.return_value + 2))
        with patch("src.tasks.ExploreRaidLoopTask.time.time", clock):
            self.assertTrue(task._run_impl())
        task._raid_checked.assert_not_called()
