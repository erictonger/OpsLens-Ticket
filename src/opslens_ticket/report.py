"""HTML / JSON 报告渲染。

内部版：单号、规则、归因、责任人、证据位置、口径附录全量保留。
客户版：只呈现服务结果、达标结论与改进措施；剔除单号、责任人、规则编码、
内部字段名、文件路径与数据加工口径。两个版本的数字都来自同一个 AuditResult。
"""
from __future__ import annotations

import html
import json
from collections import Counter
from pathlib import Path
from typing import Any

from .models import AuditResult, ATTRIBUTION_LABELS, SEVERITY_ORDER
from .scope import scope_label

SEV_LABEL = {"critical": "紧急", "high": "高", "medium": "中", "low": "低"}
SEV_COLOR = {
    "critical": ("#B91C1C", "#FDECEC"),
    "high": ("#B45309", "#FDF3E2"),
    "medium": ("#1D4ED8", "#EAF1FF"),
    "low": ("#475569", "#EEF2F7"),
}
SLA_LABEL = {
    "met": "达标", "breached": "违约", "pending": "在途",
    "invalid": "无法判定", "unverifiable": "无法判定",
    "excluded": "不评价", "not_applicable": "不适用",
}

CSS = """
:root{--ink:#0F172A;--sub:#475569;--line:#E2E8F0;--bg:#F1F5F9;--brand:#1D4ED8;
--ok:#15803D;--warn:#B45309;--bad:#B91C1C;}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
 font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;
 font-size:14px;line-height:1.65;}
.wrap{max-width:1180px;margin:0 auto;padding:0 28px 64px;}
header.hero{background:linear-gradient(135deg,#0F172A 0%,#1E3A8A 100%);color:#fff;padding:34px 0 30px;margin-bottom:26px;}
header.hero .wrap{padding-bottom:0;}
header.hero h1{margin:0 0 8px;font-size:26px;letter-spacing:.5px;}
header.hero .meta{color:#C7D2FE;font-size:13px;display:flex;flex-wrap:wrap;gap:6px 22px;}
header.customer{background:linear-gradient(135deg,#14532D 0%,#15803D 100%);}
header.customer .meta{color:#DCFCE7;}
h2{font-size:18px;margin:34px 0 14px;padding-left:11px;border-left:4px solid var(--brand);}
h3{font-size:15px;margin:20px 0 10px;}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:14px;}
.card{background:#fff;border:1px solid var(--line);border-radius:12px;padding:18px 18px 16px;}
.card .num{font-size:28px;font-weight:700;line-height:1.2;}
.card .num small{font-size:14px;font-weight:500;color:var(--sub);}
.card .label{color:var(--sub);font-size:13px;margin-top:4px;}
.card.alert .num{color:var(--bad);} .card.warn .num{color:var(--warn);}
.card.ok .num{color:var(--ok);}
.panel{background:#fff;border:1px solid var(--line);border-radius:12px;padding:20px 22px;margin-bottom:18px;}
.risk{border-left:4px solid var(--bad);background:#FEF2F2;border-radius:0 12px 12px 0;padding:16px 20px;margin-bottom:14px;}
.risk h3{margin:0 0 8px;color:var(--bad);}
table{border-collapse:collapse;width:100%;font-size:13px;}
th,td{padding:9px 11px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top;}
th{background:#F8FAFC;color:var(--sub);font-weight:600;white-space:nowrap;position:sticky;top:0;}
tbody tr:hover{background:#F8FAFC;}
.table-scroll{overflow-x:auto;border:1px solid var(--line);border-radius:12px;background:#fff;}
.badge{display:inline-block;padding:1px 9px;border-radius:999px;font-size:12px;font-weight:600;white-space:nowrap;}
.bar-row{display:grid;grid-template-columns:minmax(240px,340px) 1fr 42px;gap:12px;align-items:center;margin:7px 0;}
.bar-track{background:#E2E8F0;border-radius:999px;height:14px;overflow:hidden;}
.bar-fill{height:100%;background:var(--brand);border-radius:999px;}
.bar-fill.bad{background:#DC2626;} .bar-fill.ok{background:#16A34A;}
.muted{color:var(--sub);font-size:12.5px;}
.tag{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;background:#F1F5F9;padding:1px 7px;border-radius:6px;color:#334155;white-space:nowrap;}
.nowrap{white-space:nowrap;}
ul.actions{margin:8px 0 0;padding-left:0;list-style:none;}
ul.actions li{padding:9px 0;border-bottom:1px dashed var(--line);}
ul.actions li:last-child{border-bottom:none;}
.kpi-note{font-size:12.5px;color:var(--sub);margin-top:10px;}
.delta-up{color:var(--ok);font-weight:600;} .delta-down{color:var(--bad);font-weight:600;}
.footer{margin-top:40px;color:var(--sub);font-size:12px;text-align:center;}
.narrative-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px;}
.fact{background:#fff;border:1px solid var(--line);border-top:3px solid var(--brand);border-radius:10px;padding:16px 18px;}
.fact h4{margin:0 0 8px;font-size:14.5px;}
.fact p{margin:0;font-size:13px;color:#334155;}
.fact .evidence{margin-top:10px;font-size:12px;color:var(--sub);word-break:break-all;}
.layer{border:1px solid var(--line);border-radius:12px;background:#fff;margin-bottom:14px;overflow:hidden;}
.layer header{padding:13px 18px;font-weight:600;background:#F8FAFC;border-bottom:1px solid var(--line);display:flex;justify-content:space-between;gap:12px;}
.layer .layer-desc{padding:10px 18px 0;color:var(--sub);font-size:12.5px;margin:0;}
.layer ul{margin:8px 0;padding:0 18px 14px 38px;}
.layer li{padding:5px 0;font-size:13px;}
.scope-badge{display:inline-block;padding:1px 8px;border-radius:999px;font-size:12px;background:#EEF2F7;color:#334155;white-space:nowrap;}
.empty-state{text-align:center;padding:44px 20px;color:var(--sub);}
.empty-state .big{font-size:18px;color:var(--ink);font-weight:600;margin-bottom:8px;}
.customer-hero-conclusion{font-size:17px;margin-top:6px;color:#ECFDF5;}
header.customer .delta-up{color:#BBF7D0;}
header.customer .delta-down{color:#FECACA;}
@media (max-width:560px){
  .wrap{padding:0 16px 48px;}
  header.hero{padding:26px 0 22px;}
  header.hero h1{font-size:21px;}
  header.hero .meta{gap:4px 14px;font-size:12.5px;}
  .customer-hero-conclusion{font-size:15px;line-height:1.7;}
  h2{font-size:16.5px;margin:28px 0 12px;}
  .cards{grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;}
  .card{padding:14px 12px;}
  .card .num{font-size:23px;}
  .panel{padding:15px 14px;}
  .narrative-grid{grid-template-columns:1fr;}
  .bar-row{grid-template-columns:76px minmax(0,1fr) 46px;gap:8px;margin:9px 0;}
  .layer header{flex-wrap:wrap;gap:4px;}
  .layer ul{padding-left:26px;}
  th,td{padding:8px 9px;}
}
@media print{body{background:#fff;} .panel,.card,.table-scroll{break-inside:avoid;} header.hero{-webkit-print-color-adjust:exact;print-color-adjust:exact;}}
"""


