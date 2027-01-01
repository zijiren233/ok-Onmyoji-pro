"""悬赏秘闻推荐流程与换队空名语义单测。

- 行解析/选行/剩余数按 214/215 真实素材实测坐标与 conf 复现（真引擎全页 OCR：
  秘闻行 y 0.417/0.523/0.628/0.732，行内容「烽火寄情·叁(数量:2)」整行一项，
  推荐角标在行中心上方 0.034，进度 0/6 独立一行 @(0.702,0.299)）。
- 秘闻流程（前往验页 → 连打 ceil(剩余/数量) 场 → 战后挑战回现 → 退出）用可编程
  桩覆盖：连打全成 / 前往失败跳卡 / 中途战败失败收尾 / 战后落点异常接受已打场次 /
  体力门禁收场。
- 换队空名语义：开关关或队伍名空 = 不换队按当前阵容（B 类
  _preset_swap_team 返回 None；A 类 _apply_preset_souls 返回 True 跳过）；
  填了名应用失败才失败收尾。
需 ok-script 框架环境运行（缺失时整模块跳过）：

    python -m unittest discover tests
"""
import os
import sys
import unittest
from unittest.mock import Mock, patch

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import OK_AVAILABLE, requires_ok as _requires_ok
from tests._vision_frames import VisionFrameTest

if OK_AVAILABLE:
    from src.tasks.BaseBattleTask import BaseBattleTask
    from src.tasks.GameEventsBattleTask import GameEventsBattleTask
    from src.tasks.WantedQuestsTask import WantedQuestsTask
    from src.tasks.mixins import navigation
    from tests.test_team_hub import FakeFrame, FakePrepDrum, FakePrimitives
    # 式神录左上箭头盲点中心（基类单源推导；桩 click_relative 落账按 3 位小数取整，同口径）
    _S_BACK = BaseBattleTask.SHIKIGAMI_BACK_RECT
    SHIKI_BACK_CENTER = (round((_S_BACK[0] + _S_BACK[2]) / 2, 3), round((_S_BACK[1] + _S_BACK[3]) / 2, 3))
    _P_BACK = BaseBattleTask.PREP_BACK_RECT
    PREP_BACK_CENTER = (round((_P_BACK[0] + _P_BACK[2]) / 2, 3), round((_P_BACK[1] + _P_BACK[3]) / 2, 3))


class _EntryClock:
    """脚本时钟：每次 time() 返回当前值并 +step，替代 click_entry_confirm 真实确认窗等待。"""

    def __init__(self, step=0.2, start=1000.0):
        self.now = start
        self.step = step

    def time(self):
        t = self.now
        self.now += self.step
        return t


def _rows_214_texts():
    """详情页 OCR 项，坐标/文本按真引擎实测。"""
    return [
        (0.501, 0.096, '悬賞封印'),
        (0.611, 0.249, '悬赏目标：击败6个妖狐'),
        (0.702, 0.299, '0/6'),
        (0.223, 0.350, '神秘妖怪'),
        (0.523, 0.417, '秘闻'),
        (0.648, 0.419, '烽火寄情·叁(数量:2)'),
        (0.862, 0.420, '前往'),
        (0.890, 0.384, '推荐'),
        (0.524, 0.523, '秘闻'),
        (0.648, 0.524, '狐生百魅·壹(数量:1)'),
        (0.861, 0.525, '前往'),
        (0.890, 0.488, '推荐'),
        (0.524, 0.628, '秘闻'),
        (0.649, 0.629, '暴风之巅·捌(数量:4)'),
        (0.861, 0.628, '前往'),
        (0.524, 0.732, '秘闻'),
        (0.659, 0.733, '夏之风物诗·玖(数量:3)'),
        (0.862, 0.732, '前往'),
        (0.505, 0.896, '下次刷新：09:34:18'),
    ]


@_requires_ok
class ClusterClueRowsTest(unittest.TestCase):
    """详情页线索行聚类：类型定行、内容同 y 挂行、推荐角标归最近行。"""

    def _task(self, texts):
        class FakeWanted(FakePrimitives, WantedQuestsTask):
            frame = None

        task = FakeWanted()
        task.frame = FakeFrame()   # 聚类用 frame.shape 归一化坐标
        task.texts = list(texts)
        return task

    def test_rows_from_214_material(self):
        """实测：列表项 → 4 秘闻行按 y 升序；数量/推荐解析正确，前往/推荐不入名。"""
        task = self._task(_rows_214_texts())
        rows, conclusive, _ = task._parse_clue_rows()
        self.assertTrue(conclusive)
        self.assertEqual([r['type'] for r in rows], ['秘闻'] * 4)
        self.assertEqual([r['name'] for r in rows],
                         ['烽火寄情·叁(数量:2)', '狐生百魅·壹(数量:1)',
                          '暴风之巅·捌(数量:4)', '夏之风物诗·玖(数量:3)'])
        self.assertEqual([r['qty'] for r in rows], [2, 1, 4, 3])
        self.assertEqual([r['recommended'] for r in rows], [True, True, False, False])

    def test_pick_max_qty_among_recommended(self):
        """选行规则（与 wanted_battle 分发同式）：推荐内取数量最大，同数量取靠上行。"""
        task = self._task(_rows_214_texts())
        rows, _, _ = task._parse_clue_rows()
        secret = [r for r in rows if r['type'] == '秘闻' and r['recommended']
                  and r['qty'] > 0 and r['name']]
        pick = max(secret, key=lambda r: (r['qty'], -r['y']))
        self.assertEqual(pick['name'], '烽火寄情·叁(数量:2)')

    def test_yokai_row_without_recommend_not_selected(self):
        """215 的妖气行（骨女(数量:3) 无推荐）：解析出来但筛选不出（妖气明确不自动）。"""
        texts = [
            (0.701, 0.300, '0/3'),
            (0.523, 0.731, '妖气'),
            (0.611, 0.734, '骨女(数量:3)'),
            (0.862, 0.732, '前往'),
        ]
        task = self._task(texts)
        rows, conclusive, _ = task._parse_clue_rows()
        self.assertTrue(conclusive)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['type'], '妖气')
        self.assertEqual(rows[0]['qty'], 3)
        self.assertFalse(rows[0]['recommended'])
        self.assertFalse([r for r in rows if r['type'] == '秘闻' and r['recommended']])

    def test_no_type_word_is_inconclusive(self):
        """一帧连类型词都没有（页面未渲染完）→ 不可判定，5 轮后返回空。"""
        task = self._task([(0.5, 0.5, '无关文字')])
        rows, conclusive, locked = task._parse_clue_rows()
        self.assertEqual(rows, [])
        self.assertFalse(conclusive)
        self.assertFalse(locked)

    def test_locked_mystery_single_frame(self):
        """未解锁神秘妖怪（实机 18:32：无类型行、只有提示行）→ 单帧定论
        locked_mystery，不再 5 轮空转重试。"""
        texts = [
            (0.611, 0.249, '悬赏目标：击败6个神秘妖怪'),
            (0.66, 0.44, '神秘妖怪线索'),
            (0.68, 0.53, '线索：锤/钉耙/剑'),
            (0.67, 0.70, '击败1次神秘妖怪后显示该妖怪的发现地点'),
        ]
        task = self._task(texts)
        rows, conclusive, locked = task._parse_clue_rows()
        self.assertEqual(rows, [])
        self.assertTrue(locked)
        self.assertTrue(conclusive)   # 提示行本身就是渲染完成证明

    def test_locked_mystery_marker_ignored_when_rows_exist(self):
        """带推荐秘闻行的神秘妖怪卡：行解析成功优先，不受提示行影响照常选行。"""
        texts = [
            (0.523, 0.417, '秘闻'),
            (0.611, 0.420, '烽火寄情·叁(数量:2)'),
            (0.67, 0.70, '击败1次神秘妖怪后显示该妖怪的发现地点'),
        ]
        task = self._task(texts)
        rows, conclusive, locked = task._parse_clue_rows()
        self.assertTrue(conclusive)
        self.assertFalse(locked)
        self.assertEqual(rows[0]['type'], '秘闻')

    def test_wanted_remaining_from_progress_and_title(self):
        """剩余数：进度 分母−分子；进度缺读退标题「击败N个」；都缺返回 None。"""
        task = self._task([(0.702, 0.299, '0/6')])
        self.assertEqual(task._wanted_remaining(), 6)
        task = self._task([(0.702, 0.299, '2/6')])
        self.assertEqual(task._wanted_remaining(), 4)
        task = self._task([(0.611, 0.249, '悬赏目标：击败6个妖狐')])
        self.assertEqual(task._wanted_remaining(), 6)
        task = self._task([])   # 协作卡标题无数量：两处都读不到不瞎猜
        self.assertIsNone(task._wanted_remaining())

    def test_completed_personal_goal_skips_routes_while_friend_still_has_targets(self):
        from unittest.mock import Mock

        task = self._task([(0.57, 0.25, '自己击败河童'), (0.70, 0.30, '12/12'),
                           (0.57, 0.42, '好友击败鲤鱼精'), (0.70, 0.47, '0/8')])
        task._restore_list_page = Mock(return_value=True)
        task._open_card_detail = Mock(side_effect=[True, False, False, False])
        task._close_detail_or_back = Mock(return_value=True)
        task._parse_clue_rows = Mock(side_effect=AssertionError('个人目标已完成，不应查找挑战路线'))
        task._turn_list_page = Mock(return_value=None)
        task.Back_Home = Mock(return_value=True)

        self.assertTrue(task.wanted_battle())
        task._close_detail_or_back.assert_called_once_with()
        self.assertEqual([call.args[0] for call in task._open_card_detail.call_args_list], [1, 2, 3, 4])

    def test_present_world_detail_fallback_skips_without_warning(self):
        """列表预检漏检、点进详情后线索区只有「需前往现世消灭」→ 按现世悬赏
        info 跳过，不再报「页面异常」告警（16:57 现世妖怪卡事故）。"""
        from unittest.mock import Mock

        task = self._task([(0.66, 0.79, '需前往现世消灭')])
        task._restore_list_page = Mock(return_value=True)
        task._claim_ready = Mock(return_value=True)
        task._card_is_sealed = Mock(return_value=False)
        task._present_world_precheck = Mock(return_value=False)
        task._locked_mystery_precheck = Mock(return_value=False)
        task._open_card_detail = Mock(side_effect=[True, False, False, False])
        task._wanted_remaining = Mock(return_value=2)
        task._parse_clue_rows = Mock(return_value=([], False, False))
        task._close_detail_or_back = Mock(return_value=True)
        task._turn_list_page = Mock(return_value=None)
        task.Back_Home = Mock(return_value=True)
        task.sleep = lambda *a, **k: None
        task.warnings = []
        task.log_warning = lambda msg, **kw: task.warnings.append(msg)
        task.infos = []
        task.log_info = lambda msg, **kw: task.infos.append(msg)

        self.assertTrue(task.wanted_battle())
        self.assertTrue(any('现世悬赏' in m for m in task.infos))
        self.assertEqual(task.warnings, [])


