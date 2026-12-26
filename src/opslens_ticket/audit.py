"""审计主流程：加载 -> 范围分类 -> 契约校验 -> SLA 重算 -> 口径对比 -> 聚类 -> 跨月聚合。

AuditResult 是 HTML 报告、JSON 与客户版的唯一事实源，保证各产物数字一致。
全量口径（内部）与客户发布口径（published）在这里一次性算清，报告层只投影。
"""
from __future__ import annotations

import datetime as dt
import hashlib
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

from .calendar import BusinessCalendar, add_month, next_month_label
from .config import (default_contracts_path, default_sla_path, load_contracts,
                     load_sla, resolve_profile)
from .contracts import load_owners, validate_contracts
from .duplicates import find_clusters
from .issues import RULES, fill_template, make_issue
from .loader import load_inputs
from .models import AuditResult, Issue, SEVERITY_ORDER, Ticket
from .narrative import build_narrative
from .scope import PUBLISHED_SCOPES, classify_scopes, scope_label
from .sla import evaluate_ticket, excluded_result

# 不参与 SLA 评价与发布口径的范围（仅内部留痕）
EXCLUDED_SCOPE_STATUSES = {"cancelled", "notice"}


def _now_str() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _overall_status(sla) -> str:
    raw = [sla.response.get("status"), sla.resolution.get("status")]
    if raw and all(s == "excluded" for s in raw):
        return "excluded"
    # 补录单首响不适用、取消/通知单整体排除，均不参与达标判定
    statuses = [s for s in raw if s not in ("not_applicable", "excluded")]
    if "breached" in statuses:
        return "breached"
    if statuses and all(s == "met" for s in statuses):
        return "met"
    if "pending" in statuses:
        return "pending"
    if "invalid" in statuses:
        return "invalid"
    return "unverifiable"


