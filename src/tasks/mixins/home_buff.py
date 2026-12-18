"""庭院加成开关 Mixin（HomeBuffMixin）：庭院顶部「加成」灯笼直开/直关加成面板（buff 主页化）。

实证（真实引擎 + 像素测量）：
- 三套庭院皮面板完全同版式：170（狐栖归处）/174（焕新）/176（初始）六行文字与
  64（探索地图加成面板）逐像素同族——六行 OCR conf 全 ≥0.998、行中心 y 全同
  （0.212/0.305/0.400/0.494/0.588/0.680）、时间牌红牌 off 占比逐行相同
  （0.292/0.262/0.252/0.212/0.233/0.124）、64 黄牌行 ON 占比 0.222——
  行几何与色判据与 BaseBattleTask.open_buff 完全同口径，仅入口图标不同；
- 入口图标：庭院灯笼与探索灯笼不同渲染且灯笼半透明带背景（Home_Buff 裁片
  跨皮分数 176=1.0/174=0.873/170=0.743/154=0.619，模板单链盖不住三皮），
  而竖排「加成」OCR 四帧 conf 1.0 同位 (0.295,0.076) → 入口以 OCR 主链 +
  Home_Buff 模板辅链（三件套已登记：assets/images/manual_Home_Buff_Dock.png）；
- 位置差异如实记录：庭院图标中心 (0.302,0.075) vs 探索 (0.335,0.059)——
  探索现役收面板盲点 (0.32,0.07) 对庭院偏右 2px 会脱靶 → 庭院收面板必须
  点识别到的图标位置，不得沿用盲点。

最终形态（buff 主页化）：加成开/关唯一入口=庭院灯笼。任务开头早开
（BuffBattleTask._open_buff_early）、任务收尾直关（BaseBattleTask._close_buff_steps）
全部走本 Mixin 的两个面板钩子；探索大地图加成入口已下岗（Open_Buff 模板仅作
导航地标保留于验证项）。混入点唯一：BuffBattleTask（全战斗任务族经 MRO 获得，
下游不得重复显式声明）。
"""
import re


class HomeBuffMixin:
    """庭院加成面板开合能力：open_buff 的面板入口落在庭院「加成」灯笼。

    纯机制 Mixin（不声明配置，Buff Enable 归属各业务任务）；混入类须同时继承
    BaseBattleTask（复用其 open_buff/_buff_state 与 calculate_color_percentage）。
    """

    # 庭院「加成」灯笼（154/170/174/176 四帧实测：OCR conf 1.0 同位 (0.295,0.076)）
    HOME_BUFF_ICON_BOX = (0.26, 0.01, 0.36, 0.15)
    HOME_BUFF_ICON_TPL_BOX = (0.24, 0.01, 0.38, 0.17)  # Home_Buff 裁片搜索框（tpl_match 实测框内命中）
    HOME_BUFF_ICON_POS = (0.302, 0.075)                # 图标中心（庭院 (0.302,0.075) ≠ 探索 (0.335,0.059)；
                                                       # 量测记录保留，兜底点击已改走 _close_buff_panel 的矩形口径）
    # 面板行区与时间牌/旋钮 x：与探索 open_buff 同框同点（64 vs 170/174/176 同版式实证）
    HOME_BUFF_PANEL_BOX = (0.29, 0.18, 0.72, 0.85)

    def _click_buff_icon(self):
        """点庭院「加成」灯笼：OCR 主链（四帧 conf 1.0）+ Home_Buff 模板辅链。"""
        if self.wait_click_ocr(match=re.compile('加成'), box=self.box_of_screen(*self.HOME_BUFF_ICON_BOX),
                               raise_if_not_found=False, time_out=1.5, after_sleep=0.8):
            return True
        return bool(self.wait_click_feature('Home_Buff', threshold=0.8,
                                            box=self.box_of_screen(*self.HOME_BUFF_ICON_TPL_BOX),
                                            raise_if_not_found=False, time_out=1.5, after_sleep=0.8))

    def _open_buff_panel(self, selected):
        """点庭院「加成」灯笼展开面板并 OCR 目标加成行（行区与探索面板同框）。
        返回值语义：None=灯笼点不中（不在主页或入口异常）；[]=面板开了但没读到字
        （此时面板已顺手收起）。"""
        if not self._click_buff_icon():
            self.log_info("庭院找不到「加成」入口")
            return None
        results = self.wait_ocr(match=re.compile('|'.join(selected)),
                                box=self.box_of_screen(*self.HOME_BUFF_PANEL_BOX), time_out=5,
                                raise_if_not_found=False)
        if not results:
            self.log_info("OCR 未检测到任何加成文字")
            self._close_buff_panel(selected)
            return []
        return results

    def _close_buff_panel(self, selected):
        """点「加成」灯笼收起面板（点识别位置：庭院图标中心 (0.302,0.075)，探索旧盲点
        (0.32,0.07) 对庭院偏 2px 会脱靶），以 buff 行文字消失复核、未收起补点一次。"""

        def click():
            if not self._click_buff_icon():
                # 灯笼双链都点不中：退回图标实测中心盲点（三皮同位 (0.302,0.075)）
                self.click_rect_random((0.292, 0.065, 0.312, 0.085), after_sleep=0.8)

        # 灯笼是开关型入口：单轮消失确认（gone_rounds=1）与原口径一致，防止 OCR 闪帧
        # 把已收起误判成未收起而补点——补点会把刚收起的面板再打开。pre_check=False：
        # 调用方依赖无条件首点（_open_buff_panel 空读路径也先点一下收面板）。
        return self.click_entry_confirm(
            click,
            lambda: not self.ocr(match=re.compile('|'.join(selected)),
                                 box=self.box_of_screen(*self.HOME_BUFF_PANEL_BOX)),
            window=1, attempts=2, poll_range=(0.3, 0.4), signal='disappear',
            gone_rounds=1, pre_check=False)
