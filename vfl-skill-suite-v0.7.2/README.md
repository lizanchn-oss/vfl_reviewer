# VFL 0.7.2 ｜ CodeAgent 与 OpenCode 原生子代理

## 安装和升级

推荐解压 vfl-skill-suite-v0.7.2-skills-only.zip，把 5 个 vfl- 开头的技能文件夹并列放入当前宿主识别的技能目录。CodeAgent 沿用原位置，OpenCode 可用项目的 .opencode/skills。加载新版本前将旧技能移出搜索路径。保留历史 RUN，由原版本继续未结束的任务。本版的回执协议与队列已升级，请新建 RUN。正式评审使用 Python 3.10+ 标准库和 SQLite，无需其他 CLI、额外模型接口或密钥。

如用标准安装包，可从解压后的根目录执行下列命令。Windows 可将 python3 换为 py -3。

~~~sh
python3 install.py --skills-dir "/实际技能父目录" --check
python3 install.py --skills-dir "/实际技能父目录"
~~~

## 直接发给主 Agent

> 使用 vfl-workflow 0.7.2 只读评审 ./xxx.xlsx。使用当前宿主的原生通用子代理和新的独立 RUN，遵循 references/native.md 完成自检、初审、复评及报告交付。按实时可用内存调度，单次 RUN 最高 20 组。每轮先在主窗口汇报系统内存、在途组数、计划新增和已校验进度。同轮必须并发发齐再等待，禁止逐个等待。异步按完成组号传 --returned 立即补位，同步按整轮号交回。按错误码自动补审未验收单元，避免重做已验收判断。交付报告目录，汇总文本异常原始条数及组数、业务对象与其他关系的覆盖、遗漏风险、复评分歧、重派和性能。不得修改源表或展开整表到主窗口。

只需提供工作簿路径。首次可用 vfl-workflow/assets/DEMO.xlsx 测试权限和流程。合成自检使用 1 组。正式任务依赖主代理运行 Python、分发工具调用并确认结束，子代理只需共享工作目录的文件读写权限。只执行一次 Python 命令无法完成整个评审。宿主如有并发硬限制，可指定更低的 --parallel。若明确只需合成自检，要求主代理使用 --probe，看到 probe_passed 后停止。

## 0.7.2 的工作方式

- 保留原有表头、检索和候选工作量。A 辅助，B/C 一级，D/E 二级，F/G 测试点，G 单侧说明待确认，H+ 排除在模型评审外。原始快照和报告可能含 H+ 与路径，请按公司内部资料保管。表头依据仍为 vfl-structure-parser/references/header-baseline.md。
- 局部检查保留同一批的上下文。关系检查按对象、属性、条件、版本和字面差异归组。重排前后核对所有关系编号与端点，只在符合预算且不增加总估算输入时跨批重组。结构化线索仅帮助阅读，每个判断仍要交回证据或明确的正常标记。
- 保留逻辑批次，按文本长度、条件、分支、空正文等估算工作量，优先派发较重的任务。关系初审按复杂度每包最多 96、144、160 或 200 项，局部初审最多 64、96 或 128 项，独立复评仍为 64 或 96 项。默认每 32 项一段，完成即写文件。切小会增加正常组数，便于减少超长组和重派成本。
- Python 生成编号、目标引用和标准回执。程序只做无歧义的格式归一化。能定位的错误只补审未通过的单元，段号、范围或序号不可信时重验该段。证据含空正文时意见只能用 P，由模型重新核实，程序不改判。每条失败路径最多自动追加 3 代，连续相同的规则错误提早隔离。修复根因后可显式 --retry-blocked。子代理可运行受信任脚本时，初次建 RUN 可加 --worker-check 启用段自检，默认无需子代理执行命令。
- 初审按局部和关系两类各每 20 个逻辑批次向上取整抽一批，风险与稳定散列盲抽沿用 0.7.0 的选择顺序。一类结束或已确定必选样本时可提前独立复评。使用全新上下文，不附初审答案。保留新增、未再报告、类型、级别或证据变化，供人工核对。
- 同步宿主一轮全部结束后用原命令附加 --returned 轮号。支持独立返回时，每次只传已结束的组号，尚在运行的任务继续，空位立即补齐。无结束确认时不会擅自重派。异常退出后先让主代理执行 --progress，核实实际结束的组再交回。不得同时运行两个写入同一 RUN 的调度器。

## 0.7.2 新增能力

- 对象评审在逻辑批内集中比较同对象同属性的变体。显式的 ez 的 value 和 draw 的 value 分开，裸 value 不足以认定属于同一对象。无法识别共同属性的关系继续逐对判定，共用端点可以集中阅读。覆盖、盲审和验收仍以每对关系为准。
- 同一请求中的重复长正文和同一工作表的坐标结构按字典传递。Python 逐项还原并核对一致后才派发。每份请求自足，不需要子代理去其他组查询记录。子代理只复用上下文和逐项确认后相同的文本异常理由，不复用业务裁决。
- HTML 总览增加文本异常阅读组。展开可核对原始意见和单元格。以不同分支、角色和级别分开整理，跨分支关系可按相同证据、级别与表述索引。相近主题并不证明同一根因，不能用组数替代原始问题数。原始发现、分歧、坐标保留。
- 若实际 GLM 频繁截断或长尾变差，可在新 RUN 首次规划时使用 --short-packets 退回上一版的单包上限，保留本版对象、字典和文本功能。可使用预览命令分别加与不加该参数比较初审组数。组数为累计会话，不能当作同时运行的数量。每次切换版本或更改规划设置请使用新目录。

