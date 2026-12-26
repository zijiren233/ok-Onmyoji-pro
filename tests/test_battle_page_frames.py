from unittest.mock import Mock

from tests._vision_frames import VisionFrameTest, requires_local_frames


class BattlePageFrameTest(VisionFrameTest):
    def replay_lineup(self, task, number):
        """记录任务实际搜到的锁。固定原帧，点击未锁图标后仍应保持未确认。"""
        self.set_frame(number)
        task.wait_until = lambda check, **_: check()
        self.replay_wait_ocr(task)
        task.wait_click_ocr = lambda match, box, **_: bool(task.ocr(match=match, box=box))
        task._time_up = task._stamina_recent = lambda: False
        task.click, task._grind_rest = Mock(), Mock()
        reads = []
        lock = task.Lock_team

        def read(*args, **kwargs):
            confirmed = lock(*args, **kwargs)
            reads.append(confirmed)
            return confirmed

        task.Lock_team = read
        return reads

    def assert_lineup_replay(self, reads, click, locked):
        if locked:
            self.assertEqual(reads, [True])
            click.assert_not_called()
        else:
            self.assertEqual(reads, [False, False])
            self.assertTrue(click.called)
            self.assertTrue(all('Not_Lock' in call.args[0].name for call in click.call_args_list))

    def test_hero_and_goryou_check_the_visible_lock_before_challenging(self):
        from src.tasks.GoryouRealmTask import GoryouRealmTask
        from src.tasks.HeroTask import HeroTask

        for cls, number, locked in ((HeroTask, '11', True), (HeroTask, '63', False),
                                    (GoryouRealmTask, '124', True), (GoryouRealmTask, '125', False)):
            with self.subTest(task=cls.__name__, frame=number):
                task = self.task(cls)
                task.config['AttackNumber'] = 2
                reads = self.replay_lineup(task, number)
                task.prepare_battle = Mock(return_value='battle')
                task.Find_finish = Mock(return_value=1)
                self.assertTrue(task.battle())
                self.assertEqual(task.Find_finish.call_count, 2)
                self.assert_lineup_replay(reads, task.click, locked)

    def test_personal_raid_checks_its_board_lock_before_opening_the_card(self):
        from src.tasks.RealmRaidTask import RealmRaidTask, _RaidSessionState

        for number, locked in (('41', True), ('128', False)):
            with self.subTest(frame=number):
                task = self.task(RealmRaidTask)
                reads = self.replay_lineup(task, number)
                task.sleep = Mock()
                task.wait_feature = task.wait_click_feature = lambda name, box, threshold, **_: task.find_one(
                    name, box=box, threshold=threshold)
                task.click_relative = lambda *args, **kw: self.set_frame('129c')
                task._raid_cap_hit = lambda _: False
                task._wait_raid_entry = lambda: 'settled'
                state = _RaidSessionState(attack_num=2)
                for target in (1, 2):
                    self.set_frame(number)
                    x, y = task._rect_random_point(task._PERSONAL_GROUP_ROWS[target])
                    self.assertEqual(task._enter_raid_target(state, target, x, y), 'entered')
                self.assert_lineup_replay(reads, task.click, locked)

    def test_bondling_search_and_catch_read_the_lock_on_their_own_page(self):
        from src.tasks.BondlingTask import BondlingTask

        for number, catch in (('102', False), ('44', True)):
            with self.subTest(frame=number):
                task = self.task(BondlingTask)
                task.config.update({'AttackNumber': 2, 'Bondling Class': '月魔兔', 'Bondling Mode': '中级盘子'})
                reads = self.replay_lineup(task, number)
                task.count = task.trigger_count = 1
                task._cap_hit = lambda *args: False
                task._wait_battle_entry = lambda **kw: 'result'
                if catch:
                    task._prepare_catch = task._confirm_low_plates = lambda: True
                    task._catch_battle_wait = Mock(return_value=True)
                    self.assertEqual(task._run_catch(), 'done')
                    self.assertEqual(task._catch_battle_wait.call_count, 2)
                else:
                    task.Find_finish = Mock(return_value=1)
                    self.assertTrue(task._run_search())
                    self.assertEqual(task.Find_finish.call_count, 2)
                self.assert_lineup_replay(reads, task.click, catch)

    def test_solo_dungeon_entry_selects_the_visible_layer(self):
        from src.tasks.AwakeTask import AwakeTask
        from src.tasks.SoulZonesTask import SoulZonesTask

        cases = (
            (AwakeTask, 'Awake Zones', '壹层', '25', '25b', True),
            (AwakeTask, 'Awake Zones', '拾层', '25', '25c', True),
            (SoulZonesTask, 'Soul Zones', '悲鸣', '29', '29b', True),
            (SoulZonesTask, 'Soul Zones', '虚无', '29', '29c', True),
            (SoulZonesTask, 'Soul Zones', '虚无', '29', '29b', False),
        )
        for cls, key, layer, towers, layers, visible in cases:
            with self.subTest(layer=layer, frame=layers):
                self.set_frame('49')
                task = self.task(cls)
                task.config.update({'UserStatus': '单人', key: layer})
                self.replay_wait_ocr(task)
                task.open_buff = task.into_explore = task.click_explore_entrance = Mock()
                task.sleep = task._swipe = task.info_set = Mock()

                def enter(name, box, threshold, **_):
                    hit = task.find_one(name, box=box, threshold=threshold)
                    if hit:
                        self.set_frame(towers)
                    return hit

                task.wait_click_feature = enter
                task.click_relative = lambda *args, **kwargs: self.set_frame(layers)
                task.click_box = Mock()
                self.assertEqual(task.dungeon_page(), visible)
                selected = [call.args[0].name.removeprefix('开') for call in task.click_box.call_args_list]
                self.assertEqual(selected, [layer] if visible else [])

    def test_bondling_areas_and_selected_plate(self):
        from src.tasks.BondlingTask import BondlingTask

        task = self.task(BondlingTask)
        self.replay_wait_ocr(task)
        task.wait_until = lambda condition, **_: condition()
        for number, expected in (("102", "search"), ("44", "catch"), ("103", "area"),
                                 ("44b", "preset"), ("144a", "settings"), ("145", "settings"),
                                 ("302", "summon"), ("303", "shop"), ("309", "reward"),
                                 ("01", None), ("49", None), ("175", None)):
            self.set_frame(number)
            self.assertEqual(task._stone_screen(), expected, number)
            self.assertEqual(task._ensure_search_ui(recover=False), expected == "search", number)
            self.assertEqual(task._ensure_catch_ui(), expected == "catch", number)
        for area, box in task.AREA_BOXES.items():
            self.assert_ocr(task, "103", area, box)
        for number, selected in (("144a", "低级盘子"), ("144b", "高级盘子"),
                                 ("144c", "中级盘子"), ("145", "中级盘子")):
            self.set_frame(number)
            self.assertEqual([mode for mode, pos in task.SETTINGS_PLATE_POS.items()
                              if task._is_circle_checked(pos)], [selected], number)
        task.click_relative = Mock()
        self.assertFalse(task._select_default_plate("低级盘子"))
        task.click_relative.assert_called_once()

    def test_bondling_navigation_checks_resource_at_its_own_page(self):
        from src.tasks.verify.battle import VerifyBondlingPage

        task = self.task(VerifyBondlingPage)
        self.replay_wait_ocr(task)
        task.wait_until = lambda condition, **_: condition()
        task.config["Bondling Class"] = "月魔兔"
        self.set_frame("102")
        task.in_home_and_back = task.Back_Home = task.back_home_checked = task.snapshot = Mock()
        task.Bondling_page = Mock(return_value=True)
        task.click_relative = lambda *_, **__: self.set_frame("103")
        task.click_rect_random = lambda *_, **__: self.set_frame("102")
        self.assertTrue(task.verify())
        self.assertEqual(task._stone_count(), 12)

    def test_bondling_entry_and_region_require_the_foreground_page(self):
        from src.tasks.BondlingTask import BondlingTask

        task = self.task(BondlingTask)
        self.replay_wait_ocr(task)
        task.wait_until = lambda condition, **_: condition()
        task.snapshot = Mock()
        task.into_explore = Mock(return_value=False)
        task.wait_click_feature = task.click_rect_random = Mock()
        self.assertFalse(task.Bondling_page())
        task.wait_click_feature.assert_not_called()
        for number in ("01", "44b", "144a", "302", "303"):
            self.set_frame(number)
            self.assertFalse(task._bondling_ui_confirm(), number)

        # 选择平安京后仍返回逢魔之原，左侧按钮显示目的地「平安京」。
        self.set_frame("301")
        task.config["Bondling Class"] = "火灵"
        task.click_relative = lambda *_, **__: self.set_frame("103")
        task.click_rect_random = Mock(side_effect=lambda *_, **__: self.set_frame("301"))
        self.assertFalse(task._goto_area())
        self.assertEqual(task.click_rect_random.call_count, 2)

    def test_bondling_region_with_unreadable_arrow_only_previews_the_slot(self):
        from src.tasks.BondlingTask import BondlingTask

        task = self.task(BondlingTask)
        task.config["Bondling Class"] = "狐火"
        task.wait_until = lambda condition, **_: condition()
        self.replay_wait_ocr(task)
        original_ocr = task.ocr
        self.set_frame("301")
        arrow_boxes = [task.box_of_screen(*rect) for rect in task.AREA_LINK_BOXES]

        def obscured_arrow(*args, box, **kwargs):
            if any((box.x, box.y) == (arrow.x, arrow.y) for arrow in arrow_boxes):
                return []
            return original_ocr(*args, box=box, **kwargs)

        task.ocr = obscured_arrow
        task.click_relative = Mock(side_effect=lambda *a, **_: self.set_frame("103" if a == (.065, .905) else "302"))
        task.click_rect_random = Mock(side_effect=lambda *_, **__: self.set_frame("301"))
        self.assertTrue(task._goto_area())
        self.assertEqual([call.args for call in task.click_relative.call_args_list],
                         [(.065, .905), task.BALL_SLOTS[task.CLASS_SLOT["狐火"]]])
        self.assertEqual([call.args[0] for call in task.click_rect_random.call_args_list],
                         [task.AREA_CLICK_RECTS["逢魔之原"], task.SUMMON_CLOSE_BOX])

    def test_hero_entry_leads_to_its_own_challenge_page(self):
        from src.tasks.HeroTask import HeroTask

        task = self.task(HeroTask)
        self.replay_wait_ocr(task)
        task.into_explore = Mock()
        task.wait_click_feature = Mock(return_value=True)
        task.battle = Mock(return_value=True)
        for hero, entry, detail in (("藤原道长", "10", "11"), ("源赖光", "62", "63")):
            with self.subTest(hero=hero):
                task.config["Hero"] = hero
                self.set_frame(entry)
                self.assertTrue(task.hero_page())
                self.assertEqual(task.israikou, hero == "源赖光")

                def enter_detail(match, box, **_):
                    hit = task.ocr(match=match, box=box)
                    if hit:
                        self.set_frame(detail)
                    return hit

                task.wait_click_ocr = enter_detail
                self.assertTrue(task.battle_page())

    def test_already_completed_hunt_and_area_boss_limit(self):
        import os
        from tempfile import TemporaryDirectory

        from src.tasks.AreaBossTask import AreaBossTask
        from src.tasks.HuntTask import HuntTask

        hunt = self.task(HuntTask)
        self.replay_wait_ocr(hunt)
        hunt.sleep = Mock()
        hunt.click_rect_random = Mock(side_effect=AssertionError("次数用尽时不应开战"))
        self.set_frame('78')
        self.assertTrue(hunt.battle())
        boss = self.task(AreaBossTask)
        self.replay_wait_ocr(boss)
        # 当天已打名单写到临时目录，不碰真实的配置目录；按天缓存的「打过的」「今日用完」也不带进带出
        state_dir = self.enterContext(TemporaryDirectory())
        boss.day_state_path = lambda name: os.path.join(state_dir, name)
        self.assertEqual(os.path.dirname(boss.day_state_path(boss.FOUGHT_STATE_FILE)), state_dir)
        for name, value in (('_capped_day', None), ('_fought', None)):
            self.addCleanup(setattr, AreaBossTask, name, getattr(AreaBossTask, name))
            setattr(AreaBossTask, name, value)
        for frame, expected in (("71", True), ("01", False)):
            self.set_frame(frame)
            self.assertEqual(boss._boss_daily_cap_toast(), expected)
        self.set_frame('48')
        boss.ocr_and_click = lambda pattern, *args, box, **kw: bool(boss.ocr(match=pattern, box=box))
        boss.wait_click_feature = lambda name, **kw: bool(boss.find_one(name, box=kw['box']))
        boss.wait_click_ocr = lambda match, **kw: bool(boss.ocr(match=match, box=kw['box']))
        boss.click_rect_random = Mock(side_effect=AssertionError("筛选页未打开时不应点鬼王卡片"))
        boss._today_left = lambda: None   # 「今日挑战」预检另有真实帧用例，这里只看列表打不开时的收尾
        self.assertFalse(boss.Battle())

    def test_duel_rank_needs_two_consecutive_lobby_readings(self):
        from src.tasks.DuelTask import DUEL_RANKS, DuelTask

        task = self.task(DuelTask)
        self.set_frame("33")
        frames_read = []

        def replay_rank(condition, **_):
            for frame in ("33", "115", "33", "33"):
                self.set_frame(frame)
                frames_read.append(frame)
                if rank := condition():
                    return rank

        task.wait_until = replay_rank
        task.click_rect_random = Mock()
        self.assertEqual(task._current_rank_idx(), DUEL_RANKS.index("七段"))
        self.assertEqual(frames_read, ["33", "115", "33", "33"])
        task.click_rect_random.assert_not_called()

    def test_duel_target_prevents_matching_on_confirmed_goal_or_unreadable_rank(self):
        from src.tasks.DuelTask import DUEL_RANKS, DuelTask

        for index, expected in ((DUEL_RANKS.index("七段"), True), (-1, False)):
            with self.subTest(index=index):
                self.set_frame("33")
                task = self.task(DuelTask)
                self.replay_wait_ocr(task)
                task.config["Duel"] = "七段"
                task._time_up = Mock(return_value=False)
                task._current_rank_idx = Mock(return_value=index)
                task.Back_Home = Mock()
                task.click_rect_random = Mock(side_effect=AssertionError("不应开始匹配"))
                self.assertEqual(task.battle(), expected)
                task.Back_Home.assert_called_once()

    def test_duel_equipment_prompt_and_two_result_screens(self):
        from src.tasks.DuelTask import DuelTask

        task = self.task(DuelTask)
        self.replay_wait_ocr(task)
        self.set_frame("115")
        selected = []

        def read_button(match, box, **_):
            selected.extend(hit.name for hit in task.ocr(match=match, box=box))
            return selected

        task.wait_click_ocr = read_button
        task._dismiss_passive_popup()
        self.assertEqual(selected, ["忽略"])
        task.sleep = task._bump = Mock()
        task.click_rect_random = Mock()

        for frames, result, taps in (
                (("119a", "119b", "33"), 1, 2),
                (("65", "33"), 2, 1),
                (("119b", "33"), 3, 0),
                (("119a", "118"), 3, 1)):
            with self.subTest(frames=frames):
                def replay_results(condition, **_):
                    for frame in frames:
                        self.set_frame(frame)
                        if state := condition():
                            return state
                task.wait_until = replay_results
                task.click_rect_random.reset_mock()
                task._bump.reset_mock()
                self.assertEqual(task._duel_find_finish(60), result)
                self.assertEqual(task.click_rect_random.call_count, taps)
                task._bump.assert_called_once_with({1: "win", 2: "lose", 3: "timeout_fight"}[result])

    def test_duel_requires_the_lobby_to_match_and_battle_to_mark(self):
        from src.tasks.DuelTask import DuelTask

        for page, expected_matches in (("118", 0), ("33", 1)):
            with self.subTest(page=page):
                self.set_frame(page)
                task = self.task(DuelTask)
                task.config.update({"Duel": "一段", "AttackNumber": 1, "Green Enable": 1})
                self.replay_wait_ocr(task)
                task._time_up = Mock(return_value=False)
                task._dismiss_passive_popup = task.wait_click_feature = Mock(return_value=True)
                task._wait_confirm_then_battle = Mock(return_value=True)
                task.change_auto = Mock(return_value=True)
                task._duel_find_finish = Mock(return_value=1)
                task.click_rect_random = Mock()
                task.sleep = task.Back_Home = task._grind_rest = Mock()
                self.assertEqual(task.battle(), bool(expected_matches))
                taps = [c.args[0] for c in task.click_rect_random.call_args_list]
                self.assertEqual(taps.count((0.92, 0.81, 0.95, 0.88)), expected_matches)
                # 每场开战后都确认一次自动（开场可能沿用上一场的手动）；绿标由它在确认自动后点
                self.assertEqual(task.change_auto.call_count, expected_matches)
                self.assertNotIn(task.green_rects[1], taps)

    @requires_local_frames('343', '321', '118')
    def test_duel_manual_opening_switches_to_auto(self):
        """斗技开场 343 实帧左下读「手动」：连续三张新帧一致才点「手动」，读回「自动」才算切换成功；
        开战瞬间一闪而过的「手动」不够三帧，不点。进攻阵容确认页 118 读不到战斗控件。"""
        from src.tasks.DuelTask import DuelTask

        for frames, expected in ((('343', '343', '343', '321'), ['手动']), (('343', '343', '321'), [])):
            with self.subTest(frames=frames):
                task = self.task(DuelTask)
                clicks = []
                self.set_frame('118')
                self.assertFalse(task.battle_controls_visible())
                task.click = lambda button, **_: clicks.append(button.name)

                def replay(check, **_):
                    for page in frames:
                        self.set_frame(page)
                        self.executor.frame = self.executor.frame.copy()
                        if state := check():
                            return state

                task.wait_until = replay
                self.assertTrue(task.change_auto())
                self.assertEqual(clicks, expected)

    def test_login_button_and_announcement(self):
        from src.tasks.AutoLoginTask import AutoLoginTask

        task = self.task(AutoLoginTask)
        self.assert_ocr(task, "92", "进入游戏", (0.41, 0.78, 0.58, 0.88))
        self.assert_ocr(task, "93", "游戏公告", (0, 0, 0.24, 0.81))
