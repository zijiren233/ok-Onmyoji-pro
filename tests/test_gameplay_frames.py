"""用游戏截图回放组队、副本、探索和罪狱试炼的页面识别。"""
import re
import time
from unittest.mock import Mock, patch

from tests._support import OK_AVAILABLE
from tests._vision_frames import VisionFrameTest, requires_local_frames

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
    from src.tasks.TrueOrochiTask import TrueOrochiTask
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
                # 御魂页标题是八岐大蛇/业原火共用的到达判据：业原火(补4)与日轮之陨(补5)页同框可读
                (SoulZonesTask, 'Exploration_Soul', '御魂', (0.11, 0, 0.17, 0.1), ['29', '29c', '157', '补4', '补5']),
                (GoryouRealmTask, 'Exploration_GoryouRealm', '御灵|之境', (0.11, 0, 0.24, 0.1), ['06', '061', '125'])]:
            task = self.task(cls)
            for number in ['48', '49', '175']:
                visible = number == '49' or (number == '48' and cls is not GoryouRealmTask)
                self.assert_template(task, number, entry, BOX['bottom'], visible)
            self.assert_ocr(task, '48', title, title_box, False)
            for number in numbers:
                self.assert_ocr(task, number, title, title_box)

    def test_exploration_entry_rechecks_map_and_lantern_after_a_missed_click(self):
        from tests.test_abyss_shadows import _window_clock

        task = self.task(AwakeTask)
        task.wait_until = lambda condition, **_: condition()
        task.sleep = Mock()
        # 第二张仍在庭院时才能补点；已经进入过渡页或副本时不点旧坐标。
        for frames, expected, clicks in (
                (('79', '79', '48'), True, ['Fox_Home_Explore'] * 2),
                (('88', '49'), True, ['Home_Explore']),
                (('89', '25'), False, ['Home_Explore2']),
                (('48',), True, []), (('49',), True, []), (('25',), False, [])):
            with self.subTest(frames=frames):
                self.set_frame(frames[0])
                following = iter(frames[1:])
                task.click_box = Mock(side_effect=lambda *_, **__: self.set_frame(next(following)))
                with _window_clock(task):
                    self.assertEqual(task.into_explore(), expected)
                self.assertEqual([call.args[0].name for call in task.click_box.call_args_list], clicks)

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

    def test_empty_room_frames_never_count_as_a_teammate(self):
        """队长等好友的「到位」判据=队友位里有字。空房实帧（御魂 55/161、觉醒 162、石距 193）
        顶部紧贴「04分5x秒后自动离开」倒计时横幅，不得被读成队友：整窗等不到人、按片重发。"""
        for cls, number in ((SoulZonesTask, '55'), (SoulZonesTask, '161'), (AwakeTask, '162'),
                            (SekijiTask, '193')):
            with self.subTest(task=cls.__name__, frame=number):
                task = self.task(cls)
                task.config.update(UserStatus='队长', **{'Friend 1': '甲', 'Friend 2': '乙'})
                task._invite_one = Mock(return_value=True)
                self.set_frame(number)
                seen = []
                task.wait_until = lambda check, time_out=0, _seen=seen, **kw: _seen.append(check())
                # 固定时钟：这里只验「空位帧不被当成队友」，重发轮数不随真 OCR 耗时浮动
                with patch('src.tasks.mixins.invite.time') as fake:
                    fake.monotonic = lambda: 0.0
                    self.assertIsNone(task._wait_teammates_ready(['甲', '乙']))
                self.assertEqual(seen, [None] * 6)
                # 5 个片间各给两位没到的好友重发一次
                self.assertEqual([call.args[0] for call in task._invite_one.call_args_list], ['甲', '乙'] * 5)

    def test_team_rounds_prepare_each_challenge_and_handle_controls_once(self):
        """队长（好友到齐）/单人多轮：每场点一次房间或选层页的「挑战」，只切一次自动、点一次绿标。
        队长场的房间帧合成「队友位 1 有人+金键」；真蛇单人本就从空房开战（331 金键）。"""
        for cls, role in ((AwakeTask, '队长'), (AwakeTask, '单人'), (SoulZonesTask, '队长'),
                          (TrueOrochiTask, '队长'), (TrueOrochiTask, '单人'), (SekijiTask, '队长')):
            with self.subTest(task=cls.__name__, role=role):
                task = self.task(cls)
                task.config.update(UserStatus=role, AttackNumber=2,
                                   **({'Friend 1': '甲'} if role == '队长' else {}))
                task._time_up = task._stamina_recent = lambda: False
                task._lock_team = task._after_settle = Mock()
                task.Back_Home = task.in_home_and_back = task._exit_with_back_confirm = Mock()
                task.leader_page = task._alone_exit = Mock(return_value=True)
                task.change_auto = Mock()
                task.click_green = Mock()
                page = '25c' if (cls is AwakeTask and role == '单人') else (
                    '331' if cls is TrueOrochiTask else '55')
                if role == '队长':
                    self.set_ready_room(page)
                else:
                    self.set_frame(page)
                start = self.executor.frame.copy()
                taps = []

                def enter(name=None, *, match=None, box, **kw):
                    if match and match.pattern == '挑战':      # 觉醒选层页「挑战」
                        self.assertTrue(task.ocr(match=match, box=box))
                        taps.append((task.count, '挑战'))
                        self.set_frame('234')
                        return True
                    return False

                def replay(check, **kw):
                    for _ in range(1, 6):
                        self.executor.frame = self.executor.frame.copy()
                        if state := check():
                            return state
                    return None

                def finish(_timeout):
                    self.assertEqual(task.battle_entry_state(), 'battle')
                    self.set_image(start.copy())
                    return 1

                task.sleep = Mock()
                task.wait_click_feature = task.wait_click_ocr = enter
                task.wait_until = replay
                task.click_box = Mock(side_effect=lambda box, **kw: taps.append((task.count, box.name))
                                      or self.set_frame('76'))
                task.Find_finish = Mock(side_effect=finish)
                run = task.Alone_battle if role == '单人' else task.leader_battle
                self.assertTrue(run())
                button = '挑战' if page == '25c' else 'Challenge_Featrue'
                self.assertEqual([tap for tap in taps if tap[1] == button], [(1, button), (2, button)])
                task.change_auto.assert_called_once()
                task.click_green.assert_called_once()
                self.assertEqual(task.Find_finish.call_count, 2)

    def test_invited_member_handles_next_battle_settlement_or_disband(self):
        for next_frame in ('76', '66', '175'):
            with self.subTest(next_frame=next_frame):
                self.set_frame('76')
                task = self.task(SoulZonesTask)
                task.config.update(UserStatus='队员', AttackNumber=2)
                task._time_up = task._stamina_recent = lambda: False
                task.Back_Home = task._lock_team = task._after_settle = Mock()
                task.wait_click_feature = Mock(return_value=False)

                def wait_current(check, **kw):
                    if kw['time_out'] == task.MEMBER_READY_WAIT and task.count == 2:
                        self.set_frame(next_frame)
                    return check()

                task.wait_until = wait_current
                task.Find_finish = Mock(side_effect=lambda _: self.set_frame('55') or 1)
                task.change_auto = Mock()
                task.click_green = Mock()
                self.assertTrue(task.Member_battle())
                task.change_auto.assert_called_once()
                self.assertEqual(task.click_green.call_count, int(next_frame == '76'))
                self.assertEqual(task.Find_finish.call_count, 1 if next_frame == '175' else 2)

    def test_room_hub_home_and_battle_are_distinguishable(self):
        task = self.task(SekijiTask)
        task.Back_Home = Mock()
        for number in ('55', '161', '162', '193', '224', '114', '155', '166', '187',
                       '175', '171', '173', '190', '211', '76', '234', '65', '66', '347'):
            with self.subTest(frame=number):
                self.set_frame(number)
                room = number in ('55', '161', '162', '193', '224', '114', '347')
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
        self.set_frame('234')
        drum_face = (0.89, 0.79, 0.95, 0.85)
        self.assert_ocr(task, '234', '准备', drum_face)
        task.config['AttackNumber'] = 1

        def replay_wait(condition, **kw):
            for _ in range(4):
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
        task.change_auto.assert_not_called()
        self.assertEqual(clicks, ['准备', task.LEADER_SETTLE_RECT, task.LEADER_SETTLE_RECT])
        self.assertTrue(task._still_in_room())

    def test_youkai_preparation_applies_controls_only_after_entering_battle(self):
        for count, landing in ((1, '76'), (2, '76'), (1, '235'), (2, '235')):
            with self.subTest(round=count, landing=landing):
                self.set_frame('234')
                task = self.task(ExperienceYoukaiTask)
                task.count = count
                task.click_box = Mock(side_effect=lambda *a, **kw: self.set_frame(landing))
                task.change_auto = Mock()
                task.click_green = Mock()

                def replay(check, **kw):
                    for _ in range(4):
                        self.executor.frame = self.executor.frame.copy()
                        if state := check():
                            return state
                    return None

                task.wait_until = replay
                self.assertTrue(task._start_youkai_battle('prep'))
                task.click_box.assert_called_once()
                self.assertEqual(task.change_auto.call_count, int(count == 1 and landing == '76'))
                self.assertEqual(task.click_green.call_count, int(count == 2 and landing == '76'))

    def test_youkai_stuck_result_is_not_a_completed_round(self):
        from src.tasks.GoldYoukaiTask import GoldYoukaiTask

        for cls, frame in ((ExperienceYoukaiTask, '236'), (GoldYoukaiTask, '153')):
            with self.subTest(task=cls.__name__):
                self.set_frame(frame)
                task = self.task(cls)
                task.wait_until = lambda condition, **_: condition()
                task.sleep = task.click_box = task.click_rect_random = Mock()
                self.assertFalse(task._wait_and_click_settle())

    def test_youkai_fast_defeat_closes_without_waiting_or_counting(self):
        task = self.task(ExperienceYoukaiTask)
        self.set_frame('65')
        task.wait_until = lambda condition, **kw: condition()
        task.wait_click_feature = Mock(return_value=True)
        task.click_box = Mock()
        task.change_auto = Mock()
        task._time_up = task._stamina_recent = lambda: False
        task.config['AttackNumber'] = 1
        self.assertFalse(task.Member_battle())
        task.click_box.assert_called_once()
        task.change_auto.assert_not_called()
        self.assertEqual(task.count, 1)

    def test_youkai_match_distinguishes_room_battle_result_and_disband(self):
        task = self.task(ExperienceYoukaiTask)
        task.wait_until = lambda check, **kw: check() or check()   # 连问两拍：头一拍只记在场人数
        task._click_room_challenge = Mock(return_value=True)   # 点击与补点本身另有单测
        for number, expected in [('55', None), ('234', 'prep'), ('76', 'battle'),
                                 ('235', 'settled'), ('236', 'settled'), ('65', 'settled'),
                                 ('166', 'disbanded'), ('175', 'disbanded')]:
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertEqual(task._wait_youkai_entry(336, matched=True), expected)
        task._click_room_challenge.assert_not_called()   # 55 是空房：接任房主也不点挑战，等匹配进人

        self.set_ready_room('55')            # 合成「队友位有人+金键」
        self.assertIsNone(task._wait_youkai_entry(336, matched=True))
        task._click_room_challenge.assert_called_once_with()  # 有队友才代点开战，只发起一次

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

        def replay(check, time_out=0, **_):
            deadline = time.monotonic() + (time_out or 2)
            while time.monotonic() < deadline:
                self.executor.frame = self.executor.frame.copy()
                if result := check():
                    return result

        task.wait_until = replay

        task.wait_until = replay
        for number, expected in [('65', 2), ('67', 1), ('194', 1), ('211', 3), ('76', 3),
                                 ('234', 3), ('193', 3), ('190', 3)]:
            with self.subTest(frame=number):
                self.set_frame(number)
                task.click_rect_random = Mock(side_effect=lambda *a, **kw: self.set_frame('193'))
                self.assertEqual(task.Find_finish(1), expected)
                self.assertEqual(task.click_rect_random.called, expected != 3)
        self.set_frame('66')
        sequence = iter(('67', '211'))
        task.click_rect_random = lambda *a, **kw: self.set_frame(next(sequence))
        self.assertEqual(task.Find_finish(1), 1)


