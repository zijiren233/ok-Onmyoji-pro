"""好友邀请 Mixin（FriendInviterMixin）：协战队伍「邀请好友」的查找/选人/确认链。

从 BaseBattleTask 下沉：只有组队类任务（组队副本/妖气/探索队员）使用邀请，
战斗基类不再携带。依赖框架原语 wait_click_ocr/ocr_and_click/click_relative/
box_of_screen/log_warning（ raise_if_not_found 缺省即 False，显式标注口径）。
"""
import re

from src.task_settings import show_when


class FriendInviterMixin:
    """协战队伍邀请好友能力：按「寻找队友」页签优先级逐页查找、选人并确认入队。"""

    # 邀请页签默认优先级（调用方以 FindMode 配置指定 first）。
    # 「最近」页签在协战邀请面板不存在（仅 好友/寮友/跨区）：配置项保留做旧档
    # 兼容，但不再进搜索列表——默认「最近」时直接按列表顺序搜，免去每轮先空等 6s 死页签
    FINDMODE_TABS = ["好友", "跨区", "寮友"]
    # 会看到首场后「默认邀请/默认接受」询问的身份（组队副本基类按玩法覆写）
    DEFAULT_INVITE_ROLES = ()

    def _configure_team_roles(self, roles):
        friends = [key for key in ("Friend 1", "Friend 2") if key in self.default_config]
        # 「等好友时长」只属于队长；「默认邀请/默认接受」属于看得到该询问的身份
        leader = [*friends, "FindMode"]
        if "Team Wait" in self.default_config:
            leader.append("Team Wait")
        children = {"队长": leader}
        if "Default Invite" in self.default_config:
            leader.append("Default Invite")
            for role in roles:
                if role in self.DEFAULT_INVITE_ROLES and role != "队长":
                    children[role] = ["Default Invite"]
        if "单人" in roles:
            children["单人"] = ["Humanize Enable"]
        self.config_type["UserStatus"] = {"type": "drop_down", "options": roles, "sub_configs": children}
        show_when(self.config_type, "FindMode", *friends,
                  condition=lambda config: any(str(config.get(key) or "").strip() for key in friends))

    def _invite_tabs(self, base_tabs=None, first=None):
        """返回按优先搜索重排后的标签页列表。"""
        if base_tabs is None:
            base_tabs = list(self.FINDMODE_TABS)
        tabs = list(base_tabs)
        if first is None:
            first = tabs[0]
        if first in tabs:
            tabs.remove(first)
            tabs.insert(0, first)
        return tabs

    def _invite_targets(self):
        """返回已填写的非空好友名，避免空字符串被正则误匹配（组队/妖气两基类同款收口）。"""
        return [name for key in ("Friend 1", "Friend 2")
                if (name := str(self.config.get(key) or "").strip())]

    def _invite_one(self, f: str, invite_xy: tuple, confirm_box: tuple, findmode, base_tabs=None) -> bool:
        """邀请单个好友：invite_xy=(x,y) 邀请按钮位置，confirm_box 确认区域；
        逐页签查找，整体最多重试 3 次。"""
        name = re.compile(re.escape(f))
        for attempt in range(3):
            self.click_relative(*invite_xy, after_sleep=1)
            for tab in self._invite_tabs(base_tabs, findmode):
                if self.wait_click_ocr(match=re.compile(tab), box=self.box_of_screen(0.25, 0.09, 0.62, 0.22),
                                       time_out=6, raise_if_not_found=False):
                    if self.ocr_and_click(name, time_out=3, box=self.box_of_screen(0.26, 0.24, 0.74, 0.75)):
                        self.click_relative(0.60, 0.79, after_sleep=1)
                        self.log_info('已选择受邀好友')
                        if self.wait_click_ocr(match=name,
                                               time_out=20,
                                               box=self.box_of_screen(*confirm_box),
                                               post_action=lambda: self.sleep(0.5)):
                            return True
            self.log_warning(f"第 {attempt + 1} 次邀请 {f} 失败")
        return False
