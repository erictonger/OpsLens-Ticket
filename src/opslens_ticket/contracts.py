"""数据契约校验：必填、枚举、时间顺序、状态机、重复 ID、责任人名册。"""
from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path
from typing import Any

from .issues import make_issue
from .models import Issue, Ticket

# 时间顺序规则在 contracts.yaml 中的字段顺序（后者应 >= 前者）
def load_owners(path: str | Path | None) -> set[str]:
    if not path:
        return set()
    p = Path(path)
    if not p.exists():
        return set()
    owners: set[str] = set()
    with p.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            name = (row.get("owner") or row.get("name") or row.get("责任人")
                    or row.get("负责人") or "").strip()
            if name:
                owners.add(name)
    return owners


def validate_contracts(tickets: list[Ticket], contracts: dict[str, Any],
                       owners: set[str] | None = None) -> list[Issue]:
    issues: list[Issue] = []
    required = contracts.get("required", [])
    enums = contracts.get("enums", {})
    order_rules = contracts.get("time_order", [])
    terminal_statuses = set(contracts.get("terminal_statuses", []))
    terminal_ts = contracts.get("terminal_timestamp", "closed_at")

    # 1) 必填字段（"有值但无法解析"由 DQ-PARSE 负责，不重复计为缺失）
    for t in tickets:
        for field in required:
            if field in t.unparsed_fields:
                continue
            value = getattr(t, field, "")
            if value is None or (isinstance(value, str) and not value.strip()):
                severity = "critical" if field == "ticket_id" else (
                    "high" if field == "created_at" else "medium")
                issues.append(make_issue(
                    "DQ-REQUIRED", t, field=field,
                    message=f"必填字段 {field} 为空",
                    evidence=f"行 {t.source_row}；列 {field}",
                    severity=severity))

    # 2) 枚举取值域
    for t in tickets:
        for field, allowed in enums.items():
            value = getattr(t, field, "")
            allowed_set = {str(v) for v in allowed}
            if value and str(value) not in allowed_set:
                issues.append(make_issue(
                    "DQ-ENUM", t, field=field,
                    message=f"{field} 取值 '{value}' 不在允许范围 {sorted(v for v in allowed_set if v)}",
                    evidence=f"行 {t.source_row}"))

    # 3) 时间先后顺序
    for t in tickets:
        for later_field, earlier_field in order_rules:
            later = getattr(t, later_field, None)
            earlier = getattr(t, earlier_field, None)
            if later and earlier and later < earlier:
                issues.append(make_issue(
                    "DQ-ORDER", t, field=f"{later_field}/{earlier_field}",
                    message=f"{later_field}({later:%Y-%m-%d %H:%M}) 早于 {earlier_field}({earlier:%Y-%m-%d %H:%M})",
                    evidence=f"行 {t.source_row}"))

    # 4) 终态后回写
    for t in tickets:
        if t.status in terminal_statuses and t.closed_at and t.updated_at \
                and t.updated_at > t.closed_at:
            issues.append(make_issue(
                "DQ-STATUS-CONFLICT", t, field="updated_at/closed_at",
                message=f"工单已 closed（{t.closed_at:%Y-%m-%d %H:%M}），"
                        f"但 updated_at 为 {t.updated_at:%Y-%m-%d %H:%M}，终态后仍被修改",
                evidence=f"行 {t.source_row}"))

    # 5) 重复工单 ID
    id_counter = Counter(t.ticket_id for t in tickets if t.ticket_id)
    dup_ids = {tid for tid, n in id_counter.items() if n > 1}
    for t in tickets:
        if t.ticket_id in dup_ids:
            issues.append(make_issue(
                "DQ-DUP-ID", t, field="ticket_id",
                message=f"工单编号 {t.ticket_id} 在导出中出现 {id_counter[t.ticket_id]} 次",
                evidence=f"{t.source_file} 行 {t.source_row}"))

    # 6) 责任人名册
    if owners:
        for t in tickets:
            if t.owner and t.owner not in owners:
                issues.append(make_issue(
                    "DQ-OWNER", t, field="owner",
                    message=f"责任人 '{t.owner}' 不在名册中",
                    evidence=f"行 {t.source_row}；名册 {len(owners)} 人"))

    return issues
