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
        self.assertEqual(task.click_box.call_args_list, [])  # 妖气封印本就选中：主项一下都不点
        task.snapshot.assert_called_once()

    @requires_local_frames('392')
    def test_a_remembered_boss_needs_no_click_even_over_a_room_list(self):
        """第二次进大厅：游戏记着「妖气封印 · 日和坊」，二级列收着、右边列表里有队伍。标题已经是
        目标就一下都不点、一下都不滑——原先照例点一下主项，把队伍列表的「妖气封印 日和坊」
        「等级」两行当成展开的二级列，在列表上空翻两下按「选不中妖灵」收尾。"""
        task = self.task(YoukiSealTask)
        task.click_box = Mock()
        task._swipe = Mock()
        self.set_frame('392')
        self.assertFalse(task._submenu_open())
        self.assertTrue(task.select_target('妖气封印', '日和坊'))
        task.click_box.assert_not_called()
        task._swipe.assert_not_called()

    @requires_local_frames('393')
    def test_a_collapsed_column_over_a_room_list_is_reopened_first(self):
        """二级列收起、列表里是别的妖灵的队伍：队伍行的「妖气封印 跳跳哥哥」「等级」不是子项，
        先点主项把二级列展开，不在队伍列表上翻（回放帧点不出展开，按「二级列没有展开」留证）。"""
        task = self.task(YoukiSealTask)
        task.click_box = Mock()
        task._swipe = Mock()
        task.snapshot = Mock()
        self.set_frame('393')
        self.assertFalse(task.select_target('妖气封印', '日和坊'))
        self.assertEqual([call.args[0].name for call in task.click_box.call_args_list], ['妖气封印'])
        task._swipe.assert_not_called()
        task.snapshot.assert_called_once()


@requires_local_frames('354', '357', '358', '359', '360', '375')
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
        self.set_frame("358")
        self.assertFalse(task.room_host_view())
        self.assertIsNone(task.room_challenge_ready())
        self.assertEqual(task.room_teammate_count(), 1)
        hits = task.ocr(match=re.compile(r'\d{2}分\d{2}秒后自动开始'), box=task.box_of_screen(0.36, 0.0, 0.62, 0.07))
        self.assertEqual(hits[0].name, '01分47秒后自动开始')

    def test_the_room_lineup_lock_is_read_in_the_default_box(self):
        """妖气封印房间的底栏是标准的「阵容」锁（和御魂房间同一个图标、同一个位置）：沿用基类的锁框
        就读得出锁态，进房才能按预设换队的需要解锁。"""
        from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask

        task = self.task(YoukiSealTask)
        self.set_frame("358")
        self.assertEqual(task.LOCK_BOX, BaseTeamDungeonTask.LOCK_BOX)
        self.assertEqual(task.lineup_lock_state(task.LOCK_BOX), 'unlocked')
        task.wait_until = lambda check, **_: check()
        task.Lock_team = Mock(wraps=task.Lock_team)
        task.click = Mock()
        task._lock_team()                                     # 队员视角：锁着就点一下，点了就走
        task.Lock_team.assert_called_once_with(task.LOCK_BOX, lock=True, confirm=0)
        self.assertEqual(task.click.call_count, 1)
        self.assertIn(task.click.call_args.args[0].name, task.NOT_LOCK_NAMES)   # 点的是「未锁」图标

    def test_prep_page_has_the_ready_drum_and_the_preset_entry(self):
        task = self.task(YoukiSealTask)
        self.set_frame('359')
        self.assertTrue(task.ready_drum_button(task.READY_BOX))
        self.assertTrue(task.ocr(match=re.compile('^预设$'), box=task.box_of_screen(*task.PREP_PANEL_ENTRY_BOX)))
        self.assertTrue(task._left_room_for_battle())
        self.assertFalse(task._prep_swap_pending())
        task.config.update({"Preset Enable": True, "Team Name": "封印队"})
        self.assertTrue(task._prep_swap_pending())

    def test_landing_on_the_prep_page_after_a_reinvite_is_recognized(self):
        """接了房主的重新邀请、房主手快直接开战：人落在准备页（还没点准备），没有房间标题。
        落位判据要认得出这是准备页，而不是「没回到房间」。"""
        task = self.task(YoukiSealTask)
        self.set_frame('375')
        self.assertFalse(task._room_title_on())
        self.assertTrue(task.ready_drum_button(task.READY_BOX))
        self.assertEqual(task._match_fight_page(), 'prep')
        self.assertTrue(task._left_room_for_battle())
        self.assertIsNone(task.battle_entry_state())

    @requires_local_frames('391', '343', '211')
    def test_battle_and_prep_pages_are_not_taken_for_the_idle_courtyard(self):
        """战斗中和准备页左上角那排按钮和闲庭的庭院一个样（回转箭头、聊天泡）：探测主页时不再把它们
        当「闲庭模式」去点——战斗里点到的是退出战斗；这几页左上角的返回键认得出，回主页时统一从它退出，
        战斗里先按战斗内退出走（弹窗正文写着退出战斗才点确定）。"""
        task = self.task(YoukiSealTask)
        task.click_box = Mock()
        task.click_rect_random = Mock()
        task.wait_click_feature = Mock(return_value=False)
        task.wait_until = lambda condition, **_: condition()
        task.log_info = Mock()
        task.log_warning = Mock()
        for number in ('391', '359', '375', '343', '211'):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertFalse(task.In_Home())
                self.assertIsNotNone(task.find_one('Home_Idle_Back', threshold=0.7,
                                                   box=task.box_of_screen(*task.SCENE_BACK_BOX)))
        task.click_rect_random.assert_not_called()
        task.wait_click_feature.assert_not_called()
        self.assertFalse(any('闲庭' in str(c) for c in task.log_info.call_args_list))

        self.set_frame('391')
        task._bump = lambda key: None
        task.remember_frame = Mock()
        task._exit_via_topleft_confirm = Mock(return_value=True)
        task.Back_Home_loop = Mock(return_value=False)
        task._wait_for_login = Mock(return_value=True)
        self.assertFalse(task.Back_Home())                  # 画面停在战斗里不动，自然回不去
        task._exit_via_topleft_confirm.assert_called_once()
        self.assertTrue(any('先退出战斗' in str(c) for c in task.log_info.call_args_list))


