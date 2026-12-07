import random
import re
import time
from weakref import ref

import cv2
import numpy as np

from ok import TaskDisabledException

from src.feature_boxes import BOX
from src.tasks.BaseOmjTask import BaseOmjTask
from src.tasks.mixins.scrolling_list import ScrollingListMixin


_SCORE_NUM_RE = re.compile(r'\d{1,12}|\d{1,3}(?:[,，]\d{3}){1,3}')


class _ReadyDrumCheck:
    """对连续的新帧计数。准备鼓与出战按钮区域的像素均未改变时复用上次识别。"""

    def __init__(self, task, rect):
        self.task = task
        self.rect = rect
        self.previous = None
        self.button = None
        self.regions = ()
        self.count = 0

    def _regions(self, frame):
        for rect in (self.rect or self.task.PREP_READY_BOX, self.task.PREP_PANEL_GO_BOX):
            box = self.task.box_of_screen(*rect)
            yield frame[box.y:box.y + box.height, box.x:box.x + box.width]

    def __call__(self):
        frame = self.task.frame
        if frame is not None and self.previous is frame:
            return None
        self.previous = frame
        regions = tuple(self._regions(frame)) if isinstance(frame, np.ndarray) else ()
        if self.regions and regions and all(np.array_equal(a, b) for a, b in zip(regions, self.regions, strict=True)):
            self.task._coop_gate()
            if self.task.frame is not frame:
                self.button = None
        else:
            self.button = self.task.ready_drum_button(self.rect) if frame is not None else None
            self.regions = tuple(area.copy() for area in regions) if self.button else ()
        if self.button is None:
            self.regions = ()
            self.count = 0
            return None
        self.count += 1
        if self.count == 3:
            self.count = 0
            return self.button
        return None