def run_audit(inputs: list[str | Path],
              contracts_path: str | Path | None = None,
              sla_path: str | Path | None = None,
              owners_path: str | Path | None = None,
              as_of: dt.datetime | None = None,
              calendar_profile: str | None = None,
              customer_scope: str = "all_assessed") -> AuditResult:
    if customer_scope not in ("all_assessed", "met_remote_only"):
        raise ValueError("customer_scope 仅支持 all_assessed / met_remote_only")

    contracts = load_contracts(contracts_path or default_contracts_path())
    sla_config = load_sla(sla_path or default_sla_path())
    owners = load_owners(owners_path)

    profile_name, cal_config, policies, priority_map = resolve_profile(
        sla_config, calendar_profile)

    loaded = load_inputs(inputs, contracts)
    tickets = loaded.tickets
    as_of = as_of or dt.datetime.now()
    calendar = BusinessCalendar(cal_config)

    scope_config = contracts.get("scope", {})
    classify_scopes(tickets, scope_config)

    issues: list[Issue] = []

    # 1) 行结构问题 -> DQ-ROW（无单号上下文，定位到文件/行）
    for rp in loaded.row_problems:
        issues.append(make_issue(
            "DQ-ROW", None,
            message=rp["reason"], evidence=f"{rp['file']}:{rp['row']}",
            source_file=rp["file"], source_row=rp["row"]))

    # 2) 时间解析失败 -> DQ-PARSE，尽量关联到具体工单
    ticket_index = {(t.source_file, t.source_row): t for t in tickets}
    for pp in loaded.parse_problems:
        t = ticket_index.get((pp.source_file, pp.source_row))
        issues.append(make_issue(
            "DQ-PARSE", t, field=pp.field,
            message=f"{pp.field} 值 '{pp.raw_value}' 无法解析为时间",
            evidence=f"{pp.source_file}:{pp.source_row}",
            ticket_id=pp.ticket_id or None))

    # 3) 数据契约校验
    issues.extend(validate_contracts(tickets, contracts, owners))

    # 4) SLA 重算（与工单顺序一一对应）
    sla_results = []
    overall_by_row: dict[tuple[str, int], str] = {}
    sla_by_row: dict[tuple[str, int], Any] = {}
    for t in tickets:
        if t.scope_status in EXCLUDED_SCOPE_STATUSES:
            sla = excluded_result(t, t.exclude_reason or scope_label(t.scope_status))
        else:
            sla = evaluate_ticket(
                t, policies, calendar, as_of,
                priority_map=priority_map, scope_config=scope_config)
        sla_results.append(sla)
        sla_by_row[(t.source_file, t.source_row)] = sla
        overall = "excluded" if t.scope_status in EXCLUDED_SCOPE_STATUSES \
            else _overall_status(sla)
        overall_by_row[(t.source_file, t.source_row)] = overall

        # 4a) 真实违约（数据不可信/取消/通知/补录首响 N/A 不判违约）
        if sla.judged and overall != "excluded":
            for phase_name, phase in (("first_response_at", sla.response),
                                      ("resolved_at", sla.resolution)):
                status = phase.get("status")
                if status == "breached":
                    if phase_name == "first_response_at" and \
                            ("无首次响应" in phase.get("reason", "") or
                             "未响应" in phase.get("reason", "")):
                        sev = "critical" if t.priority in ("P0", "P1") else "high"
                        issues.append(make_issue(
                            "SLA-MISSING-RESPONSE", t, field=phase_name,
                            message=f"已超过首响目标 {phase.get('target_minutes')} 分钟"
                                    f"仍无首次响应记录",
                            evidence=f"deadline {phase.get('deadline', '')}",
                            severity=sev))
                    else:
                        elapsed = phase.get("elapsed_minutes")
                        target = phase.get("target_minutes")
                        if elapsed is not None:
                            breach_msg = (f"{phase_name} 实际服务耗时 {elapsed} 分钟，"
                                          f"超过目标 {target} 分钟")
                            evidence = f"endpoint {phase.get('endpoint', '')}"
                        else:
                            # 无终点时间：按评估基准判定已超期，不能编造实际耗时
                            reason = phase.get("reason", "仍无终点时间")
                            breach_msg = (f"{phase_name} 截至评估基准已超过目标 {target} 分钟"
                                          f"（{reason}）")
                            evidence = f"deadline {phase.get('deadline', '')}"
                        issues.append(make_issue(
                            "SLA-BREACH", t, field=phase_name,
                            message=breach_msg, evidence=evidence))

        # 4b) 系统记录口径对比（取消/通知单不参与）
        system_status = (t.system_sla_status or "").lower()
        if system_status in ("met", "breached") and overall in ("met", "breached") \
                and system_status != overall:
            severity = "high" if system_status == "met" else "medium"
            issues.append(make_issue(
                "SLA-RECALC-MISMATCH", t, field="system_sla_status",
                message=f"系统记录为 {system_status}，按服务时钟重算为 {overall}",
                evidence=f"首响 {sla.response.get('status')} / 解决 {sla.resolution.get('status')}",
                severity=severity))

    # 5) 重复诉求聚类
    clusters = find_clusters(tickets, contracts.get("duplicates", {}))
    for cl in clusters:
        primary = next((t for t in tickets if t.ticket_id == cl.member_ids[0]), None)
        issues.append(make_issue(
            "DUP-SIMILAR", primary,
            message=f"疑似重复诉求：{'、'.join(cl.member_ids)}（{cl.customer}，"
                    f"相似度 {cl.similarity}，出现月份 {'、'.join(cl.months)}）",
            evidence=cl.subject[:80],
            severity="high" if cl.recurring else "medium",
            cluster_id=cl.cluster_id))

    # 6) 跨月聚合（全量口径）
    monthly = _monthly(tickets, issues, clusters, overall_by_row)

    # 6b) 远程可判定工单的内部参考统计（含超时单）
    published = _published_summary(tickets, overall_by_row)
    published_monthly = _published_monthly(tickets, overall_by_row)

    # 6c) 客户版实际视图（随发布口径变化）
    customer_monthly, customer_summary = _build_customer_view(
        tickets, monthly, overall_by_row, sla_by_row, customer_scope)

    # 7) KPI（所有数字只在这里算一次）
    kpis = _build_kpis(tickets, sla_results, issues, clusters, as_of)

    # 8) 风险与今日动作（按规则聚合）
    top_actions = _build_top_actions(issues)

    # 9) 排除/结转留痕与人工复核三层
    exclusions = _build_exclusions(tickets, customer_scope, overall_by_row)
    review_layers = _build_review_layers(tickets, issues, exclusions, sla_by_row,
                                         overall_by_row, priority_map)

    # 10) 事实型服务要点（内部全量可评价集合；客户版按发布口径投影）
    actionable = [t for t in tickets if t.scope_status not in EXCLUDED_SCOPE_STATUSES]
    narrative = build_narrative(actionable, overall_by_row, sla_by_row)
    if customer_scope == "met_remote_only":
        # 客户发布口径只投影已达标远程闭环单；超时单在 exclusions 留痕
        customer_population = [t for t in tickets
                               if t.scope_status in PUBLISHED_SCOPES
                               and overall_by_row.get((t.source_file, t.source_row)) == "met"]
    else:
        customer_population = [t for t in actionable
                               if overall_by_row.get((t.source_file, t.source_row))
                               in ("met", "breached")]
    customer_narrative = build_narrative(customer_population, overall_by_row, sla_by_row)

    dates = [t.created_at for t in tickets if t.created_at]
    period = {
        "start": min(dates).strftime("%Y-%m-%d") if dates else "",
        "end": max(dates).strftime("%Y-%m-%d") if dates else "",
        "months": sorted({t.month_key() for t in tickets if t.created_at}),
    }
    service_month = period["months"][-1] if period["months"] else as_of.strftime("%Y-%m")
    report_meta = {
        "service_month": service_month,
        "report_month": next_month_label(service_month),
        "report_month_key": add_month(service_month),
        "calendar_profile": profile_name,
        "customer_scope": customer_scope,
        "generated_at": _now_str(),
    }

    fingerprints = _fingerprints(loaded.source_paths)

    config_summary = {
        "contract_version": contracts.get("version", ""),
        "sla_version": sla_config.get("version", ""),
        "calendar_profile": profile_name,
        "timezone": cal_config.get("timezone", "Asia/Shanghai"),
        "window_text": calendar.window_text,
        "holiday_count": len(cal_config.get("holidays", [])),
        "extra_workday_count": len(cal_config.get("extra_workdays", [])),
        "priority_map": priority_map,
        "policies": policies,
        "customer_scope": customer_scope,
        "owners_loaded": len(owners),
    }

    return AuditResult(
        generated_at=_now_str(),
        as_of=as_of.strftime("%Y-%m-%d %H:%M"),
        sources=sorted({t.source_file for t in tickets if t.source_file}),
        period=period,
        tickets=tickets,
        issues=issues,
        sla_results=sla_results,
        clusters=clusters,
        monthly=monthly,
        kpis=kpis,
        top_actions=top_actions,
        config_summary=config_summary,
        row_problems=loaded.row_problems,
        exclusions=exclusions,
        published=published,
        published_monthly=published_monthly,
        customer_summary=customer_summary,
        customer_monthly=customer_monthly,
        review_layers=review_layers,
        narrative=narrative,
        customer_narrative=customer_narrative,
        report_meta=report_meta,
        fingerprints=fingerprints,
    )


