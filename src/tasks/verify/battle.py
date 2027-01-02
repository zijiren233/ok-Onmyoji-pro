"""探索循环、契灵与突破战斗验证。"""
import os
import re
import time
from src.task_settings import settings_visibility, show_when
from src.tasks.BaseOmjTask import BaseOmjTask
from src.tasks.BondlingTask import BondlingTask
from src.tasks.verify.config_checks import _read_raw_json_dict
from src.tasks.verify.mixin import PRESET_NAMES, VerifyMixin, VerifyTask


class VerifyLoopReadTickets(VerifyTask):
    OWNER_SETTINGS = ("Tickets",)
    ICON, SECTION, TITLE = "🔁", "循环片段", "开局读票"
    DESC = "循环任务第一步：进困28详情页读右上角突破券再回主页。读到数字即通过。"

    def verify(self):
        self.in_home_and_back()
        t = self._read_tickets_on_chapter_page()
        self.check("详情页读到突破券", t is not None, f"读到 {t}/30，门槛 {self.config['Tickets']}")
        self.back_home_checked("读完")
        return self.passed


class VerifyLoopConfig(VerifyMixin, BaseOmjTask):
    """按困28突破循环的设置范围检查已保存的配置。"""
    ICON, SECTION, TITLE = "🔁", "循环片段", "循环任务配置自检（只读）"
    DESC = ("按「战斗-困28突破循环」的实际配置检查：票数门槛、循环时长、预设换队队伍名、"
            "夜间休息窗格式、每日活跃上限与长休息时长。不操作游戏。")
    SNAPSHOT_CONFIG = False   # 纯读配置，不注入「到达后截图」

    def verify(self):
        from src.tasks.ExploreRaidLoopTask import ExploreRaidLoopTask
        folder = getattr(self.executor, 'config_folder', None)
        if not folder:
            from ok.util.config import Config
            folder = Config.config_folder or 'configs'
        path = os.path.join(folder, f'{ExploreRaidLoopTask.__name__}.json')
        healthy, raw, err = _read_raw_json_dict(path)
        if not healthy:
            self.check("循环任务配置文件可解析", False,
                       f"ExploreRaidLoopTask.json 损坏（{err}）；请修复该文件，或在任务页重新保存配置")
            return self.passed
        owner = ExploreRaidLoopTask(self.executor, self._app)
        c = {**owner.default_config, **(raw or {})}
        visible = settings_visibility(c, owner.config_type)
        problems, notes = [], []
        for key, label in (('Tickets', '票数门槛'), ('Loop Minutes', '循环时长'),
                           ('Daily Active Hours', '每日活跃上限'), ('Long Rest Minutes', '长休息时长')):
            if not visible(key):
                continue
            bounds = owner.config_type[key]
            try:
                value = int(str(c[key]))
            except ValueError:
                problems.append(f"{label}必须是整数")
                continue
            if not bounds['min'] <= value <= bounds['max']:
                problems.append(f"{label}应在 {bounds['min']}～{bounds['max']} 之间，当前为 {value}")
        if visible('Team Name') and not str(c.get('Team Name') or '').strip():
            notes.append("未填队伍名，突破时使用当前阵容")
        rest_window = str(c.get('Rest Window') or '').strip()
        if rest_window and self._hm_range(rest_window) is None:
            problems.append(f"夜间休息窗「{rest_window}」格式不合法（示例：2:00-8:00）；"
                            "格式错误时作息会被静默忽略")
        elif not rest_window:
            notes.append("夜间休息窗未配置：循环期间不按作息休息")
        if not c.get('Buff Enable'):
            notes.append("未勾选加成：探索阶段不开任何加成")
        for n in notes:
            self.log_info(f"  ℹ {n}")
        self.check("循环任务配置无硬性问题", not problems, "；".join(problems))
        return self.passed


class VerifyLoopExplore(VerifyTask):
    OWNER_SETTINGS = ("Loop Minutes", "RealmRaid", "RyouToppa", "Tickets", "Auto Rotation",
                      "Buff Enable", "BattleTime", "Green Enable")
    ICON, SECTION, TITLE = "🔁", "循环片段", "探索阶段（限时连打）"
    SAFE = False
    IN_ALL = False   # 消耗体力，与 SAFE=False 同口径显式声明
    ALERT = "此项会实际连续打困28（消耗体力），确认继续？"
    DESC = ("按配置打困28并关闭加成。启用个人突破时在每圈结束时读票，达到门槛后结束验证。"
            "只启用寮突破时打一圈，关闭两种突破时按探索时限和圈数上限结束。")

    def verify(self):
        self.in_home_and_back()
        deadline = time.time() + max(1, int(self.config["Loop Minutes"] or 10)) * 60
        # _explore_phase 内部 try/finally 覆盖全部出口的关加成逻辑，此处不重复关闭
        ok = self._explore_phase(deadline)
        self.check("探索阶段正常结束", ok, f"停止原因: {self._explore_stop_reason}")
        self.back_home_checked()
        return self.passed