class BaseBattleTask(ScrollingListMixin, BaseOmjTask):
    """战斗任务基类：统一管理阵容锁定、预设队伍切换等战斗配置。"""
    # 是否由「挑战次数/挑战时限」驱动战斗循环；非次数驱动任务置 False，初始化时移除无效的 Time Limit 配置项
    COUNT_DRIVEN = True
    # 加成可能开启（收尾 close_buff_after_task 需要执行关闭）的记账标记：
    # 类属性默认 True（配置了加成的任务收尾一律尝试关闭）；确认关闭成功后置 False 去重。
    # 声明 Buff Enable 的任务族（BuffBattleTask 下游）在任务开头早开加成时也会置位。
    _buffs_may_be_on = True
    # 式神录的卡片边缘会干扰亮度判定，使用滑块模板。
    SHIKIGAMI_PRESET_SCROLLBAR = (0.806, 0.826, 0.1824, 0.8648,
                                  'Shikigami_Preset_Thumb_1920x1080_1543_906')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # 绿标固定点表：仅作量测记录/矩形中心参考保留，点击一律走下方 green_rects
        self.green = {
            1: (0.1, 0.75),
            2: (0.3, 0.67),
            3: (0.45, 0.62),
            4: (0.61, 0.71),
            5: (0.79, 0.75),
            6: (0.44, 0.85),
        }
        # 绿标矩形随机口径：x 半宽 ±0.02、y 半高 ±0.04；战场目标会移动，
        # 每场固定坐标高斯散布太窄，改矩形随机落点
        self.green_rects = {
            1: (0.08, 0.71, 0.12, 0.79),
            2: (0.28, 0.63, 0.32, 0.71),
            3: (0.43, 0.58, 0.47, 0.66),
            4: (0.59, 0.67, 0.63, 0.75),
            5: (0.77, 0.71, 0.81, 0.79),
            6: (0.42, 0.81, 0.46, 0.89),
        }
        self.trigger_count = 1  # 累计启动次数
        self.count = 1  # 本轮战斗次数

        self.default_config.update({
            "AttackNumber": 1,
            "Time Limit": 0,
            "BattleTime": 180,
            "Green Enable": 0,
            "翻页上限": 15,
        })

        self.config_description.update({
            "AttackNumber": "挑战次数：打满即结束；0 或留空表示不限次数（建议配挑战时限兜底，避免一直运行）",
            "Time Limit": "挑战时限（分钟，0 为不限）：从本轮开始计时，到点后打完当前场次即结束，与挑战次数谁先到谁停；两项均为 0 或留空表示一直运行",
            "BattleTime": "单场战斗的超时时间，一般无需修改；若战斗时长接近或可能超过 180 秒，可设为预计战斗时长加 30 秒",
            "Green Enable": "是否绿标（协战时标记集火目标的绿色序号）：从左到右填写 1-6，6 为阴阳师，0 为不绿标",
            "翻页上限": "每次搜索预设或分组时，向上或向下翻页的上限。预设较多时可调大。",
        })
        self.config_type.update({
            "AttackNumber": {"min": 0, "max": 9999},
            "Time Limit": {"min": 0, "max": 1440},
            "BattleTime": {"min": 10, "max": 1800},
            "Green Enable": {"min": 0, "max": 6},
            "翻页上限": {"min": 5, "max": 30},
        })
        if not self.COUNT_DRIVEN:
            # 非次数驱动任务不使用挑战时限，三处同步移除避免界面出现无效选项及孤儿描述
            self.default_config.pop("Time Limit", None)
            self.config_description.pop("Time Limit", None)
            self.config_type.pop("Time Limit", None)
        # 伪装人类（休息/摸鱼间隔）的三个独立配置项，见 HumanizeMixin
        self._init_humanize_config()

    @property
    def AttackNumber(self):
        try:
            return int(self.config.get("AttackNumber") or 0)
        except (TypeError, ValueError):
            return 0  # 0 或未声明（非次数驱动任务）表示不限次数

    @property
    def BattleTime(self):
        try:
            return int(self.config.get("BattleTime") or 180)
        except (TypeError, ValueError):
            return 180  # 留空或非法值回退默认 180 秒

    @property
    def GreenNum(self):
        try:
            n = int(self.config.get("Green Enable") or 0)
        except (TypeError, ValueError):
            return 0  # 留空或未声明（不做绿标的任务）视为不绿标
        # 手编 config.json 可绕过 UI 的 min/max 钳制（框架 verify_config 只查类型不查范围，
        # 已核），越界号位会在 green_rects[GreenNum] 处 KeyError 中断战斗，就地钳回有效域
        return n if 0 <= n <= len(self.green_rects) else 0

    @property
    def _attack_total_text(self):
        """返回战斗次数日志的总数文本：0 或留空显示「不限」。"""
        n = self.AttackNumber
        return "不限" if n <= 0 else str(n)

    _time_limit_start = None   # 挑战时限计时起点
    _attack_budget = None      # 本轮次数预算，由 _time_up 登记
    _rest_skip_logged = False  # 临近收尾跳过休息的一次性日志标记

    def _time_up(self):
        """判断挑战时限是否到期（0 或留空表示不限）。
        首次调用时记录起点并登记次数预算 _attack_budget，供 _endgame_near 判断收尾；
        每轮入口由 _humanize_reset 重置起点。超时返回 True，否则返回 False。"""
        now = time.time()
        minutes = self._num_config("Time Limit", 0)
        self._attack_budget = self.AttackNumber if self.AttackNumber > 0 else None
        if self._time_limit_start is None:
            self._time_limit_start = now
            if minutes > 0:
                self.log_info(f"挑战时限 {minutes:g} 分钟已启用")
            elif self.AttackNumber <= 0:
                self.log_warning("挑战次数与时限都为 0：将不限次不限时一直打，需要手动停止")
            return False
        if minutes <= 0:
            return False
        if now - self._time_limit_start >= minutes * 60:
            self.log_info(f"挑战时限 {minutes:g} 分钟已到，不再开新的一场")
            return True
        return False

    def _endgame_near(self):
        """判断是否临近收尾（剩余时间 <= 90 秒或剩余次数 <= 2）。
        满足时尾段跳过休息，避免单次短休消耗过多剩余预算。"""
        if self._time_limit_start is not None:
            minutes = self._num_config("Time Limit", 0)
            if minutes > 0 and self._time_limit_start + minutes * 60 - time.time() <= 90:
                return True
        budget = self._attack_budget
        if budget and budget - self.count + 1 <= 2:
            return True
        return False

    def _preset_team_name(self):
        """本次任务要应用的预设队伍名（游戏内「队伍预设」/式神录预设列表里的名字）；留空返回 None。"""
        name = str(self.config.get("Team Name") or "").strip()
        return name or None

    def _preset_swap_team(self):
        """返回要出战的预设队伍。未启用换队或留空时使用当前阵容。"""
        if not self.config.get("Preset Enable"):
            return None
        name = self._preset_team_name()
        if not name:
            self.log_info("开启了预设换队但未填队伍名，跳过换队，按当前阵容战斗")
        return name

    def switch_team_by_page_preset(self, team_name, group_name=""):
        """使用任务定义的入口和面板位置，选择队伍及其御魂。"""
        return self.switch_team_by_page_panel(
            team_name, group_name,
            entry_box=self._PRESET_ENTRY_BOX,
            entry_point=getattr(self, "_PRESET_ENTRY_POINT", None),
            group_box=self._PRESET_GROUP_BOX, name_box=self._PRESET_NAME_BOX,
            go_box=self._PRESET_GO_BOX)

    def switch_team_by_page_panel(self, team_name, group_name="", *,
                                  entry_box, entry_point=None, group_box, name_box, go_box=None,
                                  open_re=None, open_box=None,
                                  confirm_box=(0.38, 0.52, 0.72, 0.72),
                                  entry_text="队伍预设", go_text="出战", max_pages=4,
                                  scrollbar=None):
        """按队伍名选择预设，面板收起后返回成功。

        点击卡片直接出战的面板使用 open_re 和 open_box 判断开合。
        若入口文字与可点击图标分离，使用 entry_point 点击图标。
        """
        if go_box is None and (open_re is None or open_box is None):
            raise ValueError("go_box 为空时必须提供 open_re 与 open_box（面板开启判据）")
        if not team_name:
            return False

        def panel_open():
            if go_box is None:
                return bool(self.ocr(match=open_re, box=self.box_of_screen(*open_box)))
            return bool(self.ocr(match=re.compile(f'^{go_text}$'),
                                 box=self.box_of_screen(*go_box)))

        def close_panel():
            # 面板已关（出战消失）就不碰入口：实测该类入口常显，误点会把面板重新打开
            if not panel_open():
                return True
            hit = self.wait_ocr(match=re.compile(entry_text),
                                box=self.box_of_screen(*entry_box),
                                raise_if_not_found=False, time_out=2)
            if hit:
                if entry_point:
                    self.click_relative(*entry_point, after_sleep=0.8)
                else:
                    self.click_box(hit[0], after_sleep=0.8)
            return bool(self.wait_until(lambda: not panel_open(), time_out=2, settle_time=0,
                                        raise_if_not_found=False))

        if not panel_open():
            # OCR 确认入口可见后点击；面板未弹出则重试，最多 3 次
            for attempt in range(3):
                hit = self.wait_ocr(match=re.compile(entry_text),
                                    box=self.box_of_screen(*entry_box),
                                    raise_if_not_found=False, time_out=4 if attempt == 0 else 2)
                if not hit:
                    self.log_warning(f"找不到页面「{entry_text}」入口", screenshot=True)
                    return False
                if entry_point:
                    self.click_relative(*entry_point, after_sleep=1)
                else:
                    self.click_box(hit[0], after_sleep=1)
                if self.wait_until(panel_open, time_out=2, settle_time=0, raise_if_not_found=False):
                    break
                if attempt < 2:
                    self.log_info(f"点了「{entry_text}」但面板没弹出，再点一次")
            else:
                self.log_warning(f"点了「{entry_text}」但面板没有打开", screenshot=True)
                return False
        if go_box is not None:
            # go 模式再等一次出战按钮；无出战按钮面板已由 panel_open 确认开启
            if not self.wait_ocr(match=re.compile(f'^{go_text}$'), box=self.box_of_screen(*go_box),
                                 raise_if_not_found=False, time_out=4):
                self.log_warning(f"「{entry_text}」面板没有打开（没看到「{go_text}」按钮）", screenshot=True)
                return False

        if group_name:
            grp = self._locate_in_column(group_name, group_box)
            if grp is None:
                self.log_warning(f"「{entry_text}」面板里没有找到分组「{group_name}」，换队失败")
                close_panel()
                return False
            self.click_box(grp, after_sleep=0.8)

        target = self._find_in_scrolling_list(team_name, name_box, scrollbar=scrollbar)
        if target is None:
            self.log_warning(f"「{entry_text}」面板里没有找到名为「{team_name}」的队伍，换队失败",
                             screenshot=True)
            close_panel()
            return False

        if go_box is None:
            # 无出战按钮面板：点卡片即出战，以面板收起判生效；点了没反应补点一次
            for attempt in range(2):
                self.click_box(target, after_sleep=1)
                if self.wait_until(lambda: not panel_open(), time_out=3, settle_time=0,
                                   raise_if_not_found=False):
                    self.log_info(f"已在页面「{entry_text}」里选中「{team_name}」（点卡片直接出战）")
                    return True
                if attempt == 0:
                    self.log_warning("点了队伍卡片但面板没有收起，再点一次")
            close_panel()
            return False

        self.click_box(target, after_sleep=0.6)
        for _ in range(2):
            if not self.wait_click_ocr(match=re.compile(f'^{go_text}$'), box=self.box_of_screen(*go_box),
                                       raise_if_not_found=False, time_out=3, after_sleep=1):
                self.log_warning(f"点中预设卡片后找不到「{go_text}」按钮")
                close_panel()
                return False
            # 点「出战」后可能弹出御魂不一致/覆盖预设确认弹窗，限定按钮行区域点「确定」（最多两层）
            for _dlg in range(2):
                if not self.wait_click_ocr(match=re.compile('^确定$'), box=self.box_of_screen(*confirm_box),
                                           raise_if_not_found=False,
                                           time_out=2 if _dlg == 0 else 1, after_sleep=0.8):
                    break
                self.log_info("预设出战确认弹窗：已点「确定」")
            if self.wait_until(lambda: not panel_open(), time_out=3, settle_time=0,
                               raise_if_not_found=False):
                self.log_info(f"已在页面「{entry_text}」里选中「{team_name}」并出战")
                return True
            self.log_warning("点了「出战」但面板没有收起，再试一次")
        close_panel()
        return False

    def _apply_preset_souls(self, team_name=None):
        """在式神录应用预设御魂，保留现有出战阵容。"""
        if not self.config.get("Preset Enable"):
            return False
        name = self._preset_team_name() if team_name is None else str(team_name or "").strip()
        if not name:
            self.log_info("开启了预设换队但未填队伍名，跳过御魂应用，按当前配置战斗")
            return True
        return self._shikigami_apply_souls(name, str(self.config.get("Group Name") or "").strip())

    def _warn_preset_panel_pending(self, page_name):
        """页面级「队伍预设」面板尚未接入时的诚实告警：开启预设但不做任何换队动作。"""
        if self.config.get("Preset Enable"):
            self.log_warning(f"{page_name}页面「队伍预设」面板尚未接入自动选队，本次按当前锁定阵容继续（换队未生效）",
                             notify=True)

    def _preset_tab_apply_souls(self, team_name: str, group_name: str = ""):
        """从式神录的指定分组应用预设御魂。分组留空时使用当前分组。"""
        if not team_name:
            return False
        if not self.wait_click_ocr(match='预设',
                                   box=self.B('Home_Shikigami_Presets'),
                                   raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_warning('找不到预设页签')
            return False
        self.sleep(1)

        group_name = str(group_name or "").strip()
        if group_name:
            grp = self._locate_in_column(group_name, BOX['Home_Shikigami_Group'])
            if grp is None:
                self.log_warning(f"式神录预设分组列中未找到分组「{group_name}」")
                return False
            self.click_box(grp, after_sleep=0.8)
            self.log_info(f"已定位预设分组「{group_name}」")

        name_box = self.B('Home_Shikigami_Group_Name')
        name_list_box = BOX['Home_Shikigami_Group_Name']
        # 精确匹配队名（兼容偶发前置序号），防止「葛叶土」误命中「葛叶土单」
        rx = re.compile(rf'^(?:\d+\s*)?{re.escape(team_name)}$')

        def search_current_view():
            boxes = ()
            hit = None

            def scan():
                nonlocal boxes, hit
                boxes = self.ocr(box=name_box) or ()
                hit = next((b for b in boxes if rx.search(b.name.strip())), None)
                return hit is not None

            def page_names():
                return tuple(b.name for b in boxes)

            if scan():
                return hit
            self._swipe_list_to_top(
                0.59, 0.30, 0.74, scrollbar=self.SHIKIGAMI_PRESET_SCROLLBAR,
                list_box=name_list_box, page_texts=page_names, stop=scan)
            if hit is not None:
                return hit
            last = None
            stale = 0
            rounds = self._scan_rounds()
            ratio = None

            def flip_once():
                # 慢滑让相邻视口重叠。
                self._swipe(0.59, 0.68, 0.59, 0.34, 1.0)
                self.sleep(random.uniform(1.0, 1.4))

            for page in range(rounds):
                if hit is not None:
                    return hit
                names = page_names()
                if names == last:
                    # 补滑后仍无变化，再记为一次停滞。
                    self._swipe(0.59, 0.70, 0.59, 0.32, 1.0)
                    self.sleep(random.uniform(1.2, 1.6))
                    if scan():
                        return hit
                    names = page_names()
                    if names != last:
                        stale = 0
                        last = names
                        continue
                    stale += 1
                    if stale >= 2:
                        self.log_info(f"预设列表连续 {stale} 轮无变化，判定到底（共翻 {page + 1} 轮）")
                        return None
                else:
                    stale = 0
                    last = names
                if ratio is not None and ratio >= self.AT_BOTTOM_RATIO:
                    # 补滑一页，避免滑块误判导致漏扫。
                    self.log_info(f"上一轮翻页后滑块到界（比例 {ratio:.2f}），补滑验证是否真到底")
                    flip_once()
                    if scan():
                        return hit
                    names = page_names()
                    if names == last:
                        self.log_info(f"滑块到界且补滑后文本无变化，判定到底（共翻 {page + 1} 轮，"
                                      f"末页读到：{'、'.join(names) if names else '无文本'}）")
                        return None
                    self.log_info("滑块读数误报（补滑后文本仍变化），继续翻页")
                    last = names
                    stale = 0
                flip_once()
                ratio = self._scrollbar_thumb_ratio(*self.SHIKIGAMI_PRESET_SCROLLBAR)
                ratio_txt = f"{ratio:.2f}" if ratio is not None else "不可读"
                self.log_info(f"预设列表第 {page + 1} 轮翻页后（滑块比例 {ratio_txt}）")
                scan()
            if hit is not None:
                return hit
            names = page_names()
            self.log_info(f"预设列表翻满 {rounds} 轮未找到目标"
                          f"（末页读到：{'、'.join(names) if names else '无文本'}）")
            return None

        target = search_current_view()
        found = target is not None
        if found:
            h = self.frame.shape[0]
            # 点击队伍卡片右侧的「应用御魂」图标（三图标 ⇅/☰/御魂↘ 最右一个 x=0.762~0.788，中心 0.775）
            self.click_relative(0.775, (target.y + target.height / 2) / h)
            self.sleep(0.5)
            for i in range(2):  # 确认弹窗可能连续弹出两次（「即将更换…的预设御魂」取消/确定，确定框在 0.48~0.68, 0.54~0.70）
                if not self.wait_click_ocr(match=re.compile('^确定$'),
                                           box=self.box_of_screen(0.48, 0.54, 0.68, 0.70),
                                           time_out=2 if i == 0 else 1,
                                           raise_if_not_found=False, after_sleep=0.6):
                    break
            self.log_info(f"已在式神录应用预设队伍「{team_name}」的御魂")
        else:
            self.log_warning(f"式神录预设列表中未找到名为「{team_name}」的队伍")
        return found

    def _shikigami_apply_souls(self, team_name: str, group_name: str = ""):
        """式神录→预设：在预设列表中按名字找到队伍并应用其御魂配置，完成后回主页。
        入口走主页底栏式神录；group_name 可选先定位分组（口径见 _preset_tab_apply_souls，
        与场景内嵌式神录入口共用）。"""
        if not team_name:
            return False
        if self.wait_click_feature('Home_Shikigami_Chronicles', threshold=0.7,
                                   box=self.B('bottom'),
                                   raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("进入式神录")
        elif not self.ocr_and_click(['式神'], 1, box=self.B('Home_Shikigami_Chronicles')):
            self.log_warning('找不到式神录入口')
            return False

        found = self._preset_tab_apply_souls(team_name, group_name)
        # 式神录左上是灯笼罩式返回箭头：离线复测 Back 模板在此页可命中 0.937（模板裁片
        # 本身即灯笼罩式——审计复测更正旧「全 MISS」结论；准备页才是真 MISS），
        # 实机 Back_Home 能否穿透式神录待验（NEEDS LIVE）。返回链维持盲点箭头 + 主页
        # 特征复验 + 补点 + in_home_and_back 兜底：盲点与模板命中同一区域，两态都安全
        if found:
            self.log_info('御魂应用完成，返回主页')
        else:
            self.log_warning('预设应用未成功（页签/分组/队伍未找到），返回主页收尾')
        for _ in range(2):
            self.click_rect_random(self.SHIKIGAMI_BACK_RECT, after_sleep=1)
            if self._home_visible(time_out=3):
                break
            self.log_info('返回后未见主页，补点返回一次')
        self.in_home_and_back()
        return found

    def _grind_rest(self, what="连续作战"):
        """战斗间隙的时间制短休：Humanize 到期时原地休息 20~60 秒。
        多人会话由 humanize_due 拦截不休息；临近收尾时跳过休息并提示一次。"""
        if self._endgame_near():
            if not self._rest_skip_logged:
                self._rest_skip_logged = True
                self.log_info("临近收尾（剩余时间或次数不多），跳过休息")
            return
        if not self.humanize_due():
            return
        rest = random.uniform(20.0, 60.0)
        self.log_info(f"{what}有一会儿了，原地休息 {rest:.0f} 秒")
        self.sleep(rest)
        self.humanize_done()

    def Lock_team(self, confirm_box: tuple, lock: bool = True, confirm: float = 0):
        """切换战斗准备界面的阵容锁：锁定=点挑战直接开打；解锁=出现准备界面（可换预设）。
        所有调用方只在需要改变当前状态时传入 lock，识别不到图标时按原状继续。
        confirm>0：点击后等锁图标真翻到目标态再返回，超时未翻转补点（防截图滞后把
        同一次锁定连点两次翻转回去——爬塔实测定位）；0=旧语义点了即返回。"""
        LOCK_NAMES = ["Soul_Lock", "Lock", "Areaboss_Lock", "RealmRaid_Lock","Secret_Lock","Challenge_Lock"]
        NOT_LOCK_NAMES = ["Soul_Not_Lock", "Not_Lock", "Areaboss_Not_Lock", "RealmRaid_Not_Lock","Secret_Not_Lock","Challenge_Not_Lock"]
        box = self.box_of_screen(*confirm_box)
        for _attempt in range(3):
            if res := self.find_one(LOCK_NAMES, threshold=0.8, box=box):
                if lock:
                    self.log_info("检测到阵容已锁定")
                    return True
                self.click(res)
                self.log_info("已解锁阵容")
                return False
            if res := self.find_one(NOT_LOCK_NAMES, threshold=0.8, box=box):
                if not lock:
                    self.log_info("保持解锁阵容")
                    return False
                self.click(res)
                self.log_info("已锁定阵容")
                if confirm <= 0:
                    return True
                if self.wait_until(lambda: self.find_one(LOCK_NAMES, threshold=0.8, box=box),
                                   time_out=confirm, settle_time=0, raise_if_not_found=False):
                    return True
                self.log_warning("点了阵容锁但没翻到已锁态，再试一次")
                continue
            self.log_warning("无法识别阵容锁定状态")
            return False
        return False

    def _resolve_preset(self):
        """解析当前预设配置，返回 ('name', 队伍名) 或 None（未填 Team Name）。"""
        name = str(self.config.get("Team Name") or "").strip()
        return ('name', name) if name else None

    # ---- 通用准备页（全游戏同版式，219/220 普通秘闻准备页实测）----
    # 锁阵自动开战时也可能短暂显示暗色准备鼓。
    # 准备页右下鼓形「准备」conf 0.999 @(0.918,0.815)；左下「预设」conf 1.0 @(0.047,0.947)
    # 常显（实测面板开启时仍可读出），点开=标准队伍预设面板（分组列 x≈0.078、队伍名
    # x≈0.218-0.239、「出战」conf 1.0 @(0.332,0.925)），点出战无任何提示直接关闭——面板
    # 开/合一律以「出战」出现/消失为判据，不以入口可见性判断；此面板只换式神不换御魂
    # （御魂走式神录 A 类），左下「加成」相邻但被名称框排除
    PREP_READY_BOX = (0.84, 0.75, 1.0, 0.88)
    BATTLE_MODE_BOX = (0.015, 0.86, 0.085, 0.98)
    BATTLE_SKILL_BOX = (0.50, 0.945, 0.995, 1.0)
    BATTLE_EXIT_PROMPT_BOX = (0.29, 0.33, 0.73, 0.54)
    BATTLE_EXIT_PROMPT_RE = re.compile(r'(?:退出|离开|结束)(?:本[次场])?(?:战斗|挑战)')
    BATTLE_POLL_INTERVAL = 0.22
    PREP_PANEL_ENTRY_BOX = (0.015, 0.90, 0.085, 1.0)
    PREP_PANEL_ENTRY_POINT = (0.047, 0.95)
    PREP_PANEL_GROUP_BOX = (0.02, 0.26, 0.135, 0.90)
    PREP_PANEL_NAME_BOX = (0.20, 0.30, 0.31, 0.88)
    PREP_PANEL_GO_BOX = (0.27, 0.88, 0.40, 0.97)
    # 单人和妖气组队的准备页面板共用滑块行程，仅用于回顶。
    PREP_PANEL_SCROLLBAR = (0.534, 0.560, 0.3868, 0.8237)
    # 返回箭头盲点区：式神录（37/38/218 灯笼罩式，亮区 x0.021-0.064/y0.021-0.104）与
    # 准备页（219 圆钩式，~(0.035,0.045)）左上箭头无独立模板特征，返回走盲点 + 落地复验。
    # 离线复测更正（审计 C）：仓库 Back 模板裁片本身是灯笼罩式，对式神录三帧 HIT 0.937、
    # 仅准备页真 MISS（0.544）；实机 Back_Home 能否穿透式神录待验（NEEDS LIVE）——盲点
    # 链保留为统一口径（同区域点击 + 复验，两态都安全），收尾前先把现场带出的原则不变
    SHIKIGAMI_BACK_RECT = (0.022, 0.028, 0.060, 0.095)
    PREP_BACK_RECT = (0.015, 0.025, 0.055, 0.075)
    # 副本/战斗内左上退出按钮（↩ 圆钮，实机同位两处：契灵结契战斗内与阴界之门副本内，
    # 图标可见圈 x0.008-0.047/y0.011-0.083 中心 ≈(0.027,0.047)）：点击弹「确定/取消」
    # 确认弹窗（全游戏确认弹窗同版式，OK 位通用 POPUP_OK_BOX；语义=放弃本次挑战，
    # 与 PREP_BACK_RECT 的「页面返回无弹窗」是两种职责，不共用）
    BATTLE_EXIT_RECT = (0.014, 0.020, 0.046, 0.078)
    # 全游戏确认弹窗同版式「确定」钮通用位（实测跨场景恒 @(0.588,0.608)）：狭间开启/零奖励、
    # 阴界之门轮数确认与 _exit_via_topleft_confirm 缺省框共用。基类单源声明，子类不再各自
    # 重复定义（曾导致漏声明的子类走缺省框时 AttributeError 的隐患）
    POPUP_OK_BOX = (0.52, 0.55, 0.66, 0.66)

    def _read_damage_points(self, box, labels):
        """同帧确认成绩标签与唯一完整数字，保留个位。"""
        hits = self.ocr(box=self.box_of_screen(*box)) or []
        if not any(hit.name.strip() in labels for hit in hits):
            return None
        values = {int(text.replace(',', '').replace('，', '')) for hit in hits
                  if _SCORE_NUM_RE.fullmatch(text := hit.name.strip())}
        return values.pop() if len(values) == 1 else None

    def _exit_via_topleft_confirm(self, confirm_box=None):
        """点左上角退出战斗，在指定区域点击「确认」或「确定」，返回是否点到按钮。"""
        self.click_rect_random(self.BATTLE_EXIT_RECT, after_sleep=1)
        return bool(self.wait_click_ocr(match=re.compile('确认|确定'),
                                        box=self.box_of_screen(*(confirm_box or self.POPUP_OK_BOX)),
                                        raise_if_not_found=False, time_out=3, after_sleep=1))

    def click_entry_confirm(self, click, entered, window=2.0, attempts=2,
                            poll_range=(0.3, 0.4), signal='appear', gone_rounds=2,
                            pre_check=True):
        """入口点击通用确认口径（困28点怪 _explore_battle_once 同款，单源：悬赏封印
        入口/阴界之门地图横幅/探索灯笼/探索点怪与 Boss 入口共用）。多轮确认按信号
        方向拆分：
        - signal='appear'（正向，默认）：entered()=目标页标题/锚点出现，**识别到
          一轮即成功**——锚点出现本身就是强证据；
        - signal='gone'（反向）：entered()=入口按钮消失，**连续 gone_rounds 轮
          （默认 2）都不再出现才算进入**——防转场单帧闪烁把「还在」误判成「已进」。
        click() 执行一次入口点击（含模板等待）；先探一次 settled（已在目标页零点击
        直通；pre_check=False 跳过——目标按钮已知在场时省 0.6s/次）；确认窗 window
        秒内以 poll_range 随机间隔轮询；窗耗尽=点击疑似被吞 → 补点（共 attempts 次
        点击）。返回最终是否确认进入。"""
        rounds = 1 if signal == 'appear' else gone_rounds

        def settled():
            for i in range(rounds):
                if not entered():
                    return False
                if i < rounds - 1:
                    self.sleep(random.uniform(*poll_range))
            return True

        if pre_check and settled():
            return True
        for attempt in range(1, attempts + 1):
            click()
            deadline = time.time() + window
            streak = 0
            while time.time() < deadline:
                streak = streak + 1 if entered() else 0
                if streak >= rounds:
                    return True
                self.sleep(random.uniform(*poll_range))
            if attempt < attempts:
                self.log_info("入口首点未生效，补点一次")
        return settled()

    def prep_panel_swap(self, team_name, group_name=""):
        """准备页左下「预设」面板按队伍名换出战式神（点出战无提示直接关闭；只换式神
        不换御魂，御魂走式神录 A 类）。复用 switch_team_by_page_panel（与突破/狩猎战
        等同一套面板机器，名字子串匹配兼容编号前缀如「5魂土」）；可选 group_name 先
        定位分组再找队伍，留空在当前分组直接找。失败即败由调用方收尾。"""
        return self.switch_team_by_page_panel(
            team_name, group_name,
            entry_box=self.PREP_PANEL_ENTRY_BOX, entry_point=self.PREP_PANEL_ENTRY_POINT,
            group_box=self.PREP_PANEL_GROUP_BOX, name_box=self.PREP_PANEL_NAME_BOX,
            go_box=self.PREP_PANEL_GO_BOX, entry_text="预设",
            scrollbar=self.PREP_PANEL_SCROLLBAR)

    def ready_drum_button(self, rect=None):
        """只返回当前帧中可点击的亮色「准备」鼓。锁阵过场的暗鼓也能读出同样的字。"""
        frame = self.frame
        if frame is None:
            return None
        box = self.box_of_screen(*(rect or self.PREP_READY_BOX))
        area = frame[box.y:box.y + box.height, box.x:box.x + box.width]
        # 暗色过场中连一个浅金色像素都没有时，文字和模板均无需识别。
        if not self._light_drum_pixels(area).any():
            return None
        hits = self.ocr(box=box, frame=frame)
        button = next((hit for hit in hits if hit.name.strip() == '准备'), None)
        if button is None:
            if any('准备' in hit.name for hit in hits):  # 已准备、自动准备
                return None
            button = self.find_one('Ready_Drum', threshold=0.85, box=box, frame=frame) or self.find_one(
                'Ready_Ocr', threshold=0.7, box=box, frame=frame)
        if button is None:
            return None
        face = frame[button.y:button.y + button.height, button.x:button.x + button.width]
        if face.size:
            # 字样周围的鼓皮呈浅金色，暗鼓即使笔画清晰也没有这片亮色底。
            # 队伍预设面板只盖住左半屏，右侧亮鼓仍完整可见。先等「出战」面板关闭。
            if (self._light_drum_pixels(face).mean() >= 0.55
                    and not self.ocr(match='出战', box=self.box_of_screen(*self.PREP_PANEL_GO_BOX), frame=frame)
                    and self.frame is frame):
                return button
        return None

    @staticmethod
    def _light_drum_pixels(area):
        blue, green, red = (area[:, :, i] for i in range(3))
        return (red >= 180) & (green >= 140) & (red >= green) & (green > blue)

    def new_ready_drum_check(self, rect=None):
        """每个等待窗口独立计数，连续三张新帧均为亮鼓才返回当帧的按钮。"""
        return _ReadyDrumCheck(self, rect)

    def wait_battle_start(self, observe=None, *, timeout=8, rect=None, on_unknown=None, return_on_ready=False):
        """返回（观察到的状态，是否点过鼓）。组队需要设置自动准备时可在点鼓后返回 ready。"""
        observe = observe or self.battle_entry_state
        check_drum = self.new_ready_drum_check(rect)
        stuck = object()
        clicks = 0
        poll_delay = self.BATTLE_POLL_INTERVAL

        def check():
            nonlocal clicks, poll_delay
            poll_delay = self.BATTLE_POLL_INTERVAL
            if state := observe():
                return state
            if button := check_drum():
                if clicks == 3:
                    return stuck
                clicks += 1
                self.click_box(button, after_sleep=0.5 if return_on_ready else 0)
                if return_on_ready:
                    return 'ready'
                poll_delay = 0.5
                return None
            if on_unknown and check_drum.button is None:
                return on_unknown(bool(clicks))

        state = self.wait_until(check, time_out=timeout, settle_time=0,
                                post_action=lambda: self.sleep(poll_delay))
        if state is stuck:
            self.log_warning("连续三次点击后准备鼓仍亮")
            state = None
        return state, bool(clicks)

    def prepare_battle(self, *, first_battle, observe=None):
        """点击挑战后的常规准备流程。首场确认自动，后续只处理配置的绿标。"""
        state, _ = self.wait_battle_start(observe)
        if state == 'battle':
            self.apply_battle_controls(first_battle=first_battle)
        return state

    def apply_battle_controls(self, *, first_battle):
        """首场确认自动并按配置点绿标，续场只处理绿标。"""
        if first_battle:
            return self.change_auto()
        return self.click_green()

    # 「点击屏幕继续」追加屏的判据与动作区已上收 BaseOmjTask 单源（登录/场景门与
    # Back_Home 循环同样消费），本类经继承取用。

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

    def Find_finish(self, battle_time):
        """等待战斗结束并处理结算画面。

        Returns:
            1  战斗成功
            2  战斗失败
            3  超时
        """
        if self._stamina_recent():
            # 挑战点击刚被体力弹窗挡下（门禁已关弹窗）：战斗根本没开始，不空等单场
            # 超时（先触发场景的实际落点在战斗等待内，循环头检查要等本轮结束才轮到），
            # 按超时语义快速返回交调用方收场——调用方两个落点都通：res==3 分支按
            # 标记干净收工（如爬塔），或循环头守卫下一轮接住（如超鬼王）
            self.log_warning("体力不足拦截：本轮挑战未生效，跳过结算等待")
            return 3
        result = 1
        tip = re.compile("点击|屏幕|继续")   # 模糊匹配仅作「提示存在性」判据；
        tip_box = self.box_of_screen(*self.CONTINUE_TIP_BOX)

        def tip_gone():
            """等待结算面板的「点击屏幕继续」提示消失，连续稳定不可见即返回真值。"""
            return self.wait_until(lambda: not self.ocr(match=tip, box=tip_box),
                                   time_out=1, settle_time=0.1, raise_if_not_found=False)

        def finish():
            if self.wait_ocr(match=tip, box=tip_box, raise_if_not_found=False, time_out=3):
                # 命中即点易落在转场动画中被吞（点空 → 触发「可能有第二屏」补点），多等一拍
                self.sleep(0.65)
                if random.randint(1, 2) == 1:
                    self.click_rect_random((0.68, 0.1, 0.97, 0.19))
                else:
                    self.click_rect_random((0.49, 0.89, 0.97, 0.96))
                if tip_gone():
                    self.log_info("已点击结算继续提示")
                    return True
                # 补点只走底部：提示仍在多半是透明背景的第二屏（如突破三连胜奖励
                # 弹窗）——右上区会露出宿主页的红 X 关闭钮，点中即退页
                self.log_info("结算提示仍在（可能有奖励弹窗等第二屏），补点一次")
                self.sleep(0.5)
                self.click_rect_random((0.49, 0.89, 0.97, 0.96))
                return True
            if self.wait_feature('Battle_Finish', threshold=0.9,
                                        box=self.B('Battle_Finish'),
                                        raise_if_not_found=False, time_out=6):
                self.sleep(0.5)
                if random.randint(1, 2) == 1:
                    self.click_rect_random((0.06, 0.3, 0.17, 0.66))
                else:
                    self.click_rect_random((0.87, 0.31, 0.96, 0.62))

                if res1 := self.find_one('Battle_Finish', threshold=0.7,
                                          box=self.B('Battle_Finish')):
                    self.click(res1, after_sleep=0.1)
                    self.click(res1, after_sleep=0.1)
                    self.click(res1, after_sleep=0.1)
                    self.log_info("首次未点中结算画面，补点完成")
                    return True
                else:
                    self.log_info("已点击结算画面")
                    return True
            return False

        rounds = 0  # 轮计数：「通关|时间」OCR 兜底隔轮扫——单次 ~72ms 是轮询主成本（模板毫秒级每轮全扫不节流）

        def check():
            nonlocal result, rounds
            rounds += 1
            # 每轮单帧扫描全部结算标志，未命中时由外层 post_action 间隔 0.2 秒轮询
            if self.find_one('Battle_Success', threshold=0.9, box=self.B('Battle_Success')):
                self.sleep(0.2)
                self.click_rect_random((0.1, 0.1, 0.9, 0.47))
                if res1 := self.find_one('Battle_Success', threshold=0.9,
                                                          box=self.B('Battle_Success')):
                    self.click_rect_random((0.1, 0.1, 0.9, 0.47))
                    self.sleep(0.5)
                    self.log_info("首次未点中胜利横幅，补点一次")
                else:
                    self.log_info("已点击胜利横幅")
                if finish():
                    return True
                else:
                    return False
            if res := self.find_one('Battle_Finish', threshold=0.7,
                                        box=self.B('Battle_Finish')):
                self.click_rect_random(res)
                self.sleep(1)
                if res1 := self.find_one('Battle_Finish', threshold=0.7,
                                          box=self.B('Battle_Finish')):
                    self.click_rect_random(res1)
                    self.log_info("首次未点中结算画面，补点一次")
                    self.sleep(1)
                    return True
                else:
                    self.log_info("已点击结算画面")
                    return True
            # 结算常驻文字（ '通关时间00:23' center (0.172,0.765)，旧框 y0=0.77 拦腰切断），单帧识别；
            # 奇数轮才扫（结算页停留数秒，最坏 +0.2s 识别延迟），战斗常态整场不存在结算画面，省一半 OCR 推理
            if rounds % 2 and self.ocr(match=re.compile("通关|时间"), box=self.box_of_screen(0.04, 0.71, 0.30, 0.92)):
                self.sleep(1)
                self.click_rect_random((0.36, 0.07, 0.61, 0.18))
                self.log_info("检测到通关结算")
                return True
            if res := self.find_one('Battle_Failure', threshold=0.9,
                                        box=self.B('Battle_Failure')):
                self.click_rect_random(res)
                self.sleep(0.5)
                if res1 := self.find_one('Battle_Failure', threshold=0.9,
                                        box=self.B('Battle_Failure')):
                    self.click_rect_random(res1)
                    self.log_info("首次未点中战斗失败画面，补点一次")
                    self.sleep(1)
                    result = 2
                    return True
                else:
                    self.log_info("已点击战斗失败画面")
                    result = 2
                    return True
            return False

        # 未命中时通过 post_action 间隔 0.2 秒轮询，使用 self.sleep 确保停止按钮随时生效
        if self.wait_until(check, time_out=battle_time, settle_time=0, raise_if_not_found=False,
                           post_action=lambda: self.sleep(0.2)):
            self._bump('win' if result == 1 else 'lose')  # 统计胜负（1=胜，2=负）
            return result

        self.log_warning("战斗结束超时")
        self.snapshot('战斗结束超时')
        self._bump('timeout_fight')
        return 3

    def _buff_state(self, match):
        """根据加成行内「剩余时间牌」颜色判断开关状态（黄牌=已开启，红牌=未开启）。
        返回 (state, 黄牌比例, 红牌比例, rel_y_top, rel_y_bot)；state 为 True/False，
        两种颜色占比均过低时返回 None，避免动画未完成或遮挡时误操作。"""
        h = self.frame.shape[0]
        rel_y_top = match.y / h
        rel_y_bot = (match.y + match.height) / h
        pill_box = self.box_of_screen(0.575, max(rel_y_top - 0.008, 0.0),
                                      0.70, min(rel_y_bot + 0.008, 1.0))
        red_ratio = self.calculate_color_percentage(
            {"b": (0, 70), "g": (0, 75), "r": (140, 245)}, box=pill_box)
        yellow_ratio = self.calculate_color_percentage(
            {"b": (0, 120), "g": (136, 215), "r": (195, 255)}, box=pill_box)
        if yellow_ratio >= 0.10 and yellow_ratio >= red_ratio:
            state = True
        elif red_ratio < 0.10 and yellow_ratio < 0.10:
            state = None
        else:
            state = False
        return state, yellow_ratio, red_ratio, rel_y_top, rel_y_bot

    def _open_buff_logged(self):
        """开配置加成并记日志（四个字的日志口径与既有调用点一致），返回 open_buff 结果。"""
        ok = self.open_buff(self.config.get("Buff Enable", []))
        self.log_info("open buff" if ok else "not open buff")
        return ok

    def open_buff(self, selected, close=False):
        """按 selected 中的加成名称开启或关闭对应加成，操作后收起面板。
        面板入口由 HomeBuffMixin 提供（buff 主页化：庭院「加成」灯笼）。
        未配置加成或未识别到文字时返回 True；打不开面板时返回 False；
        开/关动作均以时间牌颜色复核，任一项复核不生效返回 False（调用方据此
        重试或保持「加成可能仍开着」的记账，绝不静默假成功）。"""
        if not selected:
            return True
        results = self._open_buff_panel(selected)
        if results is None:
            return False
        if not results:
            return True

        all_done = True
        for name in selected:
            match = next((r for r in results if name in r.name), None)
            if match is None:
                self.log_warning(f"屏幕上未找到加成文字: {name}")
                all_done = False
                continue

            is_on, yellow_ratio, red_ratio, rel_y_top, rel_y_bot = self._buff_state(match)
            pill_box = self.box_of_screen(0.575, max(rel_y_top - 0.008, 0.0),
                                          0.70, min(rel_y_bot + 0.008, 1.0))
            self.log_info(f"{name} 时间牌颜色: 黄牌比例={yellow_ratio:.2f} 红牌比例={red_ratio:.2f}")
            is_on = is_on is True

            if is_on:
                if close:
                    # 关闭后轮询复核红牌恢复（点空时加成会整夜残留）：0.3s 采样、
                    # 最多 ~2.3s——固定 0.5s 单次复测在关闭动画偏慢时会过早判失败，
                    # 重试的第二次点击会把刚关掉的加成再打开（双击翻转）
                    for attempt in range(2):
                        self.click_relative(0.68, (rel_y_top + rel_y_bot) / 2, after_sleep=0.5)
                        confirmed = False
                        for _ in range(6):
                            if self.calculate_color_percentage(
                                    {"b": (0, 70), "g": (0, 75), "r": (140, 245)},
                                    box=pill_box) >= 0.10:
                                confirmed = True
                                break
                            self.sleep(0.3)
                        if confirmed:
                            self.log_info(f"{name} 加成已关闭")
                            break
                        if attempt == 0:
                            self.log_info(f"{name} 点击后未检测到关闭，重试一次")
                    else:
                        self.log_warning(f"{name} 关闭复核未生效（时间牌仍为开启色）")
                        self.snapshot('加成关闭复核失败')
                        all_done = False
                else:
                    self.log_info(f"{name} 加成已开启")
                continue
            if yellow_ratio < 0.10 and red_ratio < 0.10:
                self.log_warning(f"{name} 时间牌颜色无法识别，跳过以免误操作")
                all_done = False
                continue
            if close:
                # 关闭模式只处理已开启项，避免误开启未激活加成
                self.log_info(f"{name} 加成本就未开启，无需关闭")
                continue

            # 未开启时点击右侧开关并轮询复核黄牌亮起（0.3s 采样、最多 ~2.4s）：
            # 命中即刻收工，不再固定睡 1.0-1.6s；二次点击只发生在完整轮询窗仍无
            # 黄牌之后，避免把刚开启的加成又点关（双击翻转，与关闭侧同源）
            for attempt in range(2):
                self.click_relative(0.68, (rel_y_top + rel_y_bot) / 2, after_sleep=0.6)
                confirmed = False
                for _ in range(6):
                    yellow_after = self.calculate_color_percentage(
                        {"b": (0, 120), "g": (136, 215), "r": (195, 255)}, box=pill_box)
                    red_after = self.calculate_color_percentage(
                        {"b": (0, 70), "g": (0, 75), "r": (140, 245)}, box=pill_box)
                    if yellow_after >= 0.10 and yellow_after >= red_after:
                        confirmed = True
                        break
                    self.sleep(0.3)
                if confirmed:
                    self.log_info(f"{name} 加成已开启")
                    # 确认开启后置位，确保收尾阶段不会跳过关闭加成
                    self._buffs_may_be_on = True
                    break
                if attempt == 0:
                    self.log_info(f"{name} 点击后未检测到开启，重试一次")
            else:
                self.log_warning(f"{name} 开启复核失败（两次点击后仍非开启色）")
                self.snapshot('加成开启复核失败')
                all_done = False
        self._close_buff_panel(selected)
        return all_done

    def _map_back_home(self):
        """处于探索大地图时点击左上角返回按钮直达庭院，返回是否已回到主页；不在大地图返回 False。"""
        try:
            if not self.find_feature(["Exploration_AreaBoss", "Exploration_Hero", "Exploration_Soul"],
                                     threshold=0.75, box=self.B('bottom')):
                return False
            if btns := self.find_feature('Back', box=self.B('Back'), threshold=0.8):
                self.click_rect_random(btns[0])
                self.log_info('探索大地图点击返回直达庭院')
                return self.In_Home()
        except TaskDisabledException:
            # 停止异常必须上抛，避免任务执行器漏发停止状态
            raise
        except Exception:
            return False
        return False

    def _close_buff_steps(self, selected):
        """在主页（庭院）通过「加成」灯笼关闭 selected 中已开启的加成（buff 主页化：
        开与关都只在主页操作，不再绕路探索大地图），返回是否成功完成关闭。"""
        ok = bool(self.open_buff(selected, True))
        if ok:
            self.log_info("任务结束，加成已全部关闭")
        else:
            self.log_warning("关闭加成未完成（庭院找不到「加成」入口）")
        return ok

    def _ensure_home_for_buff(self):
        """关加成前确保位于主页：先轻量检测主页是否可见，不可见再执行 Back_Home。"""
        if not self._home_visible():
            self.Back_Home()

    def close_buff_after_task(self):
        """任务结束统一关闭配置中已开启的加成并返回主页（buff 主页化：先确保在主页，
        直接点庭院「加成」灯笼关闭，不再绕路探索大地图）；未配置 Buff Enable 时跳过。
        通过 _buffs_may_be_on 去重，仅在确认关闭或停止异常穿透时置 False，失败则留待外层兜底重试。
        已检测被挤下线时直接跳过，避免在失效窗口上误操作。"""
        selected = self.config.get("Buff Enable", [])
        if not selected:
            return
        if getattr(BaseOmjTask, '_kicked_offline', False):
            # 须在 _buffs_may_be_on 守卫前检查，避免在失效窗口上执行回主页
            self.log_info("已检测到被挤下线，跳过关加成收尾")
            return
        if not self._buffs_may_be_on:
            if not self._map_back_home():
                self._back_home_after_task()
            return
        self.log_info("关闭加成")
        closed = False
        try:
            self._ensure_home_for_buff()
            closed = self._close_buff_steps(selected) is not False
        except TaskDisabledException:
            # 停止异常仅抛一次：先置 False 防外层重跑，补关加成并回主页后原样上抛
            self._buffs_may_be_on = False
            self.log_info("关加成收尾被停止打断，补试一遍后停止")
            try:
                self._ensure_home_for_buff()
                self._close_buff_steps(selected)
            except Exception:
                pass
            try:
                if not self._map_back_home():
                    self._back_home_after_task()
            except Exception:
                pass
            raise
        except Exception as e:
            self.log_info(f"关加成收尾被打断（{type(e).__name__}），补试一次")
            # 收尾期新检出被挤下线直接上抛，不继续重试
            if getattr(BaseOmjTask, '_kicked_offline', False):
                raise
            try:
                self._ensure_home_for_buff()
                closed = self._close_buff_steps(selected) is not False
            except Exception:
                pass
        if closed:
            self._buffs_may_be_on = False
        # 极少数收尾路径若已在大地图（如异常中断残留），点返回直达庭院；通常已在主页，走通用兜底
        if not self._map_back_home():
            self._back_home_after_task()

    def battle_result_visible(self):
        return any(self.find_one(name, threshold=0.9, box=self.B(name))
                   for name in ('Battle_Success', 'Battle_Failure'))

    def _read_battle_control(self):
        """左下模式按钮优先，只有读不到时才查右下式神技能栏。"""
        frame = self.frame
        hits = self.ocr(match=re.compile(r'^(?:自动|手动)$'), box=self.box_of_screen(*self.BATTLE_MODE_BOX), frame=frame)
        if not hits:
            hits = self.ocr(match=re.compile(r'^(?:妖术|普攻)'), box=self.box_of_screen(*self.BATTLE_SKILL_BOX), frame=frame)
        if hits and not self._exit_prompt_covers_battle(frame) and self.frame is frame:
            return hits[0]
        return None

    def _exit_prompt_covers_battle(self, frame):
        """退出弹窗下仍可读到底栏。确定按钮右侧呈金色时才核对弹窗正文。"""
        if not isinstance(frame, np.ndarray):
            return False
        h, w = frame.shape[:2]
        gold = frame[int(0.615 * h):int(0.622 * h), int(0.605 * w):int(0.615 * w), :3]
        if not gold.size:
            return False
        mask = cv2.inRange(gold, (78, 160, 217), (110, 192, 249))
        if cv2.countNonZero(mask) < 0.7 * mask.size:
            return False
        return bool(self.ocr(match=self.BATTLE_EXIT_PROMPT_RE,
                             box=self.box_of_screen(*self.BATTLE_EXIT_PROMPT_BOX), frame=frame))

    def battle_controls_visible(self):
        frame = self.frame
        button = self._read_battle_control()
        if button and isinstance(frame, np.ndarray) and self.frame is frame:
            self._entry_control = ref(frame), time.monotonic(), button
        return bool(button)

    def battle_entry_state(self):
        if self.battle_result_visible():
            return 'settled'
        if self.battle_controls_visible():
            return 'battle'
        return None

    def _take_entry_control(self):
        # 仅消费刚确认开战的同一帧。等待、输入或换帧后重新读取。
        seen = getattr(self, '_entry_control', None)
        self._entry_control = None
        if seen and time.monotonic() - seen[1] <= self.BATTLE_POLL_INTERVAL:
            frame = seen[0]()
            if frame is not None and frame is self.frame:
                return seen[2]
        return None

    def _wait_auto_control(self, *, switch_manual, timeout):
        def act(button):
            if button.name == '手动':
                if switch_manual:
                    self.click(button, after_sleep=0.6)
                    self.log_info("已点击手动，等待自动战斗生效")
                return None
            if target := self.GreenNum:
                self.click_rect_random(self.green_rects[target], after_sleep=1)
            return 'auto'

        def check():
            if self.battle_result_visible():
                return 'settled'
            if button := self._read_battle_control():
                return act(button)

        if (button := self._take_entry_control()) and (state := act(button)):
            return state
        return self.wait_until(check, time_out=timeout, settle_time=0, post_action=lambda: self.sleep(0.2))

    def change_auto(self):
        """确认自动或已结算。手动切换后重新确认，绿标只点一次。"""
        return bool(self._wait_auto_control(switch_manual=True, timeout=5))

    def click_green(self):
        """仅在自动战斗界面点击配置的绿标，战斗结束时直接返回。"""
        return bool(self.GreenNum and self._wait_auto_control(switch_manual=False, timeout=8) == 'auto')
