# 开发指南

项目使用 Python 3.12 和 PySide6。按项目首页的源码安装步骤创建虚拟环境。
开发环境还需安装测试和检查工具 `python -m pip install ruff==0.17.6 polib`。

## 代码入口

| 目录或文件 | 职责 |
| --- | --- |
| `main.py`、`src/bootstrap.py` | 启动、配置迁移、框架和界面接入 |
| `src/config.py`、`src/globals.py` | 任务注册和可调度任务映射 |
| `src/tasks/` | 游戏任务、导航、战斗与识别 |
| `src/scheduler_model.py`、`src/batch_model.py` | 调度方案与批次的校验和持久化 |
| `src/ui/` | 自定义页面和框架界面适配 |
| `assets/`、`src/feature_boxes.py` | 模板、标注和搜索范围 |
| `i18n/` | 界面翻译目录和编译后的目录文件 |

## 修改任务

从已注册的任务入口验证改动。OCR 的 `box` 参数使用 `box_of_screen()` 返回的框，屏幕归一化坐标用于定义区域和点击。设置应随执行条件显示。开关和枚举用 `sub_configs`，非空文本、数值范围或多条可选路径用 `src.task_settings.show_when` 并列出需要监听的配置键。隐藏设置时保留已填值。

自己按归一化坐标裁帧时，下标先钳到画面范围内再切片：坐标加减偏移后可能越出画面（列表拖动中途、贴边的卡位），负下标在 numpy 切片里是从右边数，裁出来是空图或错图，交给 OpenCV 直接抛错。

点击挑战、完成指定换队后，调用 `prepare_battle(first_battle=...)`。它会等待开战，在 1.2 秒和五张新帧的窗口内两次识别到亮鼓，并且当前帧仍显示亮鼓时才点击准备。战斗外的换队（式神录应用御魂、页面级「队伍预设」出战）走这条连续确认口径，防止点到换队后重载的暗鼓；准备页「预设」面板刚出战收起的等待页面早已落定，传 `quick_drum=True` 单帧亮鼓即点。首场确认自动战斗。如果确认前已经结算或本场未读清模式，下一场继续确认。确认成功后的续场只按配置点绿标。

有专属结算页的玩法可传入 `observe` 检查当前帧。进入战斗时返回 `battle`，结算时返回玩法自己的状态，未识别时返回 `None`。需要自行处理这些状态时，用 `wait_battle_start()` 取得状态和是否点过鼓，再按需调用 `apply_battle_controls(first_battle=...)`。组队需要在点鼓后设置「自动准备」时，传 `return_on_ready=True`。等待、计数和点鼓都由共享入口负责。开战瞬间的模式文字可能是瞬时镜像（「手动」一闪后转「自动」），入场帧的读取不参与切换投票，切换需后续三张新帧持续读到手动。

挑战前需要锁定阵容时调用 `lock_lineup_while_auto_pending(...)`：自动战斗尚未确认的场次逐场复检并锁定，任意一场确认成功后沿用已锁阵容不再重检（不限首场）。换队当场可能重置锁态，换队后的补锁由调用方直接调用 `Lock_team`；换队发生在 run 入口（循环外一次性）的玩法，首轮复检依赖 run 入口复位后 `_auto_check_pending` 必为 True 的时序，仍经本方法。

改任务名时同时检查任务映射、旧名称迁移、配置档案、调度和批次引用。改显示文案时保留已持久化的配置键和选项值，更新对应的 gettext 翻译并重新编译。

通用战斗入口在 `src/tasks/mixins/battle_entry.py`，结算在 `battle_settlement.py`。使用 `Find_finish()` 的任务收到 `1` 时可以累计胜场，收到 `2` 时按失败处理。页面超时或奖励仍未关闭时返回 `3`。

