# VFL 0.6.6 ｜ CodeAgent 与 OpenCode 原生子代理

本版默认在你正在用的 CLI 窗口内工作。CodeAgent 用户不需要安装 OpenCode。两种宿主共用五个技能。主代理执行本地 Python 并调用宿主的子任务工具，子代理逐份读取任务、写回独立 JSON。无需另开命令行窗口或配置 API 密钥。

## 主窗口将显示什么

主代理应在启动前、每轮派发前、收到结果后，以及遇到异常或完成时主动在对话区发进度。你可以直接看到本轮任务安排，无需打开子代理。以 300 行合成表、16 GiB 电脑和示意读数为例，主窗口会依次提示如下内容。

> 正在做合成自检，通过后读取源表。
>
> 300 行，第 1 轮初审，将同时派发 3 组。初审已校验 0/6 批。系统估算已用 9.0/16.0 GiB（56.3%），可用 7.00 GiB。当前并发额度 3/3 组。
>
> 组 1 已记录启动，组 2 部分写回 1/2，组 3 已写回待校验 2/2。
>
> 300 行，第 2 轮独立复评，将同时派发 2 组。初审已校验 6/6 批，复评已校验 0/2 批。

如果宿主支持异步等待，主代理每 30 至 60 秒查询一次实际进度。同步阻塞的宿主在等待期间无法生成新消息，主代理应在派发前说明并在返回后立即更新。若要随时查进度，可以发“查看本次 VFL 进度，只读查询，不要重复启动”。若当前宿主连输入也被阻塞，可选用下面的只读命令。请替换技能及工作目录。--watch 60 观察一分钟，有变化时立即输出，约 30 秒无变化也输出一次。

~~~sh
python3 "WF/scripts/vfl_native.py" --run "work/vfl066-01" --progress
python3 "WF/scripts/vfl_native.py" --run "work/vfl066-01" --watch 60
~~~

只读进度不派发任务，不读取 Excel 和回执正文。未见启动标记时无法判断子代理是否已经排队。启动标记只证明子代理曾接手任务。没有新文件不代表已中断。写回后还须主代理运行调度器校验。

## 自动检测内存与限流

调度器在执行 Python 的环境中采样。Windows 使用 GlobalMemoryStatusEx，Linux 使用 MemAvailable，缺失时取 MemFree。Linux 还会检查可读的 cgroup v1/v2 本级和祖先配额，取系统可用量和剩余配额中的较小值。macOS 用 vm_stat 的空闲页加上非活跃页和文件后备页中较小的数量估算可用量，并在权限允许时读取内存压力。各平台读数可能与任务管理器或活动监视器不同。无需安装监控依赖。

主窗口显示系统估算已用量、总量、占用率、可用量、适用的容器限制和本次 Python 进程峰值。峰值只属于执行该命令的进程。若 CLI 在远程开发机执行，显示开发机数据。共享宿主无法可靠拆分每个子代理的内存。独立会话、多个窗口和其他 RUN 可能同时耗用资源，每个 RUN 单独调度。

| 有效总内存 | 暂停派发 | 允许 1 组 | 允许 2 组 | 最多 3 组 |
| --- | --- | --- | --- | --- |
| 8 GiB | 可用不足 0.5 GiB | ≥ 0.5 GiB | ≥ 2 GiB | ≥ 4 GiB |
| 16 GiB | 可用不足 1 GiB | ≥ 1 GiB | ≥ 3 GiB | ≥ 5 GiB |
| 32 GiB 及以上 | 可用不足 1 GiB | ≥ 1 GiB | ≥ 5 GiB | ≥ 7 GiB |

取满足条件的最高档，再受实际行数、任务数量和用户指定上限约束。默认每个 RUN 最多 3 组，220 行以内默认最多 2 组。预检固定最多 1 组。表内数值是保守调度策略，未测量公司宿主每组的实际内存需求。调度器按有效总量的八分之一设参考值 R，限制在 1 至 4 GiB 之间。三档门槛依次为 R/2 与 1 GiB 中的较小值、R 加 1 GiB、R 加 3 GiB。系统压力告警时最多 1 组，严重时暂停。系统读数不可用时显示检测失败并降至 1 组。实际运行中仍应留意宿主自身的资源限制。

