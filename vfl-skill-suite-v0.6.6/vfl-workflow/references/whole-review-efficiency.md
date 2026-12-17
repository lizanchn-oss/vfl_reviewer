# Whole Review 执行与落盘协议（v0.5.30；≤1000 行；单个 Whole 任务；阶段隔离、分页索引、程序状态机）

**核心目标：把推理预算留给 GPU 验证业务判断。** 全部已确认 B–G 记录仍须完成 Whole 语义审查；索引分页和按需展开不等于跳过业务审查。优化的是重复推理、无界补查、重复上下文、过度撰写和工具往返，不缩小审查范围。Python 负责结构化事实、来源提取、阶段产物 Schema、状态转换、引文匹配、格式和最终回执校验；模型负责真实业务语义。

## v0.5.30 最高优先级：Whole 阶段隔离与程序状态机

**本节覆盖并取代本文中所有旧版 4.1–4.4 阶段描述。** 不再使用“模型读到足够信息后自行决定是否提前完成后续工作”的松散阶段设计。每个阶段只允许产生一个指定产物；下一阶段只能由前一阶段的 Python 保存命令自动开启。不得手工调用 `vfl_progress.py substage` 跳过阶段，也不得在当前阶段预写后续阶段内容。

| 阶段 | 唯一职责 | 唯一产物/出口 | 明确禁止 |
|---|---|---|---|
| 4.1 | 全部索引页的一次性初筛，只发现候选信号 | `candidate-ledger.input.json` → `save-candidate-ledger` | Finding、status、priority、group、evidence、quote、最终 reason、全文检索 |
| 4.2 | 对候选做语义判断、一次裁决并锁定 | `candidate-decisions.input.json` → `save-candidate-decisions` | 证据引文、conditions_comparison、最终报告段落、重复裁决 |
| 4.3 | 绑定 record_key 的权威身份 | `findings.persist.input.json` → `save-findings-draft` | 重新判断/改写 Finding、status、priority、参与方、reason |
| 4.4 | 证据读取、最终说明和答案 batch | `answer.batch.input.json` → `apply-answer-batch` | 新增 Finding、重新裁决、改变已锁定参与方/status/priority |
| 4.5 | 低成本机械预检与按错误定位修复 | `check-answer` | 人工模拟校验器、手算字符/引文、为了零错误延迟预检 |

**阶段转换由 Python 控制：** `save-candidate-ledger` 成功后自动进入4.2；`save-candidate-decisions` 成功后自动进入4.3；`save-findings-draft` 成功后自动进入4.4；首次 `check-answer` 自动进入4.5。任何保存命令在错误阶段调用都会被拒绝。若 4.4 新证据实质推翻已锁定的业务前提，不允许在当前 RUN 重做 4.2；保留原 RUN，并以新证据启动新的 Whole RUN。

**重要边界：** Skill/程序能强制阶段工具权限、输入输出 Schema、文件写入和状态转换；不能直接观察或禁止模型隐藏的内部思考。因此每阶段不得在思考草稿中预演后续产物，且只把当前阶段所需的最小字段写入唯一指定文件。程序拒绝越权产物，不以“模型承诺不做”作为唯一保护。

## 总体流程

**先读协议 → 读取小型 manifest → 4.1分页扫描并产出候选清单 → 4.2候选语义裁决并锁定 → 4.3身份映射由Python生成骨架 → 4.4证据与最终答案 → 4.5程序预检。**


## 执行时只看这一张效率决策卡（v0.5.30 强制）

本节是 Whole Review 的**运行时优先约束**。遇到下文较长的解释、示例或历史规则时，先按本卡执行；不得把阅读/复述所有规则本身变成额外推理任务。

| 当前动作 | 必须做 | 立即停止的条件 |
|---|---|---|
| 判断异常模式 | 选最有区分力的代表性证据；判断是否足以支持“系统性异常/业务问题” | 结论已成立且再增加同类例子不会改变定性、范围或可信度时，停止。不得逆向还原完整替换表、生成规则或逐词验证全链 |
| 处理候选 | 每个候选组按“是否报告→证据是否足够→状态→优先级→归组”一次完成，写一个短内部结论并 LOCKED | 已有证据足以选择 REPORT/PENDING/IGNORE 时立即锁定；不得无新证据复议边缘项、换措辞重审或逐项撰写 IGNORE 理由 |
| 需要补证据 | 只问“哪一条尚未看到的具体信息可能改变本结论？” | 说不出具体记录/字段/可能改变的前提，就不查；一次定向读取后必须落结论，不继续搜索求心理确定 |
| 引文与数字 | 原样复制最短充分连续片段；将字符数、子串、坐标格式、计数和 Schema 检查交给程序 | 提交后等待 `check-answer`；禁止手数字符/空格/行号、字符计数、行号偏移计算、模拟校验器或预先证明预检必过 |
| 来源冲突 | 索引页负责索引身份/`source_refs`；`show-record` 负责请求记录正文；Python 标记负责机械事实；`check-answer` 负责引文合法性 | 权威来源已给出所需事实即停止。不得拿终端展示行号反算 Excel 行号、跨来源对齐 offset 或回原表重数 |

