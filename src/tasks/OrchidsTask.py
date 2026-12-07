import re
import time

from src.tasks.BaseOmjTask import BaseOmjTask


class OrchidsTask(BaseOmjTask):
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
同心之兰（好友互送礼物得 30 勾玉）：需要两个号配合——一个配置 First=开（主动邀请），
另一个 First=关（等待邀请）。使用前请给好友发个消息保证在「最近」列表顶部，并保证有 30 勾玉。
## 要点
- 邀请方（First=开）：好友 → 最近 → 点好友 → 同心之兰 → 点福袋赠送（右下 0.7,0.87）。
- 受邀方（First=关）：等 Invitation_Confirm（30s）→ 收到后进好友页点福袋接受（右下 0.9,0.85）。
- 福袋弹窗处理后 Cancel_Old 关闭好友面板回主页。"""
    FLOW_CHART = [
        ("start", "启动：日常-同心之兰"),
        ("dec", "谁先邀请（启用者先开始邀请）?", [
            ("邀请方", [
                ("step", "好友 → 「最近」页签 → 点配置的第一个队友名字"),
                ("step", "点「同心之兰」→ 等福袋（6s）→ 点赠送（右下）→ 点空白关弹窗"),
                ("step", "等待对方接受邀请（Invitation_Confirm，30s）"),
                ("dec", "收到完成确认?", [
                    ("是", [
                        ("end", "完成邀请"),
                    ]),
                    ("否", [
                        ("step", "超时（对方未响应）"),
                    ]),
                ]),
            ]),
            ("受邀方", [
                ("step", "等邀请弹窗（Invitation_Confirm，30s）"),
                ("dec", "收到邀请?", [
                    ("是", [
                        ("step", "好友 → 最近 → 点好友 → 同心之兰 → 等福袋 → 点接受（右下）→ 关弹窗"),
                        ("step", "In_Home 验证回主页"),
                    ]),
                    ("否", [
                        ("step", "没接收到邀请（对方可能没发）"),
                    ]),
                ]),
            ]),
        ]),
        ("end", "结束"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-同心之兰"
        self.description = "好友互送礼物30勾玉，使用前请至少保证有30勾玉"

        self.default_config.update({
            "First": True,
            "Friend 1": "",
        })
        self.config_description.update({
            "First": "谁先邀请，一个启用另一个不启用，强烈建议让没有什么好友的小号优先邀请，大号添加好友可能会导致小号在最近消失",
            "Friend 1": "使用前先给该好友发一条消息，保证其在「最近」列表顶部",
        })

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        try:
            self.in_home_and_back()
            if self.config["First"]:
                self.log_info("开始邀请")
                if not self.Orchids():
                    self.log_warning("赠送同心之兰失败")
                    return False
                self.sleep(2)
                self.log_info("等待邀请")
                if self.wait_click_feature('Invitation_Confirm', threshold=0.7,
                                           box=self.B('Invitation_Confirm'),
                                           raise_if_not_found=False, time_out=30, after_sleep=1,
                                           post_action=lambda: self.sleep(0.5)):
                    self.log_info("完成邀请")
                    return True
                self.log_warning("等待对方接受超时")
                return False
            else:
                if self.wait_click_feature('Invitation_Confirm', threshold=0.7,
                                           box=self.B('Invitation_Confirm'),
                                           raise_if_not_found=False, time_out=30, after_sleep=1,
                                           post_action=lambda: self.sleep(0.5)):
                    if self.Orchids():
                        self.log_info("完成邀请")
                        return True
                    self.log_warning("接受同心之兰失败")
                    return False
                self.log_info("没接收到邀请")
                return False
        finally:
            self.log_summary(t0, "同心之兰小结")
    def Orchids(self):
        friend = str(self.config.get("Friend 1") or "").strip()
        if not friend:
            self.log_warning("未配置第一个队友名字，跳过赠送")  # 空串会匹配到列表里任意好友
            return False
        if not self.wait_click_feature('Home_Friend', threshold=0.7,
                                       box=self.box_of_screen(0.66, 0.82, 0.76, 0.97),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_warning("找不到 Home_Friend")
            return False
        if self.wait_ocr(match=re.compile('提升|羁绊提'),
                         box=self.box_of_screen(0.34, 0.09, 0.64, 0.25),
                         time_out=3):
            self.wait_click_feature('Daily_New_Cancel', threshold=0.7,
                                       box=self.box_of_screen(0.85, 0.05, 1.0, 0.24),  # 旧框 x1=0.94 切掉 X 右半
                                       raise_if_not_found=False, time_out=6, after_sleep=1)
            self.log_info("关闭弹窗")
        if not self.ocr_and_click(['最近'], 1,
                                  box=self.box_of_screen(0.20, 0.13, 0.27, 0.19)):
            self.log_warning("找不到最近页面")
            return False
        if not self.ocr_and_click(re.compile(rf'^{re.escape(friend)}$'), 1,
                                  box=self.box_of_screen(0.16, 0.22, 0.35, 0.82)):  # x1=0.28 会切掉长好友名末尾
            self.log_warning("找不到好友")
            return False
        if not self.wait_click_feature('Orchids', threshold=0.7,
                                       box=self.box_of_screen(0.8383, 0.141, 0.8852, 0.2313),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_warning("找不到同心之兰")
            return False
        if self.config["First"]:
            if self.wait_ocr(match=re.compile('福袋'),time_out=6,threshold=0.7,
                             box=self.box_of_screen(0.23, 0.2, 0.36, 0.28)):
                self.click_relative(0.7,0.87)
                self.sleep(1)
                self.click_relative(0.2,0.2)
                self.sleep(1)
            else:
                self.log_warning("没找到福袋")
                return False
        else:
            if self.wait_ocr(match=re.compile('福袋'),time_out=6,threshold=0.7,
                             box=self.box_of_screen(0.23, 0.2, 0.36, 0.28)):
                self.click_relative(0.9,0.85)
                self.sleep(1)
                self.click_relative(0.2,0.2)
                self.sleep(1)
            else:
                self.log_warning("没找到福袋")
                return False
        if not self.wait_click_feature('Cancel_Old', threshold=0.7,
                                       box=self.box_of_screen(0.85, 0.08, 0.99, 0.25),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("没有正确的进入关闭好友的流程")
        if self.In_Home():
            return True
        else:
            return False



