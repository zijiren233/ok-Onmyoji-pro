"""用应用的 OCR 和模板引擎回放素材库原图。"""

import os
import re
import unittest
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from tests._support import requires_ok

ASSETS = Path(os.environ.get('OK_ASSET_LIB') or Path.home() / '.zcode/assets/ok-Onmyoji')


def requires_local_frames(*numbers):
    available = all(any(ASSETS.glob(f'{number}_*.png')) for number in numbers)
    return unittest.skipUnless(available, f'需要本地截图 {", ".join(numbers)}')


@requires_ok
@unittest.skipUnless(ASSETS.is_dir() and find_spec('onnxocr'), '需要本地截图和应用 OCR')
class VisionFrameTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from ok.feature.FeatureSet import FeatureSet
        from tools.ocr_audit import _create_engine

        assets = Path(__file__).resolve().parents[1] / 'assets'
        engine = _create_engine(None)
        cls.executor = SimpleNamespace(
            scene=None, debug=False, locale='zh_CN', ocr_po_translation=None, text_fix={},
            config={'ocr': {'auto_simplify': True, 'default': {'lib': 'onnxocr'}}},
            blocked_by_pause=lambda: False, ocr_lib=lambda _: engine,
            feature_set=FeatureSet(False, str(assets / 'coco_annotations.json'), 0.002, 0.002,
                                   default_threshold=0.8, template_folder=str(assets / 'templates')),
            device_manager=SimpleNamespace(supported_ratio=None),
        )

    def set_frame(self, number):
        from tools.ocr_audit import _load_image
        from tools.tpl_match import find_asset

        image = _load_image(find_asset(ASSETS, number))
        self.executor.frame = image
        self.executor.method = SimpleNamespace(width=image.shape[1], height=image.shape[0])
        self.executor.next_frame = lambda: self.executor.frame

    def task(self, cls):
        task = cls(self.executor, None)
        task.config = task.default_config.copy()
        task._coop_gate = lambda: None
        task.log_info = Mock()
        task.log_warning = Mock()
        return task

    @staticmethod
    def replay_wait_ocr(task):
        """将一次等待缩成对当前素材原图的一次框架识别。"""
        def read(match=None, box=None, threshold=0, **_):
            return task.ocr(match=match, box=box, threshold=threshold)

        task.wait_ocr = read

    def assert_ocr(self, task, number, pattern, box, expected=True, threshold=0):
        with self.subTest(frame=number, text=pattern):
            self.set_frame(number)
            self.assertEqual(bool(task.ocr(match=re.compile(pattern), box=task.box_of_screen(*box),
                                           threshold=threshold)), expected)

    def assert_template(self, task, number, name, box, expected=True, threshold=0.7):
        with self.subTest(frame=number, template=name):
            self.set_frame(number)
            self.assertEqual(bool(task.find_one(name, box=task.box_of_screen(*box),
                                                threshold=threshold)), expected)
