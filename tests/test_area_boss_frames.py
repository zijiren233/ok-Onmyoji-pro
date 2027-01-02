"""地域鬼王：用应用的 OCR 回放列表、详情页、提示与「今日挑战」面板的真实帧，检查挑鬼王用到的识别区域。"""
import re
from unittest.mock import Mock

import numpy as np

from tests._support import OK_AVAILABLE
from tests._vision_frames import VisionFrameTest, requires_local_frames

if OK_AVAILABLE:
    from src.tasks.AreaBossTask import AreaBossTask


@requires_local_frames('补1', '补3', '121', '122', '123', '补2', '348', '349', '353')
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
            # 带悬赏角标的热门列表：角标是标题右侧的一块红，不进标题列
            ('热门', '353'): [('击杀263472次', '治疗效果下降50%'), ('击杀206115次', '限定71回合'),
                             ('击杀191846次', '至少2个N卡上阵')],
            ('悬赏', '补2'): [('白尼罗河', None), ('莱茵河', None), ('蝴蝶谷', None)],
            ('悬赏', '348'): [('独山湖', None), ('安第斯山脉', None), ('爱丁古堡', None), ('红海', None)],
        }
        for (tab, number), expected in cases.items():
            with self.subTest(frame=number):
                self.assertEqual(self.cards(tab, number)[1], expected)

    # 「挑战」是金红色的卡片。素材里的列表帧都是当天次数用完之后截的：金红的正好是「今日挑战」面板里
    # 有头像的那几只（鸟巢、独山湖；更早一天是少林寺藏经阁），其余全是黑灰字
    VIVID = {('悬赏', '348'): {'独山湖'}, ('收藏', '123'): {'少林寺藏经阁'},
             ('热门', '补3'): {'击杀449417次'}, ('征服', '122'): {'历史排名:50919'},
             ('热门', '349'): set(), ('悬赏', '补2'): set(), ('最新', '121'): set(),
             ('收藏', '补1'): {'少林寺藏经阁'}, ('热门', '353'): {'击杀263472次', '击杀206115次'}}

    def test_only_vivid_challenges_are_enterable(self):
        """金红色的「挑战」点得进去，黑灰字的今天打不了：九张列表帧逐张卡片对。"""
        for (tab, number), expected in self.VIVID.items():
            with self.subTest(frame=number):
                task, _ = self.cards(tab, number)
                cards = task._list_cards()
                self.assertTrue(cards)
                self.assertEqual({title for title, _rule, cy in cards if task._card_ready(cy)}, expected)

    @requires_local_frames('353')
    def test_the_bounty_ribbon_does_not_make_a_dark_challenge_look_enterable(self):
        """能悬赏的卡片右上角有红色角标。素材里带角标的那张「挑战」恰好也是金红的，这里把角标单独抠出来
        贴到一张黑灰字卡片上：黑灰字加角标不能被当成点得进去。"""
        task, _ = self.cards('热门', '353')
        rows = {title: cy for title, _rule, cy in task._list_cards()}
        red, ribboned, black = rows['击杀263472次'], rows['击杀206115次'], rows['击杀191846次']
        frame = task.frame
        height, width = frame.shape[:2]
        blue, green, channel_red = (frame[..., i].astype(int) for i in range(3))
        red_ink = (channel_red > 130) & (channel_red > green + 70) & (channel_red > blue + 70)

        def strip(cy, image):
            top, left = int(round((cy - 0.15) * height)), int(0.79 * width)
            return image[top:top + 194, left:left + 269]

        glyph = strip(red, red_ink)
        grown = glyph.copy()
        for dy in range(-3, 4):
            for dx in range(-3, 4):
                grown |= np.roll(np.roll(glyph, dy, axis=0), dx, axis=1)
        ribbon = strip(ribboned, red_ink) & ~grown      # 角标自己的红：带角标的卡片减去同一位置的红字
        self.assertGreater(int(ribbon.sum()), 1000)
        synthetic = frame.copy()
        target = strip(black, synthetic)
        target[ribbon] = strip(ribboned, frame)[ribbon]
        self.set_image(synthetic)
        task.config["Area Boss"] = "热门"
        vivid = {title for title, _rule, cy in task._list_cards() if task._card_ready(cy)}
        self.assertEqual(vivid, {'击杀263472次', '击杀206115次'})
        self.assertFalse(task._card_ready(black))

    def test_dark_cards_are_skipped_without_being_clicked(self):
        """一屏全是黑灰字：一张都不点，滑到底也没有能挑战的。"""
        task = self.task(AreaBossTask)
        task.click_rect_random = Mock(side_effect=AssertionError("黑灰字的卡片不该点"))
        task._swipe = Mock()
        self.set_frame('121')
        self.assertIsNone(task._pick_boss())
        task._swipe.assert_called()
        task.log_info.assert_any_call("跳过「三味书屋」：「挑战」是黑灰字，今天打不了")

    def test_the_first_vivid_card_is_the_one_opened(self):
        """金红的卡片才点：从上往下第一张金红的卡片被打开，它下面的黑灰字卡片不碰。"""
        task = self.task(AreaBossTask)
        task.config["Area Boss"] = "热门"
        self.set_frame('353')
        rows = {title: cy for title, _rule, cy in task._list_cards()}
        task._open_card = Mock(return_value='鸟巢')
        task._detail_rule = Mock(return_value='治疗效果下降50%')
        self.assertEqual(task._pick_boss(), '鸟巢')
        task._open_card.assert_called_once_with('击杀263472次', rows['击杀263472次'])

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
        # 「挑战」的金红色跟着卡片走
        self.assertEqual({title for title, _rule, cy in after if task._card_ready(cy)}, {'少林寺藏经阁'})

    @requires_local_frames('123')
    def test_a_card_partly_under_the_tab_bar_is_uncovered_before_it_is_judged(self):
        """卡片滚到页签栏底下、「挑战」被压住一截：金红只剩字脚，直接判会当成黑灰字。先把列表往下挪一点，
        卡片整个露出来再判，才是金红、才点得进去；挪了还压着（列表已在最上）才按看得见的部分判。"""
        task, _ = self.cards('收藏', '123')
        whole = task.frame.copy()
        clear = {title: cy for title, _rule, cy in task._list_cards()}
        x0, y0, x1, y1 = int(0.655 * 1920), int(0.27 * 1080), int(0.915 * 1920), int(0.96 * 1080)
        shift = 100
        buried = whole.copy()
        buried[y0:y1 - shift, x0:x1] = whole[y0 + shift:y1, x0:x1]
        buried[y1 - shift:y1, x0:x1] = whole[int(0.505 * 1080), int(0.69 * 1920)]
        self.set_image(buried)
        rows = {title: cy for title, _rule, cy in task._list_cards()}
        self.assertIn('少林寺藏经阁', rows)
        top = rows['少林寺藏经阁']
        self.assertTrue(task._card_clipped(top))
        self.assertFalse(task._card_ready(top))             # 只剩字脚：直接判就成了黑灰字
        self.assertFalse(any(task._card_clipped(cy) for cy in rows.values() if cy != top))

        def uncover(x_from, y_from, _x_to, y_to, _duration):
            self.assertGreater(y_to, y_from)                 # 往下挪：卡片往下走
            self.assertAlmostEqual(y_to - y_from, 0.088 + task._NUDGE_MARGIN - (top - 0.27), delta=0.005)
            self.set_image(whole)

        task._swipe = Mock(side_effect=uncover)
        task._open_card = Mock(return_value='少林寺藏经阁')
        task._detail_rule = Mock(return_value='治疗效果下降80%')
        self.assertEqual(task._pick_boss(), '少林寺藏经阁')
        task._open_card.assert_called_once_with('少林寺藏经阁', clear['少林寺藏经阁'])
        self.assertEqual(task._swipe.call_count, 1)
        task.log_info.assert_any_call("跳过「蝴蝶谷」：「挑战」是黑灰字，今天打不了")

        # 列表挪不动：按看得见的部分判，这张卡片记下不再看，不卡在原地
        task = self.task(AreaBossTask)
        task.config["Area Boss"] = "收藏"
        task._swipe = Mock()
        self.set_image(buried)
        self.assertIsNone(task._pick_boss())
        self.assertEqual(task._swipe.call_count, 3)          # 挪一次，上滑到底两次
        task.log_info.assert_any_call("跳过「少林寺藏经阁」：「挑战」是黑灰字，今天打不了")


