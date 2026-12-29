# VFL 0.8.4 ｜ CodeAgent 与 OpenCode 原生子代理

## 安装和升级

推荐解压 vfl-skill-suite-v0.8.4-skills-only.zip，把 5 个 vfl- 开头的技能文件夹并列放入当前宿主识别的技能目录。CodeAgent 沿用原位置，OpenCode 可用项目的 .opencode/skills。加载新版本前将旧技能移出搜索路径。保留历史 RUN，由原版本继续未结束的任务。升级后新任务使用新 RUN，0.8.2 和 0.8.3 旧报告可单独升级。正式评审使用 Python 3.10+ 标准库和 SQLite，无需其他 CLI、额外模型接口或密钥。

如用标准安装包，可从解压后的根目录执行下列命令。Windows 可将 python3 换为 py -3。

~~~sh
python3 install.py --skills-dir "/实际技能父目录" --check
python3 install.py --skills-dir "/实际技能父目录"
~~~

## 三档评审

仅原生子代理入口使用 --level。未指定档位直接用 light 轻度，包括日常评审和快速查错。无需询问档位。用户明确要求中度用 medium，深度或完整评审用 deep。明确指定重复或遗留等超出轻度的专项检查时，使用能覆盖该项的档位并说明范围。创建新 RUN 后固定档位。每次都先做原表头核验、全部正式记录的局部检查和全局候选检索。不同档位选择关系和报告意见的标准不同。

|档位|关系与业务标准|独立复评|
|---|---|---|
|轻度 light|只报告证据确定的前后矛盾、直接违反父级规则、事实或逻辑错误。忽略重复、遗留、措辞建议和疑似项|无|
|中度 medium|保留轻度线索，增加有证据的疑似冲突、重复、影响行为的历史规则、父子错配和会改变执行判定的歧义。待核实仅保留冲突及父子错配|有入选意见时独立复评最高风险的一个逻辑批，无意见时不追加|
|深度 deep|按 0.8.0 的原规范，检查全部已排入的候选和补查关系，保留五类意见|局部与关系分别每 20 批抽 1 批，向上取整，保持原风险与盲抽规则|

轻度与中度只保证本档计划内逐项验收。结构未决、未选关系、检索截断和隔离信息必须单列。报告同时显示已审数、本档计划数和深度候选数，禁止把轻度或中度的计划完成描述成全表通过。深度也不保证所有语义问题都能被检出。

## 推荐直接发给 CodeAgent 或 OpenCode

> 帮我 review 一下 @DMA-Review.xlsx 这份 VFL。
>
> 帮我看看 ./DMA-Review.xlsx 这份 VFL 有没有明显错误或前后矛盾。

需要扩大范围时可改为“中度评审”，正式评审前改为“深度评审”。不同档位建独立 RUN。仅向宿主提供路径，避免上传时自动展开整表。无需另装 OpenCode。三档面向原生子代理入口，其他文件队列、ACP 和直连接口保留原流程。

## 示例命令

在五个技能文件夹的父目录执行。第一条仅预览。第二条由主代理根据返回动作继续调度，执行一次只会准备探测或任务。OpenCode 将 codeagent 换为 opencode。首次使用可将路径换成 vfl-workflow/assets/DEMO.xlsx。

~~~sh
python3 vfl-workflow/scripts/vfl_preview.py --source "路径.xlsx"
python3 vfl-workflow/scripts/vfl_native.py --host codeagent --run "work/r01" --source "路径.xlsx"
python3 vfl-workflow/scripts/vfl_native.py --run "work/r01" --progress
python3 vfl-workflow/scripts/vfl_diagnose.py --run "已结束的旧RUN" --out "工作目录/replay.json"
~~~

报告入口为 RUN/report/review.html。交付整个 report 目录，源表视图及文件可能含内网信息。运行中的旧版评审请使用原安装收尾。调度与补交详细步骤见 vfl-workflow/references/native.md。诊断旧版见 vfl-workflow/references/replay.md。

## 自动打开报告与 Excel 直达

CodeAgent 和 OpenCode 的原生流程首次完成后，默认由调度器请求打开报告。Windows 本地桌面安装了 Microsoft Excel，且报告有可核对的问题来源时，浏览器显示“Excel 直达”。点击绿色坐标后才尝试打开或复用原工作簿。可来回点击矛盾两端。查看报告本身不会切换 Excel。先导出核对记录，再点“停止定位”。默认空闲 60 分钟停止定位。

