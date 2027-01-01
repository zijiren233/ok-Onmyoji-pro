"""「队伍预设」面板几何自动识别（_detect_panel_geometry）的真实帧回放：7 个已标定场景
识别值与静态标定几乎一致（新页面/面板挪位不改常量也能用），没有面板的画面不产出框。
需要本地素材库（缺失时整模块跳过）。"""
import os
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import requires_ok as _requires_ok
from tests._vision_frames import VisionFrameTest, requires_local_frames

if _requires_ok:
    from src.tasks.WantedQuestsTask import WantedQuestsTask

# (帧, 静态卡片列先验, 期望识别 name, 期望 group, 期望滑槽)
# 384 的先验是运行时有效框（静态标定 + 入口平移 dy=-0.12）
CASES = (
    ('401', (0.534, 0.214, 0.833, 0.653),
     (0.537, 0.212, 0.838, 0.651), (0.440, 0.212, 0.524, 0.651), (0.8484, 0.8526, 0.2581, 0.6222)),
    ('384', (0.580, 0.205, 0.872, 0.655),
     (0.580, 0.206, 0.873, 0.635), (0.480, 0.206, 0.553, 0.675), (0.8870, 0.8911, 0.2581, 0.6093)),
    ('74', (0.564, 0.319, 0.853, 0.757),
     (0.560, 0.321, 0.853, 0.750), (0.459, 0.321, 0.542, 0.777), (0.8672, 0.8714, 0.3739, 0.7639)),
    ('84', (0.542, 0.310, 0.835, 0.752),
     (0.536, 0.314, 0.833, 0.750), (0.439, 0.314, 0.522, 0.771), (0.8474, 0.8516, 0.3572, 0.7213)),
    ('44b', (0.430, 0.206, 0.727, 0.644),
     (0.435, 0.204, 0.727, 0.632), (0.333, 0.204, 0.417, 0.664), (0.7411, 0.7453, 0.2554, 0.6204)),
    ('199', (0.131, 0.266, 0.427, 0.705),
     (0.128, 0.269, 0.425, 0.705), (0.031, 0.268, 0.115, 0.705), (0.4391, 0.4432, 0.3119, 0.6759)),
    ('256', (0.152, 0.328, 0.518, 0.879),
     (0.152, 0.331, 0.518, 0.877), (0.025, 0.330, 0.130, 0.898), (0.5349, 0.5406, 0.3813, 0.8343)),
)


@_requires_ok
@requires_local_frames(*(case[0] for case in CASES), '380')
class PanelGeometryDetectTest(VisionFrameTest):
    def test_detection_matches_static_calibration(self):
        task = self.task(WantedQuestsTask)
        for frame, prior, name, group, scrollbar in CASES:
            with self.subTest(frame=frame):
                self.set_frame(frame)
                got = task._detect_panel_geometry(prior)
                self.assertIsNotNone(got)
                for label, got_box, want, delta in (('name', got[0], name, 0.012),
                                                    ('group', got[1], group, 0.018),
                                                    ('scrollbar', got[2], scrollbar, 0.012)):
                    self.assertIsNotNone(got_box, (frame, label))
                    for i, (got_v, want_v) in enumerate(zip(got_box, want, strict=False)):
                        # 滑槽槽尾（第 4 项）是软锚：RB 亮行比真槽尾短，按场景浮动到 ±0.04
                        self.assertAlmostEqual(got_v, want_v, delta=0.04 if i == 3 and label == 'scrollbar' else delta,
                                               msg=(frame, label, i))

    def test_no_panel_stays_in_screen(self):
        """没有面板的画面上识别靠形状特征兜底，可能产出形似面板的框（地图页的章节列表
        长得就像卡片列）——真假面板由「出战可见」把守，这里只守一件事：框不越出屏幕。"""
        task = self.task(WantedQuestsTask)
        self.set_frame('380')
        for box in task._detect_panel_geometry((0.542, 0.310, 0.835, 0.752)):
            if box is not None:
                # 滑槽元组第 5 位是螺母模板名，坐标合法性只看前 4 位
                self.assertTrue(all(0.0 < v < 1.0 for v in box[:4]), box)


if __name__ == '__main__':
    unittest.main()
