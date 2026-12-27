"""组队大厅导航（TeamHubNavigator）与庭院加成开关（HomeBuffMixin）组件单测。

不启动窗口、不截图、不连接游戏：组件方法只用框架原语，测试用可编程 Fake 桩
复现素材实测状态（155/156/158/159/164-167/170/174/176 的 OCR 中心与文案），
交互机制（二级收起两段点击、预选继承校验、权限复核、滚动到底保守失败）按
实测定论断言。需 ok-script 框架环境运行（缺失时整模块跳过）：

    python -m unittest discover tests
"""
import os
import re
import sys
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)

from tests._support import OK_AVAILABLE, requires_ok as _requires_ok

if OK_AVAILABLE:
    from src.tasks.BuffBattleTask import BuffBattleTask
    from src.tasks.mixins.home_buff import HomeBuffMixin
    from src.tasks.mixins.navigation import HomeNavMixin
    from src.tasks.mixins.team_hub import TeamHubNavigator


class FakeBox:
    """最小 OCR 命中框：name 语义同框架（match 文本），像素坐标按 1920x1080 换算。"""

    def __init__(self, cx, cy, name, w=48, h=28):
        self.x = int(cx * 1920 - w / 2)
        self.y = int(cy * 1080 - h / 2)
        self.width = w
        self.height = h
        self.name = name
        self.confidence = 0.99


class FakeFrame:
    shape = (1080, 1920, 3)


class FakePrepDrum:
    """单步模拟已经稳定的准备页，跨帧识别由准备鼓回放单独覆盖。"""

    def ready_drum_button(self, rect=None):
        hits = self.ocr(match='准备', box=self.box_of_screen(*(rect or self.PREP_READY_BOX)))
        return hits[0] if hits else None

    def new_ready_drum_check(self, rect=None, *, quick=False):
        return lambda: self.ready_drum_button(rect)

    def wait_until(self, condition, **kwargs):
        for _ in range(4):
            if state := condition():
                return state
        return None


