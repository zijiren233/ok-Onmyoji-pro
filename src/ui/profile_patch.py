"""任务配置档案的框架接入补丁（由 src/bootstrap 安装）。

框架的 TaskDetail 是每个任务的设置详情面板。本补丁在它的「设置」页签顶部
注入一行 ProfileBar（保存/应用/删除命名档案）：
- 包裹 show_task：任务切换时同步换绑 ProfileBar；
- 包裹 _show_tab：切到设置页时按任务运行状态刷新按钮可用性。

用猴子补丁而不是 fork 框架文件的原因：ok/ 目录由部署整体投放，应用升级
会覆盖改动；运行时补丁是本项目接入框架的统一惯例（见 src/bootstrap.py）。
"""

import logging

logger = logging.getLogger('ok')


def install_profile_patch():
    try:
        from ok.ui.qt.tasks.tasks_page import TaskDetail
        from src.ui.ProfileBar import ProfileBar
    except Exception as e:  # 无 GUI 环境（如无头测试）无法接入，记录后跳过
        logger.warning(f'ProfileBar 补丁未安装：{e}')
        return

    if getattr(TaskDetail, '_profile_patched', False):
        return
    TaskDetail._profile_patched = True

    original_show_task = TaskDetail.show_task
    original_show_tab = TaskDetail._show_tab

    def show_task_with_profiles(self, task, is_trigger):
        original_show_task(self, task, is_trigger)
        # 首次调用时把档案条插到页签行正下方（TaskDetail 布局挂在 self.card 上）
        bar = getattr(self, 'profile_bar', None)
        if bar is None:
            try:
                bar = ProfileBar()
                self.profile_bar = bar
                self.card.layout().insertWidget(self.card.layout().indexOf(self.pages), bar)
            except Exception as e:
                logger.warning(f'ProfileBar 注入失败：{e}')
                return
        bar.set_task(task)
        bar.show_for_tab(self.tabs.current_key(), self.form if task else None)
        bar.refresh_state(running=bool(getattr(task, 'running', False)))

    def show_tab_with_profiles(self, key):
        original_show_tab(self, key)
        bar = getattr(self, 'profile_bar', None)
        if bar is not None and self.task is not None:
            bar.show_for_tab(key, self.form)
            bar.refresh_state(running=bool(getattr(self.task, 'running', False)))

    TaskDetail.show_task = show_task_with_profiles
    TaskDetail._show_tab = show_tab_with_profiles
    logger.info('ProfileBar 已接入任务详情页（配置档案）')