@_requires_ok
class ListLockedMysteryPrecheckTest(unittest.TestCase):
    """列表级未解锁神秘妖怪预判：描述=线索 + 进度 0/N 双条件（进度 0 时详情必无
    地点/推荐行，实机 18:33 帧几何）；进度≥1 或读不到不预判（fail-open 点进兜底）。"""

    SLOT = (0.07, 0.30, 0.28, 0.50)

    def _task(self, texts):
        class FakeWanted(FakePrimitives, WantedQuestsTask):
            frame = None

        task = FakeWanted()
        task.frame = FakeFrame()
        task.texts = list(texts)
        return task

    def test_locked_mystery_skipped_at_list(self):
        """线索描述 + 进度 0/6 → True，列表级跳过不点进（实机 18:33 帧位置）。"""
        task = self._task([
            (0.19, 0.645, '线索：锤/钉耙/剑'),
            (0.19, 0.674, '0/6'),
        ])
        self.assertTrue(task._locked_mystery_precheck(self.SLOT))

    def test_unlocked_mystery_progress_positive_not_precheck(self):
        """线索描述但进度 2/6（已解锁，可能带推荐秘闻）→ False 照常点进。"""
        task = self._task([
            (0.19, 0.645, '线索：锤/钉耙/剑'),
            (0.19, 0.674, '2/6'),
        ])
        self.assertFalse(task._locked_mystery_precheck(self.SLOT))

    def test_normal_card_not_precheck(self):
        """普通卡描述「击败N个X」+ 进度 0/1 → False 照常点进（碎片行）。"""
        task = self._task([
            (0.399, 0.645, '击败1个青蛙瓷器'),
            (0.399, 0.673, '0/1'),
        ])
        self.assertFalse(task._locked_mystery_precheck((0.31, 0.30, 0.49, 0.60)))

    def test_unreadable_progress_fails_open(self):
        """线索描述但进度读不到 → False 不预判（点进详情走单帧识别兜底）。"""
        task = self._task([(0.19, 0.645, '线索：锤/钉耙/剑')])
        self.assertFalse(task._locked_mystery_precheck(self.SLOT))

    def test_present_world_skipped_at_list(self):
        """卡左缘竖排标签「现世妖怪」→ True，列表级直接跳过不开详情
        （实机 15:55 帧位置：标签从 slot[0] 起向右 ≤0.045）。"""
        task = self._task([(0.113, 0.30, '现世妖怪')])
        self.assertTrue(task._present_world_precheck(self.SLOT))

    def test_normal_tag_not_present_world(self):
        """普通/协作卡标签（高级食材等）不含「现世妖怪」→ False 照常点进。"""
        task = self._task([(0.113, 0.30, '高级食材')])
        self.assertFalse(task._present_world_precheck(self.SLOT))


@_requires_ok
class WantedPageEntryTest(unittest.TestCase):
    """悬赏入口点击（任务开始与战斗后重进共用 wanted_page）：困28点怪同款
    「点击→2秒确认窗→被吞补点一次」口径；模板不在时直接落标题判据。"""

    ENTRY = (0.20, 0.35, 'Wanted')
    TITLE = (0.50, 0.09, '悬赏封印')

    def _task(self, texts=(), features=()):
        class FakeWanted(FakePrimitives, WantedQuestsTask):
            frame = None

        task = FakeWanted()
        task.frame = FakeFrame()
        task.texts = list(texts)
        task.features = list(features)
        task.warnings = []
        task.log_warning = lambda msg, **kw: task.warnings.append(msg)
        task.infos = []
        task.log_info = lambda msg, **kw: task.infos.append(msg)
        return task

    def test_first_click_enters(self):
        """首点生效（标题出现）→ True，入口只点一次。"""
        task = self._task(features=[self.ENTRY])

        def on_click(kind, key):
            if kind == 'feature' and key == 'Wanted':
                task.texts.append(self.TITLE)

        task.on_click = on_click
        self.assertTrue(task.wanted_page())
        self.assertEqual([c for c in task.clicks if c[0] == 'feature'],
                         [('feature', 'Wanted')])
        self.assertNotIn('补点', ' '.join(task.infos))

    def test_swallowed_first_click_reclicks(self):
        """首点被吞（按钮仍在、标题不出）→ 补点一次生效，仍 True。"""
        task = self._task(features=[self.ENTRY])
        state = {'n': 0}

        def on_click(kind, key):
            if kind == 'feature' and key == 'Wanted':
                state['n'] += 1
                if state['n'] >= 2:   # 首点被吞：第二次才进入
                    task.texts.append(self.TITLE)

        task.on_click = on_click
        self.assertTrue(task.wanted_page())
        self.assertEqual([c for c in task.clicks if c[0] == 'feature'],
                         [('feature', 'Wanted'), ('feature', 'Wanted')])
        self.assertTrue(any('补点' in s for s in task.infos))

    def test_already_on_list_page(self):
        """模板不在但标题已在（落点异常落在列表页）→ 不点击直接 True。"""
        task = self._task(texts=[self.TITLE])
        self.assertTrue(task.wanted_page())
        self.assertEqual(task.clicks, [])

    def test_no_entry_no_title_fails(self):
        """模板与标题都没有（主页落点异常）→ False + 告警取证。"""
        task = self._task()
        self.assertFalse(task.wanted_page())
        self.assertTrue(any('找不到悬赏封印列表页' in w for w in task.warnings))