每轮派发和重派前重新检测。可用量下降时立即调低本轮额度，已发出的任务继续完成。恢复时每次最多上调一级，并额外要求 512 MiB 余量，小容量环境将余量限制在该档门槛与总量差值的四分之一。只读查询不会推进调度。收到 memory_hold 时主代理展示 user_update，30 至 60 秒后自动重复原命令，去掉已使用的 --split。连续三次仍暂停或无法等待时保留现场并告知恢复命令。已有合格回执保留。内存策略只改变派发，不能删减检查项、替代复评或保证系统永不耗尽内存。

单独检查本机时可运行以下命令。它不需要 RUN，不读取工作簿，不启动子代理。

~~~sh
python3 "WF/scripts/vfl_native.py" --memory
~~~

report/native-memory.jsonl 逐次记录建计划后的调度决策，含时间、内存读数、门槛、上限、派发组数和原因。HTML 汇总调度时观测到的最高系统占用、最低有效可用内存、限流和暂停次数。只读观察不会写入日志。采样值不代表两次采样之间的峰值。

## 安装或升级

1. 备份现有五个 vfl- 开头的技能目录到技能搜索路径之外，保留旧 RUN。旧任务用原版本收尾，0.6.6 建新 RUN。不要在同一宿主加载两套同名技能。
2. **最简单的方式**是解压 vfl-skill-suite-v0.6.6-skills-only.zip，把里面的五个文件夹并排放到当前宿主能够识别的技能目录。CodeAgent 可沿用你放 0.6.5 的位置。不要额外嵌套一层目录。OpenCode 可沿用项目的 .opencode/skills。无需安装 vfl-auditor 角色。
3. 如需用脚本安装，解压标准安装包，在解压根目录执行以下两行。替换为实际技能父目录。命令适用于 Python 3.10+，Windows 可将 python3 换为 py -3。

~~~sh
python3 install.py --skills-dir "/实际的技能父目录" --check
python3 install.py --skills-dir "/实际的技能父目录"
~~~

安装器只复制五个技能，遇到同名目录会停止。不检查厂商 CLI，也不编辑宿主配置。重新加载技能或重开项目。确认 vfl-workflow 标题显示 0.6.6。如果主代理仍然自动执行 opencode doctor，请核对旧指令、同名技能和当前实际加载的目录。

## 直接发送给主代理

**CodeAgent 首次测试**

> 使用 vfl-workflow 0.6.6 的原生子代理流程。当前宿主是 CodeAgent。用 --host codeagent --run work/probe066 --probe 只跑合成自检。每个 task_args 对象调用一次当前原生 task 工具，使用 general 并省略 task_id。等待全部子任务完成后重复自检命令，报告是否 probe_passed。不要运行 OpenCode，也不要读取业务 Excel。

**CodeAgent 正式评审**

> 用 vfl-workflow 0.6.6 只读评审 ./xxx.xlsx。当前宿主是 CodeAgent，使用 vfl_native.py --host codeagent --run work/vfl066-01 --source ./xxx.xlsx。按 references/native.md 循环执行，使用 general，不传 task_id。每轮在同一条消息中并发发出全部 task 调用后统一等待，禁止逐个调用并等待。每轮派发前向我报告内存占用、可用量、并发额度、组数和进度，等待期间可异步查询时每 30 至 60 秒更新一次，收齐后立即汇报。直至 finished，遇阻说明具体原因。只返回报告路径、进度、检索限制、补查和复评分歧。禁止把整表和回执全文带入主会话。

**OpenCode 正式评审**

> 用 vfl-workflow 0.6.6 只读评审 ./xxx.xlsx。当前宿主是 OpenCode。用 vfl_native.py --host opencode --run work/vfl066-02 --source ./xxx.xlsx，按 references/native.md 在同一消息并行发出全部原生子任务，全部提交后统一等待。主窗口主动汇报内存占用、可用量、并发额度和每轮派发、等待和校验进度，执行到 finished。交付 HTML 与审计摘要。不要启动外部 CLI 或 ACP。

将 xxx.xlsx 替换为实际路径。只给路径，避免上传时被客户端展开成全文。第一次可用安装目录 vfl-workflow/assets/DEMO.xlsx 代替业务表，核对 G4 与 G8 的写入权限、G5 的不同模式以及 G9 的单侧说明。正式评审包含合成自检，可以直接执行。

