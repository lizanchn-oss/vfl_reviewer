# VFL 0.6.4 ｜ CodeAgent 与 OpenCode 原生子代理

本版默认在你正在用的 CLI 窗口内工作。CodeAgent 用户不需要安装 OpenCode。两种宿主共用五个技能。主代理执行本地 Python 并调用宿主的子任务工具，子代理逐份读取任务、写回独立 JSON。无需另开命令行窗口或配置 API 密钥。

## 安装或升级

1. 备份现有五个 vfl- 开头的技能目录到技能搜索路径之外，保留旧 RUN。旧任务用原版本收尾，0.6.4 建新 RUN。不要在同一宿主加载两套同名技能。
2. **最简单的方式**是解压 vfl-skill-suite-v0.6.4-skills-only.zip，把里面的五个文件夹并排放到当前宿主能够识别的技能目录。CodeAgent 可沿用你放 0.6.3 的位置。不要额外嵌套一层目录。OpenCode 可沿用项目的 .opencode/skills。无需安装 vfl-auditor 角色。
3. 如需用脚本安装，解压标准安装包，在解压根目录执行以下两行。替换为实际技能父目录。命令适用于 Python 3.10+，Windows 可将 python3 换为 py -3。

~~~sh
python3 install.py --skills-dir "/实际的技能父目录" --check
python3 install.py --skills-dir "/实际的技能父目录"
~~~

安装器只复制五个技能，遇到同名目录会停止。不检查厂商 CLI，也不编辑宿主配置。重新加载技能或重开项目。确认 vfl-workflow 标题显示 0.6.4。如果主代理仍然自动执行 opencode doctor，请核对旧指令、同名技能和当前实际加载的目录。

## 直接发送给主代理

**CodeAgent 首次测试**

> 使用 vfl-workflow 0.6.4 的原生子代理流程。当前宿主是 CodeAgent。用 --host codeagent --run work/probe064 --probe 只跑合成自检。每个 task_args 对象调用一次当前原生 task 工具，使用 general 并省略 task_id。等待全部子任务完成后重复自检命令，报告是否 probe_passed。不要运行 OpenCode，也不要读取业务 Excel。

**CodeAgent 正式评审**

> 用 vfl-workflow 0.6.4 只读评审 ./xxx.xlsx。当前宿主是 CodeAgent，使用 vfl_native.py --host codeagent --run work/vfl064-01 --source ./xxx.xlsx。按 references/native.md 循环执行，用原生 task 的 general 并行处理不同任务组，不传 task_id。直至 finished，遇阻说明具体原因。只返回报告路径、进度、检索限制、补查和复评分歧。禁止把整表和回执全文带入主会话。

**OpenCode 正式评审**

> 用 vfl-workflow 0.6.4 只读评审 ./xxx.xlsx。当前宿主是 OpenCode。用 vfl_native.py --host opencode --run work/vfl064-02 --source ./xxx.xlsx，由当前窗口的原生子代理按 references/native.md 分组独立评审，执行到 finished。交付 HTML 与审计摘要。不要启动外部 CLI 或 ACP。

将 xxx.xlsx 替换为实际路径。只给路径，避免上传时被客户端展开成全文。第一次可用安装目录 vfl-workflow/assets/DEMO.xlsx 代替业务表，核对 G4 与 G8 的写入权限、G5 的不同模式以及 G9 的单侧说明。正式评审包含合成自检，可以直接执行。

## 工作方式与权限

