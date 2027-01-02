"""多开实例（src/instances.py）、单实例守卫与「多开助手」页（src/ui/MyTab.py）。

数据层：名字存取与校验、列表、新建/改名/删除、配置目录口径与已下线配置迁移。
运行锁走真实命名互斥量（同一进程内「已存在」的语义与跨进程一致，不必真的起第二个进程）：
- headless 单实例锁 hold_instance_lock（单进程单锁，二次调用直接 True，占着时别的编号正常）
- 嵌入运行时锁 hold_embedded_instance_lock / release_embedded_instance_lock（占住后 live 为真、释放后为假）
- 运行中改名未 bind 钩子拒绝、bind 钩子放行目标编号后允许；运行中删除拒绝
界面：离屏实例化 MyTab，用带 _tracks 的假壳桩验证三态判定、行内 _apply 与各操作落点。
"""
import json
import os
import shutil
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


def _release_instance_locks():
    """清理模块级锁句柄与壳钩子：避免用例间泄漏互斥量或钩子状态。"""
    from src import instances
    if instances._instance_lock is not None:
        if instances._kernel32 is not None:
            instances._kernel32.CloseHandle(instances._instance_lock)
        instances._instance_lock = None
    for instance_id in list(instances._embedded_locks):
        instances.release_embedded_instance_lock(instance_id)
    instances.bind_shell_hooks(None)


class _FakeShell:
    """总控窗注册表桩：只提供 _tracks 与操作记录，不依赖 ADS 或真运行时。"""

    def __init__(self, tracks=None):
        self._tracks = dict(tracks or {})
        self.calls = []

    def _add_instance(self, instance_id):
        self.calls.append(('add', instance_id))
        self._tracks.setdefault(instance_id, {'runtime': None})

    def start_instance(self, instance_id):
        self.calls.append(('start', instance_id))
        self._tracks[instance_id] = {'runtime': object()}

    def stop_instance(self, instance_id):
        self.calls.append(('stop', instance_id))
        if instance_id in self._tracks:
            self._tracks[instance_id] = {'runtime': None}

    def focus_instance(self, instance_id):
        self.calls.append(('focus', instance_id))
        return True

    def refresh_name(self, instance_id):
        self.calls.append(('refresh_name', instance_id))

    def _drop_instance_track(self, instance_id):
        self.calls.append(('drop', instance_id))
        self._tracks.pop(instance_id, None)