## 工作方式与权限

- 主代理需要运行 Python 和调用子代理的权限。子代理需要能在同一工作区读取任务清单和请求、写回指定文件。子代理无需 Python、终端、网络或再次委派权限。由宿主选择允许的内网模型，--model 只记录部署标签。宿主实际权限和隔离由公司环境控制。
- 仅执行一次 Python 命令会生成待派发清单。主代理根据返回值调用原生子代理，待本轮完成后重复命令。CodeAgent 收到可直接调用的 task_args，字段为 description、prompt、subagent_type。并发多个任务时每个任务只读自己的清单。task_id 用于恢复历史，本版主动省略以隔离不同任务的上下文。任务进度由本地数据库保存。
- 确认区域内 A–G 的非空物理行决定默认并发上限。220 行以内为 2 组，超过 220 行为 3 组。主代理必须同一消息发齐本轮调用后统一等待。多组时禁止逐个调用并等待或擅自降为串行。只有一组时只派一次。由子代理在组内逐份独立处理，每组默认最多 3 批。实际并发仍受宿主限制。
- 每组在读取业务请求前写入 started.txt。报告汇总同时派发轮数及文件时间重叠情况，native-waves.jsonl 记录每组起止时间。全组重叠、部分重叠、未重叠、缺少有效时间分开统计。不能根据组数或文件时间推断模型服务端实际推理并发。
- 自动模式在 350 行以内尝试每批最多 360 条局部记录或 400 对关系，输入上限 96 KiB。351 至 1,000 行尝试 200 条或 300 对，输入上限 80 KiB。只在保留原有全部比较关系且减少正式批数时采用。大于 1,000 行保留原 128 条或 200 对档位。空白格式行和仅 H+ 有内容的行不增加规模。
- 沿用约 200K 上下文和单次 16K 输出规划。小表与中表按每项平均 40 和 52 个输出 token 估算，原档为 80。该估算适合意见较稀疏的表。问题密集或出现长文、超限时仍需拆分。显式 --profile 可选择保守档位，覆盖自动调整。--parallel 显式设定 1 至 3 组的上限，内存紧张时仍会限流。--packets 范围 1 至 4。每类初审第 1、21、41… 个完成批次使用独立上下文复评。
- 不改源文件。原表头、B/C、D/E、F/G、检索补查和 5% 初始正式批次预算保持不变。原始快照、数据库和本地 HTML 可能含 H+ 及文件路径，请按内部资料保管。限制子代理的提示词不能替代宿主的文件权限隔离。

## 中断、异常和交付

- 恢复时在同一项目告诉主代理“用 vfl-workflow 0.6.6、原宿主和 work/vfl066-01 继续原生评审，先确认上一轮已停止”。不再传源文件也能按已有计划恢复。未完成合成测试时需重复含源路径的原命令。保留 RUN 及旁边的 RUN.native-probe 目录。
- 主代理可用同一 --run 和 --host 加 --status 查已入库进度，或 --report 导出阶段报告。程序只统计通过校验的回执。若文件写入被禁止，先确认项目可写范围。必要时用新的 RUN 切换离线文件队列。禁止自动安装外部 CLI、绕过公司权限或向外部服务提交。
- 遇到 invalid_or_failed_probe 时查看合成回执是否格式有效、是否准确区分两种条件。排除错误后使用新 RUN 自检。遇到 repair 只重做指定清单，已有合格回执会保留。单个正式批次超长可按脚本提示使用 --split TOKEN。表头异常仅定向核查，不能自行更换解析规则。
- 交付 RUN/report/review.html、review.json 与同目录审计文件。native-tickets.jsonl 为派发记录，rechecks.jsonl 记录抽查结论，retrieval-coverage.json 显示检索覆盖。finished 只表示正式初审与已安排复评收齐。检索截断、待核实关系或复评分歧仍需人工检查。

完整包 demo/native-report/review.html 使用 300 行合成表及模拟回执。需要运行旧的 OpenCode ACP 专用方式时，另见标准安装包内 OpenCode-ACP.md。CodeAgent 不使用 install_opencode.py、vfl_opencode.py 或该专用流程。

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

