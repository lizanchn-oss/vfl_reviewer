# Whole 评审：六阶段计时与进度（v0.5.30）

**布局快速路径：** 匹配标准 B–G 时，Python 可在 prepare 阶段直接完成步骤2“布局确认”，进度页记录这次自动确认的短耗时；只有 B–G 核心结构不明确才产生模型核查墙钟时间。H+ 完全不读取和确认。
该协议适用于 `vfl_small.py prepare → review → finish` 的 ≤1000 行 Whole 路径。**不得**为计时额外拆分或重新执行模型 Review；不修改 Excel、候选发现、任务回执和 HTML 检视内容。大表 Branch/Topic 仍走原协议，此六阶段概览不冒充大表全部任务的统计。

## 计时含义

| 编号 | 名称 | 真实开始 / 结束事件 | 计时来源 |
|---|---|---|---|
| 1 | 提取 Excel | `prepare` 开始 / `layout.txt` 写出完成 | `time.perf_counter()` 程序精确计时 |
| 2 | 模型确认布局 | 步骤1结束 / `review --mapping` 开始并接受确认映射 | Agent 事件间墙钟计时 |
| 3 | 生成评审材料 | 结构解析开始 / `review.txt` 与 `answer.json` 准备完成 | `time.perf_counter()` 程序精确计时 |
| 4 | 模型整体评审 | 步骤3结束 / Agent 调用 `finish --answer` | Agent 事件间墙钟计时 |
| 5 | 校验评审结果 | `finish` 开始 / 回执校验并提交 SQLite 成功 | `time.perf_counter()` 程序精确计时 |
| 6 | 生成报告 | `export_report` 开始 / `review.json`、`review.html` 渲染结束 | `time.perf_counter()` 程序精确计时 |

开始/结束时间为**本机本地时区的 ISO 8601 时间**，JSON 还记录 epoch 秒；耗时使用秒数（毫秒精度显示），每阶段 `status` 为 `pending/running/completed/failed`。`attempts` 保留每次失败、重试的开始、结束、耗时和原因，`retry_count` 与 `failed_attempts` 分开。

**不得混淆：** 阶段2、4的耗时是 Agent 事件跨度，可能包含模型排队、工具、网络和人工停顿，不等于纯模型计算时间。只有本地模型平台**真实提供**的日志才能额外录入 API 耗时及 Token；未提供时显示未知，不得估算或捏造。总耗时按步骤1开始到步骤6结束的墙钟时间计算，阶段耗时占总时间的百分比据此计算；未归属间隔单列。失败重试耗时计入对应阶段的累计耗时。

## v0.5.30：4.1–4.4 由阶段产物自动转换

4.1–4.4不再由 Agent 手工上报子阶段。阶段开始/结束由严格保存命令观察：

| 子阶段 | 启动边界 | 转换命令 |
|---|---|---|
| 4.1 索引级初筛与候选发现 | Whole模型阶段开始 | 自动开始 |
| 4.2 候选语义裁决与锁定 | `save-candidate-ledger` 成功 | 程序自动 |
| 4.3 Finding身份绑定与持久化 | `save-candidate-decisions` 成功 | 程序自动 |
| 4.4 证据整理与最终答案 | `save-findings-draft` 成功 | 程序自动 |
| 4.5 答案机械预检与定向修正 | 首次 `check-answer` | 程序自动 |

合法序列：`review`（自动4.1）→ `save-candidate-ledger`（自动4.2）→ `save-candidate-decisions`（自动4.3）→ `save-findings-draft`（自动4.4）→ `plan-evidence` → 0–N次 `apply-answer-batch` → `check-answer`（自动4.5）→ `finish`。不要手工调用 `vfl_progress.py substage`；保存命令会校验当前阶段和前置产物，跳阶段或倒序保存会被拒绝。

4.1包含完整索引扫描和候选清单构造；4.2包含 hints/markers、必要 search/show-record 与一次裁决；4.3包含身份映射准备、校验和骨架持久化；4.4包含 evidence-plan、必要全文读取、最终 reason/evidence 组织和 batch 保存。所有子阶段仍是 Agent 墙钟跨度，不等于纯模型API时间。程序自动边界减少手工上报误差，但不能观测隐藏Thinking内部各项耗时。

