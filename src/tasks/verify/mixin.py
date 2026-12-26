"""验证任务基础混入类、循环验证基类与公共常量。"""
import os
import re
import sys
from collections import ChainMap
from datetime import datetime

import cv2
from ok import TaskDisabledException

from src.task_settings import show_when
from src.tasks.ExploreRaidLoopTask import ExploreRaidLoopTask

VERIFY_GROUP = "验证"
SHOT_FOLDER = "verify_shots"
PRESET_NAMES = ("Team Name", "Group Name", "翻页上限")
HUMANIZE_SETTINGS = ("Humanize Enable", "Humanize Min", "Humanize Max")
ONCE_SETTINGS = {"AttackNumber": 1, "UserStatus": "单人"}


class VerifyMixin:
    """复用正式任务的配置与操作，记录每项验证的结果。"""
    ICON, SECTION, TITLE, DESC = "🧪", "其它", "验证", ""
    SAFE = True      # 不消耗体力/突破券/勾玉/卡片。False → 必须有 ALERT（首次运行确认提示）
    IN_ALL = True    # 是否进「全量自检」。SAFE 之外的独立维度：纯等待类（采集器/停止响应）不进；
                     # 会改变账号状态但不动资源的步骤（如重新挂结界卡）也不进，只在你点名时跑
    ALERT = ""       # 非空 → 首次运行确认提示
    # False = 配置级/不截图的诊断项：不注入「到达后截图」配置（从不调用 snapshot() 的项
    # 带这个开关只会造成死配置噪音；直调 save_frame() 的采集器仍按需显式声明 True）
    SNAPSHOT_CONFIG = True
    # 只列该片段确实读取的正式任务参数。None 表示完整运行正式任务。
    OWNER_SETTINGS = ()
    HIDDEN_SETTINGS = ()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = f"{self.ICON} {VERIFY_GROUP}-{self.SECTION}-{self.TITLE}"
        self.group_name = VERIFY_GROUP
        self.description = self.DESC
        self._configure_owner_settings()
        if self.SNAPSHOT_CONFIG:
            self.default_config.update({"到达后截图": True})
            self.config_description.update({
                "到达后截图": "把验证时刻的画面存到 verify_shots/ 目录（重启不清空），方便发给维护者分析"})
        for key in self.HIDDEN_SETTINGS:
            self.config_type[key] = {"hidden": True}
        if self.ALERT:
            self.add_first_run_alert(self.ALERT)
        self._results = []

    def _configure_owner_settings(self):
        """保留档案键；被直接调用的步骤无需经过正式任务的入口开关。"""
        full_run = self.OWNER_SETTINGS is None
        if full_run:
            editable = set(self.default_config).difference(
                ONCE_SETTINGS, ("Friend 1", "Friend 1 Tab", "Friend 2", "Friend 2 Tab", "FindMode"))
        else:
            editable = set(self.OWNER_SETTINGS).union(HUMANIZE_SETTINGS, ("Evidence Shots",))
        for key in self.default_config:
            if key.startswith("_"):
                continue
            spec = self.config_type.get(key, {})
            if key not in editable:
                self.config_type[key] = {k: v for k, v in spec.items() if k not in ("sub_configs", "show_when")}
                self.config_type[key]["hidden"] = True
                continue
            if "show_when" in spec:
                watched, condition = spec["show_when"]
                if full_run and ONCE_SETTINGS.keys() & set(watched):
                    show_when(self.config_type, key, *(k for k in watched if k in editable),
                              condition=lambda cfg, check=condition: check(ChainMap(ONCE_SETTINGS, cfg)))
                elif not editable.intersection(watched):
                    self.config_type[key] = {k: v for k, v in spec.items() if k != "show_when"}

    # ---------- 结果记录 ----------
    def check(self, item, cond, detail=""):
        cond = bool(cond)
        self._results.append((item, cond))
        self.log_info(f"{'✓' if cond else '✗'} {item}" + (f"：{detail}" if detail else ""))
        return cond

    @property
    def passed(self):
        return bool(self._results) and all(ok for _, ok in self._results)

    def run(self):
        self._humanize_reset()
        self._results = []
        # 实例标记会被上一轮 close_buff_after_task 记成 False（任务实例跨轮复用），验证项
        # 每次运行都恢复「可以照常跑全套关加成」的起点
        self._buffs_may_be_on = True
        ok = False
        try:
            ok = bool(self.verify())
        except TaskDisabledException:
            self.log_info("验证被手动停止")
            raise
        except Exception as e:
            self.log_error(f"验证异常: {type(e).__name__}: {e}")
        failed = [item for item, ok_ in self._results if not ok_]
        summary = f"【{'通过' if ok else '失败'}】{self.TITLE}：{len(self._results) - len(failed)}/{len(self._results)} 项通过"
        if failed:
            summary += "；未通过: " + "、".join(failed)
        self.log_info(summary, notify=not getattr(self, "_quiet", False))
        return ok

    def verify(self):
        raise NotImplementedError

    def humanize_allowed(self):
        """诊断独自导航或单人实战；正式任务保存的组队身份不参与本验证。"""
        return not self.TEAM_SESSION

    def _run_owner(self):
        """使用单人、单次配置运行正式任务，结束后还原内存中的设置。"""
        original = {k: self.config[k] for k in ONCE_SETTINGS if k in self.config}
        try:
            for key in original:
                dict.__setitem__(self.config, key, ONCE_SETTINGS[key])
            ret = super().run()
        finally:
            for key, value in original.items():
                dict.__setitem__(self.config, key, value)
        self.check("正式任务 run() 正常返回", ret is not False, f"返回 {ret!r}")
        return ret

    # ---------- 截图 / 识别辅助 ----------
    @staticmethod
    def shot_folder():
        """<应用目录>/verify_shots（与框架同基准：sys.argv[0] 即 main.py 所在目录 = working）。
        不用 get_path_relative_to_exe：它在路径不存在时回退到当前工作目录，首次创建前落点不确定。"""
        base = os.path.dirname(os.path.abspath(sys.argv[0])) or os.getcwd()
        folder = os.path.join(base, SHOT_FOLDER)
        os.makedirs(folder, exist_ok=True)
        return folder

    def snapshot(self, label=""):
        """把当前画面存到 verify_shots/（配置「到达后截图」可关）。返回路径或 None。"""
        if not self.config.get("到达后截图", True):
            return None
        frame = self.next_frame()
        if frame is None:
            self.log_warning("截图失败：取不到画面")
            return None
        return self.save_frame(frame, label or self.TITLE)

    def save_frame(self, frame, label):
        stem = re.sub(r'[\\/:*?"<>|\s]+', "_", f"{label}")
        folder = self.shot_folder()
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"{datetime.now():%m%d_%H%M%S_%f}_{stem}.png")
        cv2.imencode(".png", frame)[1].tofile(path)
        self.log_info(f"📸 已保存截图: {path}")
        return path

    def report_ocr(self, limit=30):
        boxes = self.ocr(threshold=0.6) or []
        self.log_info(f"  当前画面 OCR({len(boxes)} 框): {[b.name for b in boxes][:limit]}")
        return boxes

    def arrived(self, features=(), ocr=None, box=(0, 0, 1, 0.35)):
        """入口图标也可能出现在上一页。有文字判据时只读取目标页的文字。"""
        if ocr:
            text = self.wait_ocr(match=re.compile(ocr), box=self.box_of_screen(*box), time_out=3,
                                 raise_if_not_found=False)
            self.log_info(f"页面文字「{ocr}」匹配结果：{[b.name for b in text] if text else '无'}")
            return bool(text)
        hit = next((f for f in features if self.find_one(f, threshold=0.7)), None)
        self.log_info(f"页面模板匹配结果：{hit or '无'}")
        return hit is not None

    def back_home_checked(self, why="收尾"):
        if not self._home_visible():
            self.Back_Home()
        return self.check(f"{why}回到主页", self._home_visible())