class VerifyLoopRaid(VerifyTask):
    OWNER_SETTINGS = ("Loop Minutes", "RealmRaid", "RyouToppa", "Ryou First", "Tickets", "Raid Level",
                      "Buff Enable", "BattleTime", "Green Enable", "Preset Enable", *PRESET_NAMES)
    ICON, SECTION, TITLE = "🔁", "循环片段", "突破阶段（个人+寮）"
    SAFE = False
    IN_ALL = False   # 消耗突破券，与 SAFE=False 同口径显式声明
    ALERT = "此项会实际打个人/寮突破（消耗突破券与寮突破次数），确认继续？"
    DESC = "只跑循环任务的突破阶段：个人+寮交替打到票尽/盘面冷却。剩余时间按循环总时长（验证默认 10 分钟）。消耗突破券。"
    RAID_COMBAT_SETTINGS = ("BattleTime", "Green Enable", "Preset Enable")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        show_when(self.config_type, "Loop Minutes", "RealmRaid", condition=lambda cfg: cfg.get("RealmRaid"))
        show_when(self.config_type, "Buff Enable", "RealmRaid", "RyouToppa",
                  condition=lambda cfg: cfg.get("RealmRaid") or cfg.get("RyouToppa"))

    def verify(self):
        if not self.check("已选择个人或寮突破", self.config.get("RealmRaid") or self.config.get("RyouToppa")):
            return False
        self.in_home_and_back()
        res = self._raid_phase(max(1, int(self.config["Loop Minutes"] or 10)) * 60)
        self.check("突破阶段结束", res != "error", f"结果: {res}（done=打完 cooldown=盘面冷却 error=进不了突破页）")
        self.back_home_checked()
        return self.passed


class VerifyOneFight(VerifyTask):
    OWNER_SETTINGS = ("Buff Enable", "BattleTime", "Green Enable")
    ICON, SECTION, TITLE = "⚔️", "战斗", "困28打一场普通怪"
    SAFE = False
    IN_ALL = False   # 消耗体力，与 SAFE=False 同口径显式声明
    ALERT = "此项会实际进入困28 打一场普通怪（消耗体力），确认继续？"
    DESC = "进章节场景只打 1 场普通怪就退出（不开 Boss）。会消耗体力；结束按配置关闭加成。"

    def verify(self):
        self.in_home_and_back()
        self.count = 1
        try:
            # Exploration_page 停在章节详情页，需点击右下角「探索」进入章节场景
            self._open_buff_early()  # buff 主页化：配置了 Buff Enable 则此时在主页早开
            if not self.check("进入困28章节详情页", self.Exploration_page()):
                return False
            if not self.check("点「探索」进入章节场景", self.enter_chapter_scene()):
                return False
            self.check("左下角「轮换」可见", self.wait_ocr(
                match=re.compile("轮换"), box=self.box_of_screen(*self.ROTATION_BOX), time_out=10,
                raise_if_not_found=False))
            if self.calculate_color_percentage({"b": (200, 255), "g": (200, 255), "r": (200, 255)},
                                               box=self.box_of_screen(0.09, 0.92, 0.11, 0.95)) > 0.2:
                self.log_info("自动轮换已经开启")
            else:
                self.click_relative(0.1, 0.93, after_sleep=0.5)
                self.log_info("打开自动轮换")
            self._explore_battle_once(0.4)
            self.check("打了一场普通怪", self.count >= 2, f"count={self.count}")
        finally:
            self.close_buff_after_task()
        self.back_home_checked()
        return self.passed


class VerifyOneLap(VerifyTask):
    OWNER_SETTINGS = ("Buff Enable", "Auto Rotation", "BattleTime", "Green Enable")
    ICON, SECTION, TITLE = "⚔️", "战斗", "困28打一圈（含Boss）"
    SAFE = False
    IN_ALL = False   # 消耗体力，与 SAFE=False 同口径显式声明
    ALERT = "此项会实际打一圈困28（消耗体力），确认继续？"
    DESC = "走正式任务同样的 Alone_battle(laps=1)：3 场普通怪+Boss，报告前后突破券数量。消耗体力。"

    def verify(self):
        self.in_home_and_back()
        # 困28队伍由游戏内「自动轮换」管理，此处不切预设
        before = after = None
        try:
            self._open_buff_early()  # buff 主页化：配置了 Buff Enable 则此时在主页早开
            if not self.check("进入困28详情页", self.Exploration_page(hard=False)):
                return False
            before = self._tickets_ocr_now()
            self.check("选中困难难度页签（画面仍在详情页）", self.select_hard_mode())
            # Alone_battle 每圈开头自己点右下角「探索」进场景，必须从详情页出发
            self.check("一圈打完并回到主页", self.Alone_battle(laps=1))
        finally:
            self.close_buff_after_task()
        self.in_home_and_back()
        if self.Exploration_page(hard=False):
            after = self._tickets_ocr_now()
            self.Back_Home()
        self.log_info(f"突破券 {before} → {after}")
        return self.passed


