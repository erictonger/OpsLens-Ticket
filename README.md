# OpsLens-Ticket

> 工单数据质量与 SLA 口径的**独立审计层**：把散落在 helpdesk 导出表里的
> 缺口、脏时间、矛盾状态、重复单和被平台“算达标”的违约单，
> 用一份 YAML 契约与营业窗口时钟重新核算，输出**单一事实源**的
> 内部审计报告与客户版达标报告。

OpsLens-Ticket 脱胎于 CSM 团队的月度 SLA 复核实践。团队面对的不是“没有报表”，
而是**报表看起来都达标、月底人工对不上账**：

- 缺必填字段的单混在统计里，时间格式不统一导致时长算不出来；
- 系统按自然时间或错误窗口判“达标”，按营业窗口重算其实已违约；
- 同一问题反复提单，月报只按工单量计数，看不出复发与重复消耗；
- 内部问题清单（单号、责任人、规则编码）与客户外发报告混在同一份材料里，
  口径和数字还可能被文案层二次重算，前后不一致。

OpsLens-Ticket 只做**审计与复核**，不做工单系统、不做自动分诊、不做 BI 看板。
它读取 CSV/JSON 导出，不连接任何平台 API；字段契约、SLA 日历、规则与阈值
全部是随包发布的 YAML，换客户、换行业只改配置。

---

## 它不做什么（边界）

- **不替代 helpdesk 自带报表**：平台报表回答“系统怎么记”，本工具回答“按标准口径应该怎么判”，两者差异本身就是审计对象（`SLA-RECALC-MISMATCH`）。
- **不执行处置动作**：不自动关单、不自动派单、不调用 IM；只产出可定位到行的问题清单与改进建议。
- **不做 AI 语义判重的黑盒**：重复识别基于可解释的标题 token 混合相似度与并查集聚类，阈值写在契约里，结果带证据与置信度，不依赖外部模型。
- **不做跨系统工单合并**：同一客户的相似诉求聚类用于“复发/重复消耗”分析，不会删除或合并任何原始记录。

---

## 特性

- **20 个标准字段契约**：必填、枚举、时间顺序、终态规则全部配置化；同时兼容中文列名（工单号、客户名称、优先级、首响时间、服务方式、录入来源……），缺列时按别名自动映射。
- **12 条审计规则**：覆盖必填缺失、时间解析失败、时间倒置、非法枚举、重复 ID、终态后更新、责任人不在名册、CSV 列数错位、未响应即闭环、SLA 违约、口径不一致、重复诉求聚类。
- **多套服务日历 profile**：内置 `workday-9-18`（工作日 09:00–18:00 + 法定节假日/调休）与 `service-7x12`（每周 7 天 09:00–21:00）；P0/P1 可声明 `clock: continuous` 走 7×24 连续时钟，其余按服务窗口计时；平台优先级可通过 `priority_map` 映射到 SLA 等级（如平台 P3→SLA P2），未映射的优先级不套用默认目标。
- **营业窗口时钟**：可配置工作日、营业时间、法定节假日与调休上班日；支持工单内暂停时长（`paused_minutes`）；跨周末、国庆、春节自动跳过非营业时段；耗时保留 6 位小数，1ms 级越界不会被舍入成达标。
- **五类服务范围**：远程运维 / 现场服务 / 已取消 / 话题通知 / 未闭环结转，按处理组前缀、服务方式、分类与状态关键词自动分类；只打标签与留痕、**不删除任何工单**。补录/代理录入单首响标记“不适用”，取消单区分零工时（疑似重复建档）与有工时（需人工确认）。
- **双口径发布**：内部版对全量工单计算与留痕；客户版支持 `all_assessed`（全部可判定工单）与 `met_remote_only`（仅远程已闭环且达标单）两种发布口径，被排除/不适用的工单在内部“排除/结转留痕”节逐单说明原因。
- **SLA 双口径核对**：首响/解决目标按 profile 与优先级配置，重算结果与系统 `system_sla_status` 逐单比对，输出不一致清单；优先级映射、首响不适用等进入“人工复核分层”。
- **重复诉求聚类**：中文二元字组 + 英文词 token 的混合相似度（Jaccard 0.55 + overlap 0.45），并查集聚类；区分**同月重复**与**跨月复发**，跨月簇按置信度（默认阈值 0.45）决定是否标 `high`。
- **月度趋势与报告月**：达标率、数据质量问题率逐月对齐，环比百分点变化自动计算；服务月次月作为报告出具月（如 2026-11 服务期对应“2026 年 12 月”），跨月跨年自动正确。
- **事实型服务要点**：每月最多 3 条，全部由结果对象中的数字与工单证据生成；客户投影自动剥离证据单号，空结果时输出空态而不编造。
- **单一事实源**：KPI、月度趋势、风险清单、客户版数字全部来自同一个 `AuditResult`；HTML 只是投影，不允许在文案层重新算数；输入文件计算 sha256 前 12 位指纹随报告留痕。
- **双受众报告**：内部版九节结构保留单号、文件行号、规则编码、责任人与重算证据；客户版只保留服务结果、达标结论与改进措施，**不出现单号、责任人、处理组、客户名、规则 ID、内部字段名、文件路径与加工口径**。
- **交付前 verify 门禁**：`verify` 子命令交叉校验 KPI/月度/发布口径/客户视图的数字一致性、证据存在性、报告月与指纹，并对客户版 HTML 执行违禁词、正则、内部实体（单号/人名/客户名）扫描，任一失败以非零码退出。
- **CI 门禁**：`audit --fail-on critical|high` 按问题严重度返回退出码，可直接挂到定时任务或流水线。
- **容错加载**：坏行、坏时间、缺失字段不中断整批审计，逐条登记为问题；同时支持 glob 多文件与 JSON。
- **离线可演示**：内置两套合成数据集——`demo/`（30 单，标准工作日口径）与 `demo-service7x12/`（26 单，覆盖周末连续时钟、跨夜、现场、取消、通知、在途、补录、非法优先级、跨月重复），均为虚构数据，一条命令跑通。

