"""御魂页副本的单人挑战流程 Mixin（SoulPageSoloMixin）：八岐大蛇与业原火共用。

探索底栏「御魂」进御魂页（_enter_soul_page）、选层页点「挑战」进战（_alone_round）、
结算识别（_solo_result：宠物寻宝的「发现宝藏」奖励弹窗 / 结算按钮 / 通用胜负画面）与退出回庭院
（_alone_exit）。副本差异经类属性与钩子表达：
- SOLO_CHALLENGE_BOX：选层页右下「挑战」钮（有无「组队」钮时位置不同）；
- _solo_entry_veto：进战等待期间的否决钩子（业原火入场券不足 toast）。

混入方须同时继承 BaseTeamDungeonTask（Alone_battle 循环、_wait_battle_result）。
"""
import re


class SoulPageSoloMixin:
    SOLO_CHALLENGE_BOX = (0.87, 0.79, 0.98, 0.90)   # 八岐大蛇选层页「挑战」（左侧紧邻「组队」钮）

    def _enter_soul_page(self):
        """探索 → 底栏「御魂」→ 以左上「御魂」标题确认到达。

        落点是四张塔卡的总览页（八岐大蛇/业原火/卑弥呼/永生之海），进哪个塔由调用方点卡。
        加成在进探索前于庭院开启（buff 主页化）。点击被吞由 click_entry_confirm
        补点一次；未确认页面前不点页内任何目标。"""
        self._open_buff_logged()
        if not self.into_explore():
            self.log_warning("未进入探索地图")
            return False

        def click_soul():
            if self.wait_click_feature('Exploration_Soul', threshold=0.7,
                                       box=self.B('bottom'),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
                self.log_info("探索 Soul")
            elif self.ocr_and_click(['御魂', '御', '魂'], 1, box=self.box_of_screen(0.02, 0.86, 0.14, 0.99)):
                # 兜底框覆盖底栏「御魂」文字（48 号截图实测 x≈0.055-0.105；旧框 0.18-0.26
                # 罩在「觉醒材料」上，永远兜不住「御魂」）
                self.log_info("已点击「御魂」入口")
            else:
                # 补点会重走闭包，此处只记日志不重复留证；失败留证统一在下方出口
                self.log_warning('找不到探索底栏「御魂」入口')

        # 29 号截图：御魂标题在左上 (0.11-0.17, 0-0.1)；以标题确认到达
        if self.click_entry_confirm(
                click_soul,
                lambda: self.ocr(match=re.compile("御魂"), box=self.box_of_screen(0.11, 0, 0.17, 0.1)),
                window=6):
            self.info_set("步骤", "进入御魂页")
            return True
        self.log_warning("未确认御魂页标题，进入御魂失败", screenshot=True)
        return False

    # ---------- 单人挑战与结算 ----------

    def _solo_result(self):
        """首场先找结算按钮，续场先找宠物寻宝的「发现宝藏」奖励弹窗。通用胜负画面交给结算流程。"""
        def finished():
            return self.find_one('Battle_Finish', threshold=0.7, box=self.B('Battle_Finish'))

        if self.count == 1 and (button := finished()):
            return button
        if self.ocr(match=re.compile('发现宝藏'), box=self.box_of_screen(0.36, 0.18, 0.65, 0.33)):
            return 'treasure'
        if self.count != 1 and (button := finished()):
            return button
        return 'settled' if self.battle_result_visible() else None

    def _solo_entry_veto(self):
        """进战等待每拍的否决钩子：返回原因文本即中止等待，本圈按完成收尾；默认不否决。"""
        return None

    def _solo_wait_target(self, entering):
        """进战/结算等待的单帧目标：体力拦截 → 进战否决（仅进战段）→ 结算画面。

        entering=True 为点「挑战」后的首段等待，再认战斗画面；否决只在这一段查：
        入口被拒的提示点完立刻出现，而结算段要等完整场战斗，逐拍多查一次 OCR 不划算。
        entering=False 的续等只认结算（此时返回 'battle' 会被下游当成结算按钮去点）。"""
        if self._stamina_recent():
            return 'stamina'
        if entering and (reason := self._solo_entry_veto()):
            return 'aborted', reason
        if entering:
            return self._solo_result() or ('battle' if self.battle_controls_visible() else None)
        return self._solo_result()

    def _alone_round(self):
        """从选层页挑战，领取宝藏或关闭本场结算。

        返回 'done' 表示进战被否决：本圈未开战，按完成收尾。"""
        if not self.ocr_and_click(['挑战'], box=self.box_of_screen(*self.SOLO_CHALLENGE_BOX)):
            self.log_warning('选层页未找到「挑战」')
            return False

        result = self.prepare_battle(first_battle=self.count == 1,
                                     observe=lambda: self._solo_wait_target(entering=True))
        if not result or result == 'battle':
            result = self.wait_until(lambda: self._solo_wait_target(entering=False),
                                     time_out=self.BattleTime + 15, settle_time=0,
                                     raise_if_not_found=False, post_action=lambda: self.sleep(0.3))
        if result == 'stamina':
            return False
        if isinstance(result, tuple):
            self.log_info(f"战斗未开始：{result[1]}，按完成收尾")
            return 'done'
        if result == 'treasure':
            self.click_relative(0.1, 0.1, after_sleep=0.5)
            self.log_info("战斗结算：宠物寻宝的「发现宝藏」奖励弹窗已关掉")
            return True
        if result == 'settled':
            return self._wait_battle_result()
        if result:
            self.click_box(result, after_sleep=1)
            return True
        self.log_warning('等待御魂战斗结算超时')
        self.snapshot('御魂单人-战斗结束未确认')
        return False

    def _alone_exit(self):
        """单人模式结束：Home_Button → 回主页。"""
        self.wait_click_feature("Home_Button", box=self.B("Home_Button"), threshold=0.8,
                                raise_if_not_found=False, time_out=6, after_sleep=2)
        self.in_home_and_back()
        return True
