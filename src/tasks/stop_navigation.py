"""在执行器空闲时，按每一张新截图执行一次退场操作。"""
import time

from ok.task.exceptions import CaptureException, ExecutorBusyException

from src.tasks.mixins.navigation import _get_kicked_offline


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