class VerifyRaidLevel(VerifyTask):
    ICON, SECTION, TITLE = "🔍", "识别", "突破盘等级识别（只读）"
    SAFE = True
    DESC = "进个人突破盘，识别各结界头像左上角等级并报告众数与读数明细后截图，用于校准「结界等级目标」自动降级功能。只看不打，零消耗。"

    def verify(self):
        self.in_home_and_back()
        if not self.check("进入突破页", self.RealmRaid_page()):
            return False
        lv = self._board_level_majority()
        hits = self.wait_ocr(match=re.compile(r'\d{1,2}'),
                             box=self.box_of_screen(0.08, 0.14, 0.92, 0.76),
                             raise_if_not_found=False, time_out=2)
        raw = [b.name.strip() for b in (hits or []) if b.name.strip()]
        self.check("盘面结界等级读到", lv is not None, f"众数 {lv}，全盘数字原文 {raw}")
        self.snapshot("突破盘等级识别")
        self.Back_Home()
        self.back_home_checked()
        return self.passed


class VerifyBondlingPage(VerifyMixin, BondlingTask):
    """验证契灵探查页导航与鸣契石读数。"""
    OWNER_SETTINGS = ("Bondling Class",)
    ICON, SECTION, TITLE = "🔮", "导航", "契灵之境页面导航"
    SAFE = True
    DESC = "从探索进入契灵之境，切换到所选地域并读取鸣契石数量。"

    def verify(self):
        if not self.check("到达庭院", self.in_home_and_back()):
            return False
        if not self.check("进入契灵之境（入口+标题）", self.Bondling_page()):
            self.snapshot("契灵-入口失败")
            self.Back_Home()
            self.back_home_checked()
            return False
        self.snapshot("契灵-主界面")
        if self.check("到达所选地域的探查页", self._goto_area()):
            self.snapshot("契灵-探查界面")
            stone = self._stone_count()
            self.check("读到鸣契石数量", stone is not None, f"鸣契石={stone}")
        self.Back_Home()
        self.back_home_checked()
        return self.passed


class VerifyRaidOne(VerifyTask):
    OWNER_SETTINGS = ("Tickets", "Raid Level", "BattleTime", "Green Enable", "Preset Enable", *PRESET_NAMES)
    ICON, SECTION, TITLE = "⚔️", "战斗", "个人突破打一个目标"
    SAFE = False
    IN_ALL = False   # 消耗突破券，与 SAFE=False 同口径显式声明
    ALERT = "此项会实际打 1 场个人突破（消耗 1 张突破券），确认继续？"
    DESC = "进个人突破页只打 1 个目标（realmraid_battle(max_attacks=1)）。消耗 1 张突破券。"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({"Tickets": 1})     # 门槛降到 1：有票就打
        self.config_description.update({"Tickets": "突破券门槛（默认 1：有票就打）"})

    def verify(self):
        self.in_home_and_back()
        self._raid_page_teams.clear()
        if not self.check("进入突破页", self.RealmRaid_page()):
            return False
        try:
            ok = self.realmraid_battle(max_attacks=1)
        finally:
            self._back_home_after_task()
        self.back_home_checked()
        self.check("打完一个目标", ok, f"personal_wait_refresh={self.personal_wait_refresh}")
        return self.passed


class VerifyRyouRaid(VerifyTask):
    OWNER_SETTINGS = ("BattleTime", "Green Enable", "Preset Enable", *PRESET_NAMES)
    ICON, SECTION, TITLE = "⚔️", "战斗", "寮突破（打完所有次数）"
    SAFE = False
    IN_ALL = False   # 消耗寮突破次数，与 SAFE=False 同口径显式声明
    ALERT = "此项会实际打寮突破（消耗寮突破次数），确认继续？"
    DESC = "进寮突破页按正式流程打完：全破或次数耗尽结束。寮突破次数每 5 分钟恢复 1 次。"

    def verify(self):
        self.in_home_and_back()
        self._raid_page_teams.clear()
        if not self.check("进入突破页", self.RealmRaid_page()):
            return False
        self.click_relative(0.95, 0.6)
        self.sleep(0.5)
        try:
            ok = self.ryoutoppa_battle()
        finally:
            self._back_home_after_task()
        self.back_home_checked()
        self.check("寮突破流程正常结束（全破或次数耗尽）", ok is True,
                   f"返回 {ok!r}；对手全破={self.ryou_certainly_done}")
        return self.passed