@requires_local_frames('346')
class InviteCardFrameTest(VisionFrameTest):
    """跨区非好友发来的组队邀请：邀请条上叠着一行好友申请，组队邀请那一行连同「接受」绿勾和
    「默认接受」齿轮整体下移一个行高。两个按钮的搜索框要同时盖住叠行与不叠行两种摆法。"""

    # 两个按钮在叠行实帧上的落点（1920x1080 像素）与模板取帧时首行的落点
    STACKED = {'Member_Confirm': (305, 498, 408, 592), 'Invitation_Confirm': (179, 517, 250, 576)}
    FIRST_ROW = {'Member_Confirm': (305, 337), 'Invitation_Confirm': (179, 356)}

    def _single_row_card(self):
        """把叠行实帧上的两个按钮贴到没有叠行时的首行位置。"""
        self.set_frame('346')
        stacked = self.executor.frame
        self.set_frame('175')                     # 没有邀请条的庭院
        image = self.executor.frame.copy()
        for name, (x1, y1, x2, y2) in self.STACKED.items():
            x, y = self.FIRST_ROW[name]
            image[y:y + y2 - y1, x:x + x2 - x1] = stacked[y1:y2, x1:x2]
        self.set_image(image)

    def test_both_buttons_are_found_on_a_stacked_and_on_a_single_row_card(self):
        task = self.task(SoulZonesTask)
        task.config.update(UserStatus='队员', **{'Default Invite': '勾选默认'})
        for layout, band in (('首行', (0.28, 0.36)), ('叠行', (0.44, 0.52))):
            with self.subTest(layout=layout):
                self._single_row_card() if layout == '首行' else self.set_frame('346')
                hits = {name: task.find_one(name, threshold=0.7, box=task.B(name)) for name in self.STACKED}
                self.assertTrue(all(hits.values()), hits)
                self.assertTrue(all(band[0] < hit.y / 1080 < band[1] for hit in hits.values()),
                                {name: hit.y / 1080 for name, hit in hits.items()})
        # 叠行实帧上其余判据：结算后的巡检认得出「默认接受」，绿勾那一行读得到副本名
        self.set_frame('346')
        self.assertEqual([name for name, detect, _ in task._settle_prompts() if detect(task.frame)], ['默认接受'])
        accept = task.find_one('Invitation_Confirm', threshold=0.7, box=task.B('Invitation_Confirm'))
        box = task._reinvite_text_box(accept)
        self.assertTrue(task.ocr(match=re.compile('悲鸣'), box=box, frame=task.frame))
        self.assertFalse(task.ocr(match=re.compile('神罚'), box=box, frame=task.frame))
        for number in ('175', '161', '155'):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertEqual([task.find_one(name, threshold=0.7, box=task.B(name)) for name in self.STACKED],
                                 [None, None])


@requires_local_frames('347')
class AwakeRoomFrameTest(VisionFrameTest):
    """觉醒的协战房间（空房、阵容上锁、仅邀请）：和御魂房间是同一个页面，共用的房间判据照常读得出。"""

    def test_the_awake_room_reads_like_every_other_team_room(self):
        task = self.task(AwakeTask)
        self.set_frame('347')
        self.assertTrue(task._room_title_on())
        self.assertTrue(task.room_host_view())                 # 右下有「挑战」键，空房时是灰的
        self.assertIsNone(task.room_challenge_button())        # 灰键点不得
        self.assertIsNone(task.room_challenge_ready())
        self.assertEqual(task.room_teammate_count(), 0)
        self.assertEqual(task.lineup_lock_state(task.LOCK_BOX), 'locked')
