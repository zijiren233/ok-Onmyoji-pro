"""按批次顺序应用配置档案并运行任务。"""
from ok import TaskDisabledException

from src import batch_model as bm
from src.task_profiles import is_batch_profile_task, profile_store
from src.tasks.BaseOmjTask import BaseOmjTask


class BatchRunnerTask(BaseOmjTask):
    # 任务页和调度器通过配置档案选择批次。
    PROFILES_FROM_BATCHES = True

    README = """## 运行批次
在「一键多任务」页添加任务，拖动调整顺序，然后点「运行此批次」。在计划任务中选择「一键多任务」时，用「配置档案」指定批次。
## 档案与间隔
- 给某一项指定档案后，该任务会应用并保留档案中的设置。批次也可以引用另一套批次。
- 「间隔（秒）」是本项结束到下一项开始之间的等待时间。填 0 会立即继续，最后一项无需等待。
## 执行结果
- 批次为空、引用失效或循环引用时，查看提示并修改批次。
- 单项运行失败后继续下一项，最后列出失败项。手动停止会中止后续任务。"""
    FLOW_CHART = [
        ("start", "运行所选批次"),
        ("dec", "批次和引用的任务、档案有效？", [
            ("否", [("end", "提示需要修改的项目")]),
            ("是", [
                ("loop", "依次运行每项任务", [
                    ("step", "应用已选档案，运行任务并记录结果"),
                    ("note", "有下一项时等待设定的间隔"),
                ]),
                ("end", "汇总执行结果"),
            ]),
        ]),
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "一键多任务"
        self.description = "在「一键多任务」页编排批次，按顺序执行。每项可单独设置配置档案和等待间隔。"
        # 本任务自身没有可调参数：批次选择 = 档案条，任务间隔 = 批次项字段（逐项自定义，
        # 在「一键多任务」页编辑）；"_batch_id"/"_batch" 是运行选择键（框架约定 "_" 键
        # 不渲染、不进备份）
        self.default_config = {"_batch_id": "", "_batch": ""}

    def run(self):
        from src.globals import TASK_MAP
        batch_name = str(self.config.get("_batch", "") or "").strip()
        data = bm.load_batches(use_cache=False, config_folder=self._config_folder())
        batch = bm.selected_batch(self.config, data)
        if batch is None or not batch.get("items"):
            self.log_warning(f"批次「{batch_name or '（未指定）'}」不存在或为空——"
                             "请到「一键多任务」页编排批次后运行")
            return False
        # 嵌套守卫：批次项可以套「一键多任务」（档案=另一套批次），执行链查重拦截
        # A→B→A 式互套死循环；直接自引用在 find_batch_problems 校验期就报错
        chain = getattr(self, '_batch_chain', ()) or ()
        if batch["id"] in chain:
            self.log_error(f"批次「{batch['name']}」已在执行链中（批次互套成环），中止执行")
            return False
        items = batch["items"]
        problems = bm.find_batch_problems(items, self._config_folder(), batch_name=batch["name"])
        if problems:
            self.log_warning(f"批次「{batch['name']}」存在失效项，未启动：" + "；".join(problems),
                             notify=True)
            self.log_warning("请到「一键多任务」页修复或移除这些项后重新运行")
            return False
        self.log_info(f"开始执行批次「{batch['name']}」共 {len(items)} 项")
        ok_count = 0
        fail_names = []
        for index, item in enumerate(items, start=1):
            if not self.enabled:
                self.log_warning("收到停止指令，中止后续项")
                raise TaskDisabledException()
            name = item.get("task", "")
            label = f"[{index}/{len(items)}] {name}"
            if name not in TASK_MAP:
                self.log_warning(f"{label}: 不是可执行的任务，跳过")
                fail_names.append(name)
                continue
            ok, note = self._run_item(name, item, batch["id"])
            if not self.enabled:
                raise TaskDisabledException()
            if ok:
                ok_count += 1
                self.log_info(f"{label} 完成")
            else:
                fail_names.append(name + (f"（{note}）" if note else ""))
                self.log_warning(f"{label} 失败，继续下一项")
            # 本项执行完后按它自己的「间隔」等待（末项不等待；跳过的项不产生等待），
            # 分块 sleep 保证停止指令及时生效
            if index < len(items):
                gap = bm.item_interval(item.get("interval"))
                if gap > 0:
                    self._wait_interval(gap, f"[{index + 1}/{len(items)}] {items[index].get('task', '')}")
                    if not self.enabled:
                        self.log_warning("等待间隔期间收到停止指令，中止后续项")
                        raise TaskDisabledException()
        self.log_info(f"批次「{batch['name']}」执行完毕：成功 {ok_count} 项，失败 {len(fail_names)} 项"
                      + (f"：{'、'.join(fail_names)}" if fail_names else ""),
                      notify=True)
        return not fail_names

    def _wait_interval(self, seconds, next_label):
        """任务间等待：分块 sleep 保证停止指令及时生效，倒计时写进「步骤」状态。"""
        self.log_info(f"任务间隔：等待 {seconds} 秒后开始下一项 {next_label}")
        remaining = seconds
        while remaining > 0 and self.enabled:
            step = min(5, remaining)
            self.info_set("步骤", f"任务间隔：剩余 {remaining} 秒 → {next_label}")
            self.sleep(step)
            remaining -= step

    def _run_item(self, name, item, batch_id):
        """执行单项：实例化 → 校验并应用档案 → run_safe。返回 (成功?, 失败备注)。

        档案一律经 profile_store 解析（批次项引用「一键多任务」时档案=另一套批次，
        同一套校验/应用语义）；批次型子任务带上当前执行链，供其 run() 做嵌套查重。
        """
        from src.globals import TASK_MAP
        task_cls = TASK_MAP.get(name)
        try:
            t = task_cls(self.executor, self._app)
            t.after_init(executor=self.executor, scene=self.scene)
            profile = str(item.get("profile") or "").strip()
            if profile:
                # 防批次执行中途档案被删/改名：失效即本项失败，绝不拿任务当前配置继续
                profiles = profile_store(name, self._config_folder())
                if profile not in profiles.list():
                    self.log_warning(f"[{name}] 配置档案「{profile}」不存在，本项按失败处理")
                    return False, "档案不存在"
                applied, _skipped = profiles.apply(profile, t.config, t.default_config)
                if not applied:
                    self.log_warning(f"[{name}] 配置档案「{profile}」没有生效的键，按失败处理")
                    return False, "档案没有生效的键"
            if is_batch_profile_task(name):
                t._batch_chain = (getattr(self, '_batch_chain', ()) or ()) + (batch_id,)
            # BaseTask 默认 _enabled=False，显式置 True 以确保子任务内作息等待等循环正常运行
            if not self.enabled:
                raise TaskDisabledException()
            t._enabled = True
            return bool(t.run_safe()), ""
        except TaskDisabledException:
            # 用户停止 / 应用退出：透传给框架处理，绝不记成「执行异常」污染失败汇总
            raise
        except Exception as e:
            self.log_error(f"[{name}] 执行异常", e)
            return False, "执行异常"

    def _config_folder(self):
        # 多开：批次文件读写在实例自己的配置目录；无 executor.config_folder（单测桩）回退框架类属性
        folder = getattr(self.executor, 'config_folder', None)
        if not folder:
            from ok.util.config import Config
            folder = Config.config_folder or "configs"
        return folder
