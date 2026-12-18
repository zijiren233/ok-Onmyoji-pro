import unittest
from itertools import permutations, product

from tests._support import requires_ok
from tests.test_abyss_shadows import _fake_task, all_modes


@requires_ok
class AbyssTargetOrderTest(unittest.TestCase):
    def _task(self, monsters, selection="跨区优先高血量"):
        task = _fake_task()
        task.config.update({"Target Selection": selection, "After Round": "退出",
                            **dict.fromkeys(("Elite Low HP Skip", "General Low HP Skip", "Boss Low HP Skip"), "0")})
        task.events = []
        task._ledger_load = lambda: None
        task._close_report_if_open = lambda: None
        task.enter_region = lambda region: task.events.append(("book", region)) or True
        task.wait_assembly = lambda: 'ready'

        def alive(region):
            task.selected = region
            task.events.append(("report", region))
            return [task.CARDS[index] for index in monsters.get(region, {})]

        def fight(card, key, **kwargs):
            task.events.append(("fight", key))
            return "ok", 100

        task._alive_cards = alive
        task._report_card_hp = lambda card: monsters[task.selected][card['idx']]
        task.fight_card = fight
        return task

    def _fights(self, task):
        return [key for kind, key in task.events if kind == "fight"]

    def test_custom_order_from_book_and_on_resume(self):
        order = ["孔雀暗域", "白藏主暗域", "神龙暗域", "黑豹暗域"]
        for resume in (None, ("scene", "黑豹暗域")):
            with self.subTest(resume=resume):
                task = self._task({}, "按卡位")
                task.config["Region Order"] = "2,3,1,4"
                self.assertTrue(task._hunt_loop(resume))
                self.assertEqual([r for event, r in task.events if event == "report"], order)
                self.assertEqual([r for event, r in task.events if event == "book"],
                                 [order[0]] if resume is None else [])

    def test_all_numeric_permutations_preserve_priority_in_each_phase(self):
        task = self._task({})
        regions = ("神龙暗域", "孔雀暗域", "白藏主暗域", "黑豹暗域")
        for perm in permutations(range(4)):
            task.config["Region Order"] = ", ".join(str(i + 1) for i in perm)
            self.assertEqual(task._region_order(), tuple(regions[i] for i in perm))
        cards_by_type = ([0, 1, 2], [3, 4], [5])
        hp = (70, 60, 50, 80, 20, 40)
        task._report_card_hp = lambda card: hp[card["idx"]]
        for perm, mode in product(permutations(range(3)), ("奖励挡位", "打死为止")):
            with self.subTest(order=perm, mode=mode):
                task.config.update({"Challenge Order": ",".join(str(i + 1) for i in perm), **all_modes(mode)})
                indexes = [index for t in perm for index in cards_by_type[t]]
                for defer_hp in (False, True):
                    picked = task._pick_first_round(task.CARDS[::-1], regions[0], defer_hp)
                    self.assertEqual([card["idx"] for card in picked], indexes)
                for lowest in (False, True):
                    task.config["Help Low HP First"] = lowest
                    expected = [i for t in perm for i in sorted(cards_by_type[t], key=hp.__getitem__)] if lowest else indexes
                    picked = task._pick_help(task.CARDS[::-1], regions[0])
                    self.assertEqual([card["idx"] for card in picked], expected)

    def test_invalid_priorities_fall_back_and_warn_once_per_setting(self):
        from unittest.mock import Mock

        invalid = (None, "", 321, "１２３", "1，2，3", "1, 2,,3", "1,2,2", "0,1,2", "1,3",
                   "1→2→3", "321", "1,2,3,", "3,2,1.0", "精英→副将→首领", ["3", "2", "1"])
        task = self._task({})
        for value in invalid:
            with self.subTest(value=value):
                task.config.update({"Challenge Order": value, "Region Order": value})
                task.log_warning = Mock()
                for _ in range(2):
                    self.assertEqual(task._type_order(), ("boss", "general", "elite"))
                    self.assertEqual(task._region_order(), tuple(task.BOOK_POINTS))
                messages = [str(c.args[0]) for c in task.log_warning.call_args_list]
                self.assertEqual(len(messages), 2)
                self.assertIn("3,2,1", messages[0])
                self.assertIn("1,2,3,4", messages[1])

    def test_old_abyss_settings_and_profiles_convert_to_numeric_orders(self):
        import tempfile
        from pathlib import Path
        from src.config_store import write_json_atomic
        from src.globals import _migrate_task_config
        from src.task_profiles import ConfigProfiles
        from src.tasks.abyss_order import ORDER_VERSION

        original = {"Region Order": "孔雀暗域、白藏主 -> 孔雀", "Challenge Order": "副将→首领→精英"}
        expected = {"Region Order": "2,3,1,4", "Challenge Order": "2,3,1"}
        data = dict(original)
        self.assertFalse(_migrate_task_config(data, "OtherTask.json"))
        self.assertTrue(_migrate_task_config(data, "AbyssShadowsTask.json"))
        self.assertEqual(data, {**expected, ORDER_VERSION: 1})
        self.assertFalse(_migrate_task_config(data, "AbyssShadowsTask.json"))
        data.update(original)
        self.assertFalse(_migrate_task_config(data, "AbyssShadowsTask.json"))
        self.assertEqual(data, {**original, ORDER_VERSION: 1})
        with tempfile.TemporaryDirectory() as folder:
            profile = ConfigProfiles("日常-寮内-狭间暗域", folder)
            write_json_atomic(Path(profile.dir) / "旧档案.json", original)
            current = {}
            applied, skipped = profile.apply("旧档案", current, dict(expected))
            self.assertEqual((set(applied), skipped, current), (set(expected), [], expected))
            profile.save("新档案", original)
            self.assertEqual(profile.load("新档案"), original)

    def test_backup_import_only_migrates_old_orders(self):
        import tempfile
        from src.config_backup import build_task_bundle, import_task_bundle, read_task_user_config
        from src.task_profiles import ConfigProfiles
        from src.tasks.AbyssShadowsTask import AbyssShadowsTask

        name = "日常-寮内-狭间暗域"
        old = {"Region Order": "孔雀", "Challenge Order": "副将→首领→精英"}
        numeric = {"Region Order": "2,1,3,4", "Challenge Order": "2,3,1"}
        for version, expected in ((1, numeric), (2, old)):
            with self.subTest(version=version), tempfile.TemporaryDirectory() as folder:
                bundle = {"kind": "task", "version": version, "task": name, "task_names": {"AbyssShadowsTask": name},
                          "tasks": {"AbyssShadowsTask": old}, "profiles": {name: {"测试": old}}}
                import_task_bundle(bundle, name, config_folder=folder)
                self.assertEqual(read_task_user_config("AbyssShadowsTask", folder), expected)
                self.assertEqual(ConfigProfiles(name, folder).load("测试"), expected)
                exported = build_task_bundle(name, folder, AbyssShadowsTask)
                self.assertEqual(exported["version"], 2)
                self.assertEqual(exported["tasks"]["AbyssShadowsTask"], expected)
                self.assertEqual(exported["profiles"][name]["测试"], expected)

    def test_unrelated_and_score_only_backups_keep_version_one(self):
        import tempfile
        from pathlib import Path
        from src.config_backup import build_global_bundle, build_task_bundle
        from src.config_store import write_json_atomic
        from src.task_profiles import ConfigProfiles
        from src.tasks.AbyssShadowsTask import AbyssShadowsTask

        name = "日常-寮内-狭间暗域"
        other = type("OtherTask", (), {})
        index = {name: AbyssShadowsTask, "其他任务": other}
        with tempfile.TemporaryDirectory() as folder:
            write_json_atomic(Path(folder) / "AbyssShadowsTask.json", {"Elite Score": 10})
            ConfigProfiles("其他任务", folder).save("同名键", {"Region Order": "1,2,3,4"})
            self.assertEqual(build_task_bundle("其他任务", folder, other)["version"], 1)
            self.assertEqual(build_global_bundle(folder, index)["version"], 1)
            ConfigProfiles(name, folder).save("挑战", {"Challenge Order": "3,2,1"})
            self.assertEqual(build_global_bundle(folder, index)["version"], 2)

    def test_imported_order_types_are_safe_for_the_settings_editor(self):
        import tempfile
        from unittest.mock import patch
        from ok.ui.qt.tasks.config_form import ConfigForm
        from ok.util.config import Config
        from src.config_backup import import_task_bundle
        from src.task_profiles import ConfigProfiles
        from tests.test_abyss_shadows import _vision_task
        from tests.test_instances import _qapp

        app = _qapp()
        task = _vision_task()
        with tempfile.TemporaryDirectory() as folder:
            config = task.config = Config("AbyssShadowsTask", task.default_config, folder=folder)
            profiles = ConfigProfiles(task.name, folder)
            for value in (True, None, 321, ["1", "2"]):
                data = {"Region Order": value, "Challenge Order": value}
                for source in ("profile", "backup"):
                    with self.subTest(value=value, source=source):
                        config["Region Order"] = "4,3,2,1"
                        config["Challenge Order"] = "1,2,3"
                        if source == "profile":
                            profiles.save("顺序", data)
                            with patch("src.task_profiles.logger.warning") as warn:
                                profiles.apply("顺序", config, task.default_config)
                        else:
                            bundle = {"kind": "task", "version": 2, "task": task.name,
                                      "task_names": {"AbyssShadowsTask": task.name},
                                      "tasks": {"AbyssShadowsTask": data}}
                            with patch("src.config_backup.logger.warning") as warn:
                                import_task_bundle(bundle, task.name, task, folder)
                        self.assertEqual(warn.call_count, 2)
                        self.assertEqual((config["Region Order"], config["Challenge Order"]), ("1,2,3,4", "3,2,1"))
                        form = ConfigForm(task, config, task.default_config, task.config_description, task.config_type)
                        app.processEvents()
                        form.close()

    def test_startup_uses_instance_config_and_leaves_same_named_profiles_alone(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from src.config_store import write_json_atomic
        from src.globals import migrate_packed_task_configs
        from src.tasks.abyss_order import ORDER_VERSION

        with tempfile.TemporaryDirectory() as folder:
            instance = Path(folder) / "instance-2"
            actual = instance / "AbyssShadowsTask.json"
            unrelated = instance / "task_profiles" / "其他任务" / actual.name
            value = {"Region Order": "孔雀", "Challenge Order": 321}
            write_json_atomic(unrelated, value)
            write_json_atomic(actual, value)
            with patch("src.globals.logger.warning") as warning:
                self.assertEqual(migrate_packed_task_configs(folder), 1)
                warning.assert_called_once()
                self.assertIn("3,2,1", warning.call_args.args[0])
                self.assertEqual(migrate_packed_task_configs(folder), 0)
            self.assertEqual(json.loads(actual.read_text(encoding="utf-8")),
                             {"Region Order": "2,1,3,4", "Challenge Order": "3,2,1", ORDER_VERSION: 1})
            self.assertEqual(json.loads(unrelated.read_text(encoding="utf-8")), value)

    def test_cross_region_custom_type_order_precedes_higher_hp(self):
        monsters = {"神龙暗域": {1: 100, 4: 80, 5: 99}, "孔雀暗域": {4: 88, 5: 100}}
        task = self._task(monsters)
        task.config.update({"Challenge Order": "2,1,3", "Region Order": "2,1,3,4"})
        self.assertTrue(task._hunt_loop())
        self.assertEqual(self._fights(task), ["孔雀暗域#5", "神龙暗域#5", "神龙暗域#2", "孔雀暗域#6", "神龙暗域#6"])

    def test_cleared_regions_are_checked_once_in_a_cross_region_sweep(self):
        for mode in ("奖励挡位", "自定义成绩", "限时打满", "打死为止", "摸一下"):
            with self.subTest(mode=mode):
                task = self._task({})
                task.config.update({**all_modes(mode), "Elite Score": 1, "General Score": 1, "Boss Score": 1})
                self.assertTrue(task._hunt_loop())
                reports = [r for event, r in task.events if event == "report"]
                self.assertEqual(reports, list(task.BOOK_POINTS))

    def test_refight_visits_only_regions_holding_unfinished_eligible_records(self):
        for tactic in ("摸一下", "延后补打"):
            with self.subTest(tactic=tactic):
                task = self._task({"孔雀暗域": {0: 60}, "白藏主暗域": {0: 100}})
                task.config.update({"Elite Mode": "自定义成绩", "Elite Score": 1, "Elite Low HP Skip": "30",
                                    "Low HP Tactic": tactic, "Refight Cap": 2})
                task._ledger.data["low_hp_round"] = True
                task._ledger.fought("神龙暗域#1", "elite", 10_000, reward=True)
                task._ledger.fought("孔雀暗域#1", "elite", 9_900, reward=True)
                task._ledger.fought("白藏主暗域#1", "elite", 1, reward=True)
                task._ledger.fought("白藏主暗域#1", "elite", 1, reward=False)
                alive = task._alive_cards
                def check(region):
                    self.assertEqual(region, "孔雀暗域")
                    self.assertFalse(self._fights(task), "达标后仍重开战报")
                    return alive(region)
                task._alive_cards = check
                self.assertTrue(task._refight_stage())
                self.assertEqual(self._fights(task), ["孔雀暗域#1"])

    def test_focus_never_opens_report_after_reaching_cap_or_losing_reward_identity(self):
        for situation in ("cap", "reopen"):
            with self.subTest(situation=situation):
                task = self._task({})
                task.config.update({**all_modes("打死为止"), "Refight Cap": 1 if situation == "cap" else 0})
                task._ledger.fought("神龙暗域#1", "elite", 10, reward=True)
                task._reopen = situation == "reopen"
                task._alive_cards = lambda _: self.fail("已达到上限或需要重扫，仍锁定目标")
                self.assertIsNone(task._focus("神龙暗域", task.CARDS[0]))

    def test_kill_mode_rechecks_one_unscored_settlement_until_dead_or_stalled(self):
        region = "神龙暗域"
        for hits in ((90, 0, 85), (90, 0, 0, 0)):
            with self.subTest(hits=hits):
                monsters = {region: {0: 80}}
                task = self._task(monsters)
                task.config.update(all_modes("打死为止"))
                scores = iter(hits)
                def battle(card, key, **_):
                    task.events.append(("fight", key))
                    value = next(scores)
                    if value == 85:
                        monsters[region].clear()
                    return "ok", value
                task.fight_card = battle
                self.assertTrue(task._hunt_loop())
                self.assertEqual(self._fights(task), [f"{region}#1"] * len(hits))
                self.assertEqual(task._ledger.used("elite"), 1)

    def test_no_fight_when_scan_observes_stop_or_end_in_second_stage(self):
        for stage in ("refight", "help", "focus"):
            for interruption in ("finish", "disable", "reopen"):
                with self.subTest(stage=stage, interruption=interruption):
                    task = self._task({"神龙暗域": {0: 80}})
                    task._ledger.fought("神龙暗域#1", "elite", 1, reward=True)
                    def alive(_):
                        if interruption == "disable":
                            task._enabled = False
                        elif interruption == "reopen":
                            task._reopen = True
                        else:
                            task._finish = True
                        return task.CARDS[:1]
                    task._alive_cards = alive
                    task._fight_once = lambda *args, **kwargs: self.fail("停止调度后仍尝试进场")
                    if stage == "focus":
                        task._focus("神龙暗域", task.CARDS[0])
                    elif stage == "help":
                        for targeting in ("跨区优先高血量", "区内优先高血量"):
                            task.config["Help Target Selection"] = targeting
                            task._help_stage()
                    else:
                        task._refight_stage()

    def test_tapped_rewards_refight_by_live_hp_across_regions(self):
        dragon, peacock = '神龙暗域', '孔雀暗域'
        monsters = {peacock: {0: 60, 3: None, 4: 100, 5: 60}, dragon: {0: 97, 1: 60, 2: 99, 3: 100}}
        task = self._task(monsters)
        task.config.update({'Low HP Tactic': '摸一下', 'Elite Low HP Skip': '30', 'Refight Cap': 2,
                            'Region Order': '2,1,3,4', 'Challenge Order': '3,1,2',
                            **all_modes('自定义成绩'), 'Elite Score': 1, 'General Score': 1, 'Boss Score': 1})
        task._regions = task._region_order()
        task._ledger.data['low_hp_round'] = True
        for region, cards in monsters.items():
            for idx in cards:
                card = task.CARDS[idx]
                record = task._ledger.rec(task._key(region, card), card['type'])
                record.update(rw=True, fights=1, dmg=[1], hp=10)
        task._ledger.monsters[peacock + '#5']['dmg'] = [10_000]
        task._ledger.monsters[dragon + '#3']['rw'] = False
        task._ledger.monsters[dragon + '#4']['fights'] = 2
        # 已封印的目标仍在账本中，战报不会返回它。
        task._ledger.rec(dragon + '#6', 'boss').update(rw=True, fights=1, dmg=[1], hp=100)
        fight = task.fight_card

        def fight_then_refresh(card, key, **kw):
            fight(card, key, **kw)
            if key == dragon + '#1':
                # 第二张战报：其他玩家压低了原本并列最高的首领血量。
                monsters[peacock][5] = 12
            return 'ok', 10_000

        task.fight_card = fight_then_refresh
        self.assertTrue(task._refight_stage())
        self.assertEqual(self._fights(task), [dragon + '#1', peacock + '#1', dragon + '#2',
                                              peacock + '#6', peacock + '#4'])

    def test_hp_tie_prefers_configured_region_then_type(self):
        dragon, peacock = '神龙暗域', '孔雀暗域'
        task = self._task({dragon: {3: 60}, peacock: {0: 60, 3: 60}})
        task.config.update({'Low HP Tactic': '摸一下', 'Elite Low HP Skip': '30', 'Elite Mode': '自定义成绩',
                            'Region Order': '2,1,3,4', 'Challenge Order': '2,1,3',
                            'Elite Score': 1, 'General Score': 1, 'Refight Cap': 2})
        task._regions = task._region_order()
        task._ledger.data['low_hp_round'] = True
        for region, card in ((dragon, task.CARDS[3]), (peacock, task.CARDS[0]), (peacock, task.CARDS[3])):
            task._ledger.fought(task._key(region, card), card['type'], 1, reward=True)
        self.assertTrue(task._refight_stage())
        self.assertEqual(self._fights(task), [peacock + '#4', peacock + '#1', dragon + '#4'])

    def test_no_low_hp_round_or_disabled_threshold_keeps_gap_priority(self):
        dragon = '神龙暗域'
        for low_hp_round, threshold in ((False, 30), (True, 0)):
            with self.subTest(low_hp_round=low_hp_round, threshold=threshold):
                task = self._task({dragon: {0: 90, 1: 10}})
                task.config.update({'Low HP Tactic': '摸一下', 'Elite Low HP Skip': str(threshold),
                                    'Elite Mode': '自定义成绩', 'Elite Score': 1, 'Refight Cap': 2})
                task._regions = task._region_order()
                task._ledger.data['low_hp_round'] = low_hp_round
                task._ledger.fought(dragon + '#1', 'elite', 10, reward=True)
                task._ledger.fought(dragon + '#2', 'elite', 9_998, reward=True)
                self.assertTrue(task._refight_stage())
                self.assertEqual(self._fights(task), [dragon + '#2', dragon + '#1'])

    def test_regional_order_compares_only_within_same_type_and_region(self):
        task = self._task({"神龙暗域": {0: 100, 3: 45, 4: 70, 5: 50}, "孔雀暗域": {5: 95}},
                          "区内优先高血量")
        self.assertTrue(task._hunt_loop())
        self.assertEqual(self._fights(task), ["神龙暗域#6", "神龙暗域#5", "神龙暗域#4", "神龙暗域#1", "孔雀暗域#6"])

    def test_cross_region_stops_on_eighty_percent_in_current_type(self):
        task = self._task({"孔雀暗域": {0: 100, 5: 79}, "神龙暗域": {5: 80}, "白藏主暗域": {5: 100}})
        task.config["Region Order"] = "2,1,3,4"
        self.assertTrue(task._hunt_loop())
        self.assertEqual(task.events[:4], [("book", "孔雀暗域"), ("report", "孔雀暗域"),
                                          ("report", "神龙暗域"), ("fight", "神龙暗域#6")])
        self.assertEqual(self._fights(task), ["神龙暗域#6", "白藏主暗域#6", "孔雀暗域#1"])

    def test_cross_region_uses_highest_known_hp_or_first_unknown(self):
        task = self._task({"神龙暗域": {3: None, 4: 48}, "孔雀暗域": {3: 71, 4: 71}, "白藏主暗域": {3: None}})
        self.assertTrue(task._hunt_loop())
        self.assertEqual(self._fights(task), ["孔雀暗域#4", "孔雀暗域#5", "神龙暗域#5", "神龙暗域#4"])

    def test_deferred_card_from_previous_run_is_swept_after_healthy_cards(self):
        task = self._task({"神龙暗域": {0: 95, 5: 10}})
        task.config["Boss Low HP Skip"] = "30"
        task._ledger.rec("神龙暗域#6", "boss")["hp"] = 10
        self.assertTrue(task._hunt_loop())
        self.assertEqual(self._fights(task), ["神龙暗域#1", "神龙暗域#6"])

    def test_report_failure_during_cross_region_search_aborts_before_combat(self):
        task = self._task({"神龙暗域": {5: 70}})
        alive = task._alive_cards
        task._alive_cards = lambda r: None if r == "孔雀暗域" else alive(r)
        self.assertFalse(task._hunt_loop())
        self.assertFalse(self._fights(task))
        self.assertFalse(task._ledger.data["p1_done"])

    def test_activity_end_and_disable_interrupt_cross_region_comparison(self):
        from ok import TaskDisabledException

        for interrupt in ("finish", "disable"):
            with self.subTest(interrupt=interrupt):
                task = self._task({"神龙暗域": {5: 78}, "孔雀暗域": {5: 95}})
                def interrupt_after_read(card):
                    if interrupt == "finish":
                        task._finish = True
                    else:
                        task._enabled = False
                    return 78

                task._report_card_hp = interrupt_after_read
                if interrupt == "finish":
                    self.assertTrue(task._hunt_loop())
                else:
                    with self.assertRaises(TaskDisabledException):
                        task._hunt_loop()
                    self.assertFalse(task._ledger.data["p1_done"])
                self.assertEqual(task.events, [("book", "神龙暗域"), ("report", "神龙暗域")])

    def test_low_hp_in_detail_defers_the_target_even_with_high_report_hp(self):
        task = self._task({"神龙暗域": {5: 100}, "孔雀暗域": {5: 89}})
        task.config["Boss Low HP Skip"] = "30"
        calls = []
        def fight(card, key, defer_hp, **kwargs):
            calls.append((key, defer_hp))
            if key == "神龙暗域#6" and defer_hp:
                return "deferred", 10
            return "ok", 100

        task.fight_card = fight
        self.assertTrue(task._hunt_loop())
        self.assertEqual(calls, [("神龙暗域#6", True), ("孔雀暗域#6", True), ("神龙暗域#6", False)])

    def test_threshold_bounds_and_legacy_config(self):
        task = _fake_task()
        task.config.pop("Cross Region HP")
        self.assertEqual(task._cross_region_hp(), 80)
        for value, expected in ((None, 80), ("", 80), ("invalid", 80), (float("nan"), 80),
                                (float("inf"), 80), (-10, 80), (0, 0), ("96", 96), (100, 100), (230, 80)):
            with self.subTest(value=value):
                task.config["Cross Region HP"] = value
                self.assertEqual(task._cross_region_hp(), expected)

    def test_settings_follow_the_selected_stage_and_mode(self):
        from src.tasks.AbyssShadowsTask import AbyssShadowsTask, TARGET_OPTIONS
        from types import SimpleNamespace

        task = AbyssShadowsTask(SimpleNamespace(scene=None), None)
        self.assertEqual(task.default_config["Cross Region HP"], 80)
        self.assertIs(task.default_config["Help Low HP First"], False)
        self.assertEqual(task.default_config["Help Target Selection"], TARGET_OPTIONS[2])   # 默认跨区优先高血量
        cross_hp = task.config_type["Cross Region HP"]
        self.assertEqual({k: v for k, v in cross_hp.items() if k != "show_when"}, {"min": 0, "max": 100})
        # 跨区开打血量由两个下拉的 OR 条件控制显隐（原生 sub_configs 是 AND 语义）
        self.assertEqual(cross_hp["show_when"][0], ("Target Selection", "Help Target Selection"))
        self.assertNotIn("sub_configs", task.config_type["Target Selection"])
        self.assertEqual(task.config_type["Help Target Selection"]["options"], list(TARGET_OPTIONS))
        help_modes = task.config_type["After Round"]["sub_configs"]
        self.assertEqual(set(help_modes), {"帮打", "回打达标", "回打达标后帮打"})
        self.assertTrue(all(children == ["Help Low HP First"] for children in help_modes.values()))

    def test_cross_region_hp_visibility_or_over_first_round_and_help(self):
        """《跨区开打血量》在首轮跨区选怪或帮打跨区选怪任一启用时显示（OR 语义）。"""
        from src.task_settings import settings_visibility
        from src.tasks.AbyssShadowsTask import AbyssShadowsTask
        from types import SimpleNamespace

        task = AbyssShadowsTask(SimpleNamespace(scene=None), None)
        cfg = dict(task.default_config)
        visible = settings_visibility(cfg, task.config_type)
        for first, help_, shown in (("区内优先高血量", "区内优先高血量", False),
                                    ("跨区优先高血量", "区内优先高血量", True),
                                    ("区内优先高血量", "跨区优先高血量", True),
                                    ("跨区优先高血量", "按卡位", True),
                                    ("按卡位", "跨区优先高血量", True)):
            with self.subTest(first=first, help=help_):
                cfg["Target Selection"] = first
                cfg["Help Target Selection"] = help_
                self.assertIs(visible("Cross Region HP"), shown)
        # 帮打选怪仅在帮打阶段显示
        cfg["After Round"] = "帮打"
        self.assertTrue(visible("Help Target Selection"))
        cfg["After Round"] = "退出"
        self.assertFalse(visible("Help Target Selection"))
        self.assertFalse(visible("Help Low HP First"))

    def test_cross_region_target_matches_reference_over_thresholds_and_hp_combinations(self):
        regions = ("黑豹暗域", "孔雀暗域", "神龙暗域")
        monsters = {region: {} for region in regions}
        task = self._task(monsters)
        def capture(region, card, **kwargs):
            task.events.append(("fight", region))
            task._finish = True

        task._fight_once = capture
        for values in product((None, 0, 79, 80, 100), repeat=3):
            for region, hp in zip(regions, values, strict=True):
                monsters[region][5] = hp
            for threshold in (0, 79, 80, 100):
                with self.subTest(hp=values, threshold=threshold):
                    task.events.clear()
                    task._finish = False
                    task.config["Cross Region HP"] = threshold
                    task._round_visit(regions, True, set(), "boss")
                    high = [i for i, hp in enumerate(values) if hp is not None and hp >= threshold]
                    known = [hp for hp in values if hp is not None]
                    best = high[0] if high else values.index(max(known, default=None))
                    stops_after = high[0] + 1 if high else len(regions)
                    self.assertEqual(task.events, [("report", r) for r in regions[:stops_after]]
                                     + [("fight", regions[best])])

    def test_help_order_matches_reference_including_caps_and_unknown_hp(self):
        region = "神龙暗域"
        task = _fake_task()
        task.config.update({"Help Low HP First": True, "Refight Cap": 1, "Challenge Order": "1,2,3"})
        task._ledger.fought(f"{region}#5", "general", 30, reward=True)
        task._ledger.close_type("elite", 6)
        # 直接按索引列出各级别，检验实际调度在名额用尽时仍可帮打。
        for hp in product((None, 0, 50, 100), repeat=3):
            values = (*hp, 40, 0, 1)
            task._report_card_hp = lambda card: values[card['idx']]
            for skip_elite in (False, True):
                task.config["Elite Tier"] = "不打" if skip_elite else "2档"
                with self.subTest(hp=hp, skip_elite=skip_elite):
                    expected = []
                    if not skip_elite:
                        for value in (0, 50, 100, None):
                            expected.extend(i for i, item in enumerate(hp) if item == value)
                    expected += [3, 5]
                    actual = task._pick_help(task.CARDS[::-1], region)
                    self.assertEqual([card['idx'] for card in actual], expected)

    def test_help_cross_region_picks_highest_hp_with_threshold_stop(self):
        """帮打跨区模式：每场从各区战报选血量最高的活怪，达到《跨区开打血量》停扫；
        各区均未达到时打全库最高；血量全部未知时按区域顺序打第一只。前三区挂怪，
        第四区（黑豹）空：未提前停扫时它也会被读一遍但不产生候选。"""
        regions = ("神龙暗域", "孔雀暗域", "白藏主暗域")
        monsters = {region: {} for region in regions}
        task = self._task(monsters)
        task.config.update({"Help Target Selection": "跨区优先高血量", "After Round": "帮打"})

        def capture(region, card, **kwargs):
            task.events.append(("fight", region))
            task._finish = True

        task._fight_once = capture
        for values in product((None, 0, 79, 80, 100), repeat=3):
            for region, hp in zip(regions, values, strict=True):
                monsters[region][5] = hp
            for threshold in (0, 80, 100):
                with self.subTest(hp=values, threshold=threshold):
                    task.events.clear()
                    task._finish = False
                    task.config["Cross Region HP"] = threshold
                    task._help_stage()
                    high = [i for i, hp in enumerate(values) if hp is not None and hp >= threshold]
                    if high:
                        best = high[0]
                        stops_after = high[0] + 1
                    else:
                        stops_after = len(regions)
                        known = [hp for hp in values if hp is not None]
                        best = values.index(max(known)) if known else 0   # 全未知按区域顺序打第一只
                    reports = [("report", r) for r in regions[:stops_after]]
                    if not high:
                        reports.append(("report", "黑豹暗域"))   # 未提前停扫时空区也读一遍
                    self.assertEqual(task.events, reports + [("fight", regions[best])])

    def test_help_cross_region_keeps_fighting_next_highest_after_each_kill(self):
        """帮打跨区模式：打死最高血量怪后继续打下一个最高，逐场重读战报。
        阈值 100 只在满血怪处停扫（满血即全库最高），其余各区未达到时打全库最高。"""
        monsters = {"神龙暗域": {2: 80}, "孔雀暗域": {3: 90}, "黑豹暗域": {5: 100}}
        task = self._task(monsters)
        task.config.update({"Help Target Selection": "跨区优先高血量", "After Round": "帮打",
                            "Cross Region HP": 100})
        task._ledger.data["p1_done"] = True

        def fight(card, key, **kwargs):
            task.events.append(("fight", key))
            for region in monsters:
                monsters[region].pop(card['idx'], None)   # 打死的怪从战报消失
            return "ok", 100

        task.fight_card = fight
        self.assertTrue(task._hunt_loop())
        self.assertEqual(self._fights(task), ["黑豹暗域#6", "孔雀暗域#4", "神龙暗域#3"])

    def test_help_in_region_sweeps_highest_hp_before_moving_on(self):
        """帮打区内模式：本区先打血量最高的怪（血量未知垫底），本区每只一轮只打一次
        （attempted 防止钉在最高血量怪上），扫完本区再换区；限额内可再扫一轮。"""
        monsters = {"神龙暗域": {0: 30, 1: 90, 2: None}, "孔雀暗域": {3: 70}}
        task = self._task(monsters)
        task.config.update({"Help Target Selection": "区内优先高血量", "After Round": "帮打",
                            "Refight Cap": 2})
        task._ledger.data["p1_done"] = True
        self.assertTrue(task._hunt_loop())
        lap = ["神龙暗域#2", "神龙暗域#1", "神龙暗域#3", "孔雀暗域#4"]
        self.assertEqual(self._fights(task), lap + lap)

    def test_help_refreshes_remaining_cards_between_fights(self):
        region = "神龙暗域"
        monsters = {region: {0: 20, 1: 50, 2: 70}}
        task = self._task(monsters)
        task.config.update({"Help Target Selection": "按卡位", "Help Low HP First": True,
                            "Refight Cap": 1, "After Round": "帮打"})
        task._ledger.data["p1_done"] = True
        def fight(card, key, **kwargs):
            task.events.append(("fight", key))
            if card['idx'] == 0:
                monsters[region][2] = 5
            return "ok", 100

        task.fight_card = fight
        self.assertTrue(task._hunt_loop())
        self.assertEqual(self._fights(task), [f"{region}#1", f"{region}#3", f"{region}#2"])
        self.assertEqual(task._ledger.used("elite"), 3)

    def test_legacy_help_uses_slots_without_reading_health(self):
        task = self._task({"孔雀暗域": {0: None, 1: 2}})
        task.config.pop("Help Low HP First")
        task.config.update({"Help Target Selection": "按卡位", "Refight Cap": 1, "After Round": "帮打"})
        task._ledger.data["p1_done"] = True
        task._report_card_hp = lambda card: self.fail("按卡位帮打不应读取血量")
        self.assertTrue(task._hunt_loop())
        self.assertEqual(self._fights(task), ["孔雀暗域#1", "孔雀暗域#2"])

    def test_default_help_drops_card_defeated_during_previous_fight(self):
        region = "神龙暗域"
        monsters = {region: {0: 90, 1: 100, 2: 100}}
        task = self._task(monsters)
        task.config.update({"Help Target Selection": "按卡位", "After Round": "帮打", "Refight Cap": 1})
        task._ledger.data["p1_done"] = True
        fight = task.fight_card

        def finish_with_guildmate(card, key, **kwargs):
            monsters[region].pop(1, None)
            return fight(card, key, **kwargs)

        task.fight_card = finish_with_guildmate
        task._report_card_hp = lambda card: self.fail("按卡位帮打时无需读取血量")
        self.assertTrue(task._hunt_loop())
        self.assertEqual(self._fights(task), [f"{region}#1", f"{region}#3"])
