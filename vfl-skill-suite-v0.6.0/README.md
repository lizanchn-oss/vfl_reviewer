# VFL Skill Suite 0.6.0 ｜ 大表分批评审

适用于已有 Excel VFL 的内部一致性初审。用本地路径把工作簿交给 Python。模型每次只接收一个独立任务，Python 负责表头校验、父级继承、候选检索、进度和报告。原表只读，结论供作者复核。规格覆盖与修订需要单独提出。

## 安装和首次运行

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

重复 next、独立评审、submit。未提交时 next 返回同一任务。缺项、重复、批号错误、引用越界或双边证据不足会拒收。修正本批回执即可继续。没有待发任务还需检查 blocked。不要在同一对话逐批粘贴，不要用模拟回执处理真实数据。离线模式需要人工或能为每包新建上下文的宿主调度。几百批以上优先考虑经授权的内网接口。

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

0.6.0 将已有 Excel 内部评审统一到 vfl_batch.py。原 Whole、Large 脚本和参考材料保留以兼容旧流程，勿混用同一个 RUN。生成、修订、规格对照仍按对应技能单独开展。完整包中的 VALIDATION.md 说明实测范围、命令和限制。
