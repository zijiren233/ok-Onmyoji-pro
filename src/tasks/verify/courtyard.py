"""庭院加成、休息动作和滑动输入验证。"""
import time
import cv2
import numpy as np
from src.tasks.verify.mixin import VerifyTask


class VerifyBuffState(VerifyTask):
    OWNER_SETTINGS = ("Buff Enable",)
    ICON, SECTION, TITLE = "⚡", "加成", "加成面板状态（只看不改）"
    DESC = "在主页（庭院）打开加成面板，逐项报告黄牌/红牌比例与开关判定并截图，然后关面板。不点任何开关。"
    # 强依赖先勾选「Buff Enable」（默认空=必失败），不进全量自检；点名运行前先配置加成
    IN_ALL = False

    def verify(self):
        self.in_home_and_back()
        if not self._need_buffs():
            return False
        rows = self._open_buff_panel(self.config["Buff Enable"])
        if not self.check("打开加成面板并识别到加成行", rows, "" if rows is None else f"{len(rows)} 行"):
            self.Back_Home()
            return False
        self.snapshot("加成面板")
        for name in self.config["Buff Enable"]:
            match = next((r for r in rows if name in r.name), None)
            if not self.check(f"面板里有「{name}」", match is not None):
                continue
            state, yellow, red, _, _ = self._buff_state(match)
            self.log_info(f"  「{name}」黄牌比例={yellow:.2f} 红牌比例={red:.2f} → "
                          f"{'开启中' if state is True else ('未开启' if state is False else '无法识别')}")
        self._close_buff_panel(self.config["Buff Enable"])
        self.back_home_checked()
        return self.passed


class VerifyBuffOpen(VerifyTask):
    OWNER_SETTINGS = ("Buff Enable",)
    ICON, SECTION, TITLE = "⚡", "加成", "开启加成（从主页）"
    DESC = "在主页（庭院）直接开启配置里勾选的加成，再重读面板核对确实全部开启。会实际开启限时加成。"
    # 会实际开启限时加成（异常中断会残留开启状态），且默认 Buff Enable 为空必失败，不进全量自检
    IN_ALL = False

    def verify(self):
        self.in_home_and_back()
        if not self._need_buffs():
            return False
        self.check("open_buff 执行完成", self.open_buff(self.config["Buff Enable"]))
        self._check_buffs("开启后复查", True)
        return self.passed


class _VerifyBuffCloseBase(VerifyTask):
    OWNER_SETTINGS = ("Buff Enable",)

    def _close_and_check(self):
        if not self._need_buffs():
            return False
        self.close_buff_after_task()
        self._check_buffs("关闭后复查", False)
        return self.passed


class VerifyBuffClose(_VerifyBuffCloseBase):
    ICON, SECTION, TITLE = "⚡", "加成", "关闭加成（从主页）"
    DESC = "与正式任务收尾完全相同的 close_buff_after_task 流程，之后重读面板核对确实全部关闭。"
    # 强依赖先勾选「Buff Enable」（默认空=必失败），不进全量自检
    IN_ALL = False

    def verify(self):
        self.in_home_and_back()
        return self._close_and_check()


class VerifyBuffCloseHere(_VerifyBuffCloseBase):
    ICON, SECTION, TITLE = "⚡", "加成", "关闭加成（从当前位置，不先回主页）"
    DESC = ("先手动切到任意非主页位置再运行（章节场景/突破页/式神录/加成面板等），"
            "验证 close_buff_after_task 自带的 Back_Home 能否恢复并关闭加成。")
    IN_ALL = False    # 交互型验证项：需手动切到非主页位置才能跑；全量自检不含加成关闭
                      # （VerifyBuffClose 同为 IN_ALL=False，均需先勾选 Buff Enable）

    def verify(self):
        self.log_info("运行前主页探测: %s（False 是预期的：本项专门验证从非主页恢复）" % self._home_visible())
        return self._close_and_check()


class VerifyBuffToggle(_VerifyBuffCloseBase):
    ICON, SECTION, TITLE = "⚡", "加成", "加成开启→关闭往返"
    DESC = "循环 N 轮：开加成→复查全部开启→关加成→复查全部关闭。默认 2 轮，用来压测开关判定是否稳定。"
    # 压测型（反复实际开关限时加成），且默认 Buff Enable 为空必失败，不进全量自检
    IN_ALL = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({"往返次数": 2})
        self.config_type.update({"往返次数": {"min": 1, "max": 50}})
        self.config_description.update({"往返次数": "开启→关闭 往返几轮"})

    def verify(self):
        if not self._need_buffs():
            return False
        rounds = max(1, int(self.config.get("往返次数", "2") or 2))
        for i in range(rounds):
            self.in_home_and_back()
            self.open_buff(self.config["Buff Enable"])
            self._check_buffs(f"第{i + 1}轮开启后", True)
            self.close_buff_after_task()
            self._check_buffs(f"第{i + 1}轮关闭后", False)
        return self.passed