def _e(v: Any) -> str:
    return html.escape("" if v is None else str(v))


def _pct(v: float | None) -> str:
    return "—" if v is None else f"{v * 100:.1f}%"


def _delta(v: float | None, good_up: bool = True, customer: bool = False) -> str:
    if v is None:
        # 客户版不暴露 pp 等内部缩写，也不显示空横杠
        return '<span class="muted">暂无可比月份</span>' if customer else "—"
    cls = "delta-up" if (v >= 0) == good_up else "delta-down"
    if customer:
        if v == 0:
            text = "持平"
        elif v > 0:
            text = f"提升 {abs(v):.1f} 个百分点"
        else:
            text = f"下降 {abs(v):.1f} 个百分点"
        return f'<span class="{cls}">{text}</span>'
    arrow = "▲" if v > 0 else ("▼" if v < 0 else "持平")
    return f'<span class="{cls}">{arrow} {abs(v):.1f}pp</span>'


# ------------------------------------------------------------------ JSON

def render_json(result: AuditResult) -> str:
    return json.dumps(result.to_dict(), ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- 内部版

def _kpi_cards(kpis: dict[str, Any]) -> str:
    cards = [
        ("", kpis["ticket_total"], "工单总数"),
        ("warn", f'{kpis["dq_ticket_count"]}<small> / {kpis["ticket_total"]}</small>',
         "存在数据质量问题的工单"),
        ("alert", kpis["breach_ticket_count"], "真实 SLA 违约工单"),
        ("warn", kpis["mismatch_count"], "系统与重算口径不一致"),
        ("", f'{kpis["met"]}<small> / {kpis["met"] + kpis["breached"]}</small>',
         "营业窗口达标（已判定闭环）"),
        ("alert" if kpis["recurring_cluster_count"] else "",
         kpis["recurring_cluster_count"], "跨月复发的重复诉求簇"),
    ]
    html_cards = "".join(
        f'<div class="card {cls}"><div class="num">{num}</div>'
        f'<div class="label">{label}</div></div>'
        for cls, num, label in cards
    )
    rate = _pct(kpis.get("compliance_rate"))
    excluded = kpis.get("excluded", 0)
    return f'<div class="cards">{html_cards}</div>' \
           f'<p class="kpi-note">全量达标率口径：{rate} = 已闭环且时间链可判定工单中首响与解决均达标占比；' \
           f'在途 {kpis["pending"]} 单不计入分母，时间链损坏无法判定 {kpis["unjudgeable"]} 单不参与 SLA 结论，' \
           f'取消/通知类 {excluded} 单不评价并在下方留痕。</p>'


def _top_actions(result: AuditResult) -> str:
    if not result.top_actions:
        return '<div class="panel">未发现需要人工跟进的问题。</div>'
    rows = []
    for a in result.top_actions:
        color, bg = SEV_COLOR.get(a["severity"], ("#475569", "#EEF2F7"))
        samples = "、".join(a["samples"]) if a["samples"] else "—"
        rows.append(f"""
        <li>
          <span class="badge" style="color:{color};background:{bg}">{SEV_LABEL.get(a['severity'], a['severity'])}</span>
          <strong>{_e(a['title'])}</strong>
          <span class="tag">{_e(a['rule_id'])}</span>
          <span class="muted">×{a['count']}（归因：{_e(a['attribution_label'])}）</span>
          <div>{_e(a['action'])}</div>
          <div class="muted">样例单号：{_e(samples)}</div>
        </li>""")
    return f'<div class="risk"><h3>风险识别与今日下一步（按严重度与频次排序）</h3><ul class="actions">{"".join(rows)}</ul></div>'


def _issues_table(result: AuditResult) -> str:
    issues = sorted(result.issues, key=lambda i: (SEVERITY_ORDER.get(i.severity, 9), i.rule_id, i.ticket_id))
    if not issues:
        return '<div class="panel">无审计问题。</div>'
    trs = []
    for i in issues:
        color, bg = SEV_COLOR.get(i.severity, ("#475569", "#EEF2F7"))
        trs.append(f"""<tr>
          <td><span class="badge" style="color:{color};background:{bg}">{SEV_LABEL.get(i.severity, i.severity)}</span></td>
          <td class="tag">{_e(i.ticket_id or '—')}</td>
          <td>{_e(i.customer or '—')}</td>
          <td>{_e(i.category)}<div class="muted">{_e(i.message)}</div></td>
          <td>{_e(ATTRIBUTION_LABELS.get(i.attribution, i.attribution))}</td>
          <td>{_e(i.owner or '—')}</td>
          <td>{_e(i.suggested_action)}</td>
          <td class="muted nowrap">{_e(i.source_file)}:{i.source_row or '—'}</td>
        </tr>""")
    return f"""<div class="table-scroll"><table>
      <thead><tr><th>级别</th><th>单号</th><th>客户</th><th>问题与证据</th><th>归因</th>
      <th>责任人</th><th>建议动作</th><th>位置</th></tr></thead>
      <tbody>{''.join(trs)}</tbody></table></div>"""


def _sla_table(result: AuditResult) -> str:
    trs = []
    for t, sla in zip(result.tickets, result.sla_results):
        def cell(phase):
            st = phase.get("status", "unverifiable")
            elapsed = phase.get("elapsed_minutes")
            target = phase.get("target_minutes")
            label = SLA_LABEL.get(st, st)
            if elapsed is not None:
                clock = "连续" if phase.get("clock") == "continuous" else "服务窗口"
                detail = f"{elapsed}/{target} 分钟（{clock}）"
            elif st == "breached" and phase.get("reason"):
                detail = phase["reason"]
            elif st in ("excluded", "not_applicable"):
                detail = phase.get("reason") or label
            elif target is not None:
                detail = f"目标 {target} 分钟"
            else:
                detail = phase.get("reason") or "无可用 SLA 目标"
            return f"{label}<div class='muted'>{detail}</div>"
        sys_status = t.system_sla_status or "未记录"
        mapped = f"{t.priority}→{sla.mapped_priority}" if sla.mapped_priority and \
            sla.mapped_priority != t.priority else t.priority
        scope = scope_label(t.scope_status) if t.scope_status else "未分类"
        trs.append(f"""<tr>
          <td class="tag">{_e(t.ticket_id or '—')}</td>
          <td>{_e(mapped)}</td><td>{_e(t.customer or '—')}</td>
          <td><span class="scope-badge">{_e(scope)}</span></td>
          <td>{cell(sla.response)}</td><td>{cell(sla.resolution)}</td>
          <td>{_e(sys_status)}</td>
        </tr>""")
    return f"""<div class="table-scroll"><table>
      <thead><tr><th>单号</th><th>优先级(映射)</th><th>客户</th><th>统计范围</th>
      <th>首响</th><th>解决</th><th>系统记录</th></tr></thead>
      <tbody>{''.join(trs)}</tbody></table></div>"""


def _exclusions_panel(result: AuditResult) -> str:
    """排除/结转留痕：内部全量可见，禁止静默剔除。"""
    if not result.exclusions:
        return '<div class="panel">全部工单均计入远程运维发布口径，无排除或结转记录。</div>'
    rows = []
    for ex in result.exclusions:
        rows.append(f"""<tr>
          <td class="tag">{_e(ex['ticket_id'])}</td>
          <td>{_e(ex['month'])}</td>
          <td><span class="scope-badge">{_e(ex['scope_label'])}</span></td>
          <td>{_e(ex['reason'])}</td>
          <td>{_e(ex['priority'])}</td>
          <td>{_e(ex['team'])}</td>
          <td>{_e(ex['owner'])}</td>
        </tr>""")
    pub = result.customer_summary or {}
    scope_mode = result.config_summary.get("customer_scope", "all_assessed")
    if scope_mode == "met_remote_only":
        pub_text = (f"客户发布口径：{pub.get('total', 0)} 单远程闭环服务均达标"
                    if pub.get("total") else "客户发布口径：暂无已达标远程闭环工单")
    else:
        pub_text = (f"客户发布口径：{pub.get('met', 0)}/{pub.get('total', 0)} 达标"
                    if pub.get("total") else "客户发布口径：暂无已闭环可判定工单")
    if scope_mode == "met_remote_only":
        note = ("以下工单不进入客户发布口径但内部全量留痕；现场单与未闭环单仍需跟进闭环/"
                "超目标情况，超时单对外沟通时须主动明示，不得静默剔除。")
    else:
        note = ("当前客户版采用全部可判定工单口径，下表为范围分类留痕（现场/未闭环等仍在全量统计中）；"
                "改用 --customer-scope met_remote_only 后，仅远程已达标闭环单进入客户数字，"
                "其余工单在此留痕并需内部明示。")
    return f"""<p class="kpi-note">{_e(pub_text)}；{_e(note)}</p>
    <div class="table-scroll"><table>
      <thead><tr><th>单号</th><th>月份</th><th>范围</th><th>原因</th>
      <th>优先级</th><th>处理组</th><th>责任人</th></tr></thead>
      <tbody>{''.join(rows)}</tbody></table></div>"""


def _review_layers(result: AuditResult) -> str:
    blocks = []
    for layer in result.review_layers:
        items = layer.get("items", [])[:60]
        if items:
            lis = "".join(
                f"<li><span class='tag'>{_e(it.get('rule_id', ''))}</span> "
                f"{_e(it.get('ticket_id', ''))} — {_e(it.get('detail', ''))}</li>"
                for it in items)
        else:
            lis = "<li>无待处理项。</li>"
        blocks.append(f"""<div class="layer">
          <header><span>{_e(layer['title'])}</span><span>{layer.get('count', 0)} 项</span></header>
          <p class="layer-desc">{_e(layer.get('desc', ''))}</p>
          <ul>{lis}</ul></div>""")
    return "".join(blocks)


def _narrative_panel(result: AuditResult, customer: bool = False) -> str:
    items = result.customer_narrative if customer else result.narrative
    if not items:
        return '<div class="empty-state"><div class="big">暂无可评价记录</div>本月没有可用于生成服务要点的工单。</div>'
    cards = []
    for idx, item in enumerate(items, start=1):
        evidence = ""
        if not customer and item.get("evidence"):
            evidence = f"<div class='evidence'>证据单号：{_e('、'.join(item['evidence']))}</div>"
        cards.append(f"""<div class="fact">
          <h4>{idx}. {_e(item['title'])}</h4>
          <p>{_e(item['text'])}</p>{evidence}</div>""")
    return f'<div class="narrative-grid">{"".join(cards)}</div>'


def _rule_distribution(result: AuditResult) -> str:
    counter = Counter(i.rule_id for i in result.issues)
    if not counter:
        return "<p class='muted'>无命中规则。</p>"
    total = sum(counter.values())
    order = sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))
    rows = []
    for rule_id, count in order:
        pct_width = count / total * 100
        title = next((i.category for i in result.issues if i.rule_id == rule_id), rule_id)
        rows.append(f"""<div class="bar-row">
          <div><span class="tag">{_e(rule_id)}</span> {_e(title)}</div>
          <div class="bar-track"><div class="bar-fill" style="width:{pct_width:.1f}%"></div></div>
          <div>{count}</div></div>""")
    return "".join(rows)


