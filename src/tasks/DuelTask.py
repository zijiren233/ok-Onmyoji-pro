import re
import time

from ok import TaskDisabledException

from src.task_settings import configure_preset_settings, order_settings
from src.tasks.BaseBattleTask import BaseBattleTask
from src.tasks.stop_navigation import default_return_action, queue_return_home

DUEL_RANKS = ["一段", "二段", "三段", "四段", "五段", "六段", "七段", "八段", "九段", "名仕"]

_DUEL_RANKS_RE = re.compile(r"^(?:" + "|".join(DUEL_RANKS) + r")$")


class DuelTask(BaseBattleTask):
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
挂机打斗技：目标段位选「一段」时按挑战次数收尾，其它段位一直打到该段位即停。
每场自动点「自动上阵」与「自动战斗」（高段位轮换选式神模式），绿标按配置集火。
## 要点
- 斗技没有页面「队伍预设」面板，准备界面的预设也不换御魂：开启预设御魂时，
  任务开始先在式神录按队伍名套好御魂再进町中。
- 町中原生与极致（新版）两种皮肤自动适配：先找灯笼「斗技」，没有则进「町中武馆」再点竖牌「斗技」。
- 点「战」可能弹「部分被动阴阳术已卸下」：自动点「忽略」不一键装备；进攻阵容确认页自动点「确定」鼓开战。
- 结算是斗技专用链路（右上胜利/失败横幅判胜负 + 「点击屏幕继续」逐屏点掉含胜场奖励弹窗）。
- 上阵顺序请第一次手动设置好；长时间没打过斗技请先手动打一场消除赛季弹窗。
- 战败不算失败继续下一场；战斗超时/异常才中止任务。"""
    FLOW_CHART = [
        ("start", "启动：周常-斗技"),
        ("step", "回主页", "开启预设御魂：先在式神录按「队伍名」应用御魂（失败直接结束任务）"),
        ("step", "进町中 → 找斗技入口", "原生皮肤点灯笼「斗技」；极致皮肤先进「町中武馆」再点竖牌「斗技」；都未命中 return False"),
        ("step", "进斗技大厅 → 点空白处关赛季弹窗"),
        ("dec", "目标段位?", [
            ("一段", [
                ("note", "按挑战次数挂机：打满挑战次数后收尾"),
            ]),
            ("二段~名仕", [
                ("note", "按段位挂机：每场前读当前段位，达标即停"),
            ]),
        ]),
        ("loop", "战斗循环（挑战时限统一生效）", [
            ("step", "点「战」开战（弹被动阴阳术点忽略）→ 确定鼓 → 点「自动上阵」「自动战斗」", "检测不到只告警不中断"),
            ("step", "绿标集火（按绿标配置）"),
            ("step", "等结算（斗技专用：胜利/失败横幅+点击屏幕继续）", "战败继续下一场；超时/异常 → Back_Home → return False"),
            ("step", "_grind_rest 短休（时间制）"),
        ]),
        ("step", "Back_Home"),
        ("end", "结束"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "周常-斗技"
        self.description = "挂机打斗技：目标段位选「一段」时按挑战次数收尾，其它段位打到该段位即停；自动点「自动上阵」与「自动战斗」（轮换选式神模式），上阵顺序请第一次手动设置好；长时间没打过斗技请先手动打一场消除弹窗"
        self.default_config.update({
            "Duel": "一段",
            "Preset Enable": False,
            "Team Name": "",
            "Group Name": "",
        })
        self.config_type.update({
            "Duel": {
                "type": "drop_down",
                "options": list(DUEL_RANKS),
                "sub_configs": {DUEL_RANKS[0]: ["AttackNumber"]},
            },
        })
        configure_preset_settings(self.config_type)
        # 显示顺序：目标段位（一段时挑战次数缩进其下）→ 时限/战斗参数 → 拟人留证 → 预设御魂
        order_settings(self.default_config,
                       "Duel", "AttackNumber",
                       "Time Limit", "BattleTime", "Green Enable",
                       "Humanize Enable", "Humanize Min", "Humanize Max", "Evidence Shots",
                       "Preset Enable", "Team Name", "Group Name", "翻页上限")
        self.config_description.update({
            "Duel": "目标段位：选「一段」时按挑战次数挂机，其它段位会一直打到该段位后收尾",
            "AttackNumber": "「斗技」选「一段」时生效：按挑战次数挂机，打满该次数即收尾，适合每周刷斗技积分换蓝票的玩家",
            "Preset Enable": "预设御魂：斗技页面没有「队伍预设」面板，战斗准备界面的预设也不会替换御魂；"
                             "开启后进战斗前在式神录按「队伍名」应用对应御魂配置（不换出战式神），"
                             "应用失败时直接结束任务，不拿错误御魂硬打",
            "Team Name": "要应用的式神录预设名称（预设列表里的队伍名字）；留空跳过御魂应用，按当前配置战斗",
            "Group Name": "队伍预设分组名（可选）：式神录应用御魂先定位到该分组再找队伍，"
                          "留空在当前分组里直接找",
        })

        # 斗技战斗位与通用位不同：green 固定点表仅作量测记录/矩形中心参考保留
        self.green = {
            1: (0.25, 0.60),
            2: (0.39, 0.545),
            3: (0.52, 0.535),
            4: (0.65, 0.545),
            5: (0.79, 0.615),
            6: (0.52, 0.71),
        }
        # 绿标按钮矩形区域 (x1, y1, x2, y2)：change_auto 的绿标（Green Enable>0 时）点击落点
        self.green_rects = {
            1: (0.24, 0.56, 0.26, 0.64),
            2: (0.38, 0.52, 0.40, 0.57),
            3: (0.51, 0.51, 0.53, 0.56),
            4: (0.64, 0.52, 0.66, 0.57),
            5: (0.78, 0.58, 0.80, 0.65),
            6: (0.51, 0.69, 0.53, 0.73),
        }

    def _current_rank_idx(self):
        """大厅段位在两场之间固定，两帧读到同一段位才决定是否继续匹配。"""
        box = self.box_of_screen(0.42, 0.58, 0.58, 0.74)
        previous = None

        def confirmed_rank():
            nonlocal previous
            hits = self.ocr(match=_DUEL_RANKS_RE, box=box)
            rank = hits[0].name if len(hits) == 1 else None
            confirmed = rank if rank == previous else None
            previous = rank
            return confirmed

        for attempt in range(6):
            if attempt:
                self.click_rect_random((0.24, 0.16, 0.77, 0.32), after_sleep=1)
                previous = None
            rank = self.wait_until(confirmed_rank, time_out=3, settle_time=0, post_action=lambda: self.sleep(0.2))
            if rank:
                return DUEL_RANKS.index(rank)
        return -1

    def _dismiss_passive_popup(self):
        """点「战」后可能弹「部分被动阴阳术已卸下，是否一键装备？」：按既定口径
        点「忽略」不一键装备（忽略按钮实测中心 (0.411,0.607) conf 1.0）；未弹出静默跳过。"""
        if self.wait_ocr(match=re.compile('一键装备|被动阴阳术'),
                         box=self.box_of_screen(0.30, 0.34, 0.70, 0.52),
                         raise_if_not_found=False, time_out=2):
            if self.wait_click_ocr(match=re.compile('^忽略$'),
                                   box=self.box_of_screen(0.32, 0.55, 0.50, 0.67),
                                   raise_if_not_found=False, time_out=2, after_sleep=0.8):
                self.log_info("已忽略被动阴阳术一键装备弹窗")
            else:
                self.log_warning("一键装备弹窗未点中「忽略」，继续后续流程")

    def _start_match_drum(self):
        """点起战鼓进入匹配。start 鼓：该位读「练」conf 0.999（非「战」）——下游链
        （匹配→对方选择→胜利→胜场奖励）端到端实证可跑通；该鼓是否计段位 NEEDS LIVE，
        实机确认一次。自动上阵缺席且鼓位仍读出「战/练」字样（匹配页无此鼓）时说明
        首点未生效、匹配未启动：补点一次，避免 120s 空等后中止任务。"""
        self.click_rect_random((0.92, 0.81, 0.95, 0.88))
        self._dismiss_passive_popup()
        if self.wait_click_feature('Duel_Auto_Choose', threshold=0.8,
                                   time_out=6, box=self.box_of_screen(0.0, 0.13, 0.08, 0.27),
                                   raise_if_not_found=False):
            return
        self.log_warning("没有检测到自动上阵")
        if self.ocr(match=re.compile('^[战斗练]$'), box=self.box_of_screen(0.90, 0.79, 0.97, 0.90)):
            self.log_info("起战鼓仍在（首点未生效），补点一次")
            self.click_rect_random((0.92, 0.81, 0.95, 0.88))
            self._dismiss_passive_popup()

    def _wait_confirm_then_battle(self):
        """点「战」后到开战的过渡等待（33b 匹配 → 118 进攻阵容确认 → 战斗内）：
        轮询中出现「确定」鼓（ (0.919,0.835) conf 1.0；大厅战/练鼓与匹配页均无「确定」，
        33/33b 负样本实测）即点击确认开战；左下「自动战斗」徽标出现（已开战）即点击并返回 True。
        超时（120s）返回 False，由调用方按原语义告警继续。"""
        def confirm_or_auto():
            # 单帧探测：内层 wait(1s)×2 会把外层 0.3s 节流击穿到 ~87% 满速占空比
            if hit := self.ocr(match=re.compile('^确定$'),
                               box=self.box_of_screen(0.87, 0.78, 0.99, 0.98)):
                self.click_box(hit[0], after_sleep=0.8)
                self.log_info("已点确定鼓确认进攻阵容")
                return False
            if auto := self.find_one('Duel_Auto_Battle', threshold=0.8,
                                     box=self.box_of_screen(0.0, 0.74, 0.13, 0.99)):
                self.click(auto, after_sleep=0.8)
                return True
            return False
        return bool(self.wait_until(confirm_or_auto, time_out=120, settle_time=0,
                                    raise_if_not_found=False,
                                    post_action=lambda: self.sleep(0.3)))

    def _duel_find_finish(self, battle_time):
        """按胜负横幅判定结果，关闭结算和胜场奖励后回到大厅才计入场次。"""
        result = None
        tip_box = self.box_of_screen(0.34, 0.87, 0.67, 1.0)
        banner_box = self.box_of_screen(0.40, 0.02, 0.95, 0.40)
        lobby_box = self.box_of_screen(0, 0, 0.2, 0.2)

        def check():
            nonlocal result
            frame = self.frame
            if frame is None:
                return None
            banner = self.ocr(match=re.compile(r'^(胜利|失败)$'), box=banner_box, frame=frame)
            failed = not banner and self.find_one('Battle_Failure', threshold=0.9,
                                                  box=self.B('Battle_Failure'), frame=frame)
            tip = self.ocr(match=self.CONTINUE_TIP_RE, box=tip_box, frame=frame)
            if self.frame is not frame:
                return None
            if banner or failed:
                result = 2 if failed or any(hit.name == '失败' for hit in banner) else 1
            if tip and result:
                self.click_rect_random((0.49, 0.89, 0.97, 0.96), after_sleep=0.5)
            elif failed:
                self.click_rect_random((0.1, 0.1, 0.9, 0.47), after_sleep=0.5)
            elif result and not banner and self.ocr(match='斗技', box=lobby_box, frame=frame) and self.frame is frame:
                return result

        if result := self.wait_until(check, time_out=battle_time, settle_time=0,
                                     raise_if_not_found=False, post_action=lambda: self.sleep(0.2)):
            self._bump('win' if result == 1 else 'lose')
            return result
        self.log_warning("战斗结束超时")
        self._bump('timeout_fight')
        return 3

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        owner = getattr(self.executor, 'current_task', None)
        try:
            self.in_home_and_back()
            # 斗技没有页面「队伍预设」面板，准备界面的预设也不会替换御魂：进战斗前先在式神录套御魂；
            # 套用失败按失败收尾，绝不拿错误御魂硬打（未填队伍名=不套直接打，段位/积分代价不可逆）
            if self.config.get("Preset Enable") and not self._apply_preset_souls():
                self.log_warning("预设御魂应用失败，结束斗技")
                return False

            if self.duel_page() is False:
                return False
            return self.battle()
        except TaskDisabledException:
            queue_return_home(self, owner, default_return_action, self.name)
            raise
        finally:
            self.log_summary(t0, "斗技小结")
    def duel_page(self):
        if not self.into_town():
            return False

        # 同时探测町中原生模式（补7：灯笼「斗技」）与极致模式（补6→补8：先点「町中武馆」再点「斗技」）
        def find_town_entry():
            if hit := self.find_one('Duel', threshold=0.8, box=self.B('Duel')):
                return ('native', hit)
            if res := self.ocr(match=re.compile('町中武馆|武馆'), box=self.B('Town_Wuguan')):
                return ('extreme', res[0])
            if res := self.ocr(match=re.compile('^斗[技枝]$'), box=self.B('Duel_Ocr')):
                return ('native', res[0])
            return None

        entry = self.wait_until(find_town_entry, time_out=6, settle_time=0, raise_if_not_found=False)
        if not entry:
            self.log_warning("没找到斗技或町中武馆")
            return False

        mode, box = entry
        if mode == 'native':
            self.click_box(box, after_sleep=1)
            self.log_info("进入斗技（町中原生模式）")
        else:
            self.click_box(box, after_sleep=1.2)
            self.log_info("进入町中武馆（町中极致模式）")
            if self.wait_click_ocr(match=re.compile('^斗[技枝]$'),
                                   box=self.B('Town_Wuguan_Duel'),
                                   time_out=6, raise_if_not_found=False, after_sleep=1):
                self.log_info("进入斗技")
            else:
                self.log_warning("町中武馆内没找到斗技")
                return False

        # 长时间不进入消除弹窗：避开 33 顶部赛季横幅「寻龙逐英/前往」(y<=0.13)
        self.click_rect_random((0.35, 0.16, 0.65, 0.28))
        return True

    def battle(self):
        target = self.config["Duel"]
        target_idx = DUEL_RANKS.index(target) if target in DUEL_RANKS else 0
        self.log_info(f"目标段位:{target}, 模式:{'按次数' if target_idx == 0 else '按段数'}")
        self.count = 1
        while True:
            # 挑战时限对两种模式统一生效；按次数模式另有次数上限
            if self._time_up():
                break
            if target_idx == 0 and self.AttackNumber > 0 and self.count > self.AttackNumber:
                break
            for _ in range(3):
                if self.wait_ocr(match="斗技", box=self.box_of_screen(0, 0, 0.2, 0.2),
                                 time_out=3, raise_if_not_found=False):
                    self.log_info("进入战斗准备页面")
                    break
                self.click_rect_random((0.44, 0.17, 0.55, 0.27))
            else:
                self.log_warning("未确认返回斗技大厅，结束匹配", screenshot=True)
                self.Back_Home()
                return False
            if target_idx != 0:
                # 目标段位模式：完成清弹窗和段位读取后再判断是否达标
                cur_idx = self._current_rank_idx()
                if cur_idx >= target_idx:
                    self.log_info(f"已达到目标段位 {target}，停止斗技")
                    break
                if cur_idx < 0:
                    self.log_warning("无法确认当前段位，停止匹配", screenshot=True)
                    self.Back_Home()
                    return False
                self.log_info(f"当前段位:{DUEL_RANKS[cur_idx]}")
            self.sleep(1)
            self._start_match_drum()
            if not self._wait_confirm_then_battle():
                self.log_warning("没有检测到自动战斗")
            elif target_slot := self.GreenNum:
                self.click_rect_random(self.green_rects[target_slot])
            res = self._duel_find_finish(self.BattleTime)
            if res == 2:
                # 正常战败：记录后继续下一场
                self.log_warning("斗技战败，继续下一场")
            elif res != 1:
                # 超时等异常情况：中止任务
                self.log_warning(f"战斗未正常结束（返回码 {res}），中止斗技")
                self.Back_Home()
                return False
            self.log_info(f"{self.count}次斗技战斗结束")
            self.count += 1
            self._grind_rest("斗技")  # 时间制短休
        self.Back_Home()
        return True




