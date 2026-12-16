---
name: vfl-structure-parser
description: 解析芯片验证 VFL 或测试点分解 Excel，定位页面，恢复 Feature、阅读分组、Testpoint 及继承关系，提供来源、统计和解析疑点。适用于只解析、统计或作为 VFL 评审的前置阶段；不执行语义评审或源内容修订。
---

# VFL 结构解析

集合版本：0.6.0。本能力只恢复文档结构和原始信息，不裁定设计正确性、Corner 完整性、语义重复或分解粒度，不改写源文件。

## 运行边界

仅解析用 vfl_excel.py prepare、inspect、parse。按原表头基线和来源核查，布局未确认不得强行接受。 若需要对现有 Excel 做内部评审，使用 [分批入口](../vfl-workflow/SKILL.md) 的 vfl_batch.py，独立 RUN，不调用旧版 Whole 或 Large 评审命令。

## 依赖

按能力逻辑名称定位 `vfl-workflow`，读取其 references/stage-contract.md 与 references/output-contract.md；生成报告时再读 references/html-presentation.md。按 frontmatter name 定位，不依赖物理目录名；依赖缺失时报告限制。只读取共用规范，不递归执行总入口。

## 流程

1. 读取 [解析规则](references/parsing-rules.md) 和 [表头基线](references/header-baseline.md)；其中“树状 VFL 的列角色与父级继承”是常规 B/D/F 布局的直接判定依据，不因父级没有在每一子级行重复填写而标疑。
2. 不论行数，执行共享 `vfl_excel.py --run RUN prepare FILE.xlsx` 完整提取，并读取生成的 `source_catalog.json`、`sheet_discovery.json`、`mapping.draft.json`；原文与模型解释分开。
3. 定位工作表、解释区域级列角色；明确“已找到/未找到/尚未确认”，不能只凭名称判断。
4. 核实映射后另存 `mapping.confirmed.json`，执行 `vfl_excel.py --run RUN parse --mapping mapping.confirmed.json` 恢复结构与统计。复杂布局按协议形成 corpus 并用 `vfl_large.py import` 校验，不临时写另一套解析器；一行多角色、无 ID、重复 ID 均不得静默遗漏。
5. 汇总确认与候选条目、各级 Feature、阅读分组、Testpoint、字段缺失及状态。程序统计，不把内部命题或参数枚举当作新增条目。
6. 对照原始单元格做来源审计、引用检查和数量对账。只报告实际读到与判断过的范围。
7. 输出解析阶段结果，将重复 ID 作为标识问题、F/G 缺失作为字段问题保留；不得据此认定语义重复或任意生成字段。

## 模块交接

- 向 `vfl-reviewer` 提供条目、完整父级链、阅读分组、默认条件及来源、未继承字段、解析疑点、统计和文件版本。
- 确认无 ID 的独立 Testpoint 可交给 `vfl-reviser` 的已有 F 补全规则。仅解析任务不生成建议，不写回 Excel。
- 对修订版重新解析时产生新的 artifact_id，并保留前后记录映射；不能把旧坐标无条件用作新文件身份。
- 生成的结构化 VFL 若已符合契约无需伪装成 Excel 再解析；导出 Excel 后可做结构与内容保留检查。

## 大文件执行

按逻辑名称定位 vfl-workflow，读取其 `references/large-file-execution.md`。使用共享程序保存全部原始单元格和快照；需要时领取 structure 窗口，结合表头、合并、邻接行解释边界。只有确认六列布局时使用 normalize；其他布局形成 corpus 后 import。无论哪种方式，每条记录必须有来源，单元格反向审计必须关联记录。未知区域、续写边界和父级疑点不得在分块处消失；汇总由程序完成，不累加模型估数。