@requires_local_frames('120', '71', '02', '350', '补1', '348', '349', '66', '67', '376')
class AreaBossDetailFrameTest(VisionFrameTest):
    """详情页的鬼王名、规则、等级与「极」难度；点卡片后的落点判据；两种提示。"""

    @requires_local_frames('67', '68', '69', '70', '120', '350')
    def test_glowing_chests_are_told_from_claimed_bowls(self):
        """打赢回到详情页，底部三档奖励位亮着的达摩（白脸、外圈一圈青色光晕）是没领的挑战奖励；
        领过的是福盆。档位看的是全服通关人数：没到档位的达摩和今天没打过、档位已到的不亮，都是没有光晕的白脸。
        「获得奖励」卷轴压在上面时三格都不亮，卷轴本身由基类的通用判据认。"""
        task = self.task(AreaBossTask)
        for number, glowing in (('68', [0.467, 0.586, 0.744]), ('71', []), ('376', []), ('70', []), ('120', []),
                                ('350', []), ('69', [])):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertEqual([round(cx, 3) for cx, _cy in task._glowing_chests()], glowing)
        for number, scroll in (('69', True), ('68', False), ('70', False), ('67', False)):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertEqual(bool(task.ocr(match=AreaBossTask.REWARD_SCROLL_RE,
                                               box=task.box_of_screen(*AreaBossTask.REWARD_SCROLL_BOX))), scroll)

    def test_todays_score_tells_whether_the_boss_was_fought(self):
        """详情页「世界 / 小组 / 评分」那一条里自己的评分：今天打过有分，没打过是 0；提示条压着那一行、
        或不在详情页时读不到。下面一行关主的评分不会被当成本方的。"""
        task = self.task(AreaBossTask)
        for number, score in (('376', 0), ('68', 35700), ('70', 35700), ('02', 35700), ('120', 35700),
                              ('350', 35645), ('71', None), ('补1', None), ('348', None), ('349', None),
                              ('66', None), ('67', None)):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertEqual(task._detail_score(), score)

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