- 默认 --open-report auto。--open-report offline 只请求打开静态 HTML。--open-report never 只交付文件。首次命令设置后会在同一 RUN 的后续轮次保留。无人值守测试可设置环境变量 VFL_OPEN_REPORT=never，禁止弹窗。
- 进度查询、--report 重新导出、阶段报告、回放及普通静态渲染不触发自动打开。普通完成命令重复执行也不再次弹窗。脚本如使用 --host native 而非 codeagent 或 opencode，默认不自动打开，可以显式指定 --open-report auto。
- 若无可定位问题、原表无法绑定、环境或服务不支持增强功能，尝试打开 review.html。浏览器也不可用时，查看主窗口给出的文件路径。在 Windows 本机可以双击 report/Open-VFL.cmd 手动重开增强版。请勿运行不可信的报告附件。
- 仅在运行调度器的同一台电脑和桌面会话尝试打开浏览器。远程服务器、WSL、无桌面或限制后台进程的环境无法保证联动。支持手动将报告和原表带到获准的 Windows 桌面核对。详见 vfl-workflow/references/excel-navigation.md。

## 离线读报告和定位 Excel

打开 report/review.html，首先看各类数量，点卡片筛选。按优先级核对，结构待确认不等同于业务错误。搜索框支持 ID、坐标、原文和原因。左右键切换，点击坐标跳到只读快照，可在关联坐标间切换，按 Esc 返回。黄色只表示文字差异。展开上级规则可看父级说明与同一行的单元格。超长文本不强行计算差异。浏览器能存储时，备注和核对状态仅保留在本机，换路径或浏览器可能不可见，请导出 JSON 备份。请按内网资料保管报告、定位清单和备注。

需要修改原表时，可复制地址，在原工作簿的名称框中粘贴并回车。若生成 VFL-locations.xlsx，也可将清单复制到**原文件所在目录**，在桌面 Excel 打开清单，按问题号筛选，点 F 列坐标定位。一个问题可有多条来源。清单通过相对文件名和工作表坐标链接，无宏。依赖本地 Excel 对外部文件链接的支持和安全设置，受限时改用复制地址。请先核对文件版本、ID 和原文，插删行、排序或重命名会使旧坐标失效。Skill 不写源表。源文件名不兼容、无来源、超出 Excel 超链接上限或清单文件重名且内容不一致时，使用网页复制地址。生成报告时使用独立输出目录。

## 已有报告免重评升级

用新版脚本在新目录重建旧版 report/review.json 的展示。旧结论、原档位和范围保持不变，不能恢复旧版没有保存的证据。无需模型、原始 Excel 或内部服务。

~~~sh
python3 vfl-workflow/scripts/render_html.py "原RUN/report/review.json" "新目录/review.html"
python3 vfl-workflow/scripts/vfl_timing.py "原RUN/report"
~~~

## 性能数据

完成的原生评审输出 native-timing.json。channels 中 review_R 和 review_P 分别是局部与关系，audit 单独列出。观察到的组时间按启动标记至末次写回计算，非纯模型耗时。缺失标记的组不计入 worker_s，缺失 Token 为 null，部分计量同时给出样本组数。根据最终意见的 task_ids 归属通道，跨通道或未知来源单列。hypothetical_first_review 只用首发组的派发到收取跨度做固定耗时、原顺序排队模拟，排除复评、重试和混合组。它不预测吞吐变化、内存和限流，不能当作实际时长。

## 选样和报告口径

按原检索生成完整计划后，轻度保留已安排的补查、相反行为、复用编号和结构化冲突线索。对象属性值有差异且条件可能重叠时保留。检测到相同输入的显式十进制等式取不同值时，每个变化属性保留代表性对照。无共同结构字段且条件未明确互斥的业务对象候选，补充尚未涉及记录的代表关系。中度另外保留属性值变化、历史词、结构化重复、同文、未明确互斥的共同属性或多路命中，并对剩余关系按端点短键稳定抽取约五分之一。筛选不会自动生成通过意见。复杂改写、条件解析和隐含关系仍可能漏检。

review-scope.json 给出完整候选数、本档计划、排除数、复评规则和被过滤的原始意见次数。level-excluded.jsonl 逐对保留未选关系。结构、检索上限和复评分歧独立展示。筛选后的 T 类意见是否确属事实错误仍由评审模型判断，报告按类型与等级过滤。中度风险分数按符合范围的原始意见累计，冲突 4 分，其余确定 2 分，其他 1 分，平局按稳定散列选择。

