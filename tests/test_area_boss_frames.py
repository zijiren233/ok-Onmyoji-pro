"""地域鬼王：用应用的 OCR 回放列表、详情页与提示的真实帧，检查挑鬼王用到的识别区域。"""
from unittest.mock import Mock

from tests._support import OK_AVAILABLE
from tests._vision_frames import VisionFrameTest, requires_local_frames

if OK_AVAILABLE:
    from src.tasks.AreaBossTask import AreaBossTask


@requires_local_frames('补1', '补3', '121', '122', '123', '补2', '348', '349')
class AreaBossListFrameTest(VisionFrameTest):
    """列表卡片：由标题列定位，规则行在标题下方一行，悬赏页签的卡片没有规则行。"""

    def cards(self, tab, number):
        task = self.task(AreaBossTask)
        task.config["Area Boss"] = tab
        self.set_frame(number)
        return task, [(title, rule) for title, rule, _cy in task._list_cards()]

    def test_cards_and_their_rules_are_read_on_every_list_tab(self):
        cases = {
            ('收藏', '补1'): [('少林寺藏经阁', '限定晴明出战')],
            ('热门', '补3'): [('击杀512003次', '自动回复鬼火减3'), ('击杀449417次', '限定晴明出战'),
                             ('击杀283377次', '限定68回合')],
            ('最新', '121'): [('三味书屋', '限定67回合'), ('秦始皇兵马俑', '我方成员数保持≥5'),
                             ('独山湖', '治疗效果下降60%')],
            ('征服', '122'): [('历史排名:3388', '治疗效果下降80%'), ('历史排名:50919', '治疗效果下降80%')],
            ('收藏', '123'): [('少林寺藏经阁', '治疗效果下降80%'), ('蝴蝶谷', '治疗效果下降80%'),
                             ('神农架', '至少2个R卡上阵')],
            # 滚动过的热门列表：顶上那张只剩规则行露在扫描区上沿，不算一张卡片
            ('热门', '349'): [('击杀182065次', '至少2个N卡上阵'), ('击杀52449次', '至少4个R卡上阵'),
                             ('击杀14941次', '限定博雅出战')],
            ('悬赏', '补2'): [('白尼罗河', None), ('莱茵河', None), ('蝴蝶谷', None)],
            ('悬赏', '348'): [('独山湖', None), ('安第斯山脉', None), ('爱丁古堡', None), ('红海', None)],
        }
        for (tab, number), expected in cases.items():
            with self.subTest(frame=number):
                self.assertEqual(self.cards(tab, number)[1], expected)

    def test_todays_beaten_boss_is_the_only_card_with_a_red_challenge(self):
        beaten = {('悬赏', '348'): {'独山湖'}, ('收藏', '123'): {'少林寺藏经阁'},
                  ('热门', '补3'): {'击杀449417次'}, ('征服', '122'): {'历史排名:50919'},
                  ('热门', '349'): set(), ('悬赏', '补2'): set(), ('最新', '121'): set(),
                  ('收藏', '补1'): {'少林寺藏经阁'}}
        for (tab, number), expected in beaten.items():
            with self.subTest(frame=number):
                task, _ = self.cards(tab, number)
                cards = task._list_cards()
                self.assertTrue(cards)
                self.assertEqual({title for title, _rule, cy in cards if task._card_done(cy)}, expected)

    @requires_local_frames('123')
    def test_cards_are_found_by_their_titles_wherever_the_list_has_scrolled(self):
        task, _ = self.cards('收藏', '123')
        before = task._list_cards()
        # 把卡片区整体下移 60 像素、顶部补面板底色，模拟列表滚动后的样子：卡片不再停在固定的行上
        frame = task.frame.copy()
        x0, y0, x1, y1 = int(0.655 * 1920), int(0.27 * 1080), int(0.915 * 1920), int(0.96 * 1080)
        shift = 60
        frame[y0 + shift:y1, x0:x1] = frame[y0:y1 - shift, x0:x1]
        frame[y0:y0 + shift, x0:x1] = frame[int(0.505 * 1080), int(0.69 * 1920)]
        self.set_image(frame)
        after = task._list_cards()
        self.assertEqual([(title, rule) for title, rule, _cy in after],
                         [(title, rule) for title, rule, _cy in before])
        for (title, _rule, was), (_title, _rule, now) in zip(before, after, strict=True):
            self.assertAlmostEqual(now, was + shift / 1080, delta=0.012, msg=title)
        # 「挑战」红字跟着卡片走
        self.assertEqual({title for title, _rule, cy in after if task._card_done(cy)}, {'少林寺藏经阁'})