@requires_local_frames('360', '346', '383', '354', '357', '358', '359')
class YoukiSealInviteFrameTest(VisionFrameTest):
    """打完后房主的重新邀请：邀请条上写的是妖灵名，没有「默认接受」齿轮。"""

    def test_only_an_invite_for_the_chosen_boss_is_accepted(self):
        task = self.task(YoukiSealTask)
        task.config["Seal Boss"] = "日和坊"
        self.set_frame("360")
        self.assertTrue(task._reinvite_card('日和坊'))
        self.assertFalse(task._reinvite_card('海坊主'))
        self.assertIsNone(task.find_one('Member_Confirm', threshold=0.7, box=task.B('Member_Confirm')))
        for number in ('354', '357', '358', '359'):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertFalse(task._reinvite_card('日和坊'))

    def test_the_dungeon_name_is_the_line_below_the_check_and_the_nickname_the_line_above(self):
        """邀请条两行字：邀请者的昵称在绿勾中心线以上，副本名在中心线以下——有没有「默认接受」齿轮
        都一样。核对副本名只看下面那一行，昵称里带着同名也不会误接。"""
        from src.tasks.SoulZonesTask import SoulZonesTask

        for number, cls, target, nickname in (("360", YoukiSealTask, "日和坊", "喻礼晚言"),
                                              ("346", SoulZonesTask, "悲鸣", "温不晚")):
            with self.subTest(frame=number):
                task = self.task(cls)
                self.set_frame(number)
                accept = task.find_one('Invitation_Confirm', threshold=0.7, box=task.B('Invitation_Confirm'))
                height = task.frame.shape[0]
                middle = (accept.y + accept.height / 2) / height
                rows = {hit.name: (hit.y + hit.height / 2) / height - middle
                        for hit in task.ocr(box=task._reinvite_text_box(accept), frame=task.frame)}
                self.assertLess(rows[nickname], 0)                          # 昵称在中心线以上
                self.assertGreater(next(offset for name, offset in rows.items() if target in name), 0)
                self.assertTrue(task._reinvite_card(target))
                self.assertFalse(task._reinvite_card('神罚'))
                self.assertFalse(task._reinvite_card(nickname))

    def test_the_leaders_reinvite_is_accepted_back_into_the_room(self):
        task = self.task(YoukiSealTask)
        task.click_box = Mock()
        task.wait_until = lambda condition, **_: condition()
        task._room_title_on = lambda: bool(task.click_box.call_count)   # 点了「接受」房间才画出来
        self.set_frame('360')
        self.assertEqual(task._member_room_or_reinvite(), 'room')
        self.assertEqual(task.click_box.call_count, 1)
        self.assertEqual(task.click_box.call_args.args[0].name, 'Invitation_Confirm')

    def test_a_reinvite_without_the_default_accept_gear_ends_the_settle_sweep(self):
        """御魂自动匹配成了队员：首场打完房主重新邀请，条上没有「默认接受」齿轮（上面叠着好友申请那一行）。
        这样的条不必先经默认接受，首场后的弹窗巡检一见到它就收工去接；条上带着齿轮的仍先做
        默认接受、不提前收工；自动匹配成了房主的不认别人的邀请条；别的层的邀请也不算。"""
        from src.tasks.SoulZonesTask import SoulZonesTask

        task = self.task(SoulZonesTask)
        task.config.update({"UserStatus": "自动匹配", "Soul Zones": "悲鸣", "Default Invite": "勾选默认"})
        task._round_host = False
        self.set_frame('383')
        self.assertTrue(task._sees_default_accept())
        self.assertTrue(task._reinvite_card('悲鸣'))
        self.assertIsNone(task.find_one('Member_Confirm', threshold=0.7, box=task.B('Member_Confirm')))
        self.assertTrue(task._reinvite_waiting())
        self.set_frame('346')                                   # 带齿轮的条：先确认默认接受
        self.assertFalse(task._reinvite_waiting())
        task._default_accept_done = True                        # 这位房主确认过了：条上有齿轮也不必再等
        self.assertTrue(task._reinvite_waiting())
        task._default_accept_done = False
        task._round_host = True                                 # 自动匹配成了房主：不认别人的邀请条
        self.set_frame('383')
        self.assertFalse(task._reinvite_waiting())
        task._round_host = False
        task.config["Soul Zones"] = "神罚"                      # 自动匹配：别的层的邀请不算
        self.assertFalse(task._reinvite_waiting())
        task.config.update({"UserStatus": "队员"})
        self.assertTrue(task._reinvite_waiting())              # 队员层随房主：是御魂就接
        self.set_frame('360')                                   # 妖灵的邀请不是御魂，队员也不接
        self.assertFalse(task._reinvite_waiting())
        for number in ('354', '357', '358', '359'):             # 房间、准备页、战斗、结算：都不是在等邀请
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertFalse(task._reinvite_waiting())

    @requires_local_frames('390', '355', '356', '166', '155')
    def test_an_invite_that_comes_up_over_the_lobby_is_read_there_too(self):
        """等满没等到、回大厅重新匹配时房主才邀请：邀请条压在大厅上（绿勾在 y≈0.36，比庭院里的那一行高），
        同一副判据认得出它、也核得出妖灵名；没有邀请条的大厅（入口页、御魂二级展开、妖气封印的几种选态）
        不误认，御魂的任务不接妖气封印的条。"""
        from src.tasks.SoulZonesTask import SoulZonesTask

        task = self.task(YoukiSealTask)
        task.config["Seal Boss"] = "日和坊"
        self.set_frame('390')
        self.assertTrue(task._hub_page_visible())               # 条压着二级列，大厅照样认得出
        accept = task._reinvite_card('日和坊')
        height = task.frame.shape[0]
        self.assertGreater(accept.y / height, 0.31)             # 落在「接受」绿勾的搜索框里
        self.assertLess((accept.y + accept.height) / height, 0.40)
        self.assertFalse(task._reinvite_card('跳跳哥哥'))       # 别的妖灵的邀请不接
        self.assertIsNone(task.find_one('Member_Confirm', threshold=0.7, box=task.B('Member_Confirm')))
        for number in ('354', '355', '356', '166', '155'):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertTrue(task._hub_page_visible())
                self.assertFalse(task._reinvite_card('日和坊'))
        self.set_frame('390')
        self.assertFalse(self.task(SoulZonesTask)._reinvite_card('悲鸣'))

    @requires_local_frames('390')
    def test_taking_the_invite_over_the_lobby_clicks_its_check_once(self):
        """重新匹配的路上接邀请：只点邀请条上的绿勾一下，房间画出来就收手；留的这一眼也就收起。"""
        task = self.task(YoukiSealTask)
        task.config["Seal Boss"] = "日和坊"
        task.click_box = Mock()
        task.wait_until = lambda condition, **_: condition()
        task._room_title_on = lambda: bool(task.click_box.call_count)   # 点了「接受」房间才画出来
        task._late_reinvite = True
        self.set_frame('390')
        self.assertEqual(task._match_interrupt(queued=False), 'room')
        self.assertEqual(task.click_box.call_count, 1)
        self.assertEqual(task.click_box.call_args.args[0].name, 'Invitation_Confirm')
        self.assertFalse(task._late_reinvite)
