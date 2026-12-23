# VFL 0.8.0 验证与内网复测指南

## 验证边界

基线为 0.7.2 发布包。验证使用本机 Python 3.12、SQLite、合成工作簿、模拟文件回执和本机回环服务。覆盖了队列、证据、限流与报告链路。没有使用公司真实文件、历史 RUN 或 GLM-5.3，未测到内网实际耗时、模型请求数、Token 账单、误报率或漏报率。模拟回执由测试程序给出，正式工作流严禁自动生成评审判断。

## 通过项目

|检查|结果|核查文件|
|---|---|---|
|技能和安装|五个 SKILL.md 格式通过，运行包逐文件哈希及 CRC 通过|release-checks.log、包内 MANIFEST.json|
|表头|原表头基线、vfl_data.py、vfl_excel.py 与 0.5.30 和 0.7.2 逐字节一致|coverage-comparison.json|
|候选范围|vfl_index、vfl_recall、vfl_small 只允许版本替换后比较，9 组基线对照的所有初审与正常复评单元相同|native-benchmark.jsonl、回归对照.md|
|自动化测试|375 项全部通过，含 73 项原生流程测试|tests.log、native-tests.log|
|格式与复评|错误合写时保留 30/32 项，同包跨段真实键可用，虚构键拒收。技术恢复不再追加整批复评|incident-comparison.json|
|技术回放|空正文证据继续要求 P。两版均只重派出错的 1 项。另有旧版丢段回放|fault-comparison.json、demo/replay、replay-forward-070.json|
|并发与内存|661 和 5,000 行注入内存不足、缺段和错误，恢复后收齐。两档并发的单元哈希一致|memory-scenarios.json、memory-stress-5000.json、parallel-comparison.jsonl|
|限流|模拟首轮 8 组被拒，按宿主要求等待 70 秒，4 组重启，恢复至 10 组并最终收齐。测试使用虚拟时间|throttle-demo.json|
|进度|按轮导出主窗口可见内容与只读状态|progress-demo.jsonl、preview.log、preview-short.log|
|离线与 API|离线文件、回环 HTTP 413 拆分、认证头和续跑通过|smoke.log|
|报告|离线 Chrome 验证 8 条文本意见分 2 组，原意见和证据坐标可访问。40 行样例全部 245 对均覆盖，另测 661 行报告|browser-checks.log、objects-demo.json、demo 下两份 review.html|

## 现场建议

将五个技能并列安装，首次使用新 RUN，旧 RUN 用旧版收尾。按《原生子代理使用指南》选择当前宿主。优先复测曾发生回退的同一份 VFL，保持同一宿主、模型、参数和检索配置。先用默认并发，再视账号配额独立测 --parallel 20。不要只比耗时。

1. 先验收初审。核对来源文件、正式记录、每对关系、补查线索、结构未决项和隔离清单。检查 all_scheduled_reviewed 及检索限制。若仍隔离，先披露未完部分和受影响的独立复评，再查明原因恢复。
2. 单独比较复评。在 native-samples.jsonl 对比实际入选批与方法，分开统计业务风险入选、盲抽和技术恢复。恢复批次不因技术错误自动加样，风险高的仍可正常入选。初审与复评分歧交人工核对。
3. 核查结论。对内网工程师确认过的冲突、重复、遗漏、历史遗留及错配逐一回查，抽查被归为正常的关系。文本组展开后检查每条理由及证据。若重要问题漏报或新增误报，应先定位再扩大部署。
4. 分析成本。native-performance.json 中 cost.phases 分开记录初审和复评。用 first_pass_segments 除以 first_segments 得到首发包首次收取通过比例。用 first_self_pass_segments 除以 first_self_checked_segments 查看已自检首发段的原始通过比例，只在分母大于零时计算。两者之间可包含同一子代理内的修复。不要将全部尝试的通过比例当成首过率。
5. 记录限流、组数、主代理往返、重试代数、尾部耗时及可用的宿主计量。只有宿主明确报告且主代理传入 --limited，才执行对应的降速。--launch-per-minute 约束新组数，不保证模型请求 RPM。内存只保护新派发，不能约束后台进程或已运行的任务。主窗口实时刷新受宿主阻塞方式限制。

## 完整包内复现

在完整包解压根目录执行。输出路径应使用未占用的新目录。下列命令无需内网服务。原生运行仅依赖 Python 3.10+ 和 SQLite，全部历史测试可能还需本地测试依赖及回环端口权限。

~~~sh
python3 -B -m unittest discover -s source/vfl-skill-suite-v0.8.0/vfl-workflow/tests -v
python3 -B source/vfl-skill-suite-v0.8.0/vfl-workflow/tests/incident_080.py baseline/vfl-0.7.2/vfl-skill-suite-v0.7.2-skills-only.zip
python3 -B source/vfl-skill-suite-v0.8.0/vfl-workflow/tests/throttle_080.py
python3 -B source/vfl-skill-suite-v0.8.0/vfl-workflow/tests/benchmark_080.py new-demo baseline/vfl-0.7.2/vfl-skill-suite-v0.7.2-skills-only.zip
python3 -B source/vfl-skill-suite-v0.8.0/vfl-workflow/tests/parallel_080.py
python3 -B source/vfl-skill-suite-v0.8.0/vfl-workflow/scripts/vfl_diagnose.py --run demo/replay/0.7.2 --details
~~~

模拟脚本重新生成 Excel 时文件元数据和内部随机编号可能变化，只比较每次运行中固定同一份输入的两侧。源码目录内 build_release.py 用于原工作区的发布布局，需要同级 outputs 和旧基线，安装使用发布 ZIP 即可。
