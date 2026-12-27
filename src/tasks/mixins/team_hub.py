"""庭院组队大厅的选目标、建队和匹配流程。

大厅左列展开二级菜单时，可能需要先收起菜单才能选中其他目标或滚动。
创建御魂、觉醒队伍时在弹窗复核目标和权限，避免使用弹窗的默认副本。
自动匹配后可能先回庭院排队，也可能直接进入准备、战斗或结算。
"""
import re
import time

from src.tasks.mixins.navigation import HomeNavMixin
from src.tasks.mixins.team_room import TeamRoomMixin


class TeamHubNavigator(TeamRoomMixin):
    """组队大厅通用能力：open_hub / select_target / scroll_column / create_team / auto_match。

    纯机制 Mixin（不声明任何配置，配置归属各业务任务，见 AGENTS §2）；只依赖
    框架原语 ocr/wait_ocr/wait_click_ocr/wait_click_feature/wait_until/ocr_and_click/
    click_box/click_relative/box_of_screen/_swipe/sleep/snapshot/log_*/info_set/frame。
    scroll_column 先滑后收：二级展开挡滚动时点选中主项收起再补滑（误展开可逆自愈）。
    协战房间内的判据与操作（房间存活、队友位有人、点挑战）见 TeamRoomMixin。
    """

    # ── 庭院底栏「组队」入口 ──
    DOCK_TEAM_BOX = (0.32, 0.88, 0.42, 0.99)      # OCR 框：组队文字（中心 0.356,0.931 conf 0.998）
    DOCK_TEAM_TPL_BOX = (0.28, 0.80, 0.42, 1.0)   # Home_Team 模板搜索框（裁片落位 0.325-0.380 框内命中）
    DOCK_HANDLE_POS = (0.94, 0.89)                # 底栏收起时的卷轴手柄（navigation.In_Home 同款；
                                                  # 量测记录保留，点击已改走 HomeNavMixin.DOCK_HANDLE_RECT）
    # ── 大厅页 ──
    HUB_TITLE_BOX = (0.03, 0.02, 0.20, 0.12)      # 页顶「组队」标题（0.102,0.059 conf 1.0）
    # 页脚功能钮随页态变位：全部页有可加入队伍时右下是「创建队伍」，暂无队伍时只有
    # 刷新+「自动匹配」（实测留证：旧页验只认创建队伍，把已打开的大厅误判为进不去）；
    # 选中层页三钮齐。页验认任一功能钮。
    HUB_FOOTER_BOX = (0.30, 0.80, 0.95, 0.94)
    HUB_FOOTER_PATTERN = '创建队伍|自动匹配|智能匹配'
    # 「创建队伍」按钮随底行按钮数变位：全部/御魂/年兽三钮位 (0.837,0.868)，
    # 石距四钮位 (0.685,0.869)（conf 1.0）→ 框加宽到 x0 0.60 盖两态
    # （双态 audit PASS，'自动匹配/智能匹配/自动轮换' 均不误触创建队伍正则）
    CREATE_TEAM_BOX = (0.60, 0.80, 0.95, 0.94)
    LEFT_COL_BOX = (0.12, 0.17, 0.29, 0.97)       # 左玩法列（x0 0.12 避开左下「同心队」贴纸）
    SUB_COL_BOX = (0.30, 0.23, 0.48, 0.81)        # 二级列（158/166 御魂六层 y 0.273-0.741）
    # 二级列的子项文字在列里水平居中；列的位置随客户端版本略有出入（御魂选层比其余靠右一格字）
    SUB_COL_CENTER_BAND = (0.365, 0.42)
    # 队伍列表一行的「副本名」下面紧跟「等级」一行，行距不到子项行距的一半
    SUB_ROW_LEVEL_GAP = 0.07
    _SUB_ENTRY_RE = re.compile(r'[\u4e00-\u9fff]{2,6}')
    TITLE_BOX = (0.28, 0.16, 0.62, 0.245)         # 选中标题（0.379,0.214；y1 0.245 避开二级首项 y0.268）
    # ── 智能匹配 ──
    AUTO_MATCH_TIMEOUT = 120                      # 默认匹配等待上限（秒），调用方可用 wait= 覆盖
    MATCH_BUTTON_BOX = (0.44, 0.80, 0.76, 0.94)   # 底行匹配按钮（186 石距 0.541 / 187-189 0.617 /
                                                  # 166 御魂智能匹配 0.616 全命中；155 负样本不误触）
    MATCH_BUTTON_PATTERN = '自动匹配|智能匹配'      # 御魂叫「智能匹配」，其余玩法叫「自动匹配」
    MATCH_BANNER_BOX = (0.28, 0.01, 0.71, 0.17)   # 主页顶部匹配横幅带（横幅 x 0.274-0.713）
    MATCH_BANNER_PATTERN = '排[队隊]|前方约有'      # 横幅副行「前方约有0排队......」（190 conf 0.889）；
                                                  # 排队/前方约有为横幅专属文案，公告/货币数字不误触
                                                  # （155/176 负样本 audit 不命中）
    MATCH_BANNER_CLOSE_POS = (0.662, 0.075)       # 横幅 X 取消钮（190 亮 X 像素实测中心；量测记录保留，
                                                  # 点击已改走下方 MATCH_BANNER_CLOSE_RECT）
    MATCH_BANNER_CLOSE_RECT = (0.652, 0.065, 0.672, 0.085)  # 同钮的矩形随机点击口径
    MATCH_CONFIRM_BAND = (0.31, 0.50, 0.69, 0.79)  # 取消匹配确认弹窗按钮带（全游戏确认弹窗同版式口径，
                                                  # 出现才点，未实测 NEEDS LIVE）
    BANNER_APPEAR_WAIT = 15                       # 点匹配后等横幅出现/直接进房的时间（秒）
    BANNER_GONE_GRACE = 8                         # 横幅消失（进房动画/结算跳转）后再等房间的宽限（秒）
    # 上一次取消匹配之后横幅是不是确认消失了：点了 X 不等于取消成功，要重排的调用方先看它
    _match_cancel_confirmed = False
    # ── 创建队伍弹窗 ──
    DLG_TITLE_BOX = (0.38, 0.12, 0.62, 0.20)      # 弹窗标题「创建队伍」（0.499,0.156 conf 1.0）
    PRESELECT_BAND = (0.23, 0.385, 0.77, 0.44)    # 三列选中行（156 默认值 / 159 已继承，y 0.414-0.418）
    PRIVATE_BOX = (0.57, 0.66, 0.80, 0.75)        # 「✅不公开（仅邀请）」（0.678,0.705 conf 0.982）
    PRIVATE_CHECK_PATCH = (0.588, 0.686, 0.610, 0.720)  # 蓝勾色块（选中 0.6354 / 所有人圆点 0.0）
    CREATE_BTN_BOX = (0.60, 0.76, 0.76, 0.88)     # 「创建」（0.684,0.821）
    CANCEL_BTN_BOX = (0.24, 0.76, 0.40, 0.88)     # 「取消」（0.313,0.821）
    # 房间标题判据 ROOM_TITLE_BOX/ROOM_TITLE_PATTERN 单源于 BuffBattleTask（真蛇场景房间同款）
    # OCR 形近字变体（实测）：158 标题/二级列与 166 标题把「虚无」读作繁体「虛无」
    # （166 标题实测 conf 0.918『御魂虛无』，全等/无变体正则必漏）；且读法在 虚无/虛无
    # 间摆动（53/158=虛无 0.75、166=虚无 0.814），补 无→[无無] 防第三种简繁混排读法
    # （各大厅项名均不含「无」，无副作用）
    # 妖气封印选中「日和坊」后标题读作「妖气封印目和坊」（毛笔字 日→目，conf 1.0），二级列里仍读对
    CHAR_VARIANTS = {'虚': '[虚虛]', '无': '[无無]', '日': '[日目]'}

    # ---------- 对外流程 ----------

    def open_hub(self):
        """庭院底栏「组队」进组队大厅（154→155）：Home_Team 模板主链 + OCR 兜底双链。

        双链全落空=底栏多半收起，点右缘卷轴手柄展开后再试（In_Home 同款）；
        已点中「组队」但页验失败多为加载慢，只重试页验不再点手柄（展开态点手柄
        是否收起底栏无实证，不盲点）。以页顶「组队」标题 + 右下「创建队伍」双信号
        页验（conf 均 1.0）。成功后停留在大厅页，失败留证返回 False。"""
        touched = False
        for attempt in range(3):
            if attempt == 1 and not touched:
                # 复用 HomeNavMixin 的手柄矩形随机口径（类限定引用，不依赖混入方的 MRO）
                self.click_rect_random(HomeNavMixin.DOCK_HANDLE_RECT, after_sleep=1)
            if self.wait_click_feature('Home_Team', threshold=0.8,
                                       box=self.box_of_screen(*self.DOCK_TEAM_TPL_BOX),
                                       raise_if_not_found=False, time_out=1.5, after_sleep=1.5):
                touched = True
                self.info_set("步骤", "进入组队大厅")
            elif self.ocr_and_click(['组队'], box=self.box_of_screen(*self.DOCK_TEAM_BOX),
                                    time_out=1.5, after_sleep=1.5):
                touched = True
                self.log_info('OCR 兜底点击底栏「组队」')
                self.info_set("步骤", "进入组队大厅")
            else:
                continue
            if self._wait_hub_page():
                return True
        self.snapshot('组队大厅-庭院底栏进不去')
        return False

    # ── 左列选目标 ──
    # 左列约 17 项（全部~真·八岐大蛇）、一屏约 7 项半、一滑约 5-6 项：石距/年兽/
    # 金币/经验妖怪都在第二屏之外。滚动预算独立于点击复核，避免深目标把尝试次数
    # 耗光（旧实现 3 次尝试滚动与复核共享，2 滑后无复核余量）。
    SELECT_MAX_SWIPES = 4
    SELECT_ATTEMPTS = 8

    def select_target(self, item, sub_item=None):
        """大厅左列点选目标（有二级项继续点子项），点击后以标题复核选中态。

        标题判据（158/164/165/166/167 五态实测）：标题=当前选中「主项+子项」
        （如「御魂悲鸣」，无分隔空格），收起态仍在 → 目标项选中复核以标题为准；
        选中态暖黄背景 r-b 实测 96-129、未选中 30-39 可作备用色判据。
        大厅记着上一次的选择：标题已经是目标就直接返回，一下都不点——二级列开着的时候
        点主项是把它收起，白点一下，后面的子项也就没处点了。点完主项标题已经是目标
        （子项沿用上次的）时同样不再点子项。
        首次点击后复核失败=多半只是收起了别的二级，再点一次；
        目标不在第一屏时滚动查找（SELECT_MAX_SWIPES 滑或到底为止）。
        列表可能被上一次任务留在中段：先回顶（途中顺手识别，见到目标即停）再从上往下找，
        否则上方的项目永远滚不进视野。失败留证返回 False。
        """
        if self._target_confirmed(item, sub_item):
            return True
        swipes = 0
        self._return_column_to_top(item)
        for _attempt in range(self.SELECT_ATTEMPTS):
            hit = self._find_column_item(item, self.LEFT_COL_BOX)
            if hit is None:
                if swipes >= self.SELECT_MAX_SWIPES or not self.scroll_column():
                    break  # 滚动预算用完或已到底仍无目标
                swipes += 1
                continue
            self.click_box(hit, after_sleep=0.8)
            if self._target_confirmed(item, sub_item):
                return True
            if not self._target_confirmed(item, None):
                continue  # 首击可能只收起了其他二级，复核失败就再点
            if sub_item is None or (self._click_sub_item(sub_item)
                                    and self._target_confirmed(item, sub_item)):
                return True
        self.snapshot(f'组队大厅-选不中目标{item}{sub_item or ""}')
        return False

    def scroll_column(self):
        """左列下滚一页，返回是否滚动过（True=可能还有下一页，调用方可继续滚）。

        滑动前后列文字无变化=到底或被二级挡住（Wanted 翻页/寮结界 149-151 同口径）。
        实测口径：二级展开时第一滑只会收起二级（左列纹丝不动），第二滑才真正滚动——
        所以一滑无变化时先看二级列：仍展开才点选中主项收起再补滑；已被这一滑收起
        就直接补滑，绝不再点主项（收起态点主项会重新展开二级，下一滑又只收起，
        滚动永远走不到，金币妖怪「选不中目标」事故实测 16:11）。两滑均无变化按到底
        保守返回 False（宁可失败不误点）。"""
        return self._scroll_column((0.82, 0.28))

    def scroll_column_up(self, stop=None):
        """左列上滚一页（scroll_column 的方向镜像，二级处理与到底判定同口径），返回是否
        滚动过。stop 给出时每滑一次后调用，返回 True 表示目标已在列内、提前停（回顶途中
        顺手识别）——返回值只表示「这一页滚动了」，是否见到目标由调用方自己再查。"""
        return self._scroll_column((0.28, 0.82), stop)

    def _scroll_column(self, travel, stop=None):
        """按 travel=(起点 y, 终点 y) 在左列滑一页。指纹变了=滚动过；没变多半是二级
        挡着（见 scroll_column 实测口径），收起后补滑一次；仍没变按到底/被挡返回 False。"""
        y_from, y_to = travel
        before = self._column_signature()
        self._swipe(0.20, y_from, 0.20, y_to, 0.5)
        self.sleep(0.6)
        if stop is not None and stop():
            return True
        if self._column_signature() != before:
            return True
        if self._submenu_open() and not self._collapse_open_submenu():
            return False
        self._swipe(0.20, y_from, 0.20, y_to, 0.5)
        self.sleep(0.6)
        if stop is not None and stop():
            return True
        return self._column_signature() != before

    def _return_column_to_top(self, item):
        """左列回顶，途中每滚一页就在列内找目标，找到即停。返回是否在列内看到了目标。
        目标已在屏内、或列首项「全部」仍在屏内（列表没被滚动过）时不滑动，常见路径零开销。
        滑动上限 SELECT_MAX_SWIPES：指纹不变（到顶）会提前结束，上限只防列表卡住空转。"""
        def spotted():
            return self._find_column_item(item, self.LEFT_COL_BOX) is not None

        if spotted() or self._find_column_item('全部', self.LEFT_COL_BOX):
            return True
        for i in range(self.SELECT_MAX_SWIPES):
            self.log_info(f'左列回顶：第 {i + 1}/{self.SELECT_MAX_SWIPES} 轮')
            # scroll_column_up 的 stop 只是省掉「指纹没变」后的收二级补滑；是否见到目标在这里判定
            if not self.scroll_column_up(stop=spotted) or spotted():
                break
        return spotted()

    def _submenu_open(self):
        """二级列是否展开：列里至少两行子项才算开。子项是在列里水平居中的纯汉字短行，一行一项。
        收起态这块区域是队伍列表，一行队伍的「副本名」下面紧跟着「等级」一行；弹窗上的选项
        偏在左侧、带着标点或数字——都不算子项。只数文字行数不行的：列表里有队伍时收起态
        也有两三行文字，会被当成二级列还开着，该展开的不展开、在队伍列表上空翻。"""
        frame = getattr(self, 'frame', None)
        h, w = frame.shape[:2] if frame is not None else (1, 1)
        rows = [(hit, self._norm(hit.name or ''), (hit.y + hit.height / 2) / h)
                for hit in self.ocr(box=self.box_of_screen(*self.SUB_COL_BOX)) or []]
        entries = 0
        for hit, text, cy in rows:
            cx = (hit.x + hit.width / 2) / w
            if not self._SUB_ENTRY_RE.fullmatch(text) \
                    or not self.SUB_COL_CENTER_BAND[0] <= cx <= self.SUB_COL_CENTER_BAND[1]:
                continue
            if any(0 < other_cy - cy <= self.SUB_ROW_LEVEL_GAP and '等级' in other_text
                   for _hit, other_text, other_cy in rows):
                continue  # 队伍行的「副本名」
            entries += 1
        return entries >= 2

    def create_team(self, item, sub_item=None):
        """点「创建队伍」→ 校验弹窗继承预选（156 默认值 vs 159 继承实证）→ 复核
        「不公开(仅邀请)」→ 点创建 → 等「协战队伍」房间。任一步失败留证
        返回 False（失败即败；预选未继承时点取消收起弹窗再返回，大厅页保持干净）。"""
        if not self._open_create_dialog():
            self.snapshot('组队大厅-找不到创建队伍按钮')
            return False
        if not self.wait_ocr(match=re.compile('创建队伍'), box=self.box_of_screen(*self.DLG_TITLE_BOX),
                             raise_if_not_found=False, time_out=4):
            self.snapshot('组队大厅-创建队伍弹窗未打开')
            return False
        band = self._norm(self._ocr_text(self.PRESELECT_BAND))
        # 继承校验与 _target_confirmed 同口径（形近字变体正则）：「虚无」读法在
        # 虚无/虛无间摆动实测（166 标题=虛 0.946 / 二级列=虚 0.856），原文 not-in
        # 判定会把读作「虛无」的已继承选中行误判为未继承 → 点取消建队失败
        inherited = bool(self._name_regex(item).search(band)) and (
            sub_item is None or bool(self._name_regex(sub_item).search(band)))
        if not inherited:
            self.log_warning(f'弹窗未继承预选（当前选中行：{band}）')
            self.snapshot(f'组队大厅-弹窗未继承预选{item}{sub_item or ""}')
            self.ocr_and_click(['取消'], box=self.box_of_screen(*self.CANCEL_BTN_BOX),
                               time_out=2, after_sleep=0.8)
            return False
        if not self._set_private_checked(self.PRIVATE_BOX, self.PRIVATE_CHECK_PATCH,
                                         snapshot_prefix='组队大厅'):
            return False
        return self._click_create_and_enter_room(self.CREATE_BTN_BOX, snapshot_prefix='组队大厅')

    def _wait_matched_landing(self):
        """结算后等待转场，确认回到大厅或庭院再匹配下一队。"""
        def landing():
            if self._still_in_room():
                return 'room'
            if state := self._match_fight_page():
                return state
            if self._hub_page_visible() or self._find_home_features():
                return 'rejoin'

        page = self.wait_until(landing, time_out=self.BANNER_GONE_GRACE, settle_time=0,
                               raise_if_not_found=False, post_action=lambda: self.sleep(0.3))
        if not page:
            self.log_warning('结算后未识别到房间、下场战斗、组队大厅或庭院', screenshot=True)
        return page

    def auto_match(self, item, sub_item=None, wait=None, on_selected=None):
        """在大厅匹配目标。确认已进房或开战后返回，排队超时则取消。
        途中的每一拍（进了大厅、选好目标、排队等待里）都会问一次 _match_interrupt（有这一手的玩法
        自己定义，见 MatchedRoomBattleMixin）：它有话就说，返回什么这里就原样返回什么，不再匹配。"""
        if wait is None:
            wait = self.AUTO_MATCH_TIMEOUT
        interrupt = getattr(self, '_match_interrupt', None)
        if not self.open_hub():
            return False
        if interrupt and (page := interrupt()) is not None:
            return page
        if not self.select_target(item, sub_item):
            return False
        if interrupt and (page := interrupt()) is not None:
            return page
        if on_selected is not None:
            on_selected()
            # 入场幂等否决：钩子置位收工标记=今日已打完，
            # 不再点「自动匹配」（标记由调用方循环消费后按完成收工）
            if getattr(self, '_attempts_exhausted', False):
                self.log_info('入场检查否决匹配（今日次数已用完）')
                return False
        self.info_set("步骤", "自动匹配")
        if not self.wait_click_ocr(match=re.compile(self.MATCH_BUTTON_PATTERN),
                                   box=self.box_of_screen(*self.MATCH_BUTTON_BOX),
                                   raise_if_not_found=False, time_out=4, after_sleep=2):
            self.snapshot(f'组队大厅-找不到匹配按钮{item}{sub_item or ""}')
            return False
        self.log_info(f'已点击「自动匹配」，等待匹配横幅（上限 {wait:g} 秒）')

        banner_box = self.box_of_screen(*self.MATCH_BANNER_BOX)
        banner_pattern = re.compile(self.MATCH_BANNER_PATTERN)
        toast_veto = getattr(self, '_attempts_toast_veto', None)
        landing_deadline = time.monotonic() + self.BANNER_APPEAR_WAIT
        queue_deadline = None
        while True:
            banner = bool(self.ocr(match=banner_pattern, box=banner_box))
            if interrupt and (page := interrupt(queued=banner)) is not None:
                return page
            if toast_veto and toast_veto():
                return False
            if self._time_up():
                # 挑战时限到了：横幅还挂着就先取消，别让匹配在后台继续；按没排到收尾，
                # 调用方按时限收工，不再重排
                self.log_info("挑战时限已到，不再等待匹配")
                if banner and self._cancel_match():
                    return True     # 取消的路上匹配成功了：人已经在队里，这一场照打
                return False
            now = time.monotonic()
            if banner and queue_deadline is None:
                queue_deadline = now + wait
            if banner and now < queue_deadline:
                landing_deadline = None
            else:
                if self._room_title_on() or self._match_fight_page():
                    self.log_info('已匹配到队伍')
                    return True
                if banner and self.ocr(match=banner_pattern, box=banner_box):
                    self.log_warning(f'匹配等待 {wait:g} 秒超时，取消匹配')
                    return self._cancel_match()
                if landing_deadline is None:
                    landing_deadline = now + self.BANNER_GONE_GRACE
                elif now >= landing_deadline:
                    reason = '横幅未出现' if queue_deadline is None else '横幅消失且未进房'
                    self.snapshot(f'自动匹配-{reason}{item}{sub_item or ""}')
                    self.log_warning('未确认匹配已进入房间、准备页、战斗或结算')
                    return False
            self.sleep(0.5)

    def _match_landed(self):
        """这一帧上匹配有没有把人送进去：房间标题画出来了，或者房主手快、人一进房战就开了
        （准备页 / 战斗 / 结算）；都没有返回 None。"""
        return 'room' if self._room_title_on() else self._match_fight_page()

    def _cancel_match(self):
        """点匹配横幅 X 取消匹配，容错确认弹窗并复核横幅消失。返回 True=取消的路上匹配已经成功、
        人进了房（或房主手快已经开战），调用方按匹配成功接着走；False=没进房。
        横幅是不是确认消失了记在 _match_cancel_confirmed 上——要再排一次的调用方得看它，
        横幅还在说明匹配可能仍在后台进行，再点「自动匹配」会打架。
        点 X 到点「确定」之间隔着一两秒，正好撞上匹配成功也不奇怪：横幅自己没了、人进了房，
        叉叉点了白点，弹窗里那个「确定」也未必是取消匹配的。所以点 X 前后、点了「确定」之后
        都先看人落在哪，进了房就不再当取消成功——原先只看横幅在不在，进了房横幅一样消失，
        任务当自己取消成功又去排队，人在房里打完了一整场它都不知道。"""
        self._match_cancel_confirmed = False
        if page := self._match_landed():
            return self._match_raced(page)
        self.click_rect_random(self.MATCH_BANNER_CLOSE_RECT, after_sleep=1)
        if page := self._match_landed():
            return self._match_raced(page)
        # 全游戏确认弹窗同版式（§1 定论）：出现「确定/确认」才点，未弹直接过
        if self.ocr_and_click(['确定', '确认'], box=self.box_of_screen(*self.MATCH_CONFIRM_BAND),
                              time_out=2, after_sleep=0.8):
            self.log_info('取消匹配确认弹窗已确认')
        if page := self._match_landed():
            return self._match_raced(page)
        if self.wait_until(lambda: not self._match_banner_on(),
                           time_out=3, settle_time=0, raise_if_not_found=False):
            self.log_info('已取消匹配（横幅消失）')
            self._match_cancel_confirmed = True
            return False
        self.click_rect_random(self.MATCH_BANNER_CLOSE_RECT, after_sleep=1)
        if page := self._match_landed():
            return self._match_raced(page)
        if not self._match_banner_on():
            self.log_info('补点一次后取消匹配（横幅消失）')
            self._match_cancel_confirmed = True
            return False
        self.snapshot('自动匹配-取消后横幅仍在')
        self.log_warning('取消匹配后横幅仍未消失，匹配可能仍在后台进行')
        return False

    def _match_raced(self, page):
        self.log_info("取消匹配的时候匹配已经成功了，"
                      + ("房主已经开战，接着打" if page != 'room' else "不取消了，进房接着打"))
        return True

    # ---------- 内部步骤 ----------

    def _match_banner_on(self):
        """这一帧上匹配横幅在不在（庭院顶部「前方约有N排队」那一条）。"""
        return self._match_banner_on_frame(self.frame)

    def _match_banner_on_frame(self, frame):
        return bool(self.ocr(match=re.compile(self.MATCH_BANNER_PATTERN),
                             box=self.box_of_screen(*self.MATCH_BANNER_BOX), frame=frame))

    def _stop_cancel_button(self, frame):
        """手动停止后的退场识别来问：庭院里还挂着匹配横幅就先取消匹配——第一拍点横幅的叉叉，
        确认弹窗出来再点「确定」。不取消的话匹配在后台继续，人会被拉进别人的队。返回该点的键，
        没有横幅返回 None。"""
        if not self._match_banner_on_frame(frame):
            return None
        hits = self.ocr(match=re.compile('^(确定|确认)$'), box=self.box_of_screen(*self.MATCH_CONFIRM_BAND),
                        frame=frame)
        if hits:
            return hits[0]
        self.log_info('已停止，匹配还在排队，先取消匹配')
        return self.box_of_screen(*self.MATCH_BANNER_CLOSE_RECT)

    def _open_create_dialog(self):
        return self.wait_click_ocr(match=re.compile('创建队伍'), box=self.box_of_screen(*self.CREATE_TEAM_BOX),
                                   raise_if_not_found=False, time_out=4, after_sleep=1)

    def _wait_hub_page(self, time_out=6):
        return bool(self.wait_until(self._hub_page_visible, time_out=time_out, settle_time=0,
                                    raise_if_not_found=False))

    def _hub_page_visible(self):
        """同时看到页顶「组队」标题和页脚功能钮时才认定在大厅（页脚钮随页态在
        创建队伍/自动匹配/智能匹配间变位，任一在场即可）。"""
        return bool(self.ocr(match=re.compile('组队'), box=self.box_of_screen(*self.HUB_TITLE_BOX))
                    and self.ocr(match=re.compile(self.HUB_FOOTER_PATTERN),
                                 box=self.box_of_screen(*self.HUB_FOOTER_BOX)))

    def _recover_disbanded_room(self):
        """开战前已回到大厅或庭院时，从庭院开始下一次匹配。"""
        if self._hub_page_visible():
            self.Back_Home()
        elif not self._find_home_features():
            return False
        self.log_info('房间已解散，重新匹配')
        return True

    def _find_column_item(self, item, box):
        """在指定列 OCR 找目标项，返回首个命中框（框架按 y 排序）；无命中返回 None。"""
        hits = self.ocr(match=self._name_regex(item), box=self.box_of_screen(*box)) or []
        return hits[0] if hits else None

    def _click_sub_item(self, sub_item, retries=2):
        """在二级列点选子项：只点整行就是子项名的那一行（层名、妖灵名都是整行的）。按名字搜
        会搜到队伍列表里的「主项+子项」，点到的是别人的队伍。列未展开/子项未出现时短暂
        重试（面板展开动画）。"""
        hit = None
        wanted = self._name_regex(sub_item)
        for _ in range(retries):
            hit = next((box for box in self.ocr(box=self.box_of_screen(*self.SUB_COL_BOX)) or []
                        if wanted.fullmatch(self._norm(box.name or ''))), None)
            if hit is not None:
                break
            self.sleep(0.5)
        if hit is None:
            return False
        self.click_box(hit, after_sleep=0.8)
        return True

    def _target_confirmed(self, item, sub_item):
        """标题复核选中态：标题含主项（有子项时再含子项，容忍形近字变体）。"""
        text = self._norm(self._ocr_text(self.TITLE_BOX))
        if not text:
            return False
        if not self._name_regex(item).search(text):
            return False
        return sub_item is None or bool(self._name_regex(sub_item).search(text))

    def _collapse_open_submenu(self):
        """尽力收起已展开的二级（点标题前缀匹配到的左列主项；167=收起后标题仍在）。

        标题格式=「主项子项」，去空格/括号后前缀匹配左列项名
        定位主项；标题为「全部」或匹配不到主项（如主项已滚出可视列）时不点击。
        切换语义已实证（金币妖怪选不中事故，实测 16:11）：展开态点主项收起、
        收起态点主项会重新展开，且二级展开时左列一滑只会收起二级——调用方必须
        先用 _submenu_open 确认二级真的开着才可点，否则会把刚收起的二级再打开。"""
        title = self._norm(self._ocr_text(self.TITLE_BOX))
        if not title or title == '全部':
            return False
        hits = self.ocr(box=self.box_of_screen(*self.LEFT_COL_BOX)) or []
        best = None
        for h in hits:
            name = self._norm(h.name or '')
            if len(name) >= 2 and title.startswith(name) and (best is None or len(name) > len(self._norm(best.name or ''))):
                best = h
        if best is None:
            return False
        self.click_box(best, after_sleep=0.6)
        return True

    def _column_signature(self, box=None):
        """列指纹：命中文字 + 归一化中心坐标元组（到底判定=滑动前后指纹不变）。默认左玩法列。"""
        frame = getattr(self, 'frame', None)
        h, w = frame.shape[:2] if frame is not None else (1, 1)
        hits = self.ocr(box=self.box_of_screen(*(box or self.LEFT_COL_BOX))) or []
        return tuple((round((b.x + b.width / 2) / w, 3), round((b.y + b.height / 2) / h, 3), b.name)
                     for b in hits)

    # _private_confirmed/_blue_patch_checked 共享实现下沉在 BuffBattleTask
    # （真蛇场景建队弹窗链也要用），缺省几何取本类 PRIVATE_* 常量。

    def _ocr_text(self, box):
        """框内全量 OCR 拼接文本（match=None 全读，框架单帧语义）。"""
        hits = self.ocr(box=self.box_of_screen(*box)) or []
        return ''.join(b.name or '' for b in hits)

    @classmethod
    def _norm(cls, text):
        """标题/列文字归一化：去空白与全半角括号（155 左列『探索 （困难)』与
        164 标题『探索（困难）第二十八章』括号/空格形态不一致，实测需归一后比对）。"""
        return re.sub(r'[\s（）()·]', '', text or '')

    @classmethod
    def _name_regex(cls, name):
        """目标名正则：套用实测形近字变体（虚→[虚虛]）。"""
        return re.compile(''.join(cls.CHAR_VARIANTS.get(ch, re.escape(ch)) for ch in name))
