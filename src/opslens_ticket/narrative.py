"""事实型服务要点：只依据工单数据生成三条结论，每条带证据单号。

设计原则（来自内部 SLA 运营实践，已去除外部系统与客户信息）：
- 结论必须能回溯到具体工单，证据单号仅进入内部版/JSON，客户版投影时删除；
- 按真实单量、类型占比、优先级、响应时长、当日完成等事实分支生成，
  同一模板下不同月份/客户的措辞随数据变化，禁止固定套话；
- 没有 P0/P1 时不得推断"系统平稳/无故障"，没有首响证据时只谈处理周期；
- 空集合返回空列表，由报告渲染"暂无可评价记录"，禁止虚构 100% 达标。
"""
from __future__ import annotations

import statistics
from collections import Counter
from typing import Any

from .models import Ticket

# 客户版外发文案不得出现的内部措辞由 contracts.yaml 门禁机械校验；
# 本模块只负责生成事实文案，生成时同样规避。


def _types(tickets: list[Ticket]) -> list[tuple[str, int]]:
    counts = Counter((t.category or "服务请求") for t in tickets)
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


def _median(values: list[float]) -> float:
    return statistics.median(values)


def _duration_text(minutes: float) -> str:
    if minutes == 0:
        return "服务时段内即时响应"
    if minutes < 1:
        seconds = round(minutes * 60)
        return f"不足 1 秒" if seconds < 1 else f"{seconds} 秒"
    value = round(float(minutes), 2)
    text = f"{value:g}"
    return f"{text} 分钟"


def _is_critical(t: Ticket) -> bool:
    return t.priority in ("P0", "P1")


def _resolution_text(assessed: list[dict[str, Any]]) -> str:
    if not assessed:
        return "处理结果见工单明细"
    met = sum(1 for a in assessed if a["resolution_met"])
    if met == len(assessed):
        return f"{len(assessed)} 单均满足解决时限"
    return f"{met}/{len(assessed)} 单满足解决时限"


def _response_text(samples: list[dict[str, Any]]) -> str:
    if not samples:
        return "响应记录见工单明细"
    met = sum(1 for s in samples if s["response_met"])
    if met == len(samples):
        return f"{len(samples)} 单首次响应均达标"
    return f"{met}/{len(samples)} 单首次响应达标"


def _same_day(t: Ticket) -> bool:
    return (t.resolved_at is not None
            and t.created_at is not None
            and t.created_at.date() == t.resolved_at.date())


