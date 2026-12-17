# VFL 0.6.3 ｜ 在 OpenCode 窗口评审大表

你只需在现有主窗口发起任务。Python 通过 OpenCode 的 Agent Client Protocol（ACP）管理一个后台评审进程，分批发送当前记录。会话达到预算后，原进程创建新会话。整个流程无需另设模型 API 密钥。公司版需要开放 ACP、会话选项和允许使用的内网模型。

## 安装

解压 vfl-skill-suite-v0.6.3.zip。完整包用户可以直接进入 source/vfl-skill-suite-v0.6.3。Python 3.10+，Windows 可用 py -3。请先保留旧安装和旧 RUN。推荐在已能使用公司模型的独立测试项目里安装。安装器遇到同名技能会停止。升级时将旧五个目录备份到所有技能搜索路径以外，原版本任务仍用原版本完成。

在解压后的安装目录中执行，替换实际项目路径。也可以将安装步骤交给主窗口。

```sh
python3 install_opencode.py --project "/path/to/project" --check
python3 install_opencode.py --project "/path/to/project"
```

安装器按 opencode --version 将五个技能放到 .opencode/skills/，把对应 V1 或 V2 的受限工作角色放到 .opencode/agents/vfl-auditor.md。不会更改公司模型和全局配置。封装命令可用 --exe 提供可执行文件的路径。仅安装到另一台机器时可用 --major 1 或 --major 2 指定已核实版本。

从项目根目录重新打开 OpenCode，保留日常主 Agent。通过 /models 取得公司批准的完整 provider/model 标识。将下文的 PROVIDER/MODEL 替换成该标识，或在启动主窗口前设置 VFL_OPENCODE_MODEL 环境变量。不要粘贴密钥。当前窗口的名称不一定是后台进程的模型 ID。

## 建议直接发送给 OpenCode 的三段话

**第一次，验证公司环境。**

> 使用 vfl-workflow 运行 doctor 和 probe --transport acp，使用批准的内网模型 PROVIDER/MODEL。只做合成测试，不读取公司表格。告诉我模型和 vfl-auditor 是否成功选中，合成冲突与不同模式对照是否通过。若失败，报告原因并停止，不要改用逐批启动。

**第二次，检查内置样例。**

> 使用 vfl-workflow，以 PROVIDER/MODEL 和 --transport acp 完整评审 .opencode/skills/vfl-workflow/assets/DEMO.xlsx。使用新目录 work/demo063，执行到抽查结束，交付 HTML 和统计，禁止回读整表。

检查 G4 与 G8 的同条件冲突、G5 的不同模式和 G9 的单侧说明。完整包 demo/acp-report/review.html 人为安排了置信度分歧，供查看界面。真实模型不必出现相同分歧。

**日常评审，仍然只用一个窗口。**

> 使用 vfl-workflow 和内网模型 PROVIDER/MODEL，按原表头规则只读评审 ./xxx.xlsx。使用 vfl_opencode.py review --transport acp --run work/r01 --source ./xxx.xlsx --limit 0。按预算换会话并执行独立抽查。只返回报告路径、批次增幅、高风险补查已审与未安排、组覆盖、检索限制和复评分歧。若中断就沿用该 RUN 续跑，若不兼容请暂停。

## 新增的检索补查

正常 review 会自动启用，无需新开终端。保留 0.6.2 原有比较，按对象、适用条件、属性和预期，优先补查未覆盖的取值差异及疑似重复，再对原截断区分层抽样。无需手调 Top-K。沿用原两行表头和 B/C、D/E、F/G，A 辅助，H+ 仅保留在本地原表视图。源文件不改动。

先填原关系批次空位，再最多增加原关系批数的 5% 向下取整。初始正式总批数增幅也受此限制。小表若不足 20 个关系批次，只用空位。复评、探测、拆批、重试和实际 token 开销单独统计。预览命令显示 base 原批数、added 新增批数、extra_pairs 补入关系和 waiting_high_risk 未安排数。