@_requires_ok
class SecretRecommendedBattleTest(unittest.TestCase):
    """秘闻推荐流程：验页/连打/退出与各失败分支。"""

    PICK = {'type': '秘闻', 'name': '烽火寄情·叁(数量:2)', 'qty': 2,
            'recommended': True, 'y': 0.419, 'confidence': 0.99}

    def _task(self, remaining=6, find_finish_results=(1, 1, 1), stamina=False,
              post_battle_landing='dungeon', post_challenge='prep', ready_needs_two_clicks=False,
              ready_stuck=False):
        """战斗链桩状态机：挑战→准备页（准备出现）→准备→战斗（准备消失）→
        结算后回副本页（挑战回现）或直接回准备页（post_battle_landing）。
        post_challenge：点「挑战」后的落页（prep/dungeon/void 分支覆盖）；
        ready_needs_two_clicks：首次点「准备」未生效需补点（补点路径）；
        ready_stuck：「准备」点击始终无响应=准备页卡死分支。"""
        class FakeWanted(FakePrepDrum, FakePrimitives, WantedQuestsTask):
            frame = None

        task = FakeWanted()
        task.config = {"BattleTime": 300, "Secret Team Name": ""}
        task.texts = [(0.862, 0.420, '前往'), (0.872, 0.872, '挑战x3'),
                      (0.863, 0.820, '挑战')]
        task.trigger_count = 1
        task._wanted_remaining = lambda: remaining
        task.find_finish_inputs = []
        task.order = []
        results = list(find_finish_results)

        def fake_find_finish(bt, *, secret):
            task.find_finish_inputs.append((bt, secret))
            task.texts = [t for t in task.texts if t[2] != '自动']
            if '补点' in task.order:
                task.order.remove('补点')   # 新场次补点标记复位
            names = [t[2] for t in task.texts]
            if post_battle_landing == 'none':
                pass   # 战后两页都不在（落点异常）
            elif post_battle_landing == 'dungeon':
                if '挑战' not in names:
                    task.texts.append((0.863, 0.820, '挑战'))
            elif '准备' not in names:
                task.texts.append((0.918, 0.815, '准备'))
            return results.pop(0) if results else 1

        task.Find_finish = fake_find_finish
        task.change_auto = lambda: task.change_auto_calls.append(1)
        task.change_auto_calls = []
        task.click_green = lambda: task.click_green_calls.append(1)
        task.click_green_calls = []
        task.exit_calls = []
        task._exit_secret_page = lambda on_prep=False: task.exit_calls.append(on_prep) or True
        task.close_page_calls = []
        task.close_target_page = lambda: task.close_page_calls.append(1) or True
        task.quit_calls = []
        task._stamina_quit = lambda what: task.quit_calls.append(what)
        task._stamina_recent = lambda: stamina
        task.warnings = []
        task.log_warning = lambda msg, **kw: task.warnings.append(msg)
        task.infos = []
        task.log_info = lambda msg, **kw: task.infos.append(msg)

        def on_click(kind, key):
            names = [t[2] for t in task.texts]
            team = str(task.config.get("Secret Team Name") or "").strip()
            if key == '前往' and '烽火寄情' not in names:
                task.texts.append((0.497, 0.110, '烽火寄情'))
                task.texts = [t for t in task.texts if t[2] != '挑战x3']   # 清掉列表页残留角标
                task.texts.append((0.873, 0.873, 'x3'))   # 每场体力消耗
            elif key == '挑战':   # 副本页 → 按落页参数迁移
                task.texts = [t for t in task.texts if t[2] not in ('挑战', '挑战x3')]
                if post_challenge == 'prep':
                    task.texts.append((0.918, 0.815, '准备'))
                    task.texts.append((0.047, 0.947, '预设'))
                elif post_challenge == 'dungeon':
                    task.texts.append((0.863, 0.820, '挑战'))
                # 'void'：两页都不在（加载转场/异常态）
            elif key == (0.047, 0.95):   # 预设入口 → 面板打开（入口可能仍可见，状态以「出战」为判据）
                task.texts = [t for t in task.texts if t[2] != '预设']
                task.texts.append((0.332, 0.925, '出战'))
                if team:
                    task.texts.append((0.218, 0.338, team))
                grp = str(task.config.get("Secret Group Name") or "").strip()
                if grp:
                    task.texts.append((0.078, 0.370, grp))   # 面板分组列（组列 x≈0.078）
            elif key == '出战':   # 面板关闭（无提示），按「出战」消失判收
                grp = str(task.config.get("Secret Group Name") or "").strip()
                task.texts = [t for t in task.texts if t[2] not in ('出战', team, grp)]
                task.texts.append((0.047, 0.947, '预设'))
                task.order.append('panel')
            elif key == '准备':   # 准备页 → 战斗开始（ready_needs_two_clicks 首点未生效）
                if ready_stuck:
                    return   # 准备页卡死：点击始终无响应
                if ready_needs_two_clicks and '补点' not in task.order:
                    task.order.append('补点')
                    return
                task.texts = [t for t in task.texts if t[2] != '准备']
                task.texts.append((0.05, 0.92, '自动'))
        task.on_click = on_click
        return task

    def test_full_runs_three_fights(self):
        """剩余 6 只 × 数量 2 → 3 场全打：挑战→准备各 3 次、首场 change_auto、收尾退出。"""
        task = self._task()
        res = task._secret_recommended_battle(dict(self.PICK))
        self.assertIs(res, True)
        self.assertEqual([c for c in task.clicks if c[0] == 'box'].count(('box', '前往')), 1)
        self.assertEqual([c for c in task.clicks if c[0] == 'box'].count(('box', '挑战')), 3)
        self.assertEqual([c for c in task.clicks if c[0] == 'box'].count(('box', '准备')), 3)
        self.assertEqual(task.find_finish_inputs, [(300, True)] * 3)
        self.assertEqual(task.change_auto_calls, [1])      # 任务首场才检测自动
        self.assertEqual(len(task.click_green_calls), 2)   # 后续场点绿标
        self.assertEqual(task.trigger_count, 4)
        self.assertEqual(len(task.exit_calls), 1)
        self.assertFalse(task.exit_calls[0])               # 战后回副本页：退出不走准备页返回

    def test_post_battle_lands_on_prep_continues(self):
        """战后直接落回准备页（不经副本页）：后续场不再点挑战、直接点准备续打。"""
        task = self._task(post_battle_landing='ready')
        res = task._secret_recommended_battle(dict(self.PICK))
        self.assertIs(res, True)
        self.assertEqual([c for c in task.clicks if c[0] == 'box'].count(('box', '挑战')), 1)
        self.assertEqual([c for c in task.clicks if c[0] == 'box'].count(('box', '准备')), 3)
        self.assertEqual(len(task.find_finish_inputs), 3)
        self.assertTrue(task.exit_calls[0])                # 停在准备页：退出先点返回箭头

    def test_already_settled_skips_ready_auto_and_marking(self):
        for trigger_count in (1, 2):
            with self.subTest(trigger_count=trigger_count):
                task = self._task(remaining=2, post_challenge='void')
                task.trigger_count = trigger_count
                task.features = [(0.30, 0.20, 'Battle_Success')]
                self.assertTrue(task._secret_recommended_battle(dict(self.PICK)))
                self.assertEqual(len(task.find_finish_inputs), 1)
                self.assertNotIn(('box', '准备'), task.clicks)
                self.assertEqual(task.change_auto_calls, [])
                self.assertEqual(task.click_green_calls, [])

    def test_final_landing_none_blind_clicks_prep_back(self):
        """战后落点异常（副本页/准备页都不在）：先补一拍准备页返回盲点再走兜底退出，退出仍按非准备页口径。"""
        task = self._task(post_battle_landing='none')
        res = task._secret_recommended_battle(dict(self.PICK))
        self.assertIs(res, True)
        self.assertIn(('rel', PREP_BACK_CENTER), task.clicks)   # PREP_BACK_RECT 盲点
        self.assertEqual(len(task.exit_calls), 1)
        self.assertFalse(task.exit_calls[0])

    def test_stamina_cost_does_not_limit_bounty_fights(self):
        from unittest.mock import Mock

        for remaining, fights in ((12, 4), (3, 1), (None, 0)):
            with self.subTest(remaining=remaining):
                task = self._task()
                task._wanted_remaining = Mock(side_effect=AssertionError('进度已在开卡时读取'))
                result = task._secret_recommended_battle(dict(self.PICK, qty=3), remaining=remaining)
                self.assertIs(result, True if fights else None)
                self.assertEqual(task.clicks.count(('box', '挑战')), fights)
                self.assertEqual(len(task.find_finish_inputs), fights)
                task._wanted_remaining.assert_not_called()

    def test_go_click_never_enters_returns_none(self):
        """3 次「前往」都不见副本标题 → 关详情跳卡（None），不再有挑战点击。"""
        class FakeWanted(FakePrimitives, WantedQuestsTask):
            frame = None

        task = FakeWanted()
        task.config = {"BattleTime": 300}
        task.texts = [(0.862, 0.420, '前往')]   # on_click 缺省：标题永不出现
        task.trigger_count = 1
        task._wanted_remaining = lambda: 6
        task.Find_finish = self.fail
        task.change_auto = lambda: None
        task.close_page_calls = []
        task.close_target_page = lambda: task.close_page_calls.append(1) or True
        task.warnings = []
        task.log_warning = lambda msg, **kw: task.warnings.append(msg)
        res = task._secret_recommended_battle(dict(self.PICK))
        self.assertIsNone(res)
        self.assertEqual([c for c in task.clicks if c[0] == 'box'].count(('box', '前往')), 3)
        self.assertEqual(len(task.close_page_calls), 1)
        self.assertNotIn(('box', '挑战'), task.clicks)

    def test_battle_fail_abandons_card_to_list(self):
        """中途战败（Find_finish=2）→ 判定当前阵容打不过：等战后落地（副本页）
        退出回列表跳卡（None），不重试该卡也不结束任务。"""
        task = self._task(find_finish_results=(1, 2))
        res = task._secret_recommended_battle(dict(self.PICK))
        self.assertIsNone(res)
        self.assertEqual(len(task.find_finish_inputs), 2)
        self.assertEqual(task.exit_calls, [False])   # 副本页落地，on_prep=False

    def test_battle_fail_on_prep_page_exits_via_back(self):
        """战败后直接落回准备页（on_prep）→ 先点返回箭头再走退出链。"""
        task = self._task(find_finish_results=(1, 2), post_battle_landing='ready')
        res = task._secret_recommended_battle(dict(self.PICK))
        self.assertIsNone(res)
        self.assertEqual(task.exit_calls, [True])

    def test_battle_timeout_still_fails_task(self):
        """战斗超时（Find_finish=3）→ 落点不可控不弃卡，保持任务失败收尾口径。"""
        task = self._task(find_finish_results=(3,))
        res = task._secret_recommended_battle(dict(self.PICK))
        self.assertIs(res, False)
        self.assertEqual(task.exit_calls, [])

    def test_page_lost_after_battle_accepts_partial(self):
        """战后既无「挑战」也无「准备」（落点异常）→ 接受已打场次（1 场）走兜底退出。"""
        from unittest.mock import Mock

        task = self._task()
        task._secret_wait_next_round = Mock(wraps=task._secret_wait_next_round)

        def fake_find(bt, *, secret):
            task.find_finish_inputs.append((bt, secret))
            # 战后两页都不回（异常落点）：不恢复挑战也不恢复准备
            return 1

        task.Find_finish = fake_find
        res = task._secret_recommended_battle(dict(self.PICK))
        self.assertIs(res, True)
        self.assertEqual(len(task.find_finish_inputs), 1)
        self.assertEqual(len(task.exit_calls), 1)
        task._secret_wait_next_round.assert_called_once_with('烽火寄情')
        self.assertTrue(any('剩余场次取消' in w for w in task.warnings))

    def test_stamina_gate_quits_before_first_fight(self):
        """体力门禁触发：0 场开打，退副本页后返回 'stamina' 交外层收工。"""
        task = self._task(stamina=True)
        res = task._secret_recommended_battle(dict(self.PICK))
        self.assertEqual(res, 'stamina')
        self.assertNotIn(('box', '挑战'), task.clicks)
        self.assertEqual(task.quit_calls, ['悬赏秘闻推荐'])
        self.assertEqual(len(task.exit_calls), 1)

    def test_stamina_gate_during_challenge_keeps_completed_fights(self):
        task = self._task(find_finish_results=(1, 3))
        task._stamina_recent = lambda: len(task.find_finish_inputs) == 2
        self.assertEqual(task._secret_recommended_battle(dict(self.PICK)), 'stamina')
        self.assertEqual(task.trigger_count, 2)  # 从第 1 场起，只成功结算了 1 场。
        self.assertEqual(task.quit_calls, ['悬赏秘闻推荐'])
        self.assertEqual(task.exit_calls, [False])

    def test_personal_target_complete_skips_secret_entry(self):
        task = self._task(remaining=0)
        self.assertIsNone(task._secret_recommended_battle(dict(self.PICK)))
        self.assertEqual(len(task.close_page_calls), 1)
        self.assertEqual(task.clicks, [])

    def test_unreadable_remaining_skips_card(self):
        """剩余数读不到（协作卡等）：不瞎算场次，关详情跳卡。"""
        task = self._task(remaining=None)
        res = task._secret_recommended_battle(dict(self.PICK))
        self.assertIsNone(res)
        self.assertEqual(len(task.close_page_calls), 1)
        self.assertNotIn(('box', '挑战'), task.clicks)

    def _task_with_souls(self, apply_result=True, team="秘闻队", preset=True):
        """在基础桩上挂御魂应用桩：apply_calls 记参数，order 记「应用/换面板/开打」时间线。"""
        task = self._task()
        task.config["Secret Team Name"] = team
        task.config["Preset Enable"] = preset
        task.apply_calls = []
        orig_find = task.Find_finish

        def fake_find(bt, *, secret):
            task.order.append('fight')
            return orig_find(bt, secret=secret)

        task.Find_finish = fake_find

        def fake_apply(name, dungeon, group=""):
            task.apply_calls.append((name, dungeon, group))
            task.order.append('apply')
            return apply_result

        task._apply_souls_from_secret_page = fake_apply
        return task

    def test_souls_applied_in_dungeon_before_first_fight(self):
        """进副本先在页内式神录套御魂，随后每场准备页预设面板换式神再点准备开打。"""
        task = self._task_with_souls(True)
        res = task._secret_recommended_battle(dict(self.PICK))
        self.assertIs(res, True)
        self.assertEqual(task.apply_calls, [('秘闻队', '烽火寄情', '')])
        self.assertEqual(task.order, ['apply', 'panel', 'fight', 'panel', 'fight', 'panel', 'fight'])
        clicks = [c for c in task.clicks if c[0] == 'box']
        self.assertEqual(clicks.count(('box', '挑战')), 3)
        self.assertEqual(clicks.count(('box', '准备')), 3)
        self.assertEqual(clicks.count(('box', '秘闻队')), 3)   # 面板选卡
        ocr_clicks = [c for c in task.clicks if c[0] == 'ocr']
        self.assertEqual(ocr_clicks.count(('ocr', '出战')), 3)  # 出战关面板（wait_click_ocr 链路）

    def test_prep_panel_fail_ends_task_before_fights(self):
        """准备页预设面板换队失败 → 失败即败，零战斗（挑战已点、未进战）。"""
        task = self._task_with_souls(True)
        task.prep_panel_swap = lambda name, group="": False
        res = task._secret_recommended_battle(dict(self.PICK))
        self.assertIs(res, False)
        self.assertEqual(task.order, ['apply'])
        self.assertEqual(task.find_finish_inputs, [])
        ocr_clicks = [c for c in task.clicks if c[0] == 'ocr']
        self.assertEqual(ocr_clicks.count(('ocr', '出战')), 0)

    def test_souls_apply_fail_ends_task_before_fights(self):
        """页内套御魂失败（入口/页签/找不到队伍）→ 失败即败，零战斗。"""
        task = self._task_with_souls(False)
        res = task._secret_recommended_battle(dict(self.PICK))
        self.assertIs(res, False)
        self.assertEqual(task.order, ['apply'])   # 尝试了应用但失败
        self.assertNotIn(('box', '挑战'), task.clicks)

    def test_souls_applied_but_nav_lost_skips_card(self):
        """御魂已应用但回不到副本页 → 跳过该卡（None），不硬打。"""
        task = self._task_with_souls(None)
        res = task._secret_recommended_battle(dict(self.PICK))
        self.assertIsNone(res)
        self.assertEqual(task.order, ['apply'])   # 应用成功，导航回副本失败
        self.assertNotIn(('box', '挑战'), task.clicks)

    def test_secret_group_name_passed_to_souls(self):
        """「秘闻队伍分组名」随套御魂一起下发（分组显式定位，不自动跨组）。"""
        task = self._task_with_souls(True)
        task.config["Secret Group Name"] = "分组2"
        res = task._secret_recommended_battle(dict(self.PICK))
        self.assertIs(res, True)
        self.assertIn(('秘闻队', '烽火寄情', '分组2'), task.apply_calls)

    def test_ready_needs_reclick_then_fights(self):
        """首点「准备」未生效 → 补点一次成功：两准备点击、正常连打（补点路径）。"""
        task = self._task(ready_needs_two_clicks=True)
        res = task._secret_recommended_battle(dict(self.PICK))
        self.assertIs(res, True)
        clicks = [c for c in task.clicks if c[0] == 'box']
        self.assertEqual(clicks.count(('box', '准备')), 6)   # 3 场 × (首点+补点)
        self.assertEqual(len(task.find_finish_inputs), 3)

    def test_challenge_click_ignored_breaks_partial(self):
        """点「挑战」仍在副本页（点击未生效）→ 取消剩余场次（战斗未开始）。"""
        task = self._task(post_challenge='dungeon')
        res = task._secret_recommended_battle(dict(self.PICK))
        self.assertIs(res, True)
        self.assertEqual(task.find_finish_inputs, [])
        self.assertEqual(len(task.exit_calls), 1)
        self.assertTrue(any('未能进入战斗' in w for w in task.warnings))

    def test_void_transition_treated_as_in_battle(self):
        """副本页/准备页都不在（加载转场）→ 按已进战交 Find_finish 接管不弃场。"""
        task = self._task(post_challenge='void')
        res = task._secret_recommended_battle(dict(self.PICK))
        self.assertIs(res, True)
        self.assertEqual(len(task.find_finish_inputs), 3)
        self.assertTrue(any('按已进战处理' in m for m in task.infos))

    def test_ready_stuck_backs_off_and_exits(self):
        """补点后「准备」仍在（准备页卡死）→ 退回副本页取消剩余场次并正常退出。"""
        task = self._task(ready_stuck=True)
        res = task._secret_recommended_battle(dict(self.PICK))
        self.assertIs(res, True)
        self.assertEqual(task.find_finish_inputs, [])   # 未开打：无弃场代价
        self.assertEqual(task.exit_calls, [True])       # 从准备页盲点箭头退出（on_prep）
        self.assertTrue(any('准备页未响应' in w for w in task.warnings))

    def _race_after_one_fight(self, outcome):
        task = self._task()
        task.count = 2
        task.frame = FakeFrame()
        title = '悬赏目标：击败6个妖狐'
        task.texts.append((0.6, 0.25, title))
        task._wanted_remaining = Mock(side_effect=[6, 0 if outcome == 'complete' else 2])
        original_finish = task.Find_finish

        def finish(bt, *, secret):
            result = original_finish(bt, secret=secret)
            if len(task.find_finish_inputs) == 1:
                task.texts = [(0.13, 0.06, '秘闻副本'), (0.39, 0.48, '未通关'), (0.86, 0.82, '挑战')]
            return result

        def open_detail(index, slot):
            self.assertEqual((index, slot), (2, task.CARD_ROWS[2]))
            current_title = '悬赏目标：击败6个骨女' if outcome == 'other_card' else title
            task.texts = [(0.6, 0.25, current_title), (0.52, 0.42, '秘闻'), (0.65, 0.42, '烽火寄情·贰(数量:2)'),
                          (0.89, 0.385, '推荐'), (0.86, 0.42, '前往'), (0.52, 0.63, '秘闻'),
                          (0.65, 0.63, '烽火寄情·叁（数量：2）'), (0.86, 0.63, '前往')]
            if outcome != 'unrecommended':
                task.texts.append((0.89, 0.595, '推荐'))
            return True

        def back_to_wanted(*, claim):
            self.assertFalse(claim)
            task.texts = [(0.4, 0.57, '领取')] if outcome == 'claimable' else []
            task.features = [(0.4, 0.57, 'Wanted_Sealed')] if outcome == 'sealed' else []
            return True

        original_click = task.on_click

        def click(kind, key):
            if key == '前往':
                task.texts = [(0.497, 0.110, '烽火寄情'), (0.863, 0.820, '挑战')]
            elif kind == 'rel' and any(text == '未通关' for _, _, text in task.texts):
                self.assertAlmostEqual(key[0], 0.0355, delta=0.003)
                task.texts = [(0.13, 0.06, '秘闻副本'), (0.93, 0.88, '进入')]
            else:
                original_click(kind, key)

        task.Find_finish = finish
        task.on_click = click
        task.click_box = Mock(wraps=task.click_box)
        task._open_card_detail = Mock(side_effect=open_detail)
        task._back_to_wanted = Mock(side_effect=back_to_wanted)
        task._claim_ready = Mock(return_value=True)
        return task

    def test_race_reopens_same_bounty_and_reads_moved_recommended_row(self):
        task = self._race_after_one_fight('resume')
        self.assertTrue(task._secret_recommended_battle(self.PICK))
        self.assertEqual(task.find_finish_inputs, [(300, True)] * 2)
        go = [call.args[0] for call in task.click_box.call_args_list if call.args[0].name == '前往']
        self.assertEqual([round((hit.y + hit.height / 2) / 1080, 2) for hit in go], [0.42, 0.63])
        task._open_card_detail.assert_called_once()

    def test_race_stops_before_a_different_bounty_or_unrecommended_layer(self):
        for outcome in ('other_card', 'unrecommended'):
            with self.subTest(outcome=outcome):
                task = self._race_after_one_fight(outcome)
                self.assertFalse(task._secret_recommended_battle(self.PICK))
                self.assertEqual(task.find_finish_inputs, [(300, True)])
                self.assertEqual(task.clicks.count(('box', '前往')), 1)
                self.assertEqual(task.clicks.count(('box', '挑战')), 1)

    def test_race_stops_cleanly_when_current_bounty_is_done(self):
        for outcome in ('sealed', 'claimable', 'complete'):
            with self.subTest(outcome=outcome):
                task = self._race_after_one_fight(outcome)
                self.assertTrue(task._secret_recommended_battle(self.PICK))
                self.assertEqual(task.find_finish_inputs, [(300, True)])
                self.assertEqual(task.clicks.count(('box', '挑战')), 1)
                self.assertEqual(task._open_card_detail.call_count, int(outcome == 'complete'))
                self.assertEqual(task._claim_ready.call_count, int(outcome == 'claimable'))

    def test_layer_table_accepts_single_first_floor_status_and_cleared_rows(self):
        from src.tasks.secret_realm import is_race_layer_table

        task = self._task()
        task.frame = FakeFrame()
        for statuses, expected in ((['未通关'], True), (['全部通关'], True), (['00:23', '00:54'], True),
                                   (['00:23'], False), (['挑战'], False)):
            with self.subTest(statuses=statuses):
                task.texts = [(0.13, 0.06, '秘闻副本')] + [(0.38, 0.30, text) for text in statuses]
                self.assertEqual(is_race_layer_table(task), expected)


