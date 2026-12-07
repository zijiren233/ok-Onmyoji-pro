import random
import re
import time

from src.tasks.BaseOmjTask import BaseOmjTask


class DelegationTask(BaseOmjTask):
    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
式神委派日常：先收取已完成的委派（「完成」→ 确认弹窗 → 「顺利/达成」结算关闭），再按配置
勾选的委派任务（鸟之羽/寻找耳环/猫老大/接送弥助/奇怪的痕迹/弥助的画/以鱼为礼）逐个派团。
## 要点
- 收尾点 OCR 命中的「完成」按钮 + 最多 6 轮防死循环。
- 派团流程：点任务 → 「召回」在=未完成跳过；「跳过」动画 → 仍派团后上滑；正常 → 一键选择 → 出发。
  派团链任一最终环节失败即结束任务（失败即败），绝不静默跳过后报成功。
- 未配置任何委派 → 直接完成（只收不派）。
## 待实测（NEEDS LIVE）
委派面板内部触点未实测：「召回/返回/跳过」判定框、确认弹窗「完成」、「顺利/达成」结算、
「式神委派」面板入口、「一键|选择」、「出发」各框均为通用版式推断；「完成」按钮正判需
点任务主链与标题/任务列已验证。"""
    FLOW_CHART = [
        ("start", "启动：日常-式神委派"),
        ("step", "进探索 → 底栏「式神委派」入口（模板优先，OCR 兜底）"),
        ("title", "收取已完成的委派 Finish_delegation"),
        ("step", "上滑到委派列表顶部"),
        ("loop", "逐个收取（最多 6 轮）", [
            ("step", "点 OCR 命中的「完成」按钮", "点命中位置而非固定坐标"),
            ("step", "等确认弹窗「完成」（pre_action 点领取位）→ 点「顺利/达成」关结算"),
            ("dec", "回到式神委派页?", [
                ("否", [
                    ("step", "警告「没有回到式神委派」→ return False"),
                ]),
                ("是", [
                    ("step", "继续收下一个"),
                ]),
            ]),
        ]),
        ("title", "派出新委派 Delegation_select"),
        ("step", "按配置收集已启用的委派名 → 正则一键匹配可见任务"),
        ("dec", "有启用的委派?", [
            ("无", [
                ("step", "只收不派，直接完成"),
            ]),
            ("有", [
                ("loop", "逐个点击匹配到的委派", [
                    ("step", "点任务 → 「召回」在 = 未完成，跳过"),
                    ("dec", "「跳过」动画出现?", [
                        ("是", [
                            ("step", "重新进委派 → 上滑刷新"),
                        ]),
                        ("否", [
                            ("step", "委派面板：一键选择 → 出发 → 回式神委派页"),
                        ]),
                    ]),
                ]),
            ]),
        ]),
        ("step", "Home_Button → in_home_and_back"),
        ("end", "结束"),
    ]

    # 配置项 → 游戏内中文翻译
    DELEGATION_MAP = {
        "Bird Feather": "鸟之羽",
        "Find Earring": "寻找|耳环",
        "Cat Boss": "猫|老大",
        "Miyoshino": "接|送弥助",
        "Strange Trace": "奇怪的|痕迹",
        "Miyoshino Painting": "弥助的|画",
        "Fish":"以鱼|为礼"
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-式神委派"
        self.default_config.update({
            "Bird Feather": False,
            "Find Earring": False,
            "Cat Boss": False,
            "Miyoshino": False,
            "Strange Trace": False,
            "Miyoshino Painting": False,
            "Fish":False ,
        })
        self.config_description.update({
            "Bird Feather": "委派「鸟之羽」：50体力→大蛇的逆鳞×20",
            "Find Earring": "委派「寻找耳环」：300体力→金币×28万",
            "Cat Boss": "委派「猫老大」：300体力→四星白蛋",
            "Miyoshino": "委派「接送弥助」：100体力→三星结界卡",
            "Strange Trace": "委派「奇怪的痕迹」：100体力→金币×9.8万",
            "Miyoshino Painting": "委派「弥助的画」：300体力→六星变异卡",
            "Fish": "委派「以鱼为礼」：四星结界卡",
        })

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        try:
            self.in_home_and_back()
            if not self.Delegation_page():
                self.log_warning("进入式神委派页面失败")
                return False
            if not self.Finish_delegation():
                self.log_warning("收取已完成委派失败")
                return False
            if not self.Delegation_select():
                self.log_warning("派出新委派失败")
                return False
            if self.wait_click_feature('Home_Button', box=self.B('Home_Button'), time_out=3,threshold=0.8):
                self.log_info('点击 Home_Button')
            if not self.in_home_and_back():
                self.log_warning("Back_Home 失败")
                return False
            return True
        finally:
            self.log_summary(t0, "委派小结")


    def Delegation_page(self):
        """导航到式神委派页面（点击被吞补点一次，以页面标题确认到达）"""
        if not self.into_explore():
            self.log_warning("未进入探索地图")
            return False
        self.info_set("步骤", "进入探索页面")

        def click_delegation():
            if self.wait_click_feature('Exploration_Delegation', threshold=0.7, box=self.B('bottom'),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
                self.log_info("探索 Delegation")
            elif self.ocr_and_click('委派', box=self.box_of_screen(0.3293, 0.8708, 0.407, 0.9833)):
                self.log_info("已点击「委派」入口")
            else:
                self.log_warning("找不到式神委派入口")

        if self.click_entry_confirm(
                click_delegation,
                lambda: self.ocr(match='式神委派', box=self.box_of_screen(0.025, 0, 0.25, 0.17)),
                window=6):
            self.info_set("步骤", "进入式神委派")
            return True
        self.log_warning("未进入式神委派页面")
        return False
    def Delegation_select(self):
        """根据用户配置，在委派列表中识别并点击已启用的委派任务。"""
        self.log_info('进入委派任务')
        self._swipe(0.85, 0.80, 0.85, 0.30, 0.5)
        self.sleep(1)

        # 收集已启用任务的翻译名
        enabled = [(k, t) for k, t in self.DELEGATION_MAP.items() if self.config.get(k, False)]
        if not enabled:
            self.log_info('没有启用的委派任务')
            return True

        # 正则一键匹配（括号分组，防止不同任务的|互相干扰）
        pattern = '|'.join(f"({t})" for _, t in enabled)
        results = self.ocr(match=re.compile(pattern), box=self.B("Delegation"))
        if not results:
            self.log_info('检测到 0 个可见任务')
            return True

        self.log_info(f"检测到 {len(results)} 个可见任务: {[r.name for r in results]}")

        for r in results:
            translation = r.name
            # 直接点 OCR 命中框：同框二次 OCR 会因逐帧抖动漏检（原实现漏检即静默跳过）
            self.click_box(r, after_sleep=1)
            self.log_info(f'点击委派任务: {translation}')
            self.info_set("委派", f"已点击 {translation}")
            if self.wait_ocr(match=re.compile("召回"), box=self.box_of_screen(0.73, 0.35, 0.93, 0.53),
                             threshold=0.8, time_out=3, raise_if_not_found=False):
                self.log_info('找到还未完成的任务')
                if self.wait_click_ocr(match=re.compile("返回"),
                                        time_out=3,
                                        box=self.box_of_screen(0.73, 0.35, 0.93, 0.7)):
                    self.log_info("返回")
                else:
                    self.click_relative(0.78, 0.62)
            elif self.wait_click_ocr(match=re.compile("跳过"),
                                    time_out=3,
                                    box=self.box_of_screen(0.5, 0.7, 0.61, 0.79)):
                # 跳过动画后仍需完成派团（委派入口→一键选择→出发）；失败即败
                if not self.Delegation():
                    return False
                self._swipe(0.85, 0.80, 0.85, 0.30, 0.5)
            elif self.Delegation():
                self.log_info("没有跳过")
            else:
                self.snapshot('委派-点任务后无预期响应')
                return False
        return True

    def Finish_delegation(self):
        def click():
            for _ in range(3):
                # after_sleep=0 保旧节奏（click_rect_random 默认 1s 会把三点连击拖慢约 3 倍），
                # 节奏由下方 sleep(random.uniform) 给出
                self.click_rect_random((0.44, 0.88, 0.50, 0.94), after_sleep=0)
                self.sleep(random.uniform(0.4, 0.7))
        if self.wait_ocr(match=re.compile("式神|委派"),
                         box=self.box_of_screen(0, 0, 0.24, 0.1), time_out=6):  # 标题「式神委派」右缘至~0.23，旧值0.17切掉「委派」
            self.log_info("回到式神委派页面")
        self.log_info('检查是否有已完成的委派')
        self._swipe(0.85, 0.80, 0.85, 0.30, 0.5)
        self.sleep(1)
        # 直接点 OCR 命中的「完成」按钮（固定坐标只对第一行有效），轮数上限防死循环
        rounds = 0
        while self.wait_click_ocr(match=re.compile("完成"), time_out=1,
                                  box=self.B("Delegation")):
            rounds += 1
            if rounds > 6:
                self.log_warning("完成委派收尾超过 6 轮，放弃")
                return False
            self.sleep(0.5)
            self.wait_until(condition=lambda:self.wait_click_ocr(match=re.compile("完成"),time_out=1,
                                                                 box=self.box_of_screen(0.73, 0.35, 0.93, 0.53)),
                                            time_out=20, pre_action= click, settle_time=0
                                            , raise_if_not_found=False)

            if not self.ocr_and_click(['顺利', "达成"], 1,
                                        box=self.box_of_screen(0.26, 0.05, 0.8, 0.29), raise_if_not_found=False):
                self.snapshot('委派-未找到顺利达成结算')
                self.log_warning("找不到「顺利/达成」结算")
            if not self.wait_ocr(match=re.compile("式神|委派"),time_out=6,
                                 box=self.box_of_screen(0, 0, 0.24, 0.1),  # 与 :182/:227 同页判定统一框，完整罩住「式神委派」
                                 raise_if_not_found=False):
                self.log_warning("没有回到式神委派")
                return False
        self.log_info('没有待完成')
        return True

    def Delegation(self):
        """委派面板派团：委派入口 → 一键选择 → 出发 → 回式神委派页。入口/一键缺失
        只告警续试（可能已在面板内），最终以「出发」+回页判定成败；任一最终环节
        失败返回 False 并留证（调用方失败即败），绝不静默假成功。"""
        if not self.wait_click_ocr(match=re.compile("委派|式神"),
                               time_out=3,
                               box=self.box_of_screen(0.73, 0.35, 0.93, 0.53),
                               raise_if_not_found=False):
            self.log_warning('找不到式神委派入口（可能已在面板内），继续后续步骤')
        if not self.wait_click_ocr(match=re.compile("一键|选择"),
                               time_out=3,
                               box=self.box_of_screen(0.85, 0.59, 0.98, 0.88),
                               raise_if_not_found=False):
            self.log_warning('找不到一键选择（可能已选好式神），继续后续步骤')
        if self.wait_click_ocr(match=re.compile("出发"),
                               time_out=3,
                               box=self.box_of_screen(0.85, 0.59, 0.98, 0.88),
                               raise_if_not_found=False):
            self.log_info('已点击出发')
            if self.wait_ocr(match=re.compile("式神|委派"),
                             box=self.box_of_screen(0, 0, 0.24, 0.1),
                             raise_if_not_found=False, time_out=6):
                self.log_info("回到式神委派页面")
                return True
            self.snapshot('委派-出发后未回委派页')
            self.log_warning('出发后未回到式神委派页')
            return False
        self.snapshot('委派-派团面板未完成')
        self.log_warning('找不到出发按钮')
        return False
