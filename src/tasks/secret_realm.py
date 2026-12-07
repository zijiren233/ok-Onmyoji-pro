"""秘闻竞速层表的页面判定。"""
import re


RACE_LAYER_STATUS_BOX = (0.32, 0.16, 0.44, 0.89)
RACE_BACK_RECT = (0.029, 0.052, 0.042, 0.073)
RACE_LAYER_TITLE_BOX = (0.0, 0.0, 0.25, 0.12)
RACE_HUB_ENTER_BOX = (0.87, 0.82, 0.98, 0.95)

_CLEARED_TIME_RE = re.compile(r'^\d{1,2}[:：][0-5]\d$')
_RACE_LAYER_TITLE_RE = re.compile(r'^(?:秘闻副本|秘聞副本)$')
_RACE_STATUS_RE = re.compile(r'未通关|未解锁|全部通关|已通关')


def is_race_layer_table(task, frame=None):
    """秘闻标题搭配楼层状态。全部通关的层表可仅显示通关用时。"""
    live = frame is None
    if frame is None:
        frame = task.frame
    if frame is None:
        return False

    titles = task.ocr(box=task.box_of_screen(*RACE_LAYER_TITLE_BOX), frame=frame) or []
    if not any(_RACE_LAYER_TITLE_RE.fullmatch(hit.name.strip()) for hit in titles):
        return False

    hits = task.ocr(box=task.box_of_screen(*RACE_LAYER_STATUS_BOX), frame=frame) or []
    if live and task.frame is not frame:
        return False
    statuses = [hit.name.strip() for hit in hits]
    return (any(_RACE_STATUS_RE.fullmatch(text) for text in statuses)
            or sum(bool(_CLEARED_TIME_RE.fullmatch(text)) for text in statuses) >= 2)


def leave_race_layer_table(task):
    """从已确认的竞速层表返回秘闻副本列表页。"""
    if not is_race_layer_table(task):
        return False

    task.click_rect_random(RACE_BACK_RECT, after_sleep=1)

    def landed_on_secret_hub():
        frame = task.frame
        if not task.ocr(match=_RACE_LAYER_TITLE_RE, box=task.box_of_screen(*RACE_LAYER_TITLE_BOX), frame=frame):
            return False
        enter = task.ocr(match='进入', box=task.box_of_screen(*RACE_HUB_ENTER_BOX), frame=frame)
        return bool(enter) and task.frame is frame

    return bool(task.wait_until(landed_on_secret_hub, time_out=6, settle_time=0.2,
                                raise_if_not_found=False))
