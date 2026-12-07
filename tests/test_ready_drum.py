"""准备鼓的亮度、连续新帧和补点时序。"""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tests._support import requires_ok
from tests._vision_frames import VisionFrameTest, requires_local_frames


@requires_ok
class ReadyDrumSequenceTest(unittest.TestCase):
    def task(self, frames):
        from src.tasks.BaseBattleTask import BaseBattleTask

        class Replay(BaseBattleTask):
            frame = None

        task = object.__new__(Replay)
        task.click_box = Mock()
        task._coop_gate = Mock()
        task.sleep = Mock()
        task.log_info = Mock()
        task.log_warning = Mock()

        def read_ready_drum(rect=None, *, previous_button=None):
            state = task.frame[0]
            return ('准备' if state == '亮' else None), (state == '漏检' and previous_button is not None)

        task._read_ready_drum = read_ready_drum
        task.battle_entry_state = lambda: task.frame[0] if task.frame in (['battle'], ['settled']) else None
        sequence = iter(frames)

        def wait(check, *, post_action, **_):
            for frame in sequence:
                task.frame = frame
                if found := check():
                    return found
                post_action()
            return None

        task.wait_until = wait
        return task

    def test_two_bright_frames_within_the_confirmation_window_allow_a_click(self):
        bright = ['亮']
        for frames, expected in (
                ([['暗'], ['暗']], False),
                ([bright, bright], False),
                ([['亮'], ['亮']], True),
                ([['亮'], ['暗'], ['亮']], False),
                ([['亮'], ['暗'], ['暗'], ['亮']], False),
                ([['亮'], ['暗'], ['亮'], ['亮']], True),
                ([['亮'], ['亮'], ['暗'], ['亮']], True),
                ([['亮'], ['漏检'], ['亮']], True),
                ([['亮'], ['漏检'], ['漏检'], ['亮']], True),
                ([['亮'], ['预设'], ['亮']], False),
                ([['亮'], None, ['亮']], False),
                ([['亮'], ['战斗']], False)):
            with self.subTest(frames=frames):
                task = self.task(frames)
                self.assertEqual(task.wait_battle_start(), (None, expected))
                self.assertEqual(task.click_box.call_count, int(expected))

    def test_each_click_needs_its_own_two_confirmations(self):
        frames = [['亮'] for _ in range(4)] + [['battle']]
        task = self.task(frames)
        self.assertEqual(task.wait_battle_start(), ('battle', True))
        self.assertEqual(task.click_box.call_count, 2)
        self.assertEqual([c.args[0] for c in task.sleep.call_args_list], [0.22, 0.5] * 2)

    def test_confirmation_expires_after_elapsed_time(self):
        from src.tasks.mixins import battle_entry

        for elapsed, expected in ((1.2, True), (1.201, False)):
            with self.subTest(elapsed=elapsed):
                task = self.task([['亮'], ['亮']])
                with patch.object(battle_entry.time, 'monotonic', side_effect=(0.0, elapsed)):
                    self.assertEqual(task.wait_battle_start(), (None, expected))
                self.assertEqual(task.click_box.call_count, int(expected))

    def test_expired_vote_cannot_complete_a_fresh_confirmation(self):
        from src.tasks.mixins import battle_entry

        task = self.task([['亮'], ['亮'], ['亮']])
        with patch.object(battle_entry.time, 'monotonic', side_effect=(0.0, 1.3, 1.4)):
            self.assertEqual(task.wait_battle_start(), (None, True))
        task.click_box.assert_called_once_with('准备', after_sleep=0)

    def test_quick_drum_clicks_on_first_bright_frame(self):
        """quick_drum（准备页预设面板刚出战收起）：单帧亮鼓即点，暗鼓仍不点。"""
        for frames, expected_clicks in (
                ([['亮'], ['battle']], 1),
                ([['暗'], ['亮'], ['battle']], 1),
                ([['暗'], ['battle']], 0)):
            with self.subTest(frames=frames):
                task = self.task(frames)
                self.assertEqual(task.wait_battle_start(quick_drum=True),
                                 ('battle', bool(expected_clicks)))
                self.assertEqual(task.click_box.call_count, expected_clicks)

    def test_fifth_frame_can_confirm_and_sixth_frame_starts_a_new_window(self):
        for misses, click_frame in ((3, 5), (4, 7)):
            with self.subTest(misses=misses):
                frames = [['亮'], *(['漏检'] for _ in range(misses)), ['亮'], ['亮']]
                task = self.task(frames)
                task.click_box.side_effect = lambda *_, **__: self.assertIs(task.frame, frames[click_frame - 1])
                self.assertEqual(task.wait_battle_start(), (None, True))
                task.click_box.assert_called_once_with('准备', after_sleep=0)

    def test_terminal_frame_skips_drum_and_unknown_page_checks(self):
        for terminal in ('battle', 'settled'):
            task = self.task([['亮'], [terminal]])
            task._read_ready_drum = Mock(wraps=task._read_ready_drum)
            other = Mock(side_effect=AssertionError('已识别当前页面'))
            self.assertEqual(task.wait_battle_start(on_unknown=other), (terminal, False))
            self.assertEqual(task._read_ready_drum.call_count, 1)
            task.click_box.assert_not_called()

    def test_unknown_pages_before_and_after_click(self):
        task = self.task([['暗'], ['亮'], ['亮'], ['亮'], ['奖励']])
        other = Mock(side_effect=[None, 'reward'])
        self.assertEqual(task.wait_battle_start(on_unknown=other), ('reward', True))
        self.assertEqual([c.args for c in other.call_args_list], [(False,), (True,)])

    def test_stuck_drum_stops_after_three_clicks_even_with_long_room_timeout(self):
        task = self.task([['亮'] for _ in range(12)] + [['battle']])
        other = Mock(side_effect=AssertionError('亮鼓始终在场'))
        self.assertEqual(task.wait_battle_start(timeout=180, on_unknown=other), (None, True))
        self.assertEqual(task.click_box.call_count, 3)

    def test_can_return_after_ready_to_set_room_auto_ready(self):
        task = self.task([['亮'], ['亮'], ['亮'], ['battle']])
        self.assertEqual(task.wait_battle_start(return_on_ready=True), ('ready', True))
        task.click_box.assert_called_once_with('准备', after_sleep=0.5)

    def test_confirmed_lock_survives_auto_entry_but_not_a_manual_ready_click(self):
        box = (0.5, 0.7, 0.7, 0.9)
        for frames, scans in (([['暗'], ['battle']], 1), ([['亮'], ['亮'], ['battle']], 2)):
            with self.subTest(frames=frames):
                task = self.task(frames)
                task.Lock_team = Mock(return_value=True)
                self.assertTrue(task.ensure_lineup_locked(box))
                self.assertEqual(task.wait_battle_start()[0], 'battle')
                self.assertTrue(task.ensure_lineup_locked(box))
                self.assertEqual(task.Lock_team.call_count, scans)
                task._humanize_reset()
                self.assertTrue(task.ensure_lineup_locked(box))
                self.assertEqual(task.Lock_team.call_count, scans + 1)

    def test_popup_replaces_ready_frame_before_click(self):
        task = self.task([['亮'], ['亮'], ['battle']])
        task._coop_gate.side_effect = lambda: setattr(task, 'frame', ['battle'])
        self.assertEqual(task.wait_battle_start(return_on_ready=True), ('battle', False))
        task.click_box.assert_not_called()


