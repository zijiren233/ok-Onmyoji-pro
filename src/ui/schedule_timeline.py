"""计划任务时间线视图 Mixin：今日时间轴与本周七列议程。

TimelineViewMixin 只补方法不设状态；宿主（ScheduleTab）须先备好
_timeline_host/_timeline_layout、_view_combo、_nav_prev/_nav_today/_nav_next、
_tl_date/_tl_week/_tl_sig 与 _edit_row（任务片点击进编辑）等方法/属性。
"""
from datetime import date, timedelta

from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget
from qfluentwidgets import BodyLabel, CaptionLabel, CardWidget, isDarkTheme, themeColor

from src import scheduler_model as sm


class TimelineViewMixin:
    @staticmethod
    def _monday_of(day):
        return day - timedelta(days=day.isoweekday() - 1)

    # ==================== 时间线视图 ====================

    _TL_GUTTER = 46          # 左侧小时刻度宽度
    _TL_CHIP_H = 34          # 任务片高度
    _TL_BAND_MIN = 6         # 高频色带最小触发次数

    def _day_entries(self, rows, day):
        """低频计划逐次展示，高频计划只保留首末时刻和完整次数。"""
        fires = sm.expand_day(rows, day, max_per_row=self._TL_BAND_MIN)
        groups = {}
        for dt, row in fires:
            groups.setdefault(row["id"], []).append((dt, row))
        entries = []
        for group in groups.values():
            if len(group) < self._TL_BAND_MIN:
                entries.extend((dt, row, dt, 1) for dt, row in group)
            else:
                first, row = group[0]
                minutes, hours = sm.parse_cron(row["cron"])[:2]
                last = first.replace(hour=hours[-1], minute=minutes[-1])
                entries.append((first, row, last, len(minutes) * len(hours)))
        return sorted(entries, key=lambda entry: entry[0])

    def _render_timeline(self):
        if self._view_combo.currentIndex() == 0 or not self._timeline_host.isVisible():
            return
        while self._timeline_layout.count():
            item = self._timeline_layout.takeAt(0)
            w = item.widget() if item else None
            if w:
                # deleteLater 依赖事件循环时机，可能残留旧画布；先摘出显示树立即消失
                w.hide()
                w.setParent(None)
                w.deleteLater()
        rows = [r for r in sm.plan_rows(config_folder=getattr(self, '_config_folder', None)) if r.get("enabled")]
        if self._view_combo.currentIndex() == 1:
            self._timeline_layout.addWidget(self._build_day_axis(rows, self._tl_date))
        else:
            self._timeline_layout.addWidget(self._build_week_columns(rows, self._tl_week))

    def _build_day_axis(self, rows, day):
        """今日视图：00-24 垂直时间轴，任务片按真实时刻定位；高频行画成细色带。"""
        canvas = QWidget()
        canvas.setFixedSize(860, 700)
        canvas.setStyleSheet("background: transparent")

        def _grid():
            """小时刻度线与标签（每 2 小时一道）。"""
            line_color = "rgba(255,255,255,26)" if isDarkTheme() else "rgba(0,0,0,16)"
            for hour in range(0, 24, 2):
                y = 10 + hour * 28
                bar = QLabel(canvas)
                bar.setGeometry(self._TL_GUTTER, y, 800, 1)
                bar.setStyleSheet(f"background:{line_color};border:none;")
                bar.lower()
                tick = CaptionLabel(f"{hour:02d}:00", canvas)
                tick.setGeometry(0, y - 8, 42, 16)

        def _y(dt):
            return 10 + (dt.hour * 60 + dt.minute) / 1440 * 672

        _grid()
        entries = self._day_entries(rows, day)
        accent = themeColor()
        for first, row, last, count in entries:
            if count == 1:
                continue
            y1, y2 = int(_y(first)), int(_y(last))
            rail = QWidget(canvas)
            rail.setGeometry(self._TL_GUTTER + 2, y1, 5, max(8, y2 - y1))
            rail.setStyleSheet(
                f"background:rgba({accent.red()},{accent.green()},{accent.blue()},110);"
                "border-radius:2px;")
            cap = self._chip(canvas, first, row, height=30)
            cap.move(self._TL_GUTTER + 14, max(4, y1 - 15))
            cap.resize(300, 30)
            note = CaptionLabel(f"{sm.cron_describe(row.get('cron', ''))} · 当天 {count} 次", canvas)
            note.setGeometry(self._TL_GUTTER + 320, max(10, y1 - 9), 430, 20)
        # 普通任务片：时间贴近时横向错位成两车道
        last_y = {-1: -999}
        for dt, row, _, count in entries:
            if count > 1:
                continue
            y = int(_y(dt))
            lane = 0
            if abs(y - last_y.get(0, -999)) < self._TL_CHIP_H + 2:
                lane = 1
                if abs(y - last_y.get(1, -999)) < self._TL_CHIP_H + 2:
                    continue
            last_y[lane] = y
            chip = self._chip(canvas, dt, row, height=self._TL_CHIP_H)
            chip.setGeometry(self._TL_GUTTER + 14 + lane * 390,
                             max(6, y - self._TL_CHIP_H // 2), 380, self._TL_CHIP_H)
        if not entries:
            empty = CaptionLabel("这一天没有排中的计划（◀ ▶ 换一天看看）", canvas)
            empty.setGeometry(self._TL_GUTTER + 6, 300, 420, 24)
        return canvas

    def _chip(self, parent, dt, row, height=34):
        """时间线任务片：时刻 + 备注/任务名 + 档案徽标；点击进编辑。"""
        chip = CardWidget(parent)
        layout = QHBoxLayout(chip)
        layout.setContentsMargins(10, 2, 10, 2)
        time_label = CaptionLabel(f"{dt.hour:02d}:{dt.minute:02d}")
        time_label.setStyleSheet("color:" + themeColor().name() + ";font-weight:600;")
        layout.addWidget(time_label)
        remark = str(row.get("remark") or "").strip()
        name = remark or row.get("task", "")
        title = BodyLabel(name if len(name) <= 18 else name[:17] + "…")
        layout.addWidget(title)
        if remark:
            layout.addWidget(CaptionLabel(row.get("task", "")))
        profile = str(row.get("profile") or "").strip()
        if profile:
            layout.addWidget(CaptionLabel(f"档案:{profile}"))
        layout.addStretch()
        chip.setFixedHeight(height)
        rid = row.get("id")
        chip.clicked.connect(lambda _checked=False, row_id=rid: (
            self._view_combo.setCurrentIndex(0), self._edit_row(row_id)))
        return chip

    def _build_week_columns(self, rows, monday):
        """本周视图：「每天固定」通道 + 周一~周日七列议程。

        已进「每天固定」通道的行不再在七列重复铺开；列内某行当天触发 ≥6 次
        时折叠为一条「任务名 计划描述 ×N」摘要（如「签到 每 15 分钟 ×96」）。
        """
        container = QWidget()
        container.setFixedSize(860, 470)
        container.setStyleSheet("background: transparent")
        days = [monday + timedelta(days=i) for i in range(7)]

        daily = sm.daily_rows(rows, days)
        daily_ids = {r.get("id") for r in daily}
        today = date.today()
        y = 0
        if daily:
            daily_card = CardWidget(container)
            daily_card.setGeometry(0, 0, 860, 40)
            layout = QHBoxLayout(daily_card)
            layout.setContentsMargins(12, 4, 12, 4)
            layout.setSpacing(10)
            tag = CaptionLabel("每天固定")
            tag.setStyleSheet("color:" + themeColor().name() + ";font-weight:600;")
            layout.addWidget(tag)
            shown = 0
            for row in daily:
                remark = str(row.get("remark") or "").strip()
                name = remark or row.get("task", "")
                if len(name) > 10:
                    name = name[:9] + "…"
                layout.addWidget(CaptionLabel(name))
                shown += 1
                if shown >= 5:
                    rest = len(daily) - shown
                    if rest > 0:
                        layout.addWidget(CaptionLabel(f"…等 {len(daily)} 行"))
                    break
            layout.addStretch()
            y = 48
        column_w = 118
        other_rows = [r for r in rows if r.get("id") not in daily_ids]
        has_fires = bool(daily)
        for i, day in enumerate(days):
            column = CardWidget(container)
            column.setGeometry(i * (column_w + 6), y, column_w, 460 - y)
            layout = QVBoxLayout(column)
            layout.setContentsMargins(8, 6, 8, 6)
            layout.setSpacing(3)
            header = CaptionLabel(f"{sm.WEEKDAY_NAMES[day.isoweekday()]} {day.month}.{day.day}")
            if day == today:
                header.setStyleSheet("color:" + themeColor().name() + ";font-weight:600;")
            layout.addWidget(header)
            # 列内触发统计：排除每天固定行；高频行折叠为摘要
            entries = self._day_entries(other_rows, day)
            has_fires = has_fires or bool(entries)
            for dt, row, _, count in entries[:14]:
                if count > 1:
                    name = str(row.get("remark") or "").strip() or row.get("task", "")
                    if len(name) > 8:
                        name = name[:7] + "…"
                    item = CaptionLabel(f"{name} {sm.cron_describe(row.get('cron', ''))} ×{count}")
                    item.setWordWrap(False)
                    layout.addWidget(item)
                    continue
                remark = str(row.get("remark") or "").strip()
                name = remark or row.get("task", "")
                if len(name) > 9:
                    name = name[:8] + "…"
                item = CaptionLabel(f"{dt.hour:02d}:{dt.minute:02d} {name}")
                item.setWordWrap(False)
                layout.addWidget(item)
            if len(entries) > 14:
                layout.addWidget(CaptionLabel(f"…共 {len(entries)} 项"))
            layout.addStretch()
        if not has_fires:
            empty = CaptionLabel("本周没有排中的计划", container)
            empty.setGeometry(self._TL_GUTTER + 6, y + 20, 400, 24)
        return container

    def _switch_view(self, index):
        timeline = index != 0
        self._rows_host.setVisible(not timeline)
        self._timeline_host.setVisible(timeline)
        for w in (self._nav_prev, self._nav_today, self._nav_next):
            w.setVisible(timeline)
        if timeline:
            self._render_timeline()

    def _shift_timeline(self, direction):
        if self._view_combo.currentIndex() == 1:
            self._tl_date += timedelta(days=direction)
        else:
            self._tl_week += timedelta(days=7 * direction)
        self._render_timeline()

    def _reset_timeline(self):
        self._tl_date = date.today()
        self._tl_week = self._monday_of(date.today())
        self._render_timeline()