@_requires_ok
class _TempConfigs(unittest.TestCase):
    """把 configs 根目录指到临时目录的用例基类：目录里预置 1 号（缺省名）、2 号「大号」、
    3 号（没起过名的旧实例）。数据层用例默认隔离真机互斥量，避免宿主机正跑着实例时误伤。"""

    def setUp(self):
        from src import instances
        self.instances = instances
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        self._real_root = instances.instances_root
        instances.instances_root = lambda configs_dir=None: self._real_root(configs_dir or self.root)
        self.addCleanup(setattr, instances, 'instances_root', self._real_root)
        live_patcher = mock.patch.object(instances, 'is_instance_live', return_value=False)
        live_patcher.start()
        self.addCleanup(live_patcher.stop)
        instances.bind_shell_hooks(None)
        self.addCleanup(instances.bind_shell_hooks, None)
        self._mkdir('instance_2')
        instances.rename_instance(2, '大号')
        self._mkdir(os.path.join('instance_3', 'task_profiles'))

    def tearDown(self):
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
    """新建（占编号）、改名（不动数据）、删除（仅未运行的非主窗口）与回收站错误翻译。"""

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
        with mock.patch.object(self.instances, '_to_recycle_bin',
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
        with mock.patch.object(self.instances, 'is_instance_live', return_value=True):
            with self.assertRaisesRegex(ValueError, '正在运行'):
                self.instances.remove_instance(3)
        with mock.patch.object(self.instances, '_to_recycle_bin',
                               side_effect=OSError('回收站不可用')):
            with self.assertRaises(OSError):
                self.instances.remove_instance(3)
        self.assertTrue(os.path.isdir(path))                                # 失败不退化成永久删除

    def test_rename_refuses_while_running_without_shell_hook(self):
        """运行中未绑定壳钩子时改名抛 ValueError 且不落盘。"""
        self.instances.bind_shell_hooks(None)
        with mock.patch.object(self.instances, 'is_instance_live', return_value=True):
            with self.assertRaisesRegex(ValueError, '正在运行'):
                self.instances.rename_instance(3, '改名')
        self.assertEqual(self.instances.load_instance_name(3), '3')

    def test_rename_allowed_when_shell_hook_approves(self):
        """壳内钩子放行目标编号时允许运行中改名；未放行的编号照旧拒绝。"""
        self.instances.bind_shell_hooks(lambda iid: iid == 3)
        with mock.patch.object(self.instances, 'is_instance_live', return_value=True):
            renamed = self.instances.rename_instance(3, '壳内新名')
            self.assertEqual((renamed.id, renamed.name), (3, '壳内新名'))
            self.assertEqual(self.instances.load_instance_name(3), '壳内新名')
            with self.assertRaisesRegex(ValueError, '正在运行'):
                self.instances.rename_instance(2, '未放行')
        self.assertEqual(self.instances.load_instance_name(2), '大号')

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
class InstanceLockTest(unittest.TestCase):
    """运行锁（真实命名互斥量）：headless 单锁、嵌入实例锁与壳钩子改名/删除拦截。"""

    def setUp(self):
        _release_instance_locks()
        self.addCleanup(_release_instance_locks)

    def _other_process(self, instance_id=LOCK_ID):
        """假装的「另一个进程」：直接占住互斥量，返回放锁函数并在用例结束时兜底释放。"""
        from src import instances
        state = [instances._mutex(instances.lock_name(instance_id))]

        def release():
            if state[0] is not None:
                instances._kernel32.CloseHandle(state[0])
                state[0] = None

        self.addCleanup(release)
        return release

    def test_hold_instance_lock_headless_single_lock_semantics(self):
        """headless 单实例锁：首次占锁后 live 为真，二次调用直接 True 不换锁，占着时别的编号正常。"""
        from src import instances
        self.assertFalse(instances.is_instance_live(LOCK_ID))
        self.assertTrue(instances.hold_instance_lock(LOCK_ID))
        first_handle = instances._instance_lock
        self.assertIsNotNone(first_handle)
        self.assertTrue(instances.is_instance_live(LOCK_ID))
        self.assertTrue(instances.hold_instance_lock(LOCK_ID))
        self.assertIs(instances._instance_lock, first_handle)              # 二次调用直接 True、不换锁
        self.assertFalse(instances.is_instance_live(LOCK_ID + 1))
        self.assertTrue(instances.hold_embedded_instance_lock(LOCK_ID + 1))  # 别的编号可正常拿嵌入锁
        self.assertTrue(instances.is_instance_live(LOCK_ID + 1))
        self.assertFalse(instances.hold_embedded_instance_lock(LOCK_ID))     # 同编号被 headless 锁占住

    def test_embedded_lock_hold_and_release(self):
        """嵌入实例锁：占住后 is_instance_live 为真，release 后为假且可重新占住。"""
        from src import instances
        self.assertFalse(instances.is_instance_live(LOCK_ID))
        self.assertTrue(instances.hold_embedded_instance_lock(LOCK_ID))
        self.assertIn(LOCK_ID, instances._embedded_locks)
        self.assertTrue(instances.is_instance_live(LOCK_ID))
        self.assertTrue(instances.hold_embedded_instance_lock(LOCK_ID))    # 同实例重复调用幂等 True
        self.assertFalse(instances.is_instance_live(LOCK_ID + 1))
        self.assertTrue(instances.hold_embedded_instance_lock(LOCK_ID + 1))
        instances.release_embedded_instance_lock(LOCK_ID)
        self.assertNotIn(LOCK_ID, instances._embedded_locks)
        self.assertFalse(instances.is_instance_live(LOCK_ID))
        self.assertTrue(instances.is_instance_live(LOCK_ID + 1))           # 别的实例锁不受影响
        instances.release_embedded_instance_lock(LOCK_ID)                  # 重复 release 安全无错
        self.assertTrue(instances.hold_embedded_instance_lock(LOCK_ID))    # 释放后可重新占住
        self.assertTrue(instances.is_instance_live(LOCK_ID))

    def test_blocked_hold_gives_up_after_wait(self):
        from src import instances
        release = self._other_process(LOCK_ID)
        t0 = time.monotonic()
        self.assertFalse(instances.hold_instance_lock(LOCK_ID, wait=0.25))
        self.assertGreaterEqual(time.monotonic() - t0, 0.25)
        self.assertLess(time.monotonic() - t0, 3)
        t1 = time.monotonic()
        self.assertFalse(instances.hold_embedded_instance_lock(LOCK_ID, wait=0.2))
        self.assertGreaterEqual(time.monotonic() - t1, 0.2)
        release()                                                          # 对方放锁
        self.assertTrue(instances.hold_embedded_instance_lock(LOCK_ID))

    def test_hold_waits_for_previous_process_to_exit(self):
        from src import instances
        release = self._other_process(LOCK_ID)
        timer = threading.Timer(0.25, release)
        timer.start()
        self.addCleanup(timer.join)
        t0 = time.monotonic()
        self.assertTrue(instances.hold_embedded_instance_lock(LOCK_ID, wait=10))
        self.assertGreaterEqual(time.monotonic() - t0, 0.25)

    def test_lock_names(self):
        from src import instances
        self.assertNotEqual(instances.lock_name(1), instances.lock_name(2))
        self.assertNotEqual(instances.lock_name(3), instances.lock_name(3, '-extra'))
        self.assertRegex(instances.lock_name(3), r'^Local\\工具箱-instance-[0-9a-f]{16}-3$')
        self.assertIn(instances._dir_tag(), instances.lock_name(3))

    def test_rename_live_mutex_refused_without_hook_and_allowed_when_bound(self):
        """真互斥量：运行中未 bind 钩子抛 ValueError；bind 后放行目标编号、未放行编号仍拒绝。"""
        from src import instances
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, f'instance_{LOCK_ID}'))
            os.makedirs(os.path.join(root, f'instance_{LOCK_ID + 1}'))
            self.assertTrue(instances.hold_embedded_instance_lock(LOCK_ID))
            self.assertTrue(instances.hold_embedded_instance_lock(LOCK_ID + 1))

            instances.bind_shell_hooks(None)
            with self.assertRaisesRegex(ValueError, '正在运行'):
                instances.rename_instance(LOCK_ID, '直接改名', configs_dir=root)
            self.assertEqual(instances.load_instance_name(LOCK_ID, root), str(LOCK_ID))

            instances.bind_shell_hooks(lambda iid: iid == LOCK_ID)
            renamed = instances.rename_instance(LOCK_ID, '壳内放行', configs_dir=root)
            self.assertEqual(renamed.name, '壳内放行')
            self.assertEqual(instances.load_instance_name(LOCK_ID, root), '壳内放行')

            with self.assertRaisesRegex(ValueError, '正在运行'):
                instances.rename_instance(LOCK_ID + 1, '未放行', configs_dir=root)
            self.assertEqual(instances.load_instance_name(LOCK_ID + 1, root), str(LOCK_ID + 1))

    def test_remove_live_mutex_refused(self):
        """真互斥量：运行中实例拒绝删除，目录保留且不调回收站。"""
        from src import instances
        with tempfile.TemporaryDirectory() as root:
            target = os.path.join(root, f'instance_{LOCK_ID}')
            os.makedirs(target)
            self.assertTrue(instances.hold_embedded_instance_lock(LOCK_ID))
            with mock.patch.object(instances, '_to_recycle_bin') as recycle:
                with self.assertRaisesRegex(ValueError, '正在运行'):
                    instances.remove_instance(LOCK_ID, configs_dir=root)
            recycle.assert_not_called()
            self.assertTrue(os.path.isdir(target))