class _VerifyIdleBase(VerifyTask):
    ACTION = ""
    CHAT_OK = ("ok", "closed_by_collapse")

    def verify(self):
        self.in_home_and_back()
        t0 = time.time()
        action, status = self.idle_humanize(force=self.ACTION or True)
        self.check("动作被执行", action is not None, f"action={action} status={status}")
        if action == "chat":
            self.check("聊天面板打开并成功关闭", status in self.CHAT_OK,
                       {"not_opened": "点了气泡但没识别到频道标签列——气泡坐标 (0.943,0.045) 需校准，看 verify_shots/ 里的截图",
                        "left_open": "气泡和「◀」都没关上面板——看 verify_shots/ 里的截图"}.get(status, status))
            self.check("收尾后面板确实是关着的", not self.chat_panel_open(1.0))
        elif action == "shikigami":
            self.check("式神录进入后返回", status == "entered", status)
        self.back_home_checked("动作后")
        self.log_info(f"耗时 {time.time() - t0:.1f} 秒")
        return self.passed


class VerifyIdleChat(_VerifyIdleBase):
    ICON, SECTION, TITLE, ACTION = "🐟", "摸鱼", "开聊天围观", "chat"
    DESC = "停在主页运行。点右上角聊天气泡→OCR 确认面板→围观→收起→确认已关。面板打开时会自动截图。"


class VerifyIdleWander(_VerifyIdleBase):
    ICON, SECTION, TITLE, ACTION = "🐟", "摸鱼", "庭院闲逛", "wander"
    DESC = "停在主页运行。在角色右侧空地点 1~2 下让角色走动。"


class VerifyIdleShikigami(_VerifyIdleBase):
    ICON, SECTION, TITLE, ACTION = "🐟", "摸鱼", "瞄一眼式神录", "shikigami"
    DESC = "停在主页运行。从底栏进式神录看一眼再 Back 退出。"


class VerifyIdleStare(_VerifyIdleBase):
    ICON, SECTION, TITLE, ACTION = "🐟", "摸鱼", "原地发呆", "stare"
    DESC = "停在主页运行。原地等待 12~40 秒，确认等待期间停止按钮可正常生效。"
    IN_ALL = False


class VerifyIdleRandom(_VerifyIdleBase):
    ICON, SECTION, TITLE = "🐟", "摸鱼", "随机摸鱼一个（真实概率）"
    DESC = "停在主页运行。按正式任务同样的概率随机挑一种摸鱼动作立即执行（不看时间间隔）。"
    # 25% 概率抽中纯等待 stare（已明确排除出全量自检），且与前三项摸鱼动作重复，不进全量自检
    IN_ALL = False


class VerifySwipeMessages(VerifyTask):
    """后台消息滑动验证：在主页空地执行窗口消息拖动，以相位相关测得画面位移。

    位移 >= 40px 判定窗口消息滑动有效（量级门槛沿用旧对照项的基准线标准）。
    后台滑动实现见 SwipeBackendMixin._swipe_via_messages。
    """
    ICON, SECTION, TITLE = "⌨", "输入", "后台消息滑动（主页空地拖动）"
    DESC = ("在主页空地上做一次后台消息拖动（不占鼠标、不抢焦点），测画面位移判断窗口消息滑动是否有效。"
            "无效时依赖滑动的页面（章节地图等）无法正常操作。")
    IN_ALL = False    # 会拖动主页画面且结论需人工查看，不进全量自检

    _DRAG = (0.66, 0.60, 0.46, 0.60)   # 主页角色右侧空地（与摸鱼闲逛同一片区域），向左拖 0.2 屏

    def _scene_shift(self, a, b):
        """画面主体（去掉四周固定 UI）从 a 到 b 的位移：相位相关，返回 (dx, dy)。"""
        h, w = a.shape[:2]
        y0, y1, x0, x1 = int(h * 0.16), int(h * 0.80), int(w * 0.10), int(w * 0.90)
        g1 = cv2.cvtColor(a[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY).astype(np.float32)
        g2 = cv2.cvtColor(b[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY).astype(np.float32)
        win = cv2.createHanningWindow((g1.shape[1], g1.shape[0]), cv2.CV_32F)
        dx, dy = cv2.phaseCorrelate(g1, g2, win)
        return dx, dy

    def verify(self):
        self.in_home_and_back()
        if not self.check("当前在主页", self._home_visible()):
            return self.passed
        base = self.next_frame()
        self.snapshot("后台消息滑动-拖动前")
        # swipe() 接收像素坐标，将相对比例 _DRAG 换算为像素
        h, w = self.frame.shape[:2]
        dx1, dy1, dx2, dy2 = self._DRAG
        self.swipe(int(dx1 * w), int(dy1 * h), int(dx2 * w), int(dy2 * h), duration=0.5)
        self.sleep(1.5)                                     # 等镜头跟稳
        after = self.next_frame()
        self.snapshot("后台消息滑动-拖动后")
        dx, dy = self._scene_shift(base, after)
        self.log_info(f"后台消息拖动：画面位移 ({dx:.0f}, {dy:.0f}) 像素")
        ok = abs(dx) >= 40
        self.check("后台消息拖动让画面位移（≥ 40px）", ok,
                   "" if ok else "本环境窗口消息滑动无效，依赖滑动的页面（章节地图等）无法正常操作；"
                                 "verify_shots 里有拖动前后的图")
        return self.passed
