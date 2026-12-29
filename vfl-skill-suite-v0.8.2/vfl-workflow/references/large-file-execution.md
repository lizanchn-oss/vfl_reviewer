# 大文件执行协议与程序

运行数据版本：vfl-large/0.3（保持兼容）；集合版本：0.5。所有 Excel 的正常起点见 [脚本调用表](script-routing.md)，不论大小都执行内置提取。本文补充分包和恢复细节。此机制是四项能力共用的执行支持，不增加第五项业务能力，不要求固定顺序调用四项能力。

目录：职责与边界；数据与预算；执行步骤；回执；恢复与失效；跨块检查；修订和生成；验收。

> 0.5 新评审必须按 [评审执行协议](review-execution.md) 使用 vfl_review.py。本文的数据、结构导入与来源规则继续有效；以下 local/cross 命令仅为 0.4 底层兼容说明，不要求新任务或小表执行。不要将此处旧回执模板用于 whole/branch/topic。

## 职责与边界

程序全量读取并保存原始单元格、来源和进度，模型按任务包解释结构或评审，程序校验回执并汇总。不要把几千行一次输出给模型，也不要用摘要替代原文证据。不要在同一对话无限追加所有任务包：执行环境应为每个任务建立独立或经过明确清理的上下文，只带必要规则、当前任务包与需要补读的来源。

共享实现位于本能力目录：

- `scripts/vfl_large.py`：命令入口。
- `scripts/vfl_data.py`：OOXML 全量提取、SQLite、来源校验、确认布局适配和结构导入。
- `scripts/vfl_jobs.py`：按分支分包、任务租约、回执校验、跨块候选、审计和离线运行报告。
- `tests/test_large_vfl.py`：合成工作簿和协议回归测试。
- `tests/benchmark_large.py`：可复现的合成大表测试，不代表模型语义评审性能。

核心运行只用 Python 标准库；支持常见 `.xlsx`、`.xlsm` 的 OOXML，保留整个源文件快照，不执行宏。`.xls`、加密文件、Strict OOXML 等未实现，遇到时明确失败。数值保留底层词法值与类型；公式、缓存状态、隐藏、合并、行属性、列属性、样式编号及原始单元格 XML 分开保存。样式定义保存在快照，未解释全部视觉语义；批注、图形、外部链接等内容保留在源包，但不宣称已理解。原始提取成功不等于语义覆盖完成。

内置 `normalize` 仅适配**经当前文件证据确认的两级 Feature＋Testpoint 列布局**；不负责自动认定页面、表头、阅读分组、默认条件或历史演进。其他布局使用模型/项目适配器生成同一结构后 `import`。不强行套用六列映射。

尚未配置的项目接口保持空值：模型供应商、API 地址、模型名、凭据来源、并发数、模型上下文上限、规格格式适配器、增量依赖算法、具体修订规则。程序不调用模型，也不提供虚构的自动 review 结果。目标环境中的模型或已有调度器负责实际执行任务。

## 数据与预算

为每个源版本建立独立的持久运行目录，放在项目工作区，不能放进技能源码目录。保存源快照、`state.sqlite3`、布局映射、导入结构、任务包、回执与报告。换会话从这个目录恢复，不能只依赖聊天历史。工作区需由目标环境提供持久性；临时盘重启不保留时，先迁移完整目录。

SQLite 保存原始单元格、结构、单元格审计、任务、领取尝试和历史。来源键由源版本、工作表、位置与角色定位，不当作跨版本稳定身份。记录角色、父级确定性、条目生命周期分别记录。

预算计算包括任务数据、祖先、阅读分组、条件来源和领取回执。默认单位 `utf8-bytes` 是 JSON 的 UTF-8 字节数，**不是 token 数**。可显式使用 `--counter tiktoken:ENCODING`（需安装对应库，且编码必须匹配模型）。规则正文、系统提示、工具封装、补读内容和输出预算由调用端另外预留；程序预算不代表整个 API 请求预算。

先按 Feature 分支组织；分支超限时按分组/条目细分，每包携带完整正式父级链和相关分组。上下文记录可以重复出现，但主责任记录只分配一次。跨块比较另行派发。单条记录加必要上下文仍超限时标 `blocked`，不截断证据、不伪报完成；由执行者增加可用预算或依据来源建立更细的显式结构再重新规划。

## 执行步骤