class FakePrimitives:
    """可编程桩：texts/features 为当前帧可见元素，on_click/on_swipe 驱动状态迁移。"""

    def __init__(self):
        self.texts = []        # (cx_norm, cy_norm, text)
        self.features = []     # (cx_norm, cy_norm, feature_name)
        self.clicks = []       # (kind, key)
        self.swipes = 0
        self.snapshots = []
        self.frame = None      # 需要帧几何的用例显式置 FakeFrame()
        self.on_click = None   # callable(kind, key) -> None（测试自定义状态迁移）

    # ── 框架原语 ──
    def box_of_screen(self, x, y, to_x=1.0, to_y=1.0, width=0.0, height=0.0, name=None, **kw):
        return (x, y, to_x, to_y)

    def B(self, name):
        return (0, 0, 1, 1)

    def _hits(self, box, pattern=None):
        rx = re.compile(pattern) if pattern else None
        out = [FakeBox(cx, cy, text) for cx, cy, text in self.texts
               if box[0] <= cx <= box[2] and box[1] <= cy <= box[3]
               and (rx is None or rx.search(text))]
        out.sort(key=lambda b: b.y)
        return out

    def ocr(self, box=None, match=None, **kw):
        if isinstance(match, str):
            # 真实框架对 str match 是全等语义（ok/feature/Box.py find_boxes_by_name，
            # 且**不去空白**）；子串/模式搜索必须传 re.compile——桩保持同一口径防假
            # 阳性（已知轻微漂移：此处 strip 比真实宽松，植入带空格文本+
            # str match 会假绿；排序纯按 y，真实为行内相交先比 x 的行列序——现行
            # 消费（hits[0] 单列/正则拼接）不受影响）
            out = [FakeBox(cx, cy, text) for cx, cy, text in self.texts
                   if box[0] <= cx <= box[2] and box[1] <= cy <= box[3]
                   and text.strip() == match]
            out.sort(key=lambda b: b.y)
            return out
        return self._hits(box, getattr(match, 'pattern', None))

    def wait_ocr(self, box=None, match=None, time_out=0, raise_if_not_found=False, **kw):
        hits = self.ocr(box=box, match=match)
        return hits or None

    def wait_until(self, condition, time_out=0, settle_time=-1, raise_if_not_found=False,
                   post_action=None, pre_action=None):
        # 真实框架隔一拍重问到成立或超时；这里最多连问三拍（新房间头一拍只记在场人数，
        # 下一拍才谈开战）。条件函数不得有只能触发一次的副作用
        for _ in range(3):
            if hit := condition():
                return hit
        return None

    def wait_click_ocr(self, box=None, match=None, after_sleep=0, time_out=0, **kw):
        hits = self.ocr(box=box, match=match)
        if hits:
            self.clicks.append(('ocr', hits[0].name))
            if self.on_click:
                self.on_click('ocr', hits[0].name)
            return True
        return False

    def wait_click_feature(self, name, box=None, threshold=0, after_sleep=0, time_out=0, **kw):
        want = [name] if isinstance(name, str) else list(name)   # 真实框架收 str 或列表
        for cx, cy, fname in self.features:
            if fname in want and box[0] <= cx <= box[2] and box[1] <= cy <= box[3]:
                self.clicks.append(('feature', fname))
                if self.on_click:
                    self.on_click('feature', fname)
                return True
        return False

    def find_feature(self, names, box=None, threshold=0, **kw):
        want = [names] if isinstance(names, str) else list(names)
        return [FakeBox(cx, cy, fname) for cx, cy, fname in self.features
                if fname in want and box[0] <= cx <= box[2] and box[1] <= cy <= box[3]]

    def find_one(self, names, box=None, threshold=0, **kw):
        hits = self.find_feature(names, box=box, threshold=threshold)
        return hits[0] if hits else None

    def find_best_feature(self, names, box=None, threshold=0, **kw):
        # 与生产同口径：find_feature 不截断，取最高置信
        return max(self.find_feature(names, box=box, threshold=threshold, **kw),
                   key=lambda b: b.confidence, default=None)

    def ocr_and_click(self, match, sleep=0.5, time_out=6, box=None, **kw):
        if isinstance(match, re.Pattern):
            # 保真约束：直传 re.Pattern 曾被本桩宽容放行，掩蔽了生产
            # TypeError（石距「45 创建」）——统一列表形态，Pattern 传参显式炸出
            raise AssertionError('ocr_and_click 只收 str/list[str]，不得直传 re.Pattern')
        pattern = '|'.join(match) if isinstance(match, (list, tuple)) else match
        return self.wait_click_ocr(box=box, match=re.compile(pattern))

    def click_box(self, b, after_sleep=0, **kw):
        if isinstance(b, list):     # 生产 humanize.click_box 收 list 取首个（wait_ocr 直传）
            b = b[0]
        self.clicks.append(('box', b.name))
        if self.on_click:
            self.on_click('box', b.name)

    def click_relative(self, x, y, after_sleep=0, **kw):
        self.clicks.append(('rel', (round(x, 3), round(y, 3))))
        if self.on_click:
            self.on_click('rel', (x, y))

    def click_rect_random(self, rect, margin=0.1, after_sleep=1, **kw):
        # 真实实现（humanize._rect_random_point）在矩形内 uniform 取点后走 click_relative，
        # 且吃双形态：相对坐标元组或 Box 命中框（find_feature 结果）——Back_Home 等传的
        # 就是 btns[0] Box；桩保持同口径，取矩形中心（确定性）
        if hasattr(rect, 'x'):
            h, w = getattr(self.frame, 'shape', (1080, 1920, 3))[:2]
            rect = (rect.x / w, rect.y / h, (rect.x + rect.width) / w, (rect.y + rect.height) / h)
        x1, y1, x2, y2 = rect
        self.click_relative((x1 + x2) / 2, (y1 + y2) / 2, after_sleep=after_sleep)

    def _swipe(self, x, y, to_x, to_y, duration):
        self.swipes += 1
        if getattr(self, 'on_swipe', None):
            self.on_swipe()

    def sleep(self, s):
        pass

    def snapshot(self, label=""):
        self.snapshots.append(label)

    def log_info(self, *a, **k):
        pass

    def log_warning(self, *a, **k):
        pass

    def info_set(self, *a, **k):
        pass

    # ── 测试辅助 ──
    def replace_text(self, old, new):
        self.texts = [(cx, cy, new if t == old else t) for cx, cy, t in self.texts]

    def add_text(self, cx, cy, text):
        self.texts.append((cx, cy, text))

    def remove_text(self, text):
        self.texts = [(cx, cy, t) for cx, cy, t in self.texts if t != text]


def _make_fake(*bases):
    # 类属性 frame 遮蔽 BaseBattleTask 的只读 property（Q1Fake 同款手法），
    # FakePrimitives.__init__ / 用例可再按需覆盖实例帧
    return type('FakeTask', (FakePrimitives,) + bases, {'frame': None})()


def _hub_page_state(task):
    """155 入口页基准态：左列 7 项 + 右下创建队伍（y/文案为实测值）。"""
    task.texts = [
        (0.2, 0.217, '全部'),
        (0.194, 0.319, '探索 （困难)'),
        (0.201, 0.420, '觉醒业火轮'),
        (0.2, 0.522, '觉醒风转符'),
        (0.2, 0.623, '觉醒水灵鲤'),
        (0.2, 0.725, '觉醒天雷鼓'),
        (0.2, 0.827, '御魂'),
        (0.837, 0.868, '创建队伍'),
        (0.41, 0.214, '全部'),  # 标题（实测选中标题位）
    ]


def set_title(task, text):
    """只改标题元素（y≈0.214 且 x>0.3），避免与左列同名项混淆。"""
    task.texts = [(cx, cy, text) if cy < 0.24 and cx > 0.3 else (cx, cy, t)
                  for cx, cy, t in task.texts]