class ReadyDrumFrameTest(VisionFrameTest):
    @requires_local_frames('321', '322')
    def test_manual_label_with_visible_skills_confirms_auto(self):
        """模式按钮区被瞬时「手动」镜像占据、右下队列标签可见时：标签即权威，
        单帧确认自动，不等待一致帧、不点击手动切换。"""
        import cv2
        from src.tasks.BondlingTask import BondlingTask

        task = self.task(BondlingTask)
        self.set_frame('321')
        auto = task.frame
        mode = task.box_of_screen(*task.BATTLE_MODE_BOX)
        mode_area = (slice(mode.y, mode.y + mode.height), slice(mode.x, mode.x + mode.width))
        self.set_frame('322')
        conflict = auto.copy()
        conflict[mode_area] = task.frame[mode_area]
        task.click = Mock()
        task.config['Green Enable'] = 1
        for width in (1280, 1920):
            with self.subTest(width=width):
                height = width * 9 // 16
                self.executor.method = SimpleNamespace(width=width, height=height)
                final = cv2.resize(auto, (width, height))
                def poll(check, **_):
                    self.executor.frame = cv2.resize(conflict, (width, height))
                    state = check()
                    self.executor.frame = final
                    return state
                task.wait_until = poll
                task.click_rect_random = Mock(side_effect=lambda *a, **kw: self.assertIsNotNone(task.frame))
                self.assertTrue(task.change_auto())
                task.click.assert_not_called()
                task.click_rect_random.assert_called_once()

    @requires_local_frames('321a', '321', '322')
    def test_bondling_auto_and_manual_toggle_on_distinct_frames(self):
        from src.tasks.BondlingTask import BondlingTask

        for frames, expected in ((('321a', '321'), []), (('322', '321'), []),
                                 (('322', '322', '321'), []),
                                 (('322', '322', '322', '321'), ['手动'])):
            with self.subTest(frames=frames):
                task = self.task(BondlingTask)
                clicks = []
                self.set_frame(frames[0])
                self.assertEqual(task._read_battle_controls(task.frame)[0].name, '手动' if frames[0] == '322' else '自动')
                def replay(check, **_):
                    for page in frames:
                        self.set_frame(page)
                        self.executor.frame = self.executor.frame.copy()
                        if state := check():
                            return state
                task.wait_until = replay
                task.click = lambda button, **_: clicks.append(button.name)
                self.assertTrue(task.change_auto())
                self.assertEqual(clicks, expected)

    @requires_local_frames('320', '321a', '321', '322')
    def test_scaled_bondling_mode_labels_and_skill_fallback(self):
        import cv2
        from src.tasks.BondlingTask import BondlingTask

        task = self.task(BondlingTask)
        task.wait_until = lambda check, **_: check()
        task.click = Mock()
        for page in ('321a', '321', '322', '320'):
            self.set_frame(page)
            source = self.executor.frame
            for width in (960, 1280, 1600, 1920, 2560):
                with self.subTest(page=page, width=width):
                    height = width * 9 // 16
                    self.executor.frame = cv2.resize(source, (width, height))
                    self.executor.method = SimpleNamespace(width=width, height=height)
                    self.assertEqual(task.battle_controls_visible(), page != '320')
                    self.assertEqual(task.change_auto(), page in ('321a', '321'))
                    task.click.assert_not_called()

    def test_a_missed_or_misread_drum_keeps_the_first_bright_frame(self):
        from src.tasks.BaseBattleTask import BaseBattleTask

        task = self.task(BaseBattleTask)
        for hits in ([], [SimpleNamespace(name='准各')]):
            with self.subTest(hits=hits):
                self.set_frame('316')
                check = task.new_ready_drum_check()
                self.assertFalse(check())
                self.executor.frame = self.executor.frame.copy()
                ready_box = task.box_of_screen(*task.PREP_READY_BOX)
                self.executor.frame[ready_box.y, ready_box.x] ^= 1
                with patch.object(task, 'ocr', side_effect=lambda **kw: [] if kw.get('match') else hits), \
                        patch.object(task, 'find_one', return_value=None):
                    self.assertFalse(check())
                self.assertIsNone(check.button)
                self.set_frame('317')
                self.assertTrue(check())

    def test_dark_frame_clears_a_pending_vote(self):
        from src.tasks.BaseBattleTask import BaseBattleTask

        task = self.task(BaseBattleTask)
        check = task.new_ready_drum_check()
        self.set_frame('316')
        self.assertFalse(check())
        self.set_frame('313')
        self.assertFalse(check())
        self.set_frame('317')
        self.assertFalse(check())

    def test_preset_panel_clears_a_pending_vote(self):
        from src.tasks.BaseBattleTask import BaseBattleTask

        task = self.task(BaseBattleTask)
        check = task.new_ready_drum_check()
        self.set_frame('316')
        self.assertFalse(check())
        self.set_frame('220')
        self.assertFalse(check())
        self.set_frame('317')
        self.assertFalse(check())

    def test_unchanged_drum_regions_in_new_captures_reuse_recognition(self):
        from src.tasks.BaseBattleTask import BaseBattleTask

        task = self.task(BaseBattleTask)
        self.set_frame('314')
        check = task.new_ready_drum_check()
        with patch.object(task, '_read_ready_drum', wraps=task._read_ready_drum) as read:
            for i in range(2):
                self.executor.frame = self.executor.frame.copy()
                self.executor.frame[10, 10] ^= 255
                self.assertEqual(bool(check()), i == 1)
            self.assertEqual(read.call_count, 1)
            self.set_frame('220')
            self.assertFalse(check())
            self.assertEqual(read.call_count, 2)

    def test_coop_gate_frame_change_discards_the_pending_vote(self):
        from src.tasks.BaseBattleTask import BaseBattleTask

        task = self.task(BaseBattleTask)
        self.set_frame('314')
        check = task.new_ready_drum_check()
        self.assertFalse(check())
        self.executor.frame = self.executor.frame.copy()
        task._coop_gate = lambda: self.set_frame('313')
        self.assertFalse(check())

        task._coop_gate = lambda: None
        self.set_frame('314')
        self.assertFalse(check())
        self.set_frame('314')
        self.executor.frame = self.executor.frame.copy()
        self.assertTrue(check())

    def test_battle_controls_in_game_and_menu_frames(self):
        from src.tasks.BaseBattleTask import BaseBattleTask

        task = self.task(BaseBattleTask)
        for number, expected in (('76', 'battle'), ('211', 'battle'), ('274', 'battle'), ('275', 'battle'),
                                 ('65', 'settled'), ('66', 'settled'), ('44', None), ('102', None),
                                 ('306', None), ('313', None), ('314', None), ('276', None), ('61', None)):
            with self.subTest(number=number):
                self.set_frame(number)
                self.assertEqual(task.battle_entry_state(), expected)

    def test_exit_dialog_disables_auto_and_green_on_scaled_frames(self):
        import cv2
        from types import SimpleNamespace
        from src.tasks.BaseBattleTask import BaseBattleTask

        task = self.task(BaseBattleTask)
        task.config['Green Enable'] = 5
        task.click_rect_random = Mock()
        task.wait_until = lambda check, **kw: check()
        self.set_frame('276')
        source = self.executor.frame
        for w, h in ((1920, 1080), (1280, 720), (960, 540)):
            with self.subTest(size=(w, h)):
                self.executor.frame = cv2.resize(source, (w, h))
                self.executor.method = SimpleNamespace(width=w, height=h)
                self.assertFalse(task.change_auto())
                self.assertFalse(task.click_green())
                task.click_rect_random.assert_not_called()

    def test_ocr_and_template_routes_on_game_frames(self):
        from src.tasks.BaseBattleTask import BaseBattleTask

        task = self.task(BaseBattleTask)
        for number, expected in (('313', False), ('314', True), ('316', True), ('317', True),
                                 ('219', True), ('75', True),
                                 ('202', True), ('234', True), ('76', False), ('211', False),
                                 ('33', False), ('274', False)):
            with self.subTest(number=number):
                self.set_frame(number)
                self.assertEqual(bool(task.ready_drum_button()), expected)
                with patch.object(task, 'ocr', return_value=[]):
                    self.assertEqual(bool(task.ready_drum_button()), expected)

    def test_dark_drum_is_readable_but_not_clickable_across_resolutions(self):
        import cv2
        from types import SimpleNamespace
        from src.tasks.BaseBattleTask import BaseBattleTask

        task = self.task(BaseBattleTask)
        for number in ('313', '314', '316', '317'):
            self.set_frame(number)
            source = self.executor.frame
            for width, height in ((1280, 720), (1600, 900), (1920, 1080), (2560, 1440)):
                with self.subTest(number=number, width=width):
                    self.executor.frame = cv2.resize(source, (width, height))
                    self.executor.method = SimpleNamespace(width=width, height=height)
                    self.assertTrue(task.ocr(match='准备', box=task.box_of_screen(*task.PREP_READY_BOX)))
                    self.assertEqual(bool(task.ready_drum_button()), number != '313')

    def test_already_ready_text_does_not_fall_back_to_a_partial_template(self):
        from types import SimpleNamespace
        from src.tasks.BaseBattleTask import BaseBattleTask

        task = self.task(BaseBattleTask)
        self.set_frame('314')
        with patch.object(task, 'ocr', return_value=[SimpleNamespace(name='已准备')]):
            self.assertIsNone(task.ready_drum_button())

    def test_visible_drum_behind_preset_panel_does_not_count(self):
        from src.tasks.BaseBattleTask import BaseBattleTask

        task = self.task(BaseBattleTask)
        check = task.new_ready_drum_check()
        for number, expected in (('314', False), ('219', True), ('220', False), ('256', False),
                                 ('257', False), ('258', False), ('34d', False),
                                 ('314', False), ('219', True), ('34c', False)):
            with self.subTest(number=number):
                self.set_frame(number)
                self.assertEqual(bool(check()), expected)
