# ≤1000行内部评审：B–G 唯一 Review 范围（v0.5.30）


## 本次 VFL Review 的绝对列范围（优先于旧版 H+ 通用说明）

- **只评审 B–G 列**：B/C=一级 Feature 与可选描述；D/E=二级 Feature 与可选描述；F/G=Testpoint 与可选描述。A 列仅作表头定位/计划及备注辅助，不参与语义审查。
- **H 列（含）以后完全不在 Review 范围内**：无论空白、填值、表头不一致、名称不规范、公式、隐藏、数据矛盾，一律不映射字段、不核查、不比较、不建立候选、不作为结构异常、不要求用户确认。模型不得为它们解读类型、Ver、阶段、用例或覆盖元数据，也不得据其推断版本/模式/状态。
- Python 可以原样捕获并保存完整原始 Excel，并在 HTML 的只读“原始 VFL 表格”中显示 H+ 单元格；这是**原始资料展示而非 Review**，不能生成 H+ 评审结论。
- **布局确认强制停止条件**：B–G 表头、列角色和基本区域确定后，立即停止分析表格格式。无需校验任何 H+ 字段；不得根据制表符、导出文字行号重数列。Python 匹配标准 B–G 表头且无真正结构歧义时自动确认，不进入模型布局推理；异常时仅检查 B–G 相关窗口。
- B–G 原文中若直接提到了适用版本、模式或条件，仍属于 Review 证据；**不得从 H+ 读取或补全这些信息**。

只用于现有Excel的文档内部评审。无设计规格时不判断实际设计正确性或Corner完整性，不修改原Excel。无需加载其它能力全部文件。

## 1. 提取并核查布局

WF为本入口目录，RUN为新的持久目录，均替换为实际路径。

```text
python "WF/scripts/vfl_small.py" --run "RUN" prepare "input.xlsx"
```

程序全量提取全部工作表，包括隐藏表/行/列、公式与缓存、合并及原始来源。标准 B–G 模板自动确认时不需要模型阅读布局材料；其他情形仅阅读 `layout-summary.txt` 和 `mapping.draft.json`；**不要默认读取 300–1000 行的完整 `layout.txt`**，完整布局文件保留在本地，只有表头/区域/合并等证据不足时才定向查看。不要再读source_catalog、全部源窗口或脚本源码。layout显示结构单元格和F/G缺失；正式记录正文不在初始review.txt全量展开，而以短预览进入record_index，完整G正文按需由show-record读取，索引预览不等于已完成全文语义评审。移列/无法确认时用 `vfl_excel.py inspect --sheet ... --start ... --end ... --out ...` 定向补读；必要时才读取 parser 的 parsing-rules.md/header-baseline.md。

**v0.5.12 自动确认失败原因协议：** `prepare` 结果新增 `auto_core_layout_reject_reasons`（结构化数组）、`auto_core_layout_reject_reason_count` 和 `auto_core_layout_reject_reason_counts`；`layout-summary.txt` 同步携带相同的拒绝原因及非阻断合并示例。若 `auto_core_layout_confirmed=false`，**仅按拒绝原因中的工作表/坐标或合并范围定向核查**，不要重新猜测 `false` 的来源，更不要因 `mapping.draft.json` 的 `confirmed=false`、工作表 `candidate` 状态或文本显示行数再次检查完整布局。缺少具体原因时应报告诊断不足，不要自行发明失败理由。拒绝原因最多展示前24条，`count` 和分类型统计保留总量；若被截断，不得声称所有异常都核对完。

**合并判定边界：** A列锚定、仅占单个数据行且该行 B–G 没有独立结构内容的标题/备注横向合并（如 `A4:E4`）属于**非阻断**，原值照常保留；数据区 B/C/D/E 单列纵向父级/描述合并也非阻断；VFL 区域以外或纯 H+ 合并直接忽略。只有跨越真实 B–G 角色/TP 边界的合并（如 `F10:G10`）、涉及多行且不能视为普通标题的合并、B–G 结构公式、标准表头/列映射不匹配才产生带来源位置的拒绝原因。H+ 任意内容仍完全不参与 Review。