@_requires_ok
class TeamHubSelectTargetTest(unittest.TestCase):
    """select_target 交互机制：标题复核、二级收起两段点击、形近字、滚动与保守失败。"""

    def _task(self):
        task = _make_fake(TeamHubNavigator, BuffBattleTask)  # 「不公开」勾选复核共享实现在 BuffBattleTask
        _hub_page_state(task)
        task.frame = FakeFrame()  # 滚动指纹需要帧几何
        return task

    def test_select_without_sub_confirmed_by_title(self):
        task = self._task()

        def on_click(kind, key):
            if kind == 'box' and key == '御魂':
                set_title(task, '御魂悲鸣')  # 实测：点御魂后标题=御魂悲鸣

        task.on_click = on_click
        self.assertTrue(task.select_target('御魂'))
        self.assertEqual(len([c for c in task.clicks if c == ('box', '御魂')]), 1)

    def test_first_click_only_collapses_other_submenu(self):
        """实测机制：别的项二级展开时首击只收起，复核失败后二击才选中。"""
        task = self._task()
        set_title(task, '觉醒业火轮拾层')  # 实测：收起态标题仍是旧目标
        clicks = []

        def on_click(kind, key):
            if kind == 'box' and key == '御魂':
                clicks.append(key)
                if len(clicks) >= 2:
                    set_title(task, '御魂悲鸣')

        task.on_click = on_click
        self.assertTrue(task.select_target('御魂'))
        self.assertEqual(len(clicks), 2)

    def test_select_with_sub_and_glyph_variant(self):
        """有二级项：点主项开二级列，再点子项；「虚无」繁体「虛无」（实测）可命中。"""
        sub_column = [(0.4, 0.273, '捌层'), (0.4, 0.366, '玖层'), (0.4, 0.46, '拾层'),
                      (0.4, 0.552, '悲鸣'), (0.4, 0.648, '神罚'), (0.4, 0.74, '虛无')]

        task = self._task()

        def on_click(kind, key):
            if kind == 'box' and key == '御魂':
                set_title(task, '御魂玖层')  # 选中主项，二级默认落玖层
                task.texts.extend(sub_column)
            elif kind == 'box' and key == '悲鸣':
                set_title(task, '御魂悲鸣')  # 158 标题

        task.on_click = on_click
        self.assertTrue(task.select_target('御魂', '悲鸣'))

        task2 = self._task()

        def on_click2(kind, key):
            if kind == 'box' and key == '御魂':
                set_title(task2, '御魂玖层')
                task2.texts.extend(sub_column)
            elif kind == 'box' and key == '虛无':
                set_title(task2, '御魂虛无')  # 166 标题（繁体）

        task2.on_click = on_click2
        self.assertTrue(task2.select_target('御魂', '虚无'))
        # 形近字正则回归：166 标题『御魂虛无』必须命中「虚无」
        self.assertTrue(task2._name_regex('虚无').search(task2._norm('御魂虛无')))

    def test_sub_click_reopens_after_collapse_only(self):
        """主项点击只收起了别的二级（二级列没出现）→ 重试主项后子项可点。"""
        task = self._task()
        clicks = []

        def on_click(kind, key):
            if kind == 'box' and key == '御魂':
                clicks.append(key)
                if len(clicks) >= 2:
                    set_title(task, '御魂悲鸣')
                    task.texts.extend([(0.4, 0.552, '悲鸣')])

        task.on_click = on_click
        self.assertTrue(task.select_target('御魂', '悲鸣'))
        self.assertEqual(len(clicks), 2)

    def test_an_already_selected_target_is_not_clicked_again(self):
        """大厅记着上一次的选择：标题已经是目标时一下都不点、一下都不滑——二级列开着时点主项
        是把它收起。只选主项的同样不点；「石距」和「愤怒的石距」是大厅里同一个位置的两副面孔，
        不会同时出现，标题写着「愤怒的石距」时它就是石距、已经选中。"""
        task = self._task()
        set_title(task, '御魂悲鸣')
        task.on_swipe = lambda: self.fail('目标已选中，不应滑动')
        self.assertTrue(task.select_target('御魂', '悲鸣'))
        self.assertEqual(task.clicks, [])
        for title in ('石距', '愤怒的石距'):
            with self.subTest(title=title):
                task2 = self._task()
                set_title(task2, title)
                task2.on_swipe = task.on_swipe
                self.assertTrue(task2.select_target('石距'))
                self.assertEqual(task2.clicks, [])

    def test_a_main_item_click_that_lands_on_the_target_needs_no_sub_click(self):
        """点主项后二级沿用上次选的子项、标题已经是目标：不再点子项。"""
        task = self._task()

        def on_click(kind, key):
            if key == '御魂':
                set_title(task, '御魂悲鸣')

        task.on_click = on_click
        self.assertTrue(task.select_target('御魂', '悲鸣'))
        self.assertEqual(task.clicks, [('box', '御魂')])

    def test_sub_item_click_only_lands_on_an_entry_row(self):
        """按子项名搜会搜到队伍列表里的「御魂悲鸣」：只点整行就是子项名的那一行。"""
        task = self._task()
        task.texts.extend([(0.4, 0.292, '御魂悲鸣'), (0.4, 0.337, '等级:1—60'), (0.4, 0.552, '悲鸣')])
        self.assertTrue(task._click_sub_item('悲鸣'))
        self.assertEqual(task.clicks, [('box', '悲鸣')])
        task2 = self._task()
        task2.texts.extend([(0.4, 0.292, '御魂悲鸣'), (0.4, 0.337, '等级:1—60')])
        self.assertFalse(task2._click_sub_item('悲鸣'))
        self.assertEqual(task2.clicks, [])

    def test_room_rows_do_not_pass_for_an_open_submenu(self):
        """二级列收起、右边列表里有队伍：「副本名」下面紧跟「等级」一行，不是子项，不算展开。
        这时左列一滑没动就直接补滑，不会去点主项（收起态点主项是把二级列展开）。"""
        task = self._task()
        set_title(task, '御魂悲鸣')
        task.remove_text('御魂')
        task.add_text(0.2, 0.307, '御魂')
        task.texts.extend([(0.408, 0.292, '御魂悲鸣'), (0.395, 0.337, '等级:1—60'),
                           (0.408, 0.572, '金币妖怪'), (0.395, 0.617, '等级:15—60')])
        self.assertFalse(task._submenu_open())

        def on_swipe():
            if task.swipes >= 2:
                task.add_text(0.2, 0.409, '日轮之陨')

        task.on_swipe = on_swipe
        self.assertTrue(task.scroll_column())
        self.assertEqual(task.swipes, 2)
        self.assertEqual(task.clicks, [])

    def test_scroll_reaches_lower_item_then_bottom_fail_is_safe(self):
        """目标在列下方：先滑后收，滚动后选中；滚到底仍无目标=留证失败不误点。"""
        task = self._task()

        def on_swipe():
            if task.swipes == 1:  # 第一滑滚出列内「全部」（标题同文案元素在别位，不受影响）
                task.texts = [(cx, cy, t) for cx, cy, t in task.texts if not (t == '全部' and cy > 0.24)]
                task.add_text(0.2, 0.815, '经验妖怪')
                task.add_text(0.2, 0.908, '金币妖怪')

        task.on_swipe = on_swipe

        def on_click(kind, key):
            if kind == 'box' and key == '金币妖怪':
                set_title(task, '金币妖怪')

        task.on_click = on_click
        self.assertTrue(task.select_target('金币妖怪'))
        self.assertGreaterEqual(task.swipes, 1)
        self.assertEqual(task.clicks, [('box', '金币妖怪')])   # 先滑后收：标题=全部时不预点任何项

        # 到底判定：滑动前后指纹不变 → select_target 失败留证
        task2 = self._task()
        self.assertFalse(task2.select_target('金币妖怪'))
        self.assertTrue(any('选不中目标金币妖怪' in s for s in task2.snapshots))

    def test_list_left_midway_scrolls_back_up_before_searching_down(self):
        """列表被上一次任务留在中段（列首项「全部」已滚出屏）：先回顶——途中每滚一页
        顺手识别，见到目标即停；不回顶的话上方项目永远滚不进视野（旧实现只会往下找）。"""
        task = self._task()
        # 起始态：已滚过一屏。左列首项「全部」@(0.2,0.217) 滚出视野（页标题「全部」@(0.41,…) 不在左列框内）
        task.texts = [(cx, cy, t) for cx, cy, t in task.texts if not (t == '全部' and cx < 0.3)]
        task.texts = [(cx, cy, t) for cx, cy, t in task.texts if t != '御魂']
        task.add_text(0.2, 0.815, '经验妖怪')
        task.add_text(0.2, 0.908, '金币妖怪')
        strokes = []         # 每次滑动的（起点 y → 终点 y）
        real_swipe = task._swipe

        def swipe(x, y, to_x, to_y, duration):
            strokes.append((y, to_y))
            # 手指向下拖（y 增大）=内容上滚=回顶：把上方项目滚回视野
            if to_y > y and task.swipes == 0:
                task.texts = [(cx, cy, t) for cx, cy, t in task.texts if t != '金币妖怪']
                task.add_text(0.2, 0.217, '全部')
                task.add_text(0.2, 0.319, '御魂')
            return real_swipe(x, y, to_x, to_y, duration)

        def on_click(kind, key):
            if kind == 'box' and key == '御魂':
                set_title(task, '御魂悲鸣')

        task._swipe, task.on_click = swipe, on_click
        self.assertTrue(task.select_target('御魂'))
        self.assertEqual(task.clicks, [('box', '御魂')])
        self.assertEqual(len(strokes), 1, strokes)                 # 回顶途中见到目标即停，只滑一页
        self.assertGreater(strokes[0][1], strokes[0][0], strokes)  # 方向是向下拖（回顶）

    def test_list_already_at_top_never_scrolls_up(self):
        """目标在第一屏、或列首项「全部」仍在屏内（列表没被滚动过）：不回顶，常见路径零开销。"""
        task = self._task()

        def on_click(kind, key):
            if kind == 'box' and key == '御魂':
                set_title(task, '御魂悲鸣')

        task.on_click = on_click
        task.on_swipe = lambda: self.fail('列表已在顶部，不应有任何回顶滑动')
        self.assertTrue(task.select_target('御魂'))
        self.assertEqual(task.swipes, 0)

        # 目标在第二屏但列表在顶部：不回顶（「全部」在屏），直接走原来的向下查找
        task2 = self._task()

        def on_swipe():
            if task2.swipes == 1:
                task2.add_text(0.2, 0.815, '经验妖怪')

        task2.on_swipe = on_swipe

        def on_click2(kind, key):
            if kind == 'box' and key == '经验妖怪':
                set_title(task2, '经验妖怪')

        task2.on_click = on_click2
        self.assertTrue(task2.select_target('经验妖怪'))
        self.assertEqual(task2.swipes, 1)                     # 只有向下查找的那一滑

    def test_scroll_blocked_by_submenu_heals_with_a_toggle_click(self):
        """二级展开且一滑没能收起（列不变、二级仍在）→ 点选中主项收起 → 补滑生效。"""
        task = self._task()
        set_title(task, '御魂悲鸣')
        task.remove_text('御魂')
        task.add_text(0.2, 0.307, '御魂')
        # 二级列展开态（158 同款 ≥2 行子项）
        task.texts.extend([(0.4, 0.273, '捌层'), (0.4, 0.366, '玖层')])

        def on_swipe():
            if task.swipes >= 2:    # 首滑被展开的二级挡住（列不变、二级仍在），收起后第二滑生效
                task.add_text(0.2, 0.409, '日轮之陨')

        task.on_swipe = on_swipe
        self.assertTrue(task.scroll_column())
        self.assertEqual(task.swipes, 2)
        self.assertEqual(task.clicks, [('box', '御魂')])

    def test_scroll_after_swipe_closed_submenu_never_reclicks_main(self):
        """金币妖怪「选不中目标」事故回归（实测 16:11）：二级展开时首滑只会收起
        二级（列不变），此时二级列已空——必须直接补滑（这一滑才真正滚动），绝不
        能点主项把刚收起的二级再展开（下一滑又只收起，滚动永远走不到）。"""
        task = self._task()
        set_title(task, '御魂悲鸣')
        task.remove_text('御魂')
        task.add_text(0.2, 0.307, '御魂')
        task.texts.extend([(0.4, 0.273, '捌层'), (0.4, 0.366, '玖层')])

        def on_swipe():
            if task.swipes == 1:    # 首滑收起二级：二级列清空、左列纹丝不动
                task.texts = [(cx, cy, t) for cx, cy, t in task.texts
                              if not (0.3 <= cx <= 0.48 and 0.23 <= cy <= 0.81)]
            elif task.swipes >= 2:  # 二级已收起，第二滑真正滚动
                task.add_text(0.2, 0.409, '日轮之陨')

        task.on_swipe = on_swipe
        self.assertTrue(task.scroll_column())
        self.assertEqual(task.swipes, 2)
        self.assertEqual(task.clicks, [])

    def test_scroll_from_collapsed_selection_swipes_without_clicking(self):
        """收起态标题仍是「主项子项」：首滑直接生效不预点主项
        （预点会把二级再展开——收起态点主项会展开已实证）。"""
        task = self._task()
        set_title(task, '御魂悲鸣')
        task.remove_text('御魂')
        task.add_text(0.2, 0.307, '御魂')

        def on_swipe():
            task.add_text(0.2, 0.409, '日轮之陨')

        task.on_swipe = on_swipe
        self.assertTrue(task.scroll_column())
        self.assertEqual(task.swipes, 1)
        self.assertEqual(task.clicks, [])

    def test_scroll_budget_is_independent_of_click_confirm_retries(self):
        """深目标（第二屏之外）两滑到位后仍有复核重试余量：首击只收起别的二级时，
        再击选中——旧实现滚动与复核共享 3 次尝试，此场景直接失败。"""
        task = self._task()

        def on_swipe():
            if task.swipes == 1:
                task.texts = [(cx, cy, t) for cx, cy, t in task.texts if not (t == '全部' and cy > 0.24)]
                task.add_text(0.2, 0.815, '经验妖怪')
                task.add_text(0.2, 0.908, '金币妖怪')
            elif task.swipes == 2:
                task.add_text(0.2, 0.2, '石距')     # 再滑一屏，石距入列

        task.on_swipe = on_swipe

        def on_click(kind, key):
            if kind == 'box' and key == '石距':
                if not any(c == ('box', '石距') for c in task.clicks[:-1]):
                    return                           # 首击只收起了别的二级：标题不变
                set_title(task, '石距')

        task.on_click = on_click
        self.assertTrue(task.select_target('石距'))
        self.assertEqual(task.swipes, 2)
        self.assertEqual(len([c for c in task.clicks if c == ('box', '石距')]), 2)

    def test_collapse_clicks_selected_item_from_title(self):
        """挡滚自愈的收起点击：标题『御魂悲鸣』前缀匹配左列「御魂」→ 点它收起（实测口径）。"""
        task = self._task()
        set_title(task, '御魂悲鸣')
        task.remove_text('御魂')          # 158 滚动态：全部已滚出、御魂移到上部
        task.add_text(0.2, 0.307, '御魂')

        def on_swipe():
            task.add_text(0.2, 0.409, '日轮之陨')  # 收起成功后滚动生效

        task.on_swipe = on_swipe
        self.assertTrue(task._collapse_open_submenu())
        self.assertIn(('box', '御魂'), task.clicks)
        # 标题=「全部」时不存在二级（全部无箭头），收起尝试不得点击
        task2 = self._task()
        self.assertFalse(task2._collapse_open_submenu())
        self.assertEqual(task2.clicks, [])


