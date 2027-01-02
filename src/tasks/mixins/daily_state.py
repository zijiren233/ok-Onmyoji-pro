"""寮突破和狭间暗域按实例保存当日进度。"""
import os

from ok.util.file import read_json_file
from src.config_store import write_json_atomic


class DailyStateMixin:
    """按游戏日期和调用方指定的字段（如版本）匹配存档。"""

    def day_state_path(self, name):
        """<配置目录>/name（多开：落在任务所属实例自己的配置目录）。"""
        return os.path.join(self.executor.config_folder, name)

    @staticmethod
    def load_day_state(path, day, **stamp):
        """读当日状态：存档的 day 等于 day 且 stamp 各字段逐一相符才返回其 dict，否则 None。"""
        try:
            data = read_json_file(path)        # 缺失/JSON 损坏 → None
        except (OSError, UnicodeError):
            return None                        # 读不了的文件（被占用/非文本）同按缺失处理
        if (isinstance(data, dict) and data.get('day') == day
                and all(data.get(k) == v for k, v in stamp.items())):
            return data
        return None

    @staticmethod
    def save_day_state(path, data, day, **stamp):
        """写入当日状态，写入失败时保留旧存档。"""
        write_json_atomic(path, dict(data, day=day, **stamp))