class VerifyTask(VerifyMixin, ExploreRaidLoopTask):
    """循环任务相关验证基类：混入 ExploreRaidLoopTask，复用探索与突破两侧的全部方法及配置。"""
    ICON, SECTION, TITLE = "🔁", "循环片段", "循环任务"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({"Loop Minutes": 10})   # 验证默认 10 分钟（循环任务默认 60）

    # ---------- 加成读态（验证专用，不改任何开关）----------
    def _read_buffs(self):
        """在主页（庭院）打开加成面板读各加成开关状态后关面板（buff 主页化）。
        返回 {加成名: True/False/None/'row_not_found'}；面板打不开 → None。"""
        selected = self.config.get("Buff Enable", [])
        rows = self._open_buff_panel(selected)
        if rows is None:
            return None
        states = {}
        for name in selected:
            match = next((r for r in rows if name in r.name), None)
            states[name] = self._buff_state(match)[0] if match is not None else "row_not_found"
        if rows:
            self.snapshot("加成面板")
            self._close_buff_panel(selected)  # 只关面板，不动任何开关
        return states

    def _check_buffs(self, label, expected):
        """在主页（庭院）核对所有已配置加成是否处于 expected 状态（面板读态后关面板）；
        不在主页时先回主页。"""
        if not self._home_visible():
            self.Back_Home()
        states = self._read_buffs()
        ok = states is not None and bool(states) and all(v is expected for v in states.values())
        self.check(f"{label}：全部加成{'已开启' if expected else '已关闭'}", ok, str(states))
        return ok

    def _need_buffs(self):
        selected = self.config.get("Buff Enable", [])
        self.check("已配置至少一个加成", bool(selected),
                   "" if selected else "请先在本任务配置里勾选要验证的加成")
        return bool(selected)
