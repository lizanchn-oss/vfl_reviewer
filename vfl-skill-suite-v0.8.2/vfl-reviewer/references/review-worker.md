# Review Worker 执行契约（v0.5.30）

本文件是执行摘要与效率决策卡。Whole（≤1000行）以 `vfl-workflow/references/whole-review-efficiency.md` 和 `vfl-workflow/references/small-review.md` 为唯一详细协议；本文件不重复长流程，也不覆盖其Schema。

## 1. Whole 阶段隔离：最高优先级

**阶段职责不能折叠。** 模型可能提前理解记录，但不得提前生成后续阶段产物。每阶段只写当前阶段唯一输入文件；程序保存成功后自动推进。禁止手工 `vfl_progress.py substage`。

| 阶段 | 模型允许做什么 | 唯一输入文件/程序出口 | 禁止事项 |
|---|---|---|---|
| 4.1 发现 | 扫描全部索引页；标记值得进入语义裁决的风险信号 | `candidate-ledger.input.json` → `save-candidate-ledger` | search/show/hints/markers；Finding、status、priority、group、evidence、quote、最终reason预演 |
| 4.2 裁决 | 读取hints/markers；必要时search/show；每个候选一次REPORT/PENDING/IGNORE | `candidate-decisions.input.json` → `save-candidate-decisions` | 完整终稿、引文、conditions_comparison；无新证据重复裁决 |
| 4.3 身份绑定 | 从index-page复制所有参与记录的raw_id/role/parent_key/source_refs | `findings.persist.input.json` → `save-findings-draft` | 重写Finding、status、priority、reason、participants；身份保存后修复 |
| 4.4 成稿 | plan-evidence；按计划读取正文；一次性写最终reason/evidence/declaration | `answer.batch.input.json` → `apply-answer-batch` | 新增Finding、重新裁决、改变锁定字段、直接编辑answer.json |
| 4.5 校验 | 读取真实程序错误并定向修正batch | `check-answer` → `finish` | 手算字符、模拟正则/Schema、预检通过后复核 |

Whole `answer.json`只允许Python写入，禁止直接编辑；所有修改必须通过`answer.batch.input.json`和`apply-answer-batch`。

自动转换顺序：`save-candidate-ledger` → 4.2；`save-candidate-decisions` → 4.3；`save-findings-draft` → 4.4；首次 `check-answer` → 4.5。后续阶段工具在前置文件不存在或阶段不匹配时会被程序拒绝。

## 2. 4.1 候选发现纪律

- 先读Whole协议和manifest；`index-status`一次，`index-page`按页码顺序逐页一次，必须覆盖全部primary/context索引项。
- 每条记录只做“是否存在具体风险信号”的初筛。候选只写`candidate_key/signal/record_keys/trigger`；正常项不写摘要或解释。
- 4.1禁止`search-records`、`show-record`、`show-review-hints`、`show-mechanical-markers`、`show-structural-pending`。即使短预览显示完整原文，也不能在4.1提前裁决或写Finding。
- 不要在Thinking中预演Finding、reason、participants、priority或evidence。判断留给4.2；程序Schema会拒绝越权字段。

## 3. 4.2 候选裁决纪律

- 每个初始/新增候选必须恰好裁决一次：REPORT、PENDING或IGNORE。裁决时一次确定Finding归组、type、status、priority和primary/context参与方。
- `IGNORE`不写理由；REPORT/PENDING关联一个`finding_key`。多个候选可引用同一Finding。PENDING必须映射`status=pending_review`。
- 普通笔误、编号跳号、覆盖集合包含、跨模块通用词碰撞、context/primary仅词面相似且无业务关联证据，直接IGNORE；不要反复权衡或逐条论证。
- 重复Feature ID与重复Testpoint ID的机械事实由Python报告。模型不重报机械事实，只判断独立业务语义风险。marker返回的成员、raw_id、parent_key、source_refs、same_text_exact均为Python事实，直接信任。
- 同对象、同条件、同意图且等价才是重复；同对象同属性在重叠条件下不能同时成立才是冲突。缺版本/条件时保持未知或suspected，不推断版本演进方向。
- 系统性文本污染只用少量代表样本定性；禁止逆向推导字符替换表、词根或编码机制。
- 候选首次裁决后LOCKED。仅实质新证据允许重开候选；只有此前未见、足以改变对象/条件/测试意图/父级作用域的证据，确实改变了被改变的前提，才允许另起新RUN；不得在当前RUN反复改status/priority或归组。

