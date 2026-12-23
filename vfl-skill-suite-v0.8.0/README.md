# VFL 0.8.0 ｜ CodeAgent 与 OpenCode 原生子代理

## 安装和升级

推荐解压 vfl-skill-suite-v0.8.0-skills-only.zip，把 5 个 vfl- 开头的技能文件夹并列放入当前宿主识别的技能目录。CodeAgent 沿用原位置，OpenCode 可用项目的 .opencode/skills。加载新版本前将旧技能移出搜索路径。保留历史 RUN，由原版本继续未结束的任务。本版的回执协议与队列已升级，请新建 RUN。正式评审使用 Python 3.10+ 标准库和 SQLite，无需其他 CLI、额外模型接口或密钥。

如用标准安装包，可从解压后的根目录执行下列命令。Windows 可将 python3 换为 py -3。

~~~sh
python3 install.py --skills-dir "/实际技能父目录" --check
python3 install.py --skills-dir "/实际技能父目录"
~~~

## 直接发给主 Agent

> 使用 vfl-workflow 0.8.0 只读评审 ./xxx.xlsx。使用当前宿主的原生通用子代理和新的独立 RUN，遵循 references/native.md 完成自检、初审、复评及报告交付。按实时可用内存调度，默认 8 组起步、最高 10 组，宿主明确限流时用 --limited 和已结束组号通知调度器。每轮先在主窗口汇报系统内存、在途组数、计划新增和已校验进度。同轮必须并发发齐再等待，禁止逐个等待。异步按完成组号传 --returned 立即补位，同步按整轮号交回。按错误码自动补审未验收单元，避免重做已验收判断。交付报告目录，汇总文本异常原始条数及组数、业务对象与其他关系的覆盖、遗漏风险、复评分歧、重派和性能。不得修改源表或展开整表到主窗口。

只需提供工作簿路径。首次可用 vfl-workflow/assets/DEMO.xlsx 测试权限和流程。合成自检使用 1 组。正式任务依赖主代理运行 Python、分发工具调用并确认结束，子代理只需共享工作目录的文件读写权限。只执行一次 Python 命令无法完成整个评审。宿主如有并发硬限制，可指定更低的 --parallel。若明确只需合成自检，要求主代理使用 --probe，看到 probe_passed 后停止。

## 调度与验收

- 使用新的 RUN。保留原来的表头规则和候选检索，源表只读。每个局部检查和每对已安排关系都须明确审完。子代理只写段号、已审区间与逐条意见，Python 展开正常项、绑定端点并在报告中归组。整包内的真实短键可作为额外证据。
- 子代理获准执行 Python 时通过合成探测自动开启一次包校验。禁用用 --no-worker-check。失败先保留已验收单元，再补缺口。连续格式错误隔离，不自动无限重派。原始文件、草稿和报告可能包含内部信息，请保留在内网。
- 局部和关系各自每 20 批抽一批，向上取整。已恢复批次按业务风险参与选样。隔离未消除时该类复评可能仍待最终选样。复评意见保留分歧供人工决定。
- 参数在首次建 RUN 时设定。默认 8 组起步，最高 10 组。--parallel 20 将起点和上限显式改为 20。每轮检查执行 Python 的机器上可用内存，预留至少 5% 的派发预算。无法强制所有进程的实际占用低于 95%。可选 --launch-per-minute 8 限制每分钟新增组数。宿主每个子代理可能发出多次模型请求。
- 宿主明确限流时主代理将已结束的组用 --limited 交回，可附 --retry-after 秒数。调度器降并发、退避并保留已收取判断。收到 rate_hold 按 rate.wait_seconds 等待再用基础命令续跑。只有宿主提供请求和 Token 数据时才报告实测值。

## 示例命令

在技能父目录执行。将路径替换为实际值。OpenCode 将 codeagent 换为 opencode。预览不调用模型，无法预测实际耗时。正式派发、收取和恢复由主代理按 vfl-workflow/references/native.md 执行。

~~~sh
python3 vfl-workflow/scripts/vfl_preview.py --source "路径.xlsx"
python3 vfl-workflow/scripts/vfl_native.py --host codeagent --run "work/r01" --source "路径.xlsx"
python3 vfl-workflow/scripts/vfl_native.py --run "work/r01" --progress
python3 vfl-workflow/scripts/vfl_diagnose.py --run "已结束的旧RUN" --out "工作目录/replay.json"
~~~

交付 RUN/report 目录。review.html 可离线查看坐标和原文。review.json、coverage.jsonl、text-groups.json 与 object-coverage.json 用于核查原意见和覆盖。native-performance.json 的 cost 分开记录首次交回、自检、重试、排队和尾部用时，throttle 记录限流。回放支持 0.7.0、0.7.1、0.7.2 和 0.8.0 原生 RUN，详见 vfl-workflow/references/replay.md。覆盖齐全仅指计划内单元有回执，仍须披露检索上限、结构未决和复评分歧。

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

