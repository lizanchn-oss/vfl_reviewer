# VFL 0.6.2 · 验收与交付记录

2026-12-16 · macOS · Python 3.12.16 · 合成测试使用 openpyxl 3.1.5

## 结论

从安装包解压后加入测试目录执行，原 274 项与新增 18 项共 292 项通过。核对了五个 Skill 入口、两个角色模板的 YAML、两个 HTML 示例的嵌入数据、坐标、问题数和 JavaScript 语法。未进行浏览器交互验收。单独的文件模式与环回 HTTP 测试通过，包含 413 拆分、续跑、认证和测试密钥排除。

当前机器没有安装真实 OpenCode。公司 GLM-5.3、200K 实际可用容量、输出上限、上下文缓存、企业权限和真实 VFL 语义质量均未在本机验证。使用真实 Python 子进程和 SQLite，模拟 ACP v1 与兼容 CLI 行为，未调用公司或外部模型。模拟程序固定返回测试所需结果，其秒数、token、检出率没有模型性能含义。

## 5000 行合成表

按 0.6.1 调优实验相同方法生成，含两行原表头、一个一级 Feature、每 40 条 TP 一个二级 Feature 和 4997 条 TP。单次完整 review --transport acp --limit 0。每档仅启动一个处理评审的常驻 ACP 进程。另外有一次 opencode --version 进程，表中没有把安装、自检、操作系统或 OpenCode 内部服务算作评审进程。

| 输出规划与用量反馈 | 局部批 | 关系批 | 初审会话 | 独立复评 | 探测 | 全部会话 | 全部提示轮次 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 16K 默认，模拟反馈 |41|201|41|14|2|57|258|
| 16K 无反馈 |41|201|70|14|2|86|258|
| 24K 模拟反馈 |27|134|29|9|2|40|172|
| 32K 模拟反馈 |21|101|25|8|2|35|132|

0.6.1 较大档对照是 489 个正式批次，逐批启动。0.6.2 默认档为 242 个正式批次，减少约 50.5%。会话与批次是不同指标。模型实际请求数还可能受宿主内部行为影响，不用会话数推算端到端提速。模拟反馈按输入字节约三分之一、回执长度约二分之一及每轮固定开销估计，较长真实输出可能更早触发轮换。无反馈档采用代码的保守预算。

## 质量和覆盖

- 读取层未改。0.5.30 原 ZIP、0.6.1 安装 ZIP 和解压后的 0.6.2 的 vfl_excel.py、vfl_data.py、header-baseline.md 均逐字节相同。详见 coverage-comparison.json。B/C、D/E、F/G 保持原含义，A 仅辅助，H+ 仍只在本地快照及原表视图保留。
- 每档均为 5123 条正式记录、40052 对检索候选。逐项证明每个单元唯一且已回执。将单元 ID 和有序记录键序列做 SHA-256，与 baseline/vfl-0.6.1-tuning/results.jsonl 六档的结果相同。原表哈希不变。未通过删减候选换取更少会话。
- 原候选检索依然有每条候选上限和倒排截断。20114 条检索限制可能相互重叠，不等于漏报数。四档的 declared_review_complete 均为 false。已审所有计划关系不能证明找到了所有潜在重复或冲突。
- ACP 探测包含随机回显与随机调换候选编号的同条件冲突及不同模式对照。失败时不会发送正式记录。初审局部和关系各抽首批及其后每 20 批，在新会话独立复评。比对判定类型、状态和记录引用，不比较措辞。相同模型可能重复相同错误。此抽样不构成统计意义上的召回率验收。
- 对照测试覆盖模型选错、中途配置变化、工具请求、缺失用量、混入其他会话消息、重复会话、超时、中断续接、旧上下文超限、单包超限、无效回执和复评分歧。专用测试主动制造分歧，验证报告保留两份判断、原文坐标并禁止声明完整评审。
- demo/acp-report/review.html 是带分歧示例，demo/report/review.html 是离线示例。两者均为合成数据。报告中项目临时路径已替换。模拟器仅供测试，不应连接业务命令或生成正式结论。

## 交付内容及复现

安装版含安装脚本、五个技能、原表头基线、受限角色模板、四档 CLI 配置、纯本地预估工具和 DEMO.xlsx。完整包另含源码、模拟器、测试、两套报告与审计文件、基线结果及本次日志。MANIFEST.json 记录每个文件的 SHA-256，排除清单自身。tests.log 仅简化了临时路径。

从完整包 source/vfl-skill-suite-v0.6.2 运行以下命令。测试需要 openpyxl，最后一步需允许监听回环地址。运行版不需要 openpyxl。

```sh
python3 -m unittest discover -s vfl-workflow/tests -v
python3 vfl-workflow/tests/benchmark_acp_062.py
python3 vfl-workflow/tests/benchmark_batch_060.py
python3 vfl-workflow/tests/benchmark_batch_060.py --profile vfl-workflow/assets/batch-profile-wide.json
python3 vfl-workflow/tests/make_demo_060.py ../../sample-new
python3 vfl-workflow/tests/demo_acp_062.py ../../sample-new
python3 vfl-workflow/tests/smoke_060.py
```

公司的验证顺序建议为 doctor、probe --transport acp、DEMO.xlsx、人工已知问题的小表、真实大表。对同一批人工标注的跨分支重复、同条件冲突、不同模式和长文本，先比较 --turns 1 与默认 6 轮下的问题、误报、回执错误和总耗时。使用不同的新 RUN，确认无明显质量下降后再扩大输出档位。若公司 ACP 不兼容，严格模式会保留进度，不能保证单进程执行。