---

## 架构与数据流

```
  tickets-*.csv / *.json ──► loader（别名归一 / 多格式时间 / 坏行登记）
                                  │
                                  ▼
                       contracts.yaml（字段 / 枚举 / 顺序）
                                  │
        ┌─────────────────────────┼──────────────────────────┐
        ▼                         ▼                          ▼
 contract.py 字段校验      calendar.py 营业窗口时钟    duplicates.py
 （必填/枚举/顺序/终态）     sla.py 重算首响/解决         token 混合相似度
 scope.py 范围分类/发布投影  narrative.py 事实型要点
        │                         │                          │
        └─────────────────────────┴──────────────────────────┘
                                  ▼
                    audit.py 编排 + 月度趋势 + KPI 汇总
                         AuditResult（唯一事实源）
                                  │
              ┌───────────────────┼────────────────────┐
              ▼                   ▼                    ▼
     report 内部 HTML      report 客户 HTML        audit.json
     （证据/规则/责任人）   （脱敏/结论/改进）      （机器可读）
                                  │
                    verify.py 交叉校验 + 外发违禁词门禁
                                  │
                         CLI 退出码门禁（--fail-on）
```

---

## 安装

要求 Python 3.9+（代码在 macOS 自带 Python 3.9 上实测通过），运行期仅依赖 PyYAML。
安装同时提供 `setup.py` 与 `pyproject.toml`，兼容较老的 pip；若使用 Python 3.10+
的新 pip，行为一致。

```bash
git clone https://github.com/erictonger/OpsLens-Ticket.git opslens-ticket
cd opslens-ticket
python3 -m pip install -e .

# 含测试依赖
python3 -m pip install -e ".[dev]"
```

不安装也可以直接用源码运行：

```bash
PYTHONPATH=src python3 -m opslens_ticket --help
```

---

## 30 秒快速开始