标准 B–G 自动确认时直接运行 `review --auto-core-layout`，不要重新理解表头；只有无法自动确认的布局才用下方 `--confirm-layout` 提交 B–G 核查依据，程序保存confirmed映射；有差异只写小份layout-edits.json，不重抄整份草稿。复杂布局也支持模型核查后另存 `mapping.confirmed.json`。保留程序产生的source_sha256/regions/columns；填写basis、sheet_discovery.status及识别依据，最后设置confirmed=true。确认是模型有证据的判断，无需另向用户索要常规确认。

**进度监控：** 从 `prepare` 开始，自动生成 `RUN/progress.html` 和 `RUN/progress.json`。可随时用浏览器打开进度页（每4秒刷新），或在另一个终端执行 `python "WF/scripts/vfl_progress.py" --run "RUN" watch`。六阶段与失败重试规则见 [计时协议](progress-monitoring.md)。标准 B–G 在 `prepare` 后由 Python 自动完成步骤2；只有核心结构异常时由 Agent 核对，下一次 `review` 结束手工确认的步骤2。

**快速确认原则：** 标准 B–G 核心表头匹配且无 B–G 结构公式或相关合并歧义时由程序自动确认。**G-only（F 空、G 有描述）及 C/E-only 都不是布局确认的失败条件，模型不得为其重新核对表头、mapping 或行号。** 否则模型只核对 B–G 真实结构阻断并提交 `--confirm-layout`；不得逐行质疑“D所在行B空”、“F所在行D空”或可选描述为空。**C-only（B 空）、E-only（D 空）一律按作者自定义标志/补充说明保留为辅助备注，统一在报告中低优先级“待用户确认”展示，模型不用逐项判断到底是 `func1.6`、章节号还是分组注释；不能把它们视为结构错误或影响后续父级。只有显式证明阅读分组时才做 `reading_group` override。G-only（F 空）默认按作者可能漏填 Testpoint ID 的单侧说明保留，**无需模型判断独立 TP/续写/附注**；不影响布局、后续父级或其他条目 Review，原值与坐标在 HTML **P3 待用户确认**中展示。仅有用户明确授权且提供依据时，才可另行确认其角色并使用既有独立 TP/续写映射机制；未确认之前不计入已确认 Testpoint，也不能宣称该行已完成语义 Review。**

核查要点：
- 所有候选页均反馈；vmm_planner名称不能代替内容核实。无候选不等于不存在，未知布局保留受限。
- **常见树状布局（直接确认，不逐行猜测）**：A列通常只是计划/标题/备注/补充信息，不创建正式Feature；B/C一级Feature、D/E二级Feature、F/G同一Testpoint，C/E/G是可选描述，F不是正式三级Feature。B5出现一级后，后续D6、D15、D20即使B空也继承B5；B30出现新一级则下级切换到B30。F列同理继承最近有效D列二级父级，D/B在同一行空白不等于缺父级。新B清旧D，新D不清B；A列补充信息和普通空行不清父级。F有值G为空仍计Testpoint并提示缺描述；**G-only 缺 F 时保留并报告为 P3 待用户确认**，不阻塞自动确认，不要求 Agent 分析该行，也不计入已确认 Testpoint。只为真正异常检查窗口；移列时改映射，不依赖FL_/TP_前缀。详细规则与示例见 `vfl-structure-parser/references/header-baseline.md`（只有特殊布局需要展开阅读）。
- 标题/表头/备注可设row_overrides的auxiliary，但不能吞掉同一行的Testpoint。全局备注即使auxiliary也保留原文，适用范围不得凭空扩大。
- E描述列阅读小类：有证据时设reading_group，不增加三级Feature；**默认不要求模型为 E-only/G-only 做这项判断**。仅用户后续提供明确证据并要求确认时，续写才设 continuation 并引用真实目标；G-only 证实独立 TP 后才设 independent_testpoint。每个override写reason；不能确定就保留未知，不强计数。
- **H 列（含）以后全部忽略，不建立 `field_columns`，不解释版本/类型/阶段/用例/覆盖等任何内容，也不因为有值或表头不匹配而核查。`field_columns` 必须为空。**
- 新一级清旧二级，新区域重置父级；缺父级不虚构。合并、公式、三级或复杂结构超出适配器时走既有导入协议，不能强套模板。隐藏不等于移除。

