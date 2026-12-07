"""在应用的模板引擎中加载整套标注和裁图，检查缩放后的匹配区域。"""

import json
import re
import unittest
from pathlib import Path

from tests._support import requires_ok


@requires_ok
class TemplateCatalogTest(unittest.TestCase):
    def test_published_crops_match_coco_sources(self):
        from PIL import Image

        assets = Path(__file__).resolve().parents[1] / "assets"
        data = json.loads((assets / "coco_annotations.json").read_text(encoding="utf-8"))
        images = {row["id"]: row for row in data["images"]}
        names = {row["id"]: row["name"] for row in data["categories"]}
        crops = {}
        for path in (assets / "templates").glob("*.png"):
            match = re.fullmatch(r"(.+)_(\d+)x(\d+)_(\d+)_(\d+)", path.stem)
            self.assertIsNotNone(match, path.name)
            self.assertNotIn(match[1], crops)
            crops[match[1]] = path, tuple(map(int, match.groups()[1:]))

        for annotation in data["annotations"]:
            name = names[annotation["category_id"]]
            image = images[annotation["image_id"]]
            x, y, width, height = annotation["bbox"]
            with self.subTest(template=name), Image.open(assets / image["file_name"]) as source:
                path, geometry = crops[name]
                self.assertEqual(source.size, (image["width"], image["height"]))
                self.assertTrue(0 <= x < x + width <= source.width)
                self.assertTrue(0 <= y < y + height <= source.height)
                # 只有小裁片的来源图以 (0, 0) 为原点，游戏内的位置由裁片文件名记录。
                if (width, height) != source.size:
                    self.assertEqual(geometry, (*source.size, x, y))
                pixels = source.crop((x, y, x + width, y + height)).convert("RGB")
                with Image.open(path) as published:
                    self.assertEqual(published.size, pixels.size)
                    self.assertTrue(published.convert("RGB").tobytes() == pixels.tobytes())

    def test_load_all_templates_at_supported_resolutions(self):
        import numpy as np
        from ok.feature.FeatureSet import FeatureSet

        assets = Path(__file__).resolve().parents[1] / "assets"
        coco = assets / "coco_annotations.json"
        folder = assets / "templates"
        expected = {row["name"] for row in json.loads(coco.read_text(encoding="utf-8"))["categories"]}
        for path in folder.glob("*.png"):
            crop = re.fullmatch(r"(.+)_\d+x\d+_\d+_\d+", path.stem)
            self.assertIsNotNone(crop, path.name)
            expected.add(crop[1])
        for width, height in ((1280, 720), (1600, 900), (1920, 1080), (2560, 1440)):
            engine = FeatureSet(False, str(coco), 0.002, 0.002, template_folder=str(folder))
            engine.check_size(np.zeros((height, width, 3), dtype=np.uint8))
            self.assertTrue(engine.process_data())
            self.assertTrue(expected.issubset(engine.feature_dict))
            for name in expected:
                with self.subTest(name=name, width=width, height=height):
                    box = engine.box_dict[name]
                    self.assertEqual(engine.feature_dict[name].mat.shape[:2], (box.height, box.width))
                    self.assertTrue(0 <= box.x < box.x + box.width <= width)
                    self.assertTrue(0 <= box.y < box.y + box.height <= height)
