"""好友邀请与等人进队（FriendInviterMixin）：协战队伍「邀请好友」的查找/选人/确认链，
开战前的好友就位等待，以及首场后的默认邀请询问。

只有组队类任务（组队副本/妖气/探索队员）使用。房间内的判据与操作来自 TeamRoomMixin
（须同时混入；探索队员只用邀请链，不碰房间）；依赖框架原语 wait_click_ocr/wait_ocr/
ocr_and_click/click_relative/ocr/wait_until/box_of_screen/log_*（raise_if_not_found
缺省即 False，显式标注口径）。
"""
import re
import time

from src.task_settings import show_when


class FriendInviterMixin:
    """协战队伍邀请好友与等人进队。配置键由各任务基类在 default_config 里声明
    （Friend 1/Friend 2 与各自的所在页签、FindMode 必有，Team Wait/Default Invite 可选），
    这里只负责身份下拉、类型和显隐的接线。"""

    # 邀请页签默认优先级（调用方以 FindMode 配置指定 first）。
    # 「最近」页签在协战邀请面板不存在（仅 好友/寮友/跨区）：配置项保留做旧档
    # 兼容，但不再进搜索列表——默认「最近」时直接按列表顺序搜，免去每轮先空等 6s 死页签
    FINDMODE_TABS = ["好友", "跨区", "寮友"]
    FINDMODE_OPTIONS = ("最近", "好友", "跨区", "寮友")      # FindMode 下拉的选项，「最近」留给旧档
    # 每位好友的所在页签（配置键 "Friend N Tab"，两位可以不一样）：名字不在当前页签时要
    # 白等到超时才换下一页，跨区的好友排在这之后。选对了直接去那一页找
    FRIEND_TAB_OPTIONS = ("自动", "好友", "跨区", "寮友")
    FRIEND_TAB_AUTO = "自动"
    FRIEND_TAB_DESCRIPTION = ("这位好友在邀请面板的哪个页签：选对就直接去那一页找，最快；"
                             "选「自动」按「寻找队友模式」的顺序找。这一页里没找到时仍会到其余页签找一遍")
    FINDMODE_DESCRIPTION = ("邀请好友时先搜哪一页签，没找到再依次搜其余页签（最近/好友/跨区/寮友）；"
                           "邀请面板无「最近」页签，选「最近」时直接按列表顺序搜。"
                           "给队友单独指定了页签的，以单独指定的为先")
    # 协战房间「+」空位逐位点击点（三人房第 1 位 c≈(0.504,0.354)、第 2 位 c≈(0.831,0.350)，
    # 共用一点会把第 2 次邀请点在队友 1 头像上）与该位队友的昵称牌区域（整位框，长昵称
    # 不会被裁掉；与 TeamRoomMixin.TEAM_SLOT_BOXES 同框）；五人房由妖气基类覆写
    INVITE_SLOT_POINTS: tuple[tuple[float, float], ...] = ((0.50, 0.35), (0.83, 0.35))
    INVITE_CONFIRM_BOXES: tuple[tuple[float, float, float, float], ...] = (
        (0.39, 0.07, 0.62, 0.28),
        (0.72, 0.10, 0.94, 0.29),
    )
    # 队长等好友就位：「等好友时长」总窗口（秒）内填了的好友全部进队才开战，期间每隔
    # REINVITE_INTERVAL 秒重发一次未到好友的邀请；到时仍有人未进队就退出房间结束任务，
    # 不带空位开战
    TEAM_WAIT_MIN: int = 30
    TEAM_WAIT_TOTAL: int = 120
    TEAM_WAIT_MAX: int = 240
    REINVITE_INTERVAL: int = 20
    # 首场结算后房主会被问是否默认邀请这位队友：勾选默认=续场自动邀请，每次询问=不勾选。
    # 队员侧的「默认接受」是房主邀请条上的齿轮，房主开了默认邀请才有，确认一次后续场自动接受。
    # DEFAULT_INVITE_ROLES 列出看得到该询问的身份
    DEFAULT_INVITE_OPTIONS = ("勾选默认", "每次询问")
    DEFAULT_INVITE_ROLES = ()
    DEFAULT_LABEL_BOX: tuple[float, float, float, float] = (0.43, 0.45, 0.60, 0.56)    # 弹窗「默认」勾选项文字
    DEFAULT_CONFIRM_BOX: tuple[float, float, float, float] = (0.31, 0.50, 0.69, 0.79)  # 弹窗「确定」按钮带
    # 队员侧等「默认接受」出现的上限（新房间首场结算后）。它挂得比别的弹窗晚，各玩法同一张
    # 邀请条，窗口统一给长
    MEMBER_CONFIRM_TIMEOUT: int = 30
    # 队员侧本次运行已经确认过「默认接受」：这位房主之后游戏自动接受、不再出齿轮，结算后不再
    # 为它登记弹窗、等长窗口（换了房主条上再带齿轮的，接邀请时照样先确认；自动匹配进了新房复位）
    _default_accept_done = False
    # 公开房（身份「公开组队」）等任意路人入队的上限。无人入队回大厅重建，连续
    # EMPTY_ROOM_ROUNDS 轮按收工。游戏侧空房约 5 分钟自动离开/自动开始，通常先于上限结束等待
    PUBLIC_JOIN_WAIT: int = 330
    EMPTY_ROOM_ROUNDS: int = 2

    # ---------- 配置接线 ----------

    def _leader_with_friends(self, config):
        return (config.get("UserStatus") == "队长"
                and any(str(config.get(key) or "").strip() for key in ("Friend 1", "Friend 2")))

    def _public_room(self):
        """当前身份是否建公开房等人（「公开组队」）。"""
        return self.config.get("UserStatus") == "公开组队"

    def _configure_team_roles(self, roles):
        """身份下拉及其子项：邀请参数属于队长，「等好友时长」只对填了好友的队长显示，
        「默认邀请/默认接受」属于看得到该询问的身份，拟人参数缩进在「单人」下。"""
        friends = [key for key in ("Friend 1", "Friend 2") if key in self.default_config]
        leader = []
        for key in friends:
            # 所在页签紧跟在名字后面，填了名字才显示
            tab = f"{key} Tab"
            leader += [key, tab]
            self.config_type[tab] = {"type": "drop_down", "options": list(self.FRIEND_TAB_OPTIONS)}
            show_when(self.config_type, tab, key,
                      condition=lambda config, key=key: bool(str(config.get(key) or "").strip()))
        leader.append("FindMode")
        children = {"队长": leader}
        if "Team Wait" in self.default_config:
            leader.append("Team Wait")
            self.config_type["Team Wait"] = {"min": self.TEAM_WAIT_MIN, "max": self.TEAM_WAIT_MAX}
            show_when(self.config_type, "Team Wait", "UserStatus", *friends,
                      condition=self._leader_with_friends)
        if "Default Invite" in self.default_config:
            leader.append("Default Invite")
            self.config_type["Default Invite"] = {"type": "drop_down",
                                                  "options": list(self.DEFAULT_INVITE_OPTIONS)}
            for role in roles:
                if role in self.DEFAULT_INVITE_ROLES and role != "队长":
                    children[role] = ["Default Invite"]
            # 队长要填了好友才有邀请对象；其余会看到询问的身份总是显示
            show_when(self.config_type, "Default Invite", "UserStatus", *friends,
                      condition=lambda config: config.get("UserStatus") in self.DEFAULT_INVITE_ROLES
                      and (config.get("UserStatus") != "队长" or self._leader_with_friends(config)))
        if "单人" in roles:
            children["单人"] = ["Humanize Enable"]
        self.config_type["UserStatus"] = {"type": "drop_down", "options": roles, "sub_configs": children}
        # FindMode 是下拉框：任务基类没自己声明选项的（组队副本族）按这里的补上
        self.config_type.setdefault("FindMode", {"type": "drop_down", "options": list(self.FINDMODE_OPTIONS)})
        show_when(self.config_type, "FindMode", *friends,
                  condition=lambda config: any(str(config.get(key) or "").strip() for key in friends))

    # ---------- 邀请链 ----------

    def _invite_tabs(self, base_tabs=None, first=None):
        """返回按优先搜索重排后的标签页列表。"""
        if base_tabs is None:
            base_tabs = list(self.FINDMODE_TABS)
        tabs = list(base_tabs)
        if first is None:
            first = tabs[0]
        if first in tabs:
            tabs.remove(first)
            tabs.insert(0, first)
        return tabs

    def _invite_targets(self):
        """返回已填写的非空好友名，避免空字符串被正则误匹配。"""
        return [name for key in ("Friend 1", "Friend 2")
                if (name := str(self.config.get(key) or "").strip())]

    def _friend_tab_hint(self, name):
        """给这位好友单独指定的页签（Friend N Tab）；没填名字、选「自动」或填的不是真实页签
        都返回 None。"""
        for key in ("Friend 1", "Friend 2"):
            if str(self.config.get(key) or "").strip() == name:
                tab = self.config.get(f"{key} Tab")
                return tab if tab in self.FINDMODE_TABS else None
        return None

    # 邀请面板的页签标题带：面板开着时这里读得到「好友/跨区/寮友」，关着时房间这一带只有队友昵称
    INVITE_TAB_BOX: tuple[float, float, float, float] = (0.25, 0.09, 0.62, 0.22)

    def _invite_one(self, f: str, invite_xy: tuple, confirm_box: tuple, findmode, base_tabs=None) -> bool:
        """邀请单个好友：invite_xy=(x,y) 邀请按钮位置，confirm_box 该好友进队后昵称出现的
        区域；逐页签查找，整体最多重试 3 次。

        先找哪一页：给这位好友单独指定的页签，没指定按 findmode（查找页签设置），都不是
        真实页签就按列表顺序；指定的页签里没有仍会到其余页签找。邀请发出后面板关闭，
        对方 20 秒内没进队是还没接受，不在别的页签里——不再往下搜其余页签（面板已经
        关了，每页都要白等到超时），直接进入下一次重试。"""
        name = re.compile(re.escape(f))
        first = self._friend_tab_hint(f) or findmode
        tabs = self._invite_tabs(base_tabs, first)
        tab_box = self.box_of_screen(*self.INVITE_TAB_BOX)
        tab_headers = re.compile('^(?:' + '|'.join(map(re.escape, tabs)) + ')$')   # 整词才是页签标题
        for attempt in range(3):
            # 面板开着就不再点空位「+」：邀请真发出去时面板会自己关上，没发出去（名字没点上、
            # 「邀请」点空）面板还开着，这一下会落在面板里的好友列表上点到别人
            if not self.ocr(match=tab_headers, box=tab_box):
                self.click_relative(*invite_xy, after_sleep=1)
            for tab in tabs:
                if self.wait_click_ocr(match=re.compile(tab), box=tab_box,
                                       time_out=6, raise_if_not_found=False):
                    if self.ocr_and_click(name, time_out=3, box=self.box_of_screen(0.26, 0.24, 0.74, 0.75)):
                        self.click_relative(0.60, 0.79, after_sleep=1)
                        self.log_info('已选择受邀好友')
                        # 只看名字出现没出现，不点队友昵称牌（点了会翻开对方资料）
                        if self.wait_ocr(match=name, time_out=20, box=self.box_of_screen(*confirm_box),
                                         raise_if_not_found=False, post_action=lambda: self.sleep(0.5)):
                            self.log_info(f"好友「{f}」已进队")
                            return True
                        break
            self.log_warning(f"第 {attempt + 1} 次邀请 {f} 失败")
        return False

    def invitation(self):
        """进入协战队伍后依次邀请已配置好友；未见房间标题不按邀请位盲点。
        个别好友邀请失败不收场：人可能稍后才上线，等进队期间会定期重发。"""
        if not self._room_title_visible():
            self.snapshot("邀请前未确认协战房间")
            self.log_warning("未确认进入协战房间，跳过邀请")
            return False
        self.log_info("已确认协战房间")
        for i, friend in enumerate(self._invite_targets()):
            if i >= len(self.INVITE_SLOT_POINTS):
                self.log_warning(f"好友{i + 1}超出房间空位数（{len(self.INVITE_SLOT_POINTS)}），跳过邀请")
                continue
            if self._invite_one(friend, self.INVITE_SLOT_POINTS[i], self.INVITE_CONFIRM_BOXES[i],
                                findmode=self.config["FindMode"]):
                continue
            self.log_warning(f"邀请好友「{friend}」失败，等进队期间会重发")
        return True

    # ---------- 开战前等人进队 ----------

    def _team_wait(self):
        """「等好友时长」（秒）；手编配置越界时钳回可选范围。"""
        seconds = self._num_config("Team Wait", self.TEAM_WAIT_TOTAL)
        return min(max(seconds, self.TEAM_WAIT_MIN), self.TEAM_WAIT_MAX)

    def _wait_teammates_ready(self, targets, *, returning=False):
        """等填了的好友全部进队（AND 语义）：队友位都有人=到位，不区分谁站哪个位
        （先接受邀请的好友会占靠前的空位）。「等好友时长」内每隔 REINVITE_INTERVAL 秒
        重发一次未到好友的邀请。返回 'ready'（全部到位）、'limit'（挑战时限到点）、
        'disbanded'（房间已不在）或 None（到时仍有人未到）。

        returning=同一房间的续场：每场打完各人各自关结算页回房，没到位的好友多半还在
        路上，先等满 TEAM_RETURN_GRACE 秒再按「没收到邀请」重发——续场一开场就重发会
        打开邀请面板，面板挡着队友位反而认不出人回来了。
        等人窗口受房间剩余寿命封顶（空房约 5 分钟被游戏收走）：刚建的房邀请本身就
        耗时长，不至于等到房间没了；开过一场的房间倒计时重新计，封顶实际不再生效。
        期间房间被收走按 'disbanded' 交给调用方重建。"""
        boxes = [self.box_of_screen(*self.TEAM_SLOT_BOXES[i]) for i in range(len(targets))]

        def arrival():
            if self._time_up():
                return 'limit'
            if not self._still_in_room():
                return self._room_departed()
            return 'ready' if all(self._slot_occupied(box) for box in boxes) else None

        left = float(self._team_wait())
        left = min(left, max(0.0, self._room_time_left() - self.ROOM_EXIT_MARGIN))
        reinvite_after = self.TEAM_RETURN_GRACE if returning else 0.0
        note = f"，回房的好友先等 {self.TEAM_RETURN_GRACE} 秒再重发" if returning else ""
        self.log_info(f"等好友进队，上限 {left:g} 秒，未到的每 {self.REINVITE_INTERVAL} 秒重发邀请{note}")
        spent = 0.0
        while left > 0:
            slice_ = min(left, self.REINVITE_INTERVAL)
            if returning and spent < reinvite_after:
                # 续场宽限不是按 20 秒一片凑的：最后一片切到宽限点为止，到点就重发
                slice_ = min(slice_, reinvite_after - spent)
            state = self.wait_until(arrival, time_out=slice_, settle_time=0,
                                    raise_if_not_found=False, post_action=lambda: self.sleep(0.5))
            if state:
                return state
            spent += slice_
            left -= slice_
            if left >= self.REINVITE_INTERVAL and spent >= reinvite_after:
                # 重发要逐个翻页签找人，离线的好友一轮要几十秒：耗时计入等待窗，
                # 且只在还够再等一片时才重发
                began = time.monotonic()
                self._reinvite_missing(targets, boxes)
                left -= time.monotonic() - began
        return None

    def _reinvite_missing(self, targets, boxes):
        """给还没进队的好友重发一次邀请（空位上的「+」才点得开邀请面板）。按昵称在队友位
        里认人，名字读不出的按空位序号兜底。"""
        absent = [name for name in targets
                  if not any(self.ocr(match=re.compile(re.escape(name)), box=box) for box in boxes)]
        for i, box in enumerate(boxes):
            if self._slot_occupied(box):
                continue
            name = absent.pop(0) if absent else targets[i]
            self.log_info(f"好友「{name}」未进队，重发邀请")
            self._invite_one(name, self.INVITE_SLOT_POINTS[i], self.INVITE_CONFIRM_BOXES[i],
                             findmode=self.config["FindMode"])

    def _gather_team(self, *, returning=False):
        """开战前等人进队。返回 'ready'（可以点挑战）、'limit'、'disbanded'（房间没了）、
        None（等到头没人来）或 False（队长没填好友也没有队友，私房开不了战，已告警）。
        房间收走后另有去处的玩法由 _room_departed 改报其他状态（如妖气自动开战后的
        战斗状态），这里原样透传。
        - 填了好友：等全部进队（窗口按刚建的房的剩余寿命封顶，见 _wait_teammates_ready）
        - 公开房：等任意路人入队
        returning=同一房间的续场（好友多半是回房慢，别急着重发邀请，见 _wait_teammates_ready）
        """
        targets = self._invite_targets()
        if targets:
            return self._wait_teammates_ready(targets, returning=returning)
        if self._public_room():
            state = self.wait_room_start_clickable(self.PUBLIC_JOIN_WAIT)
            return 'ready' if state == 'clickable' else state
        if not self.room_teammate_count():
            self.log_warning("队长模式未填写好友，仅邀请的房间不会有队友进队，开不了战；"
                             "请填写好友，或改用「单人」「公开组队」或「自动匹配」", notify=True)
            return False
        return 'ready'

    # ---------- 新房间首场后的默认邀请 / 默认接受 ----------

    def _default_invite_on(self):
        return self.config.get("Default Invite") != self.DEFAULT_INVITE_OPTIONS[1]

    def _text_on(self, frame, pattern, box):
        """在这一帧的文字里找 pattern，返回首个命中框（同帧识别口径，供弹窗巡检的识别器用）。"""
        hits = self.ocr(match=re.compile(pattern), box=self.box_of_screen(*box), frame=frame) or []
        return hits[0] if hits else None

    def _feature_on(self, frame, name, box):
        """在这一帧上找模板（box 为模板目录里的屏幕框），返回命中框或 None。"""
        return self.find_one(name, threshold=0.7, box=box, frame=frame)

    def default_invite_prompts(self):
        """本身份在新房间首场结算后会遇到的默认邀请询问，登记成弹窗巡检（sweep_prompts）的
        (名称, 识别, 处理)。只有声明了「默认邀请」设置键的玩法才有。
        - 队长：默认邀请弹窗
        - 队员：房主邀请条上的「默认接受」齿轮，房主开了默认邀请才有；设置为「每次询问」或
          这次运行里已经确认过时不登记、不碰它，房主的邀请每轮手动点「接受」
        - 自动匹配进房可能是队员也可能是房主：两种都登记，谁出现处理谁"""
        if "Default Invite" not in self.default_config:
            return []
        role = self.config.get("UserStatus")
        if role == "队长":
            return [self._default_invite_prompt()]
        if role in self.DEFAULT_INVITE_ROLES:
            accept = [self._default_accept_prompt()] if self._sees_default_accept() else []
            return accept + ([] if role == "队员" else [self._default_invite_prompt()])
        return []

    def _sees_default_accept(self):
        """本身份首场后会不会挂着待确认的「默认接受」齿轮：看得到它的队员侧身份，没设成
        「每次询问」，而且这次运行里还没替房主确认过。等它的窗口比别的弹窗长，
        只在该等它的时候才用。"""
        role = self.config.get("UserStatus")
        return (role in self.DEFAULT_INVITE_ROLES and role != "队长"
                and self._default_invite_on() and not self._default_accept_done)

    def _default_invite_prompt(self):
        """队长侧：游戏询问是否默认邀请这位队友。勾选默认=先把「默认」勾上再点确定，
        每次询问=只点确定关掉弹窗。"""
        def handle(hit, frame):
            if self._default_invite_on():
                self._click_on_frame(frame, self.click_box, hit, after_sleep=0.3)
            if not self.ocr_and_click('确定', time_out=3, box=self.box_of_screen(*self.DEFAULT_CONFIRM_BOX)):
                self.log_warning("默认邀请弹窗找不到「确定」")

        return ('默认邀请', lambda frame: self._text_on(frame, '默认', self.DEFAULT_LABEL_BOX), handle)

    def _confirm_default_accept(self, hit, frame):
        """队员侧：点邀请条上的「默认接受」，再把它引出的确认弹窗（勾选框+确定）一次做完
        ——引出来的确认是点击的结果，由本方法自己等。确认点完才记下：之后游戏自动接受
        这位房主的邀请，不再出邀请条。"""
        if not self._click_on_frame(frame, self.click_box, hit, after_sleep=1):
            return False
        self.log_info("已点「默认接受」")
        if not self.wait_click_feature('Leader_Invitation', threshold=0.7,
                                       box=self.B('Leader_Invitation'),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_warning("默认接受的确认弹窗没有出现")
            return False
        if not self.ocr_and_click('确定', time_out=6, box=self.box_of_screen(0.45, 0.45, 0.70, 0.70)):
            self.log_warning("默认接受确认弹窗找不到「确定」")
            return False
        self._default_accept_done = True
        return True

    def _default_accept_prompt(self):
        """队员侧：邀请条上的「默认接受」。确认一次做完，见 _confirm_default_accept。"""
        return ('默认接受', lambda frame: self._feature_on(frame, 'Member_Confirm', self.B('Member_Confirm')),
                lambda hit, frame: self._confirm_default_accept(hit, frame))
