"""秘闻竞速两段式换装与首场解锁单测。

- 配了队伍（预设换队开+队伍名）：首场先解锁（锁=自动准备直进，准备页不出现就没
  机会换式神）→ 准备页预设面板换式神（出战无提示直接关闭，只换式神）→ 点准备开战；
  第二场重新上锁走自动准备直进（定版流程）。
- 未配队伍：保持原流程（首场即上锁，逐层直进，无准备页）。
- 准备页/面板几何与悬赏秘闻同源（实测，BaseBattleTask.PREP_* 常量）。
需 ok-script 框架环境运行（缺失时整模块跳过）：

    python -m unittest discover tests
"""
import os
import sys
import unittest
from unittest.mock import Mock, call

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import OK_AVAILABLE, requires_ok as _requires_ok

if OK_AVAILABLE:
    from src.tasks.SecretTask import SecretTask
    from src.tasks.secret_realm import RACE_BACK_RECT
    from tests.test_team_hub import FakeFrame, FakePrepDrum, FakePrimitives


@_requires_ok
class SecretBattleSwapTest(unittest.TestCase):
    """竞速战斗循环：首场解锁换式神、第二场上锁直进；未配队伍保持原流程。"""

    def _task(self, preset=True, team="竞速队", battles=2, after_panel='ready',
              last_screen_text='00:23'):
        """状态机：层表页（未通关+阵容锁）→点进入战斗→[解锁态:准备页→面板→准备]/
        [锁定态:直进战斗]→结算→回层表页（打满 battles 场后不再出现未通关）。
        after_panel：面板关闭后的落页（ready=准备页 / layer=异常回落层表页）。"""
        class FakeSecret(FakePrepDrum, FakePrimitives, SecretTask):
            frame = None

        task = FakeSecret()
        task.config = {"Preset Enable": preset, "Team Name": team, "BattleTime": 300}
        task.frame = FakeFrame()
        task.texts = [(0.38, 0.30, '未通关')]
        task.features = [(0.885, 0.965, 'Secret_Not_Lock')]   # 初始解锁态
        task.lock_clicks = []
        task.order = []
        task.battles = 0
        task._stamina_recent = lambda: False

        def _click(box, **kw):   # Lock_team 用 self.click(res) 翻转锁
            task.lock_clicks.append(box.name)
            if task.on_click:
                task.on_click('click', box.name)

        task.click = _click

        def fake_find_finish(battle_time, *, secret):
            self.assertTrue(secret)
            self.assertEqual(battle_time, task.BattleTime)
            task.battles += 1
            task.order.append('fight')
            names = [t[2] for t in task.texts]
            task.texts = [t for t in task.texts if t[2] != '自动']
            if task.battles < battles:
                if '未通关' not in names:
                    task.texts.append((0.38, 0.30, '未通关'))
            else:
                task.texts.append((0.38, 0.30, last_screen_text))
            return 1

        task.Find_finish = fake_find_finish
        task.change_auto = lambda: task.order.append('auto')
        task.click_green = lambda: task.order.append('green')
        task.Back_Home = lambda: True

        enter_btn = ((0.87 + 0.94) / 2, (0.77 + 0.89) / 2)   # 与桩同源计算，浮点全等

        def on_click(kind, key):
            if key == enter_btn:   # 「进入战斗」钮：解锁态→准备页；锁定态→直进战斗
                task.texts = [t for t in task.texts if t[2] not in ('未通关', '自动')]
                if team and preset and task.battles == 0:
                    task.texts.append((0.918, 0.815, '准备'))
                    task.texts.append((0.047, 0.947, '预设'))
                else:
                    task.texts.append((0.05, 0.92, '自动'))
            elif key == (0.047, 0.95):   # 预设入口 → 面板打开（入口可能仍可见，状态以「出战」为判据）
                task.texts = [t for t in task.texts if t[2] != '预设']
                task.texts.append((0.332, 0.925, '出战'))
                if team:
                    task.texts.append((0.218, 0.338, team))
            elif key == '出战':   # 面板关闭（无提示），按「出战」消失判收，仍在准备页
                task.texts = [t for t in task.texts if t[2] not in ('出战', team)]
                task.texts.append((0.047, 0.947, '预设'))
                task.order.append('panel')
                if after_panel == 'layer':
                    task.texts = [t for t in task.texts if t[2] != '准备']
                    task.texts.append((0.38, 0.30, '未通关'))
            elif key == '准备':   # 准备页 → 战斗开始
                task.texts = [t for t in task.texts if t[2] != '准备']
                task.texts.append((0.05, 0.92, '自动'))
            elif key == 'Secret_Not_Lock':   # 锁翻转
                task.features = [(0.885, 0.965, 'Secret_Lock')]
            elif key == 'Secret_Lock':
                task.features = [(0.885, 0.965, 'Secret_Not_Lock')]
        task.on_click = on_click
        return task

    def test_team_path_unlock_swap_then_relock(self):
        """配队伍：首场解锁进准备页换式神（出战/准备各一次），第二场上锁直进。"""
        task = self._task()
        res = task.secret_battle()
        self.assertTrue(res)
        self.assertEqual(task.battles, 2)
        self.assertEqual(task.order, ['panel', 'auto', 'fight', 'green', 'fight'])
        self.assertEqual(task.lock_clicks, ['Secret_Not_Lock'])   # 仅第二场补锁一次
        ocr_clicks = [c for c in task.clicks if c[0] == 'ocr']
        self.assertEqual(ocr_clicks.count(('ocr', '出战')), 1)
        box_clicks = [c for c in task.clicks if c[0] == 'box']
        self.assertEqual(box_clicks.count(('box', '准备')), 1)
        self.assertEqual(box_clicks.count(('box', '竞速队')), 1)
        self.assertEqual([f for _, _, f in task.features], ['Secret_Lock'])   # 收尾已上锁

    def test_no_team_keeps_locked_direct_flow(self):
        """未配队伍：首场即上锁直进（原流程），无准备页无面板。"""
        task = self._task(preset=True, team="")
        res = task.secret_battle()
        self.assertTrue(res)
        self.assertEqual(task.battles, 2)
        self.assertEqual(task.order, ['auto', 'fight', 'green', 'fight'])
        self.assertEqual(task.lock_clicks, ['Secret_Not_Lock'])   # 首场上锁
        ocr_clicks = [c for c in task.clicks if c[0] == 'ocr']
        self.assertEqual(ocr_clicks.count(('ocr', '出战')), 0)
        box_clicks = [c for c in task.clicks if c[0] == 'box']
        self.assertEqual(box_clicks.count(('box', '准备')), 0)

    def test_confirmed_race_lock_is_reused_and_missing_lock_is_retried(self):
        for team in ('', '竞速队'):
            for missed in (True, False):
                with self.subTest(team=team, missed=missed):
                    task = self._task(team=team, battles=4)
                    lock = task.Lock_team
                    lock_rounds = []

                    def check(box, **kwargs):
                        if kwargs.get('lock', True):
                            lock_rounds.append(task.count)
                            if missed and len(lock_rounds) == 1:
                                return False
                        return lock(box, **kwargs)

                    task.Lock_team = Mock(side_effect=check)
                    self.assertTrue(task.secret_battle())
                    self.assertEqual(task.battles, 4)
                    first = 2 if team else 1
                    self.assertEqual(lock_rounds, [first, first + 1] if missed else [first])
                    calls = [call(task._LOCK_BOX, lock=False)] if team else []
                    self.assertEqual(task.Lock_team.call_args_list, calls + [call(task._LOCK_BOX, confirm=2)]
                                     * len(lock_rounds))

    def test_prep_swap_fail_fails_task(self):
        """首场面板换队失败 → 失败即败（准备页已到、未开战）。"""
        task = self._task()
        task.prep_panel_swap = lambda name, group="": False
        res = task.secret_battle()
        self.assertFalse(res)
        self.assertEqual(task.battles, 0)
        self.assertEqual(task.order, [])

    def test_locked_race_already_on_finish_skips_auto_and_ready(self):
        task = self._task(team='', battles=1)
        original = task.on_click

        def finish_on_entry(kind, key):
            original(kind, key)
            if task.texts == [(0.05, 0.92, '自动')]:
                task.texts.clear()
                task.features.append((0.25, 0.30, 'Battle_Finish'))

        task.on_click = finish_on_entry
        self.assertTrue(task.secret_battle())
        self.assertEqual(task.order, ['fight'])
        self.assertNotIn(('box', '准备'), task.clicks)

    def test_ready_fail_back_on_layer_fails_task(self):
        """点准备未进战且已回落层表页（未通关在场）→ 探针判未进战，失败收尾。"""
        task = self._task(after_panel='layer')
        res = task.secret_battle()
        self.assertFalse(res)
        self.assertEqual(task.battles, 0)
        self.assertEqual(task.order, ['panel'])

    def test_ready_stuck_backs_off_and_fails(self):
        """补点后「准备」仍在（准备页卡死）→ 盲点左上箭头退层表页收尾，不按已进战硬等。"""
        task = self._task()
        original_on_click = task.on_click

        def on_click(kind, key):
            if kind == 'box' and key == '准备':
                return   # 吞掉：准备页卡死，点击无响应
            original_on_click(kind, key)
        task.on_click = on_click
        res = task.secret_battle()
        self.assertFalse(res)
        self.assertEqual(task.battles, 0)
        self.assertEqual(task.order, ['panel'])
        # PREP_BACK_RECT 盲点退回层表页（断言落在矩形内，不锁具体随机点）
        px0, py0, px1, py1 = task.PREP_BACK_RECT
        self.assertTrue(any(k == 'rel' and px0 <= p[0] <= px1 and py0 <= p[1] <= py1
                            for k, p in task.clicks), task.clicks)
        kind, (x, y) = task.clicks[-1]
        self.assertEqual(kind, 'rel')
        self.assertTrue(RACE_BACK_RECT[0] <= x <= RACE_BACK_RECT[2])
        self.assertTrue(RACE_BACK_RECT[1] <= y <= RACE_BACK_RECT[3])

    def test_ready_fail_void_treated_as_in_battle(self):
        """点准备未进战且层表页也不在（加载转场）→ 按已进战交结算识别接管（对称口径）。"""
        task = self._task(after_panel='layer', battles=1)
        # 改为转场态：面板关闭后既无准备也无未通关
        original_on_click = task.on_click

        def on_click(kind, key):
            original_on_click(kind, key)
            if key == '出战':
                task.texts = [t for t in task.texts if t[2] != '未通关']
        task.on_click = on_click
        res = task.secret_battle()
        self.assertTrue(res)
        self.assertEqual(task.battles, 1)
        self.assertEqual(task.order, ['panel', 'auto', 'fight'])

    def test_preset_off_no_unlock(self):
        """预设换队关（有队伍名）：不解锁不换面板，走锁定直进原流程。"""
        task = self._task(preset=False, team="竞速队")
        res = task.secret_battle()
        self.assertTrue(res)
        self.assertEqual(task.order, ['auto', 'fight', 'green', 'fight'])
        ocr_clicks = [c for c in task.clicks if c[0] == 'ocr']
        self.assertEqual(ocr_clicks.count(('ocr', '出战')), 0)

    def test_chapter_name_in_dungeon_list_is_not_a_race_result(self):
        task = self._task()
        task.texts = [(0.26, 0.45, '拾·别雪')]
        task.features = []
        self.assertFalse(task.secret_battle())
        self.assertEqual(task.battles, 0)
        self.assertEqual(task.clicks, [])

    def test_lost_race_page_after_battle_fails(self):
        task = self._task(preset=False, battles=1, last_screen_text='拾·别雪')
        self.assertFalse(task.secret_battle())
        self.assertEqual(task.battles, 1)


if __name__ == '__main__':
    unittest.main()