打开 report/review.html 的“重复与冲突 · 检索覆盖”。先看高风险线索是否未安排，再看组代表和组内对次。展开示例可跳转双方坐标。对于高频词组等无法逐对计数的限制，报告单列事件数。不能从组覆盖率推断真实检出率。完整包中 demo/recall-report/review.html 和 demo/RECALL.xlsx 演示中英混写案例，回执为模拟数据。完整包另含 demo/RECALL-5000.xlsx 和 demo/recall-5000-report/review.html，便于在内网重复测试。

- retrieval-coverage.json 提供汇总。supplements.jsonl 列出补查理由、双方坐标、结果状态和未排原因。
- risk-groups.jsonl 保存分组明细。topk-unassigned.jsonl 列出仍未进入正式计划的明确关系，按短键对照 sources.json。明细之间可能重叠。
- 具体统计口径见安装目录 vfl-workflow/references/recall.md。交付时保留整个 report 目录。

## 诊断与续跑

以下命令从已安装的项目根目录执行。review 自带探测，不要求每次额外执行 probe。vfl_preview.py 为纯本地估算，对新表使用临时目录快照，对已有 RUN 只读。它输出初始批数，不含抽查、拆包、缓存、探测和重试。

```sh
python3 .opencode/skills/vfl-workflow/scripts/vfl_opencode.py doctor
python3 .opencode/skills/vfl-workflow/scripts/vfl_opencode.py probe --transport acp --model PROVIDER/MODEL
python3 .opencode/skills/vfl-workflow/scripts/vfl_preview.py --source ./xxx.xlsx
python3 .opencode/skills/vfl-workflow/scripts/vfl_opencode.py review --transport acp --model PROVIDER/MODEL --run work/r01 --source ./xxx.xlsx --limit 3 --report
python3 .opencode/skills/vfl-workflow/scripts/vfl_batch.py --run work/r01 status
python3 .opencode/skills/vfl-workflow/scripts/vfl_opencode.py review --transport acp --model PROVIDER/MODEL --run work/r01 --limit 0
```

--limit 默认 1，0 为跑完，正数限制正式尝试和复评合计，不含前两次探测。前几批可能全是局部任务。复评在初审结束后执行，预算用尽可在同一 RUN 继续。中断后先看 status，进程仍在写入时请等待。续跑时不再传 --profile、--mapping、--aliases、--reuse。每次恢复用新会话，未提交批次可能重发。不要反复以单批方式启动。--report 可在提前暂停时导出阶段报告。

## 档位和轮换

| OpenCode 配置 | 单批局部上限 | 关系上限 | 输入字节预算 | 输出规划 |
|---|---:|---:|---:|---:|
| glm-200k-8k.json |100|100|65536|8192|
| glm-200k-16k.json，默认 |128|200|65536|16384|
| glm-200k-24k.json |192|300|98304|24576|
| glm-200k-32k.json |256|400|114688|32768|

仅在第一次 review 传入 --profile .opencode/skills/vfl-workflow/assets/glm-200k-24k.json 即可换档。实际输出受公司部署限制，配置无法强制提高服务端上限。输出上限未确认时建议先试默认档，若已知仅 8K 则选 8K。确认人工抽查结果、用量与重试率后再扩大。32K 供压力对照。

