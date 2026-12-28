"""当期爬塔：用真实帧回放庭院入口、每日奖励、活动首页卡片、玩法页和预设面板的识别。
两期活动（安可合战、罪狱试炼）走同一套代码：活动名对得上时按名字复核，对不上（换活动没改
EVENT_NAME）时按卡片上的大字认玩法名。"""
from unittest.mock import PropertyMock, patch

import numpy as np

from tests._support import OK_AVAILABLE
from tests._vision_frames import VisionFrameTest, requires_local_frames

if OK_AVAILABLE:
    from src.tasks.GameEventsBattleTask import GameEventsBattleTask


class PreviousEvent(GameEventsBattleTask):
    """上一期的爬塔：同一套代码只换活动名。"""
    EVENT_NAME = '罪狱试炼'


class TowerFrameTest(VisionFrameTest):
    # 庭院里入口图标中心的实测位置：当期（金色光环）狐栖归处一张、经典庭院两种镜头各一张，
    # 上一期（蓝鸟圆盘）三张。值是 (In_Home 认出的庭院, 图标中心)。
    ICONS = {'394': (2, (0.715, 0.468)), '395': (1, (0.382, 0.350)), '396': (1, (0.370, 0.364)),
             '203': (2, (0.711, 0.441)), '204': (1, (0.375, 0.294)), '205': (1, (0.363, 0.306))}
    CARD_CROP = (130, 390, 280, 690)       # 当期首页左侧爬塔卡片（名字列 + 「战斗」标签）的像素框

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

    def _inside(self, rect, center, margin=0.02):
        left, top, right, bottom = rect
        return left + margin < center[0] < right - margin and top + margin < center[1] < bottom - margin

    @requires_local_frames('394', '395', '396', '79', '175', '203', '204', '205')
    def test_entry_position_follows_the_courtyard_skin_and_lands_on_the_icon(self):
        for number, (skin, center) in self.ICONS.items():
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertEqual(self._skin(self._task(GameEventsBattleTask)), skin)
                rects = self._entry_rects(GameEventsBattleTask, skin)
                own, other = rects[:2], rects[2:]          # 当前皮肤的两个位置在前，另一个皮肤在后
                self.assertTrue(any(self._inside(rect, center) for rect in own), (rects, center))
                if number in ('394', '395', '396'):        # 当期的图标落在第一个位置上
                    self.assertTrue(self._inside(own[0], center), own[0])
                self.assertFalse(any(self._inside(rect, center) for rect in other))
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
        card = task._tower_card()                       # 活动名对不上的首页：点标签旁那一列大字
        self.assertEqual(card.name, '罪狱试炼')
        self.assertTrue(0.157 < (card.x + card.width / 2) / 1920 < 0.195)

    @requires_local_frames('399')
    def test_the_card_is_found_anywhere_on_the_screen(self):
        """卡片放在哪一列各期不同：把当期首页的爬塔卡片挪到右半屏、再挪到两块搜索区的分界线上，
        都读得到、点的是名字那一列。"""
        self.set_frame('399')
        image = self.executor.frame.copy()
        x1, y1, x2, y2 = self.CARD_CROP
        card = image[y1:y2, x1:x2].copy()
        backdrop = np.median(image[y1 + 10:y2 - 10, x2 + 20:x2 + 140].reshape(-1, 3), axis=0)
        image[y1:y2, x1:x2] = backdrop                  # 原位置的卡片抹掉，只剩挪过去的那张
        task = self._task(GameEventsBattleTask)
        for center_x in (0.80, 0.50):
            with self.subTest(center_x=center_x):
                moved = image.copy()
                left = int(center_x * 1920) - (x2 - x1) // 2
                moved[y1:y2, left:left + x2 - x1] = card
                self.set_image(moved)
                self.assertEqual(task._event_entry_state(), 'home')
                hit = task._tower_card()
                self.assertEqual(hit.name, '安可合战')
                self.assertAlmostEqual((hit.x + hit.width / 2) / 1920, center_x, delta=0.01)
        self.set_image(image)
        self.assertIsNone(task._tower_card())           # 只剩抹掉卡片的那张：什么都不点

    @requires_local_frames('399', '400', '206', '207')
    def test_a_stale_event_name_still_enters_the_tower_page(self):
        """换活动没改 EVENT_NAME：卡片按「战斗」标签找、玩法名从卡片上读，玩法页按读到的
        名字认标题。"""
        stale = (('399', '400', '安可合战', PreviousEvent), ('206', '207', '罪狱试炼', GameEventsBattleTask))
        for home, page, name, cls in stale:
            with self.subTest(home=home):
                self.set_frame(page)
                fresh = self._task(cls)                  # 还没读卡片：旧活动名对不上标题
                self.assertFalse(fresh.ocr(match=fresh._title_re, box=fresh.box_of_screen(*fresh.TITLE_BOX)))
                self.set_frame(home)
                task = self._task(cls)
                self.assertEqual(task._tower_card().name, name)
                task.click_box = lambda box, **kw: self.set_frame(page)
                self.assertTrue(task.tower_page())
                self.assertEqual(task._card_name, name)
                self.assertEqual(task._game_name, name)
                self.assertTrue(task.ocr(match=task._title_re, box=task.box_of_screen(*task.TITLE_BOX)))
                task.log_warning.assert_not_called()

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
