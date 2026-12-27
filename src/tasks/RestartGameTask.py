from src.tasks.BaseOmjTask import BaseOmjTask


class RestartGameTask(BaseOmjTask):
    """重启游戏：通过 ADB 强制停止并重新启动阴阳师。"""

    README = """## 任务说明
通过 ADB 重启模拟器或安卓设备中的阴阳师，可用于恢复卡死或黑屏的游戏。
重新打开游戏后，任务会处理登录页面和公告。120 秒内进入主页、庭院或探索场景即完成，超时会通知并保存截图。"""
    FLOW_CHART = [
        ("start", "重启游戏"),
        ("step", "停止并重新打开阴阳师"),
        ("step", "进入游戏，关闭登录公告"),
        ("dec", "120 秒内进入游戏场景？", [
            ("是", [("step", "重启完成")]),
            ("否", [("step", "通知并保存截图")]),
        ]),
        ("end", "结束"),
    ]
    # 重启失败时游戏可能还没起来，起来也可能停在探索场景：收尾不去碰回主页（见 README）
    RETURN_HOME_AFTER = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "其他-重启游戏"
        self.description = "强制停止阴阳师并重新启动"

    def run(self):
        self._humanize_reset()
        if self.restart_game():
            # restart_game 只表示进程已拉起，需确认真正进入场景才算成功
            if self._wait_for_login():
                self.log_info("游戏重启成功", notify=True)
                return True
            self.log_warning("游戏已重启但 120 秒内未确认进入场景，请人工查看", notify=True, screenshot=True)
            return False
        self.log_error("游戏重启失败")
        return False
