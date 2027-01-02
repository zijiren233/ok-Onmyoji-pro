"""多开实例（src/instances.py）、单实例守卫与「多开助手」页。

数据层：名字存取与校验、列表、新建/改名/删除、配置目录口径。运行锁走真实命名互斥量
（同一进程内「已存在」的语义与跨进程一致，不必真的起第二个进程），「等上一进程放锁」
由线程代放来验证。拉起进程、切窗口、进回收站这三件有外部副作用的操作换成桩。
界面：离屏实例化页面，配置目录指向临时目录；起名对话框看标题与行内校验。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import offscreen_app as _qapp, requires_ok as _requires_ok

LOCK_ID = 7001        # 锁用例的编号：远离真实实例（1 起的小整数）


def _fake_win32(windows):
    """win32gui / win32process 桩：windows = {hwnd: (进程号, 所有者, (l, t, r, b), 是否最小化
    [, 是否可见])}。可见性缺省视为可见。返回 (win32gui 桩, win32process 桩)；动作记在
    win32gui 桩的 calls 里。"""
    calls = []
    gui = types.SimpleNamespace(calls=calls)
    proc = types.SimpleNamespace()
    proc.GetWindowThreadProcessId = lambda hwnd: (0, windows[hwnd][0])

    def visible(hwnd):
        spec = windows[hwnd]
        return spec[4] if len(spec) > 4 else True

    gui.EnumWindows = lambda fn, _arg: [fn(hwnd, None) for hwnd in list(windows)]
    gui.GetWindow = lambda hwnd, _flag: windows[hwnd][1]
    gui.GetWindowRect = lambda hwnd: windows[hwnd][2]
    gui.IsWindowVisible = visible
    gui.IsIconic = lambda hwnd: windows[hwnd][3]
    gui.ShowWindow = lambda hwnd, cmd: calls.append(('show', hwnd, cmd))

    def set_foreground(hwnd):
        if set_foreground.fail:
            raise OSError('前台锁')
        calls.append(('foreground', hwnd))

    set_foreground.fail = False
    gui.SetForegroundWindow = set_foreground
    return gui, proc


def _fake_psutil(procs, cwd):
    """psutil.process_iter 桩：procs = [(进程号, 命令行)]；cwd 给相对路径的入口用（可为抛错的函数）。"""
    return types.SimpleNamespace(process_iter=lambda _attrs: [
        types.SimpleNamespace(info={'pid': pid, 'cmdline': cmd}, cwd=lambda: cwd()) for pid, cmd in procs])


class _Proc:
    """Popen 桩：poll() 依次返回 codes，最后一个值一直保持（None = 进程还在跑）。"""

    def __init__(self, *codes):
        self.codes = list(codes) or [None]

    def poll(self):
        return self.codes.pop(0) if len(self.codes) > 1 else self.codes[0]


class _LockCase(unittest.TestCase):
    """用例前后清掉模块里的锁句柄：一个用例占着的锁不能漏给下一个。"""

    def setUp(self):
        self._release_all()

    def tearDown(self):
        self._release_all()

    @staticmethod
    def _release_all():
        from src import instances
        for instance_id in list(instances._starting_locks):
            instances.end_starting(instance_id)
        if instances._instance_lock is not None:
            instances._kernel32.CloseHandle(instances._instance_lock)
            instances._instance_lock = None
        instances._own_lock_id = None

    def _other_process(self, suffix=''):
        """假装的「另一个进程」：直接占住 LOCK_ID 的锁（或启动位）。返回放锁函数，用例结束
        （含断言失败）时自动调用，重复调用无妨——漏关的句柄会污染同进程里之后的用例。"""
        from src import instances
        state = [instances._mutex(instances.lock_name(LOCK_ID, suffix))]

        def release():
            if state[0] is not None:
                instances._kernel32.CloseHandle(state[0])
                state[0] = None

        self.addCleanup(release)
        return release


@_requires_ok
class _TempConfigs(unittest.TestCase):
    """把 configs 根目录指到临时目录的用例基类：目录里预置 1 号（缺省名）、2 号「大号」、
    3 号（没起过名的旧实例）。"""

    def setUp(self):
        from src import instances
        self.instances = instances
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        self._real_root = instances.instances_root
        instances.instances_root = lambda configs_dir=None: self._real_root(configs_dir or self.root)
        self._mkdir('instance_2')
        instances.rename_instance(2, '大号')
        self._mkdir(os.path.join('instance_3', 'task_profiles'))
        # 改名按锁拒会探真机互斥量：真机上同号实例可能正被用户跑着——测试声明
        # 「本进程就是 1 号窗口」（生产语义：持自己锁的窗口改自己名不受限）
        self._saved_own_lock = instances._own_lock_id
        instances._own_lock_id = 1
        self.addCleanup(setattr, instances, '_own_lock_id', self._saved_own_lock)

    def tearDown(self):
        self.instances.instances_root = self._real_root
        self._tmp.cleanup()

    def _mkdir(self, rel):
        path = os.path.join(self.root, rel)
        os.makedirs(path, exist_ok=True)
        return path

    def _write(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)


@_requires_ok
class InstanceNamingTest(_TempConfigs):
    """名字存取、缺省名、起名校验、配置目录口径。"""

    def test_default_and_stored_names(self):
        inst = self.instances.list_instances()
        self.assertEqual([(i.id, i.name) for i in inst], [(1, '默认'), (2, '大号'), (3, '3')])
        self.assertEqual(inst[0].path, os.path.normpath(self.root))
        self.assertEqual(inst[2].path, os.path.join(self.root, 'instance_3'))
        with open(os.path.join(self.root, 'instance_2', 'instance.json'), encoding='utf-8') as f:
            self.assertEqual(json.load(f), {'name': '大号'})

    def test_unusable_name_file_falls_back_to_default(self):
        # 缺失、损坏、类型不对、空白、手改坏（过长 / 控制字符 / 字符集外）都按没起名处理：
        # 读侧白名单拦住双向控制符、纯零宽字符这类「标题栏危险 / 看不见名字」的显示层字符
        bad = ('{bad', '[]', '{"name": "   "}', '{"name": 5}',
               json.dumps({'name': '一' * 17}, ensure_ascii=False),
               json.dumps({'name': '大\n号'}, ensure_ascii=False),
               json.dumps({'name': '大\u202e号'}, ensure_ascii=False),
               json.dumps({'name': '\u200b\u200b'}, ensure_ascii=False),
               json.dumps({'name': '大😀号'}, ensure_ascii=False))
        for text in bad:
            with self.subTest(text=text):
                self._write('instance.json', text)
                self.assertEqual(self.instances.load_instance_name(1), '默认')
        self._write('instance.json', '{"name": " 主号 "}')
        self.assertEqual(self.instances.load_instance_name(1), '主号')       # 首尾空白去掉
        self.assertIsNone(self.instances.name_error('CON'))
        self._write('instance.json', '{"name": "CON"}')
        self.assertEqual(self.instances.load_instance_name(1), 'CON')
        self._write('instance.json', json.dumps({'name': '一' * 16}, ensure_ascii=False))
        self.assertEqual(self.instances.load_instance_name(1), '一' * 16)    # 上限长度本身是合法的
        self._write(os.path.join('instance_3', 'instance.json'), '{"name": "小号 2"}')
        self.assertEqual(self.instances.load_instance_name(3), '小号 2')
        self.assertEqual(self.instances.list_instances()[2].name, '小号 2')

    def test_config_folder_and_window_title(self):
        i = self.instances
        self.assertEqual((i.config_folder(1), i.instance_dir(1, self.root)),
                         ('configs', os.path.normpath(self.root)))
        self.assertEqual((i.config_folder(9), i.instance_dir(9, self.root)),
                         ('configs/instance_9', os.path.join(self.root, 'instance_9')))
        self.assertEqual(i.window_title('大号'), '工具箱 · 大号')

    def test_list_ignores_look_alike_entries(self):
        self._mkdir('instance_x')
        self._mkdir('instance_1')
        self._mkdir('instance_07')
        self._mkdir('task_profiles')
        self._write('instance_8', '')                       # 同名的是文件不是目录
        self.assertEqual([i.id for i in self.instances.list_instances()], [1, 2, 3])

    def test_only_main_window_when_nothing_else(self):
        shutil.rmtree(self.root)
        os.makedirs(self.root)
        self.assertEqual([(i.id, i.name) for i in self.instances.list_instances()], [(1, '默认')])

    def test_name_error_rules(self):
        name_error = self.instances.name_error
        charset = '名字只能用中文、字母、数字、空格和 _ - ( )'
        bad = {
            '': '名字不能为空',
            '   ': '名字不能为空',
            None: '名字不能为空',
            '一' * 17: '名字最多 16 个字',
            'a/b': charset,
            '..': charset,
            '大\n号': charset,
            '大号。': charset,
            '123': '名字不能是纯数字，免得和编号混淆',
            '１２': '名字不能是纯数字，免得和编号混淆',
            '默认': '「默认」是主窗口专用的名字',
            '大号': '已经有叫「大号」的窗口了',
            '大号 ': '已经有叫「大号」的窗口了',
            'ABC': '已经有叫「ABC」的窗口了',
        }
        for name, reason in bad.items():
            with self.subTest(name=name):
                self.assertEqual(name_error(name, ['大号', 'abc'], instance_id=5), reason)
        for name in ('大号', 'abc', '小号 2', 'A_b-c(1)', '一' * 16, '零', '3区', 'v1'):
            with self.subTest(name=name):
                self.assertIsNone(name_error(name, ['别的'], instance_id=5))
        self.assertIsNone(name_error('默认', instance_id=1))                # 1 号自己就叫「默认」
        self.assertIsNone(name_error('  默认  ', instance_id=1))


@_requires_ok
class InstanceMutationTest(_TempConfigs):
    """新建（占编号）、改名（不动数据）、删除（仅未运行的非主窗口）。"""

    def test_create_takes_smallest_free_id(self):
        first = self.instances.create_instance('  二号  ')
        self.assertEqual((first.id, first.name), (4, '二号'))              # 2、3 已占
        self._mkdir('instance_7')                                          # 别的窗口刚占走 7 号
        self.assertEqual(self.instances.create_instance('八号').id, 5)
        self.assertEqual(self.instances.create_instance('九号').id, 6)      # 7 被占：跳过它
        self.assertEqual(self.instances.create_instance('十号').id, 8)
        self.assertEqual([(i.id, i.name) for i in self.instances.list_instances()],
                         [(1, '默认'), (2, '大号'), (3, '3'), (4, '二号'), (5, '八号'),
                          (6, '九号'), (7, '7'), (8, '十号')])

    def test_create_claim_skips_existing_dir_and_look_alike_ids(self):
        self._mkdir('instance_07')
        self.assertEqual(self.instances.create_instance('四号').id, 4)      # 07 不算编号，占不到它

    def test_create_rejects_name_without_leaving_a_shell(self):
        for name in ('', '大号', '3', '默认', 'a/b', '一' * 17):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.instances.create_instance(name)
            self.assertEqual([i.id for i in self.instances.list_instances()], [1, 2, 3])
            self.assertEqual(sorted(os.listdir(self.root)), ['instance_2', 'instance_3'])
        self.assertEqual(self.instances.create_instance('3区').id, 4)

    def test_create_rolls_back_claimed_dir_when_name_cannot_be_written(self):
        with mock.patch.object(self.instances, 'write_json_atomic', side_effect=OSError('盘满')):
            with self.assertRaises(OSError):
                self.instances.create_instance('二号')
        self.assertEqual(sorted(os.listdir(self.root)), ['instance_2', 'instance_3'])

    def test_rename_keeps_dir_and_data(self):
        self.instances.create_instance('小号')
        keep = os.path.join(self.root, 'instance_3', 'task_profiles', '日常-签到.json')
        self._write(os.path.join('instance_3', 'task_profiles', '日常-签到.json'), '{"a": 1}')
        renamed = self.instances.rename_instance(3, ' 寮小号 ')
        self.assertEqual((renamed.id, renamed.name, renamed.path),
                         (3, '寮小号', os.path.join(self.root, 'instance_3')))
        self.assertTrue(os.path.isfile(keep))                              # 改名不动数据
        self.assertEqual(self.instances.load_instance_name(3), '寮小号')
        self.assertEqual(self.instances.rename_instance(2, '大号').name, '大号')   # 改成原名：无事发生
        for name in ('小号', '', '123', '默认'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.instances.rename_instance(2, name)
        self.assertEqual(self.instances.load_instance_name(2), '大号')     # 被拒的改名不落盘

    def test_main_window_can_be_renamed_and_default_stays_reserved(self):
        main = self.instances.rename_instance(1, '主号')
        self.assertEqual((main.id, main.path), (1, os.path.normpath(self.root)))
        self.assertEqual(self.instances.load_instance_name(1), '主号')
        with self.assertRaises(ValueError):
            self.instances.create_instance('主号')
        with self.assertRaises(ValueError):
            self.instances.rename_instance(2, '默认')

    def test_remove_rules(self):
        path = os.path.join(self.root, 'instance_3')
        with mock.patch.object(self.instances, 'is_instance_running', return_value=False), \
                mock.patch.object(self.instances, '_to_recycle_bin',
                                  side_effect=lambda p: shutil.rmtree(p)) as recycle:
            for protected in (1, 0, -1):
                with self.subTest(instance_id=protected), self.assertRaises(ValueError):
                    self.instances.remove_instance(protected)
            recycle.assert_not_called()
            self.assertTrue(self.instances.remove_instance(3))
            recycle.assert_called_once_with(path)
            self.assertFalse(os.path.exists(path))
            self.assertTrue(self.instances.remove_instance(3))              # 已经不在：视同删掉
            self.assertEqual(recycle.call_count, 1)
        self.assertEqual([i.id for i in self.instances.list_instances()], [1, 2])

    def test_remove_refuses_while_running_and_recycle_failure_keeps_dir(self):
        path = os.path.join(self.root, 'instance_3')
        with mock.patch.object(self.instances, 'is_instance_running', return_value=True):
            with self.assertRaisesRegex(ValueError, '正在运行'):
                self.instances.remove_instance(3)
        with mock.patch.object(self.instances, 'is_instance_running', return_value=False), \
                mock.patch.object(self.instances, '_to_recycle_bin',
                                  side_effect=OSError('回收站不可用')):
            with self.assertRaises(OSError):
                self.instances.remove_instance(3)
        self.assertTrue(os.path.isdir(path))                                # 失败不退化成永久删除

    def test_rename_refuses_while_running_or_starting(self):
        """运行中/启动中的实例不许改名（确认框开着的时候它刚被启动也一样）：数据层按锁拒绝。"""
        hold = self.instances._mutex(self.instances.lock_name(3))
        try:
            with self.assertRaisesRegex(ValueError, '正在运行'):
                self.instances.rename_instance(3, '改名')
        finally:
            self.instances._kernel32.CloseHandle(hold)
        slot = self.instances._mutex(self.instances.lock_name(3, self.instances.STARTING_SUFFIX))
        try:
            with self.assertRaisesRegex(ValueError, '正在启动'):
                self.instances.rename_instance(3, '改名')
        finally:
            self.instances._kernel32.CloseHandle(slot)
        self.assertEqual(self.instances.load_instance_name(3), '3')         # 被拒的改名不落盘

    def test_own_running_window_can_still_rename_itself(self):
        """本窗口自己（持着自己的运行锁）改名不受限——改名即时生效那条路；
        持锁身份只放行自己的编号，别的实例照旧被拦。"""
        self.assertTrue(self.instances.hold_instance_lock(3))
        self.addCleanup(self._release_own_lock)
        self.assertEqual(self.instances.rename_instance(3, '自己').name, '自己')
        other = self.instances._mutex(self.instances.lock_name(2))
        try:
            with self.assertRaisesRegex(ValueError, '正在运行'):
                self.instances.rename_instance(2, '改名')
        finally:
            self.instances._kernel32.CloseHandle(other)

    def _release_own_lock(self):
        if self.instances._instance_lock is not None:
            self.instances._kernel32.CloseHandle(self.instances._instance_lock)
            self.instances._instance_lock = None
        self.instances._own_lock_id = None

    def test_rename_rejects_a_name_claimed_after_the_snapshot(self):
        """调用方拿到的实例快照已过期（别的窗口刚写进同名）：落盘前按最新列表拦下。"""
        self.instances.create_instance('小号')                               # 快照里还没有它
        stale = self.instances.list_instances()
        self.instances.create_instance('撞名')                               # 快照之后冒出的同名窗口
        target = next(i for i in stale if i.id == 3)
        self.assertEqual(target.name, '3')                                   # 快照确实不含新窗口
        with self.assertRaisesRegex(ValueError, '已经有叫「撞名」的窗口了'):
            self.instances._set_name(target.id, '撞名', self.root, stale)
        self.assertEqual(self.instances.load_instance_name(3), '3')

    def test_remove_blocked_when_launch_starts_midway(self):
        """删除的检查与动手之间它刚被别的窗口占了启动位：占位失败拦下，目录原样。"""
        path = os.path.join(self.root, 'instance_3')
        with mock.patch.object(self.instances, 'is_instance_running', return_value=False), \
                mock.patch.object(self.instances, '_to_recycle_bin') as recycle:
            slot = self.instances._mutex(                    # 首查之后，别的窗口占了启动位
                self.instances.lock_name(3, self.instances.STARTING_SUFFIX))
            try:
                with self.assertRaisesRegex(ValueError, '正在启动'):
                    self.instances.remove_instance(3)
                self.assertTrue(os.path.isdir(path))
                recycle.assert_not_called()
            finally:
                self.instances._kernel32.CloseHandle(slot)

    def test_remove_rechecks_live_lock_after_taking_the_slot(self):
        """首查之后、占位之前刚抢到运行锁的进程：占位后的复核拦下，不送目录进回收站。"""
        path = os.path.join(self.root, 'instance_3')
        with mock.patch.object(self.instances, 'is_instance_running', return_value=False), \
                mock.patch.object(self.instances, 'is_instance_live', return_value=True), \
                mock.patch.object(self.instances, '_to_recycle_bin') as recycle:
            with self.assertRaisesRegex(ValueError, '正在运行'):
                self.instances.remove_instance(3)
            self.assertTrue(os.path.isdir(path))
            recycle.assert_not_called()
        self.assertFalse(self.instances.is_instance_running(3))             # 启动位用完即放

    def test_remove_releases_the_slot_when_done(self):
        with mock.patch.object(self.instances, 'is_instance_running', return_value=False), \
                mock.patch.object(self.instances, '_to_recycle_bin',
                                  side_effect=lambda p: shutil.rmtree(p)):
            self.assertTrue(self.instances.remove_instance(3))
        self.assertFalse(self.instances.is_instance_running(3))             # 括号收口：启动位还了

    def test_recycle_bin_operation_translates_failures(self):
        """SHFileOperation 失败/被取消都如实抛错——绝不静默退化成永久删除；标志位带全。"""
        fake_shellcon = types.SimpleNamespace(
            FO_DELETE=3, FOF_ALLOWUNDO=0x40, FOF_NOCONFIRMATION=0x10,
            FOF_SILENT=0x4, FOF_WANTNUKEWARNING=0x400)
        calls = []
        shell = types.SimpleNamespace()

        def operation(struct):
            calls.append(struct)
            return result[0]

        shell.SHFileOperation = operation
        modules = {'win32com': types.SimpleNamespace(shell=None),
                   'win32com.shell': types.SimpleNamespace(shell=shell, shellcon=fake_shellcon)}
        path = os.path.join(self.root, 'instance_3')
        result = [(0, False)]
        with mock.patch.dict(sys.modules, modules):
            self.instances._to_recycle_bin(path)
        self.assertEqual(calls[-1][1], 3)                                   # FO_DELETE
        self.assertEqual(calls[-1][2], path)
        self.assertEqual(calls[-1][4], 0x40 | 0x10 | 0x4 | 0x400)   # 可找回+免确认+静默+永久删征询
        result[0] = (5, False)
        with mock.patch.dict(sys.modules, modules):
            with self.assertRaisesRegex(OSError, '错误码 5'):
                self.instances._to_recycle_bin(path)
        result[0] = (0, True)
        with mock.patch.dict(sys.modules, modules):
            with self.assertRaisesRegex(OSError, '已取消'):
                self.instances._to_recycle_bin(path)
        self.assertTrue(os.path.isdir(path))                                # 全程没真删


@_requires_ok
class RetiredGlobalConfigTest(unittest.TestCase):
    """已下线的全局「角色信息」配置文件：只清从未填过的那一份。"""

    def test_remove_only_untouched_defaults(self):
        from src.globals import remove_retired_global_configs
        with tempfile.TemporaryDirectory() as d:
            self._write(os.path.join(d, '角色信息.json'), '{"角色": ""}')
            self._write(os.path.join(d, 'instance_9', '角色信息.json'), '{\n    "角色": ""\n}')
            self._write(os.path.join(d, 'instance_9', 'task_profiles', '角色信息.json'), '{"角色": ""}')
            self._write(os.path.join(d, 'instance_8', '角色信息.json'), '{"角色": "我的号"}')
            self._write(os.path.join(d, 'instance_7', '角色信息.json'), 'not json')
            self.assertEqual(remove_retired_global_configs(d), 2)          # 只清两层根上的
            left = sorted(os.path.relpath(os.path.join(r, f), d)
                          for r, _dirs, files in os.walk(d) for f in files)
            self.assertEqual(left, [os.path.join('instance_7', '角色信息.json'),
                                    os.path.join('instance_8', '角色信息.json'),
                                    os.path.join('instance_9', 'task_profiles', '角色信息.json')])
            self.assertEqual(remove_retired_global_configs(d), 0)          # 幂等
            self.assertEqual(remove_retired_global_configs(os.path.join(d, 'nope')), 0)

    @staticmethod
    def _write(path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)

    def test_day_state_file_with_the_old_account_stamp_still_loads(self):
        """填过角色名的窗口，账本文件上盖着 account 戳：下线后不再比对它，当天的存档照常续用。"""
        from src.tasks.mixins.daily_state import DailyStateMixin
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'abyss_ledger.json')
            day = '2030-01-05'
            DailyStateMixin.save_day_state(path, {'monsters': {'k': 1}}, day, version=1, account='zijiren')
            loaded = DailyStateMixin.load_day_state(path, day, version=1)
            self.assertEqual(loaded['monsters'], {'k': 1})
            self.assertEqual(loaded['account'], 'zijiren')        # 文件原样，键还在，只是不再参与比对
            self.assertIsNone(DailyStateMixin.load_day_state(path, '2030-01-06', version=1))   # 隔日照旧失效

    def test_filled_file_is_never_touched_by_the_cleanup(self):
        from src.globals import remove_retired_global_configs
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, '角色信息.json')
            self._write(path, '{\n    "角色": "zijiren"\n}')
            self.assertEqual(remove_retired_global_configs(d), 0)
            with open(path, encoding='utf-8') as f:
                self.assertEqual(json.load(f), {'角色': 'zijiren'})


    def test_linked_instance_dir_is_skipped(self):
        """实例目录是 junction/符号链接：整目录跳过——清理绝不该写穿到配置树外面去。"""
        import src.globals as globals_mod
        from src.globals import remove_retired_global_configs
        with tempfile.TemporaryDirectory() as d:
            self._write(os.path.join(d, 'instance_9', '角色信息.json'), '{"角色": ""}')
            with mock.patch.object(globals_mod, '_is_reparse_point',
                                   side_effect=lambda p: p.endswith('instance_9')):
                self.assertEqual(remove_retired_global_configs(d), 0)
            self.assertTrue(os.path.isfile(os.path.join(d, 'instance_9', '角色信息.json')))
            self.assertEqual(remove_retired_global_configs(d), 1)           # 恢复正常目录：照常清理

    def test_reparse_point_detector(self):
        import src.globals as globals_mod
        with mock.patch.object(globals_mod.os, 'stat', side_effect=OSError('读不动')):
            self.assertTrue(globals_mod._is_reparse_point('whatever'))      # 读不动按不可碰处理
        with mock.patch.object(globals_mod.os, 'stat',
                               return_value=types.SimpleNamespace(st_file_attributes=0x400)):
            self.assertTrue(globals_mod._is_reparse_point('whatever'))      # REPARSE 位
        with mock.patch.object(globals_mod.os, 'stat',
                               return_value=types.SimpleNamespace(st_file_attributes=0x20)):
            self.assertFalse(globals_mod._is_reparse_point('whatever'))


@_requires_ok
class InstanceLockTest(_LockCase):
    """运行锁（真实命名互斥量）与启动位。"""

    def test_hold_then_others_see_it_live(self):
        from src import instances
        self.assertFalse(instances.is_instance_live(LOCK_ID))
        self.assertTrue(instances.hold_instance_lock(LOCK_ID))
        self.assertTrue(instances.is_instance_live(LOCK_ID))
        self.assertTrue(instances.is_instance_running(LOCK_ID))
        self.assertTrue(instances.hold_instance_lock(LOCK_ID))            # 重复调用不报错、不换锁
        self.assertTrue(instances.is_instance_live(LOCK_ID))
        self.assertFalse(instances.is_instance_live(LOCK_ID + 1))

    def test_blocked_hold_gives_up_after_wait(self):
        from src import instances
        release = self._other_process()
        t0 = time.monotonic()
        self.assertFalse(instances.hold_instance_lock(LOCK_ID, wait=0.3))
        spent = time.monotonic() - t0
        self.assertGreaterEqual(spent, 0.3)
        self.assertLess(spent, 3)
        release()                                                         # 对方放锁
        self.assertTrue(instances.hold_instance_lock(LOCK_ID))            # ……之后就能拿到

    def test_hold_waits_for_previous_process_to_exit(self):
        from src import instances
        threading.Timer(0.3, self._other_process()).start()
        t0 = time.monotonic()
        self.assertTrue(instances.hold_instance_lock(LOCK_ID, wait=10))
        self.assertGreaterEqual(time.monotonic() - t0, 0.3)

    def test_starting_slot(self):
        from src import instances
        release = self._other_process(instances.STARTING_SUFFIX)
        self.assertTrue(instances.is_instance_running(LOCK_ID))            # 别的窗口占的启动位照样认
        self.assertFalse(instances.is_instance_live(LOCK_ID))
        release()
        self.assertFalse(instances.is_instance_running(LOCK_ID))
        self.assertTrue(instances.begin_starting(LOCK_ID))
        self.assertTrue(instances.is_instance_running(LOCK_ID))
        self.assertFalse(instances.begin_starting(LOCK_ID))                # 已被占：不能重复启动
        instances.end_starting(LOCK_ID)
        instances.end_starting(LOCK_ID)                                    # 没占过也不报错
        self.assertFalse(instances.is_instance_running(LOCK_ID))

    def test_lock_names(self):
        from src import instances
        self.assertNotEqual(instances.lock_name(1), instances.lock_name(2))
        self.assertNotEqual(instances.lock_name(3), instances.lock_name(3, instances.STARTING_SUFFIX))
        self.assertRegex(instances.lock_name(3), r'^Local\\工具箱-instance-[0-9a-f]{16}-3$')


@_requires_ok
class InstanceProcessTest(_LockCase):
    """拉起进程与切窗口：外部副作用换成桩，只看参数与选择。"""

    def test_launch_command(self):
        from src import instances
        entry = instances._entry_script()
        self.assertTrue(os.path.isfile(entry), entry)                      # 入口必须真是仓库根下的 main.py
        self.assertEqual(entry, os.path.join(REPO_ROOT, 'main.py'))
        with tempfile.TemporaryDirectory() as root, \
                mock.patch.object(instances, 'instances_root', lambda configs_dir=None: root), \
                mock.patch.object(instances.subprocess, 'Popen') as popen:
            os.makedirs(os.path.join(root, 'instance_9'))
            instances.launch_instance(9)
        args, kwargs = popen.call_args
        self.assertEqual(args[0], [sys.executable, entry, '--instance', '9'])
        self.assertEqual(kwargs['cwd'], REPO_ROOT)
        self.assertEqual(kwargs['creationflags'], getattr(subprocess, 'CREATE_NO_WINDOW', 0))

    def test_launch_without_config_dir_reports_it(self):
        """列表是一秒前的旧账、目录刚被删：不硬拉（硬拉会让进程把目录当缺省重建）。"""
        from src import instances
        with tempfile.TemporaryDirectory() as root, \
                mock.patch.object(instances, 'instances_root', lambda configs_dir=None: root), \
                mock.patch.object(instances.subprocess, 'Popen') as popen:
            with self.assertRaisesRegex(OSError, '配置目录'):
                instances.launch_instance(9)
        popen.assert_not_called()

    def test_launch_without_entry_reports_path(self):
        from src import instances
        with mock.patch.object(instances.os.path, 'isfile', return_value=False):
            with self.assertRaisesRegex(OSError, 'main.py'):
                instances.launch_instance(9)

    def test_instance_pids_match_only_this_copy_and_number(self):
        from src import instances
        entry = instances._entry_script()
        py = sys.executable

        def pids(procs, iid=2, cwd=lambda: os.path.dirname(entry)):
            with mock.patch.dict(sys.modules, {'psutil': _fake_psutil(procs, cwd)}):
                return instances._instance_pids(iid)

        self.assertEqual(pids([(1, [py, entry, '--instance', '2'])]), {1})
        self.assertEqual(pids([(1, [py, entry, '--instance', '22'])]), set())       # 编号只差一位：不是它
        self.assertEqual(pids([(1, [py, r'C:\别处\main.py', '--instance', '2'])]), set())   # 别的目录里的一份程序
        self.assertEqual(pids([(1, ['pythonw.exe', r'C:\x\.pyappify-shortcut.py'])]), set())
        self.assertEqual(pids([(1, [py, entry, '--instance', '2']), (2, [py, 'main.py', '--instance', '2'])]),
                         {1, 2})                                    # 相对路径的入口按进程工作目录解析
        # 不带 --instance 的启动（桌面快捷方式 / 「重启生效」原样传参）：只属于主窗口
        self.assertEqual(pids([(1, [py, entry])], iid=1), {1})
        self.assertEqual(pids([(1, [py, entry, '-t', '3', '-e'])], iid=1), {1})     # headless 计划执行也是 1 号
        self.assertEqual(pids([(1, [py, entry])], iid=2), set())
        self.assertEqual(pids([(1, [py, entry, '--instance', '2'])], iid=1), set())  # 显式编号不冒充主窗口
        self.assertEqual(pids([(1, ['pythonw.exe', entry])], iid=1), {1})            # 快捷方式用 pythonw
        self.assertEqual(pids([(1, [py, os.path.join(REPO_ROOT, 'main_debug.py')])], iid=1), {1})   # 调试入口也是主窗口
        self.assertEqual(pids([(1, [py, os.path.join(REPO_ROOT, 'main_debug.py'), '--instance', '2'])]), {1})

        def denied():
            raise PermissionError('无权读取')

        self.assertEqual(pids([(2, [py, 'main.py', '--instance', '2'])], cwd=denied), set())

    def test_activate_picks_largest_unowned_window_of_that_process(self):
        from src import instances
        entry = instances._entry_script()
        psutil = _fake_psutil([
            (11, [sys.executable, entry, '--instance', '2']),
            (33, [sys.executable, entry, '--instance', '3']),
        ], cwd=lambda: REPO_ROOT)
        gui, proc = _fake_win32({
            101: (11, 0, (0, 0, 0, 0), False),          # 零尺寸辅助窗口
            102: (11, 101, (0, 0, 900, 600), False),    # 对话框（带所有者）
            103: (11, 0, (0, 0, 1200, 800), False),     # 这个进程的主窗口
            104: (33, 0, (0, 0, 1400, 900), False),     # 另一个实例的窗口更大：不能认错
        })
        con = types.SimpleNamespace(GW_OWNER=4, SW_RESTORE=9, SW_SHOW=5)
        with mock.patch.dict(sys.modules, {'psutil': psutil, 'win32gui': gui,
                                           'win32process': proc, 'win32con': con}):
            self.assertTrue(instances.activate_instance(2))
            self.assertEqual(gui.calls, [('show', 103, 5), ('foreground', 103)])
            gui.calls.clear()
            self.assertTrue(instances.activate_instance(3))
            self.assertEqual(gui.calls, [('show', 104, 5), ('foreground', 104)])
            self.assertFalse(instances.activate_instance(9))              # 没有这样的进程

    def test_activate_skips_hidden_overlay(self):
        """隐藏的覆盖/采集窗比主窗大也不许抬它（见 find_instance_window 的同款判据）。"""
        from src import instances
        entry = instances._entry_script()
        psutil = _fake_psutil([(11, [sys.executable, entry, '--instance', '2'])], cwd=lambda: REPO_ROOT)
        gui, proc = _fake_win32({
            105: (11, 0, (0, 0, 1920, 1080), False, False),     # 隐藏的覆盖窗：更大但不能认
            106: (11, 0, (0, 0, 1200, 800), False, True),       # 真正的主窗口
        })
        con = types.SimpleNamespace(GW_OWNER=4, SW_RESTORE=9, SW_SHOW=5)
        with mock.patch.dict(sys.modules, {'psutil': psutil, 'win32gui': gui,
                                           'win32process': proc, 'win32con': con}):
            self.assertTrue(instances.activate_instance(2))
            self.assertEqual(gui.calls, [('show', 106, 5), ('foreground', 106)])

    def test_activate_restores_minimized_and_reports_failures(self):
        from src import instances
        entry = instances._entry_script()
        psutil = _fake_psutil([(11, [sys.executable, entry, '--instance', '2'])], cwd=lambda: REPO_ROOT)
        gui, proc = _fake_win32({7: (11, 0, (0, 0, 1200, 800), True)})
        con = types.SimpleNamespace(GW_OWNER=4, SW_RESTORE=9, SW_SHOW=5)
        with mock.patch.dict(sys.modules, {'psutil': psutil, 'win32gui': gui,
                                           'win32process': proc, 'win32con': con}):
            self.assertTrue(instances.activate_instance(2))
            self.assertEqual(gui.calls, [('show', 7, 9), ('foreground', 7)])   # 最小化的先还原
            gui.SetForegroundWindow.fail = True
            self.assertFalse(instances.activate_instance(2))               # 没抢到焦点：如实报失败
            gui.EnumWindows = lambda fn, _arg: None
            self.assertFalse(instances.activate_instance(2))               # 进程在、窗口找不到


@_requires_ok
class InstanceGuardTest(_LockCase):
    """启动守卫（src/bootstrap.guard_single_instance）：占不到锁就提示后退出。"""

    def test_guard_exits_with_message_when_instance_already_running(self):
        import src.bootstrap as bootstrap
        from src import instances
        self._other_process()                                             # 假装的「已在运行的那个」
        with mock.patch.dict(bootstrap.config, {'instance_id': LOCK_ID}), \
                mock.patch.object(bootstrap, 'INSTANCE_LOCK_WAIT', 0), \
                mock.patch.object(bootstrap, '_show_startup_message') as show, \
                mock.patch.object(instances, 'load_instance_name', return_value='占着的窗口'):
            with self.assertRaises(SystemExit) as caught:
                bootstrap.guard_single_instance()
        self.assertEqual(caught.exception.code, 2)
        title, text = show.call_args.args
        self.assertEqual(title, '工具箱 · 占着的窗口')
        self.assertIn('窗口「占着的窗口」已经在运行了', text)
        self.assertIn('多开助手', text)

    def test_guard_passes_and_holds_the_lock(self):
        import src.bootstrap as bootstrap
        from src import instances
        with mock.patch.dict(bootstrap.config, {'instance_id': LOCK_ID}), \
                mock.patch.object(bootstrap, '_show_startup_message') as show:
            self.assertIsNone(bootstrap.guard_single_instance())
        show.assert_not_called()
        self.assertTrue(instances.is_instance_live(LOCK_ID))

    def test_main_guards_before_anything_else(self):
        """守卫必须是 main 的第一步：补丁装配之前就把重复进程挡下。"""
        import inspect
        import src.bootstrap as bootstrap
        body = inspect.getsource(bootstrap.main)
        self.assertLess(body.index('guard_single_instance()'), body.index('install_log_filter()'))

    def test_startup_message_watchdog_forces_exit(self):
        """非交互会话里没人点弹框：看门狗到点强制退出（码 2）；弹框正常关掉则取消，不退出。"""
        import src.bootstrap as bootstrap
        exits = []

        def unattended_box(_hwnd, text, title, _flags):
            exits.append(('box', title, text))                 # 弹框「没人点」：挂着直到看门狗开火
            time.sleep(0.3)                                    # 弹框挂着的时间比看门狗长
            return 1

        with mock.patch.object(bootstrap, 'STARTUP_MESSAGE_TIMEOUT', 0.05), \
                mock.patch.object(bootstrap.os, '_exit',
                                  side_effect=lambda code: exits.append(('exit', code))), \
                mock.patch.object(bootstrap.ctypes.windll.user32, 'MessageBoxW',
                                  side_effect=unattended_box):
            bootstrap._show_startup_message('标题', '正文')
        self.assertEqual(exits, [('box', '标题', '正文'), ('exit', 2)])   # 看门狗先开火，退出码 2

    def test_startup_message_normal_close_exits_nothing(self):
        import src.bootstrap as bootstrap
        with mock.patch.object(bootstrap, 'STARTUP_MESSAGE_TIMEOUT', 60), \
                mock.patch.object(bootstrap.os, '_exit') as _exit, \
                mock.patch.object(bootstrap.ctypes.windll.user32, 'MessageBoxW', return_value=1):
            bootstrap._show_startup_message('标题', '正文')     # 有人点掉（返回 1）：照常返回
        _exit.assert_not_called()


@_requires_ok
class NamePromptTest(unittest.TestCase):
    """起名对话框（src/ui/common.prompt_name）：标题可见、不合法留在框里并说明原因。"""

    def test_title_is_drawn_and_validation_keeps_dialog_open(self):
        from PySide6.QtWidgets import QWidget
        from qfluentwidgets import SubtitleLabel
        from src.ui.common import _NamePrompt
        host = QWidget()
        host.resize(600, 400)
        host.show()
        seen = []

        def validator(text):
            seen.append(text)
            return None if text == '大号' else '已经有叫「小号」的窗口了'

        dlg = _NamePrompt(host, '给窗口「9」改个名字', '小号', validator)
        self.assertEqual([w.text() for w in dlg.findChildren(SubtitleLabel)], ['给窗口「9」改个名字'])
        self.assertTrue(dlg.error_label.isHidden())
        self.assertFalse(dlg.validate())                                   # 点「确定」：不合法不关框
        self.assertFalse(dlg.error_label.isHidden())
        self.assertEqual(dlg.error_label.text(), '已经有叫「小号」的窗口了')
        dlg.edit.setText('  大号  ')
        self.assertTrue(dlg.validate())
        self.assertTrue(dlg.error_label.isHidden())
        self.assertEqual(seen, ['小号', '大号'])                            # 校验拿到的是去掉首尾空白的文本
        dlg.close()
        host.close()

    def test_prompt_name_returns_stripped_text_or_none(self):
        from PySide6.QtWidgets import QDialog, QWidget
        from src.ui import common
        host = QWidget()
        host.resize(600, 400)
        host.show()

        def run(typed, accepted):
            dlg = common._NamePrompt(host, '标题', '默认值')
            dlg.edit.setText(typed)
            with mock.patch.object(common, '_NamePrompt', return_value=dlg), \
                    mock.patch.object(dlg, 'exec', return_value=QDialog.Accepted if accepted else QDialog.Rejected):
                return common.prompt_name(host, '标题', '默认值')

        self.assertEqual(run('  大号  ', True), '大号')
        self.assertIsNone(run('   ', True))                                # 空白=没起名
        self.assertIsNone(run('大号', False))                               # 取消
        host.close()


    def test_validator_exception_is_shown_not_accepted(self):
        """validator 自己炸了（校验代码的 bug）：按不合法处理并把原因亮出来，不静默通过。"""
        from PySide6.QtWidgets import QWidget
        from src.ui.common import _NamePrompt
        host = QWidget()
        host.show()

        def broken(_text):
            raise RuntimeError('校验代码坏了')

        dlg = _NamePrompt(host, '标题', '大号', broken)
        self.assertFalse(dlg.validate())
        self.assertIn('校验出错', dlg.error_label.text())
        self.assertIn('校验代码坏了', dlg.error_label.text())
        dlg.close()
        host.close()


@_requires_ok
class MyTabTest(_LockCase):
    """「多开助手」页：列表随运行状态变化，新建 / 打开 / 改名 / 删除各操作的落点。"""

    def setUp(self):
        self.app = _qapp()
        super().setUp()
        from src import instances
        from src.config import config
        import src.ui.MyTab as mytab
        self.instances, self.mytab, self.config = instances, mytab, config
        # 本页就是 1 号窗口（current_id=1）：改名按锁拒探真机互斥量，真机上 1 号
        # 可能正被用户跑着——声明持自己锁（生产语义：本窗口改自己名不受限）
        self._saved_own_lock = instances._own_lock_id
        instances._own_lock_id = 1
        self.addCleanup(setattr, instances, '_own_lock_id', self._saved_own_lock)
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        self._real_root = instances.instances_root
        instances.instances_root = lambda configs_dir=None: self._real_root(configs_dir or self.root)
        self._saved_title = config['gui_title']
        self._mkdir('instance_2')
        instances.rename_instance(2, '大号')
        self._mkdir('instance_3')
        self._bars = {}
        for level in ('error', 'warning', 'success', 'info'):
            patcher = mock.patch.object(mytab.InfoBar, level)
            self._bars[level] = patcher.start()
            self.addCleanup(patcher.stop)
        self.tab = mytab.MyTab()
        self.tab.show()
        self.app.processEvents()

    def tearDown(self):
        self.tab._timer.stop()
        self.tab.close()
        self.config['gui_title'] = self._saved_title
        self.instances.instances_root = self._real_root
        self._tmp.cleanup()
        super().tearDown()

    def _mkdir(self, rel):
        path = os.path.join(self.root, rel)
        os.makedirs(path, exist_ok=True)
        return path

    def _bar(self, level):
        """最近一次该级别提示的 (标题, 正文)。"""
        return self._bars[level].call_args.args

    def test_rows_show_each_instance_state(self):
        rows = self.tab._rows
        self.assertEqual({i: r['state'] for i, r in rows.items()}, {1: 'current', 2: 'stopped', 3: 'stopped'})
        self.assertTrue(self.tab._timer.isActive())                        # 每秒对账
        self.assertEqual(self.tab._timer.interval(), 1000)
        main = rows[1]
        self.assertEqual((main['status'].text(), main['open'].isHidden(), main['delete'].isHidden()),
                         ('当前窗口', True, True))                         # 本窗口：没有「打开」，也不能删
        self.assertTrue(main['rename'].isEnabled())
        for instance_id, name in ((2, '大号'), (3, '3')):
            row = rows[instance_id]
            self.assertEqual((row['inst'].name, row['status'].text(), row['open'].text(), row['open'].isEnabled()),
                             (name, '未启动', '打开', True))
            self.assertTrue(row['rename'].isEnabled() and row['delete'].isEnabled())
            self.assertTrue(row['delete'].isVisibleTo(row['card']))         # 非主窗口才给删

    def test_create_launches_and_tracks_until_the_child_is_up(self):
        launched = []
        with mock.patch.object(self.instances, 'launch_instance',
                               side_effect=lambda instance_id: launched.append(instance_id) or _Proc()):
            self.tab.name_edit.setText('  二号 ')
            self.tab._create()
        self.assertEqual(launched, [4])
        self.assertEqual(self.tab.name_edit.text(), '')                    # 起过名后输入框清空
        row = self.tab._rows[4]
        self.assertEqual((row['inst'].name, row['state'], row['status'].text(),
                          row['open'].text(), row['open'].isEnabled()),
                         ('二号', 'starting', '启动中…', '启动中…', False))
        self.assertFalse(row['rename'].isEnabled())                        # 启动途中不能改名、不能删
        self.assertFalse(row['delete'].isEnabled())
        self.assertTrue(self.instances.is_instance_running(4))             # 启动位占着：别的窗口不会重复启动
        self.assertTrue(self.instances.hold_instance_lock(4))              # 子进程起来了（拿到自己的锁）
        self.tab._refresh()
        self.assertEqual((self.tab._rows[4]['state'], 4 in self.tab._procs), ('running', False))
        self.assertFalse(4 in self.instances._starting_locks)              # 启动位放掉，之后只认它自己的锁
        self.assertEqual(self.tab._rows[4]['open'].text(), '切换过去')
        self.assertTrue(self.tab._rows[4]['open'].isEnabled())
        self.assertFalse(self.tab._rows[4]['rename'].isEnabled())

    def test_child_that_exits_is_reported_and_starting_slot_released(self):
        with mock.patch.object(self.instances, 'launch_instance', return_value=_Proc(3)):
            self.tab._open(2)                                           # 一启动就退出：点下去当场报出来
        self.assertEqual(self.tab._rows[2]['state'], 'stopped')
        self.assertNotIn(2, self.tab._procs)
        self.assertFalse(self.instances.is_instance_running(2))            # 启动位放掉，可以再试
        title, text = self._bar('error')
        self.assertEqual(title, '启动失败')
        self.assertIn('窗口「大号」打开后马上退出了（代码 3）', text)
        self.assertIn('logs/2/ok-script.log', text)
        self._bars['success'].assert_not_called()                         # 不能同时又报「正在打开」
        self._bars['error'].reset_mock()
        with mock.patch.object(self.instances, 'launch_instance', return_value=_Proc(None, 7)):
            self.tab._open(2)                                           # 起来了一小会儿才退出（如加载途中崩了）
        self.assertEqual(self.tab._rows[2]['state'], 'starting')
        self.assertEqual(self._bar('success')[0], '正在打开')
        self.assertTrue(self.instances.is_instance_running(2))
        self._bars['error'].assert_not_called()
        self.tab._proc_starts[2] -= 60    # 跑了一阵（字面 60 秒，不读常量）才退出：不是启动失败
        with mock.patch.object(self.tab, 'logger') as log:
            self.tab._refresh()                                         # 下一拍对账才发现
        self.assertEqual(self.tab._rows[2]['state'], 'stopped')
        self._bars['error'].assert_not_called()                          # 不再误报「打开后马上退出了」
        self.assertIn('已退出（代码 7）', log.info.call_args.args[0])
        self.assertFalse(self.instances.is_instance_running(2))

    def test_double_start_race_reports_already_running(self):
        """点开瞬间它被别处拉起、子进程被守卫拦下退出（代码 2）：提示去切换，不报启动失败。"""
        with mock.patch.object(self.instances, 'launch_instance', return_value=_Proc(2)):
            self.tab._open(2)
        self.assertEqual(self.tab._rows[2]['state'], 'stopped')
        self._bars['error'].assert_not_called()
        title, text = self._bar('warning')
        self.assertEqual(title, '已经在运行')
        self.assertIn('请从任务栏切换过去', text)

    def test_normal_close_is_silent(self):
        with mock.patch.object(self.instances, 'launch_instance', return_value=_Proc(None, 0)):
            self.tab._open(2)                                           # 起来了一小会儿被正常关闭（代码 0）
        self.tab._proc_starts[2] -= 60    # 字面 60 秒：与窗口常量解耦，常量被改坏也咬得住
        with mock.patch.object(self.tab, 'logger') as log:
            self.tab._refresh()
        self.assertEqual(self.tab._rows[2]['state'], 'stopped')
        self._bars['error'].assert_not_called()
        log.info.assert_not_called()                                     # 正常关闭不出声

    def test_periodic_refresh_only_reads_disk_while_the_page_is_shown(self):
        with mock.patch.object(self.instances, 'list_instances', side_effect=OSError('目录被占')) as listing:
            self.tab.hide()
            self.tab._tick()                                            # 页面收在后面：不读盘
            listing.assert_not_called()
            self.tab.show()
            self.assertEqual(listing.call_count, 1)                      # 切回本页：showEvent 立刻对一次账
            self.tab._tick()
            self.assertEqual(listing.call_count, 2)

    def test_create_rejects_name_and_keeps_it_for_editing(self):
        self.tab.name_edit.setText('大号')
        self.tab._create()
        self.assertEqual(self._bar('error'), ('这个名字用不了', '已经有叫「大号」的窗口了'))
        self.assertEqual(self.tab.name_edit.text(), '大号')               # 留着让人接着改
        self.tab.name_edit.setText('   ')
        self.tab._create()
        self.assertEqual(self._bar('error')[1], '名字不能为空')
        self.assertEqual(set(self.tab._rows), {1, 2, 3})
        self.assertEqual(sorted(os.listdir(self.root)), ['instance_2', 'instance_3'])

    def test_launch_failure_and_double_start_are_reported(self):
        with mock.patch.object(self.instances, 'launch_instance', side_effect=OSError('未找到程序入口')):
            self.tab._open(2)
        self.assertFalse(self.instances.is_instance_running(2))            # 起不来：启动位放掉
        self.assertEqual(self._bar('error'), ('启动失败', '未找到程序入口'))
        with mock.patch.object(self.instances, 'begin_starting', return_value=False), \
                mock.patch.object(self.instances, 'launch_instance') as launch:
            self.tab._open(2)                                             # 别的窗口正在启动它
        launch.assert_not_called()
        self.assertEqual(self._bar('warning')[0], '正在启动')

    def test_open_switches_to_a_window_that_started_meanwhile(self):
        """行上还是一秒前的「未启动」，但点下去那一刻它已经在跑：切过去，不起第二个。"""
        self.assertTrue(self.instances.hold_instance_lock(2))              # 另一个进程持着 2 号的锁
        with mock.patch.object(self.instances, 'launch_instance') as launch, \
                mock.patch.object(self.instances, 'activate_instance', return_value=True) as activate:
            self.tab._open(2)
        launch.assert_not_called()
        activate.assert_called_once_with(2)
        activate.return_value = False
        self.tab._open(2)
        self.assertIn('请从任务栏切换过去', self._bar('info')[1])

    def test_rename_current_window_retitles_on_the_spot(self):
        seen = {}

        def fake_prompt(parent, title, default='', validator=None):
            seen.update(title=title, default=default, validator=validator)
            return '主号'

        with mock.patch.object(self.mytab, 'prompt_name', fake_prompt):
            self.tab._rename(1)
        self.assertEqual(seen['title'], '给窗口「默认」改个名字')
        self.assertEqual(seen['default'], '默认')
        self.assertEqual(seen['validator']('大号'), '已经有叫「大号」的窗口了')   # 校验带着别的窗口的名字
        self.assertIsNone(seen['validator']('主号'))
        self.assertEqual(self.instances.load_instance_name(1), '主号')
        self.assertEqual(self.config['gui_title'], '工具箱 · 主号')     # 本窗口标题即时生效
        self.assertEqual(self.tab._rows[1]['title'].text(), '主号')

    def test_rename_current_window_rewrites_the_window_title_and_title_bar(self):
        """框架只在启动时读一次 gui_title：本窗口改名要把主窗口的窗口标题与标题栏一起换掉
        （标题里跟在后面的版本号等后缀保留）。"""
        from ok import og
        startup_title = self.config['gui_title']          # 框架启动时设进去的标题

        class _TitleBar:
            def __init__(self):
                self.title = None

            def set_title(self, title):
                self.title = title

        class _Window:
            def __init__(self):
                self._title = startup_title + ' dev   '  # 框架在标题后面拼上版本号等
                self.title_bar = _TitleBar()

            def windowTitle(self):
                return self._title

            def setWindowTitle(self, title):
                self._title = title

        window = _Window()
        with mock.patch.object(og, 'app', types.SimpleNamespace(main_window=window)), \
                mock.patch.object(self.mytab, 'prompt_name', return_value='主号'):
            self.tab._rename(1)
        self.assertEqual(window.windowTitle(), '工具箱 · 主号 dev   ')
        self.assertEqual(window.title_bar.title, '工具箱 · 主号')
        self.assertEqual(self.config['gui_title'], '工具箱 · 主号')

    def test_rename_other_window(self):
        with mock.patch.object(self.mytab, 'prompt_name', return_value='二号'):
            self.tab._rename(2)
        self.assertEqual(self.instances.load_instance_name(2), '二号')
        self.assertEqual(self.tab._rows[2]['title'].text(), '二号')        # 列表跟着换名
        self.assertEqual(self.config['gui_title'], self._saved_title)      # 别的窗口改名不动本窗口标题
        with mock.patch.object(self.mytab, 'prompt_name', return_value=None):
            self.tab._rename(2)                                           # 取消：什么都不变
        self.assertEqual(self.instances.load_instance_name(2), '二号')

    def test_rename_refusal_after_dialog_is_reported(self):
        """对话框关掉之后的变数（刚被启动 / 名字被抢注）：如实报「改名失败」并带原因。"""
        with mock.patch.object(self.mytab, 'prompt_name', return_value='新名'), \
                mock.patch.object(self.instances, 'rename_instance',
                                  side_effect=ValueError('这个窗口正在运行，先关掉它再改名')):
            self.tab._rename(2)
        self.assertEqual(self._bar('error'), ('改名失败', '这个窗口正在运行，先关掉它再改名'))
        self.assertEqual(self.instances.load_instance_name(2), '大号')

    def test_running_window_cannot_be_renamed_or_deleted(self):
        self.assertTrue(self.instances.hold_instance_lock(2))
        self.tab._refresh()
        row = self.tab._rows[2]
        self.assertEqual((row['state'], row['open'].text()), ('running', '切换过去'))
        self.assertFalse(row['rename'].isEnabled())
        self.assertIn('先关掉它再改名', row['rename'].toolTip())
        self.assertFalse(row['delete'].isEnabled())
        self.assertIn('先关掉它再删除', row['delete'].toolTip())
        # 按钮之外直接调也不行：数据层按锁拒绝（确认框开着的时候它起来了也一样）
        from PySide6.QtWidgets import QDialog
        with mock.patch.object(self.mytab.MessageBox, 'exec', lambda _self: QDialog.Accepted):
            self.tab._delete(2)
        self.assertTrue(os.path.isdir(os.path.join(self.root, 'instance_2')))
        self.assertEqual(self._bar('error'), ('删除失败', '这个窗口正在运行，先关掉它再删除'))

    def test_delete_after_confirmation_moves_dir_to_recycle_bin(self):
        from PySide6.QtWidgets import QDialog
        path = os.path.join(self.root, 'instance_3')
        with mock.patch.object(self.mytab.MessageBox, 'exec', lambda _self: QDialog.Rejected):
            self.tab._delete(3)                                           # 确认框点了取消
        self.assertTrue(os.path.isdir(path))
        self._bars['success'].assert_not_called()
        with mock.patch.object(self.mytab.MessageBox, 'exec', lambda _self: QDialog.Accepted), \
                mock.patch.object(self.instances, '_to_recycle_bin',
                                  side_effect=lambda p: shutil.rmtree(p)) as recycle:
            self.tab._delete(3)
        recycle.assert_called_once_with(path)
        self.assertFalse(os.path.exists(path))
        self.assertEqual(set(self.tab._rows), {1, 2})
        self.assertEqual(self._bar('success')[0], '已删除')

    def test_list_follows_changes_made_by_other_windows(self):
        self.instances.create_instance('别的窗口建的')
        self.instances.rename_instance(3, '三号')
        self.tab._refresh()
        self.assertEqual({i: r['title'].text() for i, r in self.tab._rows.items()},
                         {1: '默认', 2: '大号', 3: '三号', 4: '别的窗口建的'})
        self.assertEqual(self.tab._rows[4]['state'], 'stopped')
        with mock.patch.object(self.instances, 'is_instance_running', return_value=False), \
                mock.patch.object(self.instances, '_to_recycle_bin', side_effect=lambda p: shutil.rmtree(p)):
            self.instances.remove_instance(4)
        self.tab._refresh()
        self.assertEqual(set(self.tab._rows), {1, 2, 3})

    def test_refresh_failure_does_not_kill_the_timer(self):
        with mock.patch.object(self.instances, 'list_instances', side_effect=OSError('目录被占')):
            self.tab._refresh()                                           # 抛错只记日志
        self.assertTrue(self.tab._timer.isActive())
        self.tab._refresh()                                               # 下一拍恢复
        self.assertEqual(set(self.tab._rows), {1, 2, 3})


@_requires_ok
class InstanceConfigWiringTest(unittest.TestCase):
    """启动配置（src/config.py）与实例模块同源；全局「角色信息」已下线。"""

    def test_title_and_config_folder_come_from_instance_module(self):
        from src import instances
        from src.config import config
        self.assertEqual(config['config_folder'], instances.config_folder(config['instance_id']))
        self.assertEqual(config['gui_title'],
                         instances.window_title(instances.load_instance_name(config['instance_id'])))

    def test_instance_id_clamped_to_at_least_one(self):
        """--instance 0/负数这类落不进任何实例目录的编号（1 号是 configs 根，目录从
        instance_2 起）：告警后按 1 兜底，不然配置会写进别人的目录且守卫互相拦不住。"""
        from src.config import _get_instance_id
        cases = [
            (['main.py', '--instance', '0'], '', 1),
            (['main.py', '--instance', '-3'], '', 1),
            (['main.py', '--instance', '0'], '9', 1),       # argv 给了编号就不到环境变量里找
            (['main.py'], '0', 1),
            (['main.py'], '-3', 1),                          # env 只认 isdigit，负号本来就进不来
            (['main.py', '--instance', '9'], '', 9),
            (['main.py', '--instance', 'abc'], '2', 2),      # 非法 argv 沿用旧语义：落到环境变量
            (['main.py'], '', 1),
        ]
        for argv, env, expected in cases:
            with self.subTest(argv=argv, env=env), \
                    mock.patch.object(sys, 'argv', argv), \
                    mock.patch.dict(os.environ, {'OK_INSTANCE': env}):
                self.assertEqual(_get_instance_id(), expected)

    def test_character_config_is_retired(self):
        from src.config import config
        self.assertEqual([c.name for c in config['global_configs']], ['协作邀请'])
        src = os.path.join(REPO_ROOT, 'src')
        hits = []
        for root, _dirs, files in os.walk(src):
            for filename in files:
                if not filename.endswith('.py'):
                    continue
                path = os.path.join(root, filename)
                with open(path, encoding='utf-8') as source_file:
                    if '角色信息' in source_file.read():
                        hits.append(os.path.relpath(path, REPO_ROOT))
        self.assertEqual(hits, [os.path.join('src', 'globals.py')])      # 只剩「下线清理表」提到它

    def test_readme_describes_named_windows(self):
        with open(os.path.join(REPO_ROOT, 'README.md'), encoding='utf-8') as f:
            readme = f.read()
        self.assertIn('多开助手', readme)
        self.assertIn('工具箱 · ', readme)
        self.assertNotIn('角色信息', readme)