任务结束时的回主页由 `BaseOmjTask` 统一保证：自己写了 `run()` 的任务一经定义就被包上收尾，打完、中途 `return False`、抛错之后，人不在主页就回主页（`_back_home_if_away`，已在主页不动作），流程里不必再各写一遍 `try/finally`；流程自己回过庭院的照旧。要留在当前画面的收尾（转场或结算待下次核对、战斗中失去画面）在流程里把 `self._keep_scene` 置 `True`，标记在每轮开头清掉。结束时不该回主页的任务（重启游戏）声明 `RETURN_HOME_AFTER = False`，并登记进 `tests/test_finish_at_home.py` 的例外表；后台触发任务不包。

回主页的两个入口分工：`In_Home` 只探测（除了关掉盖着主页特征的右上角红叉，不点场景里的任何键），别往里加「见到某个按钮就点」的判断——闲庭的庭院、战斗准备页、战斗中左上角是同一颗返回/退出键，按它认「闲庭模式」会在战斗里点到退出战斗。没有主页按钮的场景页统一由 `Back_Home` 的「左上角的返回键」（`_click_scene_back`）退出；人还在战斗里的先按战斗内退出走（`_exit_running_battle`，弹窗正文写着退出战斗才点确定）。

手动停止是另一条路：`BuffBattleTask.run` 接住停止异常后排队一个「停止后回庭院」任务（`src/tasks/stop_navigation.py`），按每一张新截图识别下一步（退出弹窗、结算、战斗页、庭院、返回键、右上红叉），到庭院为止。停止时还在进行的后台状态要在这里收掉，不能只看人在庭院：组队类任务庭院里还挂着匹配横幅时先取消匹配（`TeamHubNavigator._stop_cancel_button`，叉叉 → 弹窗「确定」），横幅没了才算到位。别的玩法停止时有类似的后台状态（排队、匹配中），给任务加同名的钩子或自己的识别函数。

任务类的 `README` 可写小节、普通段落和列表。流程图由 `FLOW_CHART` 定义，参考表可由 `FLOW_TABLES` 提供。界面和 PNG 共用渲染器，流程图语法见 `src/ui/flow_dsl.py`。

当期爬塔（`GameEventsBattleTask`）的流程各期活动都一样：从庭院进活动、领每日首次进入的奖励、进活动里带「战斗」标签的爬塔玩法、按剩余次数连战。换活动改类上的 `EVENT_NAME`（活动首页卡片和玩法页标题上的大字），流程图和识别都从它来；说明不带活动名，gettext 目录不用跟着改。没来得及改也能尽力进：活动首页的入口卡片按「战斗」标签找，卡片放在哪一列各期不同，整屏都搜（`CARD_SEARCH_BOXES`，左右两块、中间重叠一截），标签旁那一列大字就是玩法名，玩法页的标题按它认；标题也认不出时，点过卡片后新出现的「剩余 N 次」那一行也算进了玩法页（首页上本来就写着的不算），并把读到的标题记成玩法名；「战斗」标签不止一张又对不上 `EVENT_NAME` 的不猜，只读到活动名时也只认竖排的一列大字（横排的是别的页面上的字）。庭院里活动入口的图案每期都换、锚点也略有出入，不做模板：`ENTRY_RECTS` 按 `In_Home` 认出的庭院（1 经典庭院、2 狐栖归处）给几个量到的点击矩形，点完以活动页出现为准，没进去先回庭院再试下一个位置。出了新皮肤或入口挪了位，就在真实帧上量出入口图标的中心，往 `ENTRY_RECTS` 加一项，并把它补进 `tests/test_tower_frames.py` 的实测表。页面版式每期也会漂移（按钮换位、面板平移），能按文字定位的不写死坐标：玩法页的「队伍预设」入口按底部文字行里的位置算，图标在它正上方。有「出战」按钮的预设面板刚打开时选中的队伍不满员，「出战」会让位给一行提示，调用 `switch_team_by_page_panel` 时一并传 `open_re`/`open_box` 认这行提示，面板才算开着。

## 验证

```powershell
ruff check .
python -m compileall -q main.py main_debug.py deploy.py src tests tools
python tools/parallel_test.py -j 12
python tools/export_flowcharts.py --check
python tools/startup_probe.py
```

