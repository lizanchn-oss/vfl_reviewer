# 内置脚本调用表与固定步骤（0.5.3）

> v0.5.30当前优先规则：普通≤1000行Excel内部review先执行 [small-review.md](small-review.md) 的vfl_small.py prepare/review/check-answer/finish；以下分步命令仅用于其它任务、复杂适配、续跑及大表。短路径不得与下列完整流程重复执行。


目录：入口选择；全部脚本清单；Excel 正常路径；评审；HTML；错误处理；边界。

## 入口选择

**Excel 大小不决定是否使用内置程序。** 即使只有5行，也先 prepare。读取路径一致；评审按已确认 VFL 区域有内容物理行数选择：≤1000 强制 Whole，不进行 Whole 输入/会话预算检查；>1000 的 auto 选择 Large 并保留预算控制。

按 frontmatter `name: vfl-workflow` 找到共享目录。以下 `WF` 代表该目录绝对路径，`RUN` 代表持久工作目录；命令里的 WF/RUN 是占位词，请替换为真实路径并加引号。命令在 Windows/Linux/macOS 通用；Python 命令按环境为 python 或 python3。无需把内部模块代码读入模型上下文即可调用。

首次使用执行 `python "WF/scripts/vfl_excel.py" --help`，确认环境有 Python 和可读源文件。核心程序只用标准库，不需要自行安装 openpyxl。自动测试才需要 openpyxl；可选精确 token 计数才需要相应 tiktoken 编码。

## 全部脚本清单

| 文件 | 何时使用 | 输入与输出 | 是否直接调用 |
| --- | --- | --- | --- |
| scripts/vfl_index.py | 仅>1000行Large，plan自动调用；别名/参数定制在plan前独立执行 | SQLite→四路候选/证据/截断关系；--run --out，可选--config --aliases | 是，不需模型API |
| scripts/vfl_small.py | 普通≤1000行Excel内部review默认入口 | prepare/review；index-status/index-page：分页扫描完整索引；show-review-hints/show-mechanical-markers/show-structural-pending：按阶段读取辅助线索；search-records：按 query/related-to/parent-key 检索；show-record：按key取全文（默认不重复展开父级全文）；save-candidate-ledger：验证完整索引并锁定4.1候选、自动进入4.2；save-candidate-decisions：单次裁决并锁定、自动进入4.3；save-findings-draft：仅提交身份映射并由Python生成骨架、自动进入4.4；apply-answer-batch：按finding_key批量合并最终字段并自动checkpoint；checkpoint-evidence/check-quotes：兼容的证据快照/引文检查；check-answer/finish：最终校验与报告 | 是；复用下列内部模块，不另写解析器 |
| scripts/vfl_excel.py | 每次收到新 Excel，不论大小；仅解析也执行 | prepare：源Excel→快照/数据库/候选/映射草稿；parse：确认映射→corpus/统计/JSON/HTML | 是，默认入口 |
| scripts/vfl_review.py | 每次内部评审，不论大小 | plan/next/submit/topics/status/handoff/report；整体或分支专题 | 是，新评审默认入口 |
| scripts/vfl_large.py | 复杂结构导入、原始窗口、来源核查；旧任务兼容 | import/raw-windows/check-source；旧 local/cross 非默认 | 是，按需使用 |
| scripts/vfl_data.py | 由上述入口进行提取、结构适配、来源校验时 | 内部数据函数 | 否，不是CLI；禁止直接 python 此文件期待输出 |
| scripts/vfl_jobs.py | 由 vfl_large/Excel导出执行任务及报告时 | 内部调度/审计函数；调用 render_html | 否，不是CLI |
| scripts/vfl_templates.py | 领取任务后创建回执骨架；无运行结果的纯生成/提案报告 | task.json→result.json；或→空报告JSON | 是，模板默认未执行/受阻，必须填实际判断 |
| scripts/render_html.py | 每次交付HTML，不论数据量；解析、评审、提案、生成均适用 | 结果JSON→离线HTML；自动回读校验；可选打开 | 是；不用模型另写HTML |
| tests/test_large_vfl.py | 安装后自检，或修改底层程序后回归 | 合成数据→测试结果 | 通过 unittest discover；不处理用户表 |
| tests/test_standard_flow.py | 正常大小文件入口、模板、渲染改动后验证 | 合成样本→入口/报告验证 | 同上 |
| tests/test_review_strategy.py | 修改整体/专题策略、预算、别名或回执后 | 合成数据验证覆盖、任务数、断点和拒收 | unittest discover |
| tests/benchmark_small.py | 修改小表入口后验证材料体积和程序耗时 | --rows 240 497 --out 文件；合成回执不等于模型评审 | 是，仅开发验证时 |
| tests/benchmark_review.py | 测量新版整体/专题规划 | --rows 240 3200 --out 文件；合成回执不是模型评审 | 是 |
| tests/benchmark_large.py | 需要测量大表程序流程性能时 | --rows N→合成测试统计 | 是；不代表模型语义性能 |

