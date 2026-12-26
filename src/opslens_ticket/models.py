"""核心数据模型：工单、审计问题、重复簇、审计结果。"""
from __future__ import annotations

import dataclasses
import datetime as dt
from typing import Any

# 严重度：critical 必须当天人工介入；high 影响结论可信度或存在真实违约；
# medium 影响数据质量或口径；low 为治理建议。
SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}

# 问题归因分类：把"数据脏"与"真服务风险"分开，避免脏数据制造假违约。
ATTRIBUTION_LABELS = {
    "source_missing": "源头未采集",
    "export_loss": "导出丢失/截断",
    "format_drift": "格式/时区漂移",
    "clock_anomaly": "系统时钟或回写异常",
    "system_writeback": "状态机回写异常",
    "policy_drift": "口径/营业窗口不一致",
    "duplicate": "重复建档",
    "service_breach": "真实服务违约",
    "unknown": "待人工确认",
}


@dataclasses.dataclass
class Ticket:
    """归一化后的一张工单（时间字段解析失败时为 None）。"""
    ticket_id: str
    customer: str = ""
    priority: str = ""
    status: str = ""
    channel: str = ""
    category: str = ""
    owner: str = ""
    team: str = ""
    created_at: dt.datetime | None = None
    first_response_at: dt.datetime | None = None
    resolved_at: dt.datetime | None = None
    closed_at: dt.datetime | None = None
    updated_at: dt.datetime | None = None
    paused_minutes: float = 0.0
    system_sla_status: str = ""
    subject: str = ""
    description: str = ""
    delivery_type: str = ""
    effort_minutes: float = 0.0
    request_source: str = ""
    source_file: str = ""
    source_row: int = 0
    unparsed_fields: list[str] = dataclasses.field(default_factory=list)
    raw: dict[str, str] = dataclasses.field(default_factory=dict)
    # 统计范围（scope.py 分类）：remote | onsite | cancelled | notice | open
    scope_status: str = ""
    exclude_reason: str = ""
    # 补录/代理录入等场景首响不适用
    fr_applicable: bool = True

    def month_key(self) -> str:
        if self.created_at is None:
            return "unknown"
        return f"{self.created_at.year}-{self.created_at.month:02d}"


@dataclasses.dataclass
class Issue:
    """一条可回溯、可分派、带处置建议的审计问题。"""
    rule_id: str
    severity: str
    category: str
    ticket_id: str
    customer: str
    owner: str
    field: str
    message: str
    evidence: str
    attribution: str
    suggested_action: str
    source_file: str = ""
    source_row: int = 0
    cluster_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass
class SlaResult:
    """单张工单的 SLA 重算结果。"""
    ticket_id: str
    priority: str
    response: dict[str, Any]
    resolution: dict[str, Any]
    judged: bool  # 时间链完整、可判定
    mapped_priority: str = ""  # 平台优先级经 profile 映射后的 SLA 等级

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass
class DuplicateCluster:
    cluster_id: str
    customer: str
    member_ids: list[str]
    subject: str
    similarity: float
    months: list[str]
    recurring: bool          # 高置信跨月复发（相似度达到门槛）
    cross_month: bool        # 仅表示跨月出现，无论置信度
    confidence: str          # high | medium

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass
class AuditResult:
    """一次审计的完整结果（HTML/JSON/客户版共用这一份事实源）。"""
    generated_at: str
    as_of: str
    sources: list[str]
    period: dict[str, str]
    tickets: list[Ticket]
    issues: list[Issue]
    sla_results: list[SlaResult]
    clusters: list[DuplicateCluster]
    monthly: list[dict[str, Any]]
    kpis: dict[str, Any]
    top_actions: list[dict[str, Any]]
    config_summary: dict[str, Any]
    row_problems: list[dict[str, Any]]
    # 非远程/取消/通知/未闭环等不进入客户发布口径的工单留痕（内部）
    exclusions: list[dict[str, Any]] = dataclasses.field(default_factory=list)
    # 远程可判定工单的内部参考统计（含超时单）
    published: dict[str, Any] = dataclasses.field(default_factory=dict)
    published_monthly: list[dict[str, Any]] = dataclasses.field(default_factory=list)
    # 客户版实际使用的月度视图（随 customer_scope 口径变化）
    customer_summary: dict[str, Any] = dataclasses.field(default_factory=dict)
    customer_monthly: list[dict[str, Any]] = dataclasses.field(default_factory=list)
    # 人工复核三层：优先处理 / 清洗与缺失确认 / 字段加工核对
    review_layers: list[dict[str, Any]] = dataclasses.field(default_factory=list)
    # 事实型服务要点（内部含证据单号，客户版投影时去除）
    narrative: list[dict[str, Any]] = dataclasses.field(default_factory=list)
    customer_narrative: list[dict[str, Any]] = dataclasses.field(default_factory=list)
    # 报告元信息：服务月、报告出具月（次月）、日历 profile 等
    report_meta: dict[str, Any] = dataclasses.field(default_factory=dict)
    # 输入文件指纹（sha256 前 12 位），保证报告可回溯到具体数据批次
    fingerprints: list[dict[str, str]] = dataclasses.field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "as_of": self.as_of,
            "sources": self.sources,
            "period": self.period,
            "kpis": self.kpis,
            "monthly": self.monthly,
            "published": self.published,
            "published_monthly": self.published_monthly,
            "customer_summary": self.customer_summary,
            "customer_monthly": self.customer_monthly,
            "exclusions": self.exclusions,
            "review_layers": self.review_layers,
            "narrative": self.narrative,
            "customer_narrative": self.customer_narrative,
            "report_meta": self.report_meta,
            "fingerprints": self.fingerprints,
            "issues": [i.to_dict() for i in sorted(
                self.issues, key=lambda x: (SEVERITY_ORDER.get(x.severity, 9), x.ticket_id))],
            "sla_results": [s.to_dict() for s in self.sla_results],
            "duplicate_clusters": [c.to_dict() for c in self.clusters],
            "top_actions": self.top_actions,
            "row_problems": self.row_problems,
            "config_summary": self.config_summary,
            "ticket_count": len(self.tickets),
        }