@requires_local_frames('352', '351', '01', '123', '348', '353', '120', '补2', '349', '71', '350')
class AreaBossTodayPanelFrameTest(VisionFrameTest):
    """「今日挑战」面板的槽位、悬赏页签顶部的奖励横条、详情页的「极 / 普」入口。"""

    def test_today_slots_are_read_only_while_the_panel_is_open(self):
        cases = {'352': ['left', 'left', 'locked'], '351': ['fought', 'fought', 'locked']}
        task = self.task(AreaBossTask)
        for number, expected in cases.items():
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertTrue(task._today_panel_open())
                self.assertEqual([task._today_slot(cx) for cx in task._TODAY_SLOT_X], expected)
        # 面板没展开时槽位的位置是地图或别的页面，不能当成面板来读
        for number in ('01', '123', '348', '353', '120'):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertFalse(task._today_panel_open())

    def test_bounty_header_tells_whether_the_reward_is_claimed(self):
        cases = {('悬赏', '补2'): True, ('悬赏', '348'): False, ('悬赏', '349'): None, ('收藏', '补2'): None}
        for (tab, number), expected in cases.items():
            with self.subTest(frame=number, tab=tab):
                task = self.task(AreaBossTask)
                task.config['Area Boss'] = tab
                self.set_frame(number)
                self.assertEqual(task._read_bounty_header(), expected)

    def test_ultra_toggle_is_told_from_the_entry_beside_the_difficulty_title(self):
        cases = {'120': ('极', False), '02': ('极', False), '350': ('普', True), '71': ('', False)}
        task = self.task(AreaBossTask)
        for number, (entry, ultra) in cases.items():
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertEqual(task._judge_text(), '难度选择' + entry)
                self.assertEqual(task._ultra_mode(), ultra)