## 并发和 95% 内存保护线

每个 RUN 上限 20 组。系统检测位置是实际执行 Python 的机器。Windows 使用 GlobalMemoryStatusEx，Linux 读取 MemAvailable 或 MemFree 并检查可读的 cgroup v1/v2 配额，macOS 用 vm_stat 的空闲页加上非活跃页与文件后备页中较小值估算。检测失败或内存压力严重时暂停新增。系统告警时仅允许最多一组。每轮准备任务前后均检查可用量。

在系统和可读取的容器配额内分别预留至少 5%，按余量较小者计算。每个新增组和已派出但未记录启动的组预留 512 MiB。最终受并发上限、在途组数和待处理任务数约束。512 MiB 是初始估值。可在首次规划用 --slot-mib 128 至 8192 调整。已启动组的占用计入系统实时读数。以下按无在途任务和无其他限制举例。

| 总内存 | 可用内存 | 最多可新增 |
| --- | --- | --- |
| 16 GiB | 1 GiB | 暂停 |
| 16 GiB | 4 GiB | 6 组 |
| 32 GiB | 8 GiB | 12 组 |
| 32 GiB | 12 GiB | 20 组 |

95% 是新任务准入保护线。无法锁定整机物理内存、约束其他应用和其他 RUN，或精确预测在途任务后续增长。若监控显示峰值偏高，应按实际环境提高单组预留或降低上限。调度器不会杀掉正在运行的子代理。

## 进度和性能

每轮开始前主窗口展示 user_update。支持异步等待时每 30 至 60 秒更新。同步阻塞时只能在等待前和返回后汇报。以下命令只读，WF 为 vfl-workflow 目录。--watch 60 观察一分钟，文件活动变化时输出，约 30 秒无变化也输出一次。

~~~sh
python3 "WF/scripts/vfl_native.py" --memory
python3 "WF/scripts/vfl_native.py" --run "RUN" --progress
python3 "WF/scripts/vfl_native.py" --run "RUN" --watch 60
python3 "WF/scripts/vfl_preview.py" --source "路径.xlsx"
~~~

最终打开 RUN/report/review.html。review.json 保留结构化结果。重点审计文件如下。

| 文件 | 用途 |
| --- | --- |
| text-groups.json | 文本异常的原始条数、分组依据和原始 finding_key 索引 |
| object-coverage.json | 对象、属性、关系单元号、其他关系清单和去重覆盖 |
| native-performance.json | 各阶段跨度、吞吐、回执字节、重派原因、复评样本量、分歧分类 |
| native-attempts.jsonl | 按文件包记录派发、接手和交回，含组号、轮号与重试代次 |
| native-memory.jsonl | 逐次调度的可用内存、预算、在途和新增数量 |
| native-waves.jsonl | 组间文件活动重叠证据，不能证明服务端同时推理 |
| native-checkpoints.jsonl | 每段的验收状态，lo 为零起点，hi 为不含的结束位置 |
| native-isolated.jsonl | 重试用尽或预算异常的任务 |
| native-samples.jsonl、rechecks.jsonl | 独立复评来源、原始判断与分歧 |
| coverage.jsonl、retrieval-coverage.json | 逐项任务台账与检索覆盖，计划内全部完成不意味着所有可能关系都已检出 |

派发到交回的时间包含排队、人工等待和工具耗时。只有宿主提供统计时才有真实推理用量。可将宿主统计保存为本地 JSON，在交回时附加 --metrics 文件路径，例如 {"g实际组号":{"queued_ms":1230,"runtime_ms":45600,"prompt_tokens":1200,"completion_tokens":80}}。字段按实际可用性提供。同一组补交时提供完整快照，覆盖该组上次读数。native-attempts 中同一组的多个文件共享组计量，汇总请用 native-performance.json，缺失值留空。

native-performance.json 的 wire 可核对记录区压缩前后字节、重复正文引用、对象对照表和共用端点涉及的关系对次，含重试和复评。grouped_pairs 是可提取共同属性的不同关系数，只有多条关系在执行包内相邻时才会生成变体表。recovery 可核对首次有效单元、失败段保留量、补审单元次数、收发字节及组耗时分位数。group_cost 将正常组、纯补审组和混合组分开，按组汇总已提供的计量，未提供时留空。复评和初审分开计入工作量。详细日志和 RUN 都可能含内部数据。

## 回放旧评审故障

使用已停止写入的原生 0.7.0、0.7.1 或 0.7.2 RUN，保留 state.sqlite3 和 native 目录。先读 vfl-workflow/references/replay.md。输出路径在 RUN 外，不能覆盖已有文件。WF 替换为新版 vfl-workflow 的实际位置。

~~~sh
python3 "WF/scripts/vfl_diagnose.py" --run "工作目录/旧RUN" --out "工作目录/replay.json" --details
~~~

工具只读历史文件，不调用模型。历史失败次数可能包含后来已补审成功的单元。回放不会修改原评审结果。

完整包提供 661 行合成示例 demo/native-report/review.html，模拟回执仅用于展示格式。其他通道可参考标准安装包 README.md 与 OpenCode-ACP.md。原生子代理的分段队列与并发策略只适用于 vfl_native.py。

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