以下 `$VFL_RUNNER` 为按 frontmatter 名称找到的 `vfl-workflow/scripts/vfl_large.py` 的绝对路径。`$VFL_RUN` 是本次持久工作目录；这些变量由目标环境设置。所有 `--run`、`--out` 写在子命令前。

```bash
python "$VFL_RUNNER" --run "$VFL_RUN" ingest input.xlsx
python "$VFL_RUNNER" --run "$VFL_RUN" --out sheets.json inspect
python "$VFL_RUNNER" --run "$VFL_RUN" --out header.json inspect --sheet vmm_planner --start 1 --end 12
```

1. 按解析能力检查全部页面和表头，记录已找到/未找到/尚未确认，明确解析范围。不能由文件能打开推断找到 VFL。
2. 需要模型逐段解释原始区域时，执行 `raw-windows`。自适应缩小行窗口，保留相邻行、合并信息和行属性；主责任行不重复，邻接行仅提供背景。跨窗口父级、续写和分组边界仍须结合来源解析，不从截断窗口自行继承。

```bash
python "$VFL_RUNNER" --run "$VFL_RUN" raw-windows --budget 16000 --rows 40 --overlap 2
python "$VFL_RUNNER" --run "$VFL_RUN" --out structure-task.json next --worker parser-1 --kind structure
```

结构任务回执只记录实际检查行与解释，不自动写入结构。保存并协调解释后，构建完整 corpus，明确源记录主责与来源审计，再导入。结构任务不能提交语义冲突发现。导入新 corpus 会归档此前任务，不把旧结构解释回执当作当前评审完成。

3. 当前布局符合适配器时，编制映射。以下是格式示例，`confirmed:false` 和占位内容必须由实际核查替换，不能直接运行冒充已确认。

```json
{
  "source_sha256": "从 inspect 获取的完整哈希",
  "confirmed": false,
  "basis": "填写当前文件的表头和区域证据",
  "regions": [{
    "sheet": "vmm_planner", "start_row": 1, "end_row": 100,
    "columns": {"l1_id":"B","l1_text":"C","l2_id":"D","l2_text":"E","tp_id":"F","tp_text":"G"},
    "field_columns": {},
    "row_overrides": {
      "1":{"kind":"auxiliary","reason":"核实后的工具表头依据"},
      "2":{"kind":"auxiliary","reason":"核实后的说明表头依据"}
    }
  }]
}
```

`field_columns` 必须为空：H 列（含）之后完全排除在 Review 之外，既不自动映射，也不让模型确认或读取；仅在原始 Excel 快照和 HTML 原表中保留。`row_overrides` 可为 `auxiliary`、`reading_group`、`independent_testpoint` 或 `continuation`，均须 reason；续写还需已存在的 `target_record_key`。F-only 按可选描述缺失正常保留 Testpoint；G-only 默认按 P3 待用户确认的说明保留，不阻断布局或其他记录 Review，不算结构 unknown。仅用户后续明确确认是独立无 ID Testpoint 时才用 `independent_testpoint` 保留；如果确认是续写则使用 `continuation`。适配器不补写 ID。父级描述独占行、公式等未解释内容保留不确定性，不继续假装继承已确认。

```bash
python "$VFL_RUNNER" --run "$VFL_RUN" normalize mapping.json --corpus-out corpus.json
# 复杂布局由模型/项目适配器形成 corpus 后改用：
python "$VFL_RUNNER" --run "$VFL_RUN" import corpus.json
python "$VFL_RUNNER" --run "$VFL_RUN" audit
```

Corpus 顶层：`source_sha256`、`records`、`cell_audit`，可保留 `sheet_discovery`、`header_checks`、`layout_mapping`、`limits` 等扩展资料。记录最少字段：

```json
{
  "record_key":"本源版本唯一键", "role":"testpoint", "level":null,
  "role_status":"confirmed", "parent_key":"实际父级键或null",
  "parent_status":"confirmed", "raw_id":null, "text":"源单元格原文",
  "source_refs":[{"sheet":"vmm_planner","coordinate":"G10"}],
  "text_source_refs":[{"sheet":"vmm_planner","coordinate":"G10"}],
  "reading_group_key":null, "lifecycle_status":"unknown", "fields":{},
  "conditions":[], "basis":"角色和归属的具体来源依据"
}
```

