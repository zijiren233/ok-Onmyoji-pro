"""阴阳寮宴会：用应用的 OCR 回放寮首页、寮神社排期板、料理页与开启弹窗、挂卡与轮换面板的真实帧。"""
import re

from tests._support import OK_AVAILABLE
from tests._vision_frames import VisionFrameTest, requires_local_frames

if OK_AVAILABLE:
    from src.tasks.BanquetTask import BanquetTask


@requires_local_frames('196', '365', '366', '367', '368', '369', '370', '371', '372', '373', '374', '90')
class BanquetFrameTest(VisionFrameTest):
    def test_progress_is_read_only_while_a_banquet_runs(self):
        """左上「宴会进度」：宴会中各页都读得到（挂卡、轮换面板盖不住它），平时寮首页与料理页没有。"""
        task = self.task(BanquetTask)
        for number, expected in (('369', (1, 10)), ('370', (2, 10)), ('371', (3, 10)), ('372', (3, 10)),
                                 ('373', (5, 10)), ('374', (10, 10)), ('90', None), ('196', None),
                                 ('365', None), ('366', None), ('368', None)):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertEqual(task._banquet_progress(), expected)

    def test_hall_is_told_from_the_bottom_bar(self):
        """底栏「寮信息」：在寮首页读得到；挂卡与轮换面板、神社、料理页盖住底栏时读不到。"""
        task = self.task(BanquetTask)
        for number, expected in (('90', True), ('369', True), ('373', True), ('374', True),
                                 ('370', False), ('371', False), ('372', False), ('196', False),
                                 ('365', False), ('366', False), ('368', False)):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertEqual(task._in_hall(), expected)

    def test_hall_with_a_covered_bottom_bar_is_still_the_hall(self):
        """宴会在进行而底栏被盖住：左上的「宴会进度」露着就算在寮首页（不点会退出寮的返回箭头）；
        挂卡面板后面同样露着进度，要靠「轮换」木牌分清。平时（没有宴会）靠顶上的标题「阴阳寮」认，
        神社排期板、料理页、挂卡与轮换面板都不算。"""
        task = self.task(BanquetTask)
        for number, expected in (('369', True), ('373', True), ('374', True), ('90', True),
                                 ('370', False), ('371', False), ('372', False), ('196', False), ('365', False)):
            with self.subTest(frame=number):
                self.set_frame(number)
                image = task.frame.copy()
                x0, y0, x1, y1 = BanquetTask.HALL_BAR_BOX
                image[int(y0 * image.shape[0]):int(y1 * image.shape[0]) + 1,
                      int(x0 * image.shape[1]):int(x1 * image.shape[1]) + 1] = 0
                self.set_image(image)
                self.assertFalse(task.ocr(match='寮信息', box=task.box_of_screen(*BanquetTask.HALL_BAR_BOX)))
                self.assertEqual(task._in_hall(), expected)

    def test_banquet_card_is_on_the_shrine_board(self):
        task = self.task(BanquetTask)
        self.set_frame('196')
        self.assertTrue(task.ocr(match=BanquetTask.CARD_RE, box=task.box_of_screen(*BanquetTask.CARD_BOX)))
        self.set_frame('90')
        self.assertFalse(task.ocr(match=BanquetTask.CARD_RE, box=task.box_of_screen(*BanquetTask.CARD_BOX)))

    def test_cooking_page_title_and_ready_bubble(self):
        task = self.task(BanquetTask)
        for number in ('365', '366', '368'):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertTrue(task._banquet_page_open())
        for number in ('90', '196', '369'):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertFalse(task._banquet_page_open())
        self.set_frame('365')
        self.assertRegex(task._text_in(BanquetTask.BUBBLE_BOX), BanquetTask.READY_RE)
        count = BanquetTask.OPEN_COUNT_RE.search(task._text_in(BanquetTask.OPEN_COUNT_BOX))
        self.assertEqual((count.group(1), count.group(2)), ('0', '2'))

    def test_open_confirm_dialog_and_conflict_notice(self):
        """确认弹窗在时「取消」读得到；点「确定」被别的寮集体活动挡住时提示压上来，弹窗不关。"""
        task = self.task(BanquetTask)
        for number, prompt, busy in (('365', False, False), ('366', True, False), ('368', True, True)):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertEqual(task._open_prompt_open(), prompt)
                self.assertEqual(task.guild_activity_busy(), busy)
                if prompt:
                    self.assertTrue(task.ocr(match='确定', box=task.box_of_screen(*BanquetTask.PAGE_OK_BOX)))
                    self.assertTrue(task.ocr(match='取消', box=task.box_of_screen(*BanquetTask.PAGE_CANCEL_BOX)))

    def test_rotation_panel_and_swap_page(self):
        task = self.task(BanquetTask)
        for number in ('370', '372'):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertTrue(task._rotate_panel_open())
        for number in ('369', '371', '373'):
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertFalse(task._rotate_panel_open())
        self.set_frame('371')
        self.assertTrue(task.ocr(match='宴会式神轮换', box=task.box_of_screen(*BanquetTask.SWAP_TITLE_BOX)))
        self.assertTrue(task.ocr(match=re.compile('放入'), box=task.box_of_screen(*BanquetTask.FILL_BOX)))
        for number in ('370', '372'):     # 挂卡面板同一位置是「退出此界面后开始自动轮换」的提示字
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertFalse(task.ocr(match=re.compile('放入'), box=task.box_of_screen(*BanquetTask.FILL_BOX)))
