"""交付前交叉校验（verify 子命令）。

两类检查：
1. 数字一致性：KPI、月度行、发布口径与工单明细必须互相吻合，
   防止键名拼写/口径分叉导致报告数字静默错误；
2. 客户版外发门禁：违禁词、单号、外部链接、脚本、占位符、责任人/处理组名称
   一律不得出现在客户版 HTML 中。

任何一项失败即以非零码退出，可直接接入 CI。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .models import AuditResult
from .report import render_customer, render_internal


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


def _check_kpis(result: AuditResult) -> list[Check]:
    k = result.kpis
    total = k["met"] + k["breached"] + k["pending"] + k["unjudgeable"] + k.get("excluded", 0)
    checks = [Check("KPI 状态计数之和等于工单总数", total == k["ticket_total"],
                    f"{total} != {k['ticket_total']}")]
    denom = k["met"] + k["breached"]
    expected_rate = round(k["met"] / denom, 4) if denom else None
    checks.append(Check("KPI 达标率可由 met/(met+breached) 复算",
                        k["compliance_rate"] == expected_rate,
                        f"{k['compliance_rate']} != {expected_rate}"))
    # 月度行
    for m in result.monthly:
        s = (m["met"] + m["breached"] + m["pending"]
             + m["unjudgeable"] + m.get("excluded", 0))
        checks.append(Check(
            f"{m['month']} 月度状态计数之和等于工单量", s == m["total"],
            f"{s} != {m['total']}"))
        d = m["met"] + m["breached"]
        rate = round(m["met"] / d, 4) if d else None
        checks.append(Check(
            f"{m['month']} 月度达标率可复算", m["compliance_rate"] == rate,
            f"{m['compliance_rate']} != {rate}"))
    # 发布口径
    pub = result.published or {}
    if pub:
        checks.append(Check(
            "发布口径 met+breached 等于 total",
            pub.get("met", 0) + pub.get("breached", 0) == pub.get("total", 0),
            f"{pub}"))
        d = pub.get("total", 0)
        rate = round(pub.get("met", 0) / d, 4) if d else None
        checks.append(Check(
            "发布口径达标率可复算", pub.get("compliance_rate") == rate,
            f"{pub.get('compliance_rate')} != {rate}"))
        for m in result.published_monthly:
            s = m["met"] + m["breached"]
            checks.append(Check(
                f"发布口径 {m['month']} 计数一致", s == m["total"], f"{s} != {m['total']}"))
    # 客户版实际视图（customer_monthly / customer_summary）必须与渲染同源一致
    scope = result.config_summary.get("customer_scope", "all_assessed")
    cm = result.customer_monthly or []
    for m in cm:
        if scope == "met_remote_only":
            s = m["met"] + m["breached"]
            checks.append(Check(
                f"客户视图 {m['month']} 计数一致", s == m["total"], f"{s} != {m['total']}"))
            rate = round(m["met"] / s, 4) if s else None
        else:
            # all_assessed 沿用全量月度行：total 含在途/不可判定/不评价
            s = (m["met"] + m["breached"] + m.get("pending", 0)
                 + m.get("unjudgeable", 0) + m.get("excluded", 0))
            checks.append(Check(
                f"客户视图 {m['month']} 计数一致", s == m["total"], f"{s} != {m['total']}"))
            d = m["met"] + m["breached"]
            rate = round(m["met"] / d, 4) if d else None
        checks.append(Check(
            f"客户视图 {m['month']} 达标率可复算", m["compliance_rate"] == rate,
            f"{m['compliance_rate']} != {rate}"))
    cs = result.customer_summary or {}
    if cs:
        if scope == "met_remote_only":
            total = sum(m["total"] for m in cm)
        else:
            total = sum(m["met"] + m["breached"] for m in cm)
        met = sum(m["met"] for m in cm)
        checks.append(Check("客户汇总总量等于客户视图月度之和",
                           cs.get("total", -1) == total and cs.get("met", -1) == met,
                           f"summary={cs} monthly_total={total}"))
        d = cs.get("total", 0)
        rate = round(cs.get("met", 0) / d, 4) if d else None
        checks.append(Check("客户汇总达标率可复算",
                            cs.get("compliance_rate") == rate,
                            f"{cs.get('compliance_rate')} != {rate}"))
        if scope == "met_remote_only":
            bad = [m["month"] for m in cm if m.get("breached") != 0 or m.get("compliance_rate") != 1.0]
            checks.append(Check("met_remote_only 客户视图仅含已达标远程闭环单",
                               not bad and cs.get("breached", 0) == 0, f"异常月份：{bad}"))
    return checks


def _check_evidence(result: AuditResult) -> list[Check]:
    ids = {t.ticket_id for t in result.tickets if t.ticket_id}
    checks = []
    for key in ("narrative", "customer_narrative"):
        for idx, item in enumerate(getattr(result, key), start=1):
            ev = item.get("evidence", [])
            missing = [e for e in ev if e not in ids]
            checks.append(Check(
                f"{key} 第{idx}条证据单号均存在", not missing,
                f"不存在的单号：{missing}" if missing else ""))
            checks.append(Check(
                f"{key} 第{idx}条无占位符",
                "{" not in item.get("text", "") and "}" not in item.get("text", ""),
                item.get("text", "")))
    checks.append(Check("服务要点不超过 3 条",
                         len(result.narrative) <= 3 and len(result.customer_narrative) <= 3,
                         f"internal={len(result.narrative)} customer={len(result.customer_narrative)}"))
    return checks


def _check_report_meta(result: AuditResult) -> list[Check]:
    meta = result.report_meta or {}
    checks = [Check("报告出具月已计算（服务月次月）",
                    bool(meta.get("report_month")) and bool(meta.get("service_month")),
                    str(meta))]
    if result.fingerprints:
        bad = [f["file"] for f in result.fingerprints if len(f.get("sha256_12", "")) != 12]
        checks.append(Check("输入文件指纹完整", not bad, f"异常：{bad}"))
    else:
        checks.append(Check("输入文件指纹完整", False, "无指纹记录"))
    return checks


def _check_customer_html(result: AuditResult, contracts: dict[str, Any]) -> list[Check]:
    html_text = render_customer(result)
    gate = contracts.get("customer_report", {})
    low = html_text.lower()
    checks = []

    for term in gate.get("forbidden_terms", []):
        hit = term.lower() in low
        checks.append(Check(f"客户版不含违禁词「{term}」", not hit,
                             f"命中：{term}" if hit else ""))

    for pattern in gate.get("forbidden_patterns", []):
        try:
            found = re.findall(pattern, html_text, flags=re.IGNORECASE)
        except re.error as exc:
            checks.append(Check(f"违禁正则有效：{pattern}", False, str(exc)))
            continue
        checks.append(Check(f"客户版不匹配模式 {pattern}", not found,
                            f"命中：{found[:3]}" if found else ""))

    # 责任人/处理组/客户名/单号等内部实体不得出现在客户版
    leaks = set()
    for t in result.tickets:
        for value in (t.owner, t.team, t.customer, t.ticket_id):
            if value and len(value.strip()) >= 2 and value.strip() in html_text:
                leaks.add(value.strip())
    checks.append(Check("客户版不含责任人/处理组/客户名/单号等内部实体", not leaks,
                        f"泄露：{sorted(leaks)}" if leaks else ""))
    # 客户版叙事不得携带证据单号
    evidence_leak = []
    for item in result.customer_narrative:
        evidence_leak += [e for e in item.get("evidence", []) if e in html_text]
    checks.append(Check("客户版叙事不携带内部证据单号", not evidence_leak,
                        f"泄露：{sorted(set(evidence_leak))}"))

    # 不得出现 None / 未替换的模板占位（CSS 花括号不算占位符，先剥离样式块）
    visible = re.sub(r"<style.*?</style>", "", html_text, flags=re.IGNORECASE | re.DOTALL)
    checks.append(Check("客户版不含字面 None", "None" not in visible))
    checks.append(Check("客户版不含未替换占位符", "{{" not in visible and "}}" not in visible))
    return checks


def _check_internal_html(result: AuditResult) -> list[Check]:
    html_text = render_internal(result)
    missing = [t.ticket_id for t in result.tickets
               if t.ticket_id and t.ticket_id not in html_text]
    checks = [Check("内部版包含全部工单明细单号", not missing,
                    f"缺失：{missing[:10]}" if missing else "")]
    checks.append(Check("内部版含排除/结转留痕节",
                        "排除/结转留痕" in html_text))
    checks.append(Check("内部版含人工复核分层", "人工复核分层" in html_text))
    return checks


def run_checks(result: AuditResult, contracts: dict[str, Any]) -> list[Check]:
    checks: list[Check] = []
    checks += _check_kpis(result)
    checks += _check_evidence(result)
    checks += _check_report_meta(result)
    checks += _check_customer_html(result, contracts)
    checks += _check_internal_html(result)
    return checks


def format_checks(checks: list[Check]) -> str:
    lines = []
    failed = 0
    for c in checks:
        mark = "PASS" if c.ok else "FAIL"
        if not c.ok:
            failed += 1
        detail = f" — {c.detail}" if c.detail and not c.ok else ""
        lines.append(f"[{mark}] {c.name}{detail}")
    lines.append("")
    lines.append(f"共 {len(checks)} 项检查，失败 {failed} 项。")
    return "\n".join(lines)
