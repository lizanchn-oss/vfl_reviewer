# VFL 0.6.1 验收记录

2026-12-16 · macOS · Python 3.12.16 · 合成测试使用 openpyxl 3.1.5

## 使用范围

先看 README.md 的 OpenCode 部分。运行版 ZIP 包含项目安装脚本、原五个技能、V1/V2 受限 Agent 模板、诊断和调度程序、合成样表。完整包另含 source 下的全部源码和测试，demo 下的模拟报告与回执，baseline 下的原 0.5.30 分析。安装时任选运行版或源码目录，避免同时加载多份 Skill。

当前电脑没有 OpenCode 可执行文件。调用真实 doctor 得到 opencode_not_found，正常停止。企业版 OpenCode、GLM-5.3、实际工作簿及组织策略均未在本机实测。未安装任何公司软件，未发送项目数据。下列会话与评审结论来自模拟程序，不能据此判断真实模型速度、召回率、批次容量或权限配置。

## 可复核结果

- 从运行 ZIP 解压并补入测试目录，原有 257 项及新增 17 项共 274 项通过。tests.log 已简化临时路径。五个 SKILL.md 的 YAML 名称与目录一致，两个模板的 frontmatter 均可解析。原包 vfl_excel.py、vfl_data.py、header-baseline.md 逐字节相同。
- 新增测试使用真实子进程、文件、标准输入、JSON 行与 SQLite。fake_opencode_061.py 模拟版本号、选项、会话、事件与模型回执。覆盖安装冲突、版本匹配、启动失败、探测错误、模型未指定、缺少参数、输出噪声、超时、上下文溢出拆包、工具事件、回执缺项、重复会话、锁冲突、中断续跑及表头异常等场景。
- 合成 5000 物理行测试用较大配置，强制完成 2 批后退出，再启动相同 RUN 完成余下 487 批。共 489 个正式进程及 4 个随机探测进程，493 个不同模拟会话标识。每个已完成批次仅提交一次，最大实际 stdin 为 21766 字节。原表 SHA-256 不变。opencode-test.json 中的秒数仅为本机模拟耗时。
- 正式记录 5123 条，候选关系 40052 对，计划内全部收到回执。检索限制记录 20114 条，条目可能重叠，不能换算成漏报数量。declared_review_complete 保持 false。所有批次仅模拟回执通过，没有执行语义判定。
- benchmark.jsonl 和 benchmark-wide.jsonl 另测 3000 和 5000 行的程序内规划、回执、导出。5000 行保守配置 2164 批，较大配置 489 批。CLI 实际运行还受系统附加上下文、启动开销、限流及工具超时影响。CLI 不能通过当前脚本强制限制服务端输出 token。
- smoke.log 记录原有文件模式、回环 HTTP 413、拆包续跑、认证头和模拟密钥排除结果。demo/report/review.html 中的发现由样例程序预置。未做浏览器交互验证。

## 推荐的内网验收顺序

1. 在批准的项目中安装后运行 doctor，查看工作目录和版本。probe 使用两个不同随机值，验证 stdin、两次 JSON 回显以及会话 ID 区分。检查项目将 vfl-auditor 加载为禁止工具的评审 Agent，并确认模型路由。探测本身无法证实权限生效、服务端私有化或上下文完全隔离。
2. 先对随包 DEMO.xlsx 执行 review --limit 1 --report。观察 pending 数量，在同一 RUN 执行 review --limit 0，检查 G4/G8、G5、G9。检查报告的 cli-sessions.jsonl、calls.jsonl 和 coverage.jsonl。前者只记可解析返回的会话 ID 哈希、批号、时间和 stdin 字节数，探测也计入，异常退出不保证有会话记录。calls.jsonl 仅含正式尝试。
3. 确认生成的回执内容可信后再试真实小范围 VFL，对比人工已知问题。工具超时先查 status。只读进度可与调度并行，写入锁随进程关闭释放。单批超长、未知事件、权限不兼容时保留未完成队列。若无法使用 opencode run，按指南转入宿主原生子任务或离线文件交接。原生子任务路径由宿主执行，本包仅提供指引。API 仍需单独授权。

## 复现

从完整包的 source/vfl-skill-suite-v0.6.1 运行。Python 3.10+，测试环境安装 openpyxl。最后一条需要允许 127.0.0.1 监听。脚本内置模拟器仅供合成测试，不得用来生成业务回执。

```sh
python3 -m unittest discover -s vfl-workflow/tests -v
python3 vfl-workflow/tests/benchmark_opencode_061.py
python3 vfl-workflow/tests/benchmark_batch_060.py
python3 vfl-workflow/tests/benchmark_batch_060.py --profile vfl-workflow/assets/batch-profile-wide.json
python3 vfl-workflow/tests/make_demo_060.py ../../example-new
python3 vfl-workflow/tests/smoke_060.py
```