class SecretLandingFramesTest(VisionFrameTest):
    def test_stop_uses_independent_capture_while_executor_holds_dungeon_details(self):
        from src.tasks.wanted_stop import wanted_return_action

        task = self.task(WantedQuestsTask)
        for page, expected in (('315', 'settle'), ('319', 'race_back'), ('34', 'back')):
            with self.subTest(frame=page):
                self.set_frame(page)
                snapshot = self.executor.frame
                self.set_frame('318')
                action, _ = wanted_return_action(task, snapshot)
                self.assertEqual(action, expected)

    def test_race_rank_normal_details_and_layer_table_have_distinct_actions(self):
        from src.tasks.secret_realm import is_race_layer_table

        task = self.task(WantedQuestsTask)
        task.wait_until = lambda condition, **_: condition()
        for page, landing in (('315', None), ('318', 'dungeon'), ('319', 'race'), ('34', None), ('34e', 'race')):
            with self.subTest(frame=page):
                self.set_frame(page)
                self.assertEqual(task._secret_rank_visible(), page == '315')
                self.assertEqual(bool(task._secret_challenge_button('红叶的羁绊')), page == '318')
                self.assertEqual(is_race_layer_table(task), landing == 'race')
                self.assertEqual(task._secret_wait_next_round('红叶的羁绊'), landing)

    def test_race_result_closes_once_and_table_back_requires_hub_enter_button(self):
        from src.tasks.secret_realm import leave_race_layer_table, RACE_BACK_RECT

        task = self.task(WantedQuestsTask)
        self.set_frame('315')
        self.assertEqual(task.secret_battle_entry_state(), 'settled')
        self.assertFalse(task._settlement_page(read_time=True, read_tip=True))
        task.click_rect_random = Mock(side_effect=lambda *_, **__: self.set_frame('319'))

        def poll(check, **_):
            for _ in range(6):
                self.executor.frame = self.executor.frame.copy()
                if result := check():
                    return result

        task.wait_until = poll
        with patch('src.tasks.mixins.battle_settlement.time') as timing:
            timing.monotonic.side_effect = range(0, 100, 4)
            self.assertEqual(task.Find_finish(300, secret=True), 1)
        task.click_rect_random.assert_called_once_with(task._SECRET_RANK_TAP_RECT, after_sleep=0.65)
        task.wait_until = lambda check, **_: check()
        for next_page in ('319', '34'):
            with self.subTest(frame=next_page):
                self.set_frame('319')
                task.click_rect_random = Mock(side_effect=lambda *_, **__: self.set_frame(next_page))
                self.assertEqual(leave_race_layer_table(task), next_page == '34')
                task.click_rect_random.assert_called_once_with(RACE_BACK_RECT, after_sleep=1)

    def test_normal_and_cooperative_bounty_titles_identify_the_card(self):
        task = self.task(WantedQuestsTask)
        for page, target in (('214', '悬赏目标:击败6个妖狐'), ('215', '悬赏目标:击败3个骨女'),
                             ('221', '自己击败唐纸伞妖'), ('298', '自己击败河童')):
            with self.subTest(frame=page):
                self.set_frame(page)
                self.assertEqual(task._personal_bounty_title(), target)

    def test_wait_for_lit_drum_before_following_next_round(self):
        task = self.task(WantedQuestsTask)
        task.click_box = self.fail
        states = []

        def replay(check, **_):
            for page in ('313', '314'):
                self.set_frame(page)
                state = check()
                states.append(state)
                if state:
                    return state

        task.wait_until = replay
        self.assertEqual(task._secret_wait_next_round('红叶的羁绊'), 'ready')
        self.assertEqual(states, [False, 'ready'])


