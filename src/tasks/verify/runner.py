"""汇总验证运行器：收藏夹与全量自检。"""
from ok import TaskDisabledException, communicate

from src.task_settings import show_when
from src.tasks.BaseBattleTask import BaseBattleTask
from src.tasks.BuffBattleTask import BuffBattleTask
from src.tasks.verify.mixin import VerifyTask

# 收藏夹/全量自检运行子项时，把这些配置从运行器同步给子项（在运行器里配一次即可）
SHARED_KEYS = ("Buff Enable", "Preset Enable", "Team Name", "Group Name",
               "到达后截图",
               "Humanize Enable", "Humanize Min", "Humanize Max")


class VerifyRunner(VerifyTask):
    """依次运行子验证项并汇总结果。执行器切到子项期间，停止指令也须转发给子项。"""
    SECTION = "汇总"
    OWNER_SETTINGS = SHARED_KEYS
    HIDDEN_SETTINGS = ("Evidence Shots",)

    def disable(self):
        """停止运行器，并把停止/解除暂停信号转发给正在运行的子验证项。"""
        super().disable()
        t = getattr(self, '_active_task', None)
        if t is not None:
            t.disable()
            t.unpause()

    def _run_list(self, classes, stop_on_fail=None):
        if stop_on_fail is None:
            stop_on_fail = not self.config.get("遇失败继续", True)
        results = []
        for cls in classes:
            if not self.enabled:
                self.log_info("任务已停止，不再开始后续验证")
                raise TaskDisabledException()
            self.log_info(f"━━━━━ 开始：{cls.TITLE} ━━━━━")
            self.info_set("步骤", f"验证 {cls.TITLE}")
            t = cls(self.executor, self._app)
            t.after_init(executor=self.executor, scene=self.scene)
            for k in SHARED_KEYS:
                if k in self.config and k in t.config:
                    dict.__setitem__(t.config, k, self.config[k])   # 只影响本次运行，不写回子项配置文件
            t._quiet = True      # 子项不单独弹桌面通知
            t._enabled = True
            ok = False
            prev_task = self.executor.current_task
            try:
                # 子项运行期间把执行器当前任务指向子项并通知 UI，使子项日志与状态归属其自身任务卡片；
                # 设置阶段纳入 try，任一步抛异常时 finally 仍恢复执行器状态
                self.executor.current_task = t
                self._active_task = t   # 供 disable() 转发停止信号
                communicate.task.emit(t)
                if not self.enabled:    # 竞态复查：enabled 检查点与赋值之间触发停止时补转发
                    t.disable()
                    raise TaskDisabledException()
                ok = bool(t.run())
                if not self.enabled:
                    raise TaskDisabledException()
            except TaskDisabledException:
                self.log_info("收到停止指令，中止后续验证")
                raise
            except Exception as e:
                self.log_error(f"{cls.TITLE} 异常: {type(e).__name__}: {e}")
            finally:
                self.executor.current_task = prev_task
                self._active_task = None
                communicate.task.emit(self)
            results.append((cls.TITLE, ok, [item for item, passed in getattr(t, "_results", []) if not passed]))
            if not ok and stop_on_fail:
                self.log_warning(f"{cls.TITLE} 未通过，按配置遇失败即停")
                break
        failed = [r for r in results if not r[1]]
        self.log_info("━━━━━ 验证汇总 ━━━━━")
        for title, ok, items in results:
            self.log_info(f"  {'✓' if ok else '✗'} {title}" + (f"   未通过: {'、'.join(items)}" if items else ""))
        self.check("全部验证项通过", bool(results) and not failed,
                   f"共 {len(results)} 项，通过 {len(results) - len(failed)}，失败 {len(failed)}")
        return bool(results) and not failed