```bash
# 内置 demo：2026 年 10-11 月两个月合成工单（含周末/国庆/调休，默认工作日口径）
opslens-ticket audit --demo --as-of 2026-12-01

# 7×12 服务口径 demo：周末计时、P0/P1 连续时钟、现场/取消/通知/补录/跨月重复
opslens-ticket audit \
  --input 'demo-service7x12/tickets-*.csv' \
  --owners demo/owners.csv \
  --calendar-profile service-7x12 \
  --customer-scope met_remote_only \
  --as-of 2026-12-01 --out reports/demo-service7x12

# 交付前交叉校验（数字一致性 + 客户版外发门禁；失败返回非零码）
opslens-ticket verify --demo --as-of 2026-12-01
opslens-ticket verify \
  --input 'demo-service7x12/tickets-*.csv' --owners demo/owners.csv \
  --calendar-profile service-7x12 --customer-scope met_remote_only \
  --as-of 2026-12-01

# 审计自己的导出文件（支持 glob，可一次给多个月）
opslens-ticket audit \
  --input "data/tickets-2026-*.csv" \
  --owners data/owners.csv \
  --as-of 2026-12-01 \
  --out reports/2026-11

# 只要客户版，并对高严重度问题启用 CI 门禁
opslens-ticket audit --input data/tickets-2026-11.csv \
  --audience customer --fail-on high
```

默认在当前目录 `reports/` 下生成：

| 文件 | 受众 | 内容 |
|---|---|---|
| `audit.json` | 机器/审计 | 完整结构化结果（问题、SLA、簇、月度、KPI） |
| `report-internal.html` | 内部 | 风险动作、关注工单清单、SLA 明细、规则分布、趋势图、重复簇、口径附录 |
| `report-customer.html` | 客户 | 服务概览、达标趋势、改进措施（严格脱敏） |

浏览器直接打开两个 HTML 即可，单文件内联样式，无外部依赖。

---

## 输入数据契约

首行需包含标准字段名或任一中文别名；未提供的列按缺失处理。

| 标准字段 | 含义 | 必填 | 主要别名（示例） |
|---|---|---|---|
| `ticket_id` | 工单编号 | 是 | 工单号、Ticket ID |
| `customer` | 客户名称 | 是 | 客户名称、客户、Customer |
| `priority` | 优先级 P1–P4 | 是 | 优先级、Priority |
| `status` | 状态（open/pending/resolved/closed/cancelled） | 是 | 状态、Status |
| `created_at` | 建单时间 | 是 | 创建时间、建单时间、Create Time |
| `first_response_at` | 首次响应时间 | 否 | 首响时间、First Response |
| `resolved_at` | 解决时间 | 否 | 解决时间 |
| `closed_at` | 关闭时间 | 否 | 关闭时间 |
| `system_sla_status` | 平台 SLA 判定（met/breached/pending） | 否 | SLA状态、系统SLA、SLA达成 |
| `owner` | 责任人 | 否 | 责任人、处理人 |
| `team` | 处理团队 | 否 | 团队、处理组、所属团队 |
| `channel` | 来源渠道 | 否 | 渠道、来源 |
| `category` | 问题分类 | 否 | 分类、类别 |
| `subject` | 标题 | 否 | 标题、主题 |
| `description` | 描述 | 否 | 描述、内容 |
| `updated_at` | 最近更新时间 | 否 | 更新时间 |
| `paused_minutes` | 计时暂停分钟 | 否 | 暂停时长 |
| `delivery_type` | 服务方式 | 否 | 服务方式、交付方式、现场类型 |
| `effort_minutes` | 实际处理工时（分钟） | 否 | 处理工时、实际工时分钟 |
| `request_source` | 录入来源 | 否 | 录入来源、工单来源（补录/手工录入触发首响不适用） |

时间支持 `2026-11-02 09:00:00`、`2026/11/2 9:00`、ISO 等常见格式；
**无法解析的值不会被当作“缺失”重复报错**，而是单独登记 `DQ-PARSE`。
CSV 行列数不足（导出截断/坏行）会以 `DQ-ROW` 记录文件与行号，不影响其他行。

责任人名册是可选 CSV（首列姓名，或 `name,team` 两列）。不在名册中的责任人触发
`DQ-OWNER`，用于发现离职/跨团队借调导致的“挂名单”。

---

## SLA 口径配置

服务日历、节假日、目标值与优先级映射都在
[`src/opslens_ticket/data/sla_policies.yaml`](src/opslens_ticket/data/sla_policies.yaml)
中声明，文件内可维护多套 profile，用 `--calendar-profile` 切换；不传时取
`default_profile`（当前为 `workday-9-18`），未知 profile 会报错并列出可用项。

