"""专项验证任务的兼容导出。"""

from src.tasks.verify.navigation import (
    VerifyBackHome as VerifyBackHome,
    VerifyEnterExplore as VerifyEnterExplore,
    VerifyChapterDetail as VerifyChapterDetail,
    VerifyEnterScene as VerifyEnterScene,
    VerifyRaidPage as VerifyRaidPage,
    VerifyRyouPage as VerifyRyouPage,
    VerifyShikigamiSouls as VerifyShikigamiSouls,
    VerifyRaidPreset as VerifyRaidPreset,
    VerifyHomeProbe as VerifyHomeProbe,
    VerifySceneProbe as VerifySceneProbe,
)
from src.tasks.verify.courtyard import (
    VerifyBuffState as VerifyBuffState,
    VerifyBuffOpen as VerifyBuffOpen,
    VerifyBuffClose as VerifyBuffClose,
    VerifyBuffCloseHere as VerifyBuffCloseHere,
    VerifyBuffToggle as VerifyBuffToggle,
    VerifyIdleChat as VerifyIdleChat,
    VerifyIdleShikigami as VerifyIdleShikigami,
    VerifyIdleStare as VerifyIdleStare,
    VerifyIdleRandom as VerifyIdleRandom,
    VerifySwipeMessages as VerifySwipeMessages,
)
from src.tasks.verify.battle import (
    VerifyLoopReadTickets as VerifyLoopReadTickets,
    VerifyLoopConfig as VerifyLoopConfig,
    VerifyLoopExplore as VerifyLoopExplore,
    VerifyLoopRaid as VerifyLoopRaid,
    VerifyOneFight as VerifyOneFight,
    VerifyOneLap as VerifyOneLap,
    VerifyRaidLevel as VerifyRaidLevel,
    VerifyBondlingPage as VerifyBondlingPage,
    VerifyRaidOne as VerifyRaidOne,
    VerifyRyouRaid as VerifyRyouRaid,
)
from src.tasks.verify.diagnostics import (
    VerifyCaptureLink as VerifyCaptureLink,
    VerifyOcr as VerifyOcr,
    VerifyNotify as VerifyNotify,
    VerifyStop as VerifyStop,
    VerifyCapture as VerifyCapture,
)
from src.tasks.verify.config_checks import (
    _read_raw_json_dict as _read_raw_json_dict,
    VerifyScheduleConfig as VerifyScheduleConfig,
    VerifyBatchConfig as VerifyBatchConfig,
    VerifyProfilesIntegrity as VerifyProfilesIntegrity,
    VerifyConfigsHealth as VerifyConfigsHealth,
)