@_requires_ok
class EmptyNameSkipSemanticsTest(unittest.TestCase):
    """换队空名语义：开关关/队伍名空 = 不换队；填名失败才失败。"""

    def _task(self, preset_enable, team_name=""):
        class FakeBattle(FakePrimitives, BaseBattleTask):
            frame = None

        task = FakeBattle()
        task.config = {"Preset Enable": preset_enable, "Team Name": team_name}
        return task

    def test_preset_swap_team_resolution(self):
        """B 类名称决策单源：关=None；开+空=None；开+名=名字。"""
        self.assertIsNone(self._task(False, "魂土队")._preset_swap_team())
        self.assertIsNone(self._task(True, "")._preset_swap_team())
        self.assertIsNone(self._task(True, "   ")._preset_swap_team())
        self.assertEqual(self._task(True, "魂土队")._preset_swap_team(), "魂土队")

    def test_apply_preset_souls_empty_name_skips(self):
        """A 类空名：info 跳过返回 True，不进式神录（不换队按当前御魂战斗）。"""
        task = self._task(True, "")
        task.soul_calls = []
        task._shikigami_apply_souls = lambda name, group="": task.soul_calls.append(name) or True
        self.assertTrue(task._apply_preset_souls())
        self.assertEqual(task.soul_calls, [])

    def test_apply_preset_souls_fail_after_named(self):
        """A 类填名应用失败：返回 False，调用方按失败收尾（失败即败口径不变）。"""
        task = self._task(True, "魂土队")
        task._shikigami_apply_souls = lambda name, group="": False
        self.assertFalse(task._apply_preset_souls())
        task2 = self._task(True, "魂土队")
        task2._shikigami_apply_souls = lambda name, group="": True
        self.assertTrue(task2._apply_preset_souls())

    def test_named_soul_preset_requires_return_to_courtyard(self):
        for applied, home in ((True, False), (False, True), (True, True), (False, False)):
            with self.subTest(applied=applied, home=home):
                task = self._task(True, "魂土队")
                task.features = [(0.5, 0.9, 'Home_Shikigami_Chronicles')]
                task.texts = [(0.28, 0.13, '预设')]   # 已在式神录页（入口 pre_check 直达）
                task._preset_tab_apply_souls = Mock(return_value=applied)
                task._home_visible = Mock(return_value=home)
                task.click_rect_random = Mock()
                task.in_home_and_back = Mock(return_value=home)
                self.assertEqual(task._apply_preset_souls(), applied and home)
                task._preset_tab_apply_souls.assert_called_once_with('魂土队', '')
                task.in_home_and_back.assert_called_once()

    def test_gameevents_switch_gates_panel_swap(self):
        """爬塔（默认开关开）：开关+空名双门经 _preset_swap_team 统一生效。"""
        class FakeEvents(FakePrimitives, GameEventsBattleTask):
            frame = None

        task = FakeEvents()
        task.config = {"Preset Enable": True, "Team Name": "爬塔队", "Group Name": ""}
        self.assertEqual(task._preset_swap_team(), "爬塔队")
        task.config["Preset Enable"] = False
        self.assertIsNone(task._preset_swap_team())
        task.config["Team Name"] = ""
        task.config["Preset Enable"] = True
        self.assertIsNone(task._preset_swap_team())

    def test_secret_preset_team_gate(self):
        """悬赏秘闻换队门控（开关+空名双门）：关=None；开+空=None；开+名=名字。"""
        class FakeWanted(FakePrimitives, WantedQuestsTask):
            frame = None

        task = FakeWanted()
        task.config = {"Preset Enable": False, "Secret Team Name": "秘闻队"}
        self.assertIsNone(task._secret_preset_team())
        task.config["Preset Enable"] = True
        task.config["Secret Team Name"] = "  "
        self.assertIsNone(task._secret_preset_team())
        task.config["Secret Team Name"] = "秘闻队"
        self.assertEqual(task._secret_preset_team(), "秘闻队")


