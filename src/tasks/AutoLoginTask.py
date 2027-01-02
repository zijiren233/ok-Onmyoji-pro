from src.tasks.BaseOmjTask import BaseOmjTask
from ok import TriggerTask


class AutoLoginTask(TriggerTask, BaseOmjTask):
    """后台自动登录任务：定时检测登录状态并在未登录时尝试进入游戏。"""

    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
后台触发（每 5 秒）：停在登录界面时连续尝试进入游戏（至多 10 轮），仍进不去就重启；
已在场景中时只置位登录态。每次应用启动强制关闭（不记住上次勾选），需手动开启。
## 要点
- 登录成功后重试计数归零，避免实例跨轮复用残留；
- 手动任务失败标志由「自动恢复」消费，登录检测只更新登录状态。"""
    FLOW_CHART = [
        ("start", "触发：自动登录（每 5 秒）"),
        ("dec", "已登录?", [
            ("是", [("step", "跳过登录检查")]),
            ("否", [
                ("dec", "已在游戏场景?", [
                    ("是", [("step", "置位登录态")]),
                    ("否", [
                        ("loop", "至多 10 轮尝试进入", [
                            ("step", "走登录页链路（log_page）", "成功 → 计数归零并结束本轮"),
                        ]),
                        ("dec", "仍未登录?", [
                            ("是", [("step", "重启游戏")]),
                            ("否", []),
                        ]),
                    ]),
                ]),
            ]),
        ]),
        ("end", "结束"),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # 默认关：on_create 每次启动强制关闭（不记住上次勾选），声明默认与实际行为对齐
        self.default_config = {'_enabled': False}
        self.trigger_interval = 5
        self.count = 0
        self.name = "自动登录"
        self.description = "游戏启动后自动检测并完成登录"

    def on_create(self):
        super().on_create()
        self._enabled = False
        self._app.my_app.logged_in = False  # 每次启动强制重置（实例级登录态）

    def run(self):
        self._humanize_reset()
        if self.logged_in:
            self.log_debug("当前已登录，跳过登录检查")
        elif self.base_scene():
            self.logged_in = True
        else:
            while self.count < 10 and self.logged_in is False:
                self.count += 1
                if self.log_page():
                    self.count = 0  # 登录成功后归零，避免实例跨轮复用残留计数
                    return True
            self.count = 0
            if self.logged_in:
                # 「切换账号/右侧竖条」恢复路径只置位 logged_in 不返回 True：
                # 这里收口，避免把刚恢复的会话误重启
                return True
            self.restart_game()