@requires_local_frames('120', '71', '02', '350', '补1', '348', '349', '66', '67')
class AreaBossDetailFrameTest(VisionFrameTest):
    """详情页的鬼王名、规则、等级与「极」难度；点卡片后的落点判据；两种提示。"""

    def test_detail_page_reads_the_boss_its_rule_and_the_level(self):
        cases = {'120': ('少林寺藏经阁', '治疗效果下降80%', 60, False),
                 '71': ('秦始皇兵马俑', '我方成员数保持≥5', 60, False),
                 '02': ('少林寺藏经阁', '限定晴明出战', 60, False),
                 # 「极」难度页：入口变成「普」，没有等级数字，规则行写的是词条说明
                 '350': ('鸟巢', '通关当前星级可选择效果进行进阶挑战', None, True)}
        for number, (name, rule, level, ultra) in cases.items():
            with self.subTest(frame=number):
                task = self.task(AreaBossTask)
                self.set_frame(number)
                self.assertTrue(task._detail_open())
                # 标题是毛笔字，「鸟巢」的首字会认成形近的「乌」
                self.assertIn(task._detail_name(), {name, name.replace('鸟', '乌')})
                self.assertEqual(task._detail_rule(), rule)
                self.assertEqual(task._read_level(), level)
                self.assertEqual(task._ultra_mode(), ultra)
        for number in ('补1', '348', '349', '66', '67'):
            with self.subTest(frame=number):
                task = self.task(AreaBossTask)
                self.set_frame(number)
                self.assertFalse(task._detail_open())
                self.assertIsNone(task._read_level())

    def test_clicking_a_card_lands_on_the_detail_page_a_reputation_toast_or_nothing(self):
        cases = {'120': '少林寺藏经阁', '348': 'locked', '349': None}
        for number, expected in cases.items():
            with self.subTest(frame=number):
                task = self.task(AreaBossTask)
                task.click_rect_random = Mock()
                task.wait_until = lambda condition, **_: condition()
                self.set_frame(number)
                result = task._open_card('卡片', 0.41)
                self.assertEqual('locked' if result == 'locked' else result, expected)

    def test_reputation_and_daily_cap_toasts_are_told_apart(self):
        cases = {'348': (True, False), '349': (False, True), '71': (False, True),
                 '01': (False, False), '120': (False, False), '123': (False, False)}
        for number, (locked, capped) in cases.items():
            with self.subTest(frame=number):
                task = self.task(AreaBossTask)
                self.replay_wait_ocr(task)
                self.set_frame(number)
                self.assertEqual(bool(task._LOCKED_TOAST_RE.search(task._toast_text())), locked)
                self.assertEqual(task._boss_daily_cap_toast(), capped)

    def test_close_box_sits_on_the_pink_cross_that_only_the_detail_page_has(self):
        def glow(task):
            blue, green, red = (task.frame.astype(int)[..., i] for i in range(3))
            height, width = blue.shape
            x0, y0, x1, y1 = task._DETAIL_CLOSE_BOX
            patch = slice(int(y0 * height), int(y1 * height)), slice(int(x0 * width), int(x1 * width))
            pink = (red[patch] > 170) & (blue[patch] > 110) & (red[patch] > green[patch] + 40)
            return float(pink.mean())

        task = self.task(AreaBossTask)
        for number in ('120', '71', '02', '350'):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertGreater(glow(task), 0.05)
        for number in ('补1', '348', '349', '66', '67'):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertEqual(glow(task), 0.0)
