"""契灵手动停止后各页面的退出操作。"""
import re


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