## 2. Whole v0.5.30 阶段隔离

**最高优先级：** 4.1只发现候选；4.2唯一业务裁决；4.3只提交身份映射、由Python生成Finding骨架；4.4只整理证据与最终答案；4.5只做机械预检。阶段专属Schema和程序状态机优先于任何旧版流程描述。每个阶段只有一个产物，保存命令自动推进；Agent不得手工调用 `vfl_progress.py substage` 跳阶段。**无实质新证据不得重开锁定候选，裁决后不回看。**

标准布局可直接运行 `python "WF/scripts/vfl_small.py" --run "RUN" review --auto-core-layout`，不需要布局模型核查。自动确认不可用时才使用 `--confirm-layout`；无 B–G 差异时省略 `--edits`。`--confirm-layout` 表示模型实际核查后的确认，不是用户额外审批，也不是程序自动判定正确。复杂映射用 `review --mapping "RUN/mapping.confirmed.json"`。

程序完成结构恢复、来源对账、行数路由、一个Whole任务和答案骨架；≤1000行无预算预检；>1000行返回large时，改用 `review-execution.md` 的Large流程，不重新提取。Whole仍是单个模型评审任务，不拆分模型请求。`progress.html` 自动记录步骤4 Agent墙钟跨度；它不等于纯模型API时间。

### 4.1 索引级初筛：只发现，不裁决

- 先读 `whole-review-efficiency.md`，再读 `review.txt` manifest。调用一次 `index-status`，按页码顺序每页只调用一次 `index-page`，完整覆盖所有 primary/context 索引项。
- 对每条正式 B–G 记录只判断是否出现值得进入4.2的具体风险信号。正常项不写摘要、不逐条解释；候选只保留 `candidate_key/signal/record_keys/trigger`。
- 本阶段只允许 `index-status`、`index-page` 和 `save-candidate-ledger`。禁止 `search-records`、`show-record`、hints、markers、结构疑点工具；禁止写Finding、status、priority、group、evidence、quote、最终reason或conditions_comparison。
- `candidate-ledger.input.json` 必须符合 `whole-candidate-ledger-input/1`。保存后由Python验证所有索引页已按序完整读取、record_key有效、无越权字段，并自动进入4.2。

```text
python "WF/scripts/vfl_small.py" --run "RUN" index-status
# 按 index-status 返回的 page_count，逐页读取一次；以下仅示例第1页
python "WF/scripts/vfl_small.py" --run "RUN" index-page --page 1 --page-size 50
python "WF/scripts/vfl_small.py" --run "RUN" save-candidate-ledger --input "RUN/candidate-ledger.input.json"
```

### 4.2 候选语义裁决：唯一业务判断阶段

- 只有 `save-candidate-ledger` 成功后才进入本阶段。此时读取一次 `show-review-hints`；需要重复TP ID语义判断时读取 `show-mechanical-markers`；存在结构待确认项时读取 `show-structural-pending`。
- 只有4.2允许 `search-records` 和 `show-record`。每个record_key全流程最多全文读取一次；已读原文复用，不重复读取。hints/search发现4.1未列出的风险，可放入 `additional_candidates`，不回到4.1重扫。
- 每个候选恰好裁决一次：`REPORT/PENDING/IGNORE`。先判断是否值得报告，再做必要证据核对，随后一次确定status、priority和归组。保存成功后锁定；无实质新证据不得重开。
- `candidate-decisions.input.json` 必须符合 `whole-candidate-decisions-input/1`。每个候选必须恰好有一个终态决定；Finding只写短业务假设（reason≤64字符），不写引文、conditions_comparison或最终报告段落。保存后Python锁定决策并自动进入4.3。

**语义裁决规则（只在4.2执行）：**