@_requires_ok
class TeamHubOpenHubTest(unittest.TestCase):
    """open_hub：模板主链/OCR 兜底双链 + 手柄展开保守策略 + 155 页验。"""

    def test_ocr_fallback_opens_and_verifies_page(self):
        task = _make_fake(TeamHubNavigator, BuffBattleTask)  # 「不公开」勾选复核共享实现在 BuffBattleTask
        task.add_text(0.356, 0.931, '组队')  # 154 底栏组队文字

        def on_click(kind, key):
            if key == '组队':
                task.add_text(0.102, 0.059, '组队')  # 155 页顶标题
                task.add_text(0.837, 0.868, '创建队伍')

        task.on_click = on_click
        self.assertTrue(task.open_hub())

    def test_template_chain_clicks_home_team(self):
        task = _make_fake(TeamHubNavigator, BuffBattleTask)  # 「不公开」勾选复核共享实现在 BuffBattleTask
        task.features.append((0.352, 0.899, 'Home_Team'))  # 154 裁片落位中心

        def on_click(kind, key):
            if kind == 'feature' and key == 'Home_Team':
                task.add_text(0.102, 0.059, '组队')
                task.add_text(0.837, 0.868, '创建队伍')

        task.on_click = on_click
        self.assertTrue(task.open_hub())
        self.assertIn(('feature', 'Home_Team'), task.clicks)

    def test_handle_expand_only_when_chains_missed(self):
        """双链全落空→点卷轴手柄展开再试；已点中但页验失败→不得再盲点手柄。"""
        rel_clicks = []
        task = _make_fake(TeamHubNavigator, BuffBattleTask)  # 「不公开」勾选复核共享实现在 BuffBattleTask

        def on_click(kind, key):
            if kind == 'rel':
                rel_clicks.append(key)
                task.add_text(0.356, 0.931, '组队')  # 手柄展开后底栏出现组队
            elif kind == 'ocr' and key == '组队':
                task.add_text(0.102, 0.059, '组队')  # 155 页顶标题
                task.add_text(0.837, 0.868, '创建队伍')

        task.on_click = on_click
        self.assertTrue(task.open_hub())
        # 落点断言用矩形界内口径（同 test_auto_match），不钉死桩的中心实现
        rect = HomeNavMixin.DOCK_HANDLE_RECT
        self.assertEqual(len([p for p in rel_clicks
                              if rect[0] <= p[0] <= rect[2] and rect[1] <= p[1] <= rect[3]]), 1)

        touched_rel = []
        touched = _make_fake(TeamHubNavigator, BuffBattleTask)  # 「不公开」勾选复核共享实现在 BuffBattleTask
        touched.on_click = lambda kind, key: touched_rel.append(key) if kind == 'rel' else None
        touched.add_text(0.356, 0.931, '组队')  # 链能点中但页验元素永不出现
        self.assertFalse(touched.open_hub())
        self.assertEqual([p for p in touched_rel
                          if rect[0] <= p[0] <= rect[2] and rect[1] <= p[1] <= rect[3]], [])
        self.assertTrue(any('庭院底栏进不去' in s for s in touched.snapshots))


