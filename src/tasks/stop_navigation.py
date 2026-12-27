"""在执行器空闲时，按每一张新截图执行一次退场操作。"""
import re
import time

from ok.task.exceptions import CaptureException, ExecutorBusyException

from src.tasks.mixins.navigation import _get_kicked_offline


def default_return_action(task, frame):
    """手动停止后的通用退场识别（契灵/悬赏另有细粒度版本）：组队类任务先取消还在排队的匹配
    （任务自己给键，见 TeamHubNavigator._stop_cancel_button）、退出弹窗确定
    （退出游戏/消费类点取消）、其他确认取消、结算拍掉、战斗页退出、
    庭院到位，其余按 Back/Home_Button/右上红叉退。"""
    def read(pattern, rect):
        hits = task.ocr(match=pattern, box=task.box_of_screen(*rect), frame=frame)
        return hits[0] if hits else None

    cancel = getattr(task, '_stop_cancel_button', None)
    if cancel and (button := cancel(frame)):
        return 'cancel_match', button
    if confirm := read(re.compile('^(确认|确定)$'), task.POPUP_OK_BOX):
        prompt = ''.join(hit.name for hit in
                         task.ocr(box=task.box_of_screen(0.25, 0.28, 0.77, 0.58), frame=frame))
        if re.search('退出|离开|返回(庭院|主页)', prompt) and not re.search('游戏|客户端|消耗|购买', prompt):
            return 'dialog', confirm
        return 'dialog', read('取消', (0.31, 0.51, 0.5, 0.70))
    if read(task.CONTINUE_TIP_RE, task.CONTINUE_TIP_BOX):
        return 'continue', task.box_of_screen(*task.CONTINUE_TAP_RECT)
    if any(task.find_one(name, threshold=0.9, box=task.B(name), frame=frame)
           for name in ('Battle_Success', 'Battle_Failure')):
        return 'settle', task.box_of_screen(*task.CONTINUE_TAP_RECT)
    if (read(re.compile('^(自动|手动)$'), task.BATTLE_MODE_BOX)
            or read('准备', task.PREP_READY_BOX)):
        return 'leave', task.box_of_screen(*task.BATTLE_EXIT_RECT)
    if task._find_home_features(frame=frame):
        return 'home', None
    for name in ('Home_Button', 'Back'):
        if button := task.find_one(name, threshold=0.8, box=task.B(name), frame=frame):
            return 'back', button
    if cancel := task.find_feature(['Daily_New_Cancel', 'Cancel_Old'],
                                   box=task.box_of_screen(0.70, 0.05, 1.0, 0.30),
                                   threshold=0.75, frame=frame):
        return 'close', cancel[0]
    return 'wait', None


def _can_return(task, owner):
    executor = task.executor
    if (owner is None or owner.enabled or executor.paused or executor.exit_event.is_set()
            or executor.exclusive_owner is not None or _get_kicked_offline(type(task))):
        return False
    if executor.current_task is not None and executor.current_task is not owner:
        return False

    def pending_control():
        return (bool(getattr(executor, '_job_queue', ()))
                or any(candidate is not owner and candidate.enabled
                       for candidate in getattr(executor, 'onetime_tasks', ())))

    lock = getattr(executor, 'lock', None)
    if lock is None:
        return not pending_control()
    with lock:
        return not pending_control()


def queue_return_home(task, owner, recognize, label):
    executor = task.executor
    if executor.current_job is not None or not _can_return(task, owner):
        return
    capture, interaction = executor.method, executor.interaction
    if capture is None or interaction is None:
        return
    try:
        executor.submit(lambda: _return_home(task, owner, capture, interaction, recognize, label),
                        name=f'{label}停止后回庭院')
    except ExecutorBusyException:
        return  # 设备刚被独占控制接管。


def _return_home(task, owner, capture, interaction, recognize, label):
    executor = task.executor
    job = executor.current_job

    def active():
        return (job is not None and executor.current_job is job and not job.cancel_requested
                and executor.method is capture and executor.interaction is interaction and _can_return(task, owner))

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
                action, button = recognize(task, frame)
                if not active():
                    return False
                if action == 'home':
                    task.log_info(f'{label}已停止，已回到庭院')
                    return True
                if (button is not None and active() and executor.can_capture()
                        and time.monotonic() < deadline):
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
        task.log_warning(f'{label}已停止，未能确认回到庭院')
    return False
