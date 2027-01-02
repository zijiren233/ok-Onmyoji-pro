import logging
import os
import sys

import numpy as np
from ok import ConfigOption

from src.instances import config_folder as _instance_config_folder
from src.instances import load_instance_name, window_title
from src.tasks.VerifyTasks import VERIFY_CLASSES

logger = logging.getLogger(__name__)

# 本地源码运行显示 dev；发布时由 CI 写入 Tag，deploy.py 本地部署会写入 dev-<分支>
version = "dev"


def _get_instance_id():
    """从命令行 --instance N 或环境变量 OK_INSTANCE 获取实例编号，默认 1；
    非法值（如 --instance abc、0、负数）告警后按默认处理，不阻断启动。"""
    value = None
    for i, arg in enumerate(sys.argv):
        if arg == '--instance' and i + 1 < len(sys.argv):
            try:
                value = int(sys.argv[i + 1])
            except ValueError:
                logger.warning(f"非法的 --instance 值 {sys.argv[i + 1]!r}，按默认实例 1 处理")
                break
    if value is None:
        env = os.environ.get("OK_INSTANCE", "")
        value = int(env) if env.isdigit() else 1
    if value < 1:
        # 0/负数没有实例目录（1 号是 configs 根，其余从 instance_2 起），配置会落进
        # 别人的目录，锁名还带着原编号，单实例守卫互相拦不住——一律按缺省兜底
        logger.warning(f"实例编号 {value} 不合法（至少为 1），按默认实例 1 处理")
        value = 1
    return value


_instance_id = _get_instance_id()
# 窗口标题用的实例名，启动时读定（configs/instance.json，见 src/instances.py）；
# 运行中改名由多开助手即时改写 gui_title
_instance_name = load_instance_name(_instance_id)

# 协助悬赏封印邀请弹窗（好友邀请协战）的处理方式：探索图/突破页等任意挂机页面都可能
# 弹出，按任务各自声明会出现配置多真源与漏配，收为全局设置一次，所有任务共用。
# 组队、匹配等多人会话进行中一律拒绝（接受会跳去悬赏页，把同队的人晾在房间里），不看这里
coop_invite_config = ConfigOption('协作邀请', {
    'Coop Invite': '接受',
}, config_description={
    'Coop Invite': '协助悬赏封印邀请弹窗：自动接受或拒绝（每次点击/滑动前自动检测）；'
                   '组队、匹配等多人玩法进行中一律拒绝，不离开队伍',
}, config_type={
    'Coop Invite': {'type': 'drop_down', 'options': ['接受', '拒绝']},
}, description='好友协助悬赏封印的邀请弹窗如何处理，全局设置一次，所有任务共用')


def make_bottom_right_black(frame):
    """把截图右下角涂黑，用于遮挡游戏 UID 等干扰识别的区域。

    作为 config['screenshot_processor'] 挂钩使用，默认不启用。
    """
    try:
        height, width = frame.shape[:2]
        black_width = int(0.13 * width)
        black_height = int(0.025 * height)
        start_x = width - black_width
        start_y = height - black_height
        black_rect = np.zeros((black_height, black_width, frame.shape[2]), dtype=frame.dtype)
        frame[start_y:height, start_x:width] = black_rect
        return frame
    except Exception as e:
        logger.warning(f"右下角涂黑处理失败（跳过）: {e}")
        return frame


