"""统计范围分类：通知/取消/现场/在途/远程 + 补录单首响不适用。"""
import datetime as dt

from opslens_ticket.config import load_contracts
from opslens_ticket.models import Ticket
from opslens_ticket.scope import classify_scopes, is_agent_entry

SCOPE_CFG = load_contracts().get("scope", {})
NOW = dt.datetime(2026, 11, 2, 10, 0)


def _ticket(**kw) -> Ticket:
    base = dict(ticket_id="X-1", customer="合成客户", priority="P2",
                status="closed", created_at=NOW)
    base.update(kw)
    return Ticket(**base)


def _classify(t: Ticket) -> Ticket:
    classify_scopes([t], SCOPE_CFG)
    return t


def test_notice_classified_excluded():
    t = _classify(_ticket(subject="系统维护公告", description="维护通知"))
    assert t.scope_status == "notice"
    assert t.fr_applicable is False


def test_cancelled_zero_effort():
    t = _classify(_ticket(status="cancelled", resolved_at=None, closed_at=None,
                          effort_minutes=0))
    assert t.scope_status == "cancelled"
    assert "零工时" in t.exclude_reason


def test_cancelled_with_effort_needs_confirmation():
    t = _classify(_ticket(status="canceled", resolved_at=None, closed_at=None,
                          effort_minutes=90))
    assert t.scope_status == "cancelled"
    assert "人工确认" in t.exclude_reason


def test_onsite_by_team_prefix():
    t = _classify(_ticket(team="现场交付组",
                          resolved_at=NOW, closed_at=NOW, delivery_type="远程"))
    assert t.scope_status == "onsite"


def test_onsite_by_delivery_keyword():
    t = _classify(_ticket(team="L2", delivery_type="上门服务",
                          resolved_at=NOW, closed_at=NOW))
    assert t.scope_status == "onsite"


def test_open_without_endpoint():
    t = _classify(_ticket(status="pending", resolved_at=None, closed_at=None))
    assert t.scope_status == "open"


def test_remote_default_with_delivery():
    t = _classify(_ticket(delivery_type="远程",
                          resolved_at=NOW, closed_at=NOW))
    assert t.scope_status == "remote"
    assert t.exclude_reason == ""


def test_remote_missing_delivery_flagged_for_review():
    t = _classify(_ticket(delivery_type="",
                          resolved_at=NOW, closed_at=NOW))
    assert t.scope_status == "remote"
    assert "字段核对" in t.exclude_reason


def test_agent_entry_remote_fr_not_applicable():
    t = _classify(_ticket(request_source="agent_entry", delivery_type="远程",
                          resolved_at=NOW, closed_at=NOW))
    assert t.scope_status == "remote"
    assert t.fr_applicable is False
    assert is_agent_entry("电话补录", SCOPE_CFG) is True


def test_agent_entry_onsite_fr_not_applicable():
    t = _classify(_ticket(team="现场交付组", request_source="手工录入",
                          resolved_at=NOW, closed_at=NOW))
    assert t.scope_status == "onsite"
    assert t.fr_applicable is False