模板资源 `assets/report.html` 由 render_html 自动读取，不能单独当成已生成报告交付。

## Excel 正常路径：大表、小表完全一致

### 1. 全量提取与候选定位

```bash
python "WF/scripts/vfl_excel.py" --run "RUN" prepare "input.xlsx"
```

RUN 必须是新的空目录。输出 source.xlsx/xlsm 快照、state.sqlite3、source_catalog.json、sheet_discovery.json、mapping.draft.json。不要再对同一 run 重复 prepare；续跑先用 `vfl_large.py --run RUN check-source`。

读取 source_catalog 和 discovery。候选搜索检查全部表全部提取行，名称优先、表头内容辅助；只识别 A–G 常见形态，不自动判定其它布局不存在。mapping.draft 默认 confirmed=false。**不能仅为让命令通过而改 true**；必须实际核对表头、独立区域、合并、标题/附注和单侧缺失。

```bash
python "WF/scripts/vfl_excel.py" --run "RUN" inspect --sheet "实际表名" --start 1 --end 20 --out "window.json"
```

按需追加有界窗口；无需模型读全量数据库。重复表头生成独立候选，是否延续同一分支需核查后修正映射。H 列及以后不映射、不核查；`field_columns={}` 恒为空，H+ 原样只读保留。名称/模板不同继续保留差异，不擅自替换源文。

### 2. 核实映射并执行结构解析

模型仅编辑 JSON 配置，另存 mapping.confirmed.json：填写 basis、确认过的 sheet_discovery.status/依据、regions 范围/B–G 列角色、必要 row_overrides，最后才设置 confirmed=true。原稿字段格式见 large-file-execution.md。不编写另一套解析代码。

```bash
python "WF/scripts/vfl_excel.py" --run "RUN" parse --mapping "mapping.confirmed.json"
```

输出 RUN/corpus.json、RUN/report/review.json、RUN/report/review.html。自动进行结构校验、原始来源对账、字段缺失/重复ID展示、分支统计和报告回读；语义评审未执行时保持未确认，不显示通过。

当前适配器只支持经确认的两级Feature＋Testpoint六列布局。真正三级/其他结构用模型填同契约 corpus，再调用 `vfl_large.py --run RUN import corpus.json`；随后 export。无法可靠构建则保留 unknown/受阻；不把不支持误判成源文件错误。不自动补写 F/G。

### 3. 完整结果导出

```bash
python "WF/scripts/vfl_excel.py" --run "RUN" export --directory "RUN/report"
```

已有 run、解析、评审或复审后都用该命令重新导出，包含当前任务和证据。也可用兼容命令 `vfl_large.py --run RUN report --directory RUN/report`。**仅解析任务到这里即结束，不强制进入评审。**

## 语义评审：先整体，必要时分支与专题