**机械校验委托：** 引文、字符数、JSON重复键、字段类型、来源坐标和索引覆盖均交给Python；模型只选择语义证据与业务结论，不模拟校验器。

**最小充分证据规则：** “足够”指证据已能支持当前 finding 的对象、关系、条件和状态，而不是已解释异常的全部成因。对于成体系的文本污染/替换异常，通常展示少量代表性异常词及少量独立例子即可；当“存在多处一致异常、不是单个笔误”已经成立，就停止扩展样本。若结论只需定性，不要求还原完整映射表。例子数量不是硬阈值：若少量证据仍有合理替代解释，才补充最能区分这些解释的一条证据。

## v0.5.30 身份绑定与预览证据句柄硬闸门

### J. 4.3 只提交身份映射，Finding 由 Python 生成

- 4.2 的 `candidate-decisions.json` 是唯一锁定的业务裁决来源。4.3 输入必须采用 `schema_version="whole-findings-persist-input/1"`，且只能包含 `schema_version` 与 `record_identity`；不得再次提交 `findings`、`type`、`status`、`priority`、`reason` 或 participants。
- `record_identity` 以 `record_key` 为键，每项必须且只能包含 `raw_id`、`role`、`parent_key`、`source_refs` 四字段，逐字复制自本次 RUN 的权威 `index-page`。它必须且只能覆盖锁定 findings 的 `record_keys/context_record_keys` 并集。
- Python 校验身份映射后，从 `candidate-decisions.json` 自动生成 `findings.draft.json` 与 `answer.json` 骨架，并绑定 candidate-decisions 文件 SHA-256。模型不再复制、重写或重复裁决 Finding 字段。
- 身份不匹配时，只修 `findings.persist.input.json` 的映射后重试；骨架保存后身份和 Finding 均不可修改。若保存后才发现身份错配，保留原 RUN，另起新 RUN；不提供 `--repair-identities`。

### K. 索引预览 segment_id：禁止模型计算字符边界

- `index-page` 每条记录额外返回 `preview_segment_ids`：完整短文本提供 `full` 句柄；截断长文本提供 `head`、`tail` 句柄。句柄对应的原文片段由 Python 按固定规则解析。
- 4.4 的 `evidence` 可写 `{"record_key":"R...","segment_id":"R...::head"}`，不需要 `quote`。`apply-answer-batch` 自动解析成准确原文引文并保存为标准 evidence。长文本句柄只允许用于 `plan-evidence --index-preview-sufficient` 已标记且未全文读取的记录；否则必须按计划 `show-record`。
- **模型禁止计算、估计或手指数第40字符、尾16字符、空格或换行位置。** 只选择 `index-page` 返回的句柄；全文读取后的普通 quote 原样复制并交给 `check-answer`。`check-answer` 通过后不复核字符。

## v0.5.28 执行闸门：禁止进入已知无效推理路径（最高优先级）

本节不是“建议节约时间”，而是步骤4的强制执行协议。**模型不得启动下列推理路径；一旦意识到自己正在做，立即丢弃该推断并回到指定权威输入，不得把禁止行为改写成一段自我解释。** 不要求模型在最终报告中描述这些被禁止的过程。

### A. 列角色与原始 dump：零推断

- **绝对禁止**从原始文本 dump、终端转储、Tab/空格数量、视觉排版或相邻文本位置反推 Excel 列、字段归属或单元格坐标。不得提出或比较“可能在 B/C/G/H 哪一列”等假设；不得为 `func1.7`、`NAN`、`INF` 等字样猜列归属。
- 列角色、记录角色、父级和坐标只接受 Python `prepare/index-page/show-record` 返回的结构化结果。`source_refs` 是来源坐标唯一依据。H+ 仍然完全不属于 Review。
- 若结构化结果已明确给出列角色/坐标：直接采用并继续，**不得回头核对 dump**。若结构化结果缺失或自相矛盾：将该具体结构问题标记为 `PENDING/blocked` 并说明缺失字段，停止该项；不得自行重建布局。
- 这条规则优先于任何“为了理解上下文再看原始输出”的冲动。原始 dump 不是备用证据源。

### B. Python 机械事实：先取结果，禁止预演和复算