def _monthly_table(result: AuditResult, customer: bool = False,
                  rows_data: list[dict[str, Any]] | None = None) -> str:
    rows_source = rows_data if rows_data is not None else result.monthly
    if not rows_source:
        return "<p class='muted'>无可归属月份的工单。</p>"
    head = ["月份", "工单量", "达标率", "环比", "超时率"] if customer else \
           ["月份", "工单量", "达标率", "环比", "违约率"]
    if not customer:
        head += ["数据质量问题率", "重复诉求单"]
    rows = []
    for m in rows_source:
        rate = m.get("compliance_rate")
        rate_cls = "ok" if rate is not None and rate >= 0.9 else ("bad" if rate is not None and rate < 0.8 else "")
        cells = [
            m["month"], str(m["total"]),
            f'<span class="{rate_cls}">{_pct(rate)}</span>',
            _delta(m.get("delta_compliance"), customer=customer),
            _pct(m.get("breach_rate")),
        ]
        if not customer:
            cells += [_pct(m.get("dq_rate")), str(m.get("dup_tickets", 0))]
        tds = "".join(f"<td>{c}</td>" for c in cells)
        rows.append(f"<tr>{tds}</tr>")
    return f"""<div class="table-scroll"><table><thead><tr>{''.join(f'<th>{h}</th>' for h in head)}</tr></thead>
    <tbody>{''.join(rows)}</tbody></table></div>"""


