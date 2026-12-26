"""service-7x12 profile：连续时钟、优先级映射、补录首响 N/A。"""
import datetime as dt

from opslens_ticket.audit import _overall_status
from opslens_ticket.config import load_contracts, load_sla, resolve_profile
from opslens_ticket.models import Ticket
from opslens_ticket.sla import evaluate_ticket

SLA_CFG = load_sla()
SCOPE_CFG = load_contracts().get("scope", {})
AS_OF = dt.datetime(2026, 12, 1, 10, 0)
NAME, CAL_CFG, POLICIES, PMAP = resolve_profile(SLA_CFG, "service-7x12")


def _cal():
    from opslens_ticket.calendar import BusinessCalendar
    return BusinessCalendar(CAL_CFG)


def _ticket(**kw) -> Ticket:
    base = dict(ticket_id="S-1", customer="合成客户", priority="P2", status="closed")
    base.update(kw)
    return Ticket(**base)


def test_profile_resolves_mapping():
    assert NAME == "service-7x12"
    assert PMAP["P3"] == "P2"
    assert PMAP["P4"] == "P3"
    assert "P0" in POLICIES and POLICIES["P0"]["clock"] == "continuous"


def test_p1_continuous_weekend_breach():
    # 周六 14:00 -> 14:40，连续 40 分钟 > P1 首响 30 分钟
    t = _ticket(
        priority="P1",
        created_at=dt.datetime(2026, 10, 10, 14, 0),
        first_response_at=dt.datetime(2026, 10, 10, 14, 40),
        resolved_at=dt.datetime(2026, 10, 10, 19, 0),
    )
    sla = evaluate_ticket(t, POLICIES, _cal(), AS_OF, priority_map=PMAP)
    assert sla.response["clock"] == "continuous"
    assert sla.response["status"] == "breached"
    assert sla.response["elapsed_minutes"] == 40
    assert sla.resolution["elapsed_minutes"] == 300  # 解决仍达标


def test_p0_continuous_across_night():
    t = _ticket(
        priority="P0",
        created_at=dt.datetime(2026, 10, 11, 2, 0),
        first_response_at=dt.datetime(2026, 10, 11, 2, 8),
        resolved_at=dt.datetime(2026, 10, 11, 4, 0),
    )
    sla = evaluate_ticket(t, POLICIES, _cal(), AS_OF, priority_map=PMAP)
    assert sla.response["status"] == "met"
    assert sla.resolution["status"] == "met"


def test_p3_maps_to_p2_window_target():
    # 平台 P3 按 SLA P2：解决目标 1440 窗口分钟（2 个 720 分钟服务日）
    t = _ticket(
        priority="P3",
        created_at=dt.datetime(2026, 10, 17, 10, 0),  # 周六
        first_response_at=dt.datetime(2026, 10, 17, 10, 20),
        resolved_at=dt.datetime(2026, 10, 18, 12, 0),  # 660+180=840
    )
    sla = evaluate_ticket(t, POLICIES, _cal(), AS_OF, priority_map=PMAP)
    assert sla.mapped_priority == "P2"
    assert sla.resolution["target_minutes"] == 1440
    assert sla.resolution["status"] == "met"
    assert sla.resolution["elapsed_minutes"] == 840


def test_p4_maps_to_p3_five_service_days():
    # P4 -> P3：目标 3600 窗口分钟，周一 09:00 到周五 21:00 刚好达标
    t = _ticket(
        priority="P4",
        created_at=dt.datetime(2026, 10, 19, 9, 0),
        first_response_at=dt.datetime(2026, 10, 19, 9, 20),
        resolved_at=dt.datetime(2026, 10, 23, 21, 0),
    )
    sla = evaluate_ticket(t, POLICIES, _cal(), AS_OF, priority_map=PMAP)
    assert sla.mapped_priority == "P3"
    assert sla.resolution["target_minutes"] == 3600
    assert sla.resolution["elapsed_minutes"] == 3600
    assert sla.resolution["status"] == "met"


def test_agent_entry_response_not_applicable_overall_met():
    t = _ticket(
        request_source="agent_entry",
        created_at=dt.datetime(2026, 10, 20, 9, 0),
        resolved_at=dt.datetime(2026, 10, 20, 15, 0),
    )
    sla = evaluate_ticket(t, POLICIES, _cal(), AS_OF, priority_map=PMAP,
                          scope_config=SCOPE_CFG)
    assert sla.response["status"] == "not_applicable"
    assert _overall_status(sla) == "met"


def test_unknown_priority_not_defaulted_under_map():
    t = _ticket(
        priority="P9",
        created_at=dt.datetime(2026, 10, 21, 10, 0),
        first_response_at=dt.datetime(2026, 10, 21, 10, 10),
        resolved_at=dt.datetime(2026, 10, 21, 11, 0),
    )
    sla = evaluate_ticket(t, POLICIES, _cal(), AS_OF, priority_map=PMAP)
    assert sla.judged is False
    assert sla.response["status"] == "unverifiable"


def test_unknown_profile_raises():
    import pytest
    with pytest.raises(ValueError):
        resolve_profile(SLA_CFG, "not-exist")
