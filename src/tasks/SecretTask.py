import re
import time

from src.task_settings import configure_preset_settings
from src.tasks.BaseBattleTask import BaseBattleTask


class SecretTask(BaseBattleTask):
    COUNT_DRIVEN = False
    _LOCK_BOX = (0.86, 0.93, 0.91, 1.0)
    _LAYER_STATUS_BOX = (0.32, 0.16, 0.44, 0.89)
    _LAYER_STATUS_RE = re.compile(r'未通关|^\d{1,2}[:：]\d{2}$')
    README = """## 任务说明
进入本周竞速副本，挑战层表中标记「未通关」的楼层，最多打十场。当前页只显示通关用时，或体力不足时，返回庭院。
## 阵容
- 使用当前阵容时，从首场起自动准备。
- 开启预设换队并填写队伍名后，先在式神录应用御魂，再在首场准备页换上该队式神。第二场起锁定阵容。找不到指定队伍时结束任务。"""

    FLOW_CHART = [
        ("start", "返回庭院"),
        ("step", "使用预设时，在式神录应用指定队伍的御魂"),
        ("step", "进入探索，打开「秘闻」，选择列表首个副本进入竞速"),
        ("loop", "逐层挑战，最多十场", [
            ("dec", "当前页有未通关楼层？", [
                ("否", [
                    ("step", "看到通关用时后结束", "无法识别层表时停止任务"),
                ]),
                ("是", [
                    ("step", "选择该层挑战，首场按预设设置准备阵容"),
                    ("step", "第二场起锁定阵容并自动准备"),
                    ("step", "胜利后继续查找下一层", "战败、超时或体力不足时结束"),
                ]),
            ]),
        ]),
        ("end", "返回庭院"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # 秘闻按「未通关」逐层打，不由次数/时限驱动
        self._drop_config_keys("AttackNumber", "Time Limit")
        self.name = "周常-秘闻竞速"
        self.description = "自动通关秘闻副本竞速：逐层挑战「未通关」章节直到全部通关，配置一套稳定通关的阵容即可"

        self.default_config.update({
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
        })
        configure_preset_settings(self.config_type)
        self.config_description.update({
            "Preset Enable": "预设换队：开启后任务开始在式神录按「队伍名」套对应御魂（秘闻准备界面的"
                             "预设不换御魂），首场进战斗前先解锁——在准备页「预设」面板选同名队伍换出战"
                             "式神（只换式神不换御魂，点出战无提示直接关闭）再点准备开战，第二场起重新"
                             "上锁走自动准备；套用/换队失败直接结束任务",
            "Team Name": "要应用的式神录预设名称（预设列表里的队伍名字）；留空不换队，"
                         "保持原流程（首场即上锁自动准备直进）",
            "Group Name": "队伍预设分组名（可选）：式神录套御魂和首场准备页「预设」面板"
                          "都先定位到该分组再找队伍，留空在当前分组里直接找",
        })
    def run(self):
        self._humanize_reset()
        t0 = time.time()
        try:
            self.in_home_and_back()
            # 秘闻没有页面「队伍预设」面板，准备界面的预设也不会替换御魂：进战斗前先在式神录套御魂；
            # 套用失败按失败收尾，不拿错误御魂进入竞速（未填队伍名=不套直接打）
            if self.config.get("Preset Enable") and not self._apply_preset_souls():
                self.log_warning("预设御魂应用失败，结束秘闻竞速")
                return False
            if not self.secret_page():
                self.log_warning("找不到页面")
                return False
            if not self.secret_battle():
                self.log_warning("秘闻失败")
                return False
            return True
        finally:
            self.log_summary(t0, "秘闻小结")

    def secret_page(self):
        self.into_explore()
        self.info_set("步骤", "进入探索页面")

        if self.wait_click_feature('Exploration_Secret', threshold=0.7,
                                   box=self.B('bottom'),
                                   raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("探索 Exploration_Secret")
        elif self.wait_click_ocr(match=re.compile("秘闻"),
                                 box=self.box_of_screen(0.40, 0.88, 0.49, 0.99),
                                 raise_if_not_found=False, time_out=2, after_sleep=1):
            self.log_info("探索 OCR 兜底点击秘闻副本")
        # 标题「秘闻副本」(0.123,0.037,0.227,0.094)，原 x2=0.17 会截断「副本」
        if self.wait_ocr(match=re.compile("秘闻|副本"),
                                   time_out=6,
                                   box=self.box_of_screen(0, 0, 0.25, 0.12)):
            self.log_info("进入秘闻页面")
            self.click_relative(0.5,0.1)
            self._swipe(0.36, 0.22, 0.37, 0.86, 0.2)
            self._swipe(0.36, 0.22, 0.37, 0.86, 0.2)
            self._swipe(0.36, 0.3,0.37, 0.81,0.2)
            self.sleep(1)
            self.click_relative(0.22, 0.24)
            # 「进入」(0.900,0.855,0.963,0.923)
            if self.wait_click_ocr(match=re.compile("进入"),
                                box=self.box_of_screen(0.87, 0.82, 0.98, 0.95),
                                raise_if_not_found=False,
                                time_out=3, after_sleep=1):
                self.log_info("进入竞速")
                return True
            self.log_warning("秘闻列表页找不到「进入」按钮")
            return False
        else:
            self.log_info('找不到秘闻')
            return False
    def secret_battle(self):
        # 副本列表和普通详情也显示章节名，竞速层表的状态栏显示未通关或完成用时。
        if not self.wait_ocr(match=self._LAYER_STATUS_RE, box=self.box_of_screen(*self._LAYER_STATUS_BOX),
                             time_out=6, raise_if_not_found=False):
            self.log_warning("未识别到秘闻竞速层表")
            self.Back_Home()
            return False
        team_name = self._preset_swap_team()
        self.count = 1
        if team_name:
            # 配了队伍先解锁：锁定=自动准备直进，准备页不出现就没机会换式神；
            # 御魂已在任务开始由式神录套用，首场在准备页换式神（Lock_team 解锁无状态确认，
            # best-effort——图标识别不到会告警按原状继续）
            self.Lock_team(self._LOCK_BOX, lock=False)
        else:
            self.Lock_team(self._LOCK_BOX)
        while self.count <= 10:
            if self._stamina_recent():
                # 体力不足：退出本层循环走既有 Back_Home 收尾（秘闻失败路径原本不回主页，
                # 借这里统一收口），按完成计（已通关层数保留）
                self._stamina_quit("秘闻竞速")
                break
            if self.wait_click_ocr(match=re.compile("未通关"),
                                   box=self.box_of_screen(*self._LAYER_STATUS_BOX),
                                   time_out=6, raise_if_not_found=False):
                self.log_info("已选择未通关楼层")
            else:
                statuses = self.ocr(match=self._LAYER_STATUS_RE, box=self.box_of_screen(*self._LAYER_STATUS_BOX))
                if not statuses or any('未通关' in status.name for status in statuses):
                    self.log_warning("无法确认当前页的竞速楼层已通关")
                    self.Back_Home()
                    return False
                self.log_info("当前页的竞速楼层已通关")
                break
            if self.count == 2:
                # 仅第二场补锁一次：首场已在准备页换好式神，锁=自动准备直进
                # （未配队伍时为原有行为）
                self.log_info("第二场重新锁定阵容")
                self.Lock_team(self._LOCK_BOX, confirm=2 if team_name else 0)

            self.click_rect_random((0.87, 0.77, 0.94, 0.89))
            self.log_info("进入战斗")

            if team_name and self.count == 1:
                # 解锁态首场落在准备页：预设面板换式神（只换式神不换御魂，出战无提示
                # 直接关闭）再点准备开战；任一步失败即败（两段式换装的式神段）
                if not self.prep_panel_swap(team_name, str(self.config.get("Group Name") or "").strip()):
                    self.log_warning("准备页「预设」面板换队失败（找不到队伍或面板未响应），结束秘闻竞速")
                    # 仍在准备页：盲点左上箭头退回层表页再收尾，别把 Back_Home 留在
                    # 准备页死角（Back_Home 穿不透准备页）
                    self.click_rect_random(self.PREP_BACK_RECT, after_sleep=1)
                    return self._layer_table_fail_exit()
            state, _ = self.wait_battle_start(self._race_battle_state)
            if not state:
                if self._stamina_recent():
                    self._stamina_quit("秘闻竞速")
                    break
                if self.ready_drum_button():
                    self.log_warning("准备页未响应，退回层表页结束秘闻竞速")
                    self.click_rect_random(self.PREP_BACK_RECT, after_sleep=1)
                    return self._layer_table_fail_exit()
                if self.ocr(match=re.compile('未通关'), box=self.box_of_screen(*self._LAYER_STATUS_BOX)):
                    self.log_warning("仍在竞速层表页，挑战未开始")
                    return self._layer_table_fail_exit()
            if state != 'settled':
                self.apply_battle_controls(first_battle=self.count == 1)

            res = self.secret_battle_find_finish()
            if res == 2:
                self.log_warning("战斗失败！！")
                return self._layer_table_fail_exit()
            elif res == 3:
                self.log_warning("战斗超时！！")
                return self._layer_table_fail_exit()
            self.log_info(f"第 {self.count} 个挑战")
            self.count += 1
        self.sleep(1)
        # 34e 实测左上蓝底返回箭头 x=0.018~0.071, y=0.025~0.102（中心 0.045, 0.063）；原 x=0 点偏到屏幕最左缘
        self.click_rect_random((0.035, 0.053, 0.055, 0.073), after_sleep=1)
        if self.Back_Home():
            return True
        else:
            return False

    def _race_battle_state(self):
        if self.find_one('Battle_Finish', threshold=0.7, box=self.B('Battle_Finish')):
            return 'settled'
        return self.battle_entry_state()

    def _layer_table_fail_exit(self):
        """失败收尾：沿成功路径同款出口把现场带回主页——层表页左上
        箭头退秘闻列表页 → Back_Home 点主页按钮——再返回 False。Back_Home 从层表页
        全链 MISS（无 Home_Button、Back 横幅模板不命中蓝箭头），不先退出的话下轮
        任务只能走重启恢复。退出本身失败不影响失败结论。"""
        self.click_rect_random((0.035, 0.053, 0.055, 0.073), after_sleep=1)
        self.Back_Home()
        return False

    def secret_battle_find_finish(self):
        """
                等待战斗结束并处理结算画面。

                Returns:
                    1  战斗成功
                    2  战斗失败
                    3  超时
                """
        result = 1
        rounds = 0  # 失败结算 OCR 隔轮扫门控：单次 ~72ms 是轮询主成本（仿 Find_finish rounds%2 先例）

        def check():
            nonlocal result, rounds
            rounds += 1
            # 单帧合并扫描两路结算标志（模板毫秒级）：旧结构两段 wait_click_feature 串行各烧 1s，
            # 战斗常态每轮固定 ~2.2s；改单帧扫描 + post_action 0.2s 轮询后常态每轮 ~0.25s，
            # 结算响应从最坏 ~2.2s 缩到 ~0.3s（模板/阈值/点击目标/失败路径均不变）
            if res := self.find_one('Battle_Finish', threshold=0.7,
                                    box=self.B('Battle_Finish')):
                self.click(res, after_sleep=0.5)
                if res1 := self.find_one('Battle_Finish', threshold=0.7,
                                         box=self.B('Battle_Finish')):
                    self.click(res1)
                    self.sleep(0.5)
                    self.log_info("第一次没点到")
                    return True
                else:
                    self.log_info("第一次点到")
                    return True
            if res := self.find_one('Battle_Success', threshold=0.9,
                                    box=self.box_of_screen(0, 0, 0.49, 0.43)):
                self.click(res, after_sleep=0.5)
                self.log_info("已点击胜利横幅，等待结算按钮")
                # 胜利横幅后仍需点击 Battle_Finish 结算按钮，继续轮询等待
                return False
            # 失败页停留数秒，隔轮扫最坏 +0.2s 识别延迟，仍远快于旧结构 ~2.2s 的轮间隔
            if rounds % 2 and self.ocr(match=re.compile("提升|再次|阴阳师"),
                                       box=self.box_of_screen(0.22, 0.53, 0.79, 0.8)):
                result = 2
                if res := self.find_one('Battle_Failure', threshold=0.9,
                                        box=self.B('Battle_Failure')):
                    self.click_rect_random(res)
                    self.log_info("已点击战斗失败画面")
                return True
            return False

        # 未命中时 post_action 间隔 0.2 秒轮询（与基类 Find_finish 同构）
        if self.wait_until(check, time_out=self.BattleTime, settle_time=0, raise_if_not_found=False,
                           post_action=lambda: self.sleep(0.2)):
            return result

        self.log_warning("战斗结束超时")
        return 3




