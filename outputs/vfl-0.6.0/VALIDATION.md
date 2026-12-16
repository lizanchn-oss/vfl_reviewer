# VFL 0.6.0 交付与验收记录

2026-12-16 · macOS · Python 3.12.16 · 测试造表使用 openpyxl 3.1.5

**已验证程序链路。** 全部数据为合成数据，回执由程序模拟。没有调用公司 GLM-5.3，也没有读取真实项目 VFL。公司网关兼容性、实际上下文、模型正确率、总 token 和完整耗时仍待内网实测。

## 包内导航

- vfl-skill-suite-v0.6.0.zip 用于安装。解压后看 README.md，五个技能并排放置。
- source/vfl-skill-suite-v0.6.0 保存完整源码、历史兼容脚本、测试和打包脚本。使用源码时直接在该目录执行命令。
- demo/DEMO.xlsx 与 demo/report/review.html 为可直接查看的示例。local-request.json 和 local-reply.json 为记录任务，request.json 和 reply.json 为双端关系任务。模拟回执只适用于该样例，切勿用于真实项目。报告内已将本机绝对路径替换为示例路径，添加了模拟标识。
- tests.log、smoke.log、benchmark.jsonl、benchmark-wide.jsonl 是本次测试和性能原始记录。测试日志中的临时路径已简化。MANIFEST.json 保存除自身外的各文件 SHA-256。
- baseline 是 0.5.30 的评审意见、探针和大表测量。旧版说明仅用于追溯。旧版 ZIP 继续保存在原位置。

## 原表头与回归

基线安装包 SHA-256 为 c56f5667549ad293730c0b4f276c3476392651315603a70251b95095e443f693。原 vfl-structure-parser/references/header-baseline.md、vfl-workflow/scripts/vfl_excel.py 和 vfl-workflow/scripts/vfl_data.py 与安装包逐字节相同。新增入口调用既有诊断和标准布局确认函数。遇到非标准布局时保留待核实坐标。

从新安装 ZIP 解压后补入测试目录，原 239 项和新增 18 项全部通过，共 257 项。五个 SKILL.md 的 YAML 名称与目录一致。验证覆盖原拼写与错表头拒绝、父级继承、隐藏页跨表候选、H+ 排除、逐项回执、缺失证据、重复提交、超限拆包、文件和接口混用、缓存复用、缺失任务及导出。HTML 已校验嵌入数据、问题计数、坐标以及脚本语法，未做浏览器交互验收。

本机回环测试使用 127.0.0.1 临时端口，模拟首次 413 并重启命令续跑。离线 2 批，接口 1 个父批拆分后完成 3 批，记录与关系覆盖一致。验证了 Bearer 请求头及模拟密钥未写入运行目录。安装包还用 python3 -S 关闭第三方 site 加载，成功复放 demo 两包并导出。两份请求与随附样例逐字节一致。

## 两档工作量

|物理行|配置|正式记录|已生成候选对|局部批|关系批|总批|最大输入字节|两端未同包|检索限制项|
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|
|3,000|保守|3,073|24,052|97|1,203|1,300|8,475|0|12,114|
|3,000|较大|3,073|24,052|49|244|293|24,549|0|12,114|
|5,000|保守|5,123|40,052|161|2,003|2,164|8,475|0|20,114|
|5,000|较大|5,123|40,052|81|408|489|24,549|0|20,114|

行数含两行表头。每 40 条 TP 一组，部分行同时产生二级 Feature 和 TP。5,000 行保守档建表与规划 2.878 秒、模拟校验 0.812 秒、导出 0.974 秒。较大档分别为 2.829、0.294、0.909 秒。以上是本机单次进程内程序计时，排除了模型、网络和逐次启动 CLI 的时间。HTML 分别为 27,597,274 和 27,232,750 字节。四次测试均核对源文件哈希不变、单位无重复、所有计划关系双端同包、已收回执数及报告审计行数。大表用临时文件生成，测试后释放，可通过下方脚本复现。

每包仅有两条 messages。大小为序列化请求体的 UTF-8 字节数。模拟回执将所有单元放入 ok，未评估问题密集时的输出长度。原探针与新探针的候选集并不相同，不将两次结果折算成召回率提升。默认候选检索使用 top_k=4、posting_limit=80 等限制。限制项可能重叠，无法据此计算真实漏检数。检索限制非零时即使计划执行完毕，报告仍显示范围受限。首版保留长单元阻塞和人工复核，不自动切割业务条件。单个数据库采用串行提交。

## 离线复放示例

以下从完整包根目录运行，无需接口。需使用未修改的目录与默认规则。若平台差异或安装内容使批号改变，不要强制修改回执。可用下面的 make_demo_060.py 在本地重新生成一套同规则的测试输入及回执。

```sh
cd source/vfl-skill-suite-v0.6.0
python3 vfl-workflow/scripts/vfl_batch.py --run ../../trial prepare ../../demo/DEMO.xlsx
python3 vfl-workflow/scripts/vfl_batch.py --run ../../trial plan
python3 vfl-workflow/scripts/vfl_batch.py --run ../../trial next
python3 vfl-workflow/scripts/vfl_batch.py --run ../../trial submit ../../demo/local-reply.json
python3 vfl-workflow/scripts/vfl_batch.py --run ../../trial next
python3 vfl-workflow/scripts/vfl_batch.py --run ../../trial submit ../../demo/reply.json
python3 vfl-workflow/scripts/vfl_batch.py --run ../../trial report
```

应得到 7 条正式记录、10 对关系。查看 trial/report/review.html，G4 和 G8 为相同条件下写权限相反的模拟发现。G9 单侧说明单独提示，未计入正式 TP。MODE=0 的 G5 用于区分条件，上述判断由示例程序预设。

## 复跑测试

在 source/vfl-skill-suite-v0.6.0 中运行。测试需 openpyxl，smoke_060.py 需要允许监听本机临时端口。单元测试不需要模型。

```sh
python3 -m unittest discover -s vfl-workflow/tests -v
python3 vfl-workflow/tests/smoke_060.py
python3 vfl-workflow/tests/benchmark_batch_060.py
python3 vfl-workflow/tests/benchmark_batch_060.py --profile vfl-workflow/assets/batch-profile-wide.json
python3 vfl-workflow/tests/make_demo_060.py ../../new-demo
```

## 公司内网试点

1. 用只含路径的请求执行 prepare。若客户端在执行脚本之前拒绝附件，可直接在终端完成 prepare，避免附件导入。
2. 用已授权部署执行一批，再分批核对局部任务和关系任务。查看 calls.jsonl 中的耗时、错误与用量。接口未返回 usage 时用量为空。核对系统附加提示、推理占用及服务端输出限制。
3. 在人工已知的同条件冲突、不同条件、同名不同义、跨分支重复和超长记录上抽查。确认大批次未明显增加漏项、截断或误报后再提高吞吐。禁止据回执数量推断语义准确率。
