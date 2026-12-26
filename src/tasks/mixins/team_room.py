"""协战房间内的通用判据与操作（TeamRoomMixin）：房间存活、队友位有没有人、右下「挑战」。

组队副本基类与组队大厅导航共用（妖气基类经大厅导航获得）。纯机制 Mixin，不声明配置；
依赖框架原语 ocr/wait_ocr/wait_until/find_one/click_box/box_of_screen/sleep/log_*、导航层的
click_entry_confirm，以及 BuffBattleTask 单源的房间标题几何 ROOM_TITLE_*；进房登记
（_mark_room_entered）与开战离房时作废进房时刻也在这里。

「挑战」能不能点先看键色：金键能点，灰键点了只弹「需要有队友才能开始战斗」，而这条提示
点过才出现，不能当判据。金/灰两态模板都命中（0.98/0.95），按「挑战」两字色块的 R−B 均值
区分（金 ≈72，灰 ≈0）；键色每轮只读一小块像素，灰键或没键时不必再匹配模板。
room_challenge_ready 再看队友到齐没有：御魂/觉醒/石距/年兽房空房的键是灰的，键色本身
就说明了有没有人；妖气/真蛇房空着也是金键（横幅「自动开始」，单人模式由此开战），
等人进队的身份仍要等到人。房主开战还要等上一场一起打的队友都回到房间——每场打完
各人各自关结算页回房，一个人先回来就开打会把还在结算页的队友落下；同理，同一间房的
续场里「接任房主后卡在封闭空房」这条也要等队友的回房宽限过了才开始计时。
协战房间可能直接开进战斗准备页：准备页的判据（亮着的「准备」鼓）也在这里。有房间的玩法里，
从准备页或战斗中退出都只回主页，不会退回房间；准备页的返回键没有模板可认，通用的回主页认不出它，
所以回主页（Back_Home）之前先把准备页退掉。
"""
import re
import time


