# v0.5.30 Validation (2026-12-10)

- Regression: **239/239 PASS** across three isolated unittest groups: core/index/layout/progress/large/Windows 139; Whole pipeline/preflight/incremental 34; efficiency/stage-isolation/identity/preview-segment 66.
- `python -m compileall -q vfl-workflow/scripts vfl-workflow/tests`: PASS.
- Three v0.5.30 JSON Schema files parse successfully.
- Candidate Ledger/Decisions/Finding Draft hash chain, strict stage gates, immutable Finding fields, and `preview_segment_ids` resolution: PASS.
- A single-process full discovery run did not reliably terminate due test subprocess lifecycle interaction; all discovered test cases were executed in the three isolated groups recorded in `TEST_RESULTS_0530.log`.
- No live local-model A/B was run; actual Agent wall-clock improvement and semantic recall remain unverified.

## v0.5.26 Whole 推理停止约束专项验证（2026-12-10）

新增 `test_review_efficiency_0526.py`：验证运行时决策卡前置、最小充分证据停止、禁止污染映射过度还原、机械校验委托、数据权威边界、候选锁定与入口同步。该组仅验证静态协议约束，不替代真实模型 A/B 和业务质量验证。

## v0.5.25 本地模型执行浪费专项优化（2026-12-10）

- **limitations Schema**：`validate_result_body` 将泛化错误拆成 `status` 值错误、`limitations` 非数组错误、数组元素类型/空字符串错误。`limitations` 必须是字符串数组，无限制用 `[]`；Whole `check-answer` 返回字段级修复提示，避免因一个字段返工后补读原文。
- **单字段 patch 与临时脚本**：执行规则优先复用已有批量接口或直接修改目标 JSON；简单 JSON patch 可用 shell-safe 内联 Python；多步临时脚本放系统临时目录并在同一执行流程结束时清理，不留在 RUN。`review.txt` 仍严格不可手工修改。
- **快速排除**：明确普通拼写笔误、不同模块/父级的通用词重合、context/primary仅词面相似等候选在没有明确共享对象/条件/ID/约束证据时直接 IGNORE，不逐项写思考过程；有实质跨模块关系时仍须复核。
- **索引预览免全文**：新增 `plan-evidence --index-preview-sufficient R...`，只对 finding primary 记录生效。模型判断可见40字头/16字尾片段已足以判断并提供连续引文时，可跳过该长文本全文读取；`check-answer` 仍验证 quote 为原文子串。新增检索指标 `evidence_plan_index_preview_sufficient_count`。
- **4.3 骨架**：`save-findings-draft` reason 硬上限从160降为64字符，目标≤40个中文字符；完整业务 reason 只在4.4写一次。
- 新增 `test_review_efficiency_0525.py` 8项，覆盖预览免全文、preview key 范围校验、骨架限长、manifest快速排除/Schema规则、limitations数组校验、Whole字段级fix_hint、回执模板及CLI/临时脚本规则。
- 完整回归：**196/196 PASS**；`PYTHONPATH=scripts python -m unittest discover -s tests -p 'test_*.py' -q` 通过；`python -m py_compile vfl-workflow/scripts/*.py` 通过。测试运行仍显示若干既有 SQLite `ResourceWarning`，不影响结果。
- 以上是程序和Skill契约验证，不是本地模型性能实测。未进行真实本地LLM A/B测试；不承诺节省40–50%思考时间或Token，需用同一Demo比较 4.1耗时、全文展开次数、Evidence计划免读数、limitations返工、临时文件残留和Finding质量。

## v0.5.22 Whole 分页索引与批量落盘验证（2026-12-09）

