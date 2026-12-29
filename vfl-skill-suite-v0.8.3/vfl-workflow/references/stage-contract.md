# 阶段数据契约 v0.2

目录：通用封装；角色与状态；阶段交接；需求与映射；修改与复审；空值与统计。

这是推荐的核心结构，允许扩展字段；核心语义不得调整或静默省略。旧数据需显式适配，不用别名猜测覆盖原值。原有字段详见 [输出约定](output-contract.md)。

## 1. 通用封装

每阶段输出至少包含：
- schema_version = "vfl-suite/0.2"，task_id，stage_run_id，stage_name。
- input_artifact_ids、output_artifact_ids；每个 artifact 保留来源类型、文件名/路径或资料标识、哈希或实际可用版本、读取范围、规则版本。未知哈希不得伪造。
- execution_status：not_run / running / completed / partial / blocked / failed / not_applicable。
- completed_scope、pending_scope、limitations、实际输出路径。
- 程序计算、模型判断与人工决策各自的来源说明。

completed 仅表示声明范围内约定工作完成，不表示零问题或设计正确。部分候选未复核用 partial。not_applicable 必须附理由。

## 2. 身份、角色与状态

- record_key = 本次 artifact 身份＋来源定位；原始 ID 可空或重复。
- source_refs 为列表；Excel 定位包含工作表及全部来源坐标，规格包含章节/页/段落/表图标识等真实定位。
- generated 记录用本次稳定内部键；尚无项目 ID 时 raw_id=null，禁止冒称来自某个 Excel 单元格。
- role 与 role_status、parent_refs 与 parent_status、lifecycle_raw 与 lifecycle_status 分别保存。
- role_status / parent_status 使用 confirmed / candidate / unknown，附依据。
- 生命周期规范值 active / removed / unknown；只按源内容证据映射，未标移除不推定 active。
- finding_status 使用 definite / suspected / pending_review；原有“明显”映射 definite，仍保留原标签。
- priority 使用 P1 / P2 / P3 或 null；execution_status、finding_status、resolution_status 彼此独立。
- 原文 raw_text、解释 interpretation、建议 proposed_value、实际修改 after_value 分开。

## 3. 阶段交接

| 阶段 | 必需内容 |
| --- | --- |
| parse_result | source、sheet_discovery、regions/header_checks、nodes、reading_groups、testpoints、issues、row/cell_audit、summary |
| review_result | 输入 artifact、模式、实际范围、候选记录、review_findings、review_summary、需求映射（适用时） |
| revision_result | 输入与输出 artifact、change_sets、未决规则/决策、写入与重读状态、记录映射、复审请求 |
| generation_result | 输入资料、requirement_set、候选 Feature/Testpoint、requirement_mappings、假设/未决项、评审请求 |

仅解析时 review_result 的状态为 not_run，不填“0 个问题”。纯生成时 Excel 发现和原始单元格审计为 not_applicable；生成输出自身仍须校验记录引用与统计。

## 4. 需求与映射

每项 requirement：
- requirement_key、source_refs、source_text、对象、属性/行为、适用版本/模式/条件、要求或预期。
- basis_type：explicit / derived / heuristic。derived 必须引用输入要求并说明推导；heuristic 不冒充规格要求。
- interpretation_status、open_questions。来源原文与抽取命题分开。
- 一条源条目可对应多个分析命题，命题通过 record_key 回指，不改变显式 Testpoint 数。

requirement_mapping：
- requirement_key、testpoint_keys、被覆盖的条件与检查内容、证据、未覆盖部分。
- mapping_status：covered / partial / missing / not_applicable / unknown。
- covered 表示当前文档中存在有依据的测试点表达，不表示仿真已运行、功能覆盖率已命中或验证已经完成。
- missing 需确认要求适用，且在声明检查范围内找不到足够对应；资料或搜索范围不足用 unknown。

## 5. 修改与复审

每个 change_set 保存 input_artifact_id、output_artifact_id（未写入为 null）、change_items、authorization_ref、execution_status。

每个 change_item：
- change_key、finding_keys（可为空）、target_record_keys、target_locator、field。
- before_value、after_value、decision_rule、decision_source（原有规则或用户具体指令）。
- authorization_status：granted / pending / denied / unknown；authorization_ref。
- application_status：proposed / blocked / applied / failed。
- 逐项实际修改结果、写回限制、数量影响和记录前后映射。
- 未明确的 after_value 与 decision_rule 为 null；不能用“按最佳实践”等虚词代替。
- 拆合删除等类型名称只是保留接口，不构成已允许或已定义的行为。

复审输入：修订后实际内容、前后 artifact、change_set、对应发现、相关条目、原规格与原判断依据。
复审输出：re_review_run_id、reviewed_artifact_id、实际范围、每个 finding 的 resolution_status（resolved / unresolved / unverified）、理由及新发现。
applied 不推定 resolved；原问题关闭后新增问题单独记录。未复审项是 unverified。

## 6. 空值与计数

null 表示未知/未提供/未决，另附原因；空数组仅表示实际无项，不能代表未执行。规则占位表正文为空格，机器字段为 null。

分别统计源显式条目、生成候选、已写入变更、发现组及涉及记录；不把各类标签相加成全局问题数。原文件与修订版的统计各自绑定 artifact，任何差异需定位具体条目。

验收核对实际原始内容与写出内容，不只比较派生数组长度；原文保留程度与结构/语义解释确定程度分开。



## 大文件执行补充（0.3）

超上下文任务按 [大文件执行协议](large-file-execution.md) 持久处理。`vfl-large/0.3` 是运行辅助格式，与业务阶段契约分开；汇总时显式映射，不能用任务数量替代 Feature/Testpoint 数。原始文件哈希、结构 epoch、实际规则指纹和任务回执共同确定是否可复用。程序提取、模型判断和未完成工作分别报告。