`parallel_test.py` 按测试模块分片并行（worker 复用框架导入），跑完输出每模块耗时排行，
据排行拆分慢模块可进一步提速；耗时缓存在系统临时目录、不入仓库。`-j 1` 与
`python -m unittest discover tests` 等价，作为串行兜底口径保留。传模块名子串可只跑匹配模块
（如 `python tools/parallel_test.py bondling`）。

可用 `python tools/export_flowcharts.py --task AbyssShadowsTask` 导出单个任务的流程页，用于检查文本和布局。真机验证前确认目标窗口与游戏状态。

启动探针使用当前 Python 环境，在独立子进程中加载项目配置、注册任务并检查截图保留补丁。工作目录、实例配置、日志、截图和点击截图都位于临时目录。探针使用空设备管理器，跳过游戏连接、任务执行和应用重启。两个临时截图目录均放入过期和近期样本，以验证清理结果。

默认使用任务的初始配置。要复验部署副本并加载已有设置，将 `$working` 设为该副本的根目录，然后运行下列命令。`--config-dir` 只复制指定实例目录顶层的 JSON，原文件保持原样。复验其他实例时同时指定对应编号和配置目录。

```powershell
python tools/startup_probe.py --project-root $working --config-dir "$working/configs"
python tools/startup_probe.py --project-root $working --instance 2 --config-dir "$working/configs/instance_2"
```

用应用的 OCR 和模板引擎回放真实截图，覆盖目标页面、同页干扰项与其他页面。记录截图状态和分辨率。`tools/ocr_audit.py` 可检查 OCR 裁框与置信度，`tools/tpl_match.py` 可按素材编号查看 OpenCV 的原始匹配分数；运行时模板还可能使用掩膜。

测试优先读取 `OK_ASSET_LIB` 指定的素材库。未指定时会查找默认素材目录。提交前检查测试报告中的跳过项，并分别记录真实帧回放和实际游戏操作的结果。

## 部署

从运行副本执行 `python deploy.py --status` 查看版本，执行 `python deploy.py --branch full-fixed` 更新分支。更新后核对部署提交并重新启动。源码检出用于开发，运行副本用于部署。

推送 `v*` 标签会为对应提交构建安装程序。手动运行 GitHub Actions 的 `Build` 时，填写仓库里已有的版本标签。日常分支更新直接部署到运行副本。

## 素材库复验

从素材库的 `README.md` 按功能查找截图。`archive/README.md` 记录已确认的页面状态和坐标。成对截图使用 `*_orig.png` 回放，只有一张原图的素材使用未标注的 PNG。[ok-Onmyoji-assest 素材库](https://github.com/zijiren233/ok-Onmyoji-assest)

修改识别逻辑时先确认素材对应的页面状态，再用原始帧覆盖正例和反例。素材库中的编号、截图日期和个人路径只用于检索，代码和产品文案应写识别条件与操作结果。涉及转场、点击结果、活动时间或账号状态的结论需要实机复核，离线帧只能验证识别和坐标。

狭间暗域「极」的区域击破奖励高于「难」，怪物血量随寮通关用时调整。游戏公告未给出个人伤害档位随血量变化的公式。战报与怪物页的血量用于选怪，怪物页的奖励剩余数用于核对个人名额。[网易 3 月 18 日维护公告，第 7 条](https://yys.163.com/gonggao/20260317/23022_1291608.html)

流程页的「难」列采用玩家提供的难模式个人奖励表。在一场双倍血量的「极」中，玩家记录了两次随机奖励的目标为精英 874 万、副将 1682 万，首领有伤害即可。其他档位和更高血量下的门槛仍需分别核实。素材库有一组精英成绩 64,363,386、实领 8,000 金币的对应画面，可用于交叉核对。更新目标时一并检查任务常量、流程页和战斗退出测试。[攻略图及作者说明](https://www.sina.cn/news/detail/5278969637115341.html) · [正式服实测记录](https://www.sina.cn/news/detail/5278999229243032.html)
