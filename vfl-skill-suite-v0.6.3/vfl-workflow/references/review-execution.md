# 评审执行：≤1000 行强制 Whole、Whole 无预算预检（当前策略 v0.5.30）

> v0.5.30当前优先规则：普通≤1000行Excel内部review先执行 [small-review.md](small-review.md) 的vfl_small.py prepare/review/finish；以下分步命令仅用于其它任务、复杂适配、续跑及大表。短路径不得与下列完整流程重复执行。


目录：选择路径；预算；命令；专题；结果；续跑；边界。

## 选择路径

收到 Excel 后始终先用 vfl_excel.py prepare/inspect/parse；完整原文、来源与统计保存在 run。仅解析到此结束。内部评审改用 vfl_review.py，禁止新任务默认进入旧 local/cross 两两循环。

- **whole**：在 `auto` 模式中，已确认 VFL 区域累计 ≤1000 个有内容物理行时必须且只生成一个全文任务（不进行上下文预算预检）。只读取 B–G 的确认 Feature/Testpoint、必要父级、阅读分组及正文中明确的条件；H+ 不映射、不检视。直接检查文档内跨分支、跨表关系，不另跑 cross，不要求机械逐条提取对象。
- **large**：`auto` 模式中已确认 VFL 区域累计 >1000 个有内容物理行，且未显式指定 Whole 时，生成 branch 任务。每条主记录只分配一次，较小分支可合包。分支评审同时提取有来源的对象/属性，再用 topics 按对象专题组织集中比较及未归类补查，不枚举两两组合。
- **auto（当前策略 v0.5.30）**：以已确认 VFL 区域内有非空数据或公式的物理行数为判断依据，**≤1000 行强制 whole，>1000 行默认 large**。多区域/多工作表的实际内容行去重后累计；表头、备注和未知内容算行，纯格式空行不算；不把记录数量、测试点数量或工作表 `max_row` 冒充行数。仅原始结构化导入、无确认区域时，以涉及源记录的工作表中实际有内容的行计数，并标记回退依据。`plan/status` 输出 `row_stats` 可复核。输入能容纳不等于弱模型已具备长文语义 Review 质量；实际 review 不完整则 partial。
- **硬规则**：≤1000 行即使 profile 的上下文预算不足，也必须创建且只创建一个 Whole，规划、存储、领取均跳过容量计算和超限拦截。≤1000 行显式 `--mode large` 报错，不允许通过标志绕过；>1000 行 auto 默认 Large，显式 `--mode whole` 仍保持整表且无预算预检。
- **平台限制**：Skill 绕过的是内部预算预检，不是 LLM 运行时模型窗口；平台如返回 `Request exceeds model-len`，如实记录失败、保留原任务，必要时使用真实新会话重试；不能静默变为 Large、截断数据或声称已完成。

评审原文中的短键 R000001 只在当前 run/epoch 内使用。提交时由程序恢复完整来源键；不能手动猜测或跨 run 复用。B–G 原始 ID、正文内条件及来源均保留；H+ 原始信息仅在 Excel 快照及 HTML 原表中原样保留，绝不用于语义判断。空的可选容器/引用可省略，缺省仍表示未提供，不视为没有条件。结构判断依据和原始 XML 留在数据库，必要时定向 inspect，不反复输出全部数据库。

## Whole 模式的最小化传输与阶段隔离（v0.5.30；沿用 v0.5.22 索引策略）

Whole 仍以一个完整评审任务包含所有已确认主记录及所需上下文，**不拆分 Excel、不改变 <=1000 行路由**。源记录和完整原文保存在本地 Whole 包/SQLite。传输层继续使用 `record_field_defaults` 明确声明可省略的原始默认值；真实缺失字段由 `record_fields_absent` 指明，不能推断为默认值。标准 `source_refs` 将逐单元格来源压缩为 `{sheet:[coordinates]}`；扩展来源保留原格式，原始来源和正文不静默丢弃。

**模型输入改为 manifest + 分页索引：** `review.txt` 仅含小型执行 manifest；`index-status` 返回索引总量和页数，`index-page` 默认每页50条、最多50条，覆盖所有主记录与必要上下文。索引预览为40字头+16字尾，并提供preview_segment_ids（full/head/tail），不重复ancestor_ids；模型只选句柄，不计算字符边界。候选摘要通过 `show-review-hints` 在4.2读取；重复 TP ID 机械标记通过 `show-mechanical-markers` 按需读取；结构疑点通过 `show-structural-pending` 按需读取。不得将这些辅助材料全部塞入首次输入。