@_requires_ok
class ShikigamiEntryConfirmTest(unittest.TestCase):
    """主页底栏进式神录：以「预设」页签确认到达——已在页不点、生效直达、
    模板失灵走 OCR 兜底、始终进不去按失败收尾（补点上限 2 次）。"""

    def _task(self):
        class FakeBattle(FakePrimitives, BaseBattleTask):
            frame = None

        task = FakeBattle()
        task.config = {"Preset Enable": True, "Team Name": "魂土队"}
        task.features = [(0.5, 0.9, 'Home_Shikigami_Chronicles')]
        task._preset_tab_apply_souls = Mock(return_value=True)
        task._home_visible = Mock(return_value=True)
        task.in_home_and_back = Mock(return_value=True)
        task.click_rect_random = Mock()
        return task

    def test_already_on_page_skips_click(self):
        task = self._task()
        task.texts = [(0.28, 0.13, '预设')]
        self.assertTrue(task._shikigami_apply_souls('魂土队'))
        self.assertEqual(task.clicks, [])

    def test_effective_click_confirms_once(self):
        task = self._task()

        def on_click(kind, key):
            if kind == 'feature':
                task.texts = [(0.28, 0.13, '预设')]   # 底栏点击生效 → 式神录页签条出现

        task.on_click = on_click
        with patch.object(navigation, 'time', _EntryClock()):
            self.assertTrue(task._shikigami_apply_souls('魂土队'))
        self.assertEqual(task.clicks, [('feature', 'Home_Shikigami_Chronicles')])

    def test_swallowed_click_retries_via_ocr_fallback(self):
        task = self._task()
        task.texts = [(0.5, 0.9, '式神')]   # 底栏图标模板失灵，OCR 兜底可找到入口

        def on_click(kind, key):
            if kind == 'feature':
                task.features = []           # 首点被吞且图标短暂不可见（转场动画）
            elif key == '式神':
                task.texts = [(0.28, 0.13, '预设')]

        task.on_click = on_click
        with patch.object(navigation, 'time', _EntryClock()), \
                 patch.object(navigation, 'random', Mock(uniform=lambda a, b: 0.01)):
            self.assertTrue(task._shikigami_apply_souls('魂土队'))
        self.assertEqual([k for k, _ in task.clicks], ['feature', 'ocr'])

    def test_entry_never_opens_fails_cleanly(self):
        task = self._task()
        with patch.object(navigation, 'time', _EntryClock(step=0.5)), \
                 patch.object(navigation, 'random', Mock(uniform=lambda a, b: 0.01)):
            self.assertFalse(task._shikigami_apply_souls('魂土队'))
        # 补点上限：底栏模板点击 ×2（模板持续命中，OCR 兜底不触发）
        self.assertEqual([k for k, _ in task.clicks], ['feature', 'feature'])


