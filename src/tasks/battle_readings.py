"""战斗中的个人成绩与跨帧确认。"""

import re
from itertools import pairwise

import cv2


_DIGITS = re.compile(r'^[0-9]+$')


class ConsecutiveThreshold:
    """两帧均达到目标且数值未下降时，confirmed 给出两帧共同支持的下界。"""

    def __init__(self, target: int):
        self.target = target
        self.reset()

    def reset(self):
        self._previous = None
        self.confirmed = None

    def observe(self, value: int | None) -> bool:
        previous = self._previous
        self._previous = value
        self.confirmed = (previous if previous is not None and value is not None
                          and self.target <= previous <= value else None)
        return self.confirmed is not None


def read_battle_score(task):
    """读取同一帧中完整的成绩，数字被战斗特效遮挡时返回 None。"""
    frame = task.frame
    if frame is None:
        return None
    height, width = frame.shape[:2]
    label = task.box_of_screen(0.041, 0.107, 0.135, 0.158)
    if not task.ocr(match='当前成绩', box=label, frame=frame):
        return None

    # 金色大字每位占一格；附近技能图标上的白色小数字不属于成绩。
    top = round(0.146 * height)
    row = frame[top:round(0.224 * height), :round(0.324 * width)]
    gold = cv2.inRange(cv2.cvtColor(row, cv2.COLOR_BGR2HSV), (11, 113, 80), (30, 238, 255))
    _, _, stats, _ = cv2.connectedComponentsWithStats(gold)
    digits = sorted((x, w) for x, y, w, h, area in stats[1:]
                    if 0.009 * width <= w <= 0.027 * width and 0.032 * height <= h <= 0.063 * height
                    and 0.151 * height < top + y < 0.169 * height and area > 0.12 * w * h)
    if not digits:
        return None
    left = digits[0][0]
    right = digits[-1][0] + digits[-1][1]
    if abs((left + right) / (2 * width) - 0.162) > 0.008:
        return None
    centers = [(x + w / 2) / width for x, w in digits]
    if any(not 0.017 <= b - a <= 0.028 for a, b in pairwise(centers)):
        return None

    box = task.box_of_screen(max(0, left / width - 0.006), 0.147, right / width + 0.006, 0.222)
    hits = task.ocr(match=_DIGITS, box=box, frame=frame)
    if len(hits) == 1 and len(hits[0].name) == len(digits) and task.frame is frame:
        return int(hits[0].name)
    return None