程序继续复用 A 精确、B 文本近似、C 业务对象、D 逻辑反向四路候选；候选是线索，不是语义结论。不得将 ID 相同、文本相同自动判为语义重复或冲突。`show-record` 只默认展开请求记录的完整正文，父级链仅返回来源与短预览；确实需要父级全文时单独读取或显式启用。所有已确认 B–G 记录仍须索引级初筛，触发项按需展开，未展开且信息不足的记录不能声称全文语义已确认。

Whole 回执继续使用已有完整证据契约。4.1只产出候选清单，4.2唯一语义裁决，4.3只提交record_identity并由Python生成骨架，4.4用 `apply-answer-batch` 批量合并最终 reason/evidence。阶段专属Schema和程序状态机以 `whole-review-efficiency.md` v0.5.30为准。对索引可见片段已足以判断/引用的长 primary 记录，可用 `plan-evidence --index-preview-sufficient R...` 跳过全文读取；最终由 check-answer 校验连续引文。Whole 不因分页索引而拆分审查范围，也不以候选覆盖替代完整记录覆盖。

计量必须同时保留旧式未压缩包与新包在**同一源、同一 profile**的比较，区分 UTF-8 字节估算与平台真实 Token 用量；程序优化不构成真实模型耗时或漏检改善的证明。

## 预算（仅 Large 进行强制校验；Whole 跳过）

Whole 仅保留 profile 作为运行元数据，不用它计算是否可运行。Large 首先生成 profile，按目标平台填写。示例 `context_limit=204800`、`output_reserve=32000` 对应用户报告的 200K 模型和实际输出预留，并非脚本自动探测。`history_tokens=0` 仅适用于确实不携带旧对话的执行上下文。prompt_overhead 应包含系统提示、工具定义、技能规则与额外提示；无法实测时保守预留并说明估算。

可用输入 = context_limit - output_reserve - prompt_overhead - history_tokens - supplement_reserve - safety_margin，再受可选 input_limit 约束。输出预留必须足够生成真实证据；分支对象较多时应降低 input_limit 或明确采用更小的分支任务。

默认 counter=utf8-bytes：按 UTF-8 字节作为保守的内容 token 估算，不是目标模型 tokenizer 的精确结果，也不能保证所有平台均安全。可改用 tiktoken:ENCODING，但须安装且确实匹配目标模型。平台外层封装和推理/输出限制仍需调用端核实。程序不修改平台 max_tokens；output_reserve 必须与真实调用参数一致。

领取时可传 `--current-input-tokens N`，N 为平台当前实际输入用量。**仅 Large** 会结合该值进行预算校验并可能返回 handoff_required；**Whole 忽略预算超限判断**，但仍校验负数输入是否合法。程序无法预测或绕过平台实际拒绝。

## 固定命令

WF 为 vfl-workflow 目录，RUN 为已经解析的持久运行目录，均替换成真实绝对路径。不要读取整个脚本来使用它。

```bash
python "WF/scripts/vfl_review.py" profile --out "RUN/profile.json"
# 编辑 Large profile 为实际预算；auto：≤1000行强制whole且无内部预算拦截，>1000行large
python "WF/scripts/vfl_review.py" --run "RUN" plan --profile "RUN/profile.json" --mode auto
python "WF/scripts/vfl_review.py" --run "RUN" next --session "真实上下文编号-1" --out "RUN/task.json"
python "WF/scripts/vfl_templates.py" receipt "RUN/task.json" --out "RUN/result.json"
```

模型读取完整 task.json 和 reviewer 的 references/review-worker.md，实际评审，编辑 result.json，再执行：

```bash
python "WF/scripts/vfl_review.py" --run "RUN" submit "RUN/result.json"
python "WF/scripts/vfl_review.py" --run "RUN" status
```

whole 完成后直接 report，不执行 topics。large 在所有 branch complete 后执行一次：

```bash
python "WF/scripts/vfl_review.py" --run "RUN" topics
```

随后以相同 next/模板/判断/submit 流程完成 topic、supplement。**每次切换任务默认需要真实新上下文**；由目标 Agent 平台提供，不得仅更改 session 字符串伪装切换。调度者只读 status 和文件路径；评审者读当前任务原文，完成后返回简短状态，不回传整份回执。

profile 中 session_task_limit 默认 1，允许有可靠预算监控的平台配置有限批次。该计数不是自动清理上下文。一次失败领取后的完整任务文件仍可用；输出文件写入失败会归还任务。结果输出中断不可标 complete。

## 大表专题机制

branch 回执对每条已评审记录说明对象提取 done/no_object/unknown。objects 项含 record_key、name、quote，可有 evidence_record_key；对象属性用 attribute 和原文 attribute_quote，缺少保持 null。quote 必须出现在对应原文。名称相近不自动视为别名；不可为了减少任务粗略地把所有对象写成同一模块。

