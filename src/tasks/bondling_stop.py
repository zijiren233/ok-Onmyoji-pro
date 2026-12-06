"""手动停止契灵后的退场导航。"""
import re
import time

from ok.task.exceptions import CaptureException, ExecutorBusyException

from src.tasks.mixins.navigation import _get_kicked_offline


def queue_return_home(task, owner):
    executor = task.executor
    if (owner is None or owner.enabled or executor.current_job is not None
            or executor.exclusive_owner is not None or executor.exit_event.is_set() or executor.paused
            or _get_kicked_offline(type(task))):
        return
    capture, interaction = executor.method, executor.interaction
    if capture is None or interaction is None:
        return
    try:
        executor.submit(lambda: _return_home(task, capture, interaction), name="契灵停止后回庭院")
    except ExecutorBusyException:
        return  # 停止与切换到独占控制同时发生，交给新的控制方。


def _return_home(task, capture, interaction):
    executor = task.executor
    job = executor.current_job

    def active():
        return (job is not None and executor.current_job is job and not job.cancel_requested
                and not executor.exit_event.is_set() and not executor.paused and executor.exclusive_owner is None
                and executor.method is capture and executor.interaction is interaction)

    # 窗口暂时不可见时留出恢复时间。单帧取图和无延时点击避免失联后卡在框架的 sleep 中。
    deadline = time.monotonic() + 30
    clicks = 0
    suspended = getattr(task, '_coop_gate_suspend', False)
    task._coop_gate_suspend = True
    try:
        while active() and time.monotonic() < deadline:
            try:
                frame = capture.get_frame() if executor.can_capture() else None
            except CaptureException:
                frame = None
            if frame is not None:
                action, button = _return_action(task, frame)
                if action == 'home':
                    task.log_info("契灵已停止，已回到庭院")
                    return True
                if button is not None and active() and executor.can_capture() and time.monotonic() < deadline:
                    if clicks >= 10:
                        break
                    task.click_box(button, after_sleep=0)
                    clicks += 1
                    executor.exit_event.wait(1)
                    continue
            executor.exit_event.wait(0.65)
    finally:
        task._coop_gate_suspend = suspended
    if active():
        task.log_warning("契灵已停止，未能确认回到庭院")
    return False


def _return_action(task, frame):
    def read(pattern, rect):
        hits = task.ocr(match=pattern, box=task.box_of_screen(*rect), frame=frame)
        return hits[0] if hits else None

    screen = task._stone_screen(frame=frame)
    if screen in ('shop', 'plate_shop', 'unknown_shop', 'reward', 'preset'):
        return 'close', task.box_of_screen(*task.REWARD_SCROLL_TAP_RECT)
    if screen == 'summon':
        return 'close', task.box_of_screen(*task.SUMMON_CLOSE_BOX)
    if screen == 'spell_link':
        return 'close', task.box_of_screen(0.910, 0.085, 0.928, 0.105)
    if screen == 'settings':
        return 'cancel', read('取消', (0.32, 0.84, 0.51, 0.95))

    confirm = read(re.compile('^(确认|确定)$'), task.POPUP_OK_BOX)
    if confirm:
        leave = read(re.compile(r'(退出|离开)(战斗|挑战|探索|契灵|当前)|返回(庭院|主页)'), (0.25, 0.28, 0.77, 0.58))
        return 'dialog', confirm if leave else read('取消', (0.31, 0.51, 0.5, 0.70))
    if screen == 'confirm':
        return 'cancel', read('取消', (0.31, 0.51, 0.5, 0.70))
    if abandon := read(re.compile('^(放弃结契|放弃)$'), (0.27, 0.77, 0.51, 0.95)):
        return 'abandon', abandon
    if read(task.CONTINUE_TIP_RE, task.CONTINUE_TIP_BOX):
        return 'continue', task.box_of_screen(*task.CONTINUE_TAP_RECT)
    if (read(task.CAP_WIN_TITLE, task.CAP_RESULT_BOX)
            or any(task.find_one(name, threshold=0.9, box=task.B(name), frame=frame)
                   for name in ('Battle_Success', 'Battle_Failure'))):
        return 'settle', task.box_of_screen(*task.REWARD_SCROLL_TAP_RECT)
    if (read(re.compile('^(自动|手动)$'), task.BATTLE_MODE_BOX)
            or task.find_one('Bondling_ManualPlate', threshold=0.82,
                             box=task.box_of_screen(*task.MANUAL_PLATE_BOX), frame=frame)
            or read('准备', task.PREP_READY_BOX)):
        return 'leave', task.box_of_screen(*task.BATTLE_EXIT_RECT)
    if task._find_home_features(frame=frame):
        return 'home', None
    for name in ('Home_Button', 'Back'):
        if button := task.find_one(name, threshold=0.8, box=task.B(name), frame=frame):
            return 'back', button
    if screen in ('catch', 'search', 'area'):
        return 'back', task.box_of_screen(*task.PREP_BACK_RECT)
    return 'wait', None