- `review.txt` 缩为小型 manifest，不再包含全量 record_index、候选摘要、机械标记、结构疑点或完整正文；模型不再通过通用文件读取器一次性读取可能超过50KB的索引材料。
- 新增 `index-status` / `index-page`：默认50条/页、最大50条，返回互不重叠的紧凑索引页；`retrieval.metrics.json` 统计索引页调用、页覆盖、唯一 record_key 覆盖率、索引页返回UTF-8字节、全文返回字符/字节及父级全文展开次数。合成219条 TP 测试验证 manifest <8KB、每页返回 JSON <50KB、所有索引记录无遗漏无重复，最终 coverage_ratio=1.0。
- 新增 `show-review-hints`、`show-mechanical-markers`、`show-structural-pending`，把候选、重复TP ID机械标记和结构疑点从初始上下文中移出，按阶段或按需读取。机械标记仍保留全部重复 TP ID 组，不受候选提示上限影响。
- `show-record` 默认只返回请求记录完整 B–G 正文；父级链只返回 key/role/raw_id/source_refs/字符数和严格短于原文的 teaser，不重复返回父级完整描述。显式 `--include-parent-text` 才携带父级全文。检索日志区分请求记录与实际展开全文记录。
- 当前 `save-findings-draft` 限制骨架 reason 最长64字符；Skill建议≤40个中文字符，完整 reason 只在4.4写一次。
- 新增 `apply-answer-batch`：按 finding_key 合并最终 reason/evidence/条件比较等允许字段，默认追加去重 evidence，拒绝修改 record_keys/type/priority/status 等已保存骨架身份字段，并自动生成 evidence checkpoint；`answer-edit.metrics.json` 统计批次、更新 finding 数、evidence 数和自动 checkpoint 次数。
- 新增10项专项测试覆盖 manifest、219条分页、分页无重复/无遗漏、候选/机械标记延迟读取、父级全文去重、最小骨架、批量答案合并、自动checkpoint、不可变字段保护及CLI。
- 所有程序字节指标均为 UTF-8 bytes，不等于模型 Token；程序测试不证明真实 LLM 墙钟、Token 或语义检出率改善。必须使用同一 demo VFL 对照 v0.5.21。

## v0.5.21 索引优先 Whole 与模型主动检索（2026-12-09）

- ≤1000 行仍是单个 Whole 任务，但 `review.txt` 由完整正文包改为完整 `record_index` + 有界预览 + A/B/C/D 候选摘要 + Python 机械标记。完整原文保存在不可变 SQLite Whole 任务包。
- `search-records` 支持 query 词法检索（ID/英文 token/中文双字）、`--related-to` 沿全量 `whole_candidates.json` 扩展邻接候选、`--role` 和 `--parent-key` 过滤；结果只返回短预览。`show-record` 才返回精确完整 B–G 原文。检索不是 Embedding，零命中不代表无语义关系。
- `retrieval-events.jsonl` / `retrieval.metrics.json` 记录 search 次数、命中数、show-record 次数、唯一全文展开 key 和全文返回字符数；`small.metrics.json` 记录初始索引项数、预览字符数、原文字符数和 UTF-8 字节数。字节数不等于模型 Token。
- 新增 `test_index_driven_whole_0521.py` 六项，覆盖全记录索引、长文本不进入初始正文、全文本地检索、中文/英文混合查询、候选邻接扩展、父级过滤、按需取全文、CLI 与指标统计。完整回归 **168/168** 通过，脚本编译通过。
- 合成长描述基准：240 TP 时索引输入 101,424 B、旧全正文视图 193,530 B（减少47.6%）；497 TP 时 199,342 B 对 391,421 B（减少49.1%）。短描述样本的预览可能完整包含原文，实际压缩率取决于描述长度。以上均为 UTF-8 字节，不是 Token。
- 尚未运行真实本地模型 A/B 测试；不得据此宣称语义检出率不变或真实 Token 节省比例。

## 0.5.20 ≤1000 行强制 Whole 路由（2026-11-25）

- 路由边界统一提升为 `WHOLE_ROW_LIMIT=1000`：按已确认 VFL 区域内 A–G 有内容/公式的物理行计数；`<=1000` 强制一个 Whole，`1001` 起 auto 默认 Large。行数定义、跨区域/工作表去重及纯格式空行处理沿用原策略。
- `<=1000` Whole 不调用 `budget()`，不按 profile/会话预算拆分或拦截；显式 `--mode large` 在 1000 行拒绝。`>1000` 显式 `--mode whole` 仍保持单个整表任务并跳过内部预算预检。
- `vfl_small.py prepare`、`vfl_review.py plan`、Large-only `vfl_index.build` 守卫与所有当前执行文档使用同一阈值常量/口径。
- 自动化覆盖 1000/1001 边界、小表入口路由、全局索引启用边界、显式 Large 拒绝和显式 Whole 超阈值仍不拆分；完整回归 **162/162 项通过**。
- 注意：Whole 不拆分是 Skill/脚本路由承诺，不代表模型服务端一定接受任意大小请求；平台拒绝时必须保留失败，不截断、不静默改走 Large。

# v0.5.19 Whole 分阶段落盘与 TP ID 机械标记专项验证（2026-11-25）

