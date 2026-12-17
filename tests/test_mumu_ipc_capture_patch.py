"""MuMu Ipc 快速捕获补丁：游戏屏定位（nemu 屏号 = Android 逻辑屏号）、
BGR 帧直传（包装层输出已是 BGR，不做通道转换）、捕获失败重定位、
遗留 capture 配置归一为 Ipc。
"""

import unittest

from tests._support import requires_ok
from tests.test_adb_screencap_patch import GAME_DUMP_RESP, GAME_LOGICAL_ID, GAME_PACKAGE


class FakeImpl:
    def __init__(self, display_id):
        self.display_id = display_id


class FakeWrapper:
    """NemuIpc 桩：按调用参数构造，screenshot 可按 shots 次数返回/报错。

    返回帧模拟包装层的实际输出——BGR 口径（dll RGBA 经 BGRA2RGB 恰好落成 BGR）。
    """

    fail_after = 0

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.nemu_ipc = FakeImpl(kwargs.get('display_id', 0))
        self.shots = 0

    def screenshot(self, timeout=0.5):
        import numpy as np
        self.shots += 1
        if 0 < self.fail_after and self.shots <= self.fail_after:
            raise RuntimeError('capture failed')
        bgr = np.zeros((4, 8, 3), np.uint8)
        bgr[:, :, 0] = 200  # B
        bgr[:, :, 2] = 10   # R
        return bgr


