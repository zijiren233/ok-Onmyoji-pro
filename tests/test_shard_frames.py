"""式神挑战页与探索地图章节列表的真实帧回放：页面量取（章节名、页签、行标签、竖排名、挑战券）
与章节列表翻页、进章节的真实 OCR 链路。需要本地素材库与应用 OCR（缺失时整模块跳过）。"""
import os
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import requires_ok as _requires_ok
from tests._vision_frames import VisionFrameTest, requires_local_frames

if _requires_ok:
    from src.tasks.ShardChallengeTask import ShardChallengeTask
    from src.tasks.WantedQuestsTask import WantedQuestsTask
    from src.tasks.mixins.shard_page import chapter_number

MAP_FRAMES = ('380', '381', '382')
SHARD_FRAMES = ('377', '378', '379')


class ChapterNumberTest(unittest.TestCase):
    def test_chapter_numbers(self):
        for text, number in (('第十八章', 18), ('第八章', 8), ('第二十八章', 28), ('第十章', 10), ('第十九章', 19),
                             ('第三章', 3), ('第两章', 2), ('第二十一章', 21), ('七章', 7)):
            with self.subTest(text=text):
                self.assertEqual(chapter_number(text), number)
        for text in ('', None, '章', '第一百章', '第百章', '主线', '挑战', '第十X章', '二十八'):
            with self.subTest(text=text):
                self.assertIsNone(chapter_number(text))


class _Recorder:
    """替身点击记录：回放时不真点，只记落点。"""

    def __init__(self):
        self.points = []

    def __call__(self, rect, **_):
        self.points.append(round((rect[1] + rect[3]) / 2, 3))


@_requires_ok
@requires_local_frames(*SHARD_FRAMES, *MAP_FRAMES, '83', '50', '212', '213')
class ShardPageFramesTest(VisionFrameTest):
    """式神挑战页：章节名、「挑战」、行标签、竖排名、挑战券。"""

    def test_shard_page_reads_chapter_rows_banner_and_tickets(self):
        task = self.task(WantedQuestsTask)
        for number, chapter, rows, banner, tickets in (
                ('377', 18, [(0.206, True), (0.331, True), (0.455, True)], (3, '镰鼬'), 746),
                ('378', 8, [(0.206, True), (0.331, False)], (None, None), 746),
                ('379', 8, [(0.206, True), (0.331, False)], (None, None), 746),
                ('83', 7, [(0.206, True), (0.330, True), (0.456, True)], (3, '鲤鱼烤'), 600)):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertEqual(task.shard_chapter(), chapter)
                self.assertTrue(task.shard_challenge_button())
                self.assertEqual([(round(y, 3), found) for y, found in task.shard_rows()], rows)
                self.assertEqual(task.shard_banner(), banner)
                self.assertEqual(task.shard_tickets(), tickets)
                self.assertEqual(task.shard_cost(), 1)
                self.assertEqual(task.shard_undiscovered_toast(), number == '379')
        # 第七章那帧竖条上的名字认错了一个字：对得上一部分就放行
        self.set_frame('83')
        task.click_rect_random = lambda *args, **kwargs: self.fail('竖条已经是第 3 个，不该再点')
        self.assertIs(task.select_shard_row(3, '鲤鱼精'), True)

    def test_selected_row_is_checked_by_the_banner(self):
        """竖条写着 3 和「镰鼬」：选第 3 个不用再点；选第 1 个点了两下竖条还是 3 就按核对
        失败处理；式神名对不上一个字同样失败，而且不去点。"""
        task = self.task(WantedQuestsTask)
        rec = _Recorder()
        task.click_rect_random = rec
        self.set_frame('377')
        self.assertIs(task.select_shard_row(3, '镰鼬'), True)
        self.assertEqual(rec.points, [])
        self.assertIs(task.select_shard_row(3, '山兔'), False)
        self.assertEqual(rec.points, [])
        task.log_warning.assert_called()
        rec.points.clear()
        self.assertIs(task.select_shard_row(1), False)
        self.assertEqual(rec.points, [0.206, 0.206])       # 点在第一行的位置，补点一次

    def test_undiscovered_rows_are_not_clicked(self):
        task = self.task(WantedQuestsTask)
        task.click_rect_random = lambda *args, **kwargs: self.fail('未发现的式神不该去点')
        self.set_frame('378')
        self.assertEqual(task.select_shard_row(2), 'undiscovered')
        self.assertIs(task.select_shard_row(3), False)    # 列表只有两行
        task.log_warning.assert_called()

    def test_shard_page_is_told_from_other_pages(self):
        task = self.task(WantedQuestsTask)
        nav = self.task(ShardChallengeTask)
        for number in MAP_FRAMES:
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertIsNone(task.shard_challenge_button())
                self.assertIsNone(task.shard_chapter())      # 探索地图页首这一格没有文字
                # 地图上挑战券不在章节页那一格，框进去只剩半截数字
                self.assertNotEqual(task.shard_tickets(), 746)
                self.assertEqual(nav._map_tickets(), 746)
        for number in SHARD_FRAMES:
            with self.subTest(frame=number):
                self.set_frame(number)
                # 反过来：章节页的数字也不在地图那一格
                self.assertNotEqual(nav._map_tickets(), 746)
                self.assertEqual(task.shard_tickets(), 746)
        self.set_frame('50')
        self.assertEqual(task.shard_chapter(), 28)          # 第二十八章章节页的探索页签：有章节名、没有「挑战」
        self.assertIsNone(task.shard_challenge_button())

    def test_chapter_pages_without_the_shard_tab_fail_without_clicking(self):
        """第二十八章的章节页（探索页签、困 28 普通/困难选中）左栏没有「挑战」组：读不到「式神碎片」
        页签就按失败返回、不点；已经停在式神碎片页签上的帧也不用点，直接算到位。"""
        task = self.task(ShardChallengeTask)
        task.wait_until = lambda condition, **_: condition()
        clicks = []
        task.wait_click_ocr = lambda **kwargs: clicks.append(kwargs['match'].pattern)
        for number in ('50', '212', '213'):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertIs(task.open_shard_tab(), False)
                self.assertEqual(clicks, [])
        self.assertEqual(task.log_warning.call_count, 3)
        for number in SHARD_FRAMES:
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertIs(task.open_shard_tab(), True)
        self.assertEqual(clicks, [])
        self.assertEqual(task.log_warning.call_count, 3)