- 基线：资料库完整 `vfl-skill-suite-v0.5.18.zip`；新增 `test_whole_incremental_0519.py` 10 项专项测试。
- **4.3→4.4 自动边界**：在模型阶段真实进入4.2/4.3后，`save-findings-draft` 校验输入骨架、拒绝未知 record_key、持久化 `findings.draft.json` 与 `answer.json`，并以 `program_auto` 自动启动4.4。
- **4.4 持久化**：`show-record` 按1–25个 record_key 返回准确 B–G 原文/来源/父级；`checkpoint-evidence` 保存每批 evidence 最新快照与批次摘要；`check-quotes` 批量验证 text 子串或完整 raw_id，均不提交任务。已有 evidence checkpoint 后允许只追加新 finding，不重排/替换旧 finding，并保留旧证据。
- **重复 TP ID**：当前 Whole 包全部已确认 TP 重复 ID 进入 `review.txt` 的独立机械标记，不受 A/B/C/D 候选显示上限影响；严格字符比较保留空格、换行、大小写，缺描述返回 null/incomplete。HTML P2 区块同步显示描述对照及关联成员。
- **职责边界**：Python 只报告重复 ID 和逐字比较事实；模型仍根据父级、条件和测试意图裁决语义重复或 ID 冲突。`same_text_exact` 不直接映射为语义结论。
- 完整回归：**160/160 PASS**；`python -m py_compile scripts/*.py` 通过。使用合成 Excel/模拟答案，不代表真实模型检出率。
- 未在真实本地模型执行 A/B 对照，4.3/4.4 实际时间和 Token 改善仍待用户 demo 验证。

---

# v0.5.18 Whole 回答预检迭代专项验证（2026-11-20）

- 以 v0.5.17 为基线；新增 `test_review_efficiency_0518.py` 五项。验证真实输出 `review.txt` 的模型执行协议、`fix_hint`/`next_action`、任务 pending 不变、4.5 自动事件、严格证据规则未放宽。
- 完整回归：150/150 通过。未进行真实本地模型耗时、Token 或检出率对照测试；预计效率收益仍需在同一份 VFL 上实测。

# v0.5.17 机械待确认与空分支专项回归（2026-11-20）

- 全量单测 145/145 PASS（基线 143 + 2 项专项），使用合成 Excel、Python 解析器及离线报告；真实模型耗时尚未测试。
- B-only/D-only/F-only 仍建立正式 Feature/TP，ID 单元格定位，统一 P3 待用户确认；C/E/G-only 辅助信息沿用 P3；E 列描述即使文字像测试步骤，也不更改其已确定的 Feature 角色。
- 父级树中零条**已确认**后代 TP 的正式 Feature 生成 P3，不自动扩大为“设计无任何测试点”或漏测事实；有已确认后代的上级不报此项。
- 模型输入依旧不携带辅助备注正文和 H+，正式 Review 原文、父级、TP 数量、候选机制不变；报告 HTML 保留 H+ 原值及 B/D/F 来源跳转。

# v0.5.15 Whole 子阶段自动计时回归（2026-11-20）

以完整 v0.5.14 的 131 项测试为基线，新增 `test_progress_auto_0515.py` 7 项并同步修订原 v0.5.14 的 1 项边界测试：**138/138 PASS**（Linux Python 3.13，全部为程序/合成数据测试）。

- 第一次开始模型步骤4时，用相同 `started_epoch` 自动启动 4.1；模型后续重复执行 `substage 4.1` 不重复统计。
- 4.2/4.3/4.4 为独立真实事件；跳过某事件时只展示事件缺口，不伪造耗时；已结束阶段禁止倒退。
- 首次 `check-answer` 在进入校验前由 Python 自动切换 4.5；预检失败后的再预检继续使用同一个活动计时段，已有结构化诊断逻辑和 SQLite 只读约束保留。
- 正式 `finish` 校验拒收并重启步骤4时，新的修正尝试立即归入 4.5；人工明确重试不捏造重复的 4.1。
- 进度 JSON、HTML 和 CLI 明确事件来源、阶段缺口、未归类耗时，运行中秒表按当前活跃段真实增长。

不验证真实模型是否严格调用 4.2–4.4、不推断纯模型 API 推理时间或 Token；旧 `RUN` 不回填历史子阶段。

---

# v0.5.14 Whole 证据、预检与步骤4细分计时回归（2026-11-20）

基于完整 v0.5.13 的 125 项回归；新增 `test_whole_preflight_0514.py` **6 项**专项验证；执行 `PYTHONPATH=scripts:tests python -m unittest discover -s tests -p 'test_*.py' -q`，**131/131 PASS**（Linux Python 3.13，测试用合成 Excel / 模拟模型答案，不代表实际模型检出率）。Python 全模块 compileall 通过。

