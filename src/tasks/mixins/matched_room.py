"""石距、年兽、御魂、妖气封印的自动匹配与连战流程。房间内的等人与点「挑战」见 TeamRoomMixin。"""


class MatchedRoomBattleMixin:
    MATCH_ROOM_READY_WAIT = 60  # 本方是房主时等队友入房；队员视角等房主开战用 MATCH_READY_WAIT
    MATCH_READY_WAIT = 120      # 等待准备页或战斗界面
    # 队员在房里等房主开战的上限：None=与 MATCH_READY_WAIT 相同。到点会自动开战的房间（妖气封印）
    # 挂着不动也一定会开战，玩法可以给到一个房间寿命那么长
    MATCH_MEMBER_ROOM_WAIT = None
    STUCK_ROOM_ROUNDS = 3       # 连续这么多轮没能开战又退不出房间就结束任务
    _round_entered = False      # 已看到准备页或战斗界面
    _round_host = None          # 上一场在房间里是不是房主视角（结算后散房时决定等不等重新邀请）

    def _matched_room_battle(self, match):
        """用 match 进入房间，开战前散房就重新匹配。结算成功才累计场次。"""
        self.count = 1
        stuck_rooms = 0
        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                self._stamina_quit("匹配连战")
                break
            if self.count > 1:
                page = self._wait_matched_landing()
                if not page:
                    return False
            else:
                page = 'room' if self._still_in_room() else 'rejoin'
            if page == 'rejoin' and self._round_host is False and self._member_room_or_reinvite() == 'room':
                # 上一场是跟着别人打的：房间散了房主可能随即重新邀请（跨区房主打完就散队），
                # 先接它回同一个队接着打，等不到再走下面的重新匹配
                page = 'room'
            if page == 'rejoin' and not self._rejoin_matched_room(match):
                if getattr(self, '_attempts_exhausted', False):
                    # 匹配被入场幂等否决（大厅角标=今日已打完）：按完成收工
                    # （收工恒 PASS 口径），标记消费复位
                    self._attempts_exhausted = False
                    self.log_warning("今日次数已用完，匹配收工", notify=True)
                    break
                return False
            if page in ('room', 'rejoin'):
                self._lock_team()
            if not self._matched_round(page):
                if self._prep_swap_failed:
                    # 准备页换队失败：不拿当前阵容开打，也不换个房间再试
                    self._exit_matched_room()
                    return False
                if self._stamina_recent():
                    self._stamina_quit("匹配连战")
                    break
                if not self._round_entered and self._time_up():
                    break
                if self._round_entered:
                    return False
                if self._still_in_room():
                    # 房间还在却没开成战：队员等到头房主没开打，或接任房主后一直没人进队。
                    # 退房重新匹配，不按失败收场；连着几次退了还在房间里就不再空转
                    stuck_rooms += 1
                    if stuck_rooms >= self.STUCK_ROOM_ROUNDS:
                        self.log_warning(f"连续 {stuck_rooms} 轮进房后没能开战，结束任务", notify=True)
                        return False
                    self.log_warning("房间仍在但没能开战（房主未开打或无人进队），退房重新匹配")
                    self._exit_with_back_confirm(self.box_of_screen(*self.EXIT_CONFIRM_BOX))
                    self.in_home_and_back()
                    continue
                if self._recover_disbanded_room():
                    continue
                return False
            stuck_rooms = 0
            self._after_settle()
            self.log_info(f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
            self.count += 1
            self.trigger_count += 1
        return self._exit_matched_room()

    def _rejoin_matched_room(self, match):
        """重新匹配后按新房间的实际锁态开战。"""
        if self.count > 1:
            self.log_info("战斗结束后已不在房间，回主页重新匹配")
            self.in_home_and_back()
        if match():
            # 新的一间房：首场后的默认邀请会再来一次，锁态重新认；换了一位房主，默认接受也要重问
            self._mark_room_entered()
            self._default_accept_done = False
            return True
        return False

    def _matched_round(self, page='room'):
        """房间内等人到齐再开战；已开战或结算的续场直接接手。"""
        self._round_entered = False
        if page in ('room', 'rejoin'):
            # 本方是房主视角（右下有「挑战」键，空房时是灰键）时等有人进队再点；队员视角没有
            # 这个键，这里等的是房主开战（房间消失）或散房。等人中途被提成房主的也在这里接着当房主：
            # 房里有队友就开战；只剩自己、空房的键是灰的、房间又不公开（御魂的匹配房）就不再等，
            # 报 'leave' 退房重配
            host = self.room_host_view()
            self._round_host = host
            state = self.wait_room_start_clickable(
                self.MATCH_ROOM_READY_WAIT if host else (self.MATCH_MEMBER_ROOM_WAIT or self.MATCH_READY_WAIT),
                leave_if_closed=True)
            if state == 'limit':
                return False
            if state == 'clickable':
                self._click_room_challenge()
            elif state == 'leave':
                self.log_info("接任房主，但房里没有别人、房间不公开，退房重新匹配")
                return False
            elif state is None:
                # 等到头房里还是没人（本方是房主）或房主一直没开战：不会再有人开战，
                # 不必再空等一段准备页，直接交给调用方退房重配
                self.log_info("房里一直没人进队" if host else "房主一直没开战")
                return False
        state = page if page in ('battle', 'settled') else self._matched_ready_up(self.MATCH_READY_WAIT)
        if state in ('limit', 'disbanded'):
            return False
        if state not in ('battle', 'settled'):
            # 挑战点了但准备页/战斗界面始终未亮：战斗实际未开始，快速失败
            # 不进 _wait_battle_result 空等整个单场超时（真蛇快速失败同口径）
            self.snapshot('匹配房间-未等到准备页/战斗界面')
            return False
        self._round_entered = True
        if state == 'battle':
            self.apply_battle_controls(first_battle=self.count == 1)
        return self._wait_battle_result()

    def _matched_ready_up(self, wait):
        """处理准备页，或确认已经直接进入战斗。"""
        def landing(_clicked):
            if self._stamina_recent() or self._time_up():
                return 'limit'
            if self._still_in_room():
                return None
            if self._battle_clear_time_visible():
                return 'settled'
            if self._hub_page_visible() or self._find_home_features():
                return 'disbanded'

        if self._prep_swap_pending():
            ok, wait = self._prep_preset_swap(wait, landing)
            if not ok:
                return False
        state = self._battle_ready_up(wait, self.READY_BOX, self.AUTO_READY_BOX, on_unknown=landing)
        if state == 'ready':
            state, _ = self.wait_battle_start(timeout=wait, rect=self.READY_BOX, on_unknown=landing)
        return state

    def _wait_battle_result(self):
        """确认已开战后等待结算。"""
        if not self._round_entered:
            self.log_warning("匹配战斗未开启（未点到挑战/准备），本轮按失败处理")
            return False
        return super()._wait_battle_result()

    def _exit_matched_room(self):
        """仍在房间时先退队，再回庭院。已完成的场次保留。"""
        if self._still_in_room():
            self._exit_with_back_confirm(self.box_of_screen(*self.EXIT_CONFIRM_BOX))
        self.in_home_and_back()
        return True
