"""adb 截屏/输入多显示器适配补丁：MuMu 安卓 15 等镜像的 screencap 与 input
各有一层问题——screencap 输出前带「Multiple displays」告警行、且默认抓第一块屏
（MuMu 主页）；input tap/swipe/keyevent/text 不带屏幕参数时也默认落在第一块屏。

补丁按配置的游戏包从 dumpsys 定位游戏所在逻辑屏并映射成 screencap -d 的物理屏
ID、input 的 -d 逻辑屏 ID；用带前缀/多屏/游戏缺失/纯损坏等桩帧验证各分支。
"""

import re
import unittest

from tests._support import requires_ok

FAKE_WARNING = b'[Warning] Multiple displays were found, but no display id was specified!'
GAME_PACKAGE = 'com.netease.onmyoji'
GAME_LOGICAL_ID = 2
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
GAME_DUMP_RESP = {"dumpsys activity activities": GAME_DISPLAY_DUMP,
                  "dumpsys display": VIEWPORTS_DUMP}


@requires_ok
class AdbMultiDisplayPatchTest(unittest.TestCase):
    """截屏与输入补丁：告警前缀剥离 + 游戏屏定位 + 各降级分支。"""

    def setUp(self):
        # 定位结果按设备序列号全局缓存，测试间互不串扰
        from src import bootstrap
        bootstrap._game_display_cache.clear()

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

    def _patched_do_screencap(self):
        from src.bootstrap import install_adb_screencap_fix
        install_adb_screencap_fix()
        from ok.device.DeviceManager import DeviceManager
        return DeviceManager.do_screencap

    def _interaction(self, responses, packages=None, use_u2=False):
        """装输入补丁并搭一个可记录 shell 命令的桩 ADBInteraction。"""
        from src.bootstrap import install_adb_input_fix
        install_adb_input_fix()
        from ok.device.interaction_methods.adb import ADBInteraction

        manager, device, _ = self._manager(responses, packages=packages)

        class FakeDeviceWithShell(device.__class__):
            def __init__(self, dm):
                self._dm = dm

            def shell(self, cmd, **kwargs):
                self._dm.cmds.append(cmd)
                return None

        dm = manager
        dm.device = FakeDeviceWithShell(dm)
        manager.shell = lambda cmd, **kwargs: manager.shell_device(dm.device, cmd, **kwargs)
        inter = ADBInteraction(dm, capture=None, device_width=0, device_height=0)
        inter.use_u2 = use_u2
        inter.u2_calls = []
        inter.swipe_u2 = lambda *args: inter.u2_calls.append(args)
        return dm, inter

    # ---------- 截屏补丁 ----------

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
            {**GAME_DUMP_RESP, targeted: FAKE_WARNING + b'junk' + b'<<PNG>>'},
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
            {"dumpsys activity activities": dump, "dumpsys display": VIEWPORTS_DUMP},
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

    # ---------- 输入补丁 ----------

    def test_input_routed_to_game_display(self):
        """定位到游戏屏后点击/按键带上 -d 逻辑屏 ID；点击带 60~160ms 按压时长，
        定位只做一次（缓存）。"""
        import re
        dm, inter = self._interaction({**GAME_DUMP_RESP}, packages=[GAME_PACKAGE])
        inter.click(100.6, 200.4)
        self.assertEqual(dm.cmds[:2], ["dumpsys activity activities", "dumpsys display"])
        m = re.fullmatch(rf"input -d {GAME_LOGICAL_ID} swipe 101 200 (-?\d+) (-?\d+) (\d+)",
                         dm.cmds[2])
        self.assertIsNotNone(m, dm.cmds[2])
        self.assertTrue(99 <= int(m.group(1)) <= 103, dm.cmds[2])
        self.assertTrue(198 <= int(m.group(2)) <= 202, dm.cmds[2])
        self.assertTrue(60 <= int(m.group(3)) <= 160, dm.cmds[2])
        inter.send_key('KEYCODE_BACK')
        self.assertEqual(dm.cmds[-1],
                         f"input -d {GAME_LOGICAL_ID} keyevent KEYCODE_BACK")
        inter.click(5, 6)
        # 第二次点击走缓存：没有新增 dumpsys
        self.assertTrue(dm.cmds[-1].startswith(f"input -d {GAME_LOGICAL_ID} swipe 5 6 "),
                        dm.cmds[-1])
        self.assertEqual(len(dm.cmds), 5)

    def test_input_falls_back_without_game_display(self):
        """未配置游戏包（单屏口径）：input 不带 -d，也不做 dumpsys。"""
        dm, inter = self._interaction({}, packages=None)
        inter.click(5, 6)
        self.assertTrue(dm.cmds[0].startswith("input swipe 5 6 "), dm.cmds)
        inter.send_key('KEYCODE_BACK')
        self.assertEqual(dm.cmds[-1], "input keyevent KEYCODE_BACK")

    def test_swipe_bypasses_u2_when_displayed(self):
        """定位到游戏屏时 swipe 改走 shell input（u2 注入无法指定屏幕）。"""
        dm, inter = self._interaction({**GAME_DUMP_RESP}, packages=[GAME_PACKAGE],
                                      use_u2=True)
        inter.swipe(1, 2, 30, 41, 300)  # 框架传毫秒
        m = re.fullmatch(rf"input -d {GAME_LOGICAL_ID} swipe 1 2 30 41 (\d+)", dm.cmds[-1])
        self.assertIsNotNone(m, dm.cmds[-1])
        self.assertTrue(255 <= int(m.group(1)) <= 360, dm.cmds[-1])
        self.assertEqual(inter.u2_calls, [])

    def test_swipe_keeps_u2_when_not_located(self):
        """未定位到游戏屏且装了 uiautomator2：保持框架原 swipe 路径。"""
        dm, inter = self._interaction({}, packages=None, use_u2=True)
        inter.swipe(1, 2, 30, 41, 0.3)
        self.assertEqual(dm.cmds, [])
        self.assertEqual(inter.u2_calls, [(1, 2, 30, 41, 0.3, 0)])

    def test_nemu_swipe_honors_duration(self):
        """nemu 触摸滑动按请求时长（毫秒）分摊触点延迟，慢滑不再快松手。"""
        from unittest.mock import patch

        class FakeNemuImpl:
            def __init__(self):
                self.drops = []
                self.ups = 0

            def down(self, x, y):
                self.drops.append((x, y))

            def up(self):
                self.ups += 1

        dm, inter = self._interaction({}, packages=[GAME_PACKAGE])
        from ok.device.capture_methods.nemu_ipc import NemuIpcCaptureMethod
        capture = NemuIpcCaptureMethod.__new__(NemuIpcCaptureMethod)
        nemu_impl = FakeNemuImpl()
        capture.nemu_impl = nemu_impl
        inter.capture = capture

        sleeps = []
        with patch('time.sleep', side_effect=lambda s: sleeps.append(s)):
            inter.swipe(0, 0, 600, 0, 1000)  # 1000ms 长滑
        self.assertEqual(nemu_impl.ups, 1)
        self.assertGreaterEqual(len(nemu_impl.drops), 20)
        # 每点延迟 = 1000ms/点数（≤30ms 钳位）：总时长接近 1 秒而非固定 10ms/点
        self.assertGreaterEqual(sum(sleeps[:-1]), 0.5)
        self.assertLessEqual(max(sleeps[:-1]), 0.030 * 1.4 + 0.001)
        # 尾部 0.1s 收尾
        self.assertTrue(0.05 <= sleeps[-1] <= 0.18, sleeps[-1])

    def test_screencap_and_input_share_locator_cache(self):
        """截屏先定位过后，输入不再重复 dumpsys（共用同一份定位缓存）。"""
        do_screencap = self._patched_do_screencap()
        targeted = f"screencap -d {GAME_SF_ID} -p"
        manager, device, _ = self._manager(
            {**GAME_DUMP_RESP, targeted: b'<<PNG>>'}, packages=[GAME_PACKAGE])
        self.assertIsNotNone(do_screencap(manager, device))
        dm, inter = self._interaction({}, packages=[GAME_PACKAGE])
        inter.click(7, 8)
        self.assertTrue(dm.cmds[0].startswith(f"input -d {GAME_LOGICAL_ID} swipe 7 8 "),
                        dm.cmds)


if __name__ == '__main__':
    unittest.main()