- **原始 ID 证据**：描述为空且有真实 F/B/D ID 时，可使用 `field=raw_id` 引完整标识；局部伪造或截断 ID 会被拒；旧 `field=text` 仍需逐字匹配正文。
- **双边引文与身份**：Whole 所有 record_keys 必须有有效来源引用；reason 点名的已知 ID 不能无链接保留，可明确作为 context_record_keys 的背景信息或作为真正涉事 record_keys 分别引用。此机制无法代替语义是否真实关联的判断。
- **预检**：错误可返回多个有 finding_index/record_key 的结构化诊断；CLI 非零/零退出码分别对应未通过/通过；SQLite 任务仍 pending，不产生 receipt；与 finish 共享实际业务规则，正式提交和严格安全校验未放宽。
- **步骤4计时**：4.1–4.5 显式子阶段边界、倒退拒绝、无事件时间归入未分类、进度重试、预检统计；浏览器 Playwright/Chromium 离线 HTML 检查通过，秒表实际递增，没有 JS 运行错误。
- **报告**：附有 field=raw_id 的证据在 HTML 展开时显示 `原始 ID`；模板语义回归完整通过。

尚未在用户真实 Windows PowerShell 和真实 Astra High 模型服务上运行；子阶段仅统计显式事件间 Agent 墙钟跨度，不能推断隐含模型推理时间或 Token。

---

## v0.5.11 布局快速确认与局部 G-only 解耦（2026-11-19）

- 111/111 项 Python unittest 通过，含 3 项新增专测：230 行标准树形 VFL、G13/G224 同时存在、F 列空白可能漏写 ID；确认模型布局阶段跳过、Whole 单任务以及报告按 P3 定位这两条原文。
- G-only/C/E-only 内容不触发 B–G 标准布局失败，不提交模型逐条判定，保留原值与坐标、待确认数量，并明确从已确认 Testpoint 和 Whole 语义 Review 范围中暂时排除。
- 用户明确确认 G-only 为独立 Testpoint 后，既有 `independent_testpoint` override 仍可纳入原始来源、统计和模型 Review；结构公式仍阻断自动确认并要求定向核查。
- HTML 模板中的总览会提示 G-only 待确认数。当前自动测试属于合成数据的程序/渲染验证，尚未测试用户本地模型真实 Token/时间与业务语义准确率。

---

## v0.5.9 备注快路径与 Whole A/B/C/D（2026-11-19）

- 103 项程序自动测试通过（包括新增的候选显示限制、单 Whole 回归、C/E 辅助备注的 HTML P3 分类，旧版测试口径同步更新）。
- 300 / 497 Testpoint 合成表仍为单个 Whole 任务；layout-summary 约 1–3KB，完整布局照旧落盘；A/B/C/D 候选落盘，模型只看到36个精简短键引用。
- 程序用时不含模型语义判断；不宣称 Token/人工复核耗时必然下降，也不把候选清单当成已覆盖全量关系。

## v0.5.8 团队树状 Excel 格式回归（2026-11-19）

- `python -m unittest discover -s vfl-workflow/tests -q`：101/101 自动测试通过，含新增的 3 项树状继承测试（运行中存在非致命 sqlite ResourceWarning）。
- 标准 B/C、D/E、F/G：B5 的后续 D6、D8、D15、D20 均指向 B5；F7 继承 D6；B30 出现时清除原 B5 二级父级，后续 F31 继承新 B30 下的 D30。
- A 列补充文字为 auxiliary 审计但原文不丢失；C/E/G 可选描述的空值不引入新 Feature 或取消 F-only Testpoint；G-only 未获用户角色确认时保留为 auxiliary/P3 待用户确认，不阻断标准 B–G 自动确认；C-only `func1.6` 不生成 Feature。
- 仅修正 `vfl_data.normalize()` 两个基线行为及 `vfl_small.layout()` 的布局指令，主 Review、候选、500 行策略、报告和六阶段计时未调整。
- 合成测试验证的是确定性解析与回归，没有测真实本地模型的布局确认耗时。

---

# 合成验证记录

日期：2026-11-17。环境：本次 Linux/Python 执行环境。性能不外推到用户内网、其他模型或其他布局。

