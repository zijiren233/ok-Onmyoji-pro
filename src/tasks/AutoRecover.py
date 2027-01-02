from src.tasks.BaseOmjTask import BaseOmjTask
from ok import TriggerTask


class AutoRecover(TriggerTask, BaseOmjTask):
    """后台自动恢复任务：检测任务失败标志，尝试返回庭院并续跑待执行任务。"""

    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
后台触发（每 20 秒）：检测任务失败标志，尝试返回庭院并按失败来源恢复——
调度任务失败只清标志交还调度器；手动任务失败按待执行列表续跑，
同一任务连续失败 2 次跳过不再执行。每次应用启动强制关闭（不记住上次勾选），需手动开启。
## 要点
- 未登录时先等登录完成再恢复；
- 返回庭院连续两次失败 → unexpected_error 兜底判定或直接重启游戏；
- 续跑中途再次失败时，剩余任务保留到下一轮恢复继续。"""
    FLOW_CHART = [
        ("start", "触发：自动恢复（每 20 秒）"),
        ("dec", "有失败标志（手动/调度）且已登录?", [
            ("否", [("step", "无事可做（或等登录完成后再恢复）")]),
            ("是", [
                ("loop", "至多 2 次尝试返回庭院", [
                    ("step", "仍失败 → unexpected_error 兜底或重启游戏，本轮结束"),
                ]),
                ("dec", "失败来源?", [
                    ("调度任务", [("step", "只清失败标志，交由调度器按原计划处理")]),
                    ("手动任务", [
                        ("loop", "按待执行列表续跑", [
                            ("step", "单任务连续失败 2 次 → 跳过并清计数"),
                            ("step", "单任务再次失败 → 剩余任务留到下轮恢复"),
                        ]),
                        ("step", "清标志收尾"),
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
        self.trigger_interval = 20
        self.trigger_count = 0
        self.name = "自动恢复"
        self.description = "任务失败后自动返回庭院并重试待执行任务"

    def on_create(self):
        super().on_create()
        self._enabled = False

    def run(self):
        self._humanize_reset()
        need = self.onetime_failed or self.schedule_failed
        self.log_info(f"失败状态检查：手动任务={self.onetime_failed}，"
                      f"调度任务={self.schedule_failed}，失败任务={self.failed_task}")
        if not self.logged_in:
            self.log_info("未登录，等待登录完成后再恢复")
            return False
        if not need:
            return False
        # ── 恢复环境 ──
        for i in range(2):
            if self.in_home_and_back():
                break
            self.log_info(f"返回庭院第 {i+1} 次失败")
        else:
            if self.unexpected_error():
                return True
            self.log_info("恢复失败，重启游戏")
            self.restart_game()
            return True

        # ── 环境正常，按失败来源分流处理 ──
        if self.schedule_failed:
            # 调度失败时仅清标志，由调度器按原计划处理
            self.log_info("调度任务失败已恢复，交由调度器处理")
            self._clear_flags()
            return True

        # 手动任务失败 → 续跑待执行列表
        return self._handle_onetime_retry()

    def _handle_onetime_retry(self):
        """依次执行 pending_tasks（含失败任务及后续任务）。"""
        pending = list(self._app.my_app.pending_tasks)
        self._app.my_app.pending_tasks = []

        if not pending:
            self.log_warning("待续跑任务列表为空，无法重试")
            self._clear_flags()
            return True

        for i, (order, name) in enumerate(pending):
            count = self._app.my_app.fail_count.get(name, 0)
            if count >= 2:
                self.log_warning(f"[{name}] 已连续失败 2 次，跳过不再执行")
                self._app.my_app.fail_count[name] = 0
                continue

            self.log_info(f"[{order}] {name} 开始续跑")
            self._clear_flags()
            ok = self._retry_task(name)

            if not ok:
                new_count = self._app.my_app.fail_count.get(name, 0)
                if new_count >= 2:
                    self.log_warning(f"[{name}] 第二次执行失败，跳过不再执行")
                    self._app.my_app.fail_count[name] = 0
                    continue
                else:
                    # 未达上限，保留剩余任务等下轮恢复再试
                    self._app.my_app.pending_tasks = pending[i:]
                    self.log_info(f"[{name}] 再次失败，剩余 {len(pending[i:])} 个任务等待下轮恢复")
                    return True

        self._clear_flags()
        self.log_info("所有待续跑任务执行完成")
        return True

    def _retry_task(self, name):
        """按任务名重新构造并安全运行指定子任务。"""
        from src.globals import TASK_MAP
        task_cls = TASK_MAP.get(name)
        if task_cls is None:
            self.log_warning(f"未找到任务: {name}")
            return False
        t = task_cls(self.executor, self._app)
        t.after_init(executor=self.executor, scene=self.scene)
        # BaseTask 默认 _enabled=False，显式置 True 以确保子任务内作息等待等循环正常运行
        t._enabled = True
        return t.run_safe()
