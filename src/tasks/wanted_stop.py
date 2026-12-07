"""悬赏封印手动停止后的页面识别与退场点击。"""
import re

from src.tasks.secret_realm import RACE_BACK_RECT, is_race_layer_table


_WANTED_TITLE_RE = re.compile(r'悬[赏賞]|懸[賞赏]')
_LEAVE_PROMPT_RE = re.compile(r'(退出|离开)(?:当前|本次|本场)?(战斗|挑战|探索)|返回(庭院|主页)')


def wanted_return_action(task, frame):
    """在同一张截图上选择退出按钮，下一帧重新判断弹窗和落点。"""
    def read(pattern, rect):
        hits = task.ocr(match=pattern, box=task.box_of_screen(*rect), frame=frame)
        return hits[0] if hits else None

    ok = read(re.compile(r'^(?:确定|确认)$'), task.POPUP_OK_BOX)
    if ok:
        if read(_LEAVE_PROMPT_RE, (0.25, 0.28, 0.77, 0.58)):
            return 'dialog', ok
        return 'cancel', read('取消', (0.31, 0.51, 0.5, 0.70))

    if read(re.compile('邀请'), (0.30, 0.69, 0.61, 0.89)):
        if cancel := read('取消', (0.14, 0.73, 0.33, 0.87)):
            return 'cancel', cancel

    if is_race_layer_table(task, frame):
        return 'race_back', task.box_of_screen(*RACE_BACK_RECT)
    if settlement := task._settlement_page(read_time=True, read_secret_rank=True, frame=frame):
        _, target = settlement
        return 'settle', task.box_of_screen(*target) if isinstance(target, tuple) else target
    if read(task.REWARD_SCROLL_RE, task.REWARD_SCROLL_BOX):
        return 'close', task.box_of_screen(*task.REWARD_SCROLL_TAP_RECT)
    if read(task.CONTINUE_TIP_RE, task.CONTINUE_TIP_BOX):
        return 'continue', task.box_of_screen(*task.CONTINUE_TAP_RECT)

    # 两种预设面板展开时，左上返回箭头均在面板外。
    if read('出战', task._PRESET_GO_BOX) or read('出战', task.PREP_PANEL_GO_BOX):
        return 'close_preset', task.box_of_screen(*task.PREP_BACK_RECT)
    if read(re.compile(r'^(?:自动|手动)$'), task.BATTLE_MODE_BOX) or read('准备', task.PREP_READY_BOX):
        return 'leave', task.box_of_screen(*task.BATTLE_EXIT_RECT)

    close = task.find_one('Mail_Close', threshold=0.76,
                          box=task.box_of_screen(0.87, 0.05, 0.99, 0.24), frame=frame)
    if close and (read(_WANTED_TITLE_RE, (0.38, 0.04, 0.63, 0.15))
                  or read(task._DETAIL_TITLE_RE, (0.48, 0.21, 0.79, 0.28))
                  or (read('挑战', task._SECRET_CHALLENGE_BOX) and read(None, task._SECRET_TITLE_BOX))):
        return 'close', close

    if task._find_home_features(frame=frame):
        return 'home', None
    for name in ('Home_Button', 'Back', 'Battle_Back'):
        if button := task.find_one(name, threshold=0.8, box=task.B(name), frame=frame):
            return 'back', button
    return 'wait', None