```yaml
version: "1.1"
default_profile: workday-9-18

# profile 1：标准工作日口径（节假日/调休）
calendar:
  timezone: "Asia/Shanghai"
  business_hours:
    monday: ["09:00", "18:00"]
    saturday: null            # 当天不营业
  holidays: ["2026-10-01"]
  extra_workdays: ["2026-10-10"]
policies:
  P1: {first_response_minutes: 15, resolution_minutes: 240}
  P2: {first_response_minutes: 30, resolution_minutes: 480}
  # clock 缺省为 window（按服务日历）；可显式 continuous 走自然分钟

# profile 2：7×12 服务口径（周末照常计时，P0/P1 连续时钟）
profiles:
  service-7x12:
    calendar: {days: all, start: "09:00", end: "21:00"}
    priority_map: {P3: P2, P4: P3}     # 平台优先级 -> SLA 等级
    policies:
      P0: {first_response_minutes: 10, resolution_minutes: 240, clock: continuous}
      P1: {first_response_minutes: 30, resolution_minutes: 480, clock: continuous}
      P2: {first_response_minutes: 30, resolution_minutes: 1440, clock: window}
```

口径约定（内部版“口径与方法”附录会随报告输出当前 profile、映射与目标值）：

1. 时长默认按**服务窗口分钟**计算，非营业时段不计时；`clock: continuous` 的
   高优先级工单按 7×24 自然分钟计算且不扣除暂停（应急工单口径）；
   支持 `paused_minutes` 整体扣除，耗时保留 6 位小数。
2. 首响与解决分别取目标值；缺少 `resolved_at` 时以 `closed_at` 作为解决终点。
3. 闭环工单没有首响时间即视为首响违约；补录/代理录入（`request_source` 命中
   `agent_entry_keywords`）的首响记为“不适用”，不据此判超时；闭环后又更新状态
   为 open/pending 触发 `DQ-STATUS-CONFLICT`，且不参与达标率。
4. 缺少任何终点时间且未到评估基准 `as-of` 的工单记为“在途”，不计入分母。
5. 时间倒置（首响早于建单、解决早于建单/首响）记为“无法判定”，不猜测结论；
   `priority_map` 未覆盖的优先级（如 P9）记为 `unverifiable`，不回退默认目标。
6. `as-of` 可指定审计基准时刻（默认当前时间）；历史月份复盘必须显式传入，例如 `--as-of 2026-12-01`。

---

## 重复诉求如何判定

- 标题文本先做归一化（小写、去空白与标点），中文按相邻字二元组、英文按词切分；
- 相似度 = `0.55 × Jaccard + 0.45 × overlap coefficient`，对“VPN 无法连接”这类
  短标题的关键词重叠更敏感；
- 同客户、同分类（若提供）内，相似度 ≥ `min_similarity`（默认 0.38）的工单通过
  并查集聚成一簇；
- 跨月簇平均相似度 ≥ `recurring_min_similarity`（默认 0.45）才标记为
  **高置信跨月复发**，否则标记为“待人工确认的跨月相似”，避免把“密码重置”
  这类高频通用诉求误判成同一问题复发；
- 相似度、成员单号、月份、标题证据全部写入 `audit.json` 与内部报告。

---

## 服务范围与客户发布口径

并非导出表里的每一行都属于“远程运维服务”。范围分类按固定优先级
（通知 → 取消 → 现场 → 未闭环 → 远程已闭环）执行，关键词与处理组前缀全部在
[`contracts.yaml`](src/opslens_ticket/data/contracts.yaml) 的 `scope` 段配置：

| 范围 | 判定依据 | 内部处理 | 客户发布 |
|---|---|---|---|
| 话题通知 `notice` | 分类/标题命中通知、公告类关键词 | 留痕，不评价时效 | 不出现 |
| 已取消 `cancelled` | 状态命中取消关键词 | 零工时（疑似重复建档）/有工时（需人工确认）分别留痕 | 不出现 |
| 现场服务 `onsite` | 处理组前缀或服务方式/分类命中现场、上门 | 内部仍查未闭环与超目标 | 不计入远程口径 |
| 未闭环 `open` | 无解决/关闭时间 | 结转在途台账 | 不计入已闭环分母 |
| 远程运维 `remote` | 其余工单（服务方式缺失时默认远程并提示核对） | 全量重算 | 按发布口径投影 |