- 涉及重复 ID、成员数量、父级、来源坐标、同文标记等机械事实时，**先调用对应 Python 命令，再阅读其返回值**。调用前不得在脑中或草稿中预数、预分类、估计组数；调用后不得逐项复核、二次计数或回 Excel 对照。
- 对重复 TP ID：需要进行语义筛选时，先调用一次 `show-mechanical-markers` 获取完整分页结果；随后只基于返回的组和索引预览做语义裁决。不得先从索引/原文手工数出重复组，再调用 marker“确认”；不得在 marker 后再次确认 ID、组数、成员、父级、坐标或文本相等性。
- marker 结果完整且源快照身份有效时，机械事实即视为已确认。若返回分页，按 offset 顺序读取到 `has_more=false`；每页只读取一次。仅工具明确报错、分页缺失或身份校验失败时才处理工具异常。

### C. 快速排除：单遍匹配，禁止犹豫循环

- 对协议已列明的普通拼写/命名笔误、编号跳号、通用词碰撞、无明确业务关联的挂载/字段差异，以及不改变对象/条件/ID 关系/测试意图的局部范围差异，按既有判例**一次匹配、立即 IGNORE、继续下一个候选**。
- 不得为这些明确排除项启动 `search-records`、`show-record`、父级补读或额外工具调用；不得逐项写“为什么不报”的长理由；不得在 IGNORE 后重新讨论是否值得报告。
- 只有索引中存在一条具体的反向证据，能够改变对象、条件、ID 关联或测试意图时，才离开快速排除路径进入正常裁决。仅仅“看起来可能有问题”“担心漏报”不是触发条件。
- 对既有规则没有覆盖、且确实可能改变结论的情况，允许一次正常裁决；若关键前提缺失且无法从现有权威数据获得，标记 PENDING，不进行无界求证。

### D. 污染/替换异常：定性后立即停，不研究生成机制

- 任务是判断 B–G 中是否存在系统性异常及其影响，不是破解文本变换算法。看到足以证明“多处一致异常、并非单个笔误”的独立样本后，立即锁定 finding。
- **禁止**推导字符级映射、词根映射、替换链、编码规律、变换顺序或完整密码表；禁止为了“确认规律”继续逐词试算。`rt→realtime` 等映射推测不属于 Review 交付物。
- Finding 只保留少量最有区分力的原文样本，说明异常现象、影响范围和对业务语义的影响。只有某一具体样本可能改变“系统性/偶发”定性时，才允许补充一条区分性证据；否则停止。

### E. `check-answer` 首轮写法：避免已知 Schema 返工

- `reason` 只写业务判断，不把原始 ID 当作句子主语或孤立标签，不在 `reason` 中裸列 `R000123`、`TP_...` 等 ID。参与方 ID 放入 `record_keys`，逐条证据放入 `evidence`；背景父级放入 `context_record_keys`。
- 若业务表达确实必须提及一个原始 ID，该 ID 必须同时作为真实参与方出现在 `record_keys` 并有对应合法 evidence；否则改用“该 Testpoint/该 Feature/该记录”等语义称谓，不要仅在 reason 中出现该 ID。
- 首次生成答案前只检查字段职责：参与方→`record_keys`，原文支撑→`evidence`，背景→`context_record_keys`，业务判断→`reason`。不得模拟 `id_only_in_reason` 正则或其他校验器；随后直接运行 `check-answer`，按其真实错误修复。

### F. 步骤4单遍执行纪律

1. 按既定顺序完成索引全覆盖；每页只读取一次。阅读每条记录时只做一次索引级风险筛选，不写正常项评语、不构建冗长逐条摘要。
2. 对每个风险候选立即赋予一个内部状态：`IGNORE`、`REPORT`、`PENDING` 或 `ONE_LOOKUP`。`IGNORE` 当场结束；`REPORT/PENDING` 当场锁定；`ONE_LOOKUP` 只允许一次定向读取，读取后立即转为前三者之一并锁定。
3. 已锁定的候选在 4.2、4.3、4.4 只复用，不重新评估。禁止跨阶段重新扫描、重新排序、重写裁决或复核机械事实。
4. 只有新读取到的、此前不可见且足以改变结论前提的证据，才可重开单个候选；必须记录“新证据 + 被改变的前提”。没有这两项，不得重开。
5. 4.4 只负责证据整理和答案落盘，不是第二轮语义 Review。除 `check-answer` 明确指出的字段/证据错误外，不重新审查已锁定 finding 的业务结论。


## v0.5.28 执行闸门：答案单写入、禁止映射推演与引用转储（高于历史兼容说明）

本节是硬约束。与本文较早版本的“可直接编辑 answer.json”表述冲突时，以本节为准。

