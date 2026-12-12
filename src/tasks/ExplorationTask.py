import re
import random
import time

from src.task_settings import order_settings
from src.tasks.BuffBattleTask import BuffBattleTask
from src.tasks.mixins.invite import FriendInviterMixin

# 高频 OCR 目标词预编译：循环/轮询内复用，避免每圈重复 compile（行为不变）
_RE_EXPLORE_LANDING = re.compile('探索|二十八')  # 章节落地页（详情页右下角「探索」/大地图「第二十八章」）
_RE_ROTATION = re.compile('轮换')                # 章节场景左下角「自动轮换」


class ExplorationTask(FriendInviterMixin, BuffBattleTask):
    README = """## 困难二十八章
在庭院开启所选加成，再进入第二十八章。队长可创建仅限邀请的队伍，邀请一位好友。队员在探索地图等待邀请，单人直接进入困难章节。
## 阵容与次数
- 需要自动轮换时，请先在游戏里设置轮换队伍。启用任务的「自动轮换」后，首圈会打开游戏内的轮换开关。关闭此设置会保留游戏当前状态。
- 独立运行时按战斗场数计数，达到次数或时限便结束。「困28突破循环」按通关圈数推进，在章节之间检查突破券和剩余时间。
- 单人和队长先挑战普通怪，再寻找首领。击败首领后默认直接退出章节，退出时游戏自动领取清扫奖励（不会丢失）；开启「手动领取小纸人宝箱」则逐个点击领取。体力不足或达到每日上限时停止挑战，连续五次点怪未能开战也会结束本段。"""

    FLOW_CHART = [
        ("start", "在庭院开启所选加成"),
        ("dec", "以哪种身份探索？", [
            ("单人", [("step", "选择第二十八章困难难度，进入探索")]),
            ("队长", [("step", "创建仅限邀请的队伍，邀请已填写的好友并进入章节")]),
            ("队员", [("step", "在探索地图等待队长邀请，接受后跟随队伍")]),
        ]),
        ("step", "首圈按设置开启自动轮换"),
        ("loop", "逐场战斗", [
            ("step", "队长和单人寻找目标，队员跟随战斗"),
            ("step", "击败首领后退出章节，清扫奖励自动领取（可开启手动领取）"),
            ("step", "达到次数、时限或体力不足时结束，仍可挑战时继续"),
        ]),
        ("end", "返回庭院"),
    ]
    # 章节场景左下角「自动轮换」文字的 OCR 搜索框（适当放宽范围以保证小字稳定识别且不误匹配非场景页面）
    ROTATION_BOX = (0.06, 0.88, 0.24, 0.99)
    # 困难选中态红横幅判定（双态实测）：选中态左栏出现亮红笔刷
    # 横幅，未选中无红色（普通行选中横幅为同款资产、位于本框上方 y≈0.31-0.37 不干扰）。
    # 亮红像素占比实测选中 ≈0.32、未选中 =0.000（双帧 ×1080p/900p/720p），阈值 0.08
    # 两侧留量；红横幅为跨章节 UI 常量资产，跨章余量待更多章节实跑复核
    HARD_TAB_RECT = (0.0135, 0.4352, 0.1349, 0.4870)
    HARD_TAB_RED = {"b": (0, 110), "g": (0, 110), "r": (150, 255)}
    HARD_TAB_RED_RATIO = 0.08
    # 连续「点怪后按钮仍在（战斗未开始）」计数：达阈值触发留证/推送并放弃本阶段，成功进战即清零
    _entry_fail_streak = 0
    # 找怪滑动计数：同一方向最多连滑 5 次即反转（单向扫到地图边缘会被 rubber band
    # 卡死，Boss 在另一侧时永无出手机会——曾空扫 255 次直到章节预算耗尽）。
    # 起始右→左，每 5 次反转一次
    _sweep_swipes = 0
    # 找怪干等预算：连续 120 秒扫描无目标即放弃本阶段回主页重开（扫到目标即重置）。
    # 与整体推进预算分层——干等只可能越来越空，战斗慢则交给下面的宽网
    _FIND_TARGET_BUDGET = 120
    # 章节推进总预算（含战斗与转场）：单圈正常 60-75s，300s 只兜病态循环
    _CHAPTER_BUDGET = 300

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        self.name = "战斗-困难二十八"
        self.default_config.update({
            "UserStatus": "队长",
            "Friend 1": "",
            "FindMode": "好友",
            "Auto Rotation": "开",
            "手动领取小纸人宝箱": False,
        })
        self.config_description.update({
            "UserStatus": "队伍角色：队长创建队伍，队员加入队伍，单人独自挑战",
            "Friend 1": "填写要邀请的好友昵称，不邀请请留空",
            "FindMode": "邀请好友时的查找页签：好友 / 跨区 / 寮友",
            "Auto Rotation": "游戏内「自动轮换」开关（困28队伍轮换由游戏管理）：开启时任务在首圈确保"
                             "该开关已打开（左下角白度检测，需先在游戏里设置好轮换队伍）；"
                             "选「关」则完全跳过轮换检测点击（不会主动关闭轮换）",
            "手动领取小纸人宝箱": "击败首领后逐个点击小纸人领取清扫奖励。默认关闭：打完首领直接退出"
                                 "章节，退出时游戏自动领取未点的清扫奖励（无逐个领取动画），"
                                 "奖励不会丢失",
        })
        self.config_type.update({
            "FindMode": {
                "type": "drop_down",
                "options": ["好友", "跨区", "寮友"],
            },
            "Auto Rotation": {
                "type": "drop_down",
                "options": ["开", "关"],
            },
        })
        self._configure_team_roles(["队长", "队员", "单人"])
        if "Preset Enable" not in self.default_config:
            self.config_type["翻页上限"]["hidden"] = True
        # 显示顺序：场数/时限 → 战斗/加成参数 → 大厅轮换 → 首领战后行为 → 身份邀请（拟人缩进在「单人」下）
        order_settings(self.default_config,
                       "AttackNumber", "Time Limit", "BattleTime", "Green Enable", "翻页上限",
                       "Evidence Shots", "Buff Enable", "Auto Rotation", "手动领取小纸人宝箱",
                       "UserStatus", "Friend 1", "FindMode",
                       "Humanize Enable", "Humanize Min", "Humanize Max")
        # 探索队伍由游戏内「自动轮换」管理，点怪进战也没有准备界面，「预设换队」不成立（不声明相关配置）
        # 探索图里会遇到协助悬赏邀请弹窗：处理方式走全局配置（src/config.py「协作邀请」组）

    # 小结名走 SUMMARY_TITLE（run() 统一由 BuffBattleTask 提供；_humanize_reset 在入口重置圈间休息时钟）
    SUMMARY_TITLE = "探索小结"

    def _run_impl(self):
        self.in_home_and_back()
        if self._daily_capped('探索'):
            self.log_info("探索今日次数已达上限")
            return True
        # buff 主页化：任务开头此刻位于主页（庭院），提前点「加成」灯笼开启配置加成，
        # 探索流程内（Exploration_page / 队员分支）不再在探索大地图上开加成。
        # 实例可能被调度器跨轮复用：上一轮收尾已关加成，这里复位提前开启标记。
        self._buff_early_done = False
        self._open_buff_early()

        if self.config["UserStatus"] == "队长":
            if not self.Exploration_page():
                self.log_warning("Exploration_page 失败")
                return False
            if not self.Leader_page():
                self.log_warning("Leader_page 失败")
                return False
            if not self.Invitation():
                self.log_warning("Invitation 失败")
                return False
            if not self.Leader_battle():
                return False
            return True

        elif self.config["UserStatus"] == "单人":
            if not self.Exploration_page():
                self.log_warning("Exploration_page 失败")
                return False
            return self.Alone_battle()

        else:  # 队员
            # buff 主页化：加成已在任务开头于主页提前开启；此处仅当提前开启失败时
            # （仍在主页）导航前补开一次，成功路径零重复开面板
            if not self._buff_early_done:
                self._open_buff_early()

            if not self.click_explore_entrance(time_out=6):  # 使用跨皮肤探索入口定位
                self.log_warning("找不到探索入口")
                self.snapshot('探索队员-找不到探索入口')

            self.log_info("进入战斗")
            if self.Member_battle():
                return True
            else:
                return False

    def Exploration_page(self, hard=True):
        """从主页进入探索大地图，点击「二十八」进入章节详情页；hard=True 时再选中左栏「困难」页签。

        两种模式结束时均停留在章节详情页（点击「困难」不会进入章节场景，进场景由 Alone_battle 点击右下角「探索」完成）。
        hard=False 时通过右下角「探索」按钮确认详情页已落定；右上角突破券 HUD 仅在探索大地图与章节详情页可见，章节场景内不可见。
        返回是否成功落位目标状态。

        buff 主页化（最终形态）：加成一律由任务开头在主页（庭院）早开（_open_buff_early），
        本方法不再处理加成（探索大地图加成入口已彻底下岗）。
        """
        if not self.into_explore():
            return False
        if not self.ocr_and_click(['二十八'], 1, box=self.box_of_screen(0.81, 0.61, 0.95, 0.70)):
            self.log_info('探索大地图未识别到「二十八」章节入口')
        if not hard:
            # 右下角「探索」按钮 = 详情页已落定
            return bool(self.wait_ocr(match=re.compile("探索"), time_out=6,
                                      box=self.box_of_screen(0.68, 0.79, 0.93, 0.94), raise_if_not_found=False))
        return self.select_hard_mode()

    def enter_chapter_scene(self):
        """仅供验证任务使用：在章节详情页点击右下角「探索」按钮进入章节场景。成功返回 True，否则返回 False。"""
        hit = self.wait_ocr(match=re.compile("探索"), time_out=6,
                            box=self.box_of_screen(0.68, 0.79, 0.93, 0.94), raise_if_not_found=False)
        if not hit:
            self.log_info('找不到探索按钮（不在章节详情页）')
            return False
        self.click_box(hit[0], after_sleep=0.5)
        return True

    def _hard_tab_ratio(self):
        """困难行红横幅亮红像素占比（HARD_TAB_* 常量）。"""
        return self.calculate_color_percentage(
            self.HARD_TAB_RED, box=self.box_of_screen(*self.HARD_TAB_RECT))

    def _hard_tab_selected(self):
        """左栏「困难」页签是否已选中：选中态红横幅的亮红像素占比判定（HARD_TAB_* 常量）。"""
        return self._hard_tab_ratio() >= self.HARD_TAB_RED_RATIO

    def select_hard_mode(self):
        """在章节详情页确保左栏选中「困难」：已选中（红横幅命中）直接跳过点击；
        未选中则点击页签并复验选中态——点击被吞会静默停在普通难度打普通 28（无状态
        校验时的真实事故面），不生效补点一次，仍不生效按失败结束交调度重试。
        成功返回 True，否则返回 False。"""
        ratio = self._hard_tab_ratio()
        if ratio >= self.HARD_TAB_RED_RATIO:
            # 占比写进日志作旁证：色占比假阳性=静默普通 28（单章节素材局限），事后可核对
            self.log_info(f'困难已选中（红横幅占比 {ratio:.2f}），跳过点击')
            return True
        if not self.ocr_and_click(['困难'], 1, box=self.box_of_screen(0.01, 0.25, 0.13, 0.51)):
            self.log_info('找不到困难')
            return False
        if self.wait_until(self._hard_tab_selected, time_out=3, settle_time=0,
                           raise_if_not_found=False):
            return True
        self.log_warning('点击困难后未见选中态，补点一次')
        if (self.ocr_and_click(['困难'], 1, box=self.box_of_screen(0.01, 0.25, 0.13, 0.51))
                and self.wait_until(self._hard_tab_selected, time_out=3, settle_time=0,
                                    raise_if_not_found=False)):
            return True
        self.log_warning('困难选中态复验失败（可能停留在普通难度）', screenshot=True)
        return False

    def Leader_page(self):
        if not self.ocr_and_click(['组队'], 1, box=self.box_of_screen(0.68, 0.79, 0.93, 0.94)):
            self.log_info('章节详情页未识别到「组队」按钮')

        if self.ocr_and_click(['不公开', '仅邀请'], box=self.box_of_screen(0.31, 0.55, 0.52, 0.63)):
            self.log_info("已设置队伍为不公开/仅邀请")
        if self.ocr_and_click('创建', 1, box=self.box_of_screen(0.41, 0.66, 0.59, 0.76)):  # 创建困28队伍
            self.log_info("已点击创建队伍")
            return True
        else:
            return False

    def Invitation(self):
        # 好友留空 = 不邀请：空正则会匹配任意好友文本导致误点，直接按无需邀请成功返回
        friend = str(self.config.get("Friend 1") or "").strip()
        if not friend:
            return True
        if text := self.wait_ocr(match=re.compile('协战|队伍'),
                                 box=self.box_of_screen(0, 0, 0.20, 0.10), time_out=6):
            self.log_info(f"OCR: {text}")
        return self._invite_one(friend, (0.83, 0.34), (0.73, 0.09, 0.94, 0.24),
                                findmode=self.config.get("FindMode"), base_tabs=["好友", "寮友", "跨区"])

    # ---------- 探索共用流程 ----------

    def _explore_scan(self):
        """同框扫描 Boss 与普通怪（Boss 优先），依据特征框 name 区分目标。返回 'boss' / 'monster' / None。"""
        boxes = self.find_feature(['Exploration_Final_Battle', 'Exploration_Battle'],
                                  threshold=0.7,
                                  box=self.box_of_screen(0.16, 0.22, 1.0, 0.88))
        if not boxes:
            return None
        return 'boss' if any(b.name == 'Exploration_Final_Battle' for b in boxes) else 'monster'

    _SWEEP_CLICK_CAP = 5   # 清扫纸人点击次数上限（防无限等待兜底；纸人逐个出现，数量不预判）

    def _dismiss_sweep_popups(self):
        """清扫奖励过程的弹窗收口阶梯（先于纸人扫描：弹窗盖屏时纸人模板只会有幻影匹配）。
        「获得奖励」卷轴走基类 dismiss_reward_scroll 单源点左上空白关闭；「点击屏幕继续」
        结算复用 BaseBattleTask 共享收口。返回 True 表示本轮处理过弹窗（含共享收口判失败
        时的留证），应继续循环。"""
        if self.dismiss_reward_scroll(what="清扫奖励卷轴") is not None:
            return True
        if self.ocr(match=self.CONTINUE_TIP_RE,
                    box=self.box_of_screen(*self.CONTINUE_TIP_BOX)):
            # max_rounds=1：非阻塞单帧收口一次；耗尽未关时共享实现自带告警+snapshot
            self._dismiss_continue_screens(max_rounds=1, after_sleep=0.8, what="清扫结算")
            return True
        return False

    def _claim_sweep_chests(self):
        """Boss 战后逐个领取小纸人清扫奖励（「手动领取小纸人宝箱」开启时的收尾路径）。

        小纸人逐个出现（点完一个才出下一个），不预判数量；点击最后一个后场景自动
        退出到落地页（探索/二十八），以落地页可见为唯一终止条件。点击次数上限
        _SWEEP_CLICK_CAP 与 15s 时限双兜底，防无限等待（实际数量不判断，日志按「次」计）。

        每轮先走弹窗收口阶梯（获得奖励卷轴/点击屏幕继续——弹窗盖屏时纸人模板只会有
        幻影匹配），再扫纸人；点击后按同位校验是否消失，未消失补点一次（同点怪补点
        模式；若扫到的是下一个纸人则位置不同，不会误补）。超时未确认落地页 snapshot
        留证（弹窗遮挡曾卡到 Back_Home 兜底）。"""
        deadline = time.time() + 15
        chest_box = self.box_of_screen(0.16, 0.22, 1.0, 0.88)
        clicks = 0
        while time.time() < deadline and clicks < self._SWEEP_CLICK_CAP and self.enabled:
            if self._dismiss_sweep_popups():
                continue
            chest = self.find_one('Exploration_Finish_Treasure', threshold=0.7, box=chest_box)
            if chest:
                clicks += 1
                self.log_info(f"点击小纸人清扫奖励（第 {clicks} 次）")
                self.click(chest, after_sleep=random.uniform(0.8, 1.4))
                still = self.find_one('Exploration_Finish_Treasure', threshold=0.7, box=chest_box)
                if still and abs(still.x - chest.x) <= chest.width and abs(still.y - chest.y) <= chest.height:
                    # 同位仍在才是没点中；扫到的是下一个纸人时位置不同，不补点
                    self.log_info("小纸人未消失，补点一次")
                    self.click(chest, after_sleep=random.uniform(0.8, 1.4))
                continue
            if self.ocr(match=_RE_EXPLORE_LANDING,
                        box=self.box_of_screen(0.68, 0.62, 0.93, 0.94)):
                return
            self.sleep(0.4)
        if self.enabled:
            self.snapshot("清扫奖励超时未确认落地页")

    def _explore_final_battle_probe(self):
        """Boss 单帧探测（供 600s 轮询条件用）：条件里直接跑等待型点击会以 ~3s/轮
        满速大框模板自旋、击穿外层 0.5s 节流；命中后由调用方
        进入完整战斗链。"""
        return bool(self.find_feature('Exploration_Final_Battle', threshold=0.7,
                                      box=self.box_of_screen(0.16, 0.22, 1.0, 0.88)))

    def _explore_final_battle(self):
        """点击并完成 Boss 战，结算后按「手动领取小纸人宝箱」收尾（三模式共用）。

        未确认进战时返回 None，战败或超时返回 False，胜利并完成收尾返回 True。
        默认直接退出章节（退出时游戏自动领取清扫奖励）；开启选项才逐个点小纸人。
        点 Boss 后校验入口消失走基类 click_entry_confirm 单源（反向口径：连续 2 轮
        不再出现才算进入，被吞补点一次），仍不消失快速失败交外层 600s 轮询重试——
        点击可能未生效未开战（Boss 不移动，具体机理待观察），不校验会空烧一个
        BattleTime。
        """
        boss_box = self.box_of_screen(0.16, 0.22, 1.0, 0.88)
        confirmed = self.click_entry_confirm(
            lambda: self.wait_click_feature('Exploration_Final_Battle', threshold=0.7,
                                            box=boss_box, raise_if_not_found=False,
                                            time_out=3, after_sleep=2),
            lambda: not self.find_feature('Exploration_Final_Battle', threshold=0.7, box=boss_box),
            window=2.0, signal='gone', pre_check=False)
        if not confirmed:
            self.log_warning("补点后 Boss 入口仍未消失，快速失败重试", screenshot=True)
            return None
        self.prepare_battle(first_battle=self.count == 1)
        res = self.Find_finish(self.BattleTime)
        if res == 2:
            self.log_warning("战斗失败！！")
            return False
        elif res == 3:
            self.log_warning("战斗超时！！")
            return False
        self.log_info(f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
        self.log_info("最后一次战斗结束")
        self.count += 1
        self.trigger_count += 1
        self.sleep(random.uniform(1.2, 2.2))  # 等战斗结算窗口关闭
        if self.config.get("手动领取小纸人宝箱"):
            self._claim_sweep_chests()
        else:
            self._exit_after_boss()
        return True

    def _exit_after_boss(self):
        """Boss 战后不点小纸人，直接退出章节（默认收尾路径）。

        退出时游戏自动领取未点的小纸人清扫奖励（无逐个领取动画，奖励不丢）。
        先短等 1 秒看场景是否自动退出，未退出再点左上角 Back 退出，退出确认弹窗
        兜底点击（退出本身不弹窗时该点击静默落空）；两段都以章节落地页（「探索」/
        「二十八」）可见为成功判据，最终未确认落地页告警留证，交调用方的既有恢复路径。"""
        landing_box = self.box_of_screen(0.68, 0.62, 0.93, 0.94)
        if self.wait_ocr(match=_RE_EXPLORE_LANDING, box=landing_box,
                         raise_if_not_found=False, time_out=1):
            return
        self.log_info("场景未自动退出，点击退出章节（清扫奖励由游戏在退出时自动领取）")
        if self.wait_click_feature('Back', threshold=0.7, box=self.B('Back'),
                                   raise_if_not_found=False, time_out=4, after_sleep=1):
            self.ocr_and_click(["确认", "确定"], time_out=1,
                               box=self.box_of_screen(0.4, 0.5, 0.68, 0.66))
        if not self.wait_ocr(match=_RE_EXPLORE_LANDING, box=landing_box,
                             raise_if_not_found=False, time_out=6):
            self.snapshot("退出后未确认章节落地页")

    def _explore_battle_once(self, after_win_sleep):
        """查找并点击普通怪进行战斗；未发现目标时向左滑动找怪。

        同框存在多个普通怪时随机选取目标；after_win_sleep 为胜利后的停顿秒数（队长模式等队友，单人模式等场景回落）。
        """
        target = None
        deadline = time.time() + 2
        while target is None and time.time() < deadline:
            cands = self.find_feature('Exploration_Battle', threshold=0.7,
                                      box=self.box_of_screen(0.16, 0.22, 1.0, 0.88))
            if cands:
                target = random.choice(cands)
            else:
                self.sleep(random.uniform(0.3, 0.4))
        if target is not None:
            battle_box = self.box_of_screen(0.16, 0.22, 1.0, 0.88)
            # 进战确认走基类 click_entry_confirm 单源（反向口径）：按钮连续 2 轮
            # 不再出现才算进入（0.3-0.4s 随机轮询防单帧闪烁），被吞补点一次；
            # pre_check=False——目标按钮刚找到必在场，前置探测省 0.6s/场
            confirmed = self.click_entry_confirm(
                lambda: self.click(target, after_sleep=0.4),
                lambda: not self.find_feature('Exploration_Battle', threshold=0.7, box=battle_box),
                window=2.0, signal='gone', pre_check=False)
            if not confirmed:
                # 快速失败：避免在体力不足或上限拦截时干等 BattleTime
                self._entry_fail_streak += 1
                self.log_warning(f"点怪后按钮仍在（战斗未开始，连续第 {self._entry_fail_streak} 次），跳过本场等待")
                if self._entry_fail_streak in (3, 8, 20, 40):
                    self.snapshot("点怪未进战斗")
                # 重新点击目标以刷新一闪而过的上限 toast，再通过单次合并 OCR 区分「本日上限」与「体力不足」；
                # 门禁刚关过体力弹窗（标记新鲜）时不补点——会把刚关掉的弹窗再点开，
                # 提示也降级为 info（门禁已推送过，避免一次耗尽事件连发多条告警）
                if self._stamina_recent():
                    self.log_info("识别到体力不足（门禁已处置），本圈转入空扫描兜底链")
                else:
                    self.click(target, after_sleep=0.4)
                    reason = self._explore_block_reason(time_out=1.5)
                    if reason == 'cap':
                        self._mark_daily_capped('探索')
                    elif reason == 'stamina':
                        self.log_warning("识别到体力不足提示：探索无法继续战斗，请恢复体力后重试",
                                         notify=True, screenshot=True)
                if self._entry_fail_streak == 5:
                    self.log_warning("连续 5 次点怪未进战斗（可能有弹窗挡住或体力耗尽），转入空扫描兜底链",
                                     notify=True, screenshot=True)
                return
            self._entry_fail_streak = 0
            self.log_info("进入战斗")
            self.prepare_battle(first_battle=self.count == 1)
            if self.Find_finish(self.BattleTime) == 3:
                self.log_warning("普通怪结算未确认，结束探索")
                return False
            self.log_info(
                f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
            self.count += 1
            self.trigger_count += 1
            self.sleep(after_win_sleep)
        else:
            self._sweep_swipe()

    def _empty_scan_fallback(self):
        """空扫描兜底阶梯：
        1) 清理残留的小纸人清扫奖励（未领完前场景不会自动退出）；
        2) 检测是否已自动退回落地页（出现「探索」或「二十八」）；
        3) 首次空扫描原地轮询 1.2 秒等待原地刷出的 Boss，之后大距离滑动找怪。

        返回 'landing' 表示本圈已完成，None 表示继续轮询。
        """
        chest = self.find_one('Exploration_Finish_Treasure', threshold=0.7,
                              box=self.box_of_screen(0.16, 0.22, 1.0, 0.88))
        if chest:
            self.log_info("清扫残留小纸人奖励")
            self.click(chest, after_sleep=random.uniform(0.8, 1.4))
            # 点击纸人可能弹出「获得奖励」卷轴或「点击屏幕继续」结算，统一走收口阶梯
            self._dismiss_sweep_popups()
            return None
        if self.ocr(match=_RE_EXPLORE_LANDING,
                    box=self.box_of_screen(0.68, 0.62, 0.93, 0.94)):
            return 'landing'
        self._empty_scans += 1
        if self._empty_scans == 1:
            self.log_info("等待目标出现")
            # 首次空扫描原地持续扫 1.2 秒，避免第 3 只怪结束后滑过原地延迟生成的 Boss
            self.wait_until(lambda: self._explore_scan() is not None, time_out=1.2, settle_time=0,
                            raise_if_not_found=False)
            return None
        self._sweep_swipe()
        return None

    def _sweep_swipe(self):
        """大距离滑动找怪：起始右→左，每 5 次反转一次方向。"""
        if (self._sweep_swipes // 5) % 2:
            self._swipe(0.28, 0.45, 0.82, 0.45, 0.5)  # 反向：左→右
        else:
            self._swipe(0.82, 0.45, 0.28, 0.45, 0.5)  # 起始：右→左
        self._sweep_swipes += 1
        self.sleep(random.uniform(0.2, 0.4))  # 等待滑动动画落定
        self.log_info("移动")

    def _explore_block_reason(self, time_out=1):
        """通过单次合并区域 OCR 识别无法进战的原因。

        返回 'cap'（本日次数上限 toast）、'stamina'（体力不足弹窗）或 None。
        注意：必须调用 wait_ocr，框架的 self.ocr 为单帧即时扫描，不接受 raise_if_not_found 或 time_out 参数。
        """
        hits = self.wait_ocr(match=re.compile('本日上限|次数已达|体力不足|恢复体力|体力不够'),
                             box=self.box_of_screen(0.12, 0.18, 0.78, 0.70),
                             raise_if_not_found=False, time_out=time_out)
        if not hits:
            return None
        text = ''.join(b.name for b in hits)
        return 'cap' if ('本日上限' in text or '次数已达' in text) else 'stamina'

    def _auto_rotation_enabled(self):
        """「Auto Rotation」配置解析：仅显式选「关」才视为关闭，缺省/其他值一律按开启（默认开）。"""
        return str(self.config.get("Auto Rotation") or "开") != "关"

    def _ensure_auto_rotation(self):
        """检测左下角「自动轮换」白度占比，未开启时点击打开。

        「Auto Rotation」配置选「关」时纯跳过（不做确保关闭）：轮换完全交由用户在游戏内
        自行管理。白度检测 0.2 阈值手法保持不变。
        """
        if not self._auto_rotation_enabled():
            self.log_info("「自动轮换」配置已选关，跳过轮换检测")
            return
        if self.calculate_color_percentage({"b": (200, 255), "g": (200, 255), "r": (200, 255)},
                                           box=self.box_of_screen(0.09, 0.92, 0.11, 0.95)) > 0.2:
            self.log_info("自动轮换已经开启")
        else:
            self.click_relative(0.1, 0.93, after_sleep=0.5)
            self.log_info("打开自动轮换")

    def _explore_limit_reached(self, by_laps=False):
        if self._stamina_recent() or self._daily_capped('探索'):
            return True
        return not by_laps and ((0 < self.AttackNumber < self.count) or self._time_up())

    def _fight_chapter(self, *, leader=False, by_laps=False):
        """按章寻找目标，每次开战前复查场数、时限和体力。"""
        initial_fights = 2 if leader else 3
        self._empty_scans = 0
        self._sweep_swipes = 0
        dry_since = None

        def advance():
            nonlocal initial_fights, dry_since
            if self._explore_limit_reached(by_laps):
                return 'limit'
            if self._entry_fail_streak >= 5:
                self.log_warning("连续点怪未进战斗，本阶段提前结束")
                return 'failed'
            if initial_fights:
                initial_fights -= 1
            else:
                kind = self._explore_scan()
                if kind is None:
                    if dry_since is None:
                        dry_since = time.monotonic()
                    elif time.monotonic() - dry_since >= self._FIND_TARGET_BUDGET:
                        self.log_warning(f"连续 {self._FIND_TARGET_BUDGET:.0f} 秒未发现任何目标，放弃本阶段")
                        return 'failed'
                    return 'done' if self._empty_scan_fallback() == 'landing' else None
                dry_since = None
                self._empty_scans = 0
                if kind == 'boss':
                    result = self._explore_final_battle()
                    if result is not None:
                        if not result and self._stamina_recent():
                            return 'limit'
                        return 'done' if result else 'failed'
                    return None
            if self._explore_battle_once(3 if leader else random.uniform(0.3, 0.5)) is False:
                return 'limit' if self._stamina_recent() else 'failed'
            return None

        return self.wait_until(advance, time_out=self._CHAPTER_BUDGET, settle_time=0,
                               raise_if_not_found=False,
                               post_action=lambda: self.sleep(0.5))

    def Leader_battle(self):
        self.log_info("进入leader_battle")
        self.count = 1
        self._entry_fail_streak = 0  # 阶段开始时重置连续进战失败计数

        while (self.AttackNumber <= 0 or self.count <= self.AttackNumber) and not self._time_up():
            if self._stamina_recent():
                # break 落到循环后的既有收尾段（关「取消」弹窗 + Back_Home），
                # 与 Alone_battle 同款；直接 return 会跳过收尾停在章节页
                self._stamina_quit("探索队长连打")
                break
            self.handle_coop_invite()
            # Friend 1 留空时跳过队友检测（避免空正则匹配任意文本），但「挑战」按钮仍需点击才能进战
            if friend := str(self.config.get("Friend 1") or "").strip():
                if self.wait_ocr(match=re.compile(re.escape(friend)),
                                 time_out=30,
                                 raise_if_not_found=False,
                                 box=self.box_of_screen(0.73, 0.09, 0.94, 0.24),
                                 post_action=lambda: self.sleep(0.5)):
                    self.sleep(1)
                    self.log_info("队友进入战斗")
            self.click_relative(0.95,0.90,after_sleep=0.5)
            self.log_info("点击挑战进入battle")
            if self.wait_ocr(match=_RE_ROTATION,
                            box=self.box_of_screen(*self.ROTATION_BOX), time_out=10):
                self.sleep(1)
                self.log_info("进入战斗页面")
            if self.count == 1:
                self._ensure_auto_rotation()
            result = self._fight_chapter(leader=True)
            if result == 'limit':
                break
            if result != 'done':
                return False

            if self.wait_click_feature('Back', threshold=0.7,
                                                box=self.B('Back'),
                                                raise_if_not_found=False, time_out=4, after_sleep=1):
                self.log_info("找到Back")
                self.ocr_and_click("确认", 1, box=self.box_of_screen(0.53, 0.5, 0.68, 0.62))
            else:
                self.log_warning("找不到Back")

            if self.AttackNumber <= 0 or self.count <= self.AttackNumber:
                if self.ocr_and_click(["邀请","继续"],box=self.box_of_screen(0.34, 0.39, 0.67, 0.66)):
                    self.ocr_and_click("确定",box=self.box_of_screen(0.34, 0.39, 0.67, 0.66))
                else:
                    break
        # 收尾：尽力关闭「取消」章节结算弹窗，随后无条件回主页（参照 Alone_battle 收尾）
        if self.ocr_and_click("取消", box=self.box_of_screen(0.33, 0.55, 0.48, 0.66), time_out=1):
            self.log_info("关闭章节结算弹窗")
        self.Back_Home()
        return True

    def Member_battle(self):

        def battle():
            self.log_info("进入battle")
            res = self.Find_finish(self.BattleTime)
            if res == 1:
                self.log_info(
                    f"第 {self.count} 次战斗结束 总共{self._attack_total_text} 第 {self.trigger_count} 次战斗")
                self.count += 1
                self.trigger_count += 1
                return True
            elif res == 2:
                self.log_warning("战斗失败！！")
                return False
            elif res == 3:
                self.log_warning("战斗超时！！")
                return False

        self.count = 1
        while not self._explore_limit_reached():
            self.handle_coop_invite()
            self.log_info("等待邀请")
            if self.wait_click_feature('Invitation_Confirm', threshold=0.7,
                                       box=self.B('Invitation_Confirm'),
                                       raise_if_not_found=False, time_out=300, after_sleep=1,
                                       post_action=lambda: self.sleep(0.5)):
                self.log_info("进入组队页面")
                if self.wait_ocr(match=_RE_ROTATION,
                                 box=self.box_of_screen(*self.ROTATION_BOX), time_out=30,
                                 post_action=lambda: self.sleep(0.3)):
                    self.log_info("进入战斗页面")
                if self.count == 1:
                    self._ensure_auto_rotation()

                for _ in range(2):
                    if self._explore_limit_reached():
                        break
                    if not battle():
                        if self._stamina_recent():
                            break
                        return False
                if self._explore_limit_reached():
                    break
                # 队员跟随队长进战不自行导航，采用 pre_action 等战、condition 扫 Boss 的轮询；
                # battle() 返回 False（战败/超时）时置标记让 condition 短路，避免干等 600 秒
                battle_failed = False

                def battle_checked():
                    nonlocal battle_failed
                    if not self._explore_limit_reached() and not battle():
                        battle_failed = True

                if not self.wait_until(lambda: battle_failed or self._explore_limit_reached() or (
                        self._explore_final_battle_probe() and bool(self._explore_final_battle())),
                                       time_out=600, settle_time=0,
                                       pre_action=battle_checked,
                                       raise_if_not_found=False,
                                       post_action=lambda: self.sleep(0.5),
                                       ):
                    return False
                if self._explore_limit_reached():
                    break
                if battle_failed:
                    return False
                if self.wait_click_feature('Back', threshold=0.7,
                                           box=self.B('Back'),
                                           raise_if_not_found=False, time_out=4, after_sleep=1):
                    self.log_info("找到Back")
                    self.wait_click_ocr(match=re.compile("确认"),
                                        time_out=3,
                                        box=self.box_of_screen(0.53, 0.5, 0.68, 0.62),
                                        raise_if_not_found=False,)
                else:
                    self.log_warning("找不到Back")
            else:
                self.log_warning("等待邀请超时")
                return False
        if self.Back_Home():
            return True
        else:
            return False

    def Alone_battle(self, laps=None, stop_when=None):
        """单人探索循环。

        laps=None 时按 AttackNumber（场数）与挑战时限控制退出；laps=N 时按真圈数上限控制退出。
        stop_when 在每圈详情页收到已完成的圈数，返回 True 时提前收圈。
        正常结束返回 True，导航或进战异常返回 False。
        """
        self.log_info("进入alone_battle")
        self.count = 1
        self._entry_fail_streak = 0  # 阶段开始时重置连续进战失败计数

        # laps=None 按场数计（count 每场 +1）；laps=N 按真圈数计（每圈约 3 普通怪 + 1 Boss）
        max_laps = self.AttackNumber if laps is None else laps
        lap = 0
        while True:
            if self._daily_capped('探索'):
                break
            if self._stamina_recent():
                # 点怪弹「购买体力」已被门禁关闭；体力不足提前收圈走既有收尾
                # （循环任务把圈耗尽当正常收圈，探索段不空转）
                self._stamina_quit("探索")
                break
            if laps is None:
                if (max_laps > 0 and self.count > max_laps) or self._time_up():
                    break  # 独立任务：达场数上限（0/留空为不限）或挑战时限到达时收尾
            elif lap >= max_laps:
                # 达圈数上限时回主页轮换一段，同时作为票数 OCR 失效时的兜底
                self.log_info(f"探索连打满 {max_laps} 圈，回庭院轮换一段，收圈")
                break
            lap += 1
            self.remember_frame()    # 圈边界留证一帧
            self.handle_coop_invite()
            self.sleep(random.uniform(0.8, 1.4))
            # 场景退出后可能落在章节详情页（「探索」）或探索大地图（「第二十八章」），合并扫描一次定位
            hit = self.wait_ocr(match=_RE_EXPLORE_LANDING, time_out=6,
                                box=self.box_of_screen(0.68, 0.62, 0.93, 0.94),
                                raise_if_not_found=False)
            # 显式优先右下角「探索」；注意 wait_ocr 超时返回 None 而非空列表，迭代前必须判空
            target = None
            if hit:
                target = next((b for b in hit if '探索' in b.name), hit[0])
            scene_btn = None
            if target is not None and '二十八' in target.name:
                # 落在大地图时先点「第二十八章」回到详情页，确保后续 stop_when 在右上角突破券 HUD 可见的画面执行
                self.log_info('回到探索页面 困二十八')
                self.click_box(target, after_sleep=1)
                hit = self.wait_ocr(match=re.compile('探索'), time_out=6,
                                    box=self.box_of_screen(0.68, 0.79, 0.93, 0.94),
                                    raise_if_not_found=False)
                scene_btn = hit[0] if hit else None
            elif target is not None:
                scene_btn = target  # 已在详情页，右下角就是进场景的「探索」
            elif self.Back_Home():
                # Exploration_page False（含困难选中复验失败）必须结束本阶段——
                # 继续点「探索」会静默打普通 28（与 _explore_phase 同款语义）
                if not self.Exploration_page():
                    return False
                hit = self.wait_ocr(match=re.compile('探索'), time_out=6,
                                    box=self.box_of_screen(0.68, 0.79, 0.93, 0.94),
                                    raise_if_not_found=False)
                scene_btn = hit[0] if hit else None
            else:
                return False
            # 圈边界停止检查：在详情页落位后、点「探索」进场景前执行（此处右上角突破券 HUD 可读）
            if stop_when is not None and stop_when(lap - 1):
                self.log_info("本段探索结束")
                break
            if scene_btn is None:
                # 找不到「探索」入口时快速失败，避免进入无效空扫描等待超时
                self.log_warning("找不到探索入口，本阶段结束")
                return False
            self.click_box(scene_btn, after_sleep=0.5)
            self.log_info('点击探索')
            # 进场景探测：3 秒双信号轮询，分别用紧框检测上限 toast 与左下角「轮换」文字（避免大框漏检小字）；
            # 超时未检测到时回退到 10 秒「轮换」等待兜底
            scene_opened = False
            poll_deadline = time.time() + 3
            while time.time() < poll_deadline:
                if self._explore_block_reason(time_out=0.3) == 'cap':
                    self._mark_daily_capped('探索')
                    self.log_info("探索今日次数已达上限，本阶段结束")
                    break
                if self.wait_ocr(match=_RE_ROTATION,
                                 box=self.box_of_screen(*self.ROTATION_BOX),
                                 raise_if_not_found=False, time_out=0.3):
                    scene_opened = True
                    break
                self.sleep(0.15)
            if self._daily_capped('探索'):
                break
            if not scene_opened:
                scene_opened = bool(self.wait_ocr(match=_RE_ROTATION,
                                                  box=self.box_of_screen(*self.ROTATION_BOX),
                                                  time_out=10, raise_if_not_found=False))
            if scene_opened:
                self.sleep(1)
                self.log_info("进入战斗页面")
                self._claim_explore_chest()
            if self.count == 1:
                self._ensure_auto_rotation()
            result = self._fight_chapter(by_laps=laps is not None)
            if result == 'limit':
                break
            if result != 'done':
                return False
            # 圈间时间制短休（由 Humanize 时钟控制，仅单人模式执行）
            self._grind_rest("连续刷困28")
            # Boss 战后默认已直接退出章节（清扫奖励由游戏在退出时自动领取）；
            # 开启「手动领取小纸人宝箱」时领完最后一个纸人场景也会自动退出，
            # 两种收尾都无需手动点击左上角关闭

        # 终圈退出：尽力关闭可能出现的「取消」弹窗，随后无条件返回主页
        if self.ocr_and_click("取消", box=self.box_of_screen(0.33, 0.55, 0.48, 0.66), time_out=1):
            self.log_info("关闭章节结算弹窗")
        self.Back_Home()
        # 循环编排读取每日上限后结束整项任务，独立探索就地按完成收尾。
        return laps is None or not self._daily_capped('探索')

    def _claim_explore_chest(self):
        """领取左下角「宝箱」入口的探索宝箱（章节场景/章节详情/世界地图入口均可领）。
        图标上的倒计时是剩余可领时间，到 0 过期消失，所以图标在即可点击领取，
        点击后自动领取并弹出奖励页面，需要关闭。"""
        # 常态无宝箱：唯一调用点已保证场景打开且 ≥1 秒（scene_opened + sleep(1)），
        # 宝箱与左下角轮换开关同层渲染，单帧即判，不再烧满 wait_ocr 等待窗
        chest_box = self.box_of_screen(0.0, 0.60, 0.30, 1.0)
        results = self.ocr(match=re.compile('宝箱'), box=chest_box)
        if not results:
            return False
        self.log_info("探索宝箱可领取，点击")

        def click_chest():
            hit = self.ocr(match=re.compile('宝箱'), box=chest_box)
            if not hit:
                return
            h, w = self.frame.shape[:2]
            # 图标在上、文字在下：点文字框上缘约 3 倍字高处的图标（补偿量沿用旧口径）
            self.click_relative((hit[0].x + hit[0].width / 2) / w,
                                max((hit[0].y - int(hit[0].height * 3.0)) / h, 0.02), after_sleep=1.2)

        reward_box = self.box_of_screen(0.30, 0.35, 0.70, 0.88)

        def claimed():
            if self.ocr(match=re.compile("开心收下|确定|领取"), box=reward_box):
                return True
            # 奖励页未弹出时以宝箱图标消失为领取生效判据
            return not self.ocr(match=re.compile('宝箱'), box=chest_box)

        if not self.click_entry_confirm(click_chest, claimed, window=3):
            self.log_warning("宝箱点击后未确认领取（奖励页与图标消失均未见）", screenshot=True)
            return False
        # 关闭奖励页面：优先匹配领奖按钮（已由 claimed 确认在场的概率高），未出现则点左上空白区关闭
        btn = self.ocr(match=re.compile("开心收下|确定|领取"), box=reward_box)
        if btn:
            self.click_box(btn[0], after_sleep=0.5)
            self.log_info("点击领奖按钮关闭宝箱奖励页面")
        else:
            # 点左上空白区关闭，避免点击屏幕中心触发奖励物品详情弹窗
            self.click_relative(0.2, 0.2, after_sleep=0.5)
            self.log_info("点击空白区关闭宝箱奖励页面")
        return True
