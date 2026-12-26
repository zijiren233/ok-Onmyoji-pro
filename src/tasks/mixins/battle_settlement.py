"""通用胜败横幅、式神经验与奖励页的识别和收尾。"""
import re
import time


class BattleSettlementMixin:
    _SECRET_RANK_TIME_BOX = (0.627, 0.597, 0.77, 0.699)
    _SECRET_RANK_TIME_RE = re.compile(r'本次通关时间[:：]?\d{1,2}[:：][0-5]\d')
    _SECRET_RANK_TAP_RECT = (0.46, 0.955, 0.54, 0.99)
    # 结算关闭器：预算是上限非固定轮数，正常链 1-2 轮点穿即退、零开销。
    # 每次点击后刷新 1.8 秒观察窗，窗内出现结算页立即接续关闭，观察窗走完即交还；
    # 唯一失败判据是有帧仍见结算页（总预算用尽后扫描仍发现，或无有效扫描时复核
    # 仍见）。更长的渲染空窗（突破奖励碗、延迟渲染的经验页）由胜利路径耐性探测
    # 与各任务兜底层补漏
    CLOSE_MAX_ROUNDS = 8
    CLOSE_HOLD_SECONDS = 1.8

    def _dismiss_continue_screens(self, max_rounds=3, probe_time_out=0.0,
                                  after_sleep=0.5, what="奖励弹窗",
                                  tip=None, tip_box=None, click_rect=None, first_click_delay=0.0):
        """看到「点击屏幕继续」后关闭结算弹窗。首点延迟用于等待动画，延迟后复核提示。
        probe_time_out 指定首轮等提示出现的时长。点满 max_rounds 次后提示仍在则返回 False。"""
        tip = tip or self.CONTINUE_TIP_RE
        box = self.box_of_screen(*(tip_box or self.CONTINUE_TIP_BOX))
        rect = click_rect or self.CONTINUE_TAP_RECT
        for i in range(max_rounds):
            if probe_time_out > 0 and i == 0:
                hit = self.wait_ocr(match=tip, box=box, raise_if_not_found=False,
                                    time_out=probe_time_out)
            else:
                hit = self.ocr(match=tip, box=box)
            if not hit:
                return True
            if i == 0:
                if first_click_delay > 0:
                    self.sleep(first_click_delay)
                    if not self.ocr(match=tip, box=box):
                        return True
                self.log_info(f"点击关闭{what}")
            else:
                self.log_info(f"{what}仍在，第 {i} 次补点")
            self.click_rect_random(rect, after_sleep=after_sleep)
        if self.ocr(match=tip, box=box):   # 耗尽再复核一帧，防渲染延迟误报
            self.log_warning(f"{what}连续 {max_rounds} 轮未点掉，tip 仍在", notify=True)
            self.snapshot(f"{what}-未关")
            return False
        return True

    def _battle_clear_time_visible(self, frame=None):
        return bool(self.ocr(match=re.compile('通关时间'), box=self.box_of_screen(0.04, 0.71, 0.30, 0.92), frame=frame))

    def _secret_rank_visible(self, frame=None):
        """右侧的「本次通关时间」和时间值共同确认竞速胜利排行。"""
        hits = self.ocr(box=self.box_of_screen(*self._SECRET_RANK_TIME_BOX), frame=frame) or []
        text = ''.join(''.join(hit.name.split()) for hit in hits)
        return bool(self._SECRET_RANK_TIME_RE.fullmatch(text))

    def _secret_settlement(self, frame):
        if self._secret_rank_visible(frame):
            return 'secret_rank', self._SECRET_RANK_TAP_RECT
        # 失败横幅漏检时，用中间的提升指引和下方的养成入口确认失败页。
        guide = self.ocr(match=re.compile('提升自己战斗力'), box=self.box_of_screen(0.34, 0.54, 0.68, 0.62),
                         frame=frame)
        if guide and self.ocr(match=re.compile('提升(?:式神|阴阳师)'), box=self.box_of_screen(0.21, 0.72, 0.62, 0.80),
                              frame=frame):
            return 'Battle_Failure', self.CONTINUE_TAP_RECT
        return None

    def secret_battle_entry_state(self):
        state = self.battle_entry_state()
        if state:
            return state
        return 'settled' if self._secret_settlement(self.frame) else None

    def battle_result_visible(self):
        return bool(self._settlement_page())

    def _settlement_page(self, *, read_tip=False, read_time=False, read_secret_rank=False,
                         after_settlement=False, frame=None):
        for name in ('Battle_Success', 'Battle_Failure'):
            if hit := self.find_one(name, threshold=0.9, box=self.B(name), frame=frame):
                return name, hit
        # 御魂掉落展示页只有「点击屏幕继续」和宝箱，没有式神等级行，走不进下面的经验页判据。
        # 两个模板在普通奖励页上同时过阈，取最高置信的那一个（不逐个告警「命中太多」）
        if button := self.find_best_feature(['Battle_Finish', 'Battle_Finish_Soul'], threshold=0.7,
                                            box=self.B('Battle_Finish'), frame=frame):
            return 'reward', button
        if read_secret_rank and (page := self._secret_settlement(frame)):
            return page
        if read_time and self._battle_clear_time_visible(frame):
            return 'clear_time', self.CONTINUE_TAP_RECT
        if read_tip:
            tip = self.ocr(match=self.CONTINUE_TIP_RE, box=self.box_of_screen(*self.CONTINUE_TIP_BOX), frame=frame)
            if tip:
                # 提示文字本身不专属：庭院一类页面的底部也有继续类提示，措辞还会随活动变。
                # 至少两个式神等级才能确认是战斗经验页；
                # 石距组队页的 LV 行比常规结算高约 8% 高度，框需上探到 0.36。
                levels = self.ocr(match=re.compile(r'^LV\.?\s*\d+', re.I),
                                  box=self.box_of_screen(0.20, 0.36, 0.92, 0.60), frame=frame)
                if len(levels) >= 2:
                    return 'experience', tip[0]
                if after_settlement:
                    # 已经认出过一层结算页：之后的「点击屏幕继续」就是下一层（掉落展示页
                    # 没有等级行，中央的展示物还会随皮肤和活动换），只看提示文字
                    return 'reward', tip[0]
        return None

    def Find_finish(self, battle_time, *, secret=False):
        """等待并关闭本场结算。1 为胜利，2 为失败，3 为超时或结算未关闭。"""
        if self._stamina_recent():
            self.log_warning('体力不足拦截：本轮挑战未生效，跳过结算等待')
            return 3

        polls = 0
        fought = False     # 这场确实进过战斗（读到过战斗中的操作按钮）

        def observe():
            nonlocal polls, fought
            polls += 1
            # 每轮查模板，经验提示、普通用时和秘闻排行分摊到不同帧。
            # 不做帧恒等检查：一轮探测含多段 OCR，常慢于采集节奏，漂移即弃结果会让
            # 结算页在场也读不到（「战斗结束超时」误报，探索经验结算 tip 页实测）
            frame = self.frame
            page = self._settlement_page(read_tip=polls % 4 == 1, read_time=polls % 4 == 3,
                                         read_secret_rank=secret and polls % 4 == 2, frame=frame)
            if page:
                return page
            if not fought:
                # 纯读，不走 battle_controls_visible（它会登记开战确认用的那一帧）
                fought = bool(self._read_battle_controls(frame))
            elif polls % 4 == 0 and self.ocr(match=self.CONTINUE_TIP_RE,
                                             box=self.box_of_screen(*self.CONTINUE_TIP_BOX), frame=frame):
                # 打过之后出现的「点击屏幕继续」就是结算提示：奖励展示页中央的样式会随
                # 皮肤和活动换，不靠它认。经验页判据里的等级行是为了排除别处的同名提示，
                # 「这场刚打过」同样能排除。排在每轮探测的空档上，不抢在既有判据前面
                return 'reward', self.CONTINUE_TAP_RECT
            return None

        page = self.wait_until(observe, time_out=battle_time, settle_time=0, post_action=lambda: self.sleep(0.4))
        if page:
            lost = page[0] == 'Battle_Failure'
            if self._close_battle_settlement(page, secret=secret):
                self._bump('lose' if lost else 'win')
                return 2 if lost else 1
            self.log_warning('结算页面未关闭')
            self.snapshot('结算页面未关闭')
        else:
            self.log_warning('战斗结束超时')
            self.snapshot('战斗结束超时')
        self._bump('timeout_fight')
        return 3

    def _close_battle_settlement(self, page, *, secret=False):
        """逐页点击关闭结算；每次点击后刷新观察窗，窗内出现下一层立即接续，
        观察窗走完且扫描无发现即交还。总预算 CLOSE_MAX_ROUNDS 次点击，
        用尽后仍有帧见结算页才算未关闭。"""
        for i in range(self.CLOSE_MAX_ROUNDS):
            _, target = page
            last_frame = self.frame
            close_after = time.monotonic() + self.CLOSE_HOLD_SECONDS
            # 首点停 0.65 秒等画面响应，后续轮次 0.5 秒；观察窗自点击时刻起算
            self.click_rect_random(target, after_sleep=0.65 if i == 0 else 0.5)

            def followup():
                nonlocal last_frame
                frame = self.frame
                if frame is None or frame is last_frame:
                    return None
                last_frame = frame
                found = self._settlement_page(read_tip=True, read_time=True, read_secret_rank=secret,
                                              after_settlement=True, frame=frame)
                # 不做帧恒等检查：一轮探测含多段 OCR，常慢于采集节奏，检测期间帧推进
                # 是常态——漂移即弃结果会让观察窗永远等不到一次有效扫描（探索经验
                # 结算 tip 页实测误报「普通怪结算未确认」）。命中框坐标轻微滞后无害，
                # 下一轮会重新定位
                if found:
                    return found
                return 'closed' if time.monotonic() >= close_after else None

            # 观察窗拍距 0.4s：与 Find_finish 等结算页出现的节奏一致、贴近点击间隙。
            # 每个新帧的全量扫描含 3 模板 + 2-3 次 OCR，更快只会对转场空帧反复烧
            # OCR，下一层结算的拾取延迟最多多 0.2s（1.8s 窗里可忽略）
            page = self.wait_until(followup, time_out=self.CLOSE_HOLD_SECONDS + 2, settle_time=0,
                                   post_action=lambda: self.sleep(0.4))
            if page == 'closed':
                return True
            if not page:
                # 预算内没有任何一轮有效扫描（帧冻结、点击被吞画面未动）：按唯一
                # 失败判据复核当前帧——仍见结算页则当作下一层继续点，否则净空交还
                page = self._settlement_page(read_tip=True, read_time=True, read_secret_rank=secret,
                                             after_settlement=True)
                if not page:
                    return True
        return False