### G. answer.json 唯一写入通道：禁止模型直接编辑

- **模型不得直接编辑、追加、覆盖、拼接或手工重建 `answer.json`。** 不得在文件头插入字段、在文件尾追加声明块、通过 PowerShell/文本编辑器/`python -c` 修改该文件。唯一允许的写入入口是 `apply-answer-batch`；由该命令在 Python 中读取既有 JSON object、按字段白名单合并并原子写回。
- `answer.json` 在 `prepare` 时已经完整预置顶层声明默认值（包括 `status=blocked`、`reviewed_all=false`、`checks`、`global_check`、`limitations` 和 `findings`）。**禁止重新添加这些已有键**。需要更新顶层完成声明时，在同一个 `answer.batch.input.json` 中使用 `declaration` 对象；finding 内容放在 `updates` 数组。一次 batch 同时提交两者。
- 推荐输入形状：`{"declaration":{"status":"complete","reviewed_all":true,"checks":{"duplicate":"done","conflict":"done","historical_remnant":"done"},"global_check":"done","scope_notes":"...","conclusion":"...","limitations":[]},"updates":[...]}`。未完成时按真实情况填写 `partial/blocked`、`reviewed_all=false` 和实际已审查范围；不得为了通过校验虚报完成。
- 所有最终 finding 的 `reason/evidence/conditions_comparison` 与顶层声明必须在同一个 batch 文件中一次性准备、一次性调用 `apply-answer-batch`。只有输出预算确实不足才拆批；顶层 `declaration` 放在最后一批，且只提交一次。
- `apply-answer-batch` 对 batch 输入本身执行重复 JSON key 拒绝；若返回 duplicate-key 错误，只修 `answer.batch.input.json`，不要查看/编辑 `answer.json`，不要调用 PowerShell 查看文件尾部，也不要嵌套启动 shell。成功后程序自动 checkpoint。
- `answer.json` 只允许 Python 工具写入。模型不得为了查看默认字段而读文件尾部或根据截断的前2000字符推断其余内容。确需诊断时调用一次 `inspect-answer`，其结构化摘要覆盖完整文件；不使用 `Get-Content -Tail`、`Select-String`、终端 dump 或手动行号定位。

### H. 禁止字符映射研究与 dump 证据回流

- 对任何看似污染/替换的字符串，只允许判断“是否存在一致的文本异常、影响哪些业务语义”。**禁止在 thinking、草稿、工具参数或报告中推演 `rt→realtime`、`eZ→before` 等字符/词根映射**，也不得以“快速验证”为由试算第二个词。
- 用户消息、终端日志、原始文本 dump、截断的 JSON 预览只可作为问题描述，**不得成为列角色、字段归属、记录关系、covergroup/coverpoint 或 finding 的证据**。证据只能来自本次 RUN 的结构化 `index-page/show-record`、Python marker 和已验证的 source_refs。若用户 dump 与结构化结果看似冲突，忽略 dump；结构化来源缺失时标记 blocked，不自行推断。
- 不引用 H+ 或 dump 中的任何名称作为判断依据；不得把“差点使用后又排除”的过程写入报告。

### I. 单次裁决与单次成稿：禁止脑内预演后重复落盘

- 每个候选只允许一次业务裁决；首次裁决记录 disposition/status/priority/group_key 后立即 LOCKED。R 类边缘描述、F 归组等不得在 P3/IGNORE 或不同 group 之间反复切换。若无法证明应报告，按既有阈值一次选择 IGNORE 或 PENDING，不通过重复思考追求确定感。
- 4.4 禁止先在 thinking 中逐条完整撰写 11 个 finding 的 evidence/conditions_comparison，再把同一内容重新写入 `answer.batch.input.json`。**唯一正式成稿位置就是 batch 文件**：读取证据后直接一次组织并写入文件；在写文件前只允许做字段级短计划（finding_key→record_keys→evidence来源），不得生成第二份自然语言终稿。
- batch 写入后不在对话/思维中逐条复述或重新审查；只运行 `apply-answer-batch` 和 `check-answer`。`valid=true` 后立即 `finish`。

## 4.1 索引级初筛与候选发现（只发现，不裁决）

1. 进入步骤4后先读本协议，再读 `RUN/review.txt` manifest。执行一次 `index-status`，按页码顺序每页只调用一次 `index-page --page N --page-size 50`，覆盖全部 primary/context 索引项。
2. 每条正式 B–G 记录只做一次索引级风险筛选。只问“是否有值得进入4.2的具体风险信号”，正常项不写摘要、不做长篇解释。可使用索引中可见的 role、parent_key、raw_id、source_refs、text_preview 和 Python extra_preview。
3. 4.1 只允许 `index-status`、`index-page` 与最终 `save-candidate-ledger`。程序在本阶段拒绝 `search-records`、`show-record`、hints、markers 和结构疑点工具；不得为长文本提前全文展开。
4. 4.1 唯一产物 `candidate-ledger.input.json`：

