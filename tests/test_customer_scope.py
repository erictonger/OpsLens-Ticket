"""双轨口径：met_remote_only 客户投影、内部留痕、空态、报告月、门禁校验。"""
import datetime as dt
from pathlib import Path

import pytest

from opslens_ticket.audit import run_audit
from opslens_ticket.config import load_contracts
from opslens_ticket.report import render_customer, render_internal
from opslens_ticket.verify import run_checks

ROOT = Path(__file__).resolve().parents[1]
SERVICE_DEMO = ROOT / "demo-service7x12"
AS_OF = dt.datetime(2026, 12, 1, 10, 0)


@pytest.fixture(scope="module")
def met_result():
    return run_audit(
        [str(SERVICE_DEMO / "tickets-2026-10.csv"),
         str(SERVICE_DEMO / "tickets-2026-11.csv")],
        owners_path=str(ROOT / "demo" / "owners.csv"),
        as_of=AS_OF,
        calendar_profile="service-7x12",
        customer_scope="met_remote_only",
    )


def test_customer_view_only_met_remote(met_result):
    assert met_result.customer_summary["total"] == 12
    assert met_result.customer_summary["met"] == 12
    assert met_result.customer_summary["breached"] == 0
    assert met_result.customer_summary["compliance_rate"] == 1.0
    assert [m["month"] for m in met_result.customer_monthly] == ["2026-10", "2026-11"]
    assert all(m["breached"] == 0 for m in met_result.customer_monthly)
    assert all(m["breach_rate"] == 0.0 for m in met_result.customer_monthly)


def test_internal_published_reference_keeps_breached_remote(met_result):
    # 内部参考口径仍保留远程超时单（含 S-1002 / S-1013 / S-1103 / S-1111）
    assert met_result.published["total"] == 16
    assert met_result.published["met"] == 12
    assert met_result.published["breached"] == 4


def test_exclusions_trace_every_non_published_case(met_result):
    by_id = {e["ticket_id"]: e for e in met_result.exclusions}
    # 远程超时单：标 unpublished 并说明须内部明示
    assert by_id["S-1002"]["scope"] == "unpublished"
    assert "未达时效" in by_id["S-1002"]["reason"]
    # 现场 / 取消 / 通知 / 在途 / 无法核验全部留痕，不静默消失
    assert by_id["S-1006"]["scope"] == "onsite"
    assert by_id["S-1007"]["scope"] == "cancelled"
    assert by_id["S-1009"]["scope"] == "notice"
    assert by_id["S-1010"]["scope"] == "open"
    assert by_id["S-1012"]["scope"] == "unpublished"
    assert "无法核验" in by_id["S-1012"]["reason"]


def test_customer_html_hides_ids_and_internal_entities(met_result):
    html = render_customer(met_result)
    for tid in ("S-1001", "S-1002", "S-1111"):
        assert tid not in html
    for name in ("王强", "李娜", "现场交付组", "合成客户甲"):
        assert name not in html
    assert "100.0%" in html
    assert "已达标远程闭环" in html


def test_customer_html_delta_uses_plain_language(met_result):
    import re
    html = render_customer(met_result)
    visible = re.sub(r"<style.*?</style>", "", html, flags=re.I | re.S)
    visible = re.sub(r"<[^>]+>", "", visible)
    compact = re.sub(r"\s+", "", visible)
    # 客户版不得出现 pp/pdp 等内部缩写；持平月份用完整中文表述
    assert "pp" not in compact
    assert "pdp" not in compact.lower()
    assert "环比持平" in compact
    assert "个百分点" in compact or "持平" in compact


def test_internal_html_keeps_full_trace(met_result):
    html = render_internal(met_result)
    assert "S-1002" in html
    assert "S-1006" in html
    assert "排除/结转留痕" in html
    assert "人工复核分层" in html
    assert "service-7x12" in html


def test_verify_gate_passes_for_service_demo(met_result):
    checks = run_checks(met_result, load_contracts())
    failed = [c for c in checks if not c.ok]
    assert not failed, [f"{c.name}: {c.detail}" for c in failed]


def test_all_assessed_customer_view_matches_monthly():
    result = run_audit(
        [str(SERVICE_DEMO / "tickets-2026-10.csv")],
        owners_path=str(ROOT / "demo" / "owners.csv"),
        as_of=AS_OF,
        calendar_profile="service-7x12",
        customer_scope="all_assessed",
    )
    assert result.customer_monthly == result.monthly
    assert result.customer_summary["total"] == sum(
        m["met"] + m["breached"] for m in result.monthly)
    # 现场达标单在 all_assessed 下仍计入全量客户数字
    assert any(m["total"] for m in result.customer_monthly)


def test_empty_customer_view_shows_empty_state(tmp_path):
    csv_path = tmp_path / "only-cancel.csv"
    csv_path.write_text(
        "ticket_id,customer,priority,status,created_at\n"
        "E-1,合成客户,P2,cancelled,2026-11-03 10:00:00\n",
        encoding="utf-8",
    )
    result = run_audit([str(csv_path)], as_of=AS_OF,
                       calendar_profile="service-7x12",
                       customer_scope="met_remote_only")
    assert result.customer_summary["total"] == 0
    html = render_customer(result)
    assert "暂无可评价" in html
    assert "100.0%" not in html
    failed = [c for c in run_checks(result, load_contracts()) if not c.ok]
    assert not failed, [f"{c.name}: {c.detail}" for c in failed]


def test_report_month_cross_year(tmp_path):
    csv_path = tmp_path / "dec.csv"
    csv_path.write_text(
        "ticket_id,customer,priority,status,created_at,first_response_at,"
        "resolved_at,closed_at,system_sla_status,delivery_type\n"
        "Y-1,合成客户,P2,closed,2026-12-15 09:00:00,2026-12-15 09:20:00,"
        "2026-12-15 15:00:00,2026-12-15 15:30:00,met,远程\n",
        encoding="utf-8",
    )
    result = run_audit([str(csv_path)], as_of=dt.datetime(2027, 1, 2))
    assert result.report_meta["service_month"] == "2026-12"
    assert result.report_meta["report_month"] == "2027 年 1 月"
