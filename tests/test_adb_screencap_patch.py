"""adb 截屏多显示器适配补丁：MuMu 安卓 15 等镜像的 screencap 有两层问题——
输出前带「Multiple displays」告警行、且默认抓第一块屏（MuMu 主页）而非游戏所在屏。

补丁按配置的游戏包从 dumpsys 定位游戏所在逻辑屏并映射成 screencap -d 的
物理屏 ID；用带前缀/多屏/游戏缺失/纯损坏等桩帧验证各分支。
"""

import unittest

from tests._support import requires_ok

FAKE_WARNING = b'[Warning] Multiple displays were found, but no display id was specified!'
GAME_PACKAGE = 'com.netease.onmyoji'
GAME_SF_ID = 4619827767814508545
GAME_DISPLAY_DUMP = (
    "Display #0 (activities from top to bottom):\n"
    "  * Task{1 #1 type=standard A=10000:com.android.launcher}\n"
    "Display #2 (activities from top to bottom):\n"
    f"  * Task{{118 type=standard A=10003:{GAME_PACKAGE}}}\n"
    f"    topResumedActivity=ActivityRecord{{137 u0 {GAME_PACKAGE}/.Client t118}}\n"
)
VIEWPORTS_DUMP = (
    "mViewports=[DisplayViewport{type=INTERNAL, displayId=0, uniqueId='local:4619827820427265280', "
    "logicalFrame=Rect(0, 0 - 2560, 1440)}, DisplayViewport{type=INTERNAL, displayId=2, "
    f"uniqueId='local:{GAME_SF_ID}', logicalFrame=Rect(0, 0 - 2560, 1440)}}]"
)


@requires_ok
class AdbScreencapPatchTest(unittest.TestCase):
    """do_screencap 补丁：告警前缀剥离 + 游戏屏定位 + 各降级分支。"""

    def _patched_do_screencap(self):
        from src.bootstrap import install_adb_screencap_fix
        install_adb_screencap_fix()
        from ok.device.DeviceManager import DeviceManager
        return DeviceManager.do_screencap

    def _manager(self, responses, packages=None):
        import cv2
        import numpy as np

        _, ok_png = cv2.imencode('.png', np.full((16, 32, 3), 128, np.uint8))
        png_bytes = ok_png.tobytes()

        class FakeDevice:
            serial = '127.0.0.1:16384'

        class FakeManager:
            def __init__(self):
                self.cmds = []
                self.self_packages = packages

            @property
            def packages(self):
                return self.self_packages

            def shell_device(self, device, cmd, encoding=None, timeout=10):
                self.cmds.append(cmd)
                if cmd.startswith('screencap'):
                    # 返回值里的 <<PNG>> 占位符替换成真实 PNG 字节
                    return responses.get(cmd, png_bytes).replace(b'<<PNG>>', png_bytes)
                return responses.get(cmd, '')

        manager = FakeManager()
        return manager, FakeDevice(), png_bytes

    def test_warning_prefix_stripped_before_decode(self):
        """单屏口径（未配置游戏包）：PNG 前的告警前缀被丢弃后正常解码。"""
        do_screencap = self._patched_do_screencap()
        manager, device, _ = self._manager(
            {"screencap -p": FAKE_WARNING + b'junk' + b'<<PNG>>'}, packages=None)
        frame = do_screencap(manager, device)
        self.assertIsNotNone(frame)
        self.assertEqual(frame.shape, (16, 32, 3))
        self.assertEqual(manager.cmds, ["screencap -p"])

    def test_clean_png_untouched(self):
        do_screencap = self._patched_do_screencap()
        manager, device, _ = self._manager({}, packages=None)
        self.assertIsNotNone(do_screencap(manager, device))
        self.assertEqual(manager.cmds, ["screencap -p"])

    def test_game_display_located_and_captured(self):
        """多屏口径：按游戏包定位逻辑屏并映射到 screencap -d 的物理屏 ID，
        带告警前缀的指定屏帧正常解码；定位结果缓存后续帧不再 dumpsys。"""
        do_screencap = self._patched_do_screencap()
        targeted = f"screencap -d {GAME_SF_ID} -p"
        manager, device, _ = self._manager(
            {"dumpsys activity activities": GAME_DISPLAY_DUMP,
             "dumpsys display": VIEWPORTS_DUMP,
             targeted: FAKE_WARNING + b'junk' + b'<<PNG>>'},
            packages=[GAME_PACKAGE])
        frame = do_screencap(manager, device)
        self.assertIsNotNone(frame)
        self.assertEqual(frame.shape, (16, 32, 3))
        self.assertEqual(manager.cmds,
                         ["dumpsys activity activities", "dumpsys display", targeted])
        # 第二帧：走缓存，不再重复 dumpsys
        do_screencap(manager, device)
        self.assertEqual(manager.cmds[-1], targeted)

    def test_game_absent_falls_back_to_default(self):
        """游戏包不在任何屏上（未启动）→ 查询后回落默认抓取，不缓存定位。"""
        do_screencap = self._patched_do_screencap()
        dump = GAME_DISPLAY_DUMP.replace(GAME_PACKAGE, 'com.other.app')
        manager, device, _ = self._manager(
            {"dumpsys activity activities": dump,
             "dumpsys display": VIEWPORTS_DUMP},
            packages=[GAME_PACKAGE])
        self.assertIsNotNone(do_screencap(manager, device))
        self.assertEqual(manager.cmds,
                         ["dumpsys activity activities", "dumpsys display", "screencap -p"])

    def test_corrupt_bytes_still_none(self):
        do_screencap = self._patched_do_screencap()
        manager, device, _ = self._manager({"screencap -p": b'not a png at all'},
                                           packages=None)
        self.assertIsNone(do_screencap(manager, device))

    def test_none_device_is_none(self):
        do_screencap = self._patched_do_screencap()
        self.assertIsNone(do_screencap(object(), None))


if __name__ == '__main__':
    unittest.main()
