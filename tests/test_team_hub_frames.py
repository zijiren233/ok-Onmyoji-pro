"""组队大厅的真实帧：二级列展开、收起（含列表里有队伍的收起态）各态认得准。"""
from tests._vision_frames import VisionFrameTest, requires_local_frames

# 御魂、探索、觉醒、妖气封印的二级列展开态（含邀请条压在列上的一张）
OPEN = ('53', '164', '165', '166', '354', '355', '356', '390')
# 收起态：入口页、各玩法的选中页；列表里有的有队伍、有的「暂无队伍」
CLOSED = ('155', '167', '186', '187', '188', '189', '192', '226', '228', '237', '239', '344', '392', '393')


@requires_local_frames(*OPEN, *CLOSED)
class TeamHubSubmenuFrameTest(VisionFrameTest):
    """二级列开没开：展开态的子项在列里居中、一行一项；收起态这块区域是队伍列表或「暂无队伍」，
    列表里有队伍时「副本名」下面紧跟「等级」一行，不能当成两行子项。"""

    def test_open_and_closed_columns_are_told_apart(self):
        from src.tasks.YoukiSealTask import YoukiSealTask

        task = self.task(YoukiSealTask)
        for number in OPEN:
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertTrue(task._submenu_open())
        for number in CLOSED:
            with self.subTest(frame=number):
                self.set_frame(number)
                self.assertFalse(task._submenu_open())