分类**只打标签、不删除记录**：内部版“排除/结转留痕”节逐单给出范围与原因，
避免“静默剔除导致分母漂移”。客户版口径由 `--customer-scope` 决定：

- `all_assessed`（默认）：沿用全部可判定工单（含在途、不可判定等状态的计数规则），
  适合服务范围稳定、需要全量结论的场景；
- `met_remote_only`：仅投影“远程运维且已闭环且达标”的工单，客户版只呈现达标
  服务结果；被排除/未达标工单只在内部留痕。月度中位数等统计同样只基于投影集合。

`verify` 会分别按两种口径校验计数公式（`met_remote_only` 要求投影集合中
`met + breached = total` 且不出现 breach；`all_assessed` 的 `total` 含
pending/unjudgeable/excluded），防止两个口径的数字被混算。

---

## 双受众是如何保证的

- 内部版与客户版由同一个 `AuditResult` 渲染；客户版没有任何独立的数字计算逻辑，
  达标率、趋势、问题率均直接读取结果对象（`customer_summary` / `customer_monthly`）。
- 客户版模板在代码层**不引用** `ticket_id / owner / team / rule_id / source_file /
  evidence / 字段名` 等任何内部字段；`contracts.yaml` 的 `customer_report` 段
  声明违禁词与违禁正则（单号、链接、脚本标签、占位符等），`verify` 子命令对渲染
  后的客户版 HTML 做机械扫描，并比对全部工单的单号、责任人、处理组、客户名实体；
  任一命中即校验失败。单测 `test_customer_report_has_no_internal_leak` 与
  `test_customer_html_hides_ids_and_internal_entities` 对两套 demo 分别兜底。
- 事实型服务要点在客户投影时剥离证据单号（内部版保留证据），且最多 3 条；
  客户版的“改进措施”由归因类别映射生成（如“优化跨月重复问题的根因治理”），
  只呈现方向，不暴露具体工单与责任人。
- 客户版为空集合（如发布口径下没有达标远程单）时输出空态说明，不生成虚构数字。

---

## CI 门禁

`--fail-on` 取值：

| 值 | 退出码 | 适用 |
|---|---|---|
| `none` | 始终 0 | 只出报告 |
| `high` | 存在 high/critical 问题时返回 1 | 周度巡检 |
| `critical` | 存在 critical 问题时返回 2 | 发布/月度对账阻断 |

`audit.json` 无论是否门禁都会写出，便于流水线归档与二次处理。

发布客户版前建议先跑 `verify`：它不依赖报告文件，直接对内存中的
`AuditResult` 重新渲染并校验，两套 demo 分别为 78/79 项（检查项随契约中的
违禁词表变化），覆盖数字一致性、证据真实性、报告月/指纹与客户版外发门禁；
任何一项失败即非零退出，可作为“外发前最后一道闸”。

---

## 测试

```bash
python3 -m pip install -e ".[dev]"
python3 -m pytest -q
```

当前 **81 个测试全部通过**，覆盖：

- 营业日历跨周末/国庆/调休、`days: all` 全周窗口、连续时钟跨夜、暂停扣除与
  节假日回退、跨年报告月、1ms 级边界精度；
- 平台优先级映射、未映射优先级不回退默认、补录/代理录入首响不适用；
- 五类服务范围分类、零工时/有工时取消区分、客户发布口径投影与空态；
- 必填/枚举/时间顺序/终态校验、责任人名册、SLA 重算与系统口径比对、
  时间倒置不可判定；
- 中文标题相似度与跨月复发置信度、CSV 坏行不中断；
- demo 端到端 KPI 与环比、双受众脱敏扫描、`verify` 一致性与违禁词门禁、
  CLI 退出码与中文列名别名。

---

## 项目结构