@_requires_ok
class InstanceGuardTest(unittest.TestCase):
    """启动守卫（src/bootstrap.guard_single_instance）：占不到锁就提示后退出。"""

    def setUp(self):
        _release_instance_locks()
        self.addCleanup(_release_instance_locks)

    def _other_process(self, instance_id=LOCK_ID):
        from src import instances
        state = [instances._mutex(instances.lock_name(instance_id))]

        def release():
            if state[0] is not None:
                instances._kernel32.CloseHandle(state[0])
                state[0] = None

        self.addCleanup(release)
        return release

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
        """守卫必须在补丁装配之前把重复进程挡下。"""
        import inspect
        import src.bootstrap as bootstrap
        body = inspect.getsource(bootstrap.main)
        self.assertLess(body.index('guard_single_instance()'), body.index('assemble_process_patches()'))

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

    def setUp(self):
        self.app = _qapp()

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
class MyTabTest(unittest.TestCase):
    """「多开助手」页：基于同进程总控窗注册表桩（_tracks）的三态判定、_apply 与各操作。"""

    def setUp(self):
        self.app = _qapp()
        _release_instance_locks()
        self.addCleanup(_release_instance_locks)
        from src import instances
        import src.ui.MyTab as mytab
        from src.shell import shell_app
        self.instances, self.mytab, self.shell_app = instances, mytab, shell_app
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        self._real_root = instances.instances_root
        instances.instances_root = lambda configs_dir=None: self._real_root(configs_dir or self.root)
        self.addCleanup(setattr, instances, 'instances_root', self._real_root)
        self._saved_shell_window = shell_app._shell_window
        self.addCleanup(setattr, shell_app, '_shell_window', self._saved_shell_window)
        self._mkdir('instance_2')
        self._mkdir('instance_3')
        with open(os.path.join(self.root, 'instance_2', 'instance.json'), 'w', encoding='utf-8') as f:
            json.dump({'name': '大号'}, f)
        # 假壳：1 号当前、2 号壳内运行中、3 号已停止
        self.shell = _FakeShell({
            1: {'runtime': object()},
            2: {'runtime': object()},
            3: {'runtime': None},
        })
        shell_app._shell_window = self.shell
        self._live_ids = set()
        live_patcher = mock.patch.object(
            instances, 'is_instance_live', side_effect=lambda iid: iid in self._live_ids)
        live_patcher.start()
        self.addCleanup(live_patcher.stop)
        # 模拟总控窗注入改名钩子：仅壳内已加载的运行时允许运行中改名
        instances.bind_shell_hooks(
            lambda iid: self.shell._tracks.get(iid, {}).get('runtime') is not None)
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
        self._tmp.cleanup()

    def _mkdir(self, rel):
        path = os.path.join(self.root, rel)
        os.makedirs(path, exist_ok=True)
        return path

    def _bar(self, level):
        """最近一次该级别提示的 (标题, 正文)。"""
        return self._bars[level].call_args.args

    def test_states_three_states_and_apply(self):
        """_states 区分 current / running / stopped；_apply 正确同步三态按钮与文案且同态幂等。"""
        insts = self.instances.list_instances()
        self.assertEqual(self.tab._states(insts), {1: 'current', 2: 'running', 3: 'stopped'})
        self.assertTrue(self.tab._timer.isActive())
        self.assertEqual(self.tab._timer.interval(), 1000)

        rows = self.tab._rows
        self.assertEqual({i: r['state'] for i, r in rows.items()},
                         {1: 'current', 2: 'running', 3: 'stopped'})

        # current 态（1 号）：无打开钮、无停止钮、不可删、可改名
        main = rows[1]
        self.assertEqual((main['status'].text(), main['open'].isHidden(), main['stop'].isHidden(),
                          main['delete'].isHidden()), ('当前窗口', True, True, True))
        self.assertTrue(main['rename'].isEnabled())
        self.assertEqual(main['rename'].toolTip(), '改名')

        # running 态（2 号）：打开钮文字「切换过去」、显示停止钮、可改名、不可删
        running = rows[2]
        self.assertEqual((running['status'].text(), running['open'].text(), running['open'].isHidden(),
                          running['open'].isEnabled()), ('运行中', '切换过去', False, True))
        self.assertFalse(running['stop'].isHidden())
        self.assertTrue(running['rename'].isEnabled())
        self.assertEqual(running['rename'].toolTip(), '改名')
        self.assertFalse(running['delete'].isEnabled())
        self.assertIn('先停止再删除', running['delete'].toolTip())
        self.assertTrue(running['delete'].isVisibleTo(running['card']))

        # stopped 态（3 号）：打开钮文字「启动」、隐藏停止钮、可改名、可删
        stopped = rows[3]
        self.assertEqual((stopped['status'].text(), stopped['open'].text(), stopped['open'].isHidden(),
                          stopped['open'].isEnabled()), ('未启动', '启动', False, True))
        self.assertTrue(stopped['stop'].isHidden())
        self.assertTrue(stopped['rename'].isEnabled())
        self.assertTrue(stopped['delete'].isEnabled())
        self.assertEqual(stopped['delete'].toolTip(), '删除')

        # _apply 同态幂等 + 切换状态即时生效
        with mock.patch.object(stopped['status'], 'setText') as set_text:
            self.tab._apply(stopped, 'stopped')
            set_text.assert_not_called()
        self.tab._apply(stopped, 'running')
        self.assertEqual((stopped['state'], stopped['status'].text(), stopped['open'].text(),
                          stopped['stop'].isHidden(), stopped['delete'].isEnabled()),
                         ('running', '运行中', '切换过去', False, False))
        self.tab._apply(stopped, 'current')
        self.assertEqual((stopped['state'], stopped['status'].text(), stopped['open'].isHidden(),
                          stopped['stop'].isHidden(), stopped['delete'].isEnabled()),
                         ('current', '当前窗口', True, True, False))

    def test_current_id_read_from_executor_config(self):
        """构造时从框架注入的 executor.config['instance_id'] 取自身编号，决定哪一行是 current。"""
        from ok.ui.qt.widget.CustomTab import CustomTab
        from src.instances import Instance

        fake_exec = types.SimpleNamespace(config={'instance_id': 2})
        orig_init = CustomTab.__init__

        def init_with_exec(tab_self):
            orig_init(tab_self)
            tab_self.executor = fake_exec

        with mock.patch.object(CustomTab, '__init__', init_with_exec):
            tab2 = self.mytab.MyTab()
        self.addCleanup(tab2._timer.stop)
        self.addCleanup(tab2.close)
        self.assertEqual(tab2.current_id, 2)
        insts = [Instance(1, '默认', ''), Instance(2, '大号', ''), Instance(3, '3', '')]
        self.assertEqual(tab2._states(insts), {1: 'running', 2: 'current', 3: 'stopped'})

    def test_no_shell_falls_back_to_stopped(self):
        """总控窗未运行时 shell_window() 为 None：非本实例一律视为 stopped，操作不抛错。"""
        self.shell_app._shell_window = None
        insts = self.instances.list_instances()
        self.assertEqual(self.tab._states(insts), {1: 'current', 2: 'stopped', 3: 'stopped'})
        self.tab._open(2)
        self.tab._stop(2)

    def test_create_adds_starts_and_focuses_in_shell(self):
        self.tab.name_edit.setText('  二号 ')
        self.tab._create()
        self.assertEqual(self.tab.name_edit.text(), '')
        self.assertEqual(self.shell.calls, [('add', 4), ('start', 4), ('focus', 4)])
        row = self.tab._rows[4]
        self.assertEqual((row['inst'].name, row['state'], row['status'].text(),
                          row['open'].text(), row['stop'].isHidden()),
                         ('二号', 'running', '运行中', '切换过去', False))

    def test_create_rejects_name_and_keeps_it_for_editing(self):
        self.tab.name_edit.setText('大号')
        self.tab._create()
        self.assertEqual(self._bar('error'), ('这个名字用不了', '已经有叫「大号」的窗口了'))
        self.assertEqual(self.tab.name_edit.text(), '大号')
        self.tab.name_edit.setText('   ')
        self.tab._create()
        self.assertEqual(self._bar('error')[1], '名字不能为空')
        self.assertEqual(self.shell.calls, [])
        self.assertEqual(set(self.tab._rows), {1, 2, 3})

    def test_open_starts_stopped_and_focuses_running(self):
        self.tab._open(3)                                           # 未启动：启动并切过去
        self.assertEqual(self.shell.calls, [('start', 3), ('focus', 3)])
        self.shell.calls.clear()
        self.tab._open(2)                                           # 已在运行：只切过去，不重复启动
        self.assertEqual(self.shell.calls, [('focus', 2)])
        # 行状态还是 stopped 但壳注册表里已有 runtime（竞态）：同样只切过去
        self.tab._rows[3]['state'] = 'stopped'
        self.shell.calls.clear()
        self.tab._open(3)
        self.assertEqual(self.shell.calls, [('focus', 3)])

    def test_stop_stops_running_instance_and_refreshes(self):
        self.tab._stop(2)
        self.assertEqual(self.shell.calls, [('stop', 2)])
        row = self.tab._rows[2]
        self.assertEqual((row['state'], row['status'].text(), row['open'].text(),
                          row['stop'].isHidden(), row['delete'].isEnabled()),
                         ('stopped', '未启动', '启动', True, True))

    def test_rename_delegates_to_shell_refresh_name(self):
        seen = {}

        def fake_prompt(parent, title, default='', validator=None):
            seen.update(title=title, default=default, validator=validator)
            return '主号'

        with mock.patch.object(self.mytab, 'prompt_name', fake_prompt):
            self.tab._rename(1)
        self.assertEqual(seen['title'], '给窗口「默认」改个名字')
        self.assertEqual(seen['validator']('大号'), '已经有叫「大号」的窗口了')
        self.assertIsNone(seen['validator']('主号'))
        self.assertEqual(self.instances.load_instance_name(1), '主号')
        self.assertEqual(self.tab._rows[1]['title'].text(), '主号')
        self.assertEqual(self.shell.calls, [('refresh_name', 1)])

        # 运行中实例经壳钩子放行也可改名并通知壳刷新标题
        self.shell.calls.clear()
        self._live_ids.add(2)
        with mock.patch.object(self.mytab, 'prompt_name', return_value='二号'):
            self.tab._rename(2)
        self.assertEqual(self.instances.load_instance_name(2), '二号')
        self.assertEqual(self.tab._rows[2]['title'].text(), '二号')
        self.assertEqual(self.shell.calls, [('refresh_name', 2)])

        # 取消改名与改名被拒
        self.shell.calls.clear()
        with mock.patch.object(self.mytab, 'prompt_name', return_value=None):
            self.tab._rename(2)
        self.assertEqual(self.shell.calls, [])
        with mock.patch.object(self.mytab, 'prompt_name', return_value='新名'), \
                mock.patch.object(self.instances, 'rename_instance', side_effect=ValueError('改名被拒')):
            self.tab._rename(2)
        self.assertEqual(self._bar('error'), ('改名失败', '改名被拒'))

    def test_running_instance_cannot_be_deleted(self):
        from PySide6.QtWidgets import QDialog
        self._live_ids.add(2)
        self.tab._refresh()
        self.assertFalse(self.tab._rows[2]['delete'].isEnabled())
        with mock.patch.object(self.mytab.MessageBox, 'exec', lambda _self: QDialog.Accepted):
            self.tab._delete(2)
        self.assertTrue(os.path.isdir(os.path.join(self.root, 'instance_2')))
        self.assertEqual(self._bar('error'), ('删除失败', '这个窗口正在运行，先停掉它再删除'))
        self.assertNotIn(('drop', 2), self.shell.calls)

    def test_delete_after_confirmation_moves_dir_and_drops_track(self):
        from PySide6.QtWidgets import QDialog
        path = os.path.join(self.root, 'instance_3')
        with mock.patch.object(self.mytab.MessageBox, 'exec', lambda _self: QDialog.Rejected):
            self.tab._delete(3)
        self.assertTrue(os.path.isdir(path))
        self._bars['success'].assert_not_called()
        with mock.patch.object(self.mytab.MessageBox, 'exec', lambda _self: QDialog.Accepted), \
                mock.patch.object(self.instances, '_to_recycle_bin',
                                  side_effect=lambda p: shutil.rmtree(p)) as recycle:
            self.tab._delete(3)
        recycle.assert_called_once_with(path)
        self.assertFalse(os.path.exists(path))
        self.assertEqual(set(self.tab._rows), {1, 2})
        self.assertEqual(self.shell.calls, [('drop', 3)])
        self.assertEqual(self._bar('success')[0], '已删除')

    def test_periodic_refresh_only_reads_disk_while_the_page_is_shown(self):
        with mock.patch.object(self.instances, 'list_instances', side_effect=OSError('目录被占')) as listing:
            self.tab.hide()
            self.tab._tick()                                            # 页面收在后面：不读盘
            listing.assert_not_called()
            self.tab.show()
            self.assertEqual(listing.call_count, 1)                      # 切回本页：showEvent 立刻对一次账
            self.tab._tick()
            self.assertEqual(listing.call_count, 2)

    def test_list_follows_external_changes_and_survives_refresh_error(self):
        self.instances.create_instance('别的窗口建的')
        self.instances.rename_instance(3, '三号')
        self.tab._refresh()
        self.assertEqual({i: r['title'].text() for i, r in self.tab._rows.items()},
                         {1: '默认', 2: '大号', 3: '三号', 4: '别的窗口建的'})
        self.assertEqual(self.tab._rows[4]['state'], 'stopped')
        with mock.patch.object(self.instances, '_to_recycle_bin', side_effect=lambda p: shutil.rmtree(p)):
            self.instances.remove_instance(4)
        self.tab._refresh()
        self.assertEqual(set(self.tab._rows), {1, 2, 3})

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
        from src.config import config, make_config
        self.assertEqual(config['config_folder'], instances.config_folder(config['instance_id']))
        self.assertEqual(config['gui_title'],
                         instances.window_title(instances.load_instance_name(config['instance_id'])))
        cfg1 = make_config(1, config_logger=False)
        cfg2 = make_config(2, config_logger=False)
        self.assertEqual((cfg1['config_folder'], cfg2['config_folder']), ('configs', 'configs/instance_2'))
        self.assertIsNot(cfg1['ocr'], cfg2['ocr'])                        # 嵌套 dict 各自独立
        self.assertIsNot(cfg1['windows'], cfg2['windows'])
        self.assertEqual(instances._entry_script(), os.path.join(REPO_ROOT, 'main.py'))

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