def make_config(instance_id, **overrides):
    """构造一个实例的完整配置字典（嵌套结构各自独立，多实例互不污染）。

    同进程嵌入模式（总控窗）每个实例调一次；headless 单实例路径继续用模块级 config。
    overrides 里 config_logger=False 表示运行时不再配置全局日志（壳进程已配置过）。
    """
    instance_name = load_instance_name(instance_id)
    cfg = {
    'check_mutex': False,
    'custom_tasks': True,  # 允许创建和编辑自定义任务
    'debug': False,
    'use_gui': True,
    'config_folder': _instance_config_folder(instance_id),  # 多开时各自使用 configs/instance_N
    'instance_id': instance_id,  # 多开实例编号，用于日志等分目录
    'global_configs': [coop_invite_config],
    # 'screenshot_processor': make_bottom_right_black,  # 需要遮挡右下角 UID 时启用
    'gui_icon': 'icons/icon.png',
    'wait_until_before_delay': 0,
    'wait_until_check_delay': 0,
    # wait_until 首次满足条件后再等待复查一次，避免滑动动画中途被误判为到位
    'wait_until_settle_time': 0.5,
    'ocr': {
        'lib': 'onnxocr',
        'auto_simplify': True,  # 繁体自动转简体，需选用可识别繁体的 OCR 模型
        'params': {
            'use_openvino': True,
        }
    },
    'windows': {  # PC 端游戏配置
        'exe': ['onmyoji.exe', 'MuMuNxDevice.exe', 'onmyoji_future.exe'],
        # 'hwnd_class': 'UnrealWindow',  # 窗口重名时可用于精确匹配
        'interaction': ['PostMessage'],  # 后台点击方式；前台强制方案有 Pynput/PyDirect
        # 截图后端按顺序尝试：优先 WGC，失败退回 BitBlt_RenderFull
        'capture_method': ['WGC', 'BitBlt_RenderFull'],
        'check_hdr': False,    # 检测到 AutoHDR 时仅提示，不禁止使用
        'force_no_hdr': False, # 置 True 则检测到 AutoHDR 时禁止使用
        'require_bg': True     # 要求支持后台截图
    },
    'adb': {  # 模拟器走原生截图与输入，速度更快；真机及其他模拟器走 adb
        'packages': ['com.netease.onmyoji.wyzymnqsd_cps', 'com.netease.onmyoji']
    },
    'start_timeout': 60,
    'window_size': {  # ok-script 主窗口尺寸
        'width': 1200,
        'height': 800,
        'min_width': 600,
        'min_height': 450,
    },
    'supported_resolution': {
        'ratio': '16:9',
        'min_size': (1280, 720),
        # 非 16:9 窗口自动缩放到以下分辨率之一
        'resize_to': [(2560, 1440), (1920, 1080), (1600, 900), (1280, 720)],
    },
    'links': {
        'default': {
            'github': 'https://github.com/zijiren233/ok-Onmyoji-pro',
        }
    },
    # 截图保存目录；保留策略见 src/ui/screenshot_patch.py（自动修剪旧文件与超限体积）
    'screenshots_folder': "screenshots",
    'custom_tabs': [['src.ui.MyTab', 'MyTab'], ['src.ui.ScheduleTab', 'ScheduleTab'],
                    ['src.ui.BatchTab', 'BatchTab'], ['src.ui.BackupTab', 'BackupTab'],
                    ['src.ui.UpdateTab', 'UpdateTab']],
    'gui_title': window_title(instance_name),
    'template_matching': {
        'coco_feature_json': os.path.join('assets', 'coco_annotations.json'),
        'default_horizontal_variance': 0.002,
        'default_vertical_variance': 0.002,
        'default_threshold': 0.8,
    },
    'version': version,
    'my_app': ['src.globals', 'Globals'],  # 全局单例，任务内通过 og.my_app 访问
    'onetime_tasks': [  # 用户手动点击运行的任务，按界面分组排列
        # ── 日常 ──
        ["src.tasks.DailyTask", "DailyTask"],
        ["src.tasks.CourtyardAffairTask", "CourtyardAffairTask"],
        ["src.tasks.MailTask", "MailTask"],
        ["src.tasks.DelegationTask", "DelegationTask"],
        ["src.tasks.UtilizeTask", "UtilizeTask"],
        ["src.tasks.OrchidsTask", "OrchidsTask"],
        ["src.tasks.WantedQuestsTask", "WantedQuestsTask"],

        # ── 日常-战斗 ──
        ["src.tasks.AreaBossTask", "AreaBossTask"],
        ["src.tasks.RealmRaidTask", "RealmRaidTask"],
        ["src.tasks.GoldYoukaiTask", "GoldYoukaiTask"],
        ["src.tasks.ExperienceYoukaiTask", "ExperienceYoukaiTask"],
        ["src.tasks.NianBeastTask", "NianBeastTask"],

        # ── 日常-寮内 ──
        ["src.tasks.HuntTask", "HuntTask"],
        ["src.tasks.GateTask", "GateTask"],
        ["src.tasks.AbyssShadowsTask", "AbyssShadowsTask"],
        ["src.tasks.BanquetTask", "BanquetTask"],

        # ── 战斗 ──
        ["src.tasks.SoulZonesTask", "SoulZonesTask"],
        ["src.tasks.SougenbiTask", "SougenbiTask"],
        ["src.tasks.ExplorationTask", "ExplorationTask"],
        ["src.tasks.ShardChallengeTask", "ShardChallengeTask"],
        ["src.tasks.ExploreRaidLoopTask", "ExploreRaidLoopTask"],
        ["src.tasks.AwakeTask", "AwakeTask"],
        ["src.tasks.GoryouRealmTask", "GoryouRealmTask"],
        ["src.tasks.BondlingTask", "BondlingTask"],
        ["src.tasks.HeroTask", "HeroTask"],
        ["src.tasks.SekijiTask", "SekijiTask"],
        ["src.tasks.YoukiSealTask", "YoukiSealTask"],

        # ── 周常 ──
        ["src.tasks.SecretTask", "SecretTask"],
        ["src.tasks.DuelTask", "DuelTask"],
        ["src.tasks.TrueOrochiTask", "TrueOrochiTask"],

        # ── 活动 ──
        ["src.tasks.GameEventsBattleTask", "GameEventsBattleTask"],
        ["src.tasks.UberBossTask", "UberBossTask"],

        # ── 工具 ──
        ["src.tasks.BatchRunnerTask", "BatchRunnerTask"],
        ["src.tasks.RestartGameTask", "RestartGameTask"],
        ["ok", "DiagnosisTask"],

        # ── 验证 ──
        # 大型任务拆出的最小功能单元，可独立运行与判定；只进任务页「验证」分组，
        # 不进 globals.TASK_MAP（计划任务引擎不收录验证项）
        *[["src.tasks.VerifyTasks", c.__name__] for c in VERIFY_CLASSES],
    ],
    'trigger_tasks': [  # 后台自动运行的触发任务
        ["src.tasks.ScheduledTasksRunner", "ScheduledTasksRunner"],
        # 备选后台任务，需要时取消注释启用：
        # ["src.tasks.AutoRecover", "AutoRecover"],
        # ["src.tasks.AutoLoginTask", "AutoLoginTask"],
    ],
    }
    cfg.update(overrides)
    return cfg


# headless 单实例路径与既有测试的兼容入口（嵌入模式走 make_config）
config = make_config(_get_instance_id())
