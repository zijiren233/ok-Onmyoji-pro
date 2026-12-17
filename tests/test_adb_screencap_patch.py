"""adb 截屏告警前缀适配补丁：多显示器镜像（MuMu 安卓 15 等）的 screencap 输出
在 PNG 数据前带「Multiple displays」告警行，框架按 PNG 整段解码必然失败。

补丁把解码前的字节裁到 PNG 魔数处；用带前缀/不带前缀/纯损坏三种桩帧验证。
"""

import unittest

from tests._support import requires_ok

FAKE_WARNING = b'[Warning] Multiple displays were found, but no display id was specified!'


@requires_ok
class AdbScreencapPatchTest(unittest.TestCase):
    """do_screencap 补丁：PNG 魔数前的告警前缀被丢弃，干净帧与损坏帧行为不变。"""

    def _patched_do_screencap(self):
        from src.bootstrap import install_adb_screencap_fix
        install_adb_screencap_fix()
        from ok.device.DeviceManager import DeviceManager
        return DeviceManager.do_screencap

    def _device(self, prefix=b''):
        import cv2
        import numpy as np

        _, ok_png = cv2.imencode('.png', np.full((16, 32, 3), 128, np.uint8))

        class FakeDevice:
            serial = '127.0.0.1:16384'

        class FakeManager:
            def shell_device(self, device, cmd, encoding=None, timeout=10):
                self.cmd = cmd
                return prefix + ok_png.tobytes()

        manager = FakeManager()
        return manager, FakeDevice()

    def test_warning_prefix_stripped_before_decode(self):
        do_screencap = self._patched_do_screencap()
        manager, device = self._device(prefix=FAKE_WARNING)
        frame = do_screencap(manager, device)
        self.assertIsNotNone(frame)
        self.assertEqual(frame.shape, (16, 32, 3))
        self.assertEqual(manager.cmd, "screencap -p")

    def test_clean_png_untouched(self):
        do_screencap = self._patched_do_screencap()
        manager, device = self._device()
        self.assertIsNotNone(do_screencap(manager, device))

    def test_corrupt_bytes_still_none(self):

        do_screencap = self._patched_do_screencap()

        class FakeDevice:
            serial = 'x'

        class FakeManager:
            def shell_device(self, device, cmd, encoding=None, timeout=10):
                return b'not a png at all'

        self.assertIsNone(do_screencap(FakeManager(), FakeDevice()))

    def test_none_device_is_none(self):
        do_screencap = self._patched_do_screencap()
        self.assertIsNone(do_screencap(object(), None))


if __name__ == '__main__':
    unittest.main()
