"""庭院组队大厅的选目标、建队和匹配流程。

大厅左列展开二级菜单时，可能需要先收起菜单才能选中其他目标或滚动。
创建御魂、觉醒队伍时在弹窗复核目标和权限，避免使用弹窗的默认副本。
自动匹配后可能先回庭院排队，也可能直接进入准备、战斗或结算。
"""
import re
import time

from src.tasks.mixins.navigation import HomeNavMixin


class TeamHubNavigator:
    """组队大厅通用能力：open_hub / select_target / scroll_column / create_team / auto_match。

    纯机制 Mixin（不声明任何配置，配置归属各业务任务，见 AGENTS §2）；只依赖
    框架原语 ocr/wait_ocr/wait_click_ocr/wait_click_feature/wait_until/ocr_and_click/
    click_box/click_relative/box_of_screen/_swipe/sleep/snapshot/log_*/info_set/frame。
    scroll_column 先滑后收：二级展开挡滚动时点选中主项收起再补滑（误展开可逆自愈）。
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
    # ── 创建队伍弹窗 ──
    DLG_TITLE_BOX = (0.38, 0.12, 0.62, 0.20)      # 弹窗标题「创建队伍」（0.499,0.156 conf 1.0）
    PRESELECT_BAND = (0.23, 0.385, 0.77, 0.44)    # 三列选中行（156 默认值 / 159 已继承，y 0.414-0.418）
    PRIVATE_BOX = (0.57, 0.66, 0.80, 0.75)        # 「✅不公开（仅邀请）」（0.678,0.705 conf 0.982）
    PRIVATE_CHECK_PATCH = (0.588, 0.686, 0.610, 0.720)  # 蓝勾色块（选中 0.6354 / 所有人圆点 0.0）
    CREATE_BTN_BOX = (0.60, 0.76, 0.76, 0.88)     # 「创建」（0.684,0.821）
    CANCEL_BTN_BOX = (0.24, 0.76, 0.40, 0.88)     # 「取消」（0.313,0.821）
    # ROOM_TITLE_BOX/ROOM_TITLE_PATTERN 单源于 BuffBattleTask（真蛇场景房间同款）
    # OCR 形近字变体（实测）：158 标题/二级列与 166 标题把「虚无」读作繁体「虛无」
    # （166 标题实测 conf 0.918『御魂虛无』，全等/无变体正则必漏）；且读法在 虚无/虛无
    # 间摆动（53/158=虛无 0.75、166=虚无 0.814），补 无→[无無] 防第三种简繁混排读法
    # （各大厅项名均不含「无」，无副作用）
    CHAR_VARIANTS = {'虚': '[虚虛]', '无': '[无無]'}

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
        首次点击后复核失败=多半只是收起了别的二级，再点一次；
        目标不在第一屏时滚动查找（SELECT_MAX_SWIPES 滑或到底为止）。
        列表可能被上一次任务留在中段：先回顶（途中顺手识别，见到目标即停）再从上往下找，
        否则上方的项目永远滚不进视野。失败留证返回 False。
        """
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
            if not self._target_confirmed(item, None):
                continue  # 首击可能只收起了其他二级，复核失败就再点
            if sub_item is None:
                return True
            if self._click_sub_item(sub_item) and self._target_confirmed(item, sub_item):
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
        """二级列是否展开：列出 ≥2 行子项才算开。收起态该列只剩贴边噪声单行
        （收起帧与金币妖怪「暂无队伍」失败留证同口径均为 1 行），开态均为六行。"""
        hits = self.ocr(box=self.box_of_screen(*self.SUB_COL_BOX)) or []
        return len(hits) >= 2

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

    def _match_battle_state(self):
        if state := self.battle_entry_state():
            return state
        return 'settled' if self._battle_clear_time_visible() else None

    def _match_fight_page(self):
        """房主可能已经开战。只识别当前页，点鼓和结算交给单场流程。"""
        if state := self._match_battle_state():
            return state
        return 'prep' if self.ready_drum_button() else None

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
        """在大厅匹配目标。确认已进房或开战后返回，排队超时则取消。"""
        if wait is None:
            wait = self.AUTO_MATCH_TIMEOUT
        if not self.open_hub():
            return False
        if not self.select_target(item, sub_item):
            return False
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
            if toast_veto and toast_veto():
                return False
            now = time.monotonic()
            if banner and queue_deadline is None:
                queue_deadline = now + wait
            if banner and now < queue_deadline:
                landing_deadline = None
            else:
                if self._still_in_room() or self._match_fight_page():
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

    def _cancel_match(self):
        """点匹配横幅 X 取消匹配，容错确认弹窗并复核横幅消失。"""
        self.click_rect_random(self.MATCH_BANNER_CLOSE_RECT, after_sleep=1)
        # 全游戏确认弹窗同版式（§1 定论）：出现「确定/确认」才点，未弹直接过（NEEDS LIVE）
        if self.ocr_and_click(['确定', '确认'], box=self.box_of_screen(*self.MATCH_CONFIRM_BAND),
                              time_out=2, after_sleep=0.8):
            self.log_info('取消匹配确认弹窗已确认')
        if self.wait_until(lambda: not self.ocr(match=re.compile(self.MATCH_BANNER_PATTERN),
                                                box=self.box_of_screen(*self.MATCH_BANNER_BOX)),
                           time_out=3, settle_time=0, raise_if_not_found=False):
            self.log_info('已取消匹配（横幅消失）')
            return False
        self.click_rect_random(self.MATCH_BANNER_CLOSE_RECT, after_sleep=1)
        if not self.ocr(match=re.compile(self.MATCH_BANNER_PATTERN),
                        box=self.box_of_screen(*self.MATCH_BANNER_BOX)):
            self.log_info('补点一次后取消匹配（横幅消失）')
            return False
        self.snapshot('自动匹配-取消后横幅仍在')
        self.log_warning('取消匹配后横幅仍未消失，匹配可能仍在后台进行')
        return False

    # ---------- 内部步骤 ----------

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

    def _still_in_room(self):
        """房间存活判据：左上「协战队伍」标题（同框实测 conf 1.0）。
        匹配连战循环的散房判定与建队路收尾共用（连战定版单源）。"""
        return bool(self.ocr(match=re.compile(self.ROOM_TITLE_PATTERN),
                             box=self.box_of_screen(*self.ROOM_TITLE_BOX)))

    # ── 协战房间房主开战 ──
    # 右下「挑战」金态（有队友可点）/灰态（无队友）模板都能命中（manual_HubRoom_*
    # 实帧 0.984/0.951），单看模板分不清可点与否；灰态中央有「需要有队友才能开始
    # 战斗」提示（实帧 OCR conf 1.00），以该文案为不可点判据（金态同框无此文案）。
    ROOM_CHALLENGE_BOX = (0.89, 0.78, 1.0, 1.0)   # 房间右下「挑战」（与组队副本基类同值）
    ROOM_GREY_TIP_RE = re.compile('需要有队友')
    ROOM_GREY_TIP_BOX = (0.30, 0.28, 0.68, 0.42)  # 灰键提示文案（实帧 x 0.380-0.615, y 0.307-0.363）

    def room_start_grey(self):
        """房主视角右下「挑战」是否为灰键（房间里还没有队友，点了无效）。"""
        return bool(self.ocr(match=self.ROOM_GREY_TIP_RE,
                             box=self.box_of_screen(*self.ROOM_GREY_TIP_BOX)))

    def click_room_challenge(self):
        """点击房主右下「挑战」（模板命中框中心）。返回是否命中按钮。"""
        hit = self.find_one('Challenge_Featrue', threshold=0.7,
                            box=self.box_of_screen(*self.ROOM_CHALLENGE_BOX))
        if not hit:
            return False
        self.click_box(hit, after_sleep=1)
        return True

    def wait_room_start_clickable(self, timeout):
        """等待房间「挑战」变为可点（队友入队）。
        返回 'clickable'|'dissolved'|'limit'|None（超时仍灰或无按钮）。"""
        def state():
            if self._stamina_recent() or self._time_up():
                return 'limit'
            if not self._still_in_room():
                return 'dissolved'
            # 先查模板再判灰：按钮不存在时省掉灰键 OCR
            if self.find_one('Challenge_Featrue', threshold=0.7,
                             box=self.box_of_screen(*self.ROOM_CHALLENGE_BOX)) \
                    and not self.room_start_grey():
                return 'clickable'
            return None

        return self.wait_until(state, time_out=timeout, settle_time=0, raise_if_not_found=False,
                               post_action=lambda: self.sleep(0.5))

    def _click_sub_item(self, sub_item, retries=2):
        """在二级列点选子项；列未展开/子项未出现时短暂重试（面板展开动画）。"""
        hit = None
        for _ in range(retries):
            hit = self._find_column_item(sub_item, self.SUB_COL_BOX)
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

    def _column_signature(self):
        """左列指纹：命中文字 + 归一化中心坐标元组（到底判定=滑动前后指纹不变）。"""
        frame = getattr(self, 'frame', None)
        h, w = frame.shape[:2] if frame is not None else (1, 1)
        hits = self.ocr(box=self.box_of_screen(*self.LEFT_COL_BOX)) or []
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
