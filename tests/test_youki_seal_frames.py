"""妖气封印：用应用的 OCR 和模板回放组队大厅、匹配横条、协战房间、准备页和重新邀请的真实帧。"""
import re
from unittest.mock import Mock

from tests._support import OK_AVAILABLE
from tests._vision_frames import VisionFrameTest, requires_local_frames

if OK_AVAILABLE:
    from src.tasks.YoukiSealTask import YoukiSealTask


@requires_local_frames('354', '355', '356')
class YoukiSealHubFrameTest(VisionFrameTest):
    """大厅：选「全部」时没有匹配按钮，选具体妖灵才有；二级列比一屏长，后几只要翻页才看得到。"""

    TOP = ['全部', '跳跳哥哥', '椒图', '骨女', '饿鬼', '二口女']
    SCROLLED = ['饿鬼', '二口女', '海坊主', '鬼使黑', '小松丸', '日和坊']

    def test_the_hub_reads_the_seal_item_and_its_bosses(self):
        task = self.task(YoukiSealTask)
        for number, bosses, chosen in (('354', self.TOP, None), ('355', self.TOP, '跳跳哥哥'),
                                       ('356', self.SCROLLED, '日和坊')):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertTrue(task._hub_page_visible())
                self.assertIsNotNone(task._find_column_item('妖气封印', task.LEFT_COL_BOX))
                self.assertTrue(task._submenu_open())
                self.assertEqual([hit.name for hit in task.ocr(box=task.box_of_screen(*task.SUB_COL_BOX),
                                                               threshold=0.5)], bosses)
                # 标题是毛笔字，选中「日和坊」时读作「妖气封印目和坊」
                self.assertTrue(task._target_confirmed('妖气封印', chosen))
                match = task.ocr(match=re.compile(task.MATCH_BUTTON_PATTERN),
                                 box=task.box_of_screen(*task.MATCH_BUTTON_BOX))
                self.assertEqual(bool(match), chosen is not None)
        # 选中复核只认当前选中的那只妖灵
        self.set_frame('356')
        self.assertFalse(task._target_confirmed('妖气封印', '跳跳哥哥'))
        self.set_frame('355')
        self.assertFalse(task._target_confirmed('妖气封印', '日和坊'))

    def _scrolling_task(self, at_top):
        """把翻页换成换帧：手指上滑换成滚过一页的帧，下滑换回顶部的帧，和真实列表一样到头就翻不动。"""
        task = self.task(YoukiSealTask)
        task.click_box = Mock()
        pages = {True: '355', False: '356'}
        state = {'top': at_top}
        self.set_frame(pages[at_top])

        def swipe(x0, y0, x1, y1, duration):
            if y1 < y0 and state['top']:
                state['top'] = False
            elif y1 > y0 and not state['top']:
                state['top'] = True
            self.set_frame(pages[state['top']])

        task._swipe = Mock(side_effect=swipe)
        return task

    def test_a_boss_on_the_second_page_is_reached_by_scrolling(self):
        task = self._scrolling_task(at_top=True)
        self.assertTrue(task.select_target('妖气封印', '日和坊'))
        task._swipe.assert_called_once_with(*task.SUB_COL_SWIPE, 0.5)
        self.assertEqual(task.click_box.call_args.args[0].name, '日和坊')

    def test_a_scrolled_list_goes_back_to_the_top_before_searching(self):
        task = self._scrolling_task(at_top=False)
        self.assertTrue(task.select_target('妖气封印', '跳跳哥哥'))
        x0, y0, x1, y1 = task.SUB_COL_SWIPE
        task._swipe.assert_called_once_with(x0, y1, x1, y0, 0.5)
        self.assertEqual(task.click_box.call_args.args[0].name, '跳跳哥哥')

    def test_a_boss_that_is_not_in_the_list_fails_at_the_bottom(self):
        task = self._scrolling_task(at_top=True)
        task.snapshot = Mock()
        self.assertFalse(task.select_target('妖气封印', '不存在'))
        self.assertEqual(task._swipe.call_count, 2)          # 翻到第二页，再翻不动
        self.assertEqual([call.args[0].name for call in task.click_box.call_args_list], ['妖气封印'])
        task.snapshot.assert_called_once()


@requires_local_frames('354', '357', '358', '359', '360')
class YoukiSealRoomFrameTest(VisionFrameTest):
    """匹配横条、协战房间（队员视角）、战斗准备页各自认得出，互不误判。"""

    def test_matching_banner_room_and_prep_page_are_told_apart(self):
        task = self.task(YoukiSealTask)
        banner = re.compile(task.MATCH_BANNER_PATTERN)
        cases = {'354': (False, False, None), '357': (True, False, None), '358': (False, True, None),
                 '359': (False, False, 'prep'), '360': (False, False, None)}
        for number, (banner_on, in_room, fight) in cases.items():
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertEqual(bool(task.ocr(match=banner, box=task.box_of_screen(*task.MATCH_BANNER_BOX))),
                                 banner_on)
                self.assertEqual(task._room_title_on(), in_room)
                self.assertEqual(task._match_fight_page(), fight)

    def test_member_room_shows_the_auto_start_countdown_and_no_challenge(self):
        task = self.task(YoukiSealTask)
        self.set_frame('358')
        self.assertFalse(task.room_host_view())
        self.assertIsNone(task.room_challenge_ready())
        self.assertEqual(task.room_teammate_count(), 1)
        hits = task.ocr(match=re.compile(r'\d{2}分\d{2}秒后自动开始'), box=task.box_of_screen(0.36, 0.0, 0.62, 0.07))
        self.assertEqual(hits[0].name, '01分47秒后自动开始')

    def test_prep_page_has_the_ready_drum_and_the_preset_entry(self):
        task = self.task(YoukiSealTask)
        self.set_frame('359')
        self.assertTrue(task.ready_drum_button(task.READY_BOX))
        self.assertTrue(task.ocr(match=re.compile('^预设$'), box=task.box_of_screen(*task.PREP_PANEL_ENTRY_BOX)))
        self.assertTrue(task._left_room_for_battle())
        self.assertFalse(task._prep_swap_pending())
        task.config.update({"Preset Enable": True, "Team Name": "封印队"})
        self.assertTrue(task._prep_swap_pending())


@requires_local_frames('360', '354', '357', '358', '359')
class YoukiSealInviteFrameTest(VisionFrameTest):
    """打完后房主的重新邀请：邀请条上写的是妖灵名，没有「默认接受」齿轮。"""

    def test_only_an_invite_for_the_chosen_boss_is_accepted(self):
        task = self.task(YoukiSealTask)
        task.config["Seal Boss"] = "日和坊"
        self.set_frame('360')
        self.assertTrue(task._reinvite_card('日和坊'))
        self.assertFalse(task._reinvite_card('海坊主'))
        self.assertIsNone(task.find_one('Member_Confirm', threshold=0.7, box=task.B('Member_Confirm')))
        for number in ('354', '357', '358', '359'):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertFalse(task._reinvite_card('日和坊'))

    def test_the_leaders_reinvite_is_accepted_back_into_the_room(self):
        task = self.task(YoukiSealTask)
        task.click_box = Mock()
        task.wait_until = lambda condition, **_: condition()
        task._room_title_visible = Mock(return_value=True)
        self.set_frame('360')
        self.assertEqual(task._member_room_or_reinvite(), 'room')
        self.assertEqual(task.click_box.call_count, 1)
        self.assertEqual(task.click_box.call_args.args[0].name, 'Invitation_Confirm')
