"""审计问题的规则目录与构造器。

每条规则带默认严重度、归因分类与处置动作模板；报告与 README 的规则字典
都从这里取，避免文案与代码各自维护。
"""
from __future__ import annotations

import re
from typing import Any

from .models import Issue, Ticket

_PLACEHOLDER = re.compile(r"\{(\w+)\}")


def fill_template(template: str, **values: Any) -> str:
    """只替换 {name} 占位符；值里若含花括号也原样保留，避免 format 注入/报错。"""
    return _PLACEHOLDER.sub(lambda m: str(values.get(m.group(1), "")), template)

# severity 可在调用处覆盖（例如系统记 met 但重算 breached 时升级为 high）
RULES: dict[str, dict[str, str]] = {
    "DQ-REQUIRED": {
        "title": "必填字段缺失",
        "severity": "high",
        "attribution": "source_missing",
        "action": "核对该字段的采集/回写链路，由 {owner} 今日内补录并重新导出",
    },
    "DQ-PARSE": {
        "title": "时间字段无法解析",
        "severity": "high",
        "attribution": "format_drift",
        "action": "统一导出时间格式与时区后重跑审计；原始值：{evidence}",
    },
    "DQ-ORDER": {
        "title": "时间先后顺序矛盾",
        "severity": "high",
        "attribution": "clock_anomaly",
        "action": "核对系统时钟与导出时区，修正时间戳前暂停该单的 SLA 判定",
    },
    "DQ-ENUM": {
        "title": "枚举取值越界",
        "severity": "medium",
        "attribution": "format_drift",
        "action": "统一字段取值域，与工单系统枚举对齐后重跑",
    },
    "DQ-DUP-ID": {
        "title": "工单编号重复",
        "severity": "high",
        "attribution": "duplicate",
        "action": "导出文件存在重复行，去重后重跑；若确为两张单，修正 ID 来源",
    },
    "DQ-STATUS-CONFLICT": {
        "title": "终态后仍有更新",
        "severity": "medium",
        "attribution": "system_writeback",
        "action": "核对状态流转日志，确认是否关闭后重开；若为重开请补录 reopen 记录",
    },
    "DQ-OWNER": {
        "title": "责任人不在名册",
        "severity": "low",
        "attribution": "source_missing",
        "action": "同步值班名册，或把该单改派给对应团队",
    },
    "DQ-ROW": {
        "title": "导出行结构损坏",
        "severity": "high",
        "attribution": "export_loss",
        "action": "该行字段数与表头不一致，疑似导出截断；重新导出或修复该行后重跑",
    },
    "SLA-MISSING-RESPONSE": {
        "title": "超期仍无首次响应",
        "severity": "critical",
        "attribution": "service_breach",
        "action": "今日内由 {owner} 完成首次响应并升级主管，补写超时原因",
    },
    "SLA-BREACH": {
        "title": "SLA 重算超时",
        "severity": "high",
        "attribution": "service_breach",
        "action": "由 {owner} 今日内跟进闭环，在复盘中记录超时根因与改进措施",
    },
    "SLA-RECALC-MISMATCH": {
        "title": "系统 SLA 与重算口径不一致",
        "severity": "medium",
        "attribution": "policy_drift",
        "action": "对齐营业窗口、节假日与暂停口径，与工单系统管理员确认权威口径后重算",
    },
    "DUP-SIMILAR": {
        "title": "疑似重复诉求",
        "severity": "medium",
        "attribution": "duplicate",
        "action": "合并到主单 {primary}，保留关联证据并通知客户同一问题的处理进展",
    },
}


def make_issue(rule_id: str, ticket: Ticket | None = None, *,
               field: str = "", message: str = "", evidence: str = "",
               severity: str | None = None, action: str | None = None,
               cluster_id: str = "", source_file: str = "",
               source_row: int = 0, ticket_id: str | None = None,
               customer: str | None = None, owner: str | None = None) -> Issue:
    spec = RULES[rule_id]
    owner_name = owner if owner is not None else (ticket.owner if ticket else "")
    tid = ticket_id if ticket_id is not None else (ticket.ticket_id if ticket else "")
    cust = customer if customer is not None else (ticket.customer if ticket else "")
    file_name = source_file or (ticket.source_file if ticket else "")
    row = source_row or (ticket.source_row if ticket else 0)
    default_action = fill_template(spec["action"],
                                   owner=owner_name or "值班工程师",
                                   evidence=evidence, primary=tid)
    return Issue(
        rule_id=rule_id,
        severity=severity or spec["severity"],
        category=spec["title"],
        ticket_id=tid,
        customer=cust,
        owner=owner_name,
        field=field,
        message=message,
        evidence=evidence,
        attribution=spec["attribution"],
        suggested_action=action or default_action,
        source_file=file_name,
        source_row=row,
        cluster_id=cluster_id,
    )