def _fingerprints(paths: list[Path]) -> list[dict[str, str]]:
    out = []
    seen = set()
    for p in paths:
        if p.name in seen:
            continue
        seen.add(p.name)
        try:
            digest = hashlib.sha256(p.read_bytes()).hexdigest()[:12]
        except OSError:
            digest = "unreadable"
        out.append({"file": p.name, "sha256_12": digest})
    return out


def _monthly(tickets, issues, clusters, overall_by_row) -> list[dict[str, Any]]:
    row_to_month = {
        (t.source_file, t.source_row): t.month_key()
        for t in tickets if t.created_at
    }
    month_tickets: dict[str, list[Ticket]] = defaultdict(list)
    for t in tickets:
        if t.created_at:
            month_tickets[t.month_key()].append(t)

    dq_by_month: dict[str, set[tuple[str, int]]] = defaultdict(set)
    for issue in issues:
        if issue.rule_id.startswith("DQ-"):
            mk = row_to_month.get((issue.source_file, issue.source_row))
            if mk:
                dq_by_month[mk].add((issue.source_file, issue.source_row))

    dup_rows: set[tuple[str, int]] = set()
    for cl in clusters:
        member_ids = set(cl.member_ids)
        for t in tickets:
            if t.ticket_id in member_ids and t.customer == cl.customer:
                dup_rows.add((t.source_file, t.source_row))
    dup_by_month: dict[str, set[tuple[str, int]]] = defaultdict(set)
    for key in dup_rows:
        mk = row_to_month.get(key)
        if mk:
            dup_by_month[mk].add(key)

    rows: list[dict[str, Any]] = []
    for mk in sorted(month_tickets):
        group = month_tickets[mk]
        met = breached = pending = unjudgeable = excluded = 0
        for t in group:
            overall = overall_by_row.get((t.source_file, t.source_row), "unverifiable")
            if overall == "met":
                met += 1
            elif overall == "breached":
                breached += 1
            elif overall == "pending":
                pending += 1
            elif overall == "excluded":
                excluded += 1
            else:
                unjudgeable += 1
        judged_closed = met + breached
        total = len(group)
        rows.append({
            "month": mk,
            "total": total,
            "met": met,
            "breached": breached,
            "pending": pending,
            "unjudgeable": unjudgeable,
            "excluded": excluded,
            "compliance_rate": round(met / judged_closed, 4) if judged_closed else None,
            "breach_rate": round(breached / judged_closed, 4) if judged_closed else None,
            "dq_tickets": len(dq_by_month.get(mk, set())),
            "dq_rate": round(len(dq_by_month.get(mk, set())) / total, 4) if total else None,
            "dup_tickets": len(dup_by_month.get(mk, set())),
        })

    # 环比（百分点）
    prev = None
    for row in rows:
        if prev is None:
            row["delta_compliance"] = None
            row["delta_dq_rate"] = None
        else:
            c0, c1 = prev.get("compliance_rate"), row["compliance_rate"]
            row["delta_compliance"] = round((c1 - c0) * 100, 1) if c0 is not None and c1 is not None else None
            d0, d1 = prev.get("dq_rate"), row["dq_rate"]
            row["delta_dq_rate"] = round((d1 - d0) * 100, 1) if d0 is not None and d1 is not None else None
        prev = row
    return rows