@_requires_ok
@requires_local_frames(*SHARD_FRAMES, *MAP_FRAMES, '48', '49', '50')
class ShardChallengeFramesTest(VisionFrameTest):
    """探索地图：章节列表、挑战券、进章节的真实 OCR 链路。"""

    def test_map_reads_chapters_and_tickets(self):
        task = self.task(ShardChallengeTask)
        for number, chapters in (('380', [26, 27, 28]), ('381', [17, 18, 19]), ('382', [1, 2, 3, 4]),
                                 ('48', [26, 27, 28]), ('49', [26, 27, 28])):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertTrue(task._on_map())
                self.assertEqual([n for n, _ in task._visible_chapters()], chapters)
                self.assertIn(task._map_tickets(), (746, 600))
        for number in (*SHARD_FRAMES, '50'):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertFalse(task._on_map())           # 章节页没有「主线」页签
                self.assertEqual(task._visible_chapters(), [])

    def test_scrolls_up_to_the_chapter_and_enters_it(self):
        """列表默认停在最后一章：往下拖手指看更早的章节，见到目标就点它的章节名，
        以页首章节名确认进了章节页。"""
        task = self.task(ShardChallengeTask)
        self.set_frame('380')
        drags = []

        def swipe(x, y, to_x, to_y, duration):
            drags.append((y, to_y))
            self.set_frame('381' if len(drags) == 1 else '382')

        task._swipe = swipe
        task.click_box = lambda box, **_: self.set_frame('377')
        self.assertTrue(task._enter_chapter(18))
        self.assertEqual(len(drags), 1)
        self.assertLess(drags[0][0], drags[0][1])          # 手指往下拖：看更早的章节
        self.assertEqual(task.shard_chapter(), 18)
        # 目标在第一章：再拖一次才见到；两次都往下拖
        drags.clear()
        self.set_frame('380')
        self.click_box = lambda box, **_: None
        self.assertIsNotNone(task._scroll_to_chapter(1))
        self.assertEqual(len(drags), 2)
        self.assertTrue(all(a < b for a, b in drags))

    def test_scrolls_back_when_the_target_is_later_than_the_visible_chapters(self):
        task = self.task(ShardChallengeTask)
        self.set_frame('382')
        drags = []
        task._swipe = lambda x, y, to_x, to_y, duration: drags.append((y, to_y))
        self.assertIsNone(task._scroll_to_chapter(20))     # 拖了列表不动：两次后按找不到处理
        self.assertEqual(len(drags), 2)
        self.assertTrue(all(a > b for a, b in drags))      # 手指往上拖：看更晚的章节
        task.log_warning.assert_called()

    def test_list_without_chapter_names_is_shown_before_scrolling(self):
        """一个章节名都读不到：地图上（停在「玩法」页签）点一下「主线」；不在地图上（列表收起了）
        找「展开」。各只试一次，还是读不到章节就按找不到处理。"""
        task = self.task(ShardChallengeTask)
        self.set_frame('380')
        task._visible_chapters = lambda: []
        clicked = []
        task.wait_click_ocr = lambda **kwargs: clicked.append(kwargs['match'].pattern) or True
        self.assertIsNone(task._scroll_to_chapter(18))
        self.assertEqual(clicked, ['^主线$'])            # 在地图上只点「主线」，试一次
        task._on_map = lambda: False
        clicked.clear()
        self.assertIsNone(task._scroll_to_chapter(18))
        self.assertEqual(clicked, ['^展开$'])
