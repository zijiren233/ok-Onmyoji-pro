import unittest
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from tests._support import requires_ok


@requires_ok
class DailyConfigVisibilityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ok.core import config_schema
        from ok.ui.qt.tasks import tasks_page
        from src.ui.task_settings_patch import install_task_settings_patch
        from tests.test_instances import _qapp

        cls.app = _qapp()
        for module, attr in ((tasks_page, "ConfigForm"), (config_schema, "config_visibility")):
            cls.enterClassContext(patch.object(module, attr, getattr(module, attr)))
        install_task_settings_patch()

    def form(self, task_type, **saved):
        from ok.ui.qt.tasks import tasks_page
        from ok.util.config import Config

        task = task_type(SimpleNamespace(scene=None), None)
        folder = self.enterContext(TemporaryDirectory())
        config = Config(task_type.__name__, task.default_config, folder=folder)
        for key, value in saved.items():
            config[key] = value
        form = tasks_page.ConfigForm(task, config, task.default_config, task.config_description, task.config_type)
        self.addCleanup(form.close)
        return form

    @staticmethod
    def select(form, key, value):
        row = form.config_widget_by_key[key]
        row.combo_box.setCurrentIndex(row.options.index(value))

    def visible(self, form, key):
        widget = form.config_widget_by_key.get(key)
        return widget is not None and not widget.isHidden()

    def test_bondling_modes_gate_catch_controls_and_either_active_preset(self):
        from src.tasks.BondlingTask import BondlingTask

        form = self.form(BondlingTask, **{"Preset Enable": True, "Team Name": "结契队",
                                         "Explore Preset Enable": True, "Explore Team Name": "探查队"})
        rows = form.config_widget_by_key
        for mode in rows["Bondling Mode"].options:
            self.select(form, "Bondling Mode", mode)
            for summon in BondlingTask.SUMMON_MODES:
                with self.subTest(mode=mode, summon=summon):
                    self.select(form, "Summon Mode", summon)
                    catch = mode != "只刷探查"
                    explore = not catch or summon in BondlingTask.REFILL_MODES
                    for key in ("Summon Mode", "Minimal Mode", "Priority Bond", "Spell Link",
                                "Preset Enable", "Team Name", "Group Name"):
                        self.assertEqual(self.visible(form, key), catch, key)
                    for key in ("Explore Preset Enable", "Explore Team Name", "Explore Group Name"):
                        self.assertEqual(self.visible(form, key), explore, key)
                    self.assertEqual(self.visible(form, "Continuous Catch"), mode in ("低级盘子", "中级盘子"))
                    for plate, key in BondlingTask.BUY_PLATE_KEY.items():
                        self.assertEqual(self.visible(form, key), mode == plate, key)
                    self.assertEqual(self.visible(form, "Buy Summon Stone"),
                                     catch and summon in ("鸣契石召唤", "优先召唤再探查"))
                    self.assertTrue(self.visible(form, "翻页上限"))

        self.select(form, "Bondling Mode", "低级盘子")
        self.select(form, "Summon Mode", "探查")
        rows["Team Name"].line_edit.setText(" ")
        self.assertFalse(self.visible(form, "Group Name"))
        self.assertTrue(self.visible(form, "翻页上限"))
        rows["Explore Preset Enable"].switch_button.setChecked(False)
        self.assertFalse(self.visible(form, "翻页上限"))
        rows["Explore Preset Enable"].switch_button.setChecked(True)
        self.assertEqual(form.config["Explore Team Name"], "探查队")
        self.assertTrue(self.visible(form, "翻页上限"))
        self.select(form, "Summon Mode", "鸣契石召唤")
        self.assertFalse(self.visible(form, "翻页上限"))
        rows["Team Name"].line_edit.setText("结契队")
        self.assertTrue(self.visible(form, "翻页上限"))

    def test_courtyard_refresh_limit_requires_a_keyword(self):
        from src.tasks.CourtyardAffairTask import CourtyardAffairTask

        form = self.form(CourtyardAffairTask, **{"Refresh Limit": 11})
        for text, expected in (("  ", False), ("觉醒", True), ("", False)):
            form.config_widget_by_key["Refresh Target"].line_edit.setText(text)
            self.assertEqual(self.visible(form, "Refresh Limit"), expected)
            self.assertTrue(self.visible(form, "Confirm Dialog"))
        self.assertEqual(form.config["Refresh Limit"], 11)

    def test_area_boss_difficulty_defaults_to_normal_level_one_and_hides_what_does_not_apply(self):
        from src.tasks.AreaBossTask import AreaBossTask

        form = self.form(AreaBossTask, **{"Exclude Rules": ["阵容限制"], "Difficulty": 40})
        keys = list(form.config_widget_by_key)
        start = keys.index("Area Boss")
        self.assertEqual(keys[start:start + 8],
                         ["Area Boss", "Difficulty Mode", "Bounty Ultra", "Difficulty", "AttackNumber", "Time Limit",
                          "Exclude Rules", "Exclude Keywords"])
        # 「悬赏打极难度」只跟着悬赏页签出现；难度选「极」时没有等级可调，也不再为悬赏切极
        self.assertTrue(self.visible(form, "Bounty Ultra"))
        self.select(form, "Area Boss", "热门")
        self.assertFalse(self.visible(form, "Bounty Ultra"))
        self.assertTrue(self.visible(form, "Difficulty"))
        self.select(form, "Area Boss", "悬赏")
        self.assertTrue(self.visible(form, "Bounty Ultra"))
        mode = form.config_widget_by_key["Difficulty Mode"]
        self.assertEqual(mode.options, ["普通", "极"])
        self.select(form, "Difficulty Mode", "极")
        self.assertEqual(form.config["Difficulty Mode"], "极")
        self.assertFalse(self.visible(form, "Bounty Ultra"))
        self.assertFalse(self.visible(form, "Difficulty"))
        self.select(form, "Difficulty Mode", "普通")
        self.assertTrue(self.visible(form, "Bounty Ultra"))
        self.assertTrue(self.visible(form, "Difficulty"))
        form.config_widget_by_key["Bounty Ultra"].switch_button.setChecked(False)
        self.assertEqual(form.config["Bounty Ultra"], False)
        # 默认：普通难度、1 级
        defaults = self.form(AreaBossTask)
        self.assertEqual(defaults.config["Difficulty Mode"], "普通")
        self.assertEqual(defaults.config["Difficulty"], 1)
        chooser = form.config_widget_by_key["Exclude Rules"]
        self.assertEqual(chooser.options, list(AreaBossTask.RULE_PATTERNS))
        self.assertEqual([box.text() for box in chooser.check_boxes], list(AreaBossTask.RULE_PATTERNS))
        self.assertEqual([box.isChecked() for box in chooser.check_boxes],
                         [option == "阵容限制" for option in chooser.options])
        chooser.check_boxes[chooser.options.index("回合限制")].setChecked(True)
        self.assertEqual(form.config["Exclude Rules"], ["阵容限制", "回合限制"])
        form.config_widget_by_key["Exclude Keywords"].line_edit.setText("博雅 N卡")
        self.assertEqual(form.config["Exclude Keywords"], "博雅 N卡")
        level = form.config_widget_by_key["Difficulty"].spin_box
        level.setValue(61)
        self.assertEqual(form.config["Difficulty"], 60)
        level.setValue(25)
        self.assertEqual(form.config["Difficulty"], 25)

    def test_sealed_monster_picks_a_boss_then_queue_settings(self):
        from src.tasks.YoukiSealTask import YoukiSealTask

        form = self.form(YoukiSealTask)
        keys = list(form.config_widget_by_key)
        start = keys.index("Seal Boss")
        self.assertEqual(keys[start:start + 3], ["Seal Boss", "Match Wait", "AttackNumber"])
        row = form.config_widget_by_key["Seal Boss"]
        self.assertEqual(row.options, list(YoukiSealTask.BOSSES))
        self.select(form, "Seal Boss", "海坊主")
        self.assertEqual(form.config["Seal Boss"], "海坊主")
        # 这个玩法只有自动匹配：身份、好友、默认邀请和拟人设置都不出现
        for key in ("UserStatus", "Friend 1", "Default Invite", "Humanize Enable"):
            self.assertNotIn(key, form.config_widget_by_key)
        wait = form.config_widget_by_key["Match Wait"].spin_box
        wait.setValue(5)
        self.assertEqual(form.config["Match Wait"], 30)
        wait.setValue(900)
        self.assertEqual(form.config["Match Wait"], 600)
        form.config_widget_by_key["AttackNumber"].spin_box.setValue(25)
        self.assertEqual(form.config["AttackNumber"], 25)

    def test_kekkai_actions_and_card_preference_are_independent(self):
        from src.tasks.UtilizeTask import UtilizeTask

        form = self.form(UtilizeTask, **{"UtilizeRule": "斗鱼优先"})
        rows = form.config_widget_by_key
        for activate in (False, True):
            rows["KekkaiActivation"].switch_button.setChecked(activate)
            for utilize in (False, True):
                rows["KekkaiUtilize"].switch_button.setChecked(utilize)
                for target in rows["UtilizeTarget"].options:
                    self.select(form, "UtilizeTarget", target)
                    self.assertEqual(self.visible(form, "Card Rule"), activate)
                    self.assertEqual(self.visible(form, "UtilizeConfig"), utilize)
                    self.assertEqual(self.visible(form, "UtilizeTarget"), utilize)
                    self.assertEqual(self.visible(form, "UtilizeRule"), utilize and target == "都检测")
        self.assertEqual(form.config["UtilizeRule"], "斗鱼优先")

    def test_scheduled_long_rest_requires_an_active_hour_limit(self):
        from src.tasks.ScheduledTasksRunner import ScheduledTasksRunner

        form = self.form(ScheduledTasksRunner)
        for hours in (0, 1, 24, 0):
            form.config_widget_by_key["Daily Active Hours"].spin_box.setValue(hours)
            self.assertEqual(self.visible(form, "Long Rest Minutes"), hours > 0)
            self.assertTrue(self.visible(form, "Rest Window"))

    def test_diagnostics_expose_the_settings_used_by_their_entry_points(self):
        from src.tasks.verify import (
            VerifyBackHome, VerifyBondlingPage, VerifyBuffToggle, VerifyPageAwake, VerifyRaidOne,
            VerifyRaidPreset, VerifyStepDelegationFinish, VerifyStepDelegationPost,
            VerifyStepKekkaiCollect, VerifyStepKekkaiPlace, VerifyStepOrchids,
        )

        cases = (
            (VerifyBackHome, (), ("Loop Minutes", "Raid Level", "Preset Enable", "Buff Enable")),
            (VerifyRaidPreset, ("Team Name", "Group Name", "翻页上限"), ("Preset Enable", "Tickets")),
            (VerifyRaidOne, ("Raid Level", "Tickets", "BattleTime"), ("RealmRaid", "RyouToppa")),
            (VerifyBuffToggle, ("Buff Enable", "往返次数"), ("Loop Minutes", "Team Name")),
            (VerifyBondlingPage, ("Bondling Class",), ("Bondling Mode", "Summon Mode", "AttackNumber")),
            (VerifyPageAwake, ("Awake", "Awake Zones", "Buff Enable"), ("UserStatus", "AttackNumber")),
            (VerifyStepKekkaiCollect, ("Card Rule",), ("KekkaiActivation", "UtilizeTarget")),
            (VerifyStepKekkaiPlace, ("UtilizeConfig", "UtilizeTarget", "UtilizeRule"), ("KekkaiUtilize", "Card Rule")),
            (VerifyStepDelegationFinish, (), ("Bird Feather",)),
            (VerifyStepDelegationPost, ("Bird Feather", "Fish"), ()),
            (VerifyStepOrchids, ("First", "Friend 1"), ()),
        )
        for cls, shown, hidden in cases:
            with self.subTest(task=cls.__name__):
                saved = {"UtilizeTarget": "都检测"} if cls is VerifyStepKekkaiPlace else {}
                if cls is VerifyRaidPreset:
                    saved = {"Team Name": "验证队", "Preset Enable": False, "RealmRaid": False, "RyouToppa": False}
                if cls is VerifyRaidOne:
                    saved = {"RealmRaid": False, "RyouToppa": False}
                form = self.form(cls, **saved)
                for key in shown:
                    self.assertTrue(self.visible(form, key), key)
                for key in hidden:
                    self.assertFalse(self.visible(form, key), key)

    def test_once_dungeon_preset_follows_forced_solo_role_with_old_saved_values(self):
        from src.tasks.verify import VerifyOnceSoulZones

        form = self.form(VerifyOnceSoulZones, **{"UserStatus": "队长", "Friend 1": "好友", "Preset Enable": True,
                                                 "Moans Team": "悲鸣队", "Team Name": "通用队"})
        for key in ("UserStatus", "AttackNumber", "Friend 1", "Friend 1 Tab", "FindMode", "Team Name"):
            self.assertFalse(self.visible(form, key), key)
        for key in ("Soul Zones", "Moans Team", "Group Name", "翻页上限"):
            self.assertTrue(self.visible(form, key), key)
        self.select(form, "Soul Zones", "拾层")
        self.assertTrue(self.visible(form, "Team Name"))
        self.assertFalse(self.visible(form, "Moans Team"))
        self.assertEqual(form.config["UserStatus"], "队长")
        self.assertEqual(form.config["Friend 1"], "好友")

    def test_phase_diagnostics_follow_their_own_raid_switches(self):
        from src.tasks.verify import VerifyLoopExplore, VerifyLoopRaid

        for cls in (VerifyLoopExplore, VerifyLoopRaid):
            form = self.form(cls)
            for personal in (False, True):
                form.config_widget_by_key["RealmRaid"].switch_button.setChecked(personal)
                for guild in (False, True):
                    form.config_widget_by_key["RyouToppa"].switch_button.setChecked(guild)
                    with self.subTest(task=cls.__name__, personal=personal, guild=guild):
                        self.assertEqual(self.visible(form, "Tickets"), personal)
                        self.assertEqual(self.visible(form, "BattleTime"), cls is VerifyLoopExplore or personal or guild)
                        self.assertEqual(self.visible(form, "Loop Minutes"), cls is VerifyLoopExplore or personal)
                        self.assertEqual(self.visible(form, "Ryou First"), cls is VerifyLoopRaid and personal and guild)

    def test_favorites_share_only_options_used_by_selected_checks(self):
        from src.tasks.verify import VerifyFavorites, VerifyHomeProbe, VerifyOnceAwake, VerifyRaidPreset

        form = self.form(VerifyFavorites, **{"收藏的验证项": [], "Team Name": "队伍"})
        chooser = form.config_widget_by_key["收藏的验证项"]

        def select_check(cls, enabled):
            chooser.check_boxes[chooser.options.index(cls.TITLE)].setChecked(enabled)

        for key in ("Buff Enable", "Preset Enable", "Team Name", "Humanize Enable", "到达后截图", "遇失败继续"):
            self.assertFalse(self.visible(form, key), key)
        select_check(VerifyHomeProbe, True)
        self.assertFalse(self.visible(form, "到达后截图"))
        self.assertFalse(self.visible(form, "Humanize Enable"))
        select_check(VerifyRaidPreset, True)
        for key in ("Team Name", "Group Name", "到达后截图", "遇失败继续"):
            self.assertTrue(self.visible(form, key), key)
        self.assertFalse(self.visible(form, "Preset Enable"))
        select_check(VerifyRaidPreset, False)
        select_check(VerifyOnceAwake, True)
        self.assertTrue(self.visible(form, "Buff Enable"))
        self.assertTrue(self.visible(form, "Preset Enable"))
        self.assertFalse(self.visible(form, "Team Name"))
        form.config_widget_by_key["Preset Enable"].switch_button.setChecked(True)
        self.assertTrue(self.visible(form, "Team Name"))
        self.assertEqual(form.config["Team Name"], "队伍")