def _trend_bars(result: AuditResult, rows_data: list[dict[str, Any]] | None = None) -> str:
    rows_source = rows_data if rows_data is not None else result.monthly
    rows = []
    for m in rows_source:
        rate = m.get("compliance_rate") or 0
        cls = "ok" if rate >= 0.9 else ("bad" if rate < 0.8 else "")
        rows.append(f"""<div class="bar-row" style="grid-template-columns:80px 1fr 60px">
          <div>{_e(m['month'])}</div>
          <div class="bar-track"><div class="bar-fill {cls}" style="width:{rate*100:.1f}%"></div></div>
          <div>{_pct(m.get('compliance_rate'))}</div></div>""")
    return "".join(rows)


def _clusters(result: AuditResult) -> str:
    if not result.clusters:
        return "<p class='muted'>未发现相似度达标的重复诉求簇。</p>"
    rows = []
    for c in result.clusters:
        if c.recurring:
            flag = "<span class='badge' style='color:#B91C1C;background:#FDECEC'>跨月复发·高置信</span>"
        elif c.cross_month:
            flag = "<span class='badge' style='color:#B45309;background:#FDF3E2'>跨月相似·待确认</span>"
        else:
            flag = "<span class='badge' style='color:#475569;background:#EEF2F7'>同月重复</span>"
        rows.append(f"""<tr>
          <td>{_e(c.cluster_id)}</td><td>{_e(c.customer or '—')}</td>
          <td>{_e(c.subject)}</td><td>{_e('、'.join(c.member_ids))}</td>
          <td>{c.similarity:.2f}</td><td>{_e('、'.join(c.months))}</td><td>{flag}</td>
        </tr>""")
    return f"""<div class="table-scroll"><table>
      <thead><tr><th>簇</th><th>客户</th><th>代表诉求</th><th>成员单号</th><th>相似度</th><th>出现月份</th><th>性质</th></tr></thead>
      <tbody>{''.join(rows)}</tbody></table></div>"""


