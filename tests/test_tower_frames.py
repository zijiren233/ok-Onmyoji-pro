"""当期爬塔：用真实帧回放庭院的「活动」灯笼、每日奖励、活动首页卡片、玩法页和预设面板的识别。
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
    # 右上角有「活动」灯笼的庭院帧：六种皮肤、昼夜共九张（灯笼不随皮肤和镜头挪）
    SIGN_FRAMES = ('79', '171', '394', '406', '174', '175', '203', '204', '205')
    # 灯笼圆盘的像素实测框（归一化）：点击区中心应落在它里面
    SIGN_DISC_BOX = (0.909, 0.183, 0.956, 0.275)
    # 灯笼不放「活动」小字的页面：活动首页、玩法页、奖励弹窗、战斗中
    SIGN_ABSENT_FRAMES = ('206', '207', '397', '398', '399', '400', '211')
    CARD_CROP = (130, 390, 280, 690)       # 当期首页左侧爬塔卡片（名字列 + 「战斗」标签）的像素框

    def _on_skin(self, cls, skin):
        return patch.object(cls, 'home_ui', new_callable=PropertyMock, return_value=skin)

    def _task(self, cls):
        task = self.task(cls)
        task.wait_ocr = lambda box, match, **kw: task.ocr(box=box, match=match)
        return task

    def _skin(self, task):
        """In_Home 认出的庭院：1 经典庭院、2 狐栖归处。"""
        town, _off = task._classify_home_hits(task._find_home_features())
        self.assertIsNotNone(town)
        return 2 if town.name.startswith('Fox_') else 1

    def _inside(self, rect, center, margin=0.02):
        left, top, right, bottom = rect
        return left + margin < center[0] < right - margin and top + margin < center[1] < bottom - margin

    def _images(self, *numbers):
        from tools.ocr_audit import _load_image
        from tools.tpl_match import find_asset
        from tests._vision_frames import ASSETS
        return {number: _load_image(find_asset(ASSETS, number)) for number in numbers}

    @requires_local_frames(*SIGN_FRAMES)
    def test_the_event_sign_is_found_on_every_skin_and_lands_on_the_disc(self):
        """进活动的入口是右上角的「活动」灯笼，不随皮肤和镜头变：先模板匹配（灯笼圆盘的
        裁片、宽范围），匹配不到再读小字带——九帧都认得出，点击区中心落在圆盘上。"""
        task = self._task(GameEventsBattleTask)
        for number in self.SIGN_FRAMES:
            with self.subTest(frame=number):
                self.set_frame(number)
                rect = task._sign_rect()
                self.assertIsNotNone(rect)
                center = ((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2)
                self.assertAlmostEqual(center[0], 0.926, delta=0.006)
                self.assertTrue(0.21 < center[1] < 0.26, center)
                self.assertTrue(self._inside(self.SIGN_DISC_BOX, center, margin=0.004), center)

    @requires_local_frames(*SIGN_FRAMES)
    def test_the_event_template_covers_every_skin(self):
        """灯笼圆盘的裁片（人像和「活动」二字）在宽范围里认得出全部九帧（六种皮肤、昼夜，
        实测最低 0.88），非庭院帧全部低于阈值（实测最高 0.36）——模板正常时轮不到 OCR。"""
        task = self._task(GameEventsBattleTask)
        for number in self.SIGN_FRAMES:
            with self.subTest(frame=number):
                self.set_frame(number)
                score, center = task._find_template(task.SIGN_TEMPLATES, task.SIGN_BOX)
                self.assertGreaterEqual(score, task.SIGN_MIN_SCORE, score)
                self.assertAlmostEqual(center[0], 0.941, delta=0.004)
                self.assertTrue(0.21 < center[1] < 0.24, center)
        for number in self.SIGN_ABSENT_FRAMES:
            with self.subTest(frame=number):
                self.set_frame(number)
                score, _center = task._find_template(task.SIGN_TEMPLATES, task.SIGN_BOX)
                self.assertLess(score, task.SIGN_MIN_SCORE, score)

    @requires_local_frames(*SIGN_FRAMES)
    def test_the_event_caption_reads_as_text_on_every_skin(self):
        """小字带兜底：圆盘下缘的「活动」小字是描边艺术字，原尺寸 OCR 读不出，裁下小字带
        放大三倍再认——九张庭院帧都读得出，点击区中心落在圆盘上。"""
        task = self._task(GameEventsBattleTask)
        for number in self.SIGN_FRAMES:
            with self.subTest(frame=number):
                self.set_frame(number)
                rect = task._sign_rect_by_ocr()
                self.assertIsNotNone(rect)
                center = ((rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2)
                self.assertAlmostEqual(center[0], 0.9265, delta=0.006)
                self.assertTrue(0.21 < center[1] < 0.27, center)
                self.assertTrue(self._inside(self.SIGN_DISC_BOX, center, margin=0.004), center)

    @requires_local_frames(*SIGN_ABSENT_FRAMES)
    def test_pages_without_the_lantern_do_not_read_a_sign(self):
        """反例：活动首页、玩法页、奖励弹窗和战斗中的右上角没有灯笼——模板低于阈值、
        小字带也读不出「活动」，不返回点击区。"""
        task = self._task(GameEventsBattleTask)
        for number in self.SIGN_ABSENT_FRAMES:
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertIsNone(task._sign_rect())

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
        # 分组列/卡片列没有固定框（面板每期挪位）：特征识别出来之后，文字必须落在识别框里
        detected = {}
        for number in ('401', '337', '208'):
            self.set_frame(number)
            name_box, group_box, _ = task._detect_panel_geometry(GameEventsBattleTask._PANEL_SEARCH_BOX)
            self.assertIsNotNone(name_box, number)
            self.assertIsNotNone(group_box, number)
            detected[number] = (name_box, group_box)
        self.assert_ocr(task, '401', '分组', detected['401'][1])
        self.assert_ocr(task, '337', '分组', detected['337'][1])
        self.assert_ocr(task, '208', '分组', detected['208'][1])
        self.assert_ocr(task, '401', '队伍1', detected['401'][0])
        self.assert_ocr(task, '208', '队伍1', detected['208'][0])
        self.assert_ocr(task, '337', '葛叶土单', detected['337'][0])

    @requires_local_frames('401', '402', '403', '404', '405')
    def test_preset_panel_scrollbar(self):
        """面板右缘的滑块：滑槽/行程/卡片列按特征识别（面板每期挪位、没有固定标定），
        面板刚开时滑块在顶，滑过一屏到中段，到底后不再动；滑动前后帧差在识别出的行区
        右缘带里同样找得到这枚滑块。"""
        task = self._task(GameEventsBattleTask)

        def detect(number):
            self.set_frame(number)
            name_box, _, scrollbar = task._detect_panel_geometry(GameEventsBattleTask._PANEL_SEARCH_BOX)
            self.assertIsNotNone(name_box, number)
            self.assertIsNotNone(scrollbar, number)
            return name_box, scrollbar

        # 底态读数 0.87~0.89：识别口径的行程底锚按不含螺母的槽尾+0.025，比静态口径短
        for number, (low, high) in {'401': (0, 0.05), '402': (0, 0.05), '403': (0.2, 0.6),
                                    '404': (0.85, 1), '405': (0.85, 1)}.items():
            with self.subTest(frame=number):
                ratio = task._scrollbar_thumb_ratio(*detect(number)[1])
                self.assertTrue(low <= ratio < high, ratio)
        frames = self._images('402', '403', '404', '405')
        name_402, _ = detect('402')
        for before, after in (('402', '403'), ('403', '404')):
            with self.subTest(swipe=f'{before}->{after}'):
                self.set_image(frames[after])
                strip = task._follow_thumb(name_402, frames[before])
                self.assertIsNotNone(strip)
                self.assertTrue(0.83 < strip[0] < strip[1] < 0.862, strip)
                readings = {}
                for number, image in frames.items():
                    self.set_image(image)
                    readings[number] = task._scrollbar_thumb_ratio(*strip)
                self.assertLess(readings['402'], 0.2)
                self.assertTrue(0.3 < readings['403'] < 0.5, readings)
                self.assertGreater(readings['404'], 0.8)
                self.assertLess(abs(readings['405'] - readings['404']), 0.02)   # 到底后再滑不再动
        self.set_image(frames['405'])
        self.assertIsNone(task._follow_thumb(name_402, frames['404']))

    @requires_local_frames('402', '403')
    def test_preset_panel_without_calibration_still_drags_back_to_top(self):
        """没给标定滑块的面板：探测滑之后行区和滑块连成一片、按列分不出滑块，
        按亮条特征找到滑块条照样拖回顶——拖过后再拖一下不动就算到顶。"""
        frames = self._images('402', '403')
        top, middle = frames['402'], frames['403']
        task = self.task(GameEventsBattleTask)
        self.set_frame('403')
        box, _, _ = task._detect_panel_geometry(GameEventsBattleTask._PANEL_SEARCH_BOX)
        self.assertIsNotNone(box)
        self.set_image(middle)
        self.assertIsNone(task._detect_scrollbar_thumb(box, top))
        gestures = []

        def drag(x, y, to_x, to_y, *, duration):
            gestures.append((round(x / 1920, 3), round(y / 1080, 3), round(to_y / 1080, 3), duration))
            self.set_image(top)     # 拖后滑块回到顶上，再拖不动
        task.swipe = drag
        self.assertTrue(task._drag_followed_thumb_to_top(box, top))
        self.assertEqual(len(gestures), 2)
        x, y, to_y, duration = gestures[0]
        self.assertTrue(0.84 < x < 0.855, x)              # 拖的是滑块条
        self.assertAlmostEqual(y, 0.388, delta=0.01)      # 从中部那帧的滑块中心起拖
        self.assertAlmostEqual(to_y, 0.186, delta=0.01)
        self.assertEqual(duration, 0.6)
        self.assertAlmostEqual(gestures[1][1], 0.258, delta=0.01)   # 第二下从顶上的滑块中心起拖

    @requires_local_frames('402', '404')
    def test_panel_reopened_away_from_the_top_is_dragged_back_in_one_gesture(self):
        """游戏记着面板上次的滚动位置：面板停在底部再打开时，按识别出的滑槽标定拖一下
        滑块就回到顶上，不逐屏往回滑。"""
        frames = self._images('402', '404')
        task = self.task(GameEventsBattleTask)
        self.set_frame('402')
        name_box, _, scrollbar = task._detect_panel_geometry(GameEventsBattleTask._PANEL_SEARCH_BOX)
        self.assertIsNotNone(scrollbar)
        mid_x = (name_box[0] + name_box[2]) / 2
        self.set_image(frames['404'])
        gestures = []

        def drag(x, y, to_x, to_y, *, duration):
            gestures.append((round(x / 1920, 3), round(y / 1080, 3), round(to_y / 1080, 3), duration))
            self.set_image(frames['402'])
        task.swipe = drag
        self.assertTrue(task._swipe_list_to_top(
            mid_x, name_box[1] + 0.06, name_box[3] - 0.08, scrollbar=scrollbar))
        self.assertEqual(len(gestures), 1)
        x, y, to_y, duration = gestures[0]
        self.assertTrue(0.84 < x < 0.855, x)              # 拖的是滑块条
        self.assertTrue(0.595 < y < 0.62, y)             # 从底部那帧的滑块身上起拖
        self.assertAlmostEqual(to_y, 0.238, delta=0.01)
        self.assertEqual(duration, 0.6)

    @requires_local_frames('402', '403', '404', '405')
    def test_bottom_search_stops_two_swipes_after_the_thumb_stops(self):
        """从顶部往下找：滑过两屏到底，滑块不再动之后再滑两下收工——一共四下；
        每轮的文字都在变（回弹抖动），文字判据帮不上忙。"""
        frames = self._images('402', '403', '404', '405')
        task = self.task(GameEventsBattleTask)
        self.set_frame('402')
        name_box, _, scrollbar = task._detect_panel_geometry(GameEventsBattleTask._PANEL_SEARCH_BOX)
        self.assertIsNotNone(scrollbar)
        mid_x = (name_box[0] + name_box[2]) / 2
        self.set_image(frames['402'])
        shown = iter(('403', '404', '405'))
        swipes = []

        def swipe(*args, **kwargs):
            swipes.append(args)
            self.set_image(frames[next(shown, '405')])
        task._swipe = swipe
        counter = iter(range(100))
        self.assertTrue(task._swipe_list_to_bottom(
            mid_x, name_box[1] + 0.06, name_box[3] - 0.08,
            lambda: ('p', next(counter)), lambda: False, scrollbar=scrollbar))
        self.assertEqual(len(swipes), 4)
        self.assertTrue(all(args[-1] == 0.8 for args in swipes))   # 逐屏慢滑，不是拖滑块

    def test_team_switch_uses_panel_detection_without_static_fallback(self):
        """换队把「只认特征识别、无静态回退」的口径传给共享入口：识别锚窗是搜索窗不是
        任何一期的固定框，滑块标定不再传（由识别给出）。"""
        task = self.task(GameEventsBattleTask)
        seen = {}
        task._preset_entry = lambda: ((0, 0, 1, 1), (0.5, 0.5))
        task.switch_team_by_page_panel = lambda *a, **k: seen.update(k) or True
        task.config[task.PRESET_ENABLE_KEY] = True
        task.config["Team Name"] = '刻'
        self.assertTrue(task._select_tower_team())
        self.assertEqual(seen.get('name_box'), GameEventsBattleTask._PANEL_SEARCH_BOX)
        self.assertIsNone(seen.get('group_box'))
        self.assertIsNone(seen.get('scrollbar'))
        self.assertFalse(seen.get('panel_static'))
