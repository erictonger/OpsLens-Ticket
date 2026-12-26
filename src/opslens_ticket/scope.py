"""统计范围分类与客户发布口径投影。

把工单分为五类，分类规则全部来自 contracts.yaml 的 scope 段（可按平台调整）：

- notice   话题通知/自动消息：不是服务工单，不评价时效；
- cancelled 取消单：零工时的取消/重复建档不参与服务统计；
- onsite   现场施工/上门服务：不进入"远程运维"客户发布口径，但内部仍要查
           未闭环与超目标；
- open     未闭环结转：无解决/关闭时间，留在内部在途台账；
- remote   远程运维（默认，字段缺失时按此假设并在字段核对层提示）。

分类只打标签与留痕，不删除任何工单；客户版仅投影发布口径，内部版全量保留。
"""
from __future__ import annotations

from typing import Any

from .models import Ticket

SCOPE_LABELS = {
    "remote": "远程运维",
    "onsite": "现场服务",
    "cancelled": "已取消",
    "notice": "话题通知",
    "open": "未闭环结转",
}

# 客户发布口径接受的范围（补录单仍算远程，仅首响不适用）
PUBLISHED_SCOPES = {"remote"}


def _contains_any(text: str, keywords: list[str]) -> bool:
    low = (text or "").lower()
    return any(str(k).lower() in low for k in keywords if k)


def is_agent_entry(request_source: str, scope_config: dict[str, Any]) -> bool:
    keywords = scope_config.get("agent_entry_keywords", [])
    return _contains_any(request_source, keywords)


def classify_scopes(tickets: list[Ticket], scope_config: dict[str, Any]) -> None:
    """原地写入 ticket.scope_status / exclude_reason / fr_applicable。"""
    notice_kw = scope_config.get("notice_keywords", [])
    cancelled_kw = scope_config.get("cancelled_keywords", [])
    onsite_prefixes = scope_config.get("onsite_team_prefixes", [])
    onsite_kw = scope_config.get("onsite_keywords", [])

    for t in tickets:
        text_blob = " ".join([t.category, t.subject, t.description])
        team = (t.team or "").strip()
        delivery = (t.delivery_type or "").strip()
        agent_entry = is_agent_entry(t.request_source, scope_config)

        # 1) 话题通知/自动消息
        if _contains_any(text_blob, notice_kw):
            t.scope_status = "notice"
            t.exclude_reason = "话题通知/自动消息，非服务工单"
            t.fr_applicable = False
            continue

        # 2) 取消单（零工时取消通常是重复建档/误建）
        if _contains_any(t.status, cancelled_kw):
            t.scope_status = "cancelled"
            if t.effort_minutes and t.effort_minutes > 0:
                t.exclude_reason = "已取消且有处理工时，需人工确认"
            else:
                t.exclude_reason = "已取消且零工时（疑似重复建档/误建）"
            t.fr_applicable = False
            continue

        # 3) 现场施工/上门（处理组前缀优先，其次服务方式/分类关键词）
        onsite_by_team = any(team.lower().startswith(str(p).lower()) for p in onsite_prefixes if p)
        onsite_by_field = _contains_any(delivery + " " + t.category, onsite_kw)
        if onsite_by_team or onsite_by_field:
            t.scope_status = "onsite"
            t.exclude_reason = "现场施工/上门服务，不计入远程运维发布口径"
            t.fr_applicable = not agent_entry
            continue

        # 4) 未闭环结转（无解决/关闭时间）
        if t.resolved_at is None and t.closed_at is None:
            t.scope_status = "open"
            t.exclude_reason = "未闭环工单，结转在途台账"
            t.fr_applicable = not agent_entry
            continue

        # 5) 远程已闭环（默认）
        t.scope_status = "remote"
        if not delivery:
            t.exclude_reason = "未标注服务方式，默认按远程运维口径计入（需字段核对）"
        else:
            t.exclude_reason = ""

        # 补录/代理录入：首响不适用
        t.fr_applicable = not agent_entry


def scope_label(code: str) -> str:
    return SCOPE_LABELS.get(code, code or "待确认")