按 [评审执行协议](review-execution.md) 调用 `vfl_review.py profile/plan/next/submit`。small whole 完成后直接 report，不跑 cross。large 先完成 branch，再 topics 组织同对象/属性集中检查与补查。auto 按实际内容行数硬切：≤1000 行 whole，>1000 行 large。Whole 无内部预算预检，即使超过会话预算也不被脚本阻断；≤1000 行显式 `--mode large` 被拒绝，>1000 行可显式 `--mode whole`；以 `status.row_stats` 核对行数与分表统计。

领取结果只显示文件路径和状态；执行者读 task.json 和 reviewer/references/review-worker.md，生成并填写回执。默认一任务一真实上下文。无法切换时生成 handoff，不无限向同一对话追加任务。新任务不再调用 vfl_large.py plan/cross；旧数据保留，换版本重新运行的限制见协议。

raw-windows 仅用于复杂结构的有界解释，不能替代 prepare，也不是每张小表的必经步骤。

## HTML 与各能力的交付

已有 Excel run：先 export，用它产生的 review.json 作为底稿，保留源记录和审计，只补充模型实际产生的工程归组结论/确认信息。若已人工/模型归组，用 review_findings 字段，保存原始 findings 和 task_ids 作为关联证据；未归组时显示“原始发现记录”，不能冒充最终问题组数。

没有 Excel 的纯生成/修订提案：

```bash
python "WF/scripts/vfl_templates.py" report --out "result.json"
```

填实际 source、summary、review_summary、records、review_findings、issues、completion_proposals、requirements、requirement_mappings、changes、re_review；未知 null，未执行状态 not_run。不要为纯生成伪造Excel坐标。

所有任务统一渲染：

```bash
python "WF/scripts/render_html.py" "result.json" "检查报告.html" --open
python "WF/scripts/render_html.py" "检查报告.html" --check-only
```

用户要求不打开、或远程/无桌面环境省略 --open 并提供文件入口；只能报告发起请求，不能据返回值声称用户已经看见。报告转换失败先修正错误字段，不另写页面绕过验证。

渲染接受 records，或同键内容一致的 nodes/testpoints/reading_groups；接受 review_findings 或 findings；审计接受 source_audit 或 cell_audit。record_key 是定位键；父级用 parent_key，正式角色用 role，确定性用 role_status。需要确认测试点统计时填写 summary.testpoint_count，原始运行报告该值由程序提供；缺失显示未提供。summary 不由模型猜数。扩展字段以文本字段显示，完整原JSON可下载。

生成HTML不执行评审、不自动修订、不改变源文件。真实设计答案和分组判断由模型/用户提供；程序只组织和校验结果。

## 常见错误与固定处理

| 错误 | 处理 |
| --- | --- |
| 无Python/脚本缺失 | 明确环境限制，保留可用分析；不声称程序执行成功 |
| run非空 | 旧任务用 check-source 继续；新源版本换run，不删除旧run |
| 映射未确认/列名非法 | 重读窗口，补实际依据，修正JSON；不跳过校验 |
| 单侧F/G、公式、未知行 | 保留疑点；核实后用明确row_override；无证据不补父级或内容 |
| 复杂布局无法适配 | 填结构契约并import；无法确定的内容留未知，不写临时通用解析器 |
| Large 包超预算 | 调整 Large 预算或结构边界；禁止截断证据后标完成 |
| Whole 平台请求超限 | 脚本不计算或拦截 Whole 预算；如平台实际拒绝，明确失败并保留原任务，不声称已完成 |
| Whole `Review bundle mismatch`（Windows） | v0.5.13 新 RUN 由脚本按 UTF-8 + LF 写入，与 bundle 原始字节一致；不可手工转换 `review.txt` 行尾、篡改哈希或跨版本复用旧 RUN。现有 RUN 先确认文件是否意外被修改。 |
| PowerShell `python -c` 引号解析报错 | 优先调用已有脚本/批量接口；简单 JSON 单字段 patch 可用 PowerShell 单引号包围 Python 代码、代码内部使用双引号的 shell-safe `python -c`。不要用 `python -c` 修改 `review.txt` 或规避 bundle 哈希；不要为单字段修改创建 RUN 内临时脚本。多步临时脚本放系统临时目录并在同一执行流程结束时删除。 |

