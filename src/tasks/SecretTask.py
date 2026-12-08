import re
import time

from ok import TaskDisabledException

from src.task_settings import configure_preset_settings
from src.tasks.BaseBattleTask import BaseBattleTask
from src.tasks.stop_navigation import default_return_action, queue_return_home
from src.tasks.secret_realm import RACE_BACK_RECT, RACE_LAYER_STATUS_BOX


class SecretTask(BaseBattleTask):
    COUNT_DRIVEN = False
    _LOCK_BOX = (0.86, 0.93, 0.91, 1.0)
    _LAYER_STATUS_BOX = RACE_LAYER_STATUS_BOX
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
        owner = getattr(self.executor, 'current_task', None)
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
        except TaskDisabledException:
            queue_return_home(self, owner, default_return_action, self.name)
            raise
        finally:
            self.log_summary(t0, "秘闻小结")

    def secret_page(self):
        if not self.into_explore():
            self.log_warning("未进入探索地图")
            return False
        self.info_set("步骤", "进入探索页面")

        def click_secret():
            if self.wait_click_feature('Exploration_Secret', threshold=0.7,
                                       box=self.B('bottom'),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
                self.log_info("探索 Exploration_Secret")
            elif self.wait_click_ocr(match=re.compile("秘闻"),
                                     box=self.box_of_screen(0.40, 0.88, 0.49, 0.99),
                                     raise_if_not_found=False, time_out=2, after_sleep=1):
                self.log_info("探索 OCR 兜底点击秘闻副本")

        # 标题「秘闻副本」(0.123,0.037,0.227,0.094)，原 x2=0.17 会截断「副本」；点击被吞补点一次
        if self.click_entry_confirm(
                click_secret,
                lambda: self.ocr(match=re.compile("秘闻|副本"),
                                 box=self.box_of_screen(0, 0, 0.25, 0.12)),
                window=6):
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
        self.log_warning("未确认进入秘闻页面")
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
        self.invalidate_lineup_lock()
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
            swap_team = bool(team_name and self.count == 1)
            if swap_team:
                self.Lock_team(self._LOCK_BOX, lock=False)
            else:
                self.ensure_lineup_locked(self._LOCK_BOX)

            self.click_rect_random((0.87, 0.77, 0.94, 0.89))
            self.log_info("进入战斗")

            if swap_team:
                # 解锁态首场落在准备页：预设面板换式神（只换式神不换御魂，出战无提示
                # 直接关闭）再点准备开战；任一步失败即败（两段式换装的式神段）
                if not self.prep_panel_swap(team_name, str(self.config.get("Group Name") or "").strip()):
                    self.log_warning("准备页「预设」面板换队失败（找不到队伍或面板未响应），结束秘闻竞速")
                    # 仍在准备页：盲点左上箭头退回层表页再收尾，别把 Back_Home 留在
                    # 准备页死角（Back_Home 穿不透准备页）
                    self.click_rect_random(self.PREP_BACK_RECT, after_sleep=1)
                    return self._layer_table_fail_exit()
            # 仅换队那一场面板刚出战收起、页面早已落定：单帧亮鼓即点；
            # 其余场次（层表点击/锁定直开）不经准备页或全新加载，保持两次亮鼓确认
            state, _ = self.wait_battle_start(self.secret_battle_entry_state,
                                              quick_drum=swap_team)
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

            res = self.Find_finish(self.BattleTime, secret=True)
            if res == 2:
                self.log_warning("战斗失败！！")
                return self._layer_table_fail_exit()
            elif res == 3:
                self.log_warning("战斗超时！！")
                return self._layer_table_fail_exit()
            self.log_info(f"第 {self.count} 个挑战")
            self.count += 1
        self.sleep(1)
        self.click_rect_random(RACE_BACK_RECT, after_sleep=1)
        return bool(self.Back_Home())

    def _layer_table_fail_exit(self):
        """从层表返回秘闻列表，再回庭院。"""
        self.click_rect_random(RACE_BACK_RECT, after_sleep=1)
        self.Back_Home()
        return False