class VerifyFavorites(VerifyRunner):
    ICON, TITLE = "⭐", "收藏夹（按顺序运行勾选的验证项）"
    DESC = ("在「收藏的验证项」里多选常用项后一键按顺序运行并出汇总。"
            "加成/预设等共享配置在本任务里配一次即可同步给子项。")
    SAFE = False
    # 子项的首次确认提示在批量运行时不会弹出，由收藏夹统一提供确认提示
    ALERT = "收藏夹会按顺序实际运行你勾选的验证项——其中可能包含消耗体力/突破券/勾玉/卡片的战斗类项，确认继续？"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # 延迟读取注册表，避免与包入口循环导入
        from src.tasks.verify import RUNNABLE
        self.default_config.update({
            "收藏的验证项": ["回主页（从当前位置）", "加成面板状态（只看不改）", "开聊天围观", "开局读票"],
            "遇失败继续": True,
        })
        self.config_description.update({
            "收藏的验证项": "勾选要收藏的验证项（按列表顺序运行）",
            "遇失败继续": "某一项失败时是否继续跑后面的",
        })
        self.config_type.update({
            "收藏的验证项": {"type": "multi_selection", "options": [c.TITLE for c in RUNNABLE]},
        })
        # 专门验证换队的子项直接读队伍名；普通战斗子项要先打开预设。
        preset_tasks = {c.TITLE for c in RUNNABLE if c.OWNER_SETTINGS is None or "Preset Enable" in c.OWNER_SETTINGS}
        direct_names = {c.TITLE for c in RUNNABLE if c.OWNER_SETTINGS and "Team Name" in c.OWNER_SETTINGS
                        and "Preset Enable" not in c.OWNER_SETTINGS}
        buff_tasks = {c.TITLE for c in RUNNABLE if issubclass(c, BuffBattleTask)
                      and (c.OWNER_SETTINGS is None or "Buff Enable" in c.OWNER_SETTINGS)}
        humanize_tasks = {c.TITLE for c in RUNNABLE if issubclass(c, BaseBattleTask) and not c.TEAM_SESSION
                          and "Humanize Enable" not in c.HIDDEN_SETTINGS}
        shot_tasks = {c.TITLE for c in RUNNABLE if c.SNAPSHOT_CONFIG and "到达后截图" not in c.HIDDEN_SETTINGS}
        self.config_type["Preset Enable"] = {}

        def selected(config, titles):
            return not titles.isdisjoint(config.get("收藏的验证项") or [])

        def needs_team(config):
            return selected(config, direct_names) or (config.get("Preset Enable") and selected(config, preset_tasks))

        for key, titles in (("Preset Enable", preset_tasks), ("Buff Enable", buff_tasks),
                            ("Humanize Enable", humanize_tasks), ("到达后截图", shot_tasks)):
            show_when(self.config_type, key, "收藏的验证项", condition=lambda cfg, items=titles: selected(cfg, items))
        show_when(self.config_type, "Team Name", "收藏的验证项", "Preset Enable", condition=needs_team)
        show_when(self.config_type, "Group Name", "收藏的验证项", "Preset Enable", "Team Name",
                  condition=lambda cfg: needs_team(cfg) and bool(str(cfg.get("Team Name") or "").strip()))
        runnable_titles = {c.TITLE for c in RUNNABLE}
        show_when(self.config_type, "遇失败继续", "收藏的验证项",
                  condition=lambda cfg: len(runnable_titles.intersection(cfg.get("收藏的验证项") or [])) > 1)

    def verify(self):
        from src.tasks.verify import BY_TITLE
        titles = [t for t in self.config.get("收藏的验证项", []) if t in BY_TITLE]
        self.check("收藏夹非空", bool(titles), "请在配置里勾选验证项")
        return self._run_list([BY_TITLE[t] for t in titles]) if titles else False


class VerifyAll(VerifyRunner):
    OWNER_SETTINGS = ("Buff Enable",)
    ICON, TITLE = "📦", "全量自检（所有安全项，不含战斗）"
    DESC = ("按固定顺序运行全部安全项（诊断→主页入口→页面导航→识别→摸鱼→循环片段→签到类步骤）并出汇总。"
            "不含战斗、消耗资源、纯等待、改动账号状态（加成/预设类需点名单跑）及改动寄养状态的项。")
    # SAFE=True：本项自身不消耗任何资源（战斗/消耗类子项已由 SAFE/IN_ALL 双门槛排除）；
    # 不在 RUNNABLE 注册表中，不存在被全量自检递归运行自己的可能
    SAFE = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({"遇失败继续": True})
        self.config_description.update({"遇失败继续": "某一项失败时是否继续跑后面的（默认继续，拿完整汇总）"})

    def verify(self):
        from src.tasks.verify import RUNNABLE
        return self._run_list([c for c in RUNNABLE if c.SAFE and c.IN_ALL])