- 主代理需要运行 Python 和调用子代理的权限。子代理需要能在同一工作区读取任务清单和请求、写回指定文件。子代理无需 Python、终端、网络或再次委派权限。由宿主选择允许的内网模型，--model 只记录部署标签。宿主实际权限和隔离由公司环境控制。
- 仅执行一次 Python 命令会生成待派发清单。主代理根据返回值调用原生子代理，待本轮完成后重复命令。CodeAgent 收到可直接调用的 task_args，字段为 description、prompt、subagent_type。并发多个任务时每个任务只读自己的清单。task_id 用于恢复历史，本版主动省略以隔离不同任务的上下文。任务进度由本地数据库保存。
- 默认同时最多 2 组。每组仅处理同一类型的正式任务，最多 3 批，根据输入字节与预留输出缩减。子代理逐份读、逐份写。每个复评任务都要求新上下文。每类初审第 1、21、41… 个完成批次进行独立复评。报告保留两次结论和坐标。
- 默认沿用 200K 上下文和 16K 输出规划，无法自动探测企业子代理的真实上限。若资源较紧，首次加 --parallel 1 --packets 1 或改用 vfl-workflow/assets/glm-200k-8k.json 档位。并行范围 1 至 3，每组正式批次上限 1 至 4。若宿主限制并发，可以顺序派发同一轮任务。
- 不改源文件。原表头、B/C、D/E、F/G、检索补查和 5% 初始正式批次预算保持不变。原始快照、数据库和本地 HTML 可能含 H+ 及文件路径，请按内部资料保管。限制子代理的提示词不能替代宿主的文件权限隔离。

## 中断、异常和交付

- 恢复时在同一项目告诉主代理“用 vfl-workflow 0.6.4、原宿主和 work/vfl064-01 继续原生评审，先确认上一轮已停止”。不再传源文件也能按已有计划恢复。未完成合成测试时需重复含源路径的原命令。保留 RUN 及旁边的 RUN.native-probe 目录。
- 主代理可用同一 --run 和 --host 加 --status 查已入库进度，或 --report 导出阶段报告。程序只统计通过校验的回执。若文件写入被禁止，先确认项目可写范围。必要时用新的 RUN 切换离线文件队列。禁止自动安装外部 CLI、绕过公司权限或向外部服务提交。
- 遇到 invalid_or_failed_probe 时查看合成回执是否格式有效、是否准确区分两种条件。排除错误后使用新 RUN 自检。遇到 repair 只重做指定清单，已有合格回执会保留。单个正式批次超长可按脚本提示使用 --split TOKEN。表头异常仅定向核查，不能自行更换解析规则。
- 交付 RUN/report/review.html、review.json 与同目录审计文件。native-tickets.jsonl 为派发记录，rechecks.jsonl 记录抽查结论，retrieval-coverage.json 显示检索覆盖。finished 只表示正式初审与已安排复评收齐。检索截断、待核实关系或复评分歧仍需人工检查。

完整包 demo/native-report/review.html 使用 500 行合成表及模拟回执。需要运行旧的 OpenCode ACP 专用方式时，另见标准安装包内 OpenCode-ACP.md。CodeAgent 不使用 install_opencode.py、vfl_opencode.py 或该专用流程。

## 其他宿主、离线和 API 模式

以下沿用文件队列和直连模式，使用新 RUN，示例工作目录为解压根目录。原生子代理与 ACP 不使用下面的手工 plan 步骤。


1. 将安装 ZIP 解压到独立目录。命令行可直接从含本文件的目录运行。若用 Agent，将五个 vfl- 开头的目录作为同级目录放到客户端支持的 skills 根目录，保留脚本与相对路径。备份旧版，避免同名技能或脚本混装。旧 RUN 用旧版收尾。
2. 使用 Python 3.10+，新批处理入口只依赖标准库和 SQLite。命令示例使用 python3，Windows 可换成 py -3。目录和 Excel 路径按实际情况替换。每次新评审使用新的 RUN 目录，工作目录不要放在技能目录中。
3. **只提供本机文件路径。** 如果客户端在上传时自动展开 Excel，会在技能执行之前占用上下文。请用终端启动，也可以向有文件权限的 Agent 发送以下指令。

> 使用 $vfl-workflow 只读评审指定路径的 Excel。先用 vfl_batch.py 执行 prepare 和 plan，仅回复表头确认结果和工作量。不要读取整表或完整报告。默认离线，每个文件交给独立会话，无法隔离就保留队列。

先执行以下命令。完整交付包内的 vfl-workflow/assets/DEMO.xlsx 可用于试跑。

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

重复 next、独立评审、submit。未提交时 next 返回同一任务。缺项、重复、批号错误、引用越界或双边证据不足会拒收。修正本批回执即可继续。没有待发任务还需检查 blocked。不要在同一对话逐批粘贴，不要用模拟回执处理真实数据。离线模式需要人工或能为每包新建上下文的宿主调度。有原生子代理时优先使用原生调度。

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