PowerShell / Bash 均可采用外层单引号、Python 代码内部双引号的简单 JSON patch 形式（路径使用正斜杠）：
```powershell
python -c 'import json; from pathlib import Path; p=Path(r"RUN/result.json"); d=json.loads(p.read_text(encoding="utf-8")); d["limitations"]=["未完成原因"]; p.write_text(json.dumps(d, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")'
```
此类 patch 仅用于非Whole的 `result.json` 或普通回执JSON；Whole `answer.json` 由Python独占写入，只通过 `answer.batch.input.json` + `apply-answer-batch` 更新。绝不修改 `review.txt`。
| 旧回执/规则改变 | 依协议重新规划/领取，不修改令牌欺骗校验 |
| 无法生成完整报告 | 明确缺失字段和已完成范围；不以摘要冒充完整报告 |

## 尚无脚本覆盖的范围

没有内置模型 API、规格 PDF/Word 提取器、Excel 写回器或项目专用 Excel 生成器。遇到这些任务先按已有可用工具能力处理；不要求较弱模型临时编写复杂程序。无法可靠执行时输出结构化提案/候选与受阻原因。此限制不改变未定义修订规则应留空的要求。


## v0.5.7 Whole 运行进度（新增，不改变三条主命令）

`vfl_small.py prepare/review/save-findings-draft/check-answer/finish` 自动计时并返回进度文件路径。步骤4的4.1在review后自动开始；`save-candidate-ledger`成功自动进入4.2，`save-candidate-decisions`成功自动进入4.3，`save-findings-draft`成功自动进入4.4；4.5在check-answer时自动开始。运行时使用 `python "WF/scripts/vfl_progress.py" --run "RUN" status` 或 `watch`，本地双击 `RUN/progress.html` 查看六阶段实时计时。模型事件失败/重试及真实API日志补录见 [progress-monitoring.md](progress-monitoring.md)。

## Whole 索引分页、证据计划与单次裁决协议（v0.5.26）

进入步骤4先读 `whole-review-efficiency.md`，再读小型 `review.txt` manifest；执行 `index-status` 并通过 `index-page` 分页覆盖全部索引。候选摘要只在4.2加载，机械标记和结构疑点按需加载。`plan-evidence` 在4.4汇总全部 finding 的主记录/上下文证据并生成去重读取批次；`inspect-answer` 诊断答案 JSON 语法、重复键及实际生效顶层值。`show-record` 默认不重复返回父级全文。4.1保存候选清单，4.2保存锁定裁决，4.3只提交身份映射并由Python生成骨架；执行 `save-findings-draft` 后自动进入4.4。4.4将最终finding写入 `answer.batch.input.json` 的 `updates`、顶层声明写入 `declaration`，仅调用 `apply-answer-batch`，程序按 finding_key 合并最终 reason/evidence 并自动 checkpoint；同一批不要再手工调用 `checkpoint-evidence`。只有答案确实过大才分2–3批。禁止模型直接编辑 answer.json；可选 `check-quotes`。全部完成后立即 `check-answer`，只按结构化错误修复，`valid=true` 直接 `finish`。这些中间工具不提交任务、不替代最终严格校验。对 `text_truncated=true` 但索引可见片段已足够判断/引用的 primary 记录，可使用 `plan-evidence --index-preview-sufficient R...` 跳过全文读取。候选按内部标记 REPORT/PENDING/IGNORE/ONE_LOOKUP（不是CLI命令或JSON字段）单次裁决并锁定；索引页完整文本可直接作为短引文来源，机械标记直接信任，不回 Excel 逐组复核。详见 `references/whole-review-efficiency.md`。