```json
{
  "schema_version": "whole-candidate-ledger-input/1",
  "candidates": [
    {"candidate_key":"C0001","signal":"possible_conflict","record_keys":["R000019","R000024"],"trigger":"同一对象的条件描述存在差异"}
  ]
}
```

`candidates[]` 每项只能有 `candidate_key/signal/record_keys/trigger`。`signal` 只能是 `possible_duplicate`、`possible_conflict`、`scope_mismatch`、`id_reuse`、`historical_remnant`、`text_anomaly`、`structural_risk`、`other`。`trigger` 最多120字符。不得出现 `finding_key/type/status/priority/group_key/disposition/reason/evidence/quote/conditions_comparison` 等后续字段。无候选时写 `candidates: []`。

```text
python "WF/scripts/vfl_small.py" --run "RUN" save-candidate-ledger --input "RUN/candidate-ledger.input.json"
```

Python 验证 `index-status` 恰好一次、全部索引页按序恰好一次、页数/键集合与不可变 Whole 包完全一致，并拒绝越权字段。保存成功后自动进入4.2。索引覆盖验证失败时不得手工补造覆盖记录；按程序返回的具体缺页在当前4.1补读一次。

## 4.2 候选语义裁决与锁定（唯一业务裁决阶段）

1. 只有 `candidate-ledger.json` 已保存后才进入本阶段。此时调用一次 `show-review-hints`；重复 TP ID 需要语义判断时调用 `show-mechanical-markers`，结构疑点数量大于0时调用 `show-structural-pending`。这些材料是补充线索，不是穷尽清单。
2. 本阶段允许 `search-records` 与 `show-record`。每条记录在4.2最多全文读取一次；已返回的原文直接复用，不重复读取。只对具体候选或能说明业务关联的补充候选检索。若 hints/search 发现了4.1未列出的风险，可放入 `additional_candidates`，不得回到4.1重扫。
3. 每个候选只裁决一次：`REPORT`、`PENDING` 或 `IGNORE`。先判断是否值得报告，再确认必要证据，随后一次确定 status/priority/归组。`IGNORE` 不写理由；`REPORT/PENDING` 关联一个 `finding_key`。一个 Finding 可以被多个候选共同引用。完成保存后不允许无实质新证据重开；裁决后不回看。
4. 4.2 唯一产物 `candidate-decisions.input.json`：

```json
{
  "schema_version":"whole-candidate-decisions-input/1",
  "additional_candidates":[],
  "decisions":[
    {"candidate_key":"C0001","disposition":"REPORT","finding_key":"F0001"},
    {"candidate_key":"C0002","disposition":"IGNORE"}
  ],
  "findings":[
    {"finding_key":"F0001","type":"conflict","status":"suspected","priority":"P2",
     "record_keys":["R000019","R000024"],"context_record_keys":[],"reason":"同一对象条件描述存在差异"}
  ]
}
```

- `additional_candidates` 与4.1候选使用相同字段，仅用于本阶段新发现的候选；没有新增时写 `[]`。
- `decisions` 必须对初始+新增的每个 `candidate_key` 恰好给出一次终态决定。`IGNORE` 只能包含 `candidate_key/disposition`；`REPORT/PENDING` 只能包含 `candidate_key/disposition/finding_key`。
- `findings` 每项只能包含 `finding_key/type/status/priority/record_keys/context_record_keys/reason`。`reason` 是≤64字符的短业务假设，不是终稿。禁止 evidence、quote、conditions_comparison、recommendation、questions 或长篇说明。
- `PENDING` 必须对应 `status=pending_review`；`REPORT` 对应 `definite` 或 `suspected`。多个候选引用同一 finding_key 时，必须映射到同一 disposition。每个 Finding 至少包含一个关联候选中的 record_key。
- 所有候选必须被决定；每个 Finding 必须被至少一个 REPORT/PENDING 候选引用。程序拒绝缺项、重复裁决、孤儿 Finding、越权字段和非法状态组合。

```text
python "WF/scripts/vfl_small.py" --run "RUN" save-candidate-decisions --input "RUN/candidate-decisions.input.json"
```

保存成功后 Python 写入不可变 `candidate-decisions.json`，自动进入4.3。此后不得改变 Finding 数量、类型、状态、优先级、参与方、短 reason 或归组。无候选时 `decisions: []`、`findings: []`。