- 19 项自动回归通过：原始提取、隐藏/合并/公式、单侧缺失、原文校验、反向审计、父级不确定性传播、上下文引用、预算与分包、旧回执/过期/重试、源与规则变化、候选上限、不同结论保留、HTML 数据转义。
- 五个能力目录通过技能格式校验；本地 Markdown 链接检查通过；Python 编译检查通过；生成 HTML 的 JavaScript 语法检查通过。
- 未做用户本机浏览器打开、视觉/交互验收或真实项目准确率测试。

## 3200 测试点规模测试

命令：`python tests/benchmark_large.py --rows 3200`。

3203 个源行，3202 条结构记录（3200 Testpoint＋2 Feature），147 个本地任务。主责任记录恰好覆盖一次；未知/未审计单元格为 0；设定 20000 UTF-8 字节预算，实测最大领取封装 18882 字节。UTF-8 字节不是 token。

跨块检索跳过 12 个超出 posting-limit 的高频索引项，因此该合成任务不能宣称完成全局检查。这里故意保留限制，未用零候选包装“无问题”。

局部回执由测试程序构造，只验证任务协议与汇总；没有执行模型语义评审。

| 程序阶段 | 本次耗时（秒） |
| --- | ---: |
| 构造测试文件 | 0.263 |
| 原始提取 | 0.269 |
| 结构适配与导入 | 0.683 |
| 分包规划 | 12.662 |
| 模拟回执提交 | 1.257 |
| 跨块候选索引 | 0.079 |
| JSON/HTML 执行报告 | 0.41 |

## 小样本前向使用

独立执行者按已安装目录说明，对8行、32个非空单元格、2个Feature、5个Testpoint的样本实际评审。6500 UTF-8字节预算下，3个本地任务及15个跨块候选任务全部提交成功，最大领取文件5147字节。

识别出合法值定义冲突和明显重复；激励子集、不同模式未被混淆。程序保留3条原始判断，工程汇总形成2个问题组并保留判断映射。冻结前规则指纹变化使旧领取请求被拒；按协议重新规划后正常完成。

这项前向使用是同一专用执行者在有限上下文内逐包实际阅读；没有验证每个任务新建上下文的运行环境适配，也不代表真实项目检出率。大表测试与模型语义小样本测试的范围不得混写。


## 0.4 正常路径与渲染器验证（2026-11-17）

- 自动回归扩展到27项，全部通过。新增小表prepare/inspect/parse/export、未确认映射拒收、隐藏表/1200行偏移表头、回执模板未执行状态、报告空值、来源跳转数据、扩展字段保留、契约字段适配、重复键拒收、脚本转义与输入不覆盖检查。
- 3200测试点程序测试再次通过：3202结构记录，147局部任务，最大领取18882字节，预算20000字节。12个高频索引项明确跳过，不能宣称完成全局语义检查。
- 模板JavaScript通过Node语法检查。尝试Playwright运行真实浏览器时，本环境Chromium因socket权限限制退出，未完成浏览器交互/视觉验证。数据回读与来源保留测试已经完成，二者状态分开。
- Windows/macOS未实机测试；运行脚本使用标准库与平台无关路径API。
- 小表前向使用通过：独立执行者仅使用内置CLI及JSON编辑完成prepare/inspect/parse/export/render；4个Testpoint、2个Feature、29个非空单元格全部审计，未执行语义评审时未显示完成。发现相对输出路径容易误解，调用指南已改为显式RUN/report。

## 0.5 整体与专题路径验证（2026-11-18）

- 自动回归 46 项通过，包含原有 27 项和新增整体/专题/短键恢复/会话预算/并发领取/分片缺口/旧协议混用拒绝等 19 项。
- 同一功能分支、对象专题及未归类补查分片，均保留未解决片间关系，不因任务均 complete 显示完整评审。对象提取 unknown 和明确关系缺口同样保持未完成。
- 两个 SQLite 连接并发领取同一 session 时额度不被重复消费；不同 session 计数不互相覆盖。此测试不等于平台自动提供了独立上下文。
- 五个能力目录通过 quick_validate；旧数据协议/渲染器保持兼容，新任务禁止混用旧 local/cross 计划。

规模命令：`python tests/benchmark_review.py --rows 240 3200 --out result.json`。
本次使用示例 context_limit=204800、output_reserve=32000、prompt_overhead=16000、history_tokens=0、supplement_reserve=8000、safety_margin=16000，按 UTF-8 字节保守估算，数据预算132800。专题上限在此规模样本中显式设为128（默认profile为80），不是自动测得的最佳值。