class TeamRoomMixin:
    # 队友位昵称牌区域（三人房：御魂/觉醒/石距/年兽/真蛇；五人房由妖气基类覆写）。
    # 有人=位内读到字；空位只剩「+」图标（y≥0.35）不在框内，上缘压在顶部倒计时横幅
    # （y≤0.07）之下，御魂/觉醒/石距空房位内零文字
    TEAM_SLOT_BOXES: tuple[tuple[float, float, float, float], ...] = (
        (0.39, 0.07, 0.62, 0.28),
        (0.72, 0.10, 0.94, 0.29),
    )
    # 判「有人」的 OCR 置信度：昵称牌 ≥0.99；框架默认阈值 0.2 会放过背景噪声
    OCCUPANCY_THRESHOLD = 0.5
    ROOM_CHALLENGE_BOX = (0.89, 0.78, 1.0, 1.0)     # 房间右下「挑战」（模板命中中心 0.953,0.894）
    # 「挑战」两字所在色块（模板落点四周）：均值 R−B 金键 ≈72、灰键 ≈0，低于分界按灰键
    CHALLENGE_PATCH = (0.925, 0.850, 0.981, 0.938)
    CHALLENGE_GOLD_MIN = 30
    # 协战房间自建成约 5 分钟不开战就被游戏收走（横幅「04分5x秒后自动离开」；妖气/真蛇房
    # 到点改为「自动开始」）。刚建房的等人窗口按剩余寿命封顶，并留出退房余量
    ROOM_LIFETIME = 300
    ROOM_EXIT_MARGIN = 15
    # 房主开战前等队友回房：续场回到房间，房里队友不少于上一场开战时的人数才点「挑战」。
    # 有人迟迟不回（退队了），等满这么多秒就按到场的开战
    TEAM_RETURN_GRACE = 30
    # 房间底栏的「权限 …」：所有人=路人能从大厅列表和匹配进房；不公开（仅邀请）、仅好友和阴阳寮=进不来
    ROOM_PERMISSION_BOX = (0.27, 0.885, 0.58, 0.955)
    # 接任房主后房里只剩自己、空房的「挑战」是灰键、房间又不公开：连续这么久还是没人就不再等
    # （匹配流程退房重新匹配）
    CLOSED_ROOM_GRACE = 8
    # 进房登记（_mark_room_entered）：_room_since 进房时刻，等人窗口按房间剩余寿命封顶，
    # 开战离房时作废；_room_fresh 新房间标记，这一间的首场结算后要收默认邀请这类
    # 每间房只问一次的弹窗；_room_team_size 这间房上一场开战时的队友数（0=还没开过）
    _room_since = None
    _room_fresh = False
    _room_team_size = 0
    # 这一段等人里「房主、房里没人、挑战是灰键、房间不公开」从哪一刻起一直成立（每次等人开始时清零）
    _closed_alone_since = None

    def _mark_room_entered(self):
        """进了一个新房间（建队进房、队员接受邀请、重新匹配进房都要登记）：上一间房的
        队友数、确认过的阵容锁都不再算数。"""
        self._room_since = time.monotonic()
        self._room_fresh = True
        self._room_team_size = 0
        self.invalidate_lineup_lock()

    def _humanize_reset(self):
        """每轮运行入口：房间状态清零，上一轮运行停在哪间房不带进这一轮。"""
        super()._humanize_reset()
        self._room_since = None
        self._room_fresh = False
        self._room_team_size = 0

    def _room_title_visible(self, time_out=6):
        """协战房间落位判据：左上「协战队伍」标题（ROOM_TITLE_* 单源 BuffBattleTask）。"""
        return bool(self.wait_ocr(match=re.compile(self.ROOM_TITLE_PATTERN),
                                  box=self.box_of_screen(*self.ROOM_TITLE_BOX),
                                  raise_if_not_found=False, time_out=time_out))

    def _room_title_on(self):
        """这一帧上读不读得到左上「协战队伍」标题（单帧，不确认）：只问「到了没」的
        正向探针用，读不到下一拍再问就是。"""
        return bool(self.ocr(match=re.compile(self.ROOM_TITLE_PATTERN),
                             box=self.box_of_screen(*self.ROOM_TITLE_BOX)))

    def _still_in_room(self):
        """房间存活判据。单帧读不到不下结论：换一帧再读，仍没有才算房间不在——
        把在场的房间误判成散房会白白退房重建或提前收尾。"""
        if self._room_title_on():
            return True
        self.sleep(0.3)
        return self._room_title_on()

    def _match_battle_state(self):
        """战斗中或已结算返回状态（'battle' / 'settled'），否则 None。"""
        if state := self.battle_entry_state():
            return state
        return 'settled' if self._battle_clear_time_visible() else None

    def _match_fight_page(self):
        """房主可能已经开战。只识别当前页，点鼓和结算交给单场流程：
        'battle' 战斗中、'settled' 已结算、'prep' 准备页（人还没点准备）。"""
        if state := self._match_battle_state():
            return state
        return 'prep' if self.ready_drum_button() else None

    def _invite_landing(self, time_out):
        """接受邀请（或默认接受自动进房）后等落位：'room' 房间画出来了；房主手快、人一进房战就
        开了的，直接落在准备页、战斗或结算里——'prep' / 'battle' / 'settled'；到头都不是返回 None。
        只认房间标题会把后几种当成没进房：在战斗里干等标题，或转头去做别的。"""
        def landed():
            if self._room_title_on():
                return 'room'
            return self._match_fight_page()

        return self.wait_until(landed, time_out=time_out, settle_time=0, raise_if_not_found=False,
                               post_action=lambda: self.sleep(0.3))

    def _fight_page_on_frame(self):
        """这一帧是不是已经开进准备页、战斗或结算（口径同 _match_fight_page）。读不到像素的帧
        （没有帧，或者不是一张图）按没有：认这几页要读右下的鼓面，没有画面就不读。"""
        frame = getattr(self, 'frame', None)
        if frame is None or getattr(frame, 'ndim', 0) != 3:
            return None
        return self._match_fight_page()

    def _on_prep_page(self):
        """这一帧是不是停在战斗准备页：右下的「准备」鼓亮着（与 _match_fight_page 同一判据）。"""
        return self._fight_page_on_frame() == 'prep'

    def _leave_prep_page(self):
        """停在战斗准备页时点左上返回键，等到这一页离开为止，返回 True；本来就不在准备页返回
        False、什么都不点。有房间的玩法里这个键点了直接回主页（人也就出了队，不会退回房间），
        只是它没有模板可认（Back 模板是灯笼罩样式，在这一页只有 0.5 上下），通用的回主页流程
        认不出它，所以按固定位置点；留在这一页收尾的话回主页会一路试到重启游戏。"""
        if not self._on_prep_page():
            return False
        self.log_info("停在战斗准备页，先点左上返回键回主页")
        for _ in range(2):
            self.click_rect_random(self.PREP_BACK_RECT, after_sleep=1)
            if self.wait_until(lambda: not self._on_prep_page(), time_out=3, settle_time=0,
                               raise_if_not_found=False, post_action=lambda: self.sleep(0.3)):
                return True
        self.log_warning("点了战斗准备页的返回键，人却还停在这一页")
        return True

    def Back_Home(self):
        """组队玩法回主页：人停在战斗准备页时（体力不支、时限到了、等准备页到头，都在这里收尾）
        先点左上返回键——有房间的玩法里从准备页退出直接回主页，不会退回房间；这个键没有模板
        可认，不先点出去，通用的回主页会一路试到重启游戏。然后再走通用的回主页。"""
        self._leave_prep_page()
        return super().Back_Home()

    def _room_time_left(self):
        """房间被游戏收走前大约还剩多少秒。开战后回到房间，游戏的离开倒计时重新计，
        进房时刻随之作废（_click_room_challenge 离房时清掉）；没登记的时刻从现在起算。"""
        if self._room_since is None:
            self._room_since = time.monotonic()
        return self.ROOM_LIFETIME - (time.monotonic() - self._room_since)

    def _room_departed(self):
        """房间不在了的去向，默认只有散房（'disbanded'）一种。妖气房空着到点会被游戏
        自动开战，由妖气基类覆写成「先看是不是已经进了战斗」。"""
        return 'disbanded'

    def _slot_occupied(self, box):
        """队友位（已换算的屏幕框）里读得到字=有人。"""
        return bool(self.ocr(box=box, threshold=self.OCCUPANCY_THRESHOLD))

    def room_teammate_count(self):
        """这一帧队友位里有人的个数。"""
        return sum(self._slot_occupied(self.box_of_screen(*box)) for box in self.TEAM_SLOT_BOXES)

    def challenge_button_gold(self):
        """右下「挑战」是不是金键。读不到像素时按金键放行，交给模板匹配与队友位判据。"""
        frame = getattr(self, 'frame', None)
        if frame is None or getattr(frame, 'ndim', 0) != 3:
            return True
        fh, fw = frame.shape[:2]
        x1, y1, x2, y2 = self.CHALLENGE_PATCH
        patch = frame[int(y1 * fh):int(y2 * fh), int(x1 * fw):int(x2 * fw)]
        if patch.size == 0:
            return True
        return patch[..., 2].mean() - patch[..., 0].mean() >= self.CHALLENGE_GOLD_MIN

    def room_host_view(self):
        """本方是不是房主视角：右下有「挑战」键，金键灰键都算（队员视角没有这个键）。"""
        return bool(self.find_one('Challenge_Featrue', threshold=0.7,
                                  box=self.box_of_screen(*self.ROOM_CHALLENGE_BOX)))

    def room_challenge_button(self):
        """房主视角右下角可点的「挑战」，返回命中框；灰键（点了只弹提示）和队员视角
        （没有该按钮）都返回 None。"""
        if not self.challenge_button_gold():
            return None
        return self.find_one('Challenge_Featrue', threshold=0.7,
                             box=self.box_of_screen(*self.ROOM_CHALLENGE_BOX))

    def room_open_to_all(self):
        """房间的权限是不是「所有人」（路人能从大厅列表和匹配进房）。读不到权限字样按公开算：
        宁可多等一会儿，也不把等得到人的房当成没人来。"""
        hits = self.ocr(match=re.compile(r'所有人|不公开|仅邀请|好友|阴阳寮'),
                        box=self.box_of_screen(*self.ROOM_PERMISSION_BOX)) or []
        return not hits or any('所有人' in hit.name for hit in hits)

    def promoted_to_host(self):
        """本来是队员，右下却出现了房主才有的「挑战」键：队长走了，游戏把本方提成了房主。
        连着两拍都看到才算——单帧误认不至于把好好跟着的队退了。"""
        if not self.room_host_view():
            return False
        self.sleep(0.5)
        return bool(self._room_title_on() and self.room_host_view())

    def _alone_in_closed_room(self):
        """接任房主后卡死的房间：本方是房主、房里没有别人、空房的「挑战」是灰键（开不了战）、
        房间又不公开（路人进不来）——等到头也不会有人来、也开不了战。连续满 CLOSED_ROOM_GRACE 秒
        才算（刚进房、刚接任的头几拍队友位可能还没画出来）；计时从每段等人开始时算，中途有人
        进来就作废重计。"""
        if not (self.room_host_view() and not self.room_teammate_count()
                and not self.challenge_button_gold() and not self.room_open_to_all()):
            self._closed_alone_since = None
            return False
        now = time.monotonic()
        self._closed_alone_since = now if self._closed_alone_since is None else self._closed_alone_since
        return now - self._closed_alone_since >= self.CLOSED_ROOM_GRACE

    def room_challenge_ready(self, waited=0.0):
        """房主现在该开战了：挑战键可点，且该来的队友都回到了房间；否则 None。

        「该来的」以房里上一场开战时的队友数为准：续场每场打完各人各自回房，人数没回到
        上一场那么多就还有人没回来。在这间房头一回当房主（建好房、接任房主）还没有这个
        数，头一拍只记下在场人数、下一拍才开战——单帧漏读不会把该等的人少算，接任房主时
        房里剩的就是上一场的队友。waited=这一轮在房里已经等了多少秒：有人迟迟不回，
        等满 TEAM_RETURN_GRACE 就按到场的算，之后也按这场的人数等人。空房无论如何不点。"""
        hit = self.room_challenge_button()
        if not hit:
            return None
        count = self.room_teammate_count()
        if count < 1:
            return None
        if not self._room_team_size:
            self._room_team_size = count
            return None
        if count < self._room_team_size and waited < self.TEAM_RETURN_GRACE:
            return None
        self._room_team_size = count
        return hit

    def _click_room_challenge(self) -> bool:
        """点房主右下「挑战」开战：按钮消失（连续 2 轮）确认进战，落空补点一次。
        只点金键；按钮不在或点了房间没切换都返回 False 供调用方归因。"""
        clicked = False

        def click_once():
            nonlocal clicked
            hit = self.wait_until(self.room_challenge_button, time_out=2, settle_time=0,
                                  raise_if_not_found=False, post_action=lambda: self.sleep(0.3))
            if hit:
                self.click_box(hit, after_sleep=0.5)
                clicked = True

        started = self.click_entry_confirm(
            click_once,
            lambda: clicked and not self.room_challenge_button(),
            window=3, signal='disappear', pre_check=False)
        if started:
            self.log_info("已点击房间挑战")
            self._room_since = None      # 开战离房：回来后房间的离开倒计时重新计
        elif clicked:
            self.log_warning("已点击房间「挑战」但房间未切换")
        else:
            self.log_warning("协战房间找不到可点的「挑战」按钮")
        return started

    def wait_room_start_clickable(self, timeout, leave_if_closed=False, closed_after=0.0):
        """等该来的队友回到房间、房主可以开战。空房不点：挑战键可点且队友到齐才算，
        到齐的口径见 room_challenge_ready。返回 'clickable'、'limit'（时限/体力到点）、
        'disbanded'（房间没了；房间收走后另有去处的玩法经 _room_departed 改报）、'leave'
        （leave_if_closed=True 时：接任房主后房里只剩自己、开不了战也没人来，见 _alone_in_closed_room）
        或 None（等到头人没到齐）。closed_after='leave' 这条从等人开始满多少秒才生效：
        同一间房的续场先给上一场的队友留出回房时间（TEAM_RETURN_GRACE），过了点才谈卡死；
        新房间传 0。"""
        began = time.monotonic()
        self._closed_alone_since = None

        def state():
            if self._stamina_recent() or self._time_up():
                return 'limit'
            if not self._still_in_room():
                return self._room_departed()
            waited = time.monotonic() - began
            if self.room_challenge_ready(waited=waited):
                return 'clickable'
            if leave_if_closed and waited >= closed_after and self._alone_in_closed_room():
                return 'leave'
            return None

        return self.wait_until(state, time_out=timeout, settle_time=0, raise_if_not_found=False,
                               post_action=lambda: self.sleep(0.5))