def _published_rows(tickets, overall_by_row) -> list[tuple[str, Ticket, str]]:
    out = []
    for t in tickets:
        if t.scope_status not in PUBLISHED_SCOPES:
            continue
        overall = overall_by_row.get((t.source_file, t.source_row))
        if overall in ("met", "breached"):
            out.append((t.month_key(), t, overall))
    return out


def _published_summary(tickets, overall_by_row) -> dict[str, Any]:
    rows = _published_rows(tickets, overall_by_row)
    met = sum(1 for _, _, o in rows if o == "met")
    breached = sum(1 for _, _, o in rows if o == "breached")
    total = met + breached
    return {
        "total": total,
        "met": met,
        "breached": breached,
        "compliance_rate": round(met / total, 4) if total else None,
    }


def _published_monthly(tickets, overall_by_row) -> list[dict[str, Any]]:
    rows = _published_rows(tickets, overall_by_row)
    grouped: dict[str, list[str]] = defaultdict(list)
    for mk, _, overall in rows:
        grouped[mk].append(overall)
    result = []
    prev_rate = None
    for mk in sorted(grouped):
        statuses = grouped[mk]
        met = statuses.count("met")
        breached = statuses.count("breached")
        total = met + breached
        rate = round(met / total, 4) if total else None
        delta = None
        if prev_rate is not None and rate is not None:
            delta = round((rate - prev_rate) * 100, 1)
        result.append({
            "month": mk,
            "total": total,
            "met": met,
            "breached": breached,
            "compliance_rate": rate,
            "delta_compliance": delta,
        })
        prev_rate = rate
    return result


