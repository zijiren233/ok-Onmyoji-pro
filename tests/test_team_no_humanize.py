"""多人/组队玩法全程不摸鱼（注册表级）。

不启动窗口、不截图、不连接游戏：按注册表实例化全部任务，钉住哪些任务是多人玩法、
每种身份下闸门（HumanizeMixin.humanize_allowed）必须是关的，并沿着每条摸鱼路径走到头：
- 整任务多人的玩法（TEAM_SESSION）与按身份区分的任务里的每一个非「单人」身份：到时的摸鱼、
  强制摸鱼、战斗间隙短休都不做，协作邀请一律拒绝；等待里的走神停顿是仿人类行为，哪种会话都照做；
- 新增带多人身份的任务会自动进这份名单；新增整任务多人的玩法要在 TEAM_SESSION_TASKS 登记，
  登记了却没标 TEAM_SESSION 会失败。
需 ok-script 框架环境运行（缺失时整模块跳过）。
"""
import os
import sys
import unittest
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import patch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import OK_AVAILABLE, requires_ok as _requires_ok

if OK_AVAILABLE:
    import src.config as appconfig
    from src.tasks.mixins.humanize import HumanizeMixin
    from src.tasks.verify.mixin import VerifyMixin

    _STUB = SimpleNamespace(scene=None)

# 整任务多人的玩法：不看身份，闸门恒关
TEAM_SESSION_TASKS = {'AbyssShadowsTask', 'GateTask', 'HuntTask', 'NianBeastTask', 'SekijiTask', 'YoukiSealTask'}
# 按身份区分的任务：只有「单人」身份放行，其余身份闸门关
ROLE_BASED_TASKS = {'SoulZonesTask', 'AwakeTask', 'TrueOrochiTask',
                    'GoldYoukaiTask', 'ExperienceYoukaiTask', 'ExplorationTask'}
# 名单里的多人身份数：御魂 3（队长/自动匹配/队员）、觉醒 2、真蛇 2、金币与经验妖怪各 4、探索 2、
# 石距 3，另有 5 个整任务多人的玩法各算一个会话
MULTIPLAYER_SESSIONS = 3 + 2 + 2 + 4 + 4 + 2 + 3 + 5


def _registered():
    table = next(v for v in vars(appconfig).values() if isinstance(v, dict) and 'onetime_tasks' in v)
    return [(name, getattr(import_module(module), name)) for module, name in table['onetime_tasks']]


def _sessions():
    """带闸门的正式任务的 (类名, 类, 身份或 None)：验证项恒按单人跑，不在此列。"""
    out = []
    for name, cls in _registered():
        if issubclass(cls, VerifyMixin):
            continue
        task = cls(_STUB, None)
        if isinstance(task, HumanizeMixin):
            roles = (getattr(task, 'config_type', {}).get('UserStatus') or {}).get('options') or [None]
            out += [(name, cls, role) for role in roles]
    return out


def _configure(cls, role, **values):
    task = cls(_STUB, None)
    task.config = {**task.default_config, 'Humanize Enable': True,
                   **({'UserStatus': role} if role else {}), **values}
    task.get_global_config = lambda option: {'Coop Invite': '接受'}
    return task


def _multiplayer(task, role):
    """与闸门同一口径的「多人会话」判定，用作测试的期望值来源。"""
    return bool(task.TEAM_SESSION) or role not in (None, '单人')


def _capture_sleeps(task, sink):
    """把任务最终落到框架的等待换成记录（HumanizeMixin.sleep 之后的第一个 sleep 实现）。"""
    mro = type(task).__mro__
    parent = next(c for c in mro[mro.index(HumanizeMixin) + 1:] if 'sleep' in c.__dict__)
    return patch.object(parent, 'sleep', lambda self, seconds: sink.append(seconds))


class _PinnedRandom:
    """钉死随机源：节拍抖动取中位（高斯 0），走神判定恒成立、停顿取上限 0.6 秒。"""

    def gauss(self, mu, sigma):
        return 0.0

    def random(self):
        return 0.0

    def uniform(self, a, b):
        return b


@_requires_ok
class MultiplayerNeverHumanizesTest(unittest.TestCase):
    def test_multiplayer_tasks_are_all_accounted_for(self):
        """带多人身份的任务与整任务多人的玩法都在名单里，名单里的也都还在注册表中。"""
        role_based, team_only = set(), set()
        for name, cls, role in _sessions():
            if cls.TEAM_SESSION:                 # 整任务多人的玩法（石距也带身份，但每个身份都是多人）
                team_only.add(name)
            elif role not in (None, '单人'):
                role_based.add(name)
        self.assertEqual(role_based, ROLE_BASED_TASKS)
        self.assertEqual(team_only, TEAM_SESSION_TASKS)

    def test_gate_is_closed_for_every_multiplayer_session(self):
        """每一个多人会话闸门都关；没有同队的人（单人身份、纯单人玩法）才放行。"""
        closed = 0
        for name, cls, role in _sessions():
            with self.subTest(task=name, role=role):
                task = _configure(cls, role)
                self.assertEqual(task.humanize_allowed(), not _multiplayer(task, role))
                closed += not task.humanize_allowed()
        self.assertEqual(closed, MULTIPLAYER_SESSIONS)      # 名单里每个多人身份都走到了

    def test_no_idle_or_rest_in_multiplayer_sessions(self):
        """多人会话里把两条时钟拨到已到期也不摸鱼、不短休；强制摸鱼被拒。"""
        import src.tasks.mixins.humanize as hm

        for name, cls, role in _sessions():
            task = _configure(cls, role)
            if not _multiplayer(task, role):
                continue
            with self.subTest(task=name, role=role):
                done = []
                task._humanize_reset()
                task.IDLE_ACTIONS = ('stare',)
                task._idle_stare = lambda: done.append('stare') or '0s'
                task._idle_recover = lambda: None
                task._home_visible = lambda *a, **kw: True
                task._endgame_near = lambda: False
                task._idle_next_at = task._rest_next_at = 0          # 摸鱼、休息两条时钟都已到期
                with _capture_sleeps(task, done), patch.object(hm, 'random', _PinnedRandom()):
                    task.idle_at_home_anchor()
                    task._grind_rest('测试')
                    self.assertEqual(task.idle_humanize(force=True), (None, 'team_session'))
                    self.assertEqual(task.idle_humanize(force='stare'), (None, 'team_session'))
                    self.assertEqual(done, [])

    def test_mind_wandering_pause_stays_in_every_session(self):
        """走神停顿是仿人类行为，和摸鱼不是一回事：多人玩法任务、身份不是「单人」时照样会走神。"""
        import src.tasks.mixins.humanize as hm

        for name, cls, role in _sessions():
            with self.subTest(task=name, role=role):
                task = _configure(cls, role)
                slept = []
                with _capture_sleeps(task, slept), patch.object(hm, 'random', _PinnedRandom()):
                    task.sleep(1.0)
                self.assertEqual(slept, [1.6])                       # 1.0 + 走神停顿 0.6

    def test_multiplayer_sessions_decline_coop_invites(self):
        """多人会话里协作邀请一律拒绝，哪怕全局设置是接受；没有同队的人时照设置走。"""
        for name, cls, role in _sessions():
            with self.subTest(task=name, role=role):
                task = _configure(cls, role)
                self.assertEqual(task._coop_action(), '拒绝' if _multiplayer(task, role) else '接受')
                task.get_global_config = lambda option: {'Coop Invite': '拒绝'}
                self.assertEqual(task._coop_action(), '拒绝')


if __name__ == '__main__':
    unittest.main()