@requires_local_frames('386', '387', '384', '389', '385', '408', '03', '120', '376', '350', '66', '67', '68')
class AreaBossDifficultyModeFrameTest(VisionFrameTest):
    """普通 / 极两种详情页的入口文字与等级；打完停到的「分享」页（极与普通难度两种）。"""

    def test_both_kinds_of_detail_page_tell_which_mode_the_entry_switches_to(self):
        """普通难度页的入口是「极」，等级读得出；「极」页的入口是「普」，没有等级数字，星级徽记「伍星」。
        刚弹过「星级未解锁」的页面一样。"""
        cases = {'386': ('极', 60, False), '03': ('极', 60, False), '120': ('极', 60, False), '376': ('', 40, False),
                 '387': ('普', None, True), '384': ('普', None, True), '389': ('普', None, True), '350': ('普', None, True)}
        for number, (entry, level, ultra) in cases.items():
            with self.subTest(frame=number):
                task = self.task(AreaBossTask)
                self.set_frame(number)
                self.assertTrue(task._detail_open())
                self.assertEqual(task._ultra_mode(), ultra)
                self.assertEqual(task._judge_text(), '难度选择' + entry)
                self.assertEqual(task._read_level(), level)
        task = self.task(AreaBossTask)
        self.set_frame('389')
        self.assertTrue(task.ocr(match=re.compile('星级未解锁'), box=task.box_of_screen(0.40, 0.28, 0.62, 0.36)))
        for number in ('387', '384', '350'):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertTrue(task.ocr(match=re.compile('^伍星$'), box=task.box_of_screen(0.25, 0.14, 0.40, 0.24)))

    def test_the_share_page_after_a_fight_is_told_from_its_title_or_share_row_and_nothing_else_is(self):
        """打完的「分享」页：「极」右上写着「当前选择结果」，普通难度（每周首杀，408 帧）没有
        这行字，认右下的分享行；详情页（两种难度）、列表、结算页、别的弹窗都不算。"""
        task = self.task(AreaBossTask)
        for number in ('385', '408'):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertTrue(task._share_page_open())
                self.assertFalse(task._detail_open())
        for number in ('386', '387', '384', '389', '350', '03', '120', '376', '66', '67', '68'):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertFalse(task._share_page_open())

    def test_leaving_the_share_page_clicks_the_back_orb_once(self):
        """分享页只点左上角的返回珠一下：之后落到详情页就收手，哪儿都没回到（返回珠没点动）就告警留证，
        不再点。极与普通难度的报告页同判同走。"""
        for number in ('385', '408'):
            with self.subTest(frame=number):
                clicks = []
                task = self.task(AreaBossTask)
                task.click_rect_random = lambda rect, **kwargs: clicks.append(rect)
                task.wait_until = lambda condition, **_: condition()
                task._settlement_page = Mock(return_value=None)
                task._detail_open = Mock(side_effect=[True])
                self.set_frame(number)
                self.assertTrue(task._leave_share_page())
                self.assertEqual(clicks, [task._SHARE_BACK_RECT])

                task._detail_open = Mock(return_value=False)
                self.assertTrue(task._leave_share_page())
                self.assertEqual(clicks, [task._SHARE_BACK_RECT] * 2)
                self.assertTrue(any(c.kwargs.get('screenshot') for c in task.log_warning.call_args_list))


