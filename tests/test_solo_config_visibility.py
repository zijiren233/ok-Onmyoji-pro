"""从任务设置表单切换选项，验证挑战流程实际会读取的参数。"""

import unittest
from contextlib import contextmanager
from importlib import import_module
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from tests._support import requires_ok
from tests.test_instances import _qapp


@requires_ok
class SoloConfigVisibilityTest(unittest.TestCase):
    @contextmanager
    def form(self, name, **saved):
        from ok.core import config_schema
        from ok.ui.qt.tasks import tasks_page
        from ok.util.config import Config
        from src.ui.task_settings_patch import install_task_settings_patch

        app = _qapp()
        cls = getattr(import_module(f"src.tasks.{name}"), name)
        task = cls(SimpleNamespace(scene=None), None)
        with (TemporaryDirectory() as folder,
              patch.object(tasks_page, "ConfigForm", tasks_page.ConfigForm),
              patch.object(config_schema, "config_visibility", create=True)):
            install_task_settings_patch()
            config = Config(name, task.default_config, folder=folder)
            for key, value in saved.items():
                config[key] = value
            task.config = config
            form = tasks_page.ConfigForm(task, config, task.default_config, task.config_description, task.config_type)
            try:
                yield task, form.config_widget_by_key
            finally:
                form.close()
                app.processEvents()

    def assert_shown(self, rows, expected, *keys):
        for key in keys:
            self.assertEqual(not rows[key].isHidden(), expected, key)

    @staticmethod
    def select(row, value):
        row.combo_box.setCurrentIndex(row.options.index(value))

    def test_team_search_requires_enabled_preset_and_a_name(self):
        tasks = ("AreaBossTask", "HeroTask", "GoryouRealmTask", "SecretTask", "GateTask", "DuelTask",
                 "AbyssShadowsTask", "HuntTask", "WantedQuestsTask", "RealmRaidTask", "GameEventsBattleTask")
        for name in tasks:
            with (self.subTest(name=name),
                  self.form(name, **{"Preset Enable": False, "Group Name": "保留"}) as (task, rows)):
                self.assert_shown(rows, False, "Team Name", "Group Name", "翻页上限")
                rows["Preset Enable"].switch_button.setChecked(True)
                self.assert_shown(rows, True, "Team Name")
                rows["Team Name"].line_edit.setText("   ")
                self.assert_shown(rows, False, "Group Name", "翻页上限")
                rows["Team Name"].line_edit.setText("御魂队")
                self.assert_shown(rows, True, "Group Name", "翻页上限")
                rows["Preset Enable"].switch_button.setChecked(False)
                self.assert_shown(rows, False, "Team Name", "Group Name", "翻页上限")
                self.assertEqual(task.config["Group Name"], "保留")

    def test_wanted_uses_the_names_of_both_routes_for_paging(self):
        with self.form("WantedQuestsTask") as (_, rows):
            self.assert_shown(rows, False, "Secret Team Name", "Secret Group Name")
            rows["Preset Enable"].switch_button.setChecked(True)
            self.assert_shown(rows, True, "Secret Team Name")
            self.assert_shown(rows, False, "Group Name", "Secret Group Name", "翻页上限")
            rows["Secret Team Name"].line_edit.setText("秘闻")
            self.assert_shown(rows, True, "Secret Group Name", "翻页上限")
            self.assert_shown(rows, False, "Group Name")
            rows["Team Name"].line_edit.setText("碎片")
            rows["Secret Team Name"].line_edit.clear()
            self.assert_shown(rows, True, "Group Name", "翻页上限")
            self.assert_shown(rows, False, "Secret Group Name")
            rows["Preset Enable"].switch_button.setChecked(False)
            self.assert_shown(rows, False, "Secret Team Name", "Secret Group Name", "翻页上限")

    def test_raid_mode_pairs(self):
        with self.form("RealmRaidTask", **{"Preset Enable": True, "Team Name": "突破"}) as (_, rows):
            for personal, guild in ((True, True), (False, True), (False, False), (True, False)):
                with self.subTest(personal=personal, guild=guild):
                    rows["RealmRaid"].switch_button.setChecked(personal)
                    rows["RyouToppa"].switch_button.setChecked(guild)
                    self.assert_shown(rows, personal, "Tickets", "Raid Level")
                    self.assert_shown(rows, personal and guild, "Ryou First")
                    self.assert_shown(rows, personal or guild, "BattleTime", "Green Enable", "Preset Enable",
                                      "Team Name", "Group Name", "翻页上限")

    def test_duel_wins_are_configurable_only_at_first_rank(self):
        with self.form("DuelTask", AttackNumber=15) as (task, rows):
            for rank in rows["Duel"].options:
                self.select(rows["Duel"], rank)
                self.assert_shown(rows, rank == "一段", "AttackNumber")
                self.assert_shown(rows, True, "Time Limit")
                self.assertEqual(task.config["AttackNumber"], 15)

    ABYSS_MODE_KEYS = ("Elite Mode", "General Mode", "Boss Mode")

    def test_abyss_difficulty_for_opening_or_following_challenge(self):
        with self.form("AbyssShadowsTask") as (task, rows):
            self.assert_shown(rows, True, "Difficulty")
            self.select(rows["Tier Difficulty"], "普")
            self.assert_shown(rows, False, "Difficulty")
            rows["Open Enable"].switch_button.setChecked(True)
            for key in self.ABYSS_MODE_KEYS:
                self.select(rows[key], "自定义成绩")
            self.assert_shown(rows, True, "Difficulty")
            self.select(rows["Difficulty"], "难")
            rows["Open Enable"].switch_button.setChecked(False)
            self.assert_shown(rows, False, "Difficulty")
            self.select(rows["Elite Mode"], "奖励挡位")
            self.assert_shown(rows, False, "Difficulty")
            self.select(rows["Tier Difficulty"], "跟随挑战难度")
            self.assert_shown(rows, True, "Difficulty")
            self.assertEqual(task._tier_target("elite"), task.TIER_DAMAGE["elite"][1])

    ABYSS_SKIP_KEYS = ("Elite Low HP Skip", "General Low HP Skip", "Boss Low HP Skip")

    def test_abyss_low_hp_stops_using_saved_tactic_when_threshold_is_zero(self):
        with self.form("AbyssShadowsTask", **{"Low HP Tactic": "摸一下"}) as (task, rows):
            for mode in ("自定义成绩", "限时打满", "奖励挡位", "打死为止", "摸一下"):
                for key in self.ABYSS_MODE_KEYS:
                    self.select(rows[key], mode)
                for value in ("0", "30"):
                    for key in self.ABYSS_SKIP_KEYS:
                        self.select(rows[key], value)
                    active = value == "30" and mode in ("奖励挡位", "自定义成绩")
                    self.assert_shown(rows, active, "Low HP Tactic")
                    self.assertEqual(task._tap_low_hp("elite"), active)
            self.assertEqual(task.config["Low HP Tactic"], "摸一下")
            # 摸一下的类型不吃战术开关；有成绩目标的类型自动阈值大于 0 时照常
            for key, mode in zip(self.ABYSS_MODE_KEYS, ("奖励挡位", "自定义成绩", "摸一下"), strict=True):
                self.select(rows[key], mode)
            for key in self.ABYSS_SKIP_KEYS:
                self.select(rows[key], "自动")
            self.assert_shown(rows, True, "Low HP Tactic")
            self.assertTrue(task._tap_low_hp("elite"))
            self.assertFalse(task._tap_low_hp("boss"))

    def test_abyss_target_parameters_precede_tactics_and_round_settings(self):
        with self.form("AbyssShadowsTask") as (_, rows):
            layout = rows["Elite Mode"].parentWidget().layout()
            for mode, target in (("奖励挡位", "Elite Tier"), ("自定义成绩", "Elite Score")):
                self.select(rows["Elite Mode"], mode)
                # 行序由 show_when 依赖拓扑决定：Difficulty 依赖 Tier Difficulty，排在它之后
                order = ("Open Enable", "Elite Mode", target, "General Mode", "Boss Mode",
                         "Tier Difficulty", "Difficulty", *self.ABYSS_SKIP_KEYS,
                         "Refight Cap", "Low HP Tactic",
                         "Challenge Order", "After Round", "Preset Enable", "BattleTime")
                self.assert_shown(rows, True, *order)
                positions = [layout.indexOf(rows[key]) for key in order]
                self.assertEqual(positions, sorted(positions))
            for key in self.ABYSS_MODE_KEYS:
                self.select(rows[key], "摸一下")
            self.assert_shown(rows, False, "After Round", "Help Target Selection", "Help Low HP First",
                              "Low HP Tactic",
                              "Elite Score", "Elite Tier", "General Score", "General Tier",
                              "Boss Score", "Boss Tier", "Refight Cap", "Tier Difficulty", "Difficulty")
            self.assert_shown(rows, True, "Challenge Order", "Region Order", "Target Selection",
                              *self.ABYSS_SKIP_KEYS)

    def test_abyss_help_choice_matches_actual_second_round(self):
        with self.form("AbyssShadowsTask") as (task, rows):
            task._enabled = True
            combos = [(mode, mode, mode) for mode in rows["Elite Mode"].options]
            combos += [("摸一下", "奖励挡位", "打死为止"), ("奖励挡位", "限时打满", "摸一下"),
                       ("限时打满", "限时打满", "摸一下"), ("摸一下", "自定义成绩", "摸一下")]
            for combo in combos:
                for key, mode in zip(self.ABYSS_MODE_KEYS, combo, strict=True):
                    self.select(rows[key], mode)
                for after in rows["After Round"].options:
                    with self.subTest(modes=combo, after=after):
                        self.select(rows["After Round"], after)
                        with patch.object(task, "_stage", return_value=True) as stage:
                            self.assertTrue(task._after_round())
                        stages = [call.args[0] for call in stage.call_args_list]
                        help_active = "help" in stages
                        self.assert_shown(rows, help_active, "Help Target Selection")
                        # 默认跨区优先高血量不读「低血量优先」；切到按卡位才显示
                        self.assert_shown(rows, False, "Help Low HP First")
                        if help_active:
                            self.select(rows["Help Target Selection"], "按卡位")
                            self.assert_shown(rows, True, "Help Low HP First")
                            self.select(rows["Help Target Selection"], "跨区优先高血量")

    def test_uber_boss_exposes_only_supported_stars_and_no_preset(self):
        with self.form("UberBossTask", **{"Preset Enable": True, "Level": 6}) as (task, rows):
            self.assertNotIn("Preset Enable", rows)
            self.assertNotIn("翻页上限", rows)
            self.assertEqual(rows["Level"].spin_box.spin_box.maximum(), 4)
            self.assertIs(task.config["Preset Enable"], True)
