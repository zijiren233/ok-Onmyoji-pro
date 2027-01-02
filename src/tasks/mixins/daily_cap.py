"""玩法每日上限记账 Mixin（DailyCapMixin）：命中「该玩法次数已达本日上限」横幅后按游戏日记账。

从 BaseOmjTask 拆出：读侧 _daily_capped / 写侧 _mark_daily_capped / 探测 _daily_capped_toast /
点击入口后的复合钩子 _cap_hit 与突破专用 _raid_cap_hit。记录挂在所属实例的 App 上
（同进程多实例各记各的账号），0 点换日自动失效（游戏日口径见 _game_day）。
"""
import re
from datetime import datetime


class DailyCapMixin:
    """玩法每日上限记账能力（读/写/探测/复合钩子）。

    纯机制 Mixin（不声明配置）；依赖框架 wait_ocr/box_of_screen/log_warning
    （notify+screenshot）。
    NEEDS LIVE：「本日上限|次数已达」toast 无正样本（鬼王专属
    「每日最多挑战1个鬼王」toast，不匹配本判据），探测框为通用横幅推断。
    """

    _DAILY_CAP_TOAST_BOX = (0.12, 0.18, 0.78, 0.42)

    @staticmethod
    def _game_day(now=None):
        """返回游戏日字符串（YYYY-MM-DD）。阴阳师每日 0 点刷新（用户定论，曾误作 05:00——
        否则 0:00-5:00 之间运行时误用昨天的上限记录）。now 仅供测试注入。"""
        return (now or datetime.now()).strftime('%Y-%m-%d')

    def _daily_cap_store(self):
        """返回每日上限字典：多开挂所属实例 App，无 App 构造退回任务实例属性。"""
        app = getattr(self, '_app', None)
        owner = app if app is not None else self
        state = getattr(owner, '_daily_capped_areas', None)
        if state is None:
            state = owner._daily_capped_areas = {}
        return state

    def _daily_capped(self, area):
        """判断当前游戏日内该玩法是否已达上限（读本实例 App 上的记录，换日自动失效）。"""
        d = self._daily_cap_store().get(area)
        return d == self._game_day()

    def _mark_daily_capped(self, area):
        """记录某玩法已达每日上限；当日首次置位时推送留证一次。"""
        today = self._game_day()
        # 多开：记录挂在所属实例的 App 上，避免同进程多实例串账号
        state = self._daily_cap_store()
        first = state.get(area) != today
        state[area] = today
        if first:
            self.log_warning(f"识别到「该玩法次数已达本日上限」（{area}）：今天该玩法不再恢复",
                             notify=True, screenshot=True)

    def _daily_capped_toast(self, time_out=1):
        """探测「该玩法次数已达本日上限」提示横幅，命中返回 True。
        注意：必须调用 wait_ocr，框架 self.ocr 为单帧扫描，不接受 time_out / raise_if_not_found。"""
        return bool(self.wait_ocr(match=re.compile('本日上限|次数已达'),
                                  box=self.box_of_screen(*self._DAILY_CAP_TOAST_BOX),
                                  raise_if_not_found=False, time_out=time_out))

    def _cap_hit(self, area, where, time_out=0.5):
        """点击进攻或挑战入口后探测每日上限提示；命中时记录标记、写日志并返回 True。"""
        if not self._daily_capped_toast(time_out=time_out):
            return False
        self._mark_daily_capped(area)
        self.log_info(f"{area}今日次数已达上限，{where}结束")
        return True

    def _raid_cap_hit(self, where, time_out=0.5):
        """突破专用：点击进攻后探测每日上限提示，命中则记账并返回 True。"""
        return self._cap_hit('突破', where, time_out=time_out)
