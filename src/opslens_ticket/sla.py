"""SLA 重算：按服务时钟计算首响/解决耗时，并与系统记录口径对比。

时钟类型由 policies.<level>.clock 决定：
- window（默认）：服务窗口营业分钟，自动跳过非营业时段；
- continuous：7×24 自然分钟（P0/P1 应急工单）。

平台优先级可经 profile.priority_map 映射到内部 SLA 等级；
未配置映射时按原优先级查找（兼容旧配置与既有测试）。
补录/代理录入单的首次响应不适用，不产生"超期未响应"结论。
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from .calendar import BusinessCalendar
from .models import SlaResult, Ticket
from .scope import is_agent_entry


def _judge_phase(ticket: Ticket, calendar: BusinessCalendar, target: int,
                 start: dt.datetime, endpoint: dt.datetime | None,
                 paused: float, continuous: bool) -> dict[str, Any]:
    """计算单个阶段（首响/解决）的耗时与状态。"""
    if endpoint is not None and endpoint < start:
        return {
            "elapsed_minutes": None,
            "target_minutes": target,
            "status": "invalid",
            "reason": "时间顺序倒置，无法计算",
        }
    if endpoint is not None:
        elapsed = calendar.elapsed_minutes(start, endpoint, paused, continuous)
        status = "breached" if elapsed is not None and elapsed > target else "met"
        return {
            "elapsed_minutes": elapsed,
            "target_minutes": target,
            "clock": "continuous" if continuous else "window",
            "status": status,
            "endpoint": endpoint.strftime("%Y-%m-%d %H:%M"),
        }
    # 无终点：按 as_of 与截止时刻比较
    return {
        "elapsed_minutes": None,
        "target_minutes": target,
        "clock": "continuous" if continuous else "window",
        "status": "pending",
        "reason": "尚未记录终点时间，按评估基准判断是否已超期",
    }


def excluded_result(ticket: Ticket, reason: str) -> SlaResult:
    """取消/通知等不参与 SLA 评价的工单：显式 excluded，不产生达标/违约结论。"""
    phase = {"status": "excluded", "reason": reason}
    return SlaResult(ticket.ticket_id, ticket.priority, phase, phase,
                     judged=False, mapped_priority="")


def evaluate_ticket(ticket: Ticket, policies: dict[str, Any],
                    calendar: BusinessCalendar, as_of: dt.datetime,
                    *, priority_map: dict[str, str] | None = None,
                    scope_config: dict[str, Any] | None = None) -> SlaResult:
    scope_config = scope_config or {}
    # 优先级映射（未配置映射时恒等）；映射缺失不套用默认目标，避免假达标
    effective_priority = ticket.priority
    if priority_map:
        effective_priority = priority_map.get(ticket.priority, "")
    policy = policies.get(effective_priority) if effective_priority else None
    if policy is None:
        return SlaResult(ticket.ticket_id, ticket.priority,
                         {"status": "unverifiable",
                          "reason": f"优先级 {ticket.priority or '缺失'} 无对应 SLA 目标"},
                         {"status": "unverifiable",
                          "reason": f"优先级 {ticket.priority or '缺失'} 无对应 SLA 目标"},
                         judged=False, mapped_priority=effective_priority)
    fr_target = int(policy.get("first_response_minutes", 120))
    res_target = int(policy.get("resolution_minutes", 1440))
    fr_continuous = policy.get("first_response_clock", policy.get("clock", "window")) == "continuous"
    res_continuous = policy.get("resolution_clock", policy.get("clock", "window")) == "continuous"

    created = ticket.created_at
    if created is None:
        return SlaResult(ticket.ticket_id, ticket.priority,
                         {"status": "unverifiable", "target_minutes": fr_target},
                         {"status": "unverifiable", "target_minutes": res_target},
                         judged=False, mapped_priority=effective_priority)

    # 时间倒置（已由契约规则报出）时不做 SLA 判定，避免假结论
    if ticket.first_response_at and ticket.first_response_at < created:
        return SlaResult(ticket.ticket_id, ticket.priority,
                         {"status": "invalid", "target_minutes": fr_target},
                         {"status": "invalid", "target_minutes": res_target},
                         judged=False, mapped_priority=effective_priority)
    if ticket.resolved_at and ticket.closed_at and ticket.resolved_at > ticket.closed_at:
        return SlaResult(ticket.ticket_id, ticket.priority,
                         {"status": "invalid", "target_minutes": fr_target},
                         {"status": "invalid", "target_minutes": res_target},
                         judged=False, mapped_priority=effective_priority)

    paused = ticket.paused_minutes or 0.0
    agent_entry = is_agent_entry(ticket.request_source, scope_config)

    # ---- 首响（补录单不适用）----
    if agent_entry:
        response = {
            "status": "not_applicable",
            "target_minutes": fr_target,
            "reason": "补录/代理录入单，首次响应不适用",
        }
    elif ticket.first_response_at is not None:
        response = _judge_phase(ticket, calendar, fr_target, created,
                                ticket.first_response_at, paused, fr_continuous)
    else:
        deadline = calendar.deadline_for(created, fr_target, fr_continuous)
        terminal = ticket.closed_at or ticket.resolved_at
        if terminal is not None and terminal >= deadline:
            response = {"elapsed_minutes": None, "target_minutes": fr_target,
                        "status": "breached", "reason": "已闭环但无首次响应记录",
                        "deadline": deadline.strftime("%Y-%m-%d %H:%M"),
                        "clock": "continuous" if fr_continuous else "window"}
        elif as_of >= deadline:
            response = {"elapsed_minutes": None, "target_minutes": fr_target,
                        "status": "breached", "reason": "评估基准时已超首响目标仍未响应",
                        "deadline": deadline.strftime("%Y-%m-%d %H:%M"),
                        "clock": "continuous" if fr_continuous else "window"}
        else:
            response = {"elapsed_minutes": None, "target_minutes": fr_target,
                        "status": "pending",
                        "deadline": deadline.strftime("%Y-%m-%d %H:%M"),
                        "clock": "continuous" if fr_continuous else "window"}

    # ---- 解决（resolved_at 优先，closed_at 兜底）----
    resolution_endpoint = ticket.resolved_at or ticket.closed_at
    if resolution_endpoint is not None:
        resolution = _judge_phase(ticket, calendar, res_target, created,
                                  resolution_endpoint, paused, res_continuous)
    else:
        deadline = calendar.deadline_for(created, res_target, res_continuous)
        if as_of >= deadline:
            resolution = {"elapsed_minutes": None, "target_minutes": res_target,
                          "status": "breached", "reason": "评估基准时已超解决目标仍未闭环",
                          "deadline": deadline.strftime("%Y-%m-%d %H:%M"),
                          "clock": "continuous" if res_continuous else "window"}
        else:
            resolution = {"elapsed_minutes": None, "target_minutes": res_target,
                          "status": "pending",
                          "deadline": deadline.strftime("%Y-%m-%d %H:%M"),
                          "clock": "continuous" if res_continuous else "window"}

    judged = response["status"] != "invalid" and resolution["status"] != "invalid"
    return SlaResult(ticket.ticket_id, ticket.priority, response, resolution, judged,
                     mapped_priority=effective_priority)