程序组织：同对象、同对象属性、同 ID、相同正文，以及英文符号补查组；同一成员集合合并原因，每组所有记录一起比较。同对象全组用于检查不同属性的关系，不因为属性分组而漏掉跨属性约束。命题、条件、版本及预期仍由模型从原文理解，不把对象索引当作真实设计答案。

没有精确对象的记录、提取 unknown、模型提出的 relation_gaps 进入 supplement。局部评审发现可能涉及其它分支但尚未定位的别名/依赖，应记录 relation_gaps，附来源键和原因。脚本不实现通用语义搜索或自动别名解析。

同一功能分支超过预算而分片时，记录 branch_splits；专题索引不自动证明原分支片间关系已全面补查，该缺口仍阻止完整状态。

专题超过预算或 max_topic_records（示例 80）则按完整记录分片，保留每片父级上下文，并明确记录 oversized_groups。**各片完成不等于片间关系完成**；0.5.1 尚不提供可靠的自动片间语义合并，仍标未完成/有限范围。未归类 supplement 多片时也记录片间缺口。对象提取 unknown 和 relation_gaps 也不因执行一次 supplement 自动消失。发现有证据的新对象/作用域时，可在保留旧结果后明确重建结构或评审计划；不直接修改数据库清除限制。不要为了显示通过而删除 gap。

## 回执与结果

模板默认 blocked，不能直接改 complete。所有新任务完成时需要：
- reviewed_record_keys 覆盖该包全部主记录；上下文记录不重复计数。
- checks 的 duplicate、conflict、historical_remnant 均为 done；只是声明执行了检查，不代表无问题。
- scope_notes 明确实际比较范围；conclusion 为本次结论，limitations 保留限制。`limitations` 必须是 JSON 字符串数组：无已知限制写 `[]`，一项限制写 `["未完成原因"]`，多项按数组元素填写；不得使用单个字符串。
- whole 额外 global_check=done，表示实际完成本包内跨分支/跨表审视。
- branch 额外对象提取及 relation_gaps（实际检查后允许空列表）。
- supplement 额外 relationship_check=done，记录对别名、未归类及跨对象关系的实际检查。
- findings 保持原有证据、条件、结论状态和优先级约定。原文不能改写，未定义修订规则不补造。

原始来源键恢复后统一报告：

```bash
python "WF/scripts/vfl_review.py" --run "RUN" report --directory "RUN/report"
```

脚本调用现有 HTML 渲染器，保留全部原文与任务结果。不要把全量报告 JSON 再送回模型上下文；归组时按实际相关问题定向处理。tasks complete 只验证覆盖声明与引用，不证明检出率；结构未知、对象提取未知、专题分片缺口等会阻止完整状态。

## 断点与迁移

```bash
python "WF/scripts/vfl_review.py" --run "RUN" handoff --out "RUN/resume.json"
```

在真正新会话提供 resume.json 和整个 RUN 的可访问位置，重新核对 status 后继续，不重新 prepare。running 任务等待租约到期后重领，旧回执令牌拒收；partial/可恢复 blocked 用 requeue TASK_ID，已 complete 的任务不重做。oversize blocked 不能用 requeue 解决。

换预算、改规则、重建计划须显式 reset：归档当前评审，不删除源数据；reset 后重跑是完整重建，尚不支持只重分配部分未完成任务。已有 0.4 local/cross 运行不能无损迁入新协议；保留旧 run 和结果，新建 run 执行 0.5.3；从 0.5 升级应保留旧结果并重新规划。不要在旧运行上直接 plan/cross 混用。规则指纹改变会阻止旧结果继续提交。

## 边界

没有模型 API 调度器，不能在普通单聊天中自动清空历史。没有 Excel 写回器、项目专用生成器或新增修订政策。整表/专题路线是执行优化，不保证弱模型语义完整性；真实项目效果需要与人工标注及旧方案对照验证。


## 0.5.5 Large候选集成

Large plan在创建Branch任务前构建或复用同Corpus版本的global_candidates。只在Large读取 [global-candidates.md](global-candidates.md)。Whole不构建、不调用该引擎，也不改变1000行边界。

Branch保持现有对象/属性抽取；topics将确定性候选连通分量加入既有对象/属性主题，按完整成员集去重后使用现有pack/store_task。每个Topic只带本包内两端都存在的候选提示，提示过大时保留磁盘索引入口，不重复传整表。候选分量分片时，片间未调度候选和整个分片关系明确保留未完成；任务都complete不能清除这些缺口。

global_candidate_hints是待审线索，condition_relation是有限语法条件比较，必须结合原文及父级重新判断。exclusive不意味着缺陷，same不证明语义条件完全等价。原有findings仍须原文证据。报告附global_candidates.json及候选覆盖状态；included_in_completed_topic仅表示曾进入已提交主题，不是已确认重复/冲突。