| 合成 Testpoint 数 | 源行数 | 结构主记录 | 初始任务 | 后续专题/补查 | 两两 cross 任务 | 最大初始包字节 |
| --- | ---: | ---: | --- | --- | ---: | ---: |
| 240 | 246 | 244 | 1 whole | 无 | 0 | 87186 |
| 3200 | 3243 | 3241 | 10 branch | 80 topic＋1 supplement | 0 | 117178 |

主记录恰好覆盖一次，含 Feature 记录所以不等于 Testpoint 数。专题按组集中比较，包含对象全组和相同正文子组，不生成两两组合。程序运行分别约0.091秒/2.966秒（本环境单次记录，非性能保证）；回执为合成数据，专题尚未执行模型评审，不能宣称完成3200条语义review或测得token节省。

另一次独立模型试用在9行、3个Feature、5个Testpoint的合成文件上，使用whole单任务完成来源核查和跨分支比较，识别一组V1/normal下合法值冲突，未将激励子集或V2差异直接判错。父级行H3/H6的附带字段未被现有适配器可靠归类，报告保留2个未知单元格，整体状态为incomplete，没有因whole任务complete而显示全通过。试用后修复分片/并发等程序问题，以上回归覆盖最终程序；未做目标弱模型、真实项目、Windows/macOS或浏览器交互实测。

## 0.5.1 500 行默认 Whole 路由验证（2026-11-18）

- `auto` 已改为按 **确认的 VFL 区域内实际有数据的物理行总数** 决定：`<=500` 走 Whole、`>500` 走 Large；独立 Excel 工作表/区域累计，区域重叠不重复计数，纯格式空行不算。
- `--mode large/whole` 仍可明确覆盖自动路由；任何 Whole 不满足 Token/字节预算时必须拒绝，不得静默改为 Large 或截断。
- `plan/status` 返回 `row_stats`，含 `source_content_rows`、`by_sheet`、`count_basis`、`whole_row_limit`。大表 Large 规划时不额外构建完整 Whole 任务包。
- `python -m unittest discover -s vfl-workflow/tests -q`：**51/51 通过**。新增 500/501 边界、<=500 预算拒绝和数据库原子回滚、纯格式空行、多工作表累计，以及小表显式 Large 的测试。运行中出现原有资源警告，不影响通过结论。
- `benchmark_review.py --rows 240 3200`：240 TP 样本 auto → Whole 1 任务；3200 TP 样本 auto → Large 10 Branch + 80 Topic + 1 Supplement（Topic 仍需模型实际评审）。数字来自合成任务规划与模拟回执，不是大模型语义 Review 或真实 token 的实测。
- 未实测目标 GPT 运行环境的系统提示、历史上下文、模型 Token 统计或准确率。`utf8-bytes` 预算计数非精确 Token；模型实际请求仍须保证剩余额度充足。

## 0.5.2 Whole 传输压缩与提示线索验证（2026-11-18）

- 500 行阈值、`auto/whole/large` 路由与预算失败行为保持 v0.5.1 不变。只压缩 Whole 包的传输表示：已知默认状态字段通过顶层 `record_field_defaults` 说明；真实缺失字段用 `record_fields_absent` 区分；标准单元格来源按 sheet 合并；有额外属性或跨表交错顺序的源引用保持原格式。原始 run SQLite 不改写。
- Whole 包新增受限 `review_hints`：严格同 ID 和同正文归一检索，最多展示24组/每组10条。仅引导模型重点检查，不预先断言重复；未列出的组和组成员计数可见，完整记录仍留在 Whole 包中。模型必须跨分支/跨表自行补查，不能宣称线索已覆盖全部语义关联。
- `python -m unittest discover -s vfl-workflow/tests -q`：**55/55 通过**（相对 v0.5.1 增加4项，覆盖完整往返还原、保留扩展来源和真实缺失状态、候选线索边界、回执引用校验）。
- 基准：`python vfl-workflow/tests/benchmark_whole.py --rows 240 470 --out result.json`，基准使用放宽的 context_limit 仅用于装载对照任务；默认预算适配结果另外展示。由相同新包无损逆转换还原 v0.5.1 风格包进行比较，字节指标不是 GPT 实际 Token。

| 测试点数 | VFL 实际内容行 | v0.5.1 等价包字节 | v0.5.2 包字节 | 节省 | 默认预算是否容纳新包 |
| --- | ---: | ---: | ---: | ---: | --- |
| 240 | 243 | 120,273 | 77,799 | 35.31% | 是 |
| 470 | 473 | 234,584 | 151,170 | 35.56% | 否（Whole 按规则拒绝，不自动 Large） |

