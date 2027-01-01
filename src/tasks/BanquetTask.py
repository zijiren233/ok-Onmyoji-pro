"""阴阳寮宴会：进寮看宴会在不在进行，勾选了代开就先到寮神社的「阴阳寮宴会」卡里点开启。
宴会在寮内进行，进去把式神轮换设好（挂卡 → 轮换 → 一键放入 → 确定）后挂着，等左上「宴会进度」走到满。"""
import re
import time

from ok import TaskDisabledException

from src.tasks.BaseOmjTask import BaseOmjTask


class BanquetTask(BaseOmjTask):
    README = """## 任务说明
阴阳寮宴会每周最多开两次，开席后持续约 15 分钟，寮成员带着式神进寮赴宴领经验。
任务先进入阴阳寮看左上角有没有「宴会进度」：有说明宴会在进行，直接赴宴；没有时，只有勾选了
《开启宴会》才会去开——从寮神社的「阴阳寮宴会」卡进料理页点「开启」并确认。开启需要会长或副会长身份，
料理也要已筹备完成、本周次数没用完；寮里同时还有别的集体活动（狭间、退治、道馆等）时游戏会提示
「同一时间只能开启一个阴阳寮集体活动」，任务记下原因、点「取消」收场，按未完成结束。
## 赴宴
- 赴宴先把轮换设好：点寮内左侧任意一张挂卡 →「轮换」→「一键放入」→「确定」→ 点左上返回寮首页。
  退出挂卡界面后式神开始自动轮换，之后挂着就行，任务每隔一会儿读一次「宴会进度」。
- 「宴会进度」满了（10/10）就结束、回庭院。答题和燃放烟花都不做。
- 没勾选《开启宴会》而寮里没有宴会时，按无事可做收尾。"""
    FLOW_CHART = [
        ("start", "启动：日常-寮内-宴会"),
        ("step", "庭院点「阴阳寮」进寮首页"),
        ("dec", "左上角有「宴会进度」（宴会在进行）?", [
            ("有", [("note", "直接赴宴")]),
            ("没有", [
                ("dec", "勾选了《开启宴会》?", [
                    ("没勾", [("end", "寮里没有宴会，收工回庭院")]),
                    ("勾了", [
                        ("step", "寮神社排期板点「阴阳寮宴会」卡进料理页", "寮首页有入口横幅就先点横幅"),
                        ("dec", "料理已筹备完成、本周次数没用完?", [
                            ("没有", [("end", "记下原因，回寮首页，按未完成结束")]),
                            ("有", [
                                ("step", "点「开启」，确认弹窗点「确定」"),
                                ("dec", "弹窗关掉了?", [
                                    ("没有", [("step", "被「同一时间只能开启一个阴阳寮集体活动」挡住：点「取消」"),
                                              ("end", "写明原因，回寮首页，按未完成结束")]),
                                    ("关了", [("step", "回寮首页，等到左上出现「宴会进度」")]),
                                ]),
                            ]),
                        ]),
                    ]),
                ]),
            ]),
        ]),
        ("step", "点左侧任意一张挂卡 →「轮换」→「一键放入」→「确定」→ 左上返回", "退出挂卡界面后式神自动轮换"),
        ("loop", "每隔一会儿读一次「宴会进度」", [
            ("dec", "进度满了（10/10）?", [
                ("满", [("step", "赴宴结束")]),
                ("没满", [("step", "继续挂着", "读不到进度而人还在寮首页：宴会已经结束，同样收尾")]),
            ]),
        ]),
        ("step", "返回主页"),
        ("end", "结束"),
    ]

    BANQUET_WAIT = 16 * 60    # 宴会开席约 15 分钟，挂机等进度走满的兜底上限
    POLL_SECS = 10            # 挂机时读「宴会进度」的间隔
    PROGRESS_WAIT = 3         # 刚进寮首页时等左上角「宴会进度」画出来
    OPEN_SETTLE_WAIT = 20     # 开启成功后回寮首页，等「宴会进度」出来的时间

    # ---- 寮首页 ----
    HALL_BAR_BOX = (0.895, 0.925, 0.985, 0.995)     # 底栏「寮信息」：在寮首页的判据（挂卡、轮换面板盖住底栏时读不到）
    HALL_TITLE_BOX = (0.35, 0.012, 0.60, 0.098)     # 顶上的标题「阴阳寮」：底栏被横幅、卷轴盖住时的第二个判据。
                                                    # 旧右界 0.52 会切掉居中偏右的匾额字（196 帧实测同类匾额字
                                                    # x0.463-0.582），放宽到 0.60；全匹配 ^阴阳寮$ 不怕多进背景
    PROGRESS_BOX = (0.0, 0.108, 0.115, 0.160)       # 宴会中左上角的「宴会进度:5/10」
    PROGRESS_RE = re.compile(r'宴会进度[:：]?\s*(\d{1,2})\s*[/／]\s*(\d{1,2})')
    BACK_BOX = (0.015, 0.015, 0.065, 0.105)         # 各页左上角的返回箭头；寮首页自己也有一个，点了会退出寮
    SLOT_POINTS = ((0.048, 0.275), (0.048, 0.445), (0.048, 0.617))   # 宴会中寮内左侧的三张挂卡
    ROTATE_BOX = (0.775, 0.23, 0.82, 0.34)          # 挂卡面板右上的「轮换」木牌
    SWAP_TITLE_BOX = (0.41, 0.06, 0.60, 0.14)       # 「宴会式神轮换」面板标题
    FILL_BOX = (0.57, 0.565, 0.64, 0.615)           # 面板的「一键放入」（首字时有时无，只认「放入」）
    SWAP_OK_POINT = (0.859, 0.611)                  # 面板右侧的大「确定」：毛笔字，「定」认不出，按位置点

    # ---- 寮神社排期卡与宴会料理页 ----
    CARD_BOX = (0.64, 0.20, 0.93, 0.52)             # 排期板第一行最右的「阴阳寮宴会」卡
    CARD_RE = re.compile('阴阳寮宴会')
    PAGE_TITLE_BOX = (0.41, 0.005, 0.56, 0.095)     # 料理页顶上的「宴会料理」
    BUBBLE_BOX = (0.44, 0.32, 0.78, 0.44)           # 右侧师傅的话：「全部料理已经完成，可随时开启宴会」
    READY_RE = re.compile(r'全部料理已经完成|可随时开启?宴会')
    OPEN_COUNT_BOX = (0.44, 0.48, 0.67, 0.54)       # 「本周开启次数：0/2」
    OPEN_COUNT_RE = re.compile(r'本周开启次数[:：]\s*(\d+)\s*[/／]\s*(\d+)')
    OPEN_POINT = (0.727, 0.48)                      # 话泡里的菱形「开启」：毛笔字认不出，按位置点
    PAGE_OK_BOX = (0.63, 0.51, 0.74, 0.59)          # 确认弹窗的「确定」
    PAGE_CANCEL_BOX = (0.485, 0.51, 0.56, 0.59)     # 确认弹窗的「取消」；它还在就说明弹窗还开着

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "日常-寮内-宴会"
        self.description = "进寮赴宴：设好式神轮换后挂机到宴会进度满；可选择由本任务开启宴会"
        self.default_config.update({
            "Open Banquet": False,
        })
        self.config_description.update({
            "Open Banquet": "开启宴会：勾选后寮里没有宴会时，由本任务到寮神社的「阴阳寮宴会」里点「开启」并确认"
                           "（需要会长或副会长身份、料理已筹备完成、本周次数没用完）；不勾选只进寮看宴会在不在进行",
        })

    def run(self):
        self._humanize_reset()
        t0 = time.time()
        try:
            if not self.in_home_and_back():
                self.log_warning("回主页失败")
                return False
            if not self._enter_hall():
                self._back_home_after_task()
                return False
            try:
                return self._banquet()
            finally:
                self._back_home_after_task()
        finally:
            self.log_summary(t0, "宴会小结")

    # ---------- 主流程 ----------
    def _banquet(self):
        """已在寮首页：看宴会在不在进行，不在就按设置代开；然后赴宴、挂机到进度走满。"""
        # 刚进寮首页左上角可能还没画全：稍等一下再下「没有宴会」的结论
        progress = self.wait_until(self._banquet_progress, time_out=self.PROGRESS_WAIT, settle_time=0,
                                   raise_if_not_found=False)
        opening = progress is None and bool(self.config.get("Open Banquet"))
        if opening:
            opened = self._open_banquet()
            if opened:
                self.log_info("宴会已开启，回寮首页等左上角出现「宴会进度」")
            # 没开成也再看一眼：弹窗没关不等于没开，真开起来了就照常赴宴
            progress = self.wait_until(self._banquet_progress, time_out=self.OPEN_SETTLE_WAIT if opened else 3,
                                       settle_time=0, raise_if_not_found=False)
            if opened and progress is None:
                self.log_warning("点了「开启」也确认过了，回寮首页左上一直没出现「宴会进度」", screenshot=True)
        if progress is None:
            if opening:
                self.log_warning("宴会没开成，按未完成结束（原因见前面的提示）")
                return False
            self.log_info("寮里现在没有宴会（没勾选「开启宴会」，不代开），收工")
            return True
        self.log_info(f"宴会在进行（进度 {progress[0]}/{progress[1]}），赴宴")
        self.info_set("步骤", f"宴会进度 {progress[0]}/{progress[1]}")
        if not self._set_rotation():
            self.log_warning("式神轮换没设好，只给当前出战的式神吃经验", screenshot=True)
        return self._wait_banquet()

    def _enter_hall(self):
        """从庭院点「阴阳寮」进寮，等到寮首页（底栏有「寮信息」）稳定下来再读左上角。"""
        if not self.enter_lodge():
            return False                # 进不去的原因 enter_lodge 自己写过日志
        if not self.wait_until(self._in_hall, time_out=10, raise_if_not_found=False):
            self.log_warning("点了阴阳寮入口，没进到寮首页", screenshot=True)
            return False
        return True

    def _in_hall(self):
        """在寮首页：底栏读得到「寮信息」，或顶上的标题读得到「阴阳寮」且没开着挂卡、轮换面板；
        或宴会中左上的「宴会进度」露着而挂卡、轮换面板没开。
        后两条兜住横幅、卷轴盖住底栏的时候——寮首页自己的返回箭头会退出寮，认错了就白跑一趟。"""
        if self.ocr(match=re.compile('^寮信息$'), box=self.box_of_screen(*self.HALL_BAR_BOX)):
            return True
        if not self._rotate_panel_open() and not self.ocr(match=re.compile('宴会式神轮换'),
                                                          box=self.box_of_screen(*self.SWAP_TITLE_BOX)):
            if self.ocr(match=re.compile('^阴阳寮$'), box=self.box_of_screen(*self.HALL_TITLE_BOX)):
                return True
            return bool(self._banquet_progress())
        return False

    def _banquet_progress(self):
        """寮首页左上的「宴会进度 N/M」，返回 (N, M)；不在宴会中返回 None。"""
        hits = self.ocr(box=self.box_of_screen(*self.PROGRESS_BOX)) or []
        found = self.PROGRESS_RE.search(' '.join(hit.name for hit in hits))
        return (int(found.group(1)), int(found.group(2))) if found else None

    def _back_to_hall(self):
        """从料理页、神社或挂卡面板回寮首页：点左上返回箭头，点到看见底栏「寮信息」为止。
        寮首页自己的返回箭头会退出寮：每点一下之前先等两秒，开席、设完轮换后常有横幅、卷轴
        盖着底栏，等它过去再认，认出已经在寮首页就不点。"""
        for _ in range(3):
            if self._in_hall() or self.wait_until(self._in_hall, time_out=2, settle_time=0,
                                                  raise_if_not_found=False):
                return True
            self.click_rect_random(self.BACK_BOX, after_sleep=1.5)
        if self._in_hall():
            return True
        self.log_warning("没能回到寮首页", screenshot=True)
        return False

    # ---------- 代开 ----------
    def _banquet_page_open(self):
        return bool(self.ocr(match=re.compile('^宴会料理$'), box=self.box_of_screen(*self.PAGE_TITLE_BOX)))

    def _open_banquet(self):
        """进料理页点「开启」并确认。开成了回寮首页并返回 True；料理没筹备完、本周次数用完、
        没有权限，或被别的寮集体活动挡住，都回寮首页并返回 False（原因已写进日志）。"""
        if not self.enter_lodge_schedule_card(
                self.CARD_RE, self.CARD_BOX,
                lambda: self.wait_until(self._banquet_page_open, time_out=4, settle_time=0, raise_if_not_found=False),
                enter_lodge=False):
            self.log_warning("打不开「阴阳寮宴会」的料理页（寮神社排期板上没找到这张卡）", screenshot=True)
            self._back_to_hall()
            return False
        started = self._start_from_page()
        self._back_to_hall()
        return started

    def _text_in(self, box):
        return ''.join(hit.name for hit in self.ocr(box=self.box_of_screen(*box)) or [])

    def _start_from_page(self):
        """料理页上点「开启」→ 确认弹窗点「确定」。弹窗不关就是没开成，点「取消」收场。"""
        bubble = self._text_in(self.BUBBLE_BOX)
        if not self.READY_RE.search(bubble):
            self.log_warning(f"宴会料理还没筹备完，开不了（页面上写的是「{bubble or '没读到'}」）",
                             screenshot=True, notify=True)
            return False
        count = self.OPEN_COUNT_RE.search(self._text_in(self.OPEN_COUNT_BOX))
        if count and int(count.group(1)) >= int(count.group(2)):
            self.log_warning(f"本周宴会的开启次数已经用完（{count.group(0)}）", notify=True)
            return False
        self.click_relative(*self.OPEN_POINT, after_sleep=1)
        ok_box = self.box_of_screen(*self.PAGE_OK_BOX)
        if not self.wait_ocr(match=re.compile('^确定$'), box=ok_box, raise_if_not_found=False, time_out=5):
            self.log_warning("点了「开启」没看到确认弹窗（可能没有开启权限）", screenshot=True, notify=True)
            return False
        blocked = []

        def prompt_gone():
            # 弹窗关掉算生效。「同一时间只能开启一个阴阳寮集体活动」压上来时弹窗不关、也不用再点：
            # 提示只停几秒，见到就记下，之后一律按已收场处理，原因说明和收场不依赖它还在
            if blocked or self.guild_activity_busy():
                blocked.append(True)
                return True
            return not self._open_prompt_open()

        self.click_entry_confirm(
            click=lambda: self.wait_click_ocr(match=re.compile('^确定$'), box=ok_box,
                                              raise_if_not_found=False, time_out=2, after_sleep=0.5),
            entered=prompt_gone, window=3.0, signal='disappear', pre_check=False)
        if blocked:
            self.log_warning("寮里同时还有别的集体活动在进行，宴会开不了"
                             "（游戏提示「同一时间只能开启一个阴阳寮集体活动」）", notify=True)
        elif self._open_prompt_open():
            self.log_warning("点了「确定」后开启弹窗还在，宴会没开成", screenshot=True)
        else:
            self.log_info("宴会已开启")
            return True
        self.wait_click_ocr(match=re.compile('^取消$'), box=self.box_of_screen(*self.PAGE_CANCEL_BOX),
                            raise_if_not_found=False, time_out=3, after_sleep=0.8)
        return False

    def _open_prompt_open(self):
        return bool(self.ocr(match=re.compile('^取消$'), box=self.box_of_screen(*self.PAGE_CANCEL_BOX)))

    # ---------- 赴宴 ----------
    def _rotate_panel_open(self):
        return bool(self.ocr(match=re.compile('^轮换$'), box=self.box_of_screen(*self.ROTATE_BOX)))

    def _set_rotation(self):
        """寮首页点左侧任意一张挂卡 →「轮换」→「一键放入」→「确定」→ 左上返回。退出挂卡界面后式神自动轮换。"""
        for slot in self.SLOT_POINTS:
            if self._rotate_panel_open():
                break
            self.click_relative(*slot, after_sleep=1.5)
            if self.wait_until(self._rotate_panel_open, time_out=5, settle_time=0, raise_if_not_found=False):
                break
        else:
            self.log_warning("点寮内左侧的挂卡，没打开轮换界面", screenshot=True)
            return False
        if not (self.wait_click_ocr(match=re.compile('^轮换$'), box=self.box_of_screen(*self.ROTATE_BOX),
                                    raise_if_not_found=False, time_out=5, after_sleep=1.5)
                and self.wait_ocr(match=re.compile('宴会式神轮换'), box=self.box_of_screen(*self.SWAP_TITLE_BOX),
                                  raise_if_not_found=False, time_out=5)):
            self.log_warning("点了「轮换」，没打开「宴会式神轮换」面板", screenshot=True)
            self._back_to_hall()
            return False
        if not self.wait_click_ocr(match=re.compile('放入'), box=self.box_of_screen(*self.FILL_BOX),
                                   raise_if_not_found=False, time_out=5, after_sleep=1.5):
            self.log_warning("「宴会式神轮换」面板上没找到「一键放入」", screenshot=True)
            self._back_to_hall()
            return False
        self.click_relative(*self.SWAP_OK_POINT, after_sleep=1.5)
        if not self.wait_until(self._rotate_panel_open, time_out=5, settle_time=0, raise_if_not_found=False):
            self.log_warning("点了「确定」没回到挂卡面板", screenshot=True)
        self.log_info("式神轮换已设好")
        return self._back_to_hall()

    def _wait_banquet(self):
        """挂在寮首页等「宴会进度」走满。读不到进度而人还在寮首页，说明宴会已经结束。"""
        deadline = time.time() + self.BANQUET_WAIT
        misses, seen, last = 0, None, None
        while time.time() < deadline and self.enabled:
            progress = self._banquet_progress()
            if progress:
                misses = 0
                done, total = progress
                seen = done
                if done != last:
                    last = done
                    self.log_info(f"宴会进度 {done}/{total}")
                    self.info_set("步骤", f"宴会进度 {done}/{total}")
                if done >= total:
                    self.log_info(f"宴会进度已满（{done}/{total}），赴宴结束")
                    return True
            else:
                misses += 1
                if misses >= 3 and self._in_hall():
                    break
                if misses >= 3:
                    # 读不到进度也不在寮首页：多半是结算卷轴之类盖着，顺手点掉再看
                    self.dismiss_reward_scroll()
                if misses >= 6:
                    # 一分钟了还既没进度也不在寮首页：人已经不在宴会上，不再空等到上限
                    self.log_warning("既读不到「宴会进度」也不在寮首页，没法再挂着等",
                                     screenshot=True, notify=True)
                    return seen is not None
            self.sleep(self.POLL_SECS)
        if not self.enabled:
            raise TaskDisabledException()
        if seen is not None:
            self.log_warning(f"宴会没走到满就结束了（最后一次读到 {seen}），收工", screenshot=True)
            return True
        self.log_warning("一直没读到「宴会进度」，没法确认宴会状态", screenshot=True, notify=True)
        return False
