# VFL Skill Suite 0.8.1 交付验证

本次使用合成工作簿、固定语义回执和故障注入。真实执行了解析、检索、调度、恢复、验收和报告导出。没有接入公司内网、GLM-5.3 或实际 CLI 子代理，也没有拿到原始 661 行工作簿和审计文件。以下结果只能用于核对软件行为、工作量和覆盖边界。

## 使用和可核查数据

- 先读[原生子代理使用指南](原生子代理使用指南.md)。使用新 RUN，旧 RUN 用原版本收尾。正式评审保持源表只读。三档适用于 CodeAgent 和 OpenCode 原生子代理入口，默认深度。
- [三档和旧版对照](回归对照.md)给出完整组数、轮次和请求大小。离线样例可打开[轻度](demo/levels/light/native-report/review.html)、[中度](demo/levels/medium/native-report/review.html)、[深度](demo/levels/deep/native-report/review.html)。建议保留整个报告目录。
- 661 行合成表共 676 个局部项，各档全部保留。深度计划的 4401 对关系中，轻度选入 78 对，中度 1888 对，深度 4401 对。三档都选入 16 对预埋冲突。轻度不做独立复评，中度有入选意见时复评风险最高的一个逻辑批，深度沿用原抽样。分组数量与逻辑批数分别统计。
- 轻度仅展示确定矛盾及明确错误，中度增加影响执行结果的可疑问题。二者减少关系覆盖，可能漏掉未入选关系上的问题。即使深度也有检索上限。请同时看 review-scope.json、level-excluded.jsonl 和报告中的结构未决项。预埋冲突入选只表明送入评审，无法推断真实语义召回率或准确率。

## 回归结果

1. 5 个技能通过格式检查。原始 0.5.30、0.8.0、0.8.1 的 header-baseline.md、vfl_data.py、vfl_excel.py 逐字节相同。详见 [release-checks.log](release-checks.log)。
2. [全量测试](tests.log) 390 项通过，另复跑[原生调度子集](native-tests.log) 88 项。离线浏览器检查见 [browser-checks.log](browser-checks.log)，文件队列与本地模拟接口见 [smoke.log](smoke.log)。
3. [深度覆盖对照](coverage-comparison.json)含 9 组同源对照，检查基础项、初审单元、关系端点及复评样本和抽样方式。相同输入下与 0.8.0 一致。661 行 CodeAgent 模拟初审仍为 4 轮，初审组从 37 增至 44，主请求字节增加 13.5%。5000 行模拟初审从 18 轮降到 12 轮。更短的同步组可能增加启动和上下文开销。
4. [故障注入](scenarios.json)中模拟每项 18 秒后，单组目标由 128 调至 50。自检副本和原会话补交各救回一处缺失。另一个错误仅重派 1 项，该次主请求从 10481 字节减至 3495 字节，未计算按需读取的额外证据。最终覆盖本档所有计划项。原会话恢复依赖宿主保存 task_id 并执行补交。没有可信回执的项仍需重派。
5. 见 [661 行压力结果](memory-scenarios.json)、[5000 行压力结果](memory-stress-5000.json)及[限流演示](throttle-demo.json)。模拟压力达到 95% 时暂停新派发。系统快照无法对其他进程及已在运行的任务设置硬上限。仅在宿主支持单组提前交回时启用异步补位。同步模式无法打断已经派出的慢任务。

## 本地复现

解压完整包后在根目录执行。运行技能需要 Python 3.10 以上及 SQLite。完整测试环境另准备 openpyxl 和 Node.js。以下命令使用新的输出目录。不要将真实 RUN 带出内网。

~~~sh
python3 -B -m unittest discover -s source/vfl-skill-suite-v0.8.1/vfl-workflow/tests -v
python3 -B source/vfl-skill-suite-v0.8.1/vfl-workflow/tests/scenarios_081.py
python3 -B source/vfl-skill-suite-v0.8.1/vfl-workflow/tests/benchmark_081.py new-demo baseline/vfl-0.8.0/vfl-skill-suite-v0.8.0-skills-only.zip
python3 -B source/vfl-skill-suite-v0.8.1/vfl-workflow/tests/levels_081.py new-levels
python3 -B source/vfl-skill-suite-v0.8.1/vfl-workflow/scripts/vfl_timing.py demo/levels/deep/native-report
~~~

重新生成的工作簿可能含不同元数据。请在同一次对照中比较源文件指纹及样本。回放旧任务见[历史故障回放指南](历史故障回放指南.md)。

内网验收时，先选择同一工作簿、同一宿主、同一模型和同一深度范围。核对初审及复评清单、已知严重问题、未验收项，再对照真实墙钟时间、尾部等待、回执救回数、重派字节、内存和限流。轻度和中度的提速包含范围差异，应分别记录。宿主未提供用量时保留缺测。