@_requires_ok
class TeamHubCreateTeamTest(unittest.TestCase):
    """create_team：预选继承校验（156 默认值 vs 159 继承）、权限复核、房间落位。"""

    def _dialog_state(self, task, band='inherited'):
        if band == 'inherited':
            rows = [(0.317, 0.415, '御魂'), (0.499, 0.415, '悲鸣'),
                    (0.644, 0.417, '1'), (0.721, 0.418, '60')]  # 实测
        else:
            rows = [(0.27, 0.418, '探索'), (0.329, 0.417, '（困难'), (0.5, 0.416, '第一章'),
                    (0.644, 0.418, '1'), (0.721, 0.417, '60')]  # 156 默认值实测
        task.texts.extend(rows)
        task.add_text(0.499, 0.156, '创建队伍')  # 弹窗标题
        task.add_text(0.678, 0.705, '✅不公开（仅邀请）')  # 156/159：默认已勾
        task.add_text(0.684, 0.821, '创建')
        task.add_text(0.313, 0.821, '取消')

    def test_create_team_happy_path(self):
        task = _make_fake(TeamHubNavigator, BuffBattleTask)  # 「不公开」勾选复核共享实现在 BuffBattleTask
        task.add_text(0.837, 0.868, '创建队伍')  # 大厅创建队伍按钮

        def on_click(kind, key):
            if kind == 'ocr' and key == '创建队伍':
                self._dialog_state(task)
            elif kind == 'ocr' and key == '创建':
                task.add_text(0.1, 0.05, '协战队伍')  # 房间标题

        task.on_click = on_click
        self.assertTrue(task.create_team('御魂', '悲鸣'))

    def test_preselection_mismatch_cancels_and_fails(self):
        """大厅直开弹窗落默认值→ 校验不过必须点取消并失败，绝不带默认值建队。"""
        task = _make_fake(TeamHubNavigator, BuffBattleTask)  # 「不公开」勾选复核共享实现在 BuffBattleTask
        task.add_text(0.837, 0.868, '创建队伍')

        def on_click(kind, key):
            if kind == 'ocr' and key == '创建队伍':
                self._dialog_state(task, band='default')

        task.on_click = on_click
        self.assertFalse(task.create_team('御魂', '悲鸣'))
        self.assertIn(('ocr', '取消'), task.clicks)
        self.assertTrue(any('弹窗未继承预选' in s for s in task.snapshots))

    def test_preselection_variant_tolerated(self):
        """继承行读作繁体「虛无」（实测读法摆动）仍判继承——校验与 _target_confirmed
        同口径（形近字变体正则），不再误点取消导致建队失败。"""
        task = _make_fake(TeamHubNavigator, BuffBattleTask)  # 「不公开」勾选复核共享实现在 BuffBattleTask
        task.add_text(0.837, 0.868, '创建队伍')

        def on_click(kind, key):
            if kind == 'ocr' and key == '创建队伍':
                self._dialog_state(task)
                task.replace_text('悲鸣', '虛无')   # 选中行 OCR 读作繁体
            elif kind == 'ocr' and key == '创建':
                task.add_text(0.1, 0.05, '协战队伍')  # 房间标题

        task.on_click = on_click
        self.assertTrue(task.create_team('御魂', '虚无'))
        self.assertNotIn(('ocr', '取消'), task.clicks)

    def test_private_recheck_clicks_when_not_checked(self):
        """OCR 无 ✅ 前缀=未勾 → 补点一次后复核通过（未勾态本身未实测，NEEDS LIVE）。"""
        task = _make_fake(TeamHubNavigator, BuffBattleTask)  # 「不公开」勾选复核共享实现在 BuffBattleTask
        task.add_text(0.837, 0.868, '创建队伍')
        checked = []

        def on_click(kind, key):
            if kind == 'ocr' and key == '创建队伍':
                self._dialog_state(task)
                task.replace_text('✅不公开（仅邀请）', '不公开（仅邀请）')  # 未勾态
            elif kind == 'ocr' and key == '不公开（仅邀请）':
                checked.append(1)
                task.replace_text('不公开（仅邀请）', '✅不公开（仅邀请）')
            elif kind == 'ocr' and key == '创建':
                task.add_text(0.1, 0.05, '协战队伍')

        task.on_click = on_click
        self.assertTrue(task.create_team('御魂', '悲鸣'))
        self.assertEqual(len(checked), 1)

    def test_room_not_reached_fails(self):
        task = _make_fake(TeamHubNavigator, BuffBattleTask)  # 「不公开」勾选复核共享实现在 BuffBattleTask
        task.add_text(0.837, 0.868, '创建队伍')

        def on_click(kind, key):
            if kind == 'ocr' and key == '创建队伍':
                self._dialog_state(task)
            elif kind == 'ocr' and key == '创建':
                pass  # 点了创建但房间没加载出来

        task.on_click = on_click
        self.assertFalse(task.create_team('御魂', '悲鸣'))
        self.assertTrue(any('创建后未进房间' in s for s in task.snapshots))


