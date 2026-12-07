import unittest
from importlib.util import find_spec
from unittest.mock import patch

from tests._support import requires_ok
from tests.test_abyss_shadows import _ASSET_LIB, _ocr_replay_task, _set_vision_frame


class ConsecutiveThresholdTest(unittest.TestCase):
    def test_only_adjacent_qualifying_readings_establish_a_lower_bound(self):
        from src.tasks.battle_readings import ConsecutiveThreshold

        threshold = ConsecutiveThreshold(37)
        for value, expected in ((36, None), (37, None), (38, 37), (38, 38),
                                (None, None), (40, None), (39, None), (41, 39)):
            with self.subTest(value=value, expected=expected):
                self.assertEqual(threshold.observe(value), expected is not None)
                self.assertEqual(threshold.confirmed, expected)
        threshold.reset()
        self.assertIsNone(threshold.confirmed)
        self.assertFalse(threshold.observe(42))


@requires_ok
@unittest.skipUnless(_ASSET_LIB.is_dir() and find_spec('onnxocr'), '需要本地截图和应用 OCR')
class BattleScoreFrameTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.task = _ocr_replay_task()

    def test_battle_scores_and_other_screens(self):
        from src.tasks.battle_readings import read_battle_score

        # 76 的零分旁有技能层数；275、276 的同款成绩栏分别覆盖正分和退战弹窗遮罩。
        frames = {'76': 0, '274': 0, '275': 3_083_419, '276': 40_127_132,
                  '73': None, '74': None, '75': None, '77': None, '78': None,
                  '211': None, '294': None, '295': None}
        for width in (1280, 1600, 1920, 2560):
            for frame, expected in frames.items():
                with self.subTest(width=width, frame=frame):
                    _set_vision_frame(self.task, frame, (width, width * 9 // 16))
                    self.assertEqual(read_battle_score(self.task), expected)

    def test_obscured_digits_and_skill_counts_do_not_trigger_retreat(self):
        from src.tasks.battle_readings import read_battle_score

        for number in ('76', '275'):
            with self.subTest(frame=number):
                _set_vision_frame(self.task, number)
                frame = self.task.executor.frame
                h, w = frame.shape[:2]
                # 遮住中间一位，保留标题、两侧的其他数位和技能图标。
                frame[round(h * 0.156):round(h * 0.217), round(w * 0.152):round(w * 0.173)] = 0
                self.assertIsNone(read_battle_score(self.task))

    def test_popup_handling_invalidates_a_score_from_the_previous_frame(self):
        from src.tasks.battle_readings import read_battle_score

        _set_vision_frame(self.task, '275')
        original = self.task.ocr
        def read(**kwargs):
            hits = original(**kwargs)
            if kwargs.get('match') == '当前成绩':
                _set_vision_frame(self.task, '277')
            return hits
        with patch.object(self.task, 'ocr', side_effect=read):
            self.assertIsNone(read_battle_score(self.task))