def _build_exclusions(tickets: list[Ticket], customer_scope: str,
                      overall_by_row: dict[tuple[str, int], str]) -> list[dict[str, Any]]:
    out = []
    for t in tickets:
        scope = t.scope_status
        reason = t.exclude_reason or "未标注范围，需人工确认"
        # met_remote_only 口径下，远程但未达标/未闭环/不可判定的单不进入客户版数字，
        # 内部必须全量留痕，不得静默消失
        if scope in PUBLISHED_SCOPES and customer_scope == "met_remote_only":
            overall = overall_by_row.get((t.source_file, t.source_row))
            if overall == "met":
                continue
            scope = "unpublished"
            if overall == "breached":
                reason = "远程工单未达时效目标，不进入客户发布口径（须内部明示并跟进）"
            elif overall == "pending":
                reason = "远程工单尚未闭环，不进入客户发布口径，闭环后复核"
            elif overall == "invalid":
                reason = "远程工单时间字段非法，不进入客户发布口径，退回数据核对"
            else:
                reason = "远程工单存在无法核验字段，不进入客户发布口径，需补证后复核"
        elif scope in PUBLISHED_SCOPES:
            continue
        out.append({
            "ticket_id": t.ticket_id or "—",
            "month": t.month_key() if t.created_at else "unknown",
            "scope": scope,
            "scope_label": scope_label(scope) if scope != "unpublished" else "客户版未发布",
            "reason": reason,
            "priority": t.priority or "—",
            "team": t.team or "—",
            "owner": t.owner or "—",
            "status": t.status or "—",
            "created_at": t.created_at.strftime("%Y-%m-%d %H:%M") if t.created_at else "—",
        })
    order = {"unpublished": 0, "onsite": 1, "open": 2, "cancelled": 3, "notice": 4, "": 5}
    out.sort(key=lambda x: (order.get(x["scope"], 9), x["ticket_id"]))
    return out


def _build_customer_view(tickets, monthly, overall_by_row, sla_by_row,
                         customer_scope):
    """客户版月度视图与汇总。all_assessed 沿用全量可判定口径；
    met_remote_only 仅投影远程已达标闭环单（无单月份不出行，不虚构 0/0）。"""
    if customer_scope == "all_assessed":
        total = sum(m["met"] + m["breached"] for m in monthly)
        met = sum(m["met"] for m in monthly)
        breached = sum(m["breached"] for m in monthly)
        summary = {
            "total": total, "met": met, "breached": breached,
            "compliance_rate": round(met / total, 4) if total else None,
        }
        return monthly, summary

    grouped: dict[str, list[Ticket]] = defaultdict(list)
    for t in tickets:
        if t.scope_status in PUBLISHED_SCOPES and \
                overall_by_row.get((t.source_file, t.source_row)) == "met":
            grouped[t.month_key()].append(t)
    months = []
    prev_rate = None
    for mk in sorted(grouped):
        group = grouped[mk]
        count = len(group)
        rate = 1.0 if count else None
        delta = round((rate - prev_rate) * 100, 1) if prev_rate is not None and rate is not None else None
        first = []
        res = []
        for t in group:
            sla = sla_by_row[(t.source_file, t.source_row)]
            fr_elapsed = sla.response.get("elapsed_minutes")
            res_elapsed = sla.resolution.get("elapsed_minutes")
            if fr_elapsed is not None:
                first.append(fr_elapsed)
            if res_elapsed is not None:
                res.append(res_elapsed)
        months.append({
            "month": mk, "total": count, "met": count, "breached": 0,
            "breach_rate": 0.0,
            "first_response_median_minutes": round(statistics.median(first)) if first else None,
            "resolution_median_minutes": round(statistics.median(res)) if res else None,
            "compliance_rate": rate, "delta_compliance": delta,
        })
        prev_rate = rate
    total = sum(len(group) for group in grouped.values())
    summary = {
        "total": total, "met": total, "breached": 0,
        "compliance_rate": 1.0 if total else None,
    }
    return months, summary