**单次裁决与停止规则：** 普通笔误、编号跳号、命名风格、测试子集包含关系（例如测试 0、2 被测试 0、1、2 完全覆盖）、不同模块仅通用词碰撞等既有快速排除项一次 IGNORE。污染异常只用少量代表样本定性，禁止逆向推导替换映射。只有具体未见信息可能改变对象/条件/测试意图/父级作用域时才补查；补查后必须裁决。不得为了确定感反复改 status/priority 或重新归组。

## 4.3 Finding 身份绑定与持久化（只绑定，不裁决）

4.3 不再由模型重新写一遍 Finding。Python 从4.2锁定的 `candidate-decisions.json` 自动生成骨架。模型只提交身份映射：

```json
{
  "schema_version":"whole-findings-persist-input/1",
  "record_identity":{
    "R000019":{"raw_id":"从index-page复制","role":"testpoint","parent_key":"R000010","source_refs":{"Sheet1":["G19"]}},
    "R000024":{"raw_id":"从index-page复制","role":"testpoint","parent_key":"R000010","source_refs":{"Sheet1":["G24"]}}
  }
}
```

`record_identity` 必须且只能覆盖所有锁定 Finding 的 `record_keys/context_record_keys` 并集。每项只允许 `raw_id/role/parent_key/source_refs` 四字段，必须逐字复制自 index-page；无值按权威结果保留 null/空值，不补造。输入不得包含 `findings` 或任何业务裁决字段。

```text
python "WF/scripts/vfl_small.py" --run "RUN" save-findings-draft --input "RUN/findings.persist.input.json"
```

Python 校验身份绑定，从锁定决策自动生成 `findings.draft.json`（schema `whole-findings-draft/3`）及 `answer.json` 骨架，并记录 `candidate-decisions.json` SHA-256。成功后自动进入4.4。身份映射错误只修输入文件再重试；一旦骨架保存，禁止任何身份/业务字段修复。保存后发现错误需新建 RUN，不在当前 RUN 重新裁决或重写骨架。

## 4.4 证据整理与最终答案（只成稿，不新增发现）

1. 只处理已锁定并持久化的 `findings.draft.json`。程序校验其与 `candidate-decisions.json` 的哈希绑定；`apply-answer-batch` 同样校验 answer.json 的 Finding 参与方/type/status/priority 未被手工修改。
2. 先调用一次 `plan-evidence`，跨全部 Finding 去重 primary/context record_keys。只读取计划中的长正文；4.4 的 `show-record` 仅允许读取 evidence-plan 中的 primary/context keys；同一 record_key 在4.2/4.4全流程最多全文读取一次，不允许 search-records 或任意新记录检索。
3. `index-page` 的每条索引项含 `preview_segment_ids`。短文本提供 `full`，长文本提供 `head`/`tail`。长文本若可见片段已足够，使用 `plan-evidence --index-preview-sufficient R...`，batch evidence 直接写 `{ "record_key":"R...", "segment_id":"R...::head" }` 或 tail；不要填写 quote，不要计算字符边界。Python 自动提取原文并写入标准 evidence。若可见片段不足，则按计划 show-record，再复制真实连续 quote。
4. 最终 reason、conditions_comparison、possible_explanations、questions、recommendation 只在 `answer.batch.input.json` 正式组织一次；不要先在 Thinking 中写完整终稿再重复落盘。参与方/status/priority/type 不允许在4.4修改。
5. 所有 Finding 和顶层 declaration 尽量同一个 batch，调用一次 `apply-answer-batch`。程序自动合并、checkpoint。不得直接编辑 answer.json。`check-answer` 通过后立即 finish。
6. 如果4.4发现此前未见的实质证据，足以改变某 Finding 的业务结论/参与方/status/priority：停止当前答案写入，不在4.4修改锁定结论；保留当前 RUN，并以新证据启动新 RUN 完整复审。不得将“新证据”当作反复犹豫的借口。

**补充读取与临时脚本边界：** `text_truncated=true` 只表示有省略、只表示预览存在省略，不自动构成全文读取理由；仅当被省略内容可能改变对象/条件/测试意图或必须引用的证据无法从可见片段取得时，才按 evidence-plan 定向 `show-record`。不要为一次性字段修改创建临时 Python 文件；确需短期脚本时只允许放在当前 RUN 的系统临时目录，执行后清理，不纳入交付 ZIP。

## 4.5 最终预检与定向修复

第一版完整 `answer.batch.input.json` 经 `apply-answer-batch` 写入后立即执行：

```text
python "WF/scripts/vfl_small.py" --run "RUN" check-answer --answer "RUN/answer.json"
```