## 同步等待与缺段恢复

- 默认 --delivery auto。OpenCode 优先按异步处理。若当前环境只能整轮返回，在首次启动前指定 --delivery sync。CodeAgent 和其他宿主确认能在其他组运行时单独收到完成通知并继续派发时，主代理主动加 --background-results，否则同步。明确指定 --delivery async 或 sync 优先。无需用户选择。两种方式都必须并行发齐。同步模式不承诺打断正在执行的慢组。超过 350 行时初始每组最多 128 个初审单元，独立复评 64 个。收集到足够样本后按组启动至末次写入的每项时间第 75 百分位估算，目标约 15 分钟，最低目标上限 32 项。只拆尚未派发的首发任务，保留逻辑批和抽样标识。快速回写后可放宽初审上限。少量修复包可能超过动态目标。异步模式逐组收取，禁止用轮号交回。按复杂度优先派发，局部与关系分别累计至少 3 个有标记的单包样本后，按每单位复杂度的时间中位数排序。预测超过 35 分钟且至少 64 项的未发首包只对半拆一次。两档并发同通道各有至少 4 份有效样本时，以组速度中位数乘目标并发估计吞吐，若降低超过四分之一则回调。这是估计，实际并发仍取决于宿主。
- worker_check 开启时，子代理应在每份请求全部写回后运行一次已核对的包校验，成功段也有副本。收取时重新验证。校验不通过的单元保留为缺口。仅有可靠区间的扁平写法可被规范化。不得推断空白项通过。
- 宿主提供可靠的原任务恢复句柄时，主代理保留组号到 task_id 的对应。普通交回可在 --returned 后加 --resume-missing。只在已确认结束的组上使用，不能与 --limited、--split、--metrics 同用。若没返回 resume_missing，按正常 action 继续，勿重复交回。
- 收到 resume_missing 时，先展示 user_update。按 resume 列表在同一消息并行恢复对应原会话，每个只读自己的 manifest 并补写真正完成的缺段。CodeAgent 用原 task_id、subagent_type=general、description 和 prompt。不得跨组或跨初复评复用会话。补交结束后用 return_again 收取，不再带 --resume-missing。句柄不可用或恢复失败时，确认已停止后直接用 return_again 收取。全组缺失、超过 3 段缺失或不支持恢复时，按正常重派处理。
- 关系补审只在能节省请求字节时分离额外证据。直接端点及完整父级随包提供，其他行仅可按需读取清单 request 同目录指定的 evidence_file。禁止猜测短键或执行内容。主调度器按原始请求范围校验。局部检查保留原批可比较上下文。

## 资源与观察

异步按首发请求包数量确定起点，最多 16 组，正常回交约三分之一并发额度后增加 2～4 组，上限 20。同步从 8 组起步。--parallel 1 至 20 可显式指定起点和上限。若同步整轮有完整标记、有效收取且负载可比，升并发后观测吞吐下降超过四分之一会回调。未提供真实宿主计量时文件时长只用于调度估计。初始预留 256 MiB，每次按系统可用内存变化校准。低压力稳定时逐步下调至最低 128 MiB。可用 --slot-mib 512 固定预算。动态预算只反映系统快照，95% 保护线只控制新增派发，无法硬限制其他进程或在途组。

主窗口持续展示 user_update。宿主明确限流时用 --limited 加已结束组号，可附 --retry-after 秒数。按 rate.wait_seconds 等待并用基础命令继续。--launch-per-minute 只限制新组数。native-pacing.jsonl 记每轮装包目标、观测量、内存和并发。native-repair-wire.jsonl 比较重发完整证据与实际主请求字节，未计按需读取的旁路证据。native-receipt-rescue.jsonl 记恢复来源。原始回执及自检副本留在内网。

每个新 RUN 默认都做合成自检。若同一可信项目下已有 24 小时内完成合成探测的 0.8.4 兄弟 RUN，且宿主、安装规则、权限和模型未变，两次都显式指定相同 --model 部署版本标签，才可在新 RUN 附 --reuse-probe "旧RUN路径"。程序检查版本、宿主、标签、路径和规则指纹，权限变化由宿主判断。缓存未命中时正常自检。复用不继承脚本权限，允许自检时显式加 --worker-check。不会复用业务判断或延长原探测有效期。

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

