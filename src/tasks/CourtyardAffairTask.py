import re
import time

from src.task_settings import show_when
from src.tasks.BaseOmjTask import BaseOmjTask


class CourtyardAffairTask(BaseOmjTask):
    README = """完成庭院事务并领取奖励。已记录为当天完成时会直接跳过。

- 想刷新寮集体任务时，填写《词条刷新目标关键字》和《词条刷新次数上限》。关键字留空时直接使用当前任务。
- 「一键完成」弹出确认时，默认点「取消」，保留尚未完成的任务。可在《一键完成确认弹窗》改为「确认」。"""
    FLOW_CHART = [
        ("start", "检查今日庭院事务"),
        ("dec", "已完成或入口未出现？", [
            ("是", [("end", "结束")]),
            ("否", [
                ("step", "打开「庭院事务」"),
                ("step", "按设置刷新寮集体任务词条"),
                ("step", "点「一键完成」并处理奖励弹窗"),
                ("end", "返回庭院"),
            ]),
        ]),
    ]

    TITLE_BOX = (0.17, 0.03, 0.42, 0.16)
    ENTRY_BOX = (0.15, 0.42, 0.85, 0.78)  # 入口随小纸人移动。
    DONE_STAMP_BOX = (0.74, 0.18, 0.90, 0.85)
    ROW_DONE_BTN_BOX = (0.76, 0.18, 0.87, 0.82)
    QUEST_TYPE_BOX = (0.44, 0.53, 0.72, 0.63)
    REFRESH_BOX = (0.65, 0.50, 0.82, 0.70)
    ONE_KEY_BOX = (0.80, 0.80, 1.0, 1.0)
    CONFIRM_DIALOG_BOX = (0.30, 0.50, 0.72, 0.68)
    CONFIRM_CANCEL_BOX = (0.33, 0.53, 0.50, 0.66)
    CONFIRM_OK_BOX = (0.50, 0.53, 0.68, 0.66)
    CLOSE_HINT_BOX = (0.38, 0.92, 0.64, 1.0)
    CLOSE_HINT_POINT = (0.501, 0.963)
    JIEQIAN_BOX = (0.68, 0.46, 0.82, 0.60)
    SUCCESS_BANNER_BOX = (0.0, 0.0, 0.55, 0.2)
    BACK_BOX = (0.0, 0.0, 0.12, 0.15)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-庭院事务"
        self.description = "庭院事务：刷新寮任务词条并一键完成领取奖励"
        self.default_config.update({
            "Refresh Target": "",
            "Refresh Limit": 20,
            "Confirm Dialog": "取消",
        })
        self.config_description.update({
            "Refresh Target": "刷新寮集体任务，直到词条包含关键字。留空时直接使用当前任务。",
            "Refresh Limit": "本次最多刷新多少次词条。",
            "Confirm Dialog": "弹出确认时，选「取消」可保留尚未完成的任务。选「确认」继续一键完成。",
        })
        self.config_type.update({
            "Refresh Limit": {"min": 1, "max": 50},
            "Confirm Dialog": {
                "type": "drop_down",
                "options": ["取消", "确认"],
            },
        })
        show_when(self.config_type, "Refresh Limit", "Refresh Target",
                  condition=lambda config: bool(str(config.get("Refresh Target") or "").strip()))

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        try:
            if self._daily_capped("庭院事务"):
                self.log_info("庭院事务今日已完成，直接跳过")
                return True
            if not self.in_home_and_back():
                self.log_warning("回主页失败")
                return False
            if not self._open_affairs_page():
                # 入口图标「点进去过一次后就没了」→ 保守跳过，不记失败
                self.log_info("庭院事务入口未出现（已进入过/已完成或小纸人不在视野），跳过")
                return True
            if not self._wait_affairs_page():
                self.log_warning("进入庭院事务页失败")
                return False
            if self._is_all_complete():
                self.log_info("庭院事务已全部完成")
                self._mark_daily_capped("庭院事务")
                return self._close_affairs_page()
            self._refresh_quest_word()
            if not self._one_key_complete():
                return False
            self._clear_popups()
            if getattr(self, '_one_key_expects_all_done', False) and not self._wait_all_complete():
                # 一键完成/确认点击被吞时右列仍留「完成」按钮：如实报失败交调度重试，
                # 不把没领的奖励按完成收尾（取消分支本就保留未完成任务，不在此列）
                self.log_warning("一键完成后未确认全部完成（缺「已完成」红印或仍有「完成」按钮）",
                                 screenshot=True)
                self._close_affairs_page()
                return False
            if not self._close_affairs_page():
                return False
            return True
        finally:
            self.log_summary(t0, "庭院事务小结")

    # ---------- 页面进出 ----------
    def _open_affairs_page(self):
        """查找金框清单入口。目前只有旧版图标模板。"""
        if not self.wait_click_feature('Home_Sign', threshold=0.7,
                                       box=self.box_of_screen(*self.ENTRY_BOX),
                                       raise_if_not_found=False, time_out=5, after_sleep=1.5):
            return False
        self.log_info("点击庭院事务入口")
        return True

    def _wait_affairs_page(self, time_out=6):
        return bool(self.wait_ocr(match=re.compile('庭院事务'),
                                  box=self.box_of_screen(*self.TITLE_BOX),
                                  raise_if_not_found=False, time_out=time_out))

    def _back_to_affairs_page(self):
        """完成链/确认弹窗后复核回到庭院事务页（用户强调取消后要留在事务页）。"""
        if self._wait_affairs_page():
            return True
        self.log_warning("未回到庭院事务页")
        return False

    def _close_affairs_page(self):
        """庭院事务页需手动关闭：点左上返回箭头并复核主页。"""
        if not self.wait_click_feature('Back', threshold=0.7,
                                       box=self.box_of_screen(*self.BACK_BOX),
                                       raise_if_not_found=False, time_out=6, after_sleep=1.5):
            self.log_warning("找不到庭院事务页返回箭头")
            return False
        if not self.In_Home():
            self.log_warning("关闭庭院事务页后未回到主页")
            return False
        self.log_info("庭院事务页已关闭，回到主页")
        return True

    # ---------- 完成态 ----------
    def _is_all_complete(self):
        """全部完成判据（双条件）：右列无「完成」按钮 且 出现「已完成」红印。
        只有一者时不认定（部分完成页两者可能并存），照常走一键完成收尾。"""
        has_done_btn = bool(self.ocr(match=re.compile('^完成$'),
                                     box=self.box_of_screen(*self.ROW_DONE_BTN_BOX)))
        has_stamp = bool(self.ocr(match=re.compile('已完成'),
                                  box=self.box_of_screen(*self.DONE_STAMP_BOX)))
        return (not has_done_btn) and has_stamp

    # ---------- 词条刷新 ----------
    def _read_quest_word(self):
        """读寮集体任务词条文本（172「任务类型:提供N阶式神1个」/177「提交高级觉醒材料1个」）。"""
        texts = self.ocr(box=self.box_of_screen(*self.QUEST_TYPE_BOX))
        return texts[0].name if texts else ""

    def _refresh_quest_word(self):
        """按配置关键字刷新寮集体任务词条：匹配即停；按钮消失/次数上限也停。"""
        target = (self.config.get("Refresh Target") or "").strip()
        if not target:
            self.log_info("未配置词条关键字，跳过刷新")
            return True
        limit = int(self.config.get("Refresh Limit", 20))
        for attempt in range(limit):
            word = self._read_quest_word()
            if word and target in word:
                self.log_info(f"词条已匹配目标（第{attempt + 1}次查看）：{word}")
                return True
            btn = self.find_one('Courtyard_Refresh', threshold=0.7,
                                box=self.box_of_screen(*self.REFRESH_BOX))
            if not btn:
                self.log_warning("刷新按钮不在（任务已完成或无该任务），停止刷新")
                return False
            self.click(btn, after_sleep=1)
            # 词条刷新可能带确认弹窗（本页无素材；按全游戏确认弹窗通用版式处理，
            # 取消/确定 05/09/40/43 实证；刷新意图明确 → 命中即按「确认|确定」继续）
            if self.wait_ocr(match=re.compile('取消|确认|确定'),
                             box=self.box_of_screen(*self.CONFIRM_DIALOG_BOX),
                             raise_if_not_found=False, time_out=1.5):
                self.ocr_and_click(['确认', '确定'],
                                   box=self.box_of_screen(*self.CONFIRM_OK_BOX), time_out=1.5)
                self.log_info("词条刷新确认弹窗按「确认」")
            self.log_info(f"第{attempt + 1}次刷新词条（当前：{word or '未读到'}）")
        self.log_warning(f"刷新达到次数上限 {limit}，未刷到目标词条")
        return True

    # ---------- 一键完成 ----------
    def _one_key_complete(self):
        """点一键完成（Sign_Button 172/177=0.895），确认弹窗按配置取消/确认（默认取消）。
        `_one_key_expects_all_done` 标记本轮是否以全部完成为预期（确认弹窗按「确认」、
        或未弹弹窗直接完成），供 run() 在清完弹窗后复核——点击被吞时不按完成收尾。"""
        self._one_key_expects_all_done = False
        if not self.wait_click_feature('Sign_Button', threshold=0.7,
                                       box=self.box_of_screen(*self.ONE_KEY_BOX),
                                       raise_if_not_found=False, time_out=6, after_sleep=1.5):
            self.log_warning("一键完成按钮不在（页面状态异常）")
            return False
        self.log_info("已点击一键完成")
        # 确认弹窗（「取消/确认」；出现条件 NEEDS LIVE——可能与存在不可完成的道具任务有关）
        if self.wait_ocr(match=re.compile('取消|确认|确定'),
                         box=self.box_of_screen(*self.CONFIRM_DIALOG_BOX),
                         raise_if_not_found=False, time_out=3):
            if self.config.get("Confirm Dialog", "取消") == "确认":
                self.ocr_and_click(['确认', '确定'],
                                   box=self.box_of_screen(*self.CONFIRM_OK_BOX), time_out=2)
                self.log_info("确认弹窗按「确认」处理")
                self._one_key_expects_all_done = True
            else:
                self.ocr_and_click(['取消'],
                                   box=self.box_of_screen(*self.CONFIRM_CANCEL_BOX), time_out=2)
                self.log_info("确认弹窗按「取消」处理（保留未完成的道具类任务）")
            if not self._back_to_affairs_page():
                return False
        else:
            self.log_info("未弹确认弹窗（可能全部任务可直接完成）")
            self._one_key_expects_all_done = True
        return True

    def _wait_all_complete(self, time_out=4):
        """清完完成链弹窗后等待完成态落定（_is_all_complete 双条件）。"""
        return bool(self.wait_until(self._is_all_complete, time_out=time_out, settle_time=0,
                                    raise_if_not_found=False))

    # ---------- 完成链弹窗 ----------
    def _clear_popups(self):
        """清完成链各种弹窗（「完成后弹出各种东西，比如有签到」）：
        解签→「点击空白处关闭」→ 领取成功横幅→ 右上关闭钮；
        循环出口 = 回到庭院事务页标题可见。兜底空白点取提示文字中心（页脚空白区）。"""
        for _ in range(10):
            if self._wait_affairs_page(time_out=2):
                self.log_info("完成链弹窗已清完，回到庭院事务页")
                return True
            if self.ocr_and_click(['解签'], box=self.box_of_screen(*self.JIEQIAN_BOX),
                                  time_out=1.5):
                continue
            if self.ocr_and_click(['空白'], box=self.box_of_screen(*self.CLOSE_HINT_BOX),
                                  time_out=1.5):
                continue
            # 领取成功横幅（0.972）：横幅本身不可点，点页脚空白关闭
            if self.find_one('Daily_Sign_Success', threshold=0.7,
                             box=self.box_of_screen(*self.SUCCESS_BANNER_BOX)):
                self.click_relative(*self.CLOSE_HINT_POINT, after_sleep=1.5)
                self.log_info("领取成功，点击空白关闭")
                continue
            if self.wait_click_feature('Daily_New_Cancel', threshold=0.7,
                                       box=self.B('Daily_New_Cancel'),
                                       raise_if_not_found=False, time_out=1.5, after_sleep=1):
                self.log_info("关闭右上弹窗")
                continue
            self.log_warning("未识别到任何完成链弹窗，按空白点兜底")
            self.click_relative(*self.CLOSE_HINT_POINT, after_sleep=1.5)
        self.log_warning("完成链弹窗清理超次，未确认回到庭院事务页")
        return False