- 这是**同一合成源和同一 profile 下的模型输入包 UTF-8 字节对照**，没有调用真实模型；不代表真实 token、评审时长、漏检率或模型判断质量提升。实际业务场景需与真实 VFL、目标模型和正确标注案例再次比对。

## 0.5.3 ≤500 行强制 Whole、跳过预算预检（2026-11-18）

- 覆盖已有 Whole 任务规划、任务存储、任务领取三个阶段的预算拦截点：均跳过 Whole 的 payload/token 测量和超限阻断。`review_plan.budget=null`、`whole_payload_units=null`，Whole 包 `budget.enforcement=disabled`。
- ≤500 个已确认 VFL 区域有内容的物理行，一律只生成一个 Whole；`--mode large` 直接报错。>500 行 auto 仍是 Large 并保留原预算校验；>500 行显式 Whole 也不预检。
- 单元测试使用极端示例 context_limit=100、input_limit=1，仍然成功规划和领取完整 Whole，传入很高的 current-input-tokens 也不触发脚本预检；mock 断言没有调用 budget()、measure()。
- **风险边界**：这里只关闭 Skill 的预算预检，未改变平台模型真实上下文大小。若模型服务端拒绝过长 prompt，不会分包或伪报完成。
- 本测试只验证程序行为；真实模型推理成功率、Token 使用量和 Review 质量仍未实测。

- 自动回归：57/57 通过；Whole 基准在 473 行、紧凑包约 151 KB 的合成样本上成功规划（此前默认预算不容纳）；大表 3200 TP 仍为 10 Branch + 80 Topic + 1 Supplement，使用模拟回执。


## 0.5.4 小表路径验证（2026-11-18）

73项程序测试通过，包括继承自0.5.3的57项与新增16项：Whole边界、未提前领取租约、精简确认映射、双侧证据、伪造引文拒收后重试、过期失败领取恢复、完整原文往返、隐藏/公式/未分类内容、未完成状态、材料指纹篡改和HTML回读。

一次独立模型端到端试跑在10行示例中完成3条流程命令，识别1组同条件合法取值冲突，未把版本差异或测试激励集合包含关系误报为冲突；该试跑不是用户本地较弱模型的准确率测试。优先级规则后续明确为充分证据冲突默认P1。

合成240测试点（243内容行）材料：新review.txt 61142 UTF-8字节，0.5.3 pretty packet 133705字节、同包compact 77821字节。旧包未含新增的未分类原文，新增路径没有截断任何条目原文。新布局核查材料另占约15KB，不计入评审材料对比；规则、工具封装、答案及历史会话另计。497测试点（500内容行）：124878字节，相比旧pretty 275055、compact 159804字节。字节数随环境路径/元数据略变，不等于模型token计数。不能据此换算耗时或宣称已从46分钟降到29分钟以下。

复现：`python tests/benchmark_small.py --rows 240 497 --out small-benchmark.json`。测试数据与完成声明均为合成，仅验证程序流程/报告，不代表模型语义评审。生产运行自动保存small.metrics.json及small.timing.json；材料到提交间隔含排队/工具/人工等待，不是纯推理时间。未执行用户本机浏览器打开、交互视觉验收或真实项目检出率对照。

## v0.5.6 HTML Report 展示专项验证（2026-11-19）

- Python 标准单元测试：88/88 通过（原 84 + 新 4；原测试中的端到端场景增加 `source_sheet_cells` 原表导出断言）。
- 合成数据在 Chromium 中进行了实际脚本执行与 DOM 交互：优先级卡片、类别筛选、红黄绿/确认状态、查看全文、定位 G4、高亮、手动定位 G200、Feature/Testpoint 列表都通过，未出现页面 JS 异常。浏览器采用 `set_content` 装载离线单文件内容，因为容器策略阻止浏览器 `file://` 导航；未在 Windows/macOS 用户本机完成交互验证。
- 渲染可回读内嵌 JSON，证据坐标先核对工作表与合法 A1 单元格格式。对于真实空白单元格链接允许原表定位，不把空白视为渲染失败。
- 该测试使用合成工作簿和模拟问题；没有运行真实模型，也没有测量真实的语义检出率/误报率。


## v0.5.7 六阶段运行进度与重试（2026-11-19）

