"""营业窗口时钟：周末、国庆、调休、暂停扣减、跨周末顺延。"""
import datetime as dt

from opslens_ticket.calendar import BusinessCalendar
from opslens_ticket.config import load_sla


def _cal():
    return BusinessCalendar(load_sla())


def test_saturday_created_counts_from_monday():
    # 2026-10-17 周六 10:00 -> 10-19 周一 09:20，仅周一 20 营业分钟
    cal = _cal()
    minutes = cal.business_minutes(
        dt.datetime(2026, 10, 17, 10, 0),
        dt.datetime(2026, 10, 19, 9, 20),
    )
    assert minutes == 20


def test_national_holiday_not_counted():
    # 10-02（国庆假期）-> 10-08（周四）09:10，仅 10-08 10 分钟
    cal = _cal()
    minutes = cal.business_minutes(
        dt.datetime(2026, 10, 2, 10, 0),
        dt.datetime(2026, 10, 8, 9, 10),
    )
    assert minutes == 10


def test_makeup_workday_saturday_counts():
    # 2026-10-10 周六为调休上班日，按工作日排班
    cal = _cal()
    assert cal.is_business_day(dt.date(2026, 10, 10)) is True
    assert cal.business_minutes(
        dt.datetime(2026, 10, 10, 9, 0),
        dt.datetime(2026, 10, 10, 10, 0),
    ) == 60


def test_pause_minutes_deducted():
    # 90 营业分钟扣除 80 暂停 = 10
    cal = _cal()
    assert cal.business_minutes(
        dt.datetime(2026, 10, 21, 10, 0),
        dt.datetime(2026, 10, 21, 11, 30),
        pause_minutes=80,
    ) == 10


def test_add_business_minutes_cross_weekend():
    # 周五 17:40 起，当天剩 20 分钟，再累计 10 分钟到周一 09:10
    cal = _cal()
    deadline = cal.add_business_minutes(dt.datetime(2026, 10, 16, 17, 40), 30)
    assert deadline == dt.datetime(2026, 10, 19, 9, 10)


def test_empty_window_returns_zero():
    cal = _cal()
    assert cal.business_minutes(
        dt.datetime(2026, 10, 17, 10, 0),
        dt.datetime(2026, 10, 17, 12, 0),
    ) == 0
