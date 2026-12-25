"""石距、年兽的自动匹配与连战流程。"""


class MatchedRoomBattleMixin:
    MATCH_ROOM_READY_WAIT = 60  # 首场等待队友入房
    MATCH_READY_WAIT = 120      # 等待准备页或战斗界面
    _round_entered = False      # 已看到准备页或战斗界面

    def _matched_room_battle(self, match):
        """用 match 进入房间，开战前散房就重新匹配。结算成功才累计场次。"""
        self.count = 1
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
                if self._stamina_recent():
                    self._stamina_quit("匹配连战")
                    break
                if not self._round_entered and self._time_up():
                    break
                if self._round_entered:
                    return False
                if self._still_in_room():
                    # 挑战/准备页等不到且房间仍在=房主未开打（本方非队长位）：
                    # 退房重新匹配，不按失败收场
                    self.log_warning("房主未开打（房间仍在），退房重新匹配")
                    self._exit_with_back_confirm(self.box_of_screen(*self.EXIT_CONFIRM_BOX))
                    self.in_home_and_back()
                    continue
                if self._recover_disbanded_room():
                    continue
                return False
            if self.count == 1:
                self._matched_first_settle()
            self.log_info(f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
            self.count += 1
            self.trigger_count += 1
        return self._exit_matched_room()

    def _matched_first_settle(self):
        """首场结算后的玩法专属弹窗（默认无），由任务按玩法覆写。"""

    def _rejoin_matched_room(self, match):
        """重新匹配后按新房间的实际锁态开战。"""
        self.invalidate_lineup_lock()
        if self.count > 1:
            self.log_info("战斗结束后已不在房间，回主页重新匹配")
            self.in_home_and_back()
        return bool(match())

    def _matched_round(self, page='room'):
        """只在房间内发起挑战。已开战或结算的续场直接接手。"""
        self._round_entered = False
        if page in ('room', 'rejoin'):
            if self.count == 1 and self._wait_matched_teammate() == 'limit':
                return False
            challenge_box = self.box_of_screen(*self.ROOM_CHALLENGE_BOX)

            def challenge_or_departure():
                if self._stamina_recent() or self._time_up():
                    return 'limit'
                if not self._still_in_room():
                    return True
                # 灰键（房内无队友）不点：挑战模板金/灰两态都命中（实帧 0.984/0.951），
                # 单看模板会对灰键盲点。原房主退出接任房主时凭它等人入队再开战。
                # 先查模板再判灰：队员视角无按钮，省掉每轮灰键 OCR。
                if (challenge := self.find_one('Challenge_Featrue', threshold=0.7, box=challenge_box)) \
                        and not self.room_start_grey():
                    self.click_box(challenge, after_sleep=1)
                    self.log_info("点击房间「挑战」")
                    return True
                return None

            # 首窗从 6s 放宽到 MATCH_ROOM_READY_WAIT：接任房主后要等匹配队友入队
            # （队员等房主开打的本态不受影响：房散/开打都会提前退出等待）
            if self.wait_until(challenge_or_departure, time_out=self.MATCH_ROOM_READY_WAIT,
                               settle_time=0, raise_if_not_found=False,
                               post_action=lambda: self.sleep(0.3)) == 'limit':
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

    def _wait_matched_teammate(self):
        """首场等待一个队友入房。超时后继续尝试开战。"""
        box = self.box_of_screen(*self.TEAM_SLOT_BOXES[0])
        def room_state():
            if self._stamina_recent() or self._time_up():
                return 'limit'
            if not self._still_in_room():
                return 'left'
            if self.ocr(box=box):
                return 'teammate'
            return None

        state = self.wait_until(room_state, time_out=self.MATCH_ROOM_READY_WAIT, settle_time=0,
                                raise_if_not_found=False, post_action=lambda: self.sleep(0.5))
        if state == 'teammate':
            self.log_info("匹配队友已入房")
        elif not state:
            self.log_info(f"等待 {self.MATCH_ROOM_READY_WAIT:g} 秒未见队友入房，照常尝试开局")
        return state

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
