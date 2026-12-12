from unittest.mock import Mock, patch

from tests._support import OK_AVAILABLE
from tests._vision_frames import VisionFrameTest

if OK_AVAILABLE:
    from src.tasks.verify.tables import GENERATED, PAGE_ITEMS


class VerifyPageFrameTest(VisionFrameTest):
    def test_home_mail_verification_opens_the_mailbox_and_checks_its_title(self):
        from src.tasks.verify.tables import VerifyHomeEmail

        for home, landing, expected in (('175', '181', True), ('176', '184', True), ('175', '49', False)):
            with self.subTest(home=home, landing=landing):
                task = self.task(VerifyHomeEmail)
                task._results = []
                self.set_frame(home)
                task.in_home_and_back = Mock(return_value=True)
                task.report_ocr = task.snapshot = task.back_home_checked = Mock()
                self.replay_wait_ocr(task)

                def follow_click(name, *, box, threshold, **_):
                    hit = task.find_one(name, box=box, threshold=threshold)
                    if hit:
                        self.set_frame(landing)
                    return hit

                task.wait_click_feature = follow_click
                self.assertEqual(task.verify(), expected)

    def test_page_markers(self):
        samples = {
            'VerifyPageAwake': ('25', '25b', '25c', '72'),
            'VerifyPageGoryou': ('06', '124', '125'),
            'VerifyPageHero': ('10', '62'),
            'VerifyPageSoulZones': ('29', '29b', '29c', '157', '补4', '补5'),
            'VerifyPageSougenbi': ('补4', '341'),
            'VerifyPageAreaBoss': ('01', '121', '122', '123', '补1', '补2', '补3'),
            'VerifyPageDelegation': ('138',),
            'VerifyPageKekkai': ('140',),
            'VerifyPageSecret': ('34e',),
            'VerifyPageDuel': ('33',),
            'VerifyPageWanted': ('147', '148'),
            'VerifyPageHunt': ('73', '78'),
            'VerifyPageYoukai': ('112', '238'),
        }
        page_classes = {cls.__name__: cls for cls in GENERATED}
        for name, _, _, _, features, pattern, region, _ in PAGE_ITEMS:
            task = self.task(page_classes[name])
            # 固定帧只识别一次；线上轮询会在下一帧重复同一个 OCR 调用。
            self.replay_wait_ocr(task)
            task.find_one = Mock(side_effect=AssertionError('OCR 判据不需要匹配入口模板'))
            negatives = ('49', '175', '141', '127', '34')
            if name == 'VerifyPageSecret':
                negatives += ('34b', '34c', '34d', '216', '217')
            if name == 'VerifyPageSougenbi':
                negatives += ('29', '29b', '29c', '157', '补5')   # 同处御魂页的其他页签
            for number in samples[name] + negatives:
                with self.subTest(target=name, frame=number):
                    self.set_frame(number)
                    self.assertEqual(task.arrived(features, pattern, region), number in samples[name])

    def test_template_only_criterion(self):
        from src.tasks.verify.tables import VerifyPageHero
        task = self.task(VerifyPageHero)
        task.wait_ocr = Mock(side_effect=AssertionError('模板判据不需要 OCR'))
        for number, expected in [('49', True), ('48', False)]:
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertEqual(task.arrived(['Exploration_Hero']), expected)

    def test_courtyard_probe_does_not_move_camera_or_close_popups(self):
        from src.tasks.verify.navigation import VerifyHomeProbe

        task = self.task(VerifyHomeProbe)
        del task._coop_gate  # 使用线上门禁，验证此探测确实不触发操作。
        task.In_Home = task.click_relative = task.click = Mock(side_effect=AssertionError("只读探测触发了操作"))
        for frame, expected in (("79", True), ("88", True), ("89", True), ("138", False)):
            with self.subTest(frame=frame):
                self.set_frame(frame)
                task._results = []
                self.assertEqual(task.verify(), expected)

    def test_capture_reads_the_saved_frame(self):
        from src.tasks.verify.diagnostics import VerifyCapture

        self.set_frame("138")
        task = self.task(VerifyCapture)
        task.shot_folder = Mock(return_value="shots")
        task.save_frame = Mock(return_value="shots/1.png")
        task.ocr = Mock(side_effect=AssertionError("采集不应执行游戏任务门禁"))
        task.sleep = Mock()
        with patch("src.tasks.verify.diagnostics.time") as clock:
            clock.monotonic.side_effect = [0, 1, 61]
            self.assertTrue(task.verify())
        self.assertIs(task.save_frame.call_args.args[0], self.executor.frame)
        self.assertTrue(any("式神委派" in str(call) for call in task.log_info.call_args_list))

    def test_capture_sensitivity_zero_saves_any_change(self):
        from src.tasks.verify.diagnostics import VerifyCapture

        self.set_frame("138")
        first = self.executor.frame
        changed = first.copy()
        changed[:32, :32] = 255
        task = self.task(VerifyCapture)
        task.config.update({"采集秒数": 5, "变化灵敏度": 0})
        task.next_frame = Mock(side_effect=[first, changed, changed])
        task.shot_folder = Mock(return_value="shots")
        task.save_frame = Mock(return_value="shots/frame.png")
        task.sleep = Mock()
        with patch("src.tasks.verify.diagnostics.time.monotonic", side_effect=[0, 1, 2, 3, 6]), \
             patch("src.tasks.verify.diagnostics.BaseTask.ocr", return_value=[]):
            self.assertTrue(task.verify())
        self.assertEqual(task.save_frame.call_count, 2)

    def test_explore_map_with_open_and_closed_toolbar(self):
        from src.tasks.verify.navigation import VerifyEnterExplore

        task = self.task(VerifyEnterExplore)
        self.replay_wait_ocr(task)
        task.in_home_and_back = task.click_explore_entrance = Mock(return_value=True)
        task.Back_Home = task.back_home_checked = task.snapshot = Mock()
        for number, expected in (('48', True), ('49', True), ('138', False)):
            with self.subTest(frame=number):
                self.set_frame(number)
                task._results = []
                self.assertEqual(task.verify(), expected)