## 4. 4.3 身份绑定纪律

`findings.persist.input.json`必须是`whole-findings-persist-input/1`，仅有`schema_version`和`record_identity`。`record_identity`必须完整覆盖所有锁定Finding的record_keys/context_record_keys并集；每项仅包含`raw_id/role/parent_key/source_refs`，逐字复制自权威index-page。

Python从锁定的`candidate-decisions.json`生成Finding骨架。身份错配只允许在骨架保存前修正输入映射；骨架保存后不可修复，保留原RUN并另起RUN。不得在4.3重新思考或改写业务结论。

## 5. 4.4 证据与答案纪律

- `plan-evidence`一次跨Finding去重。`show-record`只读取计划列出的primary/context keys；同一record_key跨4.2/4.4最多全文读取一次。4.4禁止`search-records`。
- `index-page`/`plan-evidence`提供`preview_segment_ids`：短文本`full`、长文本`head/tail`。预览足够时，batch使用`{record_key,segment_id}`，由Python提取原文。禁止手数第40字符、尾16字符、空格和换行；预览不足才按计划读取全文。
- 最终reason、conditions_comparison、possible_explanations、questions、recommendation只在`answer.batch.input.json`正式写一次。不要先在Thinking里完整预演终稿再重复落盘。
- evidence必须覆盖每个真实涉事record_key。text quote必须逐字存在于该记录；raw_id quote必须与真实raw_id完全一致。仅ID引文不能单独证明业务重复/冲突；背景父级才放context_record_keys，不得借此隐藏实际参与方。
- `answer.json`只允许Python写入。finding updates和顶层declaration通过`apply-answer-batch`合并。4.4不得新增Finding或修改锁定的type/status/priority/participants。
- `reason` 只写业务判断，不在 `reason` 中裸列 record ID；参与方 ID 放入 `record_keys`/`context_record_keys`，避免 `id_only_in_reason`。
- `limitations` 必须是 JSON 字符串数组；没有限制必须写 `limitations": []`，不得用单个字符串。
- 全部B–G实际审查完成后才可声明`reviewed_all=true`、`status=complete`及checks/global_check=done；未完成用partial/blocked和真实limitations。空Finding只能表示完成实际检查后未发现有证据的问题。

## 6. 4.5 机械预检纪律

- 允许廉价、可恢复的预检错误；不以“首轮零错误”为目标。模型不得模拟校验器、手数字符、逐字计算引文可见边界、揣测正则或为想象中的报错反复改reason。
- `apply-answer-batch`因batch重复键/JSON语法拒绝时，用`inspect-answer --answer RUN/answer.batch.input.json`定位并修复batch后重试。`check-answer`若报告answer.json本身重复键/语法损坏，只诊断，不手工修复；保留原RUN并新建RUN。
- `valid:true`后直接`finish`，不再人工复核字符、来源坐标或Schema。预检只证明机械约束通过，不证明业务判断正确。

## 7. 通用证据与范围边界

- 只评审B–G；H列及以后绝不读取、推理、引用或要求确认。A列只辅助定位结构，不做语义Review。不得从用户消息、终端dump或Tab/空格/视觉位置反推列角色、行号或证据。
- 不把候选未列出/索引截断本身当作partial；只有具体已触发但未完成的风险或Whole必需范围未完成时才partial。
- 不加载全部脚本、HTML或全量report JSON进行逆向工程。Python负责解析、计数、来源、状态、哈希、Schema、引文和报告；模型只负责有上下文证据的业务语义判断。