## 默认行为：零额外模型调用

- `prepare` 在 Excel 提取前写入 `RUN/progress.json` 与 `RUN/progress.html`，步骤1正在运行；结束后立即标记步骤1完成，开启步骤2。
- 模型完成布局核查并调用 `review`：确认映射有效后关闭步骤2；步骤3程序计时结束，自动开启步骤4。无须让模型为计时生成新的推理结果。
- 模型写好 `answer.json` 并调用 `finish`：关闭步骤4，步骤5和步骤6分别精确计时。最终 CLI 返回 `performance` 汇总和报告路径。
- 校验失败时步骤5记录一次失败；系统自动重新开启步骤4，用于计入 Agent 修正答案的时间；再次 `finish` 会产生步骤5的重试记录。报告生成失败时保留步骤6失败记录，直接再次 `finish` 重试**报告导出**，不重复提交 Review 任务。
- 程序崩溃或 Agent 未能进入下一步时，当前阶段保留 `running`，不假装已经完成。Agent 必须明确记录失败后才可重试；不能在空闲时自动宣布完成。

## 运行中查看进度

第一条 `prepare` 执行后即可在浏览器打开 `RUN/progress.html`。页面为离线单文件，**每4秒自动刷新**，六个步骤显示开始时间、结束时间、耗时、状态、重试次数、所占比例；点击阶段重试详情可看每次尝试。无需外部服务、CDN或用户联网。

也可在**另一个终端**实时查看：

```bash
python "WF/scripts/vfl_progress.py" --run "RUN" watch --interval 2
```

或者查看最新快照：

```bash
python "WF/scripts/vfl_progress.py" --run "RUN" status
python "WF/scripts/vfl_progress.py" --run "RUN" status --json
```

浏览器/终端实时进度只从 `progress.json` 读取、展示，不扫描模型对话历史或源工作簿，不使用模型 Token。运行中正在进行的阶段按最近事件启动时间持续显示已过去的墙钟时间。HTML 的浏览器自动刷新可能受用户的浏览器安全策略限制；CLI 日志和 JSON 始终可用。

## 异常、手动 Agent 事件和真实调用日志

Agent 在步骤2或4确实失败而未调用下一条正式工作流命令时，可执行：

```bash
python "WF/scripts/vfl_progress.py" --run "RUN" event layout fail --note "布局核查失败原因"
python "WF/scripts/vfl_progress.py" --run "RUN" event layout start --note "重新核查布局"
python "WF/scripts/vfl_progress.py" --run "RUN" event model fail --note "模型调用失败原因"
python "WF/scripts/vfl_progress.py" --run "RUN" event model start --note "模型评审重试"
```

成功阶段已经完成却因**程序拒收回执**需要重新思考时，`finish` 自动生成步骤4的新尝试；人工明确重评时使用 `event model start --retry-completed`。不得通过补写开始和结束事件制造虚假的成功记录。

若模型调用平台返回 API 级耗时和 Token 统计，可在当前/最近一次模型阶段中附加原始日志数字：

```bash
python "WF/scripts/vfl_progress.py" --run "RUN" usage model \
  --seconds 42.7 --input-tokens 10240 --output-tokens 980 --source "真实本地模型API日志"
```

`usage layout` 也支持。命令可重复调用，逐次累计并保留来源字段。`--seconds` 是平台实测模型调用时长，不取代步骤4的墙钟耗时；未取得数据不要调用。

## 最终交付

保留 `RUN/progress.json`（可机读）、`RUN/progress.html`（实时/最终明细），以及兼容旧版的 `small.timing.json` 和原有 `RUN/report/review.html`。最终至少反馈**六阶段、总耗时、各阶段占比、失败次数/重试耗时**。只有读取过真实 API 日志时，才能展示模型调用耗时与 Token。`progress.html` 独立于审查报告，不修改发现与判断。大表性能计时后续另行实现，不能用小表计时覆盖大表任务。

## v0.5.18 兼容说明

此前由 Agent 手工上报4.4的方式已被 v0.5.19 的 `save-findings-draft` 自动边界取代。第一次 `check-answer` 仍自动开启4.5；预检程序耗时与 Agent 墙钟时间不能相加冒充模型推理时间。