`context_record_keys` 可显式关联已确认作用域的全局说明或其他必要上下文记录；程序将递归装入任务包，引用必须有效，不自行推断关联。`conditions` 保留默认条件原文、来源、作用范围及冲突；不能仅存摘要。

`role` 为 feature/testpoint/reading_group/unknown；Feature 的 `level` 必须为正整数。所有父引用有效且无环。`text_source_refs` 按顺序用换行拼接后必须与 `text` 完全相同；只有标识没有描述时保留空描述，显式空列表并保留标识来源。缺少此字段时正文必须是某个来源单元格的完整原值。不要把概括当原文。每个记录来源必须在 `cell_audit` 反向关联该记录；辅助信息和未知内容须给出原因。未审计的原始非空单元格单列，不能静默消失。

审计项：`sheet`、`coordinate`、`category`（record/auxiliary/unknown）、`record_keys`、`reason`。混合角色可以关联多条记录。未映射页面也必须最终保留跳过/未知说明。

4. 核查结构和审计后创建本地评审任务；任何候选、未知仍须在报告保留，不能声称完整解析。

```bash
python "$VFL_RUNNER" --run "$VFL_RUN" plan --budget 20000 --reserve 1024 --rules-version vfl-suite-0.3
python "$VFL_RUNNER" --run "$VFL_RUN" --out task.json next --worker reviewer-1 --kind local
```

`next` 必须给 `--out`，避免大包打印被截断。调用端读取完整文件，在新任务上下文中执行必要评审规则，保存回执，再提交；循环直到没有待领取任务，然后检查 status，不把无待领取任务等同全部完成。`partial`、`blocked` 不会被悄悄跳过。

## 回执

回执使用 task.json 原样给出的 `receipt`；不得改任务键、源版本、epoch、包哈希或领取令牌。

```json
{
  "receipt": {},
  "status":"partial",
  "reviewed_record_keys":[],
  "conclusion":"本次实际完成的检查说明",
  "limitations":["未完成原因"],
  "findings":[], "objects":[], "object_extraction":[]
}
```

- `status` 为 complete/partial/blocked。complete 必须覆盖该包全部主责任记录；程序只验证声明是否完整，不替模型证明语义判断正确。
- 本地评审每个已检查记录必须提供 `object_extraction`：`record_key`、`status`（done/no_object/unknown）、`reason`。不能机械填写 no_object；出现接口、字段、功能等须提取。unknown 会保留跨块检查限制。
- `objects` 项为 `record_key`、`name`、`quote`，可另给 `evidence_record_key` 指向上下文记录；省略时取 record_key。quote 原文必须在所指记录正文中真实存在。对象等价/别名只根据证据提出，不按名称相似自动合并。
- `findings` 每项含 `type`、`status`（definite/suspected/pending_review）、`priority`（P1/P2/P3/null）、`record_keys`、`reason`、`evidence`。evidence 是上述证据项的列表。补充实际对象、属性、条件对照、合理解释、待确认问题等字段，遵守内部评审契约。候选原因不是发现结论。
- 回执证据 `quote` 默认逐字匹配记录 `text`；v0.5.14 起可显式使用 `field="raw_id"` 引用记录完整的原始 ID（必须全文相等），不再需要为描述为空的记录拼造正文。仍不得从 H+ 字段构造证据，不得使用编造 ID；本次新预检/子阶段进度仅适用于≤1000行 Whole，小表以外的调度和证据作用域不变。
- 结构任务另填 `reviewed_rows`（主责任行项原样取自 packet），findings 必须为空；不得用结构回执替代 corpus。

```bash
python "$VFL_RUNNER" --run "$VFL_RUN" submit result.json
python "$VFL_RUNNER" --run "$VFL_RUN" status
```

同组但状态、优先级、证据不同的发现分别保留，交给汇总复核；仅精确相同发现合并任务来源。最终人工/模型可形成一个问题组，但必须保留各个判断，不由程序静默选一个。

## 恢复与失效

