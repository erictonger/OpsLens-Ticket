"""端到端：demo 数据审计、双受众报告、CLI 门禁、中文列名兼容。"""
import datetime as dt
import json
from pathlib import Path

import pytest

from opslens_ticket.audit import run_audit
from opslens_ticket.cli import main
from opslens_ticket.config import load_contracts
from opslens_ticket.loader import load_inputs
from opslens_ticket.report import render_customer, render_internal, write_outputs

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "demo"
AS_OF = dt.datetime(2026, 12, 1, 10, 0)


@pytest.fixture(scope="module")
def result():
    return run_audit(
        [str(DEMO / "tickets-2026-10.csv"), str(DEMO / "tickets-2026-11.csv")],
        owners_path=str(DEMO / "owners.csv"),
        as_of=AS_OF,
    )


def test_ticket_count_and_rule_coverage(result):
    assert result.kpis["ticket_total"] == 30
    rules = {i.rule_id for i in result.issues}
    expected = {
        "DQ-REQUIRED", "DQ-PARSE", "DQ-ORDER", "DQ-ENUM", "DQ-DUP-ID",
        "DQ-STATUS-CONFLICT", "DQ-OWNER", "DQ-ROW",
        "SLA-BREACH", "SLA-MISSING-RESPONSE", "SLA-RECALC-MISMATCH",
        "DUP-SIMILAR",
    }
    assert expected <= rules


def test_duplicate_id_rows(result):
    dup = [i for i in result.issues if i.rule_id == "DQ-DUP-ID"]
    assert len(dup) == 2
    assert all(i.ticket_id == "T-1008" for i in dup)


def test_cross_month_recurring_kpi(result):
    assert result.kpis["recurring_cluster_count"] == 1
    assert result.kpis["cluster_count"] == 3


def test_monthly_trend_has_delta(result):
    assert len(result.monthly) == 2
    assert result.monthly[0]["month"] == "2026-10"
    assert result.monthly[1]["month"] == "2026-11"
    assert result.monthly[1]["delta_compliance"] is not None


def test_kpi_single_source_of_truth(result):
    # KPI 与 monthly/明细一致
    assert result.kpis["met"] + result.kpis["breached"] <= result.kpis["ticket_total"]
    assert result.kpis["compliance_rate"] == round(
        result.kpis["met"] / (result.kpis["met"] + result.kpis["breached"]), 4)


def test_json_serializable(result):
    data = json.loads(json.dumps(result.to_dict(), ensure_ascii=False))
    assert data["kpis"]["ticket_total"] == 30
    assert len(data["issues"]) > 0


def test_internal_report_contains_evidence(result):
    html = render_internal(result)
    assert "T-1105" in html
    assert "DQ-DUP-ID" in html
    assert "张伟" in html
    assert "口径与方法" in html


def test_no_unfilled_placeholders_or_literal_none(result):
    html = render_internal(result)
    assert "对应责任人" not in html
    for token in ("{owner}", "{evidence}", "{primary}"):
        assert token not in html
    assert "None 分钟" not in html
    for issue in result.issues:
        assert "None" not in issue.message
    for action in result.top_actions:
        assert "{" not in action["action"]
        assert "对应责任人" not in action["action"]


def test_fill_template_safe_with_braces_in_value():
    from opslens_ticket.issues import fill_template
    out = fill_template("由 {owner} 处理：{evidence}", owner="张伟", evidence="原文 {bad}")
    assert out == "由 张伟 处理：原文 {bad}"


def test_customer_report_has_no_internal_leak(result):
    html = render_customer(result)
    forbidden = ["T-1009", "T-1105", "DQ-", "SLA-", "张伟", "王强", "李娜",
                 "contracts", "first_response", "内部", "source_file", "opslens"]
    leaked = [token for token in forbidden if token.lower() in html.lower()]
    assert leaked == [], f"客户版疑似泄露内部信息：{leaked}"


def test_customer_report_shows_same_rate_as_internal(result):
    customer = render_customer(result)
    rate = result.monthly[-1]["compliance_rate"]
    assert f"{rate * 100:.1f}%" in customer


def test_customer_cards_match_latest_month(result):
    import re
    customer = render_customer(result)
    current = result.monthly[-1]
    # 客户版四张卡片必须与最新月份口径一致，防止键名拼写静默回退为 0
    cards = {label: num for num, label in re.findall(
        r'<div class="num">(.*?)</div><div class="label">(.*?)</div>', customer)}
    assert cards[current["month"] + " 服务工单量"] == str(current["total"])
    assert cards["本月超时工单"] == str(current["breached"])
    assert "已跟进" not in customer  # 不得声明工具无法证实的跟进状态


def test_headline_is_data_driven_not_template(result):
    from opslens_ticket.report import _headline
    assert "平稳" in _headline(0.95)
    assert "波动" in _headline(0.85)
    assert "未达预期" in _headline(0.6)
    assert "尚不完整" in _headline(None)
    # demo 最新月 60%，客户版不得套用“整体平稳”模板
    customer = render_customer(result)
    assert "整体服务运行平稳" not in customer


def test_breach_kpi_key_consistency(result):
    # audit.py / CLI / 客户版共用的键名必须存在且为去重违约工单数
    assert "breach_ticket_count" in result.kpis
    breach_rows = {
        (i.source_file, i.source_row)
        for i in result.issues
        if i.rule_id in ("SLA-BREACH", "SLA-MISSING-RESPONSE")
    }
    assert result.kpis["breach_ticket_count"] == len(breach_rows)


def test_write_outputs_both_audiences(tmp_path, result):
    paths = write_outputs(result, tmp_path, audience="both")
    names = {p.name for p in paths}
    assert names == {"audit.json", "report-internal.html", "report-customer.html"}
    assert (tmp_path / "report-internal.html").read_text(encoding="utf-8").startswith("<!doctype html>")


def test_cli_fail_on_critical_exit_code(tmp_path):
    code = main([
        "audit", "--input",
        str(DEMO / "tickets-2026-10.csv"), str(DEMO / "tickets-2026-11.csv"),
        "--owners", str(DEMO / "owners.csv"),
        "--as-of", "2026-12-01", "--out", str(tmp_path),
        "--fail-on", "critical",
    ])
    assert code == 2
    assert (tmp_path / "audit.json").exists()


def test_cli_demo_mode_runs_from_repo_root(monkeypatch, tmp_path):
    monkeypatch.chdir(ROOT)
    code = main(["audit", "--demo", "--as-of", "2026-12-01",
                 "--out", str(tmp_path), "--fail-on", "none"])
    assert code == 0
    assert (tmp_path / "report-internal.html").exists()


def test_chinese_column_aliases(tmp_path):
    csv_path = tmp_path / "cn.csv"
    csv_path.write_text(
        "工单号,客户名称,优先级,状态,建单时间,首响时间,责任人\n"
        "C-1,华南客户,P2,closed,2026-11-02 09:00:00,2026-11-02 09:20:00,张伟\n",
        encoding="utf-8",
    )
    loaded = load_inputs([str(csv_path)], load_contracts())
    t = loaded.tickets[0]
    assert t.ticket_id == "C-1"
    assert t.customer == "华南客户"
    assert t.priority == "P2"
    assert t.owner == "张伟"
    assert t.first_response_at is not None
