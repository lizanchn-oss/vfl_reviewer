# VFL 0.6.1 · 批量与用时评估

本包为可选配置和测量工具，保留原来的技能安装、表头和调度程序。解压到 OpenCode 项目下的 tuning 目录。不要放在已有技能目录内，以免改变规则指纹。命令从项目根目录执行。

## 先预估批数

已有 0.6.1 计划时，优先读取原 RUN。无需再读 Excel，不会修改数据库。输出只包含汇总数量和计时。如果出现 writer busy，等待当前写入完成后再查。

```sh
python3 tuning/preview.py --run work/r01
```

没有计划时也可使用标准表头的文件。此方式用临时目录保存快照及 SQLite 计划，完成后清理，请在公司允许保存临时文件的环境运行。非标准表头请先按原流程确认，再用 --run。两种方式都不会启动模型、上传文件或输出业务正文。

```sh
python3 tuning/preview.py --source ./xxx.xlsx
```

默认从 .opencode/skills/vfl-workflow 加载程序。其他安装位置可加 --workflow 指向 vfl-workflow 文件夹。可加 --model PROVIDER/MODEL 以计入部署名称长度。预估按现有规则重新组包，展示完整初始计划，忽略旧拆包、命中缓存和已完成进度。blocked 非零时需另行处理。--run 同时按当前计划的局部与关系批次分别估计待发耗时。只采用成功调用的耗时均值，每种尚待发的批次至少要有 3 个成功样本，否则不报总时间。估算不含探测、重试、排队变化、后续拆包、阻塞及导出，不能直接套用到其他配置。

## 在原 OpenCode 窗口试用

> 用 vfl-workflow 和批准的内网模型 PROVIDER/MODEL，对 ./xxx.xlsx 做只读评审。新运行目录 work/p16。第一次用 vfl_opencode.py review 指定 --profile tuning/profile-16k.json，先做有限批次试跑，查看 status 和用时，避免把原表和整份报告载入对话。

用已核实的公司 provider/model 替换占位符。下列为对应脚本命令，第一条先尝试 3 个正式批次，第二条可在验收后续跑全部。若要比较两种配置，请使用不同的新 RUN，续跑时不要再传 --profile。

```sh
python3 .opencode/skills/vfl-workflow/scripts/vfl_opencode.py review --model PROVIDER/MODEL --run work/p16 --source ./xxx.xlsx --profile tuning/profile-16k.json --limit 3 --report
python3 .opencode/skills/vfl-workflow/scripts/vfl_opencode.py review --model PROVIDER/MODEL --run work/p16 --limit 0
```

程序按局部任务在前、关系任务在后的顺序处理。前 3 批可能全是局部任务。要测两类速度，可在一份能覆盖已知问题的中小样表上跑完两类任务再评估。查看 calls.jsonl 的 elapsed、code、completion_tokens，结合 coverage.jsonl 对照 batch 和 kind。每次有待发任务的 review 另有 2 次合成探测，不计入 --limit。尽量避免反复单批启动。

## 5000 行模拟结果

沿用 0.6.1 端口样表，5123 条正式记录，40052 对候选，20114 条可能重叠的检索限制。各档按同一顺序安排相同的单元和关系两端，已用哈希核对。每档回执均做程序校验。测试没有实际模型参与。下表的 MB 按十进制计算，只统计 Python 写入 CLI 标准输入的字节，不含宿主自身提示、模型推理、日志和返回值。

| 配置 | 规划输出 | 局部/关系单批上限 | 局部批 | 关系批 | 总批 | 整轮 stdin MB | 最大 stdin 字节 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 原 wide |8192|64/100|81|408|489|6.13|21766|
| 只改 200K |8192|64/100|81|408|489|6.13|21766|
| profile-8k |8192|100/100|52|401|453|6.06|21832|
| profile-16k |16384|128/200|41|201|242|5.09|41391|
| profile-24k |24576|192/300|27|134|161|4.82|60852|
| profile-32k |32768|256/400|21|101|122|4.59|80411|

默认原保守档另为 2164 批。新档位按用户描述假设 context_tokens=200000，预留 40000，按每项 80 token 和整包输入字节上限规划。文件名代表规划输出预算。OpenCode 的真实最大输出和推理占用取决于企业部署。配置不强制改变服务端上限。model 字段保留 offline 占位，原 review 会用命令提供的内网模型填充。各档的单次超时 600 秒，重试次数 1。首次优先试 16k，若服务输出仅 8192 可先试 8k。对包含大量疑似问题、长描述或多条件的表，优先检查回执完整性和专家标注的召回表现，32k 仅作压力对照。

## 如何判断是否值得提批量

同一张样表从 489 批到 242 批，若平均每批耗时涨到原来的 2.02 倍，总调用时间就几乎持平。保留每批固定启动开销、排队和生成耗时的真实记录。优先对比局部批数乘局部平均秒数，加关系批数乘关系平均秒数。实际墙钟还需考虑探测、失败重试和拆分。

results.jsonl 提供 stdin 与回执字节统计。ok 为所有检查项都只返回编号的模拟响应。issues10、issues50 用固定长度的示例理由模拟约 10% 和 50% 报告问题的场景，只测输出长度。比如 200 对任务分别约 5570 和 19650 字节。真实问题越密集，输出越容易成为限制。不能根据字节推断准确 token 数。逐项回执齐全也不能证明每项判断都准确。

## 复现

以下仅用于合成测试。需完整版 0.6.1 的源码目录与 openpyxl，不能把模拟程序用于真实评审。compare.py 会在本工具目录重新生成四个配置和 results.jsonl。smoke_profiles.py 复用已有安装器和模拟 CLI，重跑较大三档，含断点续跑。两者都不会请求真实模型。

```sh
python3 tuning/compare.py /path/to/source/vfl-skill-suite-v0.6.1
python3 tuning/smoke_profiles.py /path/to/source/vfl-skill-suite-v0.6.1
```