- **重复：** 同对象、同适用条件、同意图且等价、无已知区别，才是明显重复；条件缺失则疑似。
- **冲突：** 同对象同属性、相同或明确重叠条件下不能同时成立，才是内部冲突。空白版本不等于所有版本，缺失条件不等于相同条件。
- “仅允许0、2”与“允许0、1、2”可能冲突；“测试0、2”与“测试0、1、2”只是覆盖包含关系，不能据此定重复/冲突。
- B–G正文明确描述的不同版本/模式/entry_type/测试目的可以解释差异。旧记录已移除不直接构成当前冲突；行号靠后不证明更新。历史遗留只报有替代迹象且未清楚分状态的疑似项，不决定删除哪条。
- 普通拼写/命名笔误（如noraml/normal、MANGER/MANAGER）、编号跳号、覆盖集合包含关系、不同模块仅通用词碰撞（如saw/realtime/screen/TIB/latitude）、context/primary仅词面相似（如MULTI_screen与CMD ContextId）且无业务关联证据时，一次IGNORE，不逐条论证。C/E中的funcX.Y是作者辅助标记，不重建列角色/数Tab；H列及以后绝对不读取、不推理、不讨论。
- **重复Feature ID：** Python按解析好的 `role=feature`、层级和raw_id自动归组并在报告中输出机械事实。模型不重报相同事实；只有正文另有语义重复/冲突才独立报告。C/E单侧作者备注不属于Feature ID。
- **重复Testpoint ID：** Python marker提供完整成员record_keys、来源坐标、父级和same_text_exact；模型不重报机械重复事实，只判断独立语义重复或ID复用/冲突。`same_text_exact=true` 不自动等于语义重复，false不自动等于ID冲突；结合父级、条件和测试意图判断。
- **结构待确认：** Python在HTML中统一列出B有ID但C未写、D有ID但E未写、F有ID但G未写、C/E/G作者辅助内容，以及沿解析父级树无已确认后代TP的Feature。这些不是模型语义Finding；不得重读Excel、数Tab、猜列角色或重复报告同一机械事实。
- 默认P1用于证据充分的内部冲突或解析阻断，P2用于疑似冲突/重复、重复ID及影响计数归属的疑点，P3用于一般缺字段和提醒。priority与definite/suspected/pending_review结论强度分开。

### 4.3 Finding身份持久化：只绑定，不裁决

- 只提交 `findings.persist.input.json`，schema为 `whole-findings-persist-input/1`，仅包含 `schema_version` 与 `record_identity`。
- `record_identity` 必须逐项绑定所有锁定Finding的primary/context record_key，字段仅 `raw_id/role/parent_key/source_refs`，逐字复制自权威index-page。不得提交findings、status、priority、reason或participants。
- Python校验身份映射，从锁定的 `candidate-decisions.json` 自动生成 `findings.draft.json` 和 `answer.json` 骨架，并绑定Candidate Ledger/Decisions SHA-256。成功后自动进入4.4。身份错误只修输入映射后重试；骨架保存后不可修复，必须另起RUN。

```text
python "WF/scripts/vfl_small.py" --run "RUN" save-findings-draft --input "RUN/findings.persist.input.json"
```

### 4.4 证据整理与最终答案：只成稿，不新增Finding

- 只处理锁定并持久化的Finding。先调用一次 `plan-evidence`，跨所有Finding去重primary/context record_keys。4.4禁止 `search-records`；`show-record`仅可读取evidence-plan列出的primary/context keys，且同一记录跨4.2/4.4最多全文读取一次。
- `index-page`/`plan-evidence`返回 `preview_segment_ids`：短文本为`full`，长文本为`head/tail`。预览足够时用 `plan-evidence --index-preview-sufficient R...`，batch evidence直接写 `{ "record_key":"R...", "segment_id":"R...::head" }`；Python自动解析精确原文。不得手数第40字符、尾16字符、空格或换行。预览不足才按计划show-record并原样复制真实连续quote。
- 最终reason、conditions_comparison、possible_explanations、questions、recommendation只在 `answer.batch.input.json` 正式写一次；不得在Thinking中预演完整终稿再重复落盘。参与方/type/status/priority/归组已锁定，4.4不得修改；新证据实质推翻业务前提时保留当前RUN并另起新RUN。
- 所有Finding updates与顶层declaration优先同批写入，调用 `apply-answer-batch` 合并；禁止直接编辑 `answer.json`。`answer.json` 由Python独占写入。
- evidence必须覆盖每个真实涉事 `record_key`，不得为了通过校验删除真实参与记录。普通text证据必须逐字存在于原文；描述为空但raw_id有值时，可使用 `{ "record_key":"R...", "field":"raw_id", "quote":"真实完整ID" }`，且必须与raw_id完全一致。仅引用ID证明记录被关联，不单独证明业务重复/冲突；仍需正式B–G业务证据。背景父级才放入context_record_keys，不得用它规避真实参与方。
- 无问题记录不要求逐条引文；不复制完整上下文、来源坐标、父级链或报告JSON，程序自动关联。findings为空只能表示已完成实际检查且未发现有证据的问题，不能代表未执行。
- declaration只有在全部B–G已完成检查后才可设置 `reviewed_all=true`、`status=complete`、三项checks和`global_check=done`；填写简短scope_notes、conclusion和真实limitations。`reviewed_all=true`时不要重复列出数百个reviewed_record_keys，程序根据声明展开。未完成则填partial/blocked及真实已评审范围，列明未完成项，不得强行标完成。