def _build_review_layers(tickets, issues, exclusions, sla_by_row, overall_by_row,
                         priority_map) -> list[dict[str, Any]]:
    """人工复核三层：优先处理 / 清洗与缺失确认 / 字段加工核对。"""
    # L1：真实服务风险与高严重度问题（违约、超期未响应、跨月复发）
    l1_items = []
    for i in issues:
        if i.severity in ("critical", "high"):
            l1_items.append({
                "ticket_id": i.ticket_id or "—",
                "rule_id": i.rule_id,
                "detail": i.message,
            })

    # L2：数据清洗/缺失确认 + 范围留痕（取消、通知、现场、未闭环、补录首响 N/A）
    l2_items = []
    seen = set()
    for i in issues:
        if i.rule_id.startswith("DQ-"):
            key = (i.rule_id, i.ticket_id, i.message)
            if key not in seen:
                seen.add(key)
                l2_items.append({
                    "ticket_id": i.ticket_id or "—",
                    "rule_id": i.rule_id,
                    "detail": i.message,
                })
    for ex in exclusions:
        l2_items.append({
            "ticket_id": ex["ticket_id"],
            "rule_id": "SCOPE-" + ex["scope"].upper(),
            "detail": f"{ex['scope_label']}：{ex['reason']}",
        })
    for t in tickets:
        # 取消/通知类已由 SCOPE-* 条目留痕，这里只补充录/代理录入导致的首响 N/A
        if not t.fr_applicable and t.scope_status not in ("cancelled", "notice"):
            l2_items.append({
                "ticket_id": t.ticket_id or "—",
                "rule_id": "FR-NOT-APPLICABLE",
                "detail": "补录/代理录入单，首次响应不适用，需确认录入时间口径",
            })

    # L3：字段加工与口径核对（系统口径冲突、优先级映射、服务方式缺失）
    l3_items = []
    for i in issues:
        if i.rule_id == "SLA-RECALC-MISMATCH":
            l3_items.append({
                "ticket_id": i.ticket_id or "—",
                "rule_id": i.rule_id,
                "detail": i.message,
            })
    mapped = [t for t in tickets
              if priority_map and t.priority in priority_map
              and priority_map[t.priority] != t.priority]
    if priority_map:
        for t in mapped:
            l3_items.append({
                "ticket_id": t.ticket_id or "—",
                "rule_id": "PRIORITY-MAP",
                "detail": f"平台优先级 {t.priority} 映射为 SLA {priority_map[t.priority]} 后考核",
            })
    unmarked = [t for t in tickets
                if t.scope_status == "remote" and not t.delivery_type]
    for t in unmarked:
        l3_items.append({
            "ticket_id": t.ticket_id or "—",
            "rule_id": "SCOPE-UNMARKED",
            "detail": "未标注服务方式，默认按远程运维计入发布口径，需核对",
        })

    layers = [
        {"key": "priority", "title": "第一层：优先处理（真实超时 / 高严重度）",
         "desc": "当天闭环或升级，逐条核对工单证据。", "items": l1_items},
        {"key": "cleanse", "title": "第二层：清洗与缺失确认（范围、取消、通知、补录）",
         "desc": "不进客户发布口径，但内部留痕；不得静默剔除。", "items": l2_items},
        {"key": "field", "title": "第三层：字段加工核对（口径映射、系统状态、服务方式）",
         "desc": "确认平台字段到 SLA 口径的转换无误后再对外发布。", "items": l3_items},
    ]
    for layer in layers:
        layer["count"] = len(layer["items"])
    return layers


