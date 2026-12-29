# 离线回放历史评审故障

适用对象是已经停止写入且没有在途组的 0.7.0、0.7.1、0.7.2、0.8.0、0.8.1、0.8.2、0.8.3 或 0.8.4 原生 RUN。需要 state.sqlite3，旧版还要保留 native/ 下对应组的原始回复文件。仅有 HTML 或 report 目录不能重建历史失败。使用完整的本地副本。若旧 RUN 尚未收取在途组，请在原安装版本确认实际返回状态，不能为了诊断提前关闭任务。检测到未合并日志时请使用关闭后的一致快照。

~~~sh
python3 "WF/scripts/vfl_diagnose.py" --run "旧RUN" --out "工作目录/replay.json"
~~~

输出路径应在 RUN 外，父目录已存在，文件名尚未使用。不指定 --out 就输出汇总到终端。需要逐段定位时加 --details，会附组号、段号、段内序号和短键，详细文件应在内网保管。不会重启子代理、读取 Excel、修改数据库、改写回执或调用网络。默认结果只汇总数量、耗时、错误和建议，不附原始判断正文。

- historical_failures 为旧系统记录的失败段数，error_segments 按细分错误统计，多个错误可能来自同一段。errors 是错误次数。
- EMPTY_EVIDENCE 指证据中有空正文且意见未用 P。MISSING 仅表示验收时未见文件。仅凭历史文件缺失不能确定模型截断。RAW_UNAVAILABLE 说明历史失败文件不足以回放。TRUNCATED 是格式推断。
- recovery.valid_units_in_failed_attempts 为失败尝试中能按新规则独立验证的单元次数。包含后续可能已补回的重复项，不能直接换算成节省 Token 或墙钟时间。旧版使用剩余文件，文件如已被修改无法恢复当时原貌。新版优先使用收取时存下的原始回复。
- remaining_unit_attempts 是按新版规则仍无法验证的失败尝试量。historically_reaccepted_attempts 与 without_later_acceptance_attempts 则按当时版本未验收的单元次数分别统计后续有无通过记录。以上字段会重复计入多次失败，均不能视为最终待审数。明细中 historically_rejected 和 later_accepted 对应当时未收取和后来已通过的单元数。
- totals.repeated_unit_attempts 按阶段与稳定单元号去重后计算。group_return_s 是派发至主代理收取的秒数，包含等待。text_anomaly 为归组线索，不据此删除意见或推断误报率。
- 回放只做技术校验，不判定语义正确性。建议对比相同文件哈希、相同宿主参数和相同复评样本。无需提供真实工作簿给外部服务。

- prior_scope_errors 按旧的段内引用范围重新校验。refs_resolved_by_packet_scope 估算放宽到当前请求中真实记录后消失的引用错误。两者均依赖存档完整性，不能替代当时实际日志。
