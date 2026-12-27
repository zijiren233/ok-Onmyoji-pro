"""主页导航、登录重启与弹窗门禁 Mixin：提供场景识别、返回主页、断线恢复及通用弹窗拦截。"""
import random
import re
import time

import cv2
import numpy as np

from ok import TaskDisabledException


def _get_kicked_offline(cls):
    """读取进程级被挤下线标记，兼容从子类或 BaseOmjTask 显式覆写该类属性的场景。"""
    for base in cls.__mro__:
        if '_kicked_offline' in base.__dict__:
            return bool(base.__dict__['_kicked_offline'])
    return bool(HomeNavMixin._kicked_offline)


def _set_kicked_offline(cls, value: bool):
    """写入进程级被挤下线标记，并同步更新 MRO 中已显式持有该属性的类，防止状态裂开。"""
    HomeNavMixin._kicked_offline = value
    for base in cls.__mro__:
        if '_kicked_offline' in base.__dict__:
            base._kicked_offline = value


class HomeNavMixin:
    """主页/庭院/探索/商店导航、登录重连重启与通用弹窗门禁能力。

    依赖（混入方须同时提供）：框架原语 ocr_and_click/wait_ocr/wait_click_ocr/
    wait_click_feature/find_one/wait_until/click_rect_random/box_of_screen/sleep/
    info_set/log_*/B/adb_shell/executor/frame，HumanizeMixin 的 remember_frame/
    dump_evidence（留证）与 StatsMixin 的 _bump（导航计数），BaseOmjTask 代理属性
    logged_in/home_ui/config；协战邀请处理方式读全局配置（src/config.py「协作邀请」组，
    handle_coop_invite 内带回退）。
    """

    HOME_DOCK_FEATURES = ["Home_Store", "Home_Shikigami_Chronicles", "YinYang_Lodge"]
    # 底栏收起时的卷轴手柄矩形随机点击口径（team_hub.open_hub 同款复用）
    DOCK_HANDLE_RECT = (0.928, 0.878, 0.952, 0.902)

    # 主页探测特征：狐栖归处以静态装饰 Fox_Home_Feature 为主判据，灯笼作后备；
    # 经典庭院使用 Home_Town / Home_Explore（焕新镜头态）与 Home_Town2 / Home_Explore2（原始镜头态）
    _HOME_STATIC_FEATURE = 'Fox_Home_Feature'
    _HOME_STATIC_THRESHOLD = 0.85
    _HOME_PROBE_FEATURES = ['Fox_Home_Feature', 'Fox_Home_Explore', 'Home_Town', 'Home_Explore',
                            'Home_Town2', 'Home_Explore2']

    # 被挤下线标记：进程级跨任务实例与调度重试共享去重状态（BaseOmjTask 继承此属性，勿在子类单独覆写）
    _kicked_offline = False

    def click_entry_confirm(self, click, entered, window=2.0, attempts=2,
                            poll_range=(0.3, 0.4), signal='appear', gone_rounds=2,
                            pre_check=True):
        """点击后轮询目标页；入口消失类信号须连续确认。补点时 click 应重新定位入口。"""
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

    def sweep_prompts(self, prompts, *, wait, poll=0.3, stable=2, tail=3.0, gone=None):
        """弹窗巡检：wait 秒内每取到一张新帧，就在这一帧上把还没处理的识别器各跑一遍，
        谁在就先处理谁（按登记顺序），同一个弹窗只处理一次；全部处理完或超时即收工。
        多个弹窗不论出现的先后、是否叠在一起都一趟收完，不用逐个各等一轮超时。
        收掉一个之后，剩下的只再等 tail 秒：这些弹窗是同一拨冒出来的，叠着的其余弹窗
        紧接着就在；再往后还没出现的，是登记时不知道本方是哪一边、把两边的询问都登记了
        的那一种（自动匹配的默认邀请/默认接受只来其一），不会来了，不陪它等满 wait。

        prompts: [(name, detect, handle)]。detect(frame) 在给定帧上识别，返回交给 handle 的
        凭据（没有则返回假值）；handle(凭据, frame) 把这一个弹窗连同它自己引出的后续确认
        一次处理到底（引出来的确认是点击的结果，由 handle 自己等）。要连续 stable 张新帧
        都读到才动手：弹窗展开动画中途文字已可读，按钮还没注册点击。
        gone: 可选，每张新帧问一次，返回真值=这一页已经离开（队员还在收首场后的弹窗，
        房主已经开战），同样要连续 stable 张新帧都成立才收工——登记的弹窗不会再来了，
        调用方得赶紧去下一页。弹窗和离页同一帧都读到时弹窗优先。
        返回处理过的弹窗名。"""
        remaining = list(prompts)
        window = wait          # 还给没出现的弹窗留多少秒；收掉一个之后缩成 tail
        began = time.monotonic()
        seen = streak_name = None
        streak = left = 0
        handled = []
        while remaining:
            frame = self.frame
            if frame is not None and frame is not seen:
                seen = frame
                hit = next(((i, prompt, token) for i, prompt in enumerate(remaining)
                            if (token := prompt[1](frame))), None)
                if hit and hit[1][0] == streak_name:
                    streak += 1
                else:
                    streak_name, streak = (hit[1][0], 1) if hit else (None, 0)
                if hit and streak >= stable:
                    index, (name, _detect, handle), token = hit
                    handle(token, frame)
                    handled.append(name)
                    remaining.pop(index)
                    streak_name, streak = None, 0
                    window, began = tail, time.monotonic()
                    continue
                left = left + 1 if hit is None and gone and gone() else 0
                if left >= stable:
                    break
            if time.monotonic() - began >= window:
                break
            self.sleep(poll)
        return handled

    def into_explore(self):
        """进入探索大地图并确认底栏出现。"""
        return self.click_explore_entrance(time_out=6)

    def into_town(self):
        """从庭院进入町中（兼容经典庭院与狐栖归处），返回是否成功触发进入操作。"""
        if self.home_ui == 1:
            if self.wait_click_feature(['Home_Town', 'Home_Town2'], threshold=0.8,
                                       time_out=6, box=self.B('Home_Town'),
                                       raise_if_not_found=False, after_sleep=1):
                return True
            if self.wait_click_ocr(match=re.compile('町中'),
                                   box=self.B('Home_Town'),
                                   time_out=2, raise_if_not_found=False, after_sleep=1):
                self.log_info("OCR 兜底进入町中")
                return True
            self.log_warning("找不到町中")
            return False
        elif self.home_ui == 2:
            self.sleep(1)
            # 搜索框罩住整个町中招牌（ (0.775-0.82, 0.44-0.56)），模板为整块木牌裁片
            if hit := self.find_one('Fox_Home_Town', threshold=0.75,
                                    box=self.box_of_screen(0.74, 0.41, 0.86, 0.58)):
                self.click_box(hit, after_sleep=1)
            else:
                self.click_rect_random((0.79, 0.45, 0.81, 0.53), after_sleep=1)
            self.log_info("进入町中")
            return True
        return False

    def click_explore_entrance(self, time_out=4):
        """确认探索底栏已出现。转场超时后，仅对新帧上仍可见的庭院灯笼补点。"""
        dock = self.B('bottom')
        lantern_box = self.box_of_screen(0.46, 0.10, 0.63, 0.44)
        lanterns = ['Home_Explore', 'Home_Explore2', 'Fox_Home_Explore']

        def on_map():
            frame = self.frame
            hit = self.find_one(['Exploration_Awake', 'Exploration_Bondling'], threshold=0.8, box=dock, frame=frame)
            return bool(hit and self.frame is frame)

        def click_lantern():
            def locate_and_click():
                frame = self.frame
                hit = self.find_one(lanterns, threshold=0.7, box=lantern_box, frame=frame)
                if hit:
                    return self._click_on_frame(frame, self.click_box, hit, after_sleep=0.4)
                return on_map()

            self.wait_until(locate_and_click, time_out=time_out, settle_time=0)

        return self.click_entry_confirm(click_lantern, on_map, window=3)

    def log_page(self):
        if self.unexpected_error():
            return False
        if self._dismiss_exit_confirm(time_out=0):
            return False  # 下一帧再判断登录、公告或庭院。
        if self.base_scene():
            self.logged_in = True
            return True
        frame = self.frame
        entry = self.ocr(match=re.compile('进入|游戏'), box=self.box_of_screen(0.41, 0.78, 0.58, 0.88), frame=frame)
        if entry:
            if self._click_on_frame(frame, self.click_box, entry[0], after_sleep=3):
                self.log_info("进入游戏")
            return False
        if self.ocr(match=re.compile('公告'), box=self.box_of_screen(0, 0, 0.24, 0.81)):
            self.log_info("检测到公告弹窗")
            if btns := self.find_feature('Daily_New_Cancel', box=self.B('Cancel_Box'), threshold=0.7):
                self.click(btns[0], after_sleep=0.2)
                self.log_info('关闭公告弹窗')
                return False
        if self.ocr(match=re.compile('下载'),
                    box=self.box_of_screen(0.37, 0.87, 0.63, 0.96)):
            self.log_info("检测到正在下载")
            self.sleep(random.uniform(4, 6))
            return False
        if self.ocr(match=re.compile('切换'), box=self.box_of_screen(0.38, 0.69, 0.62, 0.77)):
            self.click_relative(0.5, 0.83)
            self.sleep(3)
            return False
        if self.ocr(match=re.compile('公告|扫码|下载|修复|账号'),
                    box=self.box_of_screen(0.92, 0.08, 0.99, 0.91), ):
            self.click_relative(0.5, 0.83)
            self.sleep(3)
            return False
        if btns := self.find_feature('Daily_New_Cancel',
                                     box=self.B('Cancel_Box'), threshold=0.8):
            self.click(btns[0], after_sleep=0.2)
            self.log_info('关闭新版弹窗')
            return False
        if btns := self.find_feature('Cancel_Old',
                                     box=self.B('Cancel_Box'), threshold=0.8):
            self.click(btns[0], after_sleep=0.2)
            self.log_info('关闭旧版弹窗')
            return False
        if btns := self.find_feature('Back', box=self.B('Back'), threshold=0.8):
            self.click(btns[0], after_sleep=0.5)
            self.log_info('点击返回按钮')
            return False
        if btns := self.find_feature('Home_Button', box=self.B('Home_Button'), threshold=0.8):
            self.click(btns[0], after_sleep=0.3)
            self.log_info('点击主页按钮')
        return False

    def _wait_for_login(self, time_out=120):
        """处理登录页直到看到庭院或探索地图，并更新登录状态。"""
        self.logged_in = bool(self.wait_until(
            condition=self.log_page, time_out=time_out, settle_time=0,
            raise_if_not_found=False, post_action=self._settle_gate_nudge,
        ))
        return self.logged_in

    def start_game(self):
        packages = self.executor.config.get('adb', {}).get('packages')
        if not packages or not packages[0]:
            self.log_error("未配置 ADB packages，无法启动游戏")
            return False
        self.log_info("→ 启动游戏...")
        try:
            self.adb_shell(
                f'monkey -p {packages[0]} -c android.intent.category.LAUNCHER 1',
                timeout=10,
            )
        except TaskDisabledException:
            raise
        except Exception as e:
            self.log_error(f"启动游戏失败: {e}")
            return False
        self.log_info("→ 等待游戏加载...")
        if self._wait_for_login():
            self.log_info("游戏启动成功")
            return True
        self.log_info("游戏启动失败")
        return False

    def restart_game(self):
        """通过 ADB 强制停止并重新启动游戏。返回 True 表示重启成功。"""
        packages = self.executor.config.get('adb', {}).get('packages')
        if not packages or not packages[0]:
            self.log_error("未配置 ADB packages，无法重启游戏")
            return False
        pkg = packages[0]
        self.log_info(f"正在重启游戏 ({pkg})...")

        # 强制停止
        self.log_info("→ 停止游戏...")
        try:
            self.adb_shell(f'am force-stop {pkg}', timeout=10)
        except TaskDisabledException:
            raise
        except Exception as e:
            self.log_warning(f"force-stop 异常（可能已停止）: {e}")

        self.logged_in = False
        self.sleep(2)
        # 重新启动
        self.log_info("→ 启动游戏...")
        try:
            self.adb_shell(
                f'monkey -p {pkg} -c android.intent.category.LAUNCHER 1',
                timeout=10,
            )
        except TaskDisabledException:
            raise
        except Exception as e:
            self.log_error(f"启动游戏失败: {e}")
            return False
        self.sleep(random.uniform(8, 12))
        return True

    def unexpected_error(self):
        """本帧存在网络弹窗则暂停页面操作，由外层登录等待在下一帧复查。"""
        text = self.ocr(
            match=re.compile('正在连接|连接.{0,3}断开|断开.{0,3}连接|重新连接|其他设备'),
            box=self.box_of_screen(0.34, 0.36, 0.66, 0.65),
        )
        if not text:
            return False
        msg = ' '.join(t.name for t in text)
        if '其他设备' in msg:
            self._kick_check()
            return False
        self.logged_in = False
        if '正在连接' in msg:
            self.log_info("网络连接中，等待约 10 秒后复查")
            self.sleep(random.uniform(8, 12))
        else:
            self.log_info("游戏已断开连接，重启游戏")
            self.restart_game()
        return True

    def base_scene(self):
        if self.find_one(self.HOME_DOCK_FEATURES, threshold=0.8, box=self.B('bottom')):
            self.log_info("当前场景：主页")
            return True
        if self.find_feature(['Home_Town', 'Home_Town2'], threshold=0.8, box=self.B('Home_Town')):
            self.log_info("当前场景：庭院")
            return True

        if self.find_one(["Exploration_Delegation", "Exploration_Hero", "Exploration_Awake"],
                         box=self.B('bottom')):
            self.log_info("当前场景：探索")
            return True
        if self.find_one(self._HOME_STATIC_FEATURE, threshold=self._HOME_STATIC_THRESHOLD):
            self.log_info("当前场景：狐栖归处庭院")
            return True
        return False

    # ---- 寮活动入口（阴界之门/狭间暗域等寮神社排期卡玩法共用：原子步 + 入口编排）----
    @staticmethod
    def _lodge_template_mask(template):
        """遮掉鸟居横梁间会随换肤变色的深色板，只留红梁/金柱/绳结参与匹配。"""
        hsv = cv2.cvtColor(template, cv2.COLOR_BGR2HSV)
        v, s = hsv[..., 2], hsv[..., 1]
        return np.where((v > 70) | (s > 120), 255, 0).astype(np.uint8)[..., None]

    def _find_lodge_entry(self, time_out=6):
        """定位底栏「阴阳寮」入口：mask 模板（换肤改不了的结构）先查，未命中
        同帧 OCR 文案兜底。狐栖归处等换肤底栏下裸 CCOEFF 随光照/横幅波动不稳
        （0.50-0.95，实运行时低于 0.7 曾连败 72 次），mask CCORR 稳定 0.988+，
        文案「阴阳寮」恒 1.00。"""
        def lodge_entry():
            frame = self.frame
            button = self.find_best_feature('YinYang_Lodge', threshold=0.93,
                                            box=self.B('YinYang_Lodge'),
                                            mask_function=self._lodge_template_mask,
                                            match_method=cv2.TM_CCORR_NORMED, frame=frame)
            if button:
                return button
            hits = self.ocr(match=re.compile('阴阳寮'),
                            box=self.box_of_screen(0.38, 0.81, 0.52, 0.99), frame=frame)
            return hits[0] if hits else None

        return self.wait_until(lodge_entry, time_out=time_out, settle_time=0, raise_if_not_found=False)

    def enter_lodge(self) -> bool:
        """点「阴阳寮」进寮；失败仅告警，调用方决定兜底。"""
        hit = self._find_lodge_entry()
        if not hit:
            self.log_warning("找不到阴阳寮入口")
            return False
        self.click_box(hit, after_sleep=1)
        self.log_info("点击阴阳寮入口")
        return True

    def enter_shrine(self):
        """点底栏「寮神社」进神社页。返回是否点击成功（失败告警，调用方决定兜底）。"""
        if not self.wait_click_feature("YinYang_Shrine", threshold=0.7,
                                       box=self.box_of_screen(0.65, 0.83, 0.76, 0.99),
                                       raise_if_not_found=False, time_out=6, after_sleep=1):
            self.log_warning("找不到神社入口")
            return False
        return True

    def enter_lodge_schedule_card(self, title_re, card_box, entered, scroll_board=False, enter_lodge=True):
        """寮神社排期卡玩法的入口编排（阴界之门/狭间暗域共用）：寮首页入口横幅 → 兜底底栏
        「寮神社」→ 排期卡；两路点到后都交 entered() 复核目标页，返回其结果。

        落位可能是寮首页或神社页，两态都兼容：神社没点到也照原口径继续试卡 OCR。
        scroll_board=True：排期卡可能排在板底部、首屏露不出，找不到就上滑一屏再找。
        enter_lodge=False：已经在寮首页了，不再回庭院点「阴阳寮」入口。"""
        if enter_lodge:
            self.enter_lodge()
        self.info_set("步骤", "进入阴阳寮")
        if self.wait_click_ocr(match=title_re, box=self.box_of_screen(0.0, 0.10, 0.60, 0.75),
                               raise_if_not_found=False, time_out=3, after_sleep=1):
            self.log_info("寮首页找到活动入口")
            return bool(entered())
        self.enter_shrine()
        box = self.box_of_screen(*card_box)
        found = self.wait_click_ocr(match=title_re, box=box, raise_if_not_found=False,
                                    time_out=6, after_sleep=1)
        if not found and scroll_board:
            self.swipe_relative(0.5, 0.75, 0.5, 0.45, duration=0.8, settle_time=1)
            found = self.wait_click_ocr(match=title_re, box=box, raise_if_not_found=False,
                                        time_out=4, after_sleep=1)
        if not found:
            self.log_warning(f"神社排期板上没有「{title_re.pattern}」（可能不在开放时段）", screenshot=True)
            return False
        return bool(entered())

    def _settle_gate_nudge(self):
        """base_scene 等待轮间的停靠面救援：结算「点击屏幕继续」tip 在场即盲点点掉，
        否则退回普通节流。崩溃残留的结算页上主页/返回/关闭模板与 OCR 全不命中（实测），
        会让登录/场景门空转超时；轮询间隙顺手点掉即可恢复。"""
        if self.ocr(match=self.CONTINUE_TIP_RE, box=self.box_of_screen(*self.CONTINUE_TIP_BOX)):
            self.log_warning("检出结算停靠页（点击屏幕继续），盲点继续")
            self.click_rect_random(self.CONTINUE_TAP_RECT, after_sleep=1)
            return
        self.sleep(0.5)

    def _in_team_session(self):
        """组队、匹配等多人会话进行中：与摸鱼闸门同一口径（humanize_allowed 取反）。"""
        return not self.humanize_allowed()

    def _coop_action(self):
        """协作邀请处理方式：多人会话里一律拒绝——接受会跳去悬赏页，把同队的人晾在
        房间里。其余按全局配置（src/config.py「协作邀请」组）优先，全局组缺失（异常
        装配/测试桩）时回退任务配置，再回退默认接受；非法值一律兜底为接受
        （单源校验，调用方不再重复判）。"""
        if self._in_team_session():
            return "拒绝"
        action = None
        try:
            action = (self.get_global_config('Coop Invite') or {}).get('Coop Invite')
        except (RuntimeError, AttributeError):
            pass  # 全局组未注册 / executor 无 global_config（测试桩）
        action = str(action or self.config.get("Coop Invite") or "接受").strip()
        return action if action in ("接受", "拒绝") else "接受"

    def handle_coop_invite(self):
        """检测「协助悬赏封印」协作邀请弹窗，按全局配置自动接受（默认）或拒绝，命中返回 True。
        多人会话里一律拒绝，不离开队伍。"""
        if not self.wait_ocr(match=re.compile('协助悬赏封印'),
                             box=self.box_of_screen(0.40, 0.03, 0.65, 0.15),
                             raise_if_not_found=False, time_out=0.4):
            return False
        action = self._coop_action()
        team = self._in_team_session()
        if team:
            message = "检测到协助悬赏封印邀请：组队/匹配进行中，拒绝（接受会离开队伍）"
            if time.time() - getattr(self, '_coop_team_notify_at', 0.0) >= self.COOP_NOTIFY_INTERVAL:
                self._coop_team_notify_at = time.time()
                self.log_info(message, notify=True)
            else:
                self.log_info(message)      # 同一张弹窗赖着不走（拒绝没点上）：日志照记，推送不刷屏
        else:
            self.log_info(f"检测到协助悬赏封印邀请，自动{action}")
        if self.wait_click_ocr(match=re.compile(action),
                               box=self.box_of_screen(0.60, 0.58, 0.88, 0.92),
                               raise_if_not_found=False, time_out=3, after_sleep=1.2):
            if action == "接受":
                # 接受协作邀请可能打断当前任务流程，推送通知提醒
                self.log_info("已接受协作邀请", notify=True)
            elif not team:
                self.log_info("已拒绝协作邀请")
        else:
            self.log_warning(f"协作邀请{action}点击失败")
        return True

    def _kick_check(self):
        """检测「在其他设备登录」被挤下线弹窗：首次检出时置位类标记、推送截图并抛异常终止当前任务。
        不自动点击「确定」以免退出游戏客户端，保留弹窗由用户处理；标记在门禁确认弹窗消失后清除。"""
        # 「.{0,2}」容下文案变体（如「在其他设备上登录」），避免固定四字连写漏检
        if self.ocr(match=re.compile('在其他设备.{0,2}登录'),
                    box=self.box_of_screen(0.25, 0.35, 0.75, 0.55)):
            if not _get_kicked_offline(type(self)):
                _set_kicked_offline(type(self), True)
                self.log_warning("检测到账号在其他设备登录（被挤下线），任务终止；游戏留在此弹窗，"
                                 "回来后请自行处理", notify=True, screenshot=True)
            raise RuntimeError("检测到账号在其他设备登录，任务终止")

    def _dismiss_stamp_popup(self):
        """检测并关闭「印记获得」弹窗（点击左上空白处，避免点到屏幕中心），命中返回 True。"""
        if not self.ocr(match=re.compile('印记获得'),
                        box=self.box_of_screen(0.35, 0.24, 0.65, 0.42)):
            return False
        self.log_info("检测到「印记获得」弹窗，自动关闭")
        self.click_rect_random((0.12, 0.15, 0.24, 0.25), after_sleep=0.6)
        return True

    def _dismiss_buff_expired_dialog(self):
        """「15分钟未使用加成已自动关闭」询问：点「取消」不复开（加成由任务配置管）。命中返回 True。"""
        if not self.ocr(match=re.compile('未使用加成|再次打开'),
                        box=self.box_of_screen(0.30, 0.35, 0.70, 0.55)):
            return False
        self.log_info("检测到加成自动关闭询问，点击取消")
        self.wait_click_ocr(match=re.compile('取消'),
                            box=self.box_of_screen(0.34, 0.52, 0.50, 0.66),
                            raise_if_not_found=False, time_out=2, after_sleep=0.6)
        return True

    # ── 体力不足统一处置（8 场景实测）──
    # 「购买体力」弹窗 7 场景逐像素一致：标题带 conf 1.000 @ (0.498,0.308)、60 勾玉购买钮
    # (0.50,0.655) 无文字（子串点击器点不中，但也不可靠它关闭）、右上紫粉光 X 主簇
    # (0.730,0.277)。爬塔特例是全屏「体力补给推荐」商城：大标题 (0.501,0.132) + 中央
    # 「体力不足」toast (0.498,0.332)，右上 X 主簇 (0.9259,0.1197)。
    STAMINA_DIALOG_CLOSE_RECT = (0.70, 0.24, 0.76, 0.32)    # 购买体力弹窗右上 X
    STAMINA_SHOP_CLOSE_RECT = (0.912, 0.091, 0.943, 0.140)  # 体力补给商城右上 X
    STAMINA_RECENT_WINDOW = 120                             # 耗尽标记有效窗（秒），供任务收尾判定

    def _stamina_gate(self, texts):
        """体力不足信号的统一处置（_coop_gate 第四类弹窗）：置实例级耗尽标记 + 限频推送，
        分流关闭对应弹窗——只点右上 X，任何分支不碰 60 勾玉购买钮（购买价 60→80→100
        逐次递增，误买代价高；upstream 与同类项目均无此门禁，本仓首创口径）。
        标记语义=「最近 2 分钟内探测到体力耗尽」，自然恢复/吃便事后任务可正常再跑，
        不做全天封锁。"""
        if '购买体力' not in texts and '体力不足' not in texts:
            # 仅「体力补给」道具名类文本（疑似无关卖货页）：不动作不置标记
            return
        now = time.time()
        self._stamina_hit_at = now
        # 关弹窗必须在限频判断之前：600s 窗内后续弹窗也要关掉，
        # 限频只约束留证/推送（先前版本 early-return 连点击一起吞，第二个弹窗永不关闭）
        if '购买体力' in texts:
            self.log_info("关闭「购买体力」弹窗（只点右上 X，不碰购买按钮）")
            self.click_rect_random(self.STAMINA_DIALOG_CLOSE_RECT, after_sleep=0.5)
        elif '体力补给' in texts and '体力不足' in texts:
            # 商城页要求双信号（大标题+toast 同框，实测正1）：道具名「体力补给礼壹」
            # 等普通卖货文本单信号不触发，防在无关页面误点右上角
            self.log_info("关闭「体力补给推荐」商城页")
            self.click_rect_random(self.STAMINA_SHOP_CLOSE_RECT, after_sleep=0.5)
        # 仅「体力不足」toast（无弹窗体）：置标记即可，toast 会自行消失
        if now - getattr(self, '_stamina_notify_at', 0.0) < 600:
            return
        self._stamina_notify_at = now
        self.snapshot('体力不足')
        # 推送为每任务实例各一条（实例间不共享计数）：每个任务的体力收工对用户都是有效信息
        self.log_warning("检测到体力不足（弹窗已自动关闭），耗体力任务将尽快收工",
                         notify=True, screenshot=True)

    def _stamina_recent(self):
        """任务侧查询：最近 STAMINA_RECENT_WINDOW 秒内探测到体力不足。"""
        hit_at = getattr(self, '_stamina_hit_at', 0.0)
        return bool(hit_at) and time.time() - hit_at < self.STAMINA_RECENT_WINDOW

    def _stamina_quit(self, what):
        """耗体力任务循环头的干净收尾：日志口径 + 返回 True（收工不算失败，
        探索每日上限/契灵式盘耗尽的干净收尾）。"""
        self.log_warning(f"{what}体力不足，干净收工（体力恢复后可再跑）")
        return True

    # 门禁关键词单源（测试同引）：宽框一次 OCR 覆盖五类弹窗，命中后各自处理函数复核再操作
    COOP_GATE_RE = re.compile('协助悬赏封印|在其他设备.{0,2}登录|印记获得|体力不足|购买体力|体力补给|未使用加成|再次打开')
    # 多人会话里拒绝协作邀请的推送间隔（秒）：弹窗赖着不走时每拍都会再检出，推送只发一条
    COOP_NOTIFY_INTERVAL = 60

    def _coop_gate(self):
        """通用弹窗拦截门禁（协作/挤下线/印记/体力/加成询问），挂载于点击、滑动及
        OCR/找图原语；2.0 秒节流 + _coop_busy 防重入，支持 _coop_gate_suspend 挂起。"""
        if getattr(self, '_coop_gate_suspend', False):
            return
        if getattr(self, '_coop_busy', False):
            return
        now = time.time()
        if now - getattr(self, '_coop_last_scan', 0.0) < 2.0:
            return
        self._coop_last_scan = now
        self._coop_busy = True
        try:
            # 单次宽框 OCR 覆盖五类弹窗，命中后由各自处理函数在紧凑区域复核再操作
            hit = self.ocr(match=self.COOP_GATE_RE,
                           box=self.box_of_screen(0.30, 0.03, 0.70, 0.55))
            if hit:
                texts = ' '.join(t.name for t in hit)
                if '协助悬赏封印' in texts:
                    self.handle_coop_invite()
                elif re.search('在其他设备.{0,2}登录', texts):
                    self._kick_check()
                elif '印记获得' in texts:
                    self._dismiss_stamp_popup()
                elif '购买体力' in texts or '体力不足' in texts or '体力补给' in texts:
                    self._stamina_gate(texts)
                elif '未使用加成' in texts or '再次打开' in texts:
                    self._dismiss_buff_expired_dialog()
            elif _get_kicked_offline(type(self)):
                # 仅在截帧有效且未检测到弹窗时清除被挤下线标记，避免截帧失败时误清
                try:
                    frame_ok = self.frame is not None
                except Exception:
                    frame_ok = False
                if frame_ok:
                    _set_kicked_offline(type(self), False)
        finally:
            self._coop_busy = False

    def ocr(self, *args, **kwargs):
        # 挂载弹窗门禁，确保 wait_ocr 等纯等待轮询期间也能持续检测弹窗
        self._coop_gate()
        return super().ocr(*args, **kwargs)

    def find_feature(self, *args, **kwargs):
        # 挂载弹窗门禁，确保 wait_feature 轮询期间也能持续检测弹窗
        self._coop_gate()
        return super().find_feature(*args, **kwargs)

    def click(self, *args, **kwargs):
        self._coop_gate()
        return super().click(*args, **kwargs)

    def click_relative(self, x, y, *args, **kwargs):
        self._coop_gate()
        return super().click_relative(x, y, *args, **kwargs)

    def click_box(self, box=None, relative_x=0.5, relative_y=0.5, raise_if_not_found=False,
                  move_back=False, move=True, down_time=0.01, after_sleep=1):
        self._coop_gate()
        return super().click_box(box=box, relative_x=relative_x, relative_y=relative_y,
                                 raise_if_not_found=raise_if_not_found, move_back=move_back,
                                 move=move, down_time=down_time, after_sleep=after_sleep)

    def right_click(self, *args, **kwargs):
        self._coop_gate()
        return super().right_click(*args, **kwargs)

    def middle_click(self, *args, **kwargs):
        self._coop_gate()
        return super().middle_click(*args, **kwargs)

    def middle_click_relative(self, *args, **kwargs):
        self._coop_gate()
        return super().middle_click_relative(*args, **kwargs)

    def swipe_relative(self, *args, **kwargs):
        self._coop_gate()
        return super().swipe_relative(*args, **kwargs)

    def _find_home_features(self, frame=None):
        """一次全屏多模板扫描找主页特征；静态装饰单独使用更高阈值，返回命中框列表。"""
        hits = self.find_feature(self._HOME_PROBE_FEATURES,
                                 box=self.box_of_screen(0.0, 0.0, 1.0, 1.0), threshold=0.8, frame=frame)
        return [b for b in hits
                if b.name != self._HOME_STATIC_FEATURE or b.confidence >= self._HOME_STATIC_THRESHOLD]

    def _home_visible(self, time_out=2.0):
        """轻量主页判定（无副作用）：任一主页特征可见即返回 True。"""
        return bool(self.wait_until(self._find_home_features, time_out=time_out, settle_time=0,
                                   raise_if_not_found=False))

    def _classify_home_hits(self, hits):
        """主页探测命中分类：返回 (town, town1)。

        town=庭院正常显示（狐栖归处静态装饰、标准位灯笼或经典庭院任一命中）；
        town1=仅灯笼命中且中心在标准位外（疑似视角偏移，也可能只是瞬帧假命中，
        走 reset 恢复前须复测确认）。"""
        town = town1 = None
        fox_feature = next((b for b in hits if b.name == self._HOME_STATIC_FEATURE), None) if hits else None
        fox = next((b for b in hits if b.name == 'Fox_Home_Explore'), None) if hits else None
        if fox_feature is not None or fox is not None:
            if fox_feature is not None:
                town = fox_feature  # 静态装饰可见即庭院正常显示
            else:
                # 仅灯笼命中时按中心位置区分标准位（town）与偏位/遮挡（town1，走 reset 恢复）
                w, h = self.frame.shape[1], self.frame.shape[0]
                cx, cy = (fox.x + fox.width / 2) / w, (fox.y + fox.height / 2) / h
                if 0.55 <= cx <= 0.63 and 0.27 <= cy <= 0.44:
                    town = fox
                else:
                    town1 = fox
        elif hits:
            town = hits[0]  # Home_Town/Home_Town2 或 Home_Explore/Home_Explore2 命中即经典庭院
        return town, town1

    def in_home_and_back(self):
        if self.In_Home():
            # 皮肤区分（In_Home 识别后 home_ui=1 经典 / 2 狐栖归处）：日志可见当前庭院
            # 形态（术语对齐仓库口径：焕新/原始镜头态是经典庭院的两种镜头，非皮肤名）
            skin = "狐栖归处" if getattr(self, "home_ui", 1) == 2 else "经典庭院"
            self.log_info(f"在主页（{skin}）")
        else:
            self.log_info("不在主页")
            if not self.Back_Home():
                return False
        # 主页锚点：落位后顺路判断摸鱼时钟（idle_at_home_anchor 重入安全；任务收尾走
        # Back_Home 直连不经过这里，不会在收尾时摸鱼）
        self.idle_at_home_anchor()
        return True

    def In_Home(self):
        """在不在主页的探测：只认主页特征，不点场景里的任何键（右上角红叉弹窗除外，它盖着主页特征）。
        闲庭的庭院、战斗准备页、战斗中左上角是同一排按钮，原先在这里见到就当「闲庭模式」去点它的
        返回键——战斗里点到的是退出战斗，点完再被回主页流程确认掉；这些页面的退出统一交给
        Back_Home 的「左上角返回键」那一步（_click_scene_back）。"""
        # 右上角红叉弹窗（悬赏封印关闭钮实测 (0.927-0.971,0.121-0.182)；归席补给 X 中心
        # (0.856,0.197)、左缘 0.829——旧框 x≥0.85 会把它裁掉漏检，透明弹窗页庭院特征被盖、
        # 不关 X 永远判不在主页），右上角框才罩得住（更旧框 0.57-0.66 是死分支）
        want = self.find_one(["Daily_New_Cancel", "Cancel_Old"], threshold=0.75,
                             box=self.box_of_screen(0.80, 0.05, 1.0, 0.28))
        if want:
            self.log_info("右上角红叉弹窗")
            if self.wait_click_feature(['Daily_New_Cancel', 'Cancel_Old'], threshold=0.7,
                                       box=self.box_of_screen(0.80, 0.05, 1.0, 0.28),
                                       raise_if_not_found=False, time_out=3, after_sleep=1):
                self.log_info("关闭右上角红叉弹窗")
                self.sleep(1)
        self.log_info("寻找町中")
        # 以狐栖归处静态装饰 Fox_Home_Feature 与经典庭院特征做单次全屏多模板扫描，首帧命中即返回
        hits = self.wait_until(self._find_home_features, time_out=3, settle_time=0, raise_if_not_found=False)
        town, town1 = self._classify_home_hits(hits)
        if town is not None or town1 is not None:
            self.home_ui = 2 if (town or town1).name.startswith('Fox_') else 1
            self.log_info("识别到狐栖归处庭院" if self.home_ui == 2 else "识别到经典庭院")
        if town is None and town1 is None:
            town1 = self.find_one(["Home_Town", "Home_Explore", "Home_Town2", "Home_Explore2"],
                                  threshold=0.8, box=self.B('Home_Exp'))
            if town1:
                self.home_ui = 1
                self.log_info("识别到经典庭院")
        home = self.find_one(self.HOME_DOCK_FEATURES, threshold=0.75, box=self.B('bottom'))

        if town is None and home is not None:
            # 瞬帧防护：底栏图标只出现在主页，可见却无正常庭院特征（缺失或灯笼偏位），
            # 多为连接后首帧部分渲染的假命中（实测：灯笼偏位假命中+静态装饰未
            # 过阈 → 误走 reset 白绕一趟阴阳寮，0.6s 后的帧即恢复正常）。隔一拍复测一次，
            # 恢复正常位按常规分支走；连续两帧仍偏位/缺失才是真偏位，仍走 reset 恢复。
            # 只挂在「底栏可见」时：In_Home 也被 Back_Home_loop 高频负探测，不能给
            # 非主页场景加固定开销
            self.sleep(0.6)
            re_town, re_town1 = self._classify_home_hits(self._find_home_features())
            if re_town is not None or re_town1 is not None:
                town, town1 = re_town, re_town1
                self.home_ui = 2 if (town or town1).name.startswith('Fox_') else 1
                self.log_info("复测后识别到庭院")

        if town and home:
            self.log_info("主页")
            return True
        elif town and (not home):
            self.log_info("卷轴没有打开")
            self.sleep(0.5)
            # 点击右下角卷轴手柄展开底栏菜单，供底栏特征判定主页
            self.click_rect_random(self.DOCK_HANDLE_RECT, after_sleep=1)
            if self.find_one(self.HOME_DOCK_FEATURES, threshold=0.75, box=self.B('bottom')):
                return True
        elif town1 and home:
            if self.reset():
                return True
        elif town1 and (not home):
            self.log_info("卷轴没有打开，且视角偏位")
            self.sleep(0.5)
            self.click_rect_random(self.DOCK_HANDLE_RECT, after_sleep=1)  # 点击右下角卷轴手柄展开底栏
            if home := self.find_one(self.HOME_DOCK_FEATURES, threshold=0.75, box=self.B('bottom')):
                if self.reset():
                    return True
        elif home:
            if self.reset():
                return True
        return False

    def _dismiss_exit_confirm(self, time_out=1):
        """回庭院时确认离开当前玩法，遇到消费、出战等其他选择则取消。"""
        def recognize():
            frame = self.frame
            if frame is None:
                return None
            buttons = self.ocr(match=re.compile('^(?:确定|确认)$'),
                               box=self.box_of_screen(0.35, 0.51, 0.85, 0.78), frame=frame)
            if not buttons:
                return None
            prompt = ''.join(hit.name for hit in self.ocr(box=self.box_of_screen(0.29, 0.33, 0.73, 0.54), frame=frame))
            exit_question = re.search(r'(?:确认|确定|是否)(?:要)?(?:退出|离开|返回(?:庭院|主页))', prompt)
            if not exit_question or re.search('游戏|客户端|消耗|购买', prompt):
                buttons = self.ocr(match='取消', box=self.box_of_screen(0.34, 0.55, 0.48, 0.66), frame=frame)
            return (frame, buttons[0]) if buttons and self.frame is frame else None

        hit = self.wait_until(recognize, time_out=time_out, settle_time=0) if time_out else recognize()
        return bool(hit and self._click_on_frame(hit[0], self.click_box, hit[1], after_sleep=1))

    def _click_on_frame(self, frame, click, target, *, after_sleep):
        """弹窗处理结束后，画面仍是识别时的那一帧才派发点击。"""
        self._coop_gate()
        if self.frame is not frame:
            return False
        # click_box 和 click_relative 内部还会进入 click，同一次输入只需处理一次弹窗。
        saved = getattr(self, '_coop_gate_suspend', False)
        self._coop_gate_suspend = True
        try:
            click(target, after_sleep=after_sleep)
        finally:
            self._coop_gate_suspend = saved
        return True

    def _exit_confirm_button(self):
        """通用退出确认弹窗单帧识别：确定/确认钮与退出/离开/返回类正文同帧在场
        才返回按钮（排除游戏级与消费类弹窗，帧一致性口径与战斗版
        _exit_confirmation 相同——战斗正文的场景由调用方传自己的识别器）。"""
        frame = self.frame
        if frame is None:
            return None
        buttons = self.ocr(match=re.compile('^(?:确定|确认)$'),
                           box=self.box_of_screen(0.35, 0.51, 0.85, 0.78), frame=frame)
        if not buttons or self.frame is not frame:
            return None
        prompt = ''.join(hit.name for hit in
                         self.ocr(box=self.box_of_screen(0.29, 0.33, 0.73, 0.54), frame=frame))
        if not re.search(r'退出|离开|返回', prompt) or re.search(r'游戏|客户端|消耗|购买', prompt):
            return None
        return buttons[0]

    def _exit_via_back_confirm(self, landed=None, *, back='Back', back_box=None,
                               back_time_out=2, time_out=3, dialog=None):
        """点左上角返回钮快速退出当前页面（突破退四同款节奏）：模板定位点钮短停
        0.1s，确认弹窗与落地谓词并轮询，谁先出现走谁——退出不弹窗的页面不空烧
        等待窗。全程暂挂协作邀请门禁（邀请弹窗会顶掉确认框拖慢退出，退四实测）。

        dialog 缺省用通用退出问法识别器 _exit_confirm_button；战斗内退出的
        正文更严格（_exit_confirmation），由调用方传入。landed 传落地谓词时
        返回 True 表示落地页已确认；缺省返回 True 表示已点确认钮。返回钮不可见
        或到点两者都未出现返回 False，收尾由调用方处置。"""
        if dialog is None:
            dialog = self._exit_confirm_button
        saved = getattr(self, '_coop_gate_suspend', False)
        self._coop_gate_suspend = True
        try:
            if not self.wait_click_feature(back, threshold=0.7,
                                           box=back_box or self.B(back),
                                           raise_if_not_found=False,
                                           time_out=back_time_out, after_sleep=0.1):
                return False

            def observe():
                if landed and landed():
                    return 'landed'
                return dialog()

            hit = self.wait_until(observe, time_out=time_out, settle_time=0,
                                  post_action=lambda: self.sleep(0.4))
            if not hit:
                return False
            if hit == 'landed':
                return True

            def click_confirm():
                # 补点时重新定位确认钮（click_entry_confirm 约定）
                again = dialog()
                if again:
                    self.click_box(again, after_sleep=0.5)

            # 通用补点框架：以「确认弹窗消失」为消失类信号，未生效自动补点
            confirmed = self.click_entry_confirm(
                click_confirm,
                entered=lambda: dialog() is None,
                window=2, attempts=2, poll_range=(0.4, 0.5), signal='disappear')
            if landed:
                return bool(confirmed and self.wait_until(landed, time_out=4, settle_time=0,
                                                          raise_if_not_found=False,
                                                          post_action=lambda: self.sleep(0.4)))
            return confirmed
        finally:
            self._coop_gate_suspend = saved

    def _dismiss_top_right_cancel(self):
        """点击右上角红叉关闭弹窗（命中 True）。

        透明背景弹窗（归席补给等）页：左上返回/主页按钮透过弹窗模板照样命中、点击却被
        弹窗吞掉，只有右上红叉真正关页——归席补给实帧两枚红叉模板全中（Daily_New_Cancel
        0.81/Cancel_Old 0.85 @中心 (0.856,0.197)，X 左缘 0.829，框须放宽到 x≥0.80 才罩住）。
        红叉 Art 有光效起伏，阈值取 0.75（红叉页负样本 ≤0.50，两侧留余量）。"""
        if btns := self.find_feature(['Daily_New_Cancel', 'Cancel_Old'],
                                     box=self.box_of_screen(0.70, 0.05, 1.0, 0.30),
                                     threshold=0.75):
            self.click_rect_random(btns[0], after_sleep=1)
            self.log_info('点击右上角红叉关闭弹窗')
            return True
        return False

    def _back_home_after_task(self):
        """任务收尾回主页：已检出被挤下线时直接跳过；若被手动停止打断则补试一次后原样上抛停止异常。"""
        if _get_kicked_offline(type(self)):
            self.log_info("已检测到被挤下线，跳过收尾回主页")
            return
        try:
            self.Back_Home()
        except TaskDisabledException:
            self.log_info("收尾回主页被停止打断，补试一次后停止")
            try:
                self.Back_Home()
            except Exception:
                self.log_warning("收尾回主页补试也被打断，不再重试")
            raise
        except Exception as e:
            # 收尾期首次检出被挤下线时直接上抛，避免在失效窗口上继续重试
            if _get_kicked_offline(type(self)):
                raise
            self.log_info(f"收尾回主页被打断（{type(e).__name__}），补试一次")
            try:
                self.Back_Home()
            except Exception:
                self.log_warning("收尾回主页补试也被打断，不再重试")

    def _back_home_if_away(self):
        """收尾回主页：打完的各流程多半已自行回庭院，进页失败、战斗中途失败这类提前退出时人还停在
        副本页，补回一次；已在主页不动作。收尾时认不出当前页面就只写日志，不上抛——免得盖掉
        任务本身的返回值或异常。"""
        try:
            away = not self._home_visible()
        except TaskDisabledException:
            raise
        except Exception as e:
            self.log_warning(f"收尾时认不出当前页面（{type(e).__name__}），不回主页")
            return
        if away:
            self._back_home_after_task()

    # 场景页左上角的返回/退出键：闲庭的庭院、战斗准备页、战斗中、集结页是同一颗米色回转箭头
    # （模板 Home_Idle_Back，中心 (0.027,0.045)）。主页、大厅、探索地图和各个列表上都没有它
    SCENE_BACK_BOX = (0.01, 0.02, 0.10, 0.11)

    def _click_scene_back(self):
        """人停在没有主页按钮的场景页上（闲庭的庭院、战斗准备页、战斗中、集结页）时点左上角的
        返回/退出键，读到才点。准备页和闲庭点了直接回庭院；战斗中会弹退出确认，由调用方按退出问法收。"""
        button = self.find_one('Home_Idle_Back', threshold=0.7, box=self.box_of_screen(*self.SCENE_BACK_BOX))
        if not button:
            return False
        self.click_rect_random(button, after_sleep=1)
        self.log_info('点击左上角的返回键')
        return True

    def _exit_running_battle(self):
        """回主页时人还在战斗里：点左上角的退出键，弹窗正文写着退出战斗/挑战才点确定（口径同战斗内
        退出，见 BattleEntryMixin._exit_via_topleft_confirm）。不在战斗里、或没弹退出确认（战斗刚好
        打完了、正文对不上）的返回 False，交给后面的通用步骤。"""
        in_battle = getattr(self, 'battle_controls_visible', None)
        if not in_battle or not in_battle():
            return False
        self.log_info("战斗还没打完，先退出战斗再回主页")
        return bool(self._exit_via_topleft_confirm())

    def Back_Home(self):
        """返回主页：先试关右上红叉弹窗（透明背景弹窗页左上按钮点了无效，见
        `_dismiss_top_right_cancel`）；人还在战斗里的先退出战斗；再依次主页按钮（连点两次防死点击）、
        返回按钮、场景页左上角的返回键，每阶段失败后补试红叉；仍失败进入循环消弹窗，最后等待重连或
        重启游戏，返回是否成功。"""
        self.log_info('开始返回主页')
        # 记录回主页次数并缓存当前帧留证
        self._bump('home')
        self.remember_frame()
        if self._dismiss_top_right_cancel() and self.In_Home():
            return True
        if self._exit_running_battle() and self.In_Home():
            return True
        if btns := self.find_feature('Home_Button', box=self.B('Home_Button'), threshold=0.8):
            # 主页按钮连点两次（转场/首帧会吞 PostMessage 点击，实机偶发「点了没反应」，
            # 第二发落定后生效）；每发后消确认弹窗再探测主页
            for attempt in range(2):
                if attempt:
                    btns = self.find_feature('Home_Button', box=self.B('Home_Button'), threshold=0.8)
                    if not btns:
                        break
                self.click_rect_random(btns[0])
                self.log_info('点击主页按钮')
                self._dismiss_exit_confirm()
                if self.In_Home():
                    return True
                self._dismiss_exit_confirm()
                self.sleep(0.6)
            # 连点两发都没回主页：多为透明弹窗吞点击（归席补给实机复盘），红叉收掉再探
            if self._dismiss_top_right_cancel() and self.In_Home():
                return True
        self.sleep(0.3)
        if btns := self.find_feature('Back', box=self.B('Back'), threshold=0.8):
            self.click_rect_random(btns[0])
            self.log_info('点击返回按钮')
            self._dismiss_exit_confirm()
            if self.In_Home():
                return True
            if self._dismiss_top_right_cancel() and self.In_Home():
                return True
            self._dismiss_exit_confirm()
        self.sleep(0.3)
        if self._click_scene_back():
            self._dismiss_exit_confirm()
            if self.In_Home():
                return True
            self._dismiss_top_right_cancel()
            self._dismiss_exit_confirm()
        self.sleep(0.3)
        if btns := self.find_feature('Home_Button', box=self.B('Home_Button'), threshold=0.8):
            self.click_rect_random(btns[0])
            self.log_info('点击主页按钮')
            self._dismiss_exit_confirm()
            if self.In_Home():
                return True
            self._dismiss_exit_confirm()
        if self.Back_Home_loop():
            return True
        self.log_warning("无法回到主页，尝试恢复登录")
        if not self._wait_for_login(time_out=60):
            self.log_warning("出现未知错误，准备重启游戏")
            if not self.restart_game() or not self._wait_for_login():
                self.log_warning("无法恢复，请手动查看情况", notify=True, screenshot=True)
                self.dump_evidence("无法恢复")
                return False
        return self.In_Home() or self.Back_Home_loop()

    def Back_Home_loop(self):
        """循环关闭弹窗并点击返回或主页按钮，直到回到主页或超时。"""
        self.log_info('未能返回主页，进入循环重试')

        cancel_box = self.box_of_screen(0.5, 0, 1, 0.5)

        def try_back():
            # 合并扫描新旧弹窗关闭按钮；主页按钮优先于返回按钮（与 Back_Home 顶层
            # 口径一致：页面同时有两钮时一步直达主页，不逐级返回）
            if btns := self.find_feature(['Daily_New_Cancel', 'Cancel_Old'],
                                         box=cancel_box, threshold=0.8):
                self.click_rect_random(btns[0])
                self.log_info('关闭弹窗')
                return
            elif self._dismiss_exit_confirm(time_out=1):
                return
            elif btns := self.find_feature('Home_Button', box=self.B('Home_Button'), threshold=0.8):
                self.click_rect_random(btns[0])
                self.log_info('点击主页按钮')
            elif btns := self.find_feature('Back', box=self.B('Back'), threshold=0.8):
                self.click_rect_random(btns[0])
                self.log_info('点击返回按钮')
            elif self._click_scene_back():
                pass                                     # 场景页（闲庭、准备页、战斗中）左上角的返回键，日志在里头
            else:
                # 结算停靠页救援：tip 在场先盲点点掉（该页主页/返回钮全 MISS）
                if self.ocr(match=self.CONTINUE_TIP_RE,
                            box=self.box_of_screen(*self.CONTINUE_TIP_BOX)):
                    self.click_rect_random(self.CONTINUE_TAP_RECT)
                    self.log_info('点掉结算「点击屏幕继续」')
                    return
                # 兜底点击左上空白处，处理可能的战斗失败结算界面
                self.click_relative(0.2, 0.2, after_sleep=0.1)
                self.click_relative(0.2, 0.2, after_sleep=0.1)
        return self.wait_until(
            self.In_Home,
            time_out=40,
            post_action=try_back,
            raise_if_not_found=False,
        )

    def reset(self):
        """经阴阳寮重置庭院视角，确认返回庭院后才完成。入口识别与 enter_lodge
        同源（mask 模板+文案兜底）——裸模板 0.7 在换肤底栏下持续失配，曾致
        探索收尾「找不到阴阳寮入口」连败 72 次、空转 3 小时。"""
        self.log_info("尝试从阴阳寮返回主页")
        hit = self._find_lodge_entry()
        if not hit:
            self.log_warning("找不到阴阳寮入口")
            return False
        self.info_set("步骤", "进入阴阳寮")
        self.click_box(hit, after_sleep=1)
        if not self.wait_click_feature('Home_Button', threshold=0.8, box=self.B('Home_Button'),
                                       after_sleep=2, time_out=5, raise_if_not_found=False):
            return False
        return self._home_visible()

    def in_store(self):
        self.log_info('检测是否在商店页面')
        if self.find_one(
            ['Gift_Store', 'Grocery_Store'],
            threshold=0.8, box=self.box_of_screen(0, 0.8, 1, 1)
        ):
            self.log_info('当前位于商店页面')
            self.sleep(1)
            return True
        return False