def _build_kpis(tickets, sla_results, issues, clusters, as_of) -> dict[str, Any]:
    total = len(tickets)
    dq_issues = [i for i in issues if i.rule_id.startswith("DQ-")]
    dq_ticket_keys = {(i.source_file, i.source_row) for i in dq_issues}
    breach_issues = [i for i in issues if i.rule_id in ("SLA-BREACH", "SLA-MISSING-RESPONSE")]
    breach_keys = {(i.source_file, i.source_row) for i in breach_issues}

    met = breached = pending = unjudgeable = excluded = 0
    for sla in sla_results:
        overall = _overall_status(sla)
        if overall == "met":
            met += 1
        elif overall == "breached":
            breached += 1
        elif overall == "pending":
            pending += 1
        elif overall == "excluded":
            excluded += 1
        else:
            unjudgeable += 1
    judged_closed = met + breached

    return {
        "ticket_total": total,
        "row_broken": sum(1 for i in issues if i.rule_id == "DQ-ROW"),
        "dq_issue_count": len(dq_issues),
        "dq_ticket_count": len(dq_ticket_keys),
        "data_gap_rate": round(len(dq_ticket_keys) / total, 4) if total else 0,
        "met": met,
        "breached": breached,
        "pending": pending,
        "unjudgeable": unjudgeable,
        "excluded": excluded,
        "compliance_rate": round(met / judged_closed, 4) if judged_closed else None,
        "breach_ticket_count": len(breach_keys),
        "mismatch_count": sum(1 for i in issues if i.rule_id == "SLA-RECALC-MISMATCH"),
        "cluster_count": len(clusters),
        "recurring_cluster_count": sum(1 for c in clusters if c.recurring),
        "dup_ticket_count": sum(len(c.member_ids) for c in clusters),
        "critical_count": sum(1 for i in issues if i.severity == "critical"),
        "high_count": sum(1 for i in issues if i.severity == "high"),
        "medium_count": sum(1 for i in issues if i.severity == "medium"),
        "low_count": sum(1 for i in issues if i.severity == "low"),
        "as_of": as_of.strftime("%Y-%m-%d %H:%M"),
    }


def _build_top_actions(issues: list[Issue]) -> list[dict[str, Any]]:
    groups: dict[str, list[Issue]] = defaultdict(list)
    for issue in issues:
        groups[issue.rule_id].append(issue)

    actions = []
    for rule_id, items in groups.items():
        if rule_id not in RULES:
            continue
        worst = min((SEVERITY_ORDER.get(i.severity, 9) for i in items))
        samples = []
        for i in items:
            if i.ticket_id and i.ticket_id not in samples:
                samples.append(i.ticket_id)
            if len(samples) >= 5:
                break
        spec = RULES[rule_id]
        owners: list[str] = []
        for it in items:
            if it.owner and it.owner not in owners:
                owners.append(it.owner)
        if owners:
            owner_text = "、".join(owners[:3])
            if len(owners) > 3:
                owner_text += f" 等 {len(owners)} 人"
        else:
            owner_text = "值班工程师"
        evidence_text = next((it.evidence for it in items if it.evidence), "见下方明细")
        actions.append({
            "rule_id": rule_id,
            "title": spec["title"],
            "severity": items[0].severity if worst == 0 else
                        min(items, key=lambda x: SEVERITY_ORDER.get(x.severity, 9)).severity,
            "count": len(items),
            "attribution": items[0].attribution,
            "attribution_label": _attribution_label(items[0].attribution),
            "action": fill_template(spec["action"], owner=owner_text,
                                    evidence=evidence_text[:40],
                                    primary=samples[0] if samples else ""),
            "samples": samples,
        })
    actions.sort(key=lambda a: (SEVERITY_ORDER.get(a["severity"], 9), -a["count"]))
    return actions[:8]


def _attribution_label(code: str) -> str:
    from .models import ATTRIBUTION_LABELS
    return ATTRIBUTION_LABELS.get(code, code)
