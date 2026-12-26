"""数据契约校验：必填、枚举、时间顺序、终态回写、重复 ID、名册。"""
import datetime as dt

from opslens_ticket.config import load_contracts
from opslens_ticket.contracts import validate_contracts
from opslens_ticket.models import Ticket


def _contracts():
    return load_contracts()


def _ticket(**kw):
    base = dict(ticket_id="T-1", customer="客户A", priority="P2", status="open",
                owner="张伟", source_file="x.csv", source_row=2)
    base.update(kw)
    return Ticket(**base)


def _rules(issues):
    return [i.rule_id for i in issues]


def test_missing_required_field():
    t = _ticket(customer="", created_at=dt.datetime(2026, 11, 1, 9, 0))
    issues = validate_contracts([t], _contracts())
    assert "DQ-REQUIRED" in _rules(issues)
    assert any(i.field == "customer" for i in issues)


def test_unparsed_time_not_double_reported_as_missing():
    t = _ticket(created_at=None, unparsed_fields=["created_at"])
    issues = validate_contracts([t], _contracts())
    assert not any(i.rule_id == "DQ-REQUIRED" and i.field == "created_at"
                   for i in issues)


def test_enum_violation():
    t = _ticket(priority="P5", created_at=dt.datetime(2026, 11, 1, 9, 0))
    issues = validate_contracts([t], _contracts())
    assert any(i.rule_id == "DQ-ENUM" and i.field == "priority" for i in issues)


def test_timestamp_order_violation():
    t = _ticket(
        created_at=dt.datetime(2026, 11, 1, 10, 0),
        first_response_at=dt.datetime(2026, 11, 1, 9, 30),
    )
    issues = validate_contracts([t], _contracts())
    assert "DQ-ORDER" in _rules(issues)


def test_closed_after_update_conflict():
    t = _ticket(
        status="closed",
        closed_at=dt.datetime(2026, 11, 1, 17, 0),
        updated_at=dt.datetime(2026, 11, 2, 10, 0),
    )
    issues = validate_contracts([t], _contracts())
    assert "DQ-STATUS-CONFLICT" in _rules(issues)


def test_duplicate_ticket_id():
    ts = [_ticket(ticket_id="T-9", source_row=2),
          _ticket(ticket_id="T-9", source_row=3)]
    issues = validate_contracts(ts, _contracts())
    assert sum(1 for i in issues if i.rule_id == "DQ-DUP-ID") == 2


def test_unknown_owner():
    t = _ticket(owner="赵磊")
    issues = validate_contracts([t], _contracts(), owners={"张伟", "李娜"})
    assert "DQ-OWNER" in _rules(issues)


def test_known_owner_passes():
    t = _ticket(owner="张伟")
    issues = validate_contracts([t], _contracts(), owners={"张伟", "李娜"})
    assert not any(i.rule_id == "DQ-OWNER" for i in issues)