def _method_appendix(result: AuditResult) -> str:
    cfg = result.config_summary
    policies = cfg.get("policies", {})
    pol_text = "；".join(
        f"{p} 首响 {v.get('first_response_minutes')} 分钟 / 解决 {v.get('resolution_minutes')} 分钟"
        f"（{'连续时钟' if v.get('clock') == 'continuous' else '服务窗口'}）"
        for p, v in policies.items())
    pmap = cfg.get("priority_map", {})
    pmap_text = "；".join(f"{k}→{v}" for k, v in pmap.items()) if pmap else "恒等映射"
    fp_text = "；".join(f"{f['file']} {f['sha256_12']}" for f in result.fingerprints) or "—"
    meta = result.report_meta or {}
    return f"""
    <div class="panel">
      <h3>口径与方法（内部）</h3>
      <ul>
        <li>契约版本 {_e(cfg.get('contract_version'))}；SLA 版本 {_e(cfg.get('sla_version'))}；
            日历 profile：{_e(cfg.get('calendar_profile'))}；
            时区 {_e(cfg.get('timezone'))}；服务窗口：{_e(cfg.get('window_text'))}；
            节假日 {cfg.get('holiday_count')} 天，调休上班 {cfg.get('extra_workday_count')} 天。</li>
        <li>平台优先级映射：{_e(pmap_text)}。</li>
        <li>SLA 目标：{_e(pol_text)}。</li>
        <li>服务窗口时钟自动跳过非营业时段与节假日；continuous 优先级按 7×24 自然分钟计时；
            paused_minutes 仅从服务窗口耗时中扣除。</li>
        <li>范围分类：通知/取消/现场/未闭环/远程五类；取消单与通知不参与时效评价，
            现场单与未闭环单内部留痕并继续跟进；补录单首响不适用。</li>
        <li>客户发布口径：{_e(cfg.get('customer_scope'))}（all_assessed=全部可判定工单；
            met_remote_only=仅远程已闭环工单）。</li>
        <li>系统 SLA 状态来自导出列 system_sla_status，与重算结论不一致时标记
            SLA-RECALC-MISMATCH，需先对齐口径再考核。</li>
        <li>报告出具月：{_e(meta.get('report_month', ''))}（服务月 {_e(meta.get('service_month', ''))} 的次月）。</li>
        <li>数据源：{_e('、'.join(result.sources) or '—')}；评估基准：{_e(result.as_of)}；
            文件指纹：{_e(fp_text)}。</li>
      </ul>
    </div>"""