- `check-answer` 自动关闭4.4并启动4.5。
- 首轮预检可以零错误，也可以有错误；两种情况均正常。不规定错误比例，不得人为制造错误，也不得为了首轮零错误而延迟预检。
- `valid=false` 时先按错误类型分流，不得默认补读记录：
  - `apply-answer-batch` 对batch重复键/JSON语法的拒绝：用 `inspect-answer --answer RUN/answer.batch.input.json` 定位并修复batch，再apply；不补读原文。
  - `check-answer` 若报告 `answer.json` 的 `duplicate_json_key/invalid_json/invalid_answer_root`：这是Python独占写入文件损坏的异常，只调用一次 `inspect-answer --answer RUN/answer.json` 诊断；不得手工修复，保留原RUN并新建RUN。
  - `invalid_json`：按 `parse_error.line/column` 修复 `answer.batch.input.json` 语法并重新调用 `apply-answer-batch`；不需要读取原文。
  - `invalid_answer_root`：batch 输入必须是 JSON object，且 `updates` 为数组；修复 batch 文件后重试，不需要读取原文。
  - `quote_not_found/evidence_missing/unquoted_involved_record/unknown_evidence_record`：只针对报错 `record_key` 定向读取或使用已读取原文，不扩展到无关记录。
  - `invalid_status_priority/validation_error`：按 `code/detail/fix_hint` 修字段；不读取原始记录或脚本源码。
- `limitations` 类型错误：必须改为 JSON 字符串数组；无已知限制用 `[]`，一项用 `["未完成原因"]`，多项按多个字符串元素填写。不得用单个字符串代替数组；只修字段，不补读记录。
  - `preflight_failed`：先检查 batch 输入 JSON；必要时调用一次 `inspect-answer` 诊断 answer.json，再检查 bundle、任务或规则身份；禁止盲目补读20条记录。
- `inspect-answer` 是只读诊断，不替代 `check-answer`；它展示重复键路径、JSON 语法位置和标准解析器实际生效的顶层值（重复键时后值覆盖前值，仅用于诊断，答案仍被拒绝）。
- `finish` 也使用同一严格 JSON 读取器；即使跳过 `check-answer`，重复键答案也不能提交。
- `valid=true` 后直接 `finish`，不再脑内复算引文、正则、枚举或 JSON 规则。禁止把“一次预检/finish 就通过”当作目标；预检是低成本迭代接口。
- 预检验证格式、来源和声明，不证明业务结论正确。

## 运行指标

`retrieval.metrics.json` 记录索引页访问/覆盖/返回UTF-8字节、候选提示读取、机械标记读取、搜索次数、命中数、全文读取次数、唯一全文展开记录、全文返回字符数/UTF-8字节、父级全文展开，以及 evidence-plan 调用数、主/上下文唯一记录数、待读取长正文数和批次数。`answer-edit.metrics.json` 记录批量编辑次数、更新 finding 数、evidence 数和自动 checkpoint 次数。上述均为程序可观测指标，不等于模型 Token；只有本地 Agent/模型平台日志能给出真实 prompt/completion token 与纯 API 时长。

## Python 机械标记：重复 Testpoint ID

`show-mechanical-markers` 命令按页返回当前 Whole 包内全部已确认正式 Testpoint 重复 ID 组；这些组不在 `review.txt` 初始 manifest 中，也不受 A/B/C/D 候选显示上限影响。每组提供 `raw_id`、全部 `record_keys`、来源坐标、父级关系、`same_parent` 和 `same_text_exact`。

- `same_text_exact=true`：所有非空描述逐字符完全相同（空格、换行、大小写均参与比较）。这是文本事实，不自动等于语义重复；还需结合父级、适用条件和测试意图。
- `same_text_exact=false`：所有成员均有描述且至少一处不同。这不自动等于 ID 冲突或必须改名；需判断是否有意复用、测试对象/范围是否不同。
- `same_text_exact=null` / `text_comparison_status=incomplete`：至少一条描述为空，不能用文本比较作语义结论。
- `show-mechanical-markers` 返回的 `raw_id`、成员 `record_keys`、父级、来源坐标、`same_parent`、`same_text_exact` 是 Python 对本次 Whole 数据包计算出的机械事实；**直接信任这些字段，不回到原始 Excel 逐组人工核验，不数 Tab、不再次确认 ID/父级/坐标/逐字相等结果。** 只有工具输出彼此矛盾或源快照身份校验失败时，才报告程序/数据异常。
- Python 已在 HTML 的 P2「重复ID」区块报告字面重复事实，模型不得另报相同的机械重复 ID finding。`show-mechanical-markers` 不是要求模型为每个重复组都写一条语义 finding；只用标记元数据和索引页预览做一次语义风险筛选。没有独立业务风险的组到此为止。
- 只有某组存在独立语义疑点（例如相同 ID 对应明显不同测试意图，或相同父级/条件下重复测试意图）且索引预览不足以判断时，才定向读取该组必要的 `show-record`。不得为确认“Python 确实找到了重复 ID”而重读成员原文。`same_text_exact=true/false` 仍不是语义结论；父级/条件差异只在可能改变测试意图时才深入。
- 机械标记不重复复制每条完整描述，完整原文保存在本地 Whole 包；按上述触发条件定向读取，避免对所有重复组统一全文展开。