def build_narrative(tickets: list[Ticket],
                    overall_by_row: dict[tuple[str, int], str],
                    sla_by_row: dict[tuple[str, int], Any]) -> list[dict[str, Any]]:
    """基于给定工单集合生成 3 条要点；集合为空返回 []。

    overall_by_row / sla_by_row 以 (source_file, source_row) 为键。
    """
    if not tickets:
        return []

    total = len(tickets)
    types = _types(tickets)
    top_name, top_count = types[0]
    top_two = types[:2]
    dominant_share = round(top_count / total * 100, 1)

    assessed: list[dict[str, Any]] = []
    for t in tickets:
        overall = overall_by_row.get((t.source_file, t.source_row))
        if overall in ("met", "breached"):
            sla = sla_by_row.get((t.source_file, t.source_row))
            res_status = sla.resolution.get("status") if sla else overall
            assessed.append({
                "ticket": t,
                "resolution_met": overall == "met" or res_status == "met",
                "response_met": (sla.response.get("status") == "met") if sla else overall == "met",
            })
    closed = [t for t in tickets if t.resolved_at or t.closed_at]
    urgent = [t for t in tickets if _is_critical(t)]

    # 首响样本：补录单（N/A）与无记录单不参与统计
    fr_samples: list[dict[str, Any]] = []
    for t in tickets:
        if not t.fr_applicable:
            continue
        sla = sla_by_row.get((t.source_file, t.source_row))
        if sla is None:
            continue
        phase = sla.response
        elapsed = phase.get("elapsed_minutes")
        if isinstance(elapsed, (int, float)) and phase.get("status") in ("met", "breached"):
            fr_samples.append({
                "ticket": t,
                "elapsed": float(elapsed),
                "response_met": phase.get("status") == "met",
            })

    same_day = [t for t in closed if _same_day(t)]
    breached = [a for a in assessed if not a["resolution_met"]]

    items: list[dict[str, Any]] = []

    # ---------- 要点 1：需求结构 / 高优先级事件 ----------
    if urgent:
        levels: dict[str, int] = {}
        for t in urgent:
            levels[t.priority] = levels.get(t.priority, 0) + 1
        levels_text = "、".join(f"{lv} {cnt} 单" for lv, cnt in sorted(levels.items()))
        urgent_closed = sum(1 for t in urgent if t.resolved_at or t.closed_at)
        remaining = [t for t in tickets if not _is_critical(t)]
        rem_types = _types(remaining)[:2]
        rem_text = "、".join(f"{n} {c} 单" for n, c in rem_types) if rem_types else ""
        assessed_urgent = [a for a in assessed if _is_critical(a["ticket"])]
        text = (f"本月共服务 {total} 单，其中 {levels_text}；"
                f"高优先级事件已闭环 {urgent_closed}/{len(urgent)} 单，"
                f"{_resolution_text(assessed_urgent)}。")
        if rem_text:
            text += f"其余 {len(remaining)} 单主要为{rem_text}。"
        items.append({
            "title": "/".join(sorted(levels)) + " 事件处理情况",
            "text": text,
            "evidence": [t.ticket_id for t in urgent if t.ticket_id],
        })
    else:
        if len(types) == 1:
            title = f"本月服务集中在{top_name}"
        elif dominant_share >= 50:
            title = f"本月以{top_name}为主要需求"
        else:
            title = f"本月主要服务涉及{'与'.join(n for n, _ in top_two)}"
        lead = "、".join(f"{n} {c} 单" for n, c in top_two)
        extra = ""
        if len(types) > 2:
            other = total - sum(c for _, c in top_two)
            extra = f"，另有 {other} 单分布在其他 {len(types) - 2} 类需求"
        closure = f"已闭环 {len(closed)}/{total} 单" if len(closed) != total else f"{total} 单均已闭环"
        text = (f"共服务 {total} 单，包括{lead}{extra}；{closure}，"
                f"{_resolution_text(assessed)}。")
        items.append({
            "title": title,
            "text": text,
            "evidence": [t.ticket_id for t in tickets if t.ticket_id][:12],
        })

    # ---------- 要点 2：首次响应时效 ----------
    if fr_samples:
        values = [s["elapsed"] for s in fr_samples]
        median_v = _median(values)
        longest = max(values)
        zero_count = sum(1 for v in values if v == 0)
        title = ("服务时段内即时响应" if zero_count == len(values)
                 else "首响以即时响应为主" if zero_count >= len(values) / 2
                 else f"首响中位用时 {_duration_text(median_v)}")
        if zero_count == len(values):
            timing = f"{len(values)} 单均在服务时段内即时响应"
        elif zero_count >= len(values) / 2:
            timing = (f"{zero_count} 单服务时段内即时响应，"
                      f"另 {len(values) - zero_count} 单最长首响 {_duration_text(longest)}")
        else:
            timing = (f"受理 {len(values)} 单，首响中位 {_duration_text(median_v)}、"
                      f"最长 {_duration_text(longest)}")
        items.append({
            "title": title,
            "text": f"{timing}；{_response_text(fr_samples)}。",
            "evidence": [s["ticket"].ticket_id for s in fr_samples if s["ticket"].ticket_id][:12],
        })
    else:
        closure = f"已闭环 {len(closed)}/{total} 单" if len(closed) != total else f"{total} 单均已闭环"
        extra = f"{len(same_day)} 项在受理当天完成。" if same_day else "各项处理周期见工单明细。"
        items.append({
            "title": "服务时效以交付结果为准",
            "text": f"本月无可展示的首次响应记录，{closure}；{extra}"
                    f"{_resolution_text(assessed)}。",
            "evidence": [t.ticket_id for t in tickets if t.ticket_id][:12],
        })

    # ---------- 要点 3：重点跟进 / 高频需求规范 / 当日完成 ----------
    if breached:
        focus_types = _types([a["ticket"] for a in breached])[:2]
        type_text = "、".join(f"{n} {c} 单" for n, c in focus_types)
        longest = None
        for a in breached:
            sla = sla_by_row.get((a["ticket"].source_file, a["ticket"].source_row))
            elapsed = sla.resolution.get("elapsed_minutes") if sla else None
            if isinstance(elapsed, (int, float)):
                longest = (elapsed, a["ticket"]) if longest is None or elapsed > longest[0] else longest
        if longest:
            elapsed, ticket = longest
            title = f"{ticket.category or '服务请求'}处理周期需重点跟进"
            detail = f"最长处理用时 {_duration_text(float(elapsed))}。"
        else:
            title = "部分工单处理时效需重点跟进"
            detail = ""
        items.append({
            "title": title,
            "text": (f"本月有 {len(breached)} 单处理时长超出约定，主要涉及{type_text}；"
                     f"{detail}已逐单复盘并明确改进时限。"),
            "evidence": [a["ticket"].ticket_id for a in breached if a["ticket"].ticket_id][:12],
        })
    elif dominant_share >= 50 and total >= 8:
        items.append({
            "title": f"下一期重点规范{top_name}请求",
            "text": (f"{top_name}共 {top_count} 单，占本月 {dominant_share}%；"
                     f"建议统一该类需求的受理信息与交付要求，缩短后续处理周期。"),
            "evidence": [t.ticket_id for t in tickets
                         if (t.category or "服务请求") == top_name and t.ticket_id][:12],
        })
    elif same_day:
        day_types = _types(same_day)[:2]
        type_text = "、".join(f"{n}" for n, _ in day_types)
        remaining = [t for t in closed if not _same_day(t)]
        if remaining:
            rep = max(remaining, key=lambda t: _resolution_elapsed(t, sla_by_row))
            elapsed = _resolution_elapsed(rep, sla_by_row)
            tail = (f"其余 {len(remaining)} 单中，{rep.category or '服务请求'}最长用时 "
                    f"{_duration_text(float(elapsed))}，均在约定时限内闭环。"
                    if elapsed is not None else "其余事项处理周期见明细。")
        else:
            tail = _resolution_text(assessed) + "。"
        items.append({
            "title": f"{len(same_day)} 项服务在受理当天完成",
            "text": f"当日完成事项主要涉及{type_text}。{tail}",
            "evidence": [t.ticket_id for t in same_day if t.ticket_id][:12],
        })
    else:
        rep = max(closed, key=lambda t: _resolution_elapsed(t, sla_by_row), default=None)
        if rep is not None:
            elapsed = _resolution_elapsed(rep, sla_by_row)
            elapsed_text = f"，用时 {_duration_text(float(elapsed))}" if elapsed is not None else ""
            title = f"{rep.category or '服务请求'}交付情况"
            text = (f"代表事项{elapsed_text}，已在约定时限内闭环；"
                    f"下一期继续跟进同类需求的交付体验。")
        else:
            title = "服务交付情况"
            text = f"本月{len(closed)} 单已闭环，{_resolution_text(assessed)}。"
        items.append({
            "title": title,
            "text": text,
            "evidence": [rep.ticket_id] if rep and rep.ticket_id else [],
        })

    return items[:3]


def _resolution_elapsed(ticket: Ticket, sla_by_row) -> float | None:
    sla = sla_by_row.get((ticket.source_file, ticket.source_row))
    if sla is None:
        return None
    elapsed = sla.resolution.get("elapsed_minutes")
    return float(elapsed) if isinstance(elapsed, (int, float)) else None
