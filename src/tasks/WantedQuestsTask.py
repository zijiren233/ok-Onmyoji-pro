import re
import time

import cv2
import numpy as np
from ok import TaskDisabledException

from src.task_settings import configure_preset_settings, show_when
from src.tasks.BaseBattleTask import BaseBattleTask
from src.tasks.secret_realm import is_race_layer_table, leave_race_layer_table
from src.tasks.stop_navigation import queue_return_home
from src.tasks.wanted_stop import wanted_return_action


class WantedQuestsTask(BaseBattleTask):
    COUNT_DRIVEN = False   # 非次数驱动（按悬赏清单），移除无效的「挑战时限」选项
    # 每张卡的横向范围。点插画上半部打开详情，避开下方邀请好友的加号。
    CARD_ROWS = {
        1: (0.07, 0.30, 0.28, 0.50),
        2: (0.31, 0.30, 0.49, 0.50),
        3: (0.52, 0.30, 0.70, 0.50),
        4: (0.73, 0.30, 0.91, 0.50),
    }
    # 列表翻页：横着拖约一页（三张卡位，末屏只补进一两张），从右往左拖看后面的卡，
    # 反方向拖回去。列表边缘的箭头点了已经没反应，只留着判断这个方向还有没有页。
    # 起止点落在卡片插画上半部，避开底部的追踪按钮、邀请加号与两侧箭头
    LIST_SWIPE = ((0.80, 0.45), (0.18, 0.45))
    # 卡片左右边框的竖边（1920 宽帧上的像素位置，卡位间距 402）：拖动停稳后按这些竖边
    # 量出卡片网格相对固定卡位横移了多少，卡位几何跟着平移
    CARD_EDGE_L = (179, 581, 983, 1385)
    CARD_EDGE_R = (550, 952, 1354, 1756)
    CARD_PITCH_PX = 402
    # 网格偏移不超过这么多像素算停稳对齐：末屏到头的落位本身就比首屏偏右约 8 像素
    LIST_ALIGN_PX = 14
    _list_shift = 0.0       # 当前卡片网格相对固定卡位的横移（归一化，右移为正）
    _list_swipe_ok = False  # 本次运行里列表拖动成功过（之后拖不动就按到头处理，不算手势失效）
    _list_visited = False   # 本次运行里进过列表（之后没翻过页就不必再左拖确认首页）
    # 碎片副本底部的「阴阳术」「队伍预设」「式神录」可能被 OCR 合成一行。
    _PRESET_ENTRY_BOX = (0.60, 0.92, 0.88, 1.0)     # 底部图标行整排文字
    _PRESET_ENTRY_POINT = (0.742, 0.90)             # 入口图标中心（OCR 框偏低，点图标不点文字框）
    _PRESET_GROUP_BOX = (0.435, 0.21, 0.52, 0.90)   # 面板左栏分组列（默认分组~分组7 整列）
    _PRESET_NAME_BOX = (0.54, 0.19, 0.67, 0.78)     # 预设卡片名称列（右界避开人数/菜单图标列；下界含第 4 位卡名）
    _PRESET_GO_BOX = (0.66, 0.765, 0.75, 0.845)     # 面板底部「出战」按钮
    README = """## 悬赏封印
悬赏每天 5 点和 18 点刷新。任务逐页领取可领奖励，打开未封印的卡片查看可挑战的地点。
## 挑战路线
- 优先前往式神碎片副本。没有碎片路线时，选择带「推荐」且每场目标数量最多的秘闻，按剩余目标数计算场次。
- 协作悬赏直接挑战「自己击败」的目标，无需先邀请好友。自己的进度已满便继续下一张；另一项由好友完成。收到好友的协作邀请时，按全局「协作邀请」设置接受或拒绝。
- 未解锁地点或只有探索、妖气等路线的卡片会跳过。秘闻战败会继续下一张，碎片战败或战斗超时会结束任务。
## 队伍预设
开启预设换队后，碎片副本在「队伍预设」应用队伍和御魂。推荐秘闻使用「秘闻队伍名」，先在式神录应用御魂，再在准备页换队。队伍名留空时使用当前阵容；指定的队伍应用失败时结束任务。"""

    FLOW_CHART = [
        ("start", "进入悬赏封印列表"),
        ("loop", "逐页处理悬赏卡", [
            ("step", "领取可领奖励，打开未封印的卡片"),
            ("dec", "当前目标可在哪挑战？", [
                ("式神碎片", [("step", "前往碎片副本，按设置换队后挑战")]),
                ("推荐秘闻", [("step", "选每场数量最多的推荐地点，按剩余目标数挑战")]),
                ("目标已完成或无可用地点", [("step", "返回列表，继续下一张")]),
            ]),
        ]),
        ("end", "领取剩余奖励，返回庭院"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-悬赏封印"
        self.description = "逐张处理悬赏，挑战式神碎片或推荐秘闻，领取可领奖励。协作悬赏处理自己的目标。"
        # 悬赏按 4 张悬赏卡固定打完，次数/时限不由配置驱动；预设换队可选（碎片副本页面板）
        self._drop_config_keys("AttackNumber", "Time Limit")
        self.default_config.update({
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
            "Secret Team Name": "",
            "Secret Group Name": "",
        })
        configure_preset_settings(self.config_type)
        self.config_type["Preset Enable"]["sub_configs"][True].extend(["Secret Team Name", "Secret Group Name"])
        show_when(self.config_type, "Secret Group Name", "Secret Team Name",
                  condition=lambda cfg: bool(str(cfg.get("Secret Team Name") or "").strip()))
        show_when(self.config_type, "翻页上限", "Team Name", "Secret Team Name",
                  condition=lambda cfg: any(str(cfg.get(key) or "").strip()
                                            for key in ("Team Name", "Secret Team Name")))
        self.config_description.update({
            "Preset Enable": "预设换队总开关：开启后每场碎片副本开打前在底部「队伍预设」面板按「队伍名」选队出战"
                             "（同时替换御魂和队伍，可选先切「分组名」），打秘闻推荐进入秘闻副本后亦按「秘闻队伍名」"
                             "在页内式神录套御魂、每场准备页在预设面板换式神；换队/应用失败直接结束任务，"
                             "不按当前阵容硬打；对应队伍名留空则该路跳过换队",
            "Team Name": "要应用的队伍预设名称（开启预设换队后按此名字在「队伍预设」面板选队并出战；"
                         "留空跳过换队，按当前阵容战斗）",
            "Group Name": "队伍预设分组名（可选）：先定位到该分组再找队伍，留空则不切换分组、直接在当前分组里查找",
            "Secret Team Name": "秘闻队伍名（可选）：打「秘闻推荐」悬赏（神秘妖怪类线索行带推荐角标）时，"
                                "进入秘闻副本后在页内「式神录」按此队伍名套御魂，每场准备页再在「预设」面板"
                                "选同名队伍换出战式神（点出战无提示直接关闭）；留空或关闭预设换队则不换队"
                                "按当前阵容打，失败直接结束任务",
            "Secret Group Name": "秘闻队伍分组名（可选）：页内式神录套御魂和每场准备页「预设」面板"
                                 "都先定位到该分组再找队伍，留空在当前分组里直接找",
        })

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        owner = self.executor.current_task
        try:
            self.in_home_and_back()
            # 秘闻队伍御魂在进入秘闻副本后于页内式神录应用（实测同版式）；
            # 没有神秘妖怪卡的悬赏不再白跑一趟式神录
            if not self.wanted_page():
                self.log_warning("找不到悬赏封印页面")
                return False
            if not self.wanted_battle():
                self.log_warning("悬赏失败")
                return False
            return True
        except TaskDisabledException:
            queue_return_home(self, owner, wanted_return_action, '悬赏封印')
            raise
        finally:
            self.log_summary(t0, "悬赏小结")

    def wanted_page(self):
        """从庭院打开悬赏列表。未见标题时重试入口，给最后一次转场留出时间。"""
        entry_box = self.box_of_screen(0.15, 0.17, 0.27, 0.6)
        title_box = self.box_of_screen(0.43, 0.05, 0.57, 0.14)
        self.click_entry_confirm(
            lambda: self.wait_click_feature(['Wanted', 'Wanted2'], threshold=0.7, box=entry_box,
                                            raise_if_not_found=False, time_out=3),
            lambda: bool(self.wait_ocr(match=re.compile('悬赏|悬賞'), box=title_box,
                                       raise_if_not_found=False, time_out=0.3)))
        if not self.wait_ocr(match=re.compile('悬赏|悬賞'), box=title_box,
                             raise_if_not_found=False, time_out=3):
            self.log_warning("找不到悬赏封印列表页", screenshot=True)
            return False
        self.log_info("进入悬赏")
        return True

    def close_target_page(self):
        """交替尝试两种布局的关闭按钮。列表与详情共用页标题，以目标描述消失确认关闭。"""
        attempt_no = {'i': 0}

        def click():
            # 两种布局的关闭钮位置不同，逐次交替试探（补点时换下一布局）
            rect = (0.90, 0.14, 0.97, 0.22) if attempt_no['i'] % 2 == 0 else (0.90, 0.09, 0.97, 0.16)
            attempt_no['i'] += 1
            self.click_rect_random(rect)

        closed = self.click_entry_confirm(
            click,
            lambda: not self.ocr(match=self._DETAIL_TITLE_RE,
                                 box=self.box_of_screen(0.48, 0.225, 0.79, 0.275)),
            window=2, attempts=4, poll_range=(0.4, 0.5), signal='disappear',
            gone_rounds=1, pre_check=False)
        if not closed:
            self.log_warning("关闭目标详情后未回到列表页")
        return closed

    # 详情出现地点类型后即可以判断是否有可用路线。
    _CLUE_TYPE_RE = re.compile('探索|秘闻|妖气|勾玉|碎片')
    # 未解锁的神秘妖怪只显示解锁提示，没有可前往的地点。
    _LOCKED_MYSTERY_RE = re.compile('击败\\s*1\\s*次神秘妖怪后')
    # 单张列表卡的描述和进度在同一区域。
    _LIST_CARD_CLUE_BAND = (0.61, 0.70)

    def _locked_mystery_precheck(self, slot):
        """只跳过描述以「线索」开头且进度为 0/N 的卡。其他情况打开详情核对。"""
        texts = self.ocr(box=self.box_of_screen(slot[0], self._LIST_CARD_CLUE_BAND[0],
                                                slot[2], self._LIST_CARD_CLUE_BAND[1]),
                         threshold=0.05) or []
        if not any(b.name.strip().startswith('线索') for b in texts):
            return False
        prog = next((b.name.strip() for b in texts
                     if re.fullmatch(r'\d+\s*/\s*\d+', b.name.strip())), None)
        if prog is None:
            return False
        m = re.fullmatch(r'(\d+)\s*/\s*\d+', prog)
        return int(m.group(1)) == 0

    # 现世妖怪（享）卡：目标需前往现世（LBS），无法自动完成。列表卡左缘竖排标签
    # 恒为「现世妖怪」（实测卡1 x0.100-0.127/卡2 x0.309-0.338/卡4 x0.730-0.755，
    # y0.22-0.38，均从 slot[0] 向右延伸 ≤0.045），正常卡的标签（帚神/天邪鬼赤）
    # 不含该词；漏检时详情页线索区会读到「需前往现世消灭」兜底。
    _REALM_TAG_RE = re.compile('现世妖怪')

    def _present_world_precheck(self, slot):
        """列表卡左缘竖排标签读「现世妖怪」=现世悬赏，列表级直接跳过（不开详情）。"""
        band = self.box_of_screen(slot[0] - 0.015, 0.20, slot[0] + 0.065, 0.40)
        return bool(self.ocr(match=self._REALM_TAG_RE, box=band, threshold=0.05))

    # 普通卡显示「悬赏目标」，协作卡按自己和好友分别显示目标。
    _DETAIL_TITLE_RE = re.compile('悬赏目标|自己击败|好友击败')

    # 线索行类型词全表（类型列各标签独立成行无合并）：碎片行走章节副本，
    # 秘闻行认推荐角标，妖气/探索/勾玉不自动
    _ROW_TYPE_RE = re.compile(r'^(?:式神碎片|秘闻|妖气|探索|勾玉)$')
    _QTY_RE = re.compile(r'数量[:：](\d+)')
    # 秘闻行内容如「烽火寄情·叁(数量:2)」：副本名 = 分隔符前缀，用于前往后的
    # 副本页标题核对（实测标题与行名前缀一致，conf≥0.999）
    _LAYER_SEP_RE = re.compile(r'[·.．•]')

    def _parse_clue_rows(self):
        """一次读取所有地点和推荐角标，返回地点行、页面是否可判定、线索是否未解锁。
        读到地点类型或解锁提示即可判定；两者都没出现时等待页面渲染后重读。"""
        wide = self.box_of_screen(0.46, 0.34, 0.93, 0.82)
        for attempt in range(5):
            texts = self.ocr(box=wide, threshold=0.05) or []
            rows = self._cluster_clue_rows(texts)
            conclusive = any(self._CLUE_TYPE_RE.search(b.name) for b in texts)
            if rows or conclusive:
                return rows, conclusive, False
            if any(self._LOCKED_MYSTERY_RE.search(b.name) for b in texts):
                return [], True, True
            if attempt < 4:
                self.sleep(0.8)
        return [], False, False

    def _cluster_clue_rows(self, texts):
        """把一帧 OCR 项聚成线索行：类型标签定行 y（x 0.47-0.635 窄带 + 全等类型词）；
        行内容取同行（|Δy|<0.035）x 0.58-0.80 的项并抽「数量:N」——前往按钮
        （x≈0.861）与推荐角标（x≈0.89）都在该带外，不会混入；推荐角标按
        |Δy|<0.055 归最近行（实测角标在行中心上方 0.034，到相邻行 0.071 不会串行）。"""
        h, w = self.frame.shape[:2]
        centers = [(b, (b.x + b.width / 2) / w, (b.y + b.height / 2) / h) for b in texts]
        rows = []
        for b, cx, cy in centers:
            m = self._ROW_TYPE_RE.fullmatch(b.name.strip())
            if m and 0.47 <= cx <= 0.635:
                rows.append({'type': m.group(0), 'name': '', 'qty': 0, 'recommended': False,
                             'y': cy, 'confidence': b.confidence})
        if not rows:
            return []
        for b, cx, cy in centers:
            name = b.name.strip()
            if not name or self._ROW_TYPE_RE.fullmatch(name):
                continue
            if 0.58 <= cx <= 0.80:   # 行内容（副本名·层数(数量:N)）在类型列右侧同行
                row = min(rows, key=lambda r: abs(r['y'] - cy))
                if abs(row['y'] - cy) < 0.035:
                    row['name'] = name
                    if m := self._QTY_RE.search(name):
                        row['qty'] = int(m.group(1))
            elif name == '推荐' and cx >= 0.84:   # 推荐角标，归属最近行
                row = min(rows, key=lambda r: abs(r['y'] - cy))
                if abs(row['y'] - cy) < 0.055:
                    row['recommended'] = True
        rows.sort(key=lambda r: r['y'])
        return rows

    def _wanted_remaining(self):
        """读取详情上方的个人进度。普通卡可从标题读目标数，协作卡的好友进度在下方。"""
        prog = self.ocr(match=re.compile(r'\d+\s*/\s*\d+'),
                        box=self.box_of_screen(0.63, 0.27, 0.79, 0.33))
        if prog:
            if m := re.search(r'(\d+)\s*/\s*(\d+)', prog[0].name):
                return max(0, int(m.group(2)) - int(m.group(1)))
        title = self.ocr(match=re.compile(r'击败\d+个'),
                         box=self.box_of_screen(0.48, 0.21, 0.79, 0.28))
        if title:
            if m := re.search(r'击败(\d+)个', title[0].name):
                return int(m.group(1))
        return None

    # 秘闻副本页（实测）：标题 conf≥0.999 @(0.497,0.110)；挑战 conf 1.0
    # @(0.863,0.820)，其下 x3 角标 @(0.872,0.872) 不会匹配 ^挑战$；右上 X 关闭钮；
    # 右栏「式神录」入口 conf 1.0 @(0.920,0.643)（左邻「特典」x≈0.826 被框排除）。
    # 准备页（实测，普通秘闻点「挑战」后落此，无锁定/自动准备——那是竞速秘闻
    # 专属）：鼓形「准备」conf 0.999 @(0.918,0.815)，左下「预设/加成」为禁手区不碰；
    # 返回箭头盲点区用基类 PREP_BACK_RECT（准备页 Back 模板真 MISS 0.544，审计 C 复测）
    _SECRET_TITLE_BOX = (0.36, 0.07, 0.64, 0.15)
    _SECRET_CHALLENGE_BOX = (0.78, 0.76, 0.95, 0.865)
    _SECRET_CLOSE_RECT = (0.905, 0.12, 0.952, 0.20)
    _SECRET_RECORD_BOX = (0.87, 0.59, 0.99, 0.70)

    def _secret_challenge_button(self, dungeon):
        # 普通详情和竞速层表的「挑战」位置相同，只有普通详情在上方居中显示副本名。
        frame = self.frame
        if self.ocr(match=dungeon, box=self.box_of_screen(*self._SECRET_TITLE_BOX), frame=frame):
            hits = self.ocr(match='挑战', box=self.box_of_screen(*self._SECRET_CHALLENGE_BOX), frame=frame)
            if hits and self.frame is frame:
                return hits[0]
        return None

    def _secret_wait_next_round(self, dungeon):
        """等结算离开，区分原副本详情、准备页和竞速层表。"""
        def landed():
            if self._secret_challenge_button(dungeon):
                return 'dungeon'
            if is_race_layer_table(self):
                return 'race'
            if self.ready_drum_button():
                return 'ready'
            return False
        return self.wait_until(landed, time_out=10, settle_time=0, raise_if_not_found=False,
                               post_action=lambda: self.sleep(0.3)) or None

    def _secret_preset_team(self):
        """秘闻推荐换队门控（开关+空名双门）：None=不换队按当前阵容开打。"""
        if not self.config.get("Preset Enable"):
            return None
        name = str(self.config.get("Secret Team Name") or "").strip() or None
        if not name:
            self.log_info("开启了预设换队但未填秘闻队伍名，跳过换装，按当前阵容战斗")
        return name

    def _apply_souls_from_secret_page(self, team_name, dungeon, group_name=""):
        """秘闻副本页内换御魂（实测：页内式神录与主页完全同版式，预设页签可应用）：
        右栏「式神录」入口 → 复用 _preset_tab_apply_souls 搜索/应用核心（group_name
        可选先定位分组）→ 盲点左上箭头回副本页（以副本标题复验，必要时补点）。
        返回 True=已应用且回到副本页；False=应用失败（入口/页签/找不到分组或队伍，
        配置类问题，调用方按失败收尾）；None=已应用但回不到副本页（已回列表取证，
        调用方跳过该卡——御魂已生效，进度未动，下轮再打）。"""
        if not self.wait_click_ocr(match='式神录',
                                   box=self.box_of_screen(*self._SECRET_RECORD_BOX),
                                   raise_if_not_found=False, time_out=4, after_sleep=1):
            self.log_warning("秘闻副本页找不到「式神录」入口", screenshot=True)
            return False
        self.log_info("进入副本页式神录")
        found = self._preset_tab_apply_souls(team_name, group_name)
        if not found:
            # 应用失败（页签/分组/队伍，配置类问题失败即败）：仍要退回副本页交调用方
            # 统一收尾——盲点箭头+副本标题复验两轮，与成功分支同口径；
            # 两轮都验不上也返回 False，调用方 _exit_secret_page 的 Back_Home 兜底恢复
            for _attempt, time_out in ((1, 4), (2, 3)):
                self.click_rect_random(self.SHIKIGAMI_BACK_RECT, after_sleep=1)
                if self.wait_ocr(match=re.compile(re.escape(dungeon)),
                                 box=self.box_of_screen(*self._SECRET_TITLE_BOX),
                                 raise_if_not_found=False, time_out=time_out):
                    break
                self.log_info("返回后未见副本标题，补点返回一次")
            return False
        # 返回键回副本页：盲点箭头 + 标题复验；两轮都验不上走 Back_Home 重进兜底
        for _attempt, time_out in ((1, 4), (2, 3)):
            self.click_rect_random(self.SHIKIGAMI_BACK_RECT, after_sleep=1)
            if self.wait_ocr(match=re.compile(re.escape(dungeon)),
                             box=self.box_of_screen(*self._SECRET_TITLE_BOX),
                             raise_if_not_found=False, time_out=time_out):
                self.log_info("已返回秘闻副本页")
                return True
            self.log_info("返回后未见副本标题，补点返回一次")
        self.log_warning("御魂已应用但回不到秘闻副本页，回列表取证并跳过该卡", screenshot=True)
        if not self._back_to_wanted():
            return False
        return None

    _UNREAD_PROGRESS = object()

    @classmethod
    def _secret_location(cls, name):
        location = re.split(r'[（(]', name, maxsplit=1)[0].strip()
        return [part.strip() for part in cls._LAYER_SEP_RE.split(location, maxsplit=1)]

    def _personal_bounty_title(self):
        hits = self.ocr(box=self.box_of_screen(0.46, 0.20, 0.91, 0.28)) or []
        for hit in hits:
            title = ''.join(hit.name.split())
            if re.fullmatch(r'(?:悬赏目标[:：]?击败|自己击败).+', title):
                return title.replace('：', ':')
        return None

    def _enter_secret_clue(self, y, dungeon):
        go_box = self.box_of_screen(0.78, y - 0.05, 0.96, y + 0.05)
        for _ in range(3):
            go = self.wait_ocr(match='前往', box=go_box, raise_if_not_found=False, time_out=3)
            if not go:
                break
            self.click_box(go[0], after_sleep=1)
            if self.wait_ocr(match=dungeon, box=self.box_of_screen(*self._SECRET_TITLE_BOX),
                             raise_if_not_found=False, time_out=6):
                return True
        return False

    def _resume_secret_clue(self, pick, dungeon, bounty_title):
        """从竞速层表重开原推荐层。返回个人剩余数量，零表示卡片已完成。"""
        if not leave_race_layer_table(self) or not self._back_to_wanted(claim=False):
            self.log_warning('未能从竞速层表返回当前悬赏页', screenshot=True)
            return None
        slot = self.CARD_ROWS[self.count]
        claim_box = self.box_of_screen(slot[0], 0.52, slot[2], 0.63)
        if self.ocr(match='领取', box=claim_box):
            return 0 if self._claim_ready() else None
        if self._card_is_sealed(slot):
            return 0
        if not self._open_card_detail(self.count, slot):
            return 0 if self._card_is_sealed(slot) else None
        if bounty_title and self._personal_bounty_title() == bounty_title:
            remaining = self._wanted_remaining()
            if remaining == 0:
                return 0 if self._close_detail_or_back() else None
            if remaining is not None:
                rows, conclusive, _ = self._parse_clue_rows()
                location = self._secret_location(pick['name'])
                matches = [row for row in rows if row['type'] == '秘闻' and row['recommended']
                           and self._secret_location(row['name']) == location and row['qty'] == pick['qty']]
                if (conclusive and len(location) == 2 and location[1] and len(matches) == 1
                        and self._enter_secret_clue(matches[0]['y'], dungeon)):
                    return remaining
        self.log_warning('无法确认当前悬赏及原推荐秘闻层，停止续打', screenshot=True)
        self._close_detail_or_back()
        return None

    def _secret_recommended_battle(self, pick, remaining=_UNREAD_PROGRESS):
        """按个人剩余目标和推荐层每场数量挑战秘闻。「挑战」旁的寿司表示每场消耗的体力。
        打完返回 True，跳过本卡返回 None，体力不足返回 'stamina'，无法继续返回 False。"""
        if remaining is self._UNREAD_PROGRESS:
            remaining = self._wanted_remaining()
        if remaining is None:
            self.log_warning("目标剩余数读不到（进度与标题都没读出），无法计算场次，跳过该卡",
                             screenshot=True)
            if not self._close_detail_or_back():
                return False
            return None
        if remaining == 0:
            self.log_info("本人的悬赏目标已完成，返回列表")
            return None if self._close_detail_or_back() else False
        qty = pick['qty']
        runs = -(-remaining // qty)   # ceil(remaining/qty)
        dungeon = self._secret_location(pick['name'])[0]
        bounty_title = self._personal_bounty_title() if runs > 1 else None
        self.log_info(f"秘闻推荐「{pick['name']}」：剩余 {remaining}，每场 {qty} 只，打 {runs} 场")
        if not self._enter_secret_clue(pick['y'], dungeon):
            self.log_warning("前往秘闻副本失败（点「前往」无响应），跳过该卡", screenshot=True)
            if not self._close_detail_or_back():
                return False
            return None
        # 进副本后在页内式神录套御魂（实测同版式）。每张秘闻卡进入时都重新应用
        # 一次：碎片面板换队会覆盖御魂，重应用保证秘闻场次吃到的一定是秘闻队伍的
        # 配置；出战式神则由每场准备页的预设面板换（实测只换式神）。
        # 开关关或秘闻队伍名空=不换队直接打
        if team_name := self._secret_preset_team():
            applied = self._apply_souls_from_secret_page(
                team_name, dungeon, str(self.config.get("Secret Group Name") or "").strip())
            if applied is False:
                self.log_warning("秘闻队伍御魂应用失败（找不到队伍或式神录未响应），结束悬赏封印")
                # 仍在副本页：先退出回列表再收尾，别把 Back_Home 留在副本页死角
                self._exit_secret_page(False)
                return False
            if applied is None:
                return None   # 已回列表取证：跳过该卡，剩余场次下轮再打
        stamina = False
        landing = 'dungeon'
        for i in range(1, runs + 1):
            if self._stamina_recent():
                # 秘闻挑战若耗体力：门禁已关弹窗，按已打场次收场（进度保留，下轮再打）
                self._stamina_quit("悬赏秘闻推荐")
                stamina = True
                break
            if landing == 'dungeon':
                fight = self.wait_until(lambda: self._secret_challenge_button(dungeon), time_out=6,
                                        settle_time=0, raise_if_not_found=False)
                if not fight:
                    self.log_warning("秘闻副本页找不到「挑战」，取消剩余场次", screenshot=True)
                    break
                self.click_box(fight, after_sleep=1)
            if team_name and not self.prep_panel_swap(
                    team_name, str(self.config.get("Secret Group Name") or "").strip()):
                # 每场都在准备页换一次式神（面板记住上次位置，重选幂等；御魂已套不重套）
                if self._stamina_recent():
                # 「挑战」点击被体力弹窗挡下（门禁已关窗，未进准备页故「预设」入口不在）：
                # 面板自然找不到，按体力收场而非任务失败
                    self._stamina_quit("悬赏秘闻推荐")
                    if not self._exit_secret_page(True):
                        return False
                    return 'stamina'
                self.log_warning("准备页「预设」面板换队失败（找不到队伍或面板未响应），结束悬赏封印")
                # 仍在准备页：先点左上箭头退副本页再走 X 退出，别把 Back_Home 留在
                # 准备页死角（Back_Home 穿不透准备页）
                self._exit_secret_page(True)
                return False
            # 仅换队那一场面板刚出战收起、页面早已落定：单帧亮鼓即点；
            # 未换队的场次准备页全新加载，保持两次亮鼓确认
            state, _ = self.wait_battle_start(self.secret_battle_entry_state,
                                              quick_drum=bool(team_name))
            if not state:
                if self._stamina_recent():
                    self._stamina_quit("悬赏秘闻推荐")
                    if not self._exit_secret_page(True):
                        return False
                    return 'stamina'
                if self.ocr(match=re.compile('^挑战$'),
                            box=self.box_of_screen(*self._SECRET_CHALLENGE_BOX)):
                    # 仍在副本页=点击未生效，取消剩余场次（战斗未开始，无弃场代价）
                    self.log_warning("未能进入战斗（准备页未响应），取消剩余场次", screenshot=True)
                    break
                if self.ready_drum_button():
                    # 补点后「准备」仍在=准备页卡死：退回副本页取消剩余场次
                    self.log_warning("点「准备」未进战斗且准备页未响应，退回副本页取消剩余场次",
                                     screenshot=True)
                    self.click_rect_random(self.PREP_BACK_RECT, after_sleep=1)
                    break
                # 副本页/准备页都不在：多半是已开战的加载转场，按已进战
                # 交 change_auto/Find_finish 接管，不弃场
                self.log_info("准备页已过且副本页未见，按已进战处理")
            self.log_info(f"第 {i}/{runs} 场开打")
            if state != 'settled':
                self.apply_battle_controls(first_battle=self.trigger_count == 1)
            res = self.Find_finish(self.BattleTime, secret=True)
            if res == 2:
                # 秘闻战斗失败=当前阵容打不过该推荐：弃卡回列表继续下一张，不重试
                # （碎片行战斗失败仍按任务失败口径；超时落点不可控同样不在此弃卡）
                self.log_warning("秘闻战斗失败，判定当前阵容打不过该推荐，弃卡回列表继续下一张",
                                 screenshot=True)
                landing = self._secret_wait_next_round(dungeon)
                if not self._exit_secret_page(on_prep=landing == 'ready'):
                    return False
                return None
            elif res == 3:
                if self._stamina_recent():
                    self._stamina_quit("悬赏秘闻推荐")
                    stamina = True
                    break
                self.log_warning("战斗超时！！")
                return False
            self.trigger_count += 1
            landing = self._secret_wait_next_round(dungeon)
            if landing == 'race' and i < runs:
                remaining = self._resume_secret_clue(pick, dungeon, bounty_title)
                if remaining is None:
                    return False
                if remaining == 0:
                    return True
                runs = min(runs, i + (remaining + qty - 1) // qty)
                landing = 'dungeon'
            if landing is None or i == runs:
                return self._finish_secret_rounds(landing)
        # 体力不足或挑战未开始，从当前实际页面退出。
        if not self._finish_secret_rounds(self._secret_wait_next_round(dungeon)):
            return False
        return 'stamina' if stamina else True

    def _finish_secret_rounds(self, landing):
        if landing is None and is_race_layer_table(self):
            landing = 'race'
        if landing is None:
            # 落点异常：先补一拍准备页返回盲点再走 X——若异常落点实为准备页（渲染
            # 死角读不出「准备」），跳过这拍会让 X 落空、Back_Home 穿不透准备页
            # 两页均安全（准备页→退副本页，副本页左上为纯场景像素实证）
            self.click_rect_random(self.PREP_BACK_RECT, after_sleep=1)
            self.log_warning("战后未回到副本页或准备页，剩余场次取消", screenshot=True)
        return self._exit_secret_page(on_prep=landing == 'ready')

    def _exit_secret_page(self, on_prep=False):
        """秘闻页面退出回悬赏列表。竞速层表先经左上箭头回副本列表页，确认
        「进入」按钮后再点主页回到当前悬赏页。准备页先用返回箭头退回副本详情。"""
        if on_prep:
            self.click_rect_random(self.PREP_BACK_RECT, after_sleep=1)
        on_race_table = is_race_layer_table(self)
        if not on_race_table:
            self.click_rect_random(self._SECRET_CLOSE_RECT, after_sleep=1)
            # 退出确认弹窗多数时候不存在：短窗探测，命中点掉（弹窗消失后过渡留 0.6s）
            self.ocr_and_click(['确定', '确认'], sleep=0.6, time_out=1.5,
                               box=self.B('ocr_confirm_dialog'))
            if self.wait_ocr(match=re.compile('秘闻|副本'),
                             box=self.box_of_screen(0, 0, 0.25, 0.12),
                             raise_if_not_found=False, time_out=4):
                on_race_table = is_race_layer_table(self)
            else:
                self.log_warning("X 退出未见秘闻列表页标题（落地异常），走 Back_Home 重进兜底",
                                 screenshot=True)
        if on_race_table and not leave_race_layer_table(self):
            self.log_warning('竞速层表未返回秘闻列表，停止悬赏秘闻处理', screenshot=True)
            return False
        return self._back_to_wanted()

    def _claim_ready(self):
        """领取当前屏可领的奖励。卷轴关不掉或领完仍有按钮时停止。"""
        box = self.box_of_screen(0.06, 0.52, 0.93, 0.63)
        claim = re.compile('^领取$')
        for _ in range(4):
            hits = self.ocr(match=claim, box=box)
            if not hits:
                return True
            self.click_box(hits[0], after_sleep=1)
            if self.dismiss_reward_scroll(time_out=3) is False:
                return False
        if self.ocr(match=claim, box=box):
            self.log_warning("领取后奖励按钮仍在，停止处理悬赏")
            return False
        return True

    @staticmethod
    def _sealed_stamp_mask(mat):
        """「已封印」印章金色掩码：印章内部半透明、卡面原画会透出来（随卡变化），
        仅保留金色描边与字符笔画参与模板匹配，屏蔽半透明内部与外围卡面。
        阈值取亮金档（r>170 & g>130 & r-b>60 & r-g>15）：宽档会把透出的锦鲤等
        暖色原画一并放进掩码，异卡面上这些像素会变（突破页阵容锁菱形掩码；
        双真实样本复验：87/90 两页跨卡面 0.92-0.95，负样本最高 0.17）。"""
        b, g, r = (mat[:, :, i].astype(np.int16) for i in range(3))
        gold = (r > 170) & (g > 130) & (r >= b + 60) & (g >= b + 20) & (r >= g + 15)
        mask = np.zeros(mat.shape[:2], np.uint8)
        mask[gold] = 255
        return cv2.dilate(mask, np.ones((3, 3), np.uint8), iterations=1)

    def _back_to_wanted(self, *, claim=True):
        """重新从庭院打开列表，并回到正在处理的那一屏。"""
        return self.Back_Home() and self.wanted_page() and self._restore_list_page() and (not claim or self._claim_ready())

    def _list_cards(self, frame, shift=0.0):
        """四个卡位的缩略图（shift=卡片网格相对固定卡位的横移，见 _list_grid_shift）。"""
        height, width = frame.shape[:2]
        cards = []
        for center in (0.190, 0.399, 0.608, 0.817):
            center += shift
            card = frame[int(height * .26):int(height * .72),
                         int(width * (center - .087)):int(width * (center + .087))]
            cards.append(cv2.resize(cv2.cvtColor(card, cv2.COLOR_BGR2GRAY), (80, 90),
                                    interpolation=cv2.INTER_AREA))
        return cards

    @staticmethod
    def _same_card(before, after):
        # 保留插画、目标和进度，裁去卡框，容许卡片靠到边缘时的轻微偏移。
        scores = cv2.matchTemplate(before, after[4:-4, 7:-7], cv2.TM_CCOEFF_NORMED)
        return cv2.minMaxLoc(scores)[1] >= 0.93

    def _list_grid_shift(self, frame):
        """卡片网格相对固定卡位横移了多少（归一化，右移为正）。

        每张卡左右边框各有一条竖向边缘，封没封印都有，不受卡面内容影响：对卡片主体
        横带求 x 方向梯度的列均值，在 ±半格内找让「左边框处梯度为正、右边框处为负」
        之和最大的偏移。整格的错位等同于不错位（卡位按屏上序号取），所以只找半格。"""
        height, width = frame.shape[:2]
        scale = width / 1920
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        edges = cv2.Sobel(gray[int(height * .22):int(height * .8)], cv2.CV_32F, 1, 0, ksize=3).mean(axis=0)
        edges = np.convolve(edges, np.ones(5) / 5, mode='same')
        pitch = round(self.CARD_PITCH_PX * scale)
        best = (-1.0, 0)
        for shift in range(-pitch // 2, pitch // 2 + 1):
            score = 0.0
            for positions, sign in ((self.CARD_EDGE_L, 1), (self.CARD_EDGE_R, -1)):
                for x in positions:
                    index = int(x * scale) + shift
                    if 0 <= index < width:
                        score += sign * edges[index]
            if score > best[0]:
                best = (score, shift)
        return best[1] / width

    def _card_row(self, index):
        """屏上第 index 张卡的点击范围：固定卡位横移到当前卡片网格上。"""
        x1, y1, x2, y2 = self.CARD_ROWS[index]
        return (x1 + self._list_shift, y1, x2 + self._list_shift, y2)

    def _page_arrow_on(self, frame, right):
        """列表边缘的翻页箭头在不在。左右箭头互为镜像，用同一张模板匹配。"""
        return bool(self.find_one('Wanted_Page_Next', threshold=0.7,
                                  box=self.box_of_screen(0.88, 0.44, 0.99, 0.62),
                                  frame=frame if right else cv2.flip(frame, 1)))

    def _swipe_list(self, right, duration):
        """横拖列表一页。手势收尾减速、抬手前停顿，不靠惯性接着滑。"""
        (x1, y1), (x2, y2) = self.LIST_SWIPE
        self._swipe(*((x1, y1, x2, y2) if right else (x2, y2, x1, y1)), duration)

    def _settled_cards(self, before):
        """拖动后等列表停稳：卡面离开拖动前的样子，并且回到卡片网格上；列表不吸附、
        停在网格外时退而求其次，等卡面不再变化。返回 (网格偏移, 卡面)，等到头都没动
        返回 None。"""
        last = []

        def settled():
            frame = self.frame
            if frame is None:
                return None
            shift = self._list_grid_shift(frame)
            faces = self._list_cards(frame, shift)
            still = bool(last) and all(self._same_card(a, b) for a, b in zip(last[0], faces, strict=True))
            last[:] = [faces]
            # 一张卡刷新进度或出现领取按钮，也会改变局部画面。
            moved = sum(not self._same_card(a, b) for a, b in zip(before, faces, strict=True)) >= 2
            aligned = abs(shift) * frame.shape[1] <= self.LIST_ALIGN_PX
            return (shift, faces) if moved and (aligned or still) else None

        hit = self.wait_until(settled, time_out=1.0, settle_time=0.2, raise_if_not_found=False)
        if hit:
            return hit
        # 等满了还没停稳（回弹动画比预期长）：卡面只要已经离开原样，就按当前帧处理
        frame = self.frame
        if frame is not None:
            shift = self._list_grid_shift(frame)
            faces = self._list_cards(frame, shift)
            if sum(not self._same_card(a, b) for a, b in zip(before, faces, strict=True)) >= 2:
                return shift, faces
        return None

    def _turn_list_page(self, right):
        """拖着列表翻一页。返回翻页后首个待查卡位；该方向已到头返回 None，
        拖了没反应返回 False。"""
        frame = self.frame
        if frame is None:
            return False
        more = self._page_arrow_on(frame, right)
        before = self._list_cards(frame, self._list_shift)
        settled = None
        # 边缘箭头说这个方向还有页时多试一次（拖慢一点），两次都没动才认失败
        for duration in ((0.8, 1.2) if more else (0.8,)):
            self._swipe_list(right, duration)
            settled = self._settled_cards(before)
            if settled:
                break
        if not settled:
            if not more:
                return None
            self.log_warning("拖动列表翻页后卡面未变化（边缘箭头仍在）", screenshot=True)
            # 向后翻从没拖动成功过：手势本身可疑，按失败处理；其余情况按这个方向到头处理
            return False if right and not self._list_swipe_ok else None
        self._list_swipe_ok = True
        self._list_shift, faces = settled
        offset = self._list_shift * frame.shape[1]
        self.log_info(f"{'向后' if right else '向前'}拖动翻页，卡片网格偏移 {offset:+.0f} 像素")
        if right:
            # 末屏可能只补入一两张卡。多张连续插画都能对应时，跳过已处理的重叠部分。
            overlaps = [n for n in (2, 3)
                        if all(self._same_card(a, b) for a, b in zip(before[-n:], faces[:n], strict=True))]
            if len(overlaps) == 1:
                return 1 + overlaps[0]
        return 1

    def _restore_list_page(self):
        """回到正在处理的那一屏：有的入口重开后回到首页，有的保留上次位置。"""
        frame = self.frame
        if frame is not None and getattr(frame, 'ndim', 0) == 3:
            self._list_shift = self._list_grid_shift(frame)   # 重开后网格以当前帧为准
        # 第一回进列表要确认是不是首页（上次可能停在别的页）；之后没翻过页就不必再左拖
        probe = self._wanted_page_index > 0 or not self._list_visited
        self._list_visited = True
        if probe:
            for _ in range(9):
                turned = self._turn_list_page(right=False)
                if turned is None:
                    break
                if not turned:
                    return False
            else:
                return False
        for _ in range(self._wanted_page_index):
            if not self._turn_list_page(right=True):
                self.log_warning("未能回到正在处理的悬赏页")
                return False
        return True

    def _close_detail_or_back(self):
        """关闭目标详情回列表；连续点 X 未生效时走 Back_Home 重进兜底——详情页不关
        就点下一张卡会误触「前往」列。"""
        if self.close_target_page():
            return True
        self.log_info("关闭详情未生效，走 Back_Home 重进兜底")
        return self._back_to_wanted()

    def _open_card_detail(self, index, slot):
        """点击插画，以目标标题确认详情打开。重试前复查标题和封印，避免误点详情里的「前往」。"""
        title = self.box_of_screen(0.48, 0.21, 0.79, 0.28)
        for attempt, wait in ((1, 3), (2, 4)):
            if attempt == 2:
                if self.wait_ocr(match=self._DETAIL_TITLE_RE, box=title,
                                 raise_if_not_found=False, time_out=1.5):
                    self.log_info("详情页延迟打开，继续")
                    return True
                self.log_info("详情未打开且卡面无封印，补点一次")
            self.click_rect_random((slot[0] + 0.03, slot[1], slot[2] - 0.02, slot[3]))
            self.log_info(f"打开第 {index} 张悬赏卡" + ("（补点）" if attempt == 2 else ""))
            if self.wait_ocr(match=self._DETAIL_TITLE_RE, box=title,
                             raise_if_not_found=False, time_out=wait):
                return True
            if self._card_is_sealed(slot):
                self.log_info(f"第 {index} 张已封印（点击后复核），跳过")
                return False
        self.log_warning("详情页始终未打开（页面过渡或响应异常），跳过该卡", screenshot=True)
        return False

    def _card_is_sealed(self, slot):
        # 搜索区含整枚印章，即使「感谢好友」遮住下部仍能匹配金色笔画。
        return self.find_best_feature('Wanted_Sealed', threshold=0.62,
                                      box=self.box_of_screen(slot[0], 0.28, slot[2], 0.73),
                                      mask_function=self._sealed_stamp_mask)

    def wanted_battle(self):
        self.count = 1          # 打到第几张卡
        self.trigger_count = 1  # 战斗了几次
        self._wanted_page_index = 0
        self._list_shift = 0.0
        self._list_swipe_ok = False
        self._list_visited = False
        if not self._restore_list_page() or not self._claim_ready():
            return False

        while True:
            if self.count > 4:
                turned = self._turn_list_page(right=True)
                if turned is None:
                    break
                if not turned or self._wanted_page_index >= 8:
                    return False
                self._wanted_page_index += 1
                self.count = turned
                if not self._claim_ready():
                    return False

            slot = self._card_row(self.count)
            if self._card_is_sealed(slot):
                self.log_info(f"第 {self.count} 张已封印，跳过")
                self.count += 1
                continue

            if self._present_world_precheck(slot):
                self.log_info(f"第 {self.count} 张现世悬赏（需前往现世消灭），跳过")
                self.count += 1
                continue

            if self._locked_mystery_precheck(slot):
                self.log_info(f"第 {self.count} 张未解锁神秘妖怪（线索+进度0 列表预判），跳过")
                self.count += 1
                continue

            if not self._open_card_detail(self.count, slot):
                self.count += 1
                continue

            remaining = self._wanted_remaining()
            if remaining == 0:
                self.log_info("本人的悬赏目标已完成，返回列表")
                if not self._close_detail_or_back():
                    return False
                self.count += 1
                continue

            rows, conclusive, locked_mystery = self._parse_clue_rows()
            if not conclusive:
                # 转场后文字偶尔晚于卡面出现，再读一次线索区。
                self.sleep(1.5)
                texts = self.ocr(box=self.box_of_screen(0.46, 0.34, 0.93, 0.82),
                                 threshold=0.05) or []
                rows = self._cluster_clue_rows(texts)
                conclusive = any(self._CLUE_TYPE_RE.search(b.name) for b in texts)
                locked_mystery = locked_mystery or any(
                    self._LOCKED_MYSTERY_RE.search(b.name) for b in texts)
            shard_rows = [r for r in rows if r['type'] == '式神碎片']
            secret_rows = [r for r in rows if r['type'] == '秘闻' and r['recommended']
                           and r['qty'] > 0 and r['name']]
            if not shard_rows and not secret_rows:
                if locked_mystery:
                    self.log_info("未解锁的神秘妖怪（击败1次后才显示发现地点，出不了可前往的"
                                  "推荐），关闭详情跳过")
                elif conclusive:
                    stale = [r for r in rows if r['type'] == '秘闻' and r['recommended']
                             and (not r['name'] or r['qty'] <= 0)]
                    note = f"（另有 {len(stale)} 行推荐秘闻因数量/名称未读出被跳过）" if stale else ""
                    self.log_info("当前没有可挑战的式神碎片或推荐秘闻"
                                  f"{note}，关闭详情跳过", screenshot=True)
                else:
                    if any('现世' in b.name for b in texts):
                        self.log_info("现世悬赏（需前往现世消灭），关闭详情跳过")
                    else:
                        self.log_warning("线索区始终未读出任何类型标签（页面异常），按无线索跳过",
                                         screenshot=True)
                if not self._close_detail_or_back():
                    return False
                self.count += 1
                continue

            if not shard_rows:
                # 神秘妖怪类卡：只认带推荐角标的秘闻行，数量最大者场次最少（同数量取靠上行）
                pick = max(secret_rows, key=lambda r: (r['qty'], -r['y']))
                res = self._secret_recommended_battle(pick, remaining=remaining)
                if res is False:
                    return False
                if res == 'stamina':
                    # 体力门禁已关弹窗并退出副本页回列表：收工，剩余卡下轮再打
                    break
                self.count += 1
                continue

            row = max(shard_rows, key=lambda r: r['confidence'])['y']

            # 点该行「前往」：OCR 定位按钮本体点其中心（按钮 x 0.826-0.901、行中心
            # 与常量偏差 ~0.01，固定矩形随机点约两成概率落到按钮外/「推荐」标签上点空）；
            # 以章节页「式神碎片」入口出现为点击生效判据，未进则重新定位再点，最多 3 次
            entry = None
            for _try in range(3):
                go = self.wait_ocr(match=re.compile('^前往$'),
                                   box=self.box_of_screen(0.78, row - 0.05, 0.96, row + 0.05),
                                   raise_if_not_found=False, time_out=3)
                if not go:
                    break
                self.click_box(go[0], after_sleep=1)
                self.log_info("点击「前往」进碎片副本")
                entry = self.wait_ocr(match=re.compile('式神碎片'),
                                      box=self.box_of_screen(0.01, 0.58, 0.17, 0.67),
                                      raise_if_not_found=False, time_out=6)
                if entry:
                    break
                self.log_info("点了「前往」但未进入章节页，重试")
            if not entry:
                self.log_warning("前往碎片副本失败（点「前往」无响应），跳过该卡")
                if not self._close_detail_or_back():
                    return False
                self.count += 1
                continue
            self.click_box(entry[0], after_sleep=1)

            if not self.wait_ocr(match=re.compile('挑战'),
                                 box=self.box_of_screen(0.83, 0.79, 0.94, 0.90),
                                 raise_if_not_found=False, time_out=5):
                self.log_warning("碎片副本页未出现「挑战」，跳过该卡")
                if not self._back_to_wanted():
                    return False
                self.count += 1
                continue
            if self._stamina_recent():
                # 碎片副本耗体力：门禁已关购买弹窗，收工（已打卡数保留，剩余卡下轮再打）
                self._stamina_quit("悬赏碎片副本")
                if not self._back_to_wanted():
                    return False
                break
            self.sleep(1)
            team_name = self._preset_swap_team()
            if team_name:
                # 碎片副本页底部「队伍预设」面板换队出战（同时替换御魂和队伍）；
                # 失败按失败收尾，绝不按当前阵容硬打（未开开关/未填名=不换队直接打）
                group_name = str(self.config.get("Group Name") or "").strip()
                if not self.switch_team_by_page_preset(team_name, group_name=group_name):
                    self.log_warning("碎片副本页「队伍预设」面板换队失败（找不到队伍或面板未响应），结束任务")
                    return False
            # 锁定阵容，下一场可直接开战。换队当场可能重置锁态：补锁等翻转确认；
            # 未换队的续卡自动确认成功后沿用已锁阵容，不再每卡重检
            if team_name:
                self.Lock_team((0.82, 0.66, 0.96, 0.8), confirm=2)
            else:
                self.lock_lineup_while_auto_pending((0.82, 0.66, 0.96, 0.8))
            self.sleep(1)
            self.click_rect_random((0.83, 0.80, 0.93, 0.89))  # 挑战

            state = self.prepare_battle(first_battle=self.trigger_count == 1)
            if not state and self.ocr(match=re.compile('挑战'),
                                      box=self.box_of_screen(0.83, 0.79, 0.94, 0.90)):
                # 挑战点击落空仍留在副本页（战斗未开始无弃场代价）：快速失败，
                # 不再坠入 Find_finish 空等整个 BattleTime 后误报「战斗超时」
                self.log_warning("碎片副本「挑战」点击未生效（按钮仍在），结束任务", screenshot=True)
                return False
            res = self.Find_finish(self.BattleTime)
            if res == 2:
                self.log_warning("战斗失败！！")
                return False
            elif res == 3:
                self.log_warning("战斗超时！！")
                return False
            self.trigger_count += 1
            self.count += 1
            # 从章节返回后，恢复当前页并领取刚完成的悬赏。
            if not self._back_to_wanted():
                return False

        # 全部处理完，收尾再领一轮奖励
        return self._claim_ready() and self.Back_Home()







