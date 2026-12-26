"""服务时钟：营业窗口/全周窗口下的分钟计算，以及高优先级 7×24 连续时钟。

时间均为 naive datetime（按配置 timezone 的本地语义解释，固定时区语义，
不依赖运行机器的 TZ 环境变量）。纯函数为主，便于测试与复用。

两种内置排班形态：
- business_hours（按星期）：工作日/周末/节假日/调休，默认 09:00-18:00；
- days=all + start/end：每周 7 天同一窗口（如 7×12 09:00-21:00），
  周末与节假日照常计时（holidays 仍可显式排除）。

优先级时钟由 SLA policies 中的 clock 字段决定：
- window（默认）：按服务窗口累计营业分钟；
- continuous：自然流逝的连续分钟（7×24），不扣除暂停。
"""
from __future__ import annotations

import datetime as dt
from typing import Any

_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_TIME_FMT = "%H:%M"


def _parse_hhmm(value: str) -> dt.time:
    return dt.datetime.strptime(value, _TIME_FMT).time()


def normalize_minutes(value: float | None) -> float | int | None:
    """保留到微秒精度（分钟单位下 6 位小数），避免亚秒级越界被舍入成达标；
    整数值输出 int，避免报告里出现 90.0/15 分钟。"""
    if value is None:
        return None
    rounded = round(float(value), 6)
    if abs(rounded - round(rounded)) < 1e-9:
        return int(round(rounded))
    return rounded


def next_month_label(month_key: str) -> str:
    """服务月的次月作为报告出具月，自动处理跨年。

    例：2026-11 -> "2026 年 12 月"；2026-12 -> "2027 年 1 月"。
    """
    year, month = (int(x) for x in month_key.split("-")[:2])
    if month == 12:
        year += 1
        month = 1
    else:
        month += 1
    return f"{year} 年 {month} 月"


def add_month(month_key: str) -> str:
    year, month = (int(x) for x in month_key.split("-")[:2])
    if month == 12:
        return f"{year + 1}-01"
    return f"{year}-{month + 1:02d}"


class BusinessCalendar:
    def __init__(self, config: dict[str, Any]):
        cal = config.get("calendar", config) if isinstance(config, dict) else {}
        self.timezone: str = cal.get("timezone", "Asia/Shanghai")
        self.schedule: dict[int, tuple[dt.time, dt.time] | None] = {}
        if cal.get("days") == "all":
            start_t = _parse_hhmm(cal["start"])
            end_t = _parse_hhmm(cal["end"])
            for idx in range(7):
                self.schedule[idx] = (start_t, end_t)
        else:
            hours = cal.get("business_hours", {})
            for idx, name in enumerate(_WEEKDAYS):
                window = hours.get(name)
                if window:
                    self.schedule[idx] = (_parse_hhmm(window[0]), _parse_hhmm(window[1]))
                else:
                    self.schedule[idx] = None
        self.holidays: set[dt.date] = {
            dt.date.fromisoformat(d) for d in cal.get("holidays", [])
        }
        self.extra_workdays: set[dt.date] = {
            dt.date.fromisoformat(d) for d in cal.get("extra_workdays", [])
        }
        self.window_text = self._describe_window(cal)

    def _describe_window(self, cal: dict[str, Any]) -> str:
        if cal.get("days") == "all":
            return f"每日 {cal.get('start', '09:00')}-{cal.get('end', '21:00')}（含周末）"
        windows = []
        for idx, name in enumerate(_WEEKDAYS):
            window = self.schedule[idx]
            if window:
                windows.append(f"{name} {window[0]:%H:%M}-{window[1]:%H:%M}")
        return "；".join(windows) if windows else "未配置营业窗口"

    def is_business_day(self, day: dt.date) -> bool:
        if day in self.holidays:
            return False
        if day in self.extra_workdays:
            return True
        return self.schedule[day.weekday()] is not None

    def _window(self, day: dt.date) -> tuple[dt.datetime, dt.datetime] | None:
        if not self.is_business_day(day):
            return None
        if day in self.extra_workdays:
            # 调休上班日按周一到周五的排班
            window = self.schedule[0]
        else:
            window = self.schedule[day.weekday()]
        if window is None:
            return None
        start_t, end_t = window
        return (dt.datetime.combine(day, start_t), dt.datetime.combine(day, end_t))

    def business_minutes(self, start: dt.datetime, end: dt.datetime,
                         pause_minutes: float = 0.0) -> float | int | None:
        """[start, end] 之间的营业分钟数；start>end 返回 None（调用方先判顺序）。"""
        if end < start:
            return None
        total_seconds = 0.0
        day = start.date()
        while day <= end.date():
            window = self._window(day)
            if window is not None:
                w_start, w_end = window
                lo = max(start, w_start)
                hi = min(end, w_end)
                if hi > lo:
                    total_seconds += (hi - lo).total_seconds()
            day += dt.timedelta(days=1)
        total = max(0.0, total_seconds / 60.0 - float(pause_minutes or 0.0))
        return normalize_minutes(total)

    def elapsed_minutes(self, start: dt.datetime, end: dt.datetime,
                        pause_minutes: float = 0.0, continuous: bool = False
                        ) -> float | int | None:
        """按阶段时钟计算耗时：continuous=True 时为 7×24 自然分钟。"""
        if end < start:
            return None
        if continuous:
            return normalize_minutes((end - start).total_seconds() / 60.0)
        return self.business_minutes(start, end, pause_minutes)

    def add_business_minutes(self, start: dt.datetime, minutes: int) -> dt.datetime:
        """从 start 起累计 minutes 个营业分钟，返回截止时刻。

        start 若落在非营业时段，时钟从下一营业区间起点开始。
        """
        remaining = int(minutes)
        day = start.date()
        # 最多向前扫 366 天，防止配置错误导致死循环
        for _ in range(366):
            window = self._window(day)
            if window is not None:
                w_start, w_end = window
                cursor = max(start, w_start)
                if cursor < w_end:
                    available = int((w_end - cursor).total_seconds() // 60)
                    if remaining <= available:
                        return cursor + dt.timedelta(minutes=remaining)
                    remaining -= available
            day += dt.timedelta(days=1)
        raise ValueError("服务日历在 366 天内无法覆盖目标时长，请检查节假日配置")

    def deadline_for(self, start: dt.datetime, target_minutes: int,
                     continuous: bool = False) -> dt.datetime:
        if continuous:
            return start + dt.timedelta(minutes=float(target_minutes))
        return self.add_business_minutes(start, target_minutes)

    def deadline(self, start: dt.datetime, target_minutes: int) -> dt.datetime:
        return self.add_business_minutes(start, target_minutes)