@requires_ok
class MumuIpcCapturePatchTest(unittest.TestCase):
    """Ipc 捕获补丁：display_id 路由 + 颜色转换 + 配置归一。"""

    def setUp(self):
        from src import bootstrap
        bootstrap._game_display_cache.clear()
        self._orig_nemu_cls = None
        self.nemu_calls = []

    def tearDown(self):
        if self._orig_nemu_cls is not None:
            import ok.capture.adb.nemu_ipc as nemu_mod
            nemu_mod.NemuIpc = self._orig_nemu_cls

    def _patch_nemu_factory(self, wrapper_cls):
        """把框架的 NemuIpc 替换成按参数构造桩实例的工厂，记录调用参数。"""
        import ok.capture.adb.nemu_ipc as nemu_mod
        calls = self.nemu_calls

        class FakeFactory:
            def __new__(cls, **kwargs):
                calls.append(kwargs)
                return wrapper_cls(**kwargs)

        if self._orig_nemu_cls is None:
            self._orig_nemu_cls = nemu_mod.NemuIpc
        nemu_mod.NemuIpc = FakeFactory

    def _manager(self, packages):
        class FakeExitEvent:
            def is_set(self):
                return False

        class FakeDevice:
            serial = '127.0.0.1:16384'

        class FakeManager:
            def __init__(self):
                self.exit_event = FakeExitEvent()
                self.device = FakeDevice()
                self.self_packages = packages

            @property
            def packages(self):
                return self.self_packages

            def shell_device(self, device, cmd, encoding=None, timeout=10):
                return GAME_DUMP_RESP.get(cmd, '')

        return FakeManager()

    def _capture(self, dm, wrapper_cls=FakeWrapper, layout='new',
                 keep_alive=False):
        """装补丁并构造绑定桩 device manager 的 NemuIpcCaptureMethod。

        layout：'new' 为 nx_device/<版本> 新架构布局，'old' 为旧 shell/sdk 布局；
        keep_alive=True 时写入 app_keptlive=true 的模拟器配置。
        """
        import tempfile
        from pathlib import Path
        tmp = Path(tempfile.mkdtemp())
        if layout == 'new':
            dll = tmp / 'nx_device' / '15.0' / 'shell' / 'sdk' / 'external_renderer_ipc.dll'
        else:
            dll = tmp / 'shell' / 'sdk' / 'external_renderer_ipc.dll'
        dll.parent.mkdir(parents=True)
        dll.write_bytes(b'')
        if keep_alive:
            config = tmp / 'vms' / 'MuMuPlayer-15.0-0' / 'configs' / 'customer_config.json'
            config.parent.mkdir(parents=True)
            config.write_text('{"customer": {"app_keptlive": "true"}}', encoding='utf-8')
        from src.bootstrap import install_mumu_ipc_capture_fix
        install_mumu_ipc_capture_fix()
        self._patch_nemu_factory(wrapper_cls)
        from ok.device.capture_methods.nemu_ipc import NemuIpcCaptureMethod
        cap = NemuIpcCaptureMethod(dm, dm.exit_event)
        cap.emulator = type('E', (), {
            'player_id': 0, 'name': 'MuMuPlayer-15.0-0',
            'path': str(tmp / 'nx_main' / 'MuMuNxMain.exe')})()
        return cap

    def test_capture_routes_to_game_display_and_bgr(self):
        """定位到游戏屏：初始 display_id=逻辑屏号，BGR 帧原样直传（不做转换），
        缓存后不再 dumpsys。"""
        dm = self._manager(packages=[GAME_PACKAGE])
        cap = self._capture(dm)
        frame = cap.do_get_frame()
        self.assertIsNotNone(frame)
        # display_id = Android 逻辑屏号（游戏屏）
        self.assertEqual(self.nemu_calls[0]['display_id'], GAME_LOGICAL_ID)
        self.assertEqual(cap.nemu_impl.nemu_ipc.display_id, GAME_LOGICAL_ID)
        # 直传不换通道：ch0 仍是 B(200)；若被当成 RGB 再转换会翻成 10
        self.assertEqual(int(frame[0, 0, 0]), 200)
        self.assertEqual(int(frame[0, 0, 2]), 10)
        self.assertEqual(cap.nemu_impl.kwargs.get('instance_id'), 0)
        self.assertEqual(cap.nemu_impl.kwargs.get('runtime_version'), '15.0')
        # 第二帧：定位缓存命中，无额外 dumpsys，display 不变
        cap.do_get_frame()
        self.assertEqual(cap.nemu_impl.shots, 2)
        self.assertEqual(cap.nemu_impl.nemu_ipc.display_id, GAME_LOGICAL_ID)

    def test_capture_falls_back_to_display_zero(self):
        """查不到游戏包（未配置/游戏没启动）：display_id 保持 0 号屏。"""
        dm = self._manager(packages=None)
        cap = self._capture(dm)
        cap.do_get_frame()
        self.assertEqual(self.nemu_calls[0]['display_id'], 0)
        self.assertEqual(cap.nemu_impl.nemu_ipc.display_id, 0)

    def test_capture_switches_display_when_game_appears(self):
        """游戏后启动：先落 0 号屏，定位到游戏后自动切屏。"""
        dm = self._manager(packages=None)
        cap = self._capture(dm)
        cap.do_get_frame()
        self.assertEqual(cap.nemu_impl.nemu_ipc.display_id, 0)
        dm.self_packages = [GAME_PACKAGE]  # 游戏启动，出现在虚拟屏上
        cap.do_get_frame()
        self.assertEqual(cap.nemu_impl.nemu_ipc.display_id, GAME_LOGICAL_ID)

    def test_capture_error_invalidates_locator(self):
        """捕获异常：返回 None 并丢弃定位缓存，游戏消失后回落 0 号屏。"""
        class FailWrapper(FakeWrapper):
            fail_after = 1

        dm = self._manager(packages=[GAME_PACKAGE])
        cap = self._capture(dm, FailWrapper)
        self.assertIsNone(cap.do_get_frame())
        self.assertEqual(cap.nemu_impl.nemu_ipc.display_id, GAME_LOGICAL_ID)
        dm.self_packages = []  # 游戏关闭：重新定位不到
        cap.do_get_frame()
        self.assertEqual(cap.nemu_impl.nemu_ipc.display_id, 0)

    def test_old_layout_keepalive_still_blocked(self):
        """旧 12.0 布局：后台保活开启仍按框架口径拒绝 Ipc 捕获。"""
        dm = self._manager(packages=[GAME_PACKAGE])
        cap = self._capture(dm, layout='old', keep_alive=True)
        try:
            cap.do_get_frame()
            self.fail('旧布局开启保活时应被拦截')
        except Exception as e:  # 框架抛的是裸 Exception
            self.assertIn('keep alive', str(e))

    def test_new_layout_keepalive_allowed(self):
        """新渲染架构：后台保活开启不再拦截（15.0 下保活后台仍持续渲染）。"""
        dm = self._manager(packages=[GAME_PACKAGE])
        cap = self._capture(dm, layout='new', keep_alive=True)
        self.assertIsNotNone(cap.do_get_frame())
        self.assertEqual(cap.nemu_impl.nemu_ipc.display_id, GAME_LOGICAL_ID)

    # ---------- 遗留 capture 配置归一 ----------

    def _norm_dm(self, capture, device='adb', with_dll=True):
        import tempfile
        from pathlib import Path
        tmp = Path(tempfile.mkdtemp())
        if with_dll:
            dll = tmp / 'nx_device' / '15.0' / 'shell' / 'sdk' / 'external_renderer_ipc.dll'
            dll.parent.mkdir(parents=True)
            dll.write_bytes(b'')

        from ok.alas.emulator_windows import Emulator

        dm = type('DM', (), {})()
        dm.config = dict(capture=capture)
        dm.get_preferred_device = lambda: {
            'device': device,
            'emulator': type('E', (), {
                'type': Emulator.MuMuPlayer12,
                'name': 'MuMuPlayer-15.0-0',
                'path': str(tmp / 'nx_main' / 'MuMuNxMain.exe'),
                'player_id': 0})() if device == 'adb' else None,
        }
        return dm

    def test_normalization_maps_stale_capture_to_ipc(self):
        from src.bootstrap import _normalize_mumu_ipc_capture
        dm = self._norm_dm('BitBlt_RenderFull')
        _normalize_mumu_ipc_capture(dm)
        self.assertEqual(dm.config['capture'], 'ipc')

    def test_normalization_keeps_valid_values(self):
        from src.bootstrap import _normalize_mumu_ipc_capture
        for value in ('adb', 'windows', 'ipc'):
            dm = self._norm_dm(value)
            _normalize_mumu_ipc_capture(dm)
            self.assertEqual(dm.config['capture'], value, value)

    def test_normalization_skips_windows_device_and_missing_dll(self):
        from src.bootstrap import _normalize_mumu_ipc_capture
        dm = self._norm_dm('BitBlt_RenderFull', device='windows')
        _normalize_mumu_ipc_capture(dm)
        self.assertEqual(dm.config['capture'], 'BitBlt_RenderFull')
        dm = self._norm_dm('BitBlt_RenderFull', with_dll=False)
        _normalize_mumu_ipc_capture(dm)
        self.assertEqual(dm.config['capture'], 'BitBlt_RenderFull')


if __name__ == '__main__':
    unittest.main()
