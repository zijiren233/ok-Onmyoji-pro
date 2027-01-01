import re
from pathlib import Path

import cv2
import numpy as np

from ok.util.file import get_path_relative_to_exe


def _luminance(image):
    channels = image.astype(np.int16)
    return (channels[..., 0] + 2 * channels[..., 1] + channels[..., 2]) // 4


def _column_runs(columns):
    """合并相隔不超过两像素的列。"""
    if columns.size:
        for run in np.split(columns, np.flatnonzero(np.diff(columns) > 3) + 1):
            yield run[0], run[-1]


def _bright_mask(profile):
    """剖面里高于阈值的行（阈值随剖面的底噪走）。"""
    base, high = np.percentile(profile, [30, 90])
    return profile > base + max(15, (high - base) * 0.45)


def _runs(mask):
    """连续为真的行段，返回 (起点, 终点)，终点含在内。"""
    rows = np.flatnonzero(mask)
    runs = []
    if rows.size:
        start = rows[0]
        for index in range(1, rows.size):
            if rows[index] != rows[index - 1] + 1:
                runs.append((start, rows[index - 1]))
                start = rows[index]
        runs.append((start, rows[-1]))
    return runs


class ScrollingListMixin:
    """竖向列表定位、翻页与边界判断。"""

    AT_TOP_RATIO = 0.05
    AT_BOTTOM_RATIO = 0.95
    _THUMB_TPL_CACHE = {}

    def _scrollbar_thumb_ratio(self, strip_x0, strip_x1, track_y0, track_y1, template=None, frame=None):
        """返回滑块位置。轨道两端是滑块中心在顶、底时的坐标。"""
        if template is not None:
            return self._template_thumb_ratio(strip_x0, strip_x1, track_y0, track_y1, template, frame=frame)
        frame = self.frame if frame is None else frame
        if not isinstance(frame, np.ndarray):
            return None
        height, width = frame.shape[:2]
        strip = frame[int(track_y0 * height):int(track_y1 * height),
                      int(strip_x0 * width):int(strip_x1 * width)]
        if strip.size == 0:
            return None

        profile = np.median(_luminance(strip), axis=1)
        runs = _runs(_bright_mask(profile))
        if not runs:
            return None
        start, end = runs[0]
        # 较短的亮段通常是面板边缘。
        if end - start + 1 < max(1, round(10 * height / 1080)):
            return None
        return float((start + end + 1) / (2 * len(profile)))

    @classmethod
    def _load_template(cls, name):
        """按名字读 assets/templates 下的一张模板图（不经过标注），读不到返回 None。"""
        if name in cls._THUMB_TPL_CACHE:
            return cls._THUMB_TPL_CACHE[name]

        relative_path = Path('assets', 'templates', f'{name}.png')
        path = Path(get_path_relative_to_exe(str(relative_path)))
        if not path.is_file():
            path = Path(__file__).resolve().parents[3] / relative_path
        if not path.is_file():
            return None
        template = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
        if template is not None:
            cls._THUMB_TPL_CACHE[name] = template
        return template

    def _find_template(self, names, box, frame=None):
        """在一块屏幕区域里找几张模板图里最像的一处：返回 (得分, 中心的归一化坐标)。
        模板按 1920x1080 量取，帧不是这个尺寸时先缩放；没有模板可用或区域放不下模板时得分记 0。"""
        frame = self.frame if frame is None else frame
        if not isinstance(frame, np.ndarray) or frame.ndim != 3:
            return 0.0, None
        templates = [template for template in (self._load_template(name) for name in names)
                     if template is not None]
        if not templates:
            return 0.0, None
        height, width = frame.shape[:2]
        if (height, width) != (1080, 1920):
            interpolation = cv2.INTER_CUBIC if height * width < 1080 * 1920 else cv2.INTER_AREA
            frame = cv2.resize(frame, (1920, 1080), interpolation=interpolation)
        x0, y0, x1, y1 = int(box[0] * 1920), int(box[1] * 1080), int(box[2] * 1920), int(box[3] * 1080)
        region = frame[y0:y1, x0:x1]
        best = (0.0, None)
        for template in templates:
            if region.shape[0] < template.shape[0] or region.shape[1] < template.shape[1]:
                continue
            scores = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
            _, score, _, (x, y) = cv2.minMaxLoc(scores)
            if score > best[0]:
                center = ((x0 + x + template.shape[1] / 2) / 1920, (y0 + y + template.shape[0] / 2) / 1080)
                best = (float(score), center)
        return best

    # 「队伍预设」面板的螺母滑块（六角螺母，各玩法同一颗）：模板按 1920x1080 量取，
    # 裁自 84 帧碎片面板螺母中心 (0.850,0.363)，用户重裁的干净版（不带轨道头）。
    PANEL_THUMB_TEMPLATE = 'Panel_Scroll_Thumb_1920x1080_850_363'

    def _detect_panel_geometry(self, name_box, log=''):
        """按特征识别「队伍预设」面板的卡片列/分组列/滑槽，返回 (name, group, scrollbar)，
        每项识别不出为 None，调用方逐项回退静态标定框。只依赖形状与颜色，不读文字
        （分组名玩家可随意取）：卡片列是静态框外扩窗口（横 ±0.08、上 0.05、下 0.02）里
        最宽的亮列段，亮行带的首尾即列表上下界；分组按钮列紧贴卡片列左侧，先找按钮行带、
        再只在带内行上取最靠右的亮列段（面板外的亮页面隔着实色边距，不会连成一段）；
        滑槽是卡片列右侧红减蓝高、偏暗的细列，行程下锚按槽尾+0.025（RB 亮行比真槽
        短约 0.05，半螺母 0.05）；螺母中心用模板匹配定位，只有螺母贴着槽顶（面板刚开、
        列表在顶）时才把螺母中心当行程顶锚——游戏记着列表滚动位置，滚到底重开的面板上
        螺母在别处，行程锚不能跟着螺母跑。识别值与各玩法静态标定几乎一致，
        新页面/面板挪位不改常量也能用；滑槽元组第 5 位是螺母模板名（读数走模板法）。
        log 传玩法名时把识别结果写进日志。"""
        frame = self.frame
        if not isinstance(frame, np.ndarray) or frame.ndim != 3:
            return None, None, None
        h, w = frame.shape[:2]
        def px(v, total):
            return max(0, min(total, int(v * total)))

        def region_bright(region):
            base, high = np.percentile(region, [30, 90])
            return region > base + max(15, (high - base) * 0.45)

        def frac_mask(profile, floor=0.12, rel=0.35):
            if profile.max() < floor:
                return np.zeros_like(profile, dtype=bool)
            return profile > max(floor, profile.max() * rel)

        # ---- 卡片列 ----
        x0, x1 = px(name_box[0] - 0.08, w), px(name_box[2] + 0.08, w)
        ya, yb = px(name_box[1] - 0.05, h), px(name_box[3] + 0.02, h)
        lum = _luminance(frame[ya:yb, x0:x1])

        def card_box(col_frac):
            cols = np.flatnonzero(frac_mask(col_frac))
            runs = [r for r in np.split(cols, np.flatnonzero(np.diff(cols) > 4) + 1) if r.size]
            run = max(runs, key=lambda r: r[-1] - r[0]) if runs else None
            if run is None:
                return None
            # 编号徽章列/空槽位列/图标列亮度低一档但属于卡片列，向两端外延
            a, b = int(run[0]), int(run[-1])
            while a > 0 and col_frac[a - 1] >= 0.08:
                a -= 1
            while b < len(col_frac) - 1 and col_frac[b + 1] >= 0.08:
                b += 1
            card_x0, card_x1 = (x0 + a) / w, (x0 + b + 1) / w
            if not 0.15 <= card_x1 - card_x0 <= 0.45:
                return None
            row_frac = region_bright(lum[:, a:b + 1]).mean(axis=1)
            bands = [r for r in _runs(frac_mask(row_frac)) if (r[1] - r[0] + 1) / h >= 0.022]
            if not bands:
                return None
            return (card_x0, (ya + bands[0][0]) / h, card_x1, (ya + bands[-1][1] + 1) / h)

        name = card_box(region_bright(lum).mean(axis=0))
        if name is None:
            # 空列表态（如当期爬塔面板只剩一队预设，其余是暗色空槽）：亮行只占窗口一小截，
            # 整窗列占比会碎成短段。先圈亮行带，再只在带内行上找最宽亮列段。
            on_rows = np.flatnonzero(frac_mask(region_bright(lum).mean(axis=1)))
            if on_rows.size:
                name = card_box(region_bright(lum[on_rows[0]:on_rows[-1] + 1]).mean(axis=0))
            if name is None:
                return None, None, None

        # ---- 分组列 ----
        gx0, gx1 = px(name[0] - 0.16, w), px(name[0] - 0.005, w)
        gmask = region_bright(_luminance(frame[ya:yb, gx0:gx1]))
        grows = gmask.mean(axis=1)
        # 按钮行带须与列表行区间（下探 0.08）相交：列表滚到底重开的面板上，按钮带顶
        # 会比卡片首带高出一截，按带首对齐判会把按钮行一起刷掉；分组列也比卡片列长，
        # 带尾低过列表底的行带仍是分组按钮；面板外的页面亮带够不着列表行区间
        gbands = [r for r in _runs(frac_mask(grows, floor=0.04, rel=0.5))
                  if (r[1] - r[0] + 1) / h >= 0.022
                  and (ya + r[1] + 1) / h >= name[1]
                  and (ya + r[0]) / h <= name[3] + 0.08]
        group = None
        if gbands:
            rows_on = np.zeros(gmask.shape[0], dtype=bool)
            for lo, hi in gbands:
                rows_on[lo:hi + 1] = True
            gcol = gmask[rows_on].mean(axis=0)
            picks = np.flatnonzero(gcol > 0.30)
            gruns = [r for r in np.split(picks, np.flatnonzero(np.diff(picks) > 4) + 1) if r.size]
            # 按钮列必贴着卡片列：取最靠右的合格段（页背景列在按钮列左侧）
            grun = next((r for r in reversed(gruns) if 0.03 <= (r[-1] - r[0] + 1) / w <= 0.13), None)
            if grun is not None:
                group = ((gx0 + grun[0]) / w, min(name[1], (ya + gbands[0][0]) / h),
                         (gx0 + grun[-1] + 1) / w, max(name[3], (ya + gbands[-1][1] + 1) / h))

        # ---- 滑槽：卡片列右侧红减蓝高、偏暗的细列；行程下锚 = RB 槽尾 + 0.025 ----
        tx0, tx1 = px(name[2] + 0.006, w), px(name[2] + 0.10, w)
        # 截窗下缘保底罩住全程轨道：空列表态的列表底远高于轨道底
        ty0, ty1 = px(name[1] - 0.02, h), px(max(name[3] + 0.12, name[1] + 0.42), h)
        strip = frame[ty0:ty1, tx0:tx1].astype(np.int16)
        rb = strip[..., 2] - strip[..., 0]
        col_rb = np.percentile(rb, 70, axis=0)
        col_r = np.percentile(strip[..., 2], 70, axis=0)
        tcols = np.flatnonzero((col_rb > 26) & (col_r < 100))
        tmax = round(0.012 * w)
        tcands = [r for r in np.split(tcols, np.flatnonzero(np.diff(tcols) > 3) + 1)
                  if r.size and 2 <= r[-1] - r[0] + 1 <= tmax]
        trun = max(tcands, key=lambda r: r[-1] - r[0]) if tcands else None
        scrollbar = None
        if trun is not None:
            track_x0, track_x1 = (tx0 + trun[0]) / w, (tx0 + trun[-1] + 1) / w
            track_rb = np.median(rb[:, trun[0]:trun[-1] + 1], axis=1)
            high = np.percentile(track_rb, 90)
            # 轨道是一条贯穿全程的细线，RB 剖面沿程几乎不变，按绝对下限取槽；随暗行占比
            # 走的自适应阈值在截窗变短（列表滚到底）时失去对比，会把整条槽吞掉。
            # 螺母的暗行会把槽拦腰断成两段，断口不超过螺母高度（0.06h）的先并回来
            merged = []
            for r in _runs(track_rb > min(26.0, high - 3)):
                if merged and r[0] - merged[-1][1] <= round(0.06 * h):
                    merged[-1] = (merged[-1][0], r[1])
                else:
                    merged.append(r)
            slots = [r for r in merged if (r[1] - r[0] + 1) / h >= 0.10]
            if slots:
                slot = max(slots, key=lambda r: r[-1] - r[0])
                slot_y0, slot_y1 = (ty0 + slot[0]) / h, (ty0 + slot[1] + 1) / h
                # 槽尾扣除螺母行（比轨道红得多，R 90+），行程底锚才不随螺母当前位置漂
                track_r = np.percentile(strip[slot[0]:slot[1] + 1, trun[0]:trun[-1] + 1][..., 2],
                                        70, axis=1)
                plain = np.flatnonzero(track_r < 85)
                if plain.size:
                    slot_y1 = (ty0 + slot[0] + plain[-1] + 1) / h
                anchor = slot_y0 + 0.05
                window = frame[px(max(0.0, slot_y0 - 0.09), h):px(slot_y1, h),
                               px(track_x0 - 0.012, w):px(track_x1 + 0.012, w)]
                template = self._load_template(self.PANEL_THUMB_TEMPLATE)
                if template is not None and window.shape[0] > template.shape[0] \
                        and window.shape[1] > template.shape[1]:
                    scores = cv2.matchTemplate(window, template, cv2.TM_CCOEFF_NORMED)
                    _, score, _, (mx, my) = cv2.minMaxLoc(scores)
                    if score >= 0.55:
                        cand = (max(0.0, slot_y0 - 0.09) * h + my + template.shape[0] / 2) / h
                        # 刚开态螺母中心距槽顶约 0.06；列表滚过之后螺母在行程中别处，
                        # 距槽顶 0.1 开外，按这个差距把「跟螺母跑」的假顶锚拒掉
                        if cand <= slot_y0 + 0.08:
                            anchor = cand
                # 第 5 位带螺母模板名：读数经 _scrollbar_thumb_ratio(*scrollbar) 走模板法，
                # 亮度剖面法在螺母贴底、截窗偏短时读不出也读不准
                scrollbar = (track_x0, track_x1, anchor, slot_y1 + 0.025, self.PANEL_THUMB_TEMPLATE)
        def sane(box):
            # 滑槽元组第 5 位是模板名（str），坐标合法性只看前 4 位
            return box is not None and all(0.0 < v < 1.0 for v in box[:4])

        name = name if sane(name) else None
        group = group if sane(group) else None
        scrollbar = scrollbar if sane(scrollbar) else None
        if log and (name or group or scrollbar):
            parts = [f'卡片列 x {name[0]:.2f}~{name[2]:.2f}'] if name else []
            parts += [f'分组列 x {group[0]:.2f}~{group[2]:.2f}'] if group else []
            parts += [f'滑槽 x {scrollbar[0]:.3f}~{scrollbar[1]:.3f}'] if scrollbar else []
            self.log_info(f'「{log}」面板按特征识别：{"、".join(parts)}')
        return name, group, scrollbar

    def _thumb_ratio(self, scrollbar, frame=None):
        return self._scrollbar_thumb_ratio(*scrollbar, frame=frame) if scrollbar is not None else None

    def _template_thumb_ratio(self, strip_x0, strip_x1, track_y0, track_y1, template_name, frame=None):
        frame = self.frame if frame is None else frame
        if not isinstance(frame, np.ndarray):
            return None
        template = self._load_template(template_name)
        if template is None:
            return None

        template_height, template_width = template.shape[:2]
        height, width = frame.shape[:2]
        if (height, width) != (1080, 1920):
            interpolation = cv2.INTER_CUBIC if height * width < 1080 * 1920 else cv2.INTER_AREA
            frame = cv2.resize(frame, (1920, 1080), interpolation=interpolation)
        x0 = max(0, int(strip_x0 * 1920) - 20)
        x1 = min(1920, int(strip_x1 * 1920) + 20)
        y0, y1 = int(0.08 * 1080), int(0.97 * 1080)
        region = frame[y0:y1, x0:x1]
        if region.shape[0] <= template_height or region.shape[1] <= template_width:
            return None

        scores = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, (_, match_y) = cv2.minMaxLoc(scores)
        if score < 0.6:
            return None
        # 裁片以滑块为中心。
        center_y = (match_y + template_height / 2 + y0) / 1080
        return min(1.0, max(0.0, (center_y - track_y0) / (track_y1 - track_y0)))

    @staticmethod
    def _scrollbar_column_candidates(column_changes, max_width):
        for left, right in _column_runs(np.flatnonzero(column_changes > 0.015)):
            segment = column_changes[left:right + 1]
            peak = segment.max()
            if right - left + 1 > max_width:
                # 滑块紧邻文字时，取宽区域中变化较小的连续列。
                limit = max(peak * 0.25, 0.015)
                weak = np.flatnonzero((segment >= 0.015) & (segment < limit))
                for start, end in _column_runs(weak):
                    yield left + start, left + end, 0.7
            elif peak <= 0.35:
                yield left, right, 1.0

    def _detect_scrollbar_thumb(self, list_box, prev_frame):
        """比较滑动前后画面，返回列表右缘滑块的横向范围和中心纵坐标。"""
        frame = self.frame
        if (not isinstance(frame, np.ndarray) or not isinstance(prev_frame, np.ndarray)
                or frame.shape != prev_frame.shape or frame.ndim != 3):
            return None
        height, width = frame.shape[:2]
        if hasattr(list_box, 'width'):
            y0 = list_box.y / height
            y1 = (list_box.y + list_box.height) / height
            right = (list_box.x + list_box.width) / width
        else:
            _, y0, right, y1 = list_box
        # 列表贴近屏幕边缘时缩窄搜索带。
        left_limit = max(right - 0.05, 0.0)
        right_limit = min(right + (0.02 if right >= 0.94 else 0.155), 1.0)
        top, bottom = int(y0 * height), int(y1 * height)
        if bottom - top < 40 or right_limit - left_limit < 0.012:
            return None

        start, end = int(left_limit * width), int(right_limit * width) + 1
        current = _luminance(frame[top:bottom, start:end])
        previous = _luminance(prev_frame[top:bottom, start:end])
        moved = np.abs(current - previous) > 22
        column_changes = moved.mean(axis=0)
        max_width = int(0.028 * width)
        candidates = self._scrollbar_column_candidates(column_changes, max_width)

        best_score = -1.0
        best_thumb = None
        for left, right, weight in candidates:
            if not 12 <= right - left + 1 <= max_width:
                continue
            rows = np.flatnonzero(moved[:, left:right + 1].mean(axis=1) > 0.30)
            if not rows.size:
                continue

            # 滑块移动后的亮行通常比露出的底轨更亮。
            values = np.percentile(current[rows, left:right + 1], 75, axis=1)
            bright_rows = rows[values >= np.percentile(values, 85)]
            center_y = (top + (bright_rows[0] + bright_rows[-1]) / 2) / height
            proximity = 1.0 - left / (end - start)
            score = (column_changes[left:right + 1].max() * 2 + proximity * 0.3) * weight
            if score > best_score:
                best_score = score
                best_thumb = (float((start + left) / width), float((start + right) / width), float(center_y))
        return best_thumb

    def _drag_list_thumb(self, x, from_y, to_y):
        height, width = self.frame.shape[:2]
        # swipe 接收像素坐标，避免窄滑块被相对坐标滑动的随机偏移跳过。
        x_px = int(x * width)
        self.swipe(x_px, int(from_y * height), x_px, int(max(0, to_y) * height), duration=0.6)

    def _scan_rounds(self):
        """读取翻页上限，范围为 5 至 30。"""
        config = getattr(self, 'config', None)
        value = config.get('翻页上限') if isinstance(config, dict) else None
        try:
            return max(5, min(30, int(value)))
        except (TypeError, ValueError):
            return 15

    def _swipe_list_to_top(self, mid_x, y_near_top, y_near_bottom, scrollbar=None,
                           list_box=None, page_texts=None, stop=None, max_rounds=None):
        """优先拖滑块回顶。无法定位时逐屏下滑，直到到顶或找到目标。"""
        if max_rounds is None:
            max_rounds = self._scan_rounds()
        calibrated = False
        if scrollbar is not None:
            strip_x0, strip_x1, track_y0, track_y1 = scrollbar[:4]
            ratio = self._scrollbar_thumb_ratio(*scrollbar)
            calibrated = ratio is not None
            for _ in range(2):
                if ratio is None or ratio <= self.AT_TOP_RATIO:
                    break
                self.log_info(f'拖动滑块回顶：当前滑块 {ratio:.0%}')
                thumb_y = track_y0 + ratio * (track_y1 - track_y0)
                self._drag_list_thumb((strip_x0 + strip_x1) / 2, thumb_y, track_y0 - 0.02)
                self.sleep(0.9)
                if stop is not None and stop():
                    return True
                ratio = self._scrollbar_thumb_ratio(*scrollbar)
            if ratio is not None and ratio <= self.AT_TOP_RATIO:
                return True

        if not calibrated and list_box is not None:
            previous = self.frame
            previous = previous.copy() if isinstance(previous, np.ndarray) else None
            self._swipe(mid_x, y_near_top, mid_x, y_near_bottom, 0.8)
            self.sleep(0.9)
            if stop is not None and stop():
                return True
            thumb = self._detect_scrollbar_thumb(list_box, previous) if previous is not None else None
            if thumb is None and previous is not None and self._drag_followed_thumb_to_top(list_box, previous, stop):
                return True
            for _ in range(2):
                if thumb is None:
                    break
                left, right, thumb_y = thumb
                self.log_info(f'拖动滑块回顶：当前滑块 {thumb_y:.0%}')
                self._drag_list_thumb((left + right) / 2, thumb_y, list_box[1] - 0.02)
                self.sleep(0.9)
                if stop is not None and stop():
                    return True
                thumb = self._detect_scrollbar_thumb(list_box, previous)
                if thumb is not None and thumb[2] <= list_box[1] + 0.06:
                    return True

        seen = page_texts() if page_texts is not None else None
        stale = 0
        for i in range(max_rounds):
            # 慢滑让相邻视口重叠，以免惯性跳过一页。
            self._swipe(mid_x, y_near_top, mid_x, y_near_bottom, 0.8)
            self.sleep(0.9)
            if stop is not None and stop():
                return True
            ratio = self._scrollbar_thumb_ratio(*scrollbar) if scrollbar is not None else None
            if ratio is not None:
                self.log_info(f'列表滚动到顶：第 {i + 1}/{max_rounds} 轮（滑块 {ratio:.0%}）')
            elif scrollbar is not None:
                self.log_info(f'列表滚动到顶：第 {i + 1}/{max_rounds} 轮（滑块不可读）')
            else:
                self.log_info(f'列表滚动到顶：第 {i + 1}/{max_rounds} 轮')
            if ratio is not None:
                if ratio <= self.AT_TOP_RATIO:
                    return True
                continue
            if page_texts is not None:
                now = page_texts()
                stale = stale + 1 if now == seen else 0
                if stale >= 2:
                    return True
                seen = now
        return False

    def _follow_thumb(self, list_box, previous):
        """滑动前后两帧做帧差，在行区右缘带里找滑块条：一条细列，去掉两帧同一行都亮的
        静态亮段（面板边框）之后，两帧里各只有一段亮条、位置不同（行区一直画到滑块旁边
        也分得开）。找得到就返回一条滑块条，轨道取列表上下界并去掉上下的静态亮段，
        只用来判滑块动没动，不按比例判到界。"""
        frame = self.frame
        if (not isinstance(frame, np.ndarray) or not isinstance(previous, np.ndarray)
                or frame.shape != previous.shape or frame.ndim != 3):
            return None
        height, width = frame.shape[:2]
        if hasattr(list_box, 'width'):
            top, bottom = list_box.y / height, (list_box.y + list_box.height) / height
            right = (list_box.x + list_box.width) / width
        else:
            _, top, right, bottom = list_box
        start = int(max(right - 0.05, 0.0) * width)
        end = int(min(right + (0.02 if right >= 0.94 else 0.155), 1.0) * width) + 1
        top, bottom = int(top * height), int(bottom * height)
        if bottom - top < 40 or end - start < 12:
            return None
        current = _luminance(frame[top:bottom, start:end])
        before = _luminance(previous[top:bottom, start:end])
        changed = (np.abs(current - before) > 22).mean(axis=0) > 0.015
        min_len = max(1, round(10 * height / 1080))
        max_width = int(0.028 * width)
        for left, right_px in _column_runs(np.flatnonzero(changed)):
            # 以这段的右端为准往左取窗，从最宽试到最窄：越宽中位剖面越稳，带进行区内容就不合格
            for window in range(min(max_width, right_px - left + 1), 11, -1):
                lo = right_px - window + 1
                now_mask = _bright_mask(np.median(current[:, lo:right_px + 1], axis=1))
                was_mask = _bright_mask(np.median(before[:, lo:right_px + 1], axis=1))
                static = now_mask & was_mask
                now = [run for run in _runs(now_mask & ~static) if run[1] - run[0] + 1 >= min_len]
                was = [run for run in _runs(was_mask & ~static) if run[1] - run[0] + 1 >= min_len]
                if len(now) != 1 or len(was) > 1:
                    continue
                if was and abs(now[0][0] + now[0][1] - was[0][0] - was[0][1]) < 2 * min_len:
                    continue
                thumb = now[0] if not was else (min(now[0][0], was[0][0]), max(now[0][1], was[0][1]))
                track_top, track_bottom = top, bottom
                for run_start, run_end in _runs(static):
                    if run_end < thumb[0]:
                        track_top = max(track_top, top + run_end + 1)
                    elif run_start > thumb[1]:
                        track_bottom = min(track_bottom, top + run_start)
                return ((start + lo) / width, (start + right_px + 1) / width,
                        track_top / height, track_bottom / height)
        return None

    def _drag_followed_thumb_to_top(self, list_box, previous, stop=None):
        """探测滑之后按亮条特征找到滑块条就拖它回顶：拖过后读数到顶、或滑块被拖动过之后再拖
        一下不再动（拖不动就是到顶了），都算到顶。一下都没拖动过不算，交给文字判据。"""
        strip = self._follow_thumb(list_box, previous)
        ratio = self._thumb_ratio(strip) if strip is not None else None
        if ratio is None:
            return False
        x0, x1, top, bottom = strip
        moved = False
        for _ in range(2):
            self.log_info(f'拖动滑块回顶：当前滑块 {ratio:.0%}')
            self._drag_list_thumb((x0 + x1) / 2, top + ratio * (bottom - top), top - 0.02)
            self.sleep(0.9)
            if stop is not None and stop():
                return True
            now = self._thumb_ratio(strip)
            if now is None:
                return False
            step = abs(now - ratio)
            moved = moved or step >= 0.01
            ratio = now
            if ratio <= self.AT_TOP_RATIO or (moved and step < 0.01):
                return True
        return False

    def _swipe_list_to_bottom(self, mid_x, y_near_top, y_near_bottom, page_texts, stop, max_rounds=None,
                              scrollbar=None, list_box=None):
        """逐页上滑，连续两次文字无变化后结束搜索；滑块动过之后连滑两下都不再动也算到底
        （到底后的回弹会让文字每轮略有出入，光看文字会白滑满预算）。
        不按滑块比例判到界：深处未必真底。调用方没给标定滑块、给了 list_box 的，
        第一下滑动前后做帧差找滑块；找不到就只看文字。"""
        if max_rounds is None:
            max_rounds = self._scan_rounds()
        seen = page_texts()
        stale = 0
        last_ratio = self._thumb_ratio(scrollbar)
        moved, still = False, 0
        for i in range(max_rounds):
            previous = None
            if scrollbar is None and list_box is not None and isinstance(self.frame, np.ndarray):
                previous = self.frame.copy()
            self._swipe(mid_x, y_near_bottom, mid_x, y_near_top, 0.8)
            self.sleep(0.9)
            if stop():
                return True
            if previous is not None:
                scrollbar = self._follow_thumb(list_box, previous)
                if scrollbar is not None:
                    last_ratio = self._thumb_ratio(scrollbar, frame=previous)
            ratio = self._thumb_ratio(scrollbar)
            detail = f'（滑块 {ratio:.0%}）' if ratio is not None else ''
            self.log_info(f'列表滚动到底：第 {i + 1}/{max_rounds} 轮{detail}')
            # 模板法的读数封顶在 1.0：分不清真底和轨道量短了，不拿它判停。
            step = None
            if ratio is not None and last_ratio is not None and ratio < 1.0 and last_ratio < 1.0:
                step = abs(ratio - last_ratio)
            moved = moved or (step is not None and step >= 0.01)
            still = still + 1 if step is not None and step < 0.01 else 0
            last_ratio = ratio
            if moved and still >= 2:
                return True
            now = page_texts()
            # 滑块差分可能因位移太小而消失，列表文字仍变化时继续翻。
            stale = stale + 1 if now == seen else 0
            if stale >= 2:
                return True
            seen = now
        return False

    @staticmethod
    def _preset_row(rows, name, *, numbered=True):
        # 卡片序号有时与队名连读，例如「15月魔兔」。优先保留本来就以数字开头的完整名称。
        exact = next((row for row in rows if row.name.strip() == name), None)
        if exact is not None or not numbered:
            return exact
        prefix = re.compile(rf'(?:\d+(?!\d)|[①-⑳])\s*{re.escape(name)}')
        return next((row for row in rows if prefix.fullmatch(row.name.strip())), None)

    def _find_in_scrolling_list(self, name, box, *, scrollbar=None, numbered=True):
        region = self.box_of_screen(*box)
        mid_x = (box[0] + box[2]) / 2
        y_near_top, y_near_bottom = box[1] + 0.06, box[3] - 0.08
        page = ()
        target = None

        def scan():
            nonlocal page, target
            page = self.ocr(box=region) or ()
            target = self._preset_row(page, name, numbered=numbered)
            return target is not None

        def page_texts():
            return tuple(item.name for item in page)

        if scan():
            return target
        self._swipe_list_to_top(
            mid_x, y_near_top, y_near_bottom,
            scrollbar=scrollbar, list_box=box, page_texts=page_texts, stop=scan)
        if target is None:
            self._swipe_list_to_bottom(
                mid_x, y_near_top, y_near_bottom, page_texts=page_texts, stop=scan,
                scrollbar=scrollbar, list_box=box)
        return target

    def _locate_in_column(self, name, box):
        # 整个分组编号须匹配，避免「分组1」命中「分组12」。
        return self._find_in_scrolling_list(name, box, numbered=False)