@_requires_ok
class HomeBuffMixinTest(unittest.TestCase):
    """庭院加成组件：入口 OCR 主链/模板辅链、面板行同框复用、探索入口下岗断言。"""

    def _courtyard_task(self, with_panel=False):
        # 生产 MRO：BuffBattleTask 同时混 HomeBuffMixin 与导航链（click_entry_confirm 来自 HomeNavMixin）
        task = _make_fake(HomeBuffMixin, HomeNavMixin)
        task.add_text(0.295, 0.076, '加成')  # 154/170/174/176 四帧实测同位 conf 1.0
        if with_panel:
            # 170/174/176 面板行实测（y 0.212-0.680 全同于 64）
            task.texts.extend([
                (0.462, 0.212, '觉醒副本掉落额外的觉醒材料'),
                (0.46, 0.305, '八岐大蛇掉落额外的御魂材料'),
                (0.459, 0.4, '战斗胜利获得的金币增加50%'),
                (0.463, 0.494, '战斗胜利获得的金币增加100%'),
                (0.463, 0.588, '战斗胜利获得的经验增加100%'),
                (0.458, 0.68, '战斗胜利获得的经验增加50%'),
            ])
        return task

    def test_open_buff_panel_courtyard(self):
        task = self._courtyard_task()

        def on_click(kind, key):
            if key == '加成':
                for cx, cy, t in [(0.459, 0.4, '战斗胜利获得的金币增加50%')]:
                    task.add_text(cx, cy, t)

        task.on_click = on_click
        results = task._open_buff_panel(['金币增加50'])
        self.assertIsNotNone(results)
        self.assertEqual(results[0].name, '战斗胜利获得的金币增加50%')
        self.assertIn(('ocr', '加成'), task.clicks)

    def test_open_buff_panel_courtyard_template_fallback(self):
        task = self._courtyard_task()
        task.remove_text('加成')  # OCR 主链落空
        task.features.append((0.302, 0.059, 'Home_Buff'))  # 176 裁片落位中心

        def on_click(kind, key):
            if kind == 'feature' and key == 'Home_Buff':
                task.add_text(0.459, 0.4, '战斗胜利获得的金币增加50%')

        task.on_click = on_click
        results = task._open_buff_panel(['金币增加50'])
        self.assertIsNotNone(results)
        self.assertIn(('feature', 'Home_Buff'), task.clicks)

    def test_open_buff_panel_no_entry_returns_none(self):
        task = self._courtyard_task()
        task.texts = []  # 庭院无加成入口、无面板
        self.assertIsNone(task._open_buff_panel(['金币增加50']))

    def test_close_buff_panel_clicks_icon_position(self):
        """庭院收面板点识别到的图标位置；探索现役盲点 (0.32,0.07) 对庭院图标偏 2px 会脱靶。"""
        task = self._courtyard_task(with_panel=True)

        def on_click(kind, key):
            if key == '加成':
                for _x, _y, t in [(0.462, 0.212, '觉醒副本掉落额外的觉醒材料'),
                                  (0.46, 0.305, '八岐大蛇掉落额外的御魂材料'),
                                  (0.459, 0.4, '战斗胜利获得的金币增加50%'),
                                  (0.463, 0.494, '战斗胜利获得的金币增加100%'),
                                  (0.463, 0.588, '战斗胜利获得的经验增加100%'),
                                  (0.458, 0.68, '战斗胜利获得的经验增加50%')]:
                    task.remove_text(t)

        task.on_click = on_click
        self.assertTrue(task._close_buff_panel(['金币增加50', '经验增加50']))
        self.assertIn(('ocr', '加成'), task.clicks)

    def test_exploration_map_no_longer_serves_buff(self):
        """最终形态：探索大地图不再是加成入口（旧透传路径已删）——钩子不再探测
        探索页签，庭院灯笼双链点不中即返回 None。"""
        task = self._courtyard_task()
        task.texts = []      # 无灯笼 OCR 主链
        task.features = []   # 无 Home_Buff 模板辅链
        # 探索加成入口已下岗：不得再出现任何探索页签探测（旧透传判据）
        task.find_feature = lambda *a, **k: (_ for _ in ()).throw(
            AssertionError('探索页签探测已下岗，不得再调用'))
        self.assertIsNone(task._open_buff_panel(['金币增加50']))