```
src/opslens_ticket/
├── cli.py            # audit / verify 子命令、--demo/--audience/--fail-on
├── audit.py          # 编排与 KPI/月度趋势/复核分层（唯一计算处）
├── loader.py         # CSV/JSON 容错加载、列名别名、多时间格式
├── contracts.py      # 字段契约校验、责任人名册
├── calendar.py       # 服务窗口/连续时钟（节假日/调休/暂停/跨月）
├── sla.py            # 首响/解决分钟重算、优先级映射与口径比对
├── scope.py          # 五类服务范围分类与客户发布口径投影
├── narrative.py      # 事实型服务要点（证据可追溯、客户投影去证据）
├── duplicates.py    # 标题混合相似度 + 并查集聚类
├── issues.py          # 12 条规则字典与归因/动作模板
├── verify.py         # 交付前交叉校验与客户版外发门禁
├── report.py         # JSON + 内部九节/客户双受众 HTML（纯 CSS）
├── models.py         # 领域对象与 AuditResult（单一事实源）
├── config.py         # 随包 YAML 路径与 profile 解析
└── data/
    ├── contracts.yaml       # 20 字段契约、枚举、范围关键词、外发违禁词
    └── sla_policies.yaml    # 双 profile 日历、SLA 目标、优先级映射
demo/                     # 合成数据集 A：工作日 9-18 口径，30 单
├── tickets-2026-10.csv / tickets-2026-11.csv
└── owners.csv
demo-service7x12/         # 合成数据集 B：7×12 口径，26 单（边界场景）
tests/                    # 81 个测试
```

---

## Roadmap

- [ ] 更多输入适配器：飞书/企微/ Zendesk / ServiceNow 导出模板与 API 直连
- [ ] 自定义规则 YAML（表达式安全求值，沿用 NetAccept 的 AST 白名单方案）
- [ ] 报告导出 PDF / 飞书文档 / 邮件投递
- [ ] 跨客户基准：同行业达标率与问题率分布（匿名化）
- [ ] 可交互 HTML：问题筛选、证据弹窗、复核状态回写
- [ ] 重复簇的根因归类与“可交由 AI 处理”的诉求占比分析

---

## 与 OpsLens 系列的关系

本项目是 [NetAccept](https://github.com/erictonger/NetAccept)（网络验收规则引擎与
证据归档）、[NetDeck](https://github.com/erictonger/NetDeck)（网络诊断与白名单
双受众报告）同一方法论的第三个落地：

| 系列产品 | 审计对象 | 共同内核 |
|---|---|---|
| NetAccept | 网络建设验收 | 契约/规则字典 × 证据 × 双受众报告 |
| NetDeck | 网络连通与白名单 | 确定性诊断 × 双受众报告 |
| **OpsLens-Ticket** | **工单数据质量与 SLA** | 契约 × 营业时钟 × 口径核对 × 双受众报告 |

“先统一事实来源，再生成内外两份报告；客户版只呈现结果与达标结论”是系列共用的
底线，而不是某一份报告的临时要求。

---

## 技术来源与脱敏边界

- 日历与服务时钟、SLA 重算、范围分类、双口径发布、复核分层与外发校验等规则，
  提炼自团队内部月度 SLA 运营实践，实现为独立的 Python 代码与随包 YAML。
- 项目**不包含任何外部系统调用**：不连接工单/IM 平台 API，没有 API 地址、
  Token、密钥、IP 白名单等配置，不携带 Node 脚本、前端图表库或 `.env`；
  运行期仅依赖 PyYAML，HTML 报告为内联样式、零 JavaScript 的单文件。
- 仓库内两套 demo 的客户名称（统一为合成客户甲～己）、工单号（T-/S- 前缀）、
  责任人、处理组与时间均为虚构；任何真实客户名、单号、人员、内部系统标识均不入库。
- 客户版外发内容由 `verify` 机械门禁兜底；接入真实数据前，应先替换 YAML 中的
  范围关键词与违禁词表，并在本地重新跑通 `audit` 与 `verify`。

## 免责声明

仓库内所有客户、工单、人员、时间与数据均为**虚构合成数据**，仅用于演示；
如与真实组织、客户或个人雷同，纯属巧合。SLA 目标、营业窗口与节假日配置请按
自身合同与当地日历核对后再用于正式考核；工具输出为审计辅助，最终达标判定以
双方约定的合同口径为准。

## License

[MIT](LICENSE) © OpsLens Contributors
