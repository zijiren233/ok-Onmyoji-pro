"""当期爬塔：用真实帧回放庭院入口、每日奖励、活动首页卡片、玩法页和预设面板的识别。
两期活动（安可合战、罪狱试炼）走同一套代码，只换活动名。"""
from unittest.mock import PropertyMock, patch

from tests._support import OK_AVAILABLE
from tests._vision_frames import VisionFrameTest, requires_local_frames

if OK_AVAILABLE:
    from src.tasks.GameEventsBattleTask import GameEventsBattleTask


class PreviousEvent(GameEventsBattleTask):
    """上一期的爬塔：同一套代码只换活动名。"""
    EVENT_NAME = '罪狱试炼'


class TowerFrameTest(VisionFrameTest):
    # 庭院里入口图标（金色光环）中心的实测位置：狐栖归处一张、经典庭院两种镜头各一张
    ICONS = {'394': (2, (0.715, 0.468)), '395': (1, (0.382, 0.350)), '396': (1, (0.370, 0.364))}

    def _task(self, cls):
        task = self.task(cls)
        task.wait_ocr = lambda box, match, **kw: task.ocr(box=box, match=match)
        return task

    def _skin(self, task):
        """In_Home 认出的庭院：1 经典庭院、2 狐栖归处。"""
        town, _off = task._classify_home_hits(task._find_home_features())
        self.assertIsNotNone(town)
        return 2 if town.name.startswith('Fox_') else 1

    def _entry_rects(self, cls, skin):
        with patch.object(cls, 'home_ui', new_callable=PropertyMock, return_value=skin):
            return self._task(cls)._entry_rects()

    @requires_local_frames('394', '395', '396', '79', '175', '203', '204', '205')
    def test_entry_position_follows_the_courtyard_skin_and_lands_on_the_icon(self):
        for number, (skin, center) in self.ICONS.items():
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertEqual(self._skin(self._task(GameEventsBattleTask)), skin)
                rects = self._entry_rects(GameEventsBattleTask, skin)
                left, top, right, bottom = rects[0]
                self.assertTrue(left + 0.02 < center[0] < right - 0.02
                                and top + 0.02 < center[1] < bottom - 0.02, rects[0])
                self.assertEqual(len(rects), 2)         # 另一个皮肤的位置排在后面兜底
        # 庭院不是活动页：七张庭院帧（含旧蓝鸟入口时的三张）都不认成已经进去
        task = self._task(GameEventsBattleTask)
        for number in ('394', '395', '396', '79', '175', '203', '204', '205'):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertIsNone(task._event_entry_state())

    @requires_local_frames('397', '398', '399', '206')
    def test_daily_reward_pages_and_the_home_card(self):
        task = self._task(GameEventsBattleTask)
        for number, state in {'397': 'reward', '398': 'panel', '399': 'home', '206': 'home'}.items():
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertEqual(task._event_entry_state(), state)
        self.set_frame('399')
        card = task._tower_card()                       # 名字和「战斗」标签一起读到：点名字
        self.assertEqual(card.name, '安可合战')
        self.assertTrue(0.085 < (card.x + card.width / 2) / 1920 < 0.137
                        and 0.363 < (card.y + card.height / 2) / 1080 < 0.622)
        self.set_frame('206')
        self.assertEqual(task._tower_card().name, '战斗')   # 活动名对不上的首页：退回点那张唯一的标签

    @requires_local_frames('400', '401', '207', '208', '209', '210', '337', '211')
    def test_tower_page_title_and_remaining_count(self):
        current = self._task(GameEventsBattleTask)
        previous = self._task(PreviousEvent)
        remaining = {'400': 300, '401': 300, '207': 300, '208': 300, '209': 300, '210': 299, '337': 297}
        for number, count in remaining.items():
            with self.subTest(frame=number):
                self.set_frame(number)
                task, other = (current, previous) if number in ('400', '401') else (previous, current)
                box = task.box_of_screen(*task.TITLE_BOX)
                self.assertTrue(task.ocr(match=task._title_re, box=box))
                self.assertFalse(other.ocr(match=other._title_re, box=box))   # 活动名对不上就不认
                self.assertEqual(task._read_remaining(), count)
                self.assertIsNone(task._event_entry_state())
        self.set_frame('211')                            # 战斗里没有标题
        self.assertFalse(previous.ocr(match=previous._title_re,
                                      box=previous.box_of_screen(*previous.TITLE_BOX)))

    @requires_local_frames('400', '401', '207', '208', '337')
    def test_preset_entry_and_panel_readings(self):
        """「队伍预设」入口按底部文字行定位：新活动算在右起第三个图标上（协战排在它前面），
        旧活动算在左起第二个上；面板的分组列、队伍名、「出战」或不满员的提示都落在识别框里。"""
        icons = {'400': (0.695, 0.755), '401': (0.695, 0.755), '207': (0.65, 0.71),
                 '208': (0.65, 0.71), '337': (0.65, 0.71)}
        for number, (left, right) in icons.items():
            with self.subTest(frame=number):
                self.set_frame(number)
                task = self._task(GameEventsBattleTask if number in ('400', '401') else PreviousEvent)
                (box_left, top, box_right, bottom), (x, y) = task._preset_entry()
                self.assertTrue(left < x < right, (x, y))
                self.assertAlmostEqual(y, task.PRESET_ENTRY_ICON_Y)
                # 收窄后的文字框里读得出入口文字（面板开合的复查在这里做）
                self.assert_ocr(task, number, '[队人]?伍预设', (box_left, top, box_right, bottom))
        task = self._task(GameEventsBattleTask)
        for number in ('401', '208'):                   # 选中的队伍不满员：「出战」让位给提示
            self.assert_ocr(task, number, '才能出战', task.PRESET_HINT_BOX)
            self.assert_ocr(task, number, '^出战$', task.PRESET_GO_BOX, expected=False)
        self.assert_ocr(task, '337', '^出战$', task.PRESET_GO_BOX)
        for number in ('401', '337'):
            self.assert_ocr(task, number, '分组', task.PRESET_GROUP_BOX)
        self.assert_ocr(task, '401', '队伍1', task.PRESET_NAME_BOX)
        self.assert_ocr(task, '208', '队伍1', task.PRESET_NAME_BOX)