- 200000 为用户提供的近似上下文，预留 40000。程序按上下文、每批输入字节、输出估算和任务条数多重限制分包。CLI 自身加载的系统提示和工具开销可能另计。
- 默认最多连续 6 个正式批次，--turns 可设 1 至 12。局部和关系任务分开。优先参考 ACP usage_update 的当前用量，报告的可用窗口较小时下调预算。缺少可信反馈时用 UTF-8 字节和输出余量保守累加。这是估算，未使用 GLM 分词器。
- 密集发现、预算不足、跨任务类型或回执错误会换会话。续接上下文溢出时原包先换会话重试。新会话仍超限则拆包，不截断原文。单条无法容纳时保留阻塞。连续超限、权限异常、模型变化或探测失败时暂停。需要逐批隔离时设 --turns 1，仍复用后台进程。
- 主窗口只读进度。ACP 使用标准输入输出，组件不直接请求模型 API。OpenCode 仍受项目配置、插件和会话留存策略影响。模板要求禁用工具，程序拒绝客户端权限请求和工具事件。事件检测不能撤销已执行的操作，请在可信项目内先验证角色与路由。

## 如何判断评审是否完成

查看 RUN/report/review.html 总览和 review.json。每个正式单元须有回执，关系任务须有双方原文及必要父级。局部和关系各抽第 1、21、41… 个完成批次，换会话、换批号并反转顺序复评。系统保留双方结论，对照问题类型、置信度和引用集合，忽略措辞差异。抽查使用同一模型，双方一致仍可能出错。存在分歧时点击 HTML 总览的“待人工核对”，按坐标检查原表。分歧不会自动覆盖初审或计为第二个初审发现。

- all_scheduled_reviewed 只看初审。另查 acp.sample_done、sample_total 和 differences。抽查未完成、发现分歧、结构未决或检索受限时报告保留限制，不宣称全表已通过。
- acp-turns.jsonl 逐轮记录会话哈希、预算估算、轮换原因、耗时。rechecks.jsonl 保存抽查的两份回执。cli-sessions.jsonl 每会话仅记录首个批号。calls.jsonl 只计正式尝试。coverage.jsonl、links.jsonl、sources.json 和 retrieval-limits.jsonl 分别用于核查覆盖、关系、坐标及检索限制。
- 会话复用省去了重复启动，服务可能仍需处理历史。耗时和实际 token 应查看内网日志。模型只接收选取的 B–G 正文，原始工作簿、快照、数据库及本地报告可能包含 A、H+、路径和敏感信息。请按公司要求保管。

## 若公司版本不兼容

推荐指令显式传 --transport acp，失败即停。只读检查 opencode acp --help、版本、模型 ID 和工作角色，不要绕过公司策略。acp_options_unsupported 表示无法用受支持的会话配置确认模型和角色。semantic_probe_failed 表示合成对照没通过。acp_timeout、acp_closed、mixed_session 或其他错误先看 last-dispatch.json 和进度。不要用不受信任服务替代。

命令行省略 --transport 时采用 auto，特定不兼容错误发生在首次探测提示前可切回逐包 run。--transport run 明确选择旧方式。旧方式每包启动独立进程，只测两次随机回显，不含 ACP 语义探测和抽查。仍有离线和直连 API 路径，详见安装包 README。旧工作流可保留在独立目录。

