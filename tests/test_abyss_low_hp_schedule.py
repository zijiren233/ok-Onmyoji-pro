"""从主循环回放个人奖励名额、怪物详情和结算后的实时血量变化。"""

import unittest

from tests._support import requires_ok
from tests.test_abyss_shadows import _fake_task, all_modes


DRAGON = "神龙暗域"
PEACOCK = "孔雀暗域"
WHITE = "白藏主暗域"
PANTHER = "黑豹暗域"


@requires_ok
class LowHpScheduleTest(unittest.TestCase):
    def _task(self, health, tactic, after="回打达标", **config):
        task = _fake_task()
        task.config.update({"Elite Mode": "自定义成绩", "Elite Score": 1, "Elite Low HP Skip": "30",
                            "Low HP Tactic": tactic,
                            "After Round": after, "Target Selection": "跨区优先高血量",
                            # 本夹具断言帮打按卡位补打顺序；帮打血量优先另有专门引用测试
                            "Help Target Selection": "按卡位", **config})
        task.enter_region = lambda _: True
        task.wait_assembly = lambda: "ready"
        task._ledger_load = task._close_report_if_open = lambda: None
        task._close_monster_page = lambda: True
        task.battles = []
        task.after_battle = lambda *args: None
        task.report_hp = health

        def select(region):
            task.selected = region
            return True

        def alive(region):
            select(region)
            return [task.CARDS[i] for i in health.get(region, {})]

        def click(x, y, **_):
            card = next(c for c in task.CARDS if c["click"] == (x, y))
            task.selected_idx = card["idx"]
            task.texts = [(0.33, 0.242, task.TYPE_ZH[card["type"]])]

        # fight_card 保留真实逻辑：怪物页读血量、延后或开打，由 _fight_target 产生单场目标。
        def battle(card, key, early_exit, tap, require_reward, can_claim):
            target = task._fight_target(card["type"], key, early_exit=early_exit, tap=tap)
            task.battles.append((key, target))
            damage = task.after_battle(key, target)
            if damage is None:
                damage = target if target is not None else 1
            return "ok", damage

        task._switch_region_via_report = select
        task._alive_cards = alive
        task._report_card_hp = lambda card: task.report_hp[task.selected][card["idx"]]
        task._read_hp = lambda: health[task.selected][task.selected_idx]
        task.click_relative = click
        task._fight_from_page = battle
        return task

    def test_all_below_threshold_pre_defers_from_report_and_fights_healthiest_first(self):
        """两类残血新怪都低于阈值：首扫只读战报直接延后、不开怪物页；补扫跨区比较，
        从血量最高的怪打起。"""
        health = {DRAGON: {0: 12}, PEACOCK: {0: 20}}
        task = self._task(health, "延后补打")
        opens = []
        base_click = task.click_relative

        def counting_click(x, y, **kw):
            opens.append((x, y))
            return base_click(x, y, **kw)

        task.click_relative = counting_click
        self.assertTrue(task._hunt_loop())
        self.assertEqual(task.battles, [(f"{PEACOCK}#1", 10_000), (f"{DRAGON}#1", 10_000)])
        self.assertEqual(len(opens), 2)       # 首扫零开页：延后判定全部来自战报血量

    def test_healthy_new_reward_first_then_tactic_decides_who_to_fight(self):
        healthy, low, previous = f"{WHITE}#1", f"{DRAGON}#1", f"{PEACOCK}#1"
        for tactic, tail in (("摸一下", [(low, 1), (previous, 6_000), (low, 9_999)]),
                             ("延后补打", [(previous, 6_000), (low, 10_000)])):
            with self.subTest(tactic=tactic):
                task = self._task({DRAGON: {0: 12}, PEACOCK: {0: 74}, WHITE: {0: 90}}, tactic)
                task._ledger.fought(previous, "elite", 4_000, reward=True)
                self.assertTrue(task._hunt_loop())
                self.assertEqual(task.battles, [(healthy, 10_000), *tail])
                self.assertEqual(task._ledger.used("elite"), 3)

    def test_tap_all_new_lows_before_refights_and_reread_hp_after_each_fight(self):
        health = {DRAGON: {0: 28}, PEACOCK: {0: 9}, WHITE: {0: 72}, PANTHER: {0: 50}}
        low1, low2, old1, old2 = (f"{r}#1" for r in (DRAGON, PEACOCK, WHITE, PANTHER))
        task = self._task(health, "摸一下")
        task._ledger.fought(old1, "elite", 7_000, reward=True)
        task._ledger.fought(old2, "elite", 2_000, reward=True)

        def other_player_hits(key, _):
            if key == old1:
                health[PANTHER][0] = 2

        task.after_battle = other_player_hits
        self.assertTrue(task._hunt_loop())
        self.assertEqual(task.battles, [(low1, 1), (low2, 1), (old1, 3_000), (low1, 9_999),
                                       (low2, 9_999), (old2, 8_000)])
        self.assertEqual(task._ledger.used("elite"), 4)

    def test_exit_or_help_only_never_inserts_a_score_refight(self):
        low, previous = f"{DRAGON}#1", f"{PEACOCK}#1"
        for tactic, initial in (("摸一下", 1), ("延后补打", 10_000)):
            for after in ("退出", "帮打"):
                with self.subTest(tactic=tactic, after=after):
                    task = self._task({DRAGON: {0: 15}, PEACOCK: {0: 65}}, tactic, after,
                                      **{"Refight Cap": 2})
                    task._ledger.fought(previous, "elite", 300, reward=True)
                    self.assertTrue(task._hunt_loop())
                    help_fights = [(low, None), (previous, None)] if after == "帮打" else []
                    self.assertEqual(task.battles, [(low, initial), *help_fights])

    def test_full_reward_quota_allows_refights_but_never_taps_a_new_card(self):
        past, new = f"{PEACOCK}#1", f"{DRAGON}#1"
        for tactic in ("摸一下", "延后补打"):
            with self.subTest(tactic=tactic):
                task = self._task({DRAGON: {0: 12}, PEACOCK: {0: 16}}, tactic)
                task._ledger.fought(past, "elite", 1, reward=True)
                task._ledger.close_type("elite", 6)
                self.assertTrue(task._hunt_loop())
                self.assertEqual(task.battles, [(past, 9_999)])
                self.assertNotIn(new, task._fought_run)
                self.assertEqual(task._ledger.used("elite"), 6)

    def test_finishing_by_timer_or_kill_never_uses_the_one_point_target(self):
        first, second = f"{DRAGON}#1", f"{PEACOCK}#1"
        for mode in ("限时打满", "打死为止"):
            for tactic in ("摸一下", "延后补打"):
                with self.subTest(mode=mode, tactic=tactic):
                    task = self._task({DRAGON: {0: 8}, PEACOCK: {0: 3}}, tactic,
                                      **{**all_modes(mode), "Refight Cap": 1})
                    self.assertTrue(task._hunt_loop())
                    self.assertEqual(task.battles, [(first, None), (second, None)])
                    self.assertEqual(task._ledger.used("elite"), 2)

    def test_disabled_threshold_or_unknown_detail_hp_uses_normal_target(self):
        for threshold, hp in ((0, 0), (30, None), (30, 30)):
            for tactic in ("摸一下", "延后补打"):
                with self.subTest(threshold=threshold, hp=hp, tactic=tactic):
                    task = self._task({DRAGON: {0: hp}}, tactic, **{"Elite Low HP Skip": str(threshold)})
                    self.assertTrue(task._hunt_loop())
                    self.assertEqual(task.battles, [(f"{DRAGON}#1", 10_000)])

    def test_unknown_refight_hp_does_not_outrank_known_hp_after_a_tap(self):
        first, unknown, new = f"{PEACOCK}#1", f"{DRAGON}#1", f"{WHITE}#1"
        task = self._task({DRAGON: {0: None}, PEACOCK: {0: 12}, WHITE: {0: 8}}, "摸一下")
        for key in (first, unknown):
            task._ledger.fought(key, "elite", 300, reward=True)
        task._ledger.rec(unknown, "elite")["hp"] = 98
        self.assertTrue(task._hunt_loop())
        self.assertEqual(task.battles, [(new, 1), (first, 9_700), (new, 9_999), (unknown, 9_700)])

    def test_without_low_hp_round_normal_refight_keeps_its_score_gap_priority(self):
        fresh, high_hp, close_to_score = f"{PEACOCK}#1", f"{DRAGON}#1", f"{DRAGON}#2"
        for threshold, hp in ((0, 5), (30, 45)):
            with self.subTest(threshold=threshold):
                task = self._task({DRAGON: {0: 91, 1: hp}, PEACOCK: {0: 82}}, "摸一下",
                                  **{"Elite Low HP Skip": str(threshold)})
                task._ledger.fought(high_hp, "elite", 1, reward=True)
                task._ledger.fought(close_to_score, "elite", 9_000, reward=True)
                self.assertTrue(task._hunt_loop())
                self.assertEqual(task.battles, [(fresh, 10_000), (close_to_score, 1_000), (high_hp, 9_999)])

    def test_unscored_healthy_reward_retry_does_not_enter_the_low_hp_round(self):
        fresh, high, close = f"{PEACOCK}#1", f"{DRAGON}#1", f"{DRAGON}#2"
        task = self._task({DRAGON: {0: 91, 1: 55}, PEACOCK: {0: 99}}, "摸一下")
        task._ledger.fought(high, "elite", 1, reward=True)
        task._ledger.fought(close, "elite", 9_000, reward=True)
        task.after_battle = lambda key, target: 0 if key == fresh and len(task.battles) == 1 else None
        self.assertTrue(task._hunt_loop())
        self.assertEqual(task.battles, [(fresh, 10_000), (fresh, 10_000), (close, 1_000), (high, 9_999)])

    def test_hit_once_mode_finishes_all_twelve_rewards_without_a_second_stage(self):
        health = {r: dict(enumerate((3, 100, None, 25, 60, 29))) for r in (DRAGON, PEACOCK, WHITE, PANTHER)}
        for after in ("退出", "回打达标", "帮打", "回打达标后帮打"):
            with self.subTest(after=after):
                task = self._task(health, "延后补打", after, **{
                    **all_modes("摸一下"),
                    **dict.fromkeys(("Elite Low HP Skip", "General Low HP Skip", "Boss Low HP Skip"), "0"),
                    "General Tier": "不打", "Boss Tier": "不打", "Target Selection": "按卡位",
                })
                task._read_hp = lambda: self.fail("独立摸一下无需比对怪物详情血量")
                task._stage = lambda stage: self.fail(f"独立摸一下完成后不应进入 {stage}")
                self.assertTrue(task._hunt_loop())
                self.assertEqual(len(task.battles), 12)
                self.assertEqual(len({key for key, target in task.battles if target == 1}), 12)
                self.assertEqual({t: task._ledger.used(t) for t in task.QUOTA}, task.QUOTA)
                self.assertFalse(task._ledger.data.get("low_hp_round", False))
                task.battles.clear()
                self.assertTrue(task._hunt_loop(("scene", WHITE)))
                self.assertFalse(task.battles)

    def test_hit_once_mode_resumes_earned_slots_and_requires_positive_damage(self):
        task = self._task({DRAGON: {5: 99}, PEACOCK: {5: 1}}, "摸一下", "帮打",
                          **{**all_modes("摸一下"), "Refight Cap": 1})
        task._ledger.fought(f"{DRAGON}#6", "boss", 1, reward=True)
        task.after_battle = lambda key, target: 0 if len(task.battles) == 1 else 1
        self.assertTrue(task._hunt_loop(("scene", PEACOCK)))
        self.assertEqual(task.battles, [(f"{PEACOCK}#6", 1)] * 2)
        self.assertEqual(task._ledger.used("boss"), 2)
