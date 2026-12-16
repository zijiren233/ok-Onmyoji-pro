"""验证任务族：把正式任务拆成可独立运行、可单独判定通过/失败的最小单元。

每个验证项都是普通的一次性任务，在任务页拥有独立的启动、停止、日志与配置，直接复用
正式任务的代码路径。全部声明 group_name="验证"（任务页自动生成「验证」分组），命名格式
为「<图标> 验证-<类别>-<功能>」。

模块划分：
  mixin.py  —— VerifyMixin、VerifyTask 基类及公共常量与断言/截图辅助方法
  tables.py —— 页面/步骤/单场/主页入口声明表及动态验证类工厂
  navigation.py、courtyard.py、battle.py —— 游戏导航、庭院和战斗验证
  diagnostics.py、config_checks.py —— 运行环境和配置检查
  items.py —— 专项验证任务的兼容入口
  runner.py —— 汇总运行器（VerifyRunner、VerifyFavorites、VerifyAll）
"""
from src.tasks.verify.items import (
    VerifyBackHome,
    VerifyBatchConfig,
    VerifyBondlingPage,
    VerifyBuffClose,
    VerifyBuffCloseHere,
    VerifyBuffOpen,
    VerifyBuffState,
    VerifyBuffToggle,
    VerifyCapture,
    VerifyCaptureLink,
    VerifyChapterDetail,
    VerifyConfigsHealth,
    VerifyEnterExplore,
    VerifyEnterScene,
    VerifyHomeProbe,
    VerifyIdleChat,
    VerifyIdleRandom,
    VerifyIdleShikigami,
    VerifyIdleStare,
    VerifyLoopConfig,
    VerifyLoopExplore,
    VerifyLoopRaid,
    VerifyLoopReadTickets,
    VerifyNotify,
    VerifyOcr,
    VerifyOneFight,
    VerifyOneLap,
    VerifyProfilesIntegrity,
    VerifyRaidLevel,
    VerifyRaidOne,
    VerifyRaidPage,
    VerifyRaidPreset,
    VerifyRyouPage,
    VerifyRyouRaid,
    VerifySceneProbe,
    VerifyScheduleConfig,
    VerifyStop,
    VerifySwipeMessages,
    VerifyShikigamiSouls,
)
from src.tasks.verify.mixin import SHOT_FOLDER, VERIFY_GROUP, VerifyMixin, VerifyTask
from src.tasks.verify.runner import SHARED_KEYS, VerifyAll, VerifyFavorites, VerifyRunner
from src.tasks.verify.tables import (
    GENERATED,
    HOME_BOTTOM,
    HOME_ITEMS,
    ONCE_ITEMS,
    OWNERS,
    PAGE_ITEMS,
    STEP_ITEMS,
    build_generated_classes,
)

# 将声明表动态生成的类绑定到包命名空间，便于直接按类名导入
for _cls in GENERATED:
    globals()[_cls.__name__] = _cls
del _cls

RUNNABLE = (
    [VerifyCaptureLink, VerifyOcr, VerifyNotify, VerifyScheduleConfig, VerifyBatchConfig,
     VerifyProfilesIntegrity, VerifyConfigsHealth]
    + [c for c in GENERATED if c.SECTION in ("主页入口", "页面导航")]
    + [
        VerifyBackHome, VerifyEnterExplore, VerifyChapterDetail, VerifyEnterScene,
        VerifyHomeProbe, VerifySceneProbe,
        VerifyRaidPage, VerifyRaidLevel, VerifyRyouPage, VerifyShikigamiSouls, VerifyRaidPreset,
        VerifyBondlingPage,
        VerifyBuffState, VerifyBuffOpen, VerifyBuffToggle, VerifyBuffClose, VerifyBuffCloseHere,
        VerifyIdleChat, VerifyIdleShikigami, VerifyIdleStare, VerifyIdleRandom,
        VerifySwipeMessages,
        VerifyLoopReadTickets, VerifyLoopConfig,
    ]
    + [c for c in GENERATED if c.SECTION == "日常步骤"]
    + [
        VerifyCapture, VerifyStop,
        VerifyOneFight, VerifyOneLap, VerifyRaidOne, VerifyRyouRaid, VerifyLoopExplore, VerifyLoopRaid,
    ]
    + [c for c in GENERATED if c.SECTION == "战斗"]
)

BY_TITLE = {c.TITLE: c for c in RUNNABLE}
if len(BY_TITLE) != len(RUNNABLE):
    _dup_titles = [t for t in BY_TITLE if sum(x.TITLE == t for x in RUNNABLE) > 1]
    raise ValueError(f"验证项 TITLE 重复: {_dup_titles}")

VERIFY_CLASSES = RUNNABLE + [VerifyFavorites, VerifyAll]
if len({c.__name__ for c in VERIFY_CLASSES}) != len(VERIFY_CLASSES):
    _dup_names = sorted({
        c.__name__ for c in VERIFY_CLASSES
        if sum(x.__name__ == c.__name__ for x in VERIFY_CLASSES) > 1
    })
    raise ValueError(f"验证项类名重复: {_dup_names}")

__all__ = [
    "VERIFY_GROUP",
    "SHOT_FOLDER",
    "SHARED_KEYS",
    "HOME_BOTTOM",
    "OWNERS",
    "PAGE_ITEMS",
    "STEP_ITEMS",
    "ONCE_ITEMS",
    "HOME_ITEMS",
    "GENERATED",
    "build_generated_classes",
    "VerifyMixin",
    "VerifyTask",
    "VerifyRunner",
    "RUNNABLE",
    "BY_TITLE",
    "VERIFY_CLASSES",
    *[c.__name__ for c in VERIFY_CLASSES],
]
