import random
import re
import time

from src.task_settings import order_settings
from src.tasks.BaseBattleTask import BaseBattleTask


class UberBossTask(BaseBattleTask):
    COUNT_DRIVEN = False   # 按活动票数驱动，隐藏基类中的「挑战时限」配置项
    README = """## 任务说明
按一星到六星的顺序填写持有票数，并设置挑战星级上限。任务使用当前阵容，只挑战一至四星。

优先挑战三星、二星、一星。体力读数达到 90 或低星无可选目标时，有四星票且星级上限允许就转打四星。读数降至 50 或四星票用完时重新选择。

超鬼王活动页面仍待实机验证。找不到活动入口或读不到体力时，任务会停止。"""
    FLOW_CHART = [
        ("start", "启动：活动-战斗-超鬼王"),
        ("step", "回主页 → 解析配置", "等级上限；鬼王票数 6 项（缺失按 0）"),
        ("step", "进入超鬼王页面，读取当前体力"),
        ("loop", "按票数与体力选择鬼王", [
            ("dec", "体力 ≥ 90?", [
                ("是", [
                    ("note", "进入恢复模式：专打四星回体力；体力 ≤50 / 四星票尽 / 等级 <4 → 退出恢复"),
                ]),
                ("否", [
                    ("note", "消耗模式：优先 3星(≈5体) → 2星(≈7体) → 1星(≈9体)，票足且不超 90 才选；低星都不满足 → 切四星恢复体力"),
                ]),
            ]),
            ("dec", "选到鬼王?", [
                ("否", [
                    ("step", "当前没有满足条件的鬼王 → 结束"),
                ]),
                ("是", [
                    ("step", "点「全部|队列」→ 选对应星级鬼王 → 立即召唤"),
                    ("step", "点「挑战」→ 等胜利横幅（战斗耗时上限）", "没确认成功 → 结束"),
                    ("step", "结算点击（两次保险）→ 该星票数 -1"),
                    ("step", "重新识别体力 → 下一轮"),
                ]),
            ]),
        ]),
        ("end", "结束"),
    ]
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "活动-战斗-超鬼王"
        self.description = "按持有票数和体力选择一至四星鬼王，使用当前阵容挑战。"
        self.default_config.update({
            "Ap Tickets": [0, 0, 0, 0, 0, 0],
            "Level": 4,
            "Preset Enable": False,
        })
        self.config_type.update({
            "Level": {"min": 1, "max": 4},
            "Preset Enable": {"hidden": True},
        })
        self.config_type["翻页上限"]["hidden"] = True
        self.config_description.update({
            "Ap Tickets": "当前持有的鬼王票数量，按一星到六星依次填写 6 个数字，缺失的星级填 0（5/6 星暂不支持自动挑战，填了也不会消耗）",
            "Level": "自动打 1~N 星的鬼王（含 N 星；5/6 星暂不支持自动挑战）",
            "Preset Enable": "超鬼王使用当前阵容。",
        })
        # 超鬼王由票数存量与星级驱动：次数、时限、绿标都不适用；面板换队未接入，队伍名/分组名先不上界面
        self._drop_config_keys("AttackNumber", "Time Limit", "Team Name", "Group Name", "Green Enable")
        # 显示顺序：星级上限 → 各星持票数 → 战斗参数 → 拟人留证
        order_settings(self.default_config,
                       "Level", "Ap Tickets",
                       "BattleTime",
                       "Humanize Enable", "Humanize Min", "Humanize Max", "Evidence Shots",
                       "翻页上限", "Preset Enable")
        self.ap = 0
        self.one = 0
        self.two = 0
        self.three = 0
        self.four = 0
        self.level = 0
        self.battle_mode = "consume"
    def run(self):
        self._humanize_reset()
        t0 = time.time()
        try:
            self.in_home_and_back()
            self.level = min(4, int(self.config["Level"]))
            # 一~六星各自的票数；个别项非法或缺失按 0 兜底
            tickets = []
            for v in (self.config.get("Ap Tickets") or [])[:6]:
                try:
                    tickets.append(max(0, int(v)))
                except (TypeError, ValueError):
                    tickets.append(0)
            tickets += [0] * (6 - len(tickets))
            # 五/六星暂不支持自动挑战（见 Level 描述），票数只取前四档
            self.one, self.two, self.three, self.four = tickets[:4]
            self.battle_mode = "consume"
            if not self.page():
                self.log_warning("进入超鬼王页面失败")
                return False
            if not self.battle():
                return False
            return True
        finally:
            self.log_summary(t0, "超鬼王小结")

    def get_ap(self):
        if self.wait_ocr(match=re.compile("祸主|降临"),
                         time_out=6,
                         box=self.box_of_screen(0.08, 0.01, 0.25, 0.12),
                         raise_if_not_found=False):
            self.log_info("超鬼王页面")
        else:
            return False

        text = self.wait_ocr(threshold=0.8, box=self.box_of_screen(0.84, 0.01, 0.97, 0.1),
                             time_out=6, raise_if_not_found=False)
        ap = self._first_int(text[0].name) if text else None
        if ap is None:
            return False
        self.ap = ap
        self.log_info(f"当前体力值为：{ap}")
        return True

    def page(self):
        self.click_rect_random((0.35, 0.35, 0.38, 0.4))
        if self.wait_ocr(match=re.compile("祸主|降临|鬼王"),
                         time_out=8,
                         box=self.box_of_screen(0.68, 0.04, 0.81, 0.41),
                         raise_if_not_found=False):
            self.sleep(2)
            self.click_rect_random((0.69, 0.06, 0.8, 0.38))
        return self.get_ap()

    def select_boss(self):
        # 进入恢复模式
        if self.battle_mode == "consume" and self.ap >= 90:
            self.battle_mode = "recover"
            self.log_info("体力消耗达到90，进入恢复模式")

        # 恢复模式退出条件
        if self.battle_mode == "recover":
            if self.ap <= 50 or self.four <= 0 or self.level < 4:
                self.battle_mode = "consume"
                self.log_info("体力恢复到阈值或四星票数耗尽，退出恢复模式")

        # 恢复模式：优先打四星（进入条件 ap>=90，退出条件 ap<=50——中间区间一律可打，
        # 原上界 ap<=90 与进入条件自相矛盾：打四星回体后 ap>90 会被误判无可打目标提前收工）
        if self.battle_mode == "recover":
            if self.four > 0:
                return 4

            return None

        # 消耗模式：优先三星、二星、一星
        costs = {3: 5, 2: 7, 1: 9}
        tickets = {
            3: self.three,
            2: self.two,
            1: self.one
        }

        for star in (3, 2, 1):
            if (
                    self.level >= star
                    and tickets[star] > 0
                    and self.ap >= costs[star]
                    and self.ap + costs[star] <= 90
            ):
                return star

        # 低星无法继续挑战，切换四星
        if self.level >= 4 and self.four > 0 and self.ap <= 90:
            self.battle_mode = "recover"
            self.log_info("低星暂时无法挑战，切换四星恢复体力")
            return 4

        return None

    def fight_boss(self, star):
        boss_features = {
            1: "Boss_One",
            2: "Boss_Two",
            3: "Boss_Three",
            4: "Boss_Four",
        }

        ticket_attrs = {
            1: "one",
            2: "two",
            3: "three",
            4: "four",
        }

        if star not in boss_features:
            return False

        attr = ticket_attrs[star]

        # 判断是否还有票
        if getattr(self, attr) <= 0:
            self.log_info(f"{star}星鬼王票数不足")
            return False
        if self.wait_ocr(match=re.compile("召唤|鬼王"),
                         time_out=15,
                         box=self.box_of_screen(0.87, 0.79, 0.98, 0.96),
                         raise_if_not_found=False):
            self.sleep(2)
            self.log_info("已识别到鬼王召唤入口，准备选择鬼王")
        if self.wait_click_ocr(match=re.compile("全部|队列"),
                               time_out=3,
                               box=self.box_of_screen(0.85, 0.68, 0.99, 0.75),
                               raise_if_not_found=False):
            self.log_info("点击鬼王选择")
        else:
            self.log_info("没有寻找到鬼王选择")

        # 1. 选择鬼王
        if self.wait_click_feature(
                boss_features[star],
                time_out=6,
                threshold=0.90,
                box=self.box_of_screen(0.25, 0.37, 0.76, 0.62),
                raise_if_not_found=False
        ):
            self.log_info(f"寻找到对应{star}星鬼王")
        else:
            self.log_info(f"未找到对应{star}星鬼王")
            return False
        self.sleep(1)

        # 2. 立即召唤
        self.click_rect_random((0.45, 0.63, 0.55, 0.68))

        # 3. 等待挑战界面
        if not self.wait_click_ocr(
                match=re.compile("挑战"),
                time_out=3,
                box=self.box_of_screen(0.87, 0.79, 0.98, 0.96),
                raise_if_not_found=False
        ):
            self.log_info("未进入挑战界面")
            return False

        self.sleep(2)
        self.log_info(f"开始挑战{star}星鬼王")

        success_box = self.box_of_screen(0.29, 0.06, 0.47, 0.34)

        def result_or_stamina():
            if self._stamina_recent():
                return 'stamina'
            if self.find_one("Battle_Success", threshold=0.8, box=success_box):
                return 'won'

        result = self.wait_until(result_or_stamina, time_out=self.BattleTime, settle_time=0,
                                 raise_if_not_found=False, post_action=lambda: self.sleep(0.3))
        if result != 'won':
            self.log_info(f"{star}星鬼王战斗未确认成功")
            return False
        self.sleep(2)
        self.click_rect_random((0.35, 0.16, 0.42, 0.27))

        self.sleep(1)

        # 5. 再次尝试点击战斗成功界面
        if self.wait_feature(
                "Battle_Success",
                time_out=3,
                threshold=0.8,
                box=self.box_of_screen(0.29, 0.06, 0.47, 0.34),
                raise_if_not_found=False,
                post_action=lambda: self.sleep(0.3)
        ):
            self.click_rect_random((0.35, 0.16, 0.42, 0.27))
            self.log_info("第一次没点到")
        else:
            self.log_info("第一次点到")

        # 6. 更新剩余票数
        remaining = getattr(self, attr) - 1
        setattr(self, attr, remaining)

        self.log_info(f"{star}星鬼王战斗结束，剩余票数：{remaining}")

        # 7. 重新识别体力
        self.sleep(random.uniform(3.5, 5.5))
        for _ in range(3):
            if self.get_ap():
                return True
        self.log_warning("战斗已完成，连续三次未读到体力，结束挑战", notify=True)
        self.snapshot('超鬼王-体力识别失败')
        return False

    def battle(self):
        # 退出条件：select_boss 返回 None（票数耗尽或无满足条件的星级）或单场战斗失败
        while True:
            if self._stamina_recent():
                # 召唤后体力不足弹窗已被门禁关闭；一~三星需体力、体力耗尽即收工
                # （恢复模式打四星不耗体力不会置标记，不受影响）
                return self._stamina_quit("超鬼王")
            star = self.select_boss()

            if star is None:
                self.log_info("当前没有满足条件的鬼王")
                return True

            if not self.fight_boss(star):
                if self._stamina_recent():
                    return self._stamina_quit("超鬼王")
                self.log_info(f"{star}星鬼王战斗失败")
                return False