参考 [OpenCode ACP](https://opencode.ai/docs/cli/acp/)、[CLI](https://opencode.ai/docs/cli/commands/)、[模型选择](https://opencode.ai/docs/models/)、[权限模板](https://opencode.ai/docs/permissions/) 及 [ACP 会话配置](https://agentclientprotocol.com/protocol/session-config-options)。

## 其他宿主、离线和 API 模式

以下沿用文件队列和直连模式，使用新 RUN，示例工作目录为解压根目录。OpenCode ACP 调度请直接使用上文 review，无需事先 plan。


1. 将安装 ZIP 解压到独立目录。命令行可直接从含本文件的目录运行。若用 Agent，将五个 vfl- 开头的目录作为同级目录放到客户端支持的 skills 根目录，保留脚本与相对路径。备份旧版，避免同名技能或脚本混装。旧 RUN 用旧版收尾。
2. 使用 Python 3.10+，新批处理入口只依赖标准库和 SQLite。命令示例使用 python3，Windows 可换成 py -3。目录和 Excel 路径按实际情况替换。每次新评审使用新的 RUN 目录，工作目录不要放在技能目录中。
3. **只提供本机文件路径。** 如果客户端在上传时自动展开 Excel，会在技能执行之前占用上下文。请用终端启动，也可以向有文件权限的 Agent 发送以下指令。

> 使用 $vfl-workflow 只读评审指定路径的 Excel。先用 vfl_batch.py 执行 prepare 和 plan，仅回复表头确认结果和工作量。不要读取整表或完整报告。默认离线，每个文件交给独立会话，无法隔离就保留队列。

先执行以下命令。完整交付包内的 demo/DEMO.xlsx 可用于试跑。

```sh
python3 vfl-workflow/scripts/vfl_batch.py --run work/r01 prepare "/path/to/VFL.xlsx"
```

确认 auto_core_layout_confirmed 为 true 再选下方一种路径。若为 false，检查 work/r01/layout-summary.txt 和 mapping.draft.json。按 [原表头基线](vfl-structure-parser/references/header-baseline.md) 核实差异。以下命令仅查看指定页面的局部结构。

```sh
python3 vfl-workflow/scripts/vfl_excel.py --run work/r01 inspect --sheet vmm_planner --start 1 --end 8 --out work/r01/window.json
```

有证据后将草案另存为 confirmed.json，保留 source_sha256，填写正确区域、basis 和 confirmed=true。下方 plan 命令附加 --mapping work/r01/confirmed.json。未确认时不要强行执行。

**原始规则**　优先核对 vmm_planner，按原有两行表头回退查找，保留原始 discrption 拼写。A 辅助定位，B/C 一级 Feature，D/E 二级 Feature，F/G 测试点。单独 G 的说明待确认。H 及其右侧不参与评审。完整本地快照和报告含原表数据、H+ 和文件路径，请按内部资料保管。

## 离线任务文件

```sh
python3 vfl-workflow/scripts/vfl_batch.py --run work/r01 plan
python3 vfl-workflow/scripts/vfl_batch.py --run work/r01 next
```

打开 next 返回的单个文件，把 messages 按 system、user 的顺序放入新的模型上下文。若只有单输入框，可依次粘贴两段 content，明确后段为待审数据。只将模型最终 JSON 对象保存为 work/r01/reply.json，UTF-8 编码。模型无需读取 Excel、数据库或旧任务。

```sh
python3 vfl-workflow/scripts/vfl_batch.py --run work/r01 submit work/r01/reply.json
python3 vfl-workflow/scripts/vfl_batch.py --run work/r01 status
python3 vfl-workflow/scripts/vfl_batch.py --run work/r01 report
```

重复 next、独立评审、submit。未提交时 next 返回同一任务。缺项、重复、批号错误、引用越界或双边证据不足会拒收。修正本批回执即可继续。没有待发任务还需检查 blocked。不要在同一对话逐批粘贴，不要用模拟回执处理真实数据。离线模式需要人工或能为每包新建上下文的宿主调度。几百批以上可优先使用 OpenCode 调度。

## 内网 API

仅在已确认公司允许并核对目标地址后使用。新 RUN 的 prepare 与上文相同。将 vfl-workflow/assets/batch-profile.json 复制到 work/r01/profile.json，把 model 改为实际部署标识。也可以只写一个字段，其他字段使用默认值。

```json
{"model":"REPLACE_WITH_DEPLOYMENT_ID"}
```

在终端环境中设置 VFL_API_URL 为完整 HTTPS Chat Completions 地址，按需由密钥管理工具注入 VFL_API_KEY。不要在配置、对话或脚本中写密钥。程序不校验公司域名归属，须自行核实内网地址。禁用环境代理和 HTTP 重定向，仅本机回环测试允许 HTTP。除 run-api 外其他新命令不调用网络。

```sh
python3 vfl-workflow/scripts/vfl_batch.py --run work/r01 plan --profile work/r01/profile.json
python3 vfl-workflow/scripts/vfl_batch.py --run work/r01 run-api --limit 1
python3 vfl-workflow/scripts/vfl_batch.py --run work/r01 status
python3 vfl-workflow/scripts/vfl_batch.py --run work/r01 report
```

先检查一批的回执、usage、耗时和原文证据。--limit 按 HTTP 尝试次数计，默认 1。验证后可用 --limit 10 逐步扩大，再用 --limit 0 持续处理待发任务。完成后重新执行 report 刷新报告。一个 RUN 同时只用一个写入进程。中断后运行 status，再次使用 run-api 即可续跑。未提交时可能重发最后一次请求。

- 请求为非流式 POST，包含 model、messages、max_tokens、stream=false。响应要求 choices[0].finish_reason 为 stop，message.content 为 JSON 字符串。可选 Bearer 认证。若网关只支持专有协议，请使用离线路径。
- 上下文超限、413 或 length 触发二分，连续三次超限暂停。单个不可拆任务保留为 blocked，不截断。无效响应和临时传输错误有限重试，持续错误暂停，检查 stop 和当前状态。已指定模型的计划也能用 next / submit 补交。默认 offline 计划无法直接启用 API。
- 不将约 200K 当成已验证预算。保守档预留输出 4096，局部最多 32 条、关系最多 20 对。试验档 batch-profile-wide.json 预留输出 8192，最多 64 条、100 对。实际还受每包输入字节上限和输出估计约束。试验档适合先抽查，问题密集时可能需要拆小。
- UTF-8 请求上限取 input_bytes 与 context_tokens 减去 reserved_tokens 和 output_tokens 后的较小值。按每字节占一个 token 做保守估算。没有使用 GLM 的分词器，代理附加提示与推理开销也可能影响容量。输出条数上限还取决于 (output_tokens - 128) 整除 output_per_item。

## 排障和复核

```sh
python3 vfl-workflow/scripts/vfl_batch.py --run work/r01 list --state blocked
python3 vfl-workflow/scripts/vfl_batch.py --run work/r01 find --key R000001
python3 vfl-workflow/scripts/vfl_batch.py --run work/r01 find --query DMA_CTRL --offset 0
python3 vfl-workflow/scripts/vfl_batch.py --run work/r01 split BATCH_ID
python3 vfl-workflow/scripts/vfl_batch.py --run work/r01 retry BATCH_ID
```

split 用于待发任务，retry 仅恢复符合当前预算的阻塞任务。更换原文件、规则或预算时新建 RUN，避免覆盖状态。plan --reuse OLD_RUN 可选择复用同模型版本、规则、别名、输出预算和相同任务内容的已验证回执，含 pending_review 的批次排除。默认关闭，仅复用可信的既有结果。plan --aliases FILE 可提供如 {"confirmed":{"DMA_CTRL":["DMA_CTL"]},"suspected":{}} 的别名映射。

报告入口为 RUN/report/review.html，可离线查看问题和坐标。review.json 保留结构化结果。coverage.jsonl 逐项记录任务及回执来源，links.jsonl 保存候选关系，sources.json 将短键映射到坐标，retrieval-limits.jsonl 记录检索限制，calls.jsonl 记录接口调用状态及服务返回的用量。大型报告请在浏览器打开，避免重新送入模型。

R 代表记录，P 代表候选关系。每个正式记录分配一次局部检查，原始候选与已排入的补查关系都执行双端同批比较，保留父级。超出补查预算的线索单独留档。检索按倒排表和每条候选上限筛选，同 ID 或完全同文 Feature 的补充比较以组内首条为中心。未穷举所有两两组合。all_scheduled_reviewed 只表示计划内回执齐全。检索受限或结构存在未决信息时，报告可能仍为 incomplete。即使 declared_review_complete 为真，也不能推导出没有遗漏或设计正确。