@requires_local_frames('384', '376', '120', '03')
class AreaBossPresetPanelFrameTest(VisionFrameTest):
    """详情页右侧「队伍预设」面板。未通关的详情页右缘少一个「分享战绩」，入口和面板整体上移一截：
    面板各框跟着入口文字挪；已通关的页面照量取的位置。"""

    def replay(self, task, closed, opened):
        """回放一次换队（不真点）：点入口换到面板开着的帧，点「出战」换回关着的帧。
        返回点击落点 [(是哪个, x, y)]，「出战」记的是搜索框的上下沿。"""
        clicks = []
        task.wait_until = lambda condition, **_: condition()

        def on_click_box(box, **kwargs):
            x, y = box.x / 1920, (box.y + box.height / 2) / 1080
            clicks.append(('入口' if x > 0.89 else '卡片', round(x, 3), round(y, 3)))
            if x > 0.89:
                self.set_frame(opened)

        def on_wait_click(match, box=None, **kwargs):
            hit = task.ocr(match=match, box=box)
            if hit and match.pattern == '^出战$':
                clicks.append(('出战', round(box.y / 1080, 3), round((box.y + box.height) / 1080, 3)))
                self.set_frame(closed)
            return hit

        task.click_box = on_click_box
        task.wait_click_ocr = on_wait_click
        return clicks

    @staticmethod
    def go_text(task, dy=0.0):
        """面板底部「出战」在（按偏移 dy 挪过的）搜索框里读不读得到，读到返回它的中心 y。"""
        x0, y0, x1, y1 = task._PRESET_GO_BOX
        hits = task.ocr(match=re.compile('^出战$'), box=task.box_of_screen(x0, y0 + dy, x1, y1 + dy)) or []
        return round((hits[0].y + hits[0].height / 2) / 1080, 3) if hits else None

    def test_the_panel_follows_the_entry_button(self):
        """未通关的详情页（右缘三个按钮）「队伍预设」文字高出一截，面板同样上移：按原来的框读不到
        「出战」，按入口文字的偏移挪过框就读得到；已通关的页面（四个按钮）不挪。"""
        task = self.task(AreaBossTask)
        for number, shift in (('376', -0.118), ('384', -0.118), ('120', 0.0), ('03', 0.0)):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertAlmostEqual(task._preset_panel_shift(), shift, delta=0.01)
        self.set_frame('384')
        self.assertIsNone(self.go_text(task))                    # 面板开着，原来的「出战」框罩不到
        self.assertAlmostEqual(self.go_text(task, task._preset_panel_shift()), 0.69, delta=0.01)
        self.set_frame('376')
        self.assertIsNone(self.go_text(task, task._preset_panel_shift()))   # 面板关着怎么都读不到
        self.set_frame('03')
        self.assertAlmostEqual(self.go_text(task), 0.809, delta=0.01)
        self.set_frame('120')
        self.assertIsNone(self.go_text(task))

    def test_a_team_is_picked_and_deployed_on_both_kinds_of_detail_page(self):
        """从关着的面板走完一遍：点入口、点队名卡片、点「出战」后面板收起。未通关的页面（乌巢，
        目标在列表第一行）与已通关的页面（少林寺藏经阁，目标在列表最后一行）都选得中。"""
        for closed, opened, team, card_y, go_top, go_bottom in (
                ('376', '384', '卑食挖土', 0.277, 0.66, 0.724), ('120', '03', '雪长线', 0.753, 0.778, 0.842)):
            with self.subTest(opened=opened):
                task = self.task(AreaBossTask)
                clicks = self.replay(task, closed, opened)
                self.set_frame(closed)
                self.assertTrue(task.switch_team_by_page_preset(team, scrollbar=task._PRESET_SCROLLBAR))
                self.assertEqual([c[0] for c in clicks], ['入口', '卡片', '出战'])
                self.assertAlmostEqual(clicks[1][2], card_y, delta=0.01)       # 点在这张卡片的名字上
                self.assertEqual((clicks[2][1], clicks[2][2]), (go_top, go_bottom))
                task.log_warning.assert_not_called()

    def test_a_panel_that_is_already_open_is_not_clicked_shut(self):
        """面板已经开着就直接选队，不再点入口（入口点了会把面板收起来）。"""
        task = self.task(AreaBossTask)
        clicks = self.replay(task, '376', '384')
        self.set_frame('384')
        self.assertTrue(task.switch_team_by_page_preset('卑食挖土', scrollbar=task._PRESET_SCROLLBAR))
        self.assertEqual([c[0] for c in clicks], ['卡片', '出战'])
