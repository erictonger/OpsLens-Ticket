"""容错加载：CSV/JSON -> 归一化 Ticket 列表。

设计原则：
- 任何坏行/坏时间都不中断审计，而是产出 row_problems 或解析问题；
- 列名按 contracts.yaml 的 aliases 归一化，兼容中文导出列；
- 兼容 Excel 常见的 utf-8-sig BOM。
"""
from __future__ import annotations

import csv
import datetime as dt
import glob as globmod
import json
from pathlib import Path
from typing import Any

from .models import Ticket

_TIME_FORMATS = [
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%Y/%m/%d %H:%M:%S",
    "%Y/%m/%d %H:%M",
    "%Y/%m/%d",
    "%Y-%m-%d",
]

_TIME_FIELDS = [
    "created_at", "first_response_at", "resolved_at",
    "closed_at", "updated_at",
]


class ParseProblem:
    """时间解析失败的原始记录（由契约校验阶段转成 Issue）。"""
    def __init__(self, ticket_id: str, field: str, raw_value: str,
                 source_file: str, source_row: int):
        self.ticket_id = ticket_id
        self.field = field
        self.raw_value = raw_value
        self.source_file = source_file
        self.source_row = source_row


class LoadResult:
    def __init__(self):
        self.tickets: list[Ticket] = []
        self.row_problems: list[dict[str, Any]] = []
        self.parse_problems: list[ParseProblem] = []
        self.skipped_rows: int = 0
        self.source_paths: list[Path] = []


def parse_datetime(value: str) -> dt.datetime | None:
    text = (value or "").strip()
    if not text:
        return None
    # 兼容 ISO 带时区的情况：截掉时区后缀按本地时间处理
    text = text.replace("T", " ").split("+")[0].strip()
    if len(text) == 10:
        text += " 00:00"
    for fmt in _TIME_FORMATS:
        try:
            return dt.datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _build_alias_map(contracts: dict[str, Any]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for std_field, spec in contracts.get("fields", {}).items():
        aliases = spec.get("aliases", []) if isinstance(spec, dict) else []
        for alias in [std_field, *aliases]:
            mapping[alias.strip().lower()] = std_field
    return mapping


def _read_rows(path: Path) -> tuple[list[str], list[dict[str, str]], list[dict[str, Any]]]:
    """返回表头、行字典、结构问题。"""
    problems: list[dict[str, Any]] = []
    suffix = path.suffix.lower()
    if suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data = data.get("tickets") or data.get("data") or []
        if not isinstance(data, list):
            raise ValueError(f"JSON 应为工单数组：{path}")
        headers = sorted({k for row in data if isinstance(row, dict) for k in row})
        rows = [dict(row) for row in data if isinstance(row, dict)]
        return headers, rows, problems

    # CSV：utf-8-sig 吃掉 BOM
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        try:
            raw_headers = next(reader)
        except StopIteration:
            return [], [], [{"file": path.name, "row": 0, "reason": "文件为空"}]
        headers = [h.strip() for h in raw_headers]
        rows: list[dict[str, str]] = []
        for idx, raw in enumerate(reader, start=2):
            if not any(cell.strip() for cell in raw):
                continue  # 空行跳过，不算问题
            if len(raw) != len(headers):
                problems.append({
                    "file": path.name,
                    "row": idx,
                    "reason": f"字段数 {len(raw)} 与表头 {len(headers)} 不一致，疑似导出截断/逗号未转义",
                })
            padded = raw + [""] * (len(headers) - len(raw))
            rows.append({headers[i]: (padded[i].strip() if i < len(padded) else "")
                         for i in range(len(headers))})
        return headers, rows, problems


def load_inputs(paths: list[str | Path], contracts: dict[str, Any]) -> LoadResult:
    result = LoadResult()
    alias_map = _build_alias_map(contracts)

    for raw_path in paths:
        raw_text = str(raw_path)
        if any(ch in raw_text for ch in "*?["):
            expanded = sorted(globmod.glob(raw_text))
        else:
            expanded = [raw_text]
        for path in (Path(p) for p in expanded):
            if not path.exists() or path.is_dir():
                continue
            result.source_paths.append(path)
            headers, rows, row_problems = _read_rows(path)
            result.row_problems.extend(row_problems)
            col_to_std = {h: alias_map.get(h.lower(), "") for h in headers}
            known_cols = [h for h, std in col_to_std.items() if std]
            if not known_cols:
                result.row_problems.append({
                    "file": path.name, "row": 1,
                    "reason": "未识别到任何标准字段列名，请检查表头或配置 field aliases",
                })
                continue

            for row_idx, row in enumerate(rows, start=2):
                std_values: dict[str, str] = {}
                for col in known_cols:
                    std_field = col_to_std[col]
                    if std_field not in std_values:  # 第一个命中的别名生效
                        std_values[std_field] = (row.get(col) or "").strip()

                ticket = Ticket(
                    ticket_id=std_values.get("ticket_id", ""),
                    customer=std_values.get("customer", ""),
                    priority=std_values.get("priority", "").upper(),
                    status=std_values.get("status", "").lower(),
                    channel=std_values.get("channel", ""),
                    category=std_values.get("category", ""),
                    owner=std_values.get("owner", ""),
                    team=std_values.get("team", ""),
                    paused_minutes=_to_float(std_values.get("paused_minutes", "")),
                    system_sla_status=std_values.get("system_sla_status", "").lower(),
                    subject=std_values.get("subject", ""),
                    description=std_values.get("description", ""),
                    delivery_type=std_values.get("delivery_type", ""),
                    effort_minutes=_to_float(std_values.get("effort_minutes", "")),
                    request_source=std_values.get("request_source", ""),
                    source_file=path.name,
                    source_row=row_idx,
                    raw=row,
                )
                for field in _TIME_FIELDS:
                    raw_val = std_values.get(field, "")
                    parsed = parse_datetime(raw_val)
                    if raw_val and parsed is None:
                        ticket.unparsed_fields.append(field)
                        result.parse_problems.append(ParseProblem(
                            ticket_id=ticket.ticket_id, field=field, raw_value=raw_val,
                            source_file=path.name, source_row=row_idx))
                    setattr(ticket, field, parsed)
                result.tickets.append(ticket)

    return result


def _to_float(value: str) -> float:
    try:
        return float(value) if value else 0.0
    except ValueError:
        return 0.0
