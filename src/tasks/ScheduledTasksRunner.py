"""计划任务引擎：轮询 schedule.json，到期的调度行按优先级依次执行。

与编辑面板（src/ui/ScheduleTab.py）只通过 src/scheduler_model.py 读写同一份
schedule.json 通信，互不引用——面板改行即时生效，引擎只认磁盘上的最新数据。

调度语义：
- 到期（now ≥ next_run）→ 先写回 last_run 并把 next_run 推进到下一个 cron 时刻
  （按触发时刻计算，不随执行时长漂移），再启动子任务；错过期补跑一次、不叠加；
- 同轮多行到期按 (优先级, 行序) 执行，数字越小越先；
- 行可指定「配置档案」：启动前把档案逐键写回任务配置（与 GUI 应用档案同语义，运行后保留）；
- 作息（夜间休息窗/每日活跃上限）拦截不推进 next_run；未登录等待登录后下一轮再试。
"""
from datetime import datetime

import random

from ok import TaskDisabledException, TriggerTask
from src import scheduler_model as sm
from src.globals import TASK_MAP
from src.tasks.BaseOmjTask import BaseOmjTask
from src.task_profiles import profile_store
from src.task_settings import configure_active_hours


class ScheduledTasksRunner(TriggerTask, BaseOmjTask):

    # ── 任务说明与流程图：GUI「流程」页签渲染 ──
    README = """## 任务说明
计划任务引擎：在「计划任务」面板里添加调度行（任务 + cron 计划 + 优先级 + 可选配置档案），
本引擎后台轮询，到期的行按优先级依次执行。每次应用启动默认关闭，需手动开启开关。
## 调度语义
- 面板顶部可维护多套「方案」，每套方案各自一组计划行；同一时刻只执行生效方案，
  切换方案时其启用行的下次触发从当前时间重新计算，执行中切换则本轮剩余行作罢；
- cron 计划 5 段（分 时 日 月 周），面板里有可视化构造与中文描述、未来 5 次预览；
- 到期先推进下次触发时间（按 cron 从触发时刻算，不随执行时长漂移）再执行；
  错过的计划补跑一次、不叠加；
- cron 非法或永不触发（如 2 月 31 日）的行会「停摆」（空排期）并推送提醒，绝不兜底执行；
- 同轮多行到期按优先级（数字小者优先）依次执行；
- 行指定「配置档案」时，启动前把该档案写回任务配置（运行后保留，与手动应用档案一致）；
  档案已被删除时跳过该次触发、记失败并推送提醒（绝不拿任务当前配置执行）；
- 行修改即时生效（引擎每轮直读磁盘）。「立即运行」= 面板把该行的下次触发拨到现在。
## 宏观作息（默认关闭）
- 夜间休息窗（如 2:00-8:00）与每日活跃上限内不启动到期任务、不推进下次触发时间
  （休息期间也不会反复点击登录界面）；
- 同一行连续失败 3 次推送一次、之后每 10 次再提醒；引擎被停止立即中断，不推进任何行。"""
    FLOW_CHART = [
        ("start", "启动：计划任务引擎（每 N 秒轮询调度数据）"),
        ("step", "取生效方案；启用行排期缺失且 cron 合法 → 补算下次触发"),
        ("dec", "作息窗内?", [
            ("是", [("step", "暂不启动任何到期任务，等待作息结束（不推进排期）")]),
            ("否", [
                ("step", "未登录 → 等登录（120s，超时报失败）"),
                ("loop", "每轮：取启用的到期行，按 (优先级, 行序) 排序", [
                    ("dec", "引擎已被停止 / 用户切换了生效方案?", [
                        ("是", [("note", "本轮剩余行作罢，不推进任何行")]),
                        ("否", [
                            ("dec", "任务存在 / cron 可触发 / 档案存在?", [
                                ("否", [
                                    ("step", "跳过本次触发：记失败并推进排期（防每轮重试）", "首次推送提醒，之后每 10 次再提醒"),
                                ]),
                                ("是", [
                                    ("step", "写回上次运行时间，下次触发 = cron 的下一个时刻", "按触发时刻计算，不随执行时长漂移"),
                                    ("dec", "行指定配置档案?", [
                                        ("是", [
                                            ("step", "把档案逐键写回任务配置（运行后保留）"),
                                        ]),
                                        ("否", []),
                                    ]),
                                    ("step", "启动子任务执行"),
                                    ("dec", "执行失败?", [
                                        ("是", [
                                            ("step", "该行连续失败计数 +1，结果记为失败", "第 3 次推送、之后每 10 次再提醒"),
                                        ]),
                                        ("否", [
                                            ("step", "计数清零，结果记为成功"),
                                        ]),
                                    ]),
                                ]),
                            ]),
                        ]),
                    ]),
                ]),
                ("end", "本轮轮询结束"),
            ]),
        ]),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "计划任务引擎"
        self.description = "按「计划任务」面板里的 cron 计划自动执行任务（优先级/配置档案/立即运行）"
        self.trigger_count = 0
        self._sched_rest_log = ''
        # 默认关：on_create 每次启动强制关闭（不记住上次勾选），声明默认与实际行为对齐
        self.default_config = {'_enabled': False}
        self.default_config.update({"轮询间隔(秒)": 1,
                                    "Rest Window": "", "Daily Active Hours": 0, "Long Rest Minutes": 120})
        self.config_type["轮询间隔(秒)"] = {"min": 1, "max": 600}
        configure_active_hours(self.config_type)
        self.config_description.update({
            "轮询间隔(秒)": "检查间隔，默认 1 秒",
            "Rest Window": "夜间休息窗（默认空=不用）：如 2:00-8:00，处在这个时段内不启动到期任务，留到时段结束后再跑",
            "Daily Active Hours": "每日活跃上限（小时，默认 0=不限）：当天经本引擎运行的子任务累计时长达标后长休息一次",
            "Long Rest Minutes": "达到每日活跃上限后的长休息时长（分钟）",
        })

    def enable(self):
        super().enable()
        if self.executor.device_manager and not self.executor.device_manager.device_connected():
            self._app.start_controller.start()
        self.executor.start()

    def on_create(self):
        super().on_create()
        self.trigger_interval = self.config.get("轮询间隔(秒)", 1)
        # 每次启动强制关闭，不记住上次勾选状态
        self._enabled = False
        self.config['_enabled'] = False

    # ==================== 主循环 ====================

    def run(self):
        self._humanize_reset()
        self.trigger_count += 1
        folder = self._config_folder()
        plan = sm.active_plan(config_folder=folder)
        plan_id = plan["id"]
        rows = [r for r in plan.get("rows", [])
                if isinstance(r, dict) and r.get("enabled") and r.get("task")]
        # 排期自愈：启用行 next_run 为空但 cron 合法 → 补算写回（旧数据/导入残留）；
        # cron 非法的停摆行 compute 返回 None，保持空排期不误触发
        for row in rows:
            if not sm.parse_time(row.get("next_run", "")):
                next_run = sm.fmt_time(sm.compute_next_run(row))
                if next_run:
                    sm.update_row_in_plan(plan_id, row["id"], {"next_run": next_run}, expected=row,
                                          config_folder=folder)
        due = [(i, r) for i, r in enumerate(rows) if self._is_due(r)]
        if not due:
            return False
        # 作息窗先于登录等待：休息期间不要反复点击登录界面（行不推进，窗结束后自然执行）
        blocked, why = self.humanize_schedule_blocked()
        if blocked:
            if self._sched_rest_log != why:
                self._sched_rest_log = why
                self.log_info(f"作息：{why}，暂不启动任何到期任务", notify=True)
            return False
        if self.logged_in is False:
            self.log_info("未登录，等待进入游戏主页")
            if not self._wait_for_login():
                self.log_warning("登录失败，请检查环境")
                return False
        # 优先级数字小者优先，同优先级按行序（enumerate 固定序号；rows.index 对重复行会取错位）
        for _, row in sorted(due, key=lambda p: (self._as_int(p[1].get("priority")), p[0])):
            if not self.enabled:
                break
            plan = sm.active_plan(config_folder=self._config_folder())
            if plan["id"] != plan_id:
                self.log_info("生效方案已切换，本轮剩余到期行不再执行")
                break
            current = next((item for item in plan["rows"] if item["id"] == row["id"]), None)
            if current and current.get("enabled") and current.get("task") and self._is_due(current):
                self._run_due_row(current, plan_id)
        return True

    @staticmethod
    def _as_int(value):
        try:
            return int(value)
        except (TypeError, ValueError):
            return 20

    def _is_due(self, row):
        next_run = sm.parse_time(row.get("next_run", ""))
        return next_run is not None and datetime.now() >= next_run

    def _run_due_row(self, row, plan_id):
        name = row["task"]
        if name not in TASK_MAP:
            now = datetime.now()
            if not self._advance_row(plan_id, row, now, sm.compute_next_run(row, now),
                                     failure="任务不存在"):
                return
            streak = self._sched_streak(f"{row.get('id')}:unknown", ok=False)
            self.log_warning(f"[{name}] 不是可调度的任务，跳过该行（请在面板里改选任务）",
                             notify=streak == 1 or streak % 10 == 0)
            return
        if not self._app.my_app.logged_in:
            self.log_info(f"  {name}: 未登录，跳过（等待登录完成后下轮重试）")
            return
        blocked, why = self.humanize_schedule_blocked()
        if blocked:
            if self._sched_rest_log != why:
                self._sched_rest_log = why
                self.log_info(f"作息：{why}，暂不启动 {name}", notify=True)
            return
        self._sched_rest_log = ''
        if not self.enabled:
            return

        # 行指定的配置档案若已被删除，跳过本次触发并记失败——绝不拿任务当前配置蒙头跑
        #（推进 next_run 避免每轮轮询重试刷屏；通知首次即发、之后每 10 次再提醒；
        # 任务=一键多任务时档案=批次名，同一套存在性语义经 profile_store 解析）
        profile = str(row.get("profile") or "").strip()
        if profile and profile not in profile_store(name, self._config_folder()).list():
            now = datetime.now()
            if not self._advance_row(plan_id, row, now, sm.compute_next_run(row, now),
                                     failure=f"配置档案「{profile}」不存在，已跳过本次触发"):
                return
            streak = self._sched_streak(f"{row.get('id')}:profile", ok=False)
            self.log_warning(f"[{name}] 配置档案「{profile}」不存在，跳过本次计划触发——"
                             "请重建档案或在面板修改该行的档案选择",
                             notify=streak == 1 or streak % 10 == 0)
            return

        now = datetime.now()
        nxt = sm.compute_next_run(row, now)
        if nxt is None:
            if not self._advance_row(plan_id, row, now, None, failure="cron 计划无有效触发时间"):
                return
            streak = self._sched_streak(f"{row.get('id')}:cron", ok=False)
            self.log_warning(f"[{name}] cron 计划永不触发，该行已停摆——请在面板修改计划",
                             notify=streak == 1 or streak % 10 == 0)
            return
        if not self._advance_row(plan_id, row, now, nxt):
            return

        # 拟人化启动抖动：cron 到点后在 2~50 秒内随机延迟再启动，避免「分钟边界
        # ±1s 精确开跑」的机器指纹（next_run 已推进，中断重试不会重复触发）
        self.sleep(random.uniform(2, 50))
        if not self.enabled:
            return

        try:
            task = self._start_task(name, row)
            if not self.enabled:
                raise TaskDisabledException()
        except TaskDisabledException:
            # 用户停止：先把行从「运行中」解放出来，再透传给框架的停止处理
            self._write_result(plan_id, row, now, "failed", "已被手动停止")
            raise
        if task is None:
            streak = self._sched_streak(f"{row.get('id')}:exec", ok=False)
            self._write_result(plan_id, row, now, "failed", "执行失败/异常，详见日志")
            self.log_warning(f"[{name}] 计划执行失败（连续 {streak} 次）",
                             notify=streak == 3 or streak % 10 == 0)
        else:
            self._sched_streak(f"{row.get('id')}:exec", ok=True)
            self._write_result(plan_id, row, now, "ok", "")
            self.log_info(f"[{name}] 计划执行完成")

    # ==================== 行状态写回 ====================

    def _advance_row(self, plan_id, row, now, nxt, *, failure=""):
        return sm.update_row_in_plan(plan_id, row["id"], {
            "last_run": sm.fmt_time(now),
            "last_status": "failed" if failure else "running",
            "last_message": failure[:200],
            "next_run": sm.fmt_time(nxt),
        }, expected=row, config_folder=self._config_folder())

    def _write_result(self, plan_id, row, started, status, message):
        sm.update_row_in_plan(plan_id, row.get("id"), {
            "last_status": status, "last_message": str(message or "")[:200]},
            running_since=sm.fmt_time(started), config_folder=self._config_folder())

    # ==================== 执行子任务 ====================

    def _sched_streak(self, key, ok):
        """按 (行 id, 失败类别) 记录连续失败次数（成功清零，仅保存在内存中）。

        键必须带行 id 与类别（exec/profile/unknown/cron），否则同一任务的多行会互相
        清零/累加，污染「首次即推送、之后每 10 次」的提醒节奏。
        """
        streaks = getattr(self, '_fail_streak', None)
        if streaks is None:
            streaks = self._fail_streak = {}
        streaks[key] = 0 if ok else streaks.get(key, 0) + 1
        return streaks[key]

    def _start_task(self, name: str, row):
        task_cls = TASK_MAP.get(name)
        if task_cls is None:
            return None
        try:
            t = task_cls(self.executor, self._app)
            t.after_init(executor=self.executor, scene=self.scene)
            if not self.enabled:
                raise TaskDisabledException()
            profile = str(row.get("profile") or "").strip()
            if profile:
                applied, _skipped = profile_store(name, self._config_folder()).apply(
                    profile, t.config, t.default_config)
                if not applied:
                    # 正常情况下触发前的档案校验已拦截；这里防御档案在校验与执行之间被删/清空
                    self.log_warning(f"[{name}] 配置档案「{profile}」没有生效的键，按失败处理")
                    return None
            # BaseTask 默认 _enabled=False，显式置 True 以确保子任务内作息等待等循环正常运行
            if not self.enabled:
                raise TaskDisabledException()
            t._enabled = True
            ok = t.run_safe()
            if not ok:
                self._app.my_app.schedule_failed = True
            return t if ok else None
        except TaskDisabledException:
            raise
        except Exception as e:
            self.log_error(f"[{name}] 计划执行异常", e)
            self._app.my_app.schedule_failed = True
            return None

    def _config_folder(self):
        # 多开：调度/档案文件读写在实例自己的配置目录；无 executor.config_folder（单测桩）回退框架类属性
        folder = getattr(self.executor, 'config_folder', None)
        if not folder:
            from ok.util.config import Config
            folder = Config.config_folder or "configs"
        return folder
