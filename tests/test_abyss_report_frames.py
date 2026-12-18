"""战报多人卡片、已清空分区与奖励遮罩的回归。"""

from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tests._support import OK_AVAILABLE, requires_ok
from tests._vision_frames import VisionFrameTest

if OK_AVAILABLE:
    import cv2
    import numpy as np
    from ok.feature.FeatureSet import FeatureSet

    from src.tasks.AbyssShadowsTask import AbyssShadowsTask
    from tests.test_abyss_shadows import _vision_task
    from tools.ocr_audit import _load_image


_SIZES = ((1280, 720), (1600, 900), (1920, 1080), (2560, 1440))


@requires_ok
class ReportCardAndIconTest(unittest.TestCase):
    def test_multiplayer_cards_and_cleared_regions(self):
        assets = Path(__file__).resolve().parents[1] / 'assets'
        feature_set = FeatureSet(False, str(assets / 'coco_annotations.json'), 0.002, 0.002,
                                 default_threshold=0.8, template_folder=str(assets / 'templates'))
        task = _vision_task(feature_set=feature_set)
        fixtures = Path(__file__).with_name('fixtures')
        icons = _load_image(fixtures / 'abyss_report_region_icons.png')
        cards = _load_image(fixtures / 'abyss_report_challengers.png')
        report = np.full((1080, 1920, 3), 128, np.uint8)
        for y, icon in zip((195, 395), np.hsplit(icons, 2), strict=True):
            report[y:y + 140, 175:305] = icon
        for card, portrait in zip(task.CARDS, np.hsplit(cards, 6), strict=True):
            x, y = int(card['click'][0] * 1920), int(card['click'][1] * 1080)
            report[y - 80:y + 80, x - 94:x + 94] = portrait

        task._open_report = Mock(return_value=True)
        task._dismiss_gain_popup = Mock(return_value=None)
        task.click_relative = Mock()
        for size in _SIZES:
            with self.subTest(size=size):
                task.executor.frame = cv2.resize(report, size, interpolation=cv2.INTER_CUBIC)
                task.executor.method = SimpleNamespace(width=size[0], height=size[1])
                self.assertEqual([task.region_state(r) for r in task.SIDE_POINTS],
                                 ['sealed', 'egg', None, None])
                for region in ('神龙暗域', '孔雀暗域'):
                    self.assertEqual(task._switch_region_via_report(region), 'done')
                task.click_relative.assert_not_called()
                live, cleared = task.plan_cards()
                self.assertFalse(cleared)
                self.assertEqual([card['idx'] for card in live], [0, 2, 3, 4, 5])
                for card, expected in zip(live, (2, 11, 13, 15, 36), strict=True):
                    self.assertAlmostEqual(task._report_card_hp(card), expected, delta=1.5)


class ReportRewardOverlayTest(VisionFrameTest):
    def test_health_bars_require_an_uncovered_report(self):
        task = self.task(AbyssShadowsTask)
        for number, expected in (('284', (28, 5, 0, 85, 64, 97)), ('291', None), ('270', None)):
            self.set_frame(number)
            frame = self.executor.frame
            for size in _SIZES:
                with self.subTest(number=number, size=size):
                    self.executor.frame = cv2.resize(frame, size, interpolation=cv2.INTER_CUBIC)
                    for card in task.CARDS:
                        hp = task._report_card_hp(card)
                        if expected is None:
                            self.assertIsNone(hp)
                        else:
                            self.assertAlmostEqual(hp, expected[card['idx']], delta=1.5)

    def test_reward_must_close_before_using_underlying_report(self):
        task = self.task(AbyssShadowsTask)
        task.snapshot = task.wait_click_ocr = Mock()
        self.executor.sleep = lambda *_: None   # 确认窗轮询的小睡不落框架 executor
        self.set_frame('291')
        reward = self.executor.frame
        self.set_frame('290')
        report = self.executor.frame

        class _StepClock:
            """navigation.time 替身：每次 time.time() 前进 0.5s，补点窗不空转真实秒数。"""
            t = 1000.0

            @staticmethod
            def time():
                _StepClock.t += 0.5
                return _StepClock.t

        from src.tasks.mixins import navigation
        for size in _SIZES:
            for closes in (True, False):
                with self.subTest(size=size, closes=closes), \
                        patch.object(navigation, 'time', _StepClock):
                    self.executor.frame = cv2.resize(reward, size, interpolation=cv2.INTER_CUBIC)
                    self.executor.method = SimpleNamespace(width=size[0], height=size[1])
                    def tap(rect, **_):
                        self.assertEqual(rect, task.GAIN_TAP_RECT)
                        if closes:
                            self.executor.frame = cv2.resize(report, size, interpolation=cv2.INTER_CUBIC)
                    task.click_rect_random = Mock(side_effect=tap)
                    self.assertIs(task._open_report(), closes)
                    self.assertEqual(task.click_rect_random.call_count, 1 if closes else 2)