@_requires_ok
class ApplySoulsFromSecretPageTest(unittest.TestCase):
    """副本页内式神录套御魂本体直测：式神录入口→预设页签→搜索/应用→返回复验。
    桩的 str match 已对齐真实框架全等语义（test_team_hub.ocr）。"""

    def _task(self, preset_tab=True, team_found=True, back_lands_on_dungeon=True):
        class FakeWanted(FakePrimitives, WantedQuestsTask):
            frame = None

        task = FakeWanted()
        task.frame = FakeFrame()
        task.config = {"Secret Team Name": "秘闻队"}
        # 副本页：挑战 + 页内式神录入口 + 副本标题（返回复验锚点）
        task.texts = [(0.863, 0.820, '挑战'), (0.920, 0.643, '式神录'),
                      (0.497, 0.110, '烽火寄情')]
        # Back 模板故意留在场：证明返回链不依赖模板命中（盲点+复验；离线复测模板在
        # 式神录实可命中 0.937，审计复测已更正旧结论）
        task.features = [(0.03, 0.04, 'Back')]
        task.home_calls = []
        task.Back_Home = lambda: task.home_calls.append(1) or True
        task.wanted_page = lambda: True
        task._restore_list_page = lambda: True

        def on_click(kind, key):
            if key == '式神录':   # 进入页内式神录
                task.texts = [t for t in task.texts if t[2] != '式神录']
                if preset_tab:
                    task.texts.append((0.31, 0.14, '预设'))
                if team_found:
                    task.texts.append((0.55, 0.30, '秘闻队'))
            elif key == '预设':   # 预设页签 → 预设列表（顶部「队伍预设」标题=页面切换确认锚）
                task.texts = [t for t in task.texts if t[2] != '预设']
                task.texts.append((0.60, 0.13, '队伍预设'))
            elif isinstance(key, tuple) and key[0] == 0.775:   # 「应用御魂」图标 → 确认弹窗
                task.texts.append((0.58, 0.62, '确定'))
            elif key == '确定':
                task.texts = [t for t in task.texts if t[2] != '确定']
            elif isinstance(key, tuple) and abs(key[0] - SHIKI_BACK_CENTER[0]) < 0.01 \
                    and abs(key[1] - SHIKI_BACK_CENTER[1]) < 0.02:   # 式神录左上箭头盲点（SHIKIGAMI_BACK_RECT 中心）
                if back_lands_on_dungeon:
                    task.texts.append((0.920, 0.643, '式神录'))   # 回副本页
                else:
                    task.texts = [t for t in task.texts if t[2] != '烽火寄情']
        task.on_click = on_click
        return task

    def test_apply_success_back_on_dungeon(self):
        """入口→预设页签→找到队伍→应用御魂→返回键回副本页（标题复验通过）→ True。"""
        task = self._task()
        res = task._apply_souls_from_secret_page('秘闻队', '烽火寄情')
        self.assertIs(res, True)
        ocr_clicks = [c for c in task.clicks if c[0] == 'ocr']
        self.assertEqual(ocr_clicks.count(('ocr', '式神录')), 1)
        self.assertEqual(ocr_clicks.count(('ocr', '预设')), 1)
        self.assertEqual(ocr_clicks.count(('ocr', '确定')), 1)
        rel_clicks = [c for c in task.clicks if c[0] == 'rel']
        self.assertTrue(any(k[1][0] == 0.775 for k in rel_clicks))   # 应用御魂图标

    def test_preset_tab_missing_returns_false(self):
        """式神录里没有「预设」页签 → 补点两轮仍进不去预设列表 → 返回 False（配置类失败）。"""
        task = self._task(preset_tab=False)
        with patch.object(navigation, 'time', _EntryClock(step=0.5)), \
                 patch.object(navigation, 'random', Mock(uniform=lambda a, b: 0.01)):
            res = task._apply_souls_from_secret_page('秘闻队', '烽火寄情')
        self.assertIs(res, False)

    def test_team_not_found_returns_false(self):
        """预设列表搜不到队伍名 → False，不误点其他卡片。"""
        task = self._task(team_found=False)
        res = task._apply_souls_from_secret_page('秘闻队', '烽火寄情')
        self.assertIs(res, False)
        rel_clicks = [c for c in task.clicks if c[0] == 'rel']
        self.assertFalse(any(k[1][0] == 0.775 for k in rel_clicks))

    def test_back_lost_returns_none_via_wanted_reentry(self):
        """御魂已应用但返回后见不到副本标题 → Back_Home 重进回列表 → None（跳卡）。"""
        task = self._task(back_lands_on_dungeon=False)
        res = task._apply_souls_from_secret_page('秘闻队', '烽火寄情')
        self.assertIsNone(res)
        self.assertEqual(task.home_calls, [1])   # 走了 Back_Home 重进兜底


