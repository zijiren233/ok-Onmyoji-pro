import re
import time
from src.tasks.BaseOmjTask import BaseOmjTask


class UtilizeTask(BaseOmjTask):
    README = """## 任务说明
挂卡和寄养可以分别开启。同时开启时，先处理自己的结界卡，再为式神寻找寄养位置。
- 挂卡时先收取奖励。当前卡还有剩余时间就继续使用，到期后按「放卡规则」选择卡种。
- 寄养按配置的顺序查找好友和跨区结界，每个页签最多查找四次。同一屏有多张符合条件的卡时，先按卡种优先级选择，同卡种优先选六星。"""
    FLOW_CHART = [
        ("start", "进入阴阳寮结界"),
        ("dec", "已开启结界挂卡？", [
            ("是", [
                ("step", "收取挂卡奖励，查看卡片剩余时间"),
                ("step", "在用的卡继续保留，到期后按配置续挂"),
                ("step", "关闭卡片面板，回到结界"),
            ]),
            ("否", [
                ("step", "跳过挂卡"),
            ]),
        ]),
        ("dec", "已开启式神寄养？", [
            ("是", [
                ("step", "进入式神育成，查看寄养位置"),
                ("step", "按设置的顺序查找好友及跨区结界"),
                ("dec", "找到符合条件的卡？", [
                    ("是", [("step", "进入目标结界，放置式神并确认")]),
                    ("否", [("step", "结束本次寄养")]),
                ]),
            ]),
            ("否", [
                ("step", "跳过寄养"),
            ]),
        ]),
        ("end", "返回庭院"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-寄养"

        self.default_config.update({
            "KekkaiActivation": False,
            "KekkaiUtilize": False,
            "Card Rule": "太鼓",
            "UtilizeConfig": "好友优先",
            "UtilizeRule": "太鼓优先",
            "UtilizeTarget":"只检测太鼓",
        })
        self.config_description.update({
            "KekkaiActivation": "结界挂卡段：收取自己结界卡的挂卡奖励，卡已用完时按「放卡规则」续挂同类型卡",
            "KekkaiUtilize": "结界蹭卡（寄养）段：把式神寄养到好友/跨区的目标结界卡（最多 4 次查找含下拉刷新）",
            "Card Rule": "自己的结界卡到期后续挂的卡种。",
            "UtilizeConfig": "优先搜索好友寄养还是跨区寄养。",
            "UtilizeRule": "优先选择哪一种结界卡。",
            "UtilizeTarget": "搜索时检测哪些结界卡。",
        })
        self.config_type.update({
            "KekkaiActivation": {"sub_configs": {True: ["Card Rule"]}},
            "KekkaiUtilize": {"sub_configs": {True: ["UtilizeConfig", "UtilizeTarget"]}},
            "UtilizeConfig": {
                "type": "drop_down",
                "options": ["好友优先", "跨区优先"],
            },
            "UtilizeRule": {
                "type": "drop_down",
                "options": ["斗鱼优先", "太鼓优先"],
            },
            "UtilizeTarget": {
                "type": "drop_down",
                "options": ["都检测", "只检测斗鱼", "只检测太鼓"],
                "sub_configs": {"都检测": ["UtilizeRule"]},
            },
            "Card Rule": {
                "type": "drop_down",
                "options": ["太鼓", "斗鱼"],
            },
        })

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        try:
            if not (self.config.get("KekkaiActivation") or self.config.get("KekkaiUtilize")):
                return True
            if not self.in_home_and_back():
                self.log_warning("回主页失败")
                return False
            if not self.Utilize_page():
                self.log_warning("进入结界页失败")
                return False
            if self.config.get("KekkaiActivation"):
                if not self.KekkaiActivation():
                    return False

            if self.config.get("KekkaiUtilize"):
                if not self.KekkaiUtilize():
                    return False
            return self.Back_Home()
        finally:
            self.log_summary(t0, "结界小结")

    def Utilize_page(self):
        if not self.wait_click_feature('YinYang_Lodge', threshold=0.7,
                                        box=self.B('YinYang_Lodge'),
                                        raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_warning("找不到阴阳寮入口")

        if not self.wait_click_feature('Utilize_Kekkai', threshold=0.7,
                                        box=self.box_of_screen(0.82, 0.84, 0.9, 0.99),
                                        raise_if_not_found=False, time_out=6, after_sleep=1):
            if not self.ocr_and_click('结界', box=self.box_of_screen(0.66, 0.84, 1, 1), time_out=6):
                self.log_warning("找不到结界入口")
                return False
        self.info_set("步骤", "进入结界")
        self.sleep(1)
        return True

    def KekkaiActivation(self):
        if not self.wait_feature('Kekkai_Activation', threshold=0.7,
                                        box=self.box_of_screen(0.67, 0.36, 0.75, 0.59),
                                        raise_if_not_found=False, time_out=6):
            self.log_warning("找不到结界卡入口")
            return False
        self.log_info("进入结界")
        self.sleep(0.5)
        self.click_relative(0.72, 0.27)
        self.log_info("收取奖励")
        # 收取可能弹出「获得奖励」卷轴，不关会盖住下一步的结界卡入口
        self.dismiss_reward_scroll(time_out=3)
        if not self.wait_click_feature('Kekkai_Activation', threshold=0.7,
                                       box=self.box_of_screen(0.67, 0.36, 0.75, 0.59),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_warning("未打开结界卡面板")
            return False
        if not self.wait_ocr(match=re.compile("[结結]界卡"), time_out=6,
                             box=self.box_of_screen(0.45, 0.05, 0.56, 0.13), raise_if_not_found=False):
            self.log_warning("没有进入挂卡页面")
            return False
        timer = re.compile(r'\d{2}:\d{2}:\d{2}')
        timer_box = self.box_of_screen(0.52, 0.33, 0.82, 0.50)
        if remaining := self.wait_ocr(match=timer, box=timer_box, time_out=3, raise_if_not_found=False):
            self.log_info(f"结界卡剩余时间：{remaining[0].name}")
        elif not self._activate_new_card(timer, timer_box):
            return False
        if not self.wait_click_feature('Cancel_Old', threshold=0.7,
                                       box=self.box_of_screen(0.88, 0.08, 1.0, 0.24),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_warning("未能关闭结界卡面板")
            return False
        return True

    def _activate_new_card(self, timer, timer_box):
        # 右盘仍有「卸下」时不能仅凭倒计时漏识去换卡。
        if self.ocr(match='卸下', box=self.box_of_screen(0.66, 0.83, 0.79, 0.94)):
            self.log_warning("结界卡仍在右盘，未识别到剩余时间，已保留当前卡")
            return False
        filters = self.box_of_screen(0.13, 0.12, 0.42, 0.22)
        self.wait_click_ocr(match=re.compile("升序"), box=filters, time_out=2, raise_if_not_found=False)
        if not self.ocr_and_click('全部', box=filters, time_out=2):
            self.log_warning("未能打开结界卡筛选")
            return False
        if not self.ocr_and_click(self.config["Card Rule"], box=self.box_of_screen(0.28, 0.21, 0.41, 0.61),
                                  time_out=3):
            self.log_warning("找不到指定的结界卡类型")
            return False
        self.click_relative(0.26, 0.32, after_sleep=1)
        if not self.ocr(match=timer, box=timer_box):
            if self.ocr(match="结界寄养", box=self.box_of_screen(0.40, 0.79, 0.70, 0.90)):
                self.click_relative(0.84, 0.84, after_sleep=1)
                self.ocr_and_click(['确定', '确认'], box=self.box_of_screen(0.51, 0.53, 0.67, 0.67), time_out=6)
            if not self.wait_ocr(match=timer, box=timer_box, time_out=6, raise_if_not_found=False):
                self.log_warning("未检测到新卡倒计时，无法确认续挂")
                return False
        return True

    def KekkaiUtilize(self):
        if not self.wait_click_feature('Kekkai_Utilize', threshold=0.7,
                                       box=self.box_of_screen(0.43, 0.36, 0.53, 0.6),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
            # 该模板 0.766 余量紧（动态达摩/花瓣遮挡旗帜会掉下阈值），OCR「式神育」兜底
            if not self.ocr_and_click(['式神育'], box=self.box_of_screen(0.43, 0.36, 0.53, 0.6), time_out=3):
                self.log_warning("没有进入寄养")
                return False


        if text := self.ocr_and_click(['智能','放入'],2,
                                  box=self.box_of_screen(0.89, 0.69, 0.94, 0.78), time_out=3):
            self.sleep(1)
            self.log_info("式神经验已满 切换式神")
            self.log_info(f"OCR: {text}")
        if self.wait_click_feature('Utilize_Select', threshold=0.8,
                                    box=self.box_of_screen(0.87, 0.04, 0.98, 0.24),
                                    raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_info("找到Utilize_Select")
        else:
            self.log_info("未找到式神放置入口（可能寄养未开放），返回")
            self.sleep(1)
            self.click_rect_random((0.02, 0.04, 0.05, 0.09))
            return True

        tabs = ['好友', '跨区'] if self.config.get("UtilizeConfig", "好友优先") == "好友优先" else ['跨区', '好友']
        priority = self.config.get("UtilizeRule", "太鼓优先")
        detect = self.config.get("UtilizeTarget", "都检测")
        fish = ['Douyu_6', 'Douyu']
        drum = ['Shop_Kaiko_6', 'Shop_Kaiko']
        if detect == "只检测斗鱼":
            features = fish
        elif detect == "只检测太鼓":
            features = drum
        else:
            features = fish + drum if priority == "斗鱼优先" else drum + fish
        feature_priority = {name: index for index, name in enumerate(features)}

        searched_both = True
        for tab in tabs:
            if not self.ocr_and_click(tab, box=self.box_of_screen(0.17, 0.15, 0.35, 0.22)):
                searched_both = False
                self.log_warning(f"找不到「{tab}」页签，尝试下一个")
                continue

            for attempt in range(4):
                self.sleep(1)
                matches = self.find_feature(features, threshold=0.8, box=self.B('DKekkaiUtilize_Box'))
                if matches:
                    break
                if attempt < 3:
                    self._swipe(0.45, 0.82, 0.45, 0.24, 1)

            if not matches:
                self.log_info(f"「{tab}」页签没有符合条件的结界卡")
                continue
            best = min(matches, key=lambda match: feature_priority.get(match.name, len(features)))
            self.click(best, after_sleep=1)
            if not self.ocr_and_click(['进入', '结界'], box=self.box_of_screen(0.61, 0.74, 0.76, 0.82)):
                self.log_warning("找不到进入结界的按钮")
                return False
            if not self.wait_ocr(match=re.compile('式神'), box=self.box_of_screen(0, 0, 0.2, 0.2),
                                 time_out=6, raise_if_not_found=False):
                self.log_warning("未进入寄养页面")
                return False
            self.sleep(2)
            self.click_relative(0.16, 0.8)
            if not self.ocr_and_click('确定', 1, box=self.box_of_screen(0.51, 0.7, 0.64, 0.81)):
                self.log_warning("未能确认寄养")
                return False
            self.log_info("已确认寄养")
            self.click_relative(0.04, 0.07, after_sleep=0.5)
            if not self.wait_click_feature('Back', threshold=0.7,
                                           box=self.B('Home_Button'),
                                           raise_if_not_found=False, time_out=6, after_sleep=1):
                self.log_warning("找不到返回结界的按钮")
            return True
        return searched_both