- 完整自动回归 **98/98 通过**：新增 `test_progress.py` 10 项（含阶段状态、时间占比、并发保护、模型API日志、Html安全、布局失败重试、模型回执拒收后重试、报告导出失败后无重复提交，以及小表完整执行链）。
- 实际 CLI 闭环：`vfl_small prepare/review/finish` 在独立合成工作簿上成功走完，`progress.json`、自动刷新 `progress.html`、`small.timing.json` 和原有分类 `review.html` 均产生；六个阶段的时间与状态可查询。
- 程序阶段使用 `time.perf_counter()`，模型阶段使用 Agent 事件跨度（墙钟时间，可能含工具与人工等待），**没有实测模型纯计算耗时或真实 Token**。模拟回执不代表 Review 检出质量。
- 当前自动阶段计时仅覆盖≤500行 Whole 路径；Large 保持旧执行策略。Windows/macOS 的本机浏览器自动刷新尚未实机验证。
- 使用系统 Chromium (`/usr/bin/chromium`) 通过 Playwright 加载真实生成的离线进度 HTML，实测运行中 `#elapsed` 与当前阶段 `.duration-value` 在 1.3 秒观察窗口内均增长约 1 秒，六行进度与运行态标识正常。未执行用户本机默认浏览器或真实模型 API 测试。


## v0.5.10 列范围及布局快速路径回归（2026-11-19）

- 原 v0.5.9 103 项 + 5 项新测试，完整 108/108 通过。H+ 仅在源工作簿与 HTML 原表存档；不进入布局、模型 Whole、Python 候选、问题统计、未归类审计或字段继承。A 仅辅助定位。
- `prepare` 在标准 B–G 表头下自动生成 `mapping.confirmed.json` 并完成步骤2，`review --auto-core-layout` 可直接推进；G-only 不再要求定向确认，复杂 B–G 公式/合并仍需定向确认，纵向 B–E 父级/描述合并可快速通过。
- 新测试证实 H–AA 单元格任意变化不影响 B–G Review 记录、候选数或 Whole 路由，H+ 独占第1000行不会影响行数，原 Excel SHA-256 不变，HTML `source_sheet_cells` 包含全部 H+ 源数据。
- `benchmark_small.py` 模拟：240 TP 243 行，layout 11,714 B、summary 1,450 B、review.txt 36,635 B；497 TP 500 行，layout 23,793 B、summary 1,450 B、review.txt 70,560 B。均未执行真实 LLM，耗时/字节量不能当作真实模型性能指标。
- 历史章节关于 H 列未映射产生未知单元格的观察，属于 v0.5.10 之前的旧版行为，不应作为本版评审要求。

## v0.5.12 自动布局拒绝原因专项（2026-11-19）

- `python -m unittest discover -s vfl-workflow/tests -q`：**121/121 通过**（继承 v0.5.11 的 111 项，新增 `test_layout_reject_reasons_0512.py` 的 10 项）。
- 普通 `A4:E4` 或 `A4:Z4` 单行辅助标题合并在没有 B–G 正式记录时通过；B/C/D/E 数据区纵向父级合并通过；区域外合并及 H+ 纯合并不触发 B–G 布局拒绝。
- `F10:G10` 横向测试点合并、标题行与真实 TP 交错、`A4:E5` 复杂跨行、F12 公式、非标准表头均保留阻断；`prepare` 与 `layout-summary.txt` 暴露工作表、范围/坐标和具体原因。
- 对 31 个结构公式疑点返回前24条坐标并保留 `auto_core_layout_reject_reason_count=31` 与按代码分类计数，避免无限扩张模型布局材料。
- 合成测试不构成真实目标本地模型的 Token 或耗时实测；实际表中如有其它影响 B–G 的合并仍可能需要定向核查。

## v0.5.13 Windows review.txt 字节与 bundle 完整性

- `vfl_small.py` 在 Windows 与类 Unix 环境均以 UTF-8 + LF 字节写入 `review.txt`；bundle ID 直接对同一字节哈希，`finish()` 仍以 `read_bytes()` 严格检验原始内容。
- 新增 `tests/test_windows_bundle_0513.py` 四项，包括在 Linux 上故意模拟 Windows `Path.write_text` 的 CRLF 转换；旧写入方式会使后续 bundle 校验失败，新写字节方式正常。
- 显式将已生成文件的 LF 改为 CRLF 必须拒收；Unicode 与多行单元格原文经 JSON 行表往返保持一致。
- 本轮为 Python/操作系统文件 I/O 兼容性修复，尚未在原用户 Windows PowerShell 及真实 LLM 运行环境实测；不可据此证明模型评审准确率或耗时变化。