- running 带租约；未过期不重复派发，过期可重领，旧令牌拒收。`--lease` 按任务耗时设置；超时回执不能冒充新领取结果。多个 worker 通过 SQLite 领取，但部署环境的锁与磁盘必须可靠。
- 写出领取文件失败时归还本次领取，避免任务失联；领取尝试保留。部分完成/可恢复阻塞用 `requeue TASK_ID`，再重新领取。超预算先调整预算/结构，不能靠反复重试解决。
- `reset-tasks --kind local` 归档本地与跨块任务；重新 plan 和执行。`--kind cross` 仅归档跨块并允许重建候选。不得直接编辑 SQLite 伪造完成。
- 输入源和快照每次执行校验哈希。源文件变化用新 run 重新提取；旧目录可报告但标失效。源文件不在原路径时可依快照继续，不伪称已比较新文件。
- 新 corpus 内容变化时 epoch 递增，结构和任务归档；旧回执拒收。相同 corpus 不重复失效。
- 规则和程序基于实际文件计算指纹；领取/提交/跨块索引/完成审计均检查。规则更新后重新规划；若影响结构解释，先重新核查和导入结构。单纯改版本标签不能让旧回执生效。
- 本版采用保守失效：修改 Excel 后新 run 完整重建并复审。尚未实现自动判断“只影响哪些条目”的增量依赖算法，不承诺局部复审足以覆盖全部影响。

## 跨块检查与报告

本地评审和对象提取完成后，程序从全部已纳入结构的记录生成跨分支/跨表候选。索引通道包含对象、ID、完全相同文本和词项相似；保留数字、否定、条件等原文。候选仍要由模型结合父级、条件、版本、模式和验证目的复核。

```bash
python "$VFL_RUNNER" --run "$VFL_RUN" --out cross-index.json cross --max-pairs 20000 --posting-limit 100 --similarity 0.45
python "$VFL_RUNNER" --run "$VFL_RUN" --out cross-task.json next --worker reviewer-1 --kind cross
# 实际复核、submit，循环并检查 status
python "$VFL_RUNNER" --run "$VFL_RUN" --out audit.json audit
python "$VFL_RUNNER" --run "$VFL_RUN" report --directory report
```

高频索引项超过 posting-limit 会列为 skipped，不进行失控的全量两两比较；候选达到 max-pairs 会标截断。出现 skipped、截断、对象抽取 unknown、待定结构或未完成任务时不能显示“全部完成”。应合理调整检索范围/参数、补充检索并复核，或明确有限范围交付。词项检索没有语义召回率保证，零候选不表示全局没有问题。

`report` 输出完整 JSON，并通过统一 render_html.py 和 assets/report.html 生成离线单文件 HTML。运行回执的原始发现与工程归组发现分别标注。HTML 提供发现、记录、任务、来源、搜索、状态/优先级过滤和下载；新增字段通过文本字段视图呈现，原始 JSON 同时保留完整数据。最终交付仍按 output-contract 补齐页面定位、表头差异、层级/分支统计、补全建议等业务结果，不能仅交任务报告冒充完整 review。

完成生成和可执行校验后，由工作流按用户环境自动尝试一次默认浏览器打开，不在批量任务中反复打开；无桌面仅给报告入口。生成、程序校验、视觉/交互验证与实际打开状态分别报告。

## 与修订和生成的关系

解析可以单独执行；已有可验证 corpus 可以直接进入内部评审；生成可以从规格开始，不强制先解析旧 VFL。上述工具不改变按任务路由原则。

修订仅执行既有 ID 补全或用户明确的变更；本次不新增改写、删除、合并、粒度调整规则。执行修订后记录原/新文件关系和变更，按新源版本重新建立任务，复审修改与相关对象；项目规则未定义时保留空值。

规格理解和生成也遵守“源文完整保存、按语义范围处理、保留上层约束、记录来源、持久进度、全局关联检查”的机制。当前程序的自动提取输入仅 Excel VFL；PDF/Word规格适配、需求依赖图、生成粒度/项目格式仍按既有初版规范和空白配置处理，不声称这些适配器已经实现。

## 验收

```bash
python -m unittest discover -s "$VFL_SKILL/tests" -v
python "$VFL_SKILL/tests/benchmark_large.py" --rows 3200
```

测试生成工作簿需要 openpyxl；核心运行无需此依赖。必须核查：原始提取与语义确定性分开；每个来源可追踪；父引用无环；主责任记录全覆盖且不重复；包和实际领取封装不超预算；候选超限显式报告；断点恢复拒绝旧回执；原文和不同判断不丢失；源/规则变更使旧结果失效；输出可重新读取且安全转义。

合成回执只测试程序流程，不证明真实 AI 检出率、误报率、项目适配效果或大文件模型总耗时。所有性能仅报告实际测量范围。