def render_internal(result: AuditResult) -> str:
    period = f"{result.period.get('start')} ~ {result.period.get('end')}"
    cfg = result.config_summary
    meta = result.report_meta or {}
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>工单数据质量与 SLA 审计报告（内部版）</title>
<style>{CSS}</style></head>
<body>
<header class="hero"><div class="wrap">
  <h1>工单数据质量与 SLA 审计报告 · 内部版</h1>
  <div class="meta">
    <span>服务区间：{_e(period)}</span>
    <span>报告出具月：{_e(meta.get('report_month', '—'))}</span>
    <span>日历口径：{_e(cfg.get('calendar_profile', '—'))}</span>
    <span>评估基准：{_e(result.as_of)}</span>
    <span>生成时间：{_e(result.generated_at)}</span>
    <span>数据源：{_e('、'.join(result.sources) or '—')}</span>
  </div>
</div></header>
<div class="wrap">
  {_kpi_cards(result.kpis)}
  <h2>一、风险识别与今日下一步</h2>
  {_top_actions(result)}
  <h2>二、人工复核分层</h2>
  {_review_layers(result)}
  <h2>三、统计范围与排除/结转留痕</h2>
  {_exclusions_panel(result)}
  <h2>四、需人工关注工单清单</h2>
  {_issues_table(result)}
  <h2>五、SLA 重算明细</h2>
  {_sla_table(result)}
  <h2>六、规则命中分布</h2>
  <div class="panel">{_rule_distribution(result)}</div>
  <h2>七、跨月趋势（全量口径）</h2>
  <div class="panel">{_trend_bars(result)}</div>
  {_monthly_table(result)}
  <h2>八、重复诉求与跨月复发主题</h2>
  {_clusters(result)}
  <h2>九、服务要点（内部证据版）</h2>
  {_narrative_panel(result, customer=False)}
  {_method_appendix(result)}
  <div class="footer">OpsLens-Ticket · 本报告含内部字段与归因，仅限内部使用</div>