@_requires_ok
class SoulZonesHubPilotTest(unittest.TestCase):
    """御魂试点接线：身份分流编排、大厅路编排、单人路径不受影响。"""

    def _task(self):
        from src.tasks.SoulZonesTask import SoulZonesTask

        stub = type('StubExecutor', (), {'scene': None})()
        t = SoulZonesTask(stub, None)
        t.config = dict(t.default_config)  # 框架 config 在 load_config 前为 None，测试直接给值
        t.sleep = lambda *a: None
        t.box_of_screen = lambda *a, **k: (0, 0, 1, 1)  # 框架实现依赖 executor 几何，桩化
        return t

    def test_config_ownership_and_default(self):
        t = self._task()
        self.assertNotIn('Team Entry', t.default_config)  # 入口配置已删
        self.assertIn('自动匹配', t.config_type['UserStatus']['options'])
        self.assertFalse(t._hub_room_ready)

    def test_hub_leader_routing(self):
        t = self._task()
        t.config['UserStatus'] = '队长'
        calls = []

        t.open_buff = lambda selected: True
        t.open_hub = lambda: calls.append('open_hub') or True
        t.select_target = lambda item, sub: calls.append((item, sub)) or True
        t.create_team = lambda item, sub: calls.append('create_team') or True

        self.assertTrue(t.dungeon_page())
        self.assertTrue(t._hub_room_ready)
        self.assertIn(('御魂', '悲鸣'), calls)  # 左列选御魂+所选层（默认配置悲鸣）
        # 大厅路建队后 leader_page 消费标志，直接进邀请阶段
        self.assertTrue(t.leader_page())
        self.assertFalse(t._hub_room_ready)
        # 标志已消费：再走 leader_page 会落到场景建队链（OCR 点不中组队=失败）
        t.ocr_and_click = lambda *a, **k: False
        t._enter_team_room = lambda: None
        self.assertFalse(t.leader_page())

    def test_hub_fail_does_not_fall_back_to_scene(self):
        t = self._task()
        t.config['UserStatus'] = '队长'
        t.open_buff = lambda selected: False
        t.open_hub = lambda: False
        t.SoulZones_page = lambda: 'SCENE_SENTINEL'
        self.assertFalse(t.dungeon_page())  # 失败即败，不回落场景路

    def test_scene_and_alone_routing_unchanged(self):
        """单人不走大厅路（选层页挑战），保持原御魂选层页导航。"""
        t = self._task()
        t.SoulZones_page = lambda: 'SCENE_SENTINEL'
        t.config['UserStatus'] = '单人'
        self.assertEqual(t.dungeon_page(), 'SCENE_SENTINEL')

    def test_mixin_mro(self):
        from src.tasks.BaseTeamDungeonTask import BaseTeamDungeonTask
        from src.tasks.SoulZonesTask import SoulZonesTask
        from src.tasks.mixins.matched_room import MatchedRoomBattleMixin

        self.assertTrue(issubclass(SoulZonesTask, TeamHubNavigator))
        self.assertTrue(issubclass(SoulZonesTask, HomeBuffMixin))
        self.assertTrue(issubclass(SoulZonesTask, BaseTeamDungeonTask))
        # 自动匹配复用石距/年兽的匹配骨架（进房、开战、重配），不再自写循环
        self.assertTrue(issubclass(SoulZonesTask, MatchedRoomBattleMixin))


if __name__ == '__main__':
    unittest.main()
