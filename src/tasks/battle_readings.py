"""战斗中的个人成绩与跨帧确认。"""

import re
from collections import deque
from itertools import pairwise

import cv2
import numpy as np


_DIGITS = re.compile(r'^[0-9]+$')


class ConsecutiveThreshold:
    """连续读数均达到目标且未下降时，confirmed 给出窗口内的最低值。"""

    def __init__(self, target: int, *, frames: int):
        if frames < 1:
            raise ValueError("至少需要一帧读数")
        self.target = target
        self._values = deque(maxlen=frames)
        self.reset()

    def reset(self):
        self._values.clear()
        self.confirmed = None

    def observe(self, value: int | None) -> bool:
        if value is None or value < self.target:
            self.reset()
            return False
        if self._values and value < self._values[-1]:
            self.reset()
        self._values.append(value)
        self.confirmed = self._values[0] if len(self._values) == self._values.maxlen else None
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
    hsv = cv2.cvtColor(row, cv2.COLOR_BGR2HSV)
    gold = cv2.inRange(hsv, (11, 113, 80), (30, 238, 255))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(gold)
    digits = sorted((x, w, idx) for idx, (x, y, w, h, area) in enumerate(stats[1:], start=1)
                    if 0.009 * width <= w <= 0.027 * width and 0.032 * height <= h <= 0.063 * height
                    and 0.151 * height < top + y < 0.169 * height and area > 0.12 * w * h)
    if not digits:
        return None
    left = digits[0][0]
    right = digits[-1][0] + digits[-1][1]
    if abs((left + right) / (2 * width) - 0.162) > 0.008:
        return None
    centers = [(x + w / 2) / width for x, w, _ in digits]
    if any(not 0.017 <= b - a <= 0.028 for a, b in pairwise(centers)):
        return None

    # 成绩是金字红边。逐位检查描边，防止同色暴击数字落在成绩栏内。
    red = cv2.inRange(hsv, (0, 100, 24), (10, 255, 255)) | cv2.inRange(hsv, (170, 100, 24), (179, 255, 255))
    radius = max(1, round(0.002 * width))
    kernel = np.ones((2 * radius + 1, 2 * radius + 1), np.uint8)
    for x, w, idx in digits:
        region = slice(max(0, x - radius), x + w + radius)
        glyph = (labels[:, region] == idx).astype(np.uint8)
        rim = cv2.dilate(glyph, kernel) - glyph
        if cv2.countNonZero(red[:, region] & rim) < 0.3 * cv2.countNonZero(rim):
            return None

    region = slice(max(0, left - round(0.006 * width)), right + round(0.006 * width))
    mask = np.isin(labels[:, region], [idx for _, _, idx in digits]).astype(np.uint8)
    size = 2 * round(0.005 * width) + 1
    outlines = cv2.dilate(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size)))
    crop = row[:, region].copy()
    crop[outlines == 0] = 32
    hits = task.ocr(match=_DIGITS, frame=crop)
    if len(hits) == 1 and len(hits[0].name) == len(digits) and task.frame is frame:
        return int(hits[0].name)
    return None
