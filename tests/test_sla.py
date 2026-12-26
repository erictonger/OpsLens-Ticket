"""SLA 重算：营业分钟、暂停、周末时钟、超期判定。"""
import datetime as dt

from opslens_ticket.calendar import BusinessCalendar
from opslens_ticket.config import load_sla
from opslens_ticket.models import Ticket
from opslens_ticket.sla import evaluate_ticket

SLA_CFG = load_sla()
CAL = BusinessCalendar(SLA_CFG)
AS_OF = dt.datetime(2026, 12, 1, 10, 0)


def _ticket(**kw):
    base = dict(ticket_id="T-1", priority="P2", status="open")
    base.update(kw)
    return Ticket(**base)


def test_p1_first_response_breach():
    t = _ticket(
        priority="P1",
        created_at=dt.datetime(2026, 10, 13, 14, 0),
        first_response_at=dt.datetime(2026, 10, 13, 15, 30),
        resolved_at=dt.datetime(2026, 10, 13, 17, 0),
    )
    sla = evaluate_ticket(t, SLA_CFG["policies"], CAL, AS_OF)
    assert sla.response["status"] == "breached"
    assert sla.response["elapsed_minutes"] == 90
    assert sla.judged is True


def test_pause_makes_breach_become_met():
    t = _ticket(
        priority="P1",
        created_at=dt.datetime(2026, 10, 21, 10, 0),
        first_response_at=dt.datetime(2026, 10, 21, 11, 30),
        resolved_at=dt.datetime(2026, 10, 21, 15, 0),
        paused_minutes=80,
    )
    sla = evaluate_ticket(t, SLA_CFG["policies"], CAL, AS_OF)
    assert sla.response["status"] == "met"
    assert sla.response["elapsed_minutes"] == 10


def test_weekend_created_clock_starts_monday():
    t = _ticket(
        priority="P3",
        created_at=dt.datetime(2026, 10, 17, 10, 0),  # 周六
        first_response_at=dt.datetime(2026, 10, 19, 9, 20),  # 周一
    )
    sla = evaluate_ticket(t, SLA_CFG["policies"], CAL, AS_OF)
    assert sla.response["elapsed_minutes"] == 20
    assert sla.response["status"] == "met"


def test_missing_response_after_deadline_is_breach():
    t = _ticket(
        priority="P1",
        created_at=dt.datetime(2026, 11, 30, 16, 0),
        closed_at=dt.datetime(2026, 11, 30, 18, 0),
    )
    sla = evaluate_ticket(t, SLA_CFG["policies"], CAL, AS_OF)
    assert sla.response["status"] == "breached"
    assert "无首次响应" in sla.response["reason"]


def test_open_ticket_within_deadline_is_pending():
    t = _ticket(
        created_at=dt.datetime(2026, 11, 30, 14, 0),
        first_response_at=dt.datetime(2026, 11, 30, 14, 20),
    )
    sla = evaluate_ticket(t, SLA_CFG["policies"], CAL, AS_OF)
    assert sla.response["status"] == "met"
    assert sla.resolution["status"] == "pending"


def test_unparsable_created_is_unjudgeable():
    t = _ticket(created_at=None)
    sla = evaluate_ticket(t, SLA_CFG["policies"], CAL, AS_OF)
    assert sla.judged is False
    assert sla.response["status"] == "unverifiable"


def test_unknown_priority_is_unverifiable_not_defaulted():
    t = _ticket(
        priority="P5",
        created_at=dt.datetime(2026, 11, 2, 9, 0),
        first_response_at=dt.datetime(2026, 11, 2, 9, 5),
        resolved_at=dt.datetime(2026, 11, 2, 10, 0),
    )
    sla = evaluate_ticket(t, SLA_CFG["policies"], CAL, AS_OF)
    assert sla.judged is False
    assert sla.response["status"] == "unverifiable"
    assert "P5" in sla.response["reason"]
