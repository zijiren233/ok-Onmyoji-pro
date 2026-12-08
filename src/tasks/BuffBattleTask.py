import re
import time

from src.tasks.BaseBattleTask import BaseBattleTask
from src.tasks.mixins.home_buff import HomeBuffMixin


class BuffBattleTask(HomeBuffMixin, BaseBattleTask):
    """战斗任务基类：HomeBuffMixin 入 MRO（buff 主页化）+ Buff Enable 配置归属。

    加成开/关唯一入口=庭院「加成」灯笼（buff 主页化最终形态）：任务开头早开
    （_open_buff_early）、任务收尾直关（BaseBattleTask._close_buff_steps），探索大地图
    加成入口已彻底下岗。全部战斗任务族经本类获得面板钩子（SoulZonesTask 等下游不再
    逐任务显式声明 HomeBuffMixin）；行级开/关/复核逻辑全部复用 BaseBattleTask.open_buff，
    不复制不分支。下游任务不得再显式混入 HomeBuffMixin（与基类层声明会同序冲突）。
    """
    BUFF_NAMES = ["觉醒", "御魂", "金币增加50", "金币增加100", "经验增加50", "经验增加100"]

    # buff 主页化的「已提前开启」标记：_open_buff_early 成功后置 True，同一段加成生效期
    # 内幂等跳过重复开面板；每段收尾 close_buff_after_task 关加成后由调用方复位。
    _buff_early_done = False

    # 运行小结标题：子类覆盖以显示玩法名（探索/英杰/御灵/组队/妖气等）
    SUMMARY_TITLE = "战斗小结"

    def run(self):
        """统一任务入口：重置拟人化时钟 → 执行子流程 → 收尾关加成 + 运行小结。"""
        self._humanize_reset()
        t0 = time.time()
        try:
            return self._run_impl()
        finally:
            # 无论正常完成还是中途失败退出，统一关闭加成
            self.close_buff_after_task()
            self.log_summary(t0, self.SUMMARY_TITLE)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.default_config.update({
            "Buff Enable": [],
        })

        self.config_description.update({
            "Buff Enable": "选择需要打开的加成，不选则不开任何加成。",
        })

        self.config_type.update({
            "Buff Enable": {
                "type": "multi_selection",
                "options": self.BUFF_NAMES.copy(),
            },
        })

    def _open_buff_early(self):
        """buff 主页化：任务流程开头在主页（庭院）提前开启配置的加成。

        此刻必须在主页：走「加成」灯笼入口展开面板；若调用点已被导航到别处
        （灯笼不可见）则开启失败返回 False——加成只在主页操作，不做探索途中补开。
        幂等：本段加成生效期内已提前开启过则直接返回 True，不重复开面板。
        返回与 open_buff 同口径：未配置加成/已提前开启/开启成功均 True。
        """
        selected = self.config.get("Buff Enable", [])
        if not selected:
            return True
        if self._buff_early_done:
            return True
        if self.open_buff(selected):
            self._buff_early_done = True
            self.log_info("加成已在主页提前开启")
            return True
        # 开启失败不复位标记：留给后续调用点（如队员分支导航前仍在主页时）补开一次
        self.log_info("加成未开启/开启失败")
        return False

    # ---------- 创建队伍弹窗「不公开」勾选复核（大厅/副本建队弹窗共用） ----------
    # 组队大厅常量默认值见 TeamHubNavigator.PRIVATE_BOX/PRIVATE_CHECK_PATCH；
    # 真蛇等场景建队弹窗用自有几何传参。

    def _private_confirmed(self, box=None, patch=None):
        """「不公开(仅邀请)」已勾复核：OCR ✅ 前缀为主（conf 0.982），
        蓝勾像素占比兜底（选中 0.6354 / 「所有人」圆点 0.0，阈 0.30）。
        box/patch 可传弹窗自有几何（如经验/金币妖怪 163 两列弹窗版式、真蛇 330
        建队弹窗），缺省用三列弹窗类常量。已勾直接跳过补点——重复点击会把
        勾选切回公开，已开启状态绝不补点。"""
        hits = self.ocr(match=re.compile('不公开|仅邀请'),
                        box=self.box_of_screen(*(box or self.PRIVATE_BOX))) or []
        if not hits:
            return False
        if any('✅' in (b.name or '') or '☑' in (b.name or '') or '√' in (b.name or '') for b in hits):
            return True
        return self._blue_patch_checked(patch)

    def _blue_patch_checked(self, patch=None):
        """蓝勾色块占比判定（b>r+40 且 b>90；选中 0.6354 / 未选圆点 0.0）；
        patch=归一化 (x1,y1,x2,y2)，缺省三列弹窗蓝勾色块类常量。
        真蛇「自动准备」开关同款判定（实帧 333 未勾 0.0 / 334 已勾 0.382）。"""
        frame = getattr(self, 'frame', None)
        if frame is None:
            return False
        fh, fw = frame.shape[:2]
        x1, y1, x2, y2 = patch or self.PRIVATE_CHECK_PATCH
        patch = frame[int(y1 * fh):int(y2 * fh), int(x1 * fw):int(x2 * fw)].astype(int)
        if patch.size == 0:
            return False
        b, r = patch[..., 0], patch[..., 2]
        return bool((((b > r + 40) & (b > 90)).mean()) > 0.30)
