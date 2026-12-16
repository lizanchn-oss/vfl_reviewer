# VFL Skill Suite 0.6.1 ｜ 大表分批评审

适用于已有 Excel VFL 的内部一致性初审。用本地路径把工作簿交给 Python。模型每次只接收一个独立任务，Python 负责表头校验、父级继承、候选检索、进度和报告。原表只读，结论供作者复核。规格覆盖与修订需要单独提出。

## OpenCode 用户先看这里

解压安装版 ZIP，保留现有 0.5.30 或 0.6.0 目录。完整包用户可进入 source/vfl-skill-suite-v0.6.1 使用同样的命令。旧运行目录仍用原版本收尾。

### 1　一次安装

使用 Python 3.10+。在解压目录中执行，替换项目路径。也可把这段交给已有 OpenCode 窗口执行。Windows 可将 python3 换成 py -3。首轮建议用公司允许的测试项目，须已配置内网模型。

```sh
python3 install_opencode.py --project "/path/to/project" --check
python3 install_opencode.py --project "/path/to/project"
```

安装器只调用 opencode --version 检查主版本，向项目 .opencode/skills/ 放入五个技能，向 .opencode/agents/ 放入 vfl-auditor.md。它不修改模型、密钥或全局设置。V1 和 V2 分别使用相应的权限模板。重名时停止，不覆盖旧版。公司封装命令可用 --exe 指向实际可执行文件。手动安装也可复制五个目录，并将 vfl-workflow/assets/worker-v1.md 或 worker-v2.md 按实际版本复制为 .opencode/agents/vfl-auditor.md。请检查全局目录没有同名旧技能。

### 2　继续用熟悉的窗口

在项目根目录重新打开 OpenCode，保持平时使用的主 Agent。vfl-auditor 专供逐包调度，请勿将它选为主窗口 Agent。用 /models 核对完整内网 provider/model 标识。新命令的默认模型可能与当前窗口不同。把下文的占位词换成实际标识，也可事先设置 VFL_OPENCODE_MODEL。无需另配 API Key。

**只做兼容性检测**　可直接发送以下文字。

> 使用 vfl-workflow 做 OpenCode 兼容性自检。先执行 doctor，再用内网模型 PROVIDER/MODEL 执行 probe。只测两次合成请求，不读取 Excel。返回是否通过和停止原因。

**试跑随包样例**

> 使用 vfl-workflow 和内网模型 PROVIDER/MODEL，通过 OpenCode 独立会话评审 .opencode/skills/vfl-workflow/assets/DEMO.xlsx。运行目录用 work/demo01。完成后给我 HTML 报告和覆盖统计。不要加载整表，不直连 API。

检查 G4 和 G8 是否被识别为 MODE=1 的写入权限冲突。G5 的条件是 MODE=0，G9 只有说明，应单独提示。样例只检查基本链路，不能据此推断真实项目检出率。

**正式评审**

> 使用 vfl-workflow 和内网模型 PROVIDER/MODEL，按原表头规则只读评审 ./xxx.xlsx。请用 OpenCode 逐包独立执行完整队列，目录用 work/r01。中断后沿用该目录续跑。只汇报进度、检索限制、阻塞与报告路径，不能隔离时保留进度，不直连 API。

### 3　必要时在终端诊断

下列命令均从项目根目录执行。替换模型名，按需使用。review 包含自动探测，独立 probe 仅用于检查环境。每次启动存在待发任务的 review 会先执行两次合成请求。--limit 默认 1，按正式尝试计数，不含探测。0 为完整队列。--report 可在达到批数限制时也导出报告。

```sh
python3 .opencode/skills/vfl-workflow/scripts/vfl_opencode.py doctor
python3 .opencode/skills/vfl-workflow/scripts/vfl_opencode.py probe --model PROVIDER/MODEL
python3 .opencode/skills/vfl-workflow/scripts/vfl_opencode.py review --model PROVIDER/MODEL --run work/r01 --source ./xxx.xlsx --limit 1 --report
python3 .opencode/skills/vfl-workflow/scripts/vfl_opencode.py review --model PROVIDER/MODEL --run work/r01 --limit 0
python3 .opencode/skills/vfl-workflow/scripts/vfl_batch.py --run work/r01 status
```

需要更大批次时，首次 review 加 --profile .opencode/skills/vfl-workflow/assets/batch-profile-wide.json。续跑不要再带 profile、mapping、aliases 或 reuse。只有状态和简短诊断回到主窗口。完成后查看 work/r01/report/review.html。进程运行中可查 status。正常退出后 last-dispatch.json 留存本次摘要。并发写入被拒时先查原进程，锁随进程退出释放，不要删除锁文件。

### 调用边界与限制

- 调度器从当前项目执行 opencode run --format json --model 指定模型 --agent vfl-auditor。每次通过 stdin 发送一包，禁止使用续接参数。仅接受带会话 ID 的受支持 JSON 行事件。探测校验两个随机回显值和不同的会话 ID。会话 ID 仅能检验可见的会话区分，无法证明服务端内部实现或实际模型路由。
- 每包单独启动 OpenCode，耗时和费用取决于内部部署。CLI 另有系统提示、工具和推理消耗。配置中的输出 token 用于任务规划，CLI 的实际生成上限由公司环境决定。新窗口沿用项目配置，工具权限、插件、日志及会话留存仍由 OpenCode 管理。模板请求禁止工具使用，检测到工具事件会停止提交。事件检测无法撤销已发生的操作。请只在可信项目及公司的受控环境内运行，确认工具及分享策略生效。
- 版本、参数、会话或 JSON 格式不兼容时暂停。已建队列可用 vfl_batch.py 的 next / submit 交接。详细诊断和原生子任务操作见 [OpenCode 指南](vfl-workflow/references/opencode.md)。不直接连接备用服务。没有提供专用 Codex 调度器。
- 本地工作簿、数据库与 HTML 含原始数据，报告可能包含 H+。向 CLI 提交的正文取自 B–G。主窗口只需 Excel 文件路径。禁止在对话内粘贴密钥或整表。
- 参考 [OpenCode CLI](https://opencode.ai/docs/cli/)、[模型选择](https://opencode.ai/docs/models/)、[Agent](https://opencode.ai/docs/agents/)、[权限](https://opencode.ai/docs/permissions/) 和 [Skills](https://opencode.ai/docs/skills/)。企业封装以实际探测为准。

## 其他宿主、离线和 API 模式

以下沿用文件队列和直连模式，使用新 RUN，示例工作目录为解压根目录。OpenCode 自动调度请直接使用上文 review，无需事先 plan。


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

R 代表记录，P 代表候选关系。每个正式记录分配一次局部检查，所有已生成候选都安排双端同批比较，保留父级。检索按倒排表和每条候选上限筛选，同 ID 或完全同文 Feature 的补充比较以组内首条为中心。未穷举所有两两组合。all_scheduled_reviewed 只表示计划内回执齐全。检索受限或结构存在未决信息时，报告可能仍为 incomplete。即使 declared_review_complete 为真，也不能推导出没有遗漏或设计正确。

## 版本边界

0.6.1 将已有 Excel 内部评审统一到 vfl_batch.py。原 Whole、Large 脚本和参考材料保留以兼容旧流程，勿混用同一个 RUN。生成、修订、规格对照仍按对应技能单独开展。完整包中的 VALIDATION.md 说明实测范围、命令和限制。
