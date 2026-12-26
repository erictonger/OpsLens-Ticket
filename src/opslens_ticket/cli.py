"""OpsLens-Ticket 命令行：audit / verify。

示例：
  opslens-ticket audit --input demo/tickets-*.csv --owners demo/owners.csv --out reports/demo
  opslens-ticket audit --demo --audience both --fail-on high
  opslens-ticket audit --input demo-service7x12/tickets-*.csv \\
      --calendar-profile service-7x12 --customer-scope met_remote_only
  opslens-ticket verify --demo
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

from . import __version__
from .audit import run_audit
from .config import default_contracts_path, load_contracts
from .report import write_outputs
from .verify import format_checks, run_checks


def _demo_dir() -> Path | None:
    candidates = [
        Path.cwd() / "demo",
        Path(__file__).resolve().parents[2] / "demo",
    ]
    for p in candidates:
        if p.is_dir() and list(p.glob("tickets-*.csv")):
            return p
    return None


def _parse_as_of(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    text = value.strip()
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise SystemExit(f"--as-of 格式无法识别：{value}（示例：2026-12-01）")


def _add_audit_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--input", nargs="+", help="CSV/JSON 路径，支持 glob，如 demo/tickets-*.csv")
    parser.add_argument("--demo", action="store_true", help="使用仓库内置合成 demo 数据")
    parser.add_argument("--owners", help="责任人名册 CSV（含 owner 列）")
    parser.add_argument("--contracts", help="自定义数据契约 YAML")
    parser.add_argument("--sla", help="自定义 SLA 策略 YAML")
    parser.add_argument("--as-of", help="评估基准时间，默认当前时间（如 2026-12-01）")
    parser.add_argument("--calendar-profile", default=None,
                        help="服务日历 profile（默认取 SLA 配置 default_profile；内置 workday-9-18 / service-7x12）")
    parser.add_argument("--customer-scope", choices=["all_assessed", "met_remote_only"],
                        default="all_assessed",
                        help="客户版统计口径：all_assessed=全部可判定工单（默认）；"
                             "met_remote_only=仅远程已闭环工单")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="opslens-ticket",
        description="工单导出数据质量审计与 SLA 重算（OpsLens 系列）",
    )
    parser.add_argument("--version", action="version", version=f"opslens-ticket {__version__}")
    sub = parser.add_subparsers(dest="command")

    audit = sub.add_parser("audit", help="对工单导出文件执行审计")
    _add_audit_arguments(audit)
    audit.add_argument("--out", default="reports", help="报告输出目录（默认 reports/）")
    audit.add_argument("--audience", choices=["internal", "customer", "both"],
                       default="both", help="输出受众（默认 both）")
    audit.add_argument("--fail-on", choices=["none", "critical", "high"], default="none",
                       help="CI 门禁：命中对应级别问题时以非零码退出")

    verify = sub.add_parser("verify", help="交付前交叉校验：数字一致性 + 客户版外发门禁")
    _add_audit_arguments(verify)
    verify.add_argument("--out", help="可选：同时输出报告到该目录")
    return parser


def _resolve_inputs(args: argparse.Namespace) -> tuple[list[str], str | None]:
    if args.demo:
        demo = _demo_dir()
        if demo is None:
            raise SystemExit("未找到内置 demo 数据，请在克隆目录运行，或用 --input 指定文件")
        files = sorted(str(p) for p in demo.glob("tickets-*.csv"))
        owners = str(demo / "owners.csv") if (demo / "owners.csv").exists() else None
        return files, owners
    if not args.input:
        raise SystemExit("请用 --input 指定工单文件，或使用 --demo")
    return args.input, args.owners


def _run(args: argparse.Namespace):
    inputs, default_owners = _resolve_inputs(args)
    owners = args.owners or default_owners
    as_of = _parse_as_of(args.as_of)
    return run_audit(
        inputs,
        contracts_path=args.contracts,
        sla_path=args.sla,
        owners_path=owners,
        as_of=as_of,
        calendar_profile=args.calendar_profile,
        customer_scope=args.customer_scope,
    )


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command not in ("audit", "verify"):
        parser.print_help()
        return 0

    result = _run(args)

    if args.command == "verify":
        contracts = load_contracts(args.contracts or default_contracts_path())
        checks = run_checks(result, contracts)
        print(format_checks(checks))
        if args.out:
            write_outputs(result, args.out, audience="both")
            print(f"\n报告已写入：{Path(args.out).resolve()}")
        return 1 if any(not c.ok for c in checks) else 0

    written = write_outputs(result, args.out, audience=args.audience)
    k = result.kpis
    pub = result.published or {}

    print(f"\n✓ 审计完成，报告已写入：{Path(args.out).resolve()}")
    print(f"  日历口径 {result.config_summary.get('calendar_profile')}｜"
          f"客户发布口径 {result.config_summary.get('customer_scope')}")
    print(f"  工单 {k['ticket_total']}｜数据质量问题单 {k['dq_ticket_count']}"
          f"（{k['dq_issue_count']} 条）｜真实 SLA 违约单 {k['breach_ticket_count']}"
          f"｜口径不一致 {k['mismatch_count']}｜重复簇 {k['cluster_count']}"
          f"（跨月复发 {k['recurring_cluster_count']}）")
    rate = f"{k['compliance_rate'] * 100:.1f}%" if k["compliance_rate"] is not None else "—"
    print(f"  全量达标率 {rate}（达标 {k['met']} / 已判定闭环 {k['met'] + k['breached']}；"
          f"在途 {k['pending']}，不可判定 {k['unjudgeable']}，不评价 {k.get('excluded', 0)}）")
    if pub.get("total"):
        pr = f"{pub['compliance_rate'] * 100:.1f}%" if pub.get("compliance_rate") is not None else "—"
        print(f"  客户发布口径 {pr}（{pub['met']}/{pub['total']} 远程已闭环）；"
              f"排除/结转留痕 {len(result.exclusions)} 单")
    elif result.exclusions:
        print(f"  客户发布口径暂无可评价工单；排除/结转留痕 {len(result.exclusions)} 单")
    if k["critical_count"]:
        print(f"  ⚠ 紧急 {k['critical_count']} 条、高严重度 {k['high_count']} 条，"
              f"请优先处理报告第一节的今日动作清单")
    for p in written:
        print(f"  - {p.name}")

    if args.fail_on == "critical" and k["critical_count"] > 0:
        return 2
    if args.fail_on == "high" and (k["critical_count"] > 0 or k["high_count"] > 0):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
