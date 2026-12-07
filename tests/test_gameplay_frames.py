"""用游戏截图回放组队、副本、探索和罪狱试炼的页面识别。"""

from unittest.mock import Mock, patch

from tests._support import OK_AVAILABLE
from tests._vision_frames import VisionFrameTest

if OK_AVAILABLE:
    from src.config import config
    from src.feature_boxes import BOX
    from src.tasks.AwakeTask import AwakeTask
    from src.tasks.ExperienceYoukaiTask import ExperienceYoukaiTask
    from src.tasks.ExplorationTask import ExplorationTask
    from src.tasks.GameEventsBattleTask import GameEventsBattleTask
    from src.tasks.GoryouRealmTask import GoryouRealmTask
    from src.tasks.NianBeastTask import NianBeastTask
    from src.tasks.SekijiTask import SekijiTask
    from src.tasks.SoulZonesTask import SoulZonesTask
    from src.tasks.feature_mask import apply_feature_masks


class GameplayFrameTest(VisionFrameTest):
    def test_courtyard_team_dock_template_from_cold_cache(self):
        from ok.feature.FeatureSet import FeatureSet
        source = self.executor.feature_set
        cold = FeatureSet(False, source.coco_json, 0.002, 0.002, template_folder=source.template_folder)
        with patch.object(self.executor, 'feature_set', cold):
            task = self.task(SekijiTask)
            for number, expected in (('154', True), ('155', False), ('49', False)):
                self.assert_template(task, number, 'Home_Team', task.DOCK_TEAM_TPL_BOX, expected, 0.8)

    def test_exploration_dock_and_dungeon_titles(self):
        for cls, entry, title, title_box, numbers in [
                (AwakeTask, 'Exploration_Awake', '觉醒|之塔', (0.11, 0, 0.24, 0.1), ['25', '25c', '72']),
                (SoulZonesTask, 'Exploration_Soul', '御魂', (0.11, 0, 0.17, 0.1), ['29', '29c', '157']),
                (GoryouRealmTask, 'Exploration_GoryouRealm', '御灵|之境', (0.11, 0, 0.24, 0.1), ['06', '061', '125'])]:
            task = self.task(cls)
            for number in ['48', '49', '175']:
                visible = number == '49' or (number == '48' and cls is not GoryouRealmTask)
                self.assert_template(task, number, entry, BOX['bottom'], visible)
            self.assert_ocr(task, '48', title, title_box, False)
            for number in numbers:
                self.assert_ocr(task, number, title, title_box)

    def test_soul_and_awake_layers(self):
        soul = self.task(SoulZonesTask)
        layers = (0.06, 0.10, 0.17, 0.97)
        for number in ('29b', '29c', '157'):
            self.assert_ocr(soul, number, '悲鸣', layers)
            self.assert_ocr(soul, number, '虚无', layers, number != '29b')
            self.assert_ocr(soul, number, '挑战', (0.87, 0.79, 0.98, 0.90))
        awake = self.task(AwakeTask)
        self.assert_ocr(awake, '25b', '壹层', (0.05, 0.1, 0.21, 0.26))
        self.assert_ocr(awake, '25c', '拾层', (0.05, 0.67, 0.21, 0.96))
        goryou = self.task(GoryouRealmTask)
        for number in ('061', '124', '125'):
            self.assert_ocr(goryou, number, '挑战', (0.79, 0.75, 0.93, 0.98))

    def test_room_hub_home_and_battle_are_distinguishable(self):
        task = self.task(SekijiTask)
        task.Back_Home = Mock()
        for number in ('55', '161', '162', '193', '224', '114', '155', '166', '187',
                       '175', '171', '173', '190', '211', '76', '234', '65', '66'):
            with self.subTest(frame=number):
                self.set_frame(number)
                room = number in ('55', '161', '162', '193', '224', '114')
                hub = number in ('155', '166', '187')
                home = number in ('175', '171', '173', '190')
                self.assertEqual(bool(task._still_in_room()), room)
                self.assertEqual(task._recover_disbanded_room(), hub or home)
                self.assertEqual(task.Back_Home.called, hub)
                task.Back_Home.reset_mock()
                if room:
                    self.assert_template(task, number, 'Challenge_Featrue', task.ROOM_CHALLENGE_BOX)

    def test_youkai_cooldown_and_both_result_screens(self):
        task = self.task(ExperienceYoukaiTask)
        for number in ('237', '239', '240', '186', '189', '226'):
            with self.subTest(frame=number):
                self.set_frame(number)
                if number != '240':
                    self.assertEqual(task._hub_item_in_cooldown('经验妖怪'), number in ('237', '239'))
                self.assertEqual(task._attempts_toast_veto(), number in ('239', '240'))
        for number in ('152', '153', '235', '236', '114', '234'):
            self.assert_template(task, number, 'Youkai_Success', task.SUCCESS_BOX,
                                 number not in ('114', '234'))

        task.sleep = Mock()
        task.wait_feature = lambda name, box, threshold, **kw: task.find_one(name, threshold=threshold, box=box)
        self.set_frame('234')
        drum_face = (0.89, 0.79, 0.95, 0.85)
        self.assert_ocr(task, '234', '准备', drum_face)
        task.config['AttackNumber'] = 1

        def replay_wait(condition, **kw):
            for _ in range(3):
                self.executor.frame = self.executor.frame.copy()
                if result := condition():
                    return result
            return None

        task.wait_until = replay_wait
        task._time_up = task._stamina_recent = lambda: False
        task.wait_click_feature = Mock(return_value=True)  # 已接受邀请
        task.change_auto = Mock()
        clicks = []

        def advance(rect):
            clicks.append(rect)
            self.set_frame(('235', '236', '114')[len(clicks) - 1])

        def click_drum(box, **kw):
            h, w = self.executor.frame.shape[:2]
            x1, y1, x2, y2 = drum_face
            self.assertTrue(x1 <= (box.x + box.width / 2) / w <= x2)
            self.assertTrue(y1 <= (box.y + box.height / 2) / h <= y2)
            advance('准备')

        task.click_box = click_drum
        task.click_rect_random = advance
        self.assertTrue(task.Member_battle())
        self.assertEqual(clicks, ['准备', task.LEADER_SETTLE_RECT, task.LEADER_SETTLE_RECT])
        self.assertTrue(task._still_in_room())

    def test_youkai_stuck_result_is_not_a_completed_round(self):
        from src.tasks.GoldYoukaiTask import GoldYoukaiTask

        for cls, frame in ((ExperienceYoukaiTask, '236'), (GoldYoukaiTask, '153')):
            with self.subTest(task=cls.__name__):
                self.set_frame(frame)
                task = self.task(cls)
                task.wait_until = lambda condition, **_: condition()
                task.sleep = task.click_box = task.click_rect_random = Mock()
                self.assertFalse(task._wait_and_click_settle())

    def test_create_experience_room_from_selected_lobby(self):
        task = self.task(ExperienceYoukaiTask)
        self.set_frame('189')
        task.open_hub = task._hub_page_visible
        task.wait_until = lambda condition, **kw: condition() or None
        task.snapshot = Mock()
        task.count = 1
        clicked = []

        def click_box(hit, **kwargs):
            name = (hit[0] if isinstance(hit, list) else hit).name
            clicked.append(name)
            if '创建队伍' in name:
                self.set_frame('163')
            elif '创建' in name:
                self.set_frame('114')

        task.click_box = click_box
        self.assertTrue(task._hub_room())
        self.assertEqual(len(clicked), 3)
        self.assertIn('经验妖怪', clicked[0])
        self.assertIn('创建队伍', clicked[1])
        self.assertIn('创建', clicked[2])
        self.assertTrue(task._still_in_room())
        self.assert_ocr(task, '188', '创建队伍', task.CREATE_TEAM_BOX)

    def test_weekend_sekiji_room_and_nian_match_button(self):
        task = self.task(SekijiTask)
        for number, rotation in [('226', False), ('228', True)]:
            self.set_frame(number)
            self.assertEqual(task._hub_rotation_on(), rotation)
            self.assertTrue(task._target_confirmed('石距', None))
        task.wait_until = lambda condition, **kw: condition() or None
        sequence = iter(('227', '224'))
        task.click_box = lambda *a, **kw: self.set_frame(next(sequence))
        self.assertTrue(task.create_team('石距'))
        self.assertTrue(task._still_in_room())
        self.assert_ocr(task, '229', task.MATCH_BANNER_PATTERN, task.MATCH_BANNER_BOX)
        nian = self.task(NianBeastTask)
        self.assert_ocr(nian, '187', nian.MATCH_BUTTON_PATTERN, nian.MATCH_BUTTON_BOX)
        self.assertTrue(nian._target_confirmed('年兽', None))

    def test_chapter_28_and_boss_priority(self):
        task = self.task(ExplorationTask)
        for number in ('48', '49', '50', '56', '57', '59'):
            with self.subTest(frame=number):
                self.assert_ocr(task, number, '二十八', (0.81, 0.61, 0.95, 0.70), number in ('48', '49'))
                self.assert_ocr(task, number, '探索', (0.68, 0.79, 0.93, 0.94), number == '50')
                self.assertEqual(task._hard_tab_selected(), number == '50')
                self.assertEqual(task._explore_scan(), {'56': 'monster', '57': 'boss'}.get(number))

    def test_trial_home_and_tickets(self):
        task = self.task(GameEventsBattleTask)
        task.executor.config['template_matching'] = config['template_matching']
        task.wait_ocr = lambda box, match, **kw: task.ocr(box=box, match=match)
        for number in ('203', '204', '205', '206', '207', '208', '209', '210', '211'):
            with self.subTest(frame=number):
                self.set_frame(number)
                apply_feature_masks(task, ('GameEvents_Entry',))
                self.assert_template(task, number, 'GameEvents_Entry', task.ENTRY_ICON_BOX,
                                     number in ('203', '204', '205'), threshold=task.ENTRY_ICON_THRESHOLD)
                self.assertEqual(task._event_entry_state(), 'home' if number == '206' else None)
                if number in ('206', '207', '208', '209', '210'):
                    self.assertEqual(task._read_remaining(),
                                     {'206': -1, '207': 300, '208': 300, '209': 300, '210': 299}[number])

    def test_battle_outcome_and_transition_from_victory_to_rewards(self):
        task = self.task(SoulZonesTask)
        task._stamina_recent = lambda: False
        task.sleep = task.snapshot = task._bump = Mock()
        task.wait_until = lambda condition, **kw: condition()
        task.wait_ocr = lambda box, match, **kw: task.ocr(box=box, match=match)
        task.wait_feature = lambda name, box, threshold, **kw: task.find_one(name, threshold=threshold, box=box)
        for number, expected in [('65', 2), ('67', 1), ('194', 1), ('211', 3), ('76', 3),
                                 ('234', 3), ('193', 3), ('190', 3)]:
            with self.subTest(frame=number):
                self.set_frame(number)
                task.click_rect_random = Mock()
                self.assertEqual(task.Find_finish(1), expected)
                self.assertEqual(task.click_rect_random.called, expected != 3)
        self.set_frame('66')
        sequence = iter(('67', '211'))
        task.click_rect_random = lambda *a, **kw: self.set_frame(next(sequence))
        self.assertEqual(task.Find_finish(1), 1)
