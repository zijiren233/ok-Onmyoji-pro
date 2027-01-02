"""在诊断页复制截图路径，或从当前窗口截一帧做 OCR。"""

import logging

logger = logging.getLogger('ok')

_patched = False
_TOAST_MAX = 160


class _DirectOcrJob:
    """后台直跑 OCR 的 job 壳：future 承载 RunResult，复用 _on_ocr_done 的 toast 路径。"""

    def __init__(self):
        import concurrent.futures
        self.future = concurrent.futures.Future()


def _run_ocr_direct(self):
    """单独取帧并调用框架 OCR，避免诊断触发游戏任务的弹窗点击。"""
    import threading

    from ok import BaseTask
    from ok.core.code_runner import RunResult
    from ok.device.capture import CAPTURE_BUSY_WAIT
    from ok.ui.qt.kit.feedback import show_toast

    # 经被补丁页面所属实例的 executor / og 取运行时对象（同进程多实例隔离，不读全局 og）
    executor = getattr(self, 'executor', None)
    page_og = getattr(self, 'og', None) or getattr(executor, 'og', None)
    if executor is None and page_og is not None:
        executor = getattr(page_og, 'executor', None)
    if executor is None:
        return
    device_manager = getattr(executor, 'device_manager', None)
    if device_manager is None and page_og is not None:
        device_manager = getattr(page_og, 'device_manager', None)

    tasks = executor.get_all_tasks()
    if not tasks:
        return
    owner = getattr(executor, 'exclusive_owner', None)
    if owner:
        show_toast(self, f'执行器被 {owner} 独占，OCR 暂不可用', 'OCR', tone='danger')
        return
    if executor.paused:
        show_toast(self, '请先启动后再 OCR', 'OCR', tone='danger')
        return
    task = tasks[0]
    self.ocr_button.setEnabled(False)
    job = _DirectOcrJob()

    def run():
        result = RunResult()
        try:
            capture = device_manager.capture_method if device_manager is not None else None
            frame = capture.get_frame(busy_wait=CAPTURE_BUSY_WAIT) if capture is not None else None
            if frame is None:
                raise RuntimeError("无法获取当前窗口截图")
            result.raw = BaseTask.ocr(task, frame=frame, log=True, screenshot=True)
            if result.raw is not None:
                result.value = repr(result.raw)
        except Exception:
            import traceback
            result.error = traceback.format_exc()
        job.future.set_result(result)
        # 跨线程 emit 走 Qt 队列连接，_on_ocr_done 回到 GUI 线程执行
        self.ocr_done.emit(job, None)

    threading.Thread(target=run, name='DiagnosisOcr', daemon=True).start()


def install_diagnosis_patch():
    """给 DiagnosisPage 的截图查看器加「复制路径」按钮，并把 OCR 换成后台直跑。
    重复安装幂等。"""
    global _patched
    if _patched:
        return
    from PySide6.QtWidgets import QApplication

    from ok.ui.qt.debug import diagnosis_page as mod
    from ok.ui.qt.kit.buttons import Button
    from ok.ui.qt.kit.feedback import show_toast

    page_cls = mod.DiagnosisPage
    orig_init = page_cls.__init__
    orig_show_selection = page_cls._show_selection

    def _copy_path(self):
        """把当前查看的截图完整路径复制到剪贴板。"""
        path = getattr(self.view, 'path', None)
        if not path:
            return
        QApplication.clipboard().setText(path)
        text = path if len(path) <= _TOAST_MAX else path[:_TOAST_MAX] + '…'
        show_toast(self, f'已复制：{text}', '复制路径', tone='success')

    def _init_with_copy_button(self, *args, **kwargs):
        orig_init(self, *args, **kwargs)
        try:
            self.copy_path_button = Button('复制路径', variant='subtle')
            self.copy_path_button.setToolTip('复制当前截图文件的完整路径，便于粘贴分享')
            self.copy_path_button.setEnabled(False)
            self.copy_path_button.clicked.connect(lambda: _copy_path(self))
            # 定位包含「在文件夹中显示」按钮的那一行工具栏，紧随其后插入
            bar = None
            parent = self.reveal_button.parentWidget()
            if parent is not None and parent.layout() is not None:
                for i in range(parent.layout().count()):
                    item = parent.layout().itemAt(i)
                    sub = item.layout() if item is not None else None
                    if sub is not None and sub.indexOf(self.reveal_button) >= 0:
                        bar = sub
                        break
            if bar is not None:
                bar.insertWidget(bar.indexOf(self.reveal_button) + 1, self.copy_path_button)
            else:
                logger.warning('诊断页工具栏定位失败，「复制路径」按钮未添加')
        except Exception as e:
            logger.warning(f'诊断页「复制路径」按钮添加失败: {e}')

    def _show_selection_with_copy_state(self):
        orig_show_selection(self)
        try:
            self.copy_path_button.setEnabled(getattr(self.view, 'path', None) is not None)
        except Exception as e:
            logger.debug(f'诊断页「复制路径」状态刷新失败: {e}')

    page_cls.__init__ = _init_with_copy_button
    page_cls._show_selection = _show_selection_with_copy_state
    page_cls.run_ocr = _run_ocr_direct
    _patched = True
    logger.info('诊断页「复制路径」按钮与 OCR 直跑已启用')