</div></body></html>"""


# ---------------------------------------------------------------- 客户版

def _headline(rate: float | None) -> str:
    """外发结论必须随达标率分级，不能所有客户/月份套用同一句“平稳”。"""
    if rate is None:
        return "本月服务数据尚不完整，达标结论将在数据核验后同步。"
    if rate >= 0.9:
        return "整体服务运行平稳，我们将持续保持响应时效与问题闭环质量。"
    if rate >= 0.8:
        return "本月服务指标存在波动，部分工单未达约定时效，我们已启动针对性改进。"
    return "本月达标情况未达预期，我们已对超时工单逐单复盘并落实改进措施。"


def _customer_months(result: AuditResult) -> tuple[list[dict[str, Any]], str]:
    """客户版数据必须来自 audit 统一构建的 customer_monthly（单一事实源）。"""
    scope = result.config_summary.get("customer_scope", "all_assessed")
    if scope == "met_remote_only":
        return result.customer_monthly, "本月已达标远程闭环运维服务工单"
    return result.customer_monthly or result.monthly, "本月时间链完整的已闭环工单"


def _customer_conclusion(result: AuditResult) -> dict[str, str]:
    """客户版数字全部取所选口径最新月份；跨月复发主题取全区间簇统计。"""
    months, _scope_note = _customer_months(result)
    current = months[-1] if months else {}
    rate = current.get("compliance_rate")
    delta = current.get("delta_compliance")
    return {
        "rate": _pct(rate),
        "month": current.get("month", ""),
        "delta": _delta(delta, customer=True),
        "headline": _headline(rate),
        "month_total": str(current.get("total", 0)),
        "month_breached": str(current.get("breached", 0)),
        "recurring": str(result.kpis.get("recurring_cluster_count", 0)),
        "empty": not months or current.get("total", 0) == 0,
    }


def render_customer(result: AuditResult) -> str:
    c = _customer_conclusion(result)
    months, scope_note = _customer_months(result)
    period = f"{result.period.get('start')} ~ {result.period.get('end')}"
    month_breached = int(c["month_breached"])
    empty = c["empty"]
    meta = result.report_meta or {}

    if empty:
        hero = (f'<div class="customer-hero-conclusion">本月暂无可评价的{_e(scope_note)}，'
                f"达标结论将在服务记录确认后同步。</div>")
        cards = f"""
        <div class="cards">
          <div class="card"><div class="num">—</div><div class="label">{_e(c['month'] or meta.get('service_month', ''))} 达标率</div></div>
          <div class="card"><div class="num">0</div><div class="label">{_e(c['month'] or meta.get('service_month', ''))} 可评价工单</div></div>
        </div>
        <div class="empty-state"><div class="big">本月暂无可评价记录</div>
        <p>未检索到符合统计范围的已闭环服务工单；我们不会以 0 分母虚构达标结论。</p></div>"""
        trend = '<div class="panel empty-state">暂无可展示的月度趋势。</div>'
        table = '<div class="panel empty-state">本月暂无明细数据。</div>'
        narrative = _narrative_panel(result, customer=True)
    else:
        measures = []
        if month_breached:
            measures.append("针对部分响应或处理时长超出约定的工单，我们已建立超时复盘机制，明确改进责任与完成时限并跟进闭环。")
        if int(c["recurring"]):
            measures.append("对跨月重复出现的同类问题开展根因治理，并将处置方案沉淀为知识库，减少后续重复发生。")
        if not measures:
            measures.append("本月服务整体平稳，我们将持续保持响应时效与问题闭环质量。")
        measures.append("下月将继续跟踪重点问题的闭环效果，并在月度沟通中同步改进进展。")
        measures_html = "".join(f"<li>{_e(m)}</li>" for m in measures)
        hero = (f'<div class="customer-hero-conclusion">本月服务 SLA 达标率 <strong>{c["rate"]}</strong>'
                f"（环比 {c['delta']}）。{_e(c['headline'])}</div>")
        cards = f"""
        <div class="cards">
          <div class="card ok"><div class="num">{c['rate']}</div><div class="label">{_e(c['month'])} SLA 达标率</div></div>
          <div class="card"><div class="num">{c['month_total']}</div><div class="label">{_e(c['month'])} 服务工单量</div></div>
          <div class="card {'alert' if month_breached else 'ok'}"><div class="num">{c['month_breached']}</div><div class="label">本月超时工单</div></div>
          <div class="card warn"><div class="num">{c['recurring']}</div><div class="label">跨月复发问题（持续治理）</div></div>
        </div>"""
        trend = f'<div class="panel">{_trend_bars(result, months)}</div>'
        table = _monthly_table(result, customer=True, rows_data=months)
        narrative = _narrative_panel(result, customer=True)

    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>服务运营月度简报</title>
<style>{CSS}</style></head>
<body>
<header class="hero customer"><div class="wrap">
  <h1>服务运营月度简报</h1>
  <div class="meta">
    <span>服务区间：{_e(period)}</span>
    <span>统计范围：{_e(scope_note)}</span>
    <span>出具月份：{_e(meta.get('report_month', ''))}</span>
  </div>
  {hero}
</div></header>
<div class="wrap">
  {cards}
  <h2>本月服务要点</h2>
  {narrative}
  <h2>服务趋势</h2>
  {trend}
  {table}
  <h2>本月改进措施</h2>
  <div class="panel"><ul class="actions">{measures_html if not empty else '<li>服务记录确认后将同步本月改进措施。</li>'}</ul></div>
  <div class="footer">本简报仅呈现服务结果与改进举措，具体服务明细可通过双方约定的服务沟通渠道了解。</div>
</div></body></html>"""


# ---------------------------------------------------------------- 输出

def write_outputs(result: AuditResult, out_dir: str | Path,
                  audience: str = "both") -> list[Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    (out / "audit.json").write_text(render_json(result), encoding="utf-8")
    written.append(out / "audit.json")
    if audience in ("internal", "both"):
        (out / "report-internal.html").write_text(render_internal(result), encoding="utf-8")
        written.append(out / "report-internal.html")
    if audience in ("customer", "both"):
        (out / "report-customer.html").write_text(render_customer(result), encoding="utf-8")
        written.append(out / "report-customer.html")
    return written