```text
python "WF/scripts/vfl_small.py" --run "RUN" plan-evidence
python "WF/scripts/vfl_small.py" --run "RUN" apply-answer-batch --input "RUN/answer.batch.input.json"
```

### 4.5 机械预检与正式提交

- 首份best-effort batch写入后尽早调用一次 `check-answer`。不要为了预检零错误手工模拟正则、数字符、逐字核验引文或防御性改写reason；这些机械事实由Python校验。允许廉价、可恢复的预检错误，禁止昂贵的脑内校验器。
- `apply-answer-batch` 若因batch重复键/JSON语法拒绝写入，调用 `inspect-answer --answer RUN/answer.batch.input.json` 定位并修复batch，再重试apply；不得直接编辑answer.json。
- `check-answer` 的 `valid:false` 只按 `errors[].finding_index/record_key/code/detail/fix_hint` 定向修正batch，再apply。若此时 `answer.json` 自身出现 `duplicate_json_key/invalid_json/invalid_answer_root`，这是Python独占写入文件被外部破坏的异常；只诊断，不手工修复，保留原RUN并新建RUN。
- `valid:true` 直接调用正式 `finish`，不再自行复算校验。预检只确认格式、证据和声明满足规则，不证明业务判断正确。

```text
python "WF/scripts/vfl_small.py" --run "RUN" check-answer --answer "RUN/answer.json"
python "WF/scripts/vfl_small.py" --run "RUN" finish --answer "RUN/answer.json"
```

`finish`检查源快照、bundle/规则/任务身份、覆盖声明、身份绑定、锁定Finding和逐字证据，然后生成 `RUN/report/review.json` 与 `review.html`。校验失败时按返回错误修正batch并重新预检；报告失败时直接重试导出而不二次提交。已提交后重渲染用 `vfl_review.py report`，不重复提交。Windows字节一致性：`review.txt`由Python原样写入UTF-8+LF，生成bundle_id使用完全相同字节；不要借助PowerShell临时脚本重写、转换行尾或删除哈希检查。

最终仅报告关键发现、未完成范围及文件入口，不再全文读取/改写HTML或报告JSON。渲染器保留明细、证据、筛选与离线下载；不另写页面。

## 算法与效率边界

提取与行组织扫描实际内容，ID/规范化相同正文使用哈希桶归组，平均O(N+文本总长度)，不枚举两两组合；候选提示最多24组，每组10个显示成员，完整记录不受此限制。该复杂度仅指程序检索，不是模型语义推理复杂度或检出保证。

机器审计信息和完整结果落盘；4.1模型读取完整分页索引并生成候选清单，4.2才通过search-records/show-record主动补查，4.4只按evidence-plan读取必要正文。模型不输出逐条正常回执；程序仅依据显式完成声明生成机械字段，不伪装成语义验证。UTF-8字节测量不是token实测，不能据此承诺运行分钟数。若工具输出截断，应补读缺失范围，不重复整份文件；平台实际超限则报告失败，保持Whole，不截断数据或自动拆分。

每次运行保留 `small.metrics.json`、兼容的 `small.timing.json`，以及新的 `progress.json`、`progress.html`；每步开始/结束/耗时/状态/重试/总耗时占比由程序实时记录。只有实际取得平台日志时才补充纯模型API用时与Token，绝不把Agent事件间隔冒充模型推理时间。