@_requires_ok
class PresetTabGroupSelectTest(unittest.TestCase):
    """式神录预设页签分组定位直测（分组名显式定位，删除跨分组自动搜索）。"""

    def _task(self, group="分组2"):
        class FakeBattle(FakePrimitives, BaseBattleTask):
            frame = None

        task = FakeBattle()
        task.frame = FakeFrame()
        # 「队伍预设」标题=预设页已开的确认锚，静态植入让入口确认直通
        texts = [(0.31, 0.14, '预设'), (0.60, 0.13, '队伍预设'), (0.55, 0.30, '秘闻队')]
        if group:
            # 分组列真实几何 BOX['Home_Shikigami_Group']=(0.85,0.10,0.98,0.90)，桩文本落框内
            texts.insert(1, (0.91, 0.40, group))
        task.texts = texts
        return task

    @staticmethod
    def _apply_icon_clicked(task):
        return any(k[0] == 'rel' and abs(k[1][0] - 0.775) < 0.005 for k in task.clicks)

    def test_group_located_then_team_found(self):
        """分组列先点「分组2」定位，再在卡片列找到队伍并点应用御魂图标。"""
        task = self._task()
        self.assertTrue(task._preset_tab_apply_souls('秘闻队', '分组2'))
        self.assertIn(('box', '分组2'), task.clicks)     # 分组列点击
        self.assertTrue(self._apply_icon_clicked(task))  # 应用御魂图标

    def test_group_exact_name_preferred_over_prefix(self):
        """分组列同时有「分组12」和「分组2」时点精确同名者，不误中排序更靠上的前缀相似项。"""
        task = self._task(group="")
        task.texts = [(0.31, 0.14, '预设'), (0.60, 0.13, '队伍预设'), (0.55, 0.30, '秘闻队'),
                      (0.91, 0.35, '分组12'), (0.91, 0.42, '分组2')]
        self.assertTrue(task._preset_tab_apply_souls('秘闻队', '分组2'))
        self.assertIn(('box', '分组2'), task.clicks)
        self.assertNotIn(('box', '分组12'), task.clicks)

    def test_group_missing_fails_without_apply(self):
        """分组列没有配置的分组名 → 即败返回 False，不碰应用御魂图标。"""
        task = self._task(group="")
        self.assertFalse(task._preset_tab_apply_souls('秘闻队', '不存在分组'))
        self.assertFalse(self._apply_icon_clicked(task))

    def test_empty_group_searches_current_view(self):
        """分组名留空：跳过分组定位，直接在当前分组列表里找队伍。"""
        task = self._task(group="")
        self.assertTrue(task._preset_tab_apply_souls('秘闻队'))
        self.assertFalse(any(k[0] == 'box' and k[1] == '分组2' for k in task.clicks))
        self.assertTrue(self._apply_icon_clicked(task))


@_requires_ok
class ColumnLocateScrollTest(unittest.TestCase):
    """分组列回顶+下翻定位（列会记住上次滚动位置：目标在视口上方时先回顶再下翻）。"""

    def _task(self):
        class FakeBattle(FakePrimitives, BaseBattleTask):
            frame = None

        task = FakeBattle()
        task.frame = FakeFrame()
        pages = {
            0: [(0.91, 0.20, '分组1'), (0.91, 0.40, '分组2'), (0.91, 0.60, '分组3')],
            1: [(0.91, 0.30, '分组5'), (0.91, 0.50, '分组6')],
        }
        state = {'page': 1, 'top': False}

        def on_swipe():
            # 首滑回顶并停住；此后下翻到底停住（真实列表的到顶/到底行为）
            if not state['top']:
                state.update(page=0, top=True)
            task.texts = pages[state['page']]
        task.on_swipe = on_swipe
        task.texts = pages[1]
        return task

    def test_rolls_to_top_then_scans(self):
        """列停在底屏、目标「分组3」在视口上方：先回顶再扫到，不误中底屏内容。"""
        task = self._task()
        hit = task._locate_in_column('分组3', (0.85, 0.10, 0.98, 0.90))
        self.assertIsNotNone(hit)
        self.assertEqual(hit.name, '分组3')

    def test_stays_on_group_found_while_scrolling_up(self):
        task = self._task()
        pages = iter([[(0.91, 0.30, '分组3')], [(0.91, 0.30, '分组5')]])
        reads = []
        original_ocr = task.ocr

        def read(**kwargs):
            reads.append(task.swipes)
            return original_ocr(**kwargs)

        task.ocr = read
        task.on_swipe = lambda: setattr(task, 'texts', next(pages, []))
        hit = task._locate_in_column('分组3', (0.85, 0.10, 0.98, 0.90))
        self.assertEqual(hit.name, '分组3')
        self.assertEqual(task.swipes, 1)
        self.assertEqual(reads, [0, 1])

    def test_bottom_without_hit_returns_none(self):
        """回顶+逐屏下翻到底仍无「分组9」：返回 None 不死循环。"""
        task = self._task()
        self.assertIsNone(task._locate_in_column('分组9', (0.85, 0.10, 0.98, 0.90)))

    def test_visible_first_scan_skips_rolling(self):
        """目标就在当前视口：首扫命中，零滑动（常用路径不付回顶成本）。"""
        task = self._task()
        task.texts = [(0.91, 0.40, '分组2'), (0.31, 0.14, '预设')]
        before = task.swipes
        hit = task._locate_in_column('分组2', (0.85, 0.10, 0.98, 0.90))
        self.assertIsNotNone(hit)
        self.assertEqual(hit.name, '分组2')
        self.assertEqual(task.swipes, before)


@_requires_ok
class ExitSecretPageLandingTest(unittest.TestCase):
    """副本 X 退出链路（实跑验证）：必落秘闻列表页 → 主页按钮 → 重进悬赏。"""

    def _task(self, hub_title=True):
        class FakeWanted(FakePrimitives, WantedQuestsTask):
            frame = None

        task = FakeWanted()
        task.frame = FakeFrame()
        task.texts = [(0.863, 0.820, '挑战')]
        if hub_title:
            task.texts.append((0.123, 0.060, '秘闻副本'))
        task.home_calls = []
        task.Back_Home = lambda: task.home_calls.append(1) or True
        task.wanted_page = lambda: True
        task._restore_list_page = lambda: True
        task.close_page_calls = []
        task.close_target_page = lambda: task.close_page_calls.append(1) or True
        return task

    def test_lands_on_secret_hub_back_to_wanted(self):
        """X 退到秘闻列表页（唯一预期落地）：复验标题后走主页按钮重进悬赏。"""
        task = self._task()
        self.assertTrue(task._exit_secret_page())
        self.assertEqual(task.home_calls, [1])
        self.assertEqual(task.close_page_calls, [])

    def test_landing_unknown_still_back_to_wanted(self):
        """标题验不上（落地异常）：仍走同一 Back_Home 重进兜底链，不弃任务。"""
        task = self._task(hub_title=False)
        self.assertTrue(task._exit_secret_page())
        self.assertEqual(task.home_calls, [1])


if __name__ == '__main__':
    unittest.main()