## 避免无效 Thinking

| 无效动作 | 正确替代 |
| --- | --- |
| 4.1 提前裁决、写 Finding 或预演证据 | 只产出 Candidate Ledger；裁决只在4.2，骨架只在4.3，证据只在4.4 |
| 4.1/4.2 在 Thinking 中完整预写最终 reason/evidence | 当前阶段只产出当前 Schema 文件，后续阶段不得重复生成前一阶段产物 |
| 为找引文重读全部材料或凭工作记忆重建 | 按 `record_key` 调用 `show-record` 定向取原文 |
| 将所有完整记录一次性放进模型上下文 | 先读 `index-status`，通过 `index-page` 分页扫描全局 record_index，再调用 `search-records` / `show-record` 按需获取 |
| 脑算 quote 子串、双空格、尾随空格、换行 | `check-quotes` 或最终 `check-answer` 机械校验 |
| 脑补 `_literal_id_mentioned` 正则或类型/优先级枚举 | 按业务选择字段，交给 `check-answer` 返回结构化错误 |
| grep/read `vfl_jobs.py`、`vfl_review.py`、`render_html.py` 逆向工程 | 使用公开命令和错误提示；只有工具真实崩溃且错误不足以定位程序故障时才定向排障 |
| 因 hint 未列出或候选截断而无限扩展搜索 | 只按具体风险迹象触发有界补查 |
| 为追求第一次预检通过而预演整份校验器 | 先保存、先预检、按定位修复；错误比例不是目标 |
| 同一候选无新证据反复改状态/优先级（如 suspected↔definite、P1↔P2） | 按单次裁决顺序定性、定级并 LOCKED；只有实质新证据才重开 |
| 对每个被排除候选写长篇“为什么不是问题” | 只在内部标记 IGNORE；不改变对象/条件/ID 关联/测试意图就停止 |
| 为确认 Python 重复 ID 机械标记而逐组打开原始 Excel/重读成员 | 信任 marker 的 raw_id、成员键、父级、坐标和 same_text；只筛选独立语义风险 |
| 索引页已完整显示短文本，仍 show-record 只为复制 quote | 直接从 `text_truncated=false` 的索引预览复制连续原文 |
| 手工数引文字符、空格、换行，或为 quote 再读一次全文 | 原样复制短引文，交给 check-answer/check-quotes 机械校验 |
| 为 `type`、`title` 或字段枚举是否可接受反复猜测 | 使用当前契约示例字段；`type` 用非空字符串及既有类别名，`status`/`priority` 用已列固定值；立即预检 |
| 重新推导已明确写出的规则（如测试值集合包含关系） | 直接套用本协议/consistency-review 的判例，不重复证明 |
| 考虑 H+ 是否能解释 B–G 冲突 | H+ 是绝对排除范围，不读取、不推理、不讨论 |

## 结束条件

- 全部声明范围内 B–G 记录均已完成索引级初筛；所有长文本、信息不足项及候选/风险触发项均完成必要业务比较；只有索引预览截断或缺失信息可能改变判断时才展开全文。高风险补查按触发项完成，或如实标记未完成范围。不得将未展开的长文本说成已完成全文语义确认。
- 已保存 findings 骨架；全部实际发现已分组并有真实参与方。
- 每个实际涉事 `record_key` 有独立有效引文；最终 `check-answer` 返回 `valid=true`。
- `reviewed_all/status/checks/global_check/scope_notes/conclusion/limitations` 与真实执行情况一致，然后调用 `finish`。
- 不为正常项生成证明或 finding；不把候选索引遗漏当成检查遗漏，也不虚报 Whole 完成。

**计时边界：** 4.1 由程序自动启动；`save-candidate-ledger` 自动进入4.2，`save-candidate-decisions` 自动进入4.3，`save-findings-draft` 自动进入4.4；第一次 `check-answer` 自动进入4.5。4.4 计入证据提取、分批保存和最终答案组织，不包含 4.3 之前形成发现骨架的思考。所有阶段均为 Agent 墙钟跨度，不等于纯模型推理时间。
