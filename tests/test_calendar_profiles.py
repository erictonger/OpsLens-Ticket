"""多 profile 服务日历：7×12 全周窗口、跨夜、跨月、微秒边界、报告月跨年。"""
import datetime as dt

from opslens_ticket.calendar import (BusinessCalendar, add_month,
                                     next_month_label, normalize_minutes)
from opslens_ticket.config import load_sla

SLA = load_sla()


def _calendar(profile: str = "service-7x12") -> BusinessCalendar:
    return BusinessCalendar(SLA["profiles"][profile]["calendar"])


def test_7x12_counts_weekend_full_window():
    # 2026-10-10 周六 10:00 -> 11:00，周末照常计时
    cal = _calendar()
    assert cal.is_business_day(dt.date(2026, 10, 10)) is True
    assert cal.business_minutes(
        dt.datetime(2026, 10, 10, 10, 0), dt.datetime(2026, 10, 10, 11, 0)
    ) == 60


def test_night_gap_counts_zero():
    # 当日 21:00 打烊 -> 次日 09:00 开店，非窗口时长为 0
    cal = _calendar()
    assert cal.business_minutes(
        dt.datetime(2026, 10, 10, 21, 0), dt.datetime(2026, 10, 11, 9, 0)
    ) == 0


def test_cross_night_two_segments():
    # 20:00->21:00（60）+ 次日 09:00->10:00（60）= 120
    cal = _calendar()
    assert cal.business_minutes(
        dt.datetime(2026, 10, 10, 20, 0), dt.datetime(2026, 10, 11, 10, 0)
    ) == 120


def test_friday_to_monday_weekend_sum():
    # 周五 20:00->21:00 60 + 周六 720 + 周日 720 + 周一 09:00->10:00 60 = 1560
    cal = _calendar()
    assert cal.business_minutes(
        dt.datetime(2026, 10, 16, 20, 0), dt.datetime(2026, 10, 19, 10, 0)
    ) == 1560


def test_cross_month_boundary():
    # 10 月 31 日（周六）20:00 -> 11 月 1 日（周日）10:00
    cal = _calendar()
    assert cal.business_minutes(
        dt.datetime(2026, 10, 31, 20, 0), dt.datetime(2026, 11, 1, 10, 0)
    ) == 120


def test_inverted_interval_returns_none():
    cal = _calendar()
    start = dt.datetime(2026, 10, 10, 10, 0)
    assert cal.business_minutes(start, start - dt.timedelta(minutes=5)) is None
    assert cal.elapsed_minutes(start, start - dt.timedelta(minutes=5), continuous=True) is None


def test_continuous_clock_counts_night_and_weekend():
    # P0/P1 连续时钟：周六凌晨 02:00 -> 04:00 自然分钟，不扣除夜间
    cal = _calendar()
    assert cal.elapsed_minutes(
        dt.datetime(2026, 10, 11, 2, 0), dt.datetime(2026, 10, 11, 4, 0),
        continuous=True,
    ) == 120
    # 跨夜连续自然时间
    assert cal.elapsed_minutes(
        dt.datetime(2026, 10, 16, 23, 0), dt.datetime(2026, 10, 17, 1, 0),
        continuous=True,
    ) == 120


def test_one_millisecond_over_target_not_rounded_to_met():
    # 目标 30 分钟，实际多 1ms；精度保留，不得舍入成 30 分钟假达标
    value = normalize_minutes(30 + 0.001 / 60)
    assert value > 30
    assert value == 30.000017


def test_whole_minutes_render_as_int():
    assert normalize_minutes(90.0) == 90
    assert isinstance(normalize_minutes(90.0), int)
    assert normalize_minutes(None) is None


def test_report_month_next_month_cross_year():
    assert next_month_label("2026-11") == "2026 年 12 月"
    assert next_month_label("2026-12") == "2027 年 1 月"
    assert add_month("2026-12") == "2027-01"
    assert add_month("2026-01") == "2026-02"
