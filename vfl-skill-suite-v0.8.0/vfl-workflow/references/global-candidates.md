# Large全局候选协议（0.5.5）

## 数据与调用

只使用已有SQLite Corpus，不重读Excel。Large plan自动建立 `global_candidates` 并执行 Topic 规划；从 v0.5.9 起，≤1000行 Whole 在一个任务内部复用 `discover()` 四路检索并落盘 `whole_candidates.json`，但**不调用 Large-only 的 build()、不建立 Topic 分包**。Whole 只显示有界短键索引、完整原文保持不变，模型需补查遗漏高风险关系。需要定制别名或检索参数时，在plan之前执行：

```text
python WF/scripts/vfl_index.py --run RUN --out RUN/global_candidates.json --aliases aliases.json --config config.json
```

aliases/config可省略。复用同record_digest的索引；若源结构发生变化，重新建立。plan后不得悄悄换索引继续提交旧任务，规则/索引指纹变化要求保留旧结果并reset/replan。运行范围与Source hash写入索引，来源键只对本源版本稳定，不是跨版本身份。

别名示例（项目所有者维护，不自动认定）：

```json
{"confirmed":{"request_queue":["req_queue","请求队列"]},"suspected":{"descriptor":["desc","描述符"]}}
```

确定别名与疑似别名保留不同证据标签；疑似关系必须由模型确认。名称近似、共享父级或同一模式不是对象相同的充分依据。建议只维护项目实际使用的术语，避免把整个模块全部合成一个对象。

配置默认由vfl_index.DEFAULT维护：top_k=4、posting_limit=80、query_terms=24、min_similarity=0.22。均为检索策略参数，不是语义结论阈值。不同路径分别保留候选，B不能挤掉D。程序不构建稠密全量相似度矩阵，不调用Embedding服务。

## 四条检索路径

A：保守格式规范化后Hash分组；原文/数值/比较符/否定词/条件完整保留。相同文本组保留全体成员，用星形边连接，避免大重复组生成平方对数；不表示只有星形边需要核查。

B：中英文字符trigram倒排＋TF-IDF稀疏候选评分；限定查询特征、posting和Top-K。完全不同表述、同义词缺失、极短文本可能漏召回。跳过高频特征和被截断候选留诊断，不能称为全量语义扫描。

C：正文及Feature父链技术标识符、可配置对象别名建立共享倒排；关联对象/接口/寄存器/Descriptor/模式以文本证据定位，不推断真实设计含义。高频泛化对象限流并保留成员。

D：有限反向行为词组enable/disable、valid/invalid、stall/no-stall、allow/forbid、accept/reject，结合共享对象检索。只对可解析显式条件做same/overlap/exclusive分类，其余unknown；仍须模型复核作用域及继承条件。不能仅凭反向词认定矛盾。

## 融合、调度与报告

规范排序的真实record_key对生成稳定candidate_id；同对融合所有命中路径及依据，source_refs保留真实sheet/单元格行号，status初始pending_review。原始ID可重复，不能当索引主键。

索引落在SQLite metadata global_candidates，另存JSON供独立检查。候选成为已有Topic成员组，Branch模型对象/属性仍加入旧检索逻辑。不新增独立Skill，不另建任务队列。索引、模型审查、确认问题三种状态必须区分。

超过检索/组规模上限时留unreviewed、oversized_groups和global_unscheduled_candidates；不能把候选消失、零命中或全部已派发当作全局检查完成。尚不提供自动片间语义合并或自动解除检索缺口。

同一源更换规则/配置应新建运行或明确reset。日志与指标只衡量离线程序；未运行模型不能声称完整Review更快或漏检率改善。规模/召回的已知答案实验见tests/INDEX_VALIDATION.md，不代表真实项目检出率。


## 有界取证

`python WF/scripts/vfl_index.py --run RUN --lookup C实际候选ID --limit 20 --out selected.json`

支持candidate_id或真实record_key，返回选中候选及两侧原记录，不重建索引；未返回候选ID明确保留。Topic提示按A/B/C/D各最多3条显示，同对融合后最多12条；完整候选不删除。提示数不是实际评审范围，模型仍需检查完整Topic及必要父级。
